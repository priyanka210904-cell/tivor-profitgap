/* Tivor Technology — shell + UI helpers (window.UI)
 * Renders #ui-sidebar and #ui-topbar, then dispatches 'ui:ready' on document.
 * Monochrome only: every style below uses tokens.css variables.
 *
 * API (contract):  UI.chip(state, text) · UI.confidence(level) · UI.stepper(job) · UI.vendor(v)
 *                  UI.drawer(html) · UI.modal(html) · UI.closeModal() · UI.toast(text)
 *                  UI.fmtINR(n) · UI.fmtUSD(n) · UI.fmtNum(n)
 * Extras:          UI.esc(s) · UI.fmtMoney(n, currency) · UI.closeDrawer() · UI.avatar(userId)
 *                  UI.layers(file) (4-layer strip a b c d) · UI.aiDot(status) · UI.user(id)
 *                  UI.param(name) · UI.jobFromUrl(defaultId) (reads ?job=) · UI.isAdmin()
 *                  UI.sourceIcon(typeKey, status) · UI.confText(level)
 * Declarative:     [data-close] closes the open drawer/modal · [data-toast="text"] shows a toast on click
 *                  [role=tablist] > [role=tab][aria-controls] works as tabs automatically (also on content added later)
 */
(function () {
  'use strict';
  var W = window, D = document;
  function P() { return W.PG2 || {}; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function $(s, r) { return (r || D).querySelector(s); }
  function $$(s, r) { return Array.prototype.slice.call((r || D).querySelectorAll(s)); }

  /* ---------------------------------------------------------------- formatting */
  function fmtNum(n, dp) {
    if (n == null || !isFinite(n)) return '—';
    dp = dp == null ? 0 : dp;
    var neg = n < 0, s = Math.abs(n).toFixed(dp), parts = s.split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (neg ? '−' : '') + parts.join('.');
  }
  function fmtINR(n, dp) {
    if (n == null || !isFinite(n)) return '—';
    dp = dp == null ? 0 : dp;
    var neg = n < 0, s = Math.abs(n).toFixed(dp), parts = s.split('.'), i = parts[0];
    var last3 = i.slice(-3), rest = i.slice(0, -3);
    if (rest) rest = rest.replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',';
    return (neg ? '−' : '') + '₹' + rest + last3 + (parts[1] ? '.' + parts[1] : '');
  }
  function fmtUSD(n, dp) {
    if (n == null || !isFinite(n)) return '—';
    return (n < 0 ? '−' : '') + '$' + fmtNum(Math.abs(n), dp == null ? 0 : dp);
  }
  function fmtMoney(n, cur, dp) { return cur === 'USD' ? fmtUSD(n, dp) : fmtINR(n, dp); }

  /* ---------------------------------------------------------------- chips */
  var CHIP = {
    pass: ['pass', 'Pass'], passed: ['pass', 'Passed'], ok: ['pass', 'OK'], done: ['pass', 'Done'], connected: ['pass', 'Connected'], approved: ['pass', 'Approved'], shipped: ['pass', 'Shipped'], uploaded: ['checked', 'Uploaded'],
    fail: ['fail', 'Fail'], failed: ['fail', 'Failed'], refused: ['fail', 'Refused'], expired: ['fail', 'Expired'],
    blocked: ['blocked', 'Blocked'],
    running: ['running', 'Running'], claimed: ['running', 'Claimed'], waiting_ai: ['running', 'Waiting for AI'],
    pending: ['pending', 'Pending'], queued: ['pending', 'Queued'], locked: ['pending', 'Locked'], not_connected: ['pending', 'Not connected'], requested: ['pending', 'Requested'], not_started: ['pending', 'Not started'],
    waiting: ['input', 'Waiting for you'], waiting_you: ['input', 'Waiting for you'], input: ['input', 'Needs input'], not_allowed: ['input', 'Not allowed yet'],
    na: ['na', 'N/A'], 'n/a': ['na', 'N/A'], cosmetic: ['label', 'Cosmetic'], blocking: ['found', 'Blocking']
  };
  function chip(state, text, opts) {
    var k = String(state == null ? '' : state).toLowerCase(), m = CHIP[k];
    var cls = m ? m[0] : 'label', label = text != null && text !== '' ? text : (m ? m[1] : state);
    opts = opts || {};
    return '<span class="chip chip--' + cls + (opts.sm ? ' chip--sm' : '') + (opts.cls ? ' ' + esc(opts.cls) : '') + '"' + (opts.title ? ' title="' + esc(opts.title) + '"' : '') + '>' + esc(label) + '</span>';
  }

  /* ---------------------------------------------------------------- confidence badge (no percentages, ever) */
  var CONF = {
    proved_two: ['✓✓', 'PROVED', 'two formats'],
    proved_single: ['✓', 'PROVED', 'single source'],
    needs_review: ['!', 'NEEDS REVIEW', ''],
    unproven: ['⊘', 'UNPROVEN', ''],
    not_started: ['○', 'NOT STARTED', '']
  };
  var CONF_ALIAS = { 'proved, two formats': 'proved_two', 'proved, single source': 'proved_single', 'needs review': 'needs_review', 'not started': 'not_started', proved: 'proved_two', single: 'proved_single' };
  function confKey(level) { var k = String(level || 'not_started').toLowerCase(); return CONF[k] ? k : (CONF_ALIAS[k] || 'not_started'); }
  function confText(level) { var c = CONF[confKey(level)]; return c[1] + (c[2] ? ', ' + c[2] : ''); }
  function confidence(level, opts) {
    var k = confKey(level), c = CONF[k], L = (P().confidenceLevels || {})[k];
    opts = opts || {};
    return '<span class="pg-conf pg-conf--' + k + (opts.lg ? ' pg-conf--lg' : '') + '" title="' + esc(L ? L.plain : '') + '"><span class="pg-conf__in"><span class="pg-conf__g" aria-hidden="true">' + c[0] + '</span>' + c[1] +
      (c[2] ? '<span class="pg-conf__sub">· ' + c[2] + '</span>' : '') + '</span></span>';
  }

  /* ---------------------------------------------------------------- 4-layer mini strip for a file */
  function layers(f) {
    var L = (f && f.layers) || {};
    var defs = [['code', 'a', 'Code checks'], ['aVsB', 'b', 'Reader A = Reader B'], ['twin', 'c', 'Twin compare'], ['tester', 'd', 'Different-route tester']];
    return '<span class="pg-layers" role="img" aria-label="' + esc(defs.map(function (d) { var v = L[d[0]] ? L[d[0]].pass : null; return d[2] + ': ' + (v === true ? 'passed' : v === false ? 'failed' : (d[0] === 'twin' && L.code && L.code.pass !== null ? 'no twin' : 'not run')); }).join(', ')) + '">' +
      defs.map(function (d) {
        var v = L[d[0]] ? L[d[0]].pass : null;
        var st = v === true ? 'pass' : v === false ? 'fail' : (d[0] === 'twin' && L.code && L.code.pass !== null ? 'none' : 'notrun');
        return '<span class="pg-layers__c pg-layers__c--' + st + '" title="' + esc(d[2]) + '">' + d[1] + '</span>';
      }).join('') + '</span>';
  }

  /* ---------------------------------------------------------------- compact 16-step strip */
  var STEP_G = { passed: '✓', running: '◐', failed: '✕', waiting_ai: '…', waiting_you: '?', locked: '' };
  var STEP_W = { passed: 'passed', running: 'running', failed: 'failed (blocked)', waiting_ai: 'waiting for AI', waiting_you: 'waiting for you', locked: 'locked' };
  function stepper(job, opts) {
    opts = opts || {};
    if (!job || !job.steps) return '';
    var defs = P().steps || [];
    var cur = job.steps[job.currentStep] || job.steps[0];
    var h = '<div class="pg-strip-wrap"><ol class="pg-strip" aria-label="' + esc(job.id + ' pipeline, 16 steps') + '">' + job.steps.map(function (s) {
      var d = defs[s.n] || { name: 'Step ' + s.n };
      var lbl = 'Step ' + s.n + ', ' + d.name + ': ' + STEP_W[s.status];
      return '<li><a class="pg-strip__c pg-strip__c--' + s.status + (s.n === job.currentStep && job.status !== 'shipped' ? ' is-current' : '') + '" href="job.html?job=' + encodeURIComponent(job.id) + '#step-' + s.n + '" title="' + esc(lbl) + '" aria-label="' + esc(lbl) + '">' +
        '<span aria-hidden="true">' + (STEP_G[s.status] || '') + '</span></a></li>';
    }).join('') + '</ol>';
    if (opts.caption !== false) {
      var dn = defs[cur.n] || { name: '' };
      h += '<div class="pg-strip__cap"><span class="mono">' + (job.status === 'shipped' ? '16/16' : 'Step ' + cur.n) + '</span> ' + esc(job.status === 'shipped' ? 'Shipped' : dn.name) + ' · ' + esc(job.status === 'shipped' ? 'all steps passed' : STEP_W[cur.status]) + '</div>';
    }
    return h + '</div>';
  }

  /* ---------------------------------------------------------------- vendor badge (no logos; letters only) */
  var VEND = { claude: ['C', 'Claude'], chatgpt: ['G', 'ChatGPT'], code: ['{}', 'Code'], human: ['P', 'Person'], any: ['*', 'Any vendor'], server: ['S', 'Server'] };
  function vendor(v, opts) {
    opts = opts || {};
    var k = String(v || 'any').toLowerCase(), m = VEND[k] || [k.charAt(0).toUpperCase(), v];
    if (opts.compact) return '<span class="pg-vendor pg-vendor--' + esc(k) + ' pg-vendor--compact" title="' + esc(m[1]) + '" aria-label="' + esc(m[1]) + '"><b aria-hidden="true">' + m[0] + '</b></span>';
    return '<span class="pg-vendor pg-vendor--' + esc(k) + '"><b aria-hidden="true">' + m[0] + '</b>' + esc(opts.text || m[1]) + '</span>';
  }
  function aiDot(status) {
    var g = status === 'connected' ? '●' : status === 'expired' ? '⊘' : '○';
    var w = status === 'connected' ? 'connected' : status === 'expired' ? 'expired' : 'not connected';
    return '<span class="pg-dot pg-dot--' + esc(status || 'not_connected') + '" aria-hidden="true">' + g + '</span><span class="sr-only">' + w + '</span>';
  }
  function user(id) { return P().user ? P().user(id) : null; }
  function avatar(id, opts) {
    var u = user(id); opts = opts || {};
    var ini = u ? (u.initials || u.name.split(' ').map(function (x) { return x[0]; }).join('').slice(0, 2)) : (id === 'code' ? '{}' : '?');
    return '<span class="avatar avatar--sm' + (opts.outline ? ' avatar--outline' : '') + '" title="' + esc(u ? u.name : id) + '" aria-hidden="true">' + esc(ini) + '</span>';
  }
  function sourceIcon(key, status) {
    var st = P().sourceType ? P().sourceType(key) : null, g = st ? st.glyph : '?';
    var s = status || 'none', word = (P().sourceStatusText || {})[s] || s;
    return '<span class="pg-src pg-src--' + esc(s) + '" title="' + esc((st ? st.name : key) + ': ' + word) + '" aria-label="' + esc((st ? st.name : key) + ': ' + word) + '">' + g + '</span>';
  }

  /* ---------------------------------------------------------------- URL helpers */
  function param(name) { try { return new URLSearchParams(W.location.search).get(name); } catch (e) { return null; } }
  function jobFromUrl(def) {
    var id = param('job') || param('id');
    var j = id && P().job ? P().job(id) : null;
    return j || (def && P().job ? P().job(def) : null) || (P().jobs || [])[0] || null;
  }
  function isAdmin() { return (P().me || {}).role === 'admin'; }

  /* ---------------------------------------------------------------- layers: focus trap + Esc */
  var stack = [];
  var FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
  function focusables(root) { return $$(FOCUSABLE, root).filter(function (el) { return el.offsetParent !== null || el === D.activeElement; }); }
  D.addEventListener('keydown', function (e) {
    var top = stack[stack.length - 1];
    if (e.key === 'Escape' && top) { e.preventDefault(); top.close(); return; }
    if (e.key === 'Tab' && top && top.trap) {
      var f = focusables(top.el); if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && D.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && D.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!top.el.contains(D.activeElement)) { e.preventDefault(); first.focus(); }
    }
    if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K') && $('#ui-topbar')) { e.preventDefault(); palette(); }
  });
  function pop(layer) { var i = stack.indexOf(layer); if (i > -1) stack.splice(i, 1); }
  var locks = 0;
  function lock() { if (locks++ === 0) D.documentElement.style.overflow = 'hidden'; }
  function unlock() { if (--locks <= 0) { locks = 0; D.documentElement.style.overflow = ''; } }

  /* ---------------------------------------------------------------- toast */
  var toastHost;
  function toast(text, kind) {
    if (!toastHost) { toastHost = D.createElement('div'); toastHost.className = 'toast-host'; toastHost.setAttribute('aria-live', 'polite'); D.body.appendChild(toastHost); }
    var fail = kind === 'fail' || kind === 'error' || kind === 'refused';
    var t = D.createElement('div');
    t.className = 'toast' + (fail ? ' toast--fail' : '');
    t.setAttribute('role', fail ? 'alert' : 'status');
    t.innerHTML = '<span class="toast__g" aria-hidden="true">' + (fail ? '✕' : kind === 'info' ? 'ⓘ' : '✓') + '</span><span>' + esc(text) + '</span>';
    toastHost.appendChild(t);
    while (toastHost.children.length > 4) toastHost.removeChild(toastHost.firstChild);
    requestAnimationFrame(function () { requestAnimationFrame(function () { t.classList.add('is-on'); }); });
    var rm = function () { t.classList.remove('is-on'); setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 220); };
    setTimeout(rm, Math.min(8000, 2600 + String(text).length * 40));
    t.addEventListener('click', rm);
    return t;
  }

  /* ---------------------------------------------------------------- drawer */
  var drawerEl, scrimEl, drawerLayer;
  function ensureDrawer() {
    if (drawerEl) return;
    scrimEl = D.createElement('div'); scrimEl.className = 'scrim'; scrimEl.addEventListener('click', closeDrawer);
    drawerEl = D.createElement('aside'); drawerEl.className = 'drawer'; drawerEl.id = 'ui-drawer';
    drawerEl.setAttribute('role', 'dialog'); drawerEl.setAttribute('aria-modal', 'true'); drawerEl.setAttribute('tabindex', '-1');
    D.body.appendChild(scrimEl); D.body.appendChild(drawerEl);
  }
  function closeBtn(label) { return '<button type="button" class="btn btn--ghost btn--icon" data-close aria-label="' + esc(label || 'Close') + '">✕</button>'; }
  function drawer(content, title) {
    ensureDrawer();
    var h;
    if (content && typeof content === 'object') {
      h = '<div class="drawer__head"><div style="min-width:0">' + (content.eyebrow ? '<div class="eyebrow">' + content.eyebrow + '</div>' : '') + '<h2 class="drawer__title">' + (content.title || '') + '</h2>' + (content.sub ? '<p class="small muted">' + content.sub + '</p>' : '') + '</div>' + closeBtn() + '</div>' +
        '<div class="drawer__body">' + (content.body || '') + '</div>' + (content.foot ? '<div class="drawer__foot">' + content.foot + '</div>' : '');
    } else if (String(content).indexOf('drawer__head') > -1) {
      h = String(content);
    } else {
      h = '<div class="drawer__head"><h2 class="drawer__title">' + esc(title || 'Details') + '</h2>' + closeBtn() + '</div><div class="drawer__body">' + content + '</div>';
    }
    drawerEl.innerHTML = h;
    var t = $('.drawer__title', drawerEl);
    if (t) { t.id = 'ui-drawer-title'; drawerEl.setAttribute('aria-labelledby', 'ui-drawer-title'); }
    if (!drawerLayer) {
      drawerLayer = { el: drawerEl, trap: true, opener: D.activeElement, close: closeDrawer };
      stack.push(drawerLayer); lock();
    }
    drawerEl.classList.add('is-open'); scrimEl.classList.add('is-open');
    setTimeout(function () { var f = focusables(drawerEl).filter(function (x) { return !x.hasAttribute('data-close'); })[0]; (f || drawerEl).focus(); }, 40);
    initTabs(drawerEl);
    return drawerEl;
  }
  function closeDrawer() {
    if (!drawerEl || !drawerLayer) return;
    drawerEl.classList.remove('is-open'); scrimEl.classList.remove('is-open');
    var op = drawerLayer.opener; pop(drawerLayer); drawerLayer = null; unlock();
    if (op && op.focus && D.contains(op)) try { op.focus(); } catch (e) { }
  }

  /* ---------------------------------------------------------------- modal (dynamic) */
  function modal(content, opts) {
    opts = opts || {};
    var el = D.createElement('div');
    var o = content && typeof content === 'object' ? content : null;
    el.className = 'modal' + ((o && o.wide) || opts.wide ? ' modal--wide' : '') + ((o && o.danger) || opts.danger ? ' modal--danger' : '');
    el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true');
    var h;
    if (o) {
      h = '<div class="modal__panel" tabindex="-1"><div class="modal__head"><h2 class="modal__title">' + (o.title || '') + '</h2>' + closeBtn() + '</div><div class="modal__body">' + (o.body || '') + '</div>' +
        (o.foot ? '<div class="modal__foot">' + o.foot + '</div>' : '') + '</div>';
    } else if (String(content).indexOf('modal__panel') > -1) {
      h = String(content);
    } else {
      h = '<div class="modal__panel" tabindex="-1"><div class="modal__head"><h2 class="modal__title">' + esc(opts.title || '') + '</h2>' + closeBtn() + '</div><div class="modal__body">' + content + '</div></div>';
    }
    el.innerHTML = h;
    var t = $('.modal__title', el); if (t) { t.id = 'ui-m-' + Math.random().toString(36).slice(2, 8); el.setAttribute('aria-labelledby', t.id); }
    D.body.appendChild(el);
    var layer = { el: el, trap: true, opener: D.activeElement, close: function () { closeModalEl(el); }, modal: true };
    el.__layer = layer; stack.push(layer); lock();
    el.addEventListener('mousedown', function (e) { el.__down = e.target === el; });
    el.addEventListener('click', function (e) { if (e.target === el && el.__down) closeModalEl(el); });
    requestAnimationFrame(function () { el.classList.add('is-open'); });
    setTimeout(function () { var af = $('[autofocus]', el); var f = af || focusables(el).filter(function (x) { return !x.hasAttribute('data-close'); })[0]; (f || $('.modal__panel', el) || el).focus(); }, 40);
    initTabs(el);
    return el;
  }
  function closeModalEl(el) {
    if (!el || !el.__layer) return;
    var l = el.__layer; el.__layer = null; pop(l); unlock();
    el.classList.remove('is-open');
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 200);
    if (l.opener && l.opener.focus && D.contains(l.opener)) try { l.opener.focus(); } catch (e) { }
    el.dispatchEvent(new CustomEvent('ui:modal-close', { bubbles: true }));
  }
  function closeModal(el) {
    if (el && el.nodeType === 1) { closeModalEl(el.closest ? (el.closest('.modal') || el) : el); return; }
    for (var i = stack.length - 1; i >= 0; i--) if (stack[i].modal) { stack[i].close(); return; }
  }

  /* ---------------------------------------------------------------- tabs (auto) */
  function initTabs(root) {
    $$('[role="tablist"]', root || D).forEach(function (list) {
      if (list.__tabs) return; list.__tabs = true;
      var tabs = $$('[role="tab"]', list);
      function sel(t, focus) {
        tabs.forEach(function (x) {
          var on = x === t; x.setAttribute('aria-selected', on ? 'true' : 'false'); x.setAttribute('tabindex', on ? '0' : '-1');
          var p = D.getElementById(x.getAttribute('aria-controls')); if (p) p.hidden = !on;
        });
        if (focus) t.focus();
        list.dispatchEvent(new CustomEvent('ui:tab', { bubbles: true, detail: { tab: t, id: t.getAttribute('aria-controls') } }));
      }
      tabs.forEach(function (t, i) {
        t.addEventListener('click', function () { sel(t); });
        t.addEventListener('keydown', function (e) {
          var k = e.key, n = null;
          if (k === 'ArrowRight' || k === 'ArrowDown') n = tabs[(i + 1) % tabs.length];
          else if (k === 'ArrowLeft' || k === 'ArrowUp') n = tabs[(i - 1 + tabs.length) % tabs.length];
          else if (k === 'Home') n = tabs[0]; else if (k === 'End') n = tabs[tabs.length - 1];
          if (n) { e.preventDefault(); sel(n, true); }
        });
      });
      var start = tabs.filter(function (t) { return t.getAttribute('aria-selected') === 'true'; })[0] || tabs[0];
      if (start) sel(start);
    });
  }

  /* ---------------------------------------------------------------- icons */
  var ICO = {
    home: '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>',
    clients: '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M8 7h3M8 11h3M8 15h3M13 7h3M13 11h3M13 15h3"/>',
    plus: '<circle cx="12" cy="12" r="8.5"/><path d="M12 8v8M8 12h8"/>',
    jobs: '<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    explore: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
    plug: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
    sources: '<ellipse cx="12" cy="6" rx="7" ry="2.5"/><path d="M5 6v12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5V6M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5"/>',
    team: '<circle cx="9" cy="9" r="3.2"/><path d="M3 19c.8-3 3.2-4.5 6-4.5s5.2 1.5 6 4.5"/><circle cx="17" cy="8" r="2.4"/><path d="M16 13.6c2.3.1 4.2 1.4 5 4.4"/>',
    log: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9.5 12h6M9.5 16h6"/>',
    gear: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
    index: '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>'
  };
  function icon(n, cls) { return '<svg class="' + (cls || 'nav__ico') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (ICO[n] || '') + '</svg>'; }

  /* ---------------------------------------------------------------- nav */
  var NAV = [
    { id: 'home', label: 'Home', href: 'home.html', icon: 'home' },
    { id: 'clients', label: 'Clients', href: 'clients.html', icon: 'clients' },
    { id: 'new-job', label: 'New job', href: 'new-job.html', icon: 'plus' },
    { id: 'jobs', label: 'Jobs', href: 'job.html', icon: 'jobs', pages: ['job', 'gate', 'questions', 'signoff'] },
    { id: 'explore', label: 'Explore', href: 'explore.html', icon: 'explore' },
    { id: 'connect-ai', label: 'Connect AI', href: 'connect-ai.html', icon: 'plug' },
    { id: 'sources', label: 'Sources', href: 'sources.html', icon: 'sources' },
    { id: 'team', label: 'Team', href: 'team.html', icon: 'team', admin: true },
    { id: 'audit', label: 'Audit', href: 'audit.html', icon: 'log', admin: true },
    { id: 'settings', label: 'Settings', href: 'settings.html', icon: 'gear', admin: true }
  ];
  var PAGE_TITLE = { home: 'Home', clients: 'Clients', 'new-job': 'New job', job: 'Job', gate: 'Extraction gate', questions: 'Your questions', signoff: 'Sign-off', explore: 'Explore', 'connect-ai': 'Connect AI', sources: 'Sources', team: 'Team', audit: 'Audit', settings: 'Settings', index: 'Page index' };
  var JOB_DEFAULT = { job: 'J-2026-031', gate: 'J-2026-031', questions: 'J-2026-033', signoff: 'J-2026-034', explore: 'J-2026-033' };
  function page() { return (D.body && D.body.getAttribute('data-page')) || ''; }
  function navActive(n, p) { return n.id === p || (n.pages && n.pages.indexOf(p) > -1); }
  function navLink(n, p, extra) {
    return '<a class="nav__item" href="' + n.href + '"' + (navActive(n, p) ? ' aria-current="page"' : '') + '>' + icon(n.icon) + '<span>' + esc(n.label) + '</span>' + (extra || '') + '</a>';
  }
  var JOB_G = { blocked: '⊘', waiting_ai: '…', waiting_you: '?', running: '◐', shipped: '✓' };
  var JOB_W = { blocked: 'Blocked', waiting_ai: 'Waiting for AI', waiting_you: 'Waiting for you', running: 'Running', shipped: 'Shipped' };

  function renderSidebar() {
    var el = $('#ui-sidebar'); if (!el) return;
    var p = page(), pg = P(), me = pg.me || {}, admin = me.role === 'admin';
    el.classList.add('sidebar'); el.setAttribute('aria-label', 'Primary');
    var active = (pg.jobs || []).filter(function (j) { return j.status !== 'shipped'; });
    var waitingMe = (pg.jobs || []).filter(function (j) { return (j.status === 'waiting_you' && ((j.currentStep === 14 && j.reviewer === me.id) || (j.currentStep !== 14 && j.owner === me.id))); }).length;
    var h = '<a class="brand" href="home.html"><span class="brand__mark" aria-hidden="true">PG</span><span class="brand__name">Tivor<small>Technology · internal</small></span></a>';
    h += '<nav class="nav" aria-label="Main">' + NAV.filter(function (n) { return !n.admin; }).map(function (n) {
      var extra = '';
      if (n.id === 'home' && waitingMe) extra = '<span class="count" title="' + waitingMe + ' waiting for you">' + waitingMe + '</span>';
      if (n.id === 'jobs') extra = '<span class="count count--outline" title="' + active.length + ' active jobs">' + active.length + '</span>';
      return navLink(n, p, extra);
    }).join('') + '</nav>';
    var curJob = JOB_DEFAULT[p] ? jobFromUrl(JOB_DEFAULT[p]) : null;
    h += '<div class="sidebar__sec"><span class="label">Active jobs</span><ul class="pg-joblist">' + active.map(function (j) {
      var c = pg.client ? pg.client(j.clientId) : null;
      var cur = curJob && curJob.id === j.id && navActive(NAV[3], p);
      return '<li><a href="job.html?job=' + encodeURIComponent(j.id) + '"' + (cur ? ' aria-current="page"' : '') + ' title="' + esc(j.id + ' · ' + (c ? c.name : '') + ' · ' + JOB_W[j.status]) + '">' +
        '<span class="pg-joblist__g" aria-hidden="true">' + (JOB_G[j.status] || '○') + '</span><span class="pg-joblist__t"><span class="mono">' + esc(j.id) + '</span><span class="pg-joblist__c">' + esc(c ? c.name : '') + '</span></span>' +
        '<span class="sr-only">, ' + JOB_W[j.status] + '</span></a></li>';
    }).join('') + '</ul></div>';
    if (admin) h += '<div class="sidebar__sec"><span class="label">Admin</span><nav class="nav" aria-label="Admin">' + NAV.filter(function (n) { return n.admin; }).map(function (n) { return navLink(n, p); }).join('') + '</nav></div>';
    var cap = pg.capacity ? pg.capacity() : null;
    h += '<div class="sidebar__foot">' + (cap ? 'Team AI: <b>' + cap.claude.sessions + '</b> Claude · <b>' + cap.chatgpt.sessions + '</b> ChatGPT sessions<br>' + cap.queued + ' tasks queued<br>' : '') +
      '<a href="index.html">Page index</a> · Sample data only</div>';
    el.innerHTML = h;
  }

  function crumbs(p) {
    var parts = [];
    var sep = '<span class="crumbs__sep" aria-hidden="true">›</span>';
    if (JOB_DEFAULT[p] && p !== 'explore') {
      var j = jobFromUrl(JOB_DEFAULT[p]);
      parts.push('<a href="home.html">Jobs</a>');
      if (j) parts.push(p === 'job' ? '<span aria-current="page" class="mono">' + esc(j.id) + '</span>' : '<a class="mono" href="job.html?job=' + encodeURIComponent(j.id) + '">' + esc(j.id) + '</a>');
      if (p !== 'job') parts.push('<span aria-current="page">' + esc(PAGE_TITLE[p]) + '</span>');
    } else if (p === 'home') {
      parts.push('<span aria-current="page">Home</span>');
    } else {
      parts.push('<a href="home.html">Home</a>', '<span aria-current="page">' + esc(PAGE_TITLE[p] || p) + '</span>');
    }
    return parts.join(sep);
  }

  /* "Do this in chat" (doc 74 §5.3 gap 9): every web page has a matching chat flow and a ready prompt. */
  var CHAT_MAP = {
    home: ['index', function () { return '@Tivor show my home: my jobs and what is waiting for me'; }],
    clients: ['start-job', function () { return '@Tivor list my clients'; }],
    'new-job': ['start-job', function () { return '@Tivor start a new job'; }],
    sources: ['start-job', function () { return '@Tivor show the data source catalog'; }],
    job: ['gate', function (j) { return '@Tivor open job ' + j; }],
    gate: ['gate', function (j) { return '@Tivor what is blocking ' + j + '?'; }],
    questions: ['questions', function (j) { return '@Tivor open questions for ' + j; }],
    explore: ['explore', function (j) { return '@Tivor explore the locked data for ' + j; }],
    'connect-ai': ['pick-up-task', function () { return 'pick up my next Tivor task'; }],
    signoff: ['signoff-handoff', function (j) { return '@Tivor start sign-off for ' + j; }],
    team: ['team', function () { return '@Tivor show the team and who is online'; }],
    audit: ['team', function () { return '@Tivor show the audit log for today'; }],
    settings: ['team', function () { return '@Tivor show the team settings'; }],
    index: ['index', function () { return '@Tivor what can you do?'; }]
  };
  var CHAT_DEF_JOB = { job: 'J-2026-031', gate: 'J-2026-031', questions: 'J-2026-033', explore: 'J-2026-028', signoff: 'J-2026-034' };
  function chatFor(p) {
    var m = CHAT_MAP[p] || CHAT_MAP.index, jid = null;
    if (CHAT_DEF_JOB[p]) { var j = jobFromUrl(CHAT_DEF_JOB[p]); jid = j ? j.id : CHAT_DEF_JOB[p]; }
    return { href: 'chat/' + m[0] + '.html', prompt: m[1](jid) };
  }
  function doInChat() {
    var c = chatFor(page());
    modal({ title: 'Do this in chat', body:
      '<p>Everything on this page also works in your connected Claude or ChatGPT. Paste this into a chat with the Tivor connector on:</p>' +
      '<div class="row row--8 mt-3" style="align-items:center;flex-wrap:wrap"><code class="mono" style="flex:1 1 220px;min-width:0;overflow-wrap:anywhere;padding:8px 10px;border:1px solid var(--line-mid);border-radius:var(--r-1);background:var(--surface-2)">' + esc(c.prompt) + '</code>' +
      '<button type="button" class="btn btn--secondary btn--sm" data-chat-copy="' + esc(c.prompt) + '">Copy</button></div>' +
      '<p class="small muted mt-3">Same actions, same rules, same data: a web button and a chat tool call the same server action. Final sign-off approval still finishes on the secure web page.</p>',
      foot: '<button type="button" class="btn btn--secondary" data-close>Close</button><a class="btn btn--primary" href="' + esc(c.href) + '">See this flow in chat</a>' });
  }

  function renderTopbar() {
    var el = $('#ui-topbar'); if (!el) return;
    var pg = P(), me = pg.me || {}, u = user(me.id) || { name: me.name, email: '', initials: 'AS', ai: { claude: {}, chatgpt: {} } };
    el.classList.add('topbar');
    var ai = u.ai || { claude: {}, chatgpt: {} };
    var aiTitle = 'Your AI: Claude ' + (ai.claude.status || 'not_connected').replace('_', ' ') + (ai.claude.sessions ? ' (' + ai.claude.sessions + ' sessions)' : '') +
      ', ChatGPT ' + (ai.chatgpt.status || 'not_connected').replace('_', ' ') + (ai.chatgpt.sessions ? ' (' + ai.chatgpt.sessions + ' session' + (ai.chatgpt.sessions > 1 ? 's' : '') + ')' : '') + '. Open Connect AI.';
    var roles = [['admin', 'Admin', 'Team, settings, audit + everything'], ['analyst', 'Analyst', 'Runs jobs, answers questions'], ['reviewer', 'Reviewer', 'Signs off']];
    var h = '<div class="topbar__left"><button type="button" class="icon-btn hamburger" data-nav-toggle aria-label="Open navigation" aria-controls="ui-sidebar" aria-expanded="false">' + icon('menu', 'nav__ico') + '</button>' +
      '<nav class="crumbs" aria-label="Breadcrumb">' + crumbs(page()) + '</nav><span class="pg-title-m">' + esc(PAGE_TITLE[page()] || '') + '</span></div>' +
      '<div class="topbar__right">' +
      '<button type="button" class="searchbtn" data-open-palette aria-label="Search jobs, clients and pages (Command K)">' + icon('search', 'nav__ico') + '<span class="searchbtn__txt">Search jobs, clients, pages</span><span class="kbd" aria-hidden="true">⌘K</span></button>' +
      '<button type="button" class="btn btn--secondary btn--sm pg-chatbtn" data-do-chat aria-label="Do this in chat: copy a ready prompt and see the matching chat flow"><span class="pg-chatbtn__l">Do this in chat</span><span class="pg-chatbtn__s" aria-hidden="true">Chat</span></button>' +
      '<a class="pg-ai" href="connect-ai.html" title="' + esc(aiTitle) + '" aria-label="' + esc(aiTitle) + '"><span class="pg-ai__k" aria-hidden="true">AI</span>' +
      '<span class="pg-ai__v" aria-hidden="true">' + vendor('claude', { compact: true }) + '<span class="pg-ai__n">Claude</span>' + aiDot(ai.claude.status) + '</span>' +
      '<span class="pg-ai__v" aria-hidden="true">' + vendor('chatgpt', { compact: true }) + '<span class="pg-ai__n">ChatGPT</span>' + aiDot(ai.chatgpt.status) + '</span></a>' +
      '<div class="menu-host"><button type="button" class="pg-userbtn" id="ui-user" aria-haspopup="menu" aria-expanded="false" aria-controls="ui-user-menu" aria-label="User menu, ' + esc(u.name) + ', viewing as ' + esc(me.role) + '">' +
      '<span class="avatar" aria-hidden="true">' + esc(u.initials || 'AS') + '</span><span class="pg-role">' + esc(me.role) + '</span></button>' +
      '<div class="menu menu--right" id="ui-user-menu" role="menu" aria-label="User menu" hidden>' +
      '<div class="menu__label">Signed in as</div><div class="menu__item" role="presentation" style="cursor:default"><span class="pg-menu-main"><b>' + esc(u.name) + '</b><span class="small muted">' + esc(u.email || '') + '</span></span></div>' +
      '<div class="menu__sep"></div><div class="menu__label">View as role (mockup)</div>' +
      roles.map(function (r) { return '<button type="button" class="menu__item" role="menuitemradio" aria-checked="' + (me.role === r[0]) + '" data-role="' + r[0] + '"><span class="pg-menu-main"><b>' + (me.role === r[0] ? '✓ ' : '') + r[1] + '</b><span class="small muted">' + r[2] + '</span></span></button>'; }).join('') +
      '<div class="menu__sep"></div><a class="menu__item" role="menuitem" href="connect-ai.html">Connect AI</a>' +
      (me.role === 'admin' ? '<a class="menu__item" role="menuitem" href="settings.html">Settings</a>' : '') +
      '<a class="menu__item" role="menuitem" href="index.html">Page index</a><div class="menu__sep"></div><a class="menu__item" role="menuitem" href="login.html">Sign out</a></div></div></div>';
    el.innerHTML = h;
  }

  /* menus */
  var openMenu = null;
  function closeMenu(restore) {
    if (!openMenu) return; var m = openMenu; openMenu = null;
    m.menu.hidden = true; m.btn.setAttribute('aria-expanded', 'false'); pop(m.layer);
    if (restore) m.btn.focus();
  }
  function toggleMenu(btn) {
    var menu = D.getElementById(btn.getAttribute('aria-controls')); if (!menu) return;
    if (openMenu && openMenu.btn === btn) { closeMenu(true); return; }
    closeMenu();
    menu.hidden = false; btn.setAttribute('aria-expanded', 'true');
    var layer = { el: menu, trap: false, close: function () { closeMenu(true); } };
    stack.push(layer); openMenu = { btn: btn, menu: menu, layer: layer };
    var items = $$('a.menu__item,button.menu__item', menu); var s = $('[aria-checked="true"]', menu) || items[0]; if (s) s.focus();
  }
  D.addEventListener('keydown', function (e) {
    if (!openMenu) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      var items = $$('a.menu__item,button.menu__item', openMenu.menu), i = items.indexOf(D.activeElement); e.preventDefault();
      i = (i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; items[i].focus();
    } else if (e.key === 'Tab') closeMenu();
  });

  /* mobile nav */
  var navLayer = null;
  function navOpen(open) {
    var app = $('.app'); if (!app) return;
    if (app.classList.contains('nav-open') === open) return;
    app.classList.toggle('nav-open', open);
    $$('[data-nav-toggle]').forEach(function (b) { b.setAttribute('aria-expanded', String(open)); b.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation'); });
    if (open) { navLayer = { el: $('#ui-sidebar'), trap: false, close: function () { navOpen(false); var t = $('[data-nav-toggle]'); if (t) t.focus(); } }; stack.push(navLayer); }
    else if (navLayer) { pop(navLayer); navLayer = null; }
    syncNav();
    if (open) setTimeout(function () { var a = $('#ui-sidebar a'); if (a) a.focus(); }, 30);
  }
  function syncNav() {
    var sb = $('#ui-sidebar'), app = $('.app'); if (!sb || !app) return;
    var mobile = W.matchMedia('(max-width:900px)').matches, open = app.classList.contains('nav-open');
    if (mobile && !open) sb.setAttribute('inert', ''); else sb.removeAttribute('inert');
    if (!mobile && open) navOpen(false);
  }
  try { W.matchMedia('(max-width:900px)').addEventListener('change', syncNav); } catch (e) { }

  /* palette search */
  function palette() {
    var pg = P(), items = [];
    NAV.forEach(function (n) { if (!n.admin || isAdmin()) items.push({ g: 'Pages', t: n.label, s: '', href: n.href }); });
    (pg.jobs || []).forEach(function (j) { var c = pg.client(j.clientId); items.push({ g: 'Jobs', t: j.id + ' · ' + j.title, s: (c ? c.name : '') + ' · ' + (JOB_W[j.status] || ''), href: 'job.html?job=' + encodeURIComponent(j.id) }); });
    (pg.clients || []).forEach(function (c) { items.push({ g: 'Clients', t: c.name, s: c.country + ' · ' + c.systems.join(', '), href: 'clients.html?client=' + c.id }); });
    var m = modal('<div class="modal__panel" tabindex="-1"><div class="modal__head"><h2 class="modal__title">Search</h2>' + closeBtn() + '</div><div class="modal__body"><input class="input" id="ui-pal-in" type="search" placeholder="Job ID, client or page" aria-label="Search jobs, clients and pages" autocomplete="off" autofocus><ul class="pg-pal" id="ui-pal-list" role="listbox" aria-label="Results"></ul></div></div>');
    m.classList.add('pg-palette');
    var inp = $('#ui-pal-in', m), list = $('#ui-pal-list', m);
    function draw() {
      var q = inp.value.trim().toLowerCase(), last = '';
      var r = items.filter(function (x) { return !q || (x.t + ' ' + x.s).toLowerCase().indexOf(q) > -1; }).slice(0, 14);
      list.innerHTML = r.length ? r.map(function (x) { var g = x.g !== last ? '<li class="pg-pal__g" role="presentation">' + x.g + '</li>' : ''; last = x.g; return g + '<li role="option"><a href="' + x.href + '"><b>' + esc(x.t) + '</b>' + (x.s ? '<span class="small muted">' + esc(x.s) + '</span>' : '') + '</a></li>'; }).join('') : '<li class="muted small" style="padding:12px">No match</li>';
    }
    inp.addEventListener('input', draw);
    inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') { var a = $('a', list); if (a) W.location.href = a.getAttribute('href'); } });
    draw();
  }

  /* admin guard (mockup) */
  function adminGuard() {
    var p = page(), main = $('#ui-main');
    if (!main || ['team', 'audit', 'settings'].indexOf(p) < 0 || isAdmin()) return;
    var d = D.createElement('div'); d.className = 'alert alert--block'; d.setAttribute('role', 'alert'); d.style.marginBottom = '24px';
    d.innerHTML = '<div class="alert__body"><div class="alert__title">Admin only</div><p>You are viewing as <b>' + esc(P().me.role) + '</b>. This page is hidden from the sidebar for your role and the server refuses its actions. Switch role in the user menu to see it as an admin.</p></div>';
    main.insertBefore(d, main.firstChild);
  }

  /* ---------------------------------------------------------------- global click delegation */
  D.addEventListener('click', function (e) {
    var t = e.target;
    var nt = t.closest && t.closest('[data-nav-toggle]'); if (nt) { navOpen(!$('.app').classList.contains('nav-open')); return; }
    if (t.classList && t.classList.contains('nav-scrim')) { navOpen(false); return; }
    var mb = t.closest && t.closest('#ui-topbar [aria-haspopup="menu"], [data-ui-menu]'); if (mb) { e.preventDefault(); toggleMenu(mb); return; }
    var rb = t.closest && t.closest('[data-role]');
    if (rb && rb.closest('#ui-user-menu')) {
      try { W.localStorage.setItem('pg2.role', rb.getAttribute('data-role')); } catch (er) { }
      W.location.reload(); return;
    }
    if (openMenu && !openMenu.menu.contains(t)) closeMenu();
    var pal = t.closest && t.closest('[data-open-palette]'); if (pal) { palette(); return; }
    var dc = t.closest && t.closest('[data-do-chat]'); if (dc) { doInChat(); return; }
    var cc = t.closest && t.closest('[data-chat-copy]'); if (cc) { try { navigator.clipboard && navigator.clipboard.writeText(cc.getAttribute('data-chat-copy')).catch(function () { }); } catch (er) { } toast('Copied. Paste it into Claude or ChatGPT.'); return; }
    var cl = t.closest && t.closest('[data-close]');
    if (cl) { var md = cl.closest('.modal'); if (md) closeModalEl(md); else if (cl.closest('.drawer')) closeDrawer(); return; }
    var ts = t.closest && t.closest('[data-toast]'); if (ts) toast(ts.getAttribute('data-toast'), ts.getAttribute('data-toast-kind') || 'ok');
  });

  /* ---------------------------------------------------------------- injected CSS (token variables only) */
  function injectCSS() {
    if ($('#ui-app2-css')) return;
    var css = [
      '.topbar .hamburger{display:none}@media (max-width:900px){.topbar .hamburger{display:inline-grid}}',
      '.icon-btn{display:inline-grid;place-items:center;width:36px;height:36px;border:1px solid var(--line-mid);border-radius:var(--r-1);background:var(--surface);color:var(--ink);cursor:pointer}',
      '.pg-title-m{display:none;font-weight:700;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}',
      '@media (max-width:1200px){.pg-title-m{display:block}}',
      '.searchbtn{cursor:pointer}.searchbtn__txt{white-space:nowrap}',
      /* AI status */
      '.pg-ai{display:inline-flex;align-items:center;gap:10px;height:36px;padding:0 12px;border:1px solid var(--line-mid);border-radius:var(--r-1);color:var(--ink);text-decoration:none;font-size:13px;font-weight:500;white-space:nowrap}',
      '.pg-ai:hover{border-color:var(--ink);text-decoration:none}',
      '.pg-ai__k{font:700 11px/1 var(--font-sans);letter-spacing:.06em;color:var(--ink-2)}',
      '.pg-ai__v{display:inline-flex;align-items:center;gap:5px}',
      '.pg-dot{font:400 12px/1 var(--font-glyph)}.pg-dot--expired{font-weight:700}',
      '.pg-userbtn{display:inline-flex;align-items:center;gap:8px;border:0;background:none;padding:2px;border-radius:999px;cursor:pointer;color:var(--ink)}',
      '.pg-role{font:600 11px/1 var(--font-sans);text-transform:uppercase;letter-spacing:.05em;color:var(--ink-2);padding-right:4px}',
      '.pg-menu-main{display:flex;flex-direction:column;min-width:0}',
      '@media (max-width:1100px){.pg-ai__n{display:none}.pg-ai{gap:8px}}',
      '.pg-chatbtn{white-space:nowrap}.pg-chatbtn__s{display:none}@media (max-width:720px){.pg-chatbtn__l{display:none}.pg-chatbtn__s{display:inline}.pg-chatbtn{padding:0 8px}}',
      '@media (max-width:720px){.pg-ai__k,.pg-role{display:none}.pg-ai{padding:0 8px;gap:6px}.searchbtn{min-width:36px;padding:0 9px}.searchbtn .kbd{display:none}.topbar__right{gap:8px}.topbar__left{gap:8px}}',
      /* vendor badge */
      '.pg-vendor{display:inline-flex;align-items:center;gap:6px;font:600 12px/18px var(--font-sans);color:var(--ink);white-space:nowrap;vertical-align:middle}',
      '.pg-vendor b{display:inline-grid;place-items:center;min-width:18px;height:18px;padding:0 3px;border-radius:4px;font:700 11px/1 var(--font-mono);border:1.5px solid var(--ink)}',
      '.pg-vendor--claude b{background:var(--action);color:var(--on-action);border-color:var(--action)}',
      '.pg-vendor--chatgpt b{background:var(--surface);color:var(--ink)}',
      '.pg-vendor--code b{border-style:dashed;background:var(--surface-sunken);font-size:10px}',
      '.pg-vendor--human b{border-radius:50%}.pg-vendor--any b{border-style:dotted}',
      '.pg-vendor--compact{gap:0}',
      /* confidence */
      '.pg-conf{display:inline-flex;border-radius:var(--r-pill);vertical-align:middle;white-space:nowrap}',
      '.pg-conf__in{display:inline-flex;align-items:center;gap:6px;height:22px;padding:0 10px;border-radius:var(--r-pill);font:700 11px/1 var(--font-sans);letter-spacing:.04em;border:2px solid var(--line-strong);background:var(--surface);color:var(--ink)}',
      '.pg-conf__g{font-family:var(--font-glyph);letter-spacing:-.05em}',
      '.pg-conf__sub{font-weight:500;text-transform:none;letter-spacing:0;font-size:11px}',
      '.pg-conf--proved_two .pg-conf__in{background:var(--action);color:var(--on-action);border-color:var(--action)}',
      '.pg-conf--needs_review{padding:3px;background-image:repeating-linear-gradient(135deg,var(--hatch-soft) 0 1.5px,transparent 1.5px 5px);border:1px solid var(--line-mid)}',
      '.pg-conf--needs_review .pg-conf__in{height:18px}',
      '.pg-conf--unproven{padding:3px;background-image:repeating-linear-gradient(135deg,var(--hatch-ink) 0 1.5px,transparent 1.5px 5px)}',
      '.pg-conf--unproven .pg-conf__in{height:18px}',
      '.pg-conf--not_started .pg-conf__in{border:1.5px dashed var(--ink-muted);color:var(--ink-2);font-weight:600}',
      '.pg-conf--lg .pg-conf__in{height:30px;font-size:13px;padding:0 14px}.pg-conf--lg .pg-conf__sub{font-size:13px}',
      /* layers strip */
      '.pg-layers{display:inline-flex;gap:3px;vertical-align:middle}',
      '.pg-layers__c{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:4px;font:700 11px/1 var(--font-mono);border:1.5px solid var(--ink)}',
      '.pg-layers__c--pass{background:var(--action);color:var(--on-action);border-color:var(--action)}',
      '.pg-layers__c--fail{background-image:repeating-linear-gradient(135deg,var(--hatch-soft) 0 1.5px,transparent 1.5px 4px);border-width:2px;text-decoration:line-through}',
      '.pg-layers__c--none{border-style:dashed;color:var(--ink-2)}',
      '.pg-layers__c--notrun{border-color:var(--line-mid);color:var(--ink-muted)}',
      /* 16-step strip */
      '.pg-strip-wrap{min-width:0}',
      '.pg-strip{display:grid;grid-template-columns:repeat(16,minmax(0,1fr));gap:2px;list-style:none;margin:0;padding:0}',
      '.pg-strip li{min-width:0}',
      '.pg-strip__c{display:grid;place-items:center;height:22px;border-radius:3px;border:1px solid var(--line-mid);background:var(--surface);color:var(--ink);text-decoration:none;font:700 11px/1 var(--font-glyph)}',
      '.pg-strip__c:hover{border-color:var(--ink);text-decoration:none}',
      '.pg-strip__c--passed{background:var(--action);border-color:var(--action);color:var(--on-action)}',
      '.pg-strip__c--running{background:var(--surface-sunken);border:1.5px solid var(--ink)}',
      '.pg-strip__c--failed{background-color:var(--fill-strong);background-image:repeating-linear-gradient(135deg,var(--hatch-ink) 0 1px,transparent 1px 4px);border:2px solid var(--line-strong)}',
      '.pg-strip__c--failed span{background:var(--surface);border-radius:2px;padding:1px 2px}',
      '.pg-strip__c--waiting_ai{border:1.5px dashed var(--ink)}',
      '.pg-strip__c--waiting_you{border:1.5px dashed var(--ink);background:var(--surface-sunken)}',
      '.pg-strip__c--locked{background:var(--surface-2);border-color:var(--line)}',
      '.pg-strip__c.is-current{box-shadow:0 0 0 2px var(--surface),0 0 0 3px var(--ink)}',
      '.pg-strip__cap{margin-top:6px;font-size:12px;line-height:16px;color:var(--ink-2)}',
      '.pg-strip__cap .mono{color:var(--ink);font-weight:600}',
      /* source icons */
      '.pg-src{display:inline-grid;place-items:center;width:22px;height:22px;border-radius:4px;font:700 11px/1 var(--font-mono);border:1.5px solid var(--ink);background:var(--surface);color:var(--ink)}',
      '.pg-src--connected,.pg-src--uploaded{background:var(--action);color:var(--on-action);border-color:var(--action)}',
      '.pg-src--requested{border-style:dashed}',
      '.pg-src--not_allowed{background-image:repeating-linear-gradient(135deg,var(--hatch-soft) 0 1.5px,transparent 1.5px 4px);border-width:2px}',
      '.pg-src--none{border-color:var(--line);color:var(--disabled)}',
      /* sidebar job list */
      '.sidebar .label{display:block;padding:0 0 6px}',
      '.pg-joblist{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:1px}',
      '.pg-joblist a{display:grid;grid-template-columns:18px minmax(0,1fr);gap:6px;align-items:start;padding:6px 8px;border-radius:var(--r-1);color:var(--ink);text-decoration:none;font-size:12px;line-height:16px}',
      '.pg-joblist a:hover{background:var(--surface);text-decoration:none}',
      '.pg-joblist a[aria-current="page"]{background:var(--surface);box-shadow:inset 3px 0 0 var(--ink);font-weight:700}',
      '.pg-joblist__g{font:700 12px/16px var(--font-glyph);text-align:center}',
      '.pg-joblist__t{display:flex;flex-direction:column;min-width:0}',
      '.pg-joblist__c{color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
      '.sidebar__foot{color:var(--ink-2)}.sidebar__foot a{color:var(--ink-2)}',
      /* palette */
      '.pg-palette{align-items:start;padding-top:12vh}',
      '.pg-pal{list-style:none;margin:12px 0 0;padding:0;max-height:50vh;overflow-y:auto}',
      '.pg-pal__g{padding:10px 4px 4px;font:600 11px/16px var(--font-sans);text-transform:uppercase;letter-spacing:.04em;color:var(--ink-2)}',
      '.pg-pal a{display:flex;flex-direction:column;padding:8px 10px;border-radius:var(--r-1);color:var(--ink);text-decoration:none}',
      '.pg-pal a:hover,.pg-pal a:focus-visible{background:var(--surface-sunken)}',
      '@media (max-width:720px){.pg-palette{padding-top:8vh}}'
    ].join('\n');
    var st = D.createElement('style'); st.id = 'ui-app2-css'; st.textContent = css; D.head.appendChild(st);
  }

  /* ---------------------------------------------------------------- boot */
  function skipLink() {
    if ($('#ui-main') && !$('.skip-link')) { var a = D.createElement('a'); a.className = 'skip-link'; a.href = '#ui-main'; a.textContent = 'Skip to content'; D.body.insertBefore(a, D.body.firstChild); }
    var app = $('.app');
    if (app && !$('.nav-scrim', app)) { var s = D.createElement('div'); s.className = 'nav-scrim'; app.appendChild(s); }
  }
  function boot() {
    injectCSS();
    renderSidebar(); renderTopbar(); skipLink(); syncNav();
    var p = page(); if (PAGE_TITLE[p] && !/ProfitGap/.test(D.title)) D.title = PAGE_TITLE[p] + ' · Tivor';
    adminGuard();
    UI.ready = true;
    D.dispatchEvent(new CustomEvent('ui:ready'));
    initTabs(D);
  }

  var UI = W.UI = {
    esc: esc, chip: chip, confidence: confidence, confText: confText, stepper: stepper, vendor: vendor, layers: layers, aiDot: aiDot,
    avatar: avatar, user: user, sourceIcon: sourceIcon,
    drawer: drawer, closeDrawer: closeDrawer, modal: modal, closeModal: closeModal, toast: toast,
    fmtINR: fmtINR, fmtUSD: fmtUSD, fmtNum: fmtNum, fmtMoney: fmtMoney,
    param: param, jobFromUrl: jobFromUrl, isAdmin: isAdmin, initTabs: initTabs, icon: icon, palette: palette, doInChat: doInChat, chatFor: chatFor,
    rerender: function () { renderSidebar(); renderTopbar(); syncNav(); },
    ready: false
  };
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', boot); else boot();
})();
