// Shell and router: top bar (Home · New job · Settings only, U3), avatar menu, footer "Do this in chat",
// session idle warning, theme, and the client-side routes of 05 §6.

import { h, mount, logo, modal, toast } from "@tivor/ui-kit";
import { api, MOCK, resetCsrf, setSignedOutHandler } from "./api/client";
import { paths } from "./api/paths";
import { normalizeMe, type Me, type MeRaw, type Role } from "./api/types";
import { copy } from "./copy.en";

export type Ctx = {
  main: HTMLElement;
  params: Record<string, string>;
  me: Me | null;
  query: URLSearchParams;
  hash: string;
  setTitle: (t: string) => void;
  setChatWords: (words: string) => void;
  navigate: (to: string) => void;
};
export type Cleanup = () => void;
export type PageFn = (ctx: Ctx) => Promise<Cleanup | void> | Cleanup | void;

type Route = { pattern: RegExp; keys: string[]; shell: "full" | "none"; nav: "home" | "new" | "settings" | null; load: () => Promise<PageFn> };

const routes: Route[] = [
  { pattern: /^\/login\/?$/, keys: [], shell: "none", nav: null, load: () => import("./pages/login").then((m) => m.login) },
  { pattern: /^\/u\/([^/]+)\/?$/, keys: ["token"], shell: "none", nav: null, load: () => import("./pages/upload").then((m) => m.upload) },
  { pattern: /^\/signoff\/([^/]+)\/?$/, keys: ["token"], shell: "full", nav: "home", load: () => import("./pages/signoff-link").then((m) => m.signoffLink) },
  { pattern: /^\/$/, keys: [], shell: "full", nav: "home", load: () => import("./pages/home").then((m) => m.home) },
  { pattern: /^\/new\/?$/, keys: [], shell: "full", nav: "new", load: () => import("./pages/new-job").then((m) => m.newJob) },
  { pattern: /^\/jobs\/([^/]+)\/questions\/?$/, keys: ["id"], shell: "full", nav: "home", load: () => import("./pages/questions").then((m) => m.questions) },
  { pattern: /^\/jobs\/([^/]+)\/playbook\/?$/, keys: ["id"], shell: "full", nav: "home", load: () => import("./pages/playbook-edit").then((m) => m.playbookEdit) },
  { pattern: /^\/jobs\/([^/]+)\/progress\/?$/, keys: ["id"], shell: "full", nav: "home", load: () => import("./pages/progress").then((m) => m.progress) },
  { pattern: /^\/jobs\/([^/]+)\/signoff\/?$/, keys: ["id"], shell: "full", nav: "home", load: () => import("./pages/signoff").then((m) => m.signoff) },
  { pattern: /^\/jobs\/([^/]+)\/?$/, keys: ["id"], shell: "full", nav: "home", load: () => import("./pages/job").then((m) => m.job) },
  { pattern: /^\/settings\/?$/, keys: [], shell: "full", nav: "settings", load: () => import("./pages/settings").then((m) => m.settings) },
  { pattern: /^\/build-checks\/?$/, keys: [], shell: "full", nav: null, load: () => import("./pages/build-check").then((m) => m.buildChecks) },
  { pattern: /^\/build-checks\/([^/]+)\/?$/, keys: ["id"], shell: "full", nav: null, load: () => import("./pages/build-check").then((m) => m.buildCheckCard) },
  { pattern: /^\/solutions\/([^/]+)\/?$/, keys: ["id"], shell: "full", nav: "home", load: () => import("./pages/solution").then((m) => m.solution) },
  { pattern: /^\/opportunities\/?$/, keys: [], shell: "full", nav: null, load: () => import("./pages/opportunities").then((m) => m.opportunities) },
  // Developer tools (synthetic data only; no sign-in; not part of 05 §6): src/dev/
  { pattern: /^\/dev\/?$/, keys: [], shell: "none", nav: null, load: () => import("./dev/index").then((m) => m.devIndex) },
  { pattern: /^\/dev\/pipeline\/?$/, keys: [], shell: "none", nav: null, load: () => import("./dev/pipeline").then((m) => m.pipeline) },
  { pattern: /^\/dev\/pipeline\/([^/]+)\/?$/, keys: ["id"], shell: "none", nav: null, load: () => import("./dev/pipeline").then((m) => m.pipeline) },
  { pattern: /^\/dev\/demo\/?$/, keys: [], shell: "none", nav: null, load: () => import("./dev/demo").then((m) => m.demo) },
];

let me: Me | null = null;
let shellAbort = new AbortController();
let cleanup: Cleanup | null = null;
let chatWords = copy.shell.chatWords.home;
/** A message for the Sign in page (for example after an idle sign-out). Kept in memory only. */
export let signInNotice: string | null = null;
/** Unsent text (problem statement, notes), kept in memory across a sign-in in the same tab (05 §6.0.4). */
export const kept: Record<string, string> = {};

/* ---------------------------------------------------------------- theme (a UI preference only) */

export function applyTheme(t: string | null): void {
  const root = document.documentElement;
  if (t === "light" || t === "dark") root.setAttribute("data-theme", t);
  else root.removeAttribute("data-theme");
}
function savedTheme(): string | null {
  try { return localStorage.getItem("tivor.theme"); } catch { return null; }
}
function saveTheme(t: string): void {
  try { localStorage.setItem("tivor.theme", t); } catch { /* private mode */ }
}

/* ---------------------------------------------------------------- top bar */

function initials(name: string): string {
  return name.split(/\s+/).map((w) => w.charAt(0)).join("").slice(0, 2).toUpperCase();
}

function topBar(nav: Route["nav"]): HTMLElement {
  const links: [Route["nav"], string, string][] = [["home", "/", copy.shell.home], ["new", "/new", copy.shell.newJob], ["settings", "/settings", copy.shell.settings]];
  const navLinks = () => links.map(([id, href, label]) => h("a", { href, "aria-current": id === nav ? "page" : null }, label));
  const role: Role = me?.viewAs ?? "analyst";
  const roleWord = copy.shell.roles[role] ?? role;

  const pop = h("div", { class: "pg3-pop", hidden: true, role: "menu", "aria-label": copy.shell.account(me?.name ?? "", roleWord) });
  const avBtn = h("button", { type: "button", class: "pg3-avatarbtn", "aria-haspopup": "true", "aria-expanded": "false", "aria-label": copy.shell.account(me?.name ?? "", roleWord) },
    h("span", { class: "avatar", "aria-hidden": "true" }, initials(me?.name ?? "?")),
    h("span", { class: "pg3-avatarbtn__role", "aria-hidden": "true" }, roleWord));
  const mBtn = h("button", { type: "button", class: "pg3-menubtn", "aria-expanded": "false", "aria-controls": "pg3-mnav" }, copy.shell.menu);
  const mNav = h("nav", { class: "pg3-mnav", id: "pg3-mnav", "aria-label": copy.shell.navLabelMobile }, ...navLinks());

  pop.append(h("div", { class: "pg3-pop__who" }, h("b", {}, me?.name ?? ""), h("span", {}, copy.shell.signedInAs(roleWord))));
  if (me && me.roles.length > 1) {
    pop.append(h("div", { class: "pg3-pop__label" }, copy.shell.viewAs));
    for (const r of me.roles) {
      const on = r === me.viewAs;
      pop.append(h("button", {
        type: "button", class: "pg3-pop__item", role: "menuitemradio", "aria-checked": String(on),
        onclick: () => {
          if (!me) return;
          me.viewAs = r;
          try { localStorage.setItem("tivor.viewAs", r); } catch { /* ignore */ }
          void render();
        },
      }, h("span", { class: "pg3-pop__radio", "aria-hidden": "true" }, on ? "●" : "○"),
        h("span", {}, copy.shell.roles[r] ?? r, h("small", {}, copy.shell.roleHints[r] ?? ""))));
    }
  }
  const theme = savedTheme();
  pop.append(h("div", { class: "pg3-pop__sep" }), h("div", { class: "pg3-pop__label" }, copy.shell.theme));
  for (const [val, label] of [["light", copy.shell.themeLight], ["dark", copy.shell.themeDark], ["auto", copy.shell.themeAuto]] as const) {
    const on = (theme ?? "auto") === val;
    pop.append(h("button", {
      type: "button", class: "pg3-pop__item", role: "menuitemradio", "aria-checked": String(on),
      onclick: () => { saveTheme(val); applyTheme(val); setPop(false); void render(); },
    }, h("span", { class: "pg3-pop__radio", "aria-hidden": "true" }, on ? "●" : "○"), label));
  }
  pop.append(
    h("div", { class: "pg3-pop__sep" }),
    ...(me && me.roles.some((r) => r === "builder" || r === "admin") ? [
      h("a", { class: "pg3-pop__item", role: "menuitem", href: "/build-checks" }, h("span", { class: "pg3-pop__radio", "aria-hidden": "true" }), copy.links.buildChecks),
      h("a", { class: "pg3-pop__item", role: "menuitem", href: "/opportunities" }, h("span", { class: "pg3-pop__radio", "aria-hidden": "true" }), copy.links.opportunities)] : []),
    h("a", { class: "pg3-pop__item", role: "menuitem", href: "/settings#helpers" }, h("span", { class: "pg3-pop__radio", "aria-hidden": "true" }), copy.shell.yourAi),
    h("button", { type: "button", class: "pg3-pop__item", role: "menuitem", onclick: () => void signOut() }, h("span", { class: "pg3-pop__radio", "aria-hidden": "true" }), copy.shell.signOut),
  );

  function setPop(open: boolean): void {
    pop.hidden = !open;
    avBtn.setAttribute("aria-expanded", String(open));
    if (open) (pop.querySelector<HTMLElement>("[aria-checked='true']") ?? pop.querySelector<HTMLElement>(".pg3-pop__item"))?.focus();
  }
  function setMNav(open: boolean): void {
    mNav.classList.toggle("is-open", open);
    mBtn.setAttribute("aria-expanded", String(open));
    mBtn.textContent = open ? copy.shell.menuClose : copy.shell.menu;
  }
  avBtn.addEventListener("click", (e) => { e.stopPropagation(); setMNav(false); setPop(pop.hidden); });
  mBtn.addEventListener("click", (e) => { e.stopPropagation(); setPop(false); setMNav(!mNav.classList.contains("is-open")); });
  const signal = shellAbort.signal;
  document.addEventListener("click", (e) => { if (!pop.hidden && !pop.contains(e.target as Node)) setPop(false); }, { signal });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!pop.hidden) { setPop(false); avBtn.focus(); }
    if (mNav.classList.contains("is-open")) { setMNav(false); mBtn.focus(); }
  }, { signal });

  return h("header", { class: "pg3-top" },
    h("div", { class: "pg3-top__in" },
      h("a", { class: "pg3-logo", href: "/", "aria-label": copy.shell.logoLabel }, h("span", { class: "pg3-logo__mark" }, logo(22)), copy.product),
      h("nav", { class: "pg3-nav", "aria-label": copy.shell.navLabel }, ...navLinks()),
      h("div", { class: "pg3-right" }, mBtn, h("div", { class: "pg3-hostrel" }, avBtn, pop))),
    mNav);
}

/* ---------------------------------------------------------------- footer: "Do this in chat" (UI-09) */

function footer(): HTMLElement {
  return h("footer", { class: "pg3-foot" },
    h("button", { type: "button", class: "pg3-link", onclick: () => openChatModal() }, copy.shell.chatLink));
}

export function openChatModal(): void {
  const words = chatWords;
  const conn = me?.ai ?? {};
  const actions = [
    { label: copy.shell.chatCopy, primary: true, onClick: async () => { try { await navigator.clipboard.writeText(words); toast(copy.shell.chatCopied); } catch { /* shown in the box */ } } },
    ...(conn.claude?.status === "connected" ? [{ label: copy.shell.chatOpenClaude, onClick: () => { window.open("https://claude.ai/new", "_blank", "noopener"); } }] : []),
    ...(conn.chatgpt?.status === "connected" ? [{ label: copy.shell.chatOpenChatGpt, onClick: () => { window.open("https://chatgpt.com/", "_blank", "noopener"); } }] : []),
  ];
  modal({ title: copy.shell.chatTitle, closeLabel: copy.shell.close, body: [h("p", {}, copy.shell.chatBody), h("p", {}, h("b", {}, words))], actions });
}

/* ---------------------------------------------------------------- session */

async function signOut(): Promise<void> {
  try { await api.post(paths.logout()); } catch { /* signed out anyway */ }
  me = null;
  resetCsrf();
  navigate("/login");
}

let idleTimer: ReturnType<typeof setTimeout> | null = null;
let warnTimer: ReturnType<typeof setTimeout> | null = null;
const IDLE_MS = 30 * 60 * 1000;
const WARN_MS = 28 * 60 * 1000;

function armIdle(): void {
  if (idleTimer) clearTimeout(idleTimer);
  if (warnTimer) clearTimeout(warnTimer);
  if (!me) return;
  warnTimer = setTimeout(() => {
    modal({
      title: copy.shell.stillThereTitle, closeLabel: copy.shell.close, body: [h("p", {}, copy.shell.stillThereBody)],
      actions: [{ label: copy.shell.stayIn, primary: true, onClick: async () => { try { await api.get(paths.me()); } catch { /* handled by 401 */ } armIdle(); } }],
    });
  }, WARN_MS);
  idleTimer = setTimeout(() => {
    signInNotice = copy.errors.signedOut;
    me = null;
    navigate("/login");
  }, IDLE_MS);
}

let presenceTimer: ReturnType<typeof setInterval> | null = null;
function startPresence(): void {
  if (presenceTimer || MOCK) return;
  // A person looking at the page is the signal (03 §7.2): say so at once, again on coming back to the tab, then every
  // minute while it stays in view. A covered or background tab says nothing.
  const beat = () => { if (me && document.visibilityState === "visible") api.post(paths.presence(), {}).catch(() => undefined); };
  beat();
  document.addEventListener("visibilitychange", beat);
  presenceTimer = setInterval(beat, 60000);
}

/* ---------------------------------------------------------------- router */

export function navigate(to: string, replace = false): void {
  if (replace) history.replaceState(null, "", to);
  else history.pushState(null, "", to);
  void render();
}

function match(pathname: string): { route: Route; params: Record<string, string> } | null {
  for (const route of routes) {
    const m = route.pattern.exec(pathname);
    if (m) {
      const params: Record<string, string> = {};
      route.keys.forEach((k, i) => { params[k] = decodeURIComponent(m[i + 1]); });
      return { route, params };
    }
  }
  return null;
}

let renderSeq = 0;

export async function render(): Promise<void> {
  const seq = ++renderSeq;
  shellAbort.abort();
  shellAbort = new AbortController();
  cleanup?.();
  cleanup = null;
  const root = document.getElementById("app")!;
  const found = match(location.pathname);
  const main = h("main", { id: "main", tabindex: "-1" });

  if (found?.route.shell === "full" && !me) {
    try {
      me = normalizeMe(await api.get<MeRaw>(paths.me()));
      try {
        const v = localStorage.getItem("tivor.viewAs") as Role | null;
        if (v && me.roles.includes(v)) me.viewAs = v;
      } catch { /* ignore */ }
    } catch {
      // 401 already sent us to /login; any other failure shows the error state below.
      if (seq !== renderSeq) return;
      if (!me && location.pathname !== "/login") {
        mount(root, h("main", { id: "main", class: "pg3-page" }, h("div", { class: "pg3-state", role: "alert" }, h("p", {}, copy.errors.network))));
        return;
      }
    }
  }
  if (seq !== renderSeq) return;

  chatWords = copy.shell.chatWords.home;
  const parts: Node[] = [];
  if (MOCK) parts.push(h("div", { class: "pg3-sample", role: "note" }, copy.shell.sample));
  if (found?.route.shell === "full") {
    parts.unshift(h("a", { class: "skip-link", href: "#main" }, copy.shell.skip));
    parts.push(topBar(found.route.nav));
  }
  parts.push(main);
  if (found?.route.shell === "full") parts.push(footer());
  mount(root, ...parts);

  const ctx: Ctx = {
    main, me, params: found?.params ?? {}, query: new URLSearchParams(location.search), hash: location.hash.slice(1),
    setTitle: (t) => { document.title = copy.title(t); },
    setChatWords: (w) => { chatWords = w; },
    navigate: (to) => navigate(to),
  };

  if (!found) {
    ctx.setTitle(copy.states.notFoundTitle);
    main.className = "pg3-page";
    mount(main, h("div", { class: "pg3-state" }, h("h1", {}, copy.states.notFoundTitle), h("p", {}, copy.states.notFoundBody), h("p", {}, h("a", { href: "/" }, copy.errors.backHome))));
    return;
  }
  const page = await found.route.load();
  if (seq !== renderSeq) return;
  const done = await page(ctx);
  if (seq !== renderSeq) { if (typeof done === "function") done(); return; }
  cleanup = typeof done === "function" ? done : null;
  if (found.route.shell === "full") { armIdle(); startPresence(); }
}

export function setMe(next: Me | null): void { me = next; }
export function takeSignInNotice(): string | null { const n = signInNotice; signInNotice = null; return n; }

export function start(): void {
  applyTheme(savedTheme());
  setSignedOutHandler(() => {
    signInNotice = copy.errors.signedOut;
    me = null;
    resetCsrf();
    if (location.pathname !== "/login") navigate("/login");
  });
  window.addEventListener("popstate", () => void render());
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = (e.target as HTMLElement).closest("a");
    if (!a || a.target || a.hasAttribute("download")) return;
    const href = a.getAttribute("href");
    if (!href || !href.startsWith("/") || href.startsWith("//") || href.startsWith("/api/")) return;
    e.preventDefault();
    const url = new URL(href, location.origin);
    if (url.pathname === location.pathname && url.search === location.search && url.hash) {
      history.pushState(null, "", href);
      window.dispatchEvent(new HashChangeEvent("hashchange"));
      return;
    }
    navigate(href);
  });
  for (const ev of ["click", "keydown"]) document.addEventListener(ev, () => { if (me) armIdle(); }, { passive: true });
  void render();
}
