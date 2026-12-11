// Grids and planes: heatmap (grid or calendar), cohort, quadrant, scatter, timeline (09 §3.3, §6.2).
// Greyscale intensity is a step from the shade tokens, darkest = highest; a missing cell is a dashed outline.

import { h, s } from "../dom.ts";
import type { Ctx } from "../ctx.ts";
import type { Axis, Figure } from "../types.ts";
import { W, amt, chart, clip, numbers, pos, scale, text, xTicks, yTicks, type NumberRow } from "./svg.ts";

function wrap(svg: SVGElement, ctx: Ctx | null, rows: NumberRow[], extra?: HTMLElement | null): HTMLElement {
  return h("div", { class: "pgd-chart" }, svg, extra ?? null, numbers(ctx, rows));
}

function shadeClass(v: number | null, lo: number, hi: number): string {
  if (v === null) return "h-null";
  const k = hi === lo ? 2 : Math.min(4, Math.max(0, Math.floor(((v - lo) / (hi - lo)) * 4.999)));
  return `h${k}`;
}

function cellGrid(rowsL: string[], cols: string[], cells: (Figure | null)[][], title: string, desc: string, ctx: Ctx | null): HTMLElement {
  const LL = 120, T = 22, cw = Math.max(18, Math.min(60, (W - LL - 8) / Math.max(1, cols.length))), ch = 24;
  const H = T + rowsL.length * ch + 6;
  const vals = cells.flat().map(amt).filter((v): v is number => v !== null);
  const lo = Math.min(...vals, 0), hi = Math.max(...vals, 0);
  const g = s("g", {});
  const nums: NumberRow[] = [];
  cols.forEach((c, j) => g.appendChild(text(LL + j * cw + cw / 2, T - 6, clip(c, Math.floor(cw / 6.5)), "t-axis", "middle")));
  rowsL.forEach((r, i) => {
    g.appendChild(text(LL - 6, T + i * ch + 16, clip(r, 18), "t-lab", "end"));
    cols.forEach((c, j) => {
      const f = cells[i]?.[j] ?? null;
      if (f) nums.push({ label: `${r} · ${c}`, fig: f });
      g.appendChild(s("rect", { x: LL + j * cw + 1, y: T + i * ch + 1, width: cw - 2, height: ch - 2, class: shadeClass(amt(f), lo, hi) }));
    });
  });
  return wrap(chart(title, desc, H, g), ctx, nums);
}

export function heatmap(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const cal = d.calendar as { months?: { label: string; cols: string[]; weeks: ({ day_label: string; figure: Figure } | null)[][] }[]; total?: { label: string; figure: Figure } } | undefined;
  if (cal?.months) {
    const wrapEl = h("div", { class: "pgd-cals" });
    const nums: NumberRow[] = [];
    const all = cal.months.flatMap((m) => m.weeks.flat()).map((x) => amt(x?.figure)).filter((v): v is number => v !== null);
    const lo = Math.min(...all, 0), hi = Math.max(...all, 0);
    for (const m of cal.months) {
      const cw = 26, T = 18, H = T + m.weeks.length * cw + 4;
      const g = s("g", {});
      m.cols.forEach((c, j) => g.appendChild(text(j * cw + cw / 2, 12, c, "t-axis", "middle")));
      m.weeks.forEach((wk, i) => wk.forEach((day, j) => {
        if (!day) return;
        nums.push({ label: `${m.label} ${day.day_label}`, fig: day.figure });
        g.append(s("rect", { x: j * cw + 1, y: T + i * cw + 1, width: cw - 2, height: cw - 2, class: shadeClass(amt(day.figure), lo, hi) }),
          text(j * cw + cw / 2, T + i * cw + 16, day.day_label, "t-day t-halo", "middle"));
      }));
      const svg = s("svg", { class: "pgd-svg pgd-cal", viewBox: `0 0 ${7 * cw} ${H}`, role: "img", "aria-label": `${title}: ${m.label}` }, g);
      wrapEl.appendChild(h("figure", { class: "pgd-cal" }, h("figcaption", { class: "pgd-k" }, m.label), svg));
    }
    if (cal.total) nums.push({ label: cal.total.label, fig: cal.total.figure });
    return h("div", { class: "pgd-chart" }, wrapEl, numbers(ctx, nums));
  }
  const rowsL = (d.rows as string[]) ?? [];
  const cols = (d.cols as string[]) ?? [];
  const el = cellGrid(rowsL, cols, (d.cells as (Figure | null)[][]) ?? [], title, `A grid of ${rowsL.length} rows by ${cols.length} columns; darker is higher.`, ctx);
  if (typeof d.scale_note === "string") el.insertBefore(h("p", { class: "pgd-muted" }, d.scale_note), el.lastChild);
  return el;
}

export function cohort(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const cohorts = (d.cohorts as string[]) ?? [];
  const periods = (d.periods as string[]) ?? [];
  return cellGrid(cohorts, periods, (d.cells as (Figure | null)[][]) ?? [], title, `A triangle of ${cohorts.length} groups over ${periods.length} periods; darker is higher.`, ctx);
}

type Pt = { label: string; x: Figure; y: Figure; size?: Figure };

function plane(ctx: Ctx | null, d: Record<string, unknown>, title: string, quad: boolean): HTMLElement {
  const pts = (d.points as Pt[]) ?? [];
  const H = 300, L = 70, R = W - 16, T = 14, B = H - 34;
  const xs = scale(pts.map((p) => amt(p.x)).concat(quad ? [amt(d.x_split as Figure)] : []), d.x_axis as Axis, L, R);
  const ys = scale(pts.map((p) => amt(p.y)).concat(quad ? [amt(d.y_split as Figure)] : []), d.y_axis as Axis, B, T);
  const g = s("g", {});
  const nums: NumberRow[] = [];
  if (quad) {
    const sx = amt(d.x_split as Figure), sy = amt(d.y_split as Figure);
    if (sx !== null) g.appendChild(s("line", { x1: xs.at(sx).toFixed(1), x2: xs.at(sx).toFixed(1), y1: T, y2: B, class: "g-split" }));
    if (sy !== null) g.appendChild(s("line", { x1: L, x2: R, y1: ys.at(sy).toFixed(1), y2: ys.at(sy).toFixed(1), class: "g-split" }));
    const q = (d.quadrants as string[]) ?? [];
    const spots: [number, number, string][] = [[L + 6, T + 12, "start"], [R - 6, T + 12, "end"], [L + 6, B - 6, "start"], [R - 6, B - 6, "end"]];
    q.forEach((label, i) => { const sp = spots[i]; if (sp) g.appendChild(text(sp[0], sp[1], clip(label, 30), "t-quad", sp[2])); });
    nums.push({ label: d.x_label as string ?? "", fig: d.x_split as Figure }, { label: d.y_label as string ?? "", fig: d.y_split as Figure });
  }
  const ln = d.line as { label: string; from: { x: string; y: string }; to: { x: string; y: string } } | undefined;
  if (ln) {
    const [x1, y1, x2, y2] = [pos(ln.from.x), pos(ln.from.y), pos(ln.to.x), pos(ln.to.y)];
    if (x1 !== null && y1 !== null && x2 !== null && y2 !== null) {
      g.append(s("line", { x1: xs.at(x1).toFixed(1), y1: ys.at(y1).toFixed(1), x2: xs.at(x2).toFixed(1), y2: ys.at(y2).toFixed(1), class: "g-breakeven" }),
        text(xs.at(x2) - 4, ys.at(y2) - 6, ln.label, "t-note t-halo", "end"));
    }
  }
  for (const p of pts) {
    const x = amt(p.x), y = amt(p.y);
    nums.push({ label: `${p.label} · ${d.x_label ?? ""}`, fig: p.x }, { label: `${p.label} · ${d.y_label ?? ""}`, fig: p.y });
    if (x === null || y === null) continue;
    g.append(s("circle", { cx: xs.at(x).toFixed(1), cy: ys.at(y).toFixed(1), r: 4.5, class: p.x.tag === "A" || p.y.tag === "A" ? "p-pt-a" : "p-pt" }),
      text(xs.at(x) + 7, ys.at(y) - 6, clip(p.label, 18), "t-lab t-halo"));
  }
  const axes = s("g", {}, yTicks(d.y_axis as Axis, ys, L, R), xTicks(d.x_axis as Axis, xs, T, B),
    text((L + R) / 2, H - 2, String(d.x_label ?? ""), "t-note", "middle"), text(4, T + 4, String(d.y_label ?? ""), "t-note"));
  return wrap(chart(title, `${pts.length} points: ${d.x_label ?? ""} across, ${d.y_label ?? ""} up.`, H, axes, g), ctx, nums);
}

export function quadrant(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  return plane(ctx, d, title, true);
}

export function scatter(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  return plane(ctx, d, title, false);
}

export function timeline(ctx: Ctx | null, d: Record<string, unknown>, title: string): HTMLElement {
  const axisL = (d.axis_labels as string[]) ?? [];
  const items = (d.items as { label: string; segments: { from: string; to: string; label: string; style: string; figure?: Figure }[]; note?: string }[]) ?? [];
  const LL = 130, R = W - 12, T = 22, rowH = 30, H = T + items.length * rowH + 22;
  const span = Math.max(1, axisL.length - 1);
  const x = (v: number): number => LL + (v / span) * (R - LL);
  const g = s("g", {});
  const nums: NumberRow[] = [];
  axisL.forEach((a, i) => g.append(s("line", { x1: x(i).toFixed(1), x2: x(i).toFixed(1), y1: T - 4, y2: H - 20, class: "g-grid" }), text(x(i), T - 8, clip(a, 10), "t-axis", "middle")));
  items.forEach((it, i) => {
    const y = T + i * rowH;
    g.appendChild(text(LL - 6, y + 17, clip(it.label, 18), "t-lab", "end"));
    for (const sg of it.segments ?? []) {
      const a = pos(sg.from), b = pos(sg.to);
      if (a === null || b === null) continue;
      const style = sg.style === "hatched" ? { fill: "url(#pgd-p-hatch)", class: "f-pat" } : sg.style === "outline" ? { class: "f-outline" } : { class: "f-solid" };
      g.appendChild(s("rect", { x: x(a).toFixed(1), y: y + 5, width: Math.max(2, x(b) - x(a)).toFixed(1), height: rowH - 12, ...style }));
      if (sg.figure) nums.push({ label: `${it.label} · ${sg.label}`, fig: sg.figure });
    }
  });
  if (typeof d.axis_caption === "string") g.appendChild(text((LL + R) / 2, H - 4, d.axis_caption, "t-note", "middle"));
  return wrap(chart(title, `A timeline of ${items.length} rows across ${axisL.length} marks.`, H, g), ctx, nums);
}
