// The client dashboard shell (apps/dashboard/src), run in a test DOM (jsdom) on a made-up job (synthetic figures
// only, CLAUDE.md S6): figures printed exactly as served, the base-frame block order, the "Not measurable" lines,
// the period switch, the page self-test (04 §19.4) and its exposure for step 13's O7, and the block-7 preset check.
// Run: node --test development-and-testing/tests/ui/   (jsdom: `npm install` in development-and-testing/tests/ui)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, "..", "..", "..");
const SRC = join(REPO, "apps", "dashboard", "src");
const require = createRequire(import.meta.url);
let JSDOM = null;
try { ({ JSDOM } = require(join(HERE, "node_modules", "jsdom"))); } catch { /* DOM tests skip below */ }
const skip = JSDOM ? false : "jsdom is not installed: run `npm install` in development-and-testing/tests/ui";

if (JSDOM) {
  const dom = new JSDOM("<!doctype html><html><body><main id='app'></main></body></html>", { url: "http://localhost/j/J-2026-TEST01" });
  for (const k of ["window", "document", "Node", "HTMLElement", "Element", "SVGElement", "KeyboardEvent"]) globalThis[k] = dom.window[k];
}

const load = (p) => import(pathToFileURL(join(SRC, p)).href);
const { jobCode, load: loadFiles } = await load("load.ts");
const { selfTest } = await load("selftest.ts");
const D = JSDOM ? await load("app.ts") : null;
const P = await load("projection.ts");

import { job, FP, fig, NM } from "./dashboard-fixture.mjs";

function draw(loaded) {
  const root = document.getElementById("app");
  const result = D.drawDashboard(root, loaded);
  return { root, result };
}

// ---------------------------------------------------------------- tests

test("the job code comes from /j/<code> only", () => {
  assert.equal(jobCode("/j/J-2026-71F593"), "J-2026-71F593");
  assert.equal(jobCode("/j/J-2026-71F593/anything"), "J-2026-71F593");
  assert.equal(jobCode("/jobs/J-2026-71F593"), null);
  assert.equal(jobCode("/j/%3Cscript%3E"), null);
  assert.equal(jobCode("/"), null);
});

test("signed out, not published and could-not-load are told apart", async () => {
  const reply = (status) => async () => ({ status, json: async () => ({}) });
  assert.equal((await loadFiles("J-1", reply(401))).kind, "signed_out");
  assert.equal((await loadFiles("J-1", reply(404))).kind, "not_found");
  assert.equal((await loadFiles("J-1", reply(500))).kind, "error");
  const seen = [];
  const ok = async (path) => { seen.push(path); return { status: 200, json: async () => ({}) }; };
  assert.equal((await loadFiles("J-1", ok)).kind, "ok");
  assert.deepEqual(seen.sort(), ["/v1/dashboards/J-1", "/v1/dashboards/J-1/data.json", "/v1/dashboards/J-1/provenance.json", "/v1/dashboards/J-1/spec.json"]);
});

test("the self-test passes on consistent files", () => {
  const r = selfTest(job());
  assert.deepEqual(r.failures, []);
  assert.equal(r.passed, true);
  assert.ok(r.ran.includes("SELF-12") && r.ran.includes("DATA-01") && r.ran.includes("DATA-02") && r.ran.includes("SELF-25"));
  assert.ok(r.notRun.some((n) => n.rule === "SELF-21..37"), "a section without chart data is 'not run', never passed");
});

test("planted mismatches fail the self-test (D-T03)", () => {
  const a = job();
  a.data.metrics.find((m) => m.id === "category_out[pay]").amount = "401.00";            // categories no longer add up
  assert.ok(selfTest(a).failures.some((f) => f.rule === "DATA-02"));
  const b = job();
  b.spec.money_basics.figures.closing_cash = { ...b.spec.money_basics.figures.closing_cash, amount: "201.00" };
  const rb = selfTest(b).failures.map((f) => f.rule);
  assert.ok(rb.includes("SELF-12") && rb.includes("SELF-07.twin"));
  const c = job();
  c.data.metrics = c.data.metrics.filter((m) => m.id !== "operating_spend");             // a figure the page prints is missing
  assert.ok(selfTest(c).failures.some((f) => f.rule === "SELF-07.missing"));
  const d = job();
  d.spec.evidence.modules[1].type = "pie";                                                // not a registered type
  assert.ok(selfTest(d).failures.some((f) => f.rule === "SELF-20"));
  const e = job();
  e.spec.frame = ["header", "question", "solutions_panel", "key_numbers", "money_basics", "evidence", "radar", "fixes", "notes", "footer"];
  assert.ok(selfTest(e).failures.some((f) => f.rule === "SELF-02"));
  const f = job();
  f.spec.solutions_panel.actions.reverse();                                               // weaker action first
  assert.ok(selfTest(f).failures.some((x) => x.rule === "SELF-03"));
  const g = job();
  g.data.efm_sha256 = "cd".repeat(32);
  assert.ok(selfTest(g).failures.some((x) => x.rule === "SELF-08"));
  const h = job();
  h.provenance = { entries: {} };
  assert.ok(selfTest(h).failures.some((x) => x.rule === "SELF-07.where"));
});

test("figures print the served strings exactly, with their tags", { skip }, () => {
  const { root } = draw(job());
  const figs = [...root.querySelectorAll("[data-figure='1']")];
  assert.ok(figs.length > 5);
  const rev = root.querySelector("[data-tile] [data-ref='revenue_invoiced@FY24-25'] .pgd-fig__v");
  assert.equal(rev.textContent, "$1,000 (made-up)");                                      // pass-through, never re-formatted
  assert.ok(!root.textContent.includes("1000.00"), "exact amounts are never printed");
  assert.ok(figs.every((f) => ["V", "D", "A"].includes(f.getAttribute("data-tag"))));
  const a = root.querySelector("[data-ref='units_sold@FY24-25']");
  assert.ok(a.classList.contains("pgd-fig--a"), "an assumption looks different");
  const nm = root.querySelector("[data-tile] [data-ref='debt_outstanding@FY24-25']");
  assert.equal(nm.getAttribute("data-figure"), "not_measurable");
  assert.match(nm.textContent, /^— Not measurable$/);
  assert.equal(nm.querySelector(".tag"), null, "no tag on a not-measurable figure");
});

test("blocks follow the base frame, solutions panel directly under the header (D-T05)", { skip }, () => {
  const { root } = draw(job());
  const order = [...root.querySelectorAll("[data-block]")].map((e) => e.getAttribute("data-block"));
  assert.deepEqual(order, ["header", "solutions_panel", "question", "key_numbers", "money_basics", "evidence", "fixes", "notes", "footer"]);
  assert.equal(root.querySelector("[data-module]").getAttribute("data-module"), "lib.category_bars", "the hero is first");
  assert.match(root.querySelector("[data-fixes-none]").textContent, /works on its own/);
  assert.equal(root.querySelector("footer [data-fingerprint]").textContent, FP);
});

test("'Not measurable from these files' lines instead of zeros", { skip }, () => {
  const { root } = draw(job());
  const gap = root.querySelector("[data-gap='b2']");
  assert.equal(gap.textContent, "Not measurable from these files: lender statements");
  assert.match(root.querySelector("[data-chip='cant_tell']").textContent, /Not measurable from these files: lender statements/);
  assert.match(root.querySelector("[data-module='lib.metric_trend']").textContent, /not ready yet/);
});

test("the period switch shows the year's own figure or says it is not available", { skip }, () => {
  const { root } = draw(job());
  root.querySelector("[data-period='FY23-24']").click();
  assert.equal(root.querySelector("[data-period-shown]").getAttribute("data-period-shown"), "FY23-24");
  assert.equal(root.querySelector("[data-tile] [data-ref='revenue_invoiced@FY23-24'] .pgd-fig__v").textContent, "$900 (made-up)");
  assert.match(root.querySelector("[data-tile]:nth-child(2)").textContent, /Not available for this period/);
  assert.match(root.textContent, /written findings are about the main period/);
});

test("the self-test is exposed for step 13 (O7) and a failure shows the quiet banner", { skip }, () => {
  const { result } = draw(job());
  assert.equal(result.passed, true);
  assert.equal(window.__tivorSelfTest.passed, true);
  assert.equal(window.PG.selfTest().passed, true);
  const node = document.getElementById("tivor-self-test");
  assert.equal(node.getAttribute("data-passed"), "true");
  assert.deepEqual(JSON.parse(node.textContent).failures, []);
  const bad = job();
  bad.spec.evidence.modules[1].type = "pie";
  const { root, result: r2 } = draw(bad);
  assert.equal(r2.passed, false);
  assert.ok(root.querySelector("[data-unknown-type='pie']"), "an unknown type draws a plain line");
  assert.match(root.textContent, /Some figures could not be checked/);
  assert.equal(document.getElementById("tivor-self-test").getAttribute("data-passed"), "false");
  assert.ok(!JSON.stringify(window.__tivorSelfTest).includes("1000.00"), "no figure in the result");
});

test("client mode: the drawn page has no preview words, edit controls or layout words (O10, 09 §7.9)", { skip }, () => {
  // The lists of pg.final_checks (core.PREVIEW_ONLY_MINIMUM, dashboard.EDIT_CONTROLS / LAYOUT_WORDS), applied the way
  // html_hits applies them to the client-mode page step 13 reads.
  const preview = ["DESIGN PREVIEW", "SAMPLE DATA", "made up", "sample client"];
  const edit = ["contenteditable", "data-edit", 'class="editor', "dashboard-editor", "drag-handle"];
  const layout = ["Block 1", "Block 7", "LAYOUT", "Module slot", "lorem ipsum"];
  const a = job();
  for (const m of a.data.metrics) m.display = m.display.replace(" (made-up)", "");
  for (const t of a.spec.key_numbers.tiles) t.figure = t.figure && { ...t.figure, display: t.figure.display.replace(" (made-up)", "") };
  const { root } = draw(a);
  const html = root.outerHTML.toLowerCase();
  const hits = [...preview, ...edit].filter((s) => html.includes(s.toLowerCase()))
    .concat(layout.filter((w) => new RegExp(`(?<![a-z])${w.toLowerCase()}(?![a-z])`).test(html)));
  assert.deepEqual(hits, []);
});

test("where this number came from opens from a figure", { skip }, () => {
  const { root } = draw(job());
  root.querySelector("[data-tile] [data-ref='revenue_invoiced@FY24-25']").click();
  const dlg = document.querySelector("[role='dialog']");
  assert.ok(dlg);
  assert.match(dlg.textContent, /Definition of revenue_invoiced/);
  assert.match(dlg.textContent, /bank\.pdf › page 3 › line 7/);
  document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape" }));
  assert.equal(document.querySelector("[role='dialog']"), null);
});

test("block 7: browser strings equal the served strings at the three presets (SELF-09, D-T07)", () => {
  const FX = JSON.parse(readFileSync(join(REPO, "development-and-testing", "tests", "prescribe", "fixtures", "projection_parity.json"), "utf8"));
  const full = Object.values(FX.specs)[0];
  // The client view as pg.prescribe.solutions serves it: no build, no curve, no internal outputs.
  const client = { ...full, outputs: full.outputs.filter((o) => !o.internal) };
  delete client.build; delete client.curve;
  const served = (sc) => {
    const values = Object.fromEntries(Object.entries(full.levers).map(([k, v]) => [k, v.presets[sc]]));
    return { outputs: P.outputs(P.runnable({ spec: full }), values).map((o) => ({ id: o.id, display: o.value, before_display: o.before })) };
  };
  const view = { spec: client, cautious: served("cautious"), expected: served("expected"), ambitious: served("ambitious") };
  assert.deepEqual(P.presetMismatches(view), []);
  view.expected.outputs[0] = { ...view.expected.outputs[0], display: "$1 (planted)" };
  assert.equal(P.presetMismatches(view).length, 1);
  const text = readFileSync(join(SRC, "projection.ts"), "utf8") + readFileSync(join(REPO, "packages", "js", "projection", "formula.ts"), "utf8");
  assert.ok(!/\beval\s*\(|new\s+Function\s*\(/.test(text), "no eval and no Function");
  if (!JSDOM) return;
  // Drawn: one tab named by the problem, the three cases (Expected first), sliders within range, no payback.
  view.expected.outputs[0] = { ...view.expected.outputs[0], display: served("expected").outputs[0].display };
  const j = job();
  j.spec.fixes = { state: "tabs", tabs: [{ solution_id: "s1", problem_id: "P1", tab: "Cash comes in late", build: { status: "confirmed" },
    view: { name: "Collections helper", story: [{ key: "why_it_keeps_happening", number: 1, title: "Why this keeps happening", text: "Nobody sees it.", shown: true },
      { key: "projection", number: 5, title: "See the difference", shown: true }, { key: "next_step", number: 8, title: "Next step", shown: true }],
      projection: { ...view, note: "Projection, not a promise. Worked out from your verified FY24-25 numbers and the assumptions listed." } } }] };
  j.spec.solutions_panel.fixes_link = "How to make these fixes stick ↓";
  const { root, result } = draw(j);
  assert.deepEqual(result.failures, []);
  assert.equal(root.querySelector("[role='tab']").textContent, "Cash comes in late");
  assert.equal(root.querySelector("[data-scenario='expected']").getAttribute("aria-checked"), "true");
  const ranges = [...root.querySelectorAll("input[type='range']")];
  assert.equal(ranges.length, Object.keys(full.levers).length);
  assert.ok(!root.querySelector("[data-out='payback']"), "payback is never drawn for the client");
  const first = root.querySelector("[data-out]").textContent;
  root.querySelector("[data-scenario='ambitious']").click();
  assert.ok(root.querySelector("[data-out]") && root.querySelector("[data-out]").textContent !== undefined);
  assert.match(root.textContent, /Projection, not a promise\./);
  assert.ok(first.length > 0);
});
