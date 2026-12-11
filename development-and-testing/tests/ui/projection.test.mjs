// Projection evaluator, browser twin (packages/js/projection) against the server twin (pg.prescribe.projection).
// 10-TIVOR-SOLUTIONS §5.3 and ST-05: for every registered formula set, the three presets and a 5 x 5 slider grid
// must give byte-identical strings in both twins. The expected values come from the Python-written fixture
// development-and-testing/tests/prescribe/fixtures/projection_parity.json. Run: node --test development-and-testing/tests/ui/
// decimal.js (already in development-and-testing/tests/ui's lockfile, through jsdom) is used here ONLY as an independent oracle for the
// 34-digit ROUND_HALF_EVEN arithmetic; the browser code does not depend on it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import Decimal from "decimal.js";
import * as P from "../../../packages/js/projection/index.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = join(HERE, "..", "..", "..");
const PKG = join(REPO, "packages", "js", "projection");
const FX = JSON.parse(readFileSync(join(REPO, "development-and-testing", "tests", "prescribe", "fixtures", "projection_parity.json"), "utf8"));

function canonicalJson(v) {
  if (v === null) return "null";
  if (Array.isArray(v)) return "[" + v.map(canonicalJson).join(",") + "]";
  if (typeof v === "object") {
    return "{" + Object.keys(v).sort().map((k) => JSON.stringify(k) + ":" + canonicalJson(v[k])).join(",") + "}";
  }
  if (typeof v === "number") {
    assert.ok(Number.isInteger(v), "only structural integers may be JSON numbers");
    return String(v);
  }
  return JSON.stringify(v);
}
const sha = (v) => createHash("sha256").update(canonicalJson(v), "utf8").digest("hex");

function codeOf(fn) {
  try {
    fn();
  } catch (e) {
    assert.ok(e instanceof P.ProjectionError, `expected ProjectionError, got ${e}`);
    return e.code;
  }
  return null;
}

test("ST-06: unsafe formulas are refused with PARSE_ERROR (same list as the server)", () => {
  assert.ok(FX.parse_errors.length > 40);
  for (const c of FX.parse_errors) assert.equal(codeOf(() => P.parse(c.formula)), c.error, c.formula);
});

test("ST-03: exact decimal arithmetic matches the server, case by case", () => {
  assert.ok(FX.arith.length > 400);
  for (const c of FX.arith) {
    const scope = { b: Object.fromEntries(Object.entries(c.b).map(([k, v]) => [k, P.Dec.parse(v)])), l: {}, o: {}, build: {} };
    let got;
    try {
      got = { value: P.canon(P.evaluate(P.parse(c.formula), scope)) };
    } catch (e) {
      assert.ok(e instanceof P.ProjectionError, String(e));
      got = { error: e.code };
    }
    assert.deepEqual(got, c.expected, `${c.formula} ${JSON.stringify(c.b)}`);
  }
});

test("ST-04: display strings match the server formatter", () => {
  for (const c of FX.formats) {
    assert.equal(P.display(c.value, c.format, c.currency, c.unit_word), c.expected, JSON.stringify(c));
  }
});

test("ST-05: every registered formula set, three presets in full, byte-identical", () => {
  let full = 0;
  let hashed = 0;
  for (const c of FX.cases) {
    const got = P.compute(FX.specs[c.spec], c.levers);
    if (c.expected !== undefined) {
      assert.deepEqual(got, c.expected, `${c.spec} ${c.name}`);
      assert.equal(canonicalJson(got), canonicalJson(c.expected));
      full += 1;
    } else {
      assert.equal(sha(got), c.expected_sha256, `${c.spec} ${c.name}`);
      hashed += 1;
    }
  }
  const sets = new Set(Object.keys(FX.specs).filter((k) => !k.startsWith("edge/")).map((k) => k.split("/")[1]));
  assert.equal(sets.size, 27, "all 27 registered formula sets are in the fixture");
  assert.ok(full >= 3 * 27 && hashed >= 25 * 27, `full ${full}, grid ${hashed}`);
});

test("scenario presets come from the spec", () => {
  for (const c of FX.cases.filter((c) => ["cautious", "expected", "ambitious"].includes(c.name))) {
    assert.deepEqual(P.scenarioValues(FX.specs[c.spec], c.name), c.levers);
  }
});

test("ST-10: a forged slider value is refused, nothing computed", () => {
  for (const block of FX.refused) {
    for (const c of block.cases) assert.equal(codeOf(() => P.compute(block.spec, c.levers)), c.error, JSON.stringify(c.levers));
  }
});

test("the BigInt decimal agrees with decimal.js (precision 34, ROUND_HALF_EVEN) on random operands", () => {
  const D = Decimal.clone({ precision: 34, rounding: Decimal.ROUND_HALF_EVEN, toExpNeg: -9e15, toExpPos: 9e15 });
  let seed = 7;
  const rand = (n) => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed % n;
  };
  const num = () => {
    const len = [1, 2, 5, 12, 20, 34, 35, 40][rand(8)];
    let s = "";
    for (let i = 0; i < len; i++) s += String(rand(10));
    const point = rand(len + 1);
    s = (s.slice(0, point) || "0") + (point < len ? "." + s.slice(point) : "");
    return (rand(3) === 0 ? "-" : "") + s;
  };
  const strip = (s) => (s.includes(".") ? s.replace(/0+$/, "").replace(/\.$/, "") : s);
  const oracle = (x) => {
    const t = strip(x.toFixed());
    return t === "-0" || /^-?0$/.test(t) ? "0" : t;
  };
  for (let i = 0; i < 4000; i++) {
    const a = num();
    const b = num();
    const A = P.Dec.parse(a);
    const B = P.Dec.parse(b);
    assert.equal(P.canon(A.add(B)), oracle(new D(a).plus(b)), `${a} + ${b}`);
    assert.equal(P.canon(A.sub(B)), oracle(new D(a).minus(b)), `${a} - ${b}`);
    assert.equal(P.canon(A.mul(B)), oracle(new D(a).times(b)), `${a} * ${b}`);
    if (!new D(b).isZero()) assert.equal(P.canon(A.div(B)), oracle(new D(a).div(b)), `${a} / ${b}`);
  }
});

test("no eval, no Function, no with, no float maths on money in the browser twin", () => {
  for (const f of readdirSync(PKG).filter((f) => f.endsWith(".ts"))) {
    const src = readFileSync(join(PKG, f), "utf8").replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
    assert.doesNotMatch(src, /\beval\s*\(|\bFunction\s*\(|new\s+Function|\bwith\s*\(|import\s*\(/, f);
    assert.doesNotMatch(src, /parseFloat|Number\s*\(|Math\.(round|floor|ceil|pow)|toFixed/, f);
  }
});
