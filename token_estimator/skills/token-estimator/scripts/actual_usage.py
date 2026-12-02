#!/usr/bin/env python3
"""
Post-response ACTUAL usage, read from the API response. Never estimated.

Usage:
  python actual_usage.py response.json --estimate 142
  cat response.json | python actual_usage.py --stdin --estimate 142 --json
  python actual_usage.py usage.json --model claude-opus-5-5 --batch

Accepts a full Anthropic Messages response JSON, or just its {"usage": {...}} object
(pass --model then, since cost depends on the model that actually responded).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from estimate_tokens import (PRICING_AS_OF, PRICING_SOURCE, estimate_one,  # noqa: E402
                             fmt_usd, price_for, resolve_model)


def _visible_text(resp):
    content = resp.get("content")
    if not isinstance(content, list):
        return None
    return "".join(b.get("text", "") for b in content
                   if isinstance(b, dict) and b.get("type") == "text")


def receipt(resp, estimate=None, model=None, batch=False, us_only=False, cache_ttl="5m"):
    usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else None
    if usage is None and "input_tokens" in resp:
        usage = resp
    if usage is None:
        raise ValueError("No usage object in this response, so actual usage is unavailable. "
                         "Nothing was estimated in its place.")

    model_name = model or resp.get("model")
    inp = usage.get("input_tokens") or 0
    out = usage.get("output_tokens") or 0
    cr = usage.get("cache_read_input_tokens") or 0
    cw_total = usage.get("cache_creation_input_tokens") or 0

    # Split cache writes by TTL when the API reports the breakdown.
    breakdown = usage.get("cache_creation") or {}
    cw_5m = breakdown.get("ephemeral_5m_input_tokens")
    cw_1h = breakdown.get("ephemeral_1h_input_tokens")
    cache_ttl_assumed = None
    if cw_5m is None and cw_1h is None:
        cw_5m, cw_1h = (cw_total, 0) if cache_ttl == "5m" else (0, cw_total)
        if cw_total:
            cache_ttl_assumed = cache_ttl
    cw_5m, cw_1h = cw_5m or 0, cw_1h or 0
    cw = cw_5m + cw_1h or cw_total

    prompt_tokens = inp + cw + cr
    r = {
        "label": "ACTUAL (from API response usage)",
        "model": model_name,
        "input_tokens": inp,
        "output_tokens": out,
        "cache_creation_input_tokens": cw,
        "cache_creation_5m_tokens": cw_5m,
        "cache_creation_1h_tokens": cw_1h,
        "cache_read_input_tokens": cr,
        "total_input_tokens": prompt_tokens,
        "total_tokens": prompt_tokens + out,
        "notes": [],
    }
    key, info = resolve_model(model_name) if model_name else (None, None)
    price = price_for(info, prompt_tokens) if key else None
    if cache_ttl_assumed and price:
        r["notes"].append(f"Response did not split cache writes by TTL; priced as {cache_ttl_assumed}.")
    if price:
        mult = (0.5 if batch else 1.0) * (1.1 if us_only else 1.0)
        costs = {
            "input": inp * price["input"],
            "output": out * price["output"],
            "cache_write_5m": cw_5m * price["cache_write_5m"],
            "cache_write_1h": cw_1h * price["cache_write_1h"],
            "cache_read": cr * price["cache_read"],
        }
        costs = {k: round(v * mult / 1e6, 6) for k, v in costs.items()}
        r["cost_usd"] = costs
        r["actual_cost_usd"] = round(sum(costs.values()), 6)
        r["pricing"] = (f"{info['name']} · {PRICING_SOURCE} (as of {PRICING_AS_OF})"
                        + (" · batch 50% off" if batch else "") + (" · US-only 1.1x" if us_only else ""))
    else:
        r["cost_usd"] = None
        r["actual_cost_usd"] = None
        r["pricing"] = (f"pricing not verified for {model_name}" if model_name
                        else "model unknown (pass --model); pricing not verified")

    # Extended thinking is billed as output; flag when output looks bigger than the reply.
    content = resp.get("content") if isinstance(resp.get("content"), list) else []
    has_thinking = any(isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking")
                       for b in content)
    visible = _visible_text(resp)
    if has_thinking or (visible is not None and out > 2 * estimate_one(visible) * 1.3 + 50):
        r["notes"].append("Output includes extended-thinking (or other non-visible) tokens, "
                          "billed as output; it can be larger than the visible reply.")

    if estimate is not None:
        r["pre_send_estimate_input"] = estimate
        if prompt_tokens:
            err = (estimate - prompt_tokens) / prompt_tokens
            r["estimator_accuracy_pct"] = round(100 * (1 - abs(err)), 1)
            r["estimate_error_pct"] = round(100 * abs(err), 1)
            r["estimate_direction"] = "high" if err > 0 else "low" if err < 0 else "exact"
        else:
            r["estimator_accuracy_pct"] = None
    return r


def format_text(r):
    parts = [f"{r['input_tokens']} in", f"{r['output_tokens']} out"]
    if r["cache_creation_input_tokens"]:
        parts.append(f"{r['cache_creation_input_tokens']} cache write")
    if r["cache_read_input_tokens"]:
        parts.append(f"{r['cache_read_input_tokens']} cache read")
    cost = r["actual_cost_usd"]
    line = f"Actual: {' + '.join(parts)} = {r['total_tokens']} tokens"
    line += f" · {fmt_usd(cost)}" if cost is not None else " · cost: pricing not verified"
    out = [line]
    c = r["cost_usd"]
    if c:
        items = [f"input {fmt_usd(c['input'])}", f"output {fmt_usd(c['output'])}"]
        if r["cache_creation_5m_tokens"]:
            items.append(f"cache write 5m {fmt_usd(c['cache_write_5m'])}")
        if r["cache_creation_1h_tokens"]:
            items.append(f"cache write 1h {fmt_usd(c['cache_write_1h'])}")
        if r["cache_read_input_tokens"]:
            items.append(f"cache read {fmt_usd(c['cache_read'])}")
        out.append("  " + " · ".join(items))
    out.append(f"  Pricing: {r['pricing']}")
    if "pre_send_estimate_input" in r:
        est, act = r["pre_send_estimate_input"], r["total_input_tokens"]
        if r.get("estimator_accuracy_pct") is None:
            out.append(f"Estimate was ~{est} in; actual input was 0, so accuracy is n/a")
        elif r["estimate_direction"] == "exact":
            out.append(f"Estimate was ~{est} in; actual was {act} in (exact)")
        else:
            out.append(f"Estimate was ~{est} in; actual was {act} in "
                       f"(estimate {round(r['estimate_error_pct'])}% {r['estimate_direction']})")
    for n in r["notes"]:
        out.append(f"Note: {n}")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Print the ACTUAL token usage and cost from a Claude API response.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Output (text):\n"
               "  Actual: 138 in + 512 out = 650 tokens · $0.0054\n"
               "  Estimate was ~142 in; actual was 138 in (estimate 3% high)\n"
               "Accuracy = 1 - |actual - estimate| / actual, where actual input includes cache\n"
               "reads and writes. Use --json for all fields.")
    ap.add_argument("file", nargs="?", help="response JSON file")
    ap.add_argument("--stdin", action="store_true", help="read the response JSON from stdin")
    ap.add_argument("--estimate", type=int, help="your pre-send input estimate, to compare")
    ap.add_argument("--model", help="model that responded (overrides the response's model field)")
    ap.add_argument("--batch", action="store_true", help="request used the Batch API (50%% off)")
    ap.add_argument("--us-only", action="store_true", help="request used US-only inference (1.1x)")
    ap.add_argument("--cache-ttl", choices=["5m", "1h"], default="5m",
                    help="TTL to price cache writes at when the response does not split them")
    ap.add_argument("--json", action="store_true", help="print JSON")
    a = ap.parse_args(argv)
    if not a.stdin and not a.file:
        ap.error("give a response JSON file or --stdin")

    if a.stdin:
        data = json.load(sys.stdin)
    else:
        with open(a.file, encoding="utf-8") as f:
            data = json.load(f)
    try:
        r = receipt(data, a.estimate, a.model, a.batch, a.us_only, a.cache_ttl)
    except ValueError as e:
        sys.exit(str(e))
    print(json.dumps(r, indent=2) if a.json else format_text(r))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
