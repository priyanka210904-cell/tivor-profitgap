// Block 7's interactive projection: the one place the browser computes (CLAUDE.md §9.2 item 24 exception; 04 §19.2b
// block 7; 09 §7.5). It runs only the registered formula set served with the spec after sign-in, through
// @tivor/projection (exact decimals, no eval, no Function), and only for outputs a client may see: payback and the
// money curve are internal (C7 #2) and never drawn here.
// At the three presets the browser's strings must equal the strings code served (self-test SELF-09). When the
// served inputs cannot be run here, the three served cases are shown as they are, with no sliders.

import { compute, Dec, canon, scenarioValues } from "../../../packages/js/projection/index.ts";
import type { ProjectionSpec } from "../../../packages/js/projection/index.ts";
import { copy } from "./copy.ts";
import { h, uid } from "./dom.ts";
import { words } from "./data.ts";
import type { ProjectionResultView, SolutionView } from "./types.ts";

export const SCENARIOS = ["cautious", "expected", "ambitious"] as const;
export type Scenario = (typeof SCENARIOS)[number];
export type OutLine = { id: string; label: string; before: string | null; value: string; note: string | null };

type ProjView = NonNullable<SolutionView["projection"]>;

/** The served spec in the evaluator's shape. The client spec has no build and no curve (C7 #2): an empty build and
 * a zero-month curve make the evaluator skip the internal money curve; its internal outputs are never shown. */
export function runnable(view: ProjView | null | undefined): ProjectionSpec | null {
  const sp = view?.spec as Record<string, unknown> | undefined;
  if (!sp || typeof sp !== "object" || !sp.levers || !Array.isArray(sp.outputs) || !sp.inputs) return null;
  const curve = (sp.curve as Record<string, unknown> | undefined) ?? { months: 0, ramp_months: 0, monthly_gain: "0", golive: "0", build_cost: "0", build_cost_low: "0", build_cost_high: "0", running_monthly: "0" };
  return { ...(sp as unknown as ProjectionSpec), build: (sp.build as Record<string, string> | undefined) ?? null, curve: curve as ProjectionSpec["curve"] };
}

function lineOf(o: { id: string; display?: string | null; before_display?: string | null; copy_key?: string | null; note_key?: string | null }, redeploy: string): OutLine {
  const value = o.display ?? (o.copy_key ? copy.outputCopy[o.copy_key] ?? copy.outputCopy.cannot_compute : copy.outputCopy.cannot_compute);
  return { id: o.id, label: copy.outputRows[o.id] ?? words(o.id), before: o.before_display ?? null, value, note: o.note_key === "redeploy_or_reduce" ? redeploy : null };
}

/** The client-visible output lines for lever values (browser maths). */
export function outputs(spec: ProjectionSpec, levers: Record<string, string>, redeploy: string = copy.redeploy): OutLine[] {
  const res = compute(spec, levers);
  return res.outputs.filter((o) => !o.internal).map((o) => lineOf(o, redeploy));
}

/** The served lines of one preset (code's strings). */
export function servedLines(r: ProjectionResultView | undefined, redeploy: string = copy.redeploy): OutLine[] {
  return (r?.outputs ?? []).filter((o) => !o.internal).map((o) => lineOf(o as Parameters<typeof lineOf>[0], redeploy));
}

/** SELF-09: at each preset, every browser string equals the served string. Returns the differences (no figures). */
export function presetMismatches(view: ProjView | null | undefined): string[] {
  const spec = runnable(view);
  if (!spec || !view) return [];
  const out: string[] = [];
  for (const sc of SCENARIOS) {
    const served = servedLines(view[sc]);
    if (!served.length) continue;
    let mine: OutLine[];
    try { mine = outputs(spec, scenarioValues(spec, sc)); } catch { out.push(`${sc}: the projection could not be worked out`); continue; }
    for (const s of served) {
      const m = mine.find((x) => x.id === s.id);
      if (!m || m.value !== s.value || (m.before ?? "") !== (s.before ?? "")) out.push(`${sc}: ${s.id} differs from the served string`);
    }
  }
  return out;
}

type Lever = { id: string; min: Dec; step: Dec; steps: number; label: string; source: string | null; presets: Record<string, string> };

function levers(spec: ProjectionSpec, view: ProjView): Lever[] {
  const out: Lever[] = [];
  for (const [id, lv] of Object.entries(spec.levers)) {
    const min = Dec.parse(lv.min), step = Dec.parse(lv.step), max = Dec.parse(lv.max);
    const n = parseInt(canon(max.sub(min).div(step)), 10);
    const a = (view.assumptions ?? []).find((x) => x.lever_id === id);
    out.push({ id, min, step, steps: Number.isFinite(n) && n > 0 ? n : 0, label: lv.display || words(id), source: a ? [a.text, a.source].filter(Boolean).join(" · ") : null, presets: lv.presets });
  }
  return out;
}

function valueAt(l: Lever, i: number): string {
  return canon(l.min.add(l.step.mul(Dec.int(i))));
}

function indexOf(l: Lever, v: string): number {
  const n = parseInt(canon(Dec.parse(v).sub(l.min).div(l.step)), 10);
  return Number.isFinite(n) ? Math.max(0, Math.min(l.steps, n)) : 0;
}

function resultsList(lines: OutLine[]): HTMLElement {
  return h("dl", { class: "pgd-outs", "data-projection-out": "1" }, ...lines.flatMap((l) => [
    h("dt", { class: "pgd-out__l" }, l.label),
    h("dd", { class: "pgd-out__v", "data-out": l.id }, l.before ? h("span", { class: "pgd-out__ba" }, `${l.before} → `) : null,
      h("span", { class: "pgd-fig pgd-fig--a" }, l.value, h("span", { class: "tag tag--a", "aria-hidden": "true" }, "A")),
      l.note ? h("span", { class: "pgd-out__note" }, ` ${l.note}`) : null),
  ]));
}

/** The projection widget for one solution. */
export function projectionWidget(view: ProjView): HTMLElement {
  const spec = runnable(view);
  const redeploy = view.redeploy_or_reduce ?? copy.redeploy;
  const box = h("div", { class: "pgd-proj" });
  const results = h("div", { class: "pgd-proj__results", "aria-live": "polite" });
  const group = h("div", { class: "pgd-seg", role: "radiogroup", "aria-label": copy.scenarioGroup });
  let current: Scenario = "expected";
  let lv: Lever[] = [];
  let values: Record<string, string> = {};
  const sliders: Record<string, HTMLInputElement> = {};
  const shown: Record<string, HTMLElement> = {};
  let live = !!spec;
  if (spec) {
    try { lv = levers(spec, view); values = scenarioValues(spec, current); outputs(spec, values, redeploy); } catch { live = false; }
  }

  const draw = (): void => {
    let lines: OutLine[];
    if (live && spec) {
      try { lines = outputs(spec, values, redeploy); } catch { lines = servedLines(view[current], redeploy); }
    } else lines = servedLines(view[current], redeploy);
    results.replaceChildren(resultsList(lines));
    for (const l of lv) {
      const v = values[l.id];
      if (sliders[l.id] && v !== undefined) {
        sliders[l.id].value = String(indexOf(l, v));
        sliders[l.id].setAttribute("aria-valuetext", v);
        shown[l.id].textContent = v;
      }
    }
    group.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b.getAttribute("data-scenario") === current)));
  };

  for (const sc of SCENARIOS) {
    const b = h("button", { type: "button", role: "radio", class: "pgd-seg__b", "data-scenario": sc, "aria-checked": String(sc === current) }, copy.scenarios[sc]);
    b.addEventListener("click", () => {
      current = sc;
      if (live && spec) values = scenarioValues(spec, sc);
      draw();
    });
    group.appendChild(b);
  }
  box.appendChild(group);

  if (live && spec) {
    const list = h("div", { class: "pgd-levers" });
    for (const l of lv) {
      const id = uid("pgd-lever");
      const input = h("input", { type: "range", id, min: "0", max: String(l.steps), step: "1", value: "0", class: "pgd-lever__range" }) as HTMLInputElement;
      input.addEventListener("input", () => {
        values = { ...values, [l.id]: valueAt(l, parseInt(input.value, 10) || 0) };
        draw();
      });
      sliders[l.id] = input;
      shown[l.id] = h("span", { class: "pgd-lever__val" }, "");
      list.appendChild(h("div", { class: "pgd-lever" },
        h("div", { class: "pgd-lever__top" }, h("label", { for: id }, l.label), shown[l.id]),
        input,
        l.source ? h("p", { class: "pgd-lever__src" }, `${copy.source}: ${l.source}`) : null));
    }
    box.appendChild(list);
  } else {
    box.appendChild(h("p", { class: "pgd-muted" }, copy.presetsOnly));
  }
  box.appendChild(results);
  box.appendChild(h("p", { class: "pgd-proj__note" }, view.note ?? copy.projectionNote));
  const as = view.assumptions ?? [];
  if (as.length) box.appendChild(h("div", { class: "pgd-assume" }, h("span", { class: "pgd-k" }, copy.assumptions),
    h("ul", {}, ...as.map((a) => h("li", {}, a.text ?? "", a.source ? h("span", { class: "pgd-muted" }, ` (${a.source})`) : null)))));
  draw();
  return box;
}

/** The 09 §6.2 shape that carries only code's three preset strings: shown as they are (no browser maths). */
export function presetsOnly(p: Record<string, unknown>): HTMLElement {
  const pd = (p.preset_displays as Record<string, Record<string, string>> | undefined) ?? {};
  const labels = new Map(((p.outputs as { id: string; label?: string }[]) ?? []).map((o) => [o.id, o.label ?? words(o.id)]));
  const box = h("div", { class: "pgd-proj" });
  const results = h("div", { class: "pgd-proj__results", "aria-live": "polite" });
  const group = h("div", { class: "pgd-seg", role: "radiogroup", "aria-label": copy.scenarioGroup });
  const draw = (sc: string): void => {
    const lines = Object.entries(pd[sc] ?? {}).map(([id, v]) => ({ id, label: labels.get(id) ?? copy.outputRows[id] ?? words(id), before: null, value: v, note: null }));
    results.replaceChildren(resultsList(lines));
    group.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b.getAttribute("data-scenario") === sc)));
  };
  for (const sc of SCENARIOS) {
    const b = h("button", { type: "button", role: "radio", class: "pgd-seg__b", "data-scenario": sc, "aria-checked": String(sc === "expected") }, copy.scenarios[sc]);
    b.addEventListener("click", () => draw(sc));
    group.appendChild(b);
  }
  box.append(group, h("p", { class: "pgd-muted" }, copy.presetsOnly), results, h("p", { class: "pgd-proj__note" }, typeof p.note === "string" ? p.note : copy.projectionNote));
  draw("expected");
  return box;
}
