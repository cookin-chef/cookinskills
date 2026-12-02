#!/usr/bin/env python3
"""
Pre-send token ESTIMATOR for Claude requests. Local, instant, no API call.

This is a heuristic, not Anthropic's tokenizer. It returns an estimate plus a
likely range whose width depends on the content (prose ~±15%, code/JSON/URLs
~±25%, non-English / base64 ~±30% or wider). For an exact pre-send count use
Anthropic's count_tokens endpoint.

Usage:
  python estimate_tokens.py "Hello, how are you?"
  python estimate_tokens.py --file prompt.txt --system "You are helpful." --json
  python estimate_tokens.py --file prompt.txt --history-file chat.txt --tools-file tools.json
  echo "draft text" | python estimate_tokens.py --stdin --model opus-5.5 --budget 50000
"""
import argparse
import itertools
import json
import math
import os
import re
import sys

# ---------------------------------------------------------------------------
# Pricing + context windows (USD per 1M tokens).
# Source: platform.claude.com/docs/en/about-claude/pricing · As of: Dec 1, 2026.
# Keep in sync with the table in SKILL.md and with estimate_tokens.js.
# context=None means "look it up" (never assume a window).
# new_tokenizer=True: Claude 4.7+ tokenizer, ~1.3x more tokens than 4.6 and earlier.
# ---------------------------------------------------------------------------
PRICING_SOURCE = "platform.claude.com/docs/en/about-claude/pricing"
PRICING_AS_OF = "2026-12-01"
TOKENIZER_SCALE = 1.3

MODELS = {
    "claude-fable-5-2": {"name": "Fable 5.2", "input": 8.00, "output": 40.00,
                         "cache_write_5m": 10.00, "cache_write_1h": 16.00, "cache_read": 0.20,
                         "context": 1_000_000, "new_tokenizer": True},
    "claude-mythos-5-2": {"name": "Mythos 5.2", "input": 8.00, "output": 40.00,
                          "cache_write_5m": 10.00, "cache_write_1h": 16.00, "cache_read": 0.20,
                          "context": 1_000_000, "new_tokenizer": True},
    "claude-opus-5-5": {"name": "Opus 5.5", "input": 4.00, "output": 20.00,
                        "cache_write_5m": 5.00, "cache_write_1h": 8.00, "cache_read": 0.20,
                        "context": 1_000_000, "new_tokenizer": True},
    "claude-sonnet-5-5": {"name": "Sonnet 5.5", "input": 2.00, "output": 10.00,
                          "cache_write_5m": 2.50, "cache_write_1h": 4.00, "cache_read": 0.10,
                          "context": 1_000_000, "new_tokenizer": True},
    # Haiku 5.5 is priced in two tiers by total prompt length (incl. cache reads/writes).
    "claude-haiku-5-5": {"name": "Haiku 5.5", "tier_threshold": 100_000,
                         "tiers": {
                             "low": {"input": 0.10, "output": 0.50, "cache_write_5m": 0.125,
                                     "cache_write_1h": 0.20, "cache_read": 0.01},
                             "high": {"input": 0.50, "output": 2.50, "cache_write_5m": 0.625,
                                      "cache_write_1h": 1.00, "cache_read": 0.05}},
                         "context": None, "new_tokenizer": True},
    "claude-sonnet-4-6": {"name": "Sonnet 4.6", "input": 3.00, "output": 15.00,
                          "cache_write_5m": 3.75, "cache_write_1h": 6.00, "cache_read": 0.30,
                          "context": 1_000_000, "new_tokenizer": False},
    "claude-haiku-4-5": {"name": "Haiku 4.5", "input": 1.00, "output": 5.00,
                         "cache_write_5m": 1.25, "cache_write_1h": 2.00, "cache_read": 0.10,
                         "context": None, "new_tokenizer": False},
}
DEFAULT_MODEL = "claude-sonnet-5-5"

# Tool-use system prompt added by the API when tools are present (current models).
TOOL_PROMPT_TOKENS = {"estimate": 345, "low": 290, "high": 400}

# Files that must not be counted from their text length.
ATTACHMENT_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff",
                   ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".zip"}

# Range half-widths by content kind: (low fraction, high fraction).
RANGES = {"prose": (0.15, 0.15), "code": (0.25, 0.25), "dense": (0.30, 0.40)}


def resolve_model(name):
    """Return (key, info). key is None for models not in the table.

    Accepts API ids (claude-sonnet-5-5, claude-sonnet-5-5-20261101) and loose
    names (sonnet-5.5, "Sonnet 5.5").
    """
    s = re.sub(r"[\s._]+", "-", (name or DEFAULT_MODEL).strip().lower())
    if not s.startswith("claude-"):
        s = "claude-" + s
    for key in sorted(MODELS, key=len, reverse=True):
        if s == key or s.startswith(key + "-"):
            return key, MODELS[key]
    # Unknown model: guess only the tokenizer generation from the version number.
    m = re.search(r"-(\d)-(\d{1,2})(?:-|$)", s)
    new_tok = (int(m.group(1)), int(m.group(2))) >= (4, 7) if m else None
    return None, {"name": name, "context": None, "new_tokenizer": new_tok}


def price_for(info, prompt_tokens):
    """Per-1M prices for a known model (handles Haiku 5.5 tiers); None if unknown."""
    if "tiers" in info:
        tier = "high" if prompt_tokens > info["tier_threshold"] else "low"
        return info["tiers"][tier]
    if "input" in info:
        return info
    return None


# ---------------------------------------------------------------------------
# Heuristic (calibrated to the OLD tokenizer; scale for 4.7+ models).
# ---------------------------------------------------------------------------
def _char_class(ch):
    o = ord(ch)
    if ch in " \t":
        return "space"
    if ch in "\r\n":
        return "newline"
    if o < 128:
        if ch.isalpha():
            return "word"
        if ch.isdigit():
            return "digit"
        return "punct"
    if o in (0x200D, 0xFE0E, 0xFE0F) or 0x1F3FB <= o <= 0x1F3FF:
        return "joiner"  # ZWJ, variation selectors, skin tones: part of an emoji
    if (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x3040 <= o <= 0x30FF
            or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF):
        return "cjk"
    if 0x1F000 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF or 0x2B00 <= o <= 0x2BFF:
        return "emoji"
    return "word"  # accented Latin, Cyrillic, Greek, Arabic, Indic, ... (costed by bytes)


def estimate_one(text):
    """Baseline (old-tokenizer) token estimate for one piece of text."""
    if not text:
        return 0
    tokens = 0.0
    for cls, grp in itertools.groupby(text, _char_class):
        run = "".join(grp)
        n = len(run)
        if cls == "word":
            ascii_letters = sum(1 for c in run if ord(c) < 128)
            other_bytes = len(run.encode("utf-8")) - ascii_letters
            # ~6 ASCII letters per piece; non-Latin text ~4 UTF-8 bytes per token.
            tokens += max(1, math.ceil(ascii_letters / 6 + other_bytes / 4))
        elif cls == "digit":
            tokens += math.ceil(n / 3)          # numbers split into ~3-digit groups
        elif cls == "punct":
            if n >= 4 and len(set(run)) == 1:
                tokens += math.ceil(n / 4)      # "-----", "=====" merge
            else:
                tokens += math.ceil(n / 2)      # "()", "://", "});" partly merge
        elif cls == "space":
            if run != " ":
                tokens += math.ceil(n / 8)      # indentation runs; single space is free
        elif cls == "newline":
            tokens += math.ceil(max(run.count("\n"), 1) / 2)
        elif cls == "cjk":
            tokens += n * 1.2
        elif cls == "emoji":
            tokens += n * 2
        # joiners cost nothing extra
    return int(round(tokens))


def content_kind(text):
    """'prose', 'code' (code/JSON/URLs) or 'dense' (non-English, base64)."""
    if not text:
        return "prose"
    n = len(text)
    non_ascii = sum(1 for c in text if ord(c) >= 128)
    if non_ascii / n > 0.2:
        return "dense"
    long_runs = sum(len(m) for m in re.findall(r"[A-Za-z0-9+/=_-]{60,}", text))
    if long_runs / n > 0.2:
        return "dense"
    visible = [c for c in text if not c.isspace()]
    punct = sum(1 for c in visible if ord(c) < 128 and not c.isalnum())
    urls = sum(len(m) for m in re.findall(r"https?://\S+", text))
    if (visible and punct / len(visible) > 0.10) or urls / n > 0.2:
        return "code"
    return "prose"


def estimate_request(parts, model=None, context=None, budget=None, attachments=()):
    """Estimate the WHOLE request. parts: {system, tools, history, new_message}."""
    key, info = resolve_model(model)
    new_tok = info.get("new_tokenizer")
    scale = TOKENIZER_SCALE if new_tok else 1.0

    per_part, low, high = {}, 0.0, 0.0
    for name, text in parts.items():
        if not text:
            continue
        est = estimate_one(text) * scale
        lo_f, hi_f = RANGES[content_kind(text)]
        per_part[name] = int(round(est))
        low += est * (1 - lo_f)
        high += est * (1 + hi_f)

    if parts.get("tools"):
        per_part["tool_use_system_prompt"] = TOOL_PROMPT_TOKENS["estimate"]
        low += TOOL_PROMPT_TOKENS["low"]
        high += TOOL_PROMPT_TOKENS["high"]

    total = sum(per_part.values())
    ctx = context or info.get("context")
    price = price_for(info, total) if key else None

    r = {
        "label": "ESTIMATE (pre-send, not actual)",
        "model": {"id": key, "name": info["name"] if key else model,
                  "in_pricing_table": key is not None},
        "tokenizer": ("4.7+ tokenizer: baseline x1.3 applied" if new_tok
                      else "pre-4.7 tokenizer: no scaling" if new_tok is False
                      else "unknown tokenizer generation: no scaling applied"),
        "per_part": per_part,
        "estimated_input_tokens": total,
        "likely_range": [int(math.floor(low)), int(math.ceil(high))],
        "cost_basis": "uncached input",
        "estimated_input_cost_usd": round(total / 1e6 * price["input"], 6) if price else None,
        "pricing_source": f"{PRICING_SOURCE} (as of {PRICING_AS_OF})" if price else
                          "pricing not verified for this model",
        "context_window": ctx,
        "context_pct": round(100 * total / ctx, 3) if ctx else None,
        "attachments_not_estimated": list(attachments),
        "warnings": [],
    }

    w = r["warnings"]
    if ctx and total > 0.9 * ctx:
        w.append(f"Estimate is {r['context_pct']}% of the {fmt_ctx(ctx)} context window (above 90%).")
    if budget and total > budget:
        w.append(f"Estimate (~{total}) is over your budget of {budget} tokens.")
    fixed = total - per_part.get("new_message", 0)
    if per_part.get("new_message") and total and fixed / total > 0.7:
        w.append(f"System, tools, and history are {round(100 * fixed / total)}% of the request; "
                 "they drive the size, not the new message.")
    if attachments:
        w.append("Attachments are not estimated: " + ", ".join(attachments))
    return r


# ---------------------------------------------------------------------------
# Formatting + CLI
# ---------------------------------------------------------------------------
def fmt_ctx(ctx):
    if ctx >= 1_000_000 and ctx % 1_000_000 == 0:
        return f"{ctx // 1_000_000}M"
    if ctx >= 1000:
        return f"{ctx / 1000:g}k"
    return str(ctx)


def fmt_usd(x):
    return "<$0.0001" if 0 < x < 0.0001 else f"${x:.4f}"


def format_text(r):
    lo, hi = r["likely_range"]
    line = f"~{r['estimated_input_tokens']} tokens (likely {lo}–{hi})"
    cost = r["estimated_input_cost_usd"]
    if cost is None:
        line += " · cost: pricing not verified"
    else:
        s = fmt_usd(cost)
        line += f" · {s if s.startswith('<') else '~' + s} input"
    if r["context_pct"] is not None:
        pct = r["context_pct"]
        pct_s = "<0.01" if r["estimated_input_tokens"] and pct < 0.01 else f"{pct:.2f}"
        line += f" · {pct_s}% of a {fmt_ctx(r['context_window'])} context window"
    else:
        line += " · context window: look up for this model"
    out = [line, f"Model assumed: {r['model']['name']} · {r['cost_basis']} · {r['tokenizer']}"]
    if len(r["per_part"]) > 1:
        out.append("  " + " · ".join(f"{k}: ~{v}" for k, v in r["per_part"].items()))
    for w in r["warnings"]:
        out.append(f"Warning: {w}")
    out.append("[ESTIMATE — heuristic, not a tokenizer]")
    return "\n".join(out)


def read_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Estimate tokens and input cost for a whole Claude request (no API call).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Output (text):\n"
               "  ~142 tokens (likely 120–170) · ~$0.0003 input · 0.01% of a 1M context window\n"
               "  Model assumed: Sonnet 5.5 · uncached input · 4.7+ tokenizer: baseline x1.3 applied\n"
               "Use --json for machine-readable output (estimated_input_tokens, likely_range,\n"
               "estimated_input_cost_usd, context_pct, per_part, warnings, ...).\n"
               "Known models: " + ", ".join(MODELS))
    ap.add_argument("text", nargs="?", default="", help="the new message text")
    ap.add_argument("--file", help="read the new message from a file")
    ap.add_argument("--stdin", action="store_true", help="read the new message from stdin")
    ap.add_argument("--system", default="", help="system prompt text")
    ap.add_argument("--system-file", help="system prompt from a file")
    ap.add_argument("--history", default="", help="prior conversation text")
    ap.add_argument("--history-file", help="prior conversation from a file")
    ap.add_argument("--tools", default="", help="tool definitions (JSON text)")
    ap.add_argument("--tools-file", help="tool definitions from a file")
    ap.add_argument("--attachment", action="append", default=[],
                    help="image/PDF/other file sent with the request (flagged, not counted); repeatable")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"target model (default {DEFAULT_MODEL})")
    ap.add_argument("--context", type=int, help="override the model's context window (tokens)")
    ap.add_argument("--budget", type=int, help="warn if the estimate is over this many tokens")
    ap.add_argument("--json", action="store_true", help="print JSON")
    a = ap.parse_args(argv)

    attachments = list(a.attachment)
    text = a.text
    if a.stdin:
        text = sys.stdin.read()
    elif a.file:
        if os.path.splitext(a.file)[1].lower() in ATTACHMENT_EXTS:
            attachments.append(a.file)
            text = ""
        else:
            text = read_text(a.file)

    parts = {
        "system": read_text(a.system_file) if a.system_file else a.system,
        "tools": read_text(a.tools_file) if a.tools_file else a.tools,
        "history": read_text(a.history_file) if a.history_file else a.history,
        "new_message": text,
    }
    r = estimate_request(parts, a.model, a.context, a.budget, attachments)
    print(json.dumps(r, indent=2, ensure_ascii=False) if a.json else format_text(r))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
