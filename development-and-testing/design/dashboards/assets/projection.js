/* ==========================================================================
   Tivor dashboards: projection maths and the projection panel.
   - A SAFE expression evaluator (tokenizer + recursive descent parser).
     No eval, no Function, no with. Only: numbers, + - * / ( ), unary minus,
     min max round abs, and the names b.<id> l.<id> o.<id> build.<field>.
   - compute(): runs a solution's projection (outputs + 24-month curve).
   - Formats: money (Intl, en-IN lakh grouping for INR), pct1, hours,
     people1, months, number.
   - mount(): the interactive panel (browser only).
   UMD: works as a browser global (window.PGDProjection) and in node
   (require), so tools/validate.js uses the SAME evaluator.
   ========================================================================== */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) { module.exports = api; }
  if (root) { root.PGDProjection = api; }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this), function () {
  'use strict';

  /* ---------------------------------------------------------------- errors */
  function ExprError(message, pos, src) {
    var msg = message;
    if (src != null && src !== '') { msg += ' in "' + String(src) + '"'; }
    this.name = 'ExprError';
    this.message = msg;
    this.pos = pos == null ? -1 : pos;
    this.stack = (new Error(msg)).stack;
  }
  ExprError.prototype = Object.create(Error.prototype);
  ExprError.prototype.constructor = ExprError;

  var FUNCS = {
    min: { min: 1, max: 32 },
    max: { min: 1, max: 32 },
    round: { min: 1, max: 2 },
    abs: { min: 1, max: 1 }
  };
  var NAMESPACES = { b: 1, l: 1, o: 1, build: 1 };
  var MAX_LEN = 600;
  var MAX_DEPTH = 64;
  function has(obj, key) { return Object.prototype.hasOwnProperty.call(obj, key); }

  /* ------------------------------------------------------------- tokenizer */
  function tokenize(src) {
    if (typeof src === 'number' && isFinite(src)) { src = String(src); }
    if (typeof src !== 'string') { throw new ExprError('A formula must be text', 0, String(src)); }
    if (src.length > MAX_LEN) { throw new ExprError('The formula is too long (over ' + MAX_LEN + ' characters)', 0, src.slice(0, 40) + '…'); }
    var toks = [];
    var i = 0;
    while (i < src.length) {
      var c = src.charAt(i);
      if (c === ' ' || c === '\t' || c === '\n' || c === '\r') { i++; continue; }
      if ((c >= '0' && c <= '9') || c === '.') {
        var m = /^(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?/.exec(src.slice(i));
        if (!m) { throw new ExprError('Bad number at position ' + (i + 1), i, src); }
        var after = src.charAt(i + m[0].length);
        if (/[A-Za-z_.]/.test(after)) { throw new ExprError('Bad number at position ' + (i + 1), i, src); }
        toks.push({ t: 'num', v: parseFloat(m[0]), pos: i, s: m[0] });
        i += m[0].length;
        continue;
      }
      if (/[A-Za-z_]/.test(c)) {
        var m2 = /^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*/.exec(src.slice(i));
        toks.push({ t: 'id', v: m2[0], pos: i, s: m2[0] });
        i += m2[0].length;
        continue;
      }
      var op = c;
      if (c === '−' || c === '–') { op = '-'; }      // true minus, en dash
      else if (c === '×') { op = '*'; }                    // ×
      else if (c === '÷') { op = '/'; }                    // ÷
      if (op === '+' || op === '-' || op === '*' || op === '/') { toks.push({ t: 'op', v: op, pos: i, s: c }); i++; continue; }
      if (op === '(' || op === ')' || op === ',') { toks.push({ t: op, v: op, pos: i, s: c }); i++; continue; }
      throw new ExprError('Unexpected character "' + c + '" at position ' + (i + 1), i, src);
    }
    toks.push({ t: 'end', v: '', pos: src.length, s: '' });
    return toks;
  }

  /* ---------------------------------------------------------------- parser */
  // expr   := term (('+' | '-') term)*
  // term   := unary (('*' | '/') unary)*
  // unary  := ('+' | '-') unary | primary
  // primary:= number | name | func '(' expr (',' expr)* ')' | '(' expr ')'
  function parse(src) {
    var toks = tokenize(src);
    var p = 0;
    var depth = 0;
    function peek() { return toks[p]; }
    function next() { return toks[p++]; }
    function fail(msg, tok) {
      var where = tok.t === 'end' ? ' at the end' : ' at position ' + (tok.pos + 1);
      return new ExprError(msg + where, tok.pos, src);
    }
    function expect(t) {
      var k = next();
      if (k.t !== t) { throw fail('Expected "' + t + '" but found ' + (k.t === 'end' ? 'nothing' : '"' + k.s + '"'), k); }
      return k;
    }
    function enter(tok) { depth++; if (depth > MAX_DEPTH) { throw fail('The formula is nested too deeply', tok); } }
    function leave() { depth--; }
    function parseExpr() {
      enter(peek());
      var left = parseTerm();
      while (peek().t === 'op' && (peek().v === '+' || peek().v === '-')) {
        var o = next().v;
        left = { k: 'bin', op: o, a: left, b: parseTerm() };
      }
      leave();
      return left;
    }
    function parseTerm() {
      var left = parseUnary();
      while (peek().t === 'op' && (peek().v === '*' || peek().v === '/')) {
        var o = next().v;
        left = { k: 'bin', op: o, a: left, b: parseUnary() };
      }
      return left;
    }
    function parseUnary() {
      if (peek().t === 'op' && (peek().v === '-' || peek().v === '+')) {
        var tok = next();
        enter(tok);
        var a = parseUnary();
        leave();
        return tok.v === '-' ? { k: 'neg', a: a } : a;
      }
      return parsePrimary();
    }
    function parsePrimary() {
      var tok = next();
      if (tok.t === 'num') { return { k: 'num', v: tok.v }; }
      if (tok.t === '(') {
        var e = parseExpr();
        expect(')');
        return e;
      }
      if (tok.t === 'id') {
        if (peek().t === '(') {
          var name = tok.v;
          if (!has(FUNCS, name)) { throw fail('Unknown function "' + name + '" (allowed: min, max, round, abs)', tok); }
          next();
          var args = [];
          if (peek().t !== ')') {
            args.push(parseExpr());
            while (peek().t === ',') { next(); args.push(parseExpr()); }
          }
          expect(')');
          var ar = FUNCS[name];
          if (args.length < ar.min || args.length > ar.max) {
            throw fail('"' + name + '" takes ' + (ar.min === ar.max ? ar.min : ar.min + ' to ' + ar.max) + ' value' + (ar.max === 1 ? '' : 's') + ', not ' + args.length, tok);
          }
          return { k: 'call', f: name, args: args };
        }
        var parts = tok.v.split('.');
        if (parts.length !== 2 || !has(NAMESPACES, parts[0]) || !parts[1]) {
          throw fail('Unknown name "' + tok.v + '" (use b.<id>, l.<id>, o.<id> or build.<field>)', tok);
        }
        return { k: 'ref', ns: parts[0], name: parts[1], text: tok.v };
      }
      if (tok.t === 'end') { throw fail('The formula ends too early', tok); }
      throw fail('Unexpected "' + tok.s + '"', tok);
    }
    var ast = parseExpr();
    if (peek().t !== 'end') { throw fail('Unexpected "' + peek().s + '"', peek()); }
    return ast;
  }

  var cache = {};
  function compile(src) {
    var key = String(src);
    if (has(cache, key)) { return cache[key]; }
    var ast = parse(src);
    cache[key] = ast;
    return ast;
  }

  function evaluate(node, scope) {
    switch (node.k) {
      case 'num': return node.v;
      case 'neg': return -evaluate(node.a, scope);
      case 'bin': {
        var a = evaluate(node.a, scope);
        var b = evaluate(node.b, scope);
        if (node.op === '+') { return a + b; }
        if (node.op === '-') { return a - b; }
        if (node.op === '*') { return a * b; }
        if (b === 0) { throw new ExprError('Division by zero'); }
        return a / b;
      }
      case 'ref': {
        var ns = scope && scope[node.ns];
        if (!ns || !has(ns, node.name)) { throw new ExprError('Unknown value "' + node.text + '"'); }
        var v = ns[node.name];
        if (typeof v !== 'number' || !isFinite(v)) { throw new ExprError('"' + node.text + '" is not a number'); }
        return v;
      }
      case 'call': {
        var vals = [];
        for (var i = 0; i < node.args.length; i++) { vals.push(evaluate(node.args[i], scope)); }
        if (node.f === 'min') { return Math.min.apply(null, vals); }
        if (node.f === 'max') { return Math.max.apply(null, vals); }
        if (node.f === 'abs') { return Math.abs(vals[0]); }
        var digits = vals.length > 1 ? Math.round(vals[1]) : 0;
        if (digits < 0 || digits > 6) { throw new ExprError('round() keeps 0 to 6 decimals'); }
        var f = Math.pow(10, digits);
        return Math.round(vals[0] * f) / f;
      }
      default: throw new ExprError('Unknown formula part');
    }
  }

  function refs(node, out) {
    out = out || [];
    if (!node) { return out; }
    if (node.k === 'ref') { out.push({ ns: node.ns, name: node.name, text: node.text }); }
    if (node.a) { refs(node.a, out); }
    if (node.b) { refs(node.b, out); }
    if (node.args) { node.args.forEach(function (n) { refs(n, out); }); }
    return out;
  }

  function evalFormula(src, scope) {
    var v;
    try { v = evaluate(compile(src), scope); } catch (e) {
      if (e instanceof ExprError && e.message.indexOf(' in "') < 0) { throw new ExprError(e.message, e.pos, src); }
      throw e;
    }
    if (typeof v !== 'number' || !isFinite(v)) { throw new ExprError('The result is not a finite number', -1, src); }
    return v;
  }

  /* --------------------------------------------------------------- formats */
  var MINUS = '−';
  function localeFor(currency, locale) {
    if (locale) { return locale; }
    return currency === 'INR' ? 'en-IN' : 'en-US';
  }
  function fmtNum(v, digits, locale) {
    var d = digits == null ? 0 : digits;
    var r = Math.round(Math.abs(v) * Math.pow(10, d)) / Math.pow(10, d);
    var s = new Intl.NumberFormat(locale || 'en-US', { minimumFractionDigits: d, maximumFractionDigits: d }).format(r);
    return (v < 0 && r !== 0 ? MINUS : '') + s;
  }
  function fmtMoney(v, currency, locale) {
    var cur = currency || 'USD';
    var r = Math.round(Math.abs(v));
    var s = new Intl.NumberFormat(localeFor(cur, locale), { style: 'currency', currency: cur, minimumFractionDigits: 0, maximumFractionDigits: 0 }).format(r);
    return (v < 0 && r !== 0 ? MINUS : '') + s;
  }
  function currencySymbol(currency, locale) {
    try {
      var parts = new Intl.NumberFormat(localeFor(currency, locale), { style: 'currency', currency: currency || 'USD' }).formatToParts(0);
      for (var i = 0; i < parts.length; i++) { if (parts[i].type === 'currency') { return parts[i].value; } }
    } catch (e) { /* fall through */ }
    return currency === 'INR' ? '₹' : '$';
  }
  // Short money for chart axes only (05-UI 5.6 style: ₹30.8 L, ₹16.50 Cr, $12.3K, $3.08M).
  function fmtMoneyShort(v, currency, locale, trim) {
    var sym = currencySymbol(currency, locale);
    var a = Math.abs(v);
    var s;
    function t(x, d) { var str = x.toFixed(d); return trim ? str.replace(/\.0+$/, '').replace(/(\.\d*?)0+$/, '$1') : str; }
    if (currency === 'INR') {
      if (a >= 1e7) { s = t(a / 1e7, 2) + ' Cr'; }
      else if (a >= 1e5) { s = t(a / 1e5, 1) + ' L'; }
      else { s = fmtNum(a, 0, 'en-IN'); }
    } else {
      if (a >= 1e6) { s = t(a / 1e6, 2) + 'M'; }
      else if (a >= 1e3) { s = t(a / 1e3, 1) + 'K'; }
      else { s = fmtNum(a, 0, 'en-US'); }
    }
    return (v < 0 && a !== 0 ? MINUS : '') + sym + s;
  }
  function plural(n, one, many) { return Math.abs(n) === 1 ? one : many; }

  var FORMATS = ['money', 'pct1', 'hours', 'people1', 'months', 'number'];
  function format(v, fmt, opts) {
    opts = opts || {};
    var loc = localeFor(opts.currency, opts.locale);
    if (typeof v !== 'number' || !isFinite(v)) {
      return fmt === 'months' ? 'Does not pay back at these settings' : 'Can’t work this out';
    }
    switch (fmt) {
      case 'money': return fmtMoney(v, opts.currency, opts.locale);
      case 'pct1': return fmtNum(v, 1, loc) + '%';
      case 'hours': { var h = Math.round(v); return fmtNum(h, 0, loc) + ' ' + plural(h, 'hour', 'hours'); }
      case 'people1': { var pp = Math.round(v * 10) / 10; return fmtNum(pp, 1, loc) + ' full-time ' + plural(pp, 'person', 'people'); }
      case 'months': {
        if (v <= 0) { return 'Does not pay back at these settings'; }
        if (v > 120) { return 'More than 10 years'; }
        var mo = Math.round(v * 10) / 10;
        return fmtNum(mo, 1, loc) + ' months';
      }
      default: return fmtNum(v, opts.digits || 0, loc) + (opts.suffix || '');
    }
  }

  /* --------------------------------------------------------------- compute */
  function stepDecimals(step) {
    var s = String(step);
    var i = s.indexOf('.');
    return i < 0 ? 0 : s.length - i - 1;
  }
  function clampSnap(v, lever) {
    var min = Number(lever.min), max = Number(lever.max), step = Number(lever.step) || 1;
    var x = Number(v);
    if (!isFinite(x)) { x = Number(lever.default); }
    if (x < min) { x = min; }
    if (x > max) { x = max; }
    x = min + Math.round((x - min) / step) * step;
    if (x > max) { x = max; }
    var d = Math.max(stepDecimals(step), stepDecimals(min));
    return Number(x.toFixed(d));
  }
  function leverValuesFor(proj, scenarioKey) {
    var out = {};
    var sc = (proj.scenarios && proj.scenarios[scenarioKey]) || {};
    (proj.levers || []).forEach(function (lv) {
      out[lv.id] = clampSnap(has(sc, lv.id) ? sc[lv.id] : lv.default, lv);
    });
    return out;
  }
  function buildScope(proj, leverValues, build) {
    var scope = { b: {}, l: {}, o: {}, build: {} };
    var base = proj.baseline || {};
    Object.keys(base).forEach(function (k) { scope.b[k] = Number(base[k] && base[k].value); });
    (proj.levers || []).forEach(function (lv) {
      var v = leverValues && leverValues[lv.id] != null ? leverValues[lv.id] : lv.default;
      scope.l[lv.id] = clampSnap(v, lv);
    });
    var bd = build || {};
    Object.keys(bd).forEach(function (k) { if (typeof bd[k] === 'number' && isFinite(bd[k])) { scope.build[k] = bd[k]; } });
    return scope;
  }
  function safe(src, scope) {
    try { return { v: evalFormula(src, scope) }; } catch (e) { return { v: NaN, error: e.message }; }
  }
  // SPEC §4 curve rule: the build cost is spent at month 0. Nothing is gained while it is being built
  // (months 1 to go-live). From the first month live the benefit ramps up over `ramp` months
  // (default 3: one third, two thirds, then the full monthly gain) and the running cost applies.
  var RAMP_MONTHS = 3;
  function cumulative(months, gain, golive, cost, running, ramp) {
    var g0 = Math.max(0, Math.round(Number(golive) || 0));
    var r = Math.max(1, Math.round(Number(ramp) || RAMP_MONTHS));
    var arr = [-cost];
    var cum = -cost;
    for (var m = 1; m <= months; m++) {
      var live = m - g0; // months the software has been live
      if (live > 0) { cum += gain * Math.min(live / r, 1) - running; }
      arr.push(cum);
    }
    return arr;
  }
  function breakeven(arr) {
    for (var m = 1; m < arr.length; m++) { if (arr[m] >= 0) { return m; } }
    return null;
  }
  // Runs a projection. Never throws: errors come back per output.
  function compute(proj, leverValues, build) {
    var scope = buildScope(proj, leverValues, build);
    var outputs = [];
    (proj.outputs || []).forEach(function (out) {
      var r = { id: out.id, label: out.label, format: out.format || 'number', note: out.note, suffix: out.suffix };
      if (out.before != null || out.after != null) {
        var b = safe(out.before, scope), a = safe(out.after, scope);
        r.before = b.v; r.after = a.v; r.value = a.v;
        r.error = b.error || a.error;
        scope.o[out.id + '_before'] = b.v;
        scope.o[out.id] = a.v;
      } else {
        var x = safe(out.formula, scope);
        r.value = x.v; r.error = x.error;
        scope.o[out.id] = x.v;
      }
      outputs.push(r);
    });
    var c = proj.curve || {};
    var months = Math.max(1, Math.min(60, Math.round(Number(c.months) || 24)));
    var gain = safe(c.monthly_gain, scope), golive = safe(c.golive, scope);
    var cost = safe(c.build_cost, scope), run = safe(c.running_monthly, scope);
    var curve = { months: months, error: gain.error || golive.error || cost.error || run.error };
    if (!curve.error) {
      var bd = build || {};
      var lowCost = typeof bd.cost_low === 'number' ? bd.cost_low : cost.v;
      var highCost = typeof bd.cost_high === 'number' ? bd.cost_high : cost.v;
      var ramp = Math.max(1, Math.round(Number(c.ramp_months) || RAMP_MONTHS));
      curve.gain = gain.v; curve.golive = golive.v; curve.running = run.v; curve.ramp = ramp;
      curve.cost = { low: lowCost, mid: cost.v, high: highCost };
      curve.mid = cumulative(months, gain.v, golive.v, cost.v, run.v, ramp);
      curve.low = cumulative(months, gain.v, golive.v, lowCost, run.v, ramp);   // cheaper build: higher line
      curve.high = cumulative(months, gain.v, golive.v, highCost, run.v, ramp); // dearer build: lower line
      curve.breakeven = { mid: breakeven(curve.mid), early: breakeven(curve.low), late: breakeven(curve.high) };
    }
    return { outputs: outputs, curve: curve, scope: scope };
  }

  /* ======================================================================
     Browser panel
     ====================================================================== */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }
  function tagHtml(t) {
    var k = String(t || 'V').toUpperCase();
    var words = { V: 'Verified to source', D: 'Worked out by code from verified numbers', A: 'Assumption' };
    return '<span class="tag tag--' + k.toLowerCase() + '" title="' + esc(words[k] || '') + '"><span aria-hidden="true">' + esc(k) + '</span><span class="sr-only">' + esc(words[k] || k) + '</span></span>';
  }
  function leverText(v, lv, locale) {
    var d = Math.max(stepDecimals(lv.step || 1), stepDecimals(lv.min || 0));
    var n = fmtNum(v, d, locale);
    var u = lv.unit || '';
    if (u === '%') { return n + '%'; }
    if (u === 'pts' || u === 'pt') { return n + ' ' + (Number(v) === 1 ? 'pt' : 'pts'); }
    if (u === 'months' || u === 'month') { return n + ' ' + (Number(v) === 1 ? 'month' : 'months'); }
    if (u === 'hours' || u === 'hour') { return n + ' ' + (Number(v) === 1 ? 'hour' : 'hours'); }
    if (u === 'days' || u === 'day') { return n + ' ' + (Number(v) === 1 ? 'day' : 'days'); }
    if (u === 'money') { return fmtNum(v, d, locale); }
    return u ? n + ' ' + u : n;
  }
  function niceStep(range, count) {
    var raw = range / Math.max(1, count);
    var mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10));
    var r = raw / mag;
    var nice = r <= 1 ? 1 : r <= 2 ? 2 : r <= 2.5 ? 2.5 : r <= 5 ? 5 : 10;
    return nice * mag;
  }
  function ticksFor(min, max, count) {
    if (min === max) { max = min + 1; }
    var step = niceStep(max - min, count);
    var lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
    var out = [];
    for (var v = lo; v <= hi + step / 2; v += step) { out.push(Math.round(v / step) * step); }
    return out;
  }

  // The 24-month cumulative curve, drawn in SVG at a given pixel width.
  function curveSvg(res, o) {
    var c = res.curve;
    var W = Math.max(Math.round(o.width || 640), 300);
    var narrow = W < 480;
    var H = narrow ? 230 : 260;
    var m = { t: 26, r: 14, b: 40, l: narrow ? 58 : 70 };
    var pw = W - m.l - m.r, ph = H - m.t - m.b;
    var all = c.mid.concat(c.low, c.high, [0]);
    var ticks = ticksFor(Math.min.apply(null, all), Math.max.apply(null, all), 5);
    var y0 = ticks[0], y1 = ticks[ticks.length - 1];
    function X(mo) { return m.l + (mo / c.months) * pw; }
    function Y(v) { return m.t + ph * (1 - (v - y0) / (y1 - y0)); }
    function pts(arr) { return arr.map(function (v, i) { return X(i).toFixed(1) + ',' + Y(v).toFixed(1); }); }
    var uid = o.uid || 'pc';
    var s = [];
    var be = c.breakeven.mid;
    var desc = 'Cumulative money over ' + c.months + ' months. Starts at minus the build cost, ' +
      (be ? 'breaks even in month ' + be : 'does not break even within ' + c.months + ' months') +
      ', ends at ' + fmtMoney(c.mid[c.months], o.currency, o.locale) + '.';
    s.push('<svg class="pgd-svg pgd-curve" viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" style="width:100%;height:auto" role="img" aria-labelledby="' + uid + '-t ' + uid + '-d">');
    s.push('<title id="' + uid + '-t">Money in and out over ' + c.months + ' months, added up</title><desc id="' + uid + '-d">' + esc(desc) + '</desc>');
    ticks.forEach(function (t) {
      var yy = Y(t).toFixed(1);
      s.push('<line class="' + (t === 0 ? 'g-zero' : 'g-grid') + '" x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + yy + '" y2="' + yy + '"/>');
      s.push('<text class="t-axis" x="' + (m.l - 6) + '" y="' + (Number(yy) + 3.5) + '" text-anchor="end">' + esc(fmtMoneyShort(t, o.currency, o.locale, true)) + '</text>');
    });
    for (var mo = 0; mo <= c.months; mo += (narrow ? 6 : 3)) {
      s.push('<text class="t-axis" x="' + X(mo).toFixed(1) + '" y="' + (H - m.b + 16) + '" text-anchor="middle">' + mo + '</text>');
    }
    s.push('<text class="t-lab" x="' + (m.l + pw / 2).toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle">Months from the start of the build</text>');
    // band between the cheaper and dearer build
    var band = pts(c.low).concat(pts(c.high).reverse());
    s.push('<polygon class="f-band" points="' + band.join(' ') + '"/>');
    // month-0 build-cost range marker
    s.push('<line class="g-costbar" x1="' + X(0).toFixed(1) + '" x2="' + X(0).toFixed(1) + '" y1="' + Y(c.low[0]).toFixed(1) + '" y2="' + Y(c.high[0]).toFixed(1) + '"/>');
    // go-live marker
    if (c.golive > 0 && c.golive <= c.months) {
      var gx = X(c.golive).toFixed(1);
      s.push('<line class="g-golive" x1="' + gx + '" x2="' + gx + '" y1="' + m.t + '" y2="' + (H - m.b) + '"/>');
      s.push('<text class="t-lab" x="' + (Number(gx) + 4) + '" y="' + (m.t - 8) + '">Goes live: month ' + esc(fmtNum(c.golive, Math.round(c.golive) === c.golive ? 0 : 1)) + '</text>');
    }
    s.push('<polyline class="l-mid" points="' + pts(c.mid).join(' ') + '"/>');
    if (be) {
      var bx = X(be), byy = Y(c.mid[be]);
      s.push('<line class="g-be" x1="' + bx.toFixed(1) + '" x2="' + bx.toFixed(1) + '" y1="' + Y(0).toFixed(1) + '" y2="' + (H - m.b) + '"/>');
      s.push('<circle class="p-be" cx="' + bx.toFixed(1) + '" cy="' + byy.toFixed(1) + '" r="5"/>');
      var anchor = bx > W - 150 ? 'end' : 'start';
      var lx = anchor === 'end' ? bx - 8 : bx + 8;
      var bt = 'Break-even: month ' + be, bw = bt.length * 6.9 + 10;
      s.push('<rect class="f-labelbg" x="' + (anchor === 'end' ? lx - bw + 5 : lx - 5).toFixed(1) + '" y="' + (byy - 25).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="20" rx="3"/>');
      s.push('<text class="t-val t-strong" x="' + lx.toFixed(1) + '" y="' + (byy - 10).toFixed(1) + '" text-anchor="' + anchor + '">' + bt + '</text>');
    }
    var lastY = Y(c.mid[c.months]);
    s.push('<circle class="p-end" cx="' + X(c.months).toFixed(1) + '" cy="' + lastY.toFixed(1) + '" r="3.5"/>');
    s.push('</svg>');
    return s.join('');
  }

  var uidN = 0;
  // Mount the interactive panel. ctx: {currency, locale, period, onChange}
  function mount(el, sol, ctx) {
    ctx = ctx || {};
    var proj = sol.projection || {};
    var build = sol.build || {};
    var uid = 'pj' + (++uidN);
    var fo = { currency: ctx.currency, locale: ctx.locale };
    var loc = localeFor(ctx.currency, ctx.locale);
    var state = { scenario: 'expected', values: leverValuesFor(proj, 'expected') };
    var note = proj.note || ('Projection, not a promise. Worked out from your verified ' + (ctx.period || '') + ' numbers and the assumptions listed.');
    // C7 #2: payback and the 24-month money curve depend on the build cost, which the client never sees. They are drawn
    // only in the internal view (builder card, sign-off); the client view shows before → after, profit, revenue and hours.
    var internal = ctx.view === 'internal';

    var levers = (proj.levers || []).map(function (lv) {
      var id = uid + '-' + lv.id;
      var src = lv.source ? '<p class="pgd-lever__src" id="' + id + '-s">Source: ' + esc(lv.source) + (lv.url ? ' <a href="' + esc(lv.url) + '" target="_blank" rel="noopener">link</a>' : '') + '</p>' : '';
      return '<div class="pgd-lever">' +
        '<div class="pgd-lever__top"><label for="' + id + '">' + esc(lv.label) + ' ' + tagHtml('A') + '</label>' +
        '<output class="pgd-lever__val" id="' + id + '-v" for="' + id + '"></output></div>' +
        '<input type="range" id="' + id + '" data-lever="' + esc(lv.id) + '" min="' + esc(lv.min) + '" max="' + esc(lv.max) + '" step="' + esc(lv.step || 1) + '"' + (lv.source ? ' aria-describedby="' + id + '-s"' : '') + '>' +
        '<div class="pgd-lever__range" aria-hidden="true"><span>' + esc(leverText(lv.min, lv, loc)) + '</span><span>' + esc(leverText(lv.max, lv, loc)) + '</span></div>' +
        src + '</div>';
    }).join('');

    var base = proj.baseline || {};
    function isA(b) { return String(b && b.tag || 'V').toUpperCase() === 'A'; }
    var baseRows = Object.keys(base).filter(function (k) { return !isA(base[k]); }).map(function (k) {
      var b = base[k];
      return '<li><span>' + esc(b.label || k) + '</span><span class="pgd-fig">' + esc(b.display) + ' ' + tagHtml(b.tag || 'V') + '</span></li>';
    }).join('');
    // fixed assumptions placed in the baseline (tag A) are listed with the assumptions, never as verified
    var fixedA = Object.keys(base).filter(function (k) { return isA(base[k]); }).map(function (k) {
      var b = base[k];
      return '<li>' + tagHtml('A') + ' <span>' + esc(b.label || k) + ': <span class="pgd-fig pgd-fig--a">' + esc(b.display) + '</span>' +
        (b.source ? ' <span class="pgd-muted">Source: ' + esc(b.source) + '</span>' : '') + '</span></li>';
    }).join('');
    var assumptions = fixedA + (proj.assumptions || []).map(function (a) {
      var src = a.source ? ' <span class="pgd-muted">Source: ' + esc(a.source) + '</span>' : '';
      var link = a.url ? ' <a href="' + esc(a.url) + '" target="_blank" rel="noopener">link</a>' : '';
      return '<li>' + tagHtml('A') + ' <span>' + esc(a.text) + src + link + '</span></li>';
    }).join('');

    el.innerHTML =
      '<p class="pgd-proj__note" role="note"><span aria-hidden="true">!</span> ' + esc(note) + '</p>' +
      '<div class="pgd-proj__grid">' +
        '<div class="pgd-proj__controls">' +
          '<p class="pgd-proj__h" id="' + uid + '-sc">Pick a view</p>' +
          '<div class="pgd-seg" role="group" aria-labelledby="' + uid + '-sc">' +
            ['cautious', 'expected', 'ambitious'].map(function (k) {
              return '<button type="button" data-scenario="' + k + '" aria-pressed="false">' + k.charAt(0).toUpperCase() + k.slice(1) + '</button>';
            }).join('') +
          '</div>' +
          '<p class="pgd-proj__custom" data-custom hidden>Your own view (sliders moved)</p>' +
          '<div class="pgd-levers">' + levers + '</div>' +
        '</div>' +
        '<div class="pgd-proj__results">' +
          '<div class="pgd-outs" data-outs></div>' +
          '<p class="sr-only" aria-live="polite" data-live></p>' +
        '</div>' +
      '</div>' +
      (internal ? '<figure class="pgd-proj__curve">' +
        '<figcaption><span class="pgd-proj__h">Internal: money in and out over ' + esc((proj.curve && proj.curve.months) || 24) + ' months, added up</span>' +
        '<span class="pgd-muted" data-curvecap></span></figcaption>' +
        '<div class="pgd-chart pgd-chart--curve" data-curve></div>' +
      '</figure>' : '') +
      '<div class="pgd-proj__lists">' +
        '<div><p class="pgd-proj__h">Your verified numbers used</p><ul class="pgd-baselist">' + baseRows + '</ul></div>' +
        '<div><p class="pgd-proj__h">What this assumes</p><ul class="pgd-assume">' + assumptions + '</ul></div>' +
      '</div>';

    var outsEl = el.querySelector('[data-outs]');
    var curveEl = el.querySelector('[data-curve]');
    var capEl = el.querySelector('[data-curvecap]');
    var liveEl = el.querySelector('[data-live]');
    var customEl = el.querySelector('[data-custom]');
    var lastRes = null;
    var lastW = 0;

    function outCard(r, extra) {
      var err = r.error && !(r.format === 'months') ? '<p class="pgd-out__err">Can’t work this out: ' + esc(r.error) + '</p>' : '';
      var o2 = { currency: fo.currency, locale: fo.locale, suffix: r.suffix };
      var body;
      if (r.before != null || r.after != null) {
        body = '<p class="pgd-out__ba"><span><span class="pgd-out__k">Now</span> <span class="pgd-fig">' + esc(format(r.before, r.format, o2)) + '</span></span>' +
          '<span class="pgd-out__arrow" aria-hidden="true">→</span><span class="sr-only">after the fix</span>' +
          '<span><span class="pgd-out__k">After</span> <span class="pgd-fig pgd-fig--a">' + esc(format(r.after, r.format, o2)) + ' ' + tagHtml('A') + '</span></span></p>';
      } else {
        body = '<p class="pgd-out__v pgd-fig pgd-fig--a">' + esc(format(r.value, r.format, o2)) + ' ' + tagHtml('A') + '</p>';
      }
      var noteHtml = r.note ? '<p class="pgd-out__note">' + esc(r.note) + '</p>' : '';
      return '<div class="pgd-out' + (r.before != null ? ' pgd-out--wide' : '') + '"><p class="pgd-out__l">' + esc(r.label) + '</p>' + body + (extra || '') + noteHtml + err + '</div>';
    }

    function renderOutputs(res) {
      var byId = {};
      res.outputs.forEach(function (r) { byId[r.id] = r; });
      var html = [];
      res.outputs.forEach(function (r) {
        if (r.id === 'payback' && !internal) { return; } // C7 #2: payback would reveal the build cost; internal view only
        if (r.id === 'people' && byId.hours) { return; } // shown inside the hours card
        if (r.id === 'hours' && byId.people) {
          var p = byId.people;
          var extra = '<p class="pgd-out__people"><span class="pgd-fig pgd-fig--a">= ' + esc(format(p.value, p.format || 'people1', fo)) + '</span></p>' +
            '<p class="pgd-out__note">' + esc(p.note || 'Redeploy or reduce: your choice') + '</p>';
          var hr = Object.assign({}, r, { note: r.note });
          html.push(outCard(hr, extra));
          return;
        }
        html.push(outCard(r));
      });
      outsEl.innerHTML = html.join('');
    }

    function renderCurve(res) {
      if (!curveEl) { return; } // client view: no curve
      var c = res.curve;
      if (c.error) {
        curveEl.innerHTML = '<p class="pgd-out__err">The curve can’t be worked out: ' + esc(c.error) + '</p>';
        capEl.textContent = '';
        return;
      }
      var w = curveEl.clientWidth || 640;
      lastW = w;
      curveEl.innerHTML = curveSvg(res, { width: w, currency: fo.currency, locale: fo.locale, uid: uid + '-cv' });
      var be = c.breakeven;
      var range = '';
      if (be.mid && be.early && be.late && (be.early !== be.mid || be.late !== be.mid)) {
        range = ' (month ' + be.early + ' to ' + be.late + ', depending on the final build cost)';
      }
      capEl.textContent = 'Starts at minus the build cost. The shaded band covers a build cost from ' +
        fmtMoney(c.cost.low, fo.currency, fo.locale) + ' to ' + fmtMoney(c.cost.high, fo.currency, fo.locale) + '. ' +
        'Nothing is gained while it is being built. From go-live the running cost of ' + fmtMoney(c.running, fo.currency, fo.locale) + ' a month applies, and the benefit builds up over the first ' + c.ramp + ' months live. ' +
        (be.mid ? 'Break-even in month ' + be.mid + range + '.' : 'No break-even within ' + c.months + ' months at these settings.');
    }

    function sync() {
      var res = compute(proj, state.values, build);
      lastRes = res;
      (proj.levers || []).forEach(function (lv) {
        var input = el.querySelector('input[data-lever="' + lv.id + '"]');
        var out = document.getElementById(uid + '-' + lv.id + '-v');
        if (input && String(input.value) !== String(state.values[lv.id])) { input.value = state.values[lv.id]; }
        if (input) { input.setAttribute('aria-valuetext', leverText(state.values[lv.id], lv, loc)); }
        if (out) { out.textContent = leverText(state.values[lv.id], lv, loc); }
      });
      Array.prototype.forEach.call(el.querySelectorAll('[data-scenario]'), function (b) {
        b.setAttribute('aria-pressed', b.getAttribute('data-scenario') === state.scenario ? 'true' : 'false');
      });
      customEl.hidden = !!state.scenario;
      renderOutputs(res);
      renderCurve(res);
      if (ctx.onChange) { ctx.onChange(res, state); }
      return res;
    }
    function announce(res) {
      var g = res.outputs.filter(function (r) { return r.id === 'gain'; })[0];
      var be = res.curve.breakeven ? res.curve.breakeven.mid : null;
      liveEl.textContent = (g ? 'Extra profit per year: ' + format(g.value, 'money', fo) + '. ' : '') +
        (!internal ? '' : be ? 'Break-even in month ' + be + '.' : 'No break-even within the chart.');
    }
    function matchScenario() {
      var keys = ['cautious', 'expected', 'ambitious'];
      for (var i = 0; i < keys.length; i++) {
        var vals = leverValuesFor(proj, keys[i]);
        var same = (proj.levers || []).every(function (lv) { return vals[lv.id] === state.values[lv.id]; });
        if (same) { return keys[i]; }
      }
      return null;
    }

    el.addEventListener('click', function (e) {
      var b = e.target.closest('[data-scenario]');
      if (!b || !el.contains(b)) { return; }
      state.scenario = b.getAttribute('data-scenario');
      state.values = leverValuesFor(proj, state.scenario);
      announce(sync());
    });
    el.addEventListener('input', function (e) {
      var t = e.target;
      if (!t.matches || !t.matches('input[data-lever]')) { return; }
      var lv = (proj.levers || []).filter(function (x) { return x.id === t.getAttribute('data-lever'); })[0];
      if (!lv) { return; }
      state.values[lv.id] = clampSnap(t.value, lv);
      state.scenario = matchScenario();
      sync();
    });
    el.addEventListener('change', function (e) {
      if (e.target.matches && e.target.matches('input[data-lever]') && lastRes) { announce(lastRes); }
    });

    sync();
    return {
      resize: function () {
        if (!lastRes) { return; }
        var w = curveEl.clientWidth;
        if (w && Math.abs(w - lastW) > 2) { renderCurve(lastRes); }
      },
      set: function (scenario) { state.scenario = scenario; state.values = leverValuesFor(proj, scenario); return sync(); },
      state: state
    };
  }

  return {
    ExprError: ExprError,
    tokenize: tokenize,
    parse: parse,
    compile: compile,
    evaluate: evaluate,
    evalFormula: evalFormula,
    refs: refs,
    FORMATS: FORMATS,
    format: format,
    fmtNum: fmtNum,
    fmtMoney: fmtMoney,
    fmtMoneyShort: fmtMoneyShort,
    currencySymbol: currencySymbol,
    clampSnap: clampSnap,
    leverValuesFor: leverValuesFor,
    buildScope: buildScope,
    compute: compute,
    curveSvg: curveSvg,
    ticksFor: ticksFor,
    mount: mount,
    esc: esc,
    tagHtml: tagHtml
  };
});
