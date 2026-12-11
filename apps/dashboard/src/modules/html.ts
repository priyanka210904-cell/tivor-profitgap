// Text-first section types drawn as HTML: table, cards, finding, small_multiples, kpi_row, equation (09 §3.3).

import { copy } from "../copy.ts";
import { h, s } from "../dom.ts";
import type { Ctx } from "../ctx.ts";
import { figure, rich } from "../fig.ts";
import type { Figure, Rich, Tile } from "../types.ts";
import { amt } from "./svg.ts";

type Cell = { t?: string; fig?: Figure; figure?: Figure; text?: string };

function cell(ctx: Ctx | null, c: Cell, head = false): HTMLElement {
  const f = c.fig ?? c.figure;
  return h(head ? "th" : "td", f ? { class: "num" } : {}, f ? figure(ctx, f) : (c.t ?? c.text ?? ""));
}

export function table(ctx: Ctx | null, d: Record<string, unknown>): HTMLElement {
  const cols = (d.columns as string[]) ?? [];
  const rows = (d.rows as Cell[][]) ?? [];
  const total = d.total as Cell[] | undefined;
  const t = h("table", { class: "pgd-table" },
    h("thead", {}, h("tr", {}, ...cols.map((c) => h("th", { scope: "col" }, c)))),
    h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((c) => cell(ctx, c))))),
    total ? h("tfoot", {}, h("tr", {}, ...total.map((c) => cell(ctx, c)))) : null);
  const more = typeof d.more_rows === "string" && d.more_rows !== "0" ? h("p", { class: "pgd-muted" }, `+ ${d.more_rows} ${copy.moreRows}`) : null;
  return h("div", { class: "pgd-tablewrap" }, t, more);
}

export function cards(ctx: Ctx | null, d: Record<string, unknown>): HTMLElement {
  const items = (d.items as { title: string; lines?: { label: string; figure: Figure }[]; progress?: { a: { label: string; share: Figure }; b: { label: string; share: Figure } }; flag?: { icon: string; text: string } }[]) ?? [];
  return h("div", { class: "pgd-cards" }, ...items.map((it) => h("div", { class: "pgd-card" },
    h("div", { class: "pgd-card__t" }, it.title),
    h("dl", { class: "pgd-card__lines" }, ...(it.lines ?? []).flatMap((l) => [h("dt", {}, l.label), h("dd", {}, figure(ctx, l.figure))])),
    it.progress ? h("div", { class: "pgd-card__prog" }, ...(["a", "b"] as const).map((k) => {
      const p = it.progress![k];
      const v = Math.max(0, Math.min(100, amt(p.share) ?? 0));
      return h("div", { class: "pgd-bar2" }, h("span", { class: "pgd-bar2__l" }, p.label), " ", figure(ctx, p.share),
        h("span", { class: "pgd-bar2__v", style: `width:${v.toFixed(1)}%`, "aria-hidden": "true" }));
    })) : null,
    it.flag ? h("p", { class: "pgd-card__flag" }, h("span", { class: "pgd-card__icon", "aria-hidden": "true" }, it.flag.icon === "warn" ? "!" : "✓"), ` ${it.flag.text}`) : null)));
}

export function finding(ctx: Ctx | null, d: Record<string, unknown>): HTMLElement {
  return h("div", { class: "pgd-findmod" }, rich(ctx, d.headline as Rich, "p", "pgd-findmod__h"), d.body ? rich(ctx, d.body as Rich, "p", "pgd-findmod__b") : null);
}

export function smallMultiples(ctx: Ctx | null, d: Record<string, unknown>): HTMLElement {
  const items = (d.items as { label: string; points?: (Figure | null)[]; latest: Figure; delta?: Figure; flag?: string }[]) ?? [];
  return h("div", { class: "pgd-sm" }, ...items.map((it) => {
    const vals = (it.points ?? []).map(amt);
    const nums = vals.filter((v): v is number => v !== null);
    const lo = Math.min(...nums, 0), hi = Math.max(...nums, 1);
    const pts = vals.map((v, i) => v === null ? null : `${(i * (100 / Math.max(1, vals.length - 1))).toFixed(1)},${(28 - ((v - lo) / (hi - lo || 1)) * 26).toFixed(1)}`).filter(Boolean);
    const spark = s("svg", { class: "pgd-spark", viewBox: "0 0 100 30", "aria-hidden": "true", preserveAspectRatio: "none" }, s("polyline", { points: pts.join(" "), class: "l-spark" }));
    return h("div", { class: "pgd-sm__i" }, h("span", { class: "pgd-sm__l" }, it.label), spark,
      h("span", { class: "pgd-sm__v" }, figure(ctx, it.latest)),
      it.delta ? h("span", { class: "pgd-sm__d" }, it.flag === "down" ? "▼ " : it.flag === "up" ? "▲ " : "", figure(ctx, it.delta)) : null);
  }));
}

/** The tile value's size class and `--len` (the design engine's rule, design/dashboards/assets/modules.js): the font
 * shrinks to the printed string's length so a long figure (a full crore or million amount) fits a phone tile, and a
 * string over 16 characters may wrap (U6: no sideways scroll). Sizing only: the server's display string is printed
 * as it is. */
function valueAttrs(display: string): Record<string, string> {
  return { class: `pgd-kpi__value${display.length > 16 ? " is-long" : ""}`, style: `--len:${Math.max(5, display.length)}` };
}

/** Key-number tiles (block 3 and the kpi_row section type). */
export function tiles(ctx: Ctx | null, list: { label: string; definition?: string; fig: Figure | null; delta?: Rich; note?: string | null; second?: { label: string; fig: Figure } | null }[]): HTMLElement {
  return h("div", { class: "pgd-kpis" }, ...list.map((t) => h("div", { class: `pgd-kpi${t.fig?.tag === "A" ? " pgd-kpi--a" : ""}`, "data-tile": "1" },
    h("div", { class: "pgd-kpi__label" }, t.label),
    h("div", valueAttrs(t.fig?.display ?? ""), t.fig ? figure(ctx, t.fig) : h("span", { class: "pgd-muted" }, t.note ?? copy.notAvailable)),
    // od-1203-1: the tile's second figure, on its own line under the first (agro: invoiced under cash received)
    t.second ? h("div", { class: "pgd-kpi__second", "data-second": "1" }, h("span", { class: "pgd-kpi__second-label" }, t.second.label), " ", figure(ctx, t.second.fig)) : null,
    t.definition ? h("div", { class: "pgd-kpi__def" }, t.definition) : null,
    t.delta ? rich(ctx, t.delta, "div", "pgd-kpi__delta") : null)));
}

export function kpiRow(ctx: Ctx | null, d: Record<string, unknown>): HTMLElement {
  const list = (d.tiles as Tile[]) ?? [];
  return tiles(ctx, list.map((t) => ({ label: t.label ?? "", definition: t.definition, fig: t.figure ?? null, delta: t.delta })));
}

/** opening + money in − money out = closing (block 4 and the equation section type). */
export function equation(ctx: Ctx | null, terms: { label: string; op: string; fig: Figure | null }[], chip: string | null): HTMLElement {
  return h("div", { class: "pgd-eq" },
    ...terms.map((t) => h("div", { class: `pgd-eq__term${t.op === "=" ? " pgd-eq__term--result" : ""}` },
      t.op ? h("span", { class: "pgd-eq__op", "aria-hidden": "true" }, t.op) : null,
      h("span", { class: "pgd-eq__l" }, t.label), t.fig ? figure(ctx, t.fig) : h("span", { class: "pgd-muted" }, copy.notAvailable))),
    chip ? h("p", { class: "pgd-chipok" }, chip) : null);
}

export function equationModule(ctx: Ctx | null, d: Record<string, unknown>): HTMLElement {
  const terms = (d.terms as { label: string; op?: string; figure?: Figure }[]) ?? [];
  return equation(ctx, terms.map((t) => ({ label: t.label, op: t.op ?? "", fig: t.figure ?? null })), typeof d.chip === "string" ? d.chip : null);
}
