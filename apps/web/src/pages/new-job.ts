// New job (05 §6.3; development-and-testing/design/mockups-v3/new-job.html): 1 client, 2 problem, 3 files (two-versions box
// verbatim above the drop area; every data type listed), 4 reviewer (never me), More options
// ("Check every number"; which AI when both are connected). Main action: Start job.
// The first file dropped creates a draft job (jobs.createDraft, item 85); Start job promotes it.

import { sourcesEditor } from "../sources";
import { h, mount, modal, toast, busy, switchControl, bigButton, bigLink, uuid } from "@tivor/ui-kit";
import { api, ApiError, plain } from "../api/client";
import { paths } from "../api/paths";
import type { Client, Me } from "../api/types";
import { draftId as draftIdOf, normalizeClient, normalizeReviewers, normalizeRules } from "../api/normalize";
import { kept, type Ctx } from "../app";
import { copy } from "../copy.en";
import { dropZone, twoVersionsBox, typesList } from "../upload";

const c = copy.newJob;

export function newJob(ctx: Ctx): void {
  ctx.setTitle(c.pageTitle);
  ctx.setChatWords(copy.shell.chatWords.newJob);
  ctx.main.className = "nj";
  const me: Me | null = ctx.me;

  let clients: Client[] = [];
  let clientId = ctx.query.get("client") ?? "";
  // 11 §7.8: "Start a re-check" on a delivered job opens New job with ?client=…&recheck=<that job>. The server checks
  // it is a delivered job of the same client (pg.prescribe.lastcheck.check_recheck_of); the page only carries it.
  // Quarterly re-check (change request 2026-11-22 A1): the plan opens it with ?recheck_of=<the earlier job>.
  const recheckOf = ctx.query.get("recheck") ?? ctx.query.get("recheck_of") ?? "";
  let draftId: string | null = null;
  let draftPromise: Promise<string> | null = null;
  let reviewerId = "";
  let checkAll = false;
  // me.ai is unknown until the AI-helper endpoints exist (later phase): then Start job stays open and the
  // server decides (item 73). When it is known and nothing is connected, offer "Connect your AI helper first".
  const aiKnown = !!me?.ai;
  const connected = (["claude", "chatgpt"] as const).filter((k) => me?.ai?.[k]?.status === "connected");
  let aiVendor: string | null = connected.length === 1 ? connected[0] : null;
  const personal = connected.some((k) => me?.ai?.[k]?.personal);
  const startKey = uuid();   // one Idempotency-Key for this page's Start job: a double click never makes two jobs

  /* ---------- step 1: client ---------- */
  const select = h("select", { id: "client", class: "select", required: true, "aria-describedby": "clientErr" }, h("option", { value: "" }, c.chooseClient)) as HTMLSelectElement;
  const clientErr = h("p", { class: "nj-err", id: "clientErr", role: "alert" }, c.clientErr);
  const addBtn = h("button", { type: "button", class: "nj-link", "aria-expanded": "false", "aria-controls": "addClient" }, c.addClient) as HTMLButtonElement;
  const addForm = addClientForm(!!me?.roles.includes("admin"), (cl) => {
    clients.push(cl);
    fillClients();
    select.value = cl.id;
    void chooseClient(cl.id);
    addForm.hidden = true;
    addBtn.setAttribute("aria-expanded", "false");
    toast(c.nc.saved);
  }, () => { addForm.hidden = true; addBtn.setAttribute("aria-expanded", "false"); addBtn.focus(); });
  addForm.hidden = true;
  addBtn.addEventListener("click", () => {
    addForm.hidden = !addForm.hidden;
    addBtn.setAttribute("aria-expanded", String(!addForm.hidden));
    if (!addForm.hidden) addForm.querySelector<HTMLInputElement>("input")?.focus();
  });

  function fillClients(): void {
    select.replaceChildren(h("option", { value: "" }, c.chooseClient), ...clients.map((cl) => h("option", { value: cl.id }, c.clientOption(cl.name, cl.country))));
    select.value = clientId;
  }

  async function chooseClient(id: string): Promise<void> {
    if (id === clientId && draftId === null && id) { await loadReviewers(); zone.refresh(); return; }
    if (zone.uploads.length && id !== clientId) {
      const prev = clientId;
      select.value = prev;
      modal({
        title: c.changeClientTitle, closeLabel: copy.shell.close, body: [h("p", {}, c.changeClientBody)],
        actions: [{ label: copy.shell.cancel }, {
          label: c.changeClientYes, primary: true,
          onClick: async () => { await zone.removeAll(); draftId = null; draftPromise = null; clientId = id; select.value = id; s1.classList.toggle("is-done", !!id); await loadReviewers(); zone.refresh(); },
        }],
      });
      return;
    }
    clientId = id;
    draftId = null;
    draftPromise = null;
    s1.classList.toggle("is-done", !!id);
    clientErr.classList.remove("is-on");
    await loadReviewers();
    zone.refresh();
  }
  select.addEventListener("change", () => void chooseClient(select.value));

  /* ---------- step 2: problem ---------- */
  const problem = h("textarea", { id: "problem", class: "textarea", required: true, maxlength: "600", placeholder: c.problemPh, "aria-describedby": "problemErr" }) as HTMLTextAreaElement;
  problem.value = kept.problem ?? "";
  const problemErr = h("p", { class: "nj-err", id: "problemErr", role: "alert" }, c.problemErr);
  problem.addEventListener("input", () => {
    kept.problem = problem.value;
    s2.classList.toggle("is-done", problem.value.trim().length >= 6);
  });

  /* ---------- step 3: files ---------- */
  async function ensureDraft(): Promise<string | null> {
    if (!clientId) return null;
    if (draftId) return draftId;
    if (!draftPromise) {
      draftPromise = api.post<Record<string, unknown>>(paths.jobDrafts(), { client_id: clientId }).then((r) => { const id = draftIdOf(r); draftId = id; return id; });
      draftPromise.catch(() => { draftPromise = null; });
    }
    return draftPromise;
  }
  const zone = dropZone({ jobId: ensureDraft, enabled: () => !!clientId, onChange: () => document.getElementById("s3")?.classList.toggle("is-done", zone.readyCount() > 0) });

  /* "Connect their accounting software / bank" buttons (connectLinks.create) are not shown: no connector is live
     yet and the server has no connect-links route (04 §5.0 types 1-2 are later work; 03 #19 refuses unless live). */

  const draftEmail = h("button", {
    type: "button", class: "nj-link",
    onclick: async () => {
      try {
        const id = await ensureDraft();
        if (!id) { clientErr.classList.add("is-on"); select.focus(); return; }
        const r = await api.post<{ subject: string; body: string }>(paths.checklist(id), {});
        const text = h("textarea", { class: "textarea", readonly: true, rows: "12", "aria-label": c.draftTitle }) as HTMLTextAreaElement;
        text.value = `${r.subject}\n\n${r.body}`;
        modal({
          title: c.draftTitle, closeLabel: copy.shell.close, wide: true,
          body: [h("p", {}, c.draftNote), text],
          actions: [
            { label: c.draftOpen, onClick: () => { location.href = `mailto:?subject=${encodeURIComponent(r.subject)}&body=${encodeURIComponent(r.body)}`; } },
            { label: c.draftCopy, primary: true, onClick: async () => { try { await navigator.clipboard.writeText(text.value); toast(c.copied); } catch { text.select(); } return false; } },
          ],
        });
      } catch (err) { toast(plain(err), "✕"); }
    },
  }, c.draftEmail);

  /* ---------- step 4: reviewer ---------- */
  const people = h("div", { class: "nj-people", id: "people", role: "radiogroup", "aria-labelledby": "h4s" });
  const reviewErr = h("p", { class: "nj-err", id: "reviewErr", role: "alert" }, c.reviewErr);
  const askFirst = h("p", { class: "nj-help", role: "status" });
  // 11 §5.5: once the client is chosen, a quiet list of the records their kind of business usually also needs.
  const industryHint = h("div", { class: "nj-help", id: "industryHint" });
  async function loadIndustryHint(): Promise<void> {
    industryHint.replaceChildren();
    if (!clientId) return;
    try {
      const r = await api.get<{ industryRecords?: { packLabel: string | null; records: { label: string; versions: string[] }[] } }>(paths.client(clientId));
      const ir = r.industryRecords;
      if (!ir || !ir.records.length) return;
      industryHint.append(h("p", {}, c.industryHint(ir.packLabel ?? "")),
        h("ul", {}, ...ir.records.map((x) => h("li", {}, x.versions.length >= 2 ? `${x.label} (${x.versions[0]} and ${x.versions[1]})` : x.label))));
    } catch { /* the hint is optional */ }
  }

  async function loadReviewers(): Promise<void> {
    void loadIndustryHint();
    reviewerId = "";
    s4.classList.remove("is-done");
    askFirst.textContent = "";
    if (!clientId) { people.replaceChildren(); return; }
    try {
      const list = normalizeReviewers(await api.get<Record<string, unknown>>(paths.reviewers(clientId))).filter((p) => p.id !== me?.id);   // the server already leaves me out (D-47); never show me anyway
      if (!list.length) { mount(people, h("p", {}, c.noReviewers)); return; }
      mount(people, ...list.map((p) => {
        const radio = h("input", { type: "radio", name: "reviewer", value: p.id }) as HTMLInputElement;
        radio.addEventListener("change", () => {
          reviewerId = p.id;
          s4.classList.add("is-done");
          reviewErr.classList.remove("is-on");
          askFirst.textContent = c.askFirst(p.name);
        });
        return h("label", { class: "nj-person" }, radio, h("span", {}, p.name), h("span", { class: "nj-person__role" }, copy.shell.roles[p.role] ?? p.role));
      }));
    } catch (err) { mount(people, h("p", { role: "alert" }, plain(err))); }
  }

  /* ---------- more options ---------- */
  const checkSwitch = switchControl(c.checkAll, c.checkAllHelp, false, (on) => { checkAll = on; });
  api.get<Record<string, unknown>>(paths.rules()).then((r) => {
    const v = normalizeRules(r).rules.check_every_number_default?.value;
    checkAll = v === true || v === "true";
    checkSwitch.setAttribute("aria-checked", String(checkAll));
  }).catch(() => undefined);
  const aiChoice = connected.length > 1
    ? h("fieldset", { class: "nj-ai" }, h("legend", {}, c.runOn), ...connected.map((k) => {
        const r = h("input", { type: "radio", name: "ai", value: k }) as HTMLInputElement;
        r.addEventListener("change", () => { aiVendor = k; });
        return h("label", { class: "nj-ai__opt" }, r, k === "claude" ? copy.settings.ai.claude : copy.settings.ai.chatgpt);
      }))
    : null;

  /* ---------- start ---------- */
  const noAi = aiKnown && connected.length === 0;
  const startBtn = noAi ? null : bigButton(c.start, { type: "submit", id: "startBtn" });

  const step = (id: string, n: string, title: Node | string, help: string, ...body: (Node | null)[]) =>
    h("section", { class: "nj-step", id, "aria-labelledby": `h${id}` },
      h("div", { class: "nj-num", "aria-hidden": "true" }, n),
      h("div", { style: "min-width:0" }, h("h2", { id: `h${id}` }, title), h("p", { class: "nj-help" }, help), ...body));

  const s1 = step("s1", "1", c.step1, c.step1Help,
    personal ? h("p", { class: "nj-plan", role: "note" }, c.personalPlan) : null,
    h("div", { class: "nj-row" }, h("label", { for: "client", class: "sr-only" }, c.clientLabel), select, addBtn),
    clientErr, addForm);
  const s2 = step("s2", "2", h("label", { for: "problem" }, c.step2), c.step2Help, problem, problemErr);
  const s3 = step("s3", "3", c.step3, c.step3Help,
    twoVersionsBox(), industryHint, zone.el,
    h("div", { class: "nj-more" }, draftEmail),
    typesList());
  const s4 = step("s4", "4", c.step4, c.step4Help, people, askFirst, me ? h("p", { class: "nj-help" }, c.notYou(me.name.split(" ")[0])) : null, reviewErr);
  const more = h("details", { class: "nj-opts" }, h("summary", {}, c.more), h("div", { class: "nj-opts__body" }, checkSwitch, aiChoice));

  const form = h("form", { id: "jobForm", novalidate: true },
    s1, s2, s3, s4, more,
    h("div", { class: "nj-go" },
      startBtn ?? bigLink(c.connectAiFirst, "/settings#helpers"),
      h("p", {}, c.startNote))) as HTMLFormElement;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!startBtn) return;
    const missing: HTMLElement[] = [];
    clientErr.classList.toggle("is-on", !clientId);
    if (!clientId) missing.push(select);
    const pOk = problem.value.trim().length >= 6;
    problemErr.classList.toggle("is-on", !pOk);
    problem.setAttribute("aria-invalid", String(!pOk));
    if (!pOk) missing.push(problem);
    reviewErr.classList.toggle("is-on", !reviewerId);
    if (!reviewerId) missing.push(people);
    if (missing.length) {
      (missing[0].querySelector<HTMLElement>("input") ?? missing[0]).focus();
      toast(c.missing, "!");
      return;
    }
    const restore = busy(startBtn, c.starting);
    try {
      const hasFiles = zone.uploads.some((u) => u.state === "ready");
      const body: Record<string, unknown> = { client_id: clientId, problem: problem.value.trim(), reviewer_id: reviewerId, files_complete: hasFiles, check_every_number: checkAll };
      if (draftId) body.draft_job_id = draftId;
      if (recheckOf) body.recheck_of_job_id = recheckOf;
      if (aiVendor && connected.length > 1) body.ai_vendor = aiVendor;
      const r = await api.post<{ job: { id: string } }>(paths.jobs(), body, startKey);
      delete kept.problem;
      const clientName = clients.find((x) => x.id === clientId)?.name ?? "";
      const reviewer = people.querySelector<HTMLInputElement>("input:checked")?.parentElement?.querySelector("span")?.textContent ?? "";
      modal({
        title: c.startedTitle(clientName), closeLabel: copy.shell.close,
        body: [h("p", {}, hasFiles ? c.filesBeingChecked : c.noFilesYet), h("p", {}, c.willReview(reviewer))],
        actions: [{ label: c.backHome, onClick: () => ctx.navigate("/") }, { label: c.seeJob, primary: true, onClick: () => ctx.navigate(`/jobs/${encodeURIComponent(r.job.id)}`) }],
      });
    } catch (err) {
      if (err instanceof ApiError && err.status === 422 && Object.keys(err.fieldErrors).length) toast(c.missing, "!");
      else toast(plain(err), "✕");
    } finally {
      restore();
    }
  });

  const recheckNote = recheckOf ? h("p", { class: "nj-help", "data-recheck-of": recheckOf }, `${c.recheckOf} `,
    h("a", { href: `/jobs/${encodeURIComponent(recheckOf)}` }, recheckOf), `. ${c.recheckWhy}`) : null;
  if (recheckOf) {
    void api.get<Record<string, unknown>>(paths.job(recheckOf)).then((r) => {
      const job = (r.job ?? r) as Record<string, unknown>;
      const link = recheckNote?.querySelector("a");
      if (link && typeof job.code === "string" && job.code) link.textContent = job.code;
      if (!problem.value.trim() && typeof job.problem === "string") {      // a copy of the problem (11 §7.8)
        problem.value = job.problem;
        kept.problem = problem.value;
        s2.classList.toggle("is-done", problem.value.trim().length >= 6);
      }
    }).catch(() => { /* the link stays as the job id; Start job still sends it and the server decides */ });
  }

  mount(ctx.main, h("h1", {}, c.h1), h("p", { class: "lede" }, c.lede), recheckNote, form);

  api.get<{ items: Record<string, unknown>[] }>(paths.clients()).then((r) => {
    clients = r.items.map((x) => normalizeClient(x, (code) => copy.countries[code] ?? code));
    fillClients();
    if (clientId && clients.some((x) => x.id === clientId)) { s1.classList.add("is-done"); void loadReviewers(); zone.refresh(); }
    else clientId = "";
  }).catch((err) => { clientErr.textContent = plain(err); clientErr.classList.add("is-on"); });
}

/** Inline "+ Add client" form (05 §6.3 step 1; clients.create). Industry is asked once per client (R-008). */
function addClientForm(isAdmin: boolean, onSaved: (c: Client) => void, onCancel: () => void): HTMLElement {
  const nc = c.nc;
  const name = h("input", { class: "input", id: "ncName", autocomplete: "off", placeholder: nc.namePh }) as HTMLInputElement;
  const country = h("select", { class: "select", id: "ncCountry" }, h("option", { value: "US" }, nc.us), h("option", { value: "IN" }, nc.india)) as HTMLSelectElement;
  const industry = h("select", { class: "select", id: "ncIndustry" }, h("option", { value: "" }, nc.chooseIndustry), ...c.industries.map((i) => h("option", { value: i }, i))) as HTMLSelectElement;
  const what = h("input", { class: "input", id: "ncWhat", autocomplete: "off", placeholder: nc.whatPh }) as HTMLInputElement;
  const year = h("select", { class: "select", id: "ncYear" }, ...c.months.map((m, i) => h("option", { value: String(i + 1) }, m))) as HTMLSelectElement;
  const money = h("select", { class: "select", id: "ncMoney" }, h("option", { value: "USD" }, nc.dollar), h("option", { value: "INR" }, nc.rupee)) as HTMLSelectElement;
  const grouping = h("select", { class: "select", id: "ncNum" }, h("option", { value: "3-3" }, nc.western), h("option", { value: "2-2-3" }, nc.lakh)) as HTMLSelectElement;
  const dates = h("select", { class: "select", id: "ncDates" }, h("option", { value: "MDY" }, nc.mdy), h("option", { value: "DMY" }, nc.dmy)) as HTMLSelectElement;
  const test = h("input", { type: "checkbox", id: "ncTest" }) as HTMLInputElement;
  const sources = sourcesEditor();
  // Dashboard style (09 §4.5): code suggests one from the industry and "what they do"; the person confirms or changes it.
  const style = h("select", { class: "select", id: "ncStyle", "data-action": "new-job#dashboard-style" }) as HTMLSelectElement;
  let styleTouched = false;
  style.addEventListener("change", () => { styleTouched = true; });
  const loadStyles = async () => {
    try {
      const r = await api.get<{ styles: { id: string; label: string }[]; suggested: string }>(paths.dashboardStyles(industry.value, what.value.trim()));
      const keep = styleTouched ? style.value : r.suggested;
      style.replaceChildren(...r.styles.map((s) => h("option", { value: s.id }, s.id === r.suggested ? `${s.label} ${nc.styleSuggested}` : s.label)));
      style.value = keep;
    } catch { /* the server suggests one on save */ }
  };
  industry.addEventListener("change", loadStyles);
  what.addEventListener("change", loadStyles);
  void loadStyles();
  const err = h("p", { class: "nj-err", role: "alert" });
  const syncCountry = () => {
    const india = country.value === "IN";
    year.value = india ? "4" : "1";
    money.value = india ? "INR" : "USD";
    grouping.value = india ? "2-2-3" : "3-3";
    dates.value = india ? "DMY" : "MDY";
  };
  country.addEventListener("change", syncCountry);
  syncCountry();
  const lbl = (id: string, t: string, el: HTMLElement) => h("div", {}, h("label", { class: "lbl", for: id }, t), el);
  const save = h("button", { type: "button", class: "btn btn--secondary btn--lg" }, nc.save) as HTMLButtonElement;
  save.addEventListener("click", async () => {
    err.classList.remove("is-on");
    if (!name.value.trim()) { err.textContent = nc.nameErr; err.classList.add("is-on"); name.focus(); return; }
    if (!industry.value) { err.textContent = nc.industryErr; err.classList.add("is-on"); industry.focus(); return; }
    const restore = busy(save, nc.save);
    try {
      const r = await api.post<{ client?: Record<string, unknown> }>(paths.clients(), {
        name: name.value.trim(), country: country.value, industry_group: industry.value, what_they_do: what.value.trim(),
        fy_start_month: year.value, currency: money.value,
        locale: { grouping: grouping.value, decimal: ".", date_order: dates.value },
        ...(test.checked ? { is_synthetic: true } : {}),
        ...(style.value ? { dashboard_pack: style.value } : {}),
        sources: sources.value(),
      });
      onSaved(normalizeClient(r.client ?? (r as Record<string, unknown>), (code) => copy.countries[code] ?? code));
    } catch (e) { err.textContent = plain(e); err.classList.add("is-on"); }
    finally { restore(); }
  });
  return h("div", { class: "nj-add", id: "addClient" },
    h("div", { class: "grid3" }, lbl("ncName", nc.name, name), lbl("ncCountry", nc.country, country), lbl("ncIndustry", nc.industry, industry)),
    h("div", { class: "grid3", style: "margin-top:var(--sp-4)" }, lbl("ncWhat", nc.what, what), lbl("ncYear", nc.yearStarts, year)),
    h("div", { style: "margin-top:var(--sp-4)" }, lbl("ncStyle", nc.style, style), h("p", { class: "nj-help" }, nc.styleHelp)),
    h("details", { class: "nj-style" }, h("summary", {}, nc.numberStyle), h("p", { class: "nj-help" }, nc.numberStyleHelp),
      h("div", { class: "grid3" }, lbl("ncMoney", nc.money, money), lbl("ncNum", nc.numbers, grouping), lbl("ncDates", nc.dates, dates))),
    h("div", { style: "margin-top:var(--sp-4)" }, sources.el),
    isAdmin ? h("label", { class: "nj-check" }, test, nc.test) : null,
    err,
    h("div", { class: "nj-row", style: "margin-top:var(--sp-4)" }, save, h("button", { type: "button", class: "nj-link", onclick: onCancel }, copy.shell.cancel)));
}
