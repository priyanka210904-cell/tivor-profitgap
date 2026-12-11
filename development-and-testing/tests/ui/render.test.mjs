// Rendered checks: runs the sample-data build (apps/web/dist-mock, `npm run build:mock`) in jsdom for every
// console screen and checks what a person would read (05 §13.3, 06 §13.3 UI-05/06/07/08):
// banned words outside `data-technical`, one main button per screen state, the five stages, trust labels
// in words, the item-106 sentence verbatim above the drop area, the five data types, the logo, the
// sign-off step-up. jsdom has no layout engine, so pixel colour and scroll width stay with Playwright (CI).
import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { DIST_MOCK, HERE, read, bannedWords, findBanned, twoVersionsSentence, acceptedExtensions } from "./lib.mjs";

const require = createRequire(import.meta.url);
let JSDOM = null;
try { ({ JSDOM } = require(join(HERE, "node_modules", "jsdom"))); } catch { /* skipped below */ }
const ready = JSDOM && existsSync(join(DIST_MOCK, "index.html"));
const skip = !JSDOM ? "jsdom is not installed: run `npm install` in development-and-testing/tests/ui" : !ready ? "apps/web/dist-mock is missing: run `npm run build:mock` in apps/web" : false;

const BANNED = bannedWords();
const STAGES = ["Files", "Checking", "Analysing", "Your review", "Delivered"];

async function open(route, wait = 500) {
  const html = read(join(DIST_MOCK, "index.html")).replace(/<script[\s\S]*?<\/script>/g, "").replace(/<link rel="stylesheet"[^>]*>/g, "");
  const js = readdirSync(join(DIST_MOCK, "assets")).filter((f) => f.endsWith(".js")).map((f) => read(join(DIST_MOCK, "assets", f))).join("\n");
  const errors = [];
  const dom = new JSDOM(html, { url: `http://localhost${route}`, runScripts: "outside-only", pretendToBeVisual: true });
  const w = dom.window;
  w.addEventListener("error", (e) => errors.push(String(e.error ?? e.message)));
  w.Element.prototype.scrollIntoView = () => {};
  w.scrollTo = () => {};
  w.eval(js);
  // Wait until the page has drawn (no loading line left), then a little longer for follow-up calls.
  await until(() => w.document.querySelector("main") && !w.document.querySelector("main [role='status'].pg3-state") && w.document.querySelector("main").children.length > 0, 8000);
  await new Promise((r) => setTimeout(r, wait));
  return { dom, w, doc: w.document, errors, close: () => w.close() };
}

async function until(fn, ms = 5000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { if (fn()) return true; await new Promise((r) => setTimeout(r, 25)); }
  return false;
}

function mainText(doc) {
  const clone = doc.body.cloneNode(true);
  clone.querySelectorAll("[data-technical], script, style, [hidden]").forEach((n) => n.remove());
  return clone.textContent.replace(/\s+/g, " ");
}
const visible = (el) => !el.closest("[hidden]");
const primaries = (doc) => [...doc.querySelectorAll("[data-primary]")].filter((el) => visible(el) && !el.closest(".modal"));

function common(t, doc, errors, { primary = 1 } = {}) {
  assert.deepEqual(errors, [], "no script errors");
  assert.deepEqual(findBanned(mainText(doc), BANNED), [], "banned words on the main screen");
  assert.ok(primaries(doc).length <= primary, `at most ${primary} main button(s), found ${primaries(doc).length}`);
  assert.doesNotMatch(mainText(doc), /\d\s*%\s*(checked|sure|confident)/i, "no percentage next to trust");
}

test("sign in: email + password step, logo, one main button", { skip }, async () => {
  const p = await open("/login");
  try {
    common(test, p.doc, p.errors);
    assert.equal(p.doc.querySelector("h1").textContent, "Sign in");
    assert.ok(p.doc.querySelector("svg[data-logo]"), "logo");
    assert.equal(p.doc.querySelector("#pw").getAttribute("type"), "password");
    assert.match(mainText(p.doc), /Internal tool\. Access is logged\./);
    assert.equal(primaries(p.doc).length, 1);
  } finally { p.close(); }
});

test("sign in: the code step has six one-digit boxes after the password step", { skip }, async () => {
  const p = await open("/login");
  try {
    p.doc.querySelector("#email").value = "sample@example.test";
    p.doc.querySelector("#pw").value = "sample-password";
    p.doc.querySelector("form").dispatchEvent(new p.w.Event("submit", { cancelable: true, bubbles: true }));
    await until(() => false, 900);
    const boxes = p.doc.querySelectorAll(".code input");
    assert.equal(boxes.length, 6);
    assert.equal(p.doc.querySelector("#pw").value, "", "the password is cleared after use");
    assert.equal(primaries(p.doc).length, 1);
    assert.match(mainText(p.doc), /Enter your code/);
  } finally { p.close(); }
});

test("home: top bar is Home · New job · Settings, logo, five stages, trust in words", { skip }, async () => {
  const p = await open("/");
  try {
    common(test, p.doc, p.errors);
    const nav = [...p.doc.querySelectorAll(".pg3-nav a")].map((a) => a.textContent);
    assert.deepEqual(nav, ["Home", "New job", "Settings"]);
    assert.ok(p.doc.querySelector(".pg3-top svg[data-logo]"), "logo in the top bar");
    const bar = p.doc.querySelector(".pg3-stages");
    assert.deepEqual([...bar.querySelectorAll(".pg3-stage__l")].map((x) => x.textContent), STAGES);
    assert.match(mainText(p.doc), /What we need from you/);
    const single = p.doc.querySelector('[data-trust="single"]');
    assert.ok(single, "a one-source job card");
    assert.match(single.parentElement.textContent, /Send a second version to make it fully checked\./);
    assert.ok(p.doc.querySelector(".pg3-foot button"), "Do this in chat link");
    assert.equal(primaries(p.doc)[0].textContent, "New job");
  } finally { p.close(); }
});

test("new job: item-106 sentence verbatim above the drop area; every data type; accept list; one main button", { skip }, async () => {
  const p = await open("/new");
  try {
    common(test, p.doc, p.errors);
    const box = p.doc.querySelector("[data-two-versions]");
    const drop = p.doc.querySelector("#drop");
    assert.ok(box && drop);
    assert.equal(box.textContent.replace("2×", "").trim(), twoVersionsSentence());
    assert.ok(box.compareDocumentPosition(drop) & p.w.Node.DOCUMENT_POSITION_FOLLOWING, "box comes before the drop area");
    assert.ok(!box.closest("[class*='tip']"), "not inside a tip");
    assert.ok(box.querySelector("p"), "a full paragraph, not a tooltip");
    const rows = [...p.doc.querySelectorAll("[data-types] [data-type]")];
    assert.deepEqual(rows.map((r) => r.getAttribute("data-type")), ["1", "2", "3", "4", "5"]);
    assert.match(rows[0].textContent, /QuickBooks Online/);
    assert.match(rows[1].textContent, /Plaid/);
    assert.match(rows[2].textContent, /Tally XML/);
    assert.match(rows[3].textContent, /DOCX/);
    assert.match(rows[4].textContent, /HEIC/);
    assert.deepEqual(p.doc.querySelector("#fileInput").getAttribute("accept").split(","), acceptedExtensions());
    assert.match(mainText(p.doc), /Check every number/);
    assert.equal(primaries(p.doc).length, 1);
    assert.equal(primaries(p.doc)[0].textContent, "Start job");
  } finally { p.close(); }
});

test("new job: choosing a client loads reviewers and never lists me", { skip }, async () => {
  const p = await open("/new");
  try {
    const sel = p.doc.querySelector("#client");
    sel.value = "c2";
    sel.dispatchEvent(new p.w.Event("change", { bubbles: true }));
    await until(() => false, 900);
    const names = [...p.doc.querySelectorAll(".nj-person")].map((l) => l.textContent);
    assert.ok(names.length >= 1);
    assert.ok(!names.some((n) => n.startsWith("Aswin")), "the signed-in person is not a reviewer option");
    assert.equal(p.doc.querySelector("#fileInput").disabled, false, "drop area opens once a client is chosen");
  } finally { p.close(); }
});

for (const [id, expect] of [
  ["j1", { stage: "Checking", primaryText: /Send files|Yes, look at these/ }],
  ["j2", { stage: "Checking", primaryText: /Send files/ }],
  ["j3", { stage: "Analysing", primaryText: /Send files|Answer/ }],
  ["j4", { stage: "Your review", primaryText: null }],
  ["j5", { stage: "Delivered", primaryText: /Open dashboard/ }],
]) {
  test(`job ${id}: stage bar, one main button, files in words, "How we checked this" is the only technical region`, { skip }, async () => {
    const p = await open(`/jobs/${id}`);
    try {
      common(test, p.doc, p.errors);
      const now = p.doc.querySelector(".pg3-stage--now .pg3-stage__l, .pg3-stages .pg3-stage[aria-current='step'] .pg3-stage__l");
      assert.equal(now.textContent, expect.stage);
      const how = p.doc.querySelector("details#how");
      assert.ok(how && how.querySelector("[data-technical]"), "folded How we checked this");
      assert.equal(how.open, false, "closed by default");
      assert.equal(p.doc.querySelectorAll(".s-checks").length, p.doc.querySelectorAll(".s-file").length, "four checks per file");
      if (expect.primaryText) assert.match(primaries(p.doc)[0]?.textContent ?? "", expect.primaryText);
      assert.ok(p.doc.querySelector(".s-head .pg3-trustwrap"), "trust label with its why line");
    } finally { p.close(); }
  });
}

test("job j2: a scan says it can't be read yet; a one-version file is tagged", { skip }, async () => {
  const p = await open("/jobs/j2");
  try {
    const text = mainText(p.doc);
    assert.match(text, /Can't read scans yet: please also send a digital version/);
    assert.match(text, /One version/);
    assert.match(text, /\.doc: read directly/);
  } finally { p.close(); }
});

test("job j1: the #how link opens the technical panel", { skip }, async () => {
  const p = await open("/jobs/j1#how");
  try { assert.equal(p.doc.querySelector("details#how").open, true); } finally { p.close(); }
});

test("questions: answer cards come before the recommendation block (item 107)", { skip }, async () => {
  const p = await open("/jobs/j3/questions");
  try {
    common(test, p.doc, p.errors, { primary: 0 });
    const opt = p.doc.querySelector(".qs-opt");
    const rec = p.doc.querySelector("[data-rec]");
    assert.ok(opt && rec);
    assert.ok(opt.compareDocumentPosition(rec) & p.w.Node.DOCUMENT_POSITION_FOLLOWING);
    const heads = [...rec.querySelectorAll("h3")].map((x) => x.textContent);
    assert.deepEqual(heads, ["Why", "Proof", "What would change our mind"]);
    assert.match(mainText(p.doc), /Question 1 of 3/);
    assert.match(mainText(p.doc), /Not sure, skip/);
  } finally { p.close(); }
});

test("questions: picking against the recommendation asks for a reason first", { skip }, async () => {
  const p = await open("/jobs/j3/questions");
  try {
    p.doc.querySelectorAll(".qs-opt")[1].click();
    await until(() => false, 600);
    assert.ok(p.doc.querySelector("#reason"), "reason field shown");
    assert.match(mainText(p.doc), /Question 1 of 3/, "not saved yet");
  } finally { p.close(); }
});

test("sign off (reviewer): tick box, password and code, one main button", { skip }, async () => {
  const p = await open("/jobs/j4/signoff");
  try {
    common(test, p.doc, p.errors);
    assert.match(mainText(p.doc), /I have looked at the things above\./);
    assert.equal(p.doc.querySelector("#pw").getAttribute("type"), "password");
    assert.equal(p.doc.querySelector("#otp").getAttribute("autocomplete"), "one-time-code");
    assert.equal(primaries(p.doc)[0].textContent, "Approve and deliver");
    assert.match(mainText(p.doc), /Send back with a note/);
  } finally { p.close(); }
});

test("sign off (job owner): refused in plain words, no approve control", { skip }, async () => {
  const p = await open("/jobs/j4/signoff?as=analyst");
  try {
    common(test, p.doc, p.errors);
    assert.match(mainText(p.doc), /Someone else must approve this job\. You ran it\./);
    assert.equal(p.doc.querySelector("#pw"), null);
    assert.match(primaries(p.doc)[0].textContent, /^Remind /);
  } finally { p.close(); }
});

test("settings: Rules shows single_source_policy with 'Continue (marked one source)' as the default and the verification rows (AT-2.10)", { skip }, async () => {
  const p = await open("/settings#rules");
  try {
    common(test, p.doc, p.errors);
    const row = p.doc.querySelector('[data-rule="single_source_policy"]');
    assert.ok(row);
    const checked = row.querySelector("input:checked");
    assert.equal(checked.value, "continue_marked");
    assert.match(checked.parentElement.textContent, /Continue \(marked one source\)/);
    for (const k of ["check_every_number_default", "verification_coverage.full_check_max_records", "verification_coverage.money_share"]) assert.ok(p.doc.querySelector(`[data-rule="${k}"]`), k);
  } finally { p.close(); }
});

for (const tab of ["helpers", "team", "clients", "activity"]) {
  test(`settings: ${tab} tab renders in plain words`, { skip }, async () => {
    const p = await open(`/settings#${tab}`);
    try {
      common(test, p.doc, p.errors);
      assert.equal(p.doc.querySelector('[role="tab"][aria-selected="true"]').id, `tab-${tab}`);
      if (tab === "activity") assert.match(mainText(p.doc), /Not allowed: someone else must approve a job you ran\./);
      if (tab === "helpers") assert.match(mainText(p.doc), /One is enough: Claude or ChatGPT\./);
    } finally { p.close(); }
  });
}

test("upload link: code first, then the same two-versions box, drop area and data types", { skip }, async () => {
  const p = await open("/u/sample-token");
  try {
    common(test, p.doc, p.errors);
    assert.ok(p.doc.querySelector("svg[data-logo]"));
    assert.equal(p.doc.querySelector("[data-two-versions]"), null, "files only after the code");
    p.doc.querySelector("#up-code").value = "123456";
    p.doc.querySelector("form").dispatchEvent(new p.w.Event("submit", { cancelable: true, bubbles: true }));
    await until(() => false, 900);
    assert.equal(p.doc.querySelector("[data-two-versions]").textContent.replace("2×", "").trim(), twoVersionsSentence());
    assert.equal(p.doc.querySelectorAll("[data-types] [data-type]").length, 5);
    assert.match(mainText(p.doc), /Add files to Harbor & Pine Provisions LLC/);
    common(test, p.doc, p.errors);
  } finally { p.close(); }
});

test("upload link: an expired link says so", { skip }, async () => {
  const p = await open("/u/expired");
  try {
    p.doc.querySelector("#up-code").value = "123456";
    p.doc.querySelector("form").dispatchEvent(new p.w.Event("submit", { cancelable: true, bubbles: true }));
    await until(() => false, 900);
    assert.match(mainText(p.doc), /This link has expired\./);
  } finally { p.close(); }
});

// Phase 3 part E: Settings → My AI helper and Team (05 §6.7.1–6.7.2; 03 §13; R-066).
test("settings: My AI helper shows per-AI set-up, the ChatGPT read-only sentence, the commands and what Tivor sees", { skip }, async () => {
  const p = await open("/settings#helpers");
  try {
    common(test, p.doc, p.errors);
    const text = mainText(p.doc);
    assert.match(text, /your company's Claude owner adds Tivor once for everyone/);
    assert.match(text, /your company's ChatGPT admin turns on developer mode and publishes Tivor once/);
    assert.match(text, /ChatGPT Plus and Pro can only read from Tivor \(read-only\)/, "R-066 stated plainly");
    assert.ok(p.doc.querySelector('[data-ai="chatgpt"] [data-read-only-note]'), "the R-066 sentence sits on the ChatGPT card");
    const tech = p.doc.querySelector('[data-action="settings-helpers#instructions"] [data-technical]');
    assert.ok(tech, "commands live in a technical region");
    const cmds = [...tech.querySelectorAll("[data-copy]")].map((b) => b.getAttribute("data-copy"));
    assert.ok(cmds.some((c) => /^claude mcp add --transport http tivor https?:\/\/\S+\/mcp$/.test(c)), cmds.join(" | "));
    assert.ok(cmds.includes("codex mcp login tivor") && cmds.some((c) => /^codex mcp add tivor --url https?:\/\//.test(c)), cmds.join(" | "));
    for (const id of ["settings-helpers#status", "settings-helpers#test", "settings-helpers#disconnect", "settings-helpers#instructions", "settings-helpers#my-ai-work", "settings-helpers#hand-back"]) {
      assert.ok(p.doc.querySelector(`[data-action="${id}"]`), id);
    }
    assert.ok(p.doc.querySelector("[data-server-sees]"), "what the server sees");
    p.doc.querySelector('[data-ai="claude"] [data-action="settings-helpers#test"]').click();
    await until(() => /reached Tivor just now/.test(p.doc.querySelector('[data-ai="claude"] .aicard__result').textContent), 2000);
    assert.match(p.doc.querySelector('[data-ai="claude"] .aicard__result').textContent, /✓ Claude reached Tivor just now\./);
    common(test, p.doc, p.errors);
  } finally { p.close(); }
});

test("settings: Team shows Declared and Verified separately with the admin's verify control", { skip }, async () => {
  const p = await open("/settings#team");
  try {
    common(test, p.doc, p.errors);
    const lines = [...p.doc.querySelectorAll("[data-ai-line]")].map((x) => x.textContent);
    assert.ok(lines.some((l) => /Claude · Declared: business · Verified ✓ by Aswin/.test(l)), lines.join(" | "));
    assert.ok(lines.some((l) => /Declared: business · Verified: not yet/.test(l)), lines.join(" | "));
    for (const id of ["settings-team#list", "settings-team#invite", "settings-team#change", "settings-team#hand-back"]) assert.ok(p.doc.querySelector(`[data-action="${id}"]`), id);
    assert.ok([...p.doc.querySelectorAll('[data-action="settings-team#change"]')].some((b) => /^Verify Claude business seat$/.test(b.textContent)));
  } finally { p.close(); }
});


/* ---- Step 10b screens (CLAUDE.md §0 items 4-6, §9.2 items 121, 127) ---- */

test("build checks: the queue lists checks in plain words, no client name", { skip }, async () => {
  const p = await open("/build-checks");
  try {
    common(test, p.doc, p.errors);
    assert.ok(p.doc.querySelector('[data-action="build-check#list"]'));
    assert.match(mainText(p.doc), /Kitchen cost tracker/);
    assert.doesNotMatch(mainText(p.doc), /Copperleaf|Harbor & Pine/, "a builder never sees a client's name");
  } finally { p.close(); }
});

test("build check card: two answers only, the suggested build time, one main button", { skip }, async () => {
  const p = await open("/build-checks/bc1");
  try {
    common(test, p.doc, p.errors);
    assert.ok(p.doc.querySelector('[data-action="build-check#view"]') && p.doc.querySelector('[data-action="build-check#answer"]'));
    const answers = [...p.doc.querySelectorAll('input[name="ans"]')].map((x) => x.value);
    assert.deepEqual(answers, ["yes", "not_now"], "yes or not now; no partner answer (C7 #7)");
    assert.doesNotMatch(mainText(p.doc), /partner/i);
    assert.match(p.doc.body.textContent, /Suggested: 6–10 weeks/);
    assert.equal(primaries(p.doc).length, 1);
  } finally { p.close(); }
});

test("fix page: where it stands, the what-if from the server, the remind button", { skip }, async () => {
  const p = await open("/solutions/s1");
  try {
    common(test, p.doc, p.errors);
    for (const id of ["solution#view", "solution#projection", "solution#remind"]) assert.ok(p.doc.querySelector(`[data-action="${id}"]`), id);
    assert.match(mainText(p.doc), /Projection, not a promise\./);
    assert.match(mainText(p.doc), /\$39,541/);
    assert.doesNotMatch(mainText(p.doc), /Pays for itself/, "no payback for a team member outside the builder view");
  } finally { p.close(); }
});

test("opportunities: stages, a projection labelled as one, a note-required stage move", { skip }, async () => {
  const p = await open("/opportunities");
  try {
    common(test, p.doc, p.errors);
    assert.ok(p.doc.querySelector('[data-action="opportunities#list"]') && p.doc.querySelector('[data-action="opportunities#move"]'));
    assert.match(mainText(p.doc), /Client interested/);
    assert.match(mainText(p.doc), /Projection, not a promise/);
    assert.match(mainText(p.doc), /info@tivor\.us/);
  } finally { p.close(); }
});

test("edit the playbook: the sections that wait, a typed number refused, the figure's printed text, and the closed state", { skip }, async () => {
  const p = await open("/jobs/j3/playbook");
  try {
    common(test, p.doc, p.errors);
    assert.equal(p.doc.querySelector("h1").textContent, "Edit the playbook");
    assert.equal(primaries(p.doc).length, 1);
    assert.match(p.doc.querySelector(".pe-read").textContent, /₹43,90,150/);
    const area = p.doc.querySelector("#pe-t");
    area.value = "Sales were 4812300 this year.";
    area.dispatchEvent(new p.w.Event("input"));
    p.doc.querySelector('[data-action="job#playbook_edit_save"]').click();
    assert.ok(await until(() => /You typed/.test(p.doc.querySelector("#pe-err").textContent)));
    assert.equal(p.doc.querySelector("#pe-t").value, "Sales were 4812300 this year.");
  } finally { p.close(); }
  const closed = await open("/jobs/j1/playbook");
  try {
    common(test, closed.doc, closed.errors);
    assert.match(mainText(closed.doc), /There is nothing to edit now/);
    assert.equal(closed.doc.querySelector("textarea"), null);
  } finally { closed.close(); }
});

// Quarterly re-check and outside sources (change request 2026-11-22 A-11, B1-B4; 05 §6.4.10, §6.7.8).
test("home: a quarterly re-check that has fallen due opens New job pre-filled with the earlier job (A-11)", { skip }, async () => {
  const p = await open("/");
  try {
    common(test, p.doc, p.errors);
    const more = [...p.doc.querySelectorAll(".pg3-needs button")].find((b) => /more/i.test(b.textContent));
    if (more) more.click();
    const link = [...p.doc.querySelectorAll('[data-need="recheck"] a')].find((a) => /Quarterly re-check due: Copperleaf Sample Studio/.test(a.textContent));
    assert.ok(link, "the re-check item is on Home");
    assert.match(link.getAttribute("href"), /^\/new\?client=c3&recheck_of=j9$/);
  } finally { p.close(); }
});

test("home: a lapsed plan with new records asks to restart it, and a person confirms (owner decision 2026-12-02)", { skip }, async () => {
  const p = await open("/");
  try {
    common(test, p.doc, p.errors);
    const more = [...p.doc.querySelectorAll(".pg3-needs button")].find((b) => /more/i.test(b.textContent));
    if (more) more.click();
    const ask = p.doc.querySelector('[data-need="recheck_restart"] a[data-action="home#recheck-restart"]');
    assert.ok(ask, "the restart question is on Home with its action id");
    assert.match(ask.textContent, /New records arrived for Harbor Street Bakery\. Restart quarterly tracking\?/);
    ask.click();
    assert.ok(await until(() => [...p.doc.querySelectorAll(".modal__foot button")].some((b) => b.textContent === "Restart")),
      "the confirm dialog offers Restart");
    assert.match(p.doc.querySelector(".modal__body").textContent, /Nothing is sent to the client\./);
    [...p.doc.querySelectorAll(".modal__foot button")].find((b) => b.textContent === "Restart").click();
    assert.ok(await until(() => /Quarterly tracking restarted/.test(p.doc.body.textContent)), "the mock restart answered");
  } finally { p.close(); }
});

test("new job: opened for a re-check, the page says so and keeps the earlier job (A-11)", { skip }, async () => {
  const p = await open("/new?client=c3&recheck_of=j9");
  try {
    common(test, p.doc, p.errors);
    const note = p.doc.querySelector("[data-recheck-of]");
    assert.ok(note && note.getAttribute("data-recheck-of") === "j9");
    assert.match(note.textContent, /Quarterly re-check/);
  } finally { p.close(); }
});

test("job j3: Since last time shows the server's sentences, the industry line and the figure form without a value field", { skip }, async () => {
  const p = await open("/jobs/j3");
  try {
    common(test, p.doc, p.errors);
    const box = p.doc.querySelector('[data-action="job#since-last-time"]');
    assert.ok(box);
    box.open = true;
    box.dispatchEvent(new p.w.Event("toggle"));
    await until(() => box.querySelector('[data-metric="contribution_pct"]'), 4000);
    assert.match(box.textContent, /Contribution: 30% in Q1 FY 2026-27, 32% in Q2 FY 2026-27: improved\./);
    assert.match(box.textContent, /Public data, one source\. Context, not a target\./);
    const fc = box.querySelector("[data-forecast-check]");                 // A-13: misses shown with hits
    assert.ok(fc && /How our last forecast did/.test(fc.textContent));
    assert.match(fc.textContent, /Landed inside the range/);
    assert.match(fc.textContent, /Came in below the range/);
    const add = box.querySelector('[data-action="job#reference-add"] button, [data-action="job#reference-add"]');
    assert.ok(add, "the add-a-public-figure link is there for the owner or an admin");
    (add.tagName === "BUTTON" ? add : add.querySelector("button")).click();
    await until(() => p.doc.querySelector("#ref-source"), 4000);
    assert.ok(p.doc.querySelector("#ref-cell") || p.doc.querySelector("#ref-line"), "the place of the figure is asked");
    assert.equal(p.doc.querySelector('.modal input[id*="value"]'), null, "no field to type the number");
    assert.deepEqual([...p.doc.querySelectorAll("#ref-source option")].map((o) => o.textContent),
      ["Internal Revenue Service, Statistics of Income"], "only approved sources that come as a file");
  } finally { p.close(); }
});

test("settings: Outside sources lists each source in plain words, with Ask again only where Tivor fetches (admin)", { skip }, async () => {
  const p = await open("/settings#sources");
  try {
    common(test, p.doc, p.errors);
    assert.equal(p.doc.querySelector('[role="tab"][aria-selected="true"]').id, "tab-sources");
    const list = p.doc.querySelector('[data-action="settings#sources"]');
    assert.ok(list && list.children.length === 3);
    const text = mainText(p.doc);
    assert.match(text, /✓ Approved by the owner on/);
    assert.match(text, /! Not in use yet: waiting for the owner's approval/);
    assert.match(text, /not endorsed or certified by the Census Bureau/);
    assert.equal(p.doc.querySelectorAll('[data-action="settings#source-refresh"]').length, 1);
    assert.doesNotMatch(text, /approve this source|https?:\/\//i, "no approve control and no web address");
  } finally { p.close(); }
});
