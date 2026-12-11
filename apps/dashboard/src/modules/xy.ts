// Charts over labelled positions: bars, stacked_bar, line, area, waterfall (09 §3.3; data shapes 09 §6.2 d_*).

import { h, s } from "../dom.ts";
import type { Ctx } from "../ctx.ts";
import type { Axis, Figure } from "../types.ts";
import { W, amt, chart, clip, fillOf, numbers, scale, text, yTicks, type NumberRow } from "./svg.ts";

type Series = { name?: string; style?: string; points?: (Figure | null)[] };
type Target = { figure?: Figure; label?: string };

const L = 64, R = W - 12, T = 16;

function wrap(svg: SVGElement, ctx: Ctx | null, rows: NumberRow[]): HTMLElement {
  return h("div", { class: "pgd-chart" }, svg, numbers(ctx, rows));
}

function labelsRow(labels: string[], x: (i: number) => number, y: number, step: number): SVGElement {
  const g = s("g", {});
  const every = step < 28 ? Math.ceil(28 / step) : 1;
  labels.forEach((l, i) => { if (i % every === 0) g.appendChild(text(x(i), y, clip(l, Math.max(4, Math.floor(step * every / 6.5))), "t-axis", "middle")); });
  return g;
}

function targetLine(t: Target | undefined, sc: { at: (v: number) => number }): SVGElement | null {
  const v = amt(t?.figure);
  if (!t || v === null) return null;
  const y = sc.at(v);
  return s("g", {}, s("line", { x1: L, x2: R, y1: y.toFixed(1), y2: y.toFixed(1), class: "g-target" }),
    text(R, y - 4, `${t.label ?? ""} ${t.figure?.display ?? ""}`.trim(), "t-note t-halo", "end"));
}

export function bars(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const labels = (d.labels as string[]) ?? [];
  const series = (d.series as Series[]) ?? [];
  const stacked = d.stacked === true;
  const H = 240, B = H - 28;
  const vals: (number | null)[] = [];
  if (stacked) labels.forEach((_, i) => { let pos = 0, neg = 0; for (const se of series) { const v = amt(se.points?.[i]); if (v !== null) { if (v >= 0) pos += v; else neg += v; } } vals.push(pos, neg); });
  else for (const se of series) for (const p of se.points ?? []) vals.push(amt(p));
  const tgt = d.target as Target | undefined;
  vals.push(amt(tgt?.figure));
  const sc = scale(vals, d.axis as Axis, B, T);
  const step = (R - L) / Math.max(1, labels.length);
  const g = s("g", {});
  const rows: NumberRow[] = [];
  labels.forEach((lab, i) => {
    const x0 = L + i * step + step * 0.15;
    const bw = step * 0.7;
    let up = 0, down = 0;
    series.forEach((se, k) => {
      const f = se.points?.[i] ?? null;
      rows.push({ label: `${lab} · ${se.name ?? ""}`, fig: f });
      const v = amt(f);
      if (v === null) return;
      const w = stacked ? bw : bw / Math.max(1, series.length);
      const x = stacked ? x0 : x0 + k * w;
      const base = stacked ? (v >= 0 ? up : down) : 0;
      const y1 = sc.at(base), y2 = sc.at(base + v);
      if (stacked) { if (v >= 0) up += v; else down += v; }
      g.appendChild(s("rect", { x: x.toFixed(1), y: Math.min(y1, y2).toFixed(1), width: Math.max(1, w - 1).toFixed(1), height: Math.max(1, Math.abs(y2 - y1)).toFixed(1), ...fillOf(se.style, v < 0), "data-a": f?.tag === "A" ? "1" : null }));
    });
  });
  const desc = `Bars for ${labels.length} periods: ${series.map((x) => x.name).filter(Boolean).join(", ")}.`;
  const svg = chart(title, desc, H, yTicks(d.axis as Axis, sc, L, R), g, targetLine(tgt, sc), labelsRow(labels, (i) => L + i * step + step / 2, H - 8, step), legendRow(series));
  return wrap(svg, ctx, rows);
}

function legendRow(series: Series[]): SVGElement | null {
  if (series.length < 2) return null;
  const g = s("g", {});
  let x = L;
  for (const se of series) {
    g.append(s("rect", { x, y: 2, width: 10, height: 10, ...fillOf(se.style) }), text(x + 14, 11, se.name ?? "", "t-lab"));
    x += 24 + (se.name ?? "").length * 6.5;
  }
  return g;
}

function lineLike(ctx: Ctx | null, d: Record<string, unknown>, title: string, area: boolean): HTMLElement {
  const labels = (d.labels as string[]) ?? [];
  const series = (d.series as Series[]) ?? [];
  const H = 240, B = H - 28;
  const extra = (area ? (d.limit as Target) : (d.target as Target)) ?? undefined;
  const vals: (number | null)[] = [amt(extra?.figure)];
  if (area) labels.forEach((_, i) => { let sum = 0; for (const se of series) sum += amt(se.points?.[i]) ?? 0; vals.push(sum); });
  else for (const se of series) for (const p of se.points ?? []) vals.push(amt(p));
  const sc = scale(vals, d.axis as Axis, B, T);
  const step = labels.length > 1 ? (R - L) / (labels.length - 1) : 0;
  const x = (i: number): number => L + i * step;
  const g = s("g", {});
  const rows: NumberRow[] = [];
  const dashes: Record<string, string | null> = { solid: null, dashed: "6 4", dotted: "2 3" };
  const under = labels.map(() => 0);
  series.forEach((se, k) => {
    const pts: string[] = [];
    const base: string[] = [];
    labels.forEach((lab, i) => {
      const f = se.points?.[i] ?? null;
      rows.push({ label: `${lab} · ${se.name ?? ""}`, fig: f });
      const v = amt(f);
      if (v === null) return;
      const top = area ? under[i] + v : v;
      if (area) base.unshift(`${x(i).toFixed(1)},${sc.at(under[i]).toFixed(1)}`);
      pts.push(`${x(i).toFixed(1)},${sc.at(top).toFixed(1)}`);
      if (area) under[i] = top;
      else g.appendChild(s("circle", { cx: x(i).toFixed(1), cy: sc.at(v).toFixed(1), r: 2.5, class: f?.tag === "A" ? "p-pt-a" : "p-dot" }));
    });
    if (area && pts.length) g.appendChild(s("polygon", { points: [...pts, ...base].join(" "), class: `f-area f-g${Math.min(8, 2 + k * 2)}`, stroke: "currentColor" }));
    if (pts.length) g.appendChild(s("polyline", { points: pts.join(" "), class: `l-series${k === 0 ? " l-main" : ""}`, "stroke-dasharray": area ? null : dashes[se.style ?? "solid"] ?? null }));
  });
  const desc = `${area ? "Stacked areas" : "Lines"} over ${labels.length} periods: ${series.map((x2) => x2.name).filter(Boolean).join(", ")}.`;
  const svg = chart(title, desc, H, yTicks(d.axis as Axis, sc, L, R), g, targetLine(extra, sc), labelsRow(labels, x, H - 8, Math.max(step, 1)));
  return wrap(svg, ctx, rows);
}

export function line(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  return lineLike(ctx, d, title, false);
}

export function area(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  return lineLike(ctx, d, title, true);
}

export function stackedBar(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const cats = (d.categories as string[]) ?? [];
  const buckets = (d.buckets as string[]) ?? [];
  const cells = (d.cells as Figure[][]) ?? [];
  const totals = (d.totals as Figure[]) ?? [];
  const rowH = 30, H = T + cats.length * rowH + 30;
  const LL = 140;
  const sc = scale(totals.map(amt), d.axis as Axis, LL, R - 70);
  const g = s("g", {});
  const rows: NumberRow[] = [];
  cats.forEach((c, i) => {
    let acc = 0;
    const y = T + i * rowH;
    g.appendChild(text(LL - 8, y + 18, clip(c, 20), "t-lab", "end"));
    buckets.forEach((b, k) => {
      const f = cells[i]?.[k] ?? null;
      rows.push({ label: `${c} · ${b}`, fig: f });
      const v = amt(f);
      if (v === null || v <= 0) return;
      const x1 = sc.at(acc), x2 = sc.at(acc + v);
      acc += v;
      g.appendChild(s("rect", { x: x1.toFixed(1), y, width: Math.max(1, x2 - x1).toFixed(1), height: rowH - 8, class: `f-g${Math.min(8, 1 + k * 2)}`, stroke: "currentColor", "stroke-width": 0.5 }));
    });
    const tf = totals[i];
    rows.push({ label: `${c} · total`, fig: tf });
    if (tf?.display) g.appendChild(text(sc.at(acc) + 6, y + 16, tf.display, "t-val"));
  });
  const key = s("g", {});
  buckets.forEach((b, k) => key.append(s("rect", { x: LL + k * 110, y: H - 16, width: 10, height: 10, class: `f-g${Math.min(8, 1 + k * 2)}`, stroke: "currentColor", "stroke-width": 0.5 }), text(LL + k * 110 + 14, H - 7, clip(b, 14), "t-lab")));
  if (d.total) rows.push({ label: "Total", fig: d.total as Figure });
  return wrap(chart(title, `Stacked bars for ${cats.length} rows in ${buckets.length} parts.`, H, g, key), ctx, rows);
}

export function waterfall(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const steps = (d.steps as { label: string; step: string; figure: Figure }[]) ?? [];
  const H = 250, B = H - 30;
  const levels: (number | null)[] = [];
  let run = 0;
  const spans: [number, number][] = [];
  for (const st of steps) {
    const v = amt(st.figure) ?? 0;
    if (st.step === "start" || st.step === "end") { spans.push([0, v]); run = v; }
    else { const next = st.step === "down" ? run - Math.abs(v) : run + Math.abs(v); spans.push([run, next]); run = next; }
    levels.push(...spans[spans.length - 1]);
  }
  const sc = scale(levels, d.axis as Axis, B, T);
  const step = (R - L) / Math.max(1, steps.length);
  const g = s("g", {});
  steps.forEach((st, i) => {
    const [a, b] = spans[i];
    const x = L + i * step + step * 0.18;
    const y1 = sc.at(a), y2 = sc.at(b);
    const style = st.step === "down" ? fillOf("hatched", true) : st.step === "up" ? fillOf("outline") : fillOf("solid");
    g.append(s("rect", { x: x.toFixed(1), y: Math.min(y1, y2).toFixed(1), width: (step * 0.64).toFixed(1), height: Math.max(1, Math.abs(y2 - y1)).toFixed(1), ...style }),
      text(x + step * 0.32, Math.min(y1, y2) - 4, st.figure?.display ?? "", "t-val t-halo", "middle"));
  });
  const labs = labelsRow(steps.map((x) => x.label), (i) => L + i * step + step / 2, H - 10, step);
  return wrap(chart(title, `A bridge in ${steps.length} steps from start to end.`, H, yTicks(d.axis as Axis, sc, L, R), g, labs), ctx, steps.map((x) => ({ label: x.label, fig: x.figure })));
}
