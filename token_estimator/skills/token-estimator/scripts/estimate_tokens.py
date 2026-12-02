#!/usr/bin/env python3
"""
Pre-send token ESTIMATOR for Claude requests. Local, instant, no API call.
This is a heuristic — not Anthropic's tokenizer. Expect ±10-15% on English
prose, looser on code / JSON / non-English text. Returns estimate + range.

Usage:
  python3 estimate_tokens.py "Hello, how are you?"
  python3 estimate_tokens.py --file prompt.txt --system "You are helpful." --json
  echo "draft text" | python3 estimate_tokens.py --stdin --context 200000
"""
import argparse, json, math, re, sys

# USD per 1M tokens — EDIT / VERIFY before quoting money to anyone.
PRICING = {
    "claude-sonnet":  {"input": 3.00,  "output": 15.00},
    "claude-opus":    {"input": 15.00, "output": 75.00},
    "claude-haiku":   {"input": 1.00,  "output": 5.00},
    "default":        {"input": 3.00,  "output": 15.00},
}

def estimate_one(text: str) -> int:
    if not text:
        return 0
    # Count classes that tokenize very differently from plain letters.
    cjk = len(re.findall(r'[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]', text))
    indic = len(re.findall(r'[\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F\u0D00-\u0D7F]', text))
    emoji = len(re.findall(r'[\U0001F300-\U0001FAFF\u2600-\u27BF]', text))
    rest = re.sub(r'[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F\u0D00-\u0D7F\U0001F300-\U0001FAFF\u2600-\u27BF]', ' ', text)
    # Word pieces: long words split into subwords (~1 token per 4 chars, min 1/word)
    words = re.findall(r"\S+", rest)
    latin_tokens = 0.0
    for w in words:
        if len(w) <= 4:
            latin_tokens += 1
        else:
            latin_tokens += math.ceil(len(w) / 4)
    # CJK ~1 token/char, Indic ~2-3 chars/token, emoji ~2 tokens each
    return int(round(latin_tokens + cjk * 1.0 + indic / 2.0 + emoji * 2))

def estimate_request(parts: dict) -> dict:
    per = {k: estimate_one(v or "") for k, v in parts.items()}
    total = sum(per.values())
    return {
        "label": "ESTIMATE (pre-send, not actual)",
        "per_part": per,
        "estimated_input_tokens": total,
        "likely_range": [int(total * 0.85), int(total * 1.18)],
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("text", nargs="?", default="")
    ap.add_argument("--file"); ap.add_argument("--system", default="")
    ap.add_argument("--history", default=""); ap.add_argument("--tools", default="")
    ap.add_argument("--stdin", action="store_true"); ap.add_argument("--json", action="store_true")
    ap.add_argument("--model", default="claude-sonnet"); ap.add_argument("--context", type=int, default=200_000)
    a = ap.parse_args()
    text = sys.stdin.read() if a.stdin else (open(a.file).read() if a.file else a.text)
    parts = {"system": a.system, "tools": a.tools, "history": a.history, "new_message": text}
    parts = {k: v for k, v in parts.items() if v}
    r = estimate_request(parts)
    price = next((v for k, v in PRICING.items() if a.model.startswith(k)), PRICING["default"])
    est_cost = r["estimated_input_tokens"] / 1_000_000 * price["input"]
    r.update({"model_pricing_key": a.model, "estimated_input_cost_usd": round(est_cost, 6),
              "context_pct": round(100 * r["estimated_input_tokens"] / a.context, 3)})
    if a.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
    else:
        lo, hi = r["likely_range"]
        print(f"~{r['estimated_input_tokens']} tokens (likely {lo}-{hi}) · "
              f"~${est_cost:.4f} in · {r['context_pct']}% of {a.context//1000}k context  [ESTIMATE]")
        for k, v in r["per_part"].items():
            if len(r["per_part"]) > 1: print(f"  {k}: ~{v}")

if __name__ == "__main__":
    main()
