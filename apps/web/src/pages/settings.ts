// Settings (05 §6.7; development-and-testing/design/mockups-v3/settings.html): tabs My AI helper, Team (admin), Clients,
// Rules (admin; others read-only), Activity log (admin; others see their own), Outside sources (admin; change request
// 2026-11-22 B1-B4, add-on C-10 §7). Arrow keys move between tabs.

import { sourcesEditor, type Source } from "../sources";
import { h, mount, modal, toast, busy, bigButton, quiet, formatDate, formatTime } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { paths } from "../api/paths";
import type { ActivityRow, AiStatus, AiTest, AiWork, Client, Page, ServerSees, TeamRow } from "../api/types";
import type { Ctx } from "../app";
import { copy, RULE_ROWS, technical } from "../copy.en";
import { normalizeClient, normalizeRules, type RuleState } from "../api/normalize";
import { loadingState } from "../ui";

const c = copy.settings;
type Tab = "helpers" | "team" | "clients" | "rules" | "activity" | "sources";

export function settings(ctx: Ctx): () => void {
  ctx.setTitle(c.pageTitle);
  ctx.setChatWords(copy.shell.chatWords.settings);
  ctx.main.className = "p3";
  const isAdmin = !!ctx.me?.roles.includes("admin");
  const tabs: Tab[] = isAdmin ? ["helpers", "team", "clients", "rules", "activity", "sources"] : ["helpers", "clients", "rules", "activity"];
  let current: Tab = (tabs as string[]).includes(ctx.hash) ? (ctx.hash as Tab) : "helpers";
  const panel = h("div", { class: "panel", role: "tabpanel", id: "panel", tabindex: "0" });
  const tablist = h("div", { class: "tabs3", role: "tablist", "aria-label": c.tabsLabel });

  function drawTabs(): void {
    mount(tablist, ...tabs.map((t) => h("button", {
      type: "button", role: "tab", id: `tab-${t}`, "aria-selected": String(t === current), "aria-controls": "panel", tabindex: t === current ? "0" : "-1",
      onclick: () => select(t),
      onkeydown: (e: Event) => {
        const k = (e as KeyboardEvent).key;
        const i = tabs.indexOf(t);
        if (k === "ArrowRight" || k === "ArrowLeft") {
          e.preventDefault();
          const next = tabs[(i + (k === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
          select(next);
          document.getElementById(`tab-${next}`)?.focus();
        }
      },
    }, c.tabs[t])));
    panel.setAttribute("aria-labelledby", `tab-${current}`);
  }

  function select(t: Tab): void {
    current = t;
    history.replaceState(null, "", `/settings#${t}`);
    drawTabs();
    mount(panel, loadingState());
    const draw = { helpers: helpersTab, team: teamTab, clients: clientsTab, rules: rulesTab, activity: activityTab, sources: sourcesTab }[t];
    draw(panel, ctx, isAdmin).catch((err) => mount(panel, h("p", { role: "alert" }, plain(err))));
  }

  mount(ctx.main, h("h1", {}, c.h1), h("p", { class: "p3__lede" }, c.lede), tablist, panel);
  select(current);
  const onHash = () => { const t = location.hash.slice(1) as Tab; if (tabs.includes(t) && t !== current) select(t); };
  window.addEventListener("hashchange", onHash);
  return () => window.removeEventListener("hashchange", onHash);
}

/* ---------------------------------------------------------------- My AI helper (6.7.1) */
// data-action ids are the registry's web control ids (registry/actions.yaml): settings-helpers#status, #test,
// #instructions, #disconnect, #my-ai-work, #hand-back.

type Vendor = "claude" | "chatgpt";

function seesList(s: ServerSees | undefined, name: (v: Vendor) => string): HTMLElement {
  const a = c.ai;
  const row = (k: string, v: string) => h("div", {}, h("dt", {}, k), h("dd", {}, v));
  const plan = !s?.planTag ? a.seesNone : s.planTag === "business_verified" ? a.planBusiness : s.planTag === "business_declared" ? a.planDeclared : a.planUnknown;
  return h("dl", { class: "kv", "data-server-sees": true },
    row(a.seesWho, s ? `${s.who.name} (${s.who.email})` : ""),
    row(a.seesAi, s?.vendor ? name(s.vendor) : a.seesNone),
    row(a.seesPlan, plan),
    row(a.seesReal, s?.canWorkOnRealClients ? a.seesRealYes : a.seesRealNo),
    row(a.seesHere, s?.presence.present ? a.seesHereYes : a.seesHereNo),
    row(a.seesLast, s?.lastSeen ? `${formatDate(s.lastSeen)}, ${formatTime(s.lastSeen)}` : a.seesNever));
}

function copyRow(text: string): HTMLElement {
  const a = c.ai;
  const code = h("code", {}, text);
  return h("div", { class: "cmd" }, h("pre", {}, code), quiet(a.copy, async () => {
    try { await navigator.clipboard.writeText(text); toast(a.copied); } catch { toast(a.copyFailed, "✕"); }
  }, { "data-copy": text }));
}

async function helpersTab(panel: HTMLElement): Promise<void> {
  const a = c.ai;
  const t = technical;
  const status = await api.get<AiStatus>(paths.ai());
  const work = await api.get<{ items: AiWork[] }>(paths.aiWork()).catch(() => ({ items: [] as AiWork[] }));
  const anyConnected = status.claude?.status === "connected" || status.chatgpt?.status === "connected";
  const name = (v: Vendor) => (v === "claude" ? a.claude : a.chatgpt);
  const sees = h("div", { class: "why", "data-action": "settings-helpers#status" }, h("h3", {}, a.seesTitle), seesList(status.serverSees, name));
  let primaryUsed = false;
  const card = (key: Vendor) => {
    const s = status[key];
    const st = s?.status === "connected" ? a.connected : s?.status === "needs_reconnect" ? a.reconnect : a.notConnected;
    const plan = !s || s.status !== "connected" ? null : s.personal ? a.planPersonal : s.plan === "business_verified" ? a.planBusiness : s.plan === "business_declared" ? a.planDeclared : a.planUnknown;
    const steps = key === "claude" ? a.stepsClaude : a.stepsChatgpt;
    const result = h("p", { class: "aicard__result", role: "status", "aria-live": "polite" });
    const btns = h("div", { class: "aicard__foot" });
    const test = quiet(a.test, async () => {
      const restore = busy(test, a.testing);
      try {
        const r = await api.post<AiTest>(paths.aiTest(), { app: key });
        result.textContent = r.ok ? a.testOk(name(key)) : r.connected ? a.testStale(name(key)) : a.testNone(name(key));
        mount(sees, h("h3", {}, a.seesTitle), seesList(r.serverSees, name));
      } catch (err) { result.textContent = plain(err); }
      finally { restore(); }
    }, { "data-action": "settings-helpers#test" });
    if (s?.status === "connected") {
      btns.append(test, " · ",
        quiet(a.disconnect, () => modal({
          title: a.disconnectTitle(name(key)), closeLabel: copy.shell.close, body: [h("p", {}, a.disconnectBody)],
          actions: [{ label: copy.shell.cancel }, { label: a.disconnect, primary: true, onClick: async () => {
            try { await api.post(paths.aiDisconnect(), { app: key }); toast(a.disconnected(name(key))); void helpersTab(panel); } catch (err) { toast(plain(err), "✕"); return false; }
          } }],
        }), { "data-action": "settings-helpers#disconnect" }));
    } else {
      if (!anyConnected && !primaryUsed) { primaryUsed = true; btns.append(bigButton(a.connect(name(key)), { onclick: () => toast(a.connectHow) })); }
      else btns.append(quiet(s?.status === "needs_reconnect" ? a.reconnectBtn : a.connect(name(key)), () => toast(a.connectHow)));
      btns.append(" · ", test);
    }
    return h("div", { class: "aicard", "data-ai": key },
      h("h3", {}, name(key), " ", h("small", { class: "aicard__by" }, key === "claude" ? a.byClaude : a.byChatgpt)),
      h("p", { class: "aistate" }, st), plan ? h("p", {}, plan) : null,
      h("p", { class: "aicard__setup" }, key === "claude" ? a.setupClaude : a.setupChatgpt),
      key === "chatgpt" ? h("p", { class: "aicard__note", "data-read-only-note": true }, a.chatgptReadOnly) : null,
      h("ol", {}, ...steps.map((x) => h("li", {}, x))), btns, result);
  };
  const url = status.mcpUrl ?? "";
  const heavy = h("details", { class: "why", "data-action": "settings-helpers#instructions" },
    h("summary", {}, a.heavy), h("p", {}, a.heavyBody),
    h("div", { "data-technical": true },
      h("p", {}, t.aiServer), copyRow(url),
      h("p", {}, t.aiClaudeCode), copyRow(t.aiClaudeCodeCmd(url)),
      h("p", {}, t.aiCodex), ...t.aiCodexCmds(url).map(copyRow)));
  mount(panel,
    h("div", { class: "panel__head" }, h("div", {}, h("h2", {}, c.tabs.helpers), h("p", { class: "panel__sub" }, a.sub))),
    h("div", { class: "aicards" }, card("claude"), card("chatgpt")),
    sees, heavy,
    work.items.length ? h("div", { class: "why", "data-action": "settings-helpers#my-ai-work" }, h("p", {}, a.myWork(String(work.items.length))),
      h("ul", { class: "rows" }, ...work.items.map((w) => h("li", {}, h("span", {}, w.text),
        quiet(a.handBack, async () => { try { await api.post(paths.aiWorkRelease(w.id), {}); toast(a.handedBack); void helpersTab(panel); } catch (err) { toast(plain(err), "✕"); } },
          { "data-action": "settings-helpers#hand-back" }))))) : null,
    h("p", { class: "why" }, a.note));
}

/* ---------------------------------------------------------------- Team (6.7.2) */
// data-action ids: settings-team#list, #invite, #change (verify / declare / budget / pause), #hand-back.

function aiLines(p: TeamRow): string[] {
  const t = c.team;
  const live = (p.connections ?? []).filter((x) => x.status === "connected");
  if (!live.length) return [t.noAi];
  return live.map((x) => t.aiLine(x.vendor === "claude" ? c.ai.claude : c.ai.chatgpt,
    x.planDeclared === "personal_test_only" ? t.declaredPersonal : t.declaredBusiness,
    x.orgConnector ? t.verifiedOrg : x.verified ? t.verifiedYes(x.verifiedBy ?? "", formatDate(x.verifiedAt)) : t.verifiedNo));
}

async function teamTab(panel: HTMLElement, _ctx: Ctx, isAdmin: boolean): Promise<void> {
  const t = c.team;
  if (!isAdmin) { mount(panel, h("p", {}, t.notAdmin)); return; }
  const again = () => void teamTab(panel, _ctx, isAdmin);
  const list = h("ul", { class: "rows", "data-action": "settings-team#list" });
  const more = h("button", { type: "button", class: "quiet more", hidden: true }, t.showMore) as HTMLButtonElement;
  let cursor: string | null = null;
  async function load(): Promise<void> {
    const r: Page<TeamRow> = await api.get<Page<TeamRow>>(cursor ? paths.teamPage(cursor) : paths.team());
    r.items.forEach((p) => list.appendChild(personRow(p, again)));
    cursor = r.next_cursor;
    more.hidden = !cursor;
    if (!list.children.length) list.appendChild(h("li", {}, t.empty));
  }
  more.addEventListener("click", () => void load().catch((err) => toast(plain(err), "✕")));
  const invite = bigButton(t.invite, { onclick: () => inviteModal(again), "data-action": "settings-team#invite" });
  mount(panel,
    h("div", { class: "panel__head" }, h("div", {}, h("h2", {}, c.tabs.team), h("p", { class: "panel__sub" }, t.sub)), invite),
    list, more);
  await load();
}

function confirmThen(title: string, body: string, run: () => Promise<string>, after: () => void): void {
  modal({
    title, closeLabel: copy.shell.close, body: [h("p", {}, body)],
    actions: [{ label: copy.shell.cancel }, { label: c.team.confirm, primary: true, onClick: async () => {
      try { toast(await run()); after(); } catch (err) { toast(plain(err), "✕"); return false; }
    } }],
  });
}

function personRow(p: TeamRow, after: () => void): HTMLElement {
  const t = c.team;
  const change = (body: Record<string, unknown>) => api.post(paths.teamChange(p.id), body);
  const links: HTMLElement[] = [];
  for (const x of (p.connections ?? []).filter((k) => k.status === "connected" && !k.verified && !k.orgConnector && k.planDeclared !== "personal_test_only")) {
    const ai = x.vendor === "claude" ? c.ai.claude : c.ai.chatgpt;
    links.push(quiet(t.verify(ai), () => confirmThen(t.verifyTitle(ai, p.name), t.verifyBody,
      async () => { await change({ action: "confirm_seat", connection_id: x.id }); return t.verified; }, after), { "data-action": "settings-team#change" }));
  }
  if ((p.connections ?? []).length) links.push(quiet(t.declare, () => declareModal(p, after), { "data-action": "settings-team#change" }));
  links.push(quiet(t.budget, () => budgetModal(p, after), { "data-action": "settings-team#change" }));
  links.push(p.status === "suspended"
    ? quiet(t.resume, () => confirmThen(t.resume, "", async () => { await change({ action: "unsuspend" }); return t.resumed; }, after), { "data-action": "settings-team#change" })
    : quiet(t.pause, () => confirmThen(t.pauseTitle(p.name), t.pauseBody, async () => { await change({ action: "suspend" }); return t.pausedDone; }, after), { "data-action": "settings-team#change" }));
  links.push(quiet(t.handBack, () => confirmThen(t.handBackTitle(p.name), t.handBackBody, async () => {
    const r = await api.post<{ released: string }>(paths.teamReleaseFor(p.id), {});
    return t.handedBack(r.released);
  }, after), { "data-action": "settings-team#hand-back" }));
  const month = p.budgetHours ? t.monthLine(p.jobsThisMonth ?? "0", p.budgetHours, p.usedHours ?? "0") : "";
  return h("li", {},
    h("div", {}, h("b", {}, p.name), p.status === "suspended" ? h("small", {}, t.paused) : null,
      h("small", {}, p.roles.map((x) => copy.shell.roles[x] ?? x).join(", ")),
      ...aiLines(p).map((l) => h("small", { "data-ai-line": true }, l)), month ? h("small", {}, month) : null,
      h("details", { class: "row-more" }, h("summary", {}, t.more), h("p", { class: "row-links" }, ...links.flatMap((l, i) => (i ? [" · ", l] : [l]))))),
    h("span", { class: "r" }, p.lastActive ? t.lastActive(formatDate(p.lastActive)) : ""));
}

function declareModal(p: TeamRow, after: () => void): void {
  const t = c.team;
  const which = h("select", { id: "dec-conn" }, ...(p.connections ?? []).map((x) => h("option", { value: x.id }, `${x.vendor === "claude" ? c.ai.claude : c.ai.chatgpt} · ${x.app}`))) as HTMLSelectElement;
  const plan = h("select", { id: "dec-plan" }, ...t.plans.map(([v, l]) => h("option", { value: v }, l))) as HTMLSelectElement;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  const f = (id: string, l: string, el: HTMLElement) => h("div", { class: "pg3-field" }, h("label", { for: id }, l), el);
  modal({
    title: t.declareTitle(p.name), closeLabel: copy.shell.close,
    body: [h("p", {}, t.declareBody), f("dec-conn", t.declareWhich, which), f("dec-plan", t.declarePlan, plan), err],
    actions: [{ label: copy.shell.cancel }, { label: t.confirm, primary: true, onClick: async () => {
      try { await api.post(paths.teamChange(p.id), { action: "declare_plan", connection_id: which.value, plan: plan.value }); toast(t.declared); after(); }
      catch (e) { err.textContent = plain(e); return false; }
    } }],
  });
}

function budgetModal(p: TeamRow, after: () => void): void {
  const t = c.team;
  const input = h("input", { id: "bud-hours", inputmode: "decimal", value: p.budgetHours ?? "" }) as HTMLInputElement;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  modal({
    title: t.budgetTitle(p.name), closeLabel: copy.shell.close,
    body: [h("div", { class: "pg3-field" }, h("label", { for: "bud-hours" }, t.budgetLabel), input), err],
    actions: [{ label: copy.shell.cancel }, { label: t.confirm, primary: true, onClick: async () => {
      if (!/^\d{1,4}(\.\d)?$/.test(input.value.trim())) { err.textContent = t.budgetErr; return false; }
      try { await api.post(paths.teamChange(p.id), { action: "set_budget", value: input.value.trim() }); toast(t.budgetSaved); after(); }
      catch (e) { err.textContent = plain(e); return false; }
    } }],
  });
}

function inviteModal(after: () => void): void {
  const t = c.team;
  const name = h("input", { id: "inv-name", autocomplete: "off" }) as HTMLInputElement;
  const email = h("input", { id: "inv-email", type: "email", autocomplete: "off" }) as HTMLInputElement;
  const role = h("select", { id: "inv-role" },
    h("option", { value: "analyst" }, t.roleAnalyst), h("option", { value: "reviewer" }, t.roleReviewer),
    h("option", { value: "admin" }, t.roleAdmin), h("option", { value: "builder" }, t.roleBuilder)) as HTMLSelectElement;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  const f = (id: string, l: string, el: HTMLElement) => h("div", { class: "pg3-field" }, h("label", { for: id }, l), el);
  modal({
    title: t.inviteTitle, closeLabel: copy.shell.close,
    body: [f("inv-name", t.name, name), f("inv-email", t.email, email), f("inv-role", t.role, role), err],
    actions: [{ label: copy.shell.cancel }, { label: t.send, primary: true, onClick: async () => {
      if (!name.value.trim() || !/.+@.+\..+/.test(email.value)) { err.textContent = t.fieldsErr; return false; }
      try { await api.post(paths.teamInvite(), { name: name.value.trim(), email: email.value.trim(), role: role.value }); toast(t.sent(name.value.trim())); after(); }
      catch (e) { err.textContent = plain(e); return false; }
    } }],
  });
}

/* ---------------------------------------------------------------- Clients (6.7.3, list only) */

async function clientsTab(panel: HTMLElement): Promise<void> {
  const raw = await api.get<Page<Record<string, unknown>>>(paths.clients());
  const r = { items: raw.items.map((x): Client => normalizeClient(x, (code) => copy.countries[code] ?? code)) };
  mount(panel,
    h("div", { class: "panel__head" }, h("div", {}, h("h2", {}, c.tabs.clients), h("p", { class: "panel__sub" }, c.clients.sub))),
    r.items.length ? h("ul", { class: "rows" }, ...r.items.map((cl) => h("li", {},
      h("div", {}, h("b", {}, cl.name), h("small", {}, [cl.industryGroup, cl.country].filter(Boolean).join(" · ")),
        h("small", {}, quiet(c.clients.factsTitle, () => void factsModal(cl), { "data-action": "settings-clients#facts", "aria-label": c.clients.open(cl.name) })),
        h("small", {}, quiet(copy.sources.edit, () => void sourcesModal(cl), { "data-action": "settings-clients#sources", "aria-label": copy.sources.open(cl.name) })),
        h("small", {}, quiet(c.clients.style, () => void styleModal(cl), { "data-action": "settings-clients#dashboard-style", "aria-label": c.clients.styleOpen(cl.name) }))),
      cl.isSynthetic ? h("span", { class: "r" }, c.clients.test) : null))) : h("p", {}, c.clients.empty));
}

/* The client's dashboard style (09 §4.5 step 4): a job uses a new style only if its dashboard step has not passed */
async function styleModal(cl: Client): Promise<void> {
  let styles: { id: string; label: string }[] = [];
  let current = "";
  try {
    styles = (await api.get<{ styles: { id: string; label: string }[] }>(paths.dashboardStyles("", ""))).styles;
    current = ((await api.get<{ client?: { dashboardStyle?: string } }>(paths.client(cl.id))).client?.dashboardStyle) ?? "";
  } catch (e) { toast(plain(e), "✕"); return; }
  const select = h("select", { id: "client-style" }, ...styles.map((x) => h("option", { value: x.id }, x.label))) as HTMLSelectElement;
  select.value = current;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  modal({
    title: c.clients.styleOpen(cl.name), closeLabel: copy.shell.close,
    body: [h("div", { class: "pg3-field" }, h("label", { for: "client-style" }, c.clients.style), select),
      h("p", { class: "panel__sub" }, c.clients.styleHelp), err],
    actions: [{ label: copy.shell.cancel }, { label: copy.sources.save, primary: true, onClick: async () => {
      try { await api.put(paths.clientStyle(cl.id), { dashboard_pack: select.value }); toast(c.clients.styleSaved); }
      catch (e) { err.textContent = plain(e); return false; }
    } }],
  });
}

/* Where the client keeps its records (05 §6.7.3; clients.get, clients.sources): the full list is sent back whole */
async function sourcesModal(cl: Client): Promise<void> {
  let current: Source[] = [];
  try { current = (await api.get<{ sources?: Source[] }>(paths.client(cl.id))).sources ?? []; }
  catch (e) { toast(plain(e), "✕"); return; }
  const editor = sourcesEditor(current);
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  modal({
    title: copy.sources.open(cl.name), closeLabel: copy.shell.close, wide: true,
    body: [editor.el, err],
    actions: [{ label: copy.shell.cancel }, { label: copy.sources.save, primary: true, onClick: async () => {
      try { await api.put(paths.clientSources(cl.id), { sources: editor.value() }); toast(copy.sources.saved); }
      catch (e) { err.textContent = plain(e); return false; }
    } }],
  });
}

type FactRow = { id: string; statement: string; addedBy: string; addedAt: string };
type FactCategory = { key: string; label: string; direction: string };

/* "Things the owner told us" (05 §6.7.3; facts.list / facts.add, 04 §8): newest first; Add a fact asks the kind first */
async function factsModal(cl: Client): Promise<void> {
  const t = c.clients;
  let rows: FactRow[] = [];
  let cats: FactCategory[] = [];
  try { ({ items: rows, categories: cats } = await api.get<{ items: FactRow[]; categories: FactCategory[] }>(paths.facts(cl.id))); }
  catch (e) { toast(plain(e), "✕"); return; }
  const kind = h("select", { id: "fact-kind" }, ...t.kinds.map(([v, l]) => h("option", { value: v }, l))) as HTMLSelectElement;
  const text = h("textarea", { id: "fact-text", maxlength: "500", rows: "3" }) as HTMLTextAreaElement;
  const name = h("input", { id: "fact-name", maxlength: "120", autocomplete: "off" }) as HTMLInputElement;
  const other = h("input", { id: "fact-other", maxlength: "120", autocomplete: "off" }) as HTMLInputElement;
  const group = (l: string, dir: string) => h("optgroup", { label: l },
    ...cats.filter((x) => x.direction === dir).map((x) => h("option", { value: x.key }, x.label)));
  const category = h("select", { id: "fact-category" }, group(t.moneyIn, "in"), group(t.moneyOut, "out")) as HTMLSelectElement;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  const f = (id: string, l: string, el: HTMLElement) => h("div", { class: "pg3-field" }, h("label", { for: id }, l), el);
  const fields = h("div", {});
  const draw = (): void => {
    const k = kind.value;
    if (k === "owner_fact" || k === "goal") mount(fields, f("fact-text", t.textLabel, text));
    else if (k === "alias") mount(fields, f("fact-name", t.aliasName, name), f("fact-other", t.aliasOther, other));
    else if (k === "classification") mount(fields, f("fact-name", t.nameLabel, name), f("fact-category", t.categoryLabel, category));
    else mount(fields, f("fact-name", t.nameLabel, name));
  };
  kind.addEventListener("change", () => { err.textContent = ""; draw(); });
  draw();
  const list = rows.length
    ? h("ul", { class: "rows" }, ...rows.map((r) => h("li", {}, h("div", {}, h("b", {}, r.statement),
        h("small", {}, t.factBy(r.addedBy || "—", formatDate(r.addedAt)))))))
    : h("p", {}, t.factsEmpty);
  modal({
    title: `${t.factsTitle}: ${cl.name}`, closeLabel: copy.shell.close, wide: true,
    body: [list, h("h3", {}, t.addFact), h("p", { class: "panel__sub" }, t.never), f("fact-kind", t.kindLabel, kind), fields, err],
    actions: [{ label: copy.shell.cancel }, { label: t.save, primary: true, onClick: async () => {
      const k = kind.value;
      const body: Record<string, string> = { kind: k };
      if (k === "owner_fact" || k === "goal") body.text = text.value.trim();
      else body.name = name.value.trim();
      if (k === "alias") body.other_name = other.value.trim();
      if (k === "classification") body.category = category.value;
      if (Object.values(body).some((v) => !v)) { err.textContent = t.fieldsErr; return false; }
      try { await api.post(paths.facts(cl.id), body); toast(t.saved); void factsModal(cl); }
      catch (e) { err.textContent = plain(e); return false; }
    } }],
  });
}

/* ---------------------------------------------------------------- Rules (6.7.4) */

type RuleDef = (typeof RULE_ROWS)[number] & { live?: boolean; choices?: readonly (readonly [string, string])[]; range?: readonly [string, string]; list?: readonly string[]; example?: string; email?: boolean };
const RULES = RULE_ROWS as readonly RuleDef[];

async function rulesTab(panel: HTMLElement, _ctx: Ctx, isAdmin: boolean): Promise<void> {
  // G: {rules:[{key, value, applies, locked, canChange, …}], canEdit}. A dotted key ("verification_coverage.money_share")
  // is one field of an object rule; PATCH sends {changes:{key: value}} and an object rule takes only the changed fields.
  const { rules, canEdit: serverCanEdit } = normalizeRules(await api.get<Record<string, unknown>>(paths.rules()));
  const canEdit = serverCanEdit || (isAdmin && !Object.keys(rules).length);
  const changes: Record<string, unknown> = {};
  const show = (v: unknown) => (v === null || v === undefined ? "never" : String(v));
  const current = (key: string): { value: unknown; state: RuleState | undefined } => {
    const [base, field] = key.split(".");
    const st = rules[base];
    if (!field) return { value: st?.value, state: st };
    const obj = st?.value && typeof st.value === "object" ? (st.value as Record<string, unknown>) : {};
    return { value: obj[field], state: st };
  };
  const setChange = (key: string, v: unknown | undefined) => {
    const [base, field] = key.split(".");
    if (!field) { if (v === undefined) delete changes[base]; else changes[base] = v; return; }
    const obj = { ...((changes[base] as Record<string, unknown> | undefined) ?? {}) };
    if (v === undefined) delete obj[field]; else obj[field] = v;
    if (Object.keys(obj).length) changes[base] = obj; else delete changes[base];
  };

  const rows = RULES.map((def) => {
    const err = h("p", { class: "rule__err", role: "alert" });
    const { value, state } = current(def.key);
    const editable = canEdit && (state ? state.canChange && !state.locked : true);
    let control: HTMLElement;
    if (def.choices) {
      const now = show(value ?? (state ? null : def.choices[0][0]));
      control = h("div", { class: "choice", role: "radiogroup", "aria-label": def.title }, ...def.choices.map(([val, label]) => {
        const input = h("input", { type: "radio", name: def.key, value: val, disabled: !editable, checked: now === val }) as HTMLInputElement;
        input.addEventListener("change", () => setChange(def.key, val === "true" ? true : val === "false" ? false : val === "never" ? null : val));
        return h("label", {}, input, label);
      }));
    } else if (def.email) {
      // quote_request_to (CLAUDE.md §0 item 4): where "Request a quote" requests go; the server checks it again.
      const input = h("input", { type: "email", class: "email", value: value == null ? "" : String(value), disabled: !editable, "aria-label": def.title }) as HTMLInputElement;
      input.addEventListener("input", () => {
        const ok = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(input.value.trim());
        err.textContent = ok ? "" : c.rules.emailErr;
        input.setAttribute("aria-invalid", String(!ok));
        setChange(def.key, ok ? input.value.trim() : undefined);
      });
      control = h("div", { class: "choice" }, input);
    } else {
      const [lo, hi] = def.range!;
      const input = h("input", { class: "hours", inputmode: "numeric", value: value == null ? "" : String(value), disabled: !editable, "aria-label": def.title }) as HTMLInputElement;
      input.addEventListener("input", () => {
        const n = parseInt(input.value, 10);
        const ok = /^\d+$/.test(input.value) && n >= parseInt(lo, 10) && n <= parseInt(hi, 10);
        err.textContent = ok ? "" : c.rules.rangeErr(lo, hi);
        input.setAttribute("aria-invalid", String(!ok));
        setChange(def.key, ok ? input.value : undefined);
      });
      control = h("div", { class: "choice" }, input);
    }
    const live = state ? state.applies === "live" : !!def.live;
    return h("div", { class: "rule", "data-rule": def.key },
      h("h3", {}, def.title),
      h("p", {}, [def.example, live ? c.rules.appliesNow : c.rules.appliesNew].filter(Boolean).join(" ")),
      def.list ? h("ul", { class: "cover" }, ...def.list.map((x) => h("li", {}, x))) : null,
      control, err);
  });

  const save = canEdit ? bigButton(c.rules.save) : null;
  save?.addEventListener("click", async () => {
    if (panel.querySelector(".rule__err:not(:empty)")) { panel.querySelector<HTMLElement>(".rule__err:not(:empty)")?.scrollIntoView(); return; }
    if (!Object.keys(changes).length) { toast(c.rules.nothing); return; }
    const restore = busy(save, c.rules.saving);
    try {
      const r = await api.patch<{ live?: string[]; message?: string }>(paths.rules(), { changes: { ...changes } });
      toast(r.message ?? ((r.live ?? []).length ? c.rules.savedLive : c.rules.savedSnapshot));
      for (const k of Object.keys(changes)) delete changes[k];
    } catch (e) { toast(plain(e), "✕"); }
    finally { restore(); }
  });

  mount(panel,
    h("div", { class: "panel__head" }, h("div", {}, h("h2", {}, c.tabs.rules), h("p", { class: "panel__sub" }, canEdit ? c.rules.sub : c.rules.readOnly))),
    ...rows,
    save ? h("div", { class: "rules__save" }, save) : null,
    h("h3", { class: "rules__group" }, c.rules.lockedTitle),
    h("ul", { class: "cover" }, ...c.rules.locked.map((x) => h("li", {}, x))));
}

/* ---------------------------------------------------------------- Activity log (6.7.5) */

async function activityTab(panel: HTMLElement, ctx: Ctx, isAdmin: boolean): Promise<void> {
  const t = c.activity;
  let filter: "all" | "refused" | "me" = isAdmin ? "all" : "me";
  let cursor: string | null = null;
  const list = h("ul", { class: "log" });
  const more = h("button", { type: "button", class: "quiet more", hidden: true }, t.showMore) as HTMLButtonElement;

  const row = (a: ActivityRow) => {
    const refused = a.outcome === "refused";
    return h("li", { class: refused ? "is-refused" : "" },
      h("time", { datetime: a.at }, `${formatDate(a.at)}, ${formatTime(a.at)}`),
      h("span", {}, refused ? h("span", { class: "s-g", "aria-hidden": "true" }, "✕ ") : null, a.text));
  };
  async function load(reset: boolean): Promise<void> {
    if (reset) { cursor = null; list.replaceChildren(); }
    const r = await api.get<Page<ActivityRow>>(paths.activity({
      outcome: filter === "refused" ? "refused" : undefined,
      person: filter === "me" ? ctx.me?.id : undefined,
      cursor,
    }));
    r.items.slice(0, 7).forEach((a) => list.appendChild(row(a)));
    r.items.slice(7).forEach((a) => list.appendChild(row(a)));
    cursor = r.next_cursor;
    more.hidden = !cursor;
    if (!list.children.length) list.appendChild(h("li", {}, h("span", {}), h("span", {}, t.empty)));
  }
  more.addEventListener("click", () => void load(false).catch((err) => toast(plain(err), "✕")));

  const btns = (isAdmin ? (["all", "refused", "me"] as const) : (["me"] as const)).map((f) => h("button", {
    type: "button", "aria-pressed": String(filter === f),
    onclick: (e: Event) => {
      filter = f;
      (e.currentTarget as HTMLElement).parentElement?.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget)));
      void load(true).catch((err) => toast(plain(err), "✕"));
    },
  }, f === "all" ? t.all : f === "refused" ? t.refused : t.me));

  mount(panel,
    h("div", { class: "panel__head" }, h("div", {}, h("h2", {}, c.tabs.activity), h("p", { class: "panel__sub" }, t.sub))),
    h("div", { class: "filter", role: "group" }, ...btns),
    list, more,
    isAdmin ? h("p", { class: "more" }, quiet(t.download, async () => {
      try { const r = await api.post<{ url: string }>(paths.activityExport(), {}); toast(t.downloadReady); if (r.url) window.open(r.url, "_blank", "noopener"); }
      catch (err) { toast(plain(err), "✕"); }
    })) : null);
  await load(true);
}

// data-action ids: settings#sources (ext.sources.list), settings#source-refresh (ext.refresh). Every word and date comes
// from the server; the page only prints them. No control takes a web address, and no control approves a source: the
// owner approves each one in Tivor's list of sources (C7 #31).
type OutsideSource = {
  sourceId: string; publisher: string; seriesTitle: string; how: string; notice: string | null; status: string;
  approvedOn: string | null; waitingFor: string | null; canRefresh: boolean;
  latest: { vintage: string; retrievedOn: string; routes: string } | null;
  lastRequest: { askedOn: string; state: string } | null;
};

async function sourcesTab(panel: HTMLElement, ctx: Ctx, isAdmin: boolean): Promise<void> {
  const o = c.outside;
  if (!isAdmin) { mount(panel, h("p", {}, c.team.notAdmin)); return; }
  const r = await api.get<{ sources: OutsideSource[] }>(paths.externalSources());
  const again = () => void sourcesTab(panel, ctx, isAdmin);
  const row = (s: OutsideSource) => h("li", {},
    h("span", {}, h("strong", {}, s.seriesTitle), h("br", {}), h("small", {}, `${s.publisher} · ${s.how === "fetched by code" ? o.byCode : o.byPerson}`)),
    h("small", {}, s.approvedOn ? o.approved(formatDate(s.approvedOn)) : o.waiting(s.waitingFor ?? "")),
    h("small", {}, s.latest ? `${o.newest(s.latest.vintage, formatDate(s.latest.retrievedOn))} · ${s.latest.routes === "two sources agree" ? o.twoSources : o.oneSource}` : o.none),
    s.lastRequest ? h("small", {}, o.asked(formatDate(s.lastRequest.askedOn), o.states[s.lastRequest.state] ?? s.lastRequest.state)) : null,
    s.notice ? h("small", {}, o.notice(s.notice)) : null,
    s.canRefresh ? h("small", {}, quiet(o.refresh, () => confirmThen(o.refreshTitle(s.seriesTitle), o.refreshBody, async () => {
      await api.post(paths.externalRefresh(s.sourceId), {});
      return o.refreshDone;
    }, again), { "data-action": "settings#source-refresh" })) : null);
  mount(panel,
    h("div", { class: "panel__head" }, h("div", {}, h("h2", {}, c.tabs.sources), h("p", { class: "panel__sub" }, o.sub))),
    h("ul", { class: "rows", "data-action": "settings#sources" }, ...(r.sources.length ? r.sources.map(row) : [h("li", {}, o.empty)])));
}
