// Panel C20 "What's coming": the pure view-model (no DOM, no host). It only re-arranges what code served
// (pg.prescribe.whats_coming_view through the chat tools 127-135 and GET /api/panel/forecast*): it never computes,
// rounds or formats a figure (15 §13.2; CLAUDE.md N1, §3.3). The one use of numbers is placing chart marks, read from
// code's exact decimal strings in `plot`, as the dashboard's svg.ts pos() does; every label and hover prints the served
// display string.
import { copy } from "../copy.ts";

type Any = Record<string, any>;
export type Line = { kind: "impact" | "series"; icon?: string; severity?: string; chip: string; headline: string; howLikely: string };

const INLINE_LINES = 3;                               // 03 §9.3: an inline view shows at most 3 lines and 2 actions

/** The first forecast series' track-record line, or the last-check summary on a re-check job. */
function trackLine(list: Any | null | undefined): string | null {
  if (!list) return null;
  const lc = list.lastcheck;
  if (typeof lc === "string" && lc) return lc;
  if (lc && typeof lc.summary === "string" && lc.summary) return lc.summary;
  const s = (list.series ?? []).find((x: Any) => x.status === "forecast" && x.track_record);
  return s ? s.track_record : null;
}

function seriesLine(s: Any): Line {
  const cant = s.status !== "forecast";
  return { kind: "series", chip: s.chip, headline: s.label ?? s.cant?.label,
           howLikely: cant ? s.cant?.reason_text : s.range_summary };
}

/** The inline card, from tool 130 (impacts) or tool 127 (the list); `detail` is the /api/panel/forecast answer, if loaded. */
export function inline(served: Any, detail: Any | null) {
  if (Array.isArray(served.impacts)) {
    const shown = served.impacts.slice(0, INLINE_LINES);
    const lines: Line[] = shown.map((i: Any) => ({ kind: "impact", icon: i.severity_icon, severity: i.severity_label,
      chip: i.label, headline: i.headline, howLikely: i.facts?.how_likely }));
    const actions = ["open"];
    if (shown[0]?.proof?.length) actions.push("proof");
    return { lines, actions, track: trackLine(detail?.list), note: served.note ?? null };
  }
  const lines = (served.series ?? []).slice(0, INLINE_LINES).map(seriesLine);
  return { lines, actions: ["open"], track: trackLine(served), note: served.note ?? null };
}

/** Fullscreen tabs, in the order of 15 §13.2. */
export function tabs(detail: Any, who: { admin: boolean }): string[] {
  const lc = detail.lastcheck;
  const recheck = !!lc && ((lc.forecasts?.length ?? 0) > 0 || (lc.impacts?.length ?? 0) > 0);
  return ["impacts", "forecasts", "tested", ...(recheck ? ["last"] : []), "events", ...(who.admin ? ["track"] : [])];
}

/** Owner, 2026-12-01: a lever becomes a slider only with its approved plain-words name (the registry's `label`);
 *  without one the card offers only Cautious / Expected / Ambitious. */
const named = (l: Any) => typeof l?.label === "string" && l.label.trim() !== "";

/** Impact cards: the tool 130 items, plus what only the panel API's `extras` carry (the recommendation id and proof
 *  ordinals behind See proof, and each action's lever ranges behind Try other values). */
export function impactCards(detail: Any) {
  return (detail.impacts?.impacts ?? []).map((i: Any) => {
    const x = detail.extras?.impacts?.[i.impact_id] ?? null;
    return {
      id: i.impact_id, icon: i.severity_icon, severity: i.severity_label, chip: i.label, tag: i.tag,
      headline: i.headline, why: i.why, note: i.note ?? null, recId: x?.rec_id ?? null,
      facts: [[copy.when, i.facts?.when], [copy.howLikely, i.facts?.how_likely], [copy.howBig, i.facts?.how_big]],
      proof: (i.proof ?? []).map((p: Any, n: number) => ({ display: p.display, where: p.where, ordinal: x?.proof?.[n] ?? null })),
      assumptions: i.assumptions ?? [],
      actions: (i.actions ?? []).map((a: Any) => ({ key: a.action_key, text: a.text, who: a.who, by: a.by,
        effect: a.effect, strength: a.strength, levers: (x?.actions?.[a.action_key]?.levers ?? []).filter(named) })),
      allDone: i.all_done ?? null,
    };
  });
}

/** The tool 103 call behind See proof: the original page or cell of one proof item. */
export function evidenceCall(recId: string | null, ordinal: string | null) {
  if (!recId || typeof ordinal !== "string" || !/^\d+$/.test(ordinal)) return null;
  return { name: "pg_evidence_open", arguments: { rec_id: recId, evidence_ordinal: Number(ordinal) } };
}

const DECIMAL = /^-?\d+(\.\d+)?$/;

/** Chart marks from code's exact decimal strings in the panel API's `extras.plots` (history, then low / middle /
 *  high per forecast period, the safety floor, event markers). Labels and hovers are the served display strings. */
function chart(f: Any, plot: Any | null) {
  const hist: Any[] = f.history ?? [], pts: Any[] = f.points ?? [];
  if (!plot) return null;
  const parts = { history: plot.history, low: plot.low, middle: plot.middle, high: plot.high };
  if (!Array.isArray(parts.history) || parts.history.length !== hist.length) return null;
  for (const k of ["low", "middle", "high"] as const)
    if (!Array.isArray(parts[k]) || parts[k].length !== pts.length) return null;
  if (!Object.values(parts).every((xs: string[]) => xs.every((x) => typeof x === "string" && DECIMAL.test(x)))) return null;
  const pad = (n: number) => Array(n).fill(null);
  const ahead = (xs: string[]) => [...pad(hist.length), ...xs.map(Number)];
  const aheadTip = (k: "low" | "middle" | "high") => [...pad(hist.length), ...pts.map((p) => p[k])];
  const fl = plot.floor;
  const floor = fl && typeof fl.value === "string" && DECIMAL.test(fl.value)
    ? { y: Number(fl.value), label: fl.label, display: fl.display } : null;
  const periods = [...hist.map((h) => h.period), ...pts.map((p) => p.period)];
  const markers = (plot.markers ?? []).map((m: Any) => ({ index: periods.indexOf(m.period), label: m.label }))
    .filter((m: Any) => m.index >= 0);
  return {
    floor, markers,
    labels: [...hist.map((h) => h.period_label), ...pts.map((p) => p.period_label)],
    history: [...parts.history.map(Number), ...pad(pts.length)],
    low: ahead(parts.low), middle: ahead(parts.middle), high: ahead(parts.high),
    tips: { history: [...hist.map((h) => h.value), ...pad(pts.length)],
            low: aheadTip("low"), middle: aheadTip("middle"), high: aheadTip("high") },
  };
}

/** One series in full, from forecast_detail, with its plot from the panel API's extras (if any). */
export function seriesView(detail: Any, plot: Any | null = null) {
  const f = detail.forecast ?? {};
  if (f.status !== "forecast" || f.cant) {
    return { id: detail.forecast_id, label: f.label ?? f.cant?.label, chip: f.chip,
             cant: { reason: f.cant?.reason_text, fix: f.cant?.fix ?? null }, chart: null, rows: [], history: [] };
  }
  return {
    id: detail.forecast_id, label: f.label, chip: f.chip, tag: f.tag, cant: null,
    method: f.method_line ?? null, basis: [f.basis_from, f.basis_to], track: f.track_record ?? null,
    rangeSummary: f.range_summary ?? null, changeNote: f.change_note ?? null, note: detail.note ?? null,
    history: (f.history ?? []).map((h: Any) => [h.period_label, h.value]),
    rows: (f.points ?? []).map((p: Any) => ({ period: p.period_label, low: p.low, middle: p.middle, high: p.high, rough: !!p.rough })),
    chart: chart(f, plot),
  };
}

/** The job's known events (extras.events): in the main forecast, or kept out of it. */
export function events(detail: Any) {
  const all: Any[] = detail.extras?.events ?? [];
  return { used: all.filter((e) => e.in_main_forecast).map((e) => e.label),
           keptOut: all.filter((e) => !e.in_main_forecast).map((e) => e.label) };
}

/** The tool 131 call for "Try other values": a named scenario or lever values as typed text. */
export function previewCall(impactId: string, actionKey: string,
                            choice: { scenario: string } | { levers: Record<string, string> }) {
  return { name: "pg_forecast_action_preview",
           arguments: { impact_id: impactId, actions: [{ action_key: actionKey, ...choice }] } };
}

/** What tool 131 returned, as lines; nothing is worked out here. */
export function previewView(served: Any) {
  return {
    chip: served.label, tag: served.tag, note: served.note ?? null, poolNote: served.pool_note ?? null,
    lines: [[copy.before, served.from_how_likely], [copy.after, served.how_likely], [copy.when, served.when],
            [copy.howBig, served.how_big]],
  };
}

// Exact decimal comparison for the lever check (no floats): scale both strings to a common number of places.
function scaled(a: string, places: number): bigint {
  const neg = a.startsWith("-");
  const [i, d = ""] = (neg ? a.slice(1) : a).split(".");
  const v = BigInt(i + d.padEnd(places, "0"));
  return neg ? -v : v;
}
const places = (...xs: string[]) => Math.max(...xs.map((x) => (x.split(".")[1] ?? "").length));

/** A lever value is sent only inside its registered range and on its step (the extras' {min, max, step}, the very
 *  bounds tool 131 checks); a fixed lever is never offered. */
/** The unit text shown after a slider's value: the registry's `unit_label` when it has one (owner B1a, 2026-12-02:
 *  "weeks from now" for the week a payment lands), else its unit. Served text only; nothing is worked out here. */
export function leverUnit(lever: Any): string {
  const u = lever?.unit_label ?? lever?.unit;
  return typeof u === "string" ? u : "";
}

export function leverOk(lever: Any, value: string): boolean {
  if (!lever || lever.fixed || !named(lever) || typeof value !== "string" || !DECIMAL.test(value)) return false;
  const { min, max } = lever;
  const step = lever.step ?? null;
  if (![min, max].every((x) => typeof x === "string" && DECIMAL.test(x))) return false;
  if (step !== null && !(typeof step === "string" && DECIMAL.test(step))) return false;
  const p = places(value, min, max, step ?? "0");
  const v = scaled(value, p), lo = scaled(min, p), hi = scaled(max, p);
  if (v < lo || v > hi) return false;
  if (step === null) return true;
  const st = scaled(step, p);
  if (st <= 0n) return false;
  return (v - lo) % st === 0n;
}

/** "How we tested this" (tool 129): the technical region (data-technical), every method as served, chosen first. */
export function testedView(bt: Any) {
  const methods = [...(bt.methods ?? [])].sort((a: Any, b: Any) => Number(!!b.chosen) - Number(!!a.chosen));
  return {
    technical: true, note: bt.note ?? null, hasMore: !!bt.has_more, changeAt: bt.change_at ?? null,
    span: [bt.test_origins?.from ?? null, bt.test_origins?.to ?? null, bt.test_origins?.count ?? null],
    methods: methods.map((m: Any) => ({ name: m.plain ?? m.method, chosen: !!m.chosen, eligible: !!m.eligible,
      typicalMiss: m.typical_miss ?? null, mase: m.mase ?? null, missShare: m.miss_share ?? null,
      inBand: m.in_band ?? null, intervalScore: m.interval_score ?? null, origins: m.origins ?? null })),
  };
}

/** "Last time" (tool 134): one row per earlier forecast and impact, as served. */
export function lastView(lc: Any) {
  const rows = [...(lc.forecasts ?? []), ...(lc.impacts ?? [])].map((x: Any) => [x.period, x.result_text]);
  return { title: lc.title, summary: lc.summary ?? null, rows, note: lc.note ?? null };
}

/** Admin "Track record" (tool 135): the served count lines only. */
export function trackView(tr: Any) {
  return { lines: [...(tr.by_series ?? []), ...(tr.by_word ?? [])].map((x: Any) => x.line),
           hasMore: !!tr.has_more, note: tr.note ?? null };
}
