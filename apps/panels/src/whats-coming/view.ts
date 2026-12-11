// Panel C20 DOM: draws the view-model (model.ts). Text only, never HTML (ui-kit h). Greyscale; status by icon and word.
import { h, mount, glyph, type Child } from "@tivor/ui-kit";
import { copy, technical } from "../copy.ts";
import { leverUnit, type Line } from "./model.ts";
import { drawChart } from "./chart.ts";

type Any = Record<string, any>;

const chip = (text: string | null | undefined) => (text ? h("span", { class: "chip" }, text) : null);
const dl = (pairs: (string | null)[][]) =>
  h("dl", { class: "facts" }, ...pairs.filter((p) => p[1]).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
const note = (text: string | null | undefined) => (text ? h("p", { class: "note" }, text) : null);

function line(l: Line): HTMLElement {
  return h("li", { class: "line" },
    l.icon ? glyph(l.icon, "icon") : null,
    l.severity ? h("strong", {}, `${l.severity} `) : null,
    h("span", { class: "headline" }, l.headline), " ", chip(l.chip),
    l.howLikely ? h("div", { class: "likely" }, l.howLikely) : null);
}

/** Inline: up to 3 lines, the track-record line, at most 2 actions (03 §9.3). */
export function renderInline(root: HTMLElement, m: Any, on: { open: () => void; proof: () => void }) {
  mount(root, h("section", { class: "inline" },
    h("h1", {}, copy.title),
    m.lines.length ? h("ul", { class: "lines" }, ...m.lines.map(line)) : note(m.note ?? copy.nothing),
    m.track ? h("p", { class: "track" }, m.track) : null,
    h("div", { class: "actions" }, ...m.actions.map((a: string) =>
      h("button", { type: "button", class: a === "open" ? "btn primary" : "btn", onclick: a === "open" ? on.open : on.proof },
        copy.actions[a])))));
}

export type FullHandlers = {
  tab: (t: string) => void; trySc: (impactId: string, key: string, scenario: string) => void;
  tryLevers: (impactId: string, key: string, values: Record<string, string>, levers: Any[]) => void;
  evidence: (recId: string, ordinal: string) => void; openWeb: () => void;
  addEvent: () => void; more: (what: string) => void;
};

/** Fullscreen: tab bar plus the chosen tab's body. */
export function renderFull(root: HTMLElement, tabs: string[], active: string, body: Child, on: FullHandlers,
                           web: boolean) {
  mount(root, h("section", { class: "full" },
    h("div", { class: "head" }, h("h1", {}, copy.title),
      web ? h("button", { type: "button", class: "btn small", onclick: on.openWeb }, copy.openWeb) : null),
    h("div", { class: "tabs", role: "tablist" }, ...tabs.map((t) =>
      h("button", { type: "button", role: "tab", class: "tab", "aria-selected": t === active ? "true" : "false",
                    onclick: () => on.tab(t) }, copy.tabs[t]))),
    h("div", { class: "body", role: "tabpanel" }, body)));
}

export function impactsBody(cards: Any[], previews: Record<string, Any>, on: FullHandlers): HTMLElement {
  if (!cards.length) return h("div", {}, note(copy.nothing));
  return h("div", { class: "cards" }, ...cards.map((c) => h("article", { class: "card", id: `impact-${c.id}` },
    h("h2", {}, c.icon ? glyph(c.icon, "icon") : null, c.severity ? h("strong", {}, `${c.severity} `) : null, c.headline, " ", chip(c.chip)),
    dl(c.facts),
    c.why ? h("p", {}, h("strong", {}, `${copy.why}: `), c.why) : null,
    c.proof.length ? h("div", { class: "proof" }, h("h3", {}, copy.proof),
      h("ul", {}, ...c.proof.map((p: Any) => h("li", {}, p.display, p.where ? h("span", { class: "muted" }, ` · ${p.where}`) : null,
        c.recId && p.ordinal ? h("button", { type: "button", class: "btn small", onclick: () => on.evidence(c.recId, p.ordinal) },
          copy.openOriginal) : null)))) : null,
    c.assumptions.length ? h("div", {}, h("h3", {}, copy.assumptions), h("ul", {}, ...c.assumptions.map((a: string) => h("li", {}, a)))) : null,
    c.actions.length ? h("div", { class: "todo" }, h("h3", {}, copy.whatToDo), h("ol", {}, ...c.actions.map((a: Any) =>
      h("li", {},
        h("p", {}, a.text),
        dl([[copy.who, a.who], [copy.by, a.by]]),
        a.effect ? h("p", { class: "muted" }, a.effect, a.strength ? ` · ${copy.strength[a.strength] ?? a.strength}` : "") : null,
        h("div", { class: "try" }, h("span", { class: "muted" }, `${copy.tryOther}: `),
          ...Object.keys(copy.scenarios).map((s) => h("button", { type: "button", class: "btn small",
            onclick: () => on.trySc(c.id, a.key, s) }, copy.scenarios[s]))),
        a.levers.length ? leverBox(c.id, a.key, a.levers, on) : null,
        previews[a.key] ? previewBox(previews[a.key]) : null)))) : null,
    c.allDone ? h("p", {}, h("strong", {}, `${copy.ifAllDone}: `), c.allDone) : null,
    note(c.note))));
}

/** One slider per lever, bounded to its registered range and step; the value is sent as typed text and code
 *  (tool 131) works out the result. The slider's own value is the only thing the panel prints that it did not get from
 *  the server, and it is a value the person chose inside the registered range, never a figure code worked out. */
function leverBox(impactId: string, key: string, levers: Any[], on: FullHandlers): HTMLElement {
  const values: Record<string, string> = {};
  const rows = levers.map((l) => {
    values[l.id] = l.presets?.expected ?? l.min;
    const shown = h("output", {}, `${values[l.id]} ${leverUnit(l)}`.trim());
    const input = h("input", { type: "range", min: l.min, max: l.max, step: l.step ?? "any", value: values[l.id],
                               "aria-describedby": `src-${key}-${l.id}` }) as HTMLInputElement;
    input.addEventListener("input", () => { values[l.id] = input.value; shown.textContent = `${input.value} ${leverUnit(l)}`.trim(); });
    return h("div", { class: "lever" }, h("label", {}, h("span", {}, l.label), " ", input, " ", shown),
      l.source ? h("p", { class: "muted", id: `src-${key}-${l.id}` }, l.source) : null);
  });
  return h("div", { class: "levers" }, ...rows,
    h("button", { type: "button", class: "btn small", onclick: () => on.tryLevers(impactId, key, { ...values }, levers) },
      copy.workItOut));
}

export function previewBox(p: Any): HTMLElement {
  if (p.error) return h("p", { class: "note", role: "status" }, p.error);
  return h("div", { class: "preview", role: "status" }, chip(p.chip), dl(p.lines), note(p.poolNote), note(p.note),
    h("p", { class: "muted" }, `${copy.workedOut} ${copy.notPromise}`));
}

export function seriesBody(views: Any[]): HTMLElement {
  return h("div", { class: "series" }, ...views.map((v) => {
    if (v.cant) return h("article", { class: "card" }, h("h2", {}, v.label, " ", chip(v.chip)),
      h("p", {}, glyph("–", "icon"), " ", v.cant.reason), v.cant.fix ? h("p", {}, h("strong", {}, `${copy.cantFix}: `), v.cant.fix) : null);
    const canvas = h("canvas", {}) as HTMLCanvasElement;
    const box = v.chart ? h("div", { class: "chart" }, canvas) : null;
    const el = h("article", { class: "card" },
      h("h2", {}, v.label, " ", chip(v.chip)),
      box,
      v.track ? h("p", { class: "track" }, v.track) : null,
      v.rangeSummary ? h("p", {}, v.rangeSummary) : null,
      h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, copy.range.low), h("th", {}, copy.range.middle),
          h("th", {}, copy.range.high))),
        h("tbody", {},
          ...v.history.map(([p, val]: string[]) => h("tr", { class: "past" }, h("th", {}, p), h("td", { colspan: "3" }, val))),
          ...v.rows.map((r: Any) => h("tr", {}, h("th", {}, r.period, r.rough ? h("span", { class: "muted" }, ` (${copy.rough})`) : null),
            h("td", {}, r.low), h("td", {}, r.middle), h("td", {}, r.high))))),
      v.method ? h("p", { class: "muted" }, `${copy.method}: ${v.method}`) : null,
      v.basis?.[0] ? h("p", { class: "muted" }, `${copy.basis}: ${v.basis[0]} – ${v.basis[1]}`) : null,
      note(v.changeNote), note(v.note));
    if (v.chart) queueMicrotask(() => { if (!drawChart(canvas, v.chart, v.label)) box?.remove(); });
    return el;
  }));
}

const COLS = ["method", "typicalMiss", "mase", "missShare", "inBand", "intervalScore", "origins"] as const;

export function testedBody(views: Any[], on: FullHandlers): HTMLElement {
  return h("div", { "data-technical": "" }, ...views.map((v) => h("article", { class: "card" },
    h("h2", {}, v.label),
    v.span[0] ? h("p", { class: "muted" }, `${v.span[0]} – ${v.span[1]} · ${v.span[2]}`) : null,
    h("table", {}, h("thead", {}, h("tr", {}, ...COLS.map((k) => h("th", {}, technical.heads[k])))),
      h("tbody", {}, ...v.methods.map((m: Any) => h("tr", {},
        h("th", {}, m.chosen ? glyph("✓", "icon") : null, m.chosen ? " " : null, m.name,
          m.eligible ? null : h("span", { class: "muted" }, ` (${technical.notUsed})`)),
        ...COLS.slice(1).map((k) => h("td", {}, m[k] ?? "—")))))),
    note(v.note),
    v.hasMore ? h("button", { type: "button", class: "btn small", onclick: () => on.more(`tested:${v.id}`) }, copy.more) : null)),
    h("h3", {}, technical.wordsTitle),
    h("dl", { class: "facts" }, ...technical.words.flatMap((w) => [h("dt", {}, w.word), h("dd", {}, w.plain)])));
}

export function lastBody(v: Any): HTMLElement {
  return h("div", {}, h("h2", {}, v.title), note(v.summary),
    h("table", {}, h("tbody", {}, ...v.rows.map(([p, r]: string[]) => h("tr", {}, h("th", {}, p), h("td", {}, r))))), note(v.note));
}

export function eventsBody(e: { used: string[]; keptOut: string[] }, on: FullHandlers): HTMLElement {
  const list = (title: string, xs: string[]) => xs.length ? h("div", {}, h("h3", {}, title), h("ul", {}, ...xs.map((x) => h("li", {}, x)))) : null;
  return h("div", {}, !e.used.length && !e.keptOut.length ? note(copy.noEvents) : null,
    list(copy.eventsUsed, e.used), list(copy.eventsKeptOut, e.keptOut),
    h("button", { type: "button", class: "btn primary", onclick: on.addEvent }, copy.addEvent));
}

export function trackBody(v: Any | null, error: string | null, on: FullHandlers): HTMLElement {
  if (error || !v) return h("div", {}, note(error ?? copy.loading));
  return h("div", {}, h("ul", {}, ...v.lines.map((l: string) => h("li", {}, l))), note(v.note),
    v.hasMore ? h("button", { type: "button", class: "btn small", onclick: () => on.more("track") }, copy.more) : null);
}

export const message = (text: string) => h("p", { class: "note", role: "status" }, text);
