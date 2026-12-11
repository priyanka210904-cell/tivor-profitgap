/* Tivor v3 (simple UI): shell + helpers -> window.UI3
   - Simple top bar: Tivor · Home · New job · Settings · avatar menu (role switcher for the demo)
   - No sidebar. On mobile the links fold into a "Menu" button.
   - Helpers: UI3.stages(job), UI3.trust(t, opts), UI3.toast(msg), UI3.modal(html, opts)
   - v3.1 (2026-10-02b): builder role; UI3.kinds, UI3.solStatus, UI3.nextFor, UI3.headsUpFor,
     UI3.headsUpBox (the "Heads-up" box, max 3, noise budget), UI3.proofBtn, UI3.isBuilder.
   - Dispatches 'ui:ready' on document (and window) once the shell is in place.
   Opt out of the top bar with <body data-shell="none"> (login page). */
(function () {
  var PG3 = window.PG3 || {};
  var STAGES = PG3.stages || ['Files', 'Checking', 'Analysing', 'Your review', 'Delivered'];
  var ROLES = [
    { id: 'admin',    label: 'Admin',    hint: 'Runs jobs, manages the team and rules' },
    { id: 'analyst',  label: 'Analyst',  hint: 'Runs jobs and answers questions' },
    { id: 'reviewer', label: 'Reviewer', hint: 'Checks and approves other people’s jobs' },
    { id: 'builder',  label: 'Builder',  hint: 'Tivor engineering: answers “Can we build this?”' }
  ];

  /* ---------- small utils ---------- */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function store(k, v) {
    try {
      if (v === undefined) return window.localStorage.getItem(k);
      window.localStorage.setItem(k, v);
    } catch (e) { return null; }
  }
  function qs(name) {
    try { return new URLSearchParams(location.search).get(name); } catch (e) { return null; }
  }
  function page() {
    var p = location.pathname.split('/').pop() || 'index.html';
    return p.toLowerCase();
  }

  /* Apply the demo role before any page code runs on ui:ready. */
  var savedRole = store('pg3.role');
  if (PG3.me && savedRole && ROLES.some(function (r) { return r.id === savedRole; })) {
    PG3.me.role = savedRole;
    if (PG3.people && PG3.people[savedRole]) PG3.me.name = PG3.people[savedRole];
  }

  /* ---------- shell styles (tokens only, monochrome) ---------- */
  var CSS = [
    'body{font-size:16px;line-height:26px;background:var(--surface)}',
    '.pg3-page{max-width:960px;margin:0 auto;padding:40px 24px 96px}',
    '.pg3-page>*+*{margin-top:32px}',
    '.pg3-top{position:sticky;top:0;z-index:60;background:var(--surface);border-bottom:1px solid var(--line)}',
    '.pg3-top__in{max-width:960px;margin:0 auto;height:64px;padding:0 24px;display:flex;align-items:center;gap:8px}',
    '.pg3-logo{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--ink);font:700 18px/1 var(--font-sans);letter-spacing:-.01em;margin-right:16px}',
    '.pg3-logo:hover{text-decoration:none}',
    '.pg3-logo__mark{width:28px;height:28px;display:grid;place-items:center;color:var(--ink)}',
    '.pg3-nav{display:flex;gap:4px;flex:1 1 auto}',
    '.pg3-nav a{padding:8px 12px;border-radius:var(--r-1);text-decoration:none;color:var(--ink-2);font-weight:500;font-size:15px;line-height:20px}',
    '.pg3-nav a:hover{color:var(--ink);background:var(--surface-sunken)}',
    '.pg3-nav a[aria-current="page"]{color:var(--ink);font-weight:700;box-shadow:inset 0 -2px 0 var(--ink);border-radius:0}',
    '.pg3-right{display:flex;align-items:center;gap:8px;margin-left:auto}',
    '.pg3-menubtn{display:none;height:40px;padding:0 14px;border:1px solid var(--line-mid);border-radius:var(--r-1);background:var(--surface);font-weight:600;font-size:15px}',
    '.pg3-avatarbtn{display:flex;align-items:center;gap:8px;height:40px;padding:0 6px 0 4px;border:1px solid transparent;border-radius:var(--r-pill);background:transparent}',
    '.pg3-avatarbtn:hover{border-color:var(--line-mid)}',
    '.pg3-avatarbtn .avatar{width:32px;height:32px;font-size:13px}',
    '.pg3-avatarbtn__role{font-size:13px;color:var(--ink-2);font-weight:500}',
    '.pg3-pop{position:absolute;top:calc(100% + 8px);right:0;z-index:70;width:300px;max-width:calc(100vw - 32px);padding:8px;background:var(--surface);border:1px solid var(--ink);border-radius:var(--r-2);box-shadow:var(--shadow-2)}',
    '.pg3-pop__who{padding:10px 12px 12px;border-bottom:1px solid var(--line);margin-bottom:6px}',
    '.pg3-pop__who b{display:block;font-size:16px}',
    '.pg3-pop__who span{font-size:13px;color:var(--ink-2)}',
    '.pg3-pop__label{padding:8px 12px 4px;font-size:13px;color:var(--ink-muted);font-weight:600}',
    '.pg3-pop__item{display:flex;align-items:flex-start;gap:10px;width:100%;padding:10px 12px;border:0;background:transparent;border-radius:6px;text-align:left;color:var(--ink);text-decoration:none;font-size:15px;line-height:20px}',
    '.pg3-pop__item:hover,.pg3-pop__item:focus-visible{background:var(--surface-sunken);text-decoration:none}',
    '.pg3-pop__item small{display:block;font-size:12px;line-height:16px;color:var(--ink-muted)}',
    '.pg3-pop__radio{flex:none;width:18px;font-family:var(--font-glyph);font-weight:700}',
    '.pg3-pop__sep{height:1px;background:var(--line);margin:6px 0}',
    '.pg3-hostrel{position:relative}',
    '.pg3-mnav{display:none}',
    /* 5-stage bar */
    '.pg3-stages{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin:0;padding:0;list-style:none}',
    '.pg3-stage{min-width:0}',
    '.pg3-stage__bar{display:block;height:6px;border-radius:3px;background:var(--line);border:0}',
    '.pg3-stage--done .pg3-stage__bar{background:var(--ink)}',
    '.pg3-stage--now .pg3-stage__bar{background:repeating-linear-gradient(135deg,var(--ink) 0 3px,var(--line-mid) 3px 6px)}',
    '.pg3-stage__s{display:none}',
    '.pg3-stage__name{display:block;margin-top:8px;font-size:13px;line-height:18px;color:var(--ink-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
    '.pg3-stage--done .pg3-stage__name{color:var(--ink-2)}',
    '.pg3-stage--now .pg3-stage__name{color:var(--ink);font-weight:700}',
    '.pg3-stages--sm .pg3-stage__name{font-size:12px}',
    /* trust label */
    '.pg3-trust{display:inline-flex;align-items:center;gap:8px;font-weight:600;font-size:15px;line-height:20px;color:var(--ink)}',
    '.pg3-trust__i{flex:none;display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;font:700 13px/1 var(--font-glyph)}',
    '.pg3-trust--full .pg3-trust__i{background:var(--action);color:var(--on-action)}',
    '.pg3-trust--single .pg3-trust__i{border:1.5px solid var(--ink)}',
    '.pg3-trust--look .pg3-trust__i{border:2px dashed var(--ink)}',
    '.pg3-trust--unverified .pg3-trust__i{border:2px solid var(--ink);background:var(--fill-strong)}',
    '.pg3-trust--none .pg3-trust__i{border:1.5px solid var(--line-mid);color:var(--ink-muted)}',
    '.pg3-trust--none{color:var(--ink-2);font-weight:500}',
    '.pg3-trustwrap{display:block}',
    '.pg3-trust__why{display:block;margin-top:4px;padding-left:30px;font-size:14px;line-height:22px;color:var(--ink-2);font-weight:400}',
    /* "What we need from you" box */
    '.pg3-needs{border:2px solid var(--ink);border-radius:var(--r-2);padding:24px}',
    '.pg3-needs h2{font-size:20px;line-height:28px}',
    '.pg3-needs__list{margin-top:16px}',
    '.pg3-needs__item{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:14px 0;border-top:1px solid var(--line)}',
    '.pg3-needs__item:first-child{border-top:0;padding-top:0}',
    '.pg3-needs__none{margin-top:8px;color:var(--ink-2)}',
    /* buttons: one big black action */
    '.pg3-big{height:52px;padding:0 28px;font-size:16px;border-radius:8px}',
    '.pg3-link{background:none;border:0;padding:4px 2px;color:var(--ink);text-decoration:underline;text-underline-offset:4px;font-weight:500;font-size:15px;cursor:pointer}',
    '.pg3-link:hover{text-decoration-thickness:2px}',
    '.modal__body{font-size:15px;line-height:24px}',
    '.pg3-x{flex:none;width:36px;height:36px;border:0;background:transparent;border-radius:6px;font:400 22px/1 var(--font-glyph);color:var(--ink)}',
    '.pg3-x:hover{background:var(--surface-sunken)}',
    /* index page bits */
    '.pg3-list{border-top:1px solid var(--line)}',
    '.pg3-list a{display:flex;justify-content:space-between;align-items:center;gap:16px;padding:18px 4px;border-bottom:1px solid var(--line);text-decoration:none;color:var(--ink)}',
    '.pg3-list a:hover{background:var(--surface-2)}',
    '.pg3-list b{display:block;font-size:17px}',
    '.pg3-list b+span{display:block;color:var(--ink-2);font-size:15px}',
    '.pg3-list i{font-style:normal;font-family:var(--font-glyph);color:var(--ink-muted);flex:none}',
    '.pg3-trust__next{display:block;margin-top:4px;padding-left:30px;font-size:14px;line-height:20px;color:var(--ink);font-weight:600}',
    '.pg3-trustwrap--sm{display:inline-block;max-width:240px}',
    '.pg3-trustwrap--sm .pg3-trust__next{font-size:13px;line-height:18px;font-weight:500;color:var(--ink-2)}',
    /* recommendation block (questions, sign-off, playbook actions) */
    '.pg3-rec{border:2px solid var(--ink);border-radius:var(--r-2);padding:24px;background:var(--surface)}',
    '.pg3-rec__eyebrow{font:700 13px/18px var(--font-sans);letter-spacing:.04em;text-transform:uppercase;color:var(--ink-2)}',
    '.pg3-rec__pick{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;margin-top:6px}',
    '.pg3-rec__pick b{font:700 22px/30px var(--font-sans)}',
    '.pg3-str{display:inline-flex;align-items:center;gap:8px;border:1px solid var(--ink);border-radius:var(--r-pill);padding:2px 12px;font-size:14px;line-height:22px;font-weight:600;white-space:nowrap}',
    '.pg3-str__d{font-family:var(--font-glyph);letter-spacing:2px;font-size:12px}',
    '.pg3-rec h3{font:700 15px/22px var(--font-sans);margin-top:20px}',
    '.pg3-rec__why{margin-top:4px;max-width:68ch}',
    '.pg3-proof{list-style:none;margin:8px 0 0;padding:0}',
    '.pg3-proof li{display:grid;grid-template-columns:24px minmax(0,1fr);gap:2px 8px;padding:12px 0;border-top:1px solid var(--line)}',
    '.pg3-proof li:first-child{border-top:0;padding-top:4px}',
    '.pg3-proof__n{font:700 13px/24px var(--font-mono);color:var(--ink-2)}',
    '.pg3-proof__fig{font-weight:600;overflow-wrap:anywhere}',
    '.pg3-proof__where{grid-column:2;color:var(--ink-2);font-size:14px;line-height:22px;overflow-wrap:anywhere}',
    '.pg3-proof__see{grid-column:2;justify-self:start;font-size:14px}',
    '.pg3-rec__ok{margin-top:16px;font-size:14px;line-height:20px;color:var(--ink-2)}',
    '.pg3-rec__ok::before{content:"\\2713\\00a0";font-family:var(--font-glyph);color:var(--ink)}',
    '.pg3-orig{border:1px solid var(--line-mid);border-radius:var(--r-1);background:var(--surface-2);padding:12px 0;font:400 13px/22px var(--font-mono);overflow-x:auto}',
    '.pg3-orig div{padding:2px 14px;white-space:pre-wrap;overflow-wrap:anywhere}',
    '.pg3-orig .pg3-orig__hi{background:var(--action);color:var(--on-action);font-weight:700}',
    '.pg3-orig__t{font:600 14px/20px var(--font-sans);margin-bottom:8px;overflow-wrap:anywhere}',
    '.pg3-switch{display:inline-flex;align-items:center;gap:12px;background:none;border:0;padding:4px 0;font:600 15px/22px var(--font-sans);color:var(--ink);cursor:pointer;text-align:left}',
    '.pg3-switch__t{flex:none;position:relative;width:44px;height:26px;border-radius:13px;border:1.5px solid var(--ink);background:var(--surface)}',
    '.pg3-switch__t::after{content:"";position:absolute;top:3px;left:3px;width:17px;height:17px;border-radius:50%;background:var(--ink);transition:left var(--dur) var(--ease)}',
    '.pg3-switch[aria-checked="true"] .pg3-switch__t{background:var(--action)}',
    '.pg3-switch[aria-checked="true"] .pg3-switch__t::after{left:20px;background:var(--on-action)}',
    '.pg3-switch:focus-visible{outline:2px solid var(--ink);outline-offset:3px;border-radius:4px}',
    '.pg3-switch small{display:block;font-weight:400;font-size:13px;line-height:18px;color:var(--ink-2)}',
    /* v3.1: Heads-up box (1px border: lighter than the 2px needs box), next-step line, kinds, solution rows */
    '.pg3-hu{border:1px solid var(--ink);border-radius:var(--r-2);padding:24px;background:var(--surface)}',
    '.pg3-hu h2{font-size:20px;line-height:28px}',
    '.pg3-hu__sub{margin-top:2px;color:var(--ink-2);font-size:15px;line-height:22px}',
    '.pg3-hu__list{list-style:none;margin:16px 0 0;padding:0}',
    '.pg3-hu__item{padding:16px 0;border-top:1px solid var(--line)}',
    '.pg3-hu__item:first-child{border-top:0;padding-top:0}',
    '.pg3-hu__h{font-weight:700;font-size:16px;line-height:24px;overflow-wrap:anywhere}',
    '.pg3-hu__fc{display:inline-block;margin-right:8px;padding:0 8px;border:1.5px dashed var(--ink);border-radius:var(--r-pill);font:700 12px/20px var(--font-sans);vertical-align:2px}',
    '.pg3-hu__why{margin-top:2px;color:var(--ink-2);font-size:15px;line-height:24px}',
    '.pg3-hu__proof{margin-top:6px;font-size:14px;line-height:22px;color:var(--ink-2);overflow-wrap:anywhere}',
    '.pg3-hu__proof b{color:var(--ink);font-weight:600}',
    '.pg3-hu__acts{display:flex;flex-wrap:wrap;gap:4px 20px;margin-top:8px;align-items:center}',
    '.pg3-hu__next{font-weight:600;color:var(--ink);text-underline-offset:4px}',
    '.pg3-hu__more{margin-top:12px;font-size:14px;color:var(--ink-muted)}',
    '.pg3-next{font-size:14px;line-height:20px;color:var(--ink-2)}',
    '.pg3-next b{color:var(--ink);font-weight:600}',
    '.pg3-kinds{display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;list-style:none}',
    '.pg3-kinds li{border:1px solid var(--line-mid);border-radius:var(--r-pill);padding:0 10px;font-size:13px;line-height:24px;color:var(--ink-2);white-space:nowrap}',
    '.pg3-solst{display:flex;gap:10px;align-items:flex-start;font-size:15px;line-height:22px}',
    '.pg3-solst__g{flex:none;display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;border:1.5px solid var(--ink);font:700 12px/1 var(--font-glyph)}',
    '.pg3-solst--ok .pg3-solst__g{background:var(--action);color:var(--on-action);border-color:var(--action)}',
    '.pg3-solst--wait .pg3-solst__g{border-style:dashed}',
    '.pg3-solst--no .pg3-solst__g{background:var(--fill-strong)}',
    '.pg3-field{display:flex;flex-direction:column;gap:6px;min-width:0}',
    '.pg3-field>label,.pg3-field>.pg3-field__l{font-weight:600;font-size:15px;line-height:22px}',
    '.pg3-field small{color:var(--ink-2);font-size:13px;line-height:18px}',
    '.pg3-field input,.pg3-field textarea{width:100%;min-width:0;border:1px solid var(--line-mid);border-radius:var(--r-1);padding:10px 12px;font:400 16px/24px var(--font-sans);background:var(--surface);color:var(--ink)}',
    '.pg3-field textarea{min-height:76px;resize:vertical}',
    '.pg3-field input:focus-visible,.pg3-field textarea:focus-visible{outline:2px solid var(--ink);outline-offset:2px}',
    '.pg3-field [aria-invalid="true"]{border:2px solid var(--ink)}',
    '.pg3-field__err{font-size:14px;line-height:20px;font-weight:600}',
    '.pg3-field__err:not(:empty)::before{content:"\\2715\\00a0";font-family:var(--font-glyph)}',
    '@media (max-width:720px){',
    '  .pg3-hu{padding:18px}',
    '  .pg3-rec{padding:18px 16px}',
    '  .pg3-trustwrap--sm{max-width:none}',
    '  .pg3-page{padding:28px 16px 80px}',
    '  .pg3-page>*+*{margin-top:24px}',
    '  .pg3-top__in{padding:0 16px;height:56px}',
    '  .pg3-nav{display:none}',
    '  .pg3-menubtn{display:inline-flex;align-items:center}',
    '  .pg3-avatarbtn__role{display:none}',
    '  .pg3-mnav.is-open{display:block;border-top:1px solid var(--line);padding:8px 16px 16px;background:var(--surface)}',
    '  .pg3-mnav a{display:block;padding:14px 4px;font-size:17px;font-weight:500;text-decoration:none;color:var(--ink);border-bottom:1px solid var(--line)}',
    '  .pg3-mnav a[aria-current="page"]{font-weight:700}',
    '  .pg3-mnav a[aria-current="page"]::before{content:"\\2192\\00a0";font-family:var(--font-glyph)}',
    '  .pg3-stage__name{font-size:11px;line-height:16px}',
    '  .pg3-stages{gap:4px}',
    '  .pg3-stage__l{display:none}',
    '  .pg3-stage__s{display:inline}',
    '  .pg3-needs{padding:20px}',
    '  .pg3-needs__item{flex-direction:column;align-items:stretch}',
    '  .pg3-big{width:100%}',
    '}'
  ].join('\n');

  function injectCSS() {
    if (document.getElementById('pg3-shell-css')) return;
    var s = document.createElement('style');
    s.id = 'pg3-shell-css';
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  /* ---------- lookups ---------- */
  function client(id) { return (PG3.clients || []).filter(function (c) { return c.id === id; })[0] || null; }
  function job(id) { return (PG3.jobs || []).filter(function (j) { return j.id === id; })[0] || null; }
  function initials(name) {
    return String(name || '?').split(/\s+/).map(function (w) { return w.charAt(0); }).join('').slice(0, 2).toUpperCase();
  }
  function roleLabel(id) { var r = ROLES.filter(function (x) { return x.id === id; })[0]; return r ? r.label : id; }

  /* ---------- helpers ---------- */
  /* 5-stage bar. Accepts a job object or a stage number (0..4). opts.small for cards. */
  function stages(j, opts) {
    opts = opts || {};
    var n = typeof j === 'number' ? j : (j && typeof j.stage === 'number' ? j.stage : 0);
    var label = 'Progress: stage ' + (n + 1) + ' of 5, ' + STAGES[n];
    var h = '<ol class="pg3-stages' + (opts.small ? ' pg3-stages--sm' : '') + '" aria-label="' + esc(label) + '">';
    STAGES.forEach(function (name, i) {
      var cls = i < n ? 'done' : (i === n ? 'now' : 'todo');
      if (n === 4 && i === 4) cls = 'done';
      var state = cls === 'done' ? 'done' : (cls === 'now' ? 'current stage' : 'not started');
      h += '<li class="pg3-stage pg3-stage--' + cls + '"' + (i === n ? ' aria-current="step"' : '') + '>' +
        '<span class="pg3-stage__bar" aria-hidden="true"></span>' +
        '<span class="pg3-stage__name"><span class="pg3-stage__l">' + esc(name) + '</span><span class="pg3-stage__s">' + esc(name === 'Your review' ? 'Review' : name) + '</span><span class="sr-only"> (' + state + ')</span></span></li>';
    });
    return h + '</ol>';
  }

  /* Trust label. t = 'full'|'single'|'look'|'unverified'|null. opts.why adds the one-line reason. */
  function trust(t, opts) {
    opts = opts || {};
    var d = (PG3.trust || {})[t];
    if (!d) {
      var none = '<span class="pg3-trust pg3-trust--none"><span class="pg3-trust__i" aria-hidden="true">…</span>Not checked yet</span>';
      return opts.why ? '<span class="pg3-trustwrap">' + none + '<span class="pg3-trust__why">We are still checking. No numbers are confirmed yet.</span></span>' : none;
    }
    var chip = '<span class="pg3-trust pg3-trust--' + t + '"><span class="pg3-trust__i" aria-hidden="true">' + d.icon + '</span>' + esc(d.label) + '</span>';
    // "Checked: one source" ALWAYS carries "Send a second version to make it fully checked." (change request B.4)
    var next = d.next ? '<span class="pg3-trust__next">' + esc(d.next) + '</span>' : '';
    if (!opts.why) return next ? '<span class="pg3-trustwrap pg3-trustwrap--sm">' + chip + next + '</span>' : chip;
    return '<span class="pg3-trustwrap">' + chip + '<span class="pg3-trust__why">' + esc(d.why) + '</span>' + next + '</span>';
  }

  /* Plain one-line status for a job card. */
  function status(j) {
    if (!j) return '';
    var name = STAGES[j.stage];
    if (j.stage === 4) return 'Delivered. Ready to open.';
    if (j.needs && j.needs.length) {
      var t = j.needs[0].type;
      var me = (PG3.me || {}).name;
      if (t === 'questions') return j.owner === me ? 'Waiting for your answers' : 'Waiting for answers from ' + j.owner;
      if (t === 'signoff') return j.reviewer === me ? 'Waiting for your approval' : 'Waiting for ' + j.reviewer + ' to approve';
    }
    var s = (j.stage === 1 ? 'Checking files' : name) + '…';
    if (j.etaMin) s += ' about ' + j.etaMin + ' min left';
    return s;
  }

  /* All needs across jobs, tagged with job + client. */
  function myNeeds() {
    var out = [];
    (PG3.jobs || []).forEach(function (j) {
      (j.needs || []).forEach(function (n) { out.push({ need: n, job: j, client: client(j.clientId) }); });
    });
    return out;
  }

  /* Toast */
  var toastHost;
  function toast(msg, opts) {
    opts = opts || {};
    if (!toastHost) {
      toastHost = document.createElement('div');
      toastHost.className = 'toast-host';
      toastHost.setAttribute('role', 'status');
      toastHost.setAttribute('aria-live', 'polite');
      document.body.appendChild(toastHost);
    }
    var t = document.createElement('div');
    t.className = 'toast';
    t.innerHTML = '<span class="toast__g" aria-hidden="true">' + (opts.icon || '✓') + '</span><span>' + esc(msg) + '</span>';
    toastHost.appendChild(t);
    requestAnimationFrame(function () { t.classList.add('is-on'); });
    setTimeout(function () {
      t.classList.remove('is-on');
      setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 250);
    }, opts.ms || 3200);
    return t;
  }

  /* Modal. html = body HTML. opts: {title, actions:[{label, primary, onClick(close)}], wide}
     Any element with [data-close] inside closes it. Returns {el, close}. */
  var openModal = null;
  function modal(html, opts) {
    opts = opts || {};
    if (openModal) openModal.close();
    var lastFocus = document.activeElement;
    var m = document.createElement('div');
    m.className = 'modal' + (opts.wide ? ' modal--wide' : '');
    m.setAttribute('role', 'dialog');
    m.setAttribute('aria-modal', 'true');
    var tid = 'pg3-mt-' + Date.now();
    if (opts.title) m.setAttribute('aria-labelledby', tid); else m.setAttribute('aria-label', 'Dialog');
    var actions = opts.actions || [{ label: 'Close', primary: true }];
    var foot = '<div class="modal__foot">' + actions.map(function (a, i) {
      return '<button type="button" class="btn ' + (a.primary ? 'btn--primary' : 'btn--secondary') + ' btn--lg" data-act="' + i + '">' + esc(a.label) + '</button>';
    }).join('') + '</div>';
    m.innerHTML = '<div class="modal__panel">' +
      '<div class="modal__head"><h2 class="modal__title" id="' + tid + '">' + esc(opts.title || '') + '</h2>' +
      '<button type="button" class="pg3-x" data-close aria-label="Close">×</button></div>' +
      '<div class="modal__body">' + html + '</div>' + foot + '</div>';
    document.body.appendChild(m);
    function close() {
      m.classList.remove('is-open');
      document.removeEventListener('keydown', onKey);
      setTimeout(function () { if (m.parentNode) m.parentNode.removeChild(m); }, 200);
      if (lastFocus && lastFocus.focus) try { lastFocus.focus(); } catch (e) {}
      openModal = null;
    }
    function onKey(e) {
      if (e.key === 'Escape') close();
      if (e.key === 'Tab') {
        var f = m.querySelectorAll('button,a[href],input,select,textarea,[tabindex]:not([tabindex="-1"])');
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    }
    m.addEventListener('click', function (e) {
      if (e.target === m || e.target.closest('[data-close]')) { close(); return; }
      var b = e.target.closest('[data-act]');
      if (b) {
        var a = actions[+b.getAttribute('data-act')];
        if (a && a.onClick) { if (a.onClick(close) !== false) close(); } else close();
      }
    });
    document.addEventListener('keydown', onKey);
    requestAnimationFrame(function () {
      m.classList.add('is-open');
      var target = m.querySelector('.modal__body input, .modal__body textarea, .modal__body select') || m.querySelector('[data-act]');
      if (target) target.focus();
    });
    openModal = { el: m, close: close };
    return openModal;
  }

  /* ---------- recommendations with proof (change request C) ---------- */
  var STRENGTH = {
    strong:   { label: 'Strong recommendation',   dots: '●●●' },
    moderate: { label: 'Moderate recommendation', dots: '●●○' },
    weak:     { label: 'Weak recommendation',     dots: '●○○' }
  };
  function strength(s) {
    var d = STRENGTH[s] || STRENGTH.moderate;
    return '<span class="pg3-str"><span class="pg3-str__d" aria-hidden="true">' + d.dots + '</span>' + d.label + '</span>';
  }
  var proofs = [];
  /* Proof list: each item = exact figure + where it is + "See it in the original". */
  function proofList(items) {
    items = items || [];
    return '<ol class="pg3-proof">' + items.map(function (p, i) {
      var id = proofs.push(p) - 1;
      return '<li><span class="pg3-proof__n" aria-hidden="true">' + (i + 1) + '</span>' +
        '<span class="pg3-proof__fig">' + esc(p.figure) + '</span>' +
        '<span class="pg3-proof__where">' + esc(p.where) + '</span>' +
        '<button type="button" class="pg3-link pg3-proof__see" data-proof="' + id + '">See it in the original<span class="sr-only">: ' + esc(p.figure) + '</span></button></li>';
    }).join('') + '</ol>';
  }
  /* Modal with a mock of the original, the cited figure highlighted. */
  function showOriginal(p) {
    var sn = p.snip || { title: p.where, lines: [p.figure], hi: 0 };
    var body = '<p class="pg3-orig__t">' + esc(sn.title) + '</p><div class="pg3-orig" role="document">' +
      sn.lines.map(function (l, i) {
        return '<div' + (i === sn.hi ? ' class="pg3-orig__hi"' : '') + '>' + (i === sn.hi ? '<span class="sr-only">Highlighted: </span>' : '') + esc(l) + '</div>';
      }).join('') + '</div>' +
      '<p style="margin-top:14px;color:var(--ink-2);font-size:14px;line-height:22px">The highlighted line is the figure we cited: <b style="color:var(--ink)">' + esc(p.figure) + '</b>. ' +
      'A computer program confirmed it at this exact spot before we showed it to you.</p>';
    modal(body, { title: 'In the original: ' + p.where, wide: true });
  }
  /* Full block: Our recommendation · strength · Why · Proof · What would change our mind.
     opts.label = the text of the recommended option. */
  function recBlock(rec, opts) {
    opts = opts || {};
    if (!rec) return '';
    return '<section class="pg3-rec" aria-label="Our recommendation">' +
      '<div class="pg3-rec__eyebrow">Our recommendation</div>' +
      '<div class="pg3-rec__pick"><b>' + esc(opts.label || rec.label || '') + '</b>' + strength(rec.strength) + '</div>' +
      '<h3>Why</h3><p class="pg3-rec__why">' + esc(rec.why) + '</p>' +
      '<h3>Proof</h3>' + proofList(rec.proof) +
      (rec.change ? '<h3>What would change our mind</h3><p class="pg3-rec__why">' + esc(rec.change) + '</p>' : '') +
      '<p class="pg3-rec__ok">Every figure above was found again in the original file by a computer program before we showed it.</p>' +
      '</section>';
  }
  /* One plain line: how many numbers the separate AI check compared against the original. */
  function aiLine(f, checkAll) {
    if (!f) return '';
    if (f.status === 'cannot') return 'Not read yet, so no numbers to check.';
    var a = f.ai;
    if (!a) return 'AI check against the original: not started yet.';
    if (!a.total) return 'No numbers in this file to check.';
    var fmt = function (n) { return Number(n).toLocaleString('en-IN'); };
    if (checkAll && a.checked < a.total) return 'Checking every number: ' + fmt(a.checked) + ' of ' + fmt(a.total) + ' done so far. Slower, but nothing is left out.';
    var s = 'AI checked ' + fmt(a.checked) + ' of ' + fmt(a.total) + ' numbers ' + (a.how || 'against the original');
    if (a.sample && a.checked < a.total) s += ' (' + a.sample + ')';
    s += a.diff ? '. ' + a.diff + ' differences, being settled.' : '. No differences.';
    return s;
  }

  /* ---------- v3.1 helpers: solutions, build checks, heads-up, next steps ---------- */
  var KIND_WORDS = { software: 'Software', ai_assistant: 'AI assistant', automation: 'Automation', hardware: 'Sensor / hardware', sensor: 'Sensor / hardware', connection: 'Connection to your systems', integration: 'Connection to your systems' };
  function kindsText(k) { return (k || []).map(function (x) { return KIND_WORDS[x] || x; }).filter(function (v, i, a) { return a.indexOf(v) === i; }).join(' · '); }
  function kinds(k) {
    var seen = [];
    return '<ul class="pg3-kinds" aria-label="Kinds">' + (k || []).map(function (x) { var w = KIND_WORDS[x] || x; if (seen.indexOf(w) > -1) return ''; seen.push(w); return '<li>' + esc(w) + '</li>'; }).join('') + '</ul>';
  }
  function isBuilder() { var r = (PG3.me || {}).role; return r === 'builder' || r === 'admin'; }
  function buildCheck(id) { return (PG3.buildChecks || []).filter(function (b) { return b.id === id; })[0] || null; }
  function solution(id) { return (PG3.solutions || []).filter(function (s) { return s.id === id; })[0] || null; }
  // C7 #7: two answers only. Tivor supplies and fits its own hardware; there is no partner answer.
  var ANSWER_WORDS = { yes: 'Yes, we can build it', not_now: 'Not now' };
  /* Plain status of one solution (05-UI 6.14). Returns {cls, g, short, text, shown}. */
  function solStatus(s) {
    if (!s) return { cls: 'wait', g: '…', short: '', text: '', shown: '' };
    var bc = buildCheck(s.buildCheck), a = bc && bc.answer;
    var j = job(s.jobId), delivered = j && j.stage === 4;
    switch (s.status) {
      case 'draft': return { cls: 'wait', g: '…', short: 'Being written', text: 'Being written.', shown: 'No. Nothing is shown until Tivor engineering says yes.' };
      case 'tested': return { cls: 'wait', g: '…', short: 'Checked', text: 'Checked. Next, we ask Tivor engineering if we can build it.', shown: 'No. Nothing is shown until Tivor engineering says yes.' };
      case 'waiting_build_check': return { cls: 'wait', g: '…', short: 'Waiting for Tivor engineering',
        text: 'Waiting for Tivor engineering. Asked ' + (bc ? bc.asked : '') + '. Delivery waits until ' + (s.waitUntil || '') + ' at the latest.',
        shown: 'No. It is not shown to the client unless Tivor engineering says yes in time.' };
      case 'confirmed': return { cls: 'ok', g: '✓', short: 'Confirmed by Tivor engineering',
        text: 'Tivor engineering said yes: ' + (a ? a.weeks + ', ' + a.costDisplay + ', ' + a.runningDisplay : '') + '.',
        shown: delivered ? 'Yes.' : 'Yes, once the job is approved.' };
      case 'not_now': return { cls: 'no', g: '✕', short: 'Not now', text: 'Not now: this won’t be shown to the client. Reason: ' + ((a && a.reason) || '') , shown: 'No, never.' };
      case 'shown': return { cls: 'ok', g: '✓', short: 'Shown to the client', text: 'Shown to the client on ' + (s.shownOn || '') + '.', shown: 'Yes.' };
    }
    return { cls: 'wait', g: '…', short: s.status, text: s.status, shown: '' };
  }
  function solStatusHTML(s, long) {
    var st = solStatus(s);
    return '<span class="pg3-solst pg3-solst--' + st.cls + '"><span class="pg3-solst__g" aria-hidden="true">' + st.g + '</span><span>' + esc(long ? st.text : st.short) + '</span></span>';
  }
  /* "Suggested next step" for the signed-in person on one job, or null. */
  function nextFor(j) {
    if (!j || !j.nextStep) return null;
    var me = (PG3.me || {}).name;
    if (j.owner === me) return j.nextStep.owner || null;
    if (j.reviewer === me) return j.nextStep.reviewer || null;
    return null;
  }
  /* Heads-up items for the signed-in person (jobs they run or review), ranked, minus done/snoozed. */
  function hiddenHU() { try { return JSON.parse(store('pg3.hu.hidden') || '[]'); } catch (e) { return []; } }
  function headsUpFor(jobId) {
    var me = (PG3.me || {}).name, gone = hiddenHU();
    return (PG3.headsUp || []).filter(function (h) {
      var j = job(h.jobId);
      if (!j || gone.indexOf(h.id) > -1) return false;
      if (jobId && h.jobId !== jobId) return false;
      if (h.kind === 'radar' && PG3.rules && PG3.rules.radar === 'off') return false;
      // Every item must carry a number (in the headline), a why, a proof and a next step. Otherwise it is not drawn.
      if (!/\d/.test(h.headline) || !h.why || !h.proof || !h.next) return false;
      return j.owner === me || j.reviewer === me;
    }).sort(function (a, b) { return a.rank - b.rank; });
  }
  function proofBtn(p, label) {
    var id = proofs.push(p) - 1;
    return '<button type="button" class="pg3-link" data-proof="' + id + '">' + esc(label || 'Open') + '<span class="sr-only">: ' + esc(p.figure) + '</span></button>';
  }
  var HU_MAX = 3;   // noise budget: never more than 3 on a screen, never "Show more"
  /* The Heads-up box. Returns '' when there is nothing (never an empty box). */
  function headsUpBox(items, opts) {
    opts = opts || {};
    if (!items || !items.length) return '';
    var shown = items.slice(0, HU_MAX), rest = items.length - shown.length;
    return '<section class="pg3-hu" aria-labelledby="pg3-hu-t" data-hu>' +
      '<h2 id="pg3-hu-t">Heads-up</h2><p class="pg3-hu__sub">Things worth a look that nobody asked about. Each one has its number and proof.</p>' +
      '<ul class="pg3-hu__list">' + shown.map(function (h) {
        return '<li class="pg3-hu__item" data-hu-id="' + esc(h.id) + '">' +
          '<p class="pg3-hu__h">' + (h.isForecast ? '<span class="pg3-hu__fc">Forecast</span>' : '') + esc(h.headline) + '</p>' +
          '<p class="pg3-hu__why">' + esc(h.why) + '</p>' +
          '<p class="pg3-hu__proof">Proof: <b>' + esc(h.proof.figure) + '</b> · ' + esc(h.proof.where) + ' · ' + proofBtn(h.proof, 'Open') + '</p>' +
          '<div class="pg3-hu__acts"><a class="pg3-hu__next" href="' + esc(h.next.href) + '">' + esc(h.next.text) + ' →</a>' +
            (h.isForecast && h.assumptions ? '<button type="button" class="pg3-link" data-hu-assume="' + esc(h.id) + '">See the assumptions</button>' : '') +
            (h.followupId ? '<button type="button" class="pg3-link" data-hu-done="' + esc(h.id) + '">Done</button><button type="button" class="pg3-link" data-hu-snooze="' + esc(h.id) + '">Snooze 7 days</button>' : '') +
          '</div></li>';
      }).join('') + '</ul>' +
      (rest > 0 ? '<p class="pg3-hu__more">We show at most 3 here. ' + rest + ' more ' + (rest === 1 ? 'is' : 'are') + ' on ' + (rest === 1 ? 'its job page' : 'their job pages') + '.</p>' : '') +
      '</section>';
  }
  function hideHU(id) { var g = hiddenHU(); if (g.indexOf(id) < 0) g.push(id); store('pg3.hu.hidden', JSON.stringify(g)); }
  function huById(id) { return (PG3.headsUp || []).filter(function (h) { return h.id === id; })[0]; }
  /* Done / Snooze ask for an optional one-line note, then remove the row at once. */
  function huAction(id, kind, onDone) {
    var h = huById(id); if (!h) return;
    modal('<p style="margin-bottom:12px">' + esc(h.headline) + '</p><div class="pg3-field"><label for="pg3-hu-note">Note (optional, one line)</label><input id="pg3-hu-note" maxlength="140" placeholder="' + (kind === 'done' ? 'e.g. Meera confirmed two buyers agreed' : 'e.g. Waiting for the bank statement') + '"></div>',
      { title: kind === 'done' ? 'Mark as done' : 'Snooze for 7 days', actions: [{ label: 'Cancel' }, { label: kind === 'done' ? 'Mark done' : 'Snooze', primary: true, onClick: function () {
        hideHU(id);
        if (h.followupId) store('pg3.fu.' + h.followupId, kind === 'done' ? 'done' : 'snoozed');
        toast(kind === 'done' ? 'Marked done. It is in the activity log.' : 'Snoozed for 7 days. It is in the activity log.');
        if (onDone) onDone();
      } }] });
  }
  function wireHeadsUp(root, onChange) {
    root.addEventListener('click', function (e) {
      var b;
      if ((b = e.target.closest('[data-hu-done]'))) { huAction(b.getAttribute('data-hu-done'), 'done', onChange); return; }
      if ((b = e.target.closest('[data-hu-snooze]'))) { huAction(b.getAttribute('data-hu-snooze'), 'snooze', onChange); return; }
      if ((b = e.target.closest('[data-hu-assume]'))) {
        var h = huById(b.getAttribute('data-hu-assume'));
        if (h) modal('<p>This is a forecast, not a checked number. It rests on these assumptions:</p><ul style="margin:10px 0 0;padding-left:20px">' + h.assumptions.map(function (a) { return '<li>' + esc(a) + '</li>'; }).join('') + '</ul>', { title: 'What the forecast assumes' });
      }
    });
  }

  /* ---------- top bar ---------- */
  var HOME_PAGES = ['home.html', 'job.html', 'questions.html', 'signoff.html', 'dashboard-editor.html', 'solution.html', 'opportunities.html'];
  function links(role) {
    // Builders (Tivor engineering) don't start jobs: they get "Build checks" instead of "New job".
    if (role === 'builder') return [
      { href: 'home.html', label: 'Home', match: HOME_PAGES },
      { href: 'build-check.html', label: 'Build checks', match: ['build-check.html'] },
      { href: 'settings.html', label: 'Settings', match: ['settings.html'] }
    ];
    return [
      { href: 'home.html', label: 'Home', match: HOME_PAGES.concat(['build-check.html']) },
      { href: 'new-job.html', label: 'New job', match: ['new-job.html'] },
      { href: 'settings.html', label: 'Settings', match: ['settings.html'] }
    ];
  }

  function buildTopbar() {
    var cur = page();
    var me = PG3.me || { name: 'You', role: 'admin' };
    var navHTML = links(me.role).map(function (l) {
      return '<a href="' + l.href + '"' + (l.match.indexOf(cur) > -1 ? ' aria-current="page"' : '') + '>' + l.label + '</a>';
    }).join('');

    var header = document.createElement('header');
    header.className = 'pg3-top';
    header.innerHTML =
      '<div class="pg3-top__in">' +
        '<a class="pg3-logo" href="home.html" aria-label="Tivor home"><span class="pg3-logo__mark" aria-hidden="true"><svg viewBox="280 292 466 440" width="22" height="21" aria-hidden="true" focusable="false"><g fill="currentColor"><polygon points="296,357 393,302 503,364 406,420"/><polygon points="290,368 508,491 508,596 290,473"/><polygon points="405,548 508,606 508,720 405,662"/><polygon points="414,423 632,302 736,362 516,484"/><polygon points="518,488 621,430 621,666 518,722"/><polygon points="630,433 736,371 736,474 630,535"/></g></svg></span>Tivor</a>' +
        '<nav class="pg3-nav" aria-label="Main">' + navHTML + '</nav>' +
        '<div class="pg3-right">' +
          '<button type="button" class="pg3-menubtn" aria-expanded="false" aria-controls="pg3-mnav">Menu</button>' +
          '<div class="pg3-hostrel">' +
            '<button type="button" class="pg3-avatarbtn" aria-haspopup="true" aria-expanded="false" aria-label="Your account: ' + esc(me.name) + ', ' + esc(roleLabel(me.role)) + '">' +
              '<span class="avatar" aria-hidden="true">' + esc(initials(me.name)) + '</span>' +
              '<span class="pg3-avatarbtn__role" aria-hidden="true">' + esc(roleLabel(me.role)) + '</span>' +
            '</button>' +
            '<div class="pg3-pop" hidden role="menu" aria-label="Account">' +
              '<div class="pg3-pop__who"><b>' + esc(me.name) + '</b><span>Signed in as ' + esc(roleLabel(me.role)) + '</span></div>' +
              '<div class="pg3-pop__label" id="pg3-rl">View the demo as</div>' +
              ROLES.map(function (r) {
                var on = r.id === me.role;
                return '<button type="button" class="pg3-pop__item" role="menuitemradio" aria-checked="' + on + '" data-role="' + r.id + '">' +
                  '<span class="pg3-pop__radio" aria-hidden="true">' + (on ? '●' : '○') + '</span>' +
                  '<span>' + r.label + (PG3.people && PG3.people[r.id] ? ' (' + esc(PG3.people[r.id]) + ')' : '') + '<small>' + r.hint + '</small></span></button>';
              }).join('') +
              '<div class="pg3-pop__sep"></div>' +
              '<a class="pg3-pop__item" role="menuitem" href="settings.html"><span class="pg3-pop__radio" aria-hidden="true"></span>Your AI helpers</a>' +
              '<a class="pg3-pop__item" role="menuitem" href="login.html"><span class="pg3-pop__radio" aria-hidden="true"></span>Sign out</a>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>' +
      '<nav class="pg3-mnav" id="pg3-mnav" aria-label="Main (mobile)">' + navHTML + '</nav>';

    document.body.insertBefore(header, document.body.firstChild);

    // skip link
    var main = document.querySelector('main');
    if (main) {
      if (!main.id) main.id = 'main';
      if (!main.hasAttribute('tabindex')) main.setAttribute('tabindex', '-1');
      var skip = document.createElement('a');
      skip.className = 'skip-link';
      skip.href = '#' + main.id;
      skip.textContent = 'Skip to content';
      document.body.insertBefore(skip, header);
    }

    var avBtn = header.querySelector('.pg3-avatarbtn');
    var pop = header.querySelector('.pg3-pop');
    var mBtn = header.querySelector('.pg3-menubtn');
    var mNav = header.querySelector('.pg3-mnav');

    function setPop(open) {
      pop.hidden = !open;
      avBtn.setAttribute('aria-expanded', String(open));
      if (open) { var f = pop.querySelector('[aria-checked="true"]') || pop.querySelector('.pg3-pop__item'); if (f) f.focus(); }
    }
    function setMNav(open) {
      mNav.classList.toggle('is-open', open);
      mBtn.setAttribute('aria-expanded', String(open));
      mBtn.textContent = open ? 'Close' : 'Menu';
    }
    avBtn.addEventListener('click', function (e) { e.stopPropagation(); setMNav(false); setPop(pop.hidden); });
    mBtn.addEventListener('click', function (e) { e.stopPropagation(); setPop(false); setMNav(!mNav.classList.contains('is-open')); });
    document.addEventListener('click', function (e) {
      if (!pop.hidden && !pop.contains(e.target)) setPop(false);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') {
        if (!pop.hidden) { setPop(false); avBtn.focus(); }
        if (mNav.classList.contains('is-open')) { setMNav(false); mBtn.focus(); }
      }
    });
    pop.addEventListener('click', function (e) {
      var b = e.target.closest('[data-role]');
      if (!b) return;
      var r = b.getAttribute('data-role');
      store('pg3.role', r);
      if (PG3.me) PG3.me.role = r;
      setPop(false);
      toast('Now viewing the demo as ' + (PG3.people && PG3.people[r] ? PG3.people[r] + ', ' : '') + roleLabel(r) + '.');
      setTimeout(function () { location.reload(); }, 700);
    });
  }

  /* ---------- generic wiring: every button does something ---------- */
  function wireDefaults() {
    document.addEventListener('click', function (e) {
      var pf = e.target.closest('[data-proof]');
      if (pf) { e.preventDefault(); var it = proofs[+pf.getAttribute('data-proof')]; if (it) showOriginal(it); return; }
      var t = e.target.closest('[data-toast]');
      if (t) {
        if (t.tagName === 'A' && (t.getAttribute('href') || '#') === '#') e.preventDefault();
        toast(t.getAttribute('data-toast'));
      }
    });
  }

  /* ---------- boot ---------- */
  var UI3 = {
    stages: stages, trust: trust, toast: toast, modal: modal,
    status: status, myNeeds: myNeeds, client: client, job: job,
    recBlock: recBlock, proofList: proofList, strength: strength, showOriginal: showOriginal, aiLine: aiLine,
    kinds: kinds, kindsText: kindsText, solStatus: solStatus, solStatusHTML: solStatusHTML, solution: solution, buildCheck: buildCheck,
    nextFor: nextFor, headsUpFor: headsUpFor, headsUpBox: headsUpBox, wireHeadsUp: wireHeadsUp, proofBtn: proofBtn,
    isBuilder: isBuilder, ANSWER_WORDS: ANSWER_WORDS, store: store,
    esc: esc, qs: qs, initials: initials, roleLabel: roleLabel,
    STAGES: STAGES, ROLES: ROLES, ready: false
  };
  window.UI3 = UI3;

  function boot() {
    injectCSS();
    if (document.body.getAttribute('data-shell') !== 'none') buildTopbar();
    wireDefaults();
    UI3.ready = true;
    var ev;
    try { ev = new CustomEvent('ui:ready', { detail: { UI3: UI3, PG3: PG3 } }); }
    catch (e) { ev = document.createEvent('CustomEvent'); ev.initCustomEvent('ui:ready', false, false, { UI3: UI3, PG3: PG3 }); }
    document.dispatchEvent(ev);
    try { window.dispatchEvent(new CustomEvent('ui:ready', { detail: { UI3: UI3, PG3: PG3 } })); } catch (e) {}
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
