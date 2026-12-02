# Token Estimator Skill — how to install & use

## The idea
- **Before send:** show a fast local *estimate* while typing: `~142 tokens · ~$0.0004 · 0.07% of 200k`
- **After response:** show the *real* numbers from the API: `Actual: 138 in + 512 out = 650 tokens`

The estimate is labelled `~` everywhere. The actual is never estimated — it comes from `response.usage`.

## Install as a Claude Skill
Copy the `token-estimator/` folder into your skills directory:
- Claude Code: `~/.claude/skills/token-estimator/`
- Or zip it (this package) and upload it in Claude.ai → Settings → Capabilities → Skills, if your plan allows custom skills.

The Skill then activates when you draft / send prompts or ask about token cost.
Note: a Skill by itself cannot draw a counter inside Claude.ai/Claude Code's
own typing box — the inline counter below is for *your own* app / page.

## Inline counter in your own app (while typing)
```html
<textarea id="prompt"></textarea>
<span id="tok"></span>
<script src="scripts/estimate_tokens.js"></script>
<script>
  attachTokenCounter(
    document.getElementById('prompt'),
    document.getElementById('tok'),
    { context: 200000, inputPricePerMTok: 3,
      fixedParts: { system: "You are helpful.", history: window.chatHistoryText || "" } }
  );
</script>
```
Open `examples/demo.html` in a browser to see it working with no build step.

## CLI
```bash
python3 scripts/estimate_tokens.py "I love pizza!" --json
python3 scripts/estimate_tokens.py --file draft.txt --system "You are helpful."
# After a real API call, save the response JSON, then:
python3 scripts/actual_usage.py response.json --estimate 142
```

## After-send integration (API apps)
```python
resp = client.messages.create(...)          # your normal call
estimate_before = 142                        # value saved from the counter
# resp.usage.input_tokens / output_tokens are the ACTUAL numbers
```
Feed the saved response JSON to `actual_usage.py` (or copy its `receipt()` function) to render the comparison receipt.

## Accuracy — be honest with users
±10–15% on English prose. Looser on code, JSON, URLs, base64, and non-English
scripts (the estimator widens this by returning a likely range, not a point).
Images/PDFs are flagged as not estimated. Pricing in the scripts is an
editable placeholder table — verify current Claude prices before quoting dollars.
