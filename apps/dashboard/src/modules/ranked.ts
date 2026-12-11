// Ranked and part-of-whole charts: hbars (diverging when asked), funnel, ladder, bullet, flow (09 §3.3, §6.2).

import { h, s } from "../dom.ts";
import type { Ctx } from "../ctx.ts";
import type { Axis, Figure } from "../types.ts";
import { W, amt, chart, clip, fillOf, numbers, pos, scale, text, xTicks, type NumberRow } from "./svg.ts";

type Row = { label: string; figure: Figure; note?: string };
const LL = 170, R = W - 90, T = 10;

function wrap(svg: SVGElement, ctx: Ctx | null, rows: NumberRow[]): HTMLElement {
  return h("div", { class: "pgd-chart" }, svg, numbers(ctx, rows));
}

function barRows(rows: Row[], d: Record<string, unknown>, title: string, desc: string): { svg: SVGElement; nums: NumberRow[] } {
  const rowH = 26;
  const H = T + rows.length * rowH + 24;
  const sc = scale(rows.map((r) => amt(r.figure)), d.axis as Axis, LL, R);
  const g = s("g", {});
  rows.forEach((r, i) => {
    const y = T + i * rowH;
    const v = amt(r.figure);
    g.appendChild(text(LL - 8, y + 15, clip(r.label, 24), "t-lab", "end"));
    if (v === null) { g.appendChild(text(sc.at(0) + 4, y + 15, "—", "t-val")); return; }
    const x1 = sc.at(0), x2 = sc.at(v);
    g.append(s("rect", { x: Math.min(x1, x2).toFixed(1), y: y + 3, width: Math.max(1, Math.abs(x2 - x1)).toFixed(1), height: rowH - 10, ...fillOf("solid", v < 0) }),
      text(Math.max(x1, x2) + 6, y + 15, r.figure.display ?? "", `t-val${r.figure.tag === "A" ? " t-a" : ""}`));
  });
  return { svg: chart(title, desc, H, xTicks(d.axis as Axis, sc, T, H - 20), g), nums: rows.map((r) => ({ label: r.label, fig: r.figure })) };
}

export function hbars(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const rows = (d.rows as Row[]) ?? [];
  const { svg, nums } = barRows(rows, d, title, `Ranked bars for ${rows.length} rows${d.diverging ? ", losses to the left" : ""}.`);
  for (const k of ["rest", "total"]) {
    const x = d[k] as { label: string; figure: Figure } | undefined;
    if (x) nums.push({ label: x.label, fig: x.figure });
  }
  return wrap(svg, ctx, nums);
}

export function funnel(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const rows = (d.stages as Row[]) ?? [];
  const { svg, nums } = barRows(rows, d, title, `A funnel of ${rows.length} stages.`);
  return wrap(svg, ctx, nums);
}

export function ladder(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const rows = (d.rows as { label: string; figure: Figure; share?: Figure; per_unit?: Figure; negative?: boolean }[]) ?? [];
  const rowH = 30, H = T + rows.length * rowH + 8;
  const sc = scale(rows.map((r) => amt(r.share) ?? amt(r.figure)), undefined, LL, R - 60);
  const g = s("g", {});
  const nums: NumberRow[] = [];
  rows.forEach((r, i) => {
    const y = T + i * rowH;
    const v = amt(r.share) ?? amt(r.figure);
    g.appendChild(text(LL - 8, y + 17, clip(r.label, 24), "t-lab", "end"));
    if (v !== null) {
      const x1 = sc.at(0), x2 = sc.at(v);
      g.appendChild(s("rect", { x: Math.min(x1, x2).toFixed(1), y: y + 4, width: Math.max(1, Math.abs(x2 - x1)).toFixed(1), height: rowH - 12, ...fillOf("solid", !!r.negative || v < 0) }));
    }
    g.appendChild(text(R - 50, y + 17, `${r.negative ? "▼ " : ""}${r.figure?.display ?? ""}`, "t-val"));
    nums.push({ label: r.label, fig: r.figure });
    if (r.share) nums.push({ label: `${r.label} · share`, fig: r.share });
    if (r.per_unit) nums.push({ label: `${r.label} · ${String(d.per_unit_label ?? "per unit")}`, fig: r.per_unit });
  });
  return wrap(chart(title, `A ladder of ${rows.length} steps from the top line down.`, H, g), ctx, nums);
}

export function bullet(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const rows = (d.rows as { label: string; actual: Figure; target: Figure; max?: string; target_label?: string }[]) ?? [];
  const rowH = 34, H = T + rows.length * rowH + 6;
  const g = s("g", {});
  const nums: NumberRow[] = [];
  rows.forEach((r, i) => {
    const y = T + i * rowH;
    const a = amt(r.actual), t = amt(r.target);
    const max = pos(r.max ?? null) ?? Math.max(a ?? 0, t ?? 0, 1);
    const sc = scale([0, max], undefined, LL, R - 40);
    g.append(text(LL - 8, y + 17, clip(r.label, 24), "t-lab", "end"),
      s("rect", { x: LL, y: y + 4, width: (R - 40 - LL).toFixed(1), height: rowH - 12, class: "f-g8" }));
    if (a !== null) g.appendChild(s("rect", { x: LL, y: y + 9, width: Math.max(1, sc.at(a) - LL).toFixed(1), height: rowH - 22, class: "f-solid" }));
    if (t !== null) g.appendChild(s("line", { x1: sc.at(t).toFixed(1), x2: sc.at(t).toFixed(1), y1: y + 2, y2: y + rowH - 6, class: "g-target" }));
    g.appendChild(text(R - 34, y + 17, r.actual?.display ?? "—", "t-val"));
    nums.push({ label: r.label, fig: r.actual }, { label: `${r.label} · ${r.target_label ?? "target"}`, fig: r.target });
  });
  return wrap(chart(title, `Actual against target for ${rows.length} rows (${String(d.better ?? "")} is better).`, H, g), ctx, nums);
}

export function flow(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const sources = (d.sources as Row[]) ?? [];
  const sinks = (d.sinks as (Row & { sink?: string })[]) ?? [];
  const middle = d.middle as { label: string; figure: Figure } | undefined;
  if (narrowScreen()) return flowNarrow(ctx, sources, sinks, middle, title);
  const rowH = 34;
  // room under the rows for the change line, so the centre line never runs through its words (J-2026-41D95A)
  const rowsEnd = T + Math.max(sources.length, sinks.length, 1) * rowH;
  const H = rowsEnd + (middle ? 26 : 10);
  const total = Math.max(1, sources.reduce((a, r) => a + Math.max(0, amt(r.figure) ?? 0), 0), sinks.reduce((a, r) => a + Math.max(0, amt(r.figure) ?? 0), 0));
  const g = s("g", {});
  const col = (list: Row[], x: number, right: boolean, sink: boolean): void => list.forEach((r, i) => {
    const y = T + i * rowH;
    const v = Math.max(0, amt(r.figure) ?? 0);
    // bars at most 50 wide so a label of 36 letters fits beside them (labels were cut on desktop, J-2026-41D95A);
    // every value carries its V/D/A letter, and an assumed bar is drawn dashed, so it never looks verified
    const w = Math.max(2, (v / total) * 50);
    const lose = sink && (r as { sink?: string }).sink === "lose";
    const tag = r.figure?.tag ? String(r.figure.tag).toUpperCase() : "";
    const bar = s("rect", { x: right ? x : x - w, y: y + 6, width: w.toFixed(1), height: rowH - 14, ...fillOf(lose ? "hatched" : "solid") });
    if (tag === "A") bar.setAttribute("class", `${bar.getAttribute("class") ?? ""} g-a`.trim());
    g.append(bar,
      text(right ? x + w + 6 : x - w - 6, y + 14, clip(r.label, 36), "t-lab", right ? "start" : "end"),
      text(right ? x + w + 6 : x - w - 6, y + 27, `${r.figure?.display ?? ""}${tag ? ` ${tag}` : ""}`, `t-val${tag === "A" ? " t-a" : ""}`, right ? "start" : "end"));
  });
  col(sources, W / 2 - 40, false, false);
  col(sinks, W / 2 + 40, true, true);
  g.appendChild(s("line", { x1: W / 2, x2: W / 2, y1: T, y2: rowsEnd, class: "g-conn" }));
  if (middle) g.appendChild(text(W / 2, H - 6, middleWords(middle), "t-note", "middle"));
  const nums: NumberRow[] = [...sources.map((r) => ({ label: r.label, fig: r.figure })), ...(middle ? [{ label: middle.label, fig: middle.figure }] : []), ...sinks.map((r) => ({ label: r.label, fig: r.figure }))];
  return wrap(chart(title, `Money from ${sources.length} sources to ${sinks.length} uses; hatched uses are lost.`, H, g), ctx, nums);
}

function middleWords(m: { label: string; figure: Figure }): string {
  return `${m.label} ${m.figure?.display ?? ""}${m.figure?.tag ? ` ${String(m.figure.tag).toUpperCase()}` : ""}`;
}

function narrowScreen(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(max-width: 600px)").matches;
}

/** The flow on a phone (J-2026-41D95A's tester could not read the wide flow shrunk to a phone): money in, then money
 * out, one full-width row each (label and value above a bar), drawn 340 wide so the letters keep their size. */
function flowNarrow(ctx: Ctx | null, sources: Row[], sinks: (Row & { sink?: string })[], middle: { label: string; figure: Figure } | undefined, title: string): HTMLElement {
  const NW = 340, rowH = 32, headH = 22;
  const total = Math.max(1, ...[...sources, ...sinks].map((r) => Math.max(0, amt(r.figure) ?? 0)));
  const g = s("g", {});
  let y = 4;
  const block = (head: string, list: (Row & { sink?: string })[]): void => {
    g.appendChild(text(0, y + 14, head, "t-note"));
    y += headH;
    for (const r of list) {
      const v = Math.max(0, amt(r.figure) ?? 0);
      const tag = r.figure?.tag ? String(r.figure.tag).toUpperCase() : "";
      g.append(text(0, y + 11, clip(r.label, 34), "t-lab"),
        text(NW, y + 11, `${r.figure?.display ?? ""}${tag ? ` ${tag}` : ""}`, `t-val${tag === "A" ? " t-a" : ""}`, "end"));
      const bar = s("rect", { x: 0, y: y + 16, width: Math.max(2, (v / total) * NW).toFixed(1), height: 8, ...fillOf(r.sink === "lose" ? "hatched" : "solid") });
      if (tag === "A") bar.setAttribute("class", `${bar.getAttribute("class") ?? ""} g-a`.trim());
      g.appendChild(bar);
      y += rowH;
    }
    y += 6;
  };
  block("Money in", sources);
  block("Money out", sinks);
  if (middle) { g.appendChild(text(0, y + 12, middleWords(middle), "t-note")); y += 20; }
  const svg = chart(title, `Money from ${sources.length} sources to ${sinks.length} uses; hatched uses are lost.`, y + 4, g);
  svg.setAttribute("viewBox", `0 0 ${NW} ${y + 4}`);
  const nums: NumberRow[] = [...sources.map((r) => ({ label: r.label, fig: r.figure })), ...(middle ? [{ label: middle.label, fig: middle.figure }] : []), ...sinks.map((r) => ({ label: r.label, fig: r.figure }))];
  return wrap(svg, ctx, nums);
}
