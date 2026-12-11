/* ==========================================================================
   Tivor dashboards: module renderers (the module registry).
   One function per module type in design/dashboards/SPEC.md §3.
   - Charts are monochrome SVG drawn at the card's real pixel width
     (viewBox = that width), with pattern fills instead of colours.
   - Text-first types (kpi_row, equation, small_multiples, cards, table,
     finding) are accessible HTML with small inline SVG marks.
   - Every SVG has <title> and <desc>; direct labels replace legends where
     the chart has room.
   UMD: browser global window.PGDModules; node gets TYPES for the validator.
   ========================================================================== */
(function (root, factory) {
  var api = factory(root);
  if (typeof module === 'object' && module.exports) { module.exports = api; }
  if (root) { root.PGDModules = api; }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this), function (root) {
  'use strict';

  var TYPES = ['kpi_row', 'equation', 'bars', 'stacked_bar', 'line', 'area', 'waterfall', 'hbars', 'heatmap', 'cohort',
    'quadrant', 'scatter', 'bullet', 'timeline', 'flow', 'small_multiples', 'cards', 'funnel', 'ladder', 'table', 'finding'];
  var TYPE_LABELS = {
    kpi_row: 'Key number tiles', equation: 'Equation strip', bars: 'Bar chart', stacked_bar: 'Stacked bars', line: 'Line chart',
    area: 'Stacked area', waterfall: 'Bridge (waterfall)', hbars: 'Ranked bars', heatmap: 'Heat grid', cohort: 'Cohort triangle',
    quadrant: 'Four-box chart', scatter: 'Scatter with break-even line', bullet: 'Actual vs target', timeline: 'Timeline',
    flow: 'Money flow', small_multiples: 'Small multiples', cards: 'Job cards', funnel: 'Funnel', ladder: 'Margin ladder',
    table: 'Table', finding: 'Finding (text)'
  };
  var MINUS = '−';
  var P = (root && root.PGDProjection) || (typeof require === 'function' ? (function () { try { return require('./projection.js'); } catch (e) { return null; } })() : null);

  /* ------------------------------------------------------------- helpers */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }
  function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
  function isNum(v) { return typeof v === 'number' && isFinite(v); }
  function f1(v) { return (Math.round(v * 10) / 10).toFixed(1); }
  function tw(s, size, mono) { return String(s == null ? '' : s).length * (size || 11) * (mono ? 0.62 : 0.58); }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function trimNum(x, d) { return String(Number(x.toFixed(d))); }
  function group(n) { return new Intl.NumberFormat('en-US').format(n); }
  function shortK(a) {
    if (a >= 1e9) { return trimNum(a / 1e9, 2) + 'B'; }
    if (a >= 1e6) { return trimNum(a / 1e6, 2) + 'M'; }
    if (a >= 1e4) { return trimNum(a / 1e3, 1) + 'K'; }
    return group(Number(a.toFixed(2)));
  }
  // Axis and in-chart labels drawn from plain numbers (printed figures use `display`).
  function axisFmt(unit, digits) {
    var u = String(unit || '').trim();
    var fixed = digits != null;
    function trimNum(x, d) { return fixed ? x.toFixed(digits) : String(Number(x.toFixed(d))); }
    return function (v) {
      var a = Math.abs(v), s = v < 0 && a > 1e-9 ? MINUS : '';
      if (u === '%') { return s + trimNum(a, 1) + '%'; }
      if (/^(pts?|points?)$/i.test(u)) { return s + trimNum(a, 1) + ' pts'; }
      if (/^₹\s?(L|lakh)$/i.test(u)) { return s + '₹' + trimNum(a, 1) + ' L'; }
      if (/^₹\s?(Cr|crore)$/i.test(u)) { return s + '₹' + trimNum(a, 2) + ' Cr'; }
      if (u === '₹' || u === 'INR') { return P ? P.fmtMoneyShort(v, 'INR', 'en-IN', true) : s + '₹' + shortK(a); }
      if (/^\$\s?K$/i.test(u)) { return s + '$' + trimNum(a, 1) + 'K'; }
      if (/^\$\s?M$/i.test(u)) { return s + '$' + trimNum(a, 2) + 'M'; }
      if (u === '$' || u === 'USD') { return P ? P.fmtMoneyShort(v, 'USD', 'en-US', true) : s + '$' + shortK(a); }
      if (u === '€' || u === '£') { return s + u + shortK(a); }
      return s + shortK(a);
    };
  }
  function decimalsOf(list) {
    var d = 0;
    list.forEach(function (v) { if (isNum(v)) { var t = String(v); var i = t.indexOf('.'); if (i >= 0) { d = Math.max(d, Math.min(2, t.length - i - 1)); } } });
    return d;
  }
  function flat(rows) { var out = []; (rows || []).forEach(function (r) { (r || []).forEach(function (v) { out.push(v); }); }); return out; }
  function unitWord(unit) {
    var u = String(unit || '').trim();
    if (!u || u === '%' || /^[₹$€£]/.test(u) || u === 'INR' || u === 'USD') { return ''; }
    return u;
  }
  function ticks(lo, hi, n) {
    if (P) { return P.ticksFor(lo, hi, n); }
    if (lo === hi) { hi = lo + 1; }
    var raw = (hi - lo) / n, mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), r = raw / mag;
    var step = (r <= 1 ? 1 : r <= 2 ? 2 : r <= 2.5 ? 2.5 : r <= 5 ? 5 : 10) * mag;
    var out = [];
    for (var v = Math.floor(lo / step) * step; v <= Math.ceil(hi / step) * step + step / 2; v += step) { out.push(Math.round(v / step) * step); }
    return out;
  }
  function wrap(text, maxChars, maxLines) {
    var words = String(text == null ? '' : text).split(/\s+/).filter(Boolean);
    var lines = [], cur = '';
    maxChars = Math.max(4, maxChars);
    words.forEach(function (w) {
      if (!cur) { cur = w; } else if ((cur + ' ' + w).length <= maxChars) { cur += ' ' + w; } else { lines.push(cur); cur = w; }
    });
    if (cur) { lines.push(cur); }
    lines = lines.map(function (l) { return l.length > maxChars ? l.slice(0, maxChars - 1) + '…' : l; });
    if (maxLines && lines.length > maxLines) {
      lines = lines.slice(0, maxLines);
      var last = lines[maxLines - 1];
      lines[maxLines - 1] = (last.length >= maxChars ? last.slice(0, maxChars - 1) : last) + '…';
    }
    return lines.length ? lines : [''];
  }
  function tspans(lines, x, lh) {
    return lines.map(function (l, i) { return '<tspan x="' + x + '"' + (i ? ' dy="' + lh + '"' : '') + '>' + esc(l) + '</tspan>'; }).join('');
  }
  function fit(text, px, size) {
    var s = String(text == null ? '' : text);
    var max = Math.floor((px - 2) / ((size || 11) * 0.58) + 1e-6); // same estimate as tw(), so space reserved with tw() is never cut short
    return s.length <= max ? s : s.slice(0, Math.max(1, max - 1)) + '…';
  }
  function tagOf(t) { var k = String(t || 'V').toUpperCase(); return k === 'D' || k === 'A' ? k : 'V'; }
  function tagHtml(t) {
    var k = tagOf(t);
    var words = { V: 'Verified to source', D: 'Worked out by code from verified numbers', A: 'Assumption' };
    return '<span class="tag tag--' + k.toLowerCase() + '" title="' + words[k] + '"><span aria-hidden="true">' + k + '</span><span class="sr-only">' + words[k] + '</span></span>';
  }
  function figHtml(display, tag) {
    var k = tagOf(tag);
    return '<span class="pgd-fig' + (k === 'A' ? ' pgd-fig--a' : '') + '">' + esc(display) + ' ' + tagHtml(k) + '</span>';
  }
  // Inline tagged figures inside text: [[V:₹12.4 L]], [[D:…]], [[A:…]]
  function nobreak(html) {
    // keep runs like 2024-25, 1–30 or Apr–Jun together (outside tags)
    return html.replace(/(^|>)([^<]*)/g, function (_, a, txt) {
      return a + txt.replace(/([0-9A-Za-z]+[-\u2013][0-9A-Za-z]+(?:[-\u2013][0-9A-Za-z]+)*)/g, function (m) {
        return /[0-9]/.test(m) || /\u2013/.test(m) ? '<span class="pgd-nw">' + m + '</span>' : m;
      });
    });
  }
  function rich(text) {
    return nobreak(esc(text).replace(/\[\[([VDAvda])\s*:\s*([^\]]+?)\]\]/g, function (_, t, f) { return figHtml(f.replace(/&amp;/g, '&'), t); }));
  }

  /* ---------------------------------------------------------- patterns */
  var PATTERN_ALIASES = {
    'hatch': 'hatch', 'diagonal-hatch': 'hatch', 'diagonal': 'hatch', 'hatched': 'hatch', 'diag': 'hatch',
    'crosshatch': 'crosshatch', 'woven-crosshatch': 'crosshatch', 'woven': 'crosshatch', 'cross-hatch': 'crosshatch',
    'dots-dense': 'dots-dense', 'dense-dots': 'dots-dense', 'dots': 'dots-dense', 'dot': 'dots-dense',
    'dots-sparse': 'dots-sparse', 'sparse-dots': 'dots-sparse',
    'hlines': 'hlines', 'horizontal-lines': 'hlines', 'lines': 'hlines', 'lines-horizontal': 'hlines', 'horizontal': 'hlines',
    'vlines': 'vlines', 'vertical-lines': 'vlines', 'lines-vertical': 'vlines', 'vertical': 'vlines',
    'waves': 'waves', 'wave': 'waves', 'wave-lines': 'waves', 'wavy': 'waves', 'wavy-lines': 'waves',
    'plus': 'plus', 'plus-pattern': 'plus', 'pluses': 'plus', 'cross': 'plus', 'crosses': 'plus',
    'checker': 'checker', 'checkers': 'checker', 'checkerboard': 'checker', 'checks': 'checker',
    'brick': 'brick', 'bricks': 'brick',
    'dashes': 'dashes', 'dash': 'dashes', 'dashed': 'dashes', 'dashed-lines': 'dashes',
    'grid': 'grid', 'grid-lines': 'grid', 'none': 'none', '': 'none'
  };
  function motifName(p) {
    var k = String(p == null ? 'none' : p).toLowerCase().trim().replace(/[\s_]+/g, '-');
    return PATTERN_ALIASES[k] || 'hatch';
  }
  var PATTERNS = {
    hatch: '<pattern id="pgd-p-hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="7" height="7" class="pp-bg"/><path d="M1 0V7" class="pp-ln" stroke-width="1.5"/></pattern>',
    neg: '<pattern id="pgd-p-neg" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)"><rect width="5" height="5" class="pp-bg"/><path d="M1 0V5" class="pp-ln" stroke-width="1.8"/></pattern>',
    crosshatch: '<pattern id="pgd-p-crosshatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="7" height="7" class="pp-bg"/><path d="M0 3.5H7M3.5 0V7" class="pp-ln" stroke-width="1"/></pattern>',
    'dots-dense': '<pattern id="pgd-p-dots-dense" width="5" height="5" patternUnits="userSpaceOnUse"><rect width="5" height="5" class="pp-bg"/><circle cx="2.5" cy="2.5" r="1.15" class="pp-dot"/></pattern>',
    'dots-sparse': '<pattern id="pgd-p-dots-sparse" width="9" height="9" patternUnits="userSpaceOnUse"><rect width="9" height="9" class="pp-bg"/><circle cx="4.5" cy="4.5" r="1.4" class="pp-dot"/></pattern>',
    hlines: '<pattern id="pgd-p-hlines" width="6" height="5" patternUnits="userSpaceOnUse"><rect width="6" height="5" class="pp-bg"/><path d="M0 2.5H6" class="pp-ln" stroke-width="1.3"/></pattern>',
    vlines: '<pattern id="pgd-p-vlines" width="5" height="6" patternUnits="userSpaceOnUse"><rect width="5" height="6" class="pp-bg"/><path d="M2.5 0V6" class="pp-ln" stroke-width="1.3"/></pattern>',
    waves: '<pattern id="pgd-p-waves" width="12" height="7" patternUnits="userSpaceOnUse"><rect width="12" height="7" class="pp-bg"/><path d="M0 3.5Q3 0.5 6 3.5T12 3.5" class="pp-ln" stroke-width="1.1"/></pattern>',
    plus: '<pattern id="pgd-p-plus" width="9" height="9" patternUnits="userSpaceOnUse"><rect width="9" height="9" class="pp-bg"/><path d="M4.5 2.2V6.8M2.2 4.5H6.8" class="pp-ln" stroke-width="1.2"/></pattern>',
    checker: '<pattern id="pgd-p-checker" width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="8" class="pp-bg"/><rect width="4" height="4" class="pp-dot" opacity=".5"/><rect x="4" y="4" width="4" height="4" class="pp-dot" opacity=".5"/></pattern>',
    brick: '<pattern id="pgd-p-brick" width="12" height="8" patternUnits="userSpaceOnUse"><rect width="12" height="8" class="pp-bg"/><path d="M0 .5H12M0 4.5H12M3 .5V4.5M9 4.5V8" class="pp-ln" stroke-width="1"/></pattern>',
    dashes: '<pattern id="pgd-p-dashes" width="10" height="6" patternUnits="userSpaceOnUse"><rect width="10" height="6" class="pp-bg"/><path d="M1 3H6.5" class="pp-ln" stroke-width="1.4"/></pattern>',
    grid: '<pattern id="pgd-p-grid" width="7" height="7" patternUnits="userSpaceOnUse"><rect width="7" height="7" class="pp-bg"/><path d="M0 .5H7M.5 0V7" class="pp-ln" stroke-width="1"/></pattern>',
    none: '<pattern id="pgd-p-none" width="4" height="4" patternUnits="userSpaceOnUse"><rect width="4" height="4" class="pp-flat"/></pattern>'
  };
  function ensureDefs(doc) {
    doc = doc || (typeof document !== 'undefined' ? document : null);
    if (!doc || doc.getElementById('pgd-patterns')) { return; }
    var holder = doc.createElement('div');
    holder.innerHTML = '<svg id="pgd-patterns" width="0" height="0" style="position:absolute;width:0;height:0;overflow:hidden" aria-hidden="true" focusable="false"><defs>' +
      Object.keys(PATTERNS).map(function (k) { return PATTERNS[k]; }).join('') + '</defs></svg>';
    doc.body.appendChild(holder.firstChild);
  }
  // fill kinds: solid, outline, motif, hatch, neg, g1..g8 (grey shades), light
  function fill(kind, motif, extraClass) {
    var cls = extraClass ? ' ' + extraClass : '';
    switch (kind) {
      case 'solid': return 'class="f-solid' + cls + '"';
      case 'outline': return 'class="f-outline' + cls + '"';
      case 'motif': return 'class="f-pat' + cls + '" fill="url(#pgd-p-' + (motif || 'hatch') + ')"';
      case 'hatch': return 'class="f-pat' + cls + '" fill="url(#pgd-p-hatch)"';
      case 'neg': return 'class="f-pat f-negp' + cls + '" fill="url(#pgd-p-neg)"';
      default:
        if (/^g[1-8]$/.test(kind)) { return 'class="f-' + kind + cls + '"'; }
        return 'class="f-solid' + cls + '"';
    }
  }
  function styleKind(style, i) {
    var s = String(style || '').toLowerCase();
    if (s === 'solid') { return 'solid'; }
    if (s === 'outline') { return 'outline'; }
    if (s === 'hatched' || s === 'hatch') { return 'hatch'; }
    if (s === 'motif' || s === 'pattern' || s === 'patterned') { return 'motif'; }
    if (s === 'grey' || s === 'gray') { return 'g5'; }
    return ['solid', 'outline', 'motif', 'hatch', 'g5', 'g7'][i % 6];
  }
  function swatch(kind, motif, dashed) {
    return '<svg class="pgd-sw" viewBox="0 0 14 14" aria-hidden="true" focusable="false"><rect x="1" y="1" width="12" height="12" rx="1.5" ' +
      fill(kind, motif, dashed ? 'is-a' : '') + '/></svg>';
  }
  function lineSwatch(style) {
    var dash = style === 'dashed' ? ' stroke-dasharray="5 3"' : style === 'dotted' ? ' stroke-dasharray="1.5 2.5"' : '';
    return '<svg class="pgd-sw pgd-sw--line" viewBox="0 0 22 14" aria-hidden="true" focusable="false"><path d="M1 7H21" class="l-series"' + dash + '/></svg>';
  }
  function keyHtml(items) {
    if (!items.length) { return ''; }
    return '<ul class="pgd-key">' + items.map(function (it) {
      return '<li>' + (it.line ? lineSwatch(it.line) : swatch(it.kind, it.motif, it.dashed)) + '<span' + (it.dashed ? ' class="pgd-fig--a"' : '') + '>' + esc(it.name) + '</span></li>';
    }).join('') + '</ul>';
  }

  /* ------------------------------------------------------------ SVG shell */
  function svgOpen(W, H, c, minW) {
    var style = (minW && minW > c.width) ? 'width:100%;min-width:' + Math.round(minW) + 'px;height:auto' : 'width:100%;height:auto';
    return '<svg class="pgd-svg" viewBox="0 0 ' + Math.round(W) + ' ' + Math.round(H) + '" width="' + Math.round(W) + '" height="' + Math.round(H) + '" style="' + style +
      '" role="img" aria-labelledby="' + c.uid + '-t ' + c.uid + '-d" focusable="false"><title id="' + c.uid + '-t">' + esc(c.title || '') + '</title><desc id="' + c.uid + '-d">' + esc(c.desc || '') + '</desc>';
  }
  function yAxis(tk, Y, x0, x1, fmt, cls) {
    return tk.map(function (t) {
      var y = Y(t).toFixed(1);
      return '<line class="' + (t === 0 ? 'g-zero' : 'g-grid') + '" x1="' + x0 + '" x2="' + x1 + '" y1="' + y + '" y2="' + y + '"/>' +
        '<text class="t-axis' + (cls || '') + '" x="' + (x0 - 6) + '" y="' + (Number(y) + 3.5) + '" text-anchor="end">' + esc(fmt(t)) + '</text>';
    }).join('');
  }
  function tickLabelWidth(tk, fmt) { return Math.max.apply(null, tk.map(function (t) { return tw(fmt(t), 10.5, true); })); }
  function spread(items, minGap, lo, hi) {
    // items: [{y}] → adjusts y so labels do not overlap, kept within [lo, hi]
    items.sort(function (a, b) { return a.y - b.y; });
    for (var i = 1; i < items.length; i++) { if (items[i].y - items[i - 1].y < minGap) { items[i].y = items[i - 1].y + minGap; } }
    var over = items.length ? items[items.length - 1].y - hi : 0;
    if (over > 0) {
      items[items.length - 1].y -= over;
      for (var j = items.length - 2; j >= 0; j--) { if (items[j + 1].y - items[j].y < minGap) { items[j].y = items[j + 1].y - minGap; } }
    }
    items.forEach(function (it) { it.y = Math.max(lo, it.y); });
    return items;
  }

  /* ============================================================ renderers */
  var R = {};

  /* ---- bars */
  R.bars = function (d, c) {
    var labels = d.labels || [], series = d.series || [];
    var n = labels.length, ns = Math.max(1, series.length);
    var fmt = axisFmt(d.unit);
    var minW = Math.max(280, n * (d.stacked ? 18 : 6 * ns + 8) + 64);
    var W = Math.max(c.width, minW), H = c.compact ? 210 : 270;
    var lo = 0, hi = 0, hasNeg = false;
    if (d.stacked) {
      for (var i = 0; i < n; i++) {
        var pos = 0, neg = 0;
        series.forEach(function (s) { var v = num(s.values[i]); if (v >= 0) { pos += v; } else { neg += v; hasNeg = true; } });
        hi = Math.max(hi, pos); lo = Math.min(lo, neg);
      }
    } else {
      series.forEach(function (s) { (s.values || []).forEach(function (v) { v = num(v); hi = Math.max(hi, v); lo = Math.min(lo, v); if (v < 0) { hasNeg = true; } }); });
    }
    var tk = ticks(lo, hi, c.compact ? 3 : 4), y0 = tk[0], y1 = tk[tk.length - 1];
    var m = { t: 16, r: 8, b: 30, l: Math.max(40, tickLabelWidth(tk, fmt) + 12) };
    var band = (W - m.l - m.r) / Math.max(1, n);
    var lw = Math.max.apply(null, labels.map(function (l) { return tw(l, 10.5); }).concat([10])) + 8;
    var every = Math.max(1, Math.ceil(lw / band));
    // Up to 12 categories: name every bar, on two lines if needed, instead of skipping labels.
    function brk(l) { return String(l).replace(/([–\/])(?=\S)/g, '$1 '); } // "Chennai–Bengaluru" may break after the dash
    var wordW = Math.max.apply(null, labels.map(function (l) { return Math.max.apply(null, brk(l).split(/\s+/).map(function (w) { return tw(w, 10.5); })); }).concat([0])) + 6;
    var perLine = Math.max(4, Math.floor((band - 4) / 5.9)), maxLines = n <= 6 ? 3 : 2; // few bars: allow a third line
    var needLines = Math.max.apply(null, labels.map(function (l) { return wrap(brk(l), perLine, 4).length; }).concat([1]));
    var wrapLab = every > 1 && n <= 12 && wordW <= band && needLines <= maxLines;
    if (wrapLab) { every = 1; m.b += 12 * (needLines - 1); }
    // One series in a narrow card where some bars would lose their name: draw the same numbers as labelled rows instead.
    if (every > 1 && !d.stacked && ns === 1 && n <= 16 && R.hbars) {
      var se0 = series[0] || {};
      return R.hbars({ unit: d.unit, rows: labels.map(function (l, i) {
        return { label: l, value: num((se0.values || [])[i]), display: se0.displays ? se0.displays[i] : null };
      }) }, c);
    }
    var pw = W - m.l - m.r, ph = H - m.t - m.b;
    function Y(v) { return m.t + ph * (1 - (v - y0) / (y1 - y0)); }
    var gw = band * 0.74, bw = d.stacked ? gw : gw / ns;
    var s = [svgOpen(W, H, c, minW), yAxis(tk, Y, m.l, W - m.r, fmt)];
    var kinds = series.map(function (se, j) { return styleKind(se.style, j); });
    for (var k = 0; k < n; k++) {
      var x0 = m.l + k * band + (band - gw) / 2;
      var posAcc = 0, negAcc = 0;
      series.forEach(function (se, j) {
        var v = num((se.values || [])[k]);
        var a, b, x;
        if (d.stacked) {
          if (v >= 0) { a = posAcc; b = posAcc + v; posAcc = b; } else { a = negAcc; b = negAcc + v; negAcc = b; }
          x = x0;
        } else { a = 0; b = v; x = x0 + j * bw; }
        var top = Y(Math.max(a, b)), bot = Y(Math.min(a, b));
        var kind = v < 0 ? 'neg' : kinds[j];
        var lab = labels[k] + ', ' + (se.name || '') + ': ' + ((se.displays && se.displays[k]) || fmt(v));
        s.push('<rect x="' + (x + 0.5).toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + Math.max(1, bw - 1.5).toFixed(1) + '" height="' + Math.max(0.5, bot - top).toFixed(1) + '" ' +
          fill(kind, c.motif, se.tag === 'A' ? 'is-a' : '') + '><title>' + esc(lab) + '</title></rect>');
        if (!d.stacked && se.displays && se.displays[k] && bw >= tw(se.displays[k], 10, true) + 2) {
          var ty = v >= 0 ? top - 4 : bot + 11;
          s.push('<text class="t-val t-sm" x="' + (x + bw / 2).toFixed(1) + '" y="' + ty.toFixed(1) + '" text-anchor="middle">' + esc(se.displays[k]) + '</text>');
        }
      });
    }
    var lastRegB = Math.floor((n - 1) / every) * every;
    labels.forEach(function (l, k) {
      if (k % every !== 0 && k !== n - 1) { return; }
      if (k === lastRegB && k !== n - 1 && k !== 0 && (n - 1 - k) * band < lw) { return; } // the last bar is always named; drop the one just before if they would touch
      var lx = (m.l + k * band + band / 2).toFixed(1);
      var inner = wrapLab ? tspans(wrap(brk(l), perLine, maxLines).map(function (t) { return t.replace(/([–\/]) /g, '$1'); }), lx, 12) : esc(l);
      var lAnchor = 'middle', lHalf = tw(l, 10.5) / 2;
      if (!wrapLab && Number(lx) + lHalf > W - 2) { lAnchor = 'end'; lx = (W - 2).toFixed(1); } // keep edge names inside the chart
      else if (!wrapLab && Number(lx) - lHalf < 2) { lAnchor = 'start'; lx = '2'; }
      s.push('<text class="t-axis" x="' + lx + '" y="' + (H - m.b + 15) + '" text-anchor="' + lAnchor + '">' + inner + '<title>' + esc(l) + '</title></text>');
    });
    s.push('</svg>');
    var key = [];
    if (ns > 1) { series.forEach(function (se, j) { key.push({ kind: kinds[j], motif: c.motif, name: se.name, dashed: se.tag === 'A' }); }); }
    if (hasNeg) { key.push({ kind: 'neg', name: 'Below zero (hatched)' }); }
    return keyHtml(key) + s.join('');
  };

  /* ---- line and area */
  function lineOrArea(d, c, isArea) {
    var labels = d.labels || [], series = d.series || [];
    var n = labels.length;
    var fmt = axisFmt(d.unit);
    var W = Math.max(c.width, 300), H = c.compact ? 200 : 260;
    var wide = W >= 520;
    var stacks = [];
    var lo = Infinity, hi = -Infinity;
    if (isArea) {
      var acc = labels.map(function () { return 0; });
      series.forEach(function (se) {
        var lower = acc.slice();
        acc = acc.map(function (a, i) { return a + num((se.values || [])[i]); });
        stacks.push({ lower: lower, upper: acc.slice() });
      });
      lo = 0; hi = Math.max.apply(null, acc.concat([1]));
    } else {
      series.forEach(function (se) { (se.values || []).forEach(function (v) { if (isNum(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }); });
      if (d.target && isNum(d.target.value)) { lo = Math.min(lo, d.target.value); hi = Math.max(hi, d.target.value); }
      if (!isFinite(lo)) { lo = 0; hi = 1; }
      if (d.zero === true || (d.zero !== false && lo > 0 && lo < hi * 0.5)) { lo = 0; }
      if (lo === hi) { hi = lo + 1; }
    }
    var tk = ticks(lo, hi, c.compact ? 3 : 4), y0 = tk[0], y1 = tk[tk.length - 1];
    var names = series.map(function (se) { return se.name || ''; });
    var needRoom = Math.max.apply(null, names.map(function (x) { return tw(x, 11); }).concat([0])) + 16;
    // Names go at the line ends only when they fit whole; otherwise a key above the chart names the lines.
    wide = wide && needRoom <= Math.min(210, W * 0.3);
    var labelRoom = wide ? clamp(needRoom, 60, 210) : 10;
    var m = { t: 14, r: labelRoom, b: 30, l: Math.max(40, tickLabelWidth(tk, fmt) + 12) };
    var pw = W - m.l - m.r, ph = H - m.t - m.b;
    var inset = isArea ? 0 : Math.min(16, pw * 0.03);
    function X(i) { return n <= 1 ? m.l + pw / 2 : m.l + inset + (i / (n - 1)) * (pw - 2 * inset); }
    function Y(v) { return m.t + ph * (1 - (v - y0) / (y1 - y0)); }
    var s = [svgOpen(W, H, c), yAxis(tk, Y, m.l, W - m.r, fmt)];
    var endLabels = [];
    var areaKinds = ['g3', 'motif', 'g7', 'hatch', 'outline', 'g5'];
    var areaEdges = [];
    series.forEach(function (se, j) {
      var vals = se.values || [];
      if (isArea) {
        var st = stacks[j];
        var top = st.upper.map(function (v, i) { return X(i).toFixed(1) + ',' + Y(v).toFixed(1); });
        var bot = st.lower.map(function (v, i) { return X(i).toFixed(1) + ',' + Y(v).toFixed(1); }).reverse();
        var kind = se.style ? styleKind(se.style, j) : areaKinds[j % areaKinds.length];
        s.push('<polygon points="' + top.concat(bot).join(' ') + '" ' + fill(kind, c.motif, kind === 'outline' ? 'f-area-ol' : 'f-area') + '><title>' + esc(se.name || '') + '</title></polygon>');
        areaEdges.push('<polyline class="l-edge" points="' + top.join(' ') + '"/>'); // drawn after every band so no band hides the edge below it
        endLabels.push({ name: se.name, y: Y((st.upper[n - 1] + st.lower[n - 1]) / 2), kind: kind, tag: se.tag });
      } else {
        var style = se.style || ['solid', 'dashed', 'dotted'][j % 3];
        var dash = style === 'dashed' ? ' stroke-dasharray="7 4"' : style === 'dotted' ? ' stroke-dasharray="1.5 3.5"' : '';
        var ptsArr = [];
        vals.forEach(function (v, i) { if (isNum(v)) { ptsArr.push(X(i).toFixed(1) + ',' + Y(v).toFixed(1)); } });
        s.push('<polyline class="l-series' + (j === 0 ? ' l-main' : '') + (se.tag === 'A' ? ' is-a' : '') + '" points="' + ptsArr.join(' ') + '"' + dash + '><title>' + esc(se.name || '') + '</title></polyline>');
        var li = vals.length - 1;
        while (li >= 0 && !isNum(vals[li])) { li--; }
        if (li >= 0) {
          s.push('<circle class="p-dot" cx="' + X(li).toFixed(1) + '" cy="' + Y(vals[li]).toFixed(1) + '" r="3"/>');
          endLabels.push({ name: se.name, y: Y(vals[li]), x: X(li), last: se.displays ? se.displays[li] : null, tag: se.tag, style: style });
        }
      }
    });
    s.push(areaEdges.join(''));
    if (!isArea && d.target && isNum(d.target.value)) {
      var ty = Y(d.target.value).toFixed(1);
      s.push('<line class="g-target" x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + ty + '" y2="' + ty + '"/>');
      s.push('<text class="t-lab t-halo" x="' + (m.l + 6) + '" y="' + (Number(ty) - 5) + '">' + esc(d.target.label || 'Target') + '</text>');
    }
    if (wide) {
      spread(endLabels, 14, m.t + 6, H - m.b);
      endLabels.forEach(function (el) {
        s.push('<text class="t-lab t-strong' + (el.tag === 'A' ? ' t-a' : '') + '" x="' + (W - m.r + 8) + '" y="' + (el.y + 4).toFixed(1) + '">' + esc(fit(el.name, labelRoom - 10, 11)) + '</text>');
      });
    }
    var lw = Math.max.apply(null, labels.map(function (l) { return tw(l, 10.5); }).concat([10])) + 10;
    var stepPx = n > 1 ? (pw - 2 * inset) / (n - 1) : pw;
    var every = Math.max(1, Math.ceil(lw / stepPx));
    // Always name the last point; drop the regular label just before it when the two would touch.
    var lastReg = Math.floor((n - 1) / every) * every;
    var lastGap = lastReg === n - 1 ? 0 : (X(n - 1) - X(lastReg));
    var axisLabs = []; // drawn names, so a name never overlaps the one before it
    labels.forEach(function (l, i) {
      if (i % every !== 0 && i !== n - 1) { return; }
      if (i === lastReg && i !== n - 1 && i !== 0 && lastGap < lw) { return; }
      var anchor = isArea && n > 1 && i === 0 ? 'start' : (isArea && n > 1 && i === n - 1 ? 'end' : 'middle');
      var full = tw(l, 10.5), half = full / 2;
      if (anchor === 'middle' && X(i) + half > W - 2) { anchor = 'end'; } // keep the first and last names inside the chart
      if (anchor === 'middle' && X(i) - half < 2) { anchor = 'start'; }
      var left = anchor === 'start' ? X(i) : anchor === 'end' ? X(i) - full : X(i) - half;
      var prev = axisLabs[axisLabs.length - 1];
      if (prev && left < prev.right + 6) {
        if (i !== n - 1 || axisLabs.length < 2) { return; } // the last name wins over the one before it
        axisLabs.pop();
      }
      axisLabs.push({ right: left + full, svg: '<text class="t-axis" x="' + X(i).toFixed(1) + '" y="' + (H - m.b + 15) + '" text-anchor="' + anchor + '">' + esc(l) + '</text>' });
    });
    axisLabs.forEach(function (a) { s.push(a.svg); });
    s.push('</svg>');
    var key = [];
    if (!wide && series.length > 1) {
      series.forEach(function (se, j) {
        if (isArea) { key.push({ kind: se.style ? styleKind(se.style, j) : areaKinds[j % areaKinds.length], motif: c.motif, name: se.name }); }
        else { key.push({ line: se.style || ['solid', 'dashed', 'dotted'][j % 3], name: se.name }); }
      });
    }
    return keyHtml(key) + s.join('');
  }
  R.line = function (d, c) { return lineOrArea(d, c, false); };
  R.area = function (d, c) { return lineOrArea(d, c, true); };

  /* ---- waterfall */
  function waterfallSegs(steps) {
    var run = 0, segs = [];
    steps.forEach(function (st) {
      var v = num(st.value), av = Math.abs(v);
      if (st.kind === 'start') { segs.push({ a: 0, b: v, kind: 'solid', st: st }); run = v; }
      else if (st.kind === 'up') { segs.push({ a: run, b: run + av, kind: 'outline', st: st }); run += av; }
      else if (st.kind === 'down') { segs.push({ a: run, b: run - av, kind: 'neg', st: st }); run -= av; }
      else { var e = st.value != null ? v : run; segs.push({ a: 0, b: e, kind: 'solid', st: st, end: true }); run = e; }
      segs[segs.length - 1].run = run;
    });
    return segs;
  }
  R.waterfall = function (d, c) {
    var steps = d.steps || [], n = steps.length;
    var segs = waterfallSegs(steps);
    var fmt = axisFmt(d.unit);
    var lo = 0, hi = 0;
    segs.forEach(function (g) { lo = Math.min(lo, g.a, g.b); hi = Math.max(hi, g.a, g.b); });
    var vertical = c.width >= n * 66 + 70;
    var s, W, H;
    var key = keyHtml([{ kind: 'solid', name: 'Start and end' }, { kind: 'outline', name: 'Adds' }, { kind: 'neg', name: 'Takes away (hatched)' }]);
    if (vertical) {
      W = c.width; H = c.compact ? 230 : 290;
      var tk = ticks(lo, hi, 4), y0 = tk[0], y1 = tk[tk.length - 1];
      var band0 = (W - 60) / n;
      var maxLines = band0 < 80 ? 3 : 2;
      var m = { t: 22, r: 8, b: 14 + maxLines * 13, l: Math.max(40, tickLabelWidth(tk, fmt) + 12) };
      var pw = W - m.l - m.r, ph = H - m.t - m.b;
      var Y = function (v) { return m.t + ph * (1 - (v - y0) / (y1 - y0)); };
      var band = pw / n, bw = Math.min(64, band * 0.62);
      s = [svgOpen(W, H, c), yAxis(tk, Y, m.l, W - m.r, fmt)];
      segs.forEach(function (g, i) {
        var x = m.l + i * band + (band - bw) / 2;
        var top = Y(Math.max(g.a, g.b)), bot = Y(Math.min(g.a, g.b));
        s.push('<rect x="' + x.toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(1, bot - top).toFixed(1) + '" ' +
          fill(g.kind, c.motif, g.st.tag === 'A' ? 'is-a' : '') + '><title>' + esc(g.st.label + ': ' + (g.st.display || fmt(g.st.value))) + '</title></rect>');
        if (i < n - 1) {
          var yc = Y(g.run).toFixed(1);
          s.push('<line class="g-conn" x1="' + (x + bw).toFixed(1) + '" x2="' + (x + band).toFixed(1) + '" y1="' + yc + '" y2="' + yc + '"/>');
        }
        var disp = g.st.display || fmt(g.st.value);
        var lx = x + bw / 2;
        // a step that takes away is labelled under its bar, so it never collides with the step before it
        var vy = g.kind === 'neg' && bot + 14 < H - m.b ? bot + 13 : top - 6;
        s.push('<text class="t-val' + (g.st.tag === 'A' ? ' t-a' : '') + (g.kind === 'solid' ? ' t-strong' : '') + '" x="' + lx.toFixed(1) + '" y="' + vy.toFixed(1) + '" text-anchor="middle">' + esc(disp) + '</text>');
        var lines = wrap(g.st.label, Math.floor(band / 6.0), maxLines);
        s.push('<text class="t-axis t-wrap" x="' + lx.toFixed(1) + '" y="' + (H - m.b + 14) + '" text-anchor="middle">' + tspans(lines, lx.toFixed(1), 12) + '</text>');
      });
      s.push('</svg>');
    } else {
      W = c.width; var rowH = 40;
      H = n * rowH + 8;
      var labelW = 0;
      var dispW = Math.max.apply(null, steps.map(function (st) { return tw(st.display || '', 11, true); })) + 10;
      var x0 = (lo < 0 ? dispW : 2), x1 = W - dispW;
      var X = function (v) { return x0 + (v - lo) / ((hi - lo) || 1) * (x1 - x0); };
      s = [svgOpen(W, H, c)];
      segs.forEach(function (g, i) {
        var y = 18 + i * rowH, bh = 16;
        // zero line drawn per row, beside the bar only, so it never runs through the step labels
        s.push('<line class="g-zero" x1="' + X(0).toFixed(1) + '" x2="' + X(0).toFixed(1) + '" y1="' + (y - 2) + '" y2="' + (y + bh + 2) + '"/>');
        var l = X(Math.min(g.a, g.b)), r = X(Math.max(g.a, g.b));
        s.push('<text class="t-lab' + (g.kind === 'solid' ? ' t-strong' : '') + '" x="0" y="' + (y - 5).toFixed(1) + '">' + esc(fit(g.st.label, W - 4, 11)) + '</text>');
        s.push('<rect x="' + l.toFixed(1) + '" y="' + y + '" width="' + Math.max(1, r - l).toFixed(1) + '" height="' + bh + '" ' + fill(g.kind, c.motif, g.st.tag === 'A' ? 'is-a' : '') + '><title>' + esc(g.st.label + ': ' + (g.st.display || '')) + '</title></rect>');
        s.push('<text class="t-val' + (g.kind === 'solid' ? ' t-strong' : '') + '" x="' + (r + 5).toFixed(1) + '" y="' + (y + bh / 2 + 4).toFixed(1) + '">' + esc(g.st.display || fmt(g.st.value)) + '</text>');
        if (i < n - 1) {
          var xc = X(g.run).toFixed(1);
          s.push('<line class="g-conn" x1="' + xc + '" x2="' + xc + '" y1="' + (y + bh) + '" y2="' + (y + rowH - 14) + '"/>');
        }
      });
      s.push('</svg>');
    }
    return key + s.join('');
  };

  /* ---- hbars (ranked, diverging for negatives) */
  R.hbars = function (d, c) {
    var rows = d.rows || [];
    var fmt = axisFmt(d.unit);
    var W = Math.max(c.width, 300);
    var vals = rows.map(function (r) { return num(r.value); });
    var lo = Math.min.apply(null, vals.concat([0])), hi = Math.max.apply(null, vals.concat([0]));
    var hasNotes = rows.some(function (r) { return r.note; });
    var fullW = Math.max.apply(null, rows.map(function (r) { return tw(r.label, 11); }).concat([40])) + 12;
    // When labels would be cut short beside the bars (narrow cards, phones), put each label above its bar instead.
    var stack = fullW > W * 0.42;
    var labH = stack ? 15 : 0;
    var rowH = (c.compact ? 24 : 28) + (hasNotes ? 13 : 0) + labH, barH = c.compact ? 12 : 15;
    var labelW = stack ? 0 : clamp(fullW, 80, W * 0.42);
    var dispW = Math.max.apply(null, rows.map(function (r) { return tw(r.display || fmt(r.value), 11, true); }).concat([30])) + 10;
    var x0 = labelW + (lo < 0 ? dispW : (stack ? 1 : 4)), x1 = W - (hi > 0 ? dispW : 4);
    function X(v) { return x0 + (v - lo) / ((hi - lo) || 1) * (x1 - x0); }
    var totalH = d.total ? 34 : 0;
    var H = rows.length * rowH + 8 + totalH;
    var s = [svgOpen(W, H, c)];
    var zx = X(0).toFixed(1);
    rows.forEach(function (r, i) {
      var y = 4 + i * rowH;
      var v = num(r.value);
      var by = y + labH;
      var cy = by + barH / 2;
      var l = X(Math.min(0, v)), rr = X(Math.max(0, v));
      var kind = v < 0 ? 'neg' : (r.style ? styleKind(r.style, 0) : (r.tag === 'A' ? 'outline' : 'solid'));
      if (stack) { s.push('<text class="t-lab" x="0" y="' + (y + 10).toFixed(1) + '">' + esc(fit(r.label, W - 4, 11)) + '<title>' + esc(r.label) + '</title></text>'); }
      else { s.push('<text class="t-lab" x="0" y="' + (cy + 4).toFixed(1) + '">' + esc(fit(r.label, labelW - 10, 11)) + '<title>' + esc(r.label) + '</title></text>'); }
      if (r.note) { s.push('<text class="t-note" x="0" y="' + (cy + 17).toFixed(1) + '">' + esc(fit(r.note, stack ? W - 4 : labelW + (x1 - x0) * 0.6, 10)) + '</text>'); }
      s.push('<rect x="' + l.toFixed(1) + '" y="' + by + '" width="' + Math.max(1, rr - l).toFixed(1) + '" height="' + barH + '" ' + fill(kind, c.motif, r.tag === 'A' ? 'is-a' : '') + '><title>' + esc(r.label + ': ' + (r.display || fmt(v))) + '</title></rect>');
      var disp = (v < 0 ? '▼ ' : '') + (r.display || fmt(v));
      if (v < 0) { s.push('<text class="t-val' + (r.tag === 'A' ? ' t-a' : '') + '" x="' + (l - 5).toFixed(1) + '" y="' + (cy + 4).toFixed(1) + '" text-anchor="end">' + esc(disp) + '</text>'); }
      else { s.push('<text class="t-val' + (r.tag === 'A' ? ' t-a' : '') + '" x="' + (rr + 5).toFixed(1) + '" y="' + (cy + 4).toFixed(1) + '">' + esc(disp) + '</text>'); }
      if (stack) { s.push('<line class="g-zero" x1="' + zx + '" x2="' + zx + '" y1="' + (by - 2) + '" y2="' + (by + barH + 2) + '"/>'); }
    });
    if (!stack) { s.push('<line class="g-zero" x1="' + zx + '" x2="' + zx + '" y1="0" y2="' + (rows.length * rowH + 4) + '"/>'); }
    if (d.total) {
      var ty = rows.length * rowH + 8;
      s.push('<line class="g-axis" x1="0" x2="' + W + '" y1="' + ty + '" y2="' + ty + '"/>');
      s.push('<text class="t-lab t-strong" x="0" y="' + (ty + 20) + '">' + esc(d.total.label || 'Total') + '</text>');
      s.push('<text class="t-val t-strong" x="' + (W - 2) + '" y="' + (ty + 20) + '" text-anchor="end">' + esc(d.total.display || '') + '</text>');
    }
    s.push('</svg>');
    var key = lo < 0 ? keyHtml([{ kind: 'solid', name: 'Above zero' }, { kind: 'neg', name: 'Below zero (hatched, ▼)' }]) : '';
    return key + s.join('');
  };

  /* ---- stacked_bar (horizontal, one bar per category) */
  function bucketKinds(k) {
    var table = { 1: ['solid'], 2: ['outline', 'solid'], 3: ['outline', 'motif', 'solid'], 4: ['outline', 'motif', 'g4', 'solid'],
      5: ['outline', 'g7', 'motif', 'g4', 'solid'], 6: ['outline', 'g7', 'motif', 'g5', 'hatch', 'solid'] };
    if (table[k]) { return table[k]; }
    var out = [];
    for (var i = 0; i < k; i++) { out.push(['outline', 'g7', 'motif', 'g5', 'hatch', 'g3', 'solid'][Math.min(6, Math.round(i * 6 / (k - 1)))]); }
    return out;
  }
  function inkOn(kind) { return kind === 'solid' || kind === 'g1' || kind === 'g2' || kind === 'g3' || kind === 'g4' || kind === 'g5'; }
  R.stacked_bar = function (d, c) {
    var cats = d.categories || [], buckets = d.buckets || [], values = d.values || [];
    var fmt = axisFmt(d.unit, decimalsOf(flat(values)));
    var kinds = bucketKinds(buckets.length);
    var W = Math.max(c.width, 300);
    var sums = cats.map(function (_, i) { return (values[i] || []).reduce(function (a, v) { return a + num(v); }, 0); });
    var maxSum = Math.max.apply(null, sums.concat([1]));
    var totals = cats.map(function (_, i) {
      if (d.totals_display && d.totals_display[i]) { return d.totals_display[i]; }
      if (d.totals && typeof d.totals[i] === 'string') { return d.totals[i]; }
      return fmt(sums[i]);
    });
    var fullL = Math.max.apply(null, cats.map(function (x) { return tw(x, 11); }).concat([40])) + 12;
    var stackL = fullL > W * 0.36; // narrow card: category name on a line above its bar
    var labH = stackL ? 15 : 0;
    var labelW = stackL ? 0 : clamp(fullL, 70, W * 0.36);
    var totW = Math.max.apply(null, totals.map(function (t) { return tw(t, 11, true); }).concat([30])) + 12;
    var rowH = (c.compact ? 30 : 36) + labH, barH = c.compact ? 18 : 22;
    var x0 = labelW, x1 = W - totW;
    var H = cats.length * rowH + 6;
    var s = [svgOpen(W, H, c)];
    cats.forEach(function (cat, i) {
      var y = 3 + i * rowH + labH, acc = 0;
      if (stackL) { s.push('<text class="t-lab" x="0" y="' + (y - 4) + '">' + esc(fit(cat, W - 4, 11)) + '<title>' + esc(cat) + '</title></text>'); }
      else { s.push('<text class="t-lab" x="0" y="' + (y + barH / 2 + 4) + '">' + esc(fit(cat, labelW - 10, 11)) + '<title>' + esc(cat) + '</title></text>'); }
      (values[i] || []).forEach(function (v, j) {
        v = num(v);
        if (v <= 0) { return; }
        var xa = x0 + acc / maxSum * (x1 - x0), xb = x0 + (acc + v) / maxSum * (x1 - x0);
        acc += v;
        var disp = (d.displays && d.displays[i] && d.displays[i][j]) || fmt(v);
        s.push('<rect x="' + xa.toFixed(1) + '" y="' + y + '" width="' + Math.max(0.5, xb - xa).toFixed(1) + '" height="' + barH + '" ' + fill(kinds[j], c.motif) + '><title>' + esc(cat + ' · ' + buckets[j] + ': ' + disp) + '</title></rect>');
        if (xb - xa >= tw(disp, 10, true) + 8) {
          var on = inkOn(kinds[j]);
          s.push('<text class="t-val t-sm' + (on ? ' t-in' : ' t-halo') + '" x="' + ((xa + xb) / 2).toFixed(1) + '" y="' + (y + barH / 2 + 3.5) + '" text-anchor="middle">' + esc(disp) + '</text>');
        }
      });
      s.push('<text class="t-val t-strong" x="' + (W - 2) + '" y="' + (y + barH / 2 + 4) + '" text-anchor="end">' + esc(totals[i]) + '</text>');
    });
    s.push('</svg>');
    var key = keyHtml(buckets.map(function (b, j) { return { kind: kinds[j], motif: c.motif, name: b }; }));
    // A bare name such as "Total sales" gets its figures, so the caption never stands alone without a number.
    var capTxt = d.total_label && !/\d/.test(d.total_label) && d.totals_display ? d.total_label + ': ' + cats.map(function (ct, i) { return ct + ' ' + totals[i]; }).join(' · ') : d.total_label;
    var cap = capTxt ? '<p class="pgd-chart__cap">' + rich(capTxt) + '</p>' : '';
    return key + s.join('') + cap;
  };

  /* ---- heatmap (grid or month calendar) */
  function heatClass(v, lo, hi) {
    if (!isNum(v)) { return -1; }
    if (hi === lo) { return 2; }
    return Math.min(4, Math.max(0, Math.floor((v - lo) / (hi - lo) * 5)));
  }
  function heatLegend(lo, hi, fmt, note) {
    var cells = [0, 1, 2, 3, 4].map(function (k) {
      var a = lo + (hi - lo) * k / 5;
      return '<li><svg class="pgd-sw" viewBox="0 0 14 14" aria-hidden="true"><rect x="1" y="1" width="12" height="12" class="h' + k + '"/></svg><span>' + (k === 0 ? esc(fmt(lo)) : k === 4 ? esc(fmt(hi)) : '') + '</span></li>';
    }).join('');
    return '<div class="pgd-heatkey"><span>Low</span><ul class="pgd-key pgd-key--heat">' + cells + '</ul><span>High</span><span class="pgd-muted">Fuller shade = higher value.' + (note ? ' ' + esc(note) : '') + '</span></div>';
  }
  function cellText(v, disp, fmt, unit) {
    if (disp != null && disp !== '') { return disp; }
    if (!isNum(v)) { return ''; }
    return fmt(v);
  }
  R.heatmap = function (d, c) {
    if (d.calendar) { return calendar(d, c); }
    var rows = d.rows || [], cols = d.cols || [], values = d.values || [];
    var fmt = axisFmt(d.unit, decimalsOf(flat(values)));
    var all = [];
    values.forEach(function (r) { (r || []).forEach(function (v) { if (isNum(v)) { all.push(v); } }); });
    var lo = Math.min.apply(null, all.concat([0])), hi = Math.max.apply(null, all.concat([1]));
    if (all.length) { lo = Math.min.apply(null, all); hi = Math.max.apply(null, all); }
    var labelW = clamp(Math.max.apply(null, rows.map(function (x) { return tw(x, 11); }).concat([30])) + 12, 60, 170);
    var minCell = 26;
    // Narrow card: put each row name on its own line above the cells, so every column fits without scrolling.
    var stackL = c.width < labelW + cols.length * minCell && cols.length * 22 <= c.width;
    if (stackL) { labelW = 0; minCell = 22; }
    var labH = stackL ? 15 : 0;
    var minW = labelW + cols.length * minCell;
    var W = Math.max(c.width, minW);
    var cw = (W - labelW) / Math.max(1, cols.length), ch = c.compact ? 24 : 28;
    var head = 22;
    var H = head + rows.length * (ch + 2 + labH) + 4;
    var s = [svgOpen(W, H, c, minW)];
    var everyCol = Math.max(1, Math.ceil((Math.max.apply(null, cols.map(function (x) { return tw(x, 10.5); }).concat([8])) + 6) / cw));
    cols.forEach(function (cl, j) {
      if (j % everyCol !== 0) { return; }
      s.push('<text class="t-axis" x="' + (labelW + j * cw + cw / 2).toFixed(1) + '" y="14" text-anchor="middle">' + esc(cl) + '</text>');
    });
    rows.forEach(function (rw, i) {
      var y = head + i * (ch + 2 + labH) + labH;
      if (stackL) { s.push('<text class="t-lab" x="0" y="' + (y - 4) + '">' + esc(fit(rw, W - 4, 11)) + '<title>' + esc(rw) + '</title></text>'); }
      else { s.push('<text class="t-lab" x="0" y="' + (y + ch / 2 + 4) + '">' + esc(fit(rw, labelW - 10, 11)) + '<title>' + esc(rw) + '</title></text>'); }
      cols.forEach(function (cl, j) {
        var v = (values[i] || [])[j];
        var k = heatClass(v, lo, hi);
        var x = labelW + j * cw;
        var disp = cellText(v, d.displays && d.displays[i] && d.displays[i][j], fmt, d.unit);
        if (k < 0) {
          s.push('<rect x="' + (x + 1).toFixed(1) + '" y="' + y + '" width="' + (cw - 2).toFixed(1) + '" height="' + ch + '" class="h-null"><title>' + esc(rw + ' · ' + cl + ': no data') + '</title></rect>');
          return;
        }
        s.push('<rect x="' + (x + 1).toFixed(1) + '" y="' + y + '" width="' + (cw - 2).toFixed(1) + '" height="' + ch + '" class="h' + k + '"><title>' + esc(rw + ' · ' + cl + ': ' + disp) + '</title></rect>');
        if (cw >= tw(disp, 10, true) + 6) {
          s.push('<text class="t-val t-sm' + (k >= 2 ? ' t-in' : '') + '" x="' + (x + cw / 2).toFixed(1) + '" y="' + (y + ch / 2 + 3.5) + '" text-anchor="middle">' + esc(disp) + '</text>');
        }
      });
    });
    s.push('</svg>');
    return s.join('') + heatLegend(lo, hi, fmt, d.scale_note);
  };
  function calendar(d, c) {
    var months = d.months && d.months.length ? d.months : [{ month: d.month, cols: d.cols, values: d.values, displays: d.displays, first_day: d.first_day }];
    var fmt = axisFmt(d.unit, decimalsOf([].concat.apply([], months.map(function (mo) { return flat(mo.values); }))));
    var all = [];
    months.forEach(function (mo) { (mo.values || []).forEach(function (r) { (r || []).forEach(function (v) { if (isNum(v)) { all.push(v); } }); }); });
    var lo = all.length ? Math.min.apply(null, all) : 0, hi = all.length ? Math.max.apply(null, all) : 1;
    var many = months.length > 1;
    var per = many ? Math.min(c.width, 7 * 46 + 4) : c.width;
    var cw = clamp(Math.floor((per - 4) / 7), 34, many ? 46 : 84);
    var ch = Math.round(clamp(cw * 0.72, 32, 54));
    var out = months.map(function (mo, mi) {
      var cols = mo.cols || d.cols || ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
      var vals = mo.values || [];
      var W = cw * 7 + 2, head = mo.month ? 40 : 20;
      var H = head + vals.length * (ch + 3) + 2;
      var cc = Object.assign({}, c, { uid: c.uid + '-m' + mi, title: (c.title || '') + (mo.month ? ' · ' + mo.month : '') });
      var s = [svgOpen(W, H, cc).replace('style="width:100%;height:auto"', 'style="width:100%;max-width:' + W + 'px;height:auto"')];
      if (mo.month) { s.push('<text class="t-lab t-strong" x="1" y="14">' + esc(mo.month) + '</text>'); }
      cols.forEach(function (cl, j) { s.push('<text class="t-axis" x="' + (1 + j * cw + cw / 2) + '" y="' + (head - 6) + '" text-anchor="middle">' + esc(cl) + '</text>'); });
      var day = mo.first_day || 1;
      vals.forEach(function (row, i) {
        (row || []).forEach(function (v, j) {
          var x = 1 + j * cw, y = head + i * (ch + 3);
          if (v === null || v === undefined) { return; }
          var k = heatClass(v, lo, hi);
          var disp = cellText(v, mo.displays && mo.displays[i] && mo.displays[i][j], fmt, d.unit);
          if (v === 0 && d.zero_label) { disp = d.zero_label; }
          s.push('<rect x="' + (x + 1) + '" y="' + y + '" width="' + (cw - 3) + '" height="' + ch + '" rx="2" class="' + (k < 0 ? 'h-null' : 'h' + k) + '"><title>' + esc((mo.month ? mo.month + ' ' : 'Day ') + day + ': ' + (k < 0 ? 'no data' : disp)) + '</title></rect>');
          s.push('<text class="t-day' + (k >= 2 ? ' t-in' : '') + '" x="' + (x + 4) + '" y="' + (y + 11) + '">' + day + '</text>');
          if (k >= 0 && cw >= tw(disp, 10, true) + 8) {
            s.push('<text class="t-val t-sm' + (k >= 2 ? ' t-in' : '') + '" x="' + (x + cw / 2 - 1) + '" y="' + (y + ch - 7) + '" text-anchor="middle">' + esc(disp) + '</text>');
          }
          day++;
        });
      });
      s.push('</svg>');
      return '<div class="pgd-cal">' + s.join('') + '</div>';
    }).join('');
    var total = d.total && d.total.display ? '<p class="pgd-chart__cap">' + esc(d.total.label || 'Total') + ': <span class="pgd-fig">' + esc(d.total.display) + '</span></p>' : '';
    return '<div class="pgd-cals">' + out + '</div>' + heatLegend(lo, hi, fmt, d.scale_note) + total;
  }

  /* ---- cohort triangle */
  R.cohort = function (d, c) {
    var cohorts = d.cohorts || [], periods = d.periods || [], values = d.values || [];
    var fmt = axisFmt(d.unit, decimalsOf(flat(values)));
    // when every group starts at the same base (e.g. 100%), shade only the later columns
    var firsts = values.map(function (r) { return (r || [])[0]; });
    var base = firsts.length > 1 && firsts.every(function (v) { return isNum(v) && v === firsts[0]; });
    var all = [];
    values.forEach(function (r) { (r || []).forEach(function (v, j) { if (isNum(v) && !(base && j === 0)) { all.push(v); } }); });
    var lo = all.length ? Math.min.apply(null, all) : 0, hi = all.length ? Math.max.apply(null, all) : 1;
    var labelW = clamp(Math.max.apply(null, cohorts.map(function (x) { return tw(x, 11); }).concat([30])) + 12, 64, 150);
    var minW = labelW + periods.length * 40;
    var W = Math.max(c.width, minW);
    var cw = (W - labelW) / Math.max(1, periods.length), ch = c.compact ? 22 : 26, head = 24;
    var H = head + cohorts.length * (ch + 2) + 2;
    var s = [svgOpen(W, H, c, minW)];
    periods.forEach(function (p, j) { s.push('<text class="t-axis" x="' + (labelW + j * cw + cw / 2).toFixed(1) + '" y="15" text-anchor="middle">' + esc(fit(p, cw - 4, 10.5)) + '</text>'); });
    cohorts.forEach(function (co, i) {
      var y = head + i * (ch + 2);
      s.push('<text class="t-lab" x="0" y="' + (y + ch / 2 + 4) + '">' + esc(fit(co, labelW - 10, 11)) + '</text>');
      periods.forEach(function (p, j) {
        var v = (values[i] || [])[j];
        if (!isNum(v)) { return; }
        var isBase = base && j === 0;
        var k = isBase ? 0 : heatClass(v, lo, hi), x = labelW + j * cw;
        var disp = cellText(v, d.displays && d.displays[i] && d.displays[i][j], fmt, d.unit);
        s.push('<rect x="' + (x + 1).toFixed(1) + '" y="' + y + '" width="' + (cw - 2).toFixed(1) + '" height="' + ch + '" class="' + (isBase ? 'h-base' : 'h' + k) + '"><title>' + esc(co + ' · ' + p + ': ' + disp) + '</title></rect>');
        if (cw >= tw(disp, 10, true) + 6) { s.push('<text class="t-val t-sm' + (k >= 2 ? ' t-in' : '') + '" x="' + (x + cw / 2).toFixed(1) + '" y="' + (y + ch / 2 + 3.5) + '" text-anchor="middle">' + esc(disp) + '</text>'); }
      });
    });
    s.push('</svg>');
    return s.join('') + heatLegend(lo, hi, fmt, (base ? 'First column is the starting point (' + fmt(firsts[0]) + '), not shaded. ' : '') + (d.scale_note || 'Blank cells: not happened yet.'));
  };

  /* ---- 2D frame for quadrant and scatter */
  function frame2d(d, c, xs, ys, extraX, extraY, padFrac) {
    var W = Math.max(c.width, 300);
    var H = Math.round(clamp(W * 0.62, 260, c.compact ? 300 : 430));
    var fx = axisFmt(d.x_unit), fy = axisFmt(d.y_unit);
    function dom(vals, extra, range) {
      if (range && range.length === 2) { return range; }
      var lo = Math.min.apply(null, vals.concat(extra)), hi = Math.max.apply(null, vals.concat(extra));
      var pad = (hi - lo || Math.abs(hi) || 1) * (padFrac || 0.1);
      return [lo - pad, hi + pad];
    }
    var dx = dom(xs, extraX, d.x_range), dy = dom(ys, extraY, d.y_range);
    var tx = ticks(dx[0], dx[1], W < 480 ? 3 : 5), ty = ticks(dy[0], dy[1], 4);
    tx = tx.filter(function (t) { return t >= dx[0] - 1e-9 && t <= dx[1] + 1e-9; });
    ty = ty.filter(function (t) { return t >= dy[0] - 1e-9 && t <= dy[1] + 1e-9; });
    var m = { t: 12, r: 14, b: 44, l: Math.max(44, tickLabelWidth(ty.length ? ty : [0], fy) + 26) };
    var pw = W - m.l - m.r, ph = H - m.t - m.b;
    var F = { W: W, H: H, m: m, pw: pw, ph: ph, fx: fx, fy: fy,
      X: function (v) { return m.l + (v - dx[0]) / (dx[1] - dx[0]) * pw; },
      Y: function (v) { return m.t + ph * (1 - (v - dy[0]) / (dy[1] - dy[0])); } };
    var s = [];
    s.push('<rect class="g-plot" x="' + m.l + '" y="' + m.t + '" width="' + pw + '" height="' + ph + '"/>');
    tx.forEach(function (t) {
      var x = F.X(t).toFixed(1);
      s.push('<line class="g-grid" x1="' + x + '" x2="' + x + '" y1="' + m.t + '" y2="' + (H - m.b) + '"/>');
      s.push('<text class="t-axis" x="' + x + '" y="' + (H - m.b + 14) + '" text-anchor="middle">' + esc(fx(t)) + '</text>');
    });
    ty.forEach(function (t) {
      var y = F.Y(t).toFixed(1);
      s.push('<line class="g-grid" x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + y + '" y2="' + y + '"/>');
      s.push('<text class="t-axis" x="' + (m.l - 6) + '" y="' + (Number(y) + 3.5) + '" text-anchor="end">' + esc(fy(t)) + '</text>');
    });
    s.push('<text class="t-lab" x="' + (m.l + pw / 2).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(fit(d.x_label || '', pw, 11)) + '</text>');
    s.push('<text class="t-lab" transform="translate(12 ' + (m.t + ph / 2).toFixed(1) + ') rotate(-90)" text-anchor="middle">' + esc(fit(d.y_label || '', ph, 11)) + '</text>');
    F.grid = s.join('');
    return F;
  }
  function pointLabels(F, pts, s, obstacles) {
    var placed = (obstacles || []).slice();
    pts.forEach(function (p) {
      var right = p.cx < F.W - F.m.r - tw(p.label, 11) - 14;
      var lx = right ? p.cx + p.r + 4 : p.cx - p.r - 4;
      var ly = p.cy + 4;
      var box = { x: right ? lx : lx - tw(p.label, 11), w: tw(p.label, 11), y: ly - 10, h: 13 };
      var tries = 0;
      var hit = function () { return placed.some(function (b) { return !(box.x + box.w < b.x || b.x + b.w < box.x || box.y + box.h < b.y || b.y + b.h < box.y); }); };
      while (tries < 8 && hit()) {
        ly += (tries % 2 === 0 ? 1 : -1) * (tries + 1) * 7; box.y = ly - 10; tries++;
      }
      if (hit()) {
        // try the other side of the point, but only if the label still fits inside the chart
        var r2 = !right, lx2 = r2 ? p.cx + p.r + 4 : p.cx - p.r - 4, w2 = tw(p.label, 11);
        var x2 = r2 ? lx2 : lx2 - w2;
        if (x2 >= 2 && x2 + w2 <= F.W - 2) {
          var save = { right: right, lx: lx, ly: ly, box: box };
          right = r2; lx = lx2; ly = p.cy + 4;
          box = { x: x2, w: w2, y: ly - 10, h: 13 }; tries = 0;
          while (tries < 8 && hit()) { ly += (tries % 2 === 0 ? 1 : -1) * (tries + 1) * 7; box.y = ly - 10; tries++; }
          if (hit()) { right = save.right; lx = save.lx; ly = save.ly; box = save.box; }
        }
      }
      placed.push(box);
      s.push('<text class="t-lab t-strong t-halo' + (p.tag === 'A' ? ' t-a' : '') + '" x="' + lx.toFixed(1) + '" y="' + ly.toFixed(1) + '" text-anchor="' + (right ? 'start' : 'end') + '">' + esc(p.label) + '</text>');
    });
  }

  /* ---- quadrant */
  R.quadrant = function (d, c) {
    var pts = d.points || [];
    var xs = pts.map(function (p) { return num(p.x); }), ys = pts.map(function (p) { return num(p.y); });
    var F = frame2d(d, c, xs, ys, [num(d.x_split)], [num(d.y_split)], 0.18);
    var s = [svgOpen(F.W, F.H, c), F.grid];
    var sx = F.X(num(d.x_split)), sy = F.Y(num(d.y_split));
    var obstacles = [];
    var m = F.m, W = F.W, H = F.H;
    var hl = d.highlight != null ? d.highlight : d.bad_quadrant;
    if (hl != null && hl >= 0 && hl <= 3) {
      var qx = hl % 2 === 0 ? m.l : sx, qy = hl < 2 ? m.t : sy;
      var qw = hl % 2 === 0 ? sx - m.l : W - m.r - sx, qh = hl < 2 ? sy - m.t : H - m.b - sy;
      s.push('<rect class="f-soft" x="' + qx.toFixed(1) + '" y="' + qy.toFixed(1) + '" width="' + qw.toFixed(1) + '" height="' + qh.toFixed(1) + '" fill="url(#pgd-p-neg)"/>');
    }
    s.push('<line class="g-split" x1="' + sx.toFixed(1) + '" x2="' + sx.toFixed(1) + '" y1="' + m.t + '" y2="' + (H - m.b) + '"/>');
    s.push('<line class="g-split" x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + sy.toFixed(1) + '" y2="' + sy.toFixed(1) + '"/>');
    var q = d.quadrants || [];
    var narrowQ = W < 500;
    var halfW = Math.max(60, Math.min(sx - m.l, W - m.r - sx) - 12);
    var maxChars = Math.floor(halfW / 6.2);
    var corner = ['↖', '↗', '↙', '↘'];
    var maxSize = Math.max.apply(null, pts.map(function (p) { return num(p.size); }).concat([1]));
    // Optional break-even line (for example margin = cost to serve). Points below it get a ▼ so status is never shown by shade alone.
    var ln = d.line && d.line.from && d.line.to ? d.line : null;
    var below = function () { return false; };
    if (ln) {
      var lx1 = F.X(num(ln.from[0])), ly1 = F.Y(num(ln.from[1])), lx2 = F.X(num(ln.to[0])), ly2 = F.Y(num(ln.to[1]));
      var ldx = num(ln.to[0]) - num(ln.from[0]), ldy = num(ln.to[1]) - num(ln.from[1]);
      below = function (p) { return ldx * (num(p.y) - num(ln.from[1])) - ldy * (num(p.x) - num(ln.from[0])) < 0; };
      var qclip = c.uid + '-qclip';
      s.push('<defs><clipPath id="' + qclip + '"><rect x="' + m.l + '" y="' + m.t + '" width="' + F.pw + '" height="' + F.ph + '"/></clipPath></defs>');
      s.push('<g clip-path="url(#' + qclip + ')"><line class="g-breakeven" x1="' + lx1.toFixed(1) + '" y1="' + ly1.toFixed(1) + '" x2="' + lx2.toFixed(1) + '" y2="' + ly2.toFixed(1) + '"/></g>');
    }
    var drawn = pts.map(function (p) {
      var rel = p.size != null ? Math.sqrt(num(p.size) / maxSize) : null;
      var r = rel != null ? (narrowQ ? 3 + 6 * rel : 4 + 11 * rel) : (narrowQ ? 5 : 6);
      var bl = ln ? below(p) : false;
      return { cx: F.X(num(p.x)), cy: F.Y(num(p.y)), r: r, label: (bl ? '\u25bc ' : '') + p.label, tag: p.tag, display: p.display, below: bl };
    });
    var cornerPos = [[m.l + 8, m.t + 16, 'start'], [W - m.r - 8, m.t + 16, 'end'], [m.l + 8, H - m.b - 22, 'start'], [W - m.r - 8, H - m.b - 22, 'end']];
    var boxes = cornerPos.map(function (pos, i) {
      if (!q[i]) { return null; }
      var lines = wrap((i === hl ? '! ' : '') + q[i], maxChars, 2);
      var y = i >= 2 && lines.length > 1 ? pos[1] - 6 : pos[1];
      var wmax = Math.max.apply(null, lines.map(function (l) { return tw(l, 11); }));
      return { lines: lines, y: y, x: pos[2] === 'end' ? pos[0] - wmax : pos[0], w: wmax, by: y - 11, h: lines.length * 13 + 2 };
    });
    // If a dot would cover a corner name, the names move to a key under the chart (corner arrows stay in the plot).
    var useKey = narrowQ || boxes.some(function (b) {
      return b && drawn.some(function (p) { return p.cx + p.r > b.x - 2 && p.cx - p.r < b.x + b.w + 2 && p.cy + p.r > b.by - 2 && p.cy - p.r < b.by + b.h + 2; });
    });
    cornerPos.forEach(function (pos, i) {
      if (!q[i]) { return; }
      if (useKey) {
        obstacles.push({ x: pos[2] === 'end' ? pos[0] - 12 : pos[0], w: 12, y: pos[1] - 11, h: 14 });
        s.push('<text class="t-quad t-halo" x="' + pos[0] + '" y="' + pos[1] + '" text-anchor="' + pos[2] + '">' + corner[i] + '</text>');
        return;
      }
      var b = boxes[i];
      obstacles.push({ x: b.x, w: b.w, y: b.by, h: b.h });
      s.push('<text class="t-quad t-halo" x="' + pos[0] + '" y="' + b.y + '" text-anchor="' + pos[2] + '">' + tspans(b.lines, pos[0], 13) + '</text>');
    });
    drawn.slice().sort(function (a, b) { return b.r - a.r; }).forEach(function (p) {
      s.push('<circle class="' + (p.tag === 'A' ? 'p-pt-a' : 'p-pt') + '" cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1) + '" r="' + p.r.toFixed(1) + '"><title>' + esc(p.label + (p.display ? ': ' + p.display : '')) + '</title></circle>');
    });
    pointLabels(F, drawn, s, obstacles);
    s.push('</svg>');
    var note = pts.some(function (p) { return p.size != null; }) ? '<p class="pgd-chart__cap">Circle size shows ' + esc(d.size_label || 'size of business') + '.</p>' : '';
    if (ln) { note += '<p class="pgd-chart__cap"><span aria-hidden="true">\u2571</span> Diagonal line: ' + esc(ln.label || 'break-even') + '. \u25bc ' + esc(ln.below_label || 'below the line') + '.</p>'; }
    var qkey = useKey ? '<ul class="pgd-quadkey">' + q.map(function (t, i) { return t ? '<li><span aria-hidden="true">' + corner[i] + '</span> ' + (i === hl ? '<b>' + esc(t) + '</b> (shaded)' : esc(t)) + '</li>' : ''; }).join('') + '</ul>' : '';
    return s.join('') + qkey + note;
  };

  /* ---- scatter with break-even line */
  R.scatter = function (d, c) {
    var pts = d.points || [];
    var ln = d.line || null;
    var xs = pts.map(function (p) { return num(p.x); }), ys = pts.map(function (p) { return num(p.y); });
    var F = frame2d(d, c, xs, ys, [], []);
    var s = [svgOpen(F.W, F.H, c)];
    var m = F.m, W = F.W, H = F.H;
    var clip = c.uid + '-clip';
    s.push('<defs><clipPath id="' + clip + '"><rect x="' + m.l + '" y="' + m.t + '" width="' + F.pw + '" height="' + F.ph + '"/></clipPath></defs>');
    s.push(F.grid);
    var side = function () { return 1; };
    var lineBox = null;
    if (ln && ln.from && ln.to) {
      var x1 = F.X(num(ln.from[0])), y1 = F.Y(num(ln.from[1])), x2 = F.X(num(ln.to[0])), y2 = F.Y(num(ln.to[1]));
      var dxv = num(ln.to[0]) - num(ln.from[0]), dyv = num(ln.to[1]) - num(ln.from[1]);
      side = function (p) { return dxv * (num(p.y) - num(ln.from[1])) - dyv * (num(p.x) - num(ln.from[0])) >= 0 ? 1 : -1; };
      s.push('<g clip-path="url(#' + clip + ')"><line class="g-breakeven" x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) + '"/></g>');
      // put the line's label where it is farthest from any point, rotated with the line
      var ang = Math.atan2(y2 - y1, x2 - x1) * 180 / Math.PI;
      var lab = ln.label || 'Break-even', lw0 = tw(lab, 11);
      var best = null, bestScore = -1;
      for (var tt = 0.05; tt <= 0.951; tt += 0.05) {
        var px = x1 + (x2 - x1) * tt, py = y1 + (y2 - y1) * tt;
        if (px < m.l + lw0 + 6 || px > W - m.r - 6 || py < m.t + 16 || py > H - m.b - 6) { continue; }
        var cxm = px - lw0 / 2, cym = py - 10;
        var score = Math.min.apply(null, pts.map(function (p) { var dx = F.X(num(p.x)) - cxm, dy = F.Y(num(p.y)) - cym; return Math.sqrt(dx * dx + dy * dy * 4); }).concat([9999]));
        if (score > bestScore) { bestScore = score; best = [px, py]; }
      }
      if (best && W >= 500) {
        s.push('<text class="t-lab t-strong t-halo" transform="translate(' + best[0].toFixed(1) + ' ' + (best[1] - 6).toFixed(1) + ') rotate(' + ang.toFixed(1) + ')" text-anchor="end">' + esc(lab) + '</text>');
        lineBox = { x: best[0] - lw0, w: lw0, y: best[1] - 18, h: 14 };
      }
      if (ln.above_label) { s.push('<text class="t-quad" x="' + (m.l + 8) + '" y="' + (m.t + 16) + '">▲ ' + esc(ln.above_label) + '</text>'); }
      if (ln.below_label) { s.push('<text class="t-quad" x="' + (W - m.r - 8) + '" y="' + (H - m.b - 10) + '" text-anchor="end">▼ ' + esc(ln.below_label) + '</text>'); }
    }
    var drawn = pts.map(function (p) {
      var below = ln ? side(p) < 0 : false;
      return { cx: F.X(num(p.x)), cy: F.Y(num(p.y)), r: 5.5, label: (below ? '▼ ' : '') + p.label, tag: p.tag, below: below, display: p.display };
    });
    var obs = lineBox ? [lineBox] : [];
    if (ln && ln.above_label) { obs.push({ x: m.l + 8, w: tw('▲ ' + ln.above_label, 11), y: m.t + 5, h: 13 }); }
    if (ln && ln.below_label) { var bw0 = tw('▼ ' + ln.below_label, 11); obs.push({ x: W - m.r - 8 - bw0, w: bw0, y: H - m.b - 21, h: 13 }); }
    drawn.forEach(function (p) {
      var cls = p.below ? 'p-pt-neg' : (p.tag === 'A' ? 'p-pt-a' : 'p-pt');
      s.push('<circle class="' + cls + '" cx="' + p.cx.toFixed(1) + '" cy="' + p.cy.toFixed(1) + '" r="' + p.r + '"' + (p.below ? ' fill="url(#pgd-p-neg)"' : '') + '><title>' + esc(p.label + (p.display ? ': ' + p.display : '')) + '</title></circle>');
    });
    pointLabels(F, drawn, s, obs);
    s.push('</svg>');
    var keyItems = ln ? [{ kind: 'solid', name: 'On the good side of the line' }, { kind: 'neg', name: 'On the losing side (hatched, ▼)' }] : [];
    if (ln && W < 500) { keyItems.unshift({ line: 'dashed', name: ln.label || 'Break-even' }); }
    return keyHtml(keyItems) + s.join('');
  };

  /* ---- bullet (actual vs target) */
  R.bullet = function (d, c) {
    var rows = d.rows || [];
    var W = Math.max(c.width, 260);
    var narrow = W < 440;
    var rowH = narrow ? 62 : (c.compact ? 42 : 48);
    var H = rows.length * rowH + 4;
    var s = [svgOpen(W, H, c)];
    rows.forEach(function (r, i) {
      var y = 2 + i * rowH;
      var max = num(r.max) || Math.max(num(r.actual), num(r.target)) * 1.2 || 1;
      var X = function (v) { return clamp(v / max, 0, 1) * (W - 2); };
      var tPre = /^[A-Za-z]/.test(String(r.target_display || '')) ? '' : 'Target '; // "Allowance 1.2%" already names itself
      var right = (r.display || '') + (r.target_display ? '   ' + tPre + r.target_display : '');
      var status = '';
      if (r.better === 'lower' && num(r.actual) > num(r.target)) { status = '▲ above target'; }
      if (r.better === 'higher' && num(r.actual) < num(r.target)) { status = '▼ below target'; }
      if (r.status_text) { status = r.status_text; }
      var rightW = tw(right, 11, true) + (status ? tw(status, 10.5) + 10 : 0);
      var vy = narrow ? y + 28 : y + 12;
      s.push('<text class="t-lab t-strong" x="0" y="' + (y + 12) + '">' + esc(fit(r.label, narrow ? W - 4 : W - rightW - 14, 11)) + '<title>' + esc(r.label) + '</title></text>');
      s.push('<text class="t-val" x="' + (narrow ? 0 : W - 2) + '" y="' + vy + '" text-anchor="' + (narrow ? 'start' : 'end') + '">' +
        '<tspan class="t-strong">' + esc(r.display || '') + '</tspan>' + (r.target_display ? '<tspan class="t-muted">   ' + tPre + esc(r.target_display) + '</tspan>' : '') +
        (status ? '<tspan>   </tspan><tspan class="t-lab t-strong">' + esc(status) + '</tspan>' : '') + '</text>');
      var by = narrow ? y + 36 : y + 20;
      s.push('<rect class="f-g8" x="0" y="' + by + '" width="' + (W - 2) + '" height="16"/>');
      s.push('<rect ' + fill(r.tag === 'A' ? 'outline' : 'solid', c.motif, r.tag === 'A' ? 'is-a' : '') + ' x="0" y="' + (by + 4) + '" width="' + Math.max(1, X(num(r.actual))).toFixed(1) + '" height="8"><title>' + esc(r.label + ': ' + (r.display || '') + (r.target_display ? ', target ' + r.target_display : '')) + '</title></rect>');
      var tx = X(num(r.target));
      s.push('<rect class="f-target" x="' + Math.max(0, tx - 1.5).toFixed(1) + '" y="' + (by - 3) + '" width="3" height="22"/>');
    });
    s.push('</svg>');
    return keyHtml([{ kind: 'solid', name: 'Actual' }, { kind: 'g8', name: 'Scale' }]).replace('</ul>', '<li><svg class="pgd-sw" viewBox="0 0 14 14" aria-hidden="true"><rect x="5.5" y="0" width="3" height="14" class="f-target"/></svg><span>Target</span></li></ul>') + s.join('');
  };

  /* ---- timeline */
  R.timeline = function (d, c) {
    var axis = d.axis || [], items = d.items || [];
    var N = Math.max(1, axis.length);
    var W0 = Math.max(c.width, 300);
    var hasNotes = items.some(function (it) { return it.note; });
    var noteCol = hasNotes && W0 >= 600;
    var labelW = clamp(Math.max.apply(null, items.map(function (it) { return tw(it.label, 11); }).concat([40])) + 12, 80, Math.min(260, W0 * 0.3));
    var noteW = noteCol ? clamp(Math.max.apply(null, items.map(function (it) { return tw(it.note || '', 10.5, true); })) + 12, 70, 210) : 0;
    var minW = labelW + noteW + N * 14 + 10;
    var W = Math.max(W0, minW);
    var x0 = labelW, x1 = W - noteW - 6;
    function X(v) { return x0 + clamp(num(v), 0, N) / N * (x1 - x0); }
    var rowH = (c.compact ? 30 : 34) + (hasNotes && !noteCol ? 12 : 0), barH = c.compact ? 14 : 16, head = 20;
    var H = head + items.length * rowH + 4;
    var s = [svgOpen(W, H, c, minW)];
    var bucket = (x1 - x0) / N;
    var every = Math.max(1, Math.ceil((Math.max.apply(null, axis.map(function (a) { return tw(a, 10.5); }).concat([8])) + 6) / bucket));
    for (var k = 0; k <= N; k++) {
      var gx = X(k).toFixed(1);
      s.push('<line class="g-grid" x1="' + gx + '" x2="' + gx + '" y1="' + (head - 4) + '" y2="' + (H - 2) + '"/>');
    }
    axis.forEach(function (a, i) {
      if (i % every !== 0) { return; }
      s.push('<text class="t-axis" x="' + (X(i) + bucket / 2).toFixed(1) + '" y="12" text-anchor="middle">' + esc(a) + '</text>');
    });
    var keyMap = {}, keyOrder = [];
    // "In store 96 days" -> stem "In store" (legend, once per style) + rest "96 days" (written in the bar)
    function stemOf(l) { var m = String(l || '').match(/^(.*?)[\s:·–-]*\d/); return m && m[1].trim() ? m[1].trim() : String(l || ''); }
    function restOf(l) { var st = stemOf(l); return String(l || '').slice(st.length).replace(/^[\s:·–-]+/, '').trim(); }
    items.forEach(function (it, i) {
      var y = head + i * rowH + 4;
      s.push('<text class="t-lab t-strong" x="0" y="' + (y + barH / 2 + 4) + '">' + esc(fit(it.label, labelW - 10, 11)) + '<title>' + esc(it.label) + '</title></text>');
      if (it.note && !noteCol) { s.push('<text class="t-note" x="0" y="' + (y + barH / 2 + 17) + '">' + esc(fit(it.note, labelW + (x1 - x0) - 8, 10)) + '</text>'); }
      if (it.note && noteCol) { s.push('<text class="t-val t-sm" x="' + (W - noteW + 4) + '" y="' + (y + barH / 2 + 4) + '">' + esc(fit(it.note, noteW - 6, 10.5)) + '</text>'); }
      (it.segments || []).forEach(function (sg) {
        var a = X(sg.from), b = X(sg.to);
        var kind = sg.style === 'hatched' || sg.style === 'hatch' ? 'motif' : (sg.style === 'outline' ? 'outline' : (sg.style === 'neg' ? 'neg' : 'solid'));
        if (sg.label) {
          var stem = stemOf(sg.label);
          if (!keyMap[kind]) { keyMap[kind] = []; keyOrder.push(kind); }
          if (keyMap[kind].indexOf(stem) < 0) { keyMap[kind].push(stem); }
        }
        s.push('<rect x="' + a.toFixed(1) + '" y="' + y + '" width="' + Math.max(2, b - a).toFixed(1) + '" height="' + barH + '" ' + fill(kind, c.motif, sg.tag === 'A' ? 'is-a' : '') + '><title>' + esc(it.label + ' · ' + (sg.label || '') + (sg.display ? ': ' + sg.display : '')) + '</title></rect>');
        var inBar = sg.display || restOf(sg.label);
        if (inBar && b - a >= tw(inBar, 10, true) + 8) {
          s.push('<text class="t-val t-sm' + (kind === 'solid' ? ' t-in' : ' t-halo') + '" x="' + ((a + b) / 2).toFixed(1) + '" y="' + (y + barH / 2 + 3.5) + '" text-anchor="middle">' + esc(inBar) + '</text>');
        }
      });
    });
    s.push('</svg>');
    var key = keyHtml(keyOrder.map(function (k) { return { kind: k, motif: c.motif, name: keyMap[k].slice(0, 3).join(' / ') + (keyMap[k].length > 3 ? ' …' : '') }; }));
    var cap = d.axis_label ? '<p class="pgd-chart__cap">' + esc(d.axis_label) + '</p>' : '';
    return key + s.join('') + cap;
  };

  /* ---- flow (simplified Sankey) */
  R.flow = function (d, c) {
    var src = d.sources || [], snk = d.sinks || [];
    var tS = src.reduce(function (a, x) { return a + num(x.value); }, 0), tK = snk.reduce(function (a, x) { return a + num(x.value); }, 0);
    var total = Math.max(tS, tK, 1);
    var minW = 340;
    var W = Math.max(c.width, minW);
    var narrowF = W < 540;
    var maxN = Math.max(src.length, snk.length, 1);
    var gap = 10, H = Math.max(220, maxN * (narrowF ? 56 : 44) + 24);
    // The middle name sits in its own band above the chart, wrapped to stay between the two label columns.
    var midLines = [], topPad = 0;
    var avail = H - 20;
    var k = Math.min((avail - gap * (src.length - 1)) / total, (avail - gap * (snk.length - 1)) / total);
    var labL = clamp(Math.max.apply(null, src.map(function (x) { return Math.max(tw(x.label, 11), tw(x.display, 11, true)); }).concat([40])) + 20, 96, narrowF ? W * 0.31 : Math.min(250, W * 0.25));
    var labR = clamp(Math.max.apply(null, snk.map(function (x) { return Math.max(tw('▼ ' + x.label, 11), tw(x.display, 11, true)); }).concat([40])) + 20, 106, narrowF ? W * 0.34 : Math.min(300, W * 0.3));
    var nw = 12;
    var xS = labL, xM = W / 2 - nw / 2, xK = W - labR - nw;
    if (d.middle && d.middle.label && !narrowF) {
      var midW = Math.max(80, 2 * Math.min(xM - xS, xK - xM) - 24);
      midLines = wrap(d.middle.label + (d.middle.display ? ' · ' + d.middle.display : ''), Math.floor(midW / 6.4), 3);
      topPad = midLines.length * 13 + 6;
      H += topPad;
    }
    var s = [svgOpen(W, H, c, minW)];
    function stack(list) {
      var used = list.reduce(function (a, x) { return a + num(x.value) * k; }, 0) + gap * (list.length - 1);
      var y = 10 + topPad + (avail - used) / 2;
      return list.map(function (x) { var h = num(x.value) * k; var r = { y: y, h: h, item: x }; y += h + gap; return r; });
    }
    var S = stack(src), K = stack(snk);
    var mh = total * k, my = 10 + topPad + (avail - mh) / 2;
    function band(xa, ya, ha, xb, yb, hb, cls, extra) {
      var cx = (xa + xb) / 2;
      return '<path class="' + cls + '"' + (extra || '') + ' d="M' + xa.toFixed(1) + ' ' + ya.toFixed(1) + 'C' + cx.toFixed(1) + ' ' + ya.toFixed(1) + ' ' + cx.toFixed(1) + ' ' + yb.toFixed(1) + ' ' + xb.toFixed(1) + ' ' + yb.toFixed(1) +
        'L' + xb.toFixed(1) + ' ' + (yb + hb).toFixed(1) + 'C' + cx.toFixed(1) + ' ' + (yb + hb).toFixed(1) + ' ' + cx.toFixed(1) + ' ' + (ya + ha).toFixed(1) + ' ' + xa.toFixed(1) + ' ' + (ya + ha).toFixed(1) + 'Z"/>';
    }
    var accM = my;
    S.forEach(function (n) { s.push(band(xS + nw, n.y, n.h, xM, accM, n.h, 'f-link')); accM += n.h; });
    accM = my;
    K.forEach(function (n) {
      var lose = n.item.kind === 'lose';
      s.push(band(xM + nw, accM, n.h, xK, n.y, n.h, lose ? 'f-link f-link-lose' : 'f-link', lose ? ' fill="url(#pgd-p-neg)"' : ''));
      accM += n.h;
    });
    // A label that does not fit goes on two lines (the first line sits above), so it is never cut short.
    function twoLines(text, px, x) {
      var lines = wrap(text, Math.floor((px - 4) / (narrowF ? 7.2 : 6.6)), narrowF ? 3 : 2); // bold names run wider; leave room on phones
      if (lines.length < 2) { return esc(lines[0] || ''); }
      return lines.map(function (l, i) { return '<tspan x="' + x + '" dy="' + (i === 0 ? -12 * (lines.length - 1) : 12) + '">' + esc(l) + '</tspan>'; }).join('');
    }
    function placeLabels(nodes) {
      var items = nodes.map(function (n) { return { y: n.y + n.h / 2, c: n.y + n.h / 2, n: n }; });
      spread(items, narrowF ? 52 : 40, (narrowF ? 34 : 22) + topPad, H - 12);
      return items;
    }
    placeLabels(S).forEach(function (it) {
      var n = it.n;
      s.push('<rect class="f-solid" x="' + xS + '" y="' + n.y.toFixed(1) + '" width="' + nw + '" height="' + Math.max(1, n.h).toFixed(1) + '"><title>' + esc(n.item.label + ': ' + (n.item.display || '')) + '</title></rect>');
      if (Math.abs(it.y - it.c) > 3) { s.push('<path class="g-leader" d="M' + (xS - 2) + ' ' + it.c.toFixed(1) + 'L' + (xS - 11) + ' ' + it.y.toFixed(1) + '"/>'); }
      s.push('<text class="t-lab" x="' + (xS - 14) + '" y="' + (it.y - 2).toFixed(1) + '" text-anchor="end">' + twoLines(n.item.label, labL - 18, xS - 14) + '</text>');
      s.push('<text class="t-val t-strong" x="' + (xS - 14) + '" y="' + (it.y + 11).toFixed(1) + '" text-anchor="end">' + esc(n.item.display || '') + '</text>');
    });
    s.push('<rect class="f-solid" x="' + xM.toFixed(1) + '" y="' + my.toFixed(1) + '" width="' + nw + '" height="' + mh.toFixed(1) + '"/>');
    if (midLines.length) {
      var mx = (xM + nw / 2).toFixed(1);
      s.push('<text class="t-lab t-strong" x="' + mx + '" y="14" text-anchor="middle">' + tspans(midLines, mx, 13) + '</text>');
    }
    placeLabels(K).forEach(function (it) {
      var n = it.n;
      var lose = n.item.kind === 'lose';
      s.push('<rect ' + fill(lose ? 'neg' : 'solid', c.motif) + ' x="' + xK.toFixed(1) + '" y="' + n.y.toFixed(1) + '" width="' + nw + '" height="' + Math.max(1, n.h).toFixed(1) + '"><title>' + esc(n.item.label + ': ' + (n.item.display || '')) + '</title></rect>');
      if (Math.abs(it.y - it.c) > 3) { s.push('<path class="g-leader" d="M' + (xK + nw + 2) + ' ' + it.c.toFixed(1) + 'L' + (xK + nw + 11) + ' ' + it.y.toFixed(1) + '"/>'); }
      s.push('<text class="t-lab' + (lose ? ' t-strong' : '') + '" x="' + (xK + nw + 14).toFixed(1) + '" y="' + (it.y - 2).toFixed(1) + '">' + twoLines((lose ? '▼ ' : '') + n.item.label, labR - 18, (xK + nw + 14).toFixed(1)) + '</text>');
      s.push('<text class="t-val t-strong" x="' + (xK + nw + 14).toFixed(1) + '" y="' + (it.y + 11).toFixed(1) + '">' + esc(n.item.display || '') + '</text>');
    });
    s.push('</svg>');
    var hasLose = snk.some(function (x) { return x.kind === 'lose'; });
    var midCap = narrowF && d.middle && d.middle.label ? '<p class="pgd-chart__cap">Middle bar: ' + esc(d.middle.label) + (d.middle.display ? ' · ' + esc(d.middle.display) : '') + '.</p>' : '';
    var key = hasLose ? keyHtml([{ kind: 'solid', name: d.keep_label || 'Kept or spent as planned' }, { kind: 'neg', name: d.lose_label || 'Lost or tied up (hatched, ▼)' }]) : '';
    return key + s.join('') + midCap;
  };

  /* ---- funnel */
  R.funnel = function (d, c) {
    var st = d.stages || [];
    var W = Math.max(c.width, 280);
    var first = Math.max(num(st[0] && st[0].value), 1);
    var hasNotes = st.some(function (x) { return x.note; });
    var fullW = Math.max.apply(null, st.map(function (x) { return tw(x.label, 11); }).concat([40])) + 12;
    // Narrow cards: each stage name and figure go on a line above its bar, so names are never cut short.
    var stack = fullW > W * 0.34;
    var labH = stack ? 16 : 0;
    var rowH = (c.compact ? 32 : 36) + (hasNotes ? 12 : 0) + labH, barH = c.compact ? 18 : 22;
    var labelW = stack ? 0 : clamp(fullW, 80, W * 0.34);
    var dispW = stack ? 0 : clamp(Math.max.apply(null, st.map(function (x) { return tw(x.display, 11, true); }).concat([30])) + 12, 50, W * 0.3);
    var bx0 = labelW, bx1 = W - dispW, bw = bx1 - bx0, mid = bx0 + bw / 2;
    var H = st.length * rowH + 4;
    var s = [svgOpen(W, H, c)];
    st.forEach(function (x, i) {
      var y0 = 2 + i * rowH, y = y0 + labH, w = Math.max(3, num(x.value) / first * bw);
      if (stack) {
        var dw = tw(x.display, 11, true) + 10;
        s.push('<text class="t-lab t-strong" x="0" y="' + (y0 + 11) + '">' + esc(fit(x.label, W - dw - 4, 11)) + '<title>' + esc(x.label) + '</title></text>');
        s.push('<text class="t-val t-strong" x="' + (W - 2) + '" y="' + (y0 + 11) + '" text-anchor="end">' + esc(x.display || '') + '</text>');
      } else {
        s.push('<text class="t-lab t-strong" x="0" y="' + (y + barH / 2 + 4) + '">' + esc(fit(x.label, labelW - 10, 11)) + '<title>' + esc(x.label) + '</title></text>');
      }
      if (x.note) { s.push('<text class="t-note" x="0" y="' + (y + barH / 2 + 17) + '">' + esc(fit(x.note, stack ? W - 4 : labelW + bw * 0.5, 10)) + '</text>'); }
      s.push('<rect ' + fill(x.tag === 'A' ? 'outline' : (i === st.length - 1 && st.length > 1 ? 'motif' : 'solid'), c.motif, x.tag === 'A' ? 'is-a' : '') + ' x="' + (mid - w / 2).toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + barH + '"><title>' + esc(x.label + ': ' + (x.display || '')) + '</title></rect>');
      if (i > 0 && !stack) {
        var pw = Math.max(3, num(st[i - 1].value) / first * bw);
        s.push('<path class="g-funnel" d="M' + (mid - pw / 2).toFixed(1) + ' ' + (y - (rowH - barH)) + 'L' + (mid - w / 2).toFixed(1) + ' ' + y + 'M' + (mid + pw / 2).toFixed(1) + ' ' + (y - (rowH - barH)) + 'L' + (mid + w / 2).toFixed(1) + ' ' + y + '"/>');
      }
      if (!stack) { s.push('<text class="t-val t-strong" x="' + (W - 2) + '" y="' + (y + barH / 2 + 4) + '" text-anchor="end">' + esc(x.display || '') + '</text>'); }
    });
    s.push('</svg>');
    return s.join('');
  };

  /* ---- ladder (margin ladder, to-scale) */
  R.ladder = function (d, c) {
    var rows = d.rows || [];
    var W = Math.max(c.width, 280);
    var rowH = c.compact ? 44 : 50;
    // A long row name wraps onto a second line instead of running into the amount on the right.
    var labLines = rows.map(function (r) {
      var neg = r.negative || num(r.pct) < 0;
      var room = W - tw(r.display || '', 11, true) - 16;
      return wrap((neg ? '▼ ' : '') + r.label, Math.floor(room / (11 * 0.62)), 2);
    });
    var H = rows.reduce(function (a, _, i) { return a + rowH + (labLines[i].length - 1) * 13; }, 0) + 4;
    var maxPct = Math.max.apply(null, rows.map(function (r) { return Math.abs(num(r.pct)); }).concat([1]));
    var s = [svgOpen(W, H, c)];
    var per = d.per_label || (c.vocab && c.vocab.unit ? 'per ' + c.vocab.unit : '');
    var y = 2;
    rows.forEach(function (r, i) {
      var neg = r.negative || num(r.pct) < 0;
      var pv = num(r.pct);
      var pctTxt = r.pct_display || ((Math.abs(pv) === 100 ? String(pv) : pv.toFixed(1)) + '%');
      var extra = pctTxt + (r.per_unit ? '  ·  ' + r.per_unit + (per && !/\bper\b|\b(a|an|each)\s+\S+$/i.test(String(r.per_unit)) ? ' ' + per : '') : '');
      var room = W - tw(extra, 11, true) - 14;
      var len = Math.max(2, Math.abs(num(r.pct)) / maxPct * Math.max(40, room));
      var dy = (labLines[i].length - 1) * 13;
      s.push('<text class="t-lab t-strong" x="0" y="' + (y + 13) + '">' + tspans(labLines[i], 0, 13) + '<title>' + esc(r.label) + '</title></text>');
      s.push('<text class="t-val t-strong' + (r.tag === 'A' ? ' t-a' : '') + '" x="' + (W - 2) + '" y="' + (y + 13) + '" text-anchor="end">' + esc(r.display || '') + '</text>');
      s.push('<rect ' + fill(neg ? 'neg' : (i === 0 ? 'solid' : 'g3'), c.motif, r.tag === 'A' ? 'is-a' : '') + ' x="0" y="' + (y + 21 + dy) + '" width="' + len.toFixed(1) + '" height="14"><title>' + esc(r.label + ': ' + (r.display || '') + ', ' + pctTxt) + '</title></rect>');
      s.push('<text class="t-val t-sm' + (r.per_unit_tag === 'A' ? ' t-a' : '') + '" x="' + (len + 6).toFixed(1) + '" y="' + (y + 32 + dy) + '">' + esc(extra) + '</text>');
      y += rowH + dy;
    });
    s.push('</svg>');
    return s.join('');
  };

  /* ---- HTML-first types */
  function kpiTile(k, extraClass) {
    var t = tagOf(k.tag);
    return '<div class="pgd-kpi' + (t === 'A' ? ' pgd-kpi--a' : '') + (extraClass ? ' ' + extraClass : '') + '">' +
      '<div class="pgd-kpi__head"><span class="pgd-kpi__label">' + esc(k.label) + '</span>' + tagHtml(t) + '</div>' +
      '<p class="pgd-kpi__value' + (t === 'A' ? ' pgd-fig--a' : '') + (String(k.value).length > 16 ? ' is-long' : '') + '" style="--len:' + Math.max(5, String(k.value == null ? '' : k.value).length) + '">' + esc(k.value) + '</p>' +
      (k.delta ? '<p class="pgd-kpi__delta">' + rich(k.delta) + '</p>' : '') +
      (k.definition ? '<p class="pgd-kpi__def">' + rich(k.definition) + '</p>' : '') +
      '</div>';
  }
  R.kpi_row = function (d, c) {
    var all = (c.spec && c.spec.kpis) || [];
    var ids = d && d.kpis;
    var list = ids && ids.length ? ids.map(function (id) { return all.filter(function (k) { return k.id === id; })[0]; }).filter(Boolean) : all;
    return '<div class="pgd-kpis pgd-kpis--mod">' + list.map(function (k) { return kpiTile(k); }).join('') + '</div>';
  };
  function eqTerms(d) {
    var terms = (d.terms || []).map(function (t) { return Object.assign({}, t); });
    if (!terms.length) { return terms; }
    var last = terms[terms.length - 1];
    var hasEq = terms.some(function (t) { return t.op === '='; });
    if (last.op !== '=' && hasEq && !last.op) {
      // op written after each term: shift so each op is the sign in front of the next term
      var ops = terms.map(function (t) { return t.op; });
      terms.forEach(function (t, i) { t.op = i === 0 ? null : ops[i - 1]; });
    }
    if (terms[0].op === '+') { terms[0].op = null; }
    return terms;
  }
  function opWord(op) { return op === '+' ? 'plus' : op === '=' ? 'equals' : 'minus'; }
  function opGlyph(op) { return op === '-' || op === '−' || op === '–' ? '−' : op; }
  function equationHtml(d, c) {
    var terms = eqTerms(d);
    var parts = [];
    terms.forEach(function (t, i) {
      if (t.op) { parts.push('<span class="pgd-eq__op" aria-hidden="true">' + esc(opGlyph(t.op)) + '</span><span class="sr-only">' + opWord(t.op) + '</span>'); }
      else { parts.push('<span class="pgd-eq__op pgd-eq__op--none" aria-hidden="true"></span>'); }
      parts.push('<div class="pgd-eq__term' + (t.op === '=' ? ' pgd-eq__term--result' : '') + '"><span class="pgd-eq__l">' + esc(t.label) + '</span>' + figHtml(t.display, t.tag || d.tag || c.tag) + '</div>');
    });
    var chip = d.chip ? '<span class="pgd-chipok">' + esc(d.chip) + (/[✓✕!]/.test(d.chip) ? '' : ' <span aria-hidden="true">✓</span>') + '</span>' : '';
    return '<div class="pgd-eq">' + parts.join('') + chip + '</div>';
  }
  R.equation = function (d, c) { return equationHtml(d, c); };
  R.small_multiples = function (d, c) {
    var items = d.items || [];
    var shared = !!d.shared_scale;
    var all = [];
    items.forEach(function (it) { (it.values || []).forEach(function (v) { if (isNum(v)) { all.push(v); } }); });
    var gLo = Math.min.apply(null, all.concat([0])), gHi = Math.max.apply(null, all.concat([1]));
    var html = items.map(function (it) {
      var vals = (it.values || []).filter(isNum);
      var lo = shared ? gLo : Math.min.apply(null, vals.concat([Infinity])), hi = shared ? gHi : Math.max.apply(null, vals.concat([-Infinity]));
      if (!isFinite(lo)) { lo = 0; hi = 1; }
      if (hi === lo) { hi = lo + 1; }
      var n = vals.length;
      var pts = vals.map(function (v, i) { return (n <= 1 ? 60 : i / (n - 1) * 116 + 2).toFixed(1) + ',' + (32 - (v - lo) / (hi - lo) * 28).toFixed(1); });
      var last = pts[pts.length - 1] || '60,16';
      var flag = it.flag === '▲' || it.flag === '▼' ? it.flag : '';
      var flagWord = flag === '▲' ? 'Rising, worth a look' : flag === '▼' ? 'Falling, worth a look' : '';
      return '<li class="pgd-sm__i' + (flag ? ' is-flag' : '') + '">' +
        '<p class="pgd-sm__l">' + esc(it.label) + '</p>' +
        '<p class="pgd-sm__v' + (it.tag === 'A' ? ' pgd-fig--a' : '') + '">' + esc(it.display || '') + '</p>' +
        '<p class="pgd-sm__d">' + (flag ? '<span aria-hidden="true">' + flag + '</span> <span class="sr-only">' + flagWord + '. </span>' : '') + esc(it.delta || '') + '</p>' +
        '<svg class="pgd-spark" viewBox="0 0 120 36" preserveAspectRatio="none" aria-hidden="true" focusable="false">' +
        '<polyline points="' + pts.join(' ') + '" class="l-spark" vector-effect="non-scaling-stroke"/>' +
        '<path d="M' + last + 'h0" class="p-spark" vector-effect="non-scaling-stroke"/></svg>' +
        '</li>';
    }).join('');
    var cap = '<p class="pgd-chart__cap">' + (shared ? 'All lines use the same scale.' : 'Each line uses its own scale, so compare shapes, not heights.') + ' ▲ ▼ mark items worth a look.</p>';
    var n = items.length, cols = 0;
    [6, 5, 4, 3, 2].some(function (k) { if (n % k === 0 && c.width / k >= 150) { cols = k; return true; } return false; });
    var style = cols ? ' style="grid-template-columns:repeat(' + cols + ',minmax(0,1fr))"' : '';
    return '<ul class="pgd-sm"' + style + ' aria-label="' + esc(c.title || 'Small charts') + '">' + html + '</ul>' + cap;
  };
  R.cards = function (d, c) {
    var items = d.items || [];
    function bar(p, kind) {
      var pct = clamp(num(p.pct), 0, 100);
      return '<div class="pgd-bar2"><span class="pgd-bar2__l">' + esc(p.label) + '</span><span class="pgd-bar2__v' + (p.tag === 'A' ? ' pgd-fig--a' : '') + '">' + esc(p.display || (trimNum(pct, 1) + '%')) + '</span>' +
        '<svg width="100%" height="10" aria-hidden="true" focusable="false"><rect width="100%" height="10" class="f-g8"/>' + (pct > 0 ? '<rect x="0" y="0.5" width="' + pct + '%" height="9" ' + fill(kind, c.motif) + '/>' : '') + '</svg></div>';
    }
    return '<ul class="pgd-cards">' + items.map(function (it) {
      var warn = it.flag && it.flag.icon === '!';
      return '<li class="pgd-card' + (warn ? ' is-warn' : '') + '">' +
        '<p class="pgd-card__t">' + esc(it.title) + '</p>' +
        (it.lines && it.lines.length ? '<dl class="pgd-card__lines">' + it.lines.map(function (l) { return '<div><dt>' + esc(l.label) + '</dt><dd>' + esc(l.display) + '</dd></div>'; }).join('') + '</dl>' : '') +
        (it.progress ? '<div class="pgd-card__prog">' + (it.progress.a ? bar(it.progress.a, 'solid') : '') + (it.progress.b ? bar(it.progress.b, 'motif') : '') + '</div>' : '') +
        (it.flag ? '<p class="pgd-card__flag"><span class="pgd-card__icon" aria-hidden="true">' + esc(it.flag.icon || '!') + '</span><span class="sr-only">' + (warn ? 'Needs a look: ' : 'On track: ') + '</span>' + esc(it.flag.text || '') + '</p>' : '') +
        '</li>';
    }).join('') + '</ul>';
  };
  function looksNum(s) { return /^[\s−\-+(]*[₹$€£]?\s?[\d.,]+\s?(%|L|Cr|K|M|days?|pts?)?\)?\s*$/.test(String(s)); }
  R.table = function (d, c) {
    var cols = d.columns || [], rows = (d.rows || []).slice(0, 8);
    // Right-align a whole column only when every cell in it is a number, so a column never mixes alignments.
    var numCol = cols.map(function (_, i) {
      var cells = rows.map(function (r) { return r[i]; }).filter(function (v) { return v != null && String(v).trim() !== '' && String(v).trim() !== '—'; });
      return i > 0 && cells.length > 0 && cells.every(looksNum);
    });
    function cell(v, i, tag) {
      var cls = numCol[i] ? ' class="num"' : '';
      return '<' + tag + cls + '>' + esc(v) + '</' + tag + '>';
    }
    return '<div class="pgd-tablewrap" tabindex="0" role="region" aria-label="' + esc(c.title || 'Table') + '"><table class="pgd-table"><thead><tr>' +
      cols.map(function (x, i) { return '<th scope="col"' + (numCol[i] ? ' class="num"' : '') + '>' + esc(x) + '</th>'; }).join('') + '</tr></thead><tbody>' +
      rows.map(function (r) { return '<tr>' + r.map(function (v, i) { return i === 0 ? '<th scope="row">' + esc(v) + '</th>' : cell(v, i, 'td'); }).join('') + '</tr>'; }).join('') + '</tbody>' +
      (d.total ? '<tfoot><tr>' + d.total.map(function (v, i) { return i === 0 ? '<th scope="row">' + esc(v) + '</th>' : cell(v, i, 'td'); }).join('') + '</tr></tfoot>' : '') +
      '</table></div>' + ((d.rows || []).length > 8 ? '<p class="pgd-chart__cap">Showing the first 8 rows.</p>' : '');
  };
  R.finding = function (d) {
    return '<div class="pgd-findmod"><p class="pgd-findmod__h">' + rich(d.headline || '') + '</p>' + (d.body ? '<p class="pgd-findmod__b">' + rich(d.body) + '</p>' : '') + '</div>';
  };

  /* ---------------------------------------------------- a11y summaries */
  function list(labels, vals, fmt, max) {
    var out = [];
    for (var i = 0; i < Math.min(labels.length, max || 12); i++) { out.push(labels[i] + ' ' + (vals[i] != null ? fmt(vals[i]) : 'none')); }
    return out.join(', ') + (labels.length > (max || 12) ? ', and more' : '');
  }
  function summarize(type, d) {
    try {
      var fmt = axisFmt(d.unit);
      switch (type) {
        case 'bars': case 'line': case 'area':
          return (d.series || []).map(function (s) { return (s.name || 'Series') + ': ' + list(d.labels || [], s.values || [], fmt); }).join('. ');
        case 'waterfall': return (d.steps || []).map(function (s) { return s.label + ' ' + (s.display || fmt(s.value)); }).join(', ');
        case 'hbars': return (d.rows || []).map(function (r) { return r.label + ' ' + (r.display || fmt(r.value)); }).join(', ') + (d.total ? '. ' + d.total.label + ' ' + d.total.display : '');
        case 'stacked_bar': return (d.categories || []).map(function (cat, i) { return cat + ': ' + (d.buckets || []).map(function (b, j) { return b + ' ' + fmt(num((d.values[i] || [])[j])); }).join(', '); }).join('. ');
        case 'heatmap': return d.calendar ? 'Month calendar, one shaded square per day. ' + (d.total ? d.total.label + ' ' + d.total.display : '') : (d.rows || []).length + ' rows by ' + (d.cols || []).length + ' columns. Fuller shade means a higher value.';
        case 'cohort': return (d.cohorts || []).length + ' groups, each followed over time. ' + (d.cohorts || []).map(function (co, i) { var r = (d.values[i] || []).filter(isNum); return co + ' ends at ' + (r.length ? fmt(r[r.length - 1]) + (d.unit === '%' ? '' : '') : 'no data'); }).join(', ');
        case 'quadrant': case 'scatter': return (d.points || []).map(function (p) { return p.label + ' (' + p.x + ', ' + p.y + ')'; }).join(', ');
        case 'bullet': return (d.rows || []).map(function (r) { return r.label + ' ' + (r.display || r.actual) + ', target ' + (r.target_display || r.target); }).join('. ');
        case 'timeline': return (d.items || []).map(function (it) { return it.label + ': ' + (it.segments || []).map(function (s) { return (s.label || '') + (s.display ? ' ' + s.display : ''); }).join(', ') + (it.note ? ' (' + it.note + ')' : ''); }).join('. ');
        case 'flow': return 'Money in: ' + (d.sources || []).map(function (x) { return x.label + ' ' + x.display; }).join(', ') + '. Money out: ' + (d.sinks || []).map(function (x) { return x.label + ' ' + x.display; }).join(', ');
        case 'funnel': return (d.stages || []).map(function (x) { return x.label + ' ' + x.display; }).join(', then ');
        case 'ladder': return (d.rows || []).map(function (r) { return r.label + ' ' + r.display + ' (' + (r.pct_display || r.pct + '%') + ')'; }).join(', ');
        default: return '';
      }
    } catch (e) { return ''; }
  }

  /* -------------------------------------------------------------- glyphs */
  var GLYPHS = {
    ship: '<path d="M3 15h18l-2.6 4.6H5.6z"/><rect x="5.5" y="10" width="4" height="5"/><rect x="9.5" y="10" width="4" height="5"/><rect x="13.5" y="7" width="4" height="8"/><path d="M2 21.5c1.4 0 1.4-.8 2.8-.8s1.4.8 2.8.8 1.4-.8 2.8-.8 1.4.8 2.8.8 1.4-.8 2.8-.8 1.4.8 2.8.8 1.4-.8 2.8-.8"/>',
    spool: '<path d="M5.5 3.5h13M5.5 20.5h13"/><path d="M8 3.5v17M16 3.5v17"/><path d="M8 7.5l8 2.5M8 11.5l8 2.5M8 15.5l8 2.5"/><path d="M16 18c2.5.3 3.5 1.5 3.5 3"/>',
    gear: '<circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2.4"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
    boxes: '<rect x="3" y="12.5" width="8" height="8"/><rect x="13" y="12.5" width="8" height="8"/><rect x="8" y="4" width="8" height="8.5"/><path d="M7 12.5v2.8M17 12.5v2.8M12 4v2.8"/>',
    'fork-knife': '<path d="M6 3v5.5a2.5 2.5 0 0 0 5 0V3M8.5 3v18"/><path d="M17 21V3c2.2 1.4 3 4.8 3 8.5h-3"/>',
    bag: '<path d="M5 8h14l-1.2 12.5H6.2z"/><path d="M9 10V6.5a3 3 0 0 1 6 0V10"/>',
    bed: '<path d="M3 5v15M3 16h18v4M21 16v-3.5a3 3 0 0 0-3-3h-7.5V16"/><circle cx="6.8" cy="12.5" r="1.9"/>',
    cross: '<path d="M9 3.5h6v5.5h5.5v6H15v5.5H9V15H3.5V9H9z"/>',
    briefcase: '<rect x="3" y="7" width="18" height="13" rx="1.5"/><path d="M9 7V4.5h6V7M3 12.5h18M11 12.5v2h2v-2"/>',
    helmet: '<path d="M2.5 17.5h19"/><path d="M5 17.5a7 7 0 0 1 14 0"/><path d="M10 11V6.6a2 2 0 0 1 4 0V11"/>',
    truck: '<path d="M2.5 6h11v10h-11z"/><path d="M13.5 9.5h4l3.5 3.5v3h-7.5"/><circle cx="6.5" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>',
    cloud: '<path d="M7 18.5a4 4 0 0 1-.6-7.95 5.5 5.5 0 0 1 10.6-1.3A4.6 4.6 0 0 1 17.4 18.5z"/>',
    building: '<rect x="5" y="3" width="14" height="18"/><path d="M8.5 7h2M13.5 7h2M8.5 11h2M13.5 11h2M8.5 15h2M13.5 15h2M10.5 21v-3h3v3"/>'
  };
  var GLYPH_ALIASES = {
    ship: 'ship', container: 'ship', 'ship-container': 'ship', 'container-ship': 'ship', boat: 'ship',
    spool: 'spool', thread: 'spool', gear: 'gear', cog: 'gear', boxes: 'boxes', box: 'boxes', crates: 'boxes',
    'fork-knife': 'fork-knife', 'fork-and-knife': 'fork-knife', fork: 'fork-knife', 'knife-fork': 'fork-knife', cutlery: 'fork-knife',
    bag: 'bag', 'shopping-bag': 'bag', key: 'bed', bed: 'bed', 'key-bed': 'bed', 'bed-key': 'bed', hotel: 'bed',
    cross: 'cross', 'medical-cross': 'cross', stethoscope: 'cross', 'cross-stethoscope': 'cross', medical: 'cross', clinic: 'cross',
    briefcase: 'briefcase', helmet: 'helmet', 'hard-hat': 'helmet', hardhat: 'helmet', truck: 'truck', lorry: 'truck',
    cloud: 'cloud', building: 'building', office: 'building'
  };
  function glyph(name, cls) {
    var k = GLYPH_ALIASES[String(name || '').toLowerCase().trim().replace(/[\s_&]+/g, '-').replace(/-+/g, '-')] || 'building';
    return '<svg class="' + (cls || 'pgd-glyph') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + GLYPHS[k] + '</svg>';
  }
  function patternSwatch(name, w, h) {
    var k = motifName(name);
    return '<svg class="pgd-patsw" viewBox="0 0 ' + (w || 48) + ' ' + (h || 24) + '" aria-hidden="true" focusable="false"><rect x=".5" y=".5" width="' + ((w || 48) - 1) + '" height="' + ((h || 24) - 1) + '" rx="3" class="f-pat" fill="url(#pgd-p-' + k + ')"/></svg>';
  }

  /* ---------------------------------------------------------------- main */
  var uidN = 0;
  function render(type, data, ctx) {
    ctx = Object.assign({ width: 600 }, ctx || {});
    ctx.width = Math.max(240, Math.round(ctx.width));
    ctx.uid = ctx.uid || ('m' + (++uidN));
    ctx.motif = motifName(ctx.motif);
    if (ctx.motif === 'none') { ctx.motif = 'none'; }
    if (!ctx.desc) { ctx.desc = summarize(type, data || {}); }
    var fn = R[type];
    if (!fn) { return '<p class="pgd-out__err">Unknown section type: ' + esc(type) + '</p>'; }
    return fn(data || {}, ctx);
  }

  return {
    TYPES: TYPES,
    TYPE_LABELS: TYPE_LABELS,
    render: render,
    ensureDefs: ensureDefs,
    motifName: motifName,
    glyph: glyph,
    patternSwatch: patternSwatch,
    kpiTile: kpiTile,
    equationHtml: equationHtml,
    eqTerms: eqTerms,
    waterfallSegs: waterfallSegs,
    tagHtml: tagHtml,
    figHtml: figHtml,
    rich: rich,
    esc: esc,
    summarize: summarize,
    keyHtml: keyHtml,
    swatch: swatch,
    // types that draw SVG at the card's measured width (re-drawn on resize)
    WIDTH_AWARE: { bars: 1, stacked_bar: 1, line: 1, area: 1, waterfall: 1, hbars: 1, heatmap: 1, cohort: 1, quadrant: 1, scatter: 1, bullet: 1, timeline: 1, flow: 1, funnel: 1, ladder: 1 }
  };
});
