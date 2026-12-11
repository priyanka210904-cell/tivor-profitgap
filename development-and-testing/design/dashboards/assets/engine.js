/* ==========================================================================
   Tivor dashboards: the template engine.
   One engine draws every industry from its spec (design/dashboards/SPEC.md).
   - Specs register with PGD.add(spec) from plain <script> files (file:// ok).
   - dashboard.html?i=<id>&q=<question index, 0-based>[&edit=1][&layout=…][&theme=dark]
   - Base frame (SPEC §1): header · 1 solutions · 2 question · 3 key numbers ·
     4 money basics · 5 evidence (re-shaped per question, by layout) ·
     6 also worth your attention · 7 making the fixes stick · 8 data notes · footer.
   Needs assets/projection.js and assets/modules.js loaded first.
   ========================================================================== */
(function () {
  'use strict';
  var M = window.PGDModules, P = window.PGDProjection;
  var esc = M.esc, rich = M.rich, tagHtml = M.tagHtml, figHtml = M.figHtml;

  /* --------------------------------------------------------- registry */
  var INDUSTRIES = [
    { id: 'agro_exports', label: 'Agro & food exports', client: 'Sample Exporter Pvt Ltd (IN, ₹)', layout: 'classic', hero: 'timeline', pattern: 'hatch', patternLabel: 'diagonal hatch', glyph: 'ship' },
    { id: 'textiles', label: 'Textiles & apparel', client: 'Sample Textiles Pvt Ltd (IN, ₹)', layout: 'story', hero: 'waterfall', pattern: 'crosshatch', patternLabel: 'woven crosshatch', glyph: 'spool' },
    { id: 'manufacturing', label: 'Manufacturing & engineering', client: 'Sample Precision Parts Inc. (US, $)', layout: 'cockpit', hero: 'bullet', pattern: 'dots-dense', patternLabel: 'dense dots', glyph: 'gear' },
    { id: 'wholesale', label: 'Wholesale & distribution', client: 'Sample Distributors LLP (IN, ₹)', layout: 'split', hero: 'quadrant', pattern: 'hlines', patternLabel: 'horizontal lines', glyph: 'boxes' },
    { id: 'restaurants', label: 'Restaurants & food service', client: 'Harbor & Pine Provisions LLC (US, $)', layout: 'cockpit', hero: 'heatmap (calendar)', pattern: 'dots-sparse', patternLabel: 'sparse dots', glyph: 'fork-knife' },
    { id: 'retail_ecom', label: 'Retail & e-commerce', client: 'Sample Goods Co. (US, $)', layout: 'board', hero: 'small_multiples', pattern: 'vlines', patternLabel: 'vertical lines', glyph: 'bag' },
    { id: 'hospitality', label: 'Hotels & hospitality', client: 'Sample Harbour Hotel (IN, ₹)', layout: 'story', hero: 'flow', pattern: 'waves', patternLabel: 'wave lines', glyph: 'bed' },
    { id: 'healthcare', label: 'Clinics & healthcare practices', client: 'Sample Family Clinic PLLC (US, $)', layout: 'split', hero: 'stacked_bar', pattern: 'plus', patternLabel: 'plus pattern', glyph: 'cross' },
    { id: 'services', label: 'Professional services & agencies', client: 'Copperleaf Sample Studio (US, $)', layout: 'classic', hero: 'hbars (diverging)', pattern: 'checker', patternLabel: 'checker', glyph: 'briefcase' },
    { id: 'construction', label: 'Construction & contracting', client: 'Sample Builders LLC (US, $)', layout: 'board', hero: 'cards', pattern: 'brick', patternLabel: 'brick', glyph: 'helmet' },
    { id: 'logistics', label: 'Logistics & transport', client: 'Sample Freight Lines (IN, ₹)', layout: 'cockpit', hero: 'scatter', pattern: 'dashes', patternLabel: 'dashes', glyph: 'truck' },
    { id: 'saas', label: 'SaaS & software', client: 'Sample Cloud Inc. (US, $)', layout: 'split', hero: 'cohort', pattern: 'grid', patternLabel: 'grid', glyph: 'cloud' },
    { id: 'generic', label: 'Any other business', client: 'Sample Company (IN or US)', layout: 'classic', hero: 'ladder', pattern: 'none', patternLabel: 'none', glyph: 'building' }
  ];
  var LAYOUTS = ['classic', 'cockpit', 'split', 'story', 'board'];
  var LAYOUT_WORDS = {
    classic: 'main chart full width, then two columns',
    cockpit: 'main chart on the left, a stack of small charts on the right',
    split: 'two main charts side by side, then three columns',
    story: 'alternating rows of finding and chart',
    board: 'a grid of same-height cards'
  };
  var TRUST = {
    full: { label: '\u2713 Fully checked: two sources agree', why: 'Every number was read from two versions of the same records, and both agree.' },
    single: { label: '\u2713 Checked: one source', why: 'The numbers add up and two separate readings agree, but we only had one version of the records.', next: 'Send a second version to make it fully checked.' },
    look: { label: '! Needs a look', why: 'Some numbers need a person to confirm them before you rely on them.' },
    unverified: { label: '\u2715 Couldn\u2019t verify', why: 'We could not confirm these numbers against the original files.' }
  };
  var STATUS = {
    proved: { glyph: '\u2713', word: 'Proved' },
    disproved: { glyph: '\u2715', word: 'Disproved' },
    cant_tell: { glyph: '?', word: 'Can\u2019t tell from this data' }
  };
  var STRENGTH = {
    strong: { dots: '\u25cf\u25cf\u25cf', word: 'Strong recommendation', rank: 3 },
    moderate: { dots: '\u25cf\u25cf\u25cb', word: 'Moderate recommendation', rank: 2 },
    weak: { dots: '\u25cf\u25cb\u25cb', word: 'Weak recommendation', rank: 1 }
  };
  var KINDS = {
    software: 'Software', ai_assistant: 'AI assistant', automation: 'Automation', hardware: 'Sensor / hardware', sensor: 'Sensor / hardware',
    connection: 'Connection to your systems', integration: 'Connection to your systems'
  };
  // Plain-words check for titles typed in the edit preview (same list as tools/validate.js errors).
  var BANNED = /\b(gates?|layers?|testers?|routes?|routing|vendors?|lanes?|recipes?|locators?|schemas?|extractions?|extract(?:s|ed|ing)?|reconciliations?|reconcil(?:e|es|ed|ing)|mcp|task queues?|workers?|provenance|pipelines?|templates?|parsers?|llms?|agents?|orchestrators?|efm|connectors?)\b/i;

  var PGD = window.PGD = window.PGD || {};
  PGD.specs = PGD.specs || {};
  PGD.list = PGD.list || [];
  PGD.problems = PGD.problems || [];
  PGD.INDUSTRIES = INDUSTRIES;
  PGD.LAYOUTS = LAYOUTS;
  PGD.add = function (spec) {
    try {
      if (!spec || typeof spec !== 'object' || !spec.id) { throw new Error('A dashboard spec needs an id.'); }
      if (PGD.specs[spec.id]) { PGD.problems.push('Spec "' + spec.id + '" was added twice; the later one is used.'); }
      else { PGD.list.push(spec.id); }
      PGD.specs[spec.id] = spec;
    } catch (e) { PGD.problems.push(String(e && e.message ? e.message : e)); }
  };

  /* ------------------------------------------------------------ helpers */
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function fnv(str, seed) {
    var h = seed >>> 0;
    for (var i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
    return ('0000000' + h.toString(16)).slice(-8);
  }
  function fingerprint(spec) {
    if (spec.fingerprint) { return spec.fingerprint; }
    var s = '';
    try { s = JSON.stringify(spec); } catch (e) { s = spec.id; }
    var h = fnv(s, 2166136261) + fnv(s, 3735928559);
    return h.match(/.{4}/g).join(' ');
  }
  function todayLabel() {
    var d = new Date();
    return d.getDate() + ' ' + ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getMonth()] + ' ' + d.getFullYear();
  }
  function stripLead(text, word) { return String(text || '').replace(new RegExp('^\\s*' + word + '\\s*:\\s*', 'i'), ''); }
  // C7 #7: build-check answers are "Yes, we can build it" or "Not now"; there is no partner status. Only a confirmed solution reaches the client.
  function isVisibleSolution(sol) { return !!(sol && sol.build && sol.build.status === 'confirmed'); }
  function find(list, id) { for (var i = 0; i < (list || []).length; i++) { if (list[i].id === id) { return list[i]; } } return null; }
  function sectionTags(sec) {
    var tags = [String(sec.tag || 'V').toUpperCase()];
    var json = '';
    try { json = JSON.stringify(sec.data || {}); } catch (e) { json = ''; }
    if (sec.type === 'kpi_row' && S) {
      var ids = (sec.data && sec.data.kpis) || (S.spec.kpis || []).map(function (k) { return k.id; });
      tags = [];
      ids.forEach(function (id) { var k = find(S.spec.kpis, id); var t = k ? String(k.tag || 'V').toUpperCase() : 'V'; if (tags.indexOf(t) < 0) { tags.push(t); } });
      tags.sort(function (a, b) { return 'VDA'.indexOf(a) - 'VDA'.indexOf(b); });
      return tags.length ? tags : ['V'];
    }
    if (/"tag":"D"/.test(json) && tags.indexOf('D') < 0) { tags.push('D'); }
    if ((/"tag":"A"/.test(json) || /\[\[A:/.test(json)) && tags.indexOf('A') < 0) { tags.push('A'); }
    return tags;
  }

  /* ------------------------------------------------------------- state */
  var S = null;
  var projections = [];

  function orderedSpecs() {
    var ids = INDUSTRIES.map(function (x) { return x.id; }).filter(function (id) { return PGD.specs[id]; });
    PGD.list.forEach(function (id) { if (ids.indexOf(id) < 0 && !PGD.specs[id].dev) { ids.push(id); } });
    return ids;
  }
  function pickSpec(id) {
    if (id && PGD.specs[id]) { return { spec: PGD.specs[id], missing: null }; }
    var ids = orderedSpecs();
    var fallback = ids.length ? PGD.specs[ids[0]] : (PGD.list.length ? PGD.specs[PGD.list[0]] : null);
    return { spec: fallback, missing: id || null };
  }
  function questionIndex(spec, q) {
    var qs = spec.questions || [];
    if (q == null || q === '') { return 0; }
    if (/^\d+$/.test(q)) { var n = parseInt(q, 10); return n >= 0 && n < qs.length ? n : 0; }
    for (var i = 0; i < qs.length; i++) { if (qs[i].id === q) { return i; } }
    return 0;
  }
  function compose(st) {
    var spec = st.spec, q = spec.questions[st.q] || {};
    var secs = spec.sections || {};
    var order = (q.order || []).filter(function (id) { return secs[id]; });
    if (q.hero && secs[q.hero]) { order = [q.hero].concat(order.filter(function (id) { return id !== q.hero; })); }
    st.order = order;
    st.titles = {};
    st.changes = [];
    st.edited = false;
  }
  function initState() {
    var p = new URLSearchParams(location.search);
    var picked = pickSpec(p.get('i'));
    if (!picked.spec) { return null; }
    var spec = picked.spec;
    var st = {
      spec: spec, q: questionIndex(spec, p.get('q')),
      // 09 §7.9 (E2E B1): two render modes, chosen by code from the job, never by the page or the AI. Design files default to
      // design_preview; ?mode=client draws exactly what a real client's page draws: no preview bar, no sample-data notice,
      // no edit toolbar, no layout label (test DTP-47). The edit preview exists only in design_preview.
      mode: p.get('mode') === 'client' ? 'client' : 'design_preview',
      edit: p.get('edit') === '1' && p.get('mode') !== 'client',
      // C7 #2 and #4: the build cost, the running cost, payback and the 24-month curve are internal (the builder's card and
      // the sign-off list). ?view=internal is that view; the client view (default) never draws them.
      view: p.get('view') === 'internal' ? 'internal' : 'client',
      layout: LAYOUTS.indexOf(p.get('layout')) >= 0 ? p.get('layout') : null,
      theme: p.get('theme') === 'dark' || p.get('theme') === 'light' ? p.get('theme') : null,
      missing: picked.missing, proofs: []
    };
    compose(st);
    var o = p.get('o');
    if (o) {
      var ids = o.split(/[.,]/).filter(function (id) { return spec.sections[id]; });
      if (ids.length) { st.order = ids; st.edited = true; }
    }
    p.forEach(function (v, k) {
      if (k.indexOf('t-') === 0 && spec.sections[k.slice(2)] && v.trim()) { st.titles[k.slice(2)] = v.trim().slice(0, 80); st.edited = true; }
    });
    return st;
  }
  function query(st) {
    var p = new URLSearchParams();
    p.set('i', st.spec.id);
    p.set('q', String(st.q));
    if (st.mode === 'client') { p.set('mode', 'client'); }
    if (st.view === 'internal') { p.set('view', 'internal'); }
    if (st.edit) { p.set('edit', '1'); }
    if (st.layout) { p.set('layout', st.layout); }
    if (st.theme) { p.set('theme', st.theme); }
    if (st.edited) {
      p.set('o', st.order.join('.'));
      Object.keys(st.titles).forEach(function (k) { p.set('t-' + k, st.titles[k]); });
    }
    return p.toString();
  }
  function relUrl() { return 'dashboard.html' + location.search; }
  function setUrl(push) {
    var qs = '?' + query(S);
    try { history[push ? 'pushState' : 'replaceState']({ pgd: 1 }, '', qs); } catch (e) { /* address bar not writable here */ }
    $all('[data-url]').forEach(function (el) { el.textContent = relUrl(); });
  }

  /* ------------------------------------------------------------ pieces */
  function blockHead(num, title, id, sub) {
    return '<div class="pgd-bhead"><span class="pgd-bhead__n" aria-hidden="true">' + num + '</span><div><h2 class="pgd-bhead__h" id="' + id + '">' + esc(title) + '</h2>' +
      (sub ? '<p class="pgd-bhead__sub">' + esc(sub) + '</p>' : '') + '</div></div>';
  }
  function proofChips(items, context) {
    if (!items || !items.length) { return ''; }
    return '<div class="pgd-proof"><span class="pgd-k">Proof</span><ul class="pgd-proof__list">' + items.map(function (it) {
      var idx = S.proofs.push({ item: it, context: context }) - 1;
      var file = String(it.where || '').split(' \u00b7 ')[0];
      return '<li><button type="button" class="pgd-pchip" data-proof="' + idx + '" aria-label="Where this number came from: ' + esc(it.figure) + ', ' + esc(it.where) + '">' +
        '<span class="pgd-pchip__f' + (String(it.tag).toUpperCase() === 'A' ? ' pgd-fig--a' : '') + '">' + esc(it.figure) + '</span><span class="pgd-pchip__w">' + esc(file) + '</span></button></li>';
    }).join('') + '</ul></div>';
  }
  function strengthHtml(s) {
    var k = STRENGTH[s] || STRENGTH.weak;
    return '<span class="pgd-strength pgd-strength--' + (STRENGTH[s] ? s : 'weak') + '"><span aria-hidden="true">' + k.dots + '</span> ' + k.word + '</span>';
  }

  /* ---- preview bar (demo controls, outside the client frame) */
  function previewBar() {
    var spec = S.spec;
    var dark = document.documentElement.getAttribute('data-theme') === 'dark' ||
      (!document.documentElement.getAttribute('data-theme') && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    var qs = (spec.questions || []).map(function (q, i) {
      return '<button type="button" class="pgd-qbtn" data-q="' + i + '" aria-pressed="' + (i === S.q ? 'true' : 'false') + '"><span class="pgd-qbtn__n" aria-hidden="true">' + (i + 1) + '</span><span class="pgd-qbtn__t">' + esc(q.question) + '</span></button>';
    }).join('');
    var editP = new URLSearchParams(query(S));
    if (S.edit) { editP.delete('edit'); } else { editP.set('edit', '1'); }
    var layoutOpts = '<option value="">Industry default (' + esc(spec.layout || 'classic') + ')</option>' + LAYOUTS.map(function (l) {
      return '<option value="' + l + '"' + (S.layout === l ? ' selected' : '') + '>' + l + '</option>';
    }).join('');
    return '<nav class="pgd-preview" aria-label="Design preview controls"><div class="pgd-wrap">' +
      '<div class="pgd-preview__row">' +
        '<span class="pgd-preview__badge">Design preview \u00b7 sample data</span>' +
        '<a class="pgd-qlink" href="index.html">All industries</a>' +
        '<a class="pgd-qlink" href="dashboard.html?' + esc(editP.toString()) + '">' + (S.edit ? 'Leave edit preview' : 'Edit preview') + '</a>' +
        '<label class="pgd-qlink pgd-layoutsel"><span>Layout</span> <select data-layout>' + layoutOpts + '</select></label>' +
        '<button type="button" class="pgd-qlink" data-theme-toggle aria-pressed="' + (dark ? 'true' : 'false') + '">Dark mode</button>' +
      '</div>' +
      '<div class="pgd-preview__q">' +
        '<p class="pgd-preview__h" id="pgd-qs-h">Try another question</p>' +
        '<p class="pgd-preview__sub">Same engine, same client. Pick a question and the plan, the question, the key numbers and the evidence re-shape to answer it.</p>' +
        '<div class="pgd-qbtns" role="group" aria-labelledby="pgd-qs-h">' + qs + '</div>' +
        '<p class="pgd-url">Address: <code data-url>' + esc(relUrl()) + '</code></p>' +
      '</div>' +
    '</div></nav>';
  }

  /* ---- header */
  function header() {
    var spec = S.spec, c = spec.client || {}, per = spec.period || {};
    var t = TRUST[spec.trust] || TRUST.single;
    var tk = TRUST[spec.trust] ? spec.trust : 'single';
    var periods = (per.options && per.options.length ? per.options : [per.current]).map(function (o) {
      return '<button type="button" data-period="' + esc(o) + '" aria-pressed="' + (o === per.current ? 'true' : 'false') + '">' + esc(o) + '</button>';
    }).join('');
    return '<header class="pgd-head" id="top"><div class="pgd-wrap">' +
      '<div class="pgd-head__top">' + '<span class="pgd-brand" aria-label="Tivor" style="display:inline-flex;align-items:center;gap:6px;font-weight:700;font-size:13px;color:var(--ink)"><svg viewBox="280 292 466 440" width="18" height="17" aria-hidden="true" focusable="false"><g fill="currentColor"><polygon points="296,357 393,302 503,364 406,420"/><polygon points="290,368 508,491 508,596 290,473"/><polygon points="405,548 508,606 508,720 405,662"/><polygon points="414,423 632,302 736,362 516,484"/><polygon points="518,488 621,430 621,666 518,722"/><polygon points="630,433 736,371 736,474 630,535"/></g></svg>Tivor</span>' +
        '<div class="pgd-head__id">' + M.glyph(spec.motif && spec.motif.glyph, 'pgd-glyph pgd-glyph--lg') +
          '<div><p class="pgd-head__ind">' + esc(spec.label) + '</p><h1 class="pgd-head__h1">' + esc(c.name || 'Client') + '</h1></div></div>' +
        '<a class="btn btn--secondary pgd-playbook" href="' + esc(spec.playbook || '#') + '" data-playbook>Playbook (Word / PDF)</a>' +
      '</div>' +
      '<div class="pgd-head__meta">' +
        '<div class="pgd-meta pgd-meta--period"><span class="pgd-meta__l" id="pgd-per-l">Period</span><div class="pgd-seg pgd-seg--scroll" role="group" aria-labelledby="pgd-per-l">' + periods + '</div></div>' +
        '<div class="pgd-meta pgd-trust pgd-trust--' + tk + '"><span class="pgd-trust__label">' + esc(t.label) + '</span><span class="pgd-trust__why">' + esc(t.why) + '</span>' + (t.next ? '<span class="pgd-trust__next">' + esc(t.next) + '</span>' : '') + '</div>' +
        '<div class="pgd-meta"><span class="pgd-meta__l">What the letters mean</span><ul class="pgd-legend">' +
          '<li>' + tagHtml('V') + ' Verified to source</li><li>' + tagHtml('D') + ' Worked out by code from verified numbers</li><li>' + tagHtml('A') + ' <span class="pgd-fig--a">Assumption</span></li></ul></div>' +
        '<div class="pgd-meta"><span class="pgd-meta__l">Data fingerprint</span><code class="pgd-fp">' + esc(fingerprint(spec)) + '</code></div>' +
      '</div>' +
    '</div></header>';
  }

  /* ---- 1 solutions panel */
  function visibleSolutions(q) {
    return (q.solutions || []).filter(function (id) { return isVisibleSolution(S.spec.solutions && S.spec.solutions[id]); });
  }
  function solutionsPanel(q) {
    var sp = q.solutions_panel || {};
    var wrong = (sp.what_went_wrong || []).map(function (w) {
      return '<li class="pgd-wrong"><span class="pgd-wrong__fig">' + figHtml(w.figure, w.tag || 'D') + '</span><span class="pgd-wrong__t">' + rich(w.text) + '</span></li>';
    }).join('');
    var acts = (sp.actions || []).slice().sort(function (a, b) { return (a.rank || 0) - (b.rank || 0); }).map(function (a, i) {
      return '<li class="pgd-action">' +
        '<span class="pgd-action__rank" aria-hidden="true">' + (a.rank || i + 1) + '</span>' +
        '<div class="pgd-action__body">' +
          '<p class="pgd-action__t">' + rich(a.text) + '</p>' +
          '<dl class="pgd-action__meta">' +
            '<div><dt>Owner</dt><dd>' + esc(a.owner) + '</dd></div>' +
            '<div><dt>Target</dt><dd>' + rich(a.target) + '</dd></div>' +
            '<div><dt>By when</dt><dd>' + esc(a.by) + '</dd></div>' +
            '<div><dt>Strength</dt><dd>' + strengthHtml(a.strength) + '</dd></div>' +
          '</dl>' +
          '<p class="pgd-action__why"><span class="pgd-k">Why</span> ' + rich(a.why) + '</p>' +
          proofChips(a.proof, a.text) +
        '</div></li>';
    }).join('');
    var turn = sp.turnaround ? '<div class="pgd-turn"><h3 class="pgd-h3">Turnaround maths</h3><p>' + rich(sp.turnaround) +
      (/\[\[[VDA]:/i.test(sp.turnaround) ? '' : ' ' + tagHtml('A')) + '</p></div>' : '';
    var onlyIf = (sp.only_if || []).map(function (x) { return '<li>' + rich(x) + '</li>'; }).join('');
    var verdict = sp.verdict ? '<div class="pgd-verdict"><h3 class="pgd-h3">Verdict</h3><p class="pgd-verdict__t">' + rich(sp.verdict) + '</p>' +
      (onlyIf ? '<ul class="pgd-onlyif">' + onlyIf + '</ul>' : '') + '</div>' : '';
    var more = visibleSolutions(q).length ? '<p class="pgd-sol__more"><a href="#b-fixes">How to make these fixes stick \u2193</a></p>' : '';
    return '<section class="pgd-block pgd-sol" id="b-solutions" aria-labelledby="h-sol"><div class="pgd-wrap">' +
      blockHead(1, 'Solutions', 'h-sol', 'The answer first, then what went wrong and the plan, strongest action first.') +
      '<div class="pgd-sol__frame">' +
        '<p class="pgd-sol__bl"><span class="pgd-k">Bottom line</span>' + rich(sp.bottom_line) + '</p>' +
        '<div class="pgd-sol__wrong"><h3 class="pgd-h3">What went wrong</h3><ul class="pgd-wrongs">' + wrong + '</ul></div>' +
        '<div class="pgd-sol__plan"><h3 class="pgd-h3">The plan</h3><ol class="pgd-actions">' + acts + '</ol></div>' +
        '<div class="pgd-sol__end">' + turn + verdict + '</div>' +
        more +
      '</div>' +
    '</div></section>';
  }

  /* ---- 2 the question */
  function questionBand(q) {
    var chips = (q.issue_tree || []).map(function (b) {
      var st = STATUS[b.status] ? b.status : 'cant_tell', s = STATUS[st];
      var target = null;
      for (var i = 0; i < S.order.length; i++) { if (branchOf(q, S.order[i]) === b.id) { target = S.order[i]; break; } }
      var inner = '<span class="pgd-branch__st"><span aria-hidden="true">' + s.glyph + '</span> ' + s.word + '</span>' +
        '<span class="pgd-branch__l">' + esc(b.label) + '</span>' + (b.figure ? '<span class="pgd-branch__f">' + esc(b.figure) + '</span>' : '');
      return '<li>' + (target ? '<a class="pgd-branch pgd-branch--' + st + '" href="#m-' + esc(target) + '">' + inner + '<span class="sr-only"> (see the evidence)</span></a>'
        : '<span class="pgd-branch pgd-branch--' + st + '">' + inner + '</span>') + '</li>';
    }).join('');
    return '<div class="pgd-wrap">' + blockHead(2, 'The question', 'h-q') +
      '<p class="pgd-qband__ask"><span class="pgd-k">You asked</span>' + esc(q.question) + '</p>' +
      '<p class="pgd-qband__ans"><span class="pgd-k">Short answer</span>' + rich(q.answer) + '</p>' +
      '<h3 class="pgd-h3" id="tree">What we tested</h3><ul class="pgd-tree">' + chips + '</ul></div>';
  }

  /* ---- 3 key numbers */
  function keyNumbers(q) {
    var all = S.spec.kpis || [];
    var list = q.kpis && q.kpis.length ? q.kpis.map(function (id) { return find(all, id); }).filter(Boolean) : all.slice(0, 6);
    return '<section class="pgd-block" id="b-kpis" aria-labelledby="h-kpi"><div class="pgd-wrap">' + blockHead(3, 'Key numbers', 'h-kpi') +
      '<div class="pgd-kpis">' + list.map(function (k) { return M.kpiTile(k); }).join('') + '</div></div></section>';
  }

  /* ---- 4 money basics */
  function basics() {
    var b = S.spec.basics;
    if (!b) { return ''; }
    var d = { terms: [
      { label: 'Opening balance', display: b.opening, tag: b.tag },
      { label: 'Money in', display: b.money_in, op: '+', tag: b.tag },
      { label: 'Money out', display: b.money_out, op: '\u2212', tag: b.tag },
      { label: 'Closing balance', display: b.closing, op: '=', tag: b.tag } ], chip: b.chip || 'ties to printed closing' };
    return '<section class="pgd-block pgd-basics" id="b-basics" aria-labelledby="h-bas"><div class="pgd-wrap">' +
      blockHead(4, 'Money basics', 'h-bas', (b.label ? b.label + '. ' : '') + 'Proves the numbers hold before any story.') +
      M.equationHtml(d, { tag: b.tag }) + '</div></section>';
  }

  /* ---- 5 evidence */
  function editTools(id, idx, n) {
    if (!S.edit) { return ''; }
    var t = S.titles[id] || S.spec.sections[id].title;
    return '<div class="pgd-edit" role="group" aria-label="Edit: ' + esc(t) + '">' +
      '<button type="button" data-act="up" data-sec="' + esc(id) + '"' + (idx === 0 ? ' aria-disabled="true"' : '') + '>\u2191 Up</button>' +
      '<button type="button" data-act="down" data-sec="' + esc(id) + '"' + (idx === n - 1 ? ' aria-disabled="true"' : '') + '>\u2193 Down</button>' +
      (idx === 0 ? '<span class="pgd-edit__hero">Main chart</span>' : '<button type="button" data-act="hero" data-sec="' + esc(id) + '">Make main chart</button>') +
      '<button type="button" data-act="rename" data-sec="' + esc(id) + '">Rename</button>' +
      '<button type="button" data-act="hide" data-sec="' + esc(id) + '">Hide</button>' +
    '</div>';
  }
  function branchOf(q, id) {
    var mb = q.module_branches || {};
    return Object.prototype.hasOwnProperty.call(mb, id) ? mb[id] : (S.spec.sections[id] || {}).branch;
  }
  function eyebrow(id, sec, isHero) {
    var q = S.spec.questions[S.q] || {};
    var b = find(q.issue_tree, branchOf(q, id));
    var parts = [];
    if (isHero) { parts.push('<span class="pgd-mod__hero">Main chart</span>'); }
    if (b) {
      var s = STATUS[b.status] || STATUS.cant_tell;
      parts.push('<a href="#tree" class="pgd-mod__branch"><span aria-hidden="true">' + s.glyph + '</span> ' + s.word + ': ' + esc(b.label) + '</a>');
    }
    return parts.length ? '<p class="pgd-mod__eyebrow">' + parts.join('') + '</p>' : '';
  }
  function moduleFoot(id, sec) {
    var tags = sectionTags(sec).map(function (t) { return tagHtml(t); }).join(' ');
    return '<div class="pgd-mod__foot"><span class="pgd-mod__tags">Figures: ' + tags + '</span>' +
      '<button type="button" class="pgd-linkbtn" data-expand="' + esc(id) + '">Expand<span class="sr-only">: ' + esc(S.titles[id] || sec.title) + '</span></button></div>';
  }
  function moduleCard(id, idx, opts) {
    var sec = S.spec.sections[id];
    var n = S.order.length;
    var isHero = idx === 0;
    var title = S.titles[id] || sec.title;
    var cls = 'pgd-mod pgd-mod--' + esc(sec.type) + (isHero ? ' is-hero' : '') + (opts.compact ? ' is-compact' : '') + (opts.span ? ' pgd-span-' + opts.span : '') + (opts.story ? ' pgd-mod--story' + (opts.flip ? ' is-flip' : '') : '');
    var head = eyebrow(id, sec, isHero) + '<h3 class="pgd-mod__h" id="mh-' + esc(id) + '">' + esc(title) + '</h3>';
    var sub = sec.subtitle ? '<p class="pgd-mod__sub">' + rich(sec.subtitle) + '</p>' : '';
    var finding = sec.finding ? '<p class="pgd-mod__finding"><span class="pgd-k">What this shows</span>' + rich(sec.finding) + '</p>' : '';
    var proof = proofChips(sec.proof, title);
    var chart = '<div class="pgd-chart pgd-chart--' + esc(sec.type) + '" data-sec="' + esc(id) + '"></div>';
    var inner;
    if (opts.story) {
      inner = '<div class="pgd-story__text">' + head + finding + proof + moduleFoot(id, sec) + '</div><div class="pgd-story__chart">' + sub + chart + '</div>';
    } else {
      inner = '<div class="pgd-mod__head">' + head + sub + '</div>' + chart + finding + proof + moduleFoot(id, sec);
    }
    return '<article class="' + cls + '" id="m-' + esc(id) + '" aria-labelledby="mh-' + esc(id) + '" data-type="' + esc(sec.type) + '">' + editTools(id, idx, n) + inner + '</article>';
  }
  function spanFor(sec, def) { var w = sec.width; return w === 'full' ? 6 : w === 'third' ? 2 : w === 'half' ? 3 : def; }
  // Pack modules into rows of 6 columns in order; a row that is not full is stretched so there are no holes.
  function pack(items) {
    var rows = [], row = [], fill = 0;
    items.forEach(function (it) {
      if (fill + it.span > 6 && row.length) { rows.push(row); row = []; fill = 0; }
      row.push(it); fill += it.span;
    });
    if (row.length) { rows.push(row); }
    rows.forEach(function (r) {
      var f = r.reduce(function (a, x) { return a + x.span; }, 0);
      if (f < 6) {
        if (6 % r.length === 0) { r.forEach(function (x) { x.span = 6 / r.length; }); }
        else { r[r.length - 1].span += 6 - f; }
      }
    });
    return items;
  }
  function evidenceInner() {
    var layout = S.layout || S.spec.layout || 'classic';
    if (LAYOUTS.indexOf(layout) < 0) { layout = 'classic'; }
    var ids = S.order, secs = S.spec.sections;
    var q = S.spec.questions[S.q] || {};
    var html = '';
    if (!ids.length) { return '<p class="pgd-empty">No evidence sections are chosen for this question.</p>'; }
    if (layout === 'classic') {
      html = '<div class="pgd-grid6">' + pack(ids.map(function (id, i) { return { id: id, i: i, span: i === 0 ? 6 : spanFor(secs[id], 3) }; }))
        .map(function (it) { return moduleCard(it.id, it.i, { span: it.span }); }).join('') + '</div>';
    } else if (layout === 'cockpit') {
      var k = Math.min(S.fitK || q.stack || 3, ids.length - 1);
      var side = ids.slice(1, 1 + k), rest = ids.slice(1 + k);
      html = '<div class="pgd-cockpit"><div class="pgd-cockpit__main">' + moduleCard(ids[0], 0, {}) + '</div>' +
        (side.length ? '<div class="pgd-cockpit__side">' + side.map(function (id, j) { return moduleCard(id, j + 1, { compact: true }); }).join('') + '</div>' : '') + '</div>' +
        (rest.length ? '<div class="pgd-grid6">' + pack(rest.map(function (id, j) { return { id: id, i: j + 1 + k, span: spanFor(secs[id], 3) }; }))
          .map(function (it) { return moduleCard(it.id, it.i, { span: it.span }); }).join('') + '</div>' : '');
    } else if (layout === 'split') {
      var top = ids.slice(0, 2), more = ids.slice(2);
      html = '<div class="pgd-grid6">' + top.map(function (id, i) { return moduleCard(id, i, { span: top.length > 1 ? 3 : 6 }); }).join('') + '</div>' +
        (more.length ? '<div class="pgd-grid6">' + pack(more.map(function (id, j) { return { id: id, i: j + 2, span: secs[id].width === 'full' ? 6 : secs[id].width === 'half' ? 3 : 2 }; }))
          .map(function (it) { return moduleCard(it.id, it.i, { span: it.span, compact: it.span === 2 }); }).join('') + '</div>' : '');
    } else if (layout === 'story') {
      html = '<div class="pgd-story">' + ids.map(function (id, i) { return moduleCard(id, i, { story: true, flip: i % 2 === 1 }); }).join('') + '</div>';
    } else {
      html = '<div class="pgd-board">' + boardSpans(ids.map(function (id, i) { return i === 0 || secs[id].type === 'table' ? 2 : 1; })) // a table needs two cards of width to show its columns
        .map(function (sp, i) { return moduleCard(ids[i], i, { span: 'b' + sp }); }).join('') + '</div>';
    }
    return '<div class="pgd-ev pgd-ev--' + layout + '" data-layout="' + layout + '">' + html + '</div>';
  }
  // Board: place cards the way the 3-column grid does (row by row, each card in the first gap it fits),
  // then widen the last card of any row that would end in an empty gap, so no row is left with a hole.
  function boardSpans(spans) {
    var rows = [], at = [];
    spans.forEach(function (sp, k) {
      for (var r = 0; ; r++) {
        if (!rows[r]) { rows[r] = [0, 0, 0]; }
        var c = rows[r].indexOf(0);
        while (c >= 0 && c + sp <= 3 && rows[r].slice(c, c + sp).some(function (x) { return x; })) { c = rows[r].indexOf(0, c + 1); }
        if (c >= 0 && c + sp <= 3) { for (var j = c; j < c + sp; j++) { rows[r][j] = k + 1; } at[k] = { r: r, c: c }; break; }
      }
    });
    var out = spans.slice();
    rows.forEach(function (row) {
      var free = row.filter(function (x) { return !x; }).length;
      if (!free || row[0] === 0) { return; }
      var last = row.reduce(function (a, x) { return x ? x : a; }, 0) - 1;
      if (row.slice(at[last].c + out[last]).every(function (x) { return !x; })) { out[last] += free; }
    });
    return out;
  }
  function editBar() {
    if (!S.edit) { return ''; }
    var pool = poolIds();
    var q = S.spec.questions[S.q] || {};
    var hidden = (q.solutions || []).filter(function (id) { var s = S.spec.solutions && S.spec.solutions[id]; return s && !isVisibleSolution(s); });
    var changes = S.changes.length ? '<ol class="pgd-changes">' + S.changes.map(function (c) {
      return '<li class="' + (c.ok ? 'is-ok' : 'is-no') + '"><span aria-hidden="true">' + (c.ok ? '\u2713' : '\u2715') + '</span><span>' + (c.ok ? '<span class="sr-only">Done: </span>' : '<b>Not allowed:</b> ') + esc(c.text) + '</span></li>';
    }).join('') + '</ol>' : '<p class="pgd-muted">No changes yet.</p>';
    return '<div class="pgd-editbar" role="region" aria-labelledby="pgd-edit-h">' +
      '<div class="pgd-editbar__top"><div><h3 class="pgd-h3" id="pgd-edit-h">Edit preview</h3>' +
      '<p class="pgd-muted">Move, hide, rename or add evidence for this question. Every change is checked straight away. Nothing is saved: changes live only in this page and its address.</p></div>' +
      '<div class="btn-row"><button type="button" class="btn btn--secondary btn--sm" data-act="drawer">Add section (' + pool.length + ')</button>' +
      '<button type="button" class="btn btn--ghost btn--sm" data-act="reset"' + (S.edited ? '' : ' aria-disabled="true"') + '>Undo all changes</button></div></div>' +
      '<p class="pgd-editbar__h">Changes</p>' + changes +
      (hidden.length ? '<p class="pgd-muted pgd-editbar__note">Not shown to the client: ' + hidden.map(function (id) { return '\u201c' + esc(S.spec.solutions[id].name || id) + '\u201d'; }).join(', ') +
        ' is waiting for Tivor engineering to confirm it can be built.</p>' : '') +
    '</div>';
  }
  function evidenceSection() {
    var layout = S.layout || S.spec.layout || 'classic';
    return '<section class="pgd-block pgd-evidence" id="b-evidence" aria-labelledby="h-ev"><div class="pgd-wrap">' +
      blockHead(5, 'The evidence', 'h-ev', 'Main chart first, then the charts that test each part of the question. Layout: ' + layout + ' (' + (LAYOUT_WORDS[layout] || '') + ').') +
      '<div data-evidence>' + editBar() + evidenceInner() + '</div></div></section>';
  }
  function poolIds() {
    var secs = S.spec.sections || {};
    return Object.keys(secs).filter(function (id) { return S.order.indexOf(id) < 0; });
  }

  /* ---- 6 radar */
  function radar(q) {
    var items = (q.radar || []).slice(0, 3);
    var body = items.length ? '<ul class="pgd-radar">' + items.map(function (r) {
      return '<li class="pgd-radar__i"><p class="pgd-radar__fig">' + figHtml(r.figure, r.tag || 'D') + '</p>' +
        '<h3 class="pgd-radar__h">' + rich(r.headline) + '</h3>' +
        '<p class="pgd-radar__why"><span class="pgd-k">Why it matters</span>' + rich(r.why) + '</p>' +
        proofChips(r.proof, r.headline) +
        (r.next ? '<p class="pgd-radar__next"><span class="pgd-k">Suggested next step</span>' + rich(r.next) + '</p>' : '') + '</li>';
    }).join('') + '</ul>' : '<p class="pgd-muted">Nothing else needs your attention right now.</p>';
    return '<section class="pgd-block" id="b-radar" aria-labelledby="h-rad"><div class="pgd-wrap">' +
      blockHead(6, 'Also worth your attention', 'h-rad', 'Things you did not ask about but should know. Each has its number and proof.') + body + '</div></section>';
  }

  /* ---- 7 making the fixes stick */
  function part(n, title, body) {
    return '<div class="pgd-part pgd-part--' + n + '"><p class="pgd-part__h"><span class="pgd-part__n" aria-hidden="true">' + n + '</span>' + esc(title) + '</p>' + body + '</div>';
  }
  function solutionBody(id, sol) {
    var why = sol.why_it_keeps_happening || {}, cow = sol.cost_of_waiting || {}, b = sol.build || {};
    var kinds = (sol.kinds || []).map(function (k) { return '<li class="pgd-kind pgd-kind--' + esc(k) + '">' + esc(KINDS[k] || k) + '</li>'; }).join('');
    var date = b.confirmed_on || '';
    var buildLine = 'We can build this \u2014 confirmed by ' + esc(b.confirmed_by || 'Tivor engineering') + ' on ' + esc(date);
    // C7 #2: the client never sees the build cost, the running cost or payback; they would reveal the price. Internal view only.
    var internal = S.view === 'internal';
    var running = internal ? (b.running_display || (typeof b.running_monthly === 'number' ? P.fmtMoney(b.running_monthly, S.spec.client.currency, S.spec.client.locale) + ' a month' : '')) : '';
    return '<div class="pgd-solstory">' +
      '<p class="pgd-solstory__problem"><span class="pgd-k">The problem</span>' + rich(sol.problem) + '</p>' +
      '<div class="pgd-parts3">' +
        part(1, 'Why this keeps happening', '<p>' + rich(why.text) + '</p>' + proofChips(why.proof, sol.name)) +
        part(2, 'What waiting costs', '<p class="pgd-wait">' + figHtml(cow.figure, cow.tag || 'D') + '</p><p>' + rich(cow.text) + '</p>' +
          (cow.basis ? '<p class="pgd-muted">How we worked it out: ' + rich(cow.basis) + '</p>' : '')) +
        part(3, 'What you can do without any software', '<ul class="pgd-ticks">' + (sol.without_software || []).map(function (x) { return '<li>' + rich(x) + '</li>'; }).join('') + '</ul>' +
          '<p class="pgd-muted">These steps work on their own.</p>') +
      '</div>' +
      part(4, 'How software and AI would handle it',
        '<p class="pgd-solname">' + esc(sol.name) + '</p>' +
        (kinds ? '<ul class="pgd-kinds" aria-label="What it is made of">' + kinds + '</ul>' : '') +
        '<ul class="pgd-does">' + (sol.what_it_does || []).map(function (x) { return '<li>' + rich(x) + '</li>'; }).join('') + '</ul>' +
        '<div class="pgd-ba"><div class="pgd-ba__b"><p class="pgd-k">Before</p><p>' + rich(stripLead(sol.before, 'Before')) + '</p></div>' +
        '<div class="pgd-ba__arrow" aria-hidden="true">\u2192</div>' +
        '<div class="pgd-ba__a"><p class="pgd-k">After</p><p>' + rich(stripLead(sol.after, 'After')) + '</p></div></div>' +
        // CHANGE-SPEC D: each solution is a recommendation with proof. Why and Proof are part 1; here are strength and what would change our mind.
        '<dl class="pgd-rec">' +
          (sol.strength ? '<div><dt>How strong the case is</dt><dd>' + strengthHtml(sol.strength) + '</dd></div>' : '') +
          (sol.change_mind ? '<div><dt>What would change our mind</dt><dd>' + rich(sol.change_mind) + '</dd></div>' : '') +
        '</dl>') +
      part(5, 'See the difference for your business', '<div class="pgd-proj" data-sol="' + esc(id) + '"></div>') +
      '<div class="pgd-parts2">' +
        part(6, 'We can build this',
          '<p class="pgd-build__ok"><span class="pgd-build__g" aria-hidden="true">\u2713</span>' + buildLine + '</p>' +
          '<dl class="pgd-build__facts">' +
            (internal && b.cost_display ? '<div><dt>Build estimate (internal)</dt><dd>' + figHtml(b.cost_display, 'A') + '</dd></div>' : '') +
            (running ? '<div><dt>Running cost (internal)</dt><dd>' + figHtml(running, 'A') + '</dd></div>' : '') +
            (b.weeks ? '<div><dt>Time to go live</dt><dd class="pgd-fig--a">' + esc(b.weeks) + ' ' + tagHtml('A') + '</dd></div>' : '') +
          '</dl>' +
          (internal
            ? '<p class="pgd-muted">Internal view (builder card and sign-off): estimates from Tivor engineering [est], not a quote. The client page never shows the build cost, the running cost, payback or the money curve (C7 #2).</p>'
            : '<p class="pgd-muted">Tivor engineering has checked this and can build it. The price comes with your quote.</p>') +
          ((b.includes || []).length ? '<p class="pgd-k">What\u2019s included</p><ul class="pgd-ticks">' + b.includes.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' : '')) +
        part(7, 'A fair note', '<p>' + rich(sol.fair_note || 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You\u2019re free to use any provider.') + '</p>') +
      '</div>' +
      // C7 #2 and #4: one click sends Tivor a quote request that names the client and this solution; the client types nothing.
      part(8, 'Next step', '<button type="button" class="btn btn--primary btn--lg pgd-cta" data-quote="' + esc(id) + '">Request a quote</button>' +
        '<p class="pgd-muted pgd-cta__fallback">One click sends Tivor a quote request for this fix. Or email <a href="mailto:info@tivor.us">info@tivor.us</a>.</p>') +
    '</div>';
  }
  function fixes(q) {
    var ids = visibleSolutions(q);
    var head = blockHead(7, 'Making the fixes stick', 'h-fix', 'Why these problems keep coming back, and what would stop them. The plan above works without any of it.');
    if (!ids.length) {
      return '<section class="pgd-block pgd-fixes" id="b-fixes" aria-labelledby="h-fix"><div class="pgd-wrap">' + head +
        '<p class="pgd-muted">No software fix is proposed for this question. The plan above stands on its own.</p></div></section>';
    }
    var tabs = ids.map(function (id, i) {
      var sol = S.spec.solutions[id];
      return '<button type="button" role="tab" class="pgd-tab" id="tab-' + esc(id) + '" aria-controls="tp-' + esc(id) + '" aria-selected="' + (i === 0 ? 'true' : 'false') + '" tabindex="' + (i === 0 ? '0' : '-1') + '">' +
        '<span class="pgd-tab__n">' + (i + 1) + '</span>' + esc(sol.tab || sol.problem) + '</button>';  // the problem first; the product name waits for part 4
    }).join('');
    var panels = ids.map(function (id, i) {
      return '<div role="tabpanel" class="pgd-tabpanel" id="tp-' + esc(id) + '" aria-labelledby="tab-' + esc(id) + '"' + (i === 0 ? '' : ' hidden') + ' tabindex="0">' + solutionBody(id, S.spec.solutions[id]) + '</div>';
    }).join('');
    return '<section class="pgd-block pgd-fixes" id="b-fixes" aria-labelledby="h-fix"><div class="pgd-wrap">' + head +
      '<div class="pgd-tabs" role="tablist" aria-label="One tab per main problem">' + tabs + '</div>' + panels + '</div></section>';
  }

  /* ---- 8 data notes and footer */
  function notes() {
    var spec = S.spec;
    var cav = spec.caveats || [];
    var hasAudit = cav.some(function (c) { return /not an audit/i.test(c); });
    var src = (spec.research && spec.research.sources) || [];
    var sources = src.length ? '<h3 class="pgd-h3">Where the industry measures come from</h3><ul class="pgd-sources">' + src.map(function (s) {
      return '<li>' + (s.url ? '<a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.title || s.url) + '</a>' : esc(s.title)) + (s.note ? ' <span class="pgd-muted">' + esc(s.note) + '</span>' : '') + '</li>';
    }).join('') + '</ul>' : (spec.research && spec.research.note ? '<p class="pgd-muted">' + esc(spec.research.note) + '</p>' : '');
    return '<section class="pgd-block" id="b-notes" aria-labelledby="h-notes"><div class="pgd-wrap">' + blockHead(8, 'Data notes', 'h-notes') +
      '<ol class="pgd-notes">' + cav.map(function (c) { return '<li>' + rich(c) + '</li>'; }).join('') + (hasAudit ? '' : '<li>This is not an audit.</li>') + '</ol>' +
      sources + '</div></section>';
  }
  function footer() {
    // 09 §7.9: in client mode the footer carries the data fingerprint and the sign-off line, never a sample-data notice.
    var second = S.mode === 'client'
      ? '<p>' + esc(S.spec.signoff_line || 'Every figure was checked against your records and signed off by a person at Tivor before delivery.') + '</p>'
      : '<p>Sample data: every client name and figure on this page is made up. No client data in the address bar.</p>';
    return '<footer class="pgd-foot"><div class="pgd-wrap">' +
      '<p>Data fingerprint <code>' + esc(fingerprint(S.spec)) + '</code> \u00b7 Generated ' + esc(S.spec.generated || todayLabel()) + ' \u00b7 Not an audit</p>' +
      second +
      '<p><a href="#top">Back to the top</a></p>' +
    '</div></footer>';
  }

  /* ---- 5b what's coming (owner feature C3; 15-FORECAST-TEAM §3.1 and §8). Static: every string comes from the spec
     (`spec.forecast`, display strings only); the browser computes and formats nothing. The interactive mockup with the
     charts is forecast.html; this renderer carries the same content in the base frame between blocks 5 and 6. */
  function fcProof(items) {
    return proofChips((items || []).map(function (it) {
      return Array.isArray(it) ? { figure: it[0], tag: it[1], where: it[2] } : it;
    }), "What's coming");
  }
  function fcSeries(sr) {
    var rows = (sr.rows || []).map(function (r) {
      return '<tr><th scope="row">' + esc(r.period) + (r.rough ? ' <span class="pgd-muted">(rough)</span>' : '') + '</th>' +
        '<td class="num">' + esc(r.low) + '</td><td class="num">' + esc(r.middle) + '</td><td class="num">' + esc(r.high) + '</td></tr>';
    }).join('');
    return '<article class="pgd-fc__series">' +
      '<h3 class="pgd-h3">' + esc(sr.title) + ' ' + tagHtml('A') + '</h3>' +
      (sr.sub ? '<p class="pgd-muted">' + esc(sr.sub) + '</p>' : '') +
      (rows ? '<div class="pgd-tablewrap"><table class="pgd-table"><thead><tr><th scope="col">Period</th><th scope="col" class="num">Low</th><th scope="col" class="num">Middle</th><th scope="col" class="num">High</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : '') +
      (sr.track ? '<p class="pgd-fc__track">' + rich(sr.track) + '</p>' : '') +
      (sr.how ? '<details class="pgd-fc__how"><summary>How we tested this</summary><p>' + rich(sr.how) + '</p></details>' : '') +
    '</article>';
  }
  function fcAction(a, i) {
    return '<li class="pgd-action">' +
      '<span class="pgd-action__rank" aria-hidden="true">' + (i + 1) + '</span>' +
      '<div class="pgd-action__body">' +
        '<p class="pgd-action__t">' + rich(a.text) + '</p>' +
        '<dl class="pgd-action__meta">' +
          (a.who ? '<div><dt>Owner</dt><dd>' + esc(a.who) + '</dd></div>' : '') +
          (a.by ? '<div><dt>By when</dt><dd>' + esc(a.by) + '</dd></div>' : '') +
          (a.strength ? '<div><dt>Strength</dt><dd>' + strengthHtml(a.strength) + '</dd></div>' : '') +
        '</dl>' +
        (a.effect ? '<p class="pgd-action__why"><span class="pgd-k">If done</span> ' + rich(a.effect) + '</p>' : '') +
        (a.why ? '<p class="pgd-action__why"><span class="pgd-k">Why</span> ' + rich(a.why) + '</p>' : '') +
        fcProof(a.proof) +
        (a.change ? '<p class="pgd-muted">What would change our mind: ' + rich(a.change) + '</p>' : '') +
        (a.link ? '<p class="pgd-muted">' + esc(a.link) + '</p>' : '') +
      '</div></li>';
  }
  function fcImpact(im, i) {
    var when = im.when || [], likely = im.likely || [], big = im.big || [];
    return '<li class="pgd-fc__impact">' +
      (im.severity ? '<p class="pgd-k">' + esc(im.severity) + '</p>' : '') +
      '<h3 class="pgd-h3">' + (i + 1) + '. ' + rich(im.headline) + '</h3>' +
      '<dl class="pgd-action__meta pgd-fc__meta">' +
        '<div><dt>When</dt><dd>' + esc(when[0] || '') + (when[1] ? ' <span class="pgd-muted">(' + esc(when[1]) + ')</span>' : '') + '</dd></div>' +
        '<div><dt>How likely</dt><dd>' + esc(likely[0] || '') + (likely[1] ? ' <span class="pgd-muted">' + esc(likely[1]) + '</span>' : '') + '</dd></div>' +
        '<div><dt>How big</dt><dd><span class="pgd-fig pgd-fig--a">' + esc(big[0] || '') + '</span>' + (big[1] ? ' <span class="pgd-muted">' + esc(big[1]) + '</span>' : '') + '</dd></div>' +
      '</dl>' +
      (likely[2] ? '<p class="pgd-muted">' + esc(likely[2]) + '</p>' : '') +
      (im.why ? '<p>' + rich(im.why) + '</p>' : '') +
      fcProof(im.proof) +
      ((im.assume || []).length ? '<p class="pgd-muted">' + im.assume.map(esc).join(' ') + '</p>' : '') +
      ((im.actions || []).length ? '<p class="pgd-k">Actions to take now</p><ol class="pgd-actions">' + im.actions.slice(0, 3).map(fcAction).join('') + '</ol>' : '') +
      (im.also ? '<p class="pgd-muted">' + rich(im.also) + '</p>' : '') +
      (im.all ? '<p>' + rich(im.all) + '</p>' : '') +
    '</li>';
  }
  function whatsComing() {
    var fc = S.spec.forecast;
    var head = blockHead('5b', 'What\u2019s coming', 'h-fc', 'Forecasts worked out by code from your records, each with a range and how it did on your own past. A forecast, not a promise.');
    var body;
    if (!fc) {
      body = S.mode === 'client'
        ? '<p class="pgd-muted">No forecasts for this period yet. Code builds them once the records hold enough history, and says so when it can\u2019t forecast reliably.</p>'
        : '<p class="pgd-muted">This sample has no forecast data. The interactive mockup of this block is <a href="forecast.html">forecast.html</a> (wholesale shows it in the frame).</p>';
    } else {
      body = (fc.basis ? '<p class="pgd-muted">' + esc(fc.basis) + '</p>' : '') +
        '<div class="pgd-fc__grid">' + (fc.series || []).map(fcSeries).join('') + '</div>' +
        ((fc.impacts || []).length ? '<h3 class="pgd-h3 pgd-fc__h">Coming impacts and what to do now</h3><ol class="pgd-fc__impacts">' + fc.impacts.slice(0, 3).map(fcImpact).join('') + '</ol>' : '') +
        ((fc.cant || []).length ? '<h3 class="pgd-h3 pgd-fc__h">Can\u2019t forecast reliably from these records</h3><ul class="pgd-fc__cant">' + fc.cant.map(function (c) {
          return '<li><b>' + esc(c.what) + '</b> \u2014 ' + esc(c.reason) + '</li>'; }).join('') + '</ul>' : '') +
        ((fc.lastcheck || []).length ? '<details class="pgd-fc__how"><summary>How our last forecast did</summary><ul class="pgd-fc__last">' + fc.lastcheck.map(function (r) {
          return '<li><b>' + esc(r[0]) + '</b> ' + esc(r[1]) + ' \u2014 ' + esc(r[2]) + '</li>'; }).join('') + '</ul></details>' : '');
    }
    return '<section class="pgd-block pgd-fc" id="b-fc" aria-labelledby="h-fc"><div class="pgd-wrap">' + head + body + '</div></section>';
  }

  /* ------------------------------------------------------------ render */
  function renderDashboard() {
    var root = $('#pgd-root');
    S.proofs = [];
    projections = [];
    S.fitK = null;
    var spec = S.spec, q = spec.questions[S.q] || {};
    document.title = (spec.client && spec.client.name ? spec.client.name + ' \u00b7 ' : '') + 'Tivor dashboard';
    // Base frame (SPEC §1 = 09 §2.1): 1 solutions · 2 question · 3 key numbers · 4 basics · 5 evidence · 5b what's coming · 6 radar · 7 fixes · 8 notes.
    root.innerHTML = (S.mode === 'client' ? '' : previewBar()) + header() +
      '<main id="main" tabindex="-1">' +
        solutionsPanel(q) +
        '<section class="pgd-block pgd-qband" id="b-question" aria-labelledby="h-q" data-qband>' + questionBand(q) + '</section>' +
        keyNumbers(q) + basics() + evidenceSection() + whatsComing() + radar(q) + fixes(q) + notes() +
      '</main>' + footer();
    mountCharts(root);
    fitCockpit();
    mountVisibleProjections(root);
  }
  // Cockpit: keep only as many compact modules beside the main chart as fit its height (at least one);
  // the rest move to the grid below, so the column under the main chart is never left empty.
  function fitCockpit() {
    var want = S.fitK;
    S.fitK = null;
    var ev = $('.pgd-ev--cockpit');
    var main = ev && ev.querySelector('.pgd-cockpit__main'), side = ev && ev.querySelector('.pgd-cockpit__side');
    if (!main || !side || window.innerWidth <= 900) { if (want) { redrawEvidence(); } return; }
    var mh = main.getBoundingClientRect().height, gap = 16, acc = 0, fit = 0;
    Array.prototype.forEach.call(side.children, function (kid) {
      var h = kid.getBoundingClientRect().height;
      if (fit === 0 || acc + h <= mh * 1.15 + 24) { fit++; acc += h + gap; } else { acc = Infinity; }
    });
    if (fit < side.children.length) { S.fitK = fit; redrawEvidence(); }
  }
  function redrawEvidence() {
    var ev = $('[data-evidence]');
    if (!ev) { return; }
    ev.innerHTML = editBar() + evidenceInner();
    mountCharts(ev);
  }
  function rerenderEvidence(focusSel) {
    var q = S.spec.questions[S.q] || {};
    var ev = $('[data-evidence]');
    S.fitK = null;
    ev.innerHTML = editBar() + evidenceInner();
    $('[data-qband]').innerHTML = questionBand(q);
    var sub = $('#b-evidence .pgd-bhead__sub');
    if (sub) { var layout = S.layout || S.spec.layout || 'classic'; sub.textContent = 'Main chart first, then the charts that test each part of the question. Layout: ' + layout + ' (' + (LAYOUT_WORDS[layout] || '') + ').'; }
    mountCharts(ev);
    fitCockpit();
    setUrl(false);
    if (focusSel) { var f = $(focusSel); if (f) { f.focus(); } }
  }
  function drawChart(el, extraUid) {
    var id = el.getAttribute('data-sec');
    var sec = S.spec.sections[id];
    if (!sec) { return; }
    var w = el.clientWidth || (el.parentNode && el.parentNode.clientWidth) || 600;
    try {
      el.innerHTML = M.render(sec.type, sec.data, {
        width: w, compact: !!el.closest('.is-compact'), motif: S.spec.motif && S.spec.motif.pattern,
        uid: 'c-' + id + (extraUid || ''), title: S.titles[id] || sec.title, spec: S.spec, vocab: S.spec.vocabulary, tag: sec.tag
      });
      el._w = w;
    } catch (e) {
      el.innerHTML = '<p class="pgd-out__err">This chart could not be drawn: ' + esc(e.message) + '</p>';
    }
  }
  function mountCharts(root) {
    M.ensureDefs();
    $all('.pgd-chart[data-sec]', root).forEach(function (el) { drawChart(el, el.getAttribute('data-k') || ''); });
  }
  function mountProjection(panel) {
    var el = panel && panel.querySelector('.pgd-proj[data-sol]');
    if (!el || el._pj) { return; }
    var sol = S.spec.solutions[el.getAttribute('data-sol')];
    if (!sol || !sol.projection) { el.innerHTML = '<p class="pgd-muted">No projection for this fix yet.</p>'; return; }
    try {
      el._pj = P.mount(el, sol, { currency: S.spec.client.currency, locale: S.spec.client.locale, period: S.spec.period && S.spec.period.current, view: S.view });
      projections.push(el._pj);
    } catch (e) {
      el.innerHTML = '<p class="pgd-out__err">This projection can\u2019t be shown: ' + esc(e.message) + '</p>';
    }
  }
  function mountVisibleProjections(root) {
    $all('.pgd-tabpanel', root).forEach(function (p) { if (!p.hidden) { mountProjection(p); } });
  }

  /* ------------------------------------------------------------- toast */
  function toast(msg) {
    var host = $('.pgd-toasts');
    if (!host) { return; }
    var el = document.createElement('div');
    el.className = 'pgd-toast';
    el.textContent = msg;
    host.appendChild(el);
    while (host.children.length > 2) { host.removeChild(host.firstChild); }
    setTimeout(function () { el.classList.add('is-on'); }, 10);
    setTimeout(function () { el.classList.remove('is-on'); setTimeout(function () { if (el.parentNode) { el.parentNode.removeChild(el); } }, 250); }, 4200);
  }

  /* ------------------------------------------------------------- modal */
  var modalReturn = null;
  function closeModal() {
    var host = $('#pgd-modal-host');
    if (!host || !host.firstChild) { return; }
    host.innerHTML = '';
    document.body.classList.remove('pgd-noscroll');
    if (modalReturn && document.contains(modalReturn)) { modalReturn.focus(); }
    modalReturn = null;
  }
  function openModal(title, body, opts) {
    opts = opts || {};
    var host = $('#pgd-modal-host');
    modalReturn = document.activeElement;
    host.innerHTML = '<div class="pgd-modal' + (opts.drawer ? ' pgd-modal--drawer' : '') + (opts.wide ? ' pgd-modal--wide' : '') + '" data-modal>' +
      '<div class="pgd-modal__scrim" data-close></div>' +
      '<div class="pgd-modal__panel" role="dialog" aria-modal="true" aria-labelledby="pgd-modal-t">' +
        '<div class="pgd-modal__head"><h2 class="pgd-modal__t" id="pgd-modal-t">' + esc(title) + '</h2>' +
        '<button type="button" class="btn btn--secondary btn--sm" data-close>Close</button></div>' +
        '<div class="pgd-modal__body">' + body + '</div></div></div>';
    document.body.classList.add('pgd-noscroll');
    var panel = host.querySelector('.pgd-modal__panel');
    if (opts.onOpen) { opts.onOpen(panel); }
    var first = panel.querySelector('[data-close]');
    if (first) { first.focus(); }
  }
  function trapFocus(e) {
    var panel = $('#pgd-modal-host .pgd-modal__panel');
    if (!panel) { return; }
    var f = $all('a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])', panel).filter(function (x) { return x.offsetParent !== null; });
    if (!f.length) { return; }
    var first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  function showProof(idx) {
    var p = S.proofs[idx];
    if (!p) { return; }
    var it = p.item;
    var parts = String(it.where || '').split(' \u00b7 ');
    var file = parts[0], spot = parts.slice(1).join(' \u00b7 ');
    var doc;
    if (it.snip && it.snip.lines) {
      doc = '<div class="pgd-orig__doc"><p class="pgd-orig__dochead">' + esc(it.snip.title || file) + '</p>' + it.snip.lines.map(function (l, i) {
        var cells = String(l).split('|');
        return '<div class="pgd-orig__row' + (i === 0 ? ' is-head' : '') + (i === it.snip.hi ? ' is-hi' : '') + '" style="grid-template-columns:minmax(0,1.7fr) repeat(' + Math.max(1, cells.length - 1) + ',minmax(0,1fr))">' +
          cells.map(function (c) { return '<span>' + esc(c.trim()) + '</span>'; }).join('') + (i === it.snip.hi ? '<span class="pgd-orig__mark" aria-hidden="true">\u25c0 this number</span>' : '') + '</div>';
      }).join('') + '</div>';
    } else {
      var rows = [];
      for (var r = 0; r < 7; r++) {
        if (r === 4) {
          rows.push('<div class="pgd-orig__row is-hi is-gen"><span>' + esc(spot || 'Line') + '</span><span class="pgd-orig__val">' + esc(it.figure) + '</span><span class="pgd-orig__mark" aria-hidden="true">\u25c0 this number</span></div>');
        } else {
          rows.push('<div class="pgd-orig__row is-gen" aria-hidden="true"><span class="pgd-ph" style="width:' + (38 + (r * 17) % 40) + '%"></span><span class="pgd-ph pgd-ph--num" style="width:' + (18 + (r * 7) % 14) + '%"></span></div>');
        }
      }
      doc = '<div class="pgd-orig__doc"><p class="pgd-orig__dochead">' + esc(file) + '</p>' + rows.join('') + '</div>';
    }
    var tag = String(it.tag || 'V').toUpperCase();
    var body = '<div class="pgd-orig">' +
      '<p class="pgd-orig__fig">' + figHtml(it.figure, tag) + '</p>' +
      '<p class="pgd-orig__where"><span class="pgd-k">Where it is</span>' + esc(it.where) + '</p>' +
      (p.context ? '<p class="pgd-muted">Used for: ' + esc(p.context) + '</p>' : '') +
      doc +
      '<p class="pgd-orig__note">Sample picture of the original, with the number boxed. In a live dashboard this opens the client\u2019s own file at this exact spot.</p>' +
    '</div>';
    openModal('Where this number came from', body);
  }
  function showExpand(id) {
    var sec = S.spec.sections[id];
    if (!sec) { return; }
    var title = S.titles[id] || sec.title;
    var body = (sec.subtitle ? '<p class="pgd-mod__sub">' + rich(sec.subtitle) + '</p>' : '') +
      '<div class="pgd-chart pgd-chart--' + esc(sec.type) + '" data-sec="' + esc(id) + '" data-k="x"></div>' +
      (sec.finding ? '<p class="pgd-mod__finding"><span class="pgd-k">What this shows</span>' + rich(sec.finding) + '</p>' : '') +
      proofChips(sec.proof, title);
    openModal(title, body, { wide: true, onOpen: function (panel) { $all('.pgd-chart[data-sec]', panel).forEach(function (el) { drawChart(el, '-x'); }); } });
  }
  function showDrawer() {
    var pool = poolIds();
    var q = S.spec.questions[S.q] || {};
    var body = '<p class="pgd-muted">These sections are in this industry\u2019s pool but not on this question\u2019s page. Adding one puts it at the end.</p>' +
      (pool.length ? '<ul class="pgd-pool">' + pool.map(function (id) {
        var sec = S.spec.sections[id], b = find(q.issue_tree, branchOf(q, id));
        return '<li><div><p class="pgd-pool__t">' + esc(S.titles[id] || sec.title) + '</p><p class="pgd-pool__m">' + esc(M.TYPE_LABELS[sec.type] || sec.type) +
          (b ? ' \u00b7 Tests: ' + esc(b.label) : ' \u00b7 Not linked to this question') + '</p></div>' +
          '<button type="button" class="btn btn--secondary btn--sm" data-act="add" data-sec="' + esc(id) + '">Add<span class="sr-only">: ' + esc(sec.title) + '</span></button></li>';
      }).join('') + '</ul>' : '<p>Every section in the pool is already on the page.</p>');
    openModal('Add a section', body, { drawer: true });
  }

  /* ------------------------------------------------------------- edits */
  function nameOf(id) { return '\u2018' + (S.titles[id] || S.spec.sections[id].title) + '\u2019'; }
  function record(ok, text) {
    S.changes.push({ ok: ok, text: text });
    toast((ok ? 'Checked \u2713 ' : 'Not allowed: ') + text);
  }
  function edit(act, id) {
    var o = S.order, i = o.indexOf(id);
    var focus = null, before = o.join('.');
    if (act === 'up') {
      if (i <= 0) { record(false, 'the main chart stays first. Use \u201cMake main chart\u201d on another section instead.'); }
      else if (i === 1) { record(false, 'only the main chart can be first. Use \u201cMake main chart\u201d on ' + nameOf(id) + '.'); }
      else { o.splice(i, 1); o.splice(i - 1, 0, id); record(true, 'Moved ' + nameOf(id) + ' up.'); focus = '[data-act="up"][data-sec="' + id + '"]'; }
    } else if (act === 'down') {
      if (i === 0) { record(false, 'the main chart stays first. Use \u201cMake main chart\u201d on another section instead.'); }
      else if (i === o.length - 1) { record(false, nameOf(id) + ' is already last.'); }
      else { o.splice(i, 1); o.splice(i + 1, 0, id); record(true, 'Moved ' + nameOf(id) + ' down.'); focus = '[data-act="down"][data-sec="' + id + '"]'; }
    } else if (act === 'hero') {
      if (i > 0) { o.splice(i, 1); o.unshift(id); record(true, 'Made ' + nameOf(id) + ' the main chart.'); focus = '#m-' + id + ' .pgd-mod__h'; }
    } else if (act === 'hide') {
      if (i === 0) { record(false, 'make another section the main chart before hiding ' + nameOf(id) + '.'); }
      else if (o.length <= 1) { record(false, 'the page needs at least one section.'); }
      else { o.splice(i, 1); record(true, 'Hid ' + nameOf(id) + '. It is back in \u201cAdd section\u201d.'); focus = '[data-act="drawer"]'; }
    } else if (act === 'add') {
      var sec = S.spec.sections[id];
      if (!sec || M.TYPES.indexOf(sec.type) < 0) { record(false, 'that section type is not known.'); }
      else if (sec.type === 'table' && o.some(function (x) { return S.spec.sections[x].type === 'table'; })) { record(false, 'only one table is allowed on a dashboard. Hide the other table first.'); }
      else if (o.indexOf(id) >= 0) { record(false, nameOf(id) + ' is already on the page.'); }
      else { o.push(id); record(true, 'Added ' + nameOf(id) + ' at the end.'); focus = '#m-' + id + ' .pgd-mod__h'; }
      closeModal();
    }
    if (o.join('.') !== before) { S.edited = true; }
    rerenderEvidence(focus);
    if (focus && focus.indexOf('.pgd-mod__h') > 0) { var h = $(focus); if (h) { h.setAttribute('tabindex', '-1'); h.focus(); h.scrollIntoView({ block: 'center' }); } }
  }
  function startRename(id) {
    var h = $('#mh-' + id);
    if (!h) { return; }
    var cur = S.titles[id] || S.spec.sections[id].title;
    var form = document.createElement('form');
    form.className = 'pgd-rename';
    form.setAttribute('data-rename', id);
    form.innerHTML = '<label for="rn-' + esc(id) + '">New title</label><div class="pgd-rename__row"><input id="rn-' + esc(id) + '" class="input" maxlength="80" value="' + esc(cur) + '" aria-describedby="rn-' + esc(id) + '-e">' +
      '<button type="submit" class="btn btn--primary btn--sm">Save</button><button type="button" class="btn btn--ghost btn--sm" data-act="rename-cancel" data-sec="' + esc(id) + '">Cancel</button></div>' +
      '<p class="pgd-rename__err" id="rn-' + esc(id) + '-e" role="alert"></p>';
    h.parentNode.replaceChild(form, h);
    var input = form.querySelector('input');
    input.focus();
    input.select();
  }
  function saveRename(form) {
    var id = form.getAttribute('data-rename');
    var input = form.querySelector('input');
    var v = input.value.replace(/\s+/g, ' ').trim();
    var err = '';
    if (v.length < 3) { err = 'Use at least 3 characters.'; }
    else if (v.length > 80) { err = 'Keep it under 80 characters.'; }
    else if (BANNED.test(v)) { err = 'Use plain words: \u201c' + v.match(BANNED)[0] + '\u201d is not allowed on client pages.'; }
    if (err) {
      input.setAttribute('aria-invalid', 'true');
      form.querySelector('.pgd-rename__err').textContent = err;
      S.changes.push({ ok: false, text: 'rename refused for ' + nameOf(id) + ': ' + err });
      input.focus();
      return;
    }
    var old = nameOf(id);
    if (v === S.spec.sections[id].title) { delete S.titles[id]; } else { S.titles[id] = v; }
    record(true, 'Renamed ' + old + ' to \u2018' + v + '\u2019.');
    S.edited = true;
    rerenderEvidence('[data-act="rename"][data-sec="' + id + '"]');
  }

  /* ------------------------------------------------------------ events */
  function selectTab(btn, focus) {
    var list = btn.closest('[role="tablist"]');
    $all('[role="tab"]', list).forEach(function (t) {
      var on = t === btn;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.setAttribute('tabindex', on ? '0' : '-1');
      var panel = document.getElementById(t.getAttribute('aria-controls'));
      if (panel) { panel.hidden = !on; if (on) { mountProjection(panel); } }
    });
    if (focus) { btn.focus(); }
  }
  function switchQuestion(i) {
    if (i === S.q) { return; }
    S.q = i;
    compose(S);
    setUrl(true);
    renderDashboard();
    var b = $('.pgd-qbtn[data-q="' + i + '"]');
    if (b) { b.focus(); }
    toast('Question ' + (i + 1) + ' of ' + S.spec.questions.length + ': the plan, key numbers and evidence changed to answer it.');
  }
  function onClick(e) {
    var t = e.target;
    var el;
    if ((el = t.closest('[data-close]')) && !t.closest('.pgd-modal__body')) { closeModal(); return; }
    if ((el = t.closest('.pgd-qbtn[data-q]'))) { switchQuestion(parseInt(el.getAttribute('data-q'), 10)); return; }
    if ((el = t.closest('[data-proof]'))) { showProof(parseInt(el.getAttribute('data-proof'), 10)); return; }
    if ((el = t.closest('[data-expand]'))) { showExpand(el.getAttribute('data-expand')); return; }
    if ((el = t.closest('[data-period]'))) {
      var cur = S.spec.period && S.spec.period.current;
      if (el.getAttribute('data-period') !== cur) { toast(S.mode === 'client' ? 'Only ' + cur + ' is loaded here.' : 'Sample preview: only ' + cur + ' is filled in. A live dashboard loads each period\u2019s checked numbers.'); }
      return;
    }
    if ((el = t.closest('[data-theme-toggle]'))) {
      var root = document.documentElement;
      var isDark = el.getAttribute('aria-pressed') === 'true';
      S.theme = isDark ? 'light' : 'dark';
      root.setAttribute('data-theme', S.theme);
      el.setAttribute('aria-pressed', isDark ? 'false' : 'true');
      setUrl(false);
      return;
    }
    if ((el = t.closest('[data-playbook]')) && el.getAttribute('href') === '#') { e.preventDefault(); toast('Sample preview: the Word and PDF playbook download is not part of this preview.'); return; }
    if ((el = t.closest('[data-quote]'))) {
      e.preventDefault();
      toast(S.mode === 'client'
        ? 'Quote request: on the delivered dashboard this one click sends Tivor your request for this fix. Nothing to type.'
        : 'Sample preview: on a live dashboard this one click sends Tivor a quote request naming the client and this fix, adds it to the Opportunities board and emails info@tivor.us. Nothing to type.');
      return;
    }
    if ((el = t.closest('[role="tab"]'))) { selectTab(el, false); return; }
    if ((el = t.closest('[data-act]'))) {
      var act = el.getAttribute('data-act'), id = el.getAttribute('data-sec');
      if (el.getAttribute('aria-disabled') === 'true' && act !== 'up' && act !== 'down') { return; }
      if (act === 'drawer') { showDrawer(); return; }
      if (act === 'reset') { if (!S.edited) { return; } compose(S); toast('Checked \u2713 Back to the page as composed for this question.'); rerenderEvidence('[data-act="drawer"]'); return; }
      if (act === 'rename') { startRename(id); return; }
      if (act === 'rename-cancel') { rerenderEvidence('[data-act="rename"][data-sec="' + id + '"]'); return; }
      edit(act, id);
    }
  }
  function onKey(e) {
    if (e.key === 'Escape') {
      if ($('#pgd-modal-host [data-modal]')) { closeModal(); return; }
      var form = e.target.closest && e.target.closest('[data-rename]');
      if (form) { rerenderEvidence('[data-act="rename"][data-sec="' + form.getAttribute('data-rename') + '"]'); }
      return;
    }
    if (e.key === 'Tab' && $('#pgd-modal-host [data-modal]')) { trapFocus(e); return; }
    var tab = e.target.closest && e.target.closest('[role="tab"]');
    if (tab && (e.key === 'ArrowRight' || e.key === 'ArrowLeft' || e.key === 'Home' || e.key === 'End')) {
      var tabs = $all('[role="tab"]', tab.closest('[role="tablist"]'));
      var i = tabs.indexOf(tab);
      var n = e.key === 'ArrowRight' ? (i + 1) % tabs.length : e.key === 'ArrowLeft' ? (i - 1 + tabs.length) % tabs.length : e.key === 'Home' ? 0 : tabs.length - 1;
      e.preventDefault();
      selectTab(tabs[n], true);
    }
  }
  function onSubmit(e) {
    var form = e.target.closest('[data-rename]');
    if (form) { e.preventDefault(); saveRename(form); }
  }
  function onChange(e) {
    var sel = e.target.closest && e.target.closest('[data-layout]');
    if (sel) {
      S.layout = sel.value || null;
      rerenderEvidence(null);
      $all('[data-url]').forEach(function (x) { x.textContent = relUrl(); });
      toast('Layout: ' + (S.layout || S.spec.layout || 'classic') + '. Only the evidence arrangement changed.');
    }
  }
  var resizeTimer = null;
  function onResize() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      $all('.pgd-chart[data-sec]').forEach(function (el) {
        var sec = S && S.spec.sections[el.getAttribute('data-sec')];
        if (sec && M.WIDTH_AWARE[sec.type] && Math.abs((el.clientWidth || 0) - (el._w || 0)) > 2) { drawChart(el, el.getAttribute('data-k') ? '-x' : ''); }
      });
      projections.forEach(function (p) { p.resize(); });
      if ($('.pgd-ev--cockpit') && S) { var keepW = window.innerWidth; if (keepW !== S.lastFitW) { S.lastFitW = keepW; S.fitK = null; redrawEvidence(); fitCockpit(); } }
    }, 120);
  }
  function onPop() {
    var st = initState();
    if (!st) { return; }
    S = st;
    if (S.theme) { document.documentElement.setAttribute('data-theme', S.theme); }
    renderDashboard();
  }

  /* ----------------------------------------------------------- gallery */
  function renderGallery() {
    var root = $('#pgd-gallery');
    M.ensureDefs();
    var cards = INDUSTRIES.map(function (ind) {
      var spec = PGD.specs[ind.id];
      var glyphName = spec && spec.motif ? spec.motif.glyph : ind.glyph;
      var pattern = spec && spec.motif ? spec.motif.pattern : ind.pattern;
      var layout = spec ? spec.layout : ind.layout;
      var heroType = ind.hero;
      if (spec && spec.questions && spec.questions[0] && spec.sections && spec.sections[spec.questions[0].hero]) {
        var hs = spec.sections[spec.questions[0].hero];
        heroType = hs.type + (hs.type === 'heatmap' && hs.data && hs.data.calendar ? ' (calendar)' : '');
      }
      var client = spec && spec.client ? spec.client.name + ' (' + spec.client.country + ', ' + spec.client.currency + ')' : ind.client;
      var qs = spec && spec.questions ? '<ol class="pgd-gq">' + spec.questions.map(function (q, i) {
        return '<li><a href="dashboard.html?i=' + encodeURIComponent(ind.id) + '&amp;q=' + i + '">' + esc(q.question) + '</a></li>';
      }).join('') + '</ol>' : '<p class="pgd-muted">Not loaded yet: <code>specs/' + esc(ind.id) + '.js</code></p>';
      return '<li class="pgd-gcard' + (spec ? '' : ' is-missing') + '">' +
        '<div class="pgd-gcard__top">' + M.glyph(glyphName, 'pgd-glyph pgd-glyph--lg') + '<div><h2 class="pgd-gcard__h">' + esc(spec ? spec.label : ind.label) + '</h2>' +
        '<p class="pgd-muted">' + esc(client) + '</p></div></div>' +
        '<dl class="pgd-gcard__facts"><div><dt>Layout</dt><dd>' + esc(layout) + '</dd></div><div><dt>Main chart</dt><dd>' + esc(heroType) + '</dd></div>' +
        '<div><dt>Pattern</dt><dd>' + M.patternSwatch(pattern) + ' ' + esc(ind.patternLabel) + '</dd></div></dl>' +
        '<p class="pgd-k">Three questions</p>' + qs +
        '</li>';
    }).join('');
    var loaded = INDUSTRIES.filter(function (ind) { return PGD.specs[ind.id]; }).length;
    var problems = PGD.problems.length ? '<p class="pgd-muted">Load notes: ' + PGD.problems.map(esc).join(' ') + '</p>' : '';
    root.innerHTML =
      '<header class="pgd-ghead"><div class="pgd-wrap"><p class="pgd-head__ind">Tivor \u00b7 dashboard designs</p><h1 class="pgd-head__h1">13 industries, one engine</h1>' +
      '<p class="pgd-lede">Every dashboard below is drawn by the same engine from one spec file. Each industry has its own layout, main chart, key numbers, words and pattern. Open a question to see the page re-shape to answer it.</p>' +
      '<p class="pgd-muted">' + loaded + ' of 13 industry specs loaded. Sample data only: every client and figure is made up.</p></div></header>' +
      '<main id="main" tabindex="-1"><div class="pgd-wrap">' +
      '<ul class="pgd-gallery">' + cards + '</ul>' +
      '<section class="pgd-how" aria-labelledby="how-h"><h2 class="pgd-bhead__h" id="how-h">How the template works</h2>' +
      '<ol class="pgd-howlist">' +
        '<li><b>One spec per industry.</b> A plain file (<code>specs/&lt;id&gt;.js</code>) lists the client, key numbers, a pool of sections, three questions and the fixes. No layout code lives in it.</li>' +
        '<li><b>A fixed frame.</b> Header, then 1 Solutions, 2 The question, 3 Key numbers, 4 Money basics, 5 The evidence, 6 Also worth your attention, 7 Making the fixes stick, 8 Data notes, footer. Always in this order.</li>' +
        '<li><b>Block 5 re-shapes to the question.</b> Each question names its main chart and the sections that test each branch of its issue tree, in order. Switch the question and the page re-composes.</li>' +
        '<li><b>Five layouts.</b> Classic, cockpit, split, story and board arrange block 5 differently. With the main chart, key numbers, words and pattern, this makes each industry look different.</li>' +
        '<li><b>21 section types.</b> Bars, bridges, calendars, cohorts, four-box charts, flows, job cards and more, all drawn in black, white and grey with patterns instead of colours.</li>' +
        '<li><b>Fixes with a live projection.</b> Each fix explains why first, then shows a projection worked out in the browser by a small safe calculator from verified numbers, assumptions and the engineering estimate.</li>' +
        '<li><b>Checked before it ships.</b> <code>node tools/validate.js</code> checks every spec: totals add up, plans run strongest first, sliders stay in range, every formula works, and plain words only.</li>' +
      '</ol>' +
      '<p><a href="dashboard.html?i=_dev_sample">Developer check page: every section type in one sample</a> \u00b7 <a href="dashboard.html?i=_dev_sample&amp;edit=1">the same page in edit preview</a></p>' +
      problems + '</section>' +
      '</div></main>' +
      '<footer class="pgd-foot"><div class="pgd-wrap"><p>Sample data only. Made-up clients and figures. Not an audit.</p></div></footer>';
  }

  /* ------------------------------------------------------------- boot */
  PGD.boot = function () {
    if (document.body.getAttribute('data-page') === 'gallery') { renderGallery(); return; }
    S = initState();
    var root = $('#pgd-root');
    if (!S) {
      root.innerHTML = '<main id="main" class="pgd-wrap pgd-nospec"><h1 class="pgd-head__h1">No dashboard spec loaded</h1><p>Add a file in <code>specs/</code> that calls <code>PGD.add({...})</code>, then reload.</p><p><a href="index.html">Back to all industries</a></p></main>';
      return;
    }
    if (S.theme) { document.documentElement.setAttribute('data-theme', S.theme); }
    renderDashboard();
    if (S.missing) { toast('No dashboard called \u201c' + S.missing + '\u201d yet. Showing ' + S.spec.label + ' instead.'); }
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKey);
    document.addEventListener('submit', onSubmit);
    document.addEventListener('change', onChange);
    window.addEventListener('resize', onResize);
    window.addEventListener('popstate', onPop);
    PGD.state = function () { return S; };
  };
  PGD.toast = function (m) { toast(m); };

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', PGD.boot); }
  else { setTimeout(PGD.boot, 0); }
})();
