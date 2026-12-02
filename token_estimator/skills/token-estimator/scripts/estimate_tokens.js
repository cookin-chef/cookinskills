/**
 * Pre-send token ESTIMATOR — browser, inline while typing. No API call.
 * Same heuristic as estimate_tokens.py. Label every display "~" / "estimated".
 *
 * Usage:
 *   <textarea id="prompt"></textarea><span id="tok"></span>
 *   <script src="estimate_tokens.js"></script>
 *   <script> attachTokenCounter(document.getElementById('prompt'),
 *                               document.getElementById('tok'),
 *                               { context: 200000, inputPricePerMTok: 3 }); </script>
 */
function estimateTokens(text) {
  if (!text) return 0;
  const cjk = (text.match(/[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g) || []).length;
  const indic = (text.match(/[\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F\u0D00-\u0D7F]/g) || []).length;
  const emoji = (text.match(/[\u{1F300}-\u{1FAFF}\u2600-\u27BF]/gu) || []).length;
  const rest = text.replace(/[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af\u0900-\u097F\u0980-\u09FF\u0B80-\u0BFF\u0C00-\u0C7F\u0D00-\u0D7F\u{1F300}-\u{1FAFF}\u2600-\u27BF]/gu, ' ');
  let latin = 0;
  for (const w of rest.split(/\s+/).filter(Boolean)) latin += w.length <= 4 ? 1 : Math.ceil(w.length / 4);
  return Math.round(latin + cjk + indic / 2 + emoji * 2);
}

function attachTokenCounter(textarea, target, opts = {}) {
  const context = opts.context || 200000;
  const price = opts.inputPricePerMTok ?? 3; // EDIT / VERIFY pricing
  const fixed = opts.fixedParts || {}; // {system: "...", history: "...", tools: "..."}
  const fixedTokens = Object.values(fixed).reduce((s, t) => s + estimateTokens(t), 0);
  let timer;
  const render = () => {
    const msg = estimateTokens(textarea.value);
    const total = fixedTokens + msg;
    const lo = Math.round(total * 0.85), hi = Math.round(total * 1.18);
    const pct = (100 * total / context).toFixed(2);
    target.textContent = `~${total} tokens (likely ${lo}–${hi}) · ~$${(total / 1e6 * price).toFixed(4)} in · ${pct}% of ${context / 1000}k context`;
    target.style.color = total > context * 0.9 ? '#c0392b' : '';
    target.dataset.estimatedInputTokens = total; // save this to compare with actual after send
  };
  textarea.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(render, 200); });
  render();
  return { estimateNow: render };
}
if (typeof module !== 'undefined') module.exports = { estimateTokens, attachTokenCounter };
