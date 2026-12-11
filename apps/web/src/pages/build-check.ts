// "Can we build this?" (05 §6, CLAUDE.md §0 items 5-6, §9.2 items 121, 127; development-and-testing/design/mockups-v3/build-check.html).
// /build-checks: the builders' queue (action buildChecks.list, data-action build-check#list).
// /build-checks/:id: the card (buildChecks.get, build-check#view) and the answer (buildCheck.answer,
// build-check#answer). Builders and admins only. The card never names the client. Answers are "Yes, we can
// build it" or "Not now"; the server checks every value again and makes every figure. The suggested build time
// is code's suggestion with its basis; the builder confirms or changes it.

import { h, mount, toast, busy, bigButton, bigLink, quiet, modal, formatDate } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { paths } from "../api/paths";
import type { Ctx } from "../app";
import { copy } from "../copy.en";
import { errorState, loadingState, recBlock } from "../ui";

const c = copy.buildCheck;
type Filter = "waiting" | "answered" | "all";

type Row = {
  buildCheckId: string; name: string; industry: string; country: string; kindsText: string; hardware: boolean;
  status: string; statusText: string; askedAt: string | null; answerBy: string | null; hoursLeft: string | null;
  answer: string | null; answerText: string | null;
};
type ListView = { checks: Row[]; message: string; counts: Record<string, string> };
type Proof = { kind: string; display: string | null; source: string };
type Rec = { optionKey: string; label: string; strength: "strong" | "moderate" | "weak"; why: string | null; proof: Proof[]; wouldChangeIf: string | null };
type Answer = {
  answer: string; label: string; reason: string | null; by: string; at: string | null; followed: boolean | null; recommended: string | null;
  weeks?: string; cost?: string; running?: string; team?: string; risks?: string; reuse?: string;
  estimate?: { weeksLow: string; weeksHigh: string; costLow: string; costHigh: string; runningMonthly: string; currency: string };
};
type Card = Row & {
  problem: string | null; scale: { label: string; display: string; tag: string }[]; whatItDoes: string[];
  users: { role: string; use: string }[]; dataIn: { system: string; what: string }[]; dataOut: { what: string; to: string }[];
  integrations: { system: string; direction: string; method: string; note: string }[];
  hardware: { kind: string; what: string }[] | boolean; aiParts: { what: string; personApproves: string }[];
  outOfScope: string[]; questions: string[];
  reuse: { pastBuilds: { ref: string; why: string }[]; components: { ref: string; how: string }[]; noneFound: boolean };
  suggestedBuildTime: { low: string; high: string; text: string } | null; typicalEffort: { text: string } | null;
  answerOptions: { key: string; label: string; help: string }[]; recommendation: Rec | null;
  estimateRules: { currency: string; weeksMax: string; costMax: string }; answer: Answer | null; canChange: boolean;
};

const isBuilder = (ctx: Ctx) => !!ctx.me && ctx.me.roles.some((r) => r === "builder" || r === "admin");

function notAllowed(ctx: Ctx): void {
  mount(ctx.main, h("div", { class: "b-col" }, h("h1", { tabindex: "-1" }, c.pageTitle),
    h("div", { class: "b-card b-card--strong", style: "margin-top:24px" }, h("p", {}, h("b", {}, c.notAllowed)),
      h("p", { class: "b-meta" }, c.notAllowedHelp), h("p", { style: "margin-top:16px" }, bigLink(c.backHome, "/")))));
}

/* ---------------------------------------------------------------- the list */

export function buildChecks(ctx: Ctx): void {
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "b-page";
  if (!isBuilder(ctx)) { notAllowed(ctx); return; }
  let filter: Filter = (["waiting", "answered", "all"].includes(ctx.query.get("filter") ?? "") ? ctx.query.get("filter") : "waiting") as Filter;
  mount(ctx.main, loadingState());

  async function load(): Promise<void> {
    const v = await api.get<ListView>(paths.buildChecks(filter));
    const buttons = (["waiting", "answered", "all"] as Filter[]).map((f) => h("button", {
      type: "button", "aria-pressed": String(f === filter), "data-f": f,
      onclick: () => { filter = f; void load().then(() => ctx.main.querySelector<HTMLElement>(`[data-f="${f}"]`)?.focus()); },
    }, c.count(c.filters[f], v.counts?.[f] ?? "0")));
    const list = v.checks.length
      ? h("ul", { class: "b-list" }, ...v.checks.map((r) => h("li", {}, h("a", { class: "b-row", href: `/build-checks/${encodeURIComponent(r.buildCheckId)}` },
          h("span", {},
            h("span", { class: "b-row__name" }, r.name),
            h("span", { class: "b-row__sub" }, `${r.industry} · ${r.country}`),
            h("span", { class: "b-row__sub" }, r.kindsText),
            h("span", { class: "b-row__sub" }, [c.asked(formatDate(r.askedAt)), r.hoursLeft ? c.hoursLeft(r.hoursLeft) : ""].filter(Boolean).join(" · "))),
          h("span", { class: "b-row__st" }, r.answerText ? `✓ ${r.answerText}` : r.statusText)))))
      : h("p", { class: "b-empty" }, v.message);
    mount(ctx.main, h("div", { class: "b-col", "data-action": "build-check#list" },
      h("h1", { tabindex: "-1" }, c.pageTitle), h("p", { class: "b-lede" }, c.lede),
      h("div", { class: "b-filter", role: "group", "aria-label": c.filterLabel }, ...buttons), list));
  }
  load().catch((err) => errorState(ctx.main, c.pageTitle, err, () => void load()));
}

/* ---------------------------------------------------------------- one card */

const ul = (items: (string | Node)[]) => items.length
  ? h("ul", { class: "b-ul" }, ...items.map((x) => h("li", {}, x)))
  : h("p", { class: "b-none" }, c.none);
const sec = (n: string, title: string, ...body: (Node | null)[]) =>
  h("section", { class: "b-sec", "aria-labelledby": `b-h${n}` }, h("h2", { id: `b-h${n}` }, h("span", { class: "b-n", "aria-hidden": "true" }, n), title), ...body);
const recView = (r: Rec) => ({ label: r.label, strength: r.strength, why: r.why ?? "", changeMind: r.wouldChangeIf,
  proof: r.proof.map((p) => ({ display: p.display ?? "", source: p.source })) });

export function buildCheckCard(ctx: Ctx): void {
  const id = ctx.params.id;
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "b-page";
  if (!isBuilder(ctx)) { notAllowed(ctx); return; }
  mount(ctx.main, loadingState());

  async function load(editing = false): Promise<void> {
    const card = await api.get<Card>(paths.buildCheck(id));
    ctx.setTitle(`${card.name} · ${c.pageTitle}`);
    draw(card, editing);
  }

  function draw(card: Card, editing: boolean): void {
    const hw = Array.isArray(card.hardware) ? card.hardware : [];
    const head = [
      h("a", { class: "b-back", href: "/build-checks" }, c.back),
      h("h1", { tabindex: "-1" }, card.name),
      h("p", { class: "b-meta" }, `${card.industry} · ${card.country} · ${card.kindsText}`),
      h("p", { class: "b-meta" }, card.answer ? c.answeredLine(card.answer.by, formatDate(card.answer.at)) : c.waitingLine(formatDate(card.askedAt))),
    ];
    const about = [
      sec("1", c.s1, h("div", { class: "b-card" }, h("p", {}, card.problem ?? ""))),
      sec("2", c.s2, h("div", { class: "b-card" }, h("ul", { class: "b-scale" }, ...card.scale.map((s) => h("li", {}, h("span", {}, s.label), h("b", {}, `${s.display} `, h("span", { class: "tag" }, s.tag))))))),
      sec("3", c.s3, h("div", { class: "b-card" }, h("div", { class: "b-grid" },
        h("div", {}, h("h3", {}, c.whatItDoes), ul(card.whatItDoes)),
        h("div", {}, h("h3", {}, c.users), ul(card.users.map((u) => h("span", {}, h("b", {}, `${u.role}: `), u.use)))),
        h("div", {}, h("h3", {}, c.dataIn), ul(card.dataIn.map((d) => h("span", {}, h("b", {}, `${d.system}: `), d.what)))),
        h("div", {}, h("h3", {}, c.dataOut), ul(card.dataOut.map((d) => `${d.what} → ${d.to}`))),
        h("div", {}, h("h3", {}, c.connections), ul(card.integrations.map((d) => h("span", {}, h("b", {}, `${d.system}: `), `${d.direction}, ${d.method}`)))),
        h("div", {}, h("h3", {}, c.hardware), ul(hw.map((d) => h("span", {}, h("b", {}, `${d.kind}: `), d.what)))),
        h("div", {}, h("h3", {}, c.aiParts), ul(card.aiParts.map((d) => h("span", {}, `${d.what}. `, h("b", {}, `${c.approves} `), d.personApproves)))),
        h("div", {}, h("h3", {}, c.notIncluded), ul(card.outOfScope))))),
      sec("4", c.s4, h("div", { class: "b-card" }, ul(card.questions))),
      sec("5", c.s5, h("div", { class: "b-card" }, h("div", { class: "b-grid" },
        h("div", {}, h("h3", {}, c.pastBuilds), card.reuse.pastBuilds.length ? ul(card.reuse.pastBuilds.map((p) => `${p.ref}: ${p.why}`)) : h("p", { class: "b-none" }, c.noPast)),
        h("div", {}, h("h3", {}, c.parts), ul(card.reuse.components.map((p) => `${p.ref}: ${p.how}`)))))),
    ];
    if (card.answer && !editing) {
      const a = card.answer;
      const rows: [string, string | null | undefined][] = a.answer === "yes"
        ? [[c.sumWeeks, a.weeks], [c.sumCost, a.cost], [c.sumRunning, a.running], [c.sumTeam, a.team], [c.sumRisks, a.risks], [c.sumReuse, a.reuse]]
        : [[c.sumReason, a.reason]];
      if (a.recommended) rows.push([c.sumRec, `${copy.fixes.answerWords[a.recommended] ?? a.recommended}${a.followed ? c.sumSame : ""}`]);
      if (a.answer === "yes" && a.reason) rows.push([c.sumReason, a.reason]);
      rows.push([c.sumBy, `${a.by}, ${formatDate(a.at)}`]);
      mount(ctx.main, h("div", { class: "b-col", "data-action": "build-check#view" }, ...head, ...about,
        sec("6", c.s6, h("div", { class: "b-card b-card--strong" }, h("p", { class: "b-done" }, a.label),
          h("ul", { class: "b-sum" }, ...rows.map(([k, v]) => h("li", {}, h("span", {}, k), h("span", {}, v ?? "")))),
          card.canChange ? h("div", { class: "b-actions" }, quiet(c.change, () => draw(card, true)), h("span", { class: "b-meta" }, c.changeHelp)) : null),
          card.recommendation ? h("details", { class: "b-card", style: "margin-top:16px" }, h("summary", {}, c.recTitle), recBlock(recView(card.recommendation))) : null)));
      return;
    }
    form(card, head, about, editing);
  }

  function form(card: Card, head: Node[], about: Node[], editing: boolean): void {
    const pre = editing ? card.answer : null;
    const cur = card.estimateRules.currency;
    const curWords = c.currencies[cur] ?? cur;
    const recKey = card.recommendation?.optionKey ?? null;
    const input = (idv: string, value = "", attrs: Record<string, string> = {}) =>
      h("input", { id: idv, inputmode: "numeric", autocomplete: "off", value, ...attrs }) as HTMLInputElement;
    const area = (idv: string, value = "") => { const t = h("textarea", { id: idv, maxlength: "500", rows: "3" }) as HTMLTextAreaElement; t.value = value; return t; };
    const errEl = (idv: string) => h("span", { class: "pg3-field__err", id: `${idv}-e` });
    const fieldBox = (idv: string, label: string, control: HTMLElement, full = false, help?: string) => {
      control.setAttribute("aria-describedby", `${idv}-e`);
      return h("div", { class: `pg3-field${full ? " b-full" : ""}` }, h("label", { for: idv }, label), help ? h("small", {}, help) : null, control, errEl(idv));
    };
    const pair = (idv: string, label: string, lo: string, hi: string) => h("div", { class: "pg3-field" },
      h("span", { class: "pg3-field__l", id: `${idv}-l` }, label),
      h("div", { class: "b-pair" }, input(`${idv}-lo`, lo, { "aria-label": `${label}, ${c.from}` }), h("span", {}, `${c.from} – ${c.to}`), input(`${idv}-hi`, hi, { "aria-label": `${label}, ${c.to}` })),
      errEl(idv));
    const est = pre?.estimate;
    const sug = card.suggestedBuildTime;
    const radios = card.answerOptions.map((o) => h("label", { class: "b-opt" },
      h("input", { type: "radio", name: "ans", value: o.key, checked: pre?.answer === o.key }), h("b", {}, o.label), h("span", {}, o.help)));
    const estSec = sec("7", c.s7,
      sug || card.typicalEffort ? h("div", { class: "b-card b-suggest" },
        sug ? h("p", {}, h("b", {}, sug.text)) : null,
        card.typicalEffort ? h("p", { class: "b-meta" }, card.typicalEffort.text) : null) : null,
      h("div", { class: "b-card" }, h("div", { class: "b-fields" },
        pair("b-wk", c.weeks, est?.weeksLow ?? sug?.low ?? "", est?.weeksHigh ?? sug?.high ?? ""),
        pair("b-cost", c.cost(curWords), est?.costLow ?? "", est?.costHigh ?? ""),
        fieldBox("b-run", c.running(curWords), input("b-run", est?.runningMonthly ?? "")),
        fieldBox("b-team", c.team, h("input", { id: "b-team", maxlength: "200", value: pre?.team ?? "" }), false, c.teamHint),
        fieldBox("b-risks", c.risks, area("b-risks", pre?.risks ?? ""), true),
        fieldBox("b-reuse", c.reuse, area("b-reuse", pre?.reuse ?? ""), true))));
    estSec.id = "b-est";
    const whySec = sec("7", c.s7no, h("div", { class: "b-card" }, fieldBox("b-why", c.why, area("b-why", pre?.answer === "not_now" ? pre.reason ?? "" : ""))));
    whySec.id = "b-notnow";
    const diffSec = sec("8", c.s8, h("div", { class: "b-card" },
      fieldBox("b-reason", c.reason(copy.fixes.answerWords[recKey ?? ""] ?? ""), area("b-reason", pre?.answer === "yes" ? pre.reason ?? "" : ""))));
    diffSec.id = "b-diff";
    const alert = h("p", { class: "b-alert", role: "alert" });
    const send = bigButton(c.send, { type: "submit" });
    const formEl = h("form", { novalidate: true, "data-action": "build-check#answer" },
      sec("6", c.s6, h("fieldset", { class: "b-fs" }, h("legend", { class: "sr-only" }, c.pageTitle), h("div", { class: "b-opts" }, ...radios)),
        card.recommendation ? h("div", { style: "margin-top:20px" }, recBlock(recView(card.recommendation))) : h("p", { class: "b-meta" }, c.noRec)),
      estSec, whySec, diffSec,
      h("p", { class: "b-note" }, h("span", { "aria-hidden": "true" }, "!"), h("span", {}, c.note)),
      h("div", { class: "b-actions" }, send, editing ? quiet(c.cancel, () => draw(card, false)) : null),
      alert) as HTMLFormElement;
    mount(ctx.main, h("div", { class: "b-col", "data-action": "build-check#view" }, ...head, ...about, formEl));

    const val = (idv: string) => (ctx.main.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#${idv}`)?.value ?? "").trim();
    const pick = () => formEl.querySelector<HTMLInputElement>('input[name="ans"]:checked')?.value ?? null;
    const sync = () => {
      const p = pick();
      estSec.hidden = p !== "yes";
      whySec.hidden = p !== "not_now";
      diffSec.hidden = !p || !recKey || p === recKey;
    };
    formEl.addEventListener("change", sync);
    sync();

    formEl.addEventListener("submit", (e) => {
      e.preventDefault();
      formEl.querySelectorAll(".pg3-field__err").forEach((x) => { x.textContent = ""; });
      formEl.querySelectorAll("[aria-invalid]").forEach((x) => x.removeAttribute("aria-invalid"));
      alert.textContent = "";
      const p = pick();
      if (!p) { alert.textContent = c.pick; formEl.querySelector<HTMLInputElement>('input[name="ans"]')?.focus(); return; }
      const errs: string[] = [];
      const bad = (box: string, inputId: string, msg: string) => {
        const el = ctx.main.querySelector(`#${box}-e`);
        if (el && !el.textContent) el.textContent = msg;
        ctx.main.querySelector(`#${inputId}`)?.setAttribute("aria-invalid", "true");
        errs.push(inputId);
      };
      const whole = /^\d{1,4}$/;
      const amount = /^\d{1,13}(\.\d{1,2})?$/;
      const body: Record<string, string> = { answer: p };
      if (p === "yes") {
        const wlo = val("b-wk-lo"), whi = val("b-wk-hi");
        if (!whole.test(wlo) || !whole.test(whi)) bad("b-wk", whole.test(wlo) ? "b-wk-hi" : "b-wk-lo", c.errWhole);
        const clo = val("b-cost-lo").replace(/,/g, ""), chi = val("b-cost-hi").replace(/,/g, "");
        if (!amount.test(clo) || !amount.test(chi)) bad("b-cost", amount.test(clo) ? "b-cost-hi" : "b-cost-lo", c.errAmount);
        const run = val("b-run").replace(/,/g, "");
        if (!amount.test(run)) bad("b-run", "b-run", c.errRunning);
        if (val("b-team").length < 3) bad("b-team", "b-team", c.errTeam);
        if (val("b-risks").length < 3) bad("b-risks", "b-risks", c.errRisks);
        if (val("b-reuse").length < 3) bad("b-reuse", "b-reuse", c.errReuse);
        Object.assign(body, { weeks_low: wlo, weeks_high: whi, cost_low: clo, cost_high: chi, running_monthly: run,
          team: val("b-team"), risks: val("b-risks"), reuse: val("b-reuse") });
      } else if (val("b-why").length < 3) bad("b-why", "b-why", c.errWhy);
      if (p === "not_now") body.reason = val("b-why");
      if (recKey && p !== recKey) {
        const r = val("b-reason");
        if (r.length < 3 || r.length > 300) bad("b-reason", "b-reason", c.errReason);
        else if (p === "yes") body.reason = r;
        else body.reason = `${val("b-why")} ${r}`.trim().slice(0, 300);
      }
      if (errs.length) { alert.textContent = c.fix(String(errs.length)); ctx.main.querySelector<HTMLElement>(`#${errs[0]}`)?.focus(); return; }
      const words = copy.fixes.answerWords[p] ?? p;
      const line = p === "yes"
        ? c.confirmLine(words, `${body.weeks_low}–${body.weeks_high}`, `${body.cost_low}–${body.cost_high}`, body.running_monthly, curWords)
        : c.confirmNotNow(words);
      modal({
        title: c.confirmTitle, closeLabel: copy.shell.close, body: [h("p", {}, line)],
        actions: [{ label: c.goBack }, {
          label: c.send, primary: true,
          onClick: async () => {
            const restore = busy(send, c.sending);
            try {
              const res = await api.post<{ message?: string }>(paths.buildCheckAnswer(id), body);
              toast(res.message ?? c.saved);
              await load();
            } catch (err) {
              alert.textContent = plain(err);
              restore();
            }
          },
        }],
      });
    });
  }

  load().catch((err) => errorState(ctx.main, c.pageTitle, err, () => void load()));
}
