// Slider maths for the dashboard's "Making the fixes stick" block, browser twin of pg.prescribe.projection.compute
// (10-TIVOR-SOLUTIONS §5.4-§5.6; CLAUDE.md §9.2 item 120). Input: the projection spec served by the API after login
// (no registry and no numbers in the bundle, S7) and one value per lever. Every lever value is re-checked against
// its registered range and step; a forged value is refused with OUT_OF_RANGE and nothing is computed.
// The result has exactly the server's shape and strings (parity fixture, ST-05). Payback and the curve are
// flagged internal: the client page never shows them (C7 #2).

import { Dec, canon } from "./decimal.ts";
import { display } from "./format.ts";
import { ProjectionError, emptyScope, names, parse, run } from "./formula.ts";
import type { Scope } from "./formula.ts";

const SCENARIOS = ["cautious", "expected", "ambitious"];
const DECIMAL_STRING = /^-?[0-9]+(\.[0-9]+)?$/;
const COPY_KEYS: Record<string, string> = {
  cannot_compute: "cannot_compute",
  not_available: "hours_unknown",
  waits_for_estimate: "waiting_estimate",
};

export type LeverRange = {
  range_id: string;
  unit: string;
  display: string;
  direction: string;
  min: string;
  max: string;
  step: string;
  presets: Record<string, string>;
};

export type OutputSpec = {
  id: string;
  before: string | null;
  after: string | null;
  formula: string | null;
  format: string;
  unit_word: string | null;
  tag: string;
  before_tag: string | null;
  needs_build: boolean;
  internal: boolean;
  note_key: string | null;
};

export type ProjectionSpec = {
  schema: string;
  pattern_id: string;
  formula_set_id: string;
  country: string;
  currency: string;
  inputs: Record<string, { value: string; tag: string } | null>;
  levers: Record<string, LeverRange>;
  build: Record<string, string> | null;
  outputs: OutputSpec[];
  curve: {
    months: number;
    ramp_months: number;
    monthly_gain: string;
    golive: string;
    build_cost: string;
    build_cost_low: string;
    build_cost_high: string;
    running_monthly: string;
  };
};

export type OutputRow = {
  id: string;
  state: string;
  tag: string;
  internal: boolean;
  value: string | null;
  display: string | null;
  copy_key: string | null;
  before: string | null;
  before_display: string | null;
  before_tag: string | null;
  note_key: string | null;
};

export type Curve = {
  state: string;
  internal: true;
  months: number;
  ramp_months: number;
  golive: string | null;
  monthly_gain: string | null;
  running_monthly: string | null;
  build_cost: { low: string | null; mid: string | null; high: string | null };
  points: { m: number; low: string; mid: string; high: string }[];
  break_even: { early: number | null; mid: number | null; late: number | null };
};

export type ProjectionResult = {
  pattern_id: string;
  formula_set_id: string;
  country: string;
  currency: string;
  fte_hours_month: string;
  levers: Record<string, string>;
  outputs: OutputRow[];
  payback_from_curve: boolean;
  curve: Curve;
};

export function scenarioValues(spec: ProjectionSpec, scenario: string): Record<string, string> {
  if (!SCENARIOS.includes(scenario)) throw new ProjectionError("BAD_SCENARIO", `scenario ${scenario} is not cautious, expected or ambitious`);
  const out: Record<string, string> = {};
  for (const [id, lv] of Object.entries(spec.levers)) out[id] = lv.presets[scenario];
  return out;
}

function has(obj: object, key: string): boolean {
  return Object.hasOwn(obj, key);
}

function checkLevers(spec: ProjectionSpec, values: Record<string, string>): Record<string, Dec> {
  if (values === null || typeof values !== "object" || Array.isArray(values)) throw new ProjectionError("OUT_OF_RANGE", "lever values are a map");
  const unknown = Object.keys(values).filter((k) => !has(spec.levers, k)).sort();
  if (unknown.length) throw new ProjectionError("UNKNOWN_NAME", `${unknown[0]} is not a lever of this projection`);
  const missing = Object.keys(spec.levers).filter((k) => !has(values, k)).sort();
  if (missing.length) throw new ProjectionError("MISSING_LEVER", `lever ${missing[0]} has no value`);
  const out: Record<string, Dec> = Object.create(null);
  for (const id of Object.keys(values).sort()) {
    const raw = values[id];
    const rng = spec.levers[id];
    if (typeof raw !== "string" || !DECIMAL_STRING.test(raw)) throw new ProjectionError("OUT_OF_RANGE", `${id}: not a decimal string`);
    const v = Dec.parse(raw);
    const lo = Dec.parse(rng.min);
    const hi = Dec.parse(rng.max);
    const step = Dec.parse(rng.step);
    if (v.cmp(lo) < 0 || v.cmp(hi) > 0 || !v.onStep(lo, step)) {
      throw new ProjectionError("OUT_OF_RANGE", `${id} = ${raw} is outside ${rng.min}..${rng.max} step ${rng.step}`);
    }
    out[id] = v;
  }
  return out;
}

function blocked(formula: string, scope: Scope, spec: ProjectionSpec, states: Record<string, string>): string | null {
  const read = [...names(parse(formula))].sort();
  for (const full of read) {
    const dot = full.indexOf(".");
    const ns = full.slice(0, dot);
    const field = full.slice(dot + 1);
    if (ns === "b") {
      if (!has(spec.inputs, field)) throw new ProjectionError("UNKNOWN_NAME", `b.${field} is not an input of this projection`);
      if (spec.inputs[field] === null) return "not_available";
    } else if (ns === "l") {
      if (!has(scope.l, field)) return field === "months" ? "waits_for_estimate" : "not_available";
    } else if (ns === "o") {
      if (!has(states, field)) throw new ProjectionError("UNKNOWN_NAME", `o.${field} is not an earlier output`);
      if (states[field] !== "ok") return states[field];
    } else if (ns === "build" && Object.keys(scope.build).length === 0) {
      return "waits_for_estimate";
    }
  }
  return null;
}

function value(formula: string, scope: Scope, spec: ProjectionSpec, states: Record<string, string>): [string, Dec | null] {
  const b = blocked(formula, scope, spec, states);
  if (b) return [b, null];
  try {
    return ["ok", run(formula, scope)];
  } catch (e) {
    if (e instanceof ProjectionError && e.code === "DIVISION_BY_ZERO") return ["cannot_compute", null];
    throw e;
  }
}

function emptyCurve(spec: ProjectionSpec, state: string): Curve {
  return {
    state,
    internal: true,
    months: spec.curve.months,
    ramp_months: spec.curve.ramp_months,
    golive: null,
    monthly_gain: null,
    running_monthly: null,
    build_cost: { low: null, mid: null, high: null },
    points: [],
    break_even: { early: null, mid: null, late: null },
  };
}

function curveOf(spec: ProjectionSpec, scope: Scope, states: Record<string, string>): Curve {
  const c = spec.curve;
  if (Object.keys(scope.build).length === 0 || !has(scope.l, "months")) return emptyCurve(spec, "waits_for_estimate");
  if (states.gain !== "ok") return emptyCurve(spec, has(states, "gain") ? states.gain : "cannot_compute");
  const g = run(c.monthly_gain, scope);
  const golive = run(c.golive, scope);
  const runCost = run(c.running_monthly, scope);
  const costs: Record<string, Dec> = {
    low: run(c.build_cost_low, scope),
    mid: run(c.build_cost, scope),
    high: run(c.build_cost_high, scope),
  };
  const ramp = c.ramp_months;
  const big = parseInt(canon(golive), 10);
  const lines: Record<string, Dec[]> = { low: [costs.low.neg()], mid: [costs.mid.neg()], high: [costs.high.neg()] };
  for (let m = 1; m <= c.months; m++) {
    const live = m - big;
    for (const k of ["low", "mid", "high"]) {
      let cum = lines[k][lines[k].length - 1];
      if (live > 0) {
        const benefit = live >= ramp ? g : g.mul(Dec.int(live)).div(Dec.int(ramp));
        cum = cum.add(benefit).sub(runCost);
      }
      lines[k].push(cum);
    }
  }
  const first = (line: Dec[]): number | null => {
    for (let m = 1; m < line.length; m++) if (!line[m].isNegative()) return m;
    return null;
  };
  const points = [];
  for (let m = 0; m <= c.months; m++) points.push({ m, low: canon(lines.low[m]), mid: canon(lines.mid[m]), high: canon(lines.high[m]) });
  return {
    state: "ok",
    internal: true,
    months: c.months,
    ramp_months: ramp,
    golive: canon(golive),
    monthly_gain: canon(g),
    running_monthly: canon(runCost),
    build_cost: { low: canon(costs.low), mid: canon(costs.mid), high: canon(costs.high) },
    points,
    break_even: { early: first(lines.low), mid: first(lines.mid), late: first(lines.high) },
  };
}

export function compute(spec: ProjectionSpec, leverValues: Record<string, string>): ProjectionResult {
  const levers = checkLevers(spec, leverValues);
  const cur = spec.currency;
  const scope = emptyScope();
  for (const [k, v] of Object.entries(spec.inputs)) if (v !== null) scope.b[k] = Dec.parse(v.value);
  for (const [k, v] of Object.entries(levers)) scope.l[k] = v;
  for (const [k, v] of Object.entries(spec.build ?? {})) scope.build[k] = Dec.parse(v);
  const states: Record<string, string> = Object.create(null);
  const outputs: OutputRow[] = [];
  let curve: Curve | null = null;
  let fromCurve = false;
  for (const o of spec.outputs) {
    const row: OutputRow = {
      id: o.id, state: "ok", tag: o.tag, internal: o.internal, value: null, display: null, copy_key: null,
      before: null, before_display: null, before_tag: o.before_tag, note_key: o.note_key,
    };
    let state: string;
    let val: Dec | null;
    if (o.before !== null) {
      const [bState, bVal] = value(o.before, scope, spec, states);
      if (bState === "ok" && bVal !== null) {
        row.before = canon(bVal);
        row.before_display = display(row.before, o.format, cur, o.unit_word);
      }
      [state, val] = value(o.after as string, scope, spec, states);
      if (bState !== "ok") [state, val] = [bState, null];
    } else {
      [state, val] = value(o.formula as string, scope, spec, states);
    }
    if (o.id === "payback" && state === "ok" && val !== null) {
      if (curve === null) curve = curveOf(spec, scope, states);
      const net = run("o.gain/12-build.running_monthly", scope);
      if (net.cmp(Dec.int(0)) <= 0) {
        [state, val] = ["cannot_compute", null];
      } else if (val.cmp(scope.l.months.exactAdd(Dec.int(2))) < 0 && curve.break_even.mid !== null) {
        val = Dec.int(curve.break_even.mid);
        fromCurve = true;
      }
    }
    row.state = state;
    if (state === "ok" && val !== null) {
      row.value = canon(val);
      scope.o[o.id] = val;
      if (o.format === "months" && val.cmp(Dec.int(120)) > 0) row.copy_key = "payback_long";
      else if (o.format === "months" && val.cmp(Dec.int(0)) <= 0) row.copy_key = "payback_none";
      else row.display = display(row.value, o.format, cur, o.unit_word);
    } else {
      row.copy_key = o.id === "payback" && state === "cannot_compute" ? "payback_none" : COPY_KEYS[state];
    }
    states[o.id] = state;
    outputs.push(row);
  }
  if (curve === null) curve = curveOf(spec, scope, states);
  const sortedLevers: Record<string, string> = {};
  for (const k of Object.keys(leverValues).sort()) sortedLevers[k] = leverValues[k];
  const fte = spec.inputs.fte_hours_month;
  return {
    pattern_id: spec.pattern_id,
    formula_set_id: spec.formula_set_id,
    country: spec.country,
    currency: cur,
    fte_hours_month: fte ? fte.value : "",
    levers: sortedLevers,
    outputs,
    payback_from_curve: fromCurve,
    curve,
  };
}
