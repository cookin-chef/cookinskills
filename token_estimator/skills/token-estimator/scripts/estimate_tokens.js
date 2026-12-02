/**
 * Pre-send token ESTIMATOR: browser (inline while typing) or Node CLI. No API call.
 * Same heuristic, model table and output as estimate_tokens.py. Every display is
 * labelled "~" / estimated. A heuristic is not a tokenizer.
 *
 * Browser:
 *   <textarea id="prompt"></textarea><span id="tok"></span>
 *   <script src="estimate_tokens.js"></script>
 *   <script>
 *     attachTokenCounter(document.getElementById('prompt'), document.getElementById('tok'),
 *       { model: 'claude-sonnet-5-5', budget: 50000,
 *         fixedParts: { system: 'You are helpful.', history: '', tools: '' } });
 *   </script>
 *
 * Node:
 *   node estimate_tokens.js "Hello, how are you?" --model opus-5.5 --json
 *   node estimate_tokens.js --help
 */
(function (root) {
  'use strict';

  // USD per 1M tokens. Source: platform.claude.com/docs/en/about-claude/pricing · As of: 2026-12-01.
  // Keep in sync with SKILL.md and estimate_tokens.py. context: null = look it up.
  const PRICING_SOURCE = 'platform.claude.com/docs/en/about-claude/pricing';
  const PRICING_AS_OF = '2026-12-01';
  const TOKENIZER_SCALE = 1.3;
  const p = (input, output, cw5m, cw1h, cr) =>
    ({ input, output, cache_write_5m: cw5m, cache_write_1h: cw1h, cache_read: cr });

  const MODELS = {
    'claude-fable-5-2': { name: 'Fable 5.2', ...p(8, 40, 10, 16, 0.20), context: 1e6, newTokenizer: true },
    'claude-mythos-5-2': { name: 'Mythos 5.2', ...p(8, 40, 10, 16, 0.20), context: 1e6, newTokenizer: true },
    'claude-opus-5-5': { name: 'Opus 5.5', ...p(4, 20, 5, 8, 0.20), context: 1e6, newTokenizer: true },
    'claude-sonnet-5-5': { name: 'Sonnet 5.5', ...p(2, 10, 2.5, 4, 0.10), context: 1e6, newTokenizer: true },
    'claude-haiku-5-5': { name: 'Haiku 5.5', tierThreshold: 100000,
      tiers: { low: p(0.10, 0.50, 0.125, 0.20, 0.01), high: p(0.50, 2.50, 0.625, 1, 0.05) },
      context: null, newTokenizer: true },
    'claude-sonnet-4-6': { name: 'Sonnet 4.6', ...p(3, 15, 3.75, 6, 0.30), context: 1e6, newTokenizer: false },
    'claude-haiku-4-5': { name: 'Haiku 4.5', ...p(1, 5, 1.25, 2, 0.10), context: null, newTokenizer: false },
  };
  const DEFAULT_MODEL = 'claude-sonnet-5-5';
  const TOOL_PROMPT_TOKENS = { estimate: 345, low: 290, high: 400 };
  const RANGES = { prose: [0.15, 0.15], code: [0.25, 0.25], dense: [0.30, 0.40] };

  function resolveModel(name) {
    let s = String(name || DEFAULT_MODEL).trim().toLowerCase().replace(/[\s._]+/g, '-');
    if (!s.startsWith('claude-')) s = 'claude-' + s;
    const keys = Object.keys(MODELS).sort((a, b) => b.length - a.length);
    for (const k of keys) if (s === k || s.startsWith(k + '-')) return { key: k, info: MODELS[k] };
    const m = s.match(/-(\d)-(\d{1,2})(?:-|$)/);
    const newTok = m ? (+m[1] > 4 || (+m[1] === 4 && +m[2] >= 7)) : null;
    return { key: null, info: { name: name, context: null, newTokenizer: newTok } };
  }

  function priceFor(info, promptTokens) {
    if (info.tiers) return info.tiers[promptTokens > info.tierThreshold ? 'high' : 'low'];
    return 'input' in info ? info : null;
  }

  function charClass(ch) {
    const o = ch.codePointAt(0);
    if (ch === ' ' || ch === '\t') return 'space';
    if (ch === '\n' || ch === '\r') return 'newline';
    if (o < 128) {
      if (/[A-Za-z]/.test(ch)) return 'word';
      if (/[0-9]/.test(ch)) return 'digit';
      return 'punct';
    }
    if (o === 0x200d || o === 0xfe0e || o === 0xfe0f || (o >= 0x1f3fb && o <= 0x1f3ff)) return 'joiner';
    if ((o >= 0x4e00 && o <= 0x9fff) || (o >= 0x3400 && o <= 0x4dbf) || (o >= 0x3040 && o <= 0x30ff) ||
        (o >= 0xac00 && o <= 0xd7af) || (o >= 0xf900 && o <= 0xfaff) || (o >= 0xff00 && o <= 0xffef)) return 'cjk';
    if ((o >= 0x1f000 && o <= 0x1faff) || (o >= 0x2600 && o <= 0x27bf) || (o >= 0x2b00 && o <= 0x2bff)) return 'emoji';
    return 'word';
  }

  const utf8Len = (c) => { const o = c.codePointAt(0); return o < 0x80 ? 1 : o < 0x800 ? 2 : o < 0x10000 ? 3 : 4; };

  /** Baseline (old-tokenizer) estimate for one piece of text. */
  function estimateTokens(text) {
    if (!text) return 0;
    const chars = Array.from(text);
    let tokens = 0;
    let i = 0;
    while (i < chars.length) {
      const cls = charClass(chars[i]);
      let j = i;
      while (j < chars.length && charClass(chars[j]) === cls) j++;
      const run = chars.slice(i, j);
      const n = run.length;
      if (cls === 'word') {
        let ascii = 0, other = 0;
        for (const c of run) { if (c.codePointAt(0) < 128) ascii++; else other += utf8Len(c); }
        tokens += Math.max(1, Math.ceil(ascii / 6 + other / 4));
      } else if (cls === 'digit') tokens += Math.ceil(n / 3);
      else if (cls === 'punct') tokens += (n >= 4 && new Set(run).size === 1) ? Math.ceil(n / 4) : Math.ceil(n / 2);
      else if (cls === 'space') { if (!(n === 1 && run[0] === ' ')) tokens += Math.ceil(n / 8); }
      else if (cls === 'newline') tokens += Math.ceil(Math.max(run.filter((c) => c === '\n').length, 1) / 2);
      else if (cls === 'cjk') tokens += n * 1.2;
      else if (cls === 'emoji') tokens += n * 2;
      i = j;
    }
    return Math.round(tokens);
  }

  function contentKind(text) {
    if (!text) return 'prose';
    const chars = Array.from(text);
    const n = chars.length;
    if (chars.filter((c) => c.codePointAt(0) >= 128).length / n > 0.2) return 'dense';
    const longRuns = (text.match(/[A-Za-z0-9+/=_-]{60,}/g) || []).reduce((s, m) => s + m.length, 0);
    if (longRuns / n > 0.2) return 'dense';
    const visible = chars.filter((c) => !/\s/.test(c));
    const punct = visible.filter((c) => c.codePointAt(0) < 128 && !/[A-Za-z0-9]/.test(c)).length;
    const urls = (text.match(/https?:\/\/\S+/g) || []).reduce((s, m) => s + m.length, 0);
    if ((visible.length && punct / visible.length > 0.10) || urls / n > 0.2) return 'code';
    return 'prose';
  }

  const fmtCtx = (c) => (c >= 1e6 && c % 1e6 === 0 ? `${c / 1e6}M` : c >= 1000 ? `${+(c / 1000).toFixed(3)}k` : String(c));
  const fmtUsd = (x) => (x > 0 && x < 0.0001 ? '<$0.0001' : `$${x.toFixed(4)}`);

  /**
   * Estimate the WHOLE request.
   * parts: { system, tools, history, new_message }
   * opts:  { model, context, budget, attachments: [names], inputPricePerMTok (override) }
   */
  function estimateRequest(parts, opts = {}) {
    const { key, info } = resolveModel(opts.model);
    const newTok = info.newTokenizer;
    const scale = newTok ? TOKENIZER_SCALE : 1;
    const perPart = {};
    let low = 0, high = 0;
    for (const [name, text] of Object.entries(parts)) {
      if (!text) continue;
      const est = estimateTokens(text) * scale;
      const [lo, hi] = RANGES[contentKind(text)];
      perPart[name] = Math.round(est);
      low += est * (1 - lo);
      high += est * (1 + hi);
    }
    if (parts.tools) {
      perPart.tool_use_system_prompt = TOOL_PROMPT_TOKENS.estimate;
      low += TOOL_PROMPT_TOKENS.low;
      high += TOOL_PROMPT_TOKENS.high;
    }
    const total = Object.values(perPart).reduce((s, v) => s + v, 0);
    const ctx = opts.context || info.context || null;
    let inputPrice = opts.inputPricePerMTok ?? null;
    if (inputPrice == null && key) inputPrice = priceFor(info, total).input;
    const attachments = opts.attachments || [];

    const r = {
      label: 'ESTIMATE (pre-send, not actual)',
      model: { id: key, name: key ? info.name : String(opts.model), in_pricing_table: key !== null },
      tokenizer: newTok ? '4.7+ tokenizer: baseline x1.3 applied'
        : newTok === false ? 'pre-4.7 tokenizer: no scaling' : 'unknown tokenizer generation: no scaling applied',
      per_part: perPart,
      estimated_input_tokens: total,
      likely_range: [Math.floor(low), Math.ceil(high)],
      cost_basis: 'uncached input',
      estimated_input_cost_usd: inputPrice != null ? +(total / 1e6 * inputPrice).toFixed(6) : null,
      pricing_source: inputPrice == null ? 'pricing not verified for this model'
        : opts.inputPricePerMTok != null ? 'caller-supplied price' : `${PRICING_SOURCE} (as of ${PRICING_AS_OF})`,
      context_window: ctx,
      context_pct: ctx ? +(100 * total / ctx).toFixed(3) : null,
      attachments_not_estimated: attachments,
      warnings: [],
    };
    const w = r.warnings;
    if (ctx && total > 0.9 * ctx) w.push(`Estimate is ${r.context_pct}% of the ${fmtCtx(ctx)} context window (above 90%).`);
    if (opts.budget && total > opts.budget) w.push(`Estimate (~${total}) is over your budget of ${opts.budget} tokens.`);
    const fixed = total - (perPart.new_message || 0);
    if (perPart.new_message && total && fixed / total > 0.7) {
      w.push(`System, tools, and history are ${Math.round(100 * fixed / total)}% of the request; they drive the size, not the new message.`);
    }
    if (attachments.length) w.push('Attachments are not estimated: ' + attachments.join(', '));
    return r;
  }

  /** One-line display, e.g. "~142 tokens (likely 120–170) · ~$0.0003 input · 0.01% of a 1M context window" */
  function formatEstimate(r) {
    const [lo, hi] = r.likely_range;
    let line = `~${r.estimated_input_tokens} tokens (likely ${lo}–${hi})`;
    if (r.estimated_input_cost_usd == null) line += ' · cost: pricing not verified';
    else {
      const s = fmtUsd(r.estimated_input_cost_usd);
      line += ` · ${s.startsWith('<') ? s : '~' + s} input`;
    }
    if (r.context_pct != null) {
      const pct = r.estimated_input_tokens && r.context_pct < 0.01 ? '<0.01' : r.context_pct.toFixed(2);
      line += ` · ${pct}% of a ${fmtCtx(r.context_window)} context window`;
    } else line += ' · context window: look up for this model';
    return line;
  }

  function formatText(r) {
    const out = [formatEstimate(r), `Model assumed: ${r.model.name} · ${r.cost_basis} · ${r.tokenizer}`];
    const parts = Object.entries(r.per_part);
    if (parts.length > 1) out.push('  ' + parts.map(([k, v]) => `${k}: ~${v}`).join(' · '));
    for (const w of r.warnings) out.push(`Warning: ${w}`);
    out.push('[ESTIMATE — heuristic, not a tokenizer]');
    return out.join('\n');
  }

  /**
   * Live counter for your own page. opts: { model, context, budget, inputPricePerMTok,
   * fixedParts: { system, history, tools }, attachments }
   */
  function attachTokenCounter(textarea, target, opts = {}) {
    const fixed = opts.fixedParts || {};
    let timer;
    const render = () => {
      const r = estimateRequest({ system: fixed.system, tools: fixed.tools, history: fixed.history,
        new_message: textarea.value }, opts);
      target.textContent = formatEstimate(r);
      target.title = [`Model assumed: ${r.model.name} · ${r.cost_basis} · ${r.tokenizer}`, ...r.warnings].join('\n');
      target.style.color = r.warnings.length ? '#c0392b' : '';
      target.dataset.estimatedInputTokens = r.estimated_input_tokens; // compare with actual after send
      return r;
    };
    textarea.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(render, 200); });
    render();
    return { estimateNow: render };
  }

  const api = { MODELS, resolveModel, estimateTokens, contentKind, estimateRequest,
    formatEstimate, formatText, attachTokenCounter };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else Object.assign(root, api);

  // ---- Node CLI ----
  if (typeof require !== 'undefined' && typeof module !== 'undefined' && require.main === module) {
    const fs = require('fs');
    const args = process.argv.slice(2);
    const HELP = `Usage: node estimate_tokens.js [text] [options]
Estimate tokens and input cost for a whole Claude request (no API call).

  --file PATH            new message from a file      --stdin           new message from stdin
  --system TEXT          system prompt                --system-file PATH
  --history TEXT         prior conversation           --history-file PATH
  --tools TEXT           tool definitions (JSON)      --tools-file PATH
  --attachment PATH      image/PDF sent with the request (flagged, not counted); repeatable
  --model NAME           target model (default ${DEFAULT_MODEL})
  --context N            override the context window  --budget N        warn above N tokens
  --json                 print JSON

Output (text):
  ~142 tokens (likely 120–170) · ~$0.0003 input · 0.01% of a 1M context window
  Model assumed: Sonnet 5.5 · uncached input · 4.7+ tokenizer: baseline x1.3 applied
Known models: ${Object.keys(MODELS).join(', ')}`;
    const o = { attachment: [] };
    let text = '';
    for (let i = 0; i < args.length; i++) {
      const a = args[i];
      if (a === '-h' || a === '--help') { console.log(HELP); process.exit(0); }
      else if (a === '--json' || a === '--stdin') o[a.slice(2)] = true;
      else if (a.startsWith('--')) {
        const k = a.slice(2), v = args[++i];
        if (v === undefined) { console.error(`${a} needs a value\n\n${HELP}`); process.exit(2); }
        if (k === 'attachment') o.attachment.push(v); else o[k] = v;
      } else text = a;
    }
    const read = (f) => fs.readFileSync(f, 'utf8');
    const attachments = o.attachment.slice();
    if (o.stdin) text = fs.readFileSync(0, 'utf8');
    else if (o.file) {
      if (/\.(png|jpe?g|gif|webp|bmp|tiff?|pdf|docx?|xlsx?|pptx?|zip)$/i.test(o.file)) attachments.push(o.file);
      else text = read(o.file);
    }
    const r = estimateRequest({
      system: o['system-file'] ? read(o['system-file']) : o.system,
      tools: o['tools-file'] ? read(o['tools-file']) : o.tools,
      history: o['history-file'] ? read(o['history-file']) : o.history,
      new_message: text,
    }, { model: o.model, context: o.context ? +o.context : undefined,
      budget: o.budget ? +o.budget : undefined, attachments });
    console.log(o.json ? JSON.stringify(r, null, 2) : formatText(r));
  }
})(typeof window !== 'undefined' ? window : globalThis);
