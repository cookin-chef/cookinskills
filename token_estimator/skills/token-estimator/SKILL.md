---
name: token-estimator
description: Estimate tokens before sending a Claude request and show actual usage after the response. Use when drafting a prompt or asking about token cost or context.
---

# Token Estimator

Two numbers, never confused:

1. **BEFORE send — ESTIMATE.** A fast, local heuristic. No API call, no cost,
   runs on every keystroke / draft change. Label it `~` and `estimated`.
2. **AFTER response — ACTUAL.** Read verbatim from the API response's
   `usage` object. Never estimate this. Label it `actual`.

If there is no API response (e.g. Claude.ai chat), say so plainly:
"Actual usage isn't exposed here, so only the estimate is available."

## Workflow

### 1. While typing / before send — estimate

Run the estimator over the **whole request**, not just the new message:

```
total_estimate = system + tools + history + attachments + new_message
```

- Use `scripts/estimate_tokens.py` (Python / CLI / backend) or
  `scripts/estimate_tokens.js` (browser, inline while typing).
- Show it inline, in this format, updating as the text changes:

```
~142 tokens · ~$0.0004 in · 0.07% of 200k context
```

- Also give a range, because an estimator is not a tokenizer:
  `~142 tokens (likely 125–165)`
- Warn — do not block — when:
  - estimate > 90% of the model's context window, or
  - estimate crosses a budget the user set, or
  - history / tools / system make up >70% of the total
    (tell the user *that* is the driver, not their new message).

### 2. Send normally

Do not change the prompt to save tokens unless the user asks.
Do not call Anthropic's `count_tokens` endpoint and present it as the
estimate in this skill's default flow — this skill is the no-API estimator.
(If the user explicitly wants an exact pre-send count, say that endpoint
exists and ask before switching modes.)

### 3. After the response — show actual

Parse the response with `scripts/actual_usage.py`, or read these fields
directly from `response.usage`:

- `input_tokens`
- `output_tokens`
- `cache_creation_input_tokens` (if present)
- `cache_read_input_tokens` (if present)

Present a short receipt and compare it to the pre-send estimate:

```
Actual: 138 in + 512 out = 650 tokens · $0.0081
Estimate was ~142 in — actual was 138 in (97% accurate)
```

Rules for the receipt:
- Input and output are separate line items — output usually costs ~5x input.
- Cache read / creation are separate — never fold them silently into input.
- Total cost = input_cost + output_cost + cache_costs, using the pricing
  table for the exact model that responded. If you don't know the model's
  current price, show tokens only and say pricing was not verified.
- Accuracy = actual_input / estimated_input. Show it, so the user learns
  how much to trust the estimator for their kind of text (code, prose,
  non-English text all estimate differently).

## Estimator heuristic (what the scripts do)

Claude tokenization is roughly: ~4 characters per token for English prose,
~3.5 for code, denser for CJK / Indic scripts and emoji (often 1–3 tokens
each). The scripts refine the naive `len(text)/4` rule by counting
word pieces, numbers, punctuation, whitespace runs, and non-Latin bytes,
then return `estimate`, `low`, and `high` (about ±15%).

State its limits when they matter:
- Very accurate (±10–15%) for ordinary English prose.
- Looser for code, JSON, base64, URLs, and non-English scripts — widen the
  range in the UI rather than pretending precision.
- Images / PDFs / files are NOT counted from their text length. Flag them
  as `attachments: not estimated` unless you have their real page/image
  token rules for that model.

## Pricing table (EDIT ME — verify before quoting money)

Defaults in the scripts are placeholders by model family, in USD per
1M tokens. Verify current prices at claude.com/pricing before presenting
a cost as fact; tokens are the reliable number, dollars are derived.

## What not to do

- Never present an estimate as the actual count.
- Never invent a `usage` object if the response didn't include one.
- Never show only the new message when history/system/tools will be sent too.
- Never block a send on an estimate alone — warn and let the user decide.
