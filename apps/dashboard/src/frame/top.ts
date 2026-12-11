// Frame blocks H (header), 1 (solutions panel) and 2 (the question) of 04 §19.2b.

import { copy } from "../copy.ts";
import { h } from "../dom.ts";
import type { Ctx } from "../ctx.ts";
import { hasRich, legend, proofList, rich } from "../fig.ts";
import { glyph, patternStrip } from "../motif.ts";
import type { Action, Rich } from "../types.ts";

export function fingerprintOf(ctx: Ctx): string {
  const sp = ctx.spec;
  return sp.footer?.efm_sha256 ?? sp.footer?.fingerprint ?? sp.header?.fingerprint ?? sp.efm_sha256 ?? ctx.loaded.manifest.efm_sha256 ?? "";
}

/** The period switch: a radio group (09 §7.6). Switching redraws the page; no request is sent. */
export function periodSwitch(ctx: Ctx): HTMLElement {
  const group = h("div", { class: "pgd-seg", role: "radiogroup", "aria-label": copy.periodLabel });
  ctx.periods.forEach((p) => {
    const on = p.id === ctx.period;
    const b = h("button", { type: "button", role: "radio", class: "pgd-seg__b", "aria-checked": String(on), tabindex: on ? "0" : "-1", "data-period": p.id }, p.label);
    b.addEventListener("click", () => ctx.setPeriod(p.id));
    b.addEventListener("keydown", (e) => {
      const k = (e as KeyboardEvent).key;
      const i = ctx.periods.findIndex((x) => x.id === ctx.period);
      if (k === "ArrowRight" || k === "ArrowDown") { e.preventDefault(); ctx.setPeriod(ctx.periods[(i + 1) % ctx.periods.length].id); }
      if (k === "ArrowLeft" || k === "ArrowUp") { e.preventDefault(); ctx.setPeriod(ctx.periods[(i - 1 + ctx.periods.length) % ctx.periods.length].id); }
    });
    group.appendChild(b);
  });
  return group;
}

export function header(ctx: Ctx): HTMLElement {
  const sp = ctx.spec;
  const name = sp.header?.client_name ?? sp.client?.name ?? "";
  const pack = sp.header?.pack_label ?? sp.pack?.label ?? "";
  const trust = sp.trust?.label ?? sp.header?.trust_label ?? null;
  const fp = fingerprintOf(ctx);
  const motif = sp.pack?.motif ?? {};
  const links = (sp.header?.playbook ?? []).filter((p) => typeof p.href === "string" && p.href.startsWith("/"));
  const playbook = links.length
    ? h("span", { class: "pgd-play" }, ...links.map((p, i) => [i ? " · " : "", h("a", { href: p.href, class: "pgd-linkbtn", download: "" }, p.format === "pdf" ? copy.playbookPdf : copy.playbookDocx)]).flat())
    : h("span", { class: "pgd-muted" }, copy.playbookNone);
  return h("header", { class: "pgd-head", "data-block": "header" },
    h("div", { class: "pgd-head__top" },
      h("div", { class: "pgd-head__id" }, ctx.logo ? h("span", { class: "pgd-glyph" }, ctx.logo()) : null,
        h("div", {}, pack ? h("div", { class: "pgd-head__ind" }, glyph(motif.glyph, "pgd-glyph pgd-glyph--ind"), pack) : null,
          h("h1", { class: "pgd-head__h1" }, name))),
      playbook),
    motif.pattern && motif.pattern !== "none" ? patternStrip(motif.pattern, "pgd-head__band", 1200, 10) : null,
    h("div", { class: "pgd-head__meta" },
      h("div", { class: "pgd-meta pgd-meta--period" }, h("span", { class: "pgd-k" }, copy.periodLabel), periodSwitch(ctx)),
      trust ? h("div", { class: "pgd-meta" }, h("span", { class: "pgd-k" }, copy.trustLabel), h("span", { class: "pgd-trust__label" }, trust)) : null,
      h("div", { class: "pgd-meta" }, h("span", { class: "pgd-k" }, copy.legendTitle), legend()),
      h("div", { class: "pgd-meta" }, h("span", { class: "pgd-k" }, copy.fingerprint), h("code", { class: "pgd-fp", "data-fingerprint": fp }, fp.slice(0, 12)))));
}

function strengthChip(level: string | undefined): HTMLElement | null {
  if (!level || !copy.strength[level]) return null;
  return h("span", { class: "pgd-strength" }, h("span", { "aria-hidden": "true" }, copy.strengthDots[level]), ` ${copy.strength[level]}`);
}

export function strengthOf(a: Action): string | undefined {
  return a.strength ?? a.recommendation?.strength;
}

function action(ctx: Ctx, a: Action, n: number): HTMLElement {
  const mind = a.would_change_our_mind ?? a.what_would_change_our_mind?.would_change_if ?? null;
  const meta = [a.owner ? `${copy.owner}: ${a.owner}` : null, a.by ? `${copy.by}: ${a.by}` : null].filter(Boolean).join(" · ");
  return h("li", { class: "pgd-action", "data-strength": strengthOf(a) ?? "" },
    h("span", { class: "pgd-action__rank", "aria-hidden": "true" }, String(n)),
    h("div", {},
      hasRich(a.text) ? rich(ctx, a.text, "p", "pgd-action__t") : h("p", { class: "pgd-action__t" }, a.recommendation?.title ?? copy.ourRecommendation),
      h("p", { class: "pgd-action__meta" }, strengthChip(strengthOf(a)), meta ? ` ${meta}` : null),
      hasRich(a.target) ? h("p", {}, `${copy.target}: `, rich(ctx, a.target)) : null,
      hasRich(a.why) ? h("div", { class: "pgd-action__why" }, h("span", { class: "pgd-k" }, copy.why), rich(ctx, a.why as Rich, "p")) : null,
      a.proof?.length ? h("div", { class: "pgd-proof" }, h("span", { class: "pgd-k" }, copy.proof), proofList(ctx, a.proof)) : null,
      hasRich(a.against) ? h("div", {}, h("span", { class: "pgd-k" }, copy.against), rich(ctx, a.against, "p")) : null,
      hasRich(mind as Rich) ? h("div", {}, h("span", { class: "pgd-k" }, copy.changeMind), rich(ctx, mind as Rich, "p")) : null));
}

/** The served Solution panel text (markdown made by code from the checked panel): headings, lists and paragraphs,
 * inserted as plain text. */
export function markdown(text: string): HTMLElement {
  const out = h("div", { class: "pgd-md" });
  let list: HTMLElement | null = null;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trimEnd();
    const strip = (t: string): string => t.replace(/\*\*(.+?)\*\*/g, "$1").replace(/(^|\s)_(.+?)_(\s|$)/g, "$1$2$3");
    if (!line.trim()) { list = null; continue; }
    const head = /^(#{1,6})\s+(.*)$/.exec(line);
    const item = /^\s*(?:[-*]|\d+\.)\s+(.*)$/.exec(line);
    if (head) { list = null; out.appendChild(h(head[1].length <= 2 ? "h3" : "h4", { class: "pgd-h3" }, strip(head[2]))); }
    else if (item) { if (!list) { list = h("ul", {}); out.appendChild(list); } list.appendChild(h("li", {}, strip(item[1]))); }
    else if (/^\|/.test(line)) {
      if (/^\|\s*:?-{3,}/.test(line)) continue;
      list = null;
      out.appendChild(h("p", { class: "pgd-mdrow" }, strip(line.replace(/^\||\|$/g, "").split("|").map((c) => c.trim()).join(" · "))));
    } else { list = null; out.appendChild(h("p", {}, strip(line))); }
  }
  return out;
}

type PanelPart = { title: string; blocks: { kind: string; text: Rich }[] };

function panelPart(ctx: Ctx, part: PanelPart): HTMLElement {
  const out = h("div", { class: "pgd-md" }, h("h3", { class: "pgd-h3" }, part.title));
  let list: HTMLElement | null = null;
  for (const b of part.blocks) {
    if (b.kind === "li") { if (!list) { list = h("ul", {}); out.appendChild(list); } list.appendChild(rich(ctx, b.text, "li")); }
    else { list = null; out.appendChild(rich(ctx, b.text, "p")); }
  }
  return out;
}

export function solutionsPanel(ctx: Ctx): HTMLElement {
  const p = ctx.spec.solutions_panel ?? {};
  const body = h("div", { class: "pgd-sol__frame" });
  if (hasRich(p.bottom_line)) body.appendChild(h("div", { class: "pgd-sol__bl" }, h("span", { class: "pgd-k" }, copy.bottomLine), rich(ctx, p.bottom_line, "p")));
  if (p.what_went_wrong?.length) body.appendChild(h("div", { class: "pgd-sol__wrong" }, h("h3", { class: "pgd-h3" }, copy.whatWentWrong), h("ul", { class: "pgd-wrongs" }, ...p.what_went_wrong.map((w) => rich(ctx, w.text, "li")))));
  // the server's sections carry tagged figures and leave the plan to the cards; the flat text is the fallback
  if (p.parts?.length) for (const part of p.parts) body.appendChild(panelPart(ctx, part));
  else if (typeof p.text === "string" && p.text.trim()) body.appendChild(markdown(p.text));
  if (!body.childNodes.length && !(p.actions ?? []).length) body.appendChild(h("p", { class: "pgd-muted" }, copy.panelMissing));
  if ((p.actions ?? []).length) body.appendChild(h("div", { class: "pgd-sol__plan" }, h("h3", { class: "pgd-h3" }, copy.thePlan), h("ol", { class: "pgd-actions" }, ...(p.actions ?? []).map((a, i) => action(ctx, a, i + 1)))));
  if (hasRich(p.turnaround)) body.appendChild(h("div", { class: "pgd-turn" }, h("span", { class: "pgd-k" }, copy.turnaround), rich(ctx, p.turnaround, "p")));
  if (hasRich(p.verdict)) body.appendChild(h("div", { class: "pgd-verdict" }, h("span", { class: "pgd-k" }, copy.verdict), rich(ctx, p.verdict, "p", "pgd-verdict__t")));
  if (p.only_if?.length) body.appendChild(h("div", { class: "pgd-onlyif" }, h("span", { class: "pgd-k" }, copy.onlyIf), h("ul", {}, ...p.only_if.map((o) => rich(ctx, o, "li")))));
  const tabs = ctx.spec.fixes?.tabs ?? [];
  if (p.fixes_link && tabs.length) {
    const label = typeof p.fixes_link === "string" ? p.fixes_link : copy.fixesLink;
    const a = h("a", { href: "#block-fixes", class: "pgd-linkbtn pgd-sol__more" }, label);
    a.addEventListener("click", (e) => {
      e.preventDefault();
      const t = document.getElementById("block-fixes-h");
      t?.setAttribute("tabindex", "-1");
      t?.focus();
    });
    body.appendChild(a);
  }
  return body;
}

export function question(ctx: Ctx): HTMLElement {
  const q = ctx.spec.question ?? {};
  const chips = q.chips ?? [];
  return h("div", { class: "pgd-qband" },
    q.asked ? h("p", { class: "pgd-qband__ask" }, h("span", { class: "pgd-k" }, copy.youAsked), ` ${q.asked}`) : null,
    hasRich(q.answer) ? rich(ctx, q.answer, "p", "pgd-qband__ans") : null,
    chips.length ? h("ul", { class: "pgd-tree" }, ...chips.map((c) => h("li", { class: `pgd-branch pgd-branch--${c.status ?? ""}`, "data-chip": c.status ?? "" },
      h("span", { class: "pgd-branch__st" }, c.status_words ?? copy.chip[c.status ?? ""] ?? ""),
      rich(ctx, c.label, "span", "pgd-branch__f"),
      c.missing ? h("span", { class: "pgd-muted" }, ` ${chipMissing(c.status, c.missing)}`) : null))) : null);
}


/** The missing-records line under a chip: "Not measurable" only beside "Can't tell"; a proved branch that still lacks
 * records says it is answered only in part (J-2026-41D95A's tester: an answered-in-part branch was labelled "Not measurable"). */
function chipMissing(status: string | undefined, missing: string): string {
  if ([copy.notMeasurablePrefix, copy.partlyPrefix, copy.notInFilesPrefix].some((p) => missing.startsWith(p))) return missing;
  return (status === "cant_tell" ? copy.notMeasurablePrefix : copy.partlyPrefix) + missing;
}
