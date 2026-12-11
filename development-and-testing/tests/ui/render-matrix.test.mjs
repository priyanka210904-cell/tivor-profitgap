// The pack-by-pack render matrix (09 §10.3): 13 industry packs × 3 sample questions × (desktop, phone) ×
// (light, dark) = 156 renders of apps/dashboard in a test DOM, each built from the pack's design spec
// (development-and-testing/design/dashboards/specs/<id>.js; made-up sample data only, CLAUDE.md S6).
// Each render must pass: base-frame order with the solutions panel under the header (DTP-30), an empty self-test
// (DTP-31), the pack's hero type first (SELF-40, V-07), the pack's layout and label, no banned word, and no selling
// outside block 7 (UI-C13).
// Not covered here, because they need a real browser: colour pixels, sideways scroll at 390 px, console errors
// (DTP-34) and axe-core (DTP-40); those run in the Playwright suite.
// Run: node --test development-and-testing/tests/ui/   (jsdom: `npm install` in development-and-testing/tests/ui)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import vm from "node:vm";
import { job } from "./dashboard-fixture.mjs";
import { bannedWords, findBanned } from "./lib.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, "..", "..", "..");
const SRC = join(REPO, "apps", "dashboard", "src");
const SPECS = join(REPO, "development-and-testing", "design", "dashboards", "specs");
const require = createRequire(import.meta.url);
let JSDOM = null;
try { ({ JSDOM } = require(join(HERE, "node_modules", "jsdom"))); } catch { /* skipped below */ }
const skip = JSDOM ? false : "jsdom is not installed: run `npm install` in development-and-testing/tests/ui";

if (JSDOM) {
  const dom = new JSDOM("<!doctype html><html><body><main id='app'></main></body></html>", { url: "http://localhost/j/J-2026-TEST01" });
  for (const k of ["window", "document", "Node", "HTMLElement", "Element", "SVGElement", "KeyboardEvent"]) globalThis[k] = dom.window[k];
}
const D = JSDOM ? await import(pathToFileURL(join(SRC, "app.ts")).href) : null;

// The 13 design specs, read the way the design engine reads them (PGD.add).
function designSpecs() {
  const out = [];
  for (const f of readdirSync(SPECS).filter((n) => n.endsWith(".js") && !n.startsWith("_")).sort()) {
    const box = { PGD: { add: (s) => out.push(s) } };
    vm.runInNewContext(readFileSync(join(SPECS, f), "utf8"), box, { filename: f });
  }
  return out;
}
const PACKS = designSpecs();
const FRAME = ["header", "solutions_panel", "question", "key_numbers", "money_basics", "evidence", "whats_coming", "radar", "fixes", "notes", "footer"];
const SELLING = /\btivor\b|\bbuy\b|\bprice\b|\btalk to us\b|\brequest a quote\b/i;

// One render's served files: the shared made-up job, re-dressed as this pack and question. Every section is served
// as "not built" (its figures stay the fixture's), so the matrix tests the frame, the order and the layout; the 21
// renderers are tested on their own data in render.test.mjs.
function served(pack, q) {
  const j = job();
  const sections = Object.fromEntries((pack.sections ?? []).map((s) => [s.id, s]));
  const heroType = sections[q.hero]?.type;
  const order = (q.order ?? []).filter((id) => id !== q.hero && sections[id]).slice(0, 4);
  const mod = (id, i, role) => ({ position: i, module_id: `${pack.id}.${id}`, type: sections[id].type, role,
    title: sections[id].title ?? id, subtitle: [], finding: [], figures: [], proof: [], data: { state: "not_built", note: "sample" } });
  j.spec.pack = { id: pack.id, label: pack.label, layout: pack.layout, motif: pack.motif, glyph: pack.motif?.glyph, hero_type: heroType };
  j.spec.header = { ...j.spec.header, pack_label: pack.label };
  j.spec.question = { ...j.spec.question, asked: q.question };
  j.spec.evidence = { modules: [mod(q.hero, 0, "hero"), ...order.map((id, i) => mod(id, i + 1, "evidence"))], gaps: j.spec.evidence.gaps };
  return { j, heroType };
}

const CASES = [];
for (const pack of PACKS) {
  for (const q of (pack.questions ?? []).slice(0, 3)) {
    for (const view of ["desktop", "phone"]) for (const theme of ["light", "dark"]) CASES.push({ pack, q, view, theme });
  }
}

test("the matrix has 156 renders: 13 packs × 3 questions × 2 widths × 2 themes", () => {
  assert.equal(PACKS.length, 13);
  for (const p of PACKS) assert.ok((p.questions ?? []).length >= 3, `${p.id}: fewer than three sample questions`);
  assert.equal(CASES.length, 156);
});

for (const { pack, q, view, theme } of CASES) {
  test(`${pack.id} · ${q.id} · ${view} · ${theme}`, { skip }, () => {
    const { j, heroType } = served(pack, q);
    globalThis.window.innerWidth = view === "phone" ? 390 : 1280;
    document.documentElement.setAttribute("data-theme", theme);
    const root = document.getElementById("app");
    const result = D.drawDashboard(root, { code: j.code, manifest: j.manifest, spec: j.spec, data: j.data, provenance: j.provenance });

    const blocks = Array.from(root.querySelectorAll("[data-block]")).map((b) => b.getAttribute("data-block"));
    assert.deepEqual(blocks.filter((b) => FRAME.includes(b)), FRAME.filter((b) => blocks.includes(b)), "frame order");
    assert.equal(blocks[0], "header");
    assert.equal(blocks[1], "solutions_panel", "the solutions panel sits directly under the header");
    assert.deepEqual(result.failures, [], "self-test");

    const cards = Array.from(root.querySelectorAll('[data-block="evidence"] .pgd-mod'));
    assert.ok(cards.length >= 1);
    assert.ok(cards[0].classList.contains("pgd-mod--hero"), "hero first");
    assert.equal(cards[0].getAttribute("data-type"), heroType, "the pack's hero type");
    const grid = root.querySelector('[data-block="evidence"] .pgd-evgrid');
    assert.ok(grid.classList.contains(`pgd-evgrid--${pack.layout}`), `layout ${pack.layout}`);
    if (pack.layout === "cockpit" && cards.length > 1) assert.ok(grid.querySelector(".pgd-cockpit__main .pgd-mod--hero"), "cockpit: hero on the main side");

    const head = root.querySelector('[data-block="header"]').textContent;
    assert.ok(head.includes(pack.label), "pack label in the header");
    const text = Array.from(root.querySelectorAll("[data-block]")).filter((b) => b.getAttribute("data-block") !== "fixes").map((b) => b.textContent).join(" ");
    assert.equal(SELLING.test(text), false, "no selling outside block 7");
    assert.deepEqual(findBanned(text, bannedWords()), [], "banned words");
  });
}
