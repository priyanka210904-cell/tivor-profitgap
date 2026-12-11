// Static checks of the console (apps/web) and the shared ui-kit. Node built-in runner:
//   node --test development-and-testing/tests/ui/
// Covers: build output present; banned words (05 §3.2) in the copy module, the sample data and the built
// HTML; colour (06 §13.3, source level); no fixed widths that force sideways scroll (U6); the item-106
// sentence verbatim; every data type of item 103 and the 02 §6 accept list; the logo; no money
// formatting in the browser (05 UI-U02); top bar = Home · New job · Settings; API paths vs 02 §19.5.
import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import {
  ROOT, WEB, KIT, DIST, read, walk, bannedWords, findBanned, copyMainText, stringLiterals, htmlText,
  colourProblems, widthProblems, stripWideMedia, twoVersionsSentence, acceptedExtensions,
} from "./lib.mjs";

const BANNED = bannedWords();
const distReady = existsSync(join(DIST, "index.html"));
const skipDist = distReady ? false : "apps/web/dist is missing: run `npm run build` in apps/web first";

test("banned-word list is read from 05 §3.2 and is complete enough to mean something", () => {
  assert.ok(BANNED.length >= 50, `only ${BANNED.length} words parsed`);
  for (const w of ["gate", "tester", "route", "model", "recipe", "provenance", "agent", "hash", "freeze", "template", "radar"]) assert.ok(BANNED.includes(w), w);
});

test("build output exists and the page loads its bundle", { skip: skipDist }, () => {
  const html = read(join(DIST, "index.html"));
  assert.match(html, /<script type="module"[^>]+src="\/assets\/index-[\w-]+\.js"/);
  assert.match(html, /<link rel="stylesheet"[^>]+href="\/assets\/index-[\w-]+\.css"/);
  assert.match(html, /<html lang="en">/);
});

test("copy module: no banned word outside the @technical block (05 §3.2, UI-C01 at source)", () => {
  const text = stringLiterals(copyMainText()).join("\n");
  assert.deepEqual(findBanned(text, BANNED), []);
});

test("copy module: the @technical block exists and is only used inside data-technical regions", () => {
  const src = read(join(WEB, "src", "copy.en.ts"));
  assert.match(src, /\/\/ @technical-start[\s\S]+\/\/ @technical-end/);
  for (const f of walk(join(WEB, "src"), [".ts"])) {
    const s = read(f);
    if (!/\btechnical\.\w/.test(s) || f.endsWith("copy.en.ts")) continue;
    assert.match(s, /"data-technical": true/, `${f} uses technical copy without a data-technical region`);
  }
});

test("sample data (dev mock layer): no banned word in any sentence it shows", () => {
  const lits = stringLiterals(read(join(WEB, "src", "api", "mock.ts"))).filter((s) => /\s/.test(s));
  assert.deepEqual(findBanned(lits.join("\n"), BANNED), []);
});

test("no two-AI-companies wording (05 UI-C02)", () => {
  const text = stringLiterals(copyMainText()).join("\n") + stringLiterals(read(join(WEB, "src", "api", "mock.ts"))).join("\n");
  for (const p of [/two AIs/i, /two different AI/i, /\bother AI company\b(?! check)/i]) {
    const m = p.exec(text);
    if (m && !/Also check with the other AI company/.test(text.slice(m.index - 20, m.index + 40))) assert.fail(`found "${m[0]}"`);
  }
});

test("built HTML: no banned word", { skip: skipDist }, () => {
  for (const f of walk(DIST, [".html"])) assert.deepEqual(findBanned(htmlText(read(f)), BANNED), [], f);
});

test("one strings module: pages hold no sentence of their own (05 UI-C08)", () => {
  const offenders = [];
  for (const f of walk(join(WEB, "src"), [".ts"])) {
    if (/copy\.en\.ts$|mock\.ts$|env\.d\.ts$/.test(f)) continue;
    for (const s of stringLiterals(read(f))) {
      // A sentence = two or more words of letters with a space, starting with a capital letter.
      if (/^[A-Z][a-z]+(\s+[a-z]+){2,}/.test(s) && !/^(Content-Type|X-CSRF|Idempotency)/.test(s)) offenders.push(`${f}: "${s}"`);
    }
  }
  assert.deepEqual(offenders, []);
});

test("colour: every colour in the CSS, the logo and the sources is a neutral grey (06 §13.3, U4)", () => {
  const files = [
    join(ROOT, "packages", "js", "tokens", "tokens.css"),
    ...walk(KIT, [".css", ".svg", ".ts"]),
    ...walk(join(WEB, "src"), [".css", ".ts"]),
    ...walk(join(WEB, "public"), [".svg"]),
    join(WEB, "index.html"),
  ];
  const problems = files.flatMap((f) => colourProblems(read(f), f.slice(ROOT.length + 1)));
  assert.deepEqual(problems, []);
});

test("colour: the built CSS has no hue either", { skip: skipDist }, () => {
  const css = walk(join(DIST, "assets"), [".css"]);
  assert.ok(css.length > 0);
  assert.deepEqual(css.flatMap((f) => colourProblems(read(f), f.slice(ROOT.length + 1))), []);
});

test("phone width: no fixed width, min-width or grid that forces sideways scroll at 390px (U6)", () => {
  const files = [...walk(KIT, [".css"]), ...walk(join(WEB, "src"), [".css"])];
  assert.deepEqual(files.flatMap((f) => widthProblems(stripWideMedia(read(f)), f.slice(ROOT.length + 1))), []);
  // Inline styles in the TS sources follow the same rule.
  for (const f of [...walk(join(WEB, "src"), [".ts"]), ...walk(KIT, [".ts"])]) {
    for (const m of read(f).matchAll(/style:\s*"([^"]+)"/g)) assert.deepEqual(widthProblems(m[1], f), []);
  }
});

test("phone width: the built CSS (tokens included) has no width that forces sideways scroll", { skip: skipDist }, () => {
  // tokens.css (unchanged design file) gives `.ladder__row` a min-width inside `.ladder { overflow-x: auto }`:
  // that scrolls inside its own box, never the page, and the console does not use it.
  const css = walk(join(DIST, "assets"), [".css"]);
  const strip = (t) => stripWideMedia(t).replace(/\.ladder__row\{[^}]*\}/g, "");
  assert.match(css.map(read).join(""), /\.ladder\{overflow-x:auto\}/);
  assert.deepEqual(css.flatMap((f) => widthProblems(strip(read(f)), f.slice(ROOT.length + 1))), []);
});

test("item 106: the two-versions sentence is verbatim in the copy module", () => {
  const sentence = twoVersionsSentence();
  assert.ok(sentence, "could not read item 106 from CLAUDE.md");
  const src = read(join(WEB, "src", "copy.en.ts"));
  assert.ok(src.includes(`"${sentence}"`), "TWO_VERSIONS differs from CLAUDE.md §9.2 item 106");
  assert.ok(src.includes('"Send a second version to make it fully checked."'));
});

test("item 106: New job puts the two-versions box before the drop area, not in a tip", () => {
  const up = read(join(WEB, "src", "upload.ts"));
  assert.match(up, /export function twoVersionsBox[\s\S]+TWO_VERSIONS/);
  const nj = read(join(WEB, "src", "pages", "new-job.ts"));
  const i = nj.indexOf("twoVersionsBox(), zone.el");
  assert.ok(i > 0, "New job step 3 must render twoVersionsBox() directly before the drop area");
  assert.ok(!stringLiterals(up).some((x) => /\btip\b/i.test(x)), "the two-versions box must not be styled as a tip");
});

test("item 103: every data type is an option, in the canonical order, with every exact input", () => {
  const src = read(join(WEB, "src", "copy.en.ts"));
  const block = src.slice(src.indexOf("export const DATA_TYPES"), src.indexOf("] as const;"));
  const names = [...block.matchAll(/name: "([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(names, ["Connect their accounting software", "Connect their bank", "Export files", "Documents", "Scans and photos"]);
  const inputs = [
    "QuickBooks Online", "Xero", "Zoho Books", "NetSuite", "Sage Intacct", "FreshBooks", "Tally Prime", "read-only user",
    "Plaid", "MX/Finicity", "India Account Aggregator",
    "CSV", "TSV", "TXT", "fixed-width", "XLSX", "XLSM", "XLS", "XLSB", "Tally XML", "XBRL", "inline XBRL", "OFX", "QFX", ".qbo",
    "PDF with text", "DOCX", "DOC",
    "scanned PDF", "JPG", "JPEG", "PNG", "HEIC", "TIFF",
  ];
  for (const x of inputs) assert.ok(block.includes(x), `missing exact input: ${x}`);
  assert.match(block, /can't read them yet/);   // item 105 honesty
});

test("item 103 / 02 §6: the file input accepts exactly the accepted-extension list (UI-C10)", () => {
  const src = read(join(WEB, "src", "copy.en.ts"));
  const m = /export const ACCEPT =\s*"([^"]+)"/.exec(src);
  assert.ok(m);
  assert.deepEqual(m[1].split(","), acceptedExtensions());
  assert.match(read(join(WEB, "src", "upload.ts")), /accept: ACCEPT/);
});

test("logo: development-and-testing/design/brand/tivor-logo.svg is shipped unchanged and drawn in the top bar and sign-in", () => {
  const brand = read(join(ROOT, "development-and-testing", "design", "brand", "tivor-logo.svg"));
  assert.equal(read(join(KIT, "assets", "tivor-logo.svg")), brand);
  assert.equal(read(join(WEB, "public", "tivor-logo.svg")), brand);
  assert.match(read(join(KIT, "components.ts")), /import logoRaw from "\.\/assets\/tivor-logo\.svg\?raw"/);
  assert.match(read(join(WEB, "src", "app.ts")), /logo\(22\)/);
  assert.match(read(join(WEB, "src", "pages", "login.ts")), /logo\(28\)/);
});

test("logo: the built bundle carries the logo shapes", { skip: skipDist }, () => {
  const js = walk(join(DIST, "assets"), [".js"]).map(read).join("\n");
  assert.ok(js.includes("296,357 393,302 503,364 406,420"), "logo polygons missing from the bundle");
  assert.equal(read(join(DIST, "tivor-logo.svg")), read(join(ROOT, "development-and-testing", "design", "brand", "tivor-logo.svg")));
});

test("no money formatting or number parsing in the browser (05 UI-U02, CLAUDE.md item 24)", () => {
  for (const f of [...walk(join(WEB, "src"), [".ts"]), ...walk(KIT, [".ts"])]) {
    const s = read(f);
    for (const p of [/toLocaleString/, /Intl\.NumberFormat/, /parseFloat/, /\bNumber\(/, /toFixed\(/]) assert.doesNotMatch(s, p, `${f}: ${p}`);
  }
});

test("top bar: only Home · New job · Settings (U3)", () => {
  const app = read(join(WEB, "src", "app.ts"));
  const m = /const links:[^=]+= \[([^\n]+)\];/.exec(app);
  assert.ok(m);
  const hrefs = [...m[1].matchAll(/"(\/[^"]*)"/g)].map((x) => x[1]);
  assert.deepEqual(hrefs, ["/", "/new", "/settings"]);
});

test("production build has no dev mock layer and no sample data", { skip: skipDist }, () => {
  const js = walk(join(DIST, "assets"), [".js"]).map(read).join("\n");
  for (const s of ["Harbor & Pine", "Sample Exporter", "mock-csrf", "Priya Raman"]) assert.ok(!js.includes(s), s);
});

test("API client: credentials, CSRF header and Idempotency-Key on writes (05 §7.1)", () => {
  const c = read(join(WEB, "src", "api", "client.ts"));
  assert.match(c, /credentials: "include"/);
  assert.match(c, /X-CSRF-Token/);
  assert.match(c, /Idempotency-Key/);
  assert.match(c, /"\/api\/csrf"/);
  assert.match(c, /setCsrf/);
});

test("API paths: every path the console calls is in 02 §19.5 (or a named Part B/D alias)", () => {
  const spec = read(join(ROOT, "build", "02-ARCHITECTURE.md"));
  const specPaths = new Set([...spec.matchAll(/(?:GET|POST|PATCH|PUT|DELETE)(?: \/ (?:GET|POST|PUT))? `(\/api\/[^`?\s]+)/g)].map((m) => m[1].replace(/\{[^}]+\}/g, "{}")));
  const extra = new Set(["/api/auth/step-up", "/api/activity", "/api/uploads/{}/parts/{}"]);   // Part B step-up; Part D's alias of /api/audit; Part G's local part PUT
  const src = read(join(WEB, "src", "api", "paths.ts"));
  const used = [...src.matchAll(/=>\s*\n?\s*[`"](\/api\/[^`"?]*)/g)].map((m) => m[1].replace(/\$\{[^}]+\}/g, "{}"));
  assert.ok(used.length >= 40, `parsed only ${used.length} paths`);
  const unknown = used.filter((p) => !specPaths.has(p) && !extra.has(p));
  assert.deepEqual(unknown, []);
});

test("no client data in browser storage: only UI preferences are stored (05 §2.3 rule 4)", () => {
  for (const f of [...walk(join(WEB, "src"), [".ts"]), ...walk(KIT, [".ts"])]) {
    for (const m of read(f).matchAll(/localStorage\.setItem\("([^"]+)"/g)) assert.ok(["tivor.theme", "tivor.viewAs"].includes(m[1]), `${f}: ${m[1]}`);
    assert.doesNotMatch(read(f), /sessionStorage|indexedDB/, f);
  }
});

test("tokens.css is the unchanged copy of development-and-testing/design/mockups-v3/assets/tokens.css", () => {
  assert.equal(readFileSync(join(ROOT, "packages", "js", "tokens", "tokens.css")).equals(readFileSync(join(ROOT, "development-and-testing", "design", "mockups-v3", "assets", "tokens.css"))), true);
});

void readdirSync;

test("negative: the colour and width scanners catch what they exist to catch", () => {
  for (const s of ["a{color:#ff0000}", "a{background:rgb(10, 20, 30)}", "a{color:hsl(200, 50%, 50%)}", "a{border-color:teal}"]) assert.ok(colourProblems(s, "x").length, s);
  assert.deepEqual(colourProblems("a{color:#171717;background:rgba(0,0,0,.4)}", "x"), []);
  assert.ok(widthProblems(".x{width:720px}", "x").length);
  assert.ok(widthProblems(".x{min-width:500px}", "x").length);
  assert.ok(widthProblems(".x{grid-template-columns:200px 300px}", "x").length);
  assert.deepEqual(widthProblems(".x{width:min(720px,100%);max-width:960px;grid-template-columns:200px minmax(0,1fr)}", "x"), []);
  assert.ok(findBanned("The tester passed the gate.", BANNED).length);
});

test("Settings → My AI helper copy: the R-066 sentence and the Claude Code / Codex commands (03 §13)", () => {
  const main = stringLiterals(copyMainText()).join("\n");
  assert.match(main, /ChatGPT Plus and Pro can only read from Tivor \(read-only\)/);
  assert.match(main, /Business or Enterprise workspace that your ChatGPT admin has set up/);
  const src = read(join(WEB, "src", "copy.en.ts"));
  const tech = src.slice(src.indexOf("// @technical-start"), src.indexOf("// @technical-end"));
  assert.match(tech, /claude mcp add --transport http tivor \$\{url\}/);
  assert.match(tech, /codex mcp add tivor --url \$\{url\}/);
  assert.match(tech, /codex mcp login tivor/);
});
