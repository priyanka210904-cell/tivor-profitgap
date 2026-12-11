/* ==========================================================================
   Tivor Live: shared shell and helpers for the HTML mockups.
   - Top bar with the ten apps (Briefing first; What's coming second, chapter 16). On a phone: Briefing ·
     Ask · Actions plus "More" (12-LIVE-EDITION §6.1).
   - Site bar: sample-site switch (US company / Indian company), "as of"
     time and the trust label, on every page (§6.3).
   - Helpers: tags, figures, trust labels, status words, proof lists,
     recommendation blocks, modal, one-time-code (step-up) modal, toast.
   - Works from file:// with no network. Sample data in live-data.js.
   Plain words only on screen (05-UI §3.2). Technical names appear only
   inside elements marked data-technical.
   ========================================================================== */
(function () {
  'use strict';
  var LV = window.LV = window.LV || {};
  var D = window.LVD || {};

  /* ------------------------------------------------------------ nav */
  var NAV = [
    { id: 'briefing', label: 'Briefing', href: 'briefing.html', keep: true },
    { id: 'forecast', label: 'What\u2019s coming', href: 'forecast.html' },
    { id: 'ask', label: 'Ask', href: 'ask.html', keep: true },
    { id: 'explore', label: 'Explore', href: 'explore.html' },
    { id: 'alerts', label: 'Alerts', href: 'alerts.html', count: 'alertsOpen' },
    { id: 'actions', label: 'Actions', href: 'actions.html', keep: true, count: 'actionsWaiting' },
    { id: 'plan', label: 'Plan', href: 'plan.html' },
    { id: 'solutions', label: 'Solutions', href: 'solutions.html' },
    { id: 'sources', label: 'Sources', href: 'sources.html' },
    { id: 'admin', label: 'Admin', href: 'admin.html' }
  ];
  var DESIGN = [
    { id: 'index', label: 'About Live', href: 'index.html' },
    { id: 'workflow', label: 'Start-to-end workflow', href: 'workflow.html' },
    { id: 'architecture', label: 'How it is built', href: 'architecture.html' },
    { id: 'setup', label: 'Site setup', href: 'setup.html' },
    { id: 'agents', label: 'AI helpers', href: 'agents.html' }
  ];
  // pages that belong under an app in the nav
  var PARENT = { agents: 'admin', setup: 'admin' };

  LV.TRUST = {
    full: { label: 'Fully checked: two sources agree', glyph: '✓', why: 'Two versions of the same records were read separately and every number matches.' },
    single: { label: 'Checked: one source', glyph: '✓', why: 'The numbers add up and two separate readings agree, but we only had one version of the records.', next: 'Send a second version to make it fully checked.' },
    look: { label: 'Needs a look', glyph: '!', why: 'Something didn’t match. We’re settling it before anything relies on it.' },
    unverified: { label: 'Couldn’t verify', glyph: '✕', why: 'We could not confirm these numbers. Treat them as unchecked.' }
  };
  LV.STRENGTH = {
    strong: { dots: '●●●', word: 'Strong' },
    moderate: { dots: '●●○', word: 'Moderate' },
    weak: { dots: '●○○', word: 'Weak' }
  };
  LV.TAGS = { V: 'Verified: read from a checked record', D: 'Derived: worked out by code from verified numbers', A: 'Assumption or forecast: not a fact' };

  /* ------------------------------------------------------- basics */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  LV.esc = esc;
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  LV.$ = $; LV.$all = $all;

  function store(k, v) {
    try {
      if (v === undefined) { return window.localStorage.getItem(k); }
      window.localStorage.setItem(k, v);
    } catch (e) { /* storage may be blocked; the page still works */ }
    return null;
  }
  function param(name) {
    var m = new RegExp('[?&]' + name + '=([^&#]*)').exec(location.search);
    return m ? decodeURIComponent(m[1].replace(/\+/g, ' ')) : null;
  }
  LV.param = param;

  /* --------------------------------------------------- company */
  var CO = (function () {
    var p = param('co');
    if (p === 'us' || p === 'in') { store('lv-co', p); return p; }
    var s = store('lv-co');
    return (s === 'us' || s === 'in') ? s : 'us';
  })();
  LV.co = function () { return CO; };
  LV.data = function () { return D[CO]; };
  LV.setCo = function (c) {
    if (c !== 'us' && c !== 'in') { return; }
    CO = c; store('lv-co', c);
    try {
      var q = location.search.replace(/([?&])co=[^&#]*&?/, '$1').replace(/[?&]$/, '');
      var url = location.pathname.split('/').pop() + (q ? q + '&' : '?') + 'co=' + c + location.hash;
      history.replaceState(null, '', url);
    } catch (e) { /* file:// may refuse; ignore */ }
    LV.refresh();
  };

  /* ------------------------------------------------ small pieces */
  LV.tag = function (t) {
    if (!t) { return ''; }
    var k = String(t).toUpperCase();
    return '<span class="tag tag--' + k.toLowerCase() + '" title="' + esc(LV.TAGS[k] || '') + '" aria-label="' + esc(LV.TAGS[k] || k) + '">' + esc(k) + '</span>';
  };
  LV.fig = function (display, tag) {
    if (display === 'RESTRICTED') { return LV.restricted(); }
    var a = String(tag || '').toUpperCase() === 'A';
    return '<span class="lv-fig' + (a ? ' lv-fig--a' : '') + '">' + esc(display) + '</span>' + (tag ? ' ' + LV.tag(tag) : '');
  };
  LV.restricted = function (why) {
    var d = LV.data();
    var w = why || ('You don’t have the ' + (d.me.noFlag || 'Payroll') + ' flag');
    return '<span class="ex-restricted" title="' + esc(w) + '"><span aria-hidden="true">⊘</span> Restricted</span>';
  };
  LV.trust = function (key, withWhy) {
    var t = LV.TRUST[key] || LV.TRUST.single;
    var html = '<span class="lv-trust lv-trust--' + esc(key) + '"><span class="lv-trust__i" aria-hidden="true">' + t.glyph + '</span>' + esc(t.label) + '</span>';
    if (withWhy) {
      html += '<span class="lv-trust__why">' + esc(t.why) + (t.next ? ' <b>' + esc(t.next) + '</b>' : '') + '</span>';
    }
    return html;
  };
  // kinds: ok, wait, run, bad, off, look
  LV.st = function (kind, word) {
    var g = { ok: '✓', wait: '', run: '', bad: '✕', off: '–', look: '!' }[kind] || '';
    return '<span class="lv-st lv-st--' + esc(kind) + '"><span class="lv-st__i" aria-hidden="true">' + g + '</span>' + esc(word) + '</span>';
  };
  LV.check = function (v) {
    if (v === true) { return LV.st('ok', 'Passed'); }
    if (v === false) { return LV.st('look', 'Needs a look'); }
    return LV.st('off', 'Not possible yet');
  };
  LV.str = function (s) {
    var x = LV.STRENGTH[s] || LV.STRENGTH.moderate;
    return '<span class="lv-str"><span class="lv-str__d" aria-hidden="true">' + x.dots + '</span>' + x.word + '</span>';
  };
  LV.proof = function (list, opts) {
    opts = opts || {};
    if (!list || !list.length) { return ''; }
    return '<ol class="lv-proof">' + list.map(function (p, i) {
      return '<li><span class="lv-proof__n">' + (i + 1) + '</span><span class="lv-proof__fig">' + esc(p.fig) + '</span>' +
        '<span class="lv-proof__where">' + esc(p.where) + (opts.noLink ? '' : ' · <button type="button" class="lv-link lv-link--sm" data-act="where" data-fig="' + esc(p.fig) + '" data-where="' + esc(p.where) + '">Where this number came from</button>') + '</span></li>';
    }).join('') + '</ol>';
  };
  // recommendation block (03 §6.9 / CLAUDE.md W13): options neutral first, then our pick, why, proof, what would change our mind
  LV.rec = function (r, opts) {
    opts = opts || {};
    var pick = null;
    (r.options || []).forEach(function (o) { if (o.k === r.pick) { pick = o; } });
    return '<div class="lv-rec">' +
      (opts.lead ? '<p class="lv-small lv-ink2">' + esc(opts.lead) + '</p>' : '') +
      '<h4>The options</h4>' +
      '<ul class="lv-opts">' + (r.options || []).map(function (o) {
        return '<li><b>' + esc(o.k) + '</b><span><span class="lv-opt__t">' + esc(o.text) + '</span><span class="lv-opt__e">' + esc(o.effect) + '</span></span></li>';
      }).join('') + '</ul>' +
      '<h4>Our recommendation</h4>' +
      '<div class="lv-rec__pick"><b>' + esc(r.pick) + '. ' + esc(pick ? pick.text : r.title || '') + '</b>' + LV.str(r.strength) + '</div>' +
      '<p><b>Why:</b> ' + esc(r.why) + '</p>' +
      '<h4>Proof</h4>' + LV.proof(r.proof) +
      '<p class="lv-small"><b>What would change our mind:</b> ' + esc(r.mind) + '</p>' +
      (opts.decide ? '<p class="lv-small lv-ink2">You decide. If you choose differently, we record your reason.</p>' : '') +
      '</div>';
  };
  LV.big = function (label, act, extra) {
    return '<button type="button" class="btn btn--primary lv-big"' + (act ? ' data-act="' + esc(act) + '"' : '') + (extra || '') + '>' + esc(label) + '</button>';
  };
  LV.head = function (o) {
    return '<div class="lv-head"><div class="lv-head__text">' + (o.eyebrow ? '<span class="lv-eyebrow">' + esc(o.eyebrow) + '</span>' : '') +
      '<h1>' + esc(o.title) + '</h1>' + (o.lede ? '<p class="lv-lede">' + o.lede + '</p>' : '') + '</div>' +
      (o.action ? '<div class="lv-head__act">' + o.action + '</div>' : '') + '</div>';
  };

  /* ------------------------------------------------------ shell */
  function counted(n) {
    var d = LV.data();
    var c = n.count && d && d.counts ? d.counts[n.count] : null;
    return c ? '<span class="lv-nav__count" aria-label="' + c + ' waiting">' + c + '</span>' : '';
  }
  function topBar(page) {
    var cur = PARENT[page] || page;
    var d = LV.data();
    var links = NAV.map(function (n) {
      return '<a href="' + n.href + '"' + (n.keep ? ' class="lv-nav__keep"' : '') + (n.id === cur ? ' aria-current="page"' : '') + '>' + esc(n.label) + counted(n) + '</a>';
    }).join('');
    var mlinks = NAV.map(function (n) {
      return '<a href="' + n.href + '"' + (n.id === cur ? ' aria-current="page"' : '') + '>' + esc(n.label) + counted(n) + '</a>';
    }).join('') + '<p class="lv-mnav__k">About this design</p>' + DESIGN.map(function (n) {
      return '<a class="lv-mnav__d" href="' + n.href + '"' + (n.id === page ? ' aria-current="page"' : '') + '>' + esc(n.label) + '</a>';
    }).join('');
    return '<header class="lv-top"><div class="lv-top__in">' +
      '<a class="lv-logo" href="index.html" aria-label="Tivor Live: about this design"><span class="lv-logo__mark" aria-hidden="true"><svg viewBox="280 292 466 440" width="22" height="21" aria-hidden="true" focusable="false"><g fill="currentColor"><polygon points="296,357 393,302 503,364 406,420"/><polygon points="290,368 508,491 508,596 290,473"/><polygon points="405,548 508,606 508,720 405,662"/><polygon points="414,423 632,302 736,362 516,484"/><polygon points="518,488 621,430 621,666 518,722"/><polygon points="630,433 736,371 736,474 630,535"/></g></svg></span><span class="lv-logo__t">Tivor <span class="lv-logo__ed">Live</span></span></a>' +
      '<nav class="lv-nav" aria-label="Apps">' + links + '</nav>' +
      '<div class="lv-right"><button type="button" class="lv-more" data-act="menu" aria-expanded="false" aria-controls="lv-mnav">More</button>' +
      '<span class="lv-avatar" title="' + esc(d.me.name + ', ' + d.me.title + ' (' + d.me.roles.join(', ') + ')') + '" aria-label="Signed in as ' + esc(d.me.name) + '">' + esc(d.me.initials) + '</span></div>' +
      '</div><nav class="lv-mnav" id="lv-mnav" aria-label="All apps">' + mlinks + '</nav></header>';
  }
  function siteBar() {
    var d = LV.data();
    var opts = Object.keys(D).map(function (k) {
      return '<option value="' + k + '"' + (k === CO ? ' selected' : '') + '>' + esc(D[k].name + ' \u00b7 ' + (D[k].country === 'US' ? 'US' : 'India')) + '</option>';
    }).join('');
    return '<div class="lv-sitebar"><div class="lv-sitebar__in">' +
      '<span class="lv-sitebar__pick"><label for="lv-co">Sample site</label><select id="lv-co" data-act-change="co">' + opts + '</select></span>' +
      '<span class="lv-sitebar__asof">As of ' + esc(d.asOf) + '</span>' +
      '<button type="button" class="lv-sitebar__trust" data-act="trust" aria-label="Trust label: ' + esc(LV.TRUST[d.trust].label) + '. Show why.">' + LV.trust(d.trust) + '</button>' +
      '<span class="lv-sample" title="Every company, person and figure on these pages is made up.">Sample data</span>' +
      (d.shadow ? '<span class="lv-sitebar__shadow">' + esc(d.shadow) + '</span>' : '') +
      '</div></div>';
  }
  function footer() {
    return '<footer class="lv-foot"><div class="lv-foot__in">' +
      '<span>Tivor Live · design mockup · sample data only: every company, person and figure is made up. Not an audit.</span>' +
      '<span class="lv-links">' + DESIGN.map(function (n) { return '<a href="' + n.href + '">' + esc(n.label) + '</a>'; }).join('') + '</span>' +
      '</div></footer>';
  }

  LV.fixLinks = function (root) {
    $all('a[href]', root || document).forEach(function (a) {
      if (a.hasAttribute('data-keep')) { return; }
      var h = a.getAttribute('href');
      if (!h || /^(https?:|mailto:|#|\.\.\/)/.test(h) || !/\.html(\?|#|$)/.test(h)) { return; }
      var base = h.replace(/([?&])co=[^&#]*&?/, '$1').replace(/[?&](#|$)/, '$1');
      if (CO === 'us') { a.setAttribute('href', base); return; }
      var hashI = base.indexOf('#');
      var hash = hashI >= 0 ? base.slice(hashI) : '';
      var pre = hashI >= 0 ? base.slice(0, hashI) : base;
      a.setAttribute('href', pre + (pre.indexOf('?') >= 0 ? '&' : '?') + 'co=' + CO + hash);
    });
  };

  /* ------------------------------------------------- page mount */
  var PAGE = null;
  LV.page = function (id, render, opts) {
    PAGE = { id: id, render: render, opts: opts || {} };
    if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', boot); }
    else { setTimeout(boot, 0); }
  };
  function renderMain() {
    var main = $('#main');
    if (!main || !PAGE || !PAGE.render) { return; }
    try {
      main.innerHTML = PAGE.render(LV.data(), CO);
    } catch (e) {
      main.innerHTML = '<div class="lv-banner"><span aria-hidden="true">!</span><div><b>This page could not be drawn.</b><span>' + esc(e.message) + '</span></div></div>';
      if (window.console) { window.console.warn(e); }
    }
    if (PAGE.opts.after) {
      try { PAGE.opts.after(LV.data(), CO); } catch (e2) { if (window.console) { window.console.warn(e2); } }
    }
    LV.fixLinks(main);
  }
  LV.refresh = function () {
    var shell = $('#lv-shell');
    if (shell) { shell.innerHTML = topBar(PAGE ? PAGE.id : '') + (PAGE && PAGE.opts.noSite ? '' : siteBar()); }
    renderMain();
    var f = $('#lv-footer');
    if (f) { f.innerHTML = footer(); }
    LV.fixLinks(document);
    document.title = (PAGE && PAGE.opts.title ? PAGE.opts.title + ' · ' : '') + 'Tivor Live' + (PAGE && PAGE.opts.noSite ? '' : ' · ' + LV.data().short + ' (sample)');
  };
  LV.rerender = renderMain;

  function boot() {
    var th = param('theme');
    if (th === 'dark' || th === 'light') { document.documentElement.setAttribute('data-theme', th); }
    if (store('lv-tech') === '1') { document.documentElement.classList.add('lv-show-tech'); }
    if (!$('#lv-shell')) { var s = document.createElement('div'); s.id = 'lv-shell'; document.body.insertBefore(s, document.body.firstChild); }
    if (!$('#lv-footer')) { var f = document.createElement('div'); f.id = 'lv-footer'; document.body.appendChild(f); }
    if (!$('.lv-toasts')) { var t = document.createElement('div'); t.className = 'lv-toasts'; t.setAttribute('role', 'status'); t.setAttribute('aria-live', 'polite'); document.body.appendChild(t); }
    LV.refresh();
    document.addEventListener('click', onClick);
    document.addEventListener('change', onChange);
    document.addEventListener('keydown', onKey);
    var rt = null;
    window.addEventListener('resize', function () {
      clearTimeout(rt);
      rt = setTimeout(function () { if (PAGE && PAGE.opts.onResize) { PAGE.opts.onResize(LV.data(), CO); } }, 150);
    });
  }

  /* ------------------------------------------------- events */
  var HANDLERS = {};
  LV.on = function (act, fn) { HANDLERS[act] = fn; };
  function onClick(e) {
    var el = e.target.closest('[data-act]');
    if (!el) { return; }
    var act = el.getAttribute('data-act');
    if (act === 'menu') {
      var m = $('#lv-mnav'); var open = !m.classList.contains('is-open');
      m.classList.toggle('is-open', open); el.setAttribute('aria-expanded', open ? 'true' : 'false');
      return;
    }
    if (act === 'close') { LV.close(); return; }
    if (act === 'trust') {
      var d = LV.data();
      LV.modal({ title: 'How sure are these numbers?', body: '<p>' + LV.trust(d.trust) + '</p><p>' + esc(d.trustWhy) + '</p>' +
        '<p class="lv-small lv-ink2">We use four labels, in words, never percentages: Fully checked: two sources agree · Checked: one source · Needs a look · Couldn’t verify. The whole site shows the weakest label of any source in use.</p>' +
        '<p><a href="sources.html">Open Sources</a></p>' });
      LV.fixLinks($('.lv-modal'));
      return;
    }
    if (act === 'where') {
      LV.modal({ title: 'Where this number came from', body:
        '<p class="lv-fig" style="font-size:22px">' + esc(el.getAttribute('data-fig')) + '</p><p>' + esc(el.getAttribute('data-where')) + '</p>' +
        '<ul class="lv-ticks"><li>Read from the record shown, in the checked update in force at the time.</li><li>Every money total in that update added up.</li><li>Code worked out the figure. The AI did not type it.</li></ul>' +
        '<p class="lv-small lv-ink2">In the real product the link opens the original record or page on your site, for 5 minutes, and the visit is logged.</p>' });
      return;
    }
    if (act === 'tech') {
      var on = !document.documentElement.classList.contains('lv-show-tech');
      document.documentElement.classList.toggle('lv-show-tech', on);
      store('lv-tech', on ? '1' : '0');
      $all('[data-act="tech"]').forEach(function (b) { b.setAttribute('aria-pressed', on ? 'true' : 'false'); b.textContent = on ? 'Hide technical names' : 'Show technical names'; });
      return;
    }
    if (act === 'modal-ok' && MODAL && MODAL.onOk) {
      var r = MODAL.onOk($('.lv-modal'));
      if (r !== false) { LV.close(); }
      return;
    }
    if (HANDLERS[act]) { e.preventDefault(); HANDLERS[act](el, e); }
  }
  function onChange(e) {
    var el = e.target;
    var act = el.getAttribute && el.getAttribute('data-act-change');
    if (act === 'co') { LV.setCo(el.value); return; }
    if (act && HANDLERS['change:' + act]) { HANDLERS['change:' + act](el, e); }
  }
  function onKey(e) {
    if (e.key === 'Escape' && MODAL) { LV.close(); }
    if (e.key === 'Tab' && MODAL) {
      var f = $all('.lv-modal button, .lv-modal input, .lv-modal select, .lv-modal textarea, .lv-modal a[href]').filter(function (x) { return !x.disabled; });
      if (!f.length) { return; }
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    }
  }

  /* --------------------------------------------- modal, toast */
  var MODAL = null;
  // o: { title, body, ok: 'label', okDanger?, cancel: 'label', onOk: fn(modalEl) -> false keeps it open }
  LV.modal = function (o) {
    LV.close();
    MODAL = o;
    MODAL.back = document.activeElement;
    var scrim = document.createElement('div');
    scrim.className = 'lv-scrim';
    scrim.innerHTML = '<div class="lv-modal" role="dialog" aria-modal="true" aria-labelledby="lv-mh">' +
      '<div class="lv-modal__head"><h2 id="lv-mh">' + esc(o.title) + '</h2><button type="button" class="lv-x" data-act="close" aria-label="Close">×</button></div>' +
      '<div class="lv-modal__body">' + (o.body || '') + '</div>' +
      '<div class="lv-modal__foot">' +
        (o.ok ? '<button type="button" class="btn btn--primary btn--lg" data-act="modal-ok">' + esc(o.ok) + '</button>' : '') +
        '<button type="button" class="lv-link" data-act="close">' + esc(o.cancel || (o.ok ? 'Cancel' : 'Close')) + '</button>' +
      '</div></div>';
    scrim.addEventListener('mousedown', function (e) { if (e.target === scrim) { LV.close(); } });
    document.body.appendChild(scrim);
    document.body.classList.add('lv-noscroll');
    var first = $('.lv-modal input, .lv-modal select, .lv-modal textarea') || $('.lv-modal [data-act="modal-ok"]') || $('.lv-modal .lv-x');
    if (first) { first.focus(); }
    if (o.onOpen) { o.onOpen($('.lv-modal')); }
  };
  LV.close = function () {
    var s = $('.lv-scrim');
    if (s) { s.parentNode.removeChild(s); }
    document.body.classList.remove('lv-noscroll');
    if (MODAL && MODAL.back && MODAL.back.focus && document.contains(MODAL.back)) { try { MODAL.back.focus(); } catch (e) { /* ignore */ } }
    MODAL = null;
  };
  LV.toast = function (msg) {
    var host = $('.lv-toasts');
    if (!host) { return; }
    var t = document.createElement('div');
    t.className = 'lv-toast';
    t.textContent = msg;
    host.appendChild(t);
    setTimeout(function () { if (t.parentNode) { t.parentNode.removeChild(t); } }, 5200);
  };
  // one-time code (step-up) for money actions, packets, support access, updates, autonomy
  LV.stepUp = function (o) {
    LV.modal({
      title: o.title,
      body: (o.body || '') +
        '<div class="lv-field"><label for="lv-otp">One-time code from your authenticator app</label>' +
        '<input id="lv-otp" class="lv-input lv-code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="000000" aria-describedby="lv-otp-h">' +
        '<span id="lv-otp-h" class="lv-xs lv-ink2">Needed because this ' + esc(o.because || 'has an effect outside Live') + '. Sample mockup: any 6 digits work.</span>' +
        '<span class="lv-err" id="lv-otp-e" role="alert"></span></div>',
      ok: o.ok || 'Confirm',
      onOk: function (m) {
        var v = ($('#lv-otp', m).value || '').replace(/\s/g, '');
        if (!/^\d{6}$/.test(v)) { $('#lv-otp-e', m).textContent = 'Enter the 6 digits from your authenticator app.'; $('#lv-otp', m).focus(); return false; }
        if (o.onOk) { o.onOk(); }
        return true;
      }
    });
  };
  // reason modal (decline, snooze, close, choose differently)
  LV.reason = function (o) {
    LV.modal({
      title: o.title,
      body: (o.body || '') + (o.choices ? '<fieldset class="lv-choices"><legend>' + esc(o.legend || 'Reason') + '</legend>' + o.choices.map(function (c, i) {
        return '<label><input type="radio" name="lv-r" value="' + esc(c) + '"' + (i === 0 ? ' checked' : '') + '> ' + esc(c) + '</label>';
      }).join('') + '</fieldset>' : '') +
        '<div class="lv-field"><label for="lv-rt">' + esc(o.label || 'Note') + (o.required ? '' : ' (optional)') + '</label><textarea id="lv-rt" class="lv-textarea"></textarea><span class="lv-err" id="lv-rt-e" role="alert"></span></div>',
      ok: o.ok || 'Save',
      onOk: function (m) {
        var t = ($('#lv-rt', m).value || '').trim();
        if (o.required && !t) { $('#lv-rt-e', m).textContent = 'Please write a short reason. It is kept in the activity log.'; $('#lv-rt', m).focus(); return false; }
        var r = $('input[name="lv-r"]:checked', m);
        if (o.onOk) { o.onOk(r ? r.value : null, t); }
        return true;
      }
    });
  };

  /* ---------------------------------------------- small charts */
  // monochrome line chart: series [{name, values, style:'solid'|'dashed'|'dotted'}], labels, unit suffix, optional baseline
  LV.lineChart = function (o) {
    var W = Math.max(280, o.width || 600), H = o.height || 220;
    var padL = 44, padR = 14, padT = 16, padB = 34;
    var all = [];
    o.series.forEach(function (s) { s.values.forEach(function (v) { if (v != null) { all.push(v); } }); });
    if (o.baseline != null) { all.push(o.baseline); }
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);
    var span = hi - lo || 1; lo -= span * 0.15; hi += span * 0.15;
    var n = o.labels.length;
    function X(i) { return padL + (W - padL - padR) * (n === 1 ? 0.5 : i / (n - 1)); }
    function Y(v) { return padT + (H - padT - padB) * (1 - (v - lo) / (hi - lo)); }
    var grid = '';
    for (var g = 0; g <= 3; g++) {
      var v = lo + (hi - lo) * g / 3, y = Y(v);
      grid += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '" class="lc-grid"/>' +
        '<text x="' + (padL - 6) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="end" class="lc-ax">' + v.toFixed(1) + (o.unit || '') + '</text>';
    }
    var step = n > 8 && W < 480 ? 2 : 1;
    var xl = o.labels.map(function (l, i) { return i % step ? '' : '<text x="' + X(i).toFixed(1) + '" y="' + (H - 12) + '" text-anchor="middle" class="lc-ax">' + esc(l) + '</text>'; }).join('');
    var base = o.baseline != null ? '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + Y(o.baseline).toFixed(1) + '" y2="' + Y(o.baseline).toFixed(1) + '" class="lc-base"/>' +
      '<text x="' + (W - padR) + '" y="' + (Y(o.baseline) - 6).toFixed(1) + '" text-anchor="end" class="lc-ax">' + esc(o.baselineLabel || '') + '</text>' : '';
    var lines = o.series.map(function (s) {
      var d = '', pts = '';
      s.values.forEach(function (v, i) {
        if (v == null) { return; }
        d += (d ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1);
        pts += '<circle cx="' + X(i).toFixed(1) + '" cy="' + Y(v).toFixed(1) + '" r="' + (s.style === 'solid' ? 3.5 : 2.5) + '" class="lc-pt lc-pt--' + s.style + '"/>';
      });
      return '<path d="' + d + '" class="lc-ln lc-ln--' + s.style + '"/>' + pts;
    }).join('');
    return '<svg class="lv-lc" viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="' + esc(o.title || '') + '"><title>' + esc(o.title || '') + '</title>' +
      (o.desc ? '<desc>' + esc(o.desc) + '</desc>' : '') + grid + base + xl + lines + '</svg>';
  };

  LV.techBtn = function () {
    var on = document.documentElement.classList.contains('lv-show-tech');
    return '<button type="button" class="lv-link lv-link--sm" data-act="tech" aria-pressed="' + on + '">' + (on ? 'Hide' : 'Show') + ' technical names</button>';
  };
  LV.NAV = NAV; LV.DESIGN = DESIGN;
})();
