// The section types the shell can draw (the 21 types of 09 §3.3 = design/dashboards/assets/modules.js TYPES) and
// the one entry point that draws a section card for the period being shown.
// - An unknown type draws one plain line ("This section cannot be shown here.") and the self-test fails (SELF-44).
// - A section whose chart data is not built yet (dashspec.build `data.state = "not_built"`) lists the figure
//   objects it carries instead of a chart; the self-test records that as "not run", never as passed.
// - A view that is not measurable or not available for the period prints its line, never a zero (09 §3.6).

import { patternStrip } from "../motif.ts";
import { copy } from "../copy.ts";
import { h } from "../dom.ts";
import type { Ctx } from "../ctx.ts";
import { words } from "../data.ts";
import { figure, hasRich, proofList, rich } from "../fig.ts";
import type { Module, ModuleData } from "../types.ts";
import { cohort, heatmap, quadrant, scatter, timeline } from "./grid.ts";
import { cards, equationModule, finding, kpiRow, smallMultiples, table } from "./html.ts";
import { bullet, flow, funnel, hbars, ladder } from "./ranked.ts";
import { area, bars, line, stackedBar, waterfall } from "./xy.ts";

type Draw = (ctx: Ctx | null, d: Record<string, unknown>, title: string) => HTMLElement;

export const RENDERERS: Record<string, Draw> = {
  kpi_row: (c, d) => kpiRow(c, d),
  equation: (c, d) => equationModule(c, d),
  bars, stacked_bar: stackedBar, line, area, waterfall, hbars, heatmap, cohort, quadrant, scatter, bullet, timeline, flow,
  small_multiples: (c, d) => smallMultiples(c, d),
  cards: (c, d) => cards(c, d),
  funnel, ladder,
  table: (c, d) => table(c, d),
  finding: (c, d) => finding(c, d),
};

export const TYPES = Object.keys(RENDERERS);

export function knownType(type: string | undefined | null): boolean {
  return !!type && Object.hasOwn(RENDERERS, type);
}

export type ViewPick = { state: "ok" | "not_built" | "not_measurable" | "not_available" | "none"; data: ModuleData | null; note: string | null };

/** The section's data for a period: its `views[]` entry, else (main period only) its single `data`. */
export function pickView(m: Module, period: string, main: string): ViewPick {
  if (Array.isArray(m.views) && m.views.length) {
    const v = m.views.find((x) => x.period === period);
    if (!v) return { state: "not_available", data: null, note: null };
    if (v.state === "ok" && v.data) return { state: "ok", data: v.data, note: v.note ?? null };
    return { state: v.state === "not_measurable" ? "not_measurable" : "not_available", data: null, note: v.note ?? null };
  }
  if (period !== main) return { state: "not_available", data: null, note: null };
  if (m.data && m.data.state === "not_built") return { state: "not_built", data: null, note: null };
  if (m.data && m.data.kind) return { state: "ok", data: m.data, note: null };
  return { state: (m.figures ?? []).length ? "not_built" : "none", data: null, note: null };
}

function branchLabel(m: Module): string | null {
  const b = m.branch;
  if (b && typeof b === "object") return b.label ?? null;
  return null;
}

/** One section card. */
export function moduleCard(ctx: Ctx, m: Module, index: number): HTMLElement {
  const hero = m.role === "hero" || (index === 0 && m.role == null);
  const title = m.title ?? "";
  const card = h("article", { class: `pgd-mod${hero ? " pgd-mod--hero" : ""}`, "data-module": m.module_id ?? "", "data-type": m.type ?? "", "data-width": m.width ?? (hero ? "full" : "half") },
    h("header", { class: "pgd-mod__head" },
      hero ? h("span", { class: "pgd-mod__eyebrow" }, copy.hero) : (branchLabel(m) ? h("span", { class: "pgd-mod__eyebrow" }, branchLabel(m) as string) : null),
      h("h3", { class: "pgd-mod__h" }, title),
      hasRich(m.subtitle) ? rich(ctx, m.subtitle, "p", "pgd-mod__sub") : null));

  const pattern = ctx.spec.pack?.motif?.pattern;
  if (hero && pattern && pattern !== "none") {
    const corner = patternStrip(pattern, "pgd-mod__corner", 48, 48);
    if (corner) card.prepend(corner);
  }
  if (!knownType(m.type)) {
    card.appendChild(h("p", { class: "pgd-empty", "data-unknown-type": m.type ?? "" }, copy.cannotShowModule));
    return card;
  }
  const view = pickView(m, ctx.period, ctx.main);
  const body = h("div", { class: "pgd-mod__body" });
  if (view.state === "ok" && view.data) {
    if (view.data.kind && view.data.kind !== m.type) body.appendChild(h("p", { class: "pgd-empty" }, copy.cannotShowModule));
    else body.appendChild(RENDERERS[m.type as string](ctx, view.data as Record<string, unknown>, title));
  } else if (view.state === "not_built") {
    body.appendChild(h("p", { class: "pgd-muted" }, copy.chartNotReady));
    body.appendChild(h("ul", { class: "pgd-nums" }, ...(m.figures ?? []).map((f) => h("li", {}, h("span", { class: "pgd-nums__l" }, words(f.id ?? "")), " ", figure(ctx, f)))));
  } else if (view.state === "not_measurable") {
    body.appendChild(h("p", { class: "pgd-empty" }, view.note ? `${copy.notMeasurablePrefix}${view.note}` : copy.notMeasurable));
  } else if (view.state === "not_available") {
    body.appendChild(h("p", { class: "pgd-empty" }, view.note ?? copy.notAvailable));
  } else {
    body.appendChild(h("p", { class: "pgd-empty" }, copy.noData));
  }
  card.appendChild(body);
  if (hasRich(m.finding)) card.appendChild(rich(ctx, m.finding, "p", "pgd-mod__finding"));
  const proof = proofList(ctx, m.proof);
  if (proof) card.appendChild(h("div", { class: "pgd-proof" }, h("span", { class: "pgd-k" }, copy.proof), proof));
  return card;
}
