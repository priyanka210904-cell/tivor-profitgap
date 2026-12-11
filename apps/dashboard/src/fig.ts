// Printing figures: the server's `display` string with its V/D/A tag, opening "where this number came from" on
// click. The browser never formats or computes a number here (CLAUDE.md §9.2 item 24, 04 §19.3).
// - A (assumption) figures are italic with a dashed tag (09 §7.4).
// - A not-measurable figure prints "—" and the words "Not measurable", never 0 and never a tag (R-096, 09 §7.4).

import { copy } from "./copy.ts";
import { h, type Child } from "./dom.ts";
import type { Ctx } from "./ctx.ts";
import { runFigure, runs, runText } from "./data.ts";
import type { Figure, ProofItem, Rich } from "./types.ts";

export function tagOf(f: Figure | null | undefined): "V" | "D" | "A" | null {
  const t = String(f?.tag ?? "").toUpperCase();
  return t === "V" || t === "D" || t === "A" ? t : null;
}

export function notMeasurable(f: Figure | null | undefined): boolean {
  return !f || f.status === "not_measurable" || (f.amount === null && (f.display ?? "—") === "—");
}

/** The V / D / A badge; the word is read out to screen readers. */
export function tagBadge(tag: string): HTMLElement {
  const k = tag.toUpperCase();
  return h("span", { class: `tag tag--${k.toLowerCase()}`, title: copy.legend[k] ?? "" },
    h("span", { "aria-hidden": "true" }, k), h("span", { class: "sr-only" }, ` ${copy.legend[k] ?? ""}`));
}

/** One printed figure. `short` prints `displayShort` (tiles that are tight on room). */
export function figure(ctx: Ctx | null, f: Figure | null | undefined, short = false): HTMLElement {
  if (notMeasurable(f)) {
    return h("span", { class: "pgd-fig pgd-fig--nm", "data-figure": "not_measurable", "data-ref": f?.id && f?.period ? `${f.id}@${f.period}` : null },
      "—", h("span", { class: "pgd-nm" }, ` ${copy.notMeasurable}`));
  }
  const fig = f as Figure;
  const tag = tagOf(fig);
  const text = (short ? fig.displayShort : fig.display) ?? fig.display ?? "—";
  const attrs = {
    class: `pgd-fig pgd-figbtn${tag === "A" ? " pgd-fig--a" : ""}`,
    type: "button",
    "data-figure": "1",
    "data-tag": tag ?? "",
    "data-prov": fig.prov ?? "",
    "data-ref": fig.id && fig.period ? `${fig.id}@${fig.period}` : null,
    "aria-label": `${text}, ${tag ? copy.legend[tag] : ""}. ${copy.openFigure.replace(/:$/, "")}`,
  };
  const btn = h("button", attrs, h("span", { class: "pgd-fig__v" }, text), tag ? tagBadge(tag) : null);
  if (ctx) btn.addEventListener("click", () => ctx.openFigure(fig, btn));
  return btn;
}

/** Rich text: plain runs as text, figure runs as printed figures. */
export function rich(ctx: Ctx | null, value: Rich, tag = "span", cls = ""): HTMLElement {
  const el = h(tag, cls ? { class: cls } : {});
  for (const r of runs(value)) {
    const t = runText(r);
    if (t !== null) el.appendChild(document.createTextNode(t));
    else {
      const f = runFigure(r);
      if (f) el.appendChild(figure(ctx, f));
    }
  }
  return el;
}

export function hasRich(value: Rich): boolean {
  return runs(value).length > 0;
}

/** A value printed in the client's file (a file-place proof item): the characters code read there, no V/D/A tag
 * (04 §6.8), opening "where this number came from" for its place (provenance.json; plan 2026-11-27 gap 3.5). */
function placeButton(ctx: Ctx, f: Figure, printed: string): HTMLElement {
  const btn = h("button", {
    class: "pgd-fig pgd-figbtn", type: "button", "data-figure": "place", "data-prov": f.prov ?? "",
    "aria-label": `${printed}. ${copy.openFigure.replace(/:$/, "")}`,
  }, h("span", { class: "pgd-fig__v" }, printed));
  btn.addEventListener("click", () => ctx.openFigure(f, btn));
  return btn;
}

/** A proof item: the exact figure as printed and where it is (04 §6.8). */
export function proofItem(ctx: Ctx | null, p: ProofItem): HTMLElement {
  let fig: Child = null;
  if (p.figure) fig = figure(ctx, p.figure);
  else {
    const printed = p.printed ?? p.printed_value ?? p.display ?? null;
    const tag = p.tag ? String(p.tag).toUpperCase() : null;
    if (printed) {
      const f: Figure = { display: printed, tag, prov: p.prov ?? null, amount: null, status: "printed" };
      if (ctx && p.prov && tag) fig = figure(ctx, f);
      else if (ctx && p.prov) fig = placeButton(ctx, f, printed);
      else fig = h("span", { class: `pgd-fig${tag === "A" ? " pgd-fig--a" : ""}` }, printed, tag ? tagBadge(tag) : null);
    }
  }
  const where = p.where ?? p.source ?? (typeof p.ref === "string" ? p.ref : "");
  return h("li", {}, fig, where ? h("span", { class: "pgd-proof__where" }, ` ${where}`) : null);
}

export function proofList(ctx: Ctx | null, items: ProofItem[] | undefined): HTMLElement | null {
  if (!items || !items.length) return null;
  const ol = h("ol", { class: "pgd-proof__list" });
  for (const p of items) ol.appendChild(proofItem(ctx, p));
  return ol;
}

/** The V/D/A legend (block H). */
export function legend(): HTMLElement {
  return h("div", { class: "tags-legend", role: "list", "aria-label": copy.legendTitle },
    ...(["V", "D", "A"] as const).map((k) => h("span", { role: "listitem" }, tagBadge(k), copy.legend[k])));
}
