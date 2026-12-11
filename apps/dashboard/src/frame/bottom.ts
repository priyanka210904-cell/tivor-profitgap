// Frame blocks 5b (what's coming), 6 (also worth your attention), 8 (data notes) and F (footer) of 04 §19.2b.
// Block 5b and block 6 print the strings code made (forecasts are labelled "Forecast"; the browser computes none).

import { copy } from "../copy.ts";
import type { Ctx } from "../ctx.ts";
import { h, type Child } from "../dom.ts";
import { isFigure } from "../data.ts";
import { figure, hasRich, proofList, rich } from "../fig.ts";
import type { Figure, ProofItem, Rich } from "../types.ts";
import { fingerprintOf } from "./top.ts";

/** Any served value as reader text: a string, rich text, a figure object, or a list of those. */
export function val(ctx: Ctx, v: unknown): Child {
  if (v == null || v === "") return null;
  if (typeof v === "string") return v;
  if (isFigure(v)) return figure(ctx, v as Figure);
  if (Array.isArray(v)) {
    if (v.every((x) => x && typeof x === "object" && ("text" in x || "t" in x || "figure" in x || "fig" in x))) return rich(ctx, v as Rich);
    const span = h("span", {});
    v.forEach((x, i) => { if (i) span.append(" · "); const c = val(ctx, x); if (c) span.append(c); });
    return span;
  }
  if (typeof v === "object") {
    const o = v as Record<string, unknown>;
    if (typeof o.display === "string") return h("span", { class: "pgd-fig" }, o.display);
    if (typeof o.text === "string") return o.text;
  }
  return null;
}

function line(ctx: Ctx, label: string | null, v: unknown, cls = ""): HTMLElement | null {
  const c = val(ctx, v);
  if (!c) return null;
  return h("p", cls ? { class: cls } : {}, label ? h("span", { class: "pgd-k" }, label) : null, c);
}

/** One block-5b value, marked with the key step 13 reads it back by (`data-fc`, G6-6 on the drawn page): the same
 * served string section 2a prints for it, nothing added. */
function fc(ctx: Ctx, key: string, v: unknown, tag = "span", cls = ""): HTMLElement | null {
  const c = val(ctx, v);
  if (!c) return null;
  return h(tag, cls ? { class: cls, "data-fc": key } : { "data-fc": key }, c);
}

function fline(ctx: Ctx, label: string | null, key: string, v: unknown, cls = ""): HTMLElement | null {
  const c = fc(ctx, key, v);
  if (!c) return null;
  return h("p", cls ? { class: cls } : {}, label ? h("span", { class: "pgd-k" }, `${label}: `) : null, c);
}

/** The text section 2a prints for a served item (pg.render.document._txt): its first text field. */
function txt(v: unknown): unknown {
  if (!v || typeof v !== "object" || Array.isArray(v) || isFigure(v)) return v;
  const o = v as Record<string, unknown>;
  for (const k of ["text", "label", "line", "title", "reason"]) if (o[k]) return o[k];
  return null;
}

export function whatsComing(ctx: Ctx): HTMLElement | null {
  const wc = ctx.spec.whats_coming;
  if (!wc || wc.state !== "ok" || !wc.block) return null;
  const b = wc.block as Record<string, unknown>;
  const out = h("div", { class: "pgd-fc" },
    h("span", { class: "pgd-chipok", "data-forecast": "1" }, typeof b.chip === "string" ? b.chip : copy.forecast),
    line(ctx, null, b.sub, "pgd-muted"));
  const last = b.lastcheck as Record<string, unknown> | null | undefined;
  if (last) {
    const checked = [...((last.forecasts as Record<string, unknown>[]) ?? []), ...((last.impacts as Record<string, unknown>[]) ?? [])]
      .filter((x) => x && typeof x === "object" && x.line);
    out.appendChild(h("div", { class: "pgd-fc__last" }, fc(ctx, "lastcheck", last.title ?? txt(last), "h4", "pgd-h3"),
      fline(ctx, null, "lastcheck.summary", last.summary),
      checked.length ? h("ul", { class: "pgd-fc__chips" }, ...checked.map((x) => h("li", {}, fc(ctx, "lastcheck.result", x.line)))) : null,
      fline(ctx, null, "lastcheck.note", last.note, "pgd-muted")));
  }
  const series = (b.series as Record<string, unknown>[]) ?? [];
  if (series.length) out.appendChild(h("div", { class: "pgd-fc__series" }, ...series.map((s) => h("div", { class: "pgd-fc__h" },
    fc(ctx, "series.label", s.label, "h4", "pgd-h3"),
    fline(ctx, null, "series.range_summary", s.range_summary),
    fline(ctx, null, "series.track_record", s.track_record, "pgd-fc__track"),
    fline(ctx, null, "series.method_line", s.method_line, "pgd-muted")))));
  const impacts = (b.impacts as Record<string, unknown>[]) ?? [];
  if (impacts.length) out.appendChild(h("ol", { class: "pgd-fc__impacts" }, ...impacts.map((im) => {
    const facts = (im.facts as Record<string, unknown>) ?? {};
    const acts = (im.actions as Record<string, unknown>[]) ?? [];
    const assume = (im.assumptions as unknown[]) ?? [];
    const proof = im.proof as ProofItem[] | undefined;
    return h("li", { class: "pgd-fc__impact" },
      fc(ctx, "impact.label", im.label, "span", "pgd-chipok"),
      fline(ctx, null, "impact.severity_label", im.severity_label),
      fc(ctx, "impact.headline", im.headline, "p", "pgd-h3"),
      fline(ctx, copy.fcWhen, "impact.when", facts.when),
      fline(ctx, copy.fcHowLikely, "impact.how_likely", facts.how_likely),
      fline(ctx, copy.fcHowBig, "impact.how_big", facts.how_big),
      fline(ctx, copy.why, "impact.why", im.why),
      proof?.length ? h("div", { class: "pgd-proof", "data-fc-list": "impact.proof" }, h("span", { class: "pgd-k" }, copy.proof), proofList(ctx, proof)) : null,
      assume.length ? h("div", {}, h("span", { class: "pgd-k" }, copy.fcAssumptions),
        h("ul", { class: "pgd-assume" }, ...assume.map((a) => h("li", {}, fc(ctx, "impact.assumption", txt(a)))))) : null,
      acts.length ? h("div", { class: "pgd-actions" }, h("span", { class: "pgd-k" }, copy.fcActions),
        h("ol", {}, ...acts.map((a) => h("li", {}, fc(ctx, "action.text", txt(a.text)),
          a.who ? h("span", {}, ` ${copy.who}: `, fc(ctx, "action.who", a.who)) : null,
          a.by ? h("span", {}, ` ${copy.fcBy}: `, fc(ctx, "action.by", a.by)) : null,
          a.effect ? h("span", {}, " ", fc(ctx, "action.effect", txt(a.effect))) : null,
          a.strength ? h("span", {}, ` ${copy.fcRecommendation}: `, fc(ctx, "action.strength", a.strength)) : null)))) : null,
      fline(ctx, null, "impact.all_done", txt(im.all_done)));
  })));
  const cant = (b.cant_forecast as Record<string, unknown>[]) ?? [];
  if (cant.length) out.appendChild(h("div", { class: "pgd-fc__cant" }, h("span", { class: "pgd-k" }, copy.cantForecast),
    h("ul", {}, ...cant.map((c) => h("li", {}, fc(ctx, "cant", c.label ?? txt(c)),
      c.reason_text ? ": " : "", fc(ctx, "cant.reason", c.reason_text),
      c.fix ? " " : "", fc(ctx, "cant.fix", c.fix, "span", "pgd-muted"))))));
  const foot = fline(ctx, null, "foot", b.foot, "pgd-muted");
  if (foot) out.appendChild(foot);
  return out;
}

export function radar(ctx: Ctx): HTMLElement | null {
  const r = ctx.spec.radar;
  if (!r || r.state === "off") return null;
  const items = r.items ?? [];
  if (!items.length) return null;
  return h("ol", { class: "pgd-radar" }, ...items.map((it) => h("li", { class: "pgd-radar__i" },
    it.forecast ? h("span", { class: "pgd-chipok" }, copy.forecast) : null,
    it.severity_label ? h("span", { class: "pgd-k" }, it.severity_label) : null,
    rich(ctx, it.headline, "p", "pgd-radar__h"),
    it.figure ? h("p", { class: "pgd-radar__fig" }, isFigure(it.figure) ? figure(ctx, it.figure) : val(ctx, it.figure)) : null,
    hasRich(it.why) ? h("div", { class: "pgd-radar__why" }, h("span", { class: "pgd-k" }, copy.why), rich(ctx, it.why, "p")) : null,
    it.proof?.length ? h("div", { class: "pgd-proof" }, h("span", { class: "pgd-k" }, copy.proof), proofList(ctx, it.proof)) : null,
    it.assumptions?.length ? h("ul", { class: "pgd-assume" }, ...it.assumptions.map((a) => h("li", {}, a))) : null,
    hasRich(it.next) ? h("div", { class: "pgd-radar__next" }, h("span", { class: "pgd-k" }, copy.next), rich(ctx, it.next, "p"),
      hasRich(it.who) ? h("p", { class: "pgd-muted" }, `${copy.who}: `, rich(ctx, it.who)) : null) : null)));
}

export function notes(ctx: Ctx): HTMLElement {
  const raw = ctx.spec.notes;
  const list: Rich[] = Array.isArray(raw) ? (raw as Rich[]) : (raw?.items ?? []);
  const items = list.filter((n) => hasRich(n));
  if (!items.some((n) => typeof n === "string" && n === copy.notAnAudit)) items.push(copy.notAnAudit);
  return h("ol", { class: "pgd-notes" }, ...items.map((n) => rich(ctx, n, "li")));
}

export function footer(ctx: Ctx): HTMLElement {
  const f = ctx.spec.footer ?? {};
  const fp = fingerprintOf(ctx);
  const date = f.generated_on ?? (ctx.loaded.manifest.published_at ?? "").slice(0, 10);
  return h("footer", { class: "pgd-foot", "data-block": "footer" },
    h("p", {}, h("span", { class: "pgd-k" }, copy.fingerprint), h("code", { class: "pgd-fp", "data-fingerprint": fp }, fp)),
    date ? h("p", { class: "pgd-muted" }, `${copy.generated}: ${date}`) : null,
    h("p", { class: "pgd-muted" }, f.signoff_line ?? copy.signoffLine),
    h("p", { class: "pgd-muted" }, typeof f.not_an_audit === "string" ? f.not_an_audit : copy.notAnAudit));
}
