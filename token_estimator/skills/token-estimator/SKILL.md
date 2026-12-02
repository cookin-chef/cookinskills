---
name: token-estimator
description: Estimate how many tokens a prompt, file, or conversation will use and what it will cost, and report actual usage from an API response. Use when the user asks "how many tokens", "token count", "will this fit in the context window", "prompt too long", "how much will this cost", or wants to compare an estimate against real usage. Not for counting tokens exactly (use Anthropic's count_tokens endpoint) or for tuning prompts to be shorter unless asked.
---

# Token Estimator

Two numbers, never confused:

1. **ESTIMATE (before sending).** A fast local heuristic. No API call. Always label it `~` and `estimated`.
2. **ACTUAL (after the response).** Read verbatim from the API response's `usage` object. Never estimate this. Label it `actual`.

If no API response is available (for example, in a Claude.ai chat), say so plainly:
"Actual usage isn't exposed here, so only the estimate is available."

## When to use which mode

- **User asks about a piece of text or a file** ("how many tokens is this?"): run the estimator on it and report the estimate with a range.
- **User gives you an API response or `usage` block**: report the actual receipt, and compare it to an earlier estimate if one exists.
- **App developers wiring this into a UI**: the same scripts can run on each draft change. The rules below still apply.

## Workflow

### 1. Estimate

Estimate the **whole request**, not just the new message:

```
total_estimate = system + tools + history + attachments + new_message
```

Run `scripts/estimate_tokens.py` (Python / CLI) or `scripts/estimate_tokens.js` (browser) on the text. Check each script's `--help` for its exact flags and output format before relying on them.

Report in this format:

```
~142 tokens (likely 120–170) · ~$0.0003 input · 0.01% of a 1M context window
Model assumed: Sonnet 5.5 · uncached input
```

Always state the model assumed and that cost assumes uncached input unless the user says otherwise.

Warn, but never block, when:
- the estimate is above 90% of the model's context window,
- the estimate crosses a budget the user set, or
- history, tools, or system text make up more than 70% of the total. Tell the user that is the driver, not their new message.

### 2. Do not change the prompt

Do not rewrite the prompt to save tokens unless asked. This skill is the offline, no-API-key estimator. Anthropic's `count_tokens` endpoint gives an exact pre-send count and is free to call, so if the user needs an exact number and has an API key, say it exists and ask before switching modes.

### 3. Actual usage receipt

Read these fields from `response.usage` (or run `scripts/actual_usage.py`):

- `input_tokens`
- `output_tokens`
- `cache_creation_input_tokens` (if present)
- `cache_read_input_tokens` (if present)

Present a short receipt:

```
Actual: 138 in + 512 out = 650 tokens · $0.0057
Estimate was ~142 in; actual was 138 in (estimate 3% high)
```

Rules:
- Input and output are separate line items. Output costs several times more per token.
- Cache writes and cache reads are separate line items. Never fold them into input.
- Extended-thinking tokens are billed as output tokens. Mention this if output looks larger than the visible reply.
- Cost = input + output + cache costs, using the pricing table below for the model that actually responded. If the model is not in the table, show tokens only and say pricing was not verified.
- Batch API requests are 50% off, and US-only inference is 1.1x. Apply these only if the user says they were used.
- **Accuracy** = `1 − |actual − estimate| / actual`, and say whether the estimate was high or low. (A bare `actual / estimate` ratio is misleading.)

## Estimator heuristic

Baseline for older tokenizers: about 4 characters per token for English prose, about 3.5 for code, and denser for CJK, Indic scripts, and emoji (often 1 to 3 tokens each). The scripts refine this by counting word pieces, numbers, punctuation, whitespace runs, and non-Latin bytes, and return `estimate`, `low`, and `high`.

**Tokenizer adjustment.** Claude 4.7 and later models use a newer tokenizer that produces roughly **30% more tokens** for the same text than Sonnet 4.6 and earlier. When the target model is 4.7 or later (this includes all the current 5.x models), scale the baseline estimate up by about 1.3x, and say that you did. If the scripts do not apply this, apply it yourself.

Default ranges (starting points; narrow them if the user shares real receipts):

| Content | Range |
|---|---|
| Ordinary English prose | about ±15% |
| Code, JSON, URLs | about ±25% |
| Non-English scripts, base64 | about ±30% or wider |

Do not pretend precision. A heuristic is not a tokenizer.

Images, PDFs, and other files are not counted from their text length. Flag them as `attachments: not estimated` unless you know that model's image and page token rules. Tool definitions also add tokens: for current models, roughly 290 to 400 tokens of tool-use system prompt per request when tools are present, plus the tool schemas themselves.

## Pricing (USD per 1M tokens)

**Source:** platform.claude.com/docs/en/about-claude/pricing · **As of:** Dec 1, 2026. Prices change. Re-check the source before quoting money as fact, and update this table and the date together. Tokens are the reliable number; dollars are derived.

| Model | Input | Output | 5m cache write | 1h cache write | Cache read |
|---|---|---|---|---|---|
| Fable 5.2 / Mythos 5.2 | $8 | $40 | $10 | $16 | $0.20 |
| Opus 5.5 | $4 | $20 | $5 | $8 | $0.20 |
| Sonnet 5.5 | $2 | $10 | $2.50 | $4 | $0.10 |
| Haiku 5.5 (prompt ≤100k) | $0.10 | $0.50 | $0.125 | $0.20 | $0.01 |
| Haiku 5.5 (prompt >100k) | $0.50 | $2.50 | $0.625 | $1 | $0.05 |
| Sonnet 4.6 | $3 | $15 | $3.75 | $6 | $0.30 |
| Haiku 4.5 | $1 | $5 | $1.25 | $2 | $0.10 |

Notes:
- Cache read is **not** a flat 0.1x on newer models: 0.05x for Opus 5.5 and Sonnet 5.5, 0.025x for Fable/Mythos 5.2. Use the table, not a fixed multiplier.
- Haiku 5.5's prompt length counts all input tokens, including cache reads and writes.
- For models not listed, check the source page. Do not guess.

## Context windows

Claude 4.6 and later models, except Haiku 5.5, include a 1M-token context window at standard pricing. For Haiku 5.5 and any model not listed, look up the window at platform.claude.com/docs/en/build-with-claude/context-windows rather than assuming. Never hardcode "200k".

## What not to do

- Never present an estimate as the actual count.
- Never invent a `usage` object if the response did not include one.
- Never show only the new message's size when history, system, and tools will be sent too.
- Never block a send on an estimate alone. Warn and let the user decide.
- Never quote a price for a model that is not in the table without saying it is unverified.
