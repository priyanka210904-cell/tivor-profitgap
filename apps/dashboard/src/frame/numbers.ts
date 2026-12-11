// Frame blocks 3 (key numbers) and 4 (money basics) of 04 §19.2b, for the period being shown.
// Another period's figure is the tile's `by_period` entry or the data.json figure of the same metric and period;
// when neither exists the tile says "Not available for this period." (09 §3.6 E-06), never a zero.

import { copy } from "../copy.ts";
import type { Ctx } from "../ctx.ts";
import { h } from "../dom.ts";
import { equation, tiles } from "../modules/html.ts";
import { basicsHold } from "../selftest.ts";
import type { BasicsView, Figure } from "../types.ts";

export function tileFigure(ctx: Ctx, metricId: string | undefined, main: Figure | undefined, byPeriod: Record<string, Figure> | undefined): Figure | null {
  if (ctx.period === ctx.main) return main ?? null;
  return byPeriod?.[ctx.period] ?? ctx.figures.get(metricId, ctx.period);
}

export function keyNumbers(ctx: Ctx): HTMLElement {
  const list = ctx.spec.key_numbers?.tiles ?? [];
  const row = tiles(ctx, list.map((t) => ({
    label: t.label ?? "", definition: t.definition,
    fig: tileFigure(ctx, t.metric_id, t.figure, t.by_period),
    delta: ctx.period === ctx.main ? t.delta : undefined,
    second: t.second?.figure && ctx.period === ctx.main ? { label: t.second.label ?? "", fig: t.second.figure } : null,
  })));
  // Owner item J2 (2026-12-03): fewer than four tiles carry the server's fixed line, printed as served.
  const fewer = ctx.spec.key_numbers?.fewer_line;
  return fewer ? h("div", {}, row, h("p", { class: "pgd-empty", "data-fewer-key-numbers": "1" }, fewer)) : row;
}

const BASICS: [keyof BasicsView, string][] = [["opening", "opening_cash"], ["money_in", "money_in"], ["money_out", "money_out"], ["closing", "closing_cash"]];

/** The four money-basics figures for a period, from either served shape. */
export function basicsFor(ctx: Ctx, period: string): BasicsView | null {
  const mb = ctx.spec.money_basics ?? {};
  if (Array.isArray(mb.views)) return mb.views.find((v) => v.period === period) ?? null;
  const out: BasicsView = { period };
  for (const [k, metric] of BASICS) {
    const f = period === ctx.main ? mb.figures?.[metric] : ctx.figures.get(metric, period);
    if (f) (out as Record<string, unknown>)[k] = f;
  }
  return out.opening || out.money_in || out.money_out || out.closing ? out : null;
}

export function moneyBasics(ctx: Ctx): HTMLElement {
  const mb = ctx.spec.money_basics ?? {};
  if (mb.state === "not_measurable") {
    const why = mb.line ?? (mb.missing ? copy.notMeasurablePrefix + mb.missing : copy.notMeasurablePrefix + copy.basicsMissing);
    return h("p", { class: "pgd-empty", "data-not-measurable": "1" }, why.startsWith(copy.notMeasurablePrefix) ? why : copy.notMeasurablePrefix + why);
  }
  const shown = basicsFor(ctx, ctx.period);
  if (!shown) return h("p", { class: "pgd-empty" }, copy.notAvailable);
  // Money in / money out leave own-account transfers out, so the balance only adds up with every bank line: where
  // the published numbers hold bank_in_total / bank_out_total for the period, the strip prints those (code's own
  // figures, labelled as every bank line), as the self-test checks it (J-2026-41D95A: a ₹98,000 own transfer).
  const allIn = ctx.figures.get("bank_in_total", ctx.period), allOut = ctx.figures.get("bank_out_total", ctx.period);
  const whole = allIn?.amount != null && allOut?.amount != null;
  const v: BasicsView = whole ? { ...shown, money_in: allIn!, money_out: allOut! } : shown;
  const holds = typeof v.ties === "boolean" && !whole ? v.ties : basicsHold(v);
  const chip = holds === null ? null : holds ? copy.basicsTies : copy.basicsBreaks;
  return equation(ctx, [
    { label: copy.basicsTerms.opening, op: "", fig: v.opening ?? null },
    { label: whole ? copy.basicsTerms.money_in_all : copy.basicsTerms.money_in, op: "+", fig: v.money_in ?? null },
    { label: whole ? copy.basicsTerms.money_out_all : copy.basicsTerms.money_out, op: "−", fig: v.money_out ?? null },
    { label: copy.basicsTerms.closing, op: "=", fig: v.closing ?? null },
  ], chip);
}
