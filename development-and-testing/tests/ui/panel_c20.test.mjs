// Panel C20 "What's coming" (B-5; 15-FORECAST-TEAM §13.2; 05 §11.4 C20 row; 03 §9.3 host limits, §9.4 data paths):
// the panel's view-model (apps/panels/src/whats-coming/model.ts), no DOM needed. Made-up data shaped exactly like the
// served objects of pg.prescribe.whats_coming_view (synthetic, CLAUDE.md S6).
// Run: node --test development-and-testing/tests/ui/panel_c20.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = join(HERE, "..", "..", "..", "apps", "panels", "src");
const M = await import(pathToFileURL(join(SRC, "whats-coming", "model.ts")).href);
const { copy } = await import(pathToFileURL(join(SRC, "copy.ts")).href);

const impact = (n, extra = {}) => ({
  impact_id: `i${n}`, forecast: true, tag: "A", label: "Forecast", severity: "high", severity_label: "Act soon",
  severity_icon: "!", headline: `Cash may fall below your safety floor in week ${n + 10}`,
  why: "Two large supplier payments fall in the same fortnight.",
  facts: { when: `Mar 2026 (week ${n + 10})`, how_likely: `Possible: in ${20 + n} of 52 tests on your past records`,
           how_big: `about $${n}2,400 below the floor` },
  proof: n === 1 ? [{ kind: "metric", display: "$184,200", link: "cash_balance@M2026-01", where: "Locked numbers" }] : [],
  assumptions: ["Customers keep paying as fast as in the last six months."],
  actions: [{ action_key: `i${n}:fa_chase`, action_id: "fa_chase", order: "1", text: "Chase the three largest open invoices.",
              who: "the owner", by: "Feb 2026", strength: "strong", effect: "If done by Feb 2026: Possible → Unlikely",
              plan_action_id: null, proof: [] }],
  all_done: "If all are done: Unlikely (8 of 52 tests)", ...extra,
});

const series = (n, status = "forecast") => status === "forecast" ? {
  forecast_id: `f${n}`, series_id: "cash_balance", label: `Cash at the bank ${n}`, grain: "month", status, forecast: true,
  tag: "A", chip: "Forecast", method: "seasonal_naive", method_line: "Worked out from the same month last year.",
  basis_from: "Jan 2023", basis_to: "Dec 2025", rough: false, track_record: "In past tests the range held 41 of 48 times.",
  held: "41", tested: "48", range_summary: "$150,100 to $201,300 for Jan 2026, middle $176,000",
  points: [{ period: "M2026-01", period_label: "Jan 2026", low: "$150,100", middle: "$176,000", high: "$201,300", rough: false, tag: "A" },
           { period: "M2026-02", period_label: "Feb 2026", low: "$139,000", middle: "$171,500", high: "$208,900", rough: true, tag: "A" }],
  change_note: null,
} : { forecast_id: `f${n}`, series_id: "sales", label: `Sales ${n}`, status, forecast: true, tag: "A", chip: "Forecast",
      cant: { label: `Sales ${n}`, reason_text: "Can't forecast this reliably from these records.", fix: "Send 12 more months of sales." } };

const list = (k = 2) => ({ job_id: "j1", ready: true, mode: "full", data_note: null,
  series: [series(1), ...(k > 1 ? [series(2, "cant_forecast")] : [])], impacts_shown: "3", impacts_held_back: "1",
  lastcheck: null, note: "Every figure is a forecast: say it as a range, with its track record. A forecast, not a promise." });
const impacts = (k = 3) => ({ job_id: "j1", include: "shown", impacts: Array.from({ length: k }, (_, i) => impact(i + 1)),
  held_back: [], not_fired: [], note: "Each one is a forecast: give when, how likely and how big exactly as returned." });
const detailOf = (s) => ({ forecast_id: s.forecast_id, job_id: "j1", forecast: { ...s, history: [
  { period: "M2025-11", period_label: "Nov 2025", value: "$188,900", tag: "V" },
  { period: "M2025-12", period_label: "Dec 2025", value: "$181,250", tag: "V" }],
  gates_passed: [], events_used: [{ label: "Grant payment due 15 Feb 2026" }], events_kept_out: [{ label: "Possible new order" }],
  assumptions: [] }, note: "Every figure is a forecast range worked out by code. A forecast, not a promise." });
// extras: what only GET /api/panel/forecast adds (pg.prescribe.whats_coming_view.panel_extras)
const extras = () => ({
  plots: {},
  impacts: { i1: { rec_id: "r1", proof: ["0"], actions: { "i1:fa_chase": { levers: [
    { id: "share", label: "A planted lever name", unit: "%", min: "25", max: "50", step: "5", presets: { cautious: "25", expected: "40", ambitious: "50" },
      source: "Tivor's default range, not yet worked out from this client's records" }] } } } },
  events: [{ label: "Grant payment due 15 Feb 2026", date: "2026-02-15", in_main_forecast: true, tag: "V" },
           { label: "Possible new order", date: "2026-03-01", in_main_forecast: false, tag: "A" }],
});
const detail = () => { const l = list(); return { list: l, impacts: impacts(), lastcheck: { job_id: "j1", title: "How our last forecast did",
  summary: null, forecasts: [], impacts: [] }, series: l.series.map(detailOf), extras: extras() }; };

/** Every string anywhere in a value. */
function strings(v, out = []) {
  if (typeof v === "string") out.push(v);
  else if (Array.isArray(v)) v.forEach((x) => strings(x, out));
  else if (v && typeof v === "object") Object.values(v).forEach((x) => strings(x, out));
  return out;
}
const COPY = new Set(strings(copy));
/** The panel never computes a figure (15 §13.2): every string it shows that holds a digit is a served string or copy. */
function onlyServed(model, ...inputs) {
  const served = new Set(inputs.flatMap((i) => strings(i)));
  const made = strings(model).filter((s) => /[0-9]/.test(s) && !served.has(s) && !COPY.has(s));
  assert.deepEqual(made, [], "the panel made these strings itself");
}

// ---------- inline (opened by #130 or #127) ----------

test("inline from #130: at most 3 impact lines, each with its severity, chip and how likely exactly as served", () => {
  const r = impacts(5);
  const m = M.inline(r, detail());
  assert.equal(m.lines.length, 3);
  assert.deepEqual(m.lines[0], { kind: "impact", icon: "!", severity: "Act soon", chip: "Forecast",
    headline: r.impacts[0].headline, howLikely: r.impacts[0].facts.how_likely });
  onlyServed(m, r, detail());
});

test("inline has at most 2 actions: Open, and See proof only when the first impact has proof", () => {
  const withProof = M.inline(impacts(2), null);
  assert.deepEqual(withProof.actions, ["open", "proof"]);
  const r = impacts(1);
  r.impacts[0].proof = [];
  assert.deepEqual(M.inline(r, null).actions, ["open"]);
  assert.ok(M.inline(impacts(3), null).actions.length <= 2);
});

test("inline track-record line: the served line of the first forecast series (or the last-check summary on a re-check job)", () => {
  const d = detail();
  assert.equal(M.inline(impacts(1), d).track, d.list.series[0].track_record);
  d.list.lastcheck = "Last time the range held for 2 of 3 forecasts.";
  assert.equal(M.inline(impacts(1), d).track, "Last time the range held for 2 of 3 forecasts.");
  assert.equal(M.inline(impacts(1), null).track, null);
});

test("inline from #127: series lines with their range summary as served", () => {
  const l = list();
  const m = M.inline(l, null);
  assert.deepEqual(m.lines[0], { kind: "series", chip: "Forecast", headline: "Cash at the bank 1",
    howLikely: l.series[0].range_summary });
  assert.deepEqual(m.lines[1], { kind: "series", chip: "Forecast", headline: "Sales 2",
    howLikely: "Can't forecast this reliably from these records." });
  assert.equal(m.track, l.series[0].track_record);
  onlyServed(m, l);
});

test("inline with nothing ready says so in the served words", () => {
  const empty = { job_id: "j1", include: "shown", impacts: [], held_back: [], not_fired: [], note: "No impacts are shown for this job." };
  const m = M.inline(empty, null);
  assert.deepEqual(m.lines, []);
  assert.equal(m.note, "No impacts are shown for this job.");
  assert.deepEqual(m.actions, ["open"]);
});

// ---------- fullscreen ----------

test("fullscreen tabs in the order of 15 §13.2; Last time only on a re-check job; Track record only for an admin", () => {
  const d = detail();
  assert.deepEqual(M.tabs(d, { admin: false }), ["impacts", "forecasts", "tested", "events"]);
  d.lastcheck.forecasts = [{ ref: "f0", period: "Dec 2025", result: "inside", line: "Cash: inside the range" }];
  assert.deepEqual(M.tabs(d, { admin: true }), ["impacts", "forecasts", "tested", "last", "events", "track"]);
  for (const t of M.tabs(d, { admin: true })) assert.ok(copy.tabs[t], t);
});

test("impact cards carry when, how likely, how big, why, proof, assumptions and actions exactly as served", () => {
  const d = detail();
  const cards = M.impactCards(d);
  assert.equal(cards.length, 3);
  const c = cards[0], src = d.impacts.impacts[0];
  assert.deepEqual(c.facts, [[copy.when, src.facts.when], [copy.howLikely, src.facts.how_likely], [copy.howBig, src.facts.how_big]]);
  assert.equal(c.why, src.why);
  assert.equal(c.recId, "r1");                                      // See proof opens #103 with these
  assert.deepEqual(c.proof, [{ display: "$184,200", where: "Locked numbers", ordinal: "0" }]);
  assert.deepEqual(c.actions[0], { key: "i1:fa_chase", text: src.actions[0].text, who: "the owner", by: "Feb 2026",
    effect: src.actions[0].effect, strength: "strong", levers: d.extras.impacts.i1.actions["i1:fa_chase"].levers });
  assert.equal(cards[1].recId, null);                                 // no extras for it: no proof link, no levers
  assert.deepEqual(cards[1].actions[0].levers, []);
  assert.equal(c.allDone, src.all_done);
  onlyServed(cards, d);
});

test("a series view lists history and the low, middle and high of each period as served, with its track record", () => {
  const d = detail();
  const v = M.seriesView(d.series[0]);
  assert.equal(v.label, "Cash at the bank 1");
  assert.equal(v.track, d.series[0].forecast.track_record);
  assert.deepEqual(v.history, [["Nov 2025", "$188,900"], ["Dec 2025", "$181,250"]]);
  assert.deepEqual(v.rows[1], { period: "Feb 2026", low: "$139,000", middle: "$171,500", high: "$208,900", rough: true });
  onlyServed(v, d);
});

test("a series that can't be forecast shows its reason and fix, and no chart", () => {
  const v = M.seriesView(detail().series[1]);
  assert.equal(v.cant.reason, "Can't forecast this reliably from these records.");
  assert.equal(v.cant.fix, "Send 12 more months of sales.");
  assert.equal(v.chart, null);
});

test("the chart is placed only from code's exact decimal strings; without them there is no chart and the list stays", () => {
  const d = detail();
  assert.equal(M.seriesView(d.series[0], d.extras.plots.f1).chart, null);   // no sizing values served: no chart
  const plot = { history: ["188900.00", "181250.00"], low: ["150100.00", "139000.00"],
    middle: ["176000.00", "171500.00"], high: ["201300.00", "208900.00"],
    floor: { value: "160000.00", display: "$160,000", label: "Your safety floor" },
    markers: [{ period: "M2026-02", label: "Grant payment due 15 Feb 2026" }] };
  const c = M.seriesView(d.series[0], plot).chart;
  assert.deepEqual(c.labels, ["Nov 2025", "Dec 2025", "Jan 2026", "Feb 2026"]);
  assert.deepEqual(c.history, [188900, 181250, null, null]);
  assert.deepEqual(c.middle, [null, null, 176000, 171500]);
  assert.deepEqual(c.tips.middle, [null, null, "$176,000", "$171,500"]);   // what a hover prints: served strings
  assert.deepEqual(c.floor, { y: 160000, label: "Your safety floor", display: "$160,000" });
  assert.deepEqual(c.markers, [{ index: 3, label: "Grant payment due 15 Feb 2026" }]);
  onlyServed({ ...c, history: null, low: null, middle: null, high: null, floor: { ...c.floor, y: null } }, d, plot);
  assert.equal(M.seriesView(d.series[0], { ...plot, floor: null, markers: [] }).chart.floor, null);
  assert.equal(M.seriesView(d.series[0], { ...plot, low: ["about 150k", "139000.00"] }).chart, null);  // not exact: none
  assert.equal(M.seriesView(d.series[0], { ...plot, high: ["201300.00"] }).chart, null);               // wrong length: none
});

test("known events: used and kept out, as served in the extras", () => {
  const e = M.events(detail());
  assert.deepEqual(e, { used: ["Grant payment due 15 Feb 2026"], keptOut: ["Possible new order"] });
  assert.deepEqual(M.events({ ...detail(), extras: undefined }), { used: [], keptOut: [] });
});

test("See proof asks #103 for the original, by recommendation id and proof ordinal", () => {
  assert.deepEqual(M.evidenceCall("r1", "2"), { name: "pg_evidence_open", arguments: { rec_id: "r1", evidence_ordinal: 2 } });
  assert.equal(M.evidenceCall(null, "0"), null);
  assert.equal(M.evidenceCall("r1", "x"), null);
});

test("Try other values asks code (#131) and prints only what code returned", () => {
  assert.deepEqual(M.previewCall("i1", "i1:fa_chase", { scenario: "cautious" }),
    { name: "pg_forecast_action_preview", arguments: { impact_id: "i1", actions: [{ action_key: "i1:fa_chase", scenario: "cautious" }] } });
  assert.deepEqual(M.previewCall("i1", "i1:fa_chase", { levers: { share: "35" } }).arguments.actions,
    [{ action_key: "i1:fa_chase", levers: { share: "35" } }]);
  const served = { impact_id: "i1", label: "Forecast", tag: "A", note: "A forecast, not a promise.", saved: false, actions: [],
    hits: "9", replays: "52", likelihood_word: "unlikely", how_likely: "Unlikely: in 9 of 52 tests on your past records",
    from_how_likely: "Possible: in 21 of 52 tests on your past records", when: "Apr 2026", how_big: "about $4,100", pool_note: null };
  const p = M.previewView(served);
  assert.deepEqual(p.lines, [[copy.before, served.from_how_likely], [copy.after, served.how_likely], [copy.when, "Apr 2026"],
    [copy.howBig, "about $4,100"]]);
  assert.equal(p.chip, "Forecast");
  onlyServed(p, served);
});

test("a lever value outside its registered range or off its step is never sent", () => {
  const lever = detail().extras.impacts.i1.actions["i1:fa_chase"].levers[0];      // { min: "25", max: "50", step: "5" }
  assert.equal(M.leverOk(lever, "35"), true);
  assert.equal(M.leverOk(lever, "20"), false);
  assert.equal(M.leverOk(lever, "55"), false);
  assert.equal(M.leverOk(lever, "33"), false);
  assert.equal(M.leverOk(lever, "3e1"), false);
  assert.equal(M.leverOk({ value: "14", fixed: true }, "14"), false);   // a fixed lever is not offered
});

test("no slider without an approved name: a lever the server sends without a label is dropped and never sent", () => {
  const d = detail();
  const named = d.extras.impacts.i1.actions["i1:fa_chase"].levers[0];
  const unnamed = { ...named, id: "days", label: undefined };
  const blank = { ...named, id: "weeks", label: "  " };
  d.extras.impacts.i1.actions["i1:fa_chase"].levers = [named, unnamed, blank];
  assert.deepEqual(M.impactCards(d)[0].actions[0].levers.map((l) => l.id), ["share"]);   // Cautious / Expected / Ambitious stay
  assert.equal(M.leverOk(unnamed, "35"), false);
  assert.equal(M.leverOk(blank, "35"), false);
});

test("a slider's value shows the served unit text: the owner's 'weeks from now' for a week lever, else the unit", () => {
  assert.equal(M.leverUnit({ unit: "week", unit_label: "weeks from now" }), "weeks from now");   // owner B1a, 2026-12-02
  assert.equal(M.leverUnit({ unit: "%", unit_label: null }), "%");
  assert.equal(M.leverUnit({ unit: "days" }), "days");
  assert.equal(M.leverUnit({}), "");
});

// ---------- How we tested this, Last time, Track record ----------

test("How we tested this is the technical region: methods with the chosen one first, as served", () => {
  const bt = { forecast_id: "f1", data_technical: true, page: "1", has_more: false, change_at: null,
    methods: [{ method: "seasonal_naive", plain: "Same month last year", eligible: true, chosen: true, origins: "24",
                mase: "0.81", miss_share: "0.12", typical_miss: "$9,400", interval_score: "1.3", in_band: "21", held_by_h: {} },
              { method: "ets", plain: null, eligible: false, chosen: false, origins: "24", mase: null, miss_share: null,
                typical_miss: null, interval_score: null, in_band: null, held_by_h: {} }],
    test_origins: { from: "Jan 2024", to: "Dec 2025", count: "24" }, origins: [], likelihood: [],
    note: "This table compares every method on the same past dates, which flatters the winner." };
  const v = M.testedView(bt);
  assert.equal(v.technical, true);
  assert.deepEqual(v.methods[0], { name: "Same month last year", chosen: true, eligible: true, typicalMiss: "$9,400",
    mase: "0.81", missShare: "0.12", inBand: "21", intervalScore: "1.3", origins: "24" });   // 15 §8 columns
  assert.equal(v.methods[1].name, "ets");
  assert.deepEqual(v.span, ["Jan 2024", "Dec 2025", "24"]);
  assert.equal(v.hasMore, false);
  onlyServed(v, bt);
});

test("Last time and Track record print the served lines only", () => {
  const lc = { job_id: "j1", title: "How our last forecast did", summary: "The range held for 2 of 3 forecasts.",
    forecasts: [{ ref: "f0", period: "Dec 2025", result: "inside", result_text: "Inside the range", detail: {} }],
    impacts: [{ ref: "i0", period: "Jan 2026", result: "avoided", result_text: "Did not happen", detail: {},
                actions_done: "2", actions_total: "3" }], note: "Misses are shown with the same weight as hits." };
  const l = M.lastView(lc);
  assert.deepEqual(l.rows, [["Dec 2025", "Inside the range"], ["Jan 2026", "Did not happen"]]);
  assert.equal(l.summary, lc.summary);
  onlyServed(l, lc);
  const tr = { by_series: [{ line: "Cash at the bank: 41 of 48 ranges held" }], has_more: true, page: "1",
    by_rule: [], by_word: [{ line: "Of impacts called Possible, 9 of 30 happened" }], flags: [],
    note: "Counts only, across every re-check; no client is named." };
  const t = M.trackView(tr);
  assert.deepEqual(t.lines, ["Cash at the bank: 41 of 48 ranges held", "Of impacts called Possible, 9 of 30 happened"]);
  assert.equal(t.hasMore, true);
  onlyServed(t, tr);
});
