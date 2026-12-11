// Frame block 5 (evidence) of 04 §19.2b: the hero first, then the sections in the served order, laid out by the
// industry design's recipe, then "Not measurable from these files: …" for each part of the question no section
// can answer. Findings belong to the main period (09 §2.5): another period prints the note.

import { copy } from "../copy.ts";
import type { Ctx } from "../ctx.ts";
import { h } from "../dom.ts";
import { plain } from "../data.ts";
import { moduleCard } from "../modules/index.ts";
import type { Gap } from "../types.ts";

export function gapLine(g: Gap): string {
  const raw = g.line ?? g.missing ?? (g.label ? plain(g.label) : "");
  // the server's own line already says which kind of gap it is (not measurable, or answered only in part)
  return [copy.notMeasurablePrefix, copy.partlyPrefix, copy.notInFilesPrefix].some((p) => raw.startsWith(p)) ? raw : copy.notMeasurablePrefix + raw;
}

export function evidence(ctx: Ctx): HTMLElement {
  const ev = ctx.spec.evidence ?? {};
  const mods = ev.modules ?? [];
  const layout = ctx.spec.pack?.layout ?? "classic";
  const out = h("div", { class: "pgd-ev" });
  if (ctx.period !== ctx.main && mods.length) out.appendChild(h("p", { class: "pgd-muted pgd-findings-period" }, copy.findingsPeriod));
  const cards = mods.map((m, i) => moduleCard(ctx, m, i));
  if (layout === "cockpit" && cards.length > 1) {
    // cockpit (09 §7.3): the main picture stays in view on the left, the other sections stack on the right.
    out.appendChild(h("div", { class: "pgd-evgrid pgd-evgrid--cockpit pgd-cockpit" },
      h("div", { class: "pgd-cockpit__main" }, cards[0]), h("div", { class: "pgd-cockpit__side" }, ...cards.slice(1))));
  } else {
    // story (09 §7.3): one column, read top to bottom, text and chart alternating sides.
    if (layout === "story") cards.forEach((c, i) => { if (i % 2) c.classList.add("is-flip"); });
    out.appendChild(h("div", { class: `pgd-evgrid pgd-evgrid--${layout}` }, ...cards));
  }
  const gaps = ev.gaps ?? [];
  if (gaps.length) out.appendChild(h("ul", { class: "pgd-gaps" }, ...gaps.map((g) => h("li", { class: "pgd-empty", "data-gap": g.node_id ?? "" }, g.branch ? h("strong", {}, `${g.branch}. `) : null, gapLine(g)))));
  return out;
}
