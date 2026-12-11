// Shared drawing helpers for the chart sections: monochrome SVG (greys from tokens, patterns instead of colours,
// 09 §7.4), the "Show the numbers" list under every chart (09 §7.6), and the scale from code-made axis ticks.
// Positions are read from the figures' exact `amount` strings only to size marks; every printed number is a
// `display` string from the server.

import { copy } from "../copy.ts";
import { h, s, uid } from "../dom.ts";
import type { Ctx } from "../ctx.ts";
import { figure } from "../fig.ts";
import type { Axis, Figure } from "../types.ts";

export const W = 640;

/** A drawing position from an exact decimal string (sizing only; never printed). */
export function pos(v: string | null | undefined): number | null {
  if (v == null || !/^-?[0-9]+(\.[0-9]+)?$/.test(v)) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function amt(f: Figure | null | undefined): number | null {
  return f && f.status !== "not_measurable" ? pos(f.amount ?? null) : null;
}

export type Scale = { lo: number; hi: number; at: (v: number) => number };

/** A linear scale over the values and the axis ticks, always including zero. `a`..`b` is the pixel range. */
export function scale(values: (number | null)[], axis: Axis | undefined, a: number, b: number): Scale {
  const all = values.filter((v): v is number => v !== null);
  for (const t of axis?.ticks ?? []) { const p = pos(t.at); if (p !== null) all.push(p); }
  let lo = Math.min(0, ...all);
  let hi = Math.max(0, ...all);
  if (hi === lo) hi = lo + 1;
  return { lo, hi, at: (v: number) => a + ((v - lo) / (hi - lo)) * (b - a) };
}

/** The pattern fills (from design/dashboards/assets/modules.js), greys only. */
export function defs(): SVGElement {
  return s("defs", {},
    s("pattern", { id: "pgd-p-hatch", width: 7, height: 7, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
      s("rect", { width: 7, height: 7, class: "pp-bg" }), s("path", { d: "M1 0V7", class: "pp-ln", "stroke-width": 1.5 })),
    s("pattern", { id: "pgd-p-neg", width: 5, height: 5, patternUnits: "userSpaceOnUse", patternTransform: "rotate(-45)" },
      s("rect", { width: 5, height: 5, class: "pp-bg" }), s("path", { d: "M1 0V5", class: "pp-ln", "stroke-width": 1.8 })),
    s("pattern", { id: "pgd-p-dots", width: 5, height: 5, patternUnits: "userSpaceOnUse" },
      s("rect", { width: 5, height: 5, class: "pp-bg" }), s("circle", { cx: 2.5, cy: 2.5, r: 1.15, class: "pp-dot" })));
}

/** Fill for a series style: solid, outline, hatched (or dashed/dotted for lines). */
export function fillOf(style: string | undefined, negative = false): Record<string, string> {
  if (negative) return { fill: "url(#pgd-p-neg)", class: "f-pat f-negp" };
  if (style === "outline") return { class: "f-outline" };
  if (style === "hatched") return { fill: "url(#pgd-p-hatch)", class: "f-pat" };
  return { class: "f-solid" };
}

/** An SVG chart with its title and one-sentence description (09 §7.6). */
export function chart(title: string, desc: string, height: number, ...children: (SVGElement | null)[]): SVGElement {
  const tid = uid("pgd-ct");
  const did = uid("pgd-cd");
  const svg = s("svg", { class: "pgd-svg", viewBox: `0 0 ${W} ${height}`, role: "img", "aria-labelledby": `${tid} ${did}`, preserveAspectRatio: "xMinYMin meet" },
    s("title", { id: tid }, title), s("desc", { id: did }, desc), defs());
  for (const c of children) if (c) svg.appendChild(c);
  return svg;
}

export function text(x: number, y: number, value: string, cls = "t-lab", anchor = "start"): SVGElement {
  return s("text", { x: x.toFixed(1), y: y.toFixed(1), class: cls, "text-anchor": anchor }, value);
}

/** Horizontal grid lines and labels from the code-made ticks of a vertical value axis. */
export function yTicks(axis: Axis | undefined, sc: Scale, x0: number, x1: number): SVGElement {
  const g = s("g", {});
  for (const t of axis?.ticks ?? []) {
    const p = pos(t.at);
    if (p === null) continue;
    const y = sc.at(p);
    g.append(s("line", { x1: x0, x2: x1, y1: y.toFixed(1), y2: y.toFixed(1), class: p === 0 ? "g-zero" : "g-grid" }), text(x0 - 6, y + 3.5, t.display, "t-axis", "end"));
  }
  return g;
}

/** Vertical grid lines and labels from the code-made ticks of a horizontal value axis. */
export function xTicks(axis: Axis | undefined, sc: Scale, y0: number, y1: number): SVGElement {
  const g = s("g", {});
  for (const t of axis?.ticks ?? []) {
    const p = pos(t.at);
    if (p === null) continue;
    const x = sc.at(p);
    g.append(s("line", { x1: x.toFixed(1), x2: x.toFixed(1), y1: y0, y2: y1, class: p === 0 ? "g-zero" : "g-grid" }), text(x, y1 + 14, t.display, "t-axis", "middle"));
  }
  return g;
}

export function clip(label: string, max: number): string {
  return label.length <= max ? label : `${label.slice(0, Math.max(1, max - 1))}…`;
}

export type NumberRow = { label: string; fig: Figure | null | undefined };

/** "Show the numbers": every figure string of the chart with its label and tag, as a plain list (09 §7.6). */
export function numbers(ctx: Ctx | null, rows: NumberRow[]): HTMLElement {
  const id = uid("pgd-nums");
  const list = h("ul", { class: "pgd-nums", id, hidden: true },
    ...rows.map((r) => h("li", {}, h("span", { class: "pgd-nums__l" }, r.label), " ", figure(ctx, r.fig ?? null))));
  const btn = h("button", { type: "button", class: "pgd-linkbtn", "aria-expanded": "false", "aria-controls": id }, copy.showNumbers);
  btn.addEventListener("click", () => {
    const on = btn.getAttribute("aria-expanded") !== "true";
    btn.setAttribute("aria-expanded", String(on));
    btn.textContent = on ? copy.hideNumbers : copy.showNumbers;
    list.hidden = !on;
  });
  return h("div", { class: "pgd-chart__nums" }, btn, list);
}
