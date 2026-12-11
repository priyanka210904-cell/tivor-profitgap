/* ==========================================================================
   Tivor — app.js  (window.PGUI, v1.0)
   App shell (sidebar, topbar, engagement switcher, command palette),
   figure / tag / chip helpers, provenance drawer (OP-12 content model),
   toast, modal, Chart.js greyscale defaults with pattern fills, [data-prov]
   auto-binding. Dispatches 'pg:ready' on document when the shell is up.

   Contract: design/mockups/CONTRACT.md.  Spec: docs/20-ui-design.md §2, §3, §6.
   Monochrome only: every colour is read from tokens.css custom properties
   (greys, or rgba of black / white). Nothing here introduces a hue.
   Works when data.js is missing or partial: every PG access is guarded.
   ========================================================================== */
(function () {
  'use strict';

  var W = window, D = document;
  var MINUS = '−';
  var NB = ' ';

  /* ---------- 0. tiny helpers ------------------------------------------- */
  function PG() { return W.PG || {}; }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function $(sel, root) { return (root || D).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || D).querySelectorAll(sel)); }
  function isNum(n) { return typeof n === 'number' && isFinite(n); }
  function isObj(o) { return o && typeof o === 'object' && !Array.isArray(o); }
  function store(k, v) {
    try {
      if (v === undefined) return W.localStorage.getItem(k);
      if (v === null) W.localStorage.removeItem(k); else W.localStorage.setItem(k, v);
    } catch (e) { /* storage may be blocked; the UI renders without it */ }
    return null;
  }
  function prettify(k) {
    var LABELS = {
      moneyIn: 'Money in', moneyOut: 'Money out', afterInterest: 'After-interest result', operatingSpend: 'Operating spend',
      revPerBarrel: 'Revenue per barrel', barrelsPerContainer: 'Barrels per container', rawMaterial: 'Raw material',
      otherOpex: 'Other operating costs', loansNet: 'Loans, net drawn − repaid', inSplit: 'Money in', outSplit: 'Money out',
      relatedNet: 'Related party, net', containers: 'Containers', revenue: 'Revenue', interest: 'Interest', opening: 'Opening balance',
      closing: 'Closing balance', packing: 'Packing', freight: 'Freight', labour: 'Labour', paid: 'Paid', received: 'Received',
      drawn: 'Drawn', repaid: 'Repaid', contribution: 'Contribution', operating: 'Operating margin', categories: 'Operating categories',
      customers: 'Customers', payments: 'Payments out'
    };
    if (LABELS[k]) return LABELS[k];
    var s = String(k).replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ').toLowerCase();
    return s.charAt(0).toUpperCase() + s.slice(1);
  }
  function base(p) { return String(p || '').split('/').pop(); }

  /* ---------- 1. number formatting (Indian grouping, true minus) -------- */
  function group(intStr) {
    var s = String(intStr);
    if (s.length <= 3) return s;
    return s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',' + s.slice(-3);
  }
  function fmtNum(n, dp) {
    if (!isNum(n)) return '—';
    dp = dp == null ? 0 : dp;
    var f = Math.pow(10, dp), abs = Math.abs(n), r = Math.round(abs * f) / f;
    var parts = r.toFixed(dp).split('.');
    return (n < 0 && r !== 0 ? MINUS : '') + group(parts[0]) + (parts[1] ? '.' + parts[1] : '');
  }
  function money(n, div, dp, unit) {
    if (!isNum(n)) return '—';
    var v = n / div, f = Math.pow(10, dp), r = Math.round(Math.abs(v) * f) / f;
    var parts = r.toFixed(dp).split('.');
    return (n < 0 && r !== 0 ? MINUS : '') + '₹' + group(parts[0]) + (parts[1] ? '.' + parts[1] : '') + (unit ? NB + unit : '');
  }
  var F = {
    INR: function (n) { var P = PG(); var s = typeof P.fmtINR === 'function' ? P.fmtINR(n) : null; return typeof s === 'string' ? s : money(n, 1, 0, ''); },
    L: function (n) { var P = PG(); var s = typeof P.fmtL === 'function' ? P.fmtL(n) : null; return typeof s === 'string' ? s : money(n, 1e5, 1, 'L'); },
    Cr: function (n) { var P = PG(); var s = typeof P.fmtCr === 'function' ? P.fmtCr(n) : null; return typeof s === 'string' ? s : money(n, 1e7, 2, 'Cr'); },
    pct: function (n, d, dp) {
      var P = PG(); if (typeof P.pct === 'function' && d != null) { var s = P.pct(n, d); if (typeof s === 'string') return s; }
      var x = d == null ? n : (d === 0 ? NaN : (n / d) * 100);
      return isNum(x) ? (x < 0 ? MINUS : '') + Math.abs(x).toFixed(dp == null ? 1 : dp) + '%' : '—';
    },
    num: fmtNum
  };
  /* value string -> { num:'₹401.5', unit:'L' | '' , text:'₹401.5 L' } so the unit can be typeset small */
  function fmtParts(v, fmt) {
    var fn = fmt === 'num' ? function (n) { return fmtNum(n, 0); } : (F[fmt] || F.L);
    var s = String(fn(v)).replace(/\s+$/, '');
    var m = /^(.*?)[\s ]+(L|Cr)$/.exec(s);
    return m ? { num: m[1], unit: m[2], text: m[1] + NB + m[2] } : { num: s, unit: '', text: s };
  }
  var UNIT_WORD = { L: 'lakh', Cr: 'crore' };

  /* ---------- 2. tag & chip ---------------------------------------------- */
  var TAGS = {
    V: { cls: 'v', name: 'Verified', desc: 'Verified: tied to a source control total' },
    D: { cls: 'd', name: 'Derived', desc: 'Derived: computed in code from verified figures' },
    A: { cls: 'a', name: 'Assumption', desc: 'Assumption: depends on an unconfirmed input and must carry a caveat' }
  };
  function tag(t, opts) {
    var k = String(t || '').toUpperCase(), T = TAGS[k];
    if (!T) return '';
    opts = opts || {};
    if (opts.label) {
      return '<span class="tag tag--label tag--' + T.cls + '" title="' + esc(T.desc) + '"><span class="tag__k">' + k + '</span><span class="tag__l">' + esc(T.name) + '</span></span>';
    }
    return '<span class="tag tag--' + T.cls + '" title="' + esc(T.desc) + '" aria-label="' + esc(T.name) + '">' + k + '</span>';
  }

  var CHIP = {
    pass: ['pass', 'Pass'], ok: ['pass', 'OK'], passed: ['pass', 'Passed'], accepted: ['pass', 'Accepted'], clear: ['pass', 'Clear'], done: ['pass', 'Done'], ties: ['pass', 'Ties'], live: ['pass', 'Live'],
    fail: ['fail', 'Fail'], failed: ['fail', 'Failed'], rejected: ['fail', 'Rejected'], refused: ['fail', 'Refused'], issues: ['fail', 'Issues'], missing: ['fail', 'Missing'], error: ['fail', 'Error'],
    blocked: ['blocked', 'Blocked'], block: ['blocked', 'Blocked'],
    input: ['input', 'Needs input'], 'needs-input': ['input', 'Needs input'], needs_input: ['input', 'Needs input'], needsinput: ['input', 'Needs input'],
    running: ['running', 'Running'], pending: ['pending', 'Pending'], requested: ['pending', 'Requested'], todo: ['pending', 'Pending'],
    unexplained: ['unexplained', 'Unexplained'], na: ['na', 'N/A'], 'n/a': ['na', 'N/A'],
    found: ['found', 'Found'], checked: ['checked', 'Checked'], partial: ['label', 'Partial'], label: ['label', ''], ink: ['ink', '']
  };
  function chip(state, text, opts) {
    var k = String(state == null ? '' : state).toLowerCase();
    var m = CHIP[k], cls, label;
    if (m) { cls = m[0]; label = text != null && text !== '' ? text : m[1]; }
    else { cls = 'label'; label = text != null && text !== '' ? text : state; }
    opts = opts || {};
    return '<span class="chip chip--' + cls + (opts.cls ? ' ' + esc(opts.cls) : '') + '"' + (opts.title ? ' title="' + esc(opts.title) + '"' : '') + '>' + esc(label) + '</span>';
  }

  /* ---------- 3. fig() --------------------------------------------------- */
  function fig(f, fmt, opts) {
    opts = opts || {};
    fmt = fmt || 'L';
    if (isNum(f)) f = { v: f };
    if (!isObj(f) || !isNum(f.v)) return '<span class="num muted">—</span>';
    var s = fmtParts(f.v, fmt), t = String(f.tag || '').toUpperCase(), T = TAGS[t];
    var numCls = 'num' + (t === 'A' ? ' num--a' : '') + (opts.strong ? ' num--strong' : '');
    if (opts.mark && f.v < 0) numCls += ' neg-mark'; else if (opts.mark === 'both' && f.v > 0) numCls += ' pos-mark';
    var numHtml = '<span class="' + numCls + '">' + esc(s.num) + (s.unit ? '<span class="unit">' + s.unit + '</span>' : '') + '</span>';
    var tagHtml = T && opts.tag !== false ? tag(t) : '';
    var lbl = opts.label || f.label || '';
    var attrs = '';
    if (f.prov && opts.prov !== false) {
      var spoken = s.num + (s.unit ? ' ' + UNIT_WORD[s.unit] : '') + (T ? ', ' + T.name.toLowerCase() : '');
      attrs = ' data-prov="' + esc(f.prov) + '" data-v="' + f.v + '" data-fmt="' + esc(fmt) + '"' +
        (T ? ' data-tag="' + t + '"' : '') + (lbl ? ' data-label="' + esc(lbl) + '"' : '') +
        (opts.metric ? ' data-metric="' + esc(opts.metric) + '"' : '') + (opts.period ? ' data-period="' + esc(opts.period) + '"' : '') +
        ' tabindex="0" role="button" aria-label="' + esc((lbl ? lbl + ': ' : '') + spoken + '. Open provenance') + '"';
    }
    return '<span class="fig' + (opts.cls ? ' ' + esc(opts.cls) : '') + '"' + attrs + '>' + numHtml + tagHtml + '</span>';
  }

  /* ---------- 4. information architecture (spec §2) ---------------------- */
  var NAV = [
    { id: 'op-02', label: 'Engagements', crumb: 'Engagements', href: 'op-02-engagements.html', section: 'Workspace', icon: 'list' },
    { id: 'op-03', label: 'Intake', crumb: 'Intake', href: 'op-03-intake.html', section: 'Pipeline', stage: '01', stages: [1] },
    { id: 'op-04', label: 'Scoping', crumb: 'Scoping', href: 'op-04-scoping.html', section: 'Pipeline', stage: '02', stages: [2] },
    { id: 'op-05', label: 'Modules', crumb: 'Modules', href: 'op-05-modules.html', section: 'Pipeline', stage: '03', stages: [3] },
    { id: 'op-06', label: 'Documents', crumb: 'Documents', href: 'op-06-documents.html', section: 'Pipeline', stage: '04–05', stages: [4, 5] },
    { id: 'op-07', label: 'Reconciliation', crumb: 'Extraction & reconciliation gate', href: 'op-07-reconciliation.html', section: 'Pipeline', stage: '06–07', stages: [6, 7], gate: true },
    { id: 'op-08', label: 'Analysis & red-team', crumb: 'Analysis & red-team', href: 'op-08-analysis.html', section: 'Pipeline', stage: '08–09', stages: [8, 9] },
    { id: 'op-09', label: 'Judgment forks', crumb: 'Judgment forks', href: 'op-09-forks.html', section: 'Pipeline', stage: '10', stages: [10] },
    { id: 'op-10', label: 'Output validation', crumb: 'Output validation', href: 'op-10-validation.html', section: 'Pipeline', stage: '11', stages: [11], gate: true },
    { id: 'op-11', label: 'Deliver', crumb: 'Deliver', href: 'op-11-deliver.html', section: 'Pipeline', stage: '12–13', stages: [12, 13] },
    { id: 'op-12', label: 'Provenance drawer', crumb: 'Provenance drawer', href: 'op-12-provenance.html', section: 'Reference', icon: 'file' },
    { id: 'op-13', label: 'Audit log', crumb: 'Audit log', href: 'op-13-audit.html', section: 'Workspace', icon: 'log' },
    { id: 'op-14', label: 'Settings', crumb: 'Settings', href: 'op-14-settings.html', section: 'Workspace', icon: 'gear' }
  ];
  var LOGIN_HREF = 'op-01-login.html';
  function navItem(id) { for (var i = 0; i < NAV.length; i++) if (NAV[i].id === id) return NAV[i]; return null; }

  /* ---------- 5. icons (stroke = currentColor, so they inherit greys) ----- */
  var ICO = {
    list: '<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    log: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9.5 12h6M9.5 16h6"/>',
    gear: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    file: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    chev: '<path d="M6 9l6 6 6-6"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/>',
    open: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    back: '<path d="M15 6l-6 6 6 6"/>'
  };
  function icon(name, cls) {
    return '<svg class="' + (cls || 'nav__ico') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (ICO[name] || '') + '</svg>';
  }

  /* ---------- 6. injected structural CSS (token variables only) ----------- */
  function injectCSS() {
    if ($('#pg-app-css')) return;
    var css = [
      '.topbar .hamburger{display:none}',
      '@media (max-width:900px){.topbar .hamburger{display:inline-grid}}',
      '.fig{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;vertical-align:baseline}',
      '.fig .num{display:inline-block}',
      '.fig[data-prov]:hover .num,.fig[data-prov]:focus-visible .num{text-decoration:underline;text-decoration-color:var(--ink);text-underline-offset:3px;text-decoration-thickness:1px}',
      '.kpi__value .fig{gap:10px}',
      /* sidebar stepper: room for "04\u201305"; the BLOCKED / INPUT tag sits under the title */
      '#pg-sidebar{padding-left:10px;padding-right:10px}',
      '.stepper .step>a,.stepper .step>span.step__row{grid-template-columns:16px 22px minmax(0,1fr);column-gap:4px;align-items:start;padding:7px 8px 7px 10px}',
      '.stepper .step__glyph{line-height:18px}',
      '.stepper .step__n{line-height:18px}',
      '.stepper .step__t{display:flex;flex-direction:column;align-items:flex-start;gap:4px;min-width:0;overflow:visible}',
      '.stepper .step__name{display:block;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
      '.crumbs>a,.crumbs>span:not(.crumbs__sep){flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}',
      '.crumbs>[aria-current="page"]{flex-shrink:0}',
      /* text on the sunken sidebar surface must reach 4.5:1, so muted greys are lifted to ink-2 */
      '.sidebar .step--todo>a,.sidebar .step--todo>span.step__row{color:var(--ink-2)}',
      '.sidebar .step__n,.sidebar .step--todo .step__n{color:var(--ink-2)}',
      '.sidebar .brand__name small,.sidebar__foot{color:var(--ink-2)}',
      '.step.is-viewing>a{font-weight:700;background:var(--surface);box-shadow:inset 3px 0 0 var(--ink)}',
      '.step--todo.is-viewing>a{color:var(--ink)}',
      '.step--todo.is-viewing .step__n{color:var(--ink-2)}',
      '.sidebar .label{display:block}',
      '.sidebar__sec .stepper{margin-top:8px}',
      '.sidebar__ref{margin-top:8px}',
      '.menu__main{display:flex;flex-direction:column;min-width:0;flex:1 1 auto}',
      '.menu__name{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
      '.menu__meta{font-size:11px;line-height:16px;color:var(--ink-2);font-weight:400;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
      '.menu__item[role="menuitemradio"][aria-checked="true"] .menu__name::before{content:"\\2713\\00a0";font-family:var(--font-glyph)}',
      '.menu .menu__item .menu__id{margin-left:auto;font:400 12px/16px var(--font-mono);color:var(--ink-2);flex:none}',
      '.switcher{cursor:pointer}',
      '.switcher .id{white-space:nowrap;flex:none}',
      '.switcher__chev{width:14px;height:14px;flex:none;color:var(--ink-2)}',
      '.searchbtn{cursor:pointer}',
      '.runner-chip{gap:6px}',
      '.runner-chip::before{content:"\\25CF"!important;font-size:8px!important}',
      '.topbar .avatar{cursor:pointer}',
      '.modal--palette{align-items:start;padding-top:12vh}',
      '.modal--palette .modal__panel{width:min(640px,100%)}',
      '.palette__group{padding:10px 12px 4px;font:600 11px/16px var(--font-sans);text-transform:uppercase;letter-spacing:.04em;color:var(--ink-muted)}',
      '.palette__item{cursor:pointer;font-size:14px}',
      '.palette__item .palette__main{min-width:0;flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
      '.palette__foot{display:flex;gap:16px;flex-wrap:wrap;padding:10px 16px;border-top:1px solid var(--line);background:var(--surface-2);font-size:12px;color:var(--ink-2)}',
      '.palette__empty{padding:24px 16px;color:var(--ink-2);text-align:center}',
      /* provenance drawer content */
      '.pg-kv{display:grid;grid-template-columns:88px minmax(0,1fr);gap:8px 12px;font-size:13px;line-height:19px;margin:0}',
      '.pg-kv dt{font:600 11px/19px var(--font-sans);text-transform:uppercase;letter-spacing:.04em;color:var(--ink-2)}',
      '.pg-kv dd{margin:0;font:400 12px/19px var(--font-mono);overflow-wrap:anywhere;min-width:0}',
      '.drawer__back{align-self:flex-start;display:inline-flex;align-items:center;gap:4px;padding:0;border:0;background:none;font:600 12px/16px var(--font-sans);text-decoration:underline;text-underline-offset:3px;color:var(--ink)}',
      '.drawer__back svg{width:14px;height:14px}',
      '.drawer__eyebrow{display:flex;align-items:center;gap:8px;margin-bottom:6px}',
      '.drawer__val-unit{font-size:16px;color:var(--ink-2);margin-left:6px;font-family:var(--font-sans);font-weight:500}',
      '.formula .formula__eq{display:block;margin-top:8px;padding-top:8px;border-top:1px solid var(--line);font:400 12px/20px var(--font-mono);color:var(--ink-2);overflow-wrap:anywhere}',
      '.formula .formula__chip{margin-top:8px}',
      '.formula .formula__words{display:block;font:400 13px/20px var(--font-sans);color:var(--ink);margin-bottom:8px}',
      '.formula .formula__ops{display:flex;flex-wrap:wrap;gap:2px 16px;line-height:26px}',
      '.pg-more{display:block;margin-top:6px}.pg-more>summary{cursor:pointer;font:600 12px/18px var(--font-sans);color:var(--ink-2)}.pg-more[open]>summary{margin-bottom:4px}',
      '.formula .op{font-family:var(--font-sans);color:var(--ink-2);padding:0 4px}',
      '.formula .operand .v{font-weight:400;color:var(--ink-2)}',
      '.drawer__body .table th,.drawer__body .table td{padding:7px 10px}',
      '.drawer__fig .tag--label{align-self:center}',
      '.pg-empty-line{color:var(--ink-2);font-size:13px}',
      '@media (max-width:1200px){.searchbtn{padding:0 8px 0 10px}}',
      /* Desktop topbar: breadcrumbs keep their full width; the switcher and search box give way first (they truncate with an ellipsis). */
      '@media (min-width:901px){.topbar__left{flex:1 0 auto}.topbar__right{flex:0 1 auto}.topbar__right>.menu-host:first-child{min-width:0;flex:0 1 auto}.topbar .switcher{min-width:0;max-width:100%}.searchbtn{min-width:0;flex:0 12 240px;overflow:hidden}.searchbtn__txt{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}',
      '@media (max-width:900px){.topbar__right{gap:8px}}',
      '@media (max-width:720px){.topbar__right{flex:0 1 auto;min-width:0}.topbar__left{flex:0 0 auto}.topbar .switcher{min-width:0;flex:1 1 auto;padding:0 10px}.topbar .switcher .id{display:none}.searchbtn .kbd{display:none}.searchbtn{min-width:36px;padding:0 10px}.pg-kv{grid-template-columns:76px minmax(0,1fr)}.modal--palette{padding-top:8vh;align-items:start}}'
    ].join('\n');
    var st = D.createElement('style'); st.id = 'pg-app-css'; st.textContent = css; D.head.appendChild(st);
  }

  /* ---------- 7. layers: Esc, focus trap, scroll lock --------------------- */
  var layers = [];
  var lockCount = 0;
  function lockScroll() { if (lockCount++ === 0) D.documentElement.style.overflow = 'hidden'; }
  function unlockScroll() { if (--lockCount <= 0) { lockCount = 0; D.documentElement.style.overflow = ''; } }
  function pushLayer(l) { layers.push(l); return l; }
  function dropLayer(l) { var i = layers.indexOf(l); if (i > -1) layers.splice(i, 1); }
  var FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
  function focusables(root) {
    return $$(FOCUSABLE, root).filter(function (el) {
      return !el.hidden && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
    });
  }
  function trapKey(e, root) {
    if (e.key !== 'Tab') return;
    var f = focusables(root);
    if (!f.length) { e.preventDefault(); root.focus(); return; }
    var first = f[0], last = f[f.length - 1], a = D.activeElement;
    if (e.shiftKey && (a === first || !root.contains(a))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (a === last || !root.contains(a))) { e.preventDefault(); first.focus(); }
  }
  D.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      var top = layers[layers.length - 1];
      if (top) { e.preventDefault(); top.close(); return; }
      hideTip();
    } else if (e.key === 'Tab') {
      for (var i = layers.length - 1; i >= 0; i--) if (layers[i].trap) { trapKey(e, layers[i].el); break; }
    }
  }, true);

  /* ---------- 8. toast ---------------------------------------------------- */
  var toastHost = null;
  function toast(text, kind) {
    if (!toastHost) {
      toastHost = D.createElement('div'); toastHost.className = 'toast-host'; toastHost.setAttribute('aria-live', 'polite'); toastHost.setAttribute('aria-atomic', 'false');
      D.body.appendChild(toastHost);
    }
    var k = String(kind || 'ok').toLowerCase();
    var G = { ok: '✓', fail: '✕', error: '✕', info: 'ⓘ', warn: '⚠︎', warning: '⚠︎' };
    var glyph = G[k] || G.ok, isFail = k === 'fail' || k === 'error';
    var t = D.createElement('div');
    t.className = 'toast' + (isFail ? ' toast--fail' : '');
    t.setAttribute('role', isFail ? 'alert' : 'status');
    t.innerHTML = '<span class="toast__g" aria-hidden="true">' + glyph + '</span><span class="toast__t">' + esc(text) + '</span>';
    toastHost.appendChild(t);
    while (toastHost.children.length > 4) toastHost.removeChild(toastHost.firstChild);
    requestAnimationFrame(function () { requestAnimationFrame(function () { t.classList.add('is-on'); }); });
    var ms = Math.min(9000, Math.max(3200, 2200 + String(text).length * 45)) + (isFail ? 1500 : 0);
    var timer = setTimeout(remove, ms);
    function remove() {
      clearTimeout(timer); t.classList.remove('is-on');
      setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 220);
    }
    t.addEventListener('click', remove);
    return t;
  }

  /* ---------- 9. clipboard ------------------------------------------------ */
  function copy(text) {
    return new Promise(function (resolve) {
      function fallback() {
        try {
          var ta = D.createElement('textarea'); ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0';
          D.body.appendChild(ta); ta.select(); var ok = D.execCommand('copy'); D.body.removeChild(ta); resolve(!!ok);
        } catch (e) { resolve(false); }
      }
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(function () { resolve(true); }, fallback);
        else fallback();
      } catch (e) { fallback(); }
    });
  }

  /* ---------- 10. modal --------------------------------------------------- */
  function getModalEl(x) {
    if (!x) return null;
    if (typeof x === 'string') return D.getElementById(x.replace(/^#/, ''));
    return x.nodeType === 1 ? x : null;
  }
  function modal(x) {
    var el = getModalEl(x);
    if (!el) return null;
    if (el.classList.contains('is-open')) return el;
    el.removeAttribute('hidden');
    el.setAttribute('role', el.getAttribute('role') || 'dialog');
    el.setAttribute('aria-modal', 'true');
    var title = $('.modal__title', el);
    if (title && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')) {
      if (!title.id) title.id = 'pgm-t-' + Math.random().toString(36).slice(2, 8);
      el.setAttribute('aria-labelledby', title.id);
    }
    var panel = $('.modal__panel', el) || el;
    if (!panel.hasAttribute('tabindex')) panel.setAttribute('tabindex', '-1');
    var opener = D.activeElement;
    var layer = { kind: 'modal', el: el, trap: true, opener: opener, close: function () { closeModalEl(el); } };
    el.__pgLayer = layer;
    el.classList.add('is-open');
    lockScroll(); pushLayer(layer);
    if (!el.__pgBound) {
      el.__pgBound = true;
      el.addEventListener('mousedown', function (e) { if (e.target === el) el.__downOnBackdrop = true; else el.__downOnBackdrop = false; });
      el.addEventListener('click', function (e) { if (e.target === el && el.__downOnBackdrop) closeModalEl(el); el.__downOnBackdrop = false; });
    }
    setTimeout(function () {
      var af = $('[autofocus]', el);
      var f = af || focusables(panel).filter(function (n) { return !n.matches('[data-close-x]'); })[0] || focusables(panel)[0];
      (f || panel).focus();
    }, 30);
    el.dispatchEvent(new CustomEvent('pg:modal-open', { bubbles: true }));
    return el;
  }
  function closeModalEl(el) {
    if (!el || !el.classList.contains('is-open')) return;
    el.classList.remove('is-open');
    var l = el.__pgLayer; dropLayer(l); unlockScroll();
    if (l && l.opener && l.opener.focus && D.contains(l.opener)) { try { l.opener.focus(); } catch (e) { } }
    el.dispatchEvent(new CustomEvent('pg:modal-close', { bubbles: true }));
  }
  function closeModal(x) {
    var el = getModalEl(x);
    if (el) { closeModalEl(el); return; }
    for (var i = layers.length - 1; i >= 0; i--) if (layers[i].kind === 'modal') { layers[i].close(); return; }
  }

  /* dynamic dialog: PGUI.dialog({title, body, actions:[{label,kind,value}], danger, typed, wide}) -> Promise(value|null) */
  function dialog(o) {
    o = o || {};
    return new Promise(function (resolve) {
      var id = 'pgd-' + Math.random().toString(36).slice(2, 8), done = false;
      var el = D.createElement('div');
      el.className = 'modal' + (o.danger ? ' modal--danger' : '') + (o.wide ? ' modal--wide' : '');
      el.id = id;
      var acts = (o.actions && o.actions.length ? o.actions : [{ label: 'Close', kind: 'secondary', value: null }]);
      el.innerHTML = '<div class="modal__panel"><div class="modal__head"><h2 class="modal__title">' + esc(o.title || '') + '</h2>' +
        '<button type="button" class="icon-btn" data-close-x aria-label="Close dialog">' + icon('x', '') + '</button></div>' +
        '<div class="modal__body">' + (o.body || '') +
        (o.typed ? '<div class="typed-confirm"><label class="small" for="' + id + '-in">Type <code>' + esc(o.typed) + '</code> to confirm</label>' +
          '<input class="input input--mono mt-2" id="' + id + '-in" autocomplete="off" spellcheck="false"></div>' : '') + '</div>' +
        '<div class="modal__foot">' + acts.map(function (a, i) {
          var cls = a.kind === 'primary' ? 'btn--primary' : a.kind === 'destructive' ? 'btn--destructive' : 'btn--secondary';
          return '<button type="button" class="btn ' + cls + '" data-act="' + i + '"' + (o.typed && a.kind !== 'secondary' && a.kind !== 'ghost' ? ' disabled' : '') + '>' + esc(a.label) + '</button>';
        }).join('') + '</div></div>';
      D.body.appendChild(el);
      function finish(v) {
        if (done) return; done = true;
        closeModalEl(el);
        setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 250);
        resolve(v);
      }
      el.addEventListener('pg:modal-close', function () { finish(null); });
      el.addEventListener('click', function (e) {
        var x = e.target.closest('[data-close-x]'); if (x) { finish(null); return; }
        var b = e.target.closest('[data-act]'); if (!b || b.disabled) return;
        var a = acts[+b.getAttribute('data-act')]; if (a.onClick) a.onClick();
        finish(a.value === undefined ? true : a.value);
      });
      if (o.typed) {
        var inp = $('#' + id + '-in', el);
        inp.addEventListener('input', function () {
          var ok = inp.value.trim() === o.typed;
          $$('[data-act]', el).forEach(function (b, i) { if (acts[i].kind !== 'secondary' && acts[i].kind !== 'ghost') b.disabled = !ok; });
        });
      }
      modal(el);
    });
  }

  /* ---------- 11. engagements -------------------------------------------- */
  function engagements() { var e = PG().engagements; return Array.isArray(e) ? e : []; }
  var activeId = null;
  function activeEng() {
    var list = engagements(); if (!list.length) return null;
    var want = activeId || store('pg.engagement');
    try { var q = new URLSearchParams(W.location.search).get('eng'); if (q) want = q; } catch (e) { }
    var i, found = null;
    for (i = 0; i < list.length; i++) if (list[i].id === want) { found = list[i]; break; }
    if (!found) {
      var cid = (PG().company || {}).engagementId;
      for (i = 0; i < list.length; i++) if (list[i].id === cid) { found = list[i]; break; }
    }
    if (!found) for (i = 0; i < list.length; i++) if (list[i].gate === 'blocked') { found = list[i]; break; }
    return found || list[0];
  }
  /* 13 user-facing stages (spec section 2). PG.steps13 / PG.stepper(engId) win when data.js provides them. */
  var STEPS_FALLBACK = [
    { n: 1, name: 'Intake', screen: 'op-03', s: ['S1'] }, { n: 2, name: 'Scoping', screen: 'op-04', s: ['S2'] }, { n: 3, name: 'Modules', screen: 'op-05', s: ['S3'] },
    { n: 4, name: 'Document request', screen: 'op-06', s: ['S4'] }, { n: 5, name: 'Upload & validate', screen: 'op-06', s: ['S5'] },
    { n: 6, name: 'Extract', screen: 'op-07', s: ['S6', 'S7'] }, { n: 7, name: 'Reconcile (gate)', screen: 'op-07', s: ['S8', 'S9', 'S10', 'S11'] },
    { n: 8, name: 'Analyse', screen: 'op-08', s: ['S13'] }, { n: 9, name: 'Red-team', screen: 'op-08', s: ['S14'] }, { n: 10, name: 'Judgment forks', screen: 'op-09', s: ['S12'] },
    { n: 11, name: 'Output validation', screen: 'op-10', s: ['S15', 'S16'] }, { n: 12, name: 'Deliver', screen: 'op-11', s: ['S17'] }, { n: 13, name: 'Tier-1 asks', screen: 'op-11', s: ['S18'] }
  ];
  function steps13() { var s = PG().steps13; return Array.isArray(s) && s.length ? s : STEPS_FALLBACK; }
  var STATE_ALIAS = { done: 'done', complete: 'done', passed: 'done', current: 'current', active: 'current', running: 'current', blocked: 'blocked', input: 'input', 'needs-input': 'input', waiting: 'input', todo: 'todo', pending: 'todo', 'not-started': 'todo' };
  function stepStates(e) {
    var steps = steps13(), P = PG(), out = null;
    if (e && typeof P.stepper === 'function') {
      try {
        var r = P.stepper(e.id);
        if (Array.isArray(r) && r.length) out = r.map(function (x, i) { return { n: x.n || i + 1, name: x.name || (steps[i] && steps[i].name) || '', screen: x.screen || (steps[i] && steps[i].screen), state: STATE_ALIAS[String(x.state).toLowerCase()] || 'todo' }; });
      } catch (err) { out = null; }
    }
    if (out) return out;
    var idx = -1, i;
    if (e) for (i = 0; i < steps.length; i++) if (steps[i].s && steps[i].s.indexOf(e.stage) > -1) { idx = i; break; }
    var delivered = e && /deliver/i.test(String(e.status || ''));
    return steps.map(function (st, k) {
      var state;
      if (delivered) state = 'done';
      else if (idx < 0) state = k === 0 ? 'current' : 'todo';
      else state = k < idx ? 'done' : k === idx ? 'current' : 'todo';
      if (state === 'current' && e) {
        if (e.gate === 'blocked' && st.screen === 'op-07') state = 'blocked';
        else if (/wait|input|fork|client|request/i.test(String(e.status || ''))) state = 'input';
      }
      return { n: st.n, name: st.name, screen: st.screen, state: state };
    });
  }
  /* the step an engagement is on: first not-done step, else the last one */
  function currentStep(e) {
    var st = stepStates(e), i;
    for (i = 0; i < st.length; i++) if (st[i].state !== 'done') return st[i];
    return st[st.length - 1];
  }
  function hrefOf(screen) { var n = navItem(screen); return n ? n.href : navItem('op-02').href; }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function setEngagement(id) {
    var list = engagements(), hit = null;
    for (var i = 0; i < list.length; i++) if (list[i].id === id) hit = list[i];
    if (!hit) return null;
    activeId = id; store('pg.engagement', id);
    renderShell();
    D.dispatchEvent(new CustomEvent('pg:engagement', { detail: hit }));
    return hit;
  }

  /* ---------- 12. shell: sidebar --------------------------------------- */
  var pageId = function () { return (D.body && D.body.getAttribute('data-page')) || ''; };
  function isEngPage(p) { var n = navItem(p); return !!(n && (n.stages || p === 'op-12')); }

  function navLink(n, page) {
    var cur = n.id === page;
    var cnt = '';
    if (n.id === 'op-02' && engagements().length) cnt = '<span class="count count--outline" title="' + engagements().length + ' engagements">' + engagements().length + '</span>';
    return '<a class="nav__item" href="' + esc(n.href) + '"' + (cur ? ' aria-current="page"' : '') + '>' + icon(n.icon || 'file') + '<span>' + esc(n.label) + '</span>' + cnt + '</a>';
  }
  function renderSidebar() {
    var el = $('#pg-sidebar'); if (!el) return;
    el.classList.add('sidebar'); el.setAttribute('aria-label', 'Primary');
    var page = pageId(), e = activeEng(), P = PG(), co = P.company || {};
    var h = '<a class="brand" href="' + esc(navItem('op-02').href) + '" aria-label="Tivor, engagements"><span class="brand__mark" aria-hidden="true">PG</span><span class="brand__name">Tivor<small>Tivor · internal</small></span></a>';
    h += '<nav class="nav" aria-label="Workspace">' + ['op-02', 'op-13', 'op-14'].map(function (id) { return navLink(navItem(id), page); }).join('') + '</nav>';
    if (isEngPage(page) && e) {
      var states = stepStates(e), here = states.filter(function (s) { return s.screen === page; });
      var pick = here.filter(function (s) { return /^(blocked|input|current)$/.test(s.state); })[0] || here[0];
      h += '<div class="sidebar__sec"><div class="sidebar__eng"><span class="label">Engagement</span><div class="eng-name">' + esc(e.client) + '</div><div class="eng-id">' + esc(e.id) + '</div></div>';
      h += '<ol class="stepper" aria-label="Engagement pipeline, ' + states.length + ' stages">';
      states.forEach(function (s) {
        var viewing = s.screen === page, cur = s === pick;
        var tagTxt = s.state === 'input' ? 'Input' : s.state === 'blocked' ? 'Blocked' : '';
        var word = { done: 'done', current: 'current', input: 'needs input', blocked: 'blocked', todo: 'not started' }[s.state];
        h += '<li class="step step--' + s.state + (viewing ? ' is-viewing' : '') + '"><a href="' + esc(hrefOf(s.screen)) + '"' + (cur ? ' aria-current="page"' : '') +
          ' title="' + esc('Stage ' + pad2(s.n) + ' · ' + s.name + ' · ' + word + (s.state === 'todo' ? ' (preview)' : '')) + '">' +
          '<span class="step__glyph" aria-hidden="true"></span><span class="step__n">' + pad2(s.n) + '</span>' +
          '<span class="step__t"><span class="step__name">' + esc(s.name) + '<span class="sr-only">, ' + word + '</span></span>' +
          (tagTxt ? '<span class="step__tag">' + tagTxt + '</span>' : '') + '</span></a></li>';
      });
      h += '</ol><nav class="nav sidebar__ref" aria-label="Reference">' + navLink(navItem('op-12'), page) + '</nav></div>';
    }
    h += '<div class="sidebar__foot">Fact model <span class="mono">' + esc(co.factModelVersion || 'fm-—') + '</span><br>Internal tool · not client-facing<br>Sample data only</div>';
    el.innerHTML = h;
  }

  /* ---------- 13. shell: topbar ------------------------------------------ */
  function crumbHTML(page, e) {
    var n = navItem(page), parts = [];
    var eng = navItem('op-02');
    if (!n) return '';
    if (n.section === 'Workspace') {
      if (page === 'op-02') parts.push('<span aria-current="page">Engagements</span>');
      else parts.push('<span>Workspace</span>', '<span aria-current="page">' + esc(n.crumb) + '</span>');
    } else {
      parts.push('<a href="' + esc(eng.href) + '">Engagements</a>');
      if (e) { var cur = currentStep(e); parts.push('<a class="id" href="' + esc(hrefOf(cur.screen)) + '" title="' + esc(e.client) + '">' + esc(e.id) + '</a>'); }
      parts.push('<span aria-current="page">' + (n.stage ? esc(n.stage + ' ' + n.crumb) : esc(n.crumb)) + '</span>');
    }
    return parts.join('<span class="crumbs__sep" aria-hidden="true">›</span>');
  }
  function renderTopbar() {
    var el = $('#pg-topbar'); if (!el) return;
    el.classList.add('topbar');
    var page = pageId(), e = activeEng(), list = engagements();
    var h = '<div class="topbar__left"><button type="button" class="icon-btn hamburger" data-nav-toggle aria-label="Open navigation" aria-controls="pg-sidebar" aria-expanded="false">' + icon('menu', '') + '</button>' +
      '<nav class="crumbs" aria-label="Breadcrumb">' + crumbHTML(page, e) + '</nav></div><div class="topbar__right">';
    if (e) {
      h += '<div class="menu-host"><button type="button" class="switcher" id="pg-switch" aria-haspopup="menu" aria-expanded="false" aria-controls="pg-switch-menu" title="Switch engagement">' +
        '<span class="id">' + esc(e.id) + '</span><span class="switcher__name">' + esc(e.client) + '</span>' + icon('chev', 'switcher__chev') + '</button>' +
        '<div class="menu menu--right" id="pg-switch-menu" role="menu" aria-label="Switch engagement" hidden><div class="menu__label">Switch engagement</div>' +
        list.map(function (x) {
          var cs = currentStep(x);
          return '<button type="button" class="menu__item" role="menuitemradio" aria-checked="' + (x.id === e.id) + '" data-eng="' + esc(x.id) + '">' +
            '<span class="menu__main"><span class="menu__name">' + esc(x.client) + '</span><span class="menu__meta">' + esc(x.status || ('Stage ' + pad2(cs.n) + ' · ' + cs.name)) + '</span></span>' +
            '<span class="menu__id">' + esc(x.id) + '</span></button>';
        }).join('') + '<div class="menu__sep"></div><a class="menu__item" role="menuitem" href="' + esc(navItem('op-02').href) + '">All engagements</a></div></div>';
    }
    h += '<button type="button" class="searchbtn" data-open-palette aria-label="Search engagements and figures (Command K)">' + icon('search', 'nav__ico') +
      '<span class="searchbtn__txt">Search engagements and figures</span><span class="kbd" aria-hidden="true">⌘K</span></button>' +
      '<span class="chip chip--label runner-chip" title="Model calls run through the official CLI on the owner’s Mac, under the owner’s own login">Local runner · online</span>' +
      '<div class="menu-host"><button type="button" class="avatar" id="pg-user" aria-haspopup="menu" aria-expanded="false" aria-controls="pg-user-menu" aria-label="Operator menu, op:aswin">AS</button>' +
      '<div class="menu menu--right" id="pg-user-menu" role="menu" aria-label="Operator menu" hidden><div class="menu__label">Signed in as</div>' +
      '<div class="menu__item" role="presentation" style="cursor:default"><span class="menu__main"><span class="menu__name">op:aswin</span><span class="menu__meta">Operator · 12 h session</span></span></div><div class="menu__sep"></div>' +
      '<a class="menu__item" role="menuitem" href="' + esc(navItem('op-13').href) + '">Audit log</a><a class="menu__item" role="menuitem" href="' + esc(navItem('op-14').href) + '">Settings</a>' +
      '<div class="menu__sep"></div><a class="menu__item" role="menuitem" href="' + esc(LOGIN_HREF) + '">Sign out</a></div></div></div>';
    el.innerHTML = h;
  }

  function renderShell() {
    closeMenus();
    renderSidebar(); renderTopbar();
    ensureScrimAndSkip();
    syncNavState();
  }

  /* ---------- 14. menus & mobile nav ------------------------------------- */
  var openMenu = null;
  function closeMenus(restore) {
    if (!openMenu) return;
    var m = openMenu; openMenu = null;
    m.menu.hidden = true; m.btn.setAttribute('aria-expanded', 'false'); dropLayer(m.layer);
    if (restore && m.btn.focus) m.btn.focus();
  }
  function toggleMenu(btn) {
    var menu = D.getElementById(btn.getAttribute('aria-controls'));
    if (!menu) return;
    if (openMenu && openMenu.btn === btn) { closeMenus(true); return; }
    closeMenus();
    menu.hidden = false; btn.setAttribute('aria-expanded', 'true');
    var layer = { kind: 'menu', el: menu, trap: false, close: function () { closeMenus(true); } };
    pushLayer(layer); openMenu = { btn: btn, menu: menu, layer: layer };
    var items = $$('[role^="menuitem"]', menu).filter(function (x) { return x.tagName === 'A' || x.tagName === 'BUTTON'; });
    var sel = $('[aria-checked="true"]', menu) || items[0]; if (sel) sel.focus();
  }
  D.addEventListener('keydown', function (e) {
    if (!openMenu) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Home' || e.key === 'End') {
      var items = $$('a.menu__item, button.menu__item', openMenu.menu), i = items.indexOf(D.activeElement);
      if (!items.length) return; e.preventDefault();
      if (e.key === 'Home') i = 0; else if (e.key === 'End') i = items.length - 1;
      else i = (i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      items[i].focus();
    } else if (e.key === 'Tab') closeMenus();
  });

  function appEl() { var s = $('#pg-sidebar') || $('.app > .sidebar'); return s ? s.closest('.app') : $('.app'); }
  function ensureScrimAndSkip() {
    var app = appEl();
    if (app && !$('.nav-scrim', app)) { var s = D.createElement('div'); s.className = 'nav-scrim'; s.setAttribute('data-nav-close', ''); app.appendChild(s); }
    if ($('#pg-main') && !$('.skip-link')) {
      var a = D.createElement('a'); a.className = 'skip-link'; a.href = '#pg-main'; a.textContent = 'Skip to content';
      D.body.insertBefore(a, D.body.firstChild);
    }
  }
  var navLayer = null;
  function navOpen(open) {
    var app = appEl(); if (!app) return;
    var isOpen = app.classList.contains('nav-open');
    if (open === isOpen) return;
    app.classList.toggle('nav-open', open);
    $$('[data-nav-toggle]').forEach(function (b) { b.setAttribute('aria-expanded', open ? 'true' : 'false'); b.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation'); });
    if (open) { navLayer = pushLayer({ kind: 'nav', el: $('.app > .sidebar', app) || app, trap: false, close: function () { navOpen(false); var t = $('[data-nav-toggle]'); if (t) t.focus(); } }); var f = $('.sidebar a', app); if (f && W.matchMedia('(max-width:900px)').matches) setTimeout(function () { f.focus(); }, 30); }
    else if (navLayer) { dropLayer(navLayer); navLayer = null; }
    syncNavState();
  }
  function syncNavState() {
    var app = appEl(), sb = app ? $('.app > .sidebar', app) : null; if (!sb) return;
    var mobile = W.matchMedia('(max-width:900px)').matches, open = app.classList.contains('nav-open');
    if (mobile && !open) sb.setAttribute('inert', ''); else sb.removeAttribute('inert');
    if (!mobile && open) navOpen(false);
  }
  try { W.matchMedia('(max-width:900px)').addEventListener('change', syncNavState); } catch (e) { }

  /* ---------- 15. provenance: index, context, formula -------------------- */
  var figIndex = null;
  var consCache = null;
  function FY(period) {
    var P = PG(); if (!period) return null;
    if (period === 'CONS') {
      if (!consCache && typeof P.consolidated === 'function') { try { consCache = P.consolidated(); } catch (e) { consCache = null; } }
      return consCache;
    }
    return P.fy ? P.fy[period] : null;
  }
  function buildIndex() {
    figIndex = {};
    var fy = PG().fy; if (!isObj(fy)) return;
    var periods = Object.keys(fy);
    var root = function (o, p) { if (isObj(o)) Object.keys(o).forEach(function (k) { if (k !== 'monthly') walk(o[k], [k], '', p); }); };
    periods.forEach(function (p) { root(fy[p], p); });
    var cons = FY('CONS'); if (isObj(cons)) root(cons, 'CONS');
    function walk(node, path, ctxLabel, period) {
      if (Array.isArray(node)) { node.forEach(function (x, i) { walk(x, path.concat(i), ctxLabel, period); }); return; }
      if (!isObj(node)) return;
      if (isNum(node.v) && node.prov) {
        if (!figIndex[node.prov]) {
          var last = path[path.length - 1], parentKey = '', j;
          for (j = path.length - 1; j >= 0; j--) if (typeof path[j] === 'string') { parentKey = path[j]; break; }
          var metric = last === 'amt' ? parentKey : String(last);
          var lastPretty = last === 'amt' ? '' : prettify(String(last));
          var label = ctxLabel ? (ctxLabel + (lastPretty ? ' · ' + lastPretty : '')) : (path[0] === 'ladder' ? 'Margin ladder · ' + prettify(String(last)) : prettify(String(last)));
          figIndex[node.prov] = { fig: node, metric: metric, period: period, path: path.slice(), label: label };
        }
        return;
      }
      var lab = node.label || node.name || node.facility || node.payee || ctxLabel;
      Object.keys(node).forEach(function (k) {
        if (k === 'monthly') return;
        walk(node[k], path.concat(k), typeof node.label === 'string' || typeof node.name === 'string' || typeof node.facility === 'string' || typeof node.payee === 'string' ? lab : ctxLabel, period);
      });
    }
  }
  function getPath(obj, path) {
    var parts = String(path).split('.'), cur = obj;
    for (var i = 0; i < parts.length && cur != null; i++) cur = cur[parts[i]];
    return cur;
  }
  function periodLabel(p) { var d = FY(p); return d && d.label ? d.label : (p === 'CONS' ? 'Consolidated' : (p || '')); }
  function periodShort(p) { var d = FY(p); return d && d.short ? d.short : (p === 'CONS' ? 'Consolidated' : (p || '')); }
  /* 'money_in@FY26' -> { name:'Money in', period:'FY26' } */
  function metricLabel(m) {
    var parts = String(m || '').split('@'), nm = parts[0].replace(/^(solution|tree)_/, '');
    return { name: prettify(nm), period: parts[1] || '' };
  }

  function resolveCtx(provId, figure) {
    var P = PG(); if (!figIndex) buildIndex();
    var f = figure || {}, hit = figIndex[provId] || null, prov = (P.prov || {})[provId] || null;
    var v = isNum(f.v) ? f.v : (isNum(+f.v) && f.v !== '' && f.v != null ? +f.v : (hit ? hit.fig.v : null));
    var tg = String(f.tag || (hit && hit.fig.tag) || '').toUpperCase();
    var metric = f.metric || (hit && hit.metric) || '';
    var period = f.period || (hit && hit.period) || '';
    var label = f.label || '';
    if (!label && hit) label = hit.label + (hit.period ? ' \u00b7 ' + periodLabel(hit.period) : '');
    if (!label && prov && prov.metric) { var ml = metricLabel(prov.metric); label = ml.name + (ml.period ? ' \u00b7 ' + periodLabel(ml.period) : ''); if (!period && ml.period) period = ml.period; }
    return { id: provId, prov: prov, v: v, tag: TAGS[tg] ? tg : '', metric: metric, period: period, label: label || prettify(metric || provId), fmt: f.fmt || 'L', path: hit ? hit.path : null };
  }
  function whereStr(prov) {
    if (!prov) return '';
    var loc = prov.cell ? prov.cell : prov.voucher ? 'Voucher ' + prov.voucher : prov.page != null ? 'p. ' + prov.page : '';
    return [prov.file, prov.sheet, loc].filter(Boolean).join(' › ');
  }
  function refString(ctx) {
    var p = ctx.prov;
    return [ctx.id, p ? whereStr(p) : 'no provenance record', p && p.sha ? 'sha256:' + p.sha : ''].filter(Boolean).join(' · ');
  }
  function computeFn(ctx) {
    var fm = (PG().company || {}).factModelVersion || 'fm-—';
    if (ctx.prov && ctx.prov.fn) return ctx.prov.fn;
    if (ctx.tag === 'V') return 'extract.read_record · ' + fm;
    if (ctx.tag === 'A') return 'assumption register (owner or analyst input) · ' + fm;
    return 'compute.' + (ctx.metric || 'metric') + ' · ' + fm;
  }
  function metricId(ctx) {
    if (ctx.prov && ctx.prov.metric) return ctx.prov.metric;
    if (!ctx.path) return 'fm/' + ctx.id;
    return 'fm/' + ctx.period + '/' + ctx.path.join('.').replace(/\.(\d+)/g, '[$1]');
  }
  function normKey(x) { return String(x || '').toLowerCase().replace(/\.[a-z0-9]{2,5}$/, '').replace(/[^a-z0-9]+/g, ''); }
  /* explicit prov.control wins; otherwise every control that names this file */
  function findControls(ctx) {
    var cs = PG().controls; if (!Array.isArray(cs) || !ctx.prov) return { exact: null, file: [] };
    var p = ctx.prov, i, exact = null, file = [], fk = normKey(base(p.file));
    for (i = 0; i < cs.length; i++) {
      if (p.control && cs[i].id === p.control) exact = cs[i];
      else if (fk && cs[i].doc && (normKey(cs[i].doc).indexOf(fk) > -1 || fk.indexOf(normKey(cs[i].doc)) > -1)) file.push(cs[i]);
    }
    return { exact: exact, file: file };
  }
  function controlWord(c) { return c.result === 'pass' ? 'Ties' : c.result === 'fail' ? 'Does not tie' : 'Control missing'; }
  var RULES = {
    'TALLY-01': 'Transaction found in a paragraph outside any table; captured as a record.',
    'TALLY-02': 'Amount printed in both Debit and Credit columns; kept once, duplicate dropped.',
    'TALLY-03': 'Two transactions merged in one row; split into two records.',
    'TALLY-04': 'By / To marker sat in a different column (5, 6 or 7-column row); side re-derived from position.',
    'TALLY-05': '"(as per details)" composite row; replaced by its expanded sub-lines.',
    'TALLY-06': 'Brought Forward / Carried Over cumulative row; excluded from the sum.',
    'TALLY-07': 'Voucher number glued to the amount (for example "5015,45,049.00"). Split into voucher and amount; the split is checked against the control total.',
    'TALLY-08': 'Closing balance printed only in a paragraph; read as the control value.',
    'TALLY-09': 'Grand total not printed for this year; control document requested from the client.',
    'XLS-01': 'Stray duplicate value in a totals row; row excluded from the SUM range.',
    'XLS-02': 'Date typo normalised and logged for operator review.',
    'XLS-03': 'Quantity read from free-text description (for example "(96 Drums)").'
  };
  function ruleText(id) { var pr = PG().parserRules; if (pr && pr[id]) return pr[id]; return RULES[id] || 'Parser rule fired for this record. See the rule catalogue for the exact pattern.'; }

  /* formula: tokens = [ '+' | '−' | '×' | '÷' | '(' | ')' | {ref, label} | {text} ] */
  function sumTokens(d, key, labelKey, noun) {
    var arr = d[key]; if (!Array.isArray(arr) || !arr.length) return null;
    if (arr.length > 6) return [{ text: 'Σ ' + arr.length + ' ' + noun }];
    var out = [];
    arr.forEach(function (x, i) { if (i) out.push('+'); out.push({ ref: key + '.' + i + '.amt', label: x[labelKey] || noun }); });
    return out;
  }
  function structuralSum(ctx) {
    var d = FY(ctx.period), spec = { moneyIn: ['inSplit', 'label'], moneyOut: ['outSplit', 'label'], operatingSpend: ['categories', 'name'], revenue: ['customers', 'name'] }[ctx.metric];
    if (!d || !spec || !Array.isArray(d[spec[0]]) || !d[spec[0]].length) return null;
    return d[spec[0]].filter(function (x) { return x && x.amt && isNum(x.amt.v); }).map(function (x) { return { id: x.amt.prov, label: x[spec[1]] || spec[0], v: x.amt.v, tag: x.amt.tag, period: '' }; });
  }
  function formulaTokens(ctx) {
    var d = FY(ctx.period), R = function (p, l) { return { ref: p, label: l }; };
    if (!d) return null;
    switch (ctx.metric) {
      case 'closing': return [R('opening', 'Opening'), '+', R('moneyIn', 'Money in'), '−', R('moneyOut', 'Money out')];
      case 'afterInterest': return [R('revenue', 'Revenue'), '−', R('operatingSpend', 'Operating spend'), '−', R('interest', 'Interest')];
      case 'contribution': return d.ladder ? [R('ladder.revenue', 'Revenue'), '−', R('ladder.rawMaterial', 'Raw material'), '−', R('ladder.packing', 'Packing'), '−', R('ladder.freight', 'Freight')] : null;
      case 'operating': return d.ladder ? [R('ladder.revenue', 'Revenue'), '−', R('ladder.rawMaterial', 'Raw material'), '−', R('ladder.packing', 'Packing'), '−', R('ladder.freight', 'Freight'), '−', R('ladder.labour', 'Labour'), '−', R('ladder.otherOpex', 'Other costs')] : null;
      case 'revPerBarrel': return [R('revenue', 'Revenue'), '÷', '(', R('containers', 'Containers'), '×', R('barrelsPerContainer', 'Barrels per container'), ')'];
      default: return null;
    }
  }
  function lhsLabel(ctx) { var suf = ' \u00b7 ' + periodLabel(ctx.period); var l = ctx.label; return ctx.period && l.slice(-suf.length) === suf ? l.slice(0, -suf.length) : l; }
  function operandBtn(o, ctx) {
    var s = isNum(o.v) ? fmtParts(o.v, ctx.fmt) : null;
    return '<button type="button" class="operand" data-prov="' + esc(o.id) + '"' + (isNum(o.v) ? ' data-v="' + o.v + '" data-fmt="' + esc(ctx.fmt) + '"' : '') + (o.tag ? ' data-tag="' + esc(o.tag) + '"' : '') +
      ' data-label="' + esc(o.label + (o.period ? ' · ' + periodLabel(o.period) : '')) + '"' + (o.period ? ' data-period="' + esc(o.period) + '"' : '') + '>' + esc(o.label) + (s ? ' <span class="v">' + esc(s.text) + '</span>' : '') + '</button>';
  }
  /* data-driven formula: prov.inputs are the operand ids. A symbolic equation is shown only when it ties numerically. */
  function inputsFormula(ctx) {
    var prov = ctx.prov, ids = prov && prov.inputs;
    if (!Array.isArray(ids) || !ids.length) return null;
    if (!figIndex) buildIndex();
    var PV = PG().prov || {};
    var ops = ids.map(function (id) {
      var hit = figIndex[id], pv = PV[id], ml = pv && pv.metric ? metricLabel(pv.metric) : null;
      var label = hit ? hit.label : (ml ? ml.name : id), per = hit ? hit.period : (ml ? ml.period : '');
      if (per && per !== ctx.period) label += ' · ' + periodShort(per);
      return { id: id, label: label, v: hit ? hit.fig.v : null, tag: hit ? hit.fig.tag : '', period: per === ctx.period ? '' : per };
    });
    return opsFormula(ctx, ops, prov && prov.note);
  }
  function opsFormula(ctx, ops, words, strict) {
    var prov = ctx.prov;
    var allNum = isNum(ctx.v) && ops.every(function (o) { return isNum(o.v); }), sign = null, total = null;
    if (allNum) {
      var plus = ops.reduce(function (a, o) { return a + o.v; }, 0), minus = ops.slice(1).reduce(function (a, o) { return a - o.v; }, ops[0].v);
      if (Math.abs(plus - ctx.v) <= 1) { sign = '+'; total = plus; } else if (ops.length > 1 && Math.abs(minus - ctx.v) <= 1) { sign = '−'; total = minus; }
    }
    var MAX = 8, shown = ops.slice(0, MAX), more = ops.slice(MAX);
    var h = '';
    if (sign) {
      h += '<div class="formula"><span class="formula__lhs">' + esc(lhsLabel(ctx)) + '</span><span class="op">=</span>';
      shown.forEach(function (o, k) { if (k) h += '<span class="op">' + (sign === '+' ? '+' : (k ? '−' : '')) + '</span>'; h += operandBtn(o, ctx); });
      if (more.length) h += '<details class="pg-more"><summary>+ ' + more.length + ' more operands</summary>' + more.map(function (o) { return operandBtn(o, ctx); }).join('<span class="op">' + sign + '</span>') + '</details>';
      if (ops.length <= MAX) h += '<span class="formula__eq">₹ ' + ops.map(function (o, k) { return (k ? (sign === '+' ? '+ ' : '− ') : '') + fmtNum(o.v, 0); }).join(' ') + ' = ' + fmtNum(total, 0) + '</span>';
      else h += '<span class="formula__eq">Σ of ' + ops.length + ' operands = ₹ ' + fmtNum(total, 0) + '</span>';
      h += '<div class="formula__chip">' + chip('pass', 'Operands tie to this figure') + '</div></div>';
    } else {
      h += '<div class="formula"><span class="formula__words">' + esc((words || 'Computed from the operands below.').replace(/\s*$/, '')) + '</span><span class="formula__ops">' + shown.map(function (o) { return operandBtn(o, ctx); }).join('');
      if (more.length) h += '<details class="pg-more"><summary>+ ' + more.length + ' more operands</summary>' + more.map(function (o) { return operandBtn(o, ctx); }).join('') + '</details>';
      h += '</span>';
      if (strict && allNum) { var sigma = ops.reduce(function (a, o) { return a + o.v; }, 0); h += '<div class="formula__chip">' + chip('fail', 'Operands sum to \u20B9 ' + fmtNum(sigma, 0) + ' \u00b7 \u0394 ' + fmtNum(sigma - ctx.v, 0)) + '</div>'; }
      h += '</div>';
    }
    return h;
  }
  function formulaHTML(ctx) {
    var viaInputs = inputsFormula(ctx); if (viaInputs) return viaInputs;
    var sums = structuralSum(ctx); if (sums) return opsFormula(ctx, sums, null, true);
    var toks = formulaTokens(ctx);
    if (!toks) return null;
    var d = FY(ctx.period), expr = [], vals = [], ok = true, h = '';
    toks.forEach(function (t) {
      if (typeof t === 'string') { h += '<span class="op">' + esc(t) + '</span>'; expr.push(t === '−' ? '-' : t === '÷' ? '/' : t === '×' ? '*' : t); vals.push(t); return; }
      if (t.text) { h += '<span>' + esc(t.text) + '</span>'; ok = false; return; }
      var f = getPath(d, t.ref);
      if (isObj(f) && isNum(f.v)) {
        var s = fmtParts(f.v, ctx.fmt);
        h += '<button type="button" class="operand"' + (f.prov ? ' data-prov="' + esc(f.prov) + '" data-v="' + f.v + '" data-fmt="' + esc(ctx.fmt) + '"' + (f.tag ? ' data-tag="' + esc(f.tag) + '"' : '') + ' data-label="' + esc(t.label + ' · ' + periodLabel(ctx.period)) + '" data-period="' + esc(ctx.period) + '"' : '') + '>' + esc(t.label) + ' <span class="v">' + esc(s.text) + '</span></button>';
        expr.push(String(f.v)); vals.push(f.v);
      } else { h += '<span class="muted">' + esc(t.label) + ' (not in fact model)</span>'; ok = false; }
    });
    var eq = '', chipH = '';
    if (ok && isNum(ctx.v)) {
      var total = null;
      try { total = Function('"use strict";return (' + expr.join(' ') + ')')(); } catch (e) { total = null; }
      eq = vals.map(function (x) { return isNum(x) ? fmtNum(x, 0) : x; }).join(' ').replace(/\* /g, '× ').replace(/\/ /g, '÷ ').replace(/- /g, '− ');
      if (isNum(total)) {
        eq += ' = ' + fmtNum(total, 0);
        chipH = Math.abs(total - ctx.v) <= 1 ? chip('pass', 'Operands tie to this figure') : chip('fail', 'Does not tie: Δ ' + fmtNum(total - ctx.v, 0));
      }
    }
    return '<div class="formula"><span class="formula__lhs">' + esc(lhsLabel(ctx)) + '</span><span class="op">=</span>' + h +
      (eq ? '<span class="formula__eq">₹ ' + esc(eq) + '</span>' : '') + (chipH ? '<div class="formula__chip">' + chipH + '</div>' : '') + '</div>';
  }

  function recordsFor(ctx) {
    var prov = ctx.prov || {}, d = FY(ctx.period), rows = [], m = ctx.metric;
    var explicit = prov.largest || prov.topRecords || prov.top;
    if (Array.isArray(explicit)) {
      return explicit.slice(0, 5).map(function (r) { return { date: r.date || '—', ref: r.voucher || r.ref || '—', who: r.ledger || r.payee || r.name || '', sub: r.category || '', fig: isObj(r.amt) ? r.amt : (isNum(r.amt) ? { v: r.amt, tag: 'V' } : null) }; });
    }
    if (!d) return rows;
    if (/^(moneyOut|operatingSpend|outSplit|categories|payments)$/.test(m) && Array.isArray(d.payments)) {
      d.payments.slice(0, 5).forEach(function (p) { rows.push({ date: p.date || '—', ref: p.voucher || '—', who: p.payee || '', sub: p.category || '', fig: p.amt }); });
    } else if (/^(revenue|customers)$/.test(m) && Array.isArray(d.customers)) {
      d.customers.slice().sort(function (a, b) { return (b.amt && b.amt.v || 0) - (a.amt && a.amt.v || 0); }).slice(0, 5).forEach(function (c) { rows.push({ date: '—', ref: c.invoices != null ? c.invoices + ' invoices' : '—', who: c.name || '', sub: 'Invoiced revenue', fig: c.amt }); });
    } else if (prov.voucher && Array.isArray(d.payments)) {
      d.payments.forEach(function (p) { if (String(p.voucher) === String(prov.voucher)) rows.push({ date: p.date || '—', ref: p.voucher, who: p.payee || '', sub: p.category || '', fig: p.amt }); });
    }
    return rows;
  }

  /* ---------- 16. provenance drawer -------------------------------------- */
  var drawer = null, scrim = null, provStack = [], drawerLayer = null, drawerOpener = null;
  function ensureDrawer() {
    if (drawer) return;
    scrim = D.createElement('div'); scrim.className = 'scrim'; scrim.id = 'pg-scrim';
    drawer = D.createElement('aside'); drawer.className = 'drawer'; drawer.id = 'pg-drawer';
    drawer.setAttribute('role', 'dialog'); drawer.setAttribute('aria-modal', 'true'); drawer.setAttribute('aria-labelledby', 'pg-drawer-title'); drawer.setAttribute('aria-hidden', 'true'); drawer.setAttribute('tabindex', '-1');
    drawer.innerHTML = '<div class="drawer__head"><div style="min-width:0"><div class="drawer__eyebrow" id="pg-drawer-eyebrow"></div><h2 class="drawer__title" id="pg-drawer-title"></h2><div class="drawer__crumbs" id="pg-drawer-crumbs"></div></div>' +
      '<button type="button" class="icon-btn" data-drawer-close aria-label="Close provenance drawer">' + icon('x', '') + '</button></div>' +
      '<div class="drawer__body" id="pg-drawer-body"></div><div class="drawer__foot" id="pg-drawer-foot"></div>';
    D.body.appendChild(scrim); D.body.appendChild(drawer);
    scrim.addEventListener('click', closeDrawer);
    drawer.addEventListener('click', function (e) {
      if (e.target.closest('[data-drawer-close]')) { closeDrawer(); return; }
      if (e.target.closest('[data-drawer-back]')) { provStack.pop(); var top = provStack[provStack.length - 1]; if (top) renderDrawer(top.id, top.figure); return; }
      var a = e.target.closest('[data-act]'); if (!a) return;
      var top2 = provStack[provStack.length - 1]; if (!top2) return;
      var ctx = resolveCtx(top2.id, top2.figure);
      if (a.getAttribute('data-act') === 'copy-ref') {
        copy(refString(ctx)).then(function (ok) { toast(ok ? 'Reference copied: ' + ctx.id : 'Copy is not available here. Select the reference and copy it.', ok ? 'ok' : 'info'); });
      } else if (a.getAttribute('data-act') === 'open-file') {
        toast('Opening ' + (ctx.prov ? whereStr(ctx.prov) : 'source') + '. The file viewer is not part of this mockup.', 'info');
      }
    });
  }

  function sourceKV(prov) {
    var rows = [['Sheet', prov.sheet], ['Cell', prov.cell], ['Voucher', prov.voucher], ['Page', prov.page != null ? String(prov.page) : null]].filter(function (r) { return r[1]; });
    return rows.length ? '<dl class="pg-kv">' + rows.map(function (r) { return '<dt>' + r[0] + '</dt><dd>' + esc(r[1]) + '</dd>'; }).join('') + '</dl>' : '';
  }

  function renderDrawer(provId, figure) {
    ensureDrawer();
    var P = PG(), ctx = resolveCtx(provId, figure), prov = ctx.prov, T = TAGS[ctx.tag] || null;
    var defs = P.kpiDefs || {};
    var def = defs[ctx.metric] || (ctx.path && defs[ctx.path[ctx.path.length - 1]]) || '';
    var fmt = ctx.fmt || 'L', parts = fmtParts(ctx.v, fmt), exact = isNum(ctx.v) ? F.INR(ctx.v) : '';
    var h = '';

    if (provStack.length > 1) {
      var prev = provStack[provStack.length - 2], pc = resolveCtx(prev.id, prev.figure);
      h += '<button type="button" class="drawer__back" data-drawer-back>' + icon('back', '') + 'Back to ' + esc(pc.label) + '</button>';
    }
    if (!prov) {
      h += '<div class="alert alert--block" role="alert"><span></span><div class="alert__body"><span class="alert__title">No provenance record for ' + esc(provId) + '</span><p>This figure cannot be traced to a source. A figure without lineage must not ship (output check O1).</p></div></div>';
    }

    /* Figure */
    h += '<section class="drawer__sec"><span class="label">Figure</span><div class="drawer__fig"><span class="val' + (ctx.tag === 'A' ? ' num--a' : '') + '">' + esc(parts.num) + (parts.unit ? '<span class="drawer__val-unit">' + parts.unit + '</span>' : '') + '</span>' + (T ? tag(ctx.tag, { label: true }) : '') + '</div>';
    h += '<p class="small ink-2 mt-2">' + (exact && (fmt === 'L' || fmt === 'Cr') ? 'Exact <span class="mono">' + esc(exact) + '</span> · ' : '') + (ctx.period ? esc(periodLabel(ctx.period)) + ' · ' : '') + 'fact model <span class="mono">' + esc((P.company || {}).factModelVersion || '—') + '</span></p></section>';

    /* Definition */
    h += '<section class="drawer__sec"><span class="label">Definition</span>' + (def ? '<p>' + esc(def) + '</p>' : '<p class="pg-empty-line">' + esc(T ? T.desc + '.' : 'No definition on file for this figure.') + '</p>');
    if (ctx.tag === 'A') h += '<div class="note note--dashed mt-3"><b>Caveat.</b> ' + esc((prov && prov.caveat) || 'This figure rests on an unconfirmed input.') + ' It must appear with its caveat wherever it is shown, and it cannot be the headline number without one.</div>';
    h += '</section>';

    /* Formula */
    var fh = formulaHTML(ctx);
    h += '<section class="drawer__sec"><span class="label">Formula</span>';
    if (fh) h += fh;
    else if (ctx.tag === 'V') h += '<p class="pg-empty-line">No formula. Read directly from the source record and tied to a control total.</p>';
    else if (ctx.tag === 'A') h += '<p class="pg-empty-line">No formula. This is an input someone chose, not a computed result.</p>';
    else h += '<p class="pg-empty-line">Computed in code by <span class="mono">compute.' + esc(ctx.metric || 'metric') + '</span> from verified figures. No model produced this number.</p>';
    h += '</section>';

    /* Lineage */
    var cf = findControls(ctx), ctl = cf.exact, rec = prov && prov.records != null ? prov.records : null;
    h += '<section class="drawer__sec"><span class="label">Lineage</span><ol class="lineage">';
    h += '<li><span class="k">Metric ID</span><span class="mono">' + esc(metricId(ctx)) + '</span></li>';
    h += '<li><span class="k">Compute</span><span class="mono">' + esc(computeFn(ctx)) + '</span></li>';
    h += '<li><span class="k">Records</span>' + (rec != null ? '<span class="mono">' + fmtNum(rec, 0) + '</span> records \u00b7 <b>0 plugs \u00b7 0 manual edits</b>' : 'Record count not on file') + '</li>';
    if (ctl) {
      var delta = isNum(ctl.actual) && isNum(ctl.expected) ? ctl.actual - ctl.expected : null;
      h += '<li><span class="k">Control check</span>' + esc(ctl.check || ctl.id) + ' ' + chip(ctl.result === 'pass' ? 'pass' : ctl.result === 'fail' ? 'fail' : 'input', controlWord(ctl)) +
        (delta != null ? '<br><span class="mono small ink-2">expected ' + esc(fmtNum(ctl.expected, 0)) + ' \u00b7 actual ' + esc(fmtNum(ctl.actual, 0)) + ' \u00b7 \u0394 ' + esc(fmtNum(delta, 0)) + '</span>' : '') + '</li>';
    } else if (cf.file.length) {
      h += '<li><span class="k">Control checks on this file</span>' + cf.file.slice(0, 4).map(function (c) { return '<div class="row row--8 row--between" style="margin-top:4px"><span>' + esc(c.check || c.id) + '</span>' + chip(c.result === 'pass' ? 'pass' : c.result === 'fail' ? 'fail' : 'input', controlWord(c), { cls: 'chip--sm' }) + '</div>'; }).join('') + '</li>';
    } else {
      h += '<li class="is-empty"><span class="k">Control check</span>' + (ctx.tag === 'V' ? 'No control total linked to this file yet.' : 'Not applicable: ' + (ctx.tag === 'A' ? 'assumptions have no control total.' : 'checked through the figures it is computed from.')) + '</li>';
    }
    h += '<li><span class="k">Source file</span>' + (prov && prov.file ? '<span class="mono">' + esc(prov.file) + '</span>' + (prov.sha ? '<br><span class="mono small ink-2">sha256 …' + esc(prov.sha) + '</span>' : '') : 'Not on file') + '</li></ol></section>';

    /* Source records */
    var recs = recordsFor(ctx), kv = prov ? sourceKV(prov) : '';
    if (recs.length || kv) {
      h += '<section class="drawer__sec"><span class="label">' + (recs.length ? 'Largest source records' : 'Source record') + '</span>';
      if (recs.length) {
        h += '<div class="table-wrap"><table class="table table--dense"><thead><tr><th>Date</th><th>Voucher</th><th>Ledger</th><th class="num">Amount</th></tr></thead><tbody>' +
          recs.map(function (r) {
            return '<tr><td class="w-min mono small">' + esc(r.date) + '</td><td class="w-min id small">' + esc(r.ref) + '</td><td>' + esc(r.who) + (r.sub ? '<span class="sub">' + esc(r.sub) + '</span>' : '') + '</td><td class="num">' + (r.fig ? fig(r.fig, 'INR', { label: r.who }) : '\u2014') + '</td></tr>';
          }).join('') + '</tbody></table></div>';
        if (kv) h += '<div class="mt-3">' + kv + '</div>';
      } else h += kv;
      h += '</section>';
    }

    /* Parser rule + note */
    if (prov && prov.rule) h += '<section class="drawer__sec"><span class="label">Parser rule</span><div class="note"><span class="id">' + esc(prov.rule) + '</span> — ' + esc(ruleText(prov.rule)) + '</div></section>';
    if (prov && prov.note) h += '<section class="drawer__sec"><span class="label">Note</span><div class="note">' + esc(prov.note) + '</div></section>';

    var crumbs = prov ? [prov.file, prov.sheet, prov.cell ? prov.cell : prov.voucher ? 'Voucher ' + prov.voucher : prov.page != null ? 'p. ' + prov.page : null].filter(Boolean) : [];
    $('#pg-drawer-eyebrow').innerHTML = '<span class="eyebrow">Provenance</span><span class="id small ink-2">' + esc(provId) + '</span>';
    $('#pg-drawer-title').textContent = ctx.label;
    $('#pg-drawer-crumbs').innerHTML = crumbs.map(function (c, i) { return (i ? '<span aria-hidden="true">›</span>' : '') + '<span>' + esc(c) + '</span>'; }).join('');
    $('#pg-drawer-body').innerHTML = h;
    $('#pg-drawer-body').scrollTop = 0;
    $('#pg-drawer-foot').innerHTML = '<button type="button" class="btn btn--secondary btn--sm" data-act="open-file"' + (prov ? '' : ' disabled') + '>' + icon('open', 'btn__ico') + 'Open file at row</button>' +
      '<button type="button" class="btn btn--secondary btn--sm" data-act="copy-ref">' + icon('copy', 'btn__ico') + 'Copy reference</button><span class="spacer"></span><span class="small ink-2" style="align-self:center"><span class="kbd">Esc</span> closes</span>';
  }

  function openProvenance(provId, figure) {
    if (!provId) return;
    ensureDrawer(); hideTip();
    var wasOpen = drawer.classList.contains('is-open');
    if (!wasOpen) { provStack = []; drawerOpener = D.activeElement; }
    var top = provStack[provStack.length - 1];
    if (!top || top.id !== provId) provStack.push({ id: provId, figure: figure || null });
    else top.figure = figure || top.figure;
    renderDrawer(provId, provStack[provStack.length - 1].figure);
    if (!wasOpen) {
      drawer.setAttribute('aria-hidden', 'false');
      scrim.classList.add('is-open'); drawer.classList.add('is-open');
      lockScroll();
      drawerLayer = pushLayer({ kind: 'drawer', el: drawer, trap: true, close: closeDrawer });
    }
    setTimeout(function () { var c = $('[data-drawer-close]', drawer); if (!drawer.contains(D.activeElement) && c) c.focus(); }, wasOpen ? 0 : 60);
    D.dispatchEvent(new CustomEvent('pg:provenance', { detail: { id: provId } }));
  }
  function closeDrawer() {
    if (!drawer || !drawer.classList.contains('is-open')) return;
    if (drawerOpener && D.contains(drawerOpener) && drawerOpener.focus) { try { drawerOpener.focus(); } catch (e) { } }
    if (drawer.contains(D.activeElement) && D.activeElement.blur) D.activeElement.blur();
    drawer.classList.remove('is-open'); scrim.classList.remove('is-open'); drawer.setAttribute('aria-hidden', 'true');
    dropLayer(drawerLayer); drawerLayer = null; unlockScroll(); provStack = [];
    drawerOpener = null;
  }

  /* ---------- 17. [data-prov] binding: hover tip, click, keyboard -------- */
  var tipEl = null, tipTarget = null, tipTimer = null;
  function figFromEl(el) {
    var d = el.dataset || {};
    return { v: d.v != null && d.v !== '' ? +d.v : undefined, tag: d.tag, label: d.label, metric: d.metric, period: d.period, fmt: d.fmt };
  }
  function decorate(root) {
    $$('[data-prov]', root || D).forEach(function (el) {
      if (!el.hasAttribute('tabindex') && el.tagName !== 'A' && el.tagName !== 'BUTTON') el.setAttribute('tabindex', '0');
      if (!el.hasAttribute('role') && el.tagName !== 'A' && el.tagName !== 'BUTTON' && el.tagName !== 'TD' && el.tagName !== 'TH') el.setAttribute('role', 'button');
    });
  }
  function showTip(el) {
    var id = el.getAttribute('data-prov'); if (!id) return;
    var ctx = resolveCtx(id, figFromEl(el)), prov = ctx.prov, parts = fmtParts(ctx.v, ctx.fmt);
    var cfs = findControls(ctx), ctl = cfs.exact || (cfs.file.length ? { check: cfs.file.length + ' control' + (cfs.file.length > 1 ? 's' : '') + ' on this file', result: cfs.file.every(function (c) { return c.result === 'pass'; }) ? 'pass' : 'attention' } : null), tg = ctx.tag;
    var h = '<div class="prov-tip__top"><span class="prov-tip__val">' + esc(isNum(ctx.v) ? parts.text : ctx.label) + '</span>' +
      (tg ? '<span class="prov-tip__tag' + (tg === 'D' ? ' prov-tip__tag--d' : tg === 'A' ? ' prov-tip__tag--a' : '') + '">' + tg + '</span><span>' + esc(TAGS[tg].name) + '</span>' : '') + '</div>';
    if (isNum(ctx.v)) h += '<div class="prov-tip__row"><span class="prov-tip__k">Figure</span><span class="prov-tip__v">' + esc(ctx.label) + '</span></div>';
    h += '<div class="prov-tip__row"><span class="prov-tip__k">Source</span><span class="prov-tip__v mono">' + esc(prov ? whereStr(prov) : 'No provenance record') + '</span></div>';
    if (ctl) h += '<div class="prov-tip__row"><span class="prov-tip__k">Check</span><span class="prov-tip__v">' + esc(ctl.check || ctl.id) + ' · ' + esc(ctl.result === 'pass' ? 'all tie' : String(ctl.result)) + '</span></div>';
    h += '<div class="prov-tip__row"><span class="prov-tip__k">Func</span><span class="prov-tip__v mono">' + esc(computeFn(ctx)) + '</span></div>';
    h += '<div class="prov-tip__hint">Enter ↵ open drawer · ⌘C copy reference</div>';
    if (!tipEl) { tipEl = D.createElement('div'); tipEl.className = 'prov-tip'; tipEl.setAttribute('role', 'tooltip'); tipEl.setAttribute('aria-hidden', 'true'); D.body.appendChild(tipEl); }
    tipEl.innerHTML = h; tipTarget = el;
    tipEl.style.left = '0px'; tipEl.style.top = '-9999px';
    var r = el.getBoundingClientRect(), tw = tipEl.offsetWidth, th = tipEl.offsetHeight, vw = D.documentElement.clientWidth, vh = D.documentElement.clientHeight;
    var left = Math.max(8, Math.min(r.left, vw - tw - 8)), top = r.top - th - 8;
    if (top < 8) top = Math.min(r.bottom + 8, vh - th - 8);
    tipEl.style.left = left + 'px'; tipEl.style.top = top + 'px';
    requestAnimationFrame(function () { if (tipEl && tipTarget === el) tipEl.classList.add('is-on'); });
  }
  function hideTip() {
    clearTimeout(tipTimer); tipTarget = null;
    if (tipEl) tipEl.classList.remove('is-on');
  }
  var canHover = false;
  try { canHover = W.matchMedia('(hover:hover)').matches; } catch (e) { }
  D.addEventListener('mouseover', function (e) {
    if (!canHover) return;
    var el = e.target.closest && e.target.closest('[data-prov]');
    if (!el || el === tipTarget) return;
    clearTimeout(tipTimer);
    tipTimer = setTimeout(function () { showTip(el); }, 140);
  });
  D.addEventListener('mouseout', function (e) {
    var el = e.target.closest && e.target.closest('[data-prov]');
    if (!el) return;
    var to = e.relatedTarget;
    if (to && el.contains(to)) return;
    hideTip();
  });
  D.addEventListener('focusin', function (e) {
    var el = e.target.closest && e.target.closest('[data-prov]');
    if (el && el.matches(':focus-visible')) { clearTimeout(tipTimer); showTip(el); }
  });
  D.addEventListener('focusout', function (e) { if (e.target.closest && e.target.closest('[data-prov]')) hideTip(); });
  W.addEventListener('scroll', hideTip, true);
  W.addEventListener('resize', hideTip);
  D.addEventListener('click', function (e) {
    var el = e.target.closest && e.target.closest('[data-prov]');
    if (!el) return;
    if (el.tagName === 'A') e.preventDefault();
    openProvenance(el.getAttribute('data-prov'), figFromEl(el));
  });
  D.addEventListener('keydown', function (e) {
    var el = e.target.closest && e.target.closest('[data-prov]');
    if (!el) return;
    if ((e.key === 'Enter' || e.key === ' ') && el.tagName !== 'BUTTON' && el.tagName !== 'A') { e.preventDefault(); el.click(); return; }
    if ((e.metaKey || e.ctrlKey) && (e.key === 'c' || e.key === 'C') && !String(W.getSelection ? W.getSelection() : '')) {
      var ctx = resolveCtx(el.getAttribute('data-prov'), figFromEl(el));
      e.preventDefault();
      copy(refString(ctx)).then(function (ok) { toast(ok ? 'Reference copied: ' + ctx.id : 'Copy is not available here.', ok ? 'ok' : 'info'); });
    }
  });

  /* generic triggers: [data-modal="id"], [data-close] inside .modal, hamburger, palette */
  D.addEventListener('click', function (e) {
    var t = e.target;
    var m = t.closest('[data-modal]'); if (m) { e.preventDefault(); modal(m.getAttribute('data-modal')); return; }
    var c = t.closest('[data-close]');
    if (c) { var host = c.closest('.modal.is-open'); if (host) closeModalEl(host); }
    var tg = t.closest('[data-nav-toggle]'); if (tg) { navOpen(!(appEl() && appEl().classList.contains('nav-open'))); return; }
    if (t.closest('[data-nav-close]')) { navOpen(false); return; }
    if (t.closest('.sidebar a[href]') && W.matchMedia('(max-width:900px)').matches) navOpen(false);
    var sw = t.closest('#pg-switch, #pg-user'); if (sw) { toggleMenu(sw); return; }
    var eng = t.closest('[data-eng]');
    if (eng) {
      var id = eng.getAttribute('data-eng'), before = activeEng();
      var changed = !before || before.id !== id;
      var hit = setEngagement(id);
      if (hit && changed) toast('Active engagement: ' + hit.client + ' (' + hit.id + ')', 'info');
      var s = $('#pg-switch'); if (s) s.focus();
      return;
    }
    if (t.closest('[data-open-palette]')) { openPalette(); return; }
    if (openMenu && !t.closest('.menu-host')) closeMenus();
  });
  D.addEventListener('keydown', function (e) {
    if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); openPalette(); }
  });
  try {
    new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var a = muts[i].addedNodes;
        for (var j = 0; j < a.length; j++) if (a[j].nodeType === 1) { if (a[j].hasAttribute && a[j].hasAttribute('data-prov')) decorate(a[j].parentNode); else if (a[j].querySelector && a[j].querySelector('[data-prov]')) decorate(a[j]); }
      }
    }).observe(D.documentElement, { childList: true, subtree: true });
  } catch (e) { }

  /* ---------- 18. command palette (Cmd/Ctrl+K) --------------------------- */
  var paletteEl = null;
  function paletteItems() {
    var items = [], P = PG(), list = engagements();
    NAV.forEach(function (n) { items.push({ g: 'Pages', label: n.label, meta: n.stage ? 'Stage ' + n.stage : n.id.toUpperCase(), key: n.label + ' ' + n.id + ' ' + n.crumb, run: function () { W.location.href = n.href; } }); });
    list.forEach(function (x) {
      items.push({ g: 'Engagements', label: x.client, meta: x.id, key: x.client + ' ' + x.id + ' ' + (x.industry || ''), run: function () { setEngagement(x.id); var cs = currentStep(x); if (!isEngPage(pageId())) W.location.href = hrefOf(cs.screen); else toast('Active engagement: ' + x.client + ' (' + x.id + ')', 'info'); } });
    });
    var cp = P.consolidatedPeriods, last = Array.isArray(cp) && cp.length ? cp[cp.length - 1] : null, d = FY(last);
    if (d) {
      [['revenue', 'Revenue'], ['operatingSpend', 'Operating spend'], ['interest', 'Interest'], ['moneyIn', 'Money in'], ['moneyOut', 'Money out'], ['opening', 'Opening balance'], ['closing', 'Closing balance'], ['containers', 'Containers']].forEach(function (k) {
        var f = d[k[0]]; if (!isObj(f) || !isNum(f.v)) return;
        var isCount = k[0] === 'containers';
        items.push({ g: 'Figures', label: k[1] + ' · ' + periodLabel(last), meta: isCount ? fmtNum(f.v, 0) : fmtParts(f.v, 'L').text, key: k[1] + ' ' + last + ' ' + (f.prov || ''), run: function () { if (f.prov) openProvenance(f.prov, { v: f.v, tag: f.tag, label: k[1] + ' · ' + periodLabel(last), metric: k[0], period: last, fmt: isCount ? 'num' : 'L' }); } });
      });
    }
    return items;
  }
  function openPalette() {
    if (paletteEl && paletteEl.classList.contains('is-open')) return;
    if (!paletteEl) {
      paletteEl = D.createElement('div'); paletteEl.className = 'modal modal--palette'; paletteEl.id = 'pg-palette'; paletteEl.setAttribute('aria-label', 'Search engagements and figures');
      paletteEl.innerHTML = '<div class="modal__panel palette"><input class="palette__input" id="pg-palette-in" type="text" role="combobox" aria-expanded="true" aria-controls="pg-palette-list" aria-autocomplete="list" placeholder="Search engagements, pages and figures" autocomplete="off" spellcheck="false" aria-label="Search">' +
        '<div class="palette__list" id="pg-palette-list" role="listbox" aria-label="Results"></div>' +
        '<div class="palette__foot"><span><span class="kbd">↑</span> <span class="kbd">↓</span> move</span><span><span class="kbd">Enter</span> open</span><span><span class="kbd">Esc</span> close</span></div></div>';
      D.body.appendChild(paletteEl);
      var input = $('#pg-palette-in', paletteEl), listEl = $('#pg-palette-list', paletteEl), sel = 0, shown = [];
      var render = function () {
        var q = input.value.trim().toLowerCase(), all = paletteItems();
        shown = all.filter(function (it) { return !q || (it.key + ' ' + it.label + ' ' + it.meta).toLowerCase().indexOf(q) > -1; }).slice(0, 30);
        if (!shown.length) { listEl.innerHTML = '<div class="palette__empty">Nothing matches “' + esc(input.value) + '”. Try a client name, an engagement ID or a figure such as revenue.</div>'; input.removeAttribute('aria-activedescendant'); return; }
        sel = Math.min(sel, shown.length - 1);
        var h = '', g = '';
        shown.forEach(function (it, i) {
          if (it.g !== g) { g = it.g; h += '<div class="palette__group" role="presentation">' + esc(g) + '</div>'; }
          h += '<div class="palette__item' + (i === sel ? ' is-sel' : '') + '" role="option" id="pgp-' + i + '" data-i="' + i + '" aria-selected="' + (i === sel) + '"><span class="palette__main">' + esc(it.label) + '</span>' + (it.g === 'Figures' ? '<span class="val">' + esc(it.meta) + '</span>' : '<span class="id">' + esc(it.meta) + '</span>') + '</div>';
        });
        listEl.innerHTML = h; input.setAttribute('aria-activedescendant', 'pgp-' + sel);
        var cur = $('#pgp-' + sel, listEl); if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: 'nearest' });
      };
      var run = function (i) { var it = shown[i]; if (!it) return; closeModalEl(paletteEl); setTimeout(function () { it.run(); }, 30); };
      input.addEventListener('input', function () { sel = 0; render(); });
      input.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowDown') { e.preventDefault(); if (shown.length) { sel = (sel + 1) % shown.length; render(); } }
        else if (e.key === 'ArrowUp') { e.preventDefault(); if (shown.length) { sel = (sel - 1 + shown.length) % shown.length; render(); } }
        else if (e.key === 'Enter') { e.preventDefault(); run(sel); }
      });
      listEl.addEventListener('mousemove', function (e) { var it = e.target.closest('[data-i]'); if (it && +it.dataset.i !== sel) { sel = +it.dataset.i; $$('.palette__item', listEl).forEach(function (n, i) { n.classList.toggle('is-sel', i === sel); n.setAttribute('aria-selected', i === sel ? 'true' : 'false'); }); input.setAttribute('aria-activedescendant', 'pgp-' + sel); } });
      listEl.addEventListener('click', function (e) { var it = e.target.closest('[data-i]'); if (it) run(+it.dataset.i); });
      paletteEl.addEventListener('pg:modal-open', function () { input.value = ''; sel = 0; render(); });
    }
    closeMenus();
    modal(paletteEl);
    setTimeout(function () { var i = $('#pg-palette-in', paletteEl); if (i) i.focus(); }, 40);
  }

  /* ---------- 19. charts (Chart.js, greyscale, pattern fills) ------------- */
  var chartReg = [];
  function cssv(n) { return getComputedStyle(D.documentElement).getPropertyValue(n).trim(); }
  function chartTheme() {
    var sh = []; for (var i = 1; i <= 8; i++) sh.push(cssv('--shade-' + i));
    return {
      ink: cssv('--series-1'), paper: cssv('--series-2'), line: cssv('--series-line'), grid: cssv('--chart-grid'), axis: cssv('--chart-axis'),
      surface: cssv('--surface'), tipBg: cssv('--tip-bg'), tipFg: cssv('--tip-fg'), shades: sh, sans: cssv('--font-sans'), mono: cssv('--font-mono')
    };
  }
  var PATTERNS = 8;
  function pattern(i) {
    var t = chartTheme(), S = 8, dpr = Math.max(1, Math.min(3, W.devicePixelRatio || 1));
    var c = D.createElement('canvas'); c.width = c.height = S * dpr;
    var x = c.getContext('2d'); x.scale(dpr, dpr);
    var ink = t.ink, paper = t.paper, k = ((i % PATTERNS) + PATTERNS) % PATTERNS;
    function bg(col) { x.fillStyle = col; x.fillRect(0, 0, S, S); }
    function diag(dir, lw) { x.strokeStyle = ink; x.lineWidth = lw; x.beginPath(); if (dir > 0) { x.moveTo(-2, S + 2); x.lineTo(S + 2, -2); } else { x.moveTo(-2, -2); x.lineTo(S + 2, S + 2); } x.stroke(); }
    if (k === 0) bg(ink);
    else if (k === 1) bg(paper);
    else if (k === 2) { bg(paper); diag(1, 1.4); }
    else if (k === 3) { bg(paper); x.fillStyle = ink; [[2, 2], [6, 6]].forEach(function (p) { x.beginPath(); x.arc(p[0], p[1], 1.15, 0, Math.PI * 2); x.fill(); }); }
    else if (k === 4) { bg(paper); x.strokeStyle = ink; x.lineWidth = 1; x.beginPath(); x.moveTo(0, .5); x.lineTo(S, .5); x.moveTo(.5, 0); x.lineTo(.5, S); x.stroke(); }
    else if (k === 5) { bg(paper); diag(-1, 1.4); }
    else if (k === 6) { bg(t.shades[4]); }
    else { bg(paper); diag(1, 1.1); diag(-1, 1.1); }
    var p = x.createPattern(c, 'repeat');
    try { if (p && p.setTransform) p.setTransform(new DOMMatrix([1 / dpr, 0, 0, 1 / dpr, 0, 0])); } catch (e) { }
    return p;
  }
  function colorOf(v, t) {
    if (typeof v !== 'string') return v;
    var m;
    if ((m = /^pattern:(\d+)$/.exec(v))) return pattern(+m[1]);
    if ((m = /^shade:(\d+)$/.exec(v))) return t.shades[Math.max(0, Math.min(7, +m[1] - 1))];
    switch (v) { case 'ink': case 'series1': return t.ink; case 'series2': case 'paper': return t.paper; case 'grid': return t.grid; case 'axis': return t.axis; case 'surface': return t.surface; case 'line': return t.line; }
    return v;
  }
  var BAR_STYLES = ['solid', 'outline', 'hatch', 'dots', 'hatchBack', 'grid'];
  function styleDataset(ds, i, type, t) {
    var st = ds.style || (type === 'line' ? (i % 2 ? 'dash' : 'line') : BAR_STYLES[i % BAR_STYLES.length]);
    var out = {};
    if (type === 'line') {
      out.borderColor = t.ink; out.backgroundColor = t.paper; out.borderWidth = 2; out.tension = 0; out.pointBackgroundColor = t.ink; out.pointBorderColor = t.ink; out.pointRadius = 3; out.pointHoverRadius = 5; out.fill = false;
      if (st === 'dash') { out.borderDash = [6, 4]; out.pointStyle = 'rect'; out.pointBackgroundColor = t.paper; out.pointRadius = 3.5; } else out.pointStyle = 'circle';
    } else {
      out.borderColor = t.ink; out.borderWidth = 1.5;
      switch (st) {
        case 'solid': out.backgroundColor = t.ink; out.borderWidth = 1; break;
        case 'outline': out.backgroundColor = t.paper; break;
        case 'hatch': out.backgroundColor = pattern(2); break;
        case 'hatchBack': out.backgroundColor = pattern(5); break;
        case 'dots': out.backgroundColor = pattern(3); break;
        case 'grid': out.backgroundColor = pattern(4); break;
        case 'light': out.backgroundColor = t.shades[5]; break;
        default: out.backgroundColor = t.ink;
      }
      out.borderRadius = 2; out.borderSkipped = false;
    }
    return out;
  }
  function cloneCfg(o) {
    if (Array.isArray(o)) return o.map(cloneCfg);
    if (isObj(o) && Object.getPrototypeOf(o) === Object.prototype) { var r = {}; Object.keys(o).forEach(function (k) { r[k] = cloneCfg(o[k]); }); return r; }
    return o;
  }
  function deepMerge(a, b) {
    if (!isObj(a) || !isObj(b)) return b === undefined ? a : b;
    var out = {}; Object.keys(a).forEach(function (k) { out[k] = a[k]; });
    Object.keys(b).forEach(function (k) { out[k] = (isObj(a[k]) && isObj(b[k]) && Object.getPrototypeOf(b[k]) === Object.prototype) ? deepMerge(a[k], b[k]) : b[k]; });
    return out;
  }
  function lum(hex) {
    var m = /^#([0-9a-f]{6})$/i.exec(String(hex || '')); if (!m) return null;
    var n = parseInt(m[1], 16); return (0.2126 * (n >> 16 & 255) + 0.7152 * (n >> 8 & 255) + 0.0722 * (n & 255)) / 255;
  }
  var sliceLabels = {
    id: 'pgSliceLabels',
    afterDatasetsDraw: function (chart, args, o) {
      if (!o || o.display === false) return;
      var t = chartTheme(), ctx = chart.ctx, ds = chart.data.datasets[0], meta = chart.getDatasetMeta(0);
      if (!ds || !meta || !meta.data) return;
      var total = ds.data.reduce(function (s, v) { return s + (+v || 0); }, 0); if (!total) return;
      ctx.save(); ctx.font = '600 11px ' + t.mono; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      meta.data.forEach(function (arc, i) {
        var pct = (+ds.data[i] || 0) / total * 100; if (pct < (o.min || 6) || !arc.getCenterPoint) return;
        var p = arc.getCenterPoint(), fill = Array.isArray(ds.backgroundColor) ? ds.backgroundColor[i] : ds.backgroundColor, L = lum(fill);
        var txt = pct.toFixed(0) + '%';
        ctx.fillStyle = L == null ? t.ink : (L < 0.5 ? '#FFFFFF' : '#000000');
        if (L == null) { ctx.lineWidth = 3; ctx.strokeStyle = t.paper; ctx.strokeText(txt, p.x, p.y); }
        ctx.fillText(txt, p.x, p.y);
      });
      ctx.restore();
    }
  };
  var endLabels = {
    id: 'pgEndLabels',
    afterDatasetsDraw: function (chart, args, o) {
      if (!o || !o.display) return;
      var t = chartTheme(), ctx = chart.ctx; ctx.save(); ctx.font = '600 11px ' + t.sans; ctx.textBaseline = 'middle'; ctx.fillStyle = t.ink;
      chart.data.datasets.forEach(function (ds, i) {
        var meta = chart.getDatasetMeta(i); if (meta.hidden || !meta.data.length) return;
        var pt = meta.data[meta.data.length - 1]; if (!pt) return;
        ctx.fillText(ds.label || '', pt.x + 10, pt.y);
      });
      ctx.restore();
    }
  };
  function fmtTip(v, pg) {
    if (typeof pg.fmt === 'function') return pg.fmt(v);
    var dp = pg.dp == null ? 1 : pg.dp;
    return (pg.prefix != null ? '' : '') + (v < 0 ? MINUS : '') + (pg.prefix || '') + fmtNum(Math.abs(v), dp) + (pg.unit ? NB + pg.unit : '');
  }
  function buildChart(canvas, srcCfg) {
    if (!W.Chart) return null;
    var Chart = W.Chart, t = chartTheme(), cfg = cloneCfg(srcCfg), type = cfg.type || 'bar', pg = cfg.pg || {};
    var cart = type === 'bar' || type === 'line';
    var reduce = false; try { reduce = W.matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (e) { }
    Chart.defaults.font.family = t.sans; Chart.defaults.color = t.axis; Chart.defaults.font.size = 12;
    var mono = { family: t.mono, size: 11 };
    var def = {
      responsive: true, maintainAspectRatio: false, animation: reduce ? false : { duration: 240 },
      layout: { padding: { top: 6, right: pg.endLabels ? 128 : 6, bottom: 0, left: 0 } },
      interaction: { mode: type === 'doughnut' || type === 'pie' ? 'nearest' : 'index', intersect: type === 'doughnut' || type === 'pie' },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: t.tipBg, titleColor: t.tipFg, bodyColor: t.tipFg, borderWidth: 0, cornerRadius: 6, padding: 10, boxPadding: 4, displayColors: true, boxWidth: 10, boxHeight: 10,
          titleFont: { family: t.sans, size: 12, weight: '600' }, bodyFont: { family: t.mono, size: 12 },
          callbacks: {
            label: function (c) {
              var v = c.parsed && typeof c.parsed === 'object' ? (c.parsed.y != null ? c.parsed.y : c.parsed.r) : c.parsed;
              if (v == null || !isNum(+v)) v = c.raw;
              var s = fmtTip(+v, pg);
              if (type === 'doughnut' || type === 'pie') {
                var tot = c.dataset.data.reduce(function (a, b) { return a + (+b || 0); }, 0);
                return ' ' + c.label + ': ' + s + (tot ? ' (' + (+v / tot * 100).toFixed(1) + '%)' : '');
              }
              return ' ' + (c.dataset.label ? c.dataset.label + ': ' : '') + s;
            },
            labelColor: function (c) { var ds = c.dataset, bg = Array.isArray(ds.backgroundColor) ? ds.backgroundColor[c.dataIndex] : ds.backgroundColor; return { borderColor: t.tipFg, backgroundColor: bg, borderWidth: 1.5, borderRadius: 1 }; }
          }
        },
        pgSliceLabels: { display: pg.sliceLabels !== false && (type === 'doughnut' || type === 'pie') },
        pgEndLabels: { display: !!pg.endLabels }
      }
    };
    if (cart) {
      def.scales = {
        x: { grid: { display: false }, border: { color: t.axis }, ticks: { color: t.axis, font: mono, maxRotation: 0, autoSkipPadding: 8 } },
        y: { beginAtZero: pg.beginAtZero !== false, grid: { color: t.grid, lineWidth: 1 }, border: { display: false }, ticks: { color: t.axis, font: mono, padding: 8, callback: function (v) { return fmtNum(+v, Number.isInteger(+v) ? 0 : 1); } } }
      };
      if (pg.yLabel) def.scales.y.title = { display: true, text: pg.yLabel, color: t.axis, font: { family: t.mono, size: 11, weight: '500' }, padding: { bottom: 8 } };
      if (type === 'bar') def.datasets = { bar: { barPercentage: .78, categoryPercentage: .8 } };
    } else if (type === 'doughnut' || type === 'pie') {
      def.cutout = type === 'doughnut' ? '62%' : 0; def.radius = '96%';
    }
    cfg.options = deepMerge(def, cfg.options || {});
    cfg.plugins = (cfg.plugins || []).concat([sliceLabels, endLabels]);
    /* datasets: named styles, token colours, pattern strings */
    var data = cfg.data = cfg.data || {}, dss = data.datasets = data.datasets || [];
    dss.forEach(function (ds, i) {
      var dtype = ds.type || type;
      if (dtype === 'doughnut' || dtype === 'pie') {
        var n = (ds.data || []).length;
        if (!ds.backgroundColor) { ds.backgroundColor = []; for (var k = 0; k < n; k++) ds.backgroundColor.push(t.shades[Math.min(7, k)]); }
        if (ds.borderColor == null) ds.borderColor = t.surface; if (ds.borderWidth == null) ds.borderWidth = 2; if (ds.hoverOffset == null) ds.hoverOffset = 4;
      } else if (dtype === 'bar' || dtype === 'line') {
        var base0 = styleDataset(ds, i, dtype, t);
        Object.keys(base0).forEach(function (k2) { if (ds[k2] === undefined) ds[k2] = base0[k2]; });
      }
      ['backgroundColor', 'borderColor', 'pointBackgroundColor', 'pointBorderColor', 'hoverBackgroundColor'].forEach(function (k3) {
        if (Array.isArray(ds[k3])) ds[k3] = ds[k3].map(function (c) { return colorOf(c, t); }); else if (ds[k3] !== undefined) ds[k3] = colorOf(ds[k3], t);
      });
      delete ds.style;
    });
    delete cfg.pg;
    return new Chart(canvas, cfg);
  }
  function chartFn(canvas, config) {
    if (typeof canvas === 'string') canvas = D.querySelector(canvas);
    if (!canvas) return null;
    if (!W.Chart) {
      var host = canvas.parentNode;
      if (host && !$('.chart-note[data-chart-fallback]', host)) { var n = D.createElement('p'); n.className = 'chart-note'; n.setAttribute('data-chart-fallback', ''); n.textContent = 'The chart library could not load. The data table below carries the same numbers.'; host.appendChild(n); }
      return null;
    }
    var prior = W.Chart.getChart ? W.Chart.getChart(canvas) : null; if (prior) prior.destroy();
    var label = (config.pg && config.pg.label) || (config.options && config.options.plugins && config.options.plugins.title && config.options.plugins.title.text) || '';
    canvas.setAttribute('role', 'img'); if (label) canvas.setAttribute('aria-label', label);
    var chart = buildChart(canvas, config);
    var e = null; for (var i = 0; i < chartReg.length; i++) if (chartReg[i].canvas === canvas) e = chartReg[i];
    if (!e) chartReg.push(e = { canvas: canvas });
    e.config = config; e.chart = chart;
    return chart;
  }
  function rebuildCharts() {
    chartReg.forEach(function (e) {
      if (!e.canvas.isConnected) return;
      var prior = W.Chart && W.Chart.getChart ? W.Chart.getChart(e.canvas) : null; if (prior) prior.destroy();
      e.chart = buildChart(e.canvas, e.config);
    });
  }
  try { W.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () { setTimeout(rebuildCharts, 30); }); } catch (e) { }

  /* ---------- 20. theme --------------------------------------------------- */
  function setTheme(mode) {
    var m = mode === 'dark' || mode === 'light' ? mode : 'auto';
    if (m === 'auto') D.documentElement.removeAttribute('data-theme'); else D.documentElement.setAttribute('data-theme', m);
    store('pg.theme', m);
    setTimeout(rebuildCharts, 30);
    D.dispatchEvent(new CustomEvent('pg:theme', { detail: m }));
    return m;
  }
  function getTheme() { return D.documentElement.getAttribute('data-theme') || 'auto'; }
  (function initTheme() { var s = store('pg.theme'); if (s === 'dark' || s === 'light') D.documentElement.setAttribute('data-theme', s); })();

  /* ---------- 21. registration helpers (design system, demos) ------------- */
  function registerProv(id, rec) { W.PG = W.PG || {}; W.PG.prov = W.PG.prov || {}; W.PG.prov[id] = rec; figIndex = null; }
  function registerDef(key, text) { W.PG = W.PG || {}; W.PG.kpiDefs = W.PG.kpiDefs || {}; if (!W.PG.kpiDefs[key]) W.PG.kpiDefs[key] = text; }

  /* ---------- 22. public API + boot -------------------------------------- */
  var PGUI = {
    version: '1.0.0', ready: false,
    nav: NAV,
    fig: fig, tag: tag, chip: chip,
    fmt: F, group: group,
    icon: icon, esc: esc,
    openProvenance: openProvenance, closeProvenance: closeDrawer,
    toast: toast,
    modal: modal, closeModal: closeModal, dialog: dialog,
    chart: chartFn, pattern: pattern, chartTheme: chartTheme,
    copy: copy,
    engagement: activeEng, setEngagement: setEngagement, stepStates: stepStates,
    openPalette: openPalette,
    setTheme: setTheme, getTheme: getTheme,
    registerProv: registerProv, registerDef: registerDef,
    bind: function (root) { decorate(root); },
    whenReady: function (fn) { if (PGUI.ready) fn(); else D.addEventListener('pg:ready', function () { fn(); }, { once: true }); }
  };
  W.PGUI = PGUI;

  function boot() {
    injectCSS();
    renderShell();
    decorate(D);
    try { if (PG().selfTest) { var bad = PG().selfTest(); if (bad && bad.length) console.warn('PG.selfTest failed invariants:', bad); } } catch (e) { console.warn('PG.selfTest threw', e); }
    PGUI.ready = true;
    D.dispatchEvent(new CustomEvent('pg:ready', { detail: { PGUI: PGUI } }));
  }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', boot); else boot();
})();
