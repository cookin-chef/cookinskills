#!/usr/bin/env python3
"""
Post-response ACTUAL usage — read from the API response, never estimated.

Usage:
  python3 actual_usage.py response.json --estimate 142
  cat response.json | python3 actual_usage.py --stdin --estimate 142 --json

Accepts a full Anthropic Messages response JSON, or just its {"usage": {...}} object.
"""
import argparse, json, sys
PRICING = {  # USD per 1M tokens — EDIT / VERIFY before quoting money
    "claude-sonnet": {"input": 3.00, "output": 15.00, "cache_write": 3.75, "cache_read": 0.30},
    "claude-opus":   {"input": 15.00, "output": 75.00, "cache_write": 18.75, "cache_read": 1.50},
    "claude-haiku":  {"input": 1.00, "output": 5.00, "cache_write": 1.25, "cache_read": 0.10},
    "default":       {"input": 3.00, "output": 15.00, "cache_write": 3.75, "cache_read": 0.30},
}

def receipt(resp: dict, estimate: int | None = None) -> dict:
    usage = resp.get("usage", resp)
    model = resp.get("model", "default")
    price = next((v for k, v in PRICING.items() if str(model).startswith(k)), PRICING["default"])
    inp = usage.get("input_tokens", 0); out = usage.get("output_tokens", 0)
    cw = usage.get("cache_creation_input_tokens", 0); cr = usage.get("cache_read_input_tokens", 0)
    cost = (inp*price["input"] + out*price["output"] + cw*price["cache_write"] + cr*price["cache_read"]) / 1_000_000
    r = {"label": "ACTUAL (from API response usage)", "model": model,
         "input_tokens": inp, "output_tokens": out,
         "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr,
         "total_tokens": inp + out + cw + cr, "actual_cost_usd": round(cost, 6)}
    if estimate:
        r["pre_send_estimate_input"] = estimate
        r["estimator_accuracy_pct"] = round(100 * inp / estimate, 1) if estimate else None
    return r

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?"); ap.add_argument("--stdin", action="store_true")
    ap.add_argument("--estimate", type=int); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    data = json.load(sys.stdin) if a.stdin else json.load(open(a.file))
    r = receipt(data, a.estimate)
    if a.json: print(json.dumps(r, indent=2))
    else:
        print(f"Actual: {r['input_tokens']} in + {r['output_tokens']} out = {r['total_tokens']} tokens · ${r['actual_cost_usd']:.4f}")
        if r["cache_creation_input_tokens"] or r["cache_read_input_tokens"]:
            print(f"  cache: {r['cache_creation_input_tokens']} written, {r['cache_read_input_tokens']} read")
        if a.estimate: print(f"  Estimate was ~{a.estimate} in — actual {r['input_tokens']} in ({r['estimator_accuracy_pct']}% of estimate)")

if __name__ == "__main__":
    main()
