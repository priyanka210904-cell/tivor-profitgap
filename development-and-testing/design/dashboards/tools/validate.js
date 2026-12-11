#!/usr/bin/env node
/* ==========================================================================
   Tivor dashboards: spec validator.
   Usage:  node tools/validate.js [spec files…] [--strict] [--quiet]
           (no files = every specs/*.js)
   Checks every spec against design/dashboards/SPEC.md:
   - required fields, known module types, references between parts;
   - sums: money basics, equation strips, waterfalls, stacked totals,
     ranked-bar totals, flows, calendar totals; displays vs values;
   - plans ordered strongest first, ranks 1..n;
   - levers: defaults and scenarios inside min–max, on the step grid;
   - every projection formula parses AND evaluates to a finite number with
     the SAME safe evaluator the browser uses (assets/projection.js);
   - plain words: the banned-word list (05-UI §3.2) on every string;
   - deny list: no real client names ("Sri Durga", "SDAE", "Durga").
   Exit code 1 when any spec has errors (or warnings with --strict).
   ========================================================================== */
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
const P = require(path.join(ROOT, 'assets', 'projection.js'));
const M = require(path.join(ROOT, 'assets', 'modules.js'));
const TYPES = M.TYPES;

const LAYOUTS = ['classic', 'cockpit', 'split', 'story', 'board'];
const TRUSTS = ['full', 'single', 'look', 'unverified'];
const TAGS = ['V', 'D', 'A'];
const STATUSES = ['proved', 'disproved', 'cant_tell'];
const STRENGTH_RANK = { strong: 3, moderate: 2, weak: 1 };
const KINDS = ['software', 'ai_assistant', 'automation', 'hardware', 'sensor', 'connection', 'integration'];
const WIDTHS = ['full', 'half', 'third'];
// C7 #7: no hardware partners. Build-check answers are "Yes, we can build it" (confirmed) or "Not now"; only confirmed solutions reach the client.
const BUILD_OK = ['confirmed'];
// Keys the old partner concept used; none may appear anywhere in a spec.
const PARTNER_KEYS = ['partner', 'partner_note', 'partner_likely', 'partnerNote', 'partnerLikely'];
const GLYPHS = ['ship', 'container', 'ship-container', 'container-ship', 'boat', 'spool', 'thread', 'gear', 'cog', 'boxes', 'box', 'crates',
  'fork-knife', 'fork-and-knife', 'fork', 'knife-fork', 'cutlery', 'bag', 'shopping-bag', 'key', 'bed', 'key-bed', 'bed-key', 'hotel',
  'cross', 'medical-cross', 'stethoscope', 'cross-stethoscope', 'medical', 'clinic', 'briefcase', 'helmet', 'hard-hat', 'hardhat', 'truck', 'lorry',
  'cloud', 'building', 'office'];

// Banned words (05-UI §3.2, the only list, including the rows added after the owner's second request:
// radar, module, dashboard spec, registry, lever, guarantee). Errors: never on a client page.
const BANNED_ERR = /\b(gates?|gated|layers?|testers?|routes?|routing|routed|vendors?|lanes?|recipes?|locators?|schemas?|extractions?|extract(?:s|ed|ing)?|reconciliations?|reconcil(?:e|es|ed|ing)|mcp|task[ -]queues?|workers?|provenance|pipelines?|templates?|parsers?|llms?|agents?|orchestrators?|efm|connectors?|accept anyway|confidence scores?|check layers?|test agents?|radar|modules?|dashboard specs?|registry|registries|levers?|guarantee[ds]?|guaranteeing)\b/i;
const BANNED_ACC = /accuracy\s*%/i;
const BANNED_UPPER = /\b(UNPROVEN|PROVED|NEEDS REVIEW)\b/;
// Warnings: common English words that are banned only in their system sense. A person decides.
const BANNED_WARN = /\b(models?|tasks?|leases?|leased|leasing|freeze|overrides?|hash(?:es)?|G\d{1,2}[ab]?)\b/i;
const DENY = /sri\s*durga|\bsdae\b|durga/i;
const COLOUR = /#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?\b|\brgba?\(|\bhsla?\(/;

// keys whose string values are ids, enums, formulas or links (not shown as words)
const SKIP_KEYS = new Set(['id', 'type', 'status', 'tag', 'kind', 'kinds', 'strength', 'layout', 'trust', 'pattern', 'glyph', 'style', 'format',
  'branch', 'hero', 'order', 'metric', 'width', 'currency', 'locale', 'country', 'url', 'flag', 'icon', 'cta_href', 'playbook', 'fingerprint',
  'per_unit_tag', 'better', 'x_unit', 'y_unit', 'unit', 'zero_label']);

const args = process.argv.slice(2);
const strict = args.includes('--strict');
const quiet = args.includes('--quiet');
let files = args.filter(a => !a.startsWith('--'));
if (!files.length) {
  const dir = path.join(ROOT, 'specs');
  files = fs.existsSync(dir) ? fs.readdirSync(dir).filter(f => f.endsWith('.js')).sort().map(f => path.join(dir, f)) : [];
}

/* ------------------------------------------------------------- helpers */
function isNum(v) { return typeof v === 'number' && isFinite(v); }
function isStr(v) { return typeof v === 'string' && v.trim().length > 0; }
function close(a, b, tol) { return Math.abs(a - b) <= (tol == null ? 1e-6 * Math.max(1, Math.abs(a), Math.abs(b)) : tol); }
function parseDisplay(s) {
  if (isNum(s)) { return { v: s, half: 0 }; }
  if (typeof s !== 'string') { return null; }
  let t = s.trim().replace(/[−–]/g, '-');
  let neg = false;
  if (/^\(.*\)$/.test(t)) { neg = true; t = t.slice(1, -1).trim(); }
  t = t.replace(/^\+\s*/, '');
  if (t.startsWith('-')) { neg = !neg; t = t.slice(1).trim(); }
  t = t.replace(/^(₹|\$|€|£|Rs\.?|INR|USD)\s*/i, '');
  if (t.startsWith('-')) { neg = !neg; t = t.slice(1).trim(); }
  const m = /^(\d[\d,]*(?:\.\d+)?|\.\d+)\s*(Cr|crore|L|lakh|lakhs|K|k|M|mn|B|bn)?\.?$/.exec(t);
  if (!m) { return null; }
  const numStr = m[1].replace(/,/g, '');
  const dec = (numStr.split('.')[1] || '').length;
  const scale = { cr: 1e7, crore: 1e7, l: 1e5, lakh: 1e5, lakhs: 1e5, k: 1e3, m: 1e6, mn: 1e6, b: 1e9, bn: 1e9 }[(m[2] || '').toLowerCase()] || 1;
  return { v: parseFloat(numStr) * scale * (neg ? -1 : 1), half: 0.5 * Math.pow(10, -dec) * scale };
}

class Report {
  constructor(file) { this.file = file; this.errors = []; this.warnings = []; this.info = []; this.checks = 0; }
  ok(cond, msg, level) {
    this.checks++;
    if (!cond) { (level === 'warn' ? this.warnings : this.errors).push(msg); }
    return !!cond;
  }
  err(msg) { this.checks++; this.errors.push(msg); }
  warn(msg) { this.checks++; this.warnings.push(msg); }
  note(msg) { this.info.push(msg); }
}

function proofItems(rep, items, where, required) {
  if (!Array.isArray(items) || !items.length) {
    if (required) { rep.err(where + ': needs at least one proof item'); } else { rep.warn(where + ': no proof items'); }
    return;
  }
  items.forEach((p, i) => {
    rep.ok(p && isStr(String(p.figure == null ? '' : p.figure)), where + '.proof[' + i + ']: needs a figure');
    rep.ok(p && isStr(p.where), where + '.proof[' + i + ']: needs "where" (file · page · line, or the worked-out source)');
    if (p && p.tag != null) { rep.ok(TAGS.includes(String(p.tag).toUpperCase()), where + '.proof[' + i + ']: tag must be V, D or A'); }
  });
}

function ratioCheck(rep, pairs, label, level) {
  const rs = [];
  pairs.forEach(p => {
    if (!isNum(p.v) || p.v === 0 || p.d == null) { return; }
    const pd = parseDisplay(p.d);
    if (!pd) { return; }
    if (pd.v !== 0 && Math.sign(pd.v) !== Math.sign(p.v)) { rep.err(p.where + ': display "' + p.d + '" and value ' + p.v + ' have different signs'); return; }
    rs.push({ r: Math.abs(pd.v / p.v), half: pd.half / Math.abs(p.v), where: p.where, d: p.d, v: p.v });
  });
  rep.checks++;
  if (rs.length < 2) { return; }
  const sorted = rs.map(x => x.r).sort((a, b) => a - b);
  const ref = sorted[Math.floor(sorted.length / 2)];
  rs.forEach(x => {
    const tol = x.half + ref * 0.005 + 1e-9;
    if (Math.abs(x.r - ref) > tol) {
      const msg = x.where + ': display "' + x.d + '" does not match value ' + x.v + ' at the scale the other ' + label + ' use';
      if (level === 'warn') { rep.warn(msg); } else { rep.err(msg); }
    }
  });
}

function eqCheck(rep, terms, where) {
  const t = M.eqTerms({ terms: terms });
  const eqIdx = t.findIndex(x => x.op === '=');
  if (!rep.ok(eqIdx > 0, where + ': needs one "=" term after the others')) { return; }
  rep.ok(t.filter(x => x.op === '=').length === 1, where + ': only one "=" allowed');
  let sum = 0, tol = 0, ok = true;
  for (let i = 0; i < eqIdx; i++) {
    const pd = parseDisplay(t[i].value != null ? t[i].value : t[i].display);
    if (!pd) { rep.warn(where + '.terms[' + i + ']: cannot read "' + t[i].display + '" as a number, so the sum is not checked'); ok = false; break; }
    const op = t[i].op == null ? '+' : String(t[i].op);
    const sign = (op === '-' || op === '−' || op === '–') ? -1 : 1;
    if (i > 0 && !['+', '-', '−', '–'].includes(op)) { rep.err(where + '.terms[' + i + ']: op must be + or −'); ok = false; }
    sum += sign * pd.v;
    tol += pd.half;
  }
  if (!ok) { return; }
  const res = parseDisplay(t[eqIdx].value != null ? t[eqIdx].value : t[eqIdx].display);
  if (!res) { rep.warn(where + ': cannot read the result "' + t[eqIdx].display + '"'); return; }
  tol += res.half + 1e-6;
  rep.ok(Math.abs(sum - res.v) <= tol, where + ': terms add to ' + sum + ' but the result says ' + res.v + ' ("' + t[eqIdx].display + '")');
}

/* ----------------------------------------------------- module data checks */
function checkData(rep, sec, where, spec) {
  const d = sec.data || {};
  const t = sec.type;
  const nums = (arr) => Array.isArray(arr) && arr.every(v => v === null || isNum(v));
  switch (t) {
    case 'kpi_row':
      if (d.kpis) { d.kpis.forEach(id => rep.ok((spec.kpis || []).some(k => k.id === id), where + ': kpi "' + id + '" is not in kpis')); }
      break;
    case 'equation':
      if (rep.ok(Array.isArray(d.terms) && d.terms.length >= 3, where + ': equation needs at least 3 terms')) {
        d.terms.forEach((x, i) => { rep.ok(isStr(x.label) && isStr(x.display), where + '.terms[' + i + ']: needs label and display'); });
        eqCheck(rep, d.terms, where);
      }
      break;
    case 'bars': case 'line': case 'area':
      if (rep.ok(Array.isArray(d.labels) && d.labels.length > 0, where + ': needs labels') && rep.ok(Array.isArray(d.series) && d.series.length > 0, where + ': needs series')) {
        d.series.forEach((s, i) => {
          rep.ok(isStr(s.name) || d.series.length === 1, where + '.series[' + i + ']: needs a name');
          rep.ok(nums(s.values) && s.values.length === d.labels.length, where + '.series[' + i + ']: values must be ' + d.labels.length + ' numbers (one per label)');
          if (t === 'area') { rep.ok((s.values || []).every(v => v == null || v >= 0), where + '.series[' + i + ']: stacked areas cannot go below zero'); }
          if (s.displays) {
            rep.ok(s.displays.length === d.labels.length, where + '.series[' + i + ']: displays must match labels');
            ratioCheck(rep, (s.values || []).map((v, j) => ({ v, d: s.displays[j], where: where + '.series[' + i + '].displays[' + j + ']' })), 'bar labels', 'warn');
          }
        });
        if (d.target) { rep.ok(isNum(d.target.value), where + ': target.value must be a number'); }
      }
      break;
    case 'stacked_bar': {
      const cats = d.categories || [], b = d.buckets || [], v = d.values || [];
      rep.ok(cats.length > 0 && b.length > 0, where + ': needs categories and buckets');
      if (rep.ok(v.length === cats.length, where + ': values needs one row per category')) {
        v.forEach((row, i) => rep.ok(nums(row) && row.length === b.length, where + '.values[' + i + ']: needs ' + b.length + ' numbers (one per bucket)'));
        const sums = v.map(row => (row || []).reduce((a, x) => a + (x || 0), 0));
        if (Array.isArray(d.totals)) {
          d.totals.forEach((tt, i) => {
            const tv = isNum(tt) ? tt : (parseDisplay(tt) || {}).v;
            if (isNum(tt)) { rep.ok(close(sums[i], tv), where + '.totals[' + i + ']: buckets add to ' + sums[i] + ' but the total says ' + tv); }
          });
        }
        if (Array.isArray(d.totals_display) && Array.isArray(d.totals)) {
          ratioCheck(rep, d.totals.map((tt, i) => ({ v: isNum(tt) ? tt : null, d: d.totals_display[i], where: where + '.totals_display[' + i + ']' })).concat(
            d.total && isNum(d.total.value) && d.total.display ? [{ v: d.total.value, d: d.total.display, where: where + '.total.display' }] : []), 'totals');
        }
        if (d.total && isNum(d.total.value)) {
          const all = sums.reduce((a, x) => a + x, 0);
          rep.ok(close(all, d.total.value), where + '.total: rows add to ' + all + ' but the total says ' + d.total.value);
        }
      }
      break;
    }
    case 'waterfall': {
      const steps = d.steps || [];
      if (!rep.ok(steps.length >= 3, where + ': a bridge needs at least 3 steps')) { break; }
      rep.ok(steps[0].kind === 'start', where + ': the first step must be kind "start"');
      rep.ok(steps[steps.length - 1].kind === 'end', where + ': the last step must be kind "end"');
      let run = 0;
      steps.forEach((s, i) => {
        const w = where + '.steps[' + i + ']';
        rep.ok(['start', 'up', 'down', 'end'].includes(s.kind), w + ': kind must be start, up, down or end');
        rep.ok(isNum(s.value), w + ': value must be a number');
        rep.ok(isStr(s.label), w + ': needs a label');
        const v = s.value || 0;
        if (s.kind === 'start') { run = v; }
        else if (s.kind === 'up') { if (v < 0) { rep.warn(w + ': an "up" step has a negative value; it is drawn as an increase of ' + Math.abs(v)); } run += Math.abs(v); }
        else if (s.kind === 'down') { if (v > 0 && /^\s*\+/.test(String(s.display || ''))) { rep.err(w + ': a "down" step shows a plus sign'); } run -= Math.abs(v); }
        else if (s.kind === 'end') { rep.ok(close(run, v, 1e-6 * Math.max(1, Math.abs(v)) + 1e-9), w + ': steps add to ' + Math.round(run * 1e6) / 1e6 + ' but this bar says ' + v); run = v; }
      });
      ratioCheck(rep, steps.map((s, i) => ({ v: s.kind === 'down' ? -Math.abs(s.value) : (s.kind === 'up' ? Math.abs(s.value) : s.value), d: s.display, where: where + '.steps[' + i + '].display' })), 'step labels');
      break;
    }
    case 'hbars': {
      const rows = d.rows || [];
      if (!rep.ok(rows.length > 0, where + ': needs rows')) { break; }
      rows.forEach((r, i) => { rep.ok(isStr(r.label) && isNum(r.value), where + '.rows[' + i + ']: needs label and a number value'); rep.ok(isStr(r.display), where + '.rows[' + i + ']: needs a display string', 'warn'); });
      const sum = rows.reduce((a, r) => a + (r.value || 0), 0);
      if (d.total && isNum(d.total.value)) { rep.ok(close(sum, d.total.value), where + '.total: rows add to ' + sum + ' but the total says ' + d.total.value); }
      ratioCheck(rep, rows.map((r, i) => ({ v: r.value, d: r.display, where: where + '.rows[' + i + '].display' })).concat(
        d.total && isNum(d.total.value) ? [{ v: d.total.value, d: d.total.display, where: where + '.total.display' }] : []), 'row labels');
      break;
    }
    case 'heatmap': {
      if (d.calendar) {
        const months = d.months && d.months.length ? d.months : [{ values: d.values }];
        let total = 0;
        months.forEach((mo, mi) => {
          const vals = mo.values || [];
          rep.ok(vals.length > 0, where + '.months[' + mi + ']: calendar needs week rows');
          vals.forEach((row, ri) => rep.ok(nums(row) && row.length === ((mo.cols || d.cols || []).length || 7), where + ' calendar week ' + (ri + 1) + ': needs 7 cells (null outside the month)'));
          vals.forEach(row => (row || []).forEach(x => { if (isNum(x)) { total += x; } }));
          let days = 0; vals.forEach(row => (row || []).forEach(x => { if (x !== null && x !== undefined) { days++; } }));
          rep.ok(days >= 28 && days <= 31, where + ': a month calendar should have 28–31 day cells, found ' + days, 'warn');
        });
        if (d.total && isNum(d.total.value)) { rep.ok(close(Math.round(total * 1e6) / 1e6, d.total.value), where + '.total: days add to ' + Math.round(total * 1e6) / 1e6 + ' but the total says ' + d.total.value); }
        if (d.total && isNum(d.total.value) && d.total.display) { rep.checks++; }
      } else {
        const rows = d.rows || [], cols = d.cols || [], v = d.values || [];
        rep.ok(rows.length > 0 && cols.length > 0, where + ': needs rows and cols');
        rep.ok(v.length === rows.length && v.every(r => nums(r) && r.length === cols.length), where + ': values must be ' + rows.length + ' rows × ' + cols.length + ' numbers');
      }
      break;
    }
    case 'cohort': {
      const co = d.cohorts || [], pe = d.periods || [], v = d.values || [];
      rep.ok(co.length > 0 && pe.length > 0, where + ': needs cohorts and periods');
      if (rep.ok(v.length === co.length, where + ': values needs one row per cohort')) {
        v.forEach((row, i) => {
          rep.ok(nums(row) && row.length <= pe.length, where + '.values[' + i + ']: up to ' + pe.length + ' numbers or nulls');
          let seenNull = false, bad = false;
          (row || []).forEach(x => { if (x == null) { seenNull = true; } else if (seenNull) { bad = true; } });
          rep.ok(!bad, where + '.values[' + i + ']: blanks (null) can only come at the end of a row', 'warn');
        });
      }
      break;
    }
    case 'quadrant':
      rep.ok(Array.isArray(d.quadrants) && d.quadrants.length === 4, where + ': quadrants needs 4 labels (TL, TR, BL, BR)');
      rep.ok(isNum(d.x_split) && isNum(d.y_split), where + ': x_split and y_split must be numbers');
      rep.ok(Array.isArray(d.points) && d.points.length > 0 && d.points.every(p => isStr(p.label) && isNum(p.x) && isNum(p.y)), where + ': points need label, x and y');
      rep.ok(isStr(d.x_label) && isStr(d.y_label), where + ': needs x_label and y_label');
      break;
    case 'scatter':
      rep.ok(Array.isArray(d.points) && d.points.length > 0 && d.points.every(p => isStr(p.label) && isNum(p.x) && isNum(p.y)), where + ': points need label, x and y');
      rep.ok(isStr(d.x_label) && isStr(d.y_label), where + ': needs x_label and y_label');
      if (d.line) { rep.ok(Array.isArray(d.line.from) && d.line.from.length === 2 && d.line.from.every(isNum) && Array.isArray(d.line.to) && d.line.to.length === 2 && d.line.to.every(isNum), where + '.line: from and to must be [x, y] numbers'); }
      break;
    case 'bullet':
      rep.ok(Array.isArray(d.rows) && d.rows.length > 0, where + ': needs rows');
      (d.rows || []).forEach((r, i) => {
        const w = where + '.rows[' + i + ']';
        rep.ok(isStr(r.label) && isNum(r.actual) && isNum(r.target), w + ': needs label, actual and target numbers');
        if (isNum(r.max)) { rep.ok(r.actual <= r.max && r.target <= r.max, w + ': actual and target must be within max', 'warn'); }
        rep.ok(isStr(r.display), w + ': needs a display string', 'warn');
      });
      break;
    case 'timeline': {
      const n = (d.axis || []).length;
      rep.ok(n > 0, where + ': needs axis labels');
      rep.ok(Array.isArray(d.items) && d.items.length > 0, where + ': needs items');
      (d.items || []).forEach((it, i) => {
        rep.ok(isStr(it.label), where + '.items[' + i + ']: needs a label');
        (it.segments || []).forEach((s, j) => {
          const w = where + '.items[' + i + '].segments[' + j + ']';
          rep.ok(isNum(s.from) && isNum(s.to) && s.from < s.to, w + ': from must be less than to');
          rep.ok(s.from >= 0 && s.to <= n, w + ': from/to must be within 0–' + n + ' (axis positions)');
          if (s.style) { rep.ok(['solid', 'hatched', 'hatch', 'outline', 'neg'].includes(s.style), w + ': style must be solid, hatched or outline'); }
        });
      });
      break;
    }
    case 'flow': {
      const src = d.sources || [], snk = d.sinks || [];
      rep.ok(src.length > 0 && snk.length > 0, where + ': needs sources and sinks');
      const a = src.reduce((x, s) => x + (s.value || 0), 0), b = snk.reduce((x, s) => x + (s.value || 0), 0);
      rep.ok(src.concat(snk).every(s => isStr(s.label) && isNum(s.value) && s.value >= 0), where + ': every source and sink needs a label and a value ≥ 0');
      rep.ok(close(a, b), where + ': sources add to ' + Math.round(a * 1e6) / 1e6 + ' but sinks add to ' + Math.round(b * 1e6) / 1e6);
      snk.forEach((s, i) => { if (s.kind) { rep.ok(['keep', 'lose'].includes(s.kind), where + '.sinks[' + i + ']: kind must be keep or lose'); } });
      ratioCheck(rep, src.concat(snk).map((s, i) => ({ v: s.value, d: s.display, where: where + (i < src.length ? '.sources[' + i + ']' : '.sinks[' + (i - src.length) + ']') + '.display' })), 'flow labels');
      break;
    }
    case 'small_multiples': {
      const items = d.items || [];
      rep.ok(items.length >= 6 && items.length <= 12, where + ': small multiples work best with 6–12 items (found ' + items.length + ')', 'warn');
      items.forEach((it, i) => {
        rep.ok(isStr(it.label) && nums(it.values) && it.values.length >= 2, where + '.items[' + i + ']: needs a label and at least 2 numbers');
        if (it.flag != null) { rep.ok(['▲', '▼'].includes(it.flag), where + '.items[' + i + ']: flag must be ▲ or ▼'); }
      });
      break;
    }
    case 'cards':
      rep.ok(Array.isArray(d.items) && d.items.length > 0, where + ': needs items');
      (d.items || []).forEach((it, i) => {
        rep.ok(isStr(it.title), where + '.items[' + i + ']: needs a title');
        ['a', 'b'].forEach(k => { const p = it.progress && it.progress[k]; if (p) { rep.ok(isNum(p.pct) && p.pct >= 0 && p.pct <= 100, where + '.items[' + i + '].progress.' + k + ': pct must be 0–100'); } });
        if (it.flag) { rep.ok(['!', '✓'].includes(it.flag.icon), where + '.items[' + i + '].flag: icon must be ! or ✓'); }
      });
      break;
    case 'funnel': {
      const st = d.stages || [];
      rep.ok(st.length >= 2 && st.every(s => isStr(s.label) && isNum(s.value)), where + ': needs at least 2 stages with label and value');
      for (let i = 1; i < st.length; i++) { rep.ok(st[i].value <= st[i - 1].value, where + '.stages[' + i + ']: a funnel stage should not be bigger than the one before', 'warn'); }
      ratioCheck(rep, st.map((s, i) => ({ v: s.value, d: s.display, where: where + '.stages[' + i + '].display' })), 'stage labels', 'warn');
      break;
    }
    case 'ladder':
      rep.ok(Array.isArray(d.rows) && d.rows.length >= 2, where + ': needs at least 2 rows');
      (d.rows || []).forEach((r, i) => {
        rep.ok(isStr(r.label) && isStr(r.display) && isNum(r.pct), where + '.rows[' + i + ']: needs label, display and pct');
        if (r.negative === false && isNum(r.pct)) { rep.ok(r.pct >= 0, where + '.rows[' + i + ']: pct is below zero but negative is false', 'warn'); }
      });
      break;
    case 'table': {
      const cols = d.columns || [], rows = d.rows || [];
      rep.ok(cols.length > 0, where + ': needs columns');
      rep.ok(rows.length > 0 && rows.length <= 8, where + ': a table shows 1–8 rows (found ' + rows.length + ')');
      rows.forEach((r, i) => rep.ok(Array.isArray(r) && r.length === cols.length, where + '.rows[' + i + ']: needs ' + cols.length + ' cells'));
      if (d.total) { rep.ok(d.total.length === cols.length, where + '.total: needs ' + cols.length + ' cells'); }
      break;
    }
    case 'finding':
      rep.ok(isStr(d.headline), where + ': a finding needs a headline');
      break;
    default: break;
  }
}

/* --------------------------------------------------------- solution checks */
function checkSolution(rep, id, sol, spec) {
  const w = 'solutions.' + id;
  rep.ok(isStr(sol.name), w + ': needs a name');
  rep.ok(isStr(sol.problem), w + ': needs the problem it solves');
  // Not abrupt: the block 7 tab names the problem, never the product (the name waits for part 4).
  rep.ok(isStr(sol.tab) && sol.tab.length <= 40, w + '.tab: needs a short problem phrase (40 characters at most) for the block 7 tab');
  if (isStr(sol.tab) && isStr(sol.name)) { rep.ok(sol.tab.trim().toLowerCase() !== sol.name.trim().toLowerCase(), w + '.tab: the tab must name the problem, not the product'); }
  // CHANGE-SPEC D: a recommendation with proof: Why and Proof (part 1), strength, and what would change our mind.
  rep.ok(STRENGTH_RANK[sol.strength] != null, w + '.strength: must be strong, moderate or weak (CHANGE-SPEC D)');
  rep.ok(isStr(sol.change_mind), w + '.change_mind: needs "what would change our mind" (CHANGE-SPEC D)');
  rep.ok(Array.isArray(sol.kinds) && sol.kinds.length > 0 && sol.kinds.every(k => KINDS.includes(k)), w + ': kinds must use ' + KINDS.join(', '));
  const why = sol.why_it_keeps_happening || {};
  rep.ok(isStr(why.text), w + '.why_it_keeps_happening: needs text (part 1)');
  proofItems(rep, why.proof, w + '.why_it_keeps_happening', true);
  const cow = sol.cost_of_waiting || {};
  rep.ok(isStr(cow.text) && isStr(String(cow.figure || '')) && isStr(cow.basis), w + '.cost_of_waiting: needs text, figure and basis (part 2)');
  rep.ok(String(cow.tag || 'D').toUpperCase() === 'D', w + '.cost_of_waiting: tag should be D (worked out from the verified baseline)', 'warn');
  const ws = sol.without_software || [];
  rep.ok(ws.length >= 1, w + '.without_software: needs 2–3 manual steps (part 3)');
  rep.ok(ws.length >= 2 && ws.length <= 3, w + '.without_software: 2–3 steps expected (found ' + ws.length + ')', 'warn');
  const wd = sol.what_it_does || [];
  rep.ok(wd.length >= 1, w + '.what_it_does: needs 3–5 bullets (part 4)');
  rep.ok(wd.length >= 3 && wd.length <= 5, w + '.what_it_does: 3–5 bullets expected (found ' + wd.length + ')', 'warn');
  rep.ok(isStr(sol.before) && isStr(sol.after), w + ': needs before and after (part 4)');
  // C7 #2 and #4: the next step is always the one-click "Request a quote" button; a spec may not set other button text or a link.
  if (sol.cta != null) { rep.ok(sol.cta === 'Request a quote', w + '.cta: the only next-step button is "Request a quote" (C7 #4); found "' + sol.cta + '"'); }
  rep.ok(sol.cta_href == null, w + '.cta_href: the quote request is one click, not a link the owner sets (C7 #4)');
  rep.ok(isStr(sol.fair_note), w + ': fair_note missing; the page uses the standard fair note', 'warn');

  const b = sol.build || {};
  rep.ok(BUILD_OK.includes(b.status), w + '.build.status: must be confirmed to show (C7 #7: no partner status)');
  rep.ok(isStr(b.confirmed_by) && isStr(b.confirmed_on), w + '.build: needs confirmed_by and confirmed_on');
  rep.ok(isNum(b.cost_low) && isNum(b.cost_high) && b.cost_low > 0 && b.cost_low <= b.cost_high, w + '.build: cost_low and cost_high must be numbers with low ≤ high');
  rep.ok(isNum(b.running_monthly) && b.running_monthly >= 0, w + '.build: running_monthly must be a number ≥ 0');
  rep.ok(isStr(b.cost_display), w + '.build: needs cost_display');
  rep.ok(isStr(b.weeks), w + '.build: needs weeks (time to go live)');
  rep.ok(Array.isArray(b.includes) && b.includes.length > 0, w + '.build: needs what is included', 'warn');
  PARTNER_KEYS.forEach(k => rep.ok(!(k in b) && !(k in sol), w + ': "' + k + '" is not allowed; Tivor supplies and fits its own hardware (C7 #7)'));
  rep.ok(!/\bpartner\b/i.test(sol.fair_note || '') && !(b.includes || []).some(x => /\bpartner\b/i.test(x)), w + ': no hardware partner may be mentioned (C7 #7); say "supplied and fitted by Tivor"');
  // C7 #2: cost_low, cost_high, cost_display, running_monthly and the payback output are internal (builder card, sign-off).
  // The engine draws them only in ?view=internal; the served client spec omits them (SPEC §4 part 6).
  // Go-live (10-TIVOR-SOLUTIONS §5.6): months = ceiling(weeks × 12 ÷ 52); never faster than the quickest build.
  const wk = String(b.weeks || '').match(/(\d+)\s*[–-]\s*(\d+)\s*weeks/);
  const mlv = ((sol.projection || {}).levers || []).find(lv => lv.id === 'months');
  if (wk && mlv) {
    const lo = Math.ceil(Number(wk[1]) * 12 / 52), hi = Math.ceil(Number(wk[2]) * 12 / 52);
    const scn = (sol.projection || {}).scenarios || {};
    rep.ok(mlv.min >= lo, w + '.projection months slider starts at ' + mlv.min + ', faster than the quickest build (' + wk[1] + ' weeks = ' + lo + ' months)');
    rep.ok(mlv.max === Math.min(hi + 3, 12), w + '.projection months slider should end at ' + Math.min(hi + 3, 12) + ' (§5.6)', 'warn');
    [['ambitious', lo], ['expected', hi], ['cautious', Math.min(hi + 1, 12)]].forEach(([k, want]) => {
      if (scn[k] && 'months' in scn[k]) { rep.ok(scn[k].months === want, w + '.projection.scenarios.' + k + '.months is ' + scn[k].months + '; §5.6 gives ' + want + ' for ' + wk[1] + '–' + wk[2] + ' weeks'); }
    });
  } else if (mlv) { rep.warn(w + '.build.weeks "' + b.weeks + '" could not be read to check the go-live months'); }
  if (isStr(b.cost_display) && isNum(b.cost_low) && isNum(b.cost_high)) {
    const toks = b.cost_display.match(/[₹$€£]?\s?\d[\d,]*(?:\.\d+)?\s*(?:Cr|crore|L|lakh|K|M|mn)?\b/g) || [];
    const lo = parseDisplay((toks[0] || '').trim()), hi = parseDisplay((toks[1] || toks[0] || '').trim());
    if (lo && hi) {
      rep.ok(Math.abs(lo.v - b.cost_low) <= lo.half + 1e-6 && Math.abs(hi.v - b.cost_high) <= hi.half + 1e-6, w + '.build.cost_display "' + b.cost_display + '" does not match cost_low ' + b.cost_low + ' and cost_high ' + b.cost_high);
    } else { rep.warn(w + '.build.cost_display "' + b.cost_display + '" could not be read to compare with cost_low/cost_high'); }
  }
  if (isStr(b.running_display) && isNum(b.running_monthly)) {
    const rd = parseDisplay(b.running_display.split(/\s+a\s+month|\s*\/\s*month|\s+per\s+month/i)[0]);
    if (rd) { rep.ok(Math.abs(rd.v - b.running_monthly) <= rd.half + 1e-6, w + '.build.running_display "' + b.running_display + '" does not match running_monthly ' + b.running_monthly); }
  }

  const pj = sol.projection;
  if (!rep.ok(pj && typeof pj === 'object', w + ': needs a projection (part 5)')) { return; }
  const pw = w + '.projection';
  const base = pj.baseline || {};
  rep.ok(Object.keys(base).length > 0, pw + '.baseline: needs at least one verified figure');
  Object.keys(base).forEach(k => {
    const x = base[k] || {};
    rep.ok(isStr(x.label) && isNum(x.value) && isStr(x.display), pw + '.baseline.' + k + ': needs label, a number value and display');
    rep.ok(TAGS.includes(String(x.tag).toUpperCase()), pw + '.baseline.' + k + ': tag must be V, D or A');
    rep.ok(String(x.tag).toUpperCase() !== 'A', pw + '.baseline.' + k + ': SPEC §4 says baseline figures carry V or D. This one is tagged A, so the page lists it under "What this assumes", not "Your verified numbers". Better: make it a lever with a source, or write the constant into the formula and list it in assumptions', 'warn');
  });
  const levers = pj.levers || [];
  rep.ok(levers.length > 0, pw + '.levers: needs at least one lever');
  const seen = new Set();
  levers.forEach((lv, i) => {
    const lw = pw + '.levers[' + i + '] (' + lv.id + ')';
    rep.ok(isStr(lv.id) && !seen.has(lv.id), lw + ': needs a unique id');
    seen.add(lv.id);
    rep.ok(isStr(lv.label), lw + ': needs a label');
    rep.ok(isNum(lv.min) && isNum(lv.max) && lv.min < lv.max, lw + ': min must be less than max');
    rep.ok(isNum(lv.step) && lv.step > 0, lw + ': step must be > 0');
    rep.ok(isNum(lv.default) && lv.default >= lv.min && lv.default <= lv.max, lw + ': default ' + lv.default + ' is outside ' + lv.min + '–' + lv.max);
    if (isNum(lv.default) && isNum(lv.step) && isNum(lv.min)) { rep.ok(close(P.clampSnap(lv.default, lv), lv.default, 1e-9), lw + ': default ' + lv.default + ' is not on the step grid (would snap to ' + P.clampSnap(lv.default, lv) + ')', 'warn'); }
    rep.ok(isStr(lv.source), lw + ': SPEC §4 honesty rule: every lever carries A plus a source (for example "Tivor engineering estimate" or "Your choice")', 'warn');
    rep.ok(isStr(lv.unit), lw + ': needs a unit', 'warn');
  });
  const sc = pj.scenarios || {};
  ['cautious', 'expected', 'ambitious'].forEach(k => {
    if (!rep.ok(sc[k] && typeof sc[k] === 'object', pw + '.scenarios.' + k + ': missing')) { return; }
    levers.forEach(lv => {
      if (!(lv.id in sc[k])) { rep.warn(pw + '.scenarios.' + k + ': no value for lever "' + lv.id + '" (uses the default)'); return; }
      const v = sc[k][lv.id];
      rep.ok(isNum(v) && v >= lv.min && v <= lv.max, pw + '.scenarios.' + k + '.' + lv.id + ': ' + v + ' is outside ' + lv.min + '–' + lv.max);
      if (isNum(v)) { rep.ok(close(P.clampSnap(v, lv), v, 1e-9), pw + '.scenarios.' + k + '.' + lv.id + ': ' + v + ' is not on the step grid', 'warn'); }
    });
    Object.keys(sc[k]).forEach(key => rep.ok(levers.some(lv => lv.id === key), pw + '.scenarios.' + k + ': "' + key + '" is not a lever'));
  });
  if (sc.expected) { levers.forEach(lv => { if (lv.id in sc.expected) { rep.ok(sc.expected[lv.id] === lv.default, pw + '.scenarios.expected.' + lv.id + ' (' + sc.expected[lv.id] + ') differs from the lever default (' + lv.default + '); the page opens on Expected', 'warn'); } }); }

  // outputs: parse, refs, order
  const outs = pj.outputs || [];
  const outIds = [];
  const knownO = new Set();
  const buildNums = new Set(Object.keys(b).filter(k => isNum(b[k])));
  function checkFormula(src, where) {
    let ast;
    try { ast = P.parse(src); } catch (e) { rep.err(where + ': formula does not parse: ' + e.message); return false; }
    rep.checks++;
    let ok = true;
    P.refs(ast).forEach(r => {
      let good = true;
      if (r.ns === 'b') { good = r.name in base; }
      else if (r.ns === 'l') { good = levers.some(lv => lv.id === r.name); }
      else if (r.ns === 'o') { good = knownO.has(r.name); }
      else if (r.ns === 'build') { good = buildNums.has(r.name); }
      if (!rep.ok(good, where + ': "' + r.text + '" is not defined' + (r.ns === 'o' ? ' by an earlier output' : r.ns === 'build' ? ' as a number in build' : ''))) { ok = false; }
    });
    return ok;
  }
  const ids = outs.map(o => o.id);
  ['gain', 'payback'].forEach(k => rep.ok(ids.includes(k), pw + '.outputs: needs an output with id "' + k + '"'));
  ['revenue', 'hours', 'people'].forEach(k => rep.ok(ids.includes(k), pw + '.outputs: SPEC lists an output "' + k + '"', 'warn'));
  rep.ok(outs.some(o => o.before != null && o.after != null), pw + '.outputs: needs a before → after output for the problem metric');
  let formulasOk = true;
  outs.forEach((o, i) => {
    const ow = pw + '.outputs[' + i + '] (' + o.id + ')';
    rep.ok(isStr(o.id) && !outIds.includes(o.id), ow + ': needs a unique id');
    outIds.push(o.id);
    rep.ok(isStr(o.label), ow + ': needs a label');
    rep.ok(P.FORMATS.includes(o.format || 'number'), ow + ': format must be one of ' + P.FORMATS.join(', '));
    if (o.before != null || o.after != null) {
      if (!checkFormula(o.before, ow + '.before')) { formulasOk = false; }
      if (!checkFormula(o.after, ow + '.after')) { formulasOk = false; }
      knownO.add(o.id + '_before');
    } else if (!checkFormula(o.formula, ow + '.formula')) { formulasOk = false; }
    knownO.add(o.id);
    if (o.id === 'people') { rep.ok(/redeploy or reduce/i.test(o.note || ''), ow + ': note should say "Redeploy or reduce: your choice"', 'warn'); }
  });
  const c = pj.curve || {};
  rep.ok(Number.isInteger(c.months) && c.months >= 1 && c.months <= 60, pw + '.curve.months: whole number 1–60 (SPEC: 24)');
  ['monthly_gain', 'golive', 'build_cost', 'running_monthly'].forEach(k => {
    if (!rep.ok(c[k] != null, pw + '.curve.' + k + ': missing')) { formulasOk = false; return; }
    if (!checkFormula(c[k], pw + '.curve.' + k)) { formulasOk = false; }
  });
  rep.ok(Array.isArray(pj.assumptions) && pj.assumptions.length > 0, pw + '.assumptions: list every assumption');
  (pj.assumptions || []).forEach((a, i) => rep.ok(isStr(a.source), pw + '.assumptions[' + i + ']: give a source', 'warn'));
  rep.ok(/^Projection, not a promise\./.test(pj.note || ''), pw + '.note: must start "Projection, not a promise."');

  // evaluate at defaults and every scenario with the SAME evaluator as the page
  if (formulasOk) {
    const runs = [['defaults', null], ['cautious', 'cautious'], ['expected', 'expected'], ['ambitious', 'ambitious']];
    runs.forEach(([name, key]) => {
      const vals = key ? P.leverValuesFor(pj, key) : null;
      const res = P.compute(pj, vals, b);
      res.outputs.forEach(o => {
        rep.ok(!o.error, pw + ' [' + name + '] output "' + o.id + '": ' + (o.error || ''));
        if (!o.error) {
          if (o.before != null) { rep.ok(isFinite(o.before) && isFinite(o.after), pw + ' [' + name + '] output "' + o.id + '" is not finite'); }
          else { rep.ok(isFinite(o.value), pw + ' [' + name + '] output "' + o.id + '" is not finite'); }
        }
      });
      rep.ok(!res.curve.error, pw + ' [' + name + '] curve: ' + (res.curve.error || ''));
      if (!res.curve.error) {
        rep.ok(res.curve.golive >= 0, pw + ' [' + name + '] curve: go-live month must be ≥ 0');
        rep.ok(res.curve.cost.mid > 0, pw + ' [' + name + '] curve: build cost must be > 0');
        rep.ok(res.curve.mid.every(isFinite), pw + ' [' + name + '] curve: values must be finite');
        // the payback output and the curve must agree (the curve's break-even month = payback rounded up)
        const pbo = res.outputs.find(o => o.id === 'payback');
        if (pbo && isFinite(pbo.value) && pbo.value > 0) {
          const be = res.curve.breakeven.mid;
          if (be) { rep.ok(Math.ceil(pbo.value - 1e-9) === be, pw + ' [' + name + '] payback ' + pbo.value.toFixed(2) + ' months does not match the curve, which breaks even in month ' + be); }
          else { rep.ok(pbo.value > res.curve.months, pw + ' [' + name + '] payback ' + pbo.value.toFixed(2) + ' months, but the curve never breaks even within ' + res.curve.months + ' months'); }
        }
        // no benefit before go-live (SPEC §4 curve rule)
        const gl = Math.round(res.curve.golive);
        rep.ok(res.curve.mid.slice(0, gl + 1).every(v => close(v, res.curve.mid[0], 1e-6)), pw + ' [' + name + '] curve gains money before go-live (month ' + gl + ')');
        if (name === 'expected') {
          const g = res.outputs.find(o => o.id === 'gain');
          const pb = res.outputs.find(o => o.id === 'payback');
          rep.note(id + ' expected: gain ' + (g ? P.format(g.value, 'money', spec.client || {}) : '?') + ' a year, payback ' + (pb ? P.format(pb.value, 'months') : '?') +
            ', break-even ' + (res.curve.breakeven.mid ? 'month ' + res.curve.breakeven.mid : 'not within ' + res.curve.months + ' months'));
        }
      }
    });
  }
}

/* ------------------------------------------------------- banned words */
function scanStrings(rep, obj, p, ctx) {
  if (obj == null) { return; }
  if (typeof obj === 'string') {
    const key = ctx.key;
    if (SKIP_KEYS.has(key)) { return; }
    if (/\.projection\.outputs\[\d+\]$/.test(ctx.parent) && ['before', 'after', 'formula'].includes(key)) { return; }
    if (/\.projection\.curve$/.test(ctx.parent)) { return; }
    if (/\.module_branches$/.test(ctx.parent)) { return; } // values are branch ids, not words
    if (/^questions\[\d+\]$/.test(ctx.parent) && (key === 'kpis' || key === 'solutions' || key === 'order')) { return; }
    if (/\.(kpis|solutions|order|only_if_ids)$/.test(p.replace(/\[\d+\]$/, '')) && /^questions\[\d+\]\.(kpis|solutions|order)\[\d+\]$/.test(p)) { return; }
    if (/^sections\.[^.]+\.data\.kpis\[\d+\]$/.test(p)) { return; }
    const quoted = /^research\.sources\[\d+\]\.title$/.test(p);
    rep.checks++;
    let m = obj.match(BANNED_ERR) || obj.match(BANNED_ACC);
    if (m) { (quoted ? rep.warnings : rep.errors).push(p + ': banned word "' + m[0] + '" in "' + obj.slice(0, 90) + (obj.length > 90 ? '…' : '') + '"' + (quoted ? ' (quoted source title; check it is not shown as our words)' : '')); }
    m = obj.match(BANNED_UPPER);
    if (m) { rep.errors.push(p + ': system word "' + m[0] + '" (use the plain trust labels)'); }
    m = obj.match(BANNED_WARN);
    if (m) { rep.warnings.push(p + ': "' + m[0] + '" is banned in its system sense (05-UI §3.2); check the meaning in "' + obj.slice(0, 80) + (obj.length > 80 ? '…' : '') + '"'); }
    if (COLOUR.test(obj)) { rep.warnings.push(p + ': looks like a colour value; dashboards are monochrome and specs carry no colours'); }
    return;
  }
  if (Array.isArray(obj)) { obj.forEach((v, i) => scanStrings(rep, v, p + '[' + i + ']', { key: ctx.key, parent: p })); return; }
  if (typeof obj === 'object') { Object.keys(obj).forEach(k => scanStrings(rep, obj[k], p ? p + '.' + k : k, { key: k, parent: p })); }
}

/* ------------------------------------------------------------ the spec */
function checkSpec(rep, spec, file, code) {
  const base = path.basename(file, '.js');
  rep.ok(isStr(spec.id), 'id: missing');
  rep.ok(spec.id === base, 'id "' + spec.id + '" must match the file name "' + base + '"');
  rep.ok(isStr(spec.label), 'label: missing');
  const c = spec.client || {};
  rep.ok(isStr(c.name), 'client.name: missing');
  rep.ok(isStr(c.country), 'client.country: missing');
  rep.ok(/^[A-Z]{3}$/.test(c.currency || ''), 'client.currency: use a 3-letter code such as INR or USD');
  rep.ok(isStr(c.locale), 'client.locale: missing (en-IN for India, en-US for the US)', 'warn');
  if (c.currency === 'INR') { rep.ok(c.locale === 'en-IN', 'client.locale: INR clients use en-IN (lakh grouping)', 'warn'); }
  const per = spec.period || {};
  rep.ok(isStr(per.current), 'period.current: missing');
  rep.ok(Array.isArray(per.options) && per.options.includes(per.current), 'period.options must include period.current');
  rep.ok(TRUSTS.includes(spec.trust), 'trust: must be one of ' + TRUSTS.join(', '));
  rep.ok(LAYOUTS.includes(spec.layout), 'layout: must be one of ' + LAYOUTS.join(', '));
  const mo = spec.motif || {};
  rep.ok(isStr(mo.pattern), 'motif.pattern: missing');
  if (isStr(mo.pattern)) { const k = String(mo.pattern).toLowerCase().trim().replace(/[\s_]+/g, '-'); rep.ok(M.motifName(mo.pattern) !== 'hatch' || /hatch|diag/.test(k), 'motif.pattern "' + mo.pattern + '" is not a known pattern; it will draw as diagonal hatch', 'warn'); }
  rep.ok(isStr(mo.glyph) && GLYPHS.includes(String(mo.glyph).toLowerCase().replace(/[\s_&]+/g, '-').replace(/-+/g, '-')), 'motif.glyph "' + mo.glyph + '" is not a known glyph; it will draw as a building', 'warn');

  // kpis
  const kpis = spec.kpis || [];
  rep.ok(kpis.length >= 4, 'kpis: needs at least 4 key numbers');
  const kIds = new Set();
  kpis.forEach((k, i) => {
    const w = 'kpis[' + i + '] (' + k.id + ')';
    rep.ok(isStr(k.id) && !kIds.has(k.id), w + ': needs a unique id');
    kIds.add(k.id);
    rep.ok(isStr(k.label) && isStr(String(k.value == null ? '' : k.value)), w + ': needs label and value');
    rep.ok(TAGS.includes(k.tag), w + ': tag must be V, D or A');
    rep.ok(isStr(k.definition), w + ': needs a definition line');
  });

  // money basics
  const b = spec.basics;
  if (rep.ok(b && typeof b === 'object', 'basics: missing (money basics strip)')) {
    rep.ok(['opening', 'money_in', 'money_out', 'closing'].every(k => isStr(b[k])), 'basics: needs opening, money_in, money_out and closing');
    rep.ok(TAGS.includes(b.tag), 'basics.tag: must be V, D or A');
    const o = parseDisplay(b.opening), i = parseDisplay(b.money_in), x = parseDisplay(b.money_out), cl = parseDisplay(b.closing);
    if (o && i && x && cl) {
      const sum = o.v + i.v - x.v;
      rep.ok(Math.abs(sum - cl.v) <= o.half + i.half + x.half + cl.half + 1e-6, 'basics: opening + in − out = ' + sum + ' but closing says ' + cl.v);
    } else { rep.warn('basics: could not read the four figures as numbers, so the equation is not checked'); }
  }

  // sections
  const secs = spec.sections || {};
  const secIds = Object.keys(secs);
  rep.ok(secIds.length > 0, 'sections: the module pool is empty');
  const allBranches = new Set();
  (spec.questions || []).forEach(q => (q.issue_tree || []).forEach(br => allBranches.add(br.id)));
  secIds.forEach(id => {
    const s = secs[id] || {};
    const w = 'sections.' + id;
    if (!rep.ok(TYPES.includes(s.type), w + ': unknown module type "' + s.type + '" (known: ' + TYPES.join(', ') + ')')) { return; }
    rep.ok(isStr(s.title), w + ': needs a title');
    rep.ok(s.type === 'kpi_row' || (s.data && typeof s.data === 'object'), w + ': needs data');
    rep.ok(isStr(s.finding), w + ': needs a one-line finding');
    rep.ok(isStr(s.subtitle) || ['finding', 'kpi_row'].includes(s.type), w + ': needs a subtitle that defines the series exactly', 'warn');
    if (s.width != null) { rep.ok(WIDTHS.includes(s.width), w + ': width must be full, half or third'); }
    if (s.tag != null) { rep.ok(TAGS.includes(s.tag), w + ': tag must be V, D or A'); }
    if (s.branch != null) { rep.ok(allBranches.has(s.branch), w + ': branch "' + s.branch + '" is not in any question\'s issue tree', 'warn'); }
    proofItems(rep, s.proof, w, false);
    checkData(rep, s, w + '.data', spec);
  });

  // questions
  const qs = spec.questions || [];
  rep.ok(qs.length === 3, 'questions: SPEC asks for exactly 3 per industry (found ' + qs.length + ')');
  const used = new Set();
  const qIds = new Set();
  qs.forEach((q, qi) => {
    const w = 'questions[' + qi + '] (' + q.id + ')';
    rep.ok(isStr(q.id) && !qIds.has(q.id), w + ': needs a unique id');
    qIds.add(q.id);
    rep.ok(isStr(q.question) && isStr(q.answer), w + ': needs question and answer');
    const tree = q.issue_tree || [];
    rep.ok(tree.length >= 2, w + '.issue_tree: needs at least 2 branches');
    const bIds = new Set();
    tree.forEach((br, i) => {
      rep.ok(isStr(br.id) && !bIds.has(br.id), w + '.issue_tree[' + i + ']: needs a unique id');
      bIds.add(br.id);
      rep.ok(isStr(br.label), w + '.issue_tree[' + i + ']: needs a label');
      rep.ok(STATUSES.includes(br.status), w + '.issue_tree[' + i + ']: status must be proved, disproved or cant_tell');
    });
    const order = q.order || [];
    rep.ok(order.length > 0, w + '.order: needs modules');
    order.forEach(id => { rep.ok(!!secs[id], w + '.order: "' + id + '" is not in sections'); used.add(id); });
    rep.ok(new Set(order).size === order.length, w + '.order: a module appears twice');
    rep.ok(!!secs[q.hero], w + '.hero: "' + q.hero + '" is not in sections');
    rep.ok(order[0] === q.hero, w + '.hero: the hero should come first in order (the page moves it first)', 'warn');
    used.add(q.hero);
    const tables = order.filter(id => secs[id] && secs[id].type === 'table').length;
    rep.ok(tables <= 1, w + '.order: at most one table per dashboard (found ' + tables + ')');
    if (spec.layout === 'split') { rep.ok(order.length >= 2, w + '.order: the split layout needs at least 2 modules'); }
    if (spec.layout === 'cockpit') { rep.ok(order.length >= 4, w + '.order: the cockpit layout looks best with 4 or more modules', 'warn'); }
    const mb = q.module_branches || {};
    Object.keys(mb).forEach(id => {
      rep.ok(!!secs[id], w + '.module_branches: "' + id + '" is not in sections');
      rep.ok(mb[id] === null || bIds.has(mb[id]), w + '.module_branches.' + id + ': branch "' + mb[id] + '" is not in this question\'s tree');
    });
    const branchOf = id => (Object.prototype.hasOwnProperty.call(mb, id) ? mb[id] : (secs[id] || {}).branch);
    order.forEach(id => { const br = branchOf(id); if (secs[id] && br && !bIds.has(br)) { rep.warn(w + ': module "' + id + '" tests branch "' + br + '", which is not in this question\'s tree (link it with questions[].module_branches, or set it to null)'); } });
    tree.filter(br => br.status === 'proved').forEach(br => rep.ok(order.some(id => branchOf(id) === br.id), w + ': proved branch "' + br.id + '" has no evidence module in order', 'warn'));
    if (q.kpis) {
      q.kpis.forEach(id => rep.ok(kIds.has(id), w + '.kpis: "' + id + '" is not in kpis'));
      rep.ok(q.kpis.length >= 4 && q.kpis.length <= 6, w + '.kpis: show 4–6 key numbers (found ' + q.kpis.length + ')');
    }
    // solutions panel
    const sp = q.solutions_panel || {};
    rep.ok(isStr(sp.bottom_line), w + '.solutions_panel: needs a bottom_line (answer first)');
    const ww = sp.what_went_wrong || [];
    rep.ok(ww.length >= 2 && ww.length <= 4, w + '.solutions_panel.what_went_wrong: 2–4 items (found ' + ww.length + ')');
    ww.forEach((x, i) => { rep.ok(isStr(x.text) && isStr(String(x.figure == null ? '' : x.figure)), w + '.what_went_wrong[' + i + ']: needs text and its number'); if (x.tag != null) { rep.ok(TAGS.includes(x.tag), w + '.what_went_wrong[' + i + ']: tag must be V, D or A'); } });
    const acts = sp.actions || [];
    rep.ok(acts.length >= 1, w + '.solutions_panel.actions: needs at least one action');
    acts.forEach((a, i) => {
      const aw = w + '.actions[' + i + ']';
      rep.ok(a.rank === i + 1, aw + ': rank should be ' + (i + 1) + ' (ranks run 1, 2, 3… in order)');
      rep.ok(isStr(a.text) && isStr(a.owner) && isStr(a.target) && isStr(a.by), aw + ': needs text, owner, target and by');
      rep.ok(STRENGTH_RANK[a.strength] != null, aw + ': strength must be strong, moderate or weak');
      rep.ok(isStr(a.why), aw + ': needs a plain "why"');
      proofItems(rep, a.proof, aw, true);
      if (i > 0 && STRENGTH_RANK[a.strength] != null && STRENGTH_RANK[acts[i - 1].strength] != null) {
        rep.ok(STRENGTH_RANK[a.strength] <= STRENGTH_RANK[acts[i - 1].strength], aw + ': not strongest first (' + a.strength + ' after ' + acts[i - 1].strength + ')');
      }
    });
    rep.ok(isStr(sp.turnaround), w + '.solutions_panel: needs turnaround maths', 'warn');
    rep.ok(isStr(sp.verdict), w + '.solutions_panel: needs a verdict');
    rep.ok(Array.isArray(sp.only_if) && sp.only_if.length > 0, w + '.solutions_panel: needs "only if" conditions', 'warn');
    // radar
    const rad = q.radar || [];
    rep.ok(rad.length <= 3, w + '.radar: at most 3 items (found ' + rad.length + ')');
    rad.forEach((r, i) => {
      rep.ok(isStr(r.headline) && isStr(String(r.figure == null ? '' : r.figure)) && isStr(r.why) && isStr(r.next), w + '.radar[' + i + ']: needs headline, figure, why and next');
      proofItems(rep, r.proof, w + '.radar[' + i + ']', true);
    });
    // solutions referenced
    const sols = q.solutions || [];
    sols.forEach(id => rep.ok(spec.solutions && spec.solutions[id], w + '.solutions: "' + id + '" is not in solutions'));
    const visible = sols.filter(id => spec.solutions && spec.solutions[id] && BUILD_OK.includes((spec.solutions[id].build || {}).status));
    rep.ok(visible.length > 0, w + '.solutions: no confirmed solution, so block 7 shows no fix', 'warn');
    sols.filter(id => visible.indexOf(id) < 0 && spec.solutions && spec.solutions[id]).forEach(id => rep.note(w + ': solution "' + id + '" is not confirmed by engineering, so it is hidden from the client'));
  });
  secIds.filter(id => !used.has(id)).forEach(id => rep.note('sections.' + id + ' is in the pool but not on any question (available in "Add module")'));

  // solutions
  const solIds = Object.keys(spec.solutions || {});
  solIds.forEach(id => {
    const s = spec.solutions[id];
    if (BUILD_OK.includes((s.build || {}).status)) { checkSolution(rep, id, s, spec); }
    else { rep.ok(isStr(s.name), 'solutions.' + id + ': needs a name'); }
  });

  // block 5b What's coming (owner feature C3; SPEC §1 row 5b, §3 `forecast`): display strings only, at most 3 impacts, 3 actions each
  if (spec.forecast != null) {
    const fc = spec.forecast;
    rep.ok(isStr(fc.basis), 'forecast.basis: one line saying which records and as-of date the forecasts use', 'warn');
    rep.ok(Array.isArray(fc.series) && fc.series.length > 0, 'forecast.series: at least one forecast series');
    (fc.series || []).forEach((sr, i) => {
      rep.ok(isStr(sr.title) && isStr(sr.track), 'forecast.series[' + i + ']: needs title and track (how it did on the client\'s own past)');
      (sr.rows || []).forEach((r, j) => {
        rep.ok(isStr(r.period) && isStr(r.low) && isStr(r.middle) && isStr(r.high), 'forecast.series[' + i + '].rows[' + j + ']: period, low, middle and high must be display strings (the browser computes nothing)');
        ['low', 'middle', 'high'].forEach(k => { if (typeof r[k] === 'number') { rep.ok(false, 'forecast.series[' + i + '].rows[' + j + '].' + k + ' is a number; forecasts arrive as strings'); } });
      });
    });
    rep.ok(Array.isArray(fc.impacts) && fc.impacts.length <= 3, 'forecast.impacts: at most 3 impacts');
    (fc.impacts || []).forEach((im, i) => {
      rep.ok(isStr(im.headline) && Array.isArray(im.when) && Array.isArray(im.likely) && Array.isArray(im.big) && isStr(im.why), 'forecast.impacts[' + i + ']: needs headline, when, likely, big and why');
      rep.ok(/forecast/i.test(im.headline || ''), 'forecast.impacts[' + i + '].headline must carry the word "forecast"', 'warn');
      rep.ok((im.actions || []).length <= 3, 'forecast.impacts[' + i + ']: at most 3 actions now');
      (im.actions || []).forEach((a, j) => rep.ok(isStr(a.text) && isStr(a.why), 'forecast.impacts[' + i + '].actions[' + j + ']: needs text and why (a recommendation with proof)'));
      proofItems(rep, (im.proof || []).map(x => Array.isArray(x) ? { figure: x[0], tag: x[1], where: x[2] } : x), 'forecast.impacts[' + i + ']', true);
    });
    (fc.cant || []).forEach((c, i) => rep.ok(isStr(c.what) && isStr(c.reason), 'forecast.cant[' + i + ']: needs what and reason'));
  }
  // Forecasts only in block 5b: no "forecast" wording in the key numbers, the solutions panel or the question band (SPEC §1).
  (spec.questions || []).forEach((q, qi) => {
    const sp = q.solutions_panel || {};
    [sp.bottom_line, sp.verdict, q.question].forEach(t => rep.ok(!/\bforecasts?\b/i.test(String(t || '')), 'questions[' + qi + ']: a forecast word in blocks 1–2; forecasts live only in block 5b'));
  });

  rep.ok(Array.isArray(spec.caveats) && spec.caveats.length > 0, 'caveats: list the data notes');
  const src = (spec.research && spec.research.sources) || [];
  rep.ok(src.length > 0 || spec.dev, 'research.sources: cite where the industry measures and benchmarks come from', 'warn');
  src.forEach((s, i) => {
    rep.ok(isStr(s.title), 'research.sources[' + i + ']: needs a title');
    rep.ok(/^https?:\/\/\S+$/.test(s.url || ''), 'research.sources[' + i + ']: needs a full http(s) URL');
  });

  // plain words and deny list
  scanStrings(rep, spec, '', { key: '', parent: '' });
  const lines = code.split('\n');
  lines.forEach((l, i) => { const m = l.match(DENY); if (m) { rep.err('line ' + (i + 1) + ': real client name "' + m[0] + '" must never appear (sample data only)'); } });
  rep.checks++;
}

/* ---------------------------------------------------------------- run */
let anyErr = false, anyWarn = false;
const totals = { files: 0, ok: 0, errors: 0, warnings: 0 };
if (!files.length) { console.log('No spec files found.'); process.exit(1); }
files.forEach(file => {
  const rep = new Report(file);
  const rel = path.relative(process.cwd(), file) || file;
  let code = '';
  let specs = [];
  try {
    code = fs.readFileSync(file, 'utf8');
    const added = [];
    const PGD = { add: s => added.push(s) };
    vm.runInNewContext(code, { PGD: PGD, window: { PGD: PGD }, console: { log() {}, warn() {}, error() {} } }, { filename: file, timeout: 2000 });
    specs = added;
  } catch (e) {
    rep.err('the file does not run: ' + (e && e.message ? e.message : e));
  }
  if (!rep.errors.length) {
    if (specs.length !== 1) { rep.err('the file must call PGD.add(...) exactly once (found ' + specs.length + ')'); }
    else {
      try { checkSpec(rep, specs[0], file, code); }
      catch (e) { rep.err('the validator stopped on this spec: ' + (e && e.stack ? e.stack.split('\n').slice(0, 2).join(' ') : e)); }
    }
  }
  totals.files++;
  totals.errors += rep.errors.length;
  totals.warnings += rep.warnings.length;
  if (rep.errors.length) { anyErr = true; } else { totals.ok++; }
  if (rep.warnings.length) { anyWarn = true; }
  const s = specs[0] || {};
  const head = (rep.errors.length ? '✕' : '✓') + ' ' + rel + (s.id ? '  (' + s.id + ' · ' + (s.label || '') + ' · layout ' + (s.layout || '?') + ')' : '');
  console.log(head);
  console.log('   ' + rep.checks + ' checks · ' + rep.errors.length + ' error' + (rep.errors.length === 1 ? '' : 's') + ' · ' + rep.warnings.length + ' warning' + (rep.warnings.length === 1 ? '' : 's'));
  rep.errors.forEach(m => console.log('   ✕ ' + m));
  if (!quiet) {
    rep.warnings.forEach(m => console.log('   ! ' + m));
    rep.info.forEach(m => console.log('   · ' + m));
  }
  console.log('');
});
console.log('Summary: ' + totals.files + ' spec file' + (totals.files === 1 ? '' : 's') + ', ' + totals.ok + ' without errors, ' + totals.errors + ' error' + (totals.errors === 1 ? '' : 's') + ', ' + totals.warnings + ' warning' + (totals.warnings === 1 ? '' : 's') + '.');
process.exit(anyErr || (strict && anyWarn) ? 1 : 0);
