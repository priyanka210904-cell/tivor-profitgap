"""Projections, server twin: "if you build this, here is what changes" (10-TIVOR-SOLUTIONS §5; CLAUDE.md §9.2
item 120, §0 items 4 and 16). Code works out every figure from a registered formula set (registry/projections.yaml),
the verified baseline, the lever ranges of a registered pattern (registry/solution_patterns.yaml) and the builder's
estimate. Nothing here is typed or tuned by an AI.

Three steps, the same in both twins (the browser twin, packages/js/projection, implements `compute`,
`scenario_values` and `display` identically; parity fixture development-and-testing/tests/prescribe/fixtures/projection_parity.json):

    spec   = prepare(pattern_id, baseline=..., builder_estimate=..., facts=..., country=..., currency=...)
    levers = scenario_values(spec, "expected")            # or slider values, each checked against its range
    result = compute(spec, levers)

`project(pattern_id, scenario, baseline, levers, builder_estimate, ...)` does all three. `spec` is a plain JSON
object: it is what the dashboard receives from the API after login (S7), so the page holds no registry and no
numbers in its bundle.

Every output carries `value` (an exact decimal string, plain notation, or null) and `display` (the item-24 string,
rounded half up at display only), a `state` (ok, cannot_compute, not_available, waits_for_estimate), a `copy_key`
for the states that print a fixed text, a tag (A for every projected figure; the problem's "before" keeps the
metric's own tag; cost_of_waiting is D) and `internal`. Payback and the 24-month curve are internal only
(builder view and sign-off; C7 #2): `internal: true`, never on a client output.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
from functools import lru_cache
from pathlib import Path

import yaml

from pg.core.format import MINUS, _number, fmt
from pg.prescribe.projection_formulas import (
    _EXACT,
    CTX,
    DECIMAL_STRING,
    ProjectionError,
    canon,
    dec,
    names,
    parse,
    round_half_up,
    run,
)

REGISTRY = Path(__file__).resolve().parents[4] / "registry"
SCENARIOS = ("cautious", "expected", "ambitious")
TAGS = ("V", "D", "A")
FAMILY_FORMAT = {"pct": ("pct1", None), "days": ("number", "days"), "money": ("money", None),
                 "per_unit": ("money", None), "count": ("number", None)}
UNIT_FAMILY = {"money": "money", "pct": "pct", "days": "days", "count": "count", "hours": "count"}
CURRENCIES = ("USD", "INR")
GOLIVE_CAP = 12


# ================================================================ registries ===================================
@lru_cache(maxsize=1)
def load_projections() -> dict:
    return yaml.safe_load((REGISTRY / "projections.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_patterns() -> dict:
    return yaml.safe_load((REGISTRY / "solution_patterns.yaml").read_text(encoding="utf-8"))


def allowed_formula_sets(pattern: dict) -> list[str]:
    """The pattern's formula_sets, then any set its spec_examples bind (the registry uses both; see report)."""
    out: list[str] = []
    for fs in list(pattern.get("formula_sets") or []) + [e.get("formula_set") for e in pattern.get("spec_examples") or []]:
        if fs and fs not in out:
            out.append(fs)
    return out


def _pattern(pattern_id: str) -> dict:
    for p in load_patterns()["patterns"]:
        if p["id"] == pattern_id:
            return p
    raise ProjectionError("UNKNOWN_PATTERN", f"{pattern_id!r} is not a registered solution pattern")


def _resolve_range(entry, lever_id: str) -> dict:
    if isinstance(entry, dict):
        return entry
    for rows in load_patterns().get("shared_ranges", {}).values():
        for row in rows:
            if row["range_id"] == entry:
                return row
    raise ProjectionError("MISSING_RANGE", f"range {entry!r} of lever {lever_id!r} is not registered")


def _pick_range(pattern: dict, fs_id: str, lever_id: str, explicit: str | None) -> dict | None:
    cands = [_resolve_range(e, lever_id) for e in (pattern.get("levers") or {}).get(lever_id) or []]
    if explicit is not None:
        for c in cands:
            if c["range_id"] == explicit:
                return c
        raise ProjectionError("RANGE_NOT_IN_PATTERN", f"range {explicit!r} is not listed for {lever_id!r} "
                                                      f"in pattern {pattern['id']!r}")
    for c in cands:
        if "formula_sets" not in c or fs_id in c["formula_sets"]:
            return c
    for ex in pattern.get("spec_examples") or []:
        rid = (ex.get("ranges") or {}).get(lever_id)
        if ex.get("formula_set") == fs_id and rid:
            for c in cands:
                if c["range_id"] == rid:
                    return c
    return None


def months_range(weeks_low: int, weeks_high: int) -> dict:
    """The 'months to go live' lever from the builder's weeks (registry golive; ST-12).

    months = ceiling(weeks x 12 / 52), at least 1 and at most 12; slider months_low .. min(months_high + 3, 12),
    step 1; presets ambitious = months_low, expected = months_high, cautious = min(months_high + 1, 12)."""
    for w in (weeks_low, weeks_high):
        if not isinstance(w, int) or isinstance(w, bool) or w < 1:
            raise ProjectionError("BAD_INPUT", "weeks are whole numbers from 1")
    if weeks_low > weeks_high:
        raise ProjectionError("BAD_INPUT", "weeks_low is above weeks_high")
    lo = min(max(1, -(-weeks_low * 12 // 52)), GOLIVE_CAP)
    hi = min(max(1, -(-weeks_high * 12 // 52)), GOLIVE_CAP)
    return {"range_id": "golive", "unit": "months", "display": "slider", "direction": "lower_is_better",
            "min": str(lo), "max": str(min(hi + 3, GOLIVE_CAP)), "step": "1",
            "presets": {"cautious": str(min(hi + 1, GOLIVE_CAP)), "expected": str(hi), "ambitious": str(lo)}}


# ================================================================ prepare ======================================
def _input_value(raw, iid: str) -> tuple[Decimal, str, dict]:
    if isinstance(raw, str):
        raw = {"value": raw}
    if not isinstance(raw, dict) or "value" not in raw:
        raise ProjectionError("BAD_INPUT", f"input {iid!r} needs a decimal string value")
    value = dec(raw["value"])
    if raw.get("ratio") is True:
        value = value.scaleb(2)              # a ratio metric enters the scope in percent units (exact)
    return value, raw.get("tag", "D"), raw


def prepare(pattern_id: str, *, baseline: dict, builder_estimate: dict | None = None, facts: dict | None = None,
            country: str = "US", currency: str = "USD", formula_set_id: str | None = None,
            ranges: dict | None = None) -> dict:
    """Bind a registered pattern and formula set to the job's numbers. Returns the projection spec (plain JSON)."""
    reg = load_projections()
    pattern = _pattern(pattern_id)
    allowed = allowed_formula_sets(pattern)
    fs_id = formula_set_id or (allowed[0] if len(allowed) == 1 else None)
    if fs_id is None:
        raise ProjectionError("UNKNOWN_FORMULA_SET", f"pattern {pattern_id!r} has several formula sets; name one")
    if fs_id not in reg["formula_sets"]:
        raise ProjectionError("UNKNOWN_FORMULA_SET", f"{fs_id!r} is not in registry/projections.yaml")
    if fs_id not in allowed:
        raise ProjectionError("FORMULA_SET_NOT_IN_PATTERN", f"{fs_id!r} is not a formula set of {pattern_id!r}")
    if country not in reg["constants"]["fte_hours_month"]["values"]:
        raise ProjectionError("BAD_INPUT", f"no full-time month basis for country {country!r}")
    if currency not in CURRENCIES:
        raise ProjectionError("BAD_INPUT", f"currency {currency!r} is not USD or INR")
    fs = reg["formula_sets"][fs_id]
    baseline = dict(baseline or {})
    facts = dict(facts or {})
    ranges = dict(ranges or {})

    # ---- inputs ---------------------------------------------------------------------------------------------
    declared = list(fs["inputs"]) + list(reg["standard_inputs"])
    declared_ids = {d["id"] for d in declared}
    for key in baseline:
        if key in declared_ids and next(d for d in declared if d["id"] == key)["class"] == "fact":
            raise ProjectionError("FACT_NOT_BINDABLE", f"{key!r} is a fact: code binds it from the fact file")
        if key not in declared_ids:
            raise ProjectionError("BAD_INPUT", f"{key!r} is not an input of {fs_id}")
    for key in facts:
        if key not in declared_ids or next(d for d in declared if d["id"] == key)["class"] != "fact":
            raise ProjectionError("BAD_INPUT", f"{key!r} is not a fact input of {fs_id}")
    inputs: dict[str, dict | None] = {}
    families: dict[str, str] = {}
    for d in declared:
        iid, cls = d["id"], d["class"]
        if cls == "constant":
            value = reg["constants"][iid]["values"][country]
            inputs[iid] = {"value": canon(dec(value)), "tag": reg["constants"][iid].get("tag", "A")}
            continue
        source = baseline if cls == "metric" else facts
        if iid not in source:
            if d.get("optional"):
                inputs[iid] = None
                continue
            raise ProjectionError("MISSING_INPUT", f"{cls} {iid!r} is required by {fs_id}")
        value, tag, raw = _input_value(source[iid], iid)
        if tag not in TAGS or (cls == "metric" and tag == "A"):
            raise ProjectionError("BAD_INPUT", f"input {iid!r} has tag {tag!r}")
        inputs[iid] = {"value": canon(value), "tag": tag}
        families[iid] = raw.get("family") or UNIT_FAMILY.get(d.get("unit", ""), "")

    # ---- levers ---------------------------------------------------------------------------------------------
    lever_decl = {lv["id"]: lv for lv in reg["standard_levers"]}
    lever_decl.update({lv["id"]: dict(lever_decl.get(lv["id"], {}), **lv) for lv in fs["levers"]})
    for key in ranges:
        if key not in lever_decl or key == "months":
            raise ProjectionError("UNKNOWN_NAME", f"{key!r} is not a lever of {fs_id} with a registered range")
    levers: dict[str, dict] = {}
    for lid, decl in lever_decl.items():
        if lid == "months":
            if builder_estimate is not None:
                levers[lid] = months_range(builder_estimate.get("weeks_low"), builder_estimate.get("weeks_high"))
            continue
        row = _pick_range(pattern, fs_id, lid, ranges.get(lid))
        if row is None:
            if lid == "hours_saved_share":
                continue                      # hours and people then show hours_unknown
            raise ProjectionError("MISSING_RANGE", f"pattern {pattern_id!r} has no range for lever {lid!r}")
        shown = "fixed" if row.get("display") == "fixed" else decl.get("display", "slider")
        if row.get("confidence") == "unsupported" and shown != "fixed":
            raise ProjectionError("MISSING_RANGE", f"range {row['range_id']!r} has no outside source, so it may "
                                                   f"only be a fixed lever (owner answer 2b/2c)")
        lv = {"range_id": row["range_id"], "unit": row.get("unit") or decl.get("unit"),
              "display": shown, "direction": decl.get("direction", "higher_is_better"),
              "min": canon(dec(row["min"])), "max": canon(dec(row["max"])), "step": canon(dec(row["step"])),
              "presets": {sc: canon(dec(row["presets"][sc])) for sc in SCENARIOS}}
        if Decimal(lv["step"]) <= 0 or Decimal(lv["min"]) > Decimal(lv["max"]):
            raise ProjectionError("MISSING_RANGE", f"range {row['range_id']!r} is malformed")
        levers[lid] = lv

    # ---- build ----------------------------------------------------------------------------------------------
    build = None
    if builder_estimate is not None:
        build = {}
        for f in reg["grammar"]["build_fields"]:
            if f not in builder_estimate:
                raise ProjectionError("BAD_INPUT", f"builder estimate needs {f}")
            v = dec(builder_estimate[f])
            if v < 0:
                raise ProjectionError("BAD_INPUT", f"builder estimate {f} is negative")
            build[f] = canon(v)
        if Decimal(build["cost_low"]) > Decimal(build["cost_high"]):
            raise ProjectionError("BAD_INPUT", "cost_low is above cost_high")

    # ---- outputs --------------------------------------------------------------------------------------------
    outputs = []
    for o in fs["outputs"]:
        fmt_id, unit_word = o.get("format"), o.get("unit_word")
        before_tag = None
        if "before" in o:
            node = parse(o["before"])
            single = node[1:] if node[0] == "name" and node[1] == "b" else None
            if fmt_id == "from_metric":
                family = families.get(single[1]) if single else None
                if family not in FAMILY_FORMAT:
                    raise ProjectionError("BAD_INPUT", f"{fs_id}: the problem metric needs a family "
                                                       f"(pct, days, money, per_unit, count)")
                fmt_id, unit_word = FAMILY_FORMAT[family]
            before_tag = o.get("before_tag") or (inputs[single[1]]["tag"] if single else "D")
        outputs.append(_out_entry(o, fmt_id, unit_word, before_tag))
    for o in reg["standard_tail"]:
        outputs.append(_out_entry(o, o["format"], o.get("unit_word"), None))

    curve = reg["curve"]
    return {
        "schema": "projection_spec.v1",
        "pattern_id": pattern_id,
        "formula_set_id": fs_id,
        "country": country,
        "currency": currency,
        "inputs": inputs,
        "levers": levers,
        "build": build,
        "outputs": outputs,
        "curve": {"months": curve["months"], "ramp_months": curve["ramp_months"],
                  "monthly_gain": curve["monthly_gain"], "golive": curve["golive"],
                  "build_cost": curve["build_cost"], "build_cost_low": curve["build_cost_band"]["low"],
                  "build_cost_high": curve["build_cost_band"]["high"], "running_monthly": curve["running_monthly"]},
    }


def _out_entry(o: dict, fmt_id: str, unit_word: str | None, before_tag: str | None) -> dict:
    return {"id": o["id"], "before": o.get("before"), "after": o.get("after"), "formula": o.get("formula"),
            "format": fmt_id, "unit_word": unit_word, "tag": o.get("tag", "A"), "before_tag": before_tag,
            "needs_build": bool(o.get("needs_build", False)),
            # internal when the file says so, and always when it needs the builder's estimate (C7 #2)
            "internal": bool(o.get("internal", False)) or bool(o.get("needs_build", False)),
            "note_key": o.get("note_key")}


def scenario_values(spec: dict, scenario: str) -> dict:
    if scenario not in SCENARIOS:
        raise ProjectionError("BAD_SCENARIO", f"scenario {scenario!r} is not cautious, expected or ambitious")
    return {lid: lv["presets"][scenario] for lid, lv in spec["levers"].items()}


# ================================================================ compute ======================================
def _check_levers(spec: dict, values: dict) -> dict[str, Decimal]:
    if not isinstance(values, dict):
        raise ProjectionError("OUT_OF_RANGE", "lever values are a map")
    unknown = sorted(k for k in values if k not in spec["levers"])
    if unknown:
        raise ProjectionError("UNKNOWN_NAME", f"{unknown[0]!r} is not a lever of this projection")
    missing = sorted(k for k in spec["levers"] if k not in values)
    if missing:
        raise ProjectionError("MISSING_LEVER", f"lever {missing[0]!r} has no value")
    out: dict[str, Decimal] = {}
    for lid in sorted(values):
        raw, rng = values[lid], spec["levers"][lid]
        if not isinstance(raw, str) or not DECIMAL_STRING.fullmatch(raw):
            raise ProjectionError("OUT_OF_RANGE", f"{lid}: {raw!r} is not a decimal string")
        v, lo, hi, step = Decimal(raw), Decimal(rng["min"]), Decimal(rng["max"]), Decimal(rng["step"])
        with localcontext(_EXACT):
            q = (v - lo) / step
            on_step = q == q.to_integral_value()
        if v < lo or v > hi or not on_step:
            raise ProjectionError("OUT_OF_RANGE", f"{lid} = {raw} is outside {rng['min']}..{rng['max']} "
                                                  f"step {rng['step']}")
        out[lid] = v
    return out


def _blocked(formula: str, scope: dict, spec: dict, states: dict) -> str | None:
    """The state an output takes before evaluation when something it reads is missing or failed."""
    for ns, field in sorted(names(parse(formula)), key=lambda t: f"{t[0]}.{t[1]}"):
        if ns == "b":
            if field not in spec["inputs"]:
                raise ProjectionError("UNKNOWN_NAME", f"b.{field} is not an input of this projection")
            if spec["inputs"][field] is None:
                return "not_available"
        elif ns == "l":
            if field not in scope["l"]:
                return "waits_for_estimate" if field == "months" else "not_available"
        elif ns == "o":
            if field not in states:
                raise ProjectionError("UNKNOWN_NAME", f"o.{field} is not an earlier output")
            if states[field] != "ok":
                return states[field]
        elif ns == "build" and not scope["build"]:
            return "waits_for_estimate"
    return None


def _value(formula: str, scope: dict, spec: dict, states: dict) -> tuple[str, Decimal | None]:
    blocked = _blocked(formula, scope, spec, states)
    if blocked:
        return blocked, None
    try:
        return "ok", run(formula, scope)
    except ProjectionError as e:
        if e.code == "DIVISION_BY_ZERO":
            return "cannot_compute", None
        raise


COPY_KEYS = {"cannot_compute": "cannot_compute", "not_available": "hours_unknown",
             "waits_for_estimate": "waiting_estimate"}


def compute(spec: dict, lever_values: dict) -> dict:
    """Work out every output for one set of lever values. Refuses (OUT_OF_RANGE) a value outside its range."""
    levers = _check_levers(spec, lever_values)
    cur = spec["currency"]
    scope = {"b": {k: Decimal(v["value"]) for k, v in spec["inputs"].items() if v is not None},
             "l": levers, "o": {},
             "build": {k: Decimal(v) for k, v in (spec["build"] or {}).items()}}
    states: dict[str, str] = {}
    outputs = []
    curve = None
    from_curve = False
    for o in spec["outputs"]:
        row = {"id": o["id"], "state": "ok", "tag": o["tag"], "internal": o["internal"], "value": None,
               "display": None, "copy_key": None, "before": None, "before_display": None,
               "before_tag": o["before_tag"], "note_key": o["note_key"]}
        if o["before"] is not None:
            b_state, b_val = _value(o["before"], scope, spec, states)
            if b_state == "ok":
                row["before"] = canon(b_val)
                row["before_display"] = display(row["before"], o["format"], currency=cur, unit_word=o["unit_word"])
            state, val = _value(o["after"], scope, spec, states)
            if b_state != "ok":
                state, val = b_state, None
        else:
            state, val = _value(o["formula"], scope, spec, states)
        if o["id"] == "payback" and state == "ok":
            if curve is None:
                curve = _curve(spec, scope, states)
            net = run("o.gain/12-build.running_monthly", scope)
            if net <= 0:
                state, val = "cannot_compute", None
            elif val < scope["l"]["months"] + 2 and curve["break_even"]["mid"] is not None:
                val, from_curve = Decimal(curve["break_even"]["mid"]), True
        row["state"] = state
        if state == "ok":
            row["value"] = canon(val)
            scope["o"][o["id"]] = val
            if o["format"] == "months" and val > 120:
                row["copy_key"] = "payback_long"
            elif o["format"] == "months" and val <= 0:
                row["copy_key"] = "payback_none"
            else:
                row["display"] = display(row["value"], o["format"], currency=cur, unit_word=o["unit_word"])
        else:
            row["copy_key"] = "payback_none" if (o["id"] == "payback" and state == "cannot_compute") \
                else COPY_KEYS[state]
        states[o["id"]] = state
        outputs.append(row)
    if curve is None:
        curve = _curve(spec, scope, states)
    return {
        "pattern_id": spec["pattern_id"],
        "formula_set_id": spec["formula_set_id"],
        "country": spec["country"],
        "currency": cur,
        "fte_hours_month": spec["inputs"]["fte_hours_month"]["value"],
        "levers": {k: lever_values[k] for k in sorted(lever_values)},
        "outputs": outputs,
        "payback_from_curve": from_curve,
        "curve": curve,
    }


def _empty_curve(spec: dict, state: str) -> dict:
    c = spec["curve"]
    return {"state": state, "internal": True, "months": c["months"], "ramp_months": c["ramp_months"],
            "golive": None, "monthly_gain": None, "running_monthly": None,
            "build_cost": {"low": None, "mid": None, "high": None}, "points": [],
            "break_even": {"early": None, "mid": None, "late": None}}


def _curve(spec: dict, scope: dict, states: dict) -> dict:
    """The internal 24-month cumulative curve (registry `curve`; §5.6). Month 0 = minus the build cost; months 1 to
    go-live gain nothing and cost nothing; then the benefit builds up over `ramp_months` (g*k/3) and the running
    cost applies. cumulative(m) = cumulative(m-1) + benefit(m) - running(m), each step rounded as every operation."""
    c = spec["curve"]
    if not scope["build"] or "months" not in scope["l"]:
        return _empty_curve(spec, "waits_for_estimate")
    if states.get("gain") != "ok":
        return _empty_curve(spec, states.get("gain", "cannot_compute"))
    g = run(c["monthly_gain"], scope)
    golive = run(c["golive"], scope)
    run_cost = run(c["running_monthly"], scope)
    costs = {"low": run(c["build_cost_low"], scope), "mid": run(c["build_cost"], scope),
             "high": run(c["build_cost_high"], scope)}
    ramp = c["ramp_months"]
    big = int(golive)
    lines = {k: [CTX.minus(v)] for k, v in costs.items()}
    for m in range(1, c["months"] + 1):
        live = m - big
        for k in lines:
            cum = lines[k][-1]
            if live > 0:
                benefit = g if live >= ramp else CTX.divide(CTX.multiply(g, Decimal(live)), Decimal(ramp))
                cum = CTX.subtract(CTX.add(cum, benefit), run_cost)
            lines[k].append(cum)

    def first(line: list[Decimal]) -> int | None:
        return next((m for m in range(1, len(line)) if line[m] >= 0), None)

    return {"state": "ok", "internal": True, "months": c["months"], "ramp_months": ramp,
            "golive": canon(golive), "monthly_gain": canon(g), "running_monthly": canon(run_cost),
            "build_cost": {k: canon(v) for k, v in costs.items()},
            "points": [{"m": m, "low": canon(lines["low"][m]), "mid": canon(lines["mid"][m]),
                        "high": canon(lines["high"][m])} for m in range(c["months"] + 1)],
            "break_even": {"early": first(lines["low"]), "mid": first(lines["mid"]), "late": first(lines["high"])}}


# ================================================================ project ======================================
def project(pattern_id: str, scenario: str, baseline: dict | None = None, levers: dict | None = None,
            builder_estimate: dict | None = None, *, facts: dict | None = None, country: str = "US",
            currency: str = "USD", formula_set_id: str | None = None, ranges: dict | None = None) -> dict:
    """The server projection (tool 113 `pg_projection_preview`, the playbook table, `{{pj:...}}`).

    scenario: cautious | expected | ambitious (the presets); `levers` overrides some lever values (sliders), which
    makes the result "own_view". A lever value outside its range or off its step is refused (OUT_OF_RANGE), never
    moved. baseline: metric inputs {id: {"value": "<decimal>", "tag": "V"|"D", "family": ..., "ratio": bool}};
    facts: fact inputs by key (code-bound, never from an AI); builder_estimate: {cost_low, cost_high,
    running_monthly (decimal strings), weeks_low, weeks_high (whole weeks)} or None (payback and curve then wait).
    """
    spec = prepare(pattern_id, baseline=baseline or {}, builder_estimate=builder_estimate, facts=facts,
                   country=country, currency=currency, formula_set_id=formula_set_id, ranges=ranges)
    values = scenario_values(spec, scenario)
    label = scenario
    for k, v in (levers or {}).items():
        if k not in spec["levers"]:
            raise ProjectionError("UNKNOWN_NAME", f"{k!r} is not a lever of this projection")
        if v != values[k]:
            label = "own_view"
        values[k] = v
    result = compute(spec, values)
    result["scenario"] = label
    return result


# ================================================================ display ======================================
def display(value: str, fmt_id: str, *, currency: str, unit_word: str | None = None) -> str:
    """Projection format ids (registry/projections.yaml `formats`) on top of pg.core.format, exact, half up."""
    with localcontext(_EXACT):
        v = dec(value)
        indian = currency == "INR"
        if fmt_id == "money":
            return fmt(v, "money", currency=currency)
        if fmt_id == "pct1":
            return fmt(v.scaleb(-2), "pct", precision=1)
        if fmt_id == "hours":
            word = "hour" if abs(round_half_up(v, 0)) == 1 else "hours"
            return f"{fmt(v, 'count', currency=currency)} {word}"
        if fmt_id == "number":
            text = fmt(v, "count", currency=currency)
            return f"{text} {unit_word}" if unit_word else text
        if fmt_id in ("people1", "months"):
            negative, num = _number(v, 1, indian)
            text = (MINUS if negative else "") + num
            if fmt_id == "months":
                return text + " months"
            return text + (" full-time person" if round_half_up(v, 1) == 1 else " full-time people")
    raise ProjectionError("BAD_INPUT", f"unknown projection format {fmt_id!r}")


# ================================================================ lint (ST-07, ST-08, ST-15) ==================
def lint_formula_set(fs_id: str, fs: dict, reg: dict) -> list[str]:
    problems: list[str] = []
    inputs = {i["id"] for i in fs["inputs"]} | {i["id"] for i in reg["standard_inputs"]}
    levers = {lv["id"] for lv in fs["levers"]} | {lv["id"] for lv in reg["standard_levers"]}
    earlier: list[str] = []
    rows = [(o, False) for o in fs["outputs"]] + [(o, True) for o in reg["standard_tail"]]
    for o, tail in rows:
        for key in ("before", "after", "formula"):
            if key not in o:
                continue
            where = f"{fs_id}/{o['id']}.{key}"
            try:
                node = parse(o[key])
            except ProjectionError as e:
                problems.append(f"{where}: {e}")
                continue
            for ns, field in sorted(names(node)):
                if ns == "b" and field not in inputs:
                    problems.append(f"{where}: b.{field} is not a declared input")
                if ns == "l" and field not in levers:
                    problems.append(f"{where}: l.{field} is not a declared lever")
                if ns == "o" and field not in earlier:
                    problems.append(f"{where}: o.{field} is not an earlier output")
                if ns == "o" and field in ("hours", "people") and o["id"] in ("gain", "revenue", "payback"):
                    problems.append(f"{where}: o.{field} turns freed hours into money (ST-15)")
        earlier.append(o["id"])
    return problems


def lint_registry(reg: dict | None = None) -> list[str]:
    reg = reg if reg is not None else load_projections()
    problems: list[str] = []
    for fs_id, fs in reg["formula_sets"].items():
        problems += lint_formula_set(fs_id, fs, reg)
        problems += [f"{fs_id}/{o['id']}: needs the builder's estimate, so the file must say internal: true (C7 #2)"
                     for o in fs["outputs"] if o.get("needs_build") and o.get("internal") is not True]
    problems += [f"standard_tail/{o['id']}: needs the builder's estimate, so the file must say internal: true (C7 #2)"
                 for o in reg["standard_tail"] if o.get("needs_build") and o.get("internal") is not True]
    for key in ("monthly_gain", "golive", "build_cost", "running_monthly"):
        try:
            parse(reg["curve"][key])
        except ProjectionError as e:
            problems.append(f"curve.{key}: {e}")
    return problems


def lint_pattern_ranges(patterns: dict | None = None) -> list[str]:
    """Owner answers 2b/2c (2026-11-27): a range with no outside source (confidence: unsupported) is only ever
    a fixed lever: display: fixed, min = max, every preset that one value. A fixed range is checked the same way."""
    patterns = patterns if patterns is not None else load_patterns()
    reg = load_projections()
    std = {lv["id"]: lv for lv in reg["standard_levers"]}

    def shown(fs_id: str, lid: str, row: dict) -> str:
        if row.get("display") == "fixed":
            return "fixed"
        decl = dict(std.get(lid, {}))
        for lv in (reg["formula_sets"].get(fs_id) or {}).get("levers") or []:
            if lv["id"] == lid:
                decl.update(lv)
        return decl.get("display", "slider")

    shared = {r["range_id"]: r for rs in (patterns.get("shared_ranges") or {}).values() for r in rs or []}
    problems: list[str] = []
    for p in patterns.get("patterns") or []:
        for lid, entries in (p.get("levers") or {}).items():
            for e in entries or []:
                row = e if isinstance(e, dict) else shared.get(e)
                if row is None:
                    continue
                rid = row.get("range_id")
                where = f"{p['id']}/{lid}/{rid}"
                fss = row.get("formula_sets") or allowed_formula_sets(p)
                displays = {shown(fs, lid, row) for fs in fss}
                if row.get("confidence") == "unsupported" and displays != {"fixed"}:
                    problems.append(f"{where}: no outside source, so it must be a fixed lever (display: fixed)")
                if "fixed" in displays:
                    vals = {str(row.get("min")), str(row.get("max"))} | {str(v) for v in (row.get("presets") or {}).values()}
                    if len(vals) != 1:
                        problems.append(f"{where}: a fixed lever needs min = max = every preset")
    return problems


__all__ = ["ProjectionError", "allowed_formula_sets", "compute", "display", "lint_formula_set",
           "lint_pattern_ranges", "lint_registry", "load_patterns", "load_projections", "months_range", "prepare", "project", "scenario_values"]
