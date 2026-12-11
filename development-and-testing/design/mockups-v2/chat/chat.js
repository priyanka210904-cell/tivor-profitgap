/* Tivor chat mockups: shared host frames + conversation engine (window.CHAT).
 * Both hosts are first-class: every page renders the same flow inside a neutral
 * "Claude (your subscription)" frame AND a "ChatGPT (your subscription)" frame,
 * each with that host's own mechanics (doc 74 §1, §7). No logos, no brand styling.
 *
 * CHAT.page({ key, title, lede, doc, web:{href,label}, facts:{claude:[],chatgpt:[]},
 *             suggest:[...], say:{ 'text': fn(c) }, script: fn(c) })
 * c (one per frame): h (host), surface, root, id(x), $(s), $$(s), user(t), ai(o), note(t),
 *   confirm(o) -> panel, panel(o) -> html, on(act, fn), link(url, o), browser(o), toast(t), after(fn), refuse(o)
 */
(function () {
  'use strict';
  var W = window, D = document;
  function P() { return W.PG2; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function store(k, v) { try { if (v === undefined) return W.localStorage.getItem(k); W.localStorage.setItem(k, v); } catch (e) { return null; } }

  var PAGES = [
    ['index', 'Overview'], ['start-job', 'Start a job'], ['pick-up-task', 'Pick up a task'], ['gate', 'Gate + disagreement'],
    ['questions', 'Questions'], ['explore', 'Explore + reconcile'], ['signoff-handoff', 'Sign-off hand-off'], ['team', 'Team + admin']
  ];

  var HOSTS = {
    claude: {
      k: 'claude', name: 'Claude', other: 'chatgpt', otherName: 'ChatGPT', letter: 'C', label: 'Claude (your subscription)',
      surfaces: [['web', 'Web / Desktop'], ['mobile', 'iOS / Android'], ['cli', 'Claude Code (text)']],
      app: 'Tivor · custom connector',
      appNote: 'A Team owner added the connector once; you connected your own account [Verified C7]. No publishing step: the server’s live tool list is used.',
      invoke: 'Connector on for this chat'
    },
    chatgpt: {
      k: 'chatgpt', name: 'ChatGPT', other: 'claude', otherName: 'Claude', letter: 'G', label: 'ChatGPT (your subscription)',
      surfaces: [['web', 'Web (Business)'], ['mobile', 'Mobile (unconfirmed)'], ['cli', 'Codex (text)']],
      app: 'Tivor · workspace plugin',
      appNote: 'An admin published the plugin to the workspace; ChatGPT uses it automatically when relevant, or by @Tivor [Verified O4, O5]. Write tools need a Business or Enterprise workspace [Verified O4].',
      invoke: '@Tivor'
    }
  };

  var SURF_FACTS = {
    claude: {
      web: [['v', 'Panels render inline and fullscreen; in fullscreen your message box stays visible [Verified C10].'], ['v', 'Custom connectors always show an “Open external link” check before leaving the chat [Verified C11].'], ['a', 'Model-hidden commit tools (visibility “app”) are in the standard; Claude does not document enforcing them. Pilot test T1.']],
      mobile: [['v', 'Claude iOS and Android render the same panels in a native WebView, on all plans [Verified C6, C10].'], ['v', 'Add the connector on web or desktop first; then it appears on mobile [Verified C6].'], ['d', 'Upload and sign-off links open your phone’s browser; the files or password never pass through Claude.']],
      cli: [['v', 'Claude Code shows no panels. It does show elicitation forms that you fill in, not the model [Verified C13].'], ['v', 'Output warns at 10k tokens and stops at 25k; our tools cap at 20k [Verified C13].'], ['d', 'Below, each panel is shown as the text Claude Code would print, with the panel kept for reference.']]
    },
    chatgpt: {
      web: [['v', 'ChatGPT implements MCP Apps; panels render inline, fullscreen (message box floats over) and picture-in-picture [Verified O1, O2].'], ['v', 'Result _meta reaches only the panel, never the model, so the one-time commit nonce stays out of the model [Verified O2].'], ['v', 'Write actions ask you to confirm by default; you can remember per tool for this conversation [Verified O6].']],
      mobile: [['a', 'Unconfirmed: OpenAI’s FAQ says custom apps are web-only; its newer plugins article mentions mobile. Pilot test T7.'], ['d', 'Every flow also works with links alone, so nothing is lost if panels do not render here.']],
      cli: [['v', 'Codex shows no panels; it supports elicitation forms and URL mode [Verified O7].'], ['v', 'Per-tool approval_mode (auto, prompt, writes, approve) is set in the workspace config [Verified O7].'], ['d', 'Below, each panel is shown as the text Codex would print, with the panel kept for reference.']]
    }
  };

  var LINK_TOOLS = /^(pg_upload_link_create|pg_file_view_link|pg_open_in_web|pg_account_link|pg_audit_export_link)/;
  function toolClass(n) {
    if (/_prepare\b/.test(n)) return 'P';
    if (LINK_TOOLS.test(n)) return 'L';
    if (/^(pg_submit_|pg_task_claim|pg_task_heartbeat|pg_task_release|pg_checklist_draft)/.test(n)) return 'W';
    return 'R';
  }
  var CLS_TEXT = { R: 'read', W: 'work submit', P: 'prepare (changes nothing)', H: 'human commit, hidden from the model', L: 'secure link' };
  function toolChip(t) {
    var o = typeof t === 'string' ? { n: t } : t;
    var name = o.n.split(' ')[0], cls = o.cls || toolClass(name);
    return '<span class="cx-tool' + (cls === 'H' ? ' cx-tool--h' : '') + (o.refused ? ' cx-tool--refused' : '') + '" title="' + esc(CLS_TEXT[cls]) + '"><b>' + cls + '</b>' + esc(o.n) + (o.refused ? ' · REFUSED' : '') + '</span>';
  }

  /* ------------------------------------------------------------------ frame context */
  var seq = 0;
  function Ctx(cfg, hostKey, stage) {
    var c = this;
    c.cfg = cfg; c.h = HOSTS[hostKey]; c.acts = {}; c.always = {}; c.chain = Promise.resolve(); c.live = false; c.confirms = {};
    c.surface = store('pgchat.surf.' + hostKey) || 'web';
    var me = P().user(P().me.id);
    c.me = me;
    var f = D.createElement('section');
    f.className = 'cx-frame'; f.setAttribute('data-host', hostKey); f.setAttribute('aria-label', c.h.label);
    c.root = f;
    stage.appendChild(f);
    c.render();
  }
  Ctx.prototype.id = function (x) { return 'cx-' + this.h.k + '-' + x; };
  Ctx.prototype.$ = function (s) { return this.root.querySelector(s); };
  Ctx.prototype.$$ = function (s) { return Array.prototype.slice.call(this.root.querySelectorAll(s)); };
  Ctx.prototype.on = function (a, fn) { this.acts[a] = fn; };
  Ctx.prototype.toast = function (t, k) { if (W.UI) W.UI.toast(t, k); };
  Ctx.prototype.isCli = function () { return this.surface === 'cli'; };

  Ctx.prototype.render = function () {
    var c = this, h = c.h, f = c.root, me = c.me, ai = me.ai[h.k];
    c.acts = {}; c.confirms = {}; c.chain = Promise.resolve(); c.live = false;
    f.setAttribute('data-surface', c.surface);
    var plan = h.k === 'claude' ? (ai.plan ? 'Claude ' + ai.plan + ' plan' : 'plan not set') : 'ChatGPT ' + (ai.plan || 'Business') + ' workspace (write tools need Business or Enterprise)';
    var status = ai.status === 'connected' ? 'connected' : ai.status === 'expired' ? 'expired: reconnect' : 'not connected';
    var surf = h.surfaces.map(function (s) { return '<button type="button" data-surf="' + s[0] + '" aria-pressed="' + (s[0] === c.surface) + '">' + esc(s[1]) + '</button>'; }).join('');
    var facts = (SURF_FACTS[h.k][c.surface] || []).concat((c.cfg.facts && c.cfg.facts[h.k]) || []);
    var tag = { v: ['Verified', ''], a: ['Assumption', ' cx-tagv--a'], d: ['Derived', ' cx-tagv--d'] };
    f.innerHTML =
      '<div class="cx-frame__bar"><div class="cx-frame__id"><span class="cx-frame__letter" aria-hidden="true">' + h.letter + '</span><div style="min-width:0"><div class="cx-frame__name">' + esc(h.label) + '</div>' +
      '<div class="cx-frame__sub">' + esc(me.name) + ' · ' + esc(me.role) + ' · ' + esc(plan) + '</div></div></div>' +
      '<div class="cx-surf" role="group" aria-label="' + esc(h.name) + ' surface">' + surf + '</div></div>' +
      '<div class="cx-frame__conn"><span><b>' + esc(h.app) + '</b> · ' + esc(status) + (ai.sessions ? ' · ' + ai.sessions + ' session' + (ai.sessions > 1 ? 's' : '') : '') + ' · server sees vendor tag <span class="mono">' + h.k + '</span></span>' +
      '<button type="button" class="btn btn--ghost" data-facts aria-expanded="false" aria-controls="' + c.id('facts') + '">How ' + esc(h.name) + ' handles this page</button>' +
      (h.k === 'chatgpt' && c.surface === 'web' ? '<button type="button" class="btn btn--ghost" data-sidebar-app>Sidebar: Tivor app</button>' : '') + '</div>' +
      '<div class="cx-facts" id="' + c.id('facts') + '" hidden><p class="pn-muted" style="margin-bottom:6px">' + esc(h.appNote) + '</p><ul>' +
      facts.map(function (x) { var t = tag[x[0]] || tag.d; return '<li><span class="cx-tagv' + t[1] + '">' + t[0] + '</span><span>' + esc(x[1]) + '</span></li>'; }).join('') + '</ul></div>' +
      (h.k === 'chatgpt' && c.surface === 'mobile' ? '<div class="alert alert--caution cx-banner"><div class="alert__body"><span class="alert__title">Unconfirmed surface (pilot test T7)</span><p>OpenAI’s pages disagree on whether custom apps render on ChatGPT mobile. If they do, you see the panels below. If not, every step still works through the secure links.</p></div></div>' : '') +
      (c.surface === 'cli' ? '<div class="alert alert--note cx-banner"><div class="alert__body"><span class="alert__title">Text-only client: ' + (h.k === 'claude' ? 'Claude Code' : 'Codex') + '</span><p>No panels. Reads come back as text, decisions are elicitation forms that you fill in (never the model), and links open in your browser.</p></div></div>' : '') +
      '<div class="cx-log" role="log" aria-live="polite" aria-label="' + esc(h.name) + ' conversation"></div>' +
      '<div class="cx-sugg" aria-label="Try saying"></div>' +
      '<form class="cx-comp" autocomplete="off"><span class="cx-comp__tool" title="' + esc(h.invoke) + '">' + (h.k === 'chatgpt' ? '@Tivor' : 'Tivor ✓') + '</span><input type="text" aria-label="Message ' + esc(h.name) + '" placeholder="Message ' + esc(h.name) + '"><button type="submit" class="btn btn--primary btn--sm">Send</button></form>';
    c.log = c.$('.cx-log');
    c.drawSugg(c.cfg.suggest || []);
    c.cfg.script(c);
    c.live = true;
  };

  Ctx.prototype.drawSugg = function (list) {
    var s = this.$('.cx-sugg'); if (!s) return;
    s.innerHTML = list.map(function (t) { return '<button type="button" data-sugg="' + esc(t) + '">' + esc(t) + '</button>'; }).join('');
  };

  /* append with a short "typing" beat once the page is live */
  Ctx.prototype.push = function (el, typing) {
    var c = this;
    if (!c.live) { c.log.appendChild(el); return c.chain; }
    c.chain = c.chain.then(function () {
      var t;
      if (typing) { t = D.createElement('div'); t.className = 'cx-msg'; t.innerHTML = '<span class="cx-av" aria-hidden="true">' + c.h.letter + '</span><span class="cx-typing" aria-label="' + esc(c.h.name) + ' is replying"><i></i><i></i><i></i></span>'; c.log.appendChild(t); }
      return wait(typing ? 420 : 60).then(function () { if (t) t.remove(); c.log.appendChild(el); try { el.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (e) { } });
    });
    return c.chain;
  };
  Ctx.prototype.after = function (fn) { var c = this; c.chain = c.chain.then(function () { return fn(c); }); return c.chain; };

  Ctx.prototype.user = function (t) {
    var el = D.createElement('div'); el.className = 'cx-msg cx-msg--user';
    el.innerHTML = '<div class="cx-bubble">' + esc(t) + '</div>';
    return this.push(el, false);
  };
  Ctx.prototype.note = function (t) {
    var el = D.createElement('div'); el.className = 'cx-note'; el.innerHTML = t;
    return this.push(el, false);
  };

  /* o: {text, tools[], approve:'pg_x_prepare', panel:html, after:html} */
  Ctx.prototype.ai = function (o) {
    var c = this; if (typeof o === 'string') o = { text: o };
    var el = D.createElement('div'); el.className = 'cx-msg';
    var inner = '';
    if (o.tools && o.tools.length) inner += '<div class="cx-tools">' + o.tools.map(toolChip).join('') + '</div>';
    if (o.text) inner += '<div class="cx-text">' + o.text + '</div>';
    var gated = '';
    if (o.panel) gated += o.panel;
    if (o.after) gated += '<div class="cx-text">' + o.after + '</div>';
    if (o.approve) {
      var auto = c.always[o.approve];
      inner += c.approvalHtml(o.approve, auto);
      inner += '<div class="cx-gated" ' + (auto ? '' : 'hidden') + ' style="display:flex;flex-direction:column;gap:10px">' + gated + '</div>';
    } else inner += gated;
    el.innerHTML = '<span class="cx-av" aria-hidden="true">' + c.h.letter + '</span><div class="cx-ai">' + inner + '</div>';
    if (o.approve) el.__approve = o;
    return c.push(el, true);
  };
  Ctx.prototype.refuse = function (o) {
    return this.ai({ tools: [{ n: o.tool, refused: true }], text: '<div class="alert alert--block"><div class="alert__body"><span class="alert__title">REFUSED by the server: ' + esc(o.title) + '</span><p>' + o.text + '</p><p class="pn-muted">Audit row written: ' + esc(o.audit || 'outcome refused') + '.</p></div></div>' + (o.after ? '<p style="margin-top:8px">' + o.after + '</p>' : '') });
  };

  Ctx.prototype.approvalHtml = function (tool, auto) {
    var c = this, h = c.h;
    if (auto) return '<div class="cx-approve is-done"><span class="cx-approve__t">✓ ' + esc(tool) + ': ' + (h.k === 'claude' ? 'always allowed (you chose this earlier)' : 'remembered for this conversation') + '</span></div>';
    var t, s, btns;
    if (c.surface === 'cli' && h.k === 'claude') {
      t = 'Claude Code: allow Tivor tool “' + tool + '”?';
      s = 'Prepare tools are set to ask in your workspace. This only prepares; nothing changes yet.';
      btns = '<button type="button" class="btn btn--secondary btn--sm" data-approval="deny">No</button><button type="button" class="btn btn--secondary btn--sm" data-approval="always">Yes, don’t ask again</button><button type="button" class="btn btn--primary btn--sm" data-approval="once">Yes</button>';
    } else if (c.surface === 'cli') {
      t = 'Codex approval (approval_mode = prompt): run “' + tool + '”?';
      s = 'Set for prepare tools in the workspace config [Verified O7]. This only prepares; nothing changes yet.';
      btns = '<button type="button" class="btn btn--secondary btn--sm" data-approval="deny">Decline</button><button type="button" class="btn btn--primary btn--sm" data-approval="once">Approve</button>';
    } else if (h.k === 'claude') {
      t = 'Claude wants to use Tivor › ' + tool;
      s = 'Your Team owner set prepare tools to “Needs approval” [Verified C7]. This only prepares a confirm card; nothing changes yet.';
      btns = '<button type="button" class="btn btn--secondary btn--sm" data-approval="deny">Deny</button><button type="button" class="btn btn--secondary btn--sm" data-approval="always">Always allow</button><button type="button" class="btn btn--primary btn--sm" data-approval="once">Allow once</button>';
    } else {
      t = 'Confirm: Tivor wants to run ' + tool;
      s = 'ChatGPT asks before write actions by default [Verified O6]. This only prepares a confirm card; nothing changes yet.';
      btns = '<label class="check small" style="margin-right:auto"><input type="checkbox" data-remember> Remember for this conversation</label><button type="button" class="btn btn--secondary btn--sm" data-approval="deny">Deny</button><button type="button" class="btn btn--primary btn--sm" data-approval="once">Confirm</button>';
    }
    return '<div class="cx-approve" role="group" aria-label="Host approval"><span class="cx-approve__t">' + esc(t) + '</span><span class="cx-approve__s">' + esc(s) + '</span><div class="btn-row">' + btns + '</div></div>';
  };

  /* ------------------------------------------------------------------ panels */
  /* o: {id:'P3', name, body, foot?, web:{href,label}, expand:bool, direct:bool, text:'cli text', cls} */
  Ctx.prototype.panel = function (o) {
    var c = this, pid = c.id('pn' + (++seq));
    var head = '<div class="pn__head"><span class="pn__app"><i aria-hidden="true">PG</i>Tivor</span><span class="pn__id">' + esc(o.id) + ' · ' + esc(o.name) + '</span><span class="pn__sp"></span>' +
      (o.direct ? '<span class="pn__direct" title="The panel fetched these rows from Tivor directly; they did not pass through the model or the AI company">Rows loaded from Tivor, not via the chat</span>' : '') +
      (o.expand ? '<button type="button" class="btn btn--secondary btn--sm" data-fs aria-expanded="false">Expand</button>' : '') + '</div>';
    var fsbar = '<div class="pn__fsbar"><span class="cx-frame__letter" aria-hidden="true" style="width:24px;height:24px;font-size:11px">' + c.h.letter + '</span><b>' + esc(c.h.name) + '</b><span class="pn-muted">fullscreen · ' + esc(o.id + ' ' + o.name) + '</span><span class="pn__sp" style="flex:1"></span><button type="button" class="btn btn--secondary btn--sm" data-fs-close>Close fullscreen</button></div>';
    var comp = '<form class="pn__fscomp" data-fscomp><span class="cx-comp__tool">' + (c.h.k === 'chatgpt' ? '@Tivor' : 'Tivor ✓') + '</span><input class="input" type="text" aria-label="Message ' + esc(c.h.name) + ' from fullscreen" placeholder="' + (c.h.k === 'claude' ? 'Message box stays visible in Claude fullscreen' : 'Message box floats over the panel in ChatGPT fullscreen') + '"><button class="btn btn--primary btn--sm" type="submit">Send</button></form>';
    var foot = '<div class="pn__foot"><span>' + (o.foot || 'Shown in a sandboxed panel; buttons call Tivor directly.') + '</span>' + (o.web ? '<a href="' + esc(o.web.href) + '">Same screen in the web app: ' + esc(o.web.label) + ' ↗</a>' : '') + '</div>';
    var html = '<div class="pn' + (o.cls ? ' ' + o.cls : '') + '" id="' + pid + '" data-host="' + c.h.k + '" data-pid="' + esc(o.id) + '">' + fsbar + head + '<div class="pn__body">' + o.body + '</div>' + foot + comp + '</div>';
    if (c.isCli() && o.id !== 'P17') {
      return '<pre class="pn-pre">' + esc(o.text || ('[' + o.id + ' ' + o.name + ' would show here; text summary only]')) + '</pre>' +
        '<details><summary class="pn-muted" style="cursor:pointer">Panel version (shown in ' + (c.h.k === 'claude' ? 'Claude web, desktop and mobile' : 'ChatGPT web') + '; kept here so the flow can continue)</summary><div style="margin-top:8px">' + html + '</div></details>';
    }
    return html;
  };

  /* P17 confirm card. o: {key, title, changes[], effects, commit:'pg_x', expires, onConfirm(c), onCancel(c)} */
  Ctx.prototype.confirm = function (o) {
    var c = this, key = o.key || ('k' + (++seq));
    c.confirms[key] = o;
    var intent = 'I-' + (4400 + seq) + '-' + c.h.k.slice(0, 2).toUpperCase();
    o.intent = intent;
    var cli = c.isCli();
    var body = '<div class="pn-who">' + (cli ? 'Elicitation form from Tivor. You fill this in; the model cannot.' : 'Requested in this chat by the AI: check it matches what you asked.') + '</div>' +
      '<p class="pn-q" style="margin-top:10px">' + esc(o.title) + '</p>' +
      (o.changes ? '<ul class="pn-change" style="margin-top:6px">' + o.changes.map(function (x) { return '<li>' + x + '</li>'; }).join('') + '</ul>' : '') +
      (o.effects ? '<p class="pn-muted" style="margin-top:8px">' + o.effects + '</p>' : '') +
      (o.extra || '') +
      '<p class="pn-muted" style="margin-top:8px">Intent <span class="mono">' + intent + '</span> · expires in 10 min · commits with <span class="mono">' + esc(o.commit) + '</span> (hidden from the model; only this click can call it)</p>' +
      '<div class="pn-actions" data-confirm-row="' + esc(key) + '"><button type="button" class="btn btn--primary" data-confirm="' + esc(key) + '">' + (cli ? 'Accept' : 'Confirm') + '</button><button type="button" class="btn btn--secondary" data-cancel="' + esc(key) + '">' + (cli ? 'Decline' : 'Cancel') + '</button></div>';
    var html = c.panel({ id: 'P17', name: cli ? 'Confirm (elicitation form)' : 'Confirm', body: body, cls: 'pn--confirm', foot: 'Inline card: 2 actions only.' });
    return html;
  };

  /* ------------------------------------------------------------------ links and the user's browser */
  Ctx.prototype.link = function (url, o) {
    var c = this; o = o || {};
    var go = function () { if (o.then) o.then(c); };
    if (c.isCli()) {
      if (c.h.k === 'chatgpt') { c.dialog('Codex: open this URL? (elicitation, URL mode)', url, 'Codex shows the link and asks before opening your browser [Verified O7].', go); }
      else { c.toast('Claude Code printed the link; you opened it in your browser.', 'info'); setTimeout(go, 300); }
      return;
    }
    if (c.h.k === 'claude') {
      c.dialog('Open external link', url, (c.surface === 'mobile' ? 'Opens in your phone’s browser. ' : '') + 'Claude always asks this for custom connectors, so you see our domain before you leave the chat [Verified C11].', go);
    } else {
      c.toast('ChatGPT opened ' + url.replace(/^https:\/\//, '').split('/')[0] + ' in a new tab (openExternal).', 'info');
      setTimeout(go, 350);
    }
  };
  Ctx.prototype.dialog = function (title, url, note, ok) {
    var c = this, d = D.createElement('div');
    d.className = 'cx-dialog'; d.setAttribute('role', 'dialog'); d.setAttribute('aria-modal', 'true'); d.setAttribute('aria-label', title);
    d.innerHTML = '<div class="cx-dialog__box"><span class="pn-muted">' + esc(c.h.name) + '</span><h3>' + esc(title) + '</h3><div class="cx-dialog__url">' + esc(url) + '</div><p class="pn-muted">' + esc(note) + '</p><div class="pn-actions" style="justify-content:flex-end"><button type="button" class="btn btn--secondary" data-x="no">Cancel</button><button type="button" class="btn btn--primary" data-x="yes">Open link</button></div></div>';
    var prev = D.activeElement;
    function close(yes) { d.remove(); D.removeEventListener('keydown', key, true); if (prev && prev.focus) try { prev.focus(); } catch (e) { } if (yes) ok(); }
    function key(e) { if (e.key === 'Escape') { e.stopPropagation(); close(false); } }
    d.addEventListener('click', function (e) { var b = e.target.closest('[data-x]'); if (b) close(b.getAttribute('data-x') === 'yes'); else if (e.target === d) close(false); });
    D.addEventListener('keydown', key, true);
    D.body.appendChild(d);
    setTimeout(function () { d.querySelector('[data-x="yes"]').focus(); }, 30);
  };
  /* o: {url, title, body, mount(el, close)} : a page on OUR domain in the person's own browser, outside the chat */
  Ctx.prototype.browser = function (o) {
    var c = this, d = D.createElement('div');
    d.className = 'cx-browser'; d.setAttribute('role', 'dialog'); d.setAttribute('aria-modal', 'true'); d.setAttribute('aria-label', o.title);
    d.innerHTML = '<div class="cx-browser__win"><div class="cx-browser__bar"><span aria-hidden="true" class="mono small">◀ ▶</span><span class="cx-browser__url" title="' + esc(o.url) + '">🔒 ' + esc(o.url) + '</span><button type="button" class="btn btn--secondary btn--sm" data-bclose>Close tab</button></div>' +
      '<div class="cx-browser__note">Your browser, on Tivor’s own domain. Not inside ' + esc(c.h.name) + ': what you type here never reaches the AI or the AI company.</div><div class="cx-browser__body">' + o.body + '</div></div>';
    var prev = D.activeElement;
    function close() { d.remove(); D.removeEventListener('keydown', key, true); D.body.classList.remove('cx-fs-on'); if (prev && prev.focus) try { prev.focus(); } catch (e) { } if (o.onClose) o.onClose(c); }
    function key(e) { if (e.key === 'Escape') { e.stopPropagation(); close(); } }
    d.addEventListener('click', function (e) { if (e.target.closest('[data-bclose]')) close(); });
    D.addEventListener('keydown', key, true);
    D.body.appendChild(d); D.body.classList.add('cx-fs-on');
    if (o.mount) o.mount(d.querySelector('.cx-browser__body'), close);
    setTimeout(function () { var f = d.querySelector('.cx-browser__body input, .cx-browser__body button, [data-bclose]'); if (f) f.focus(); }, 40);
    return d;
  };

  /* ------------------------------------------------------------------ events (delegated per frame) */
  function bind(c) {
    var f = c.root;
    f.addEventListener('click', function (e) {
      var t = e.target, b;
      if ((b = t.closest('[data-surf]'))) { c.surface = b.getAttribute('data-surf'); store('pgchat.surf.' + c.h.k, c.surface); c.render(); return; }
      if ((b = t.closest('[data-facts]'))) { var fx = c.$('.cx-facts'); fx.hidden = !fx.hidden; b.setAttribute('aria-expanded', String(!fx.hidden)); return; }
      if (t.closest('[data-sidebar-app]')) { sidebarApp(c); return; }
      if ((b = t.closest('[data-sugg]'))) { say(c, b.getAttribute('data-sugg')); return; }
      if ((b = t.closest('[data-approval]'))) { approval(c, b); return; }
      if ((b = t.closest('[data-fs]'))) { fs(c, b.closest('.pn'), true); return; }
      if ((b = t.closest('[data-fs-close]'))) { fs(c, b.closest('.pn'), false); return; }
      if ((b = t.closest('[data-confirm]'))) { commit(c, b.getAttribute('data-confirm'), true, b); return; }
      if ((b = t.closest('[data-cancel]'))) { commit(c, b.getAttribute('data-cancel'), false, b); return; }
      if ((b = t.closest('[data-act]'))) {
        var a = b.getAttribute('data-act');
        if (b.getAttribute('aria-disabled') === 'true') { c.toast(b.getAttribute('data-why') || 'Not available yet.', 'fail'); return; }
        if (c.acts[a]) { e.preventDefault(); c.acts[a](b, e); }
      }
    });
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var inp = e.target.querySelector('input'); var v = inp.value.trim(); if (!v) return; inp.value = '';
      var p = e.target.closest('.pn'); if (p && p.classList.contains('is-fs')) fs(c, p, false);
      say(c, v);
    });
    f.addEventListener('change', function (e) { var b = e.target.closest('[data-chg]'); if (b && c.acts[b.getAttribute('data-chg')]) c.acts[b.getAttribute('data-chg')](b, e); });
    f.addEventListener('input', function (e) { var b = e.target.closest('[data-inp]'); if (b && c.acts[b.getAttribute('data-inp')]) c.acts[b.getAttribute('data-inp')](b, e); });
    f.addEventListener('keydown', function (e) { var p; if (e.key === 'Escape' && (p = e.target.closest('.pn.is-fs'))) fs(c, p, false); });
  }
  function say(c, text) {
    c.user(text);
    var map = c.cfg.say || {}, k = text.toLowerCase(), hit = null;
    Object.keys(map).forEach(function (key) { if (!hit && k.indexOf(key.toLowerCase()) > -1) hit = map[key]; });
    if (hit) hit(c, text);
    else c.ai({ text: '<p>This mockup scripts its replies. Use the buttons in the panels, or one of the suggestions under the conversation.</p>' });
  }
  function approval(c, b) {
    var box = b.closest('.cx-approve'), msg = b.closest('.cx-msg'), o = msg.__approve, v = b.getAttribute('data-approval');
    var rem = box.querySelector('[data-remember]');
    if (v === 'deny') {
      box.classList.add('is-done'); box.innerHTML = '<span class="cx-approve__t">✕ Denied by you. Nothing was prepared.</span>';
      c.ai({ text: '<p>Okay, I did not prepare it. Nothing changed.</p>' });
      return;
    }
    if (v === 'always' || (rem && rem.checked)) c.always[o.approve] = true;
    box.classList.add('is-done');
    box.innerHTML = '<span class="cx-approve__t">✓ ' + esc(o.approve) + ': ' + (v === 'always' ? 'always allowed' : rem && rem.checked ? 'allowed, remembered for this conversation' : 'allowed once') + '</span>';
    var g = msg.querySelector('.cx-gated'); if (g) { g.hidden = false; var p = g.querySelector('button, input'); if (p) p.focus(); }
  }
  function fs(c, pn, on) {
    if (!pn) return;
    // a panel inside a closed <details> (text-only clients) opens first
    pn.classList.toggle('is-fs', on);
    D.body.classList.toggle('cx-fs-on', !!D.querySelector('.pn.is-fs'));
    var b = pn.querySelector('[data-fs]'); if (b) b.setAttribute('aria-expanded', String(on));
    if (on) { var x = pn.querySelector('[data-fs-close]'); if (x) x.focus(); }
    else { if (b) b.focus(); }
  }
  function commit(c, key, yes, btn) {
    var o = c.confirms[key]; if (!o) return;
    var row = btn.closest('[data-confirm-row]');
    var pn = btn.closest('.pn');
    if (!yes) {
      row.outerHTML = '<div class="pn-done" role="status">✕ Cancelled by you. Intent <span class="mono">' + o.intent + '</span> expired unused; nothing changed.</div>';
      if (o.onCancel) o.onCancel(c); else c.ai({ text: '<p>Cancelled. Nothing changed.</p>' });
      return;
    }
    var when = '16:' + String(10 + (seq % 40)).padStart(2, '0');
    row.outerHTML = '<div class="pn-done" role="status">✓ Confirmed by you at ' + when + '. The panel called <span class="mono">' + esc(o.commit) + '</span> with intent <span class="mono">' + o.intent + '</span> and its one-time nonce. Logged as “prepared by AI session → confirmed by your click”.' + (o.signoffNote === false ? '' : ' It will appear on the sign-off list as “decided in chat”.') + '</div>';
    if (pn) pn.querySelector('.pn__head').insertAdjacentHTML('beforeend', W.UI ? W.UI.chip('done', 'Committed', { sm: true }) : '');
    c.after(function () { return wait(150); });
    c.push(Object.assign(D.createElement('div'), { className: 'cx-tools', innerHTML: toolChip({ n: o.commit, cls: 'H' }) + '<span class="pn-muted" style="align-self:center">called by the panel after your click, not by the model</span>' }), false);
    if (o.onConfirm) o.onConfirm(c);
  }
  function sidebarApp(c) {
    var html = c.panel({ id: 'P1', name: 'Job board (from the ChatGPT sidebar)', expand: true, direct: true, web: { href: '../home.html', label: 'home.html' }, body: jobBoard(), foot: 'ChatGPT sidebar app opens Tivor fullscreen [Verified O1].' });
    c.ai({ tools: ['pg_home'], text: '<p>Opened Tivor from the sidebar.</p>', panel: html });
    c.after(function () { var p = c.log.lastElementChild && c.log.lastElementChild.querySelector('.pn'); if (p) fs(c, p, true); });
  }
  function jobBoard() {
    var pg = P(), U = W.UI;
    return '<div class="table-wrap"><table class="table table--dense"><thead><tr><th>Job</th><th>Client</th><th>Pipeline</th><th>Confidence</th></tr></thead><tbody>' +
      pg.jobs.map(function (j) { return '<tr><td class="mono nowrap">' + j.id + '</td><td>' + esc(pg.client(j.clientId).name) + '</td><td style="min-width:200px">' + webLinks(U.stepper(j)) + '</td><td>' + U.confidence(j.confidence) + '</td></tr>'; }).join('') + '</tbody></table></div>';
  }
  function webLinks(html) { return String(html).replace(/href="(job|gate|questions|explore|signoff|home|team)\.html/g, 'href="../$1.html'); }

  /* ------------------------------------------------------------------ page shell */
  function top(cfg) {
    var t = D.createElement('header'); t.className = 'cx-top';
    t.innerHTML = '<a class="cx-top__brand" href="index.html"><span class="cx-top__mark" aria-hidden="true">PG</span><span>Tivor in chat</span></a>' +
      '<nav class="cx-top__nav" aria-label="Chat mockup pages">' + PAGES.map(function (p) { return '<a href="' + p[0] + '.html"' + (p[0] === cfg.key ? ' aria-current="page"' : '') + '>' + esc(p[1]) + '</a>'; }).join('') + '</nav>' +
      '<a class="cx-top__web" href="../index.html">Web app mockups ↗</a>';
    D.body.insertBefore(t, D.body.firstChild);
  }
  function viewSeg(cur) {
    var o = [['both', 'Both, side by side', 'cx-view-both'], ['claude', 'Claude', ''], ['chatgpt', 'ChatGPT', '']];
    return '<div class="seg" role="radiogroup" aria-label="Which chat app to show">' + o.map(function (x) {
      return '<label class="' + x[2] + '"><input type="radio" name="cx-view" value="' + x[0] + '"' + (x[0] === cur ? ' checked' : '') + '><span>' + x[1] + '</span></label>';
    }).join('') + '</div>';
  }

  var CHAT = W.CHAT = {
    esc: esc, hosts: HOSTS, toolChip: toolChip, jobBoard: jobBoard, webLinks: webLinks, wait: wait,
    page: function (cfg) {
      function go() {
        D.body.classList.add('cx');
        top(cfg);
        var main = D.getElementById('cx-main');
        var q = (W.UI && W.UI.param('host')) || null;
        var wide = W.matchMedia('(min-width: 1100px)').matches;
        var view = q || store('pgchat.view') || 'both';
        if (view === 'both' && !wide) view = store('pgchat.lastHost') || 'claude';
        main.innerHTML = '<div class="cx-head"><div><div class="eyebrow">Chat interface · ' + esc(cfg.doc || 'doc 74') + '</div><h1>' + esc(cfg.title) + '</h1><p class="lede">' + cfg.lede + '</p></div>' +
          '<div class="cx-head__ctl">' + viewSeg(view) + '<div class="cx-equal"><span><b>Both apps are first-class:</b> same tools, same panels, same gates.</span>' + (cfg.web ? '<a href="' + esc(cfg.web.href) + '">Same flow in the web app: ' + esc(cfg.web.label) + ' ↗</a>' : '') + '</div></div></div>' +
          '<div class="cx-stage" data-view="' + view + '"></div>';
        var stage = main.querySelector('.cx-stage');
        CHAT.frames = ['claude', 'chatgpt'].map(function (k) { var c = new Ctx(cfg, k, stage); bind(c); return c; });
        main.querySelector('.seg').addEventListener('change', function (e) {
          var v = e.target.value; stage.setAttribute('data-view', v);
          if (v === 'both') store('pgchat.view', 'both'); else { store('pgchat.view', v); store('pgchat.lastHost', v); }
        });
        D.addEventListener('keydown', function (e) { if (e.key === 'Escape') { var p = D.querySelector('.pn.is-fs'); if (p) { p.classList.remove('is-fs'); D.body.classList.remove('cx-fs-on'); } } });
      }
      if (W.UI && W.UI.ready) go(); else D.addEventListener('ui:ready', go);
    }
  };
})();
