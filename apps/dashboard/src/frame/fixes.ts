// Frame block 7, "Making the fixes stick" (04 §19.2b; SPEC §4): one tab per confirmed solution (only
// `build.status = confirmed` reaches the page, SELF-09), each the 8-part story with the interactive projection.
// No build price, running cost, payback or curve is ever drawn for the client (C7 #2).

import { copy } from "../copy.ts";
import type { Ctx } from "../ctx.ts";
import { h, uid, type Child } from "../dom.ts";
import { hasRich, proofList, rich } from "../fig.ts";
import { presetsOnly, projectionWidget } from "../projection.ts";
import type { ProofItem, Rich, SolutionTab, SolutionView } from "../types.ts";
import { val } from "./bottom.ts";

function list(ctx: Ctx, items: unknown): HTMLElement | null {
  if (!Array.isArray(items) || !items.length) return null;
  return h("ul", {}, ...items.map((x) => h("li", {}, val(ctx, x))));
}

function quote(name: string): HTMLElement {
  const href = `mailto:info@tivor.us?subject=${encodeURIComponent(`${copy.requestQuote}: ${name}`)}`;
  return h("p", { class: "pgd-cta" }, h("a", { class: "btn btn--primary", href }, copy.requestQuote), h("span", { class: "pgd-cta__fallback" }, ` ${copy.quoteFallback}`));
}

/** pg.prescribe.solutions.get_solution (client view): the story parts in their fixed order. */
function fromView(ctx: Ctx, v: SolutionView): HTMLElement {
  const box = h("div", { class: "pgd-solstory" });
  for (const p of v.story ?? []) {
    if (p.shown === false) continue;
    const part = h("section", { class: `pgd-part pgd-part--${String(p.number ?? "")}`, "data-part": p.key },
      h("h4", { class: "pgd-part__h" }, h("span", { class: "pgd-part__n", "aria-hidden": "true" }, String(p.number ?? "")), ` ${p.title ?? ""}`));
    const add = (c: Child): void => { if (c) part.appendChild(typeof c === "string" ? h("p", {}, c) : c); };
    if (p.key === "projection") {
      if (v.projection) add(projectionWidget(v.projection));
      else add(h("p", { class: "pgd-muted" }, copy.tabNotReady));
    } else if (p.key === "next_step") {
      add(quote(v.name ?? ""));
    } else {
      add(val(ctx, p.name));
      if (Array.isArray(p.kinds)) add(h("p", { class: "pgd-kinds" }, ...(p.kinds as string[]).map((k) => h("span", { class: "pgd-kind" }, k))));
      add(val(ctx, p.text));
      add(list(ctx, p.steps));
      add(list(ctx, p.what_it_does));
      if (p.before || p.after) add(h("div", { class: "pgd-ba" }, h("p", { class: "pgd-ba__b" }, val(ctx, p.before)), h("span", { class: "pgd-ba__arrow", "aria-hidden": "true" }, "→"), h("p", { class: "pgd-ba__a" }, val(ctx, p.after))));
      const rec = p.recommendation as { recommendation?: { strength?: string }; why?: string; what_would_change_our_mind?: { would_change_if?: string } } | null | undefined;
      if (rec) {
        const st = rec.recommendation?.strength ?? "";
        add(h("p", { class: "pgd-strength" }, h("span", { "aria-hidden": "true" }, copy.strengthDots[st] ?? ""), ` ${copy.strength[st] ?? ""}`));
        if (rec.why) add(h("p", {}, h("span", { class: "pgd-k" }, copy.why), rec.why));
        if (rec.what_would_change_our_mind?.would_change_if) add(h("p", {}, h("span", { class: "pgd-k" }, copy.changeMind), rec.what_would_change_our_mind.would_change_if));
      }
      add(val(ctx, p.basis));
      add(val(ctx, p.live_in));
      if (Array.isArray(p.whats_included)) { add(val(ctx, p.whats_included_heading)); add(list(ctx, p.whats_included)); }
      add(val(ctx, p.extra));
      if (Array.isArray(p.proof)) add(proofList(ctx, p.proof as ProofItem[]));
    }
    box.appendChild(part);
  }
  if (!box.childNodes.length) box.appendChild(h("p", { class: "pgd-muted" }, copy.tabNotReady));
  return box;
}

/** The 09 §6.2 solution_tab shape. */
function fromSchema(ctx: Ctx, t: SolutionTab): HTMLElement {
  const st = (t.story ?? {}) as Record<string, unknown>;
  const why = st.why_it_keeps_happening as { text?: Rich; proof?: ProofItem[] } | undefined;
  const cow = st.cost_of_waiting as { text?: Rich; figure?: unknown; basis?: string } | undefined;
  const box = h("div", { class: "pgd-solstory" });
  if (why) box.append(rich(ctx, why.text, "p"), proofList(ctx, why.proof) ?? "");
  if (cow) box.append(rich(ctx, cow.text, "p"), h("p", {}, val(ctx, cow.figure)), cow.basis ? h("p", { class: "pgd-muted" }, cow.basis) : "");
  const l1 = list(ctx, st.without_software);
  if (l1) box.appendChild(l1);
  if (t.name) box.appendChild(h("h4", { class: "pgd-solname" }, t.name));
  const l2 = list(ctx, st.what_it_does);
  if (l2) box.appendChild(l2);
  if (hasRich(st.before as Rich)) box.appendChild(h("div", { class: "pgd-ba" }, rich(ctx, st.before as Rich, "p", "pgd-ba__b"), h("span", { class: "pgd-ba__arrow", "aria-hidden": "true" }, "→"), rich(ctx, st.after as Rich, "p", "pgd-ba__a")));
  if (t.projection) box.appendChild(presetsOnly(t.projection));
  if (t.build?.weeks_display) box.appendChild(h("p", {}, t.build.weeks_display));
  box.appendChild(h("p", { class: "pgd-muted" }, t.fair_note ?? copy.fairNote));
  box.appendChild(quote(t.name ?? ""));
  return box;
}

export function fixes(ctx: Ctx): HTMLElement {
  const fx = ctx.spec.fixes ?? {};
  const tabs = (fx.tabs ?? []).filter((t) => (t.build?.status ?? "confirmed") === "confirmed");
  const out = h("div", { class: "pgd-fixes" }, h("p", { class: "pgd-muted" }, copy.fixesSub));
  if (!tabs.length) {
    out.appendChild(h("p", { "data-fixes-none": "1" }, fx.none_line ?? copy.fixesNone));
    return out;
  }
  const bar = h("div", { class: "pgd-tabs", role: "tablist", "aria-label": copy.blocks.fixes });
  const panels: HTMLElement[] = [];
  const buttons: HTMLElement[] = [];
  const select = (i: number, focus: boolean): void => {
    buttons.forEach((b, k) => { b.setAttribute("aria-selected", String(k === i)); b.setAttribute("tabindex", k === i ? "0" : "-1"); });
    panels.forEach((p, k) => { p.hidden = k !== i; });
    if (focus) buttons[i].focus();
  };
  tabs.forEach((t, i) => {
    const tid = uid("pgd-tab"), pid = uid("pgd-tabpanel");
    const label = t.tab ?? `${copy.tabFallback} ${i + 1}`;      // the problem, never the product's name (SPEC §4)
    const b = h("button", { type: "button", role: "tab", id: tid, class: "pgd-tab", "aria-controls": pid, "data-solution": t.solution_id ?? "" }, label);
    b.addEventListener("click", () => select(i, false));
    b.addEventListener("keydown", (e) => {
      const k = (e as KeyboardEvent).key;
      if (k === "ArrowRight") { e.preventDefault(); select((i + 1) % tabs.length, true); }
      if (k === "ArrowLeft") { e.preventDefault(); select((i - 1 + tabs.length) % tabs.length, true); }
    });
    buttons.push(b);
    bar.appendChild(b);
    const body = t.view ? fromView(ctx, t.view) : t.story ? fromSchema(ctx, t) : h("p", { class: "pgd-muted" }, copy.tabNotReady);
    const panel = h("div", { role: "tabpanel", id: pid, "aria-labelledby": tid, class: "pgd-tabpanel" }, body);
    panels.push(panel);
  });
  out.append(bar, ...panels);
  select(0, false);
  return out;
}
