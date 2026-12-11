// Block 1b "Since last time" (change request 2026-11-22 A-8): on quarterly re-check jobs only, directly under block 1.
// Prints only the strings code made on the server (pg.rediagnosis.view): every comparison sentence, every direction
// word, the "not comparable (reason)" lines, last quarter's targets labelled as assumptions next to the measured change,
// and outside benchmarks with their source and "as of". The browser computes no number and chooses no word (H-9).

import { copy } from "../copy.ts";
import type { Ctx } from "../ctx.ts";
import { h } from "../dom.ts";

type Row = {
  metric_id: string; name?: string; comparable?: boolean; reason?: string | null; sentence?: string;
  direction?: string | null; display_before?: string | null; display_after?: string | null;
  period_before?: string; period_after?: string; change_text?: string | null; wording?: string | null;
};
type Fix = {
  action_id: string; owner_role?: string; metric?: string; done_on?: string;
  projected?: { from?: string; to?: string; tag?: string } | null;
  measured?: { before?: string | null; after?: string | null; change?: string | null; wording?: string | null } | null;
  measured_text?: string | null;
};
export type SinceView = {
  title?: string; what_not_why?: string; projection_line?: string;
  views?: { view: string; title: string; rows: Row[] }[];
  headline_title?: string;
  headline?: (Row & { headline_view?: string; headline_note?: string | null })[];
  restatements?: { metric_id: string; period: string; before: string; after: string; confirmed: boolean }[];
  fixes?: Fix[]; new_problems?: { rule_id: string; figure_ref: string }[];
  industry?: { line: string; source?: string; as_of?: string; notice?: string | null }[];
  forecast_check?: { title?: string; summary?: string | null; note?: string };
};

function rowEl(r: Row): HTMLElement {
  const word = r.comparable ? (r.wording ?? "") : copy.since.notComparable;
  return h("tr", { "data-metric": r.metric_id, "data-direction": r.direction ?? "none" },
    h("th", { scope: "row" }, r.name ?? r.metric_id),
    h("td", {}, r.comparable ? `${r.display_before ?? ""} (${r.period_before ?? ""})` : ""),
    h("td", {}, r.comparable ? `${r.display_after ?? ""} (${r.period_after ?? ""})` : ""),
    h("td", {}, r.comparable ? (r.change_text ?? "") : ""),
    h("td", { class: `pgd-dir pgd-dir--${r.direction ?? "none"}` }, r.comparable ? word : `${word} (${r.reason ?? ""})`));
}

function table(v: { view: string; title: string; rows: Row[] }): HTMLElement {
  return h("div", { class: "pgd-since__view", "data-view": v.view },
    h("h3", {}, v.title),
    // inside the scroll box like every other table, so a phone never scrolls the page sideways (J-2026-41D95A)
    h("div", { class: "pgd-tablewrap" }, h("table", { class: "pgd-table" },
      h("thead", {}, h("tr", {}, ...copy.since.columns.map((c) => h("th", { scope: "col" }, c)))),
      h("tbody", {}, ...v.rows.map(rowEl)))));
}

function fixes(list: Fix[], line: string): HTMLElement | null {
  if (!list.length) return null;
  return h("div", { class: "pgd-since__fixes" },
    h("h3", {}, copy.since.fixesTitle),
    h("ul", {}, ...list.map((f) => h("li", { "data-action": f.action_id },
      h("span", { class: "pgd-k" }, `${f.owner_role ?? ""} · ${copy.since.doneOn} ${f.done_on ?? ""}`), " ",
      f.projected ? h("em", { class: "pgd-assumption" }, `${copy.since.projected} ${f.projected.to ?? ""} [${copy.since.assumption}]`) : null,
      " · ",
      f.measured ? `${copy.since.measured} ${f.measured.before ?? ""} → ${f.measured.after ?? ""} (${f.measured.change ?? ""}, ${f.measured.wording ?? ""})`
        : (f.measured_text ?? copy.since.notMeasured)))),
    h("p", { class: "pgd-note" }, line));
}

export function sinceLastTime(ctx: Ctx): HTMLElement | null {
  const v = (ctx.spec as unknown as { since_last_time?: SinceView }).since_last_time;
  if (!v) return null;
  const out = h("div", { class: "pgd-since" });
  if (v.what_not_why) out.append(h("p", { class: "pgd-lede" }, v.what_not_why));
  const lead = (v.headline ?? []).filter((r) => r.comparable);
  if (lead.length) {
    // H-12: one headline per figure, seasonal ones against the same quarter last year (server's sentences only)
    out.append(h("div", { class: "pgd-since__headline" },
      h("h3", {}, v.headline_title ?? ""),
      h("ul", {}, ...lead.map((r) => h("li", { "data-metric": r.metric_id, "data-view": r.headline_view ?? "" },
        r.sentence ?? "", r.headline_note ? h("em", { class: "pgd-note" }, ` ${r.headline_note}`) : null)))));
  }
  for (const view of v.views ?? []) out.append(table(view));
  const fx = fixes(v.fixes ?? [], v.projection_line ?? "");
  if (fx) out.append(fx);
  const open = (v.restatements ?? []).filter((r) => !r.confirmed);
  if (open.length) out.append(h("p", { class: "pgd-note" }, copy.since.restated(open.length)));
  if ((v.new_problems ?? []).length) out.append(h("p", {}, copy.since.newProblems((v.new_problems ?? []).length)));
  for (const b of v.industry ?? []) out.append(h("p", { class: "pgd-context" }, b.line));
  if (v.forecast_check?.summary) out.append(h("p", { class: "pgd-note" }, `${v.forecast_check.title ?? ""}: ${v.forecast_check.summary}`));
  return out;
}
