// One fix, inside our team (05 §6, CLAUDE.md §0 item 4, §9.2 items 118, 120, 121, 127; development-and-testing/design/mockups-v3/solution.html).
// /solutions/:id: where it stands (build-check status, shown to the client or not, remind Tivor engineering:
// action buildCheck.remind, data-action solution#remind), the story in the client's fixed order (solutions.get,
// solution#view), and the what-if (projection.preview, solution#projection): the server works out every figure
// for a scenario or for assumption values the person picks inside their allowed range. Payback and the build
// estimate arrive only for builders, admins and reviewers (C7 #2). Builders never open this page; they use the
// build-check card.

import { h, mount, toast, busy, bigButton, formatDate } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { paths } from "../api/paths";
import type { Ctx } from "../app";
import { copy } from "../copy.en";
import { errorState, loadingState, recBlock } from "../ui";

const c = copy.fixes;

type Output = { id: string; state: string; display: string | null; beforeDisplay: string | null; copyKey: string | null; tag: string; internal: boolean };
type Lever = { min: string; max: string; step: string; presets: Record<string, string> };
type Assumption = { leverId: string; label: string; min: string; max: string; step: string; presets: Record<string, string>; sources?: { label?: string; title?: string }[]; why?: string | null };
type Part = { key: string; number?: string; title?: string; text?: string | null; steps?: string[]; whatItDoes?: string[]; before?: string | null;
  after?: string | null; name?: string; kinds?: string[]; waiting?: string; note?: string; button?: string; fallback?: string;
  liveIn?: string | null; whatsIncluded?: string[]; whatsIncludedHeading?: string; extra?: string | null; shown?: boolean };
type RecRaw = { options?: { key: string; label: string }[]; recommendation?: { optionKey: string; strength: "strong" | "moderate" | "weak" };
  why?: string; proof?: { printedValue?: string | null; source?: string }[]; whatWouldChangeOurMind?: { wouldChangeIf?: string | null } };
type Sol = {
  solutionId: string; jobId: string; name: string | null; clientVisible: boolean; status?: string; statusLabel?: string;
  story: Part[]; recommendation: RecRaw | null;
  projection: { spec: { levers: Record<string, Lever> }; note: string; assumptions: Assumption[]; expected?: { outputs: Output[] } } | null;
  buildCheck?: { buildCheckId: string; status: string; answer: string | null; openedAt: string; answeredAt: string | null;
    estimate?: { weeksLow: string; weeksHigh: string; costLow: string; costHigh: string; runningMonthly: string } | null } | null;
};
type SolView = { ready: boolean; solution: Sol | null; note: string; quoteRequestTo?: string };
type Preview = { scenario: string; outputs: Output[]; note: string; redeployOrReduce?: string };

function outputRow(o: Output): HTMLElement {
  const value = o.display
    ? (o.beforeDisplay ? c.beforeAfter(o.beforeDisplay, o.display) : o.display)
    : (c.states[o.copyKey ?? o.state] ?? "");
  return h("li", { "data-out": o.id }, h("span", {}, c.outputs[o.id] ?? o.id), h("b", {}, value, " ", h("span", { class: "tag" }, o.tag)));
}

function recFrom(r: RecRaw | null) {
  if (!r?.recommendation) return null;
  const label = r.options?.find((o) => o.key === r.recommendation!.optionKey)?.label ?? r.recommendation.optionKey;
  return { label, strength: r.recommendation.strength, why: r.why ?? "", changeMind: r.whatWouldChangeOurMind?.wouldChangeIf ?? null,
    proof: (r.proof ?? []).map((p) => ({ display: p.printedValue ?? "", source: p.source ?? "" })) };
}

export function solution(ctx: Ctx): () => void {
  const id = ctx.params.id;
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "o-page";
  mount(ctx.main, loadingState());
  let timer: ReturnType<typeof setTimeout> | null = null;

  async function load(): Promise<void> {
    const v = await api.get<SolView>(paths.solution(id));
    if (!v.ready || !v.solution) { mount(ctx.main, h("h1", { tabindex: "-1" }, c.pageTitle), h("p", {}, v.note || c.notReady)); return; }
    draw(v.solution, v.quoteRequestTo ?? "info@tivor.us");
  }

  function draw(s: Sol, quoteTo: string): void {
    ctx.setTitle(`${s.name ?? c.pageTitle} · ${c.pageTitle}`);
    const bc = s.buildCheck ?? null;
    const me = ctx.me;
    const waiting = bc?.status === "waiting";
    const mayRemind = waiting && !!me && me.roles.some((r) => r === "admin" || r === "analyst");
    const est = bc?.estimate;
    const facts = h("ul", { class: "o-facts" },
      h("li", {}, h("span", {}, c.shownQ), h("span", {}, s.clientVisible ? c.yes : c.notYet)),
      h("li", {}, h("span", {}, c.engineering), h("span", {}, bc?.answer
        ? c.answered(c.answerWords[bc.answer] ?? bc.answer, formatDate(bc.answeredAt))
        : c.asked(formatDate(bc?.openedAt ?? null)))),
      est ? h("li", {}, h("span", {}, c.estimateTitle), h("span", {}, c.estimateLine(c.weeks(est.weeksLow, est.weeksHigh), est.costLow, est.costHigh, est.runningMonthly))) : null);
    const remindBox = h("div", { class: "o-main", "data-action": "solution#remind" });
    if (mayRemind && bc) {
      const btn = bigButton(c.remind);
      btn.addEventListener("click", async () => {
        const restore = busy(btn, c.remind);
        try {
          const r = await api.post<{ message?: string }>(paths.buildCheckRemind(bc.buildCheckId), {});
          mount(remindBox, h("p", { class: "o-basis", role: "status" }, r.message ?? c.reminded));
        } catch (err) { restore(); toast(plain(err), "✕"); }
      });
      mount(remindBox, btn, h("span", { class: "o-basis" }, c.remindHelp));
    }
    const where = h("section", { class: "o-sec", "aria-labelledby": "o-st" }, h("h2", { id: "o-st" }, c.whereTitle),
      h("div", { class: `o-card${waiting ? " o-card--strong" : ""}` }, h("p", {}, h("b", {}, s.statusLabel ?? "")), facts, mayRemind ? remindBox : null));

    const rec = recFrom(s.recommendation);
    const parts = s.story.map((p, i) => {
      const body: (Node | string | null)[] = [];
      if (p.waiting) body.push(h("p", { class: "o-hidden" }, p.waiting));
      if (p.text) body.push(h("p", {}, p.text));
      if (p.steps?.length) body.push(h("ul", {}, ...p.steps.map((x) => h("li", {}, x))));
      if (p.name) body.push(h("p", {}, h("b", {}, p.name)));
      if (p.whatItDoes?.length) body.push(h("ul", {}, ...p.whatItDoes.map((x) => h("li", {}, x))));
      if (p.before || p.after) body.push(h("div", { class: "o-ba" }, h("div", {}, h("b", {}, `${c.before}: `), p.before ?? ""), h("div", {}, h("b", {}, `${c.after}: `), p.after ?? "")));
      if (p.key === "projection") body.push(h("p", { class: "o-basis" }, p.note ?? ""));
      if (p.liveIn) body.push(h("p", {}, p.liveIn));
      if (p.whatsIncluded?.length) body.push(h("p", {}, h("b", {}, p.whatsIncludedHeading ?? "")), h("ul", {}, ...p.whatsIncluded.map((x) => h("li", {}, x))));
      if (p.extra) body.push(h("p", {}, p.extra));
      if (p.button) body.push(h("div", { class: "o-cta" }, h("button", { type: "button", class: "btn btn--secondary", disabled: true }, p.button),
        h("span", { class: "o-basis" }, c.quoteHelp(quoteTo)), p.fallback ? h("span", { class: "o-basis" }, p.fallback) : null));
      return h("div", { class: "o-part" }, h("span", { class: "o-part__n", "aria-hidden": "true" }, p.number ?? String(i + 1)),
        h("div", {}, h("h3", {}, p.title ?? ""), ...body));
    });
    const story = h("section", { class: "o-sec", "aria-labelledby": "o-sy", "data-action": "solution#view" }, h("h2", { id: "o-sy" }, c.storyTitle),
      h("p", { class: "o-basis" }, c.storyIntro, s.clientVisible ? "" : ` ${c.storyHidden}`),
      rec ? recBlock(rec) : null,
      h("div", { class: "o-card" }, ...parts));

    mount(ctx.main,
      h("a", { class: "o-back", href: `/jobs/${encodeURIComponent(s.jobId)}` }, c.back),
      h("div", { class: "o-eyebrow" }, c.eyebrow), h("h1", { tabindex: "-1" }, s.name ?? ""),
      where, s.projection ? whatIf(s) : null, story);
  }

  function whatIf(s: Sol): HTMLElement {
    const p = s.projection!;
    let scenario: string | null = "expected";
    const values: Record<string, string> = {};
    for (const a of p.assumptions) values[a.leverId] = a.presets?.expected ?? a.min;
    const out = h("ul", { class: "o-out", "aria-live": "polite" }, ...(p.expected?.outputs ?? []).filter((o) => o.id !== "cost_of_waiting").map(outputRow));
    const note = h("p", { class: "o-basis" }, p.note);
    const err = h("p", { class: "pg3-field__err", role: "alert" });
    const sliders: HTMLInputElement[] = [];
    const scen = h("div", { class: "b-filter", role: "group", "aria-label": c.projScenarioLabel }, ...["cautious", "expected", "ambitious"].map((k) =>
      h("button", { type: "button", "aria-pressed": String(k === "expected"), "data-s": k, onclick: () => setScenario(k) }, c.projScenarios[k])));
    const rows = p.assumptions.map((a) => {
      const input = h("input", { type: "range", id: `lv-${a.leverId}`, min: a.min, max: a.max, step: a.step, value: values[a.leverId] }) as HTMLInputElement;
      const shown = h("output", { for: `lv-${a.leverId}` }, values[a.leverId]);
      input.addEventListener("input", () => {
        values[a.leverId] = input.value; shown.textContent = input.value; scenario = null;
        scen.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false"));
        schedule();
      });
      sliders.push(input);
      const src = (a.sources ?? []).map((x) => x.label ?? x.title ?? "").filter(Boolean).join("; ");
      return h("div", { class: "pg3-field o-lever" }, h("label", { for: `lv-${a.leverId}` }, a.label, " ", shown), input,
        src ? h("small", {}, `${c.projSources} ${src}`) : null);
    });
    function setScenario(k: string): void {
      scenario = k;
      scen.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.getAttribute("data-s") === k)));
      p.assumptions.forEach((a, i) => { const v = a.presets?.[k] ?? values[a.leverId]; values[a.leverId] = v; sliders[i].value = v; });
      schedule();
    }
    function schedule(): void {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => void run(), 250);
    }
    async function run(): Promise<void> {
      try {
        const r = await api.get<Preview>(paths.projection(s.solutionId, scenario, scenario ? {} : values));
        err.textContent = "";
        mount(out, ...r.outputs.filter((o) => o.id !== "cost_of_waiting").map(outputRow));
        note.textContent = [r.note, r.redeployOrReduce].filter(Boolean).join(" ");
      } catch (e) { err.textContent = plain(e); }
    }
    return h("section", { class: "o-sec", "aria-labelledby": "o-pj", "data-action": "solution#projection" },
      h("h2", { id: "o-pj" }, c.projTitle), h("div", { class: "o-card" }, scen, out, note,
        h("h3", { class: "o-sub" }, c.projAssumptions), ...rows, err));
  }

  load().catch((err) => errorState(ctx.main, c.pageTitle, err, () => void load()));
  return () => { if (timer) clearTimeout(timer); };
}

