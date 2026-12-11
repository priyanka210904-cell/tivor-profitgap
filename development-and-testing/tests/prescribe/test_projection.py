"""Prescribe P1-b: the projection evaluator, server twin (10-TIVOR-SOLUTIONS §5; CLAUDE.md §9.2 item 120).

One safe expression language (`+ - * / ( ) min max round`, registered names, allow-listed literals; no eval),
exact decimal arithmetic (registry/projections.yaml `arithmetic`: 34 significant digits, ROUND_HALF_EVEN per
operation, no intermediate rounding; `round()` and display rounding ROUND_HALF_UP), and `project()`, which reads
registry/projections.yaml and registry/solution_patterns.yaml and returns every item-120 output as a decimal string
plus a display string.

Chapter 10 tests covered here (the evaluator and projection maths parts): ST-01 to ST-15. The browser twin
(packages/js/projection) is checked against the same parity fixture by development-and-testing/tests/ui/projection.test.mjs (ST-05).

The parity fixture development-and-testing/tests/prescribe/fixtures/projection_parity.json is written by this file:
    PROJECTION_PARITY_WRITE=1 .venv/Scripts/python -m pytest development-and-testing/tests/prescribe/test_projection.py -k parity
Without the switch the test regenerates it in memory and fails if the file on disk is stale.

Synthetic data only. The ST-01 figures are the chapter's own made-up sample restaurant (§5.9).
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import random
from decimal import Decimal
from pathlib import Path

import pytest

from pg.prescribe import projection as pj
from pg.prescribe.projection_formulas import (
    ProjectionError,
    canon,
    evaluate,
    parse,
)

REPO = Path(__file__).resolve().parents[3]
FIXTURE = REPO / "development-and-testing" / "tests" / "prescribe" / "fixtures" / "projection_parity.json"

# --------------------------------------------------------------------------------------------------------------
# Sample restaurant of §5.9 (synthetic): pattern kitchen_cost_tracker, formula set fs_cost_cut_pct.
# --------------------------------------------------------------------------------------------------------------
KITCHEN_BASELINE = {
    "cost_year": {"value": "1647540", "tag": "D", "family": "money"},
    "problem_metric": {"value": "33.9", "tag": "D", "family": "pct"},
    "problem_cost_year": {"value": "131220", "tag": "D", "family": "money"},
}
KITCHEN_FACTS = {"work_hours_month": {"value": "90", "tag": "A"}}
KITCHEN_BUILD = {"cost_low": "24000", "cost_high": "36000", "running_monthly": "450", "weeks_low": 6, "weeks_high": 10}


def kitchen(scenario: str = "expected", **kw):
    args = dict(baseline=KITCHEN_BASELINE, levers=None, builder_estimate=KITCHEN_BUILD, facts=KITCHEN_FACTS,
                country="US", currency="USD")
    args.update(kw)
    return pj.project("kitchen_cost_tracker", scenario, **args)


def out(result: dict, oid: str) -> dict:
    return next(o for o in result["outputs"] if o["id"] == oid)


def ev(formula: str, b=None, l=None, o=None, build=None) -> str:
    return canon(evaluate(parse(formula), {"b": b or {}, "l": l or {}, "o": o or {}, "build": build or {}}))


def code_of(fn) -> str:
    with pytest.raises(ProjectionError) as exc:
        fn()
    return exc.value.code


# ==============================================================================================================
# ST-06, ST-07: the grammar refuses unsafe input; literals are an allow-list
# ==============================================================================================================
UNSAFE = [
    "eval(1)", "Function", "abs(1)", "1e3", "b.__proto__", "constructor.x", "x > 1", "b.x>1", "b.x==1",
    "b.x ? 1 : 2", "b['x']", "b.x.y", "B.x", "b.X", "q.x", "build", "b.", ".5", "1.", "(1", "1)", "1 2",
    "min(1)", "max(1,1,1,1,1,1,1,1,1)", "round()", "round(1,2,0)", "round(1,12)", "round(1,b.x)", "",
    "   ", "this.x", "globalThis", "__import__('os')", "b.x;1", "\"1\"", "1,2", "min()", "1+", "*1",
    "b.x**2", "b.x%2", "new Function('1')", "b.x // 2",
]


@pytest.mark.parametrize("formula", UNSAFE)
def test_st06_unsafe_input_refused(formula):
    assert code_of(lambda: parse(formula)) == "PARSE_ERROR"


def test_st06_length_and_depth_limits():
    ok = "1+" * 299 + "1"            # 599 characters
    assert len(ok) == 599 and ev(ok) == "300"
    assert code_of(lambda: parse("b.a+" * 150 + "1")) == "PARSE_ERROR"  # 601 characters
    assert ev("(" * 32 + "1" + ")" * 32) == "1"
    assert code_of(lambda: parse("(" * 33 + "1" + ")" * 33)) == "PARSE_ERROR"
    assert code_of(lambda: parse("-" * 33 + "1")) == "PARSE_ERROR"
    assert ev("min(" * 16 + "1" + ",2)" * 16) == "1"


@pytest.mark.parametrize("lit,ok", [("0.5", False), ("160", False), ("3", False), ("12", True), ("100", True),
                                    ("365", True), ("0", True), ("1", True), ("2", True), ("012", False),
                                    ("100.0", False)])
def test_st07_literal_allow_list(lit, ok):
    if ok:
        assert ev(f"b.x*{lit}", b={"x": Decimal("1")}) == canon(Decimal(lit))
    else:
        assert code_of(lambda: parse(f"b.x*{lit}")) == "PARSE_ERROR"


def test_typographic_signs_are_normalised():
    assert ev("b.a × 2 − b.b ÷ 2", b={"a": Decimal("5"), "b": Decimal("3")}) == "8.5"


def test_names_resolve_only_from_the_four_maps():
    assert code_of(lambda: ev("b.missing")) == "UNKNOWN_NAME"
    assert code_of(lambda: ev("l.effect", b={"effect": Decimal("1")})) == "UNKNOWN_NAME"
    assert code_of(lambda: ev("build.weeks_low", build={"weeks_low": Decimal("6")})) == "PARSE_ERROR"


def test_precedence_unary_and_functions():
    assert ev("1+2*12") == "25"
    assert ev("(1+2)*12") == "36"
    assert ev("-1-2") == "-3"
    assert ev("--2") == "2"
    assert ev("12/2/2") == "3"
    assert ev("100-12-1") == "87"
    assert ev("min(12,2,365)") == "2"
    assert ev("max(12,2,365,0,1,100,12,2)") == "365"
    assert ev("max(b.a,b.b)", b={"a": Decimal("-4.5"), "b": Decimal("-4.25")}) == "-4.25"


def test_round_is_half_up_and_only_where_asked():
    b = {"x": Decimal("2.345"), "y": Decimal("-2.345"), "z": Decimal("2.5"), "w": Decimal("-0.5")}
    assert ev("round(b.x,2)", b=b) == "2.35"
    assert ev("round(b.y,2)", b=b) == "-2.35"
    assert ev("round(b.z)", b=b) == "3"
    assert ev("round(b.w)", b=b) == "-1"
    assert ev("round(b.x,0)", b=b) == "2"
    assert ev("round(b.x,1)", b=b) == "2.3"


# ==============================================================================================================
# ST-03: exact decimals, 34 significant digits, ROUND_HALF_EVEN per operation
# ==============================================================================================================
def test_st03_exact_decimals():
    assert ev("b.a+b.b", b={"a": Decimal("0.1"), "b": Decimal("0.2")}) == "0.3"
    assert ev("1/365") == "0.002739726027397260273972602739726027"
    assert ev("2/12") == "0.1666666666666666666666666666666667"
    assert ev("b.a*b.b", b={"a": Decimal("1647540"), "b": Decimal("0.024")}) == "39540.96"
    big = Decimal("987654321098765432109876.54")
    assert ev("b.a*100/100", b={"a": big}) == "987654321098765432109876.54"


def test_st03_rounding_ties_at_34_digits_are_half_even():
    # 35-digit integers: the dropped digit is exactly 5, so the last kept digit decides.
    assert ev("b.a+0", b={"a": Decimal("12345678901234567890123456789012345")}) == \
        "12345678901234567890123456789012340"   # kept ...1234 (even): stays
    assert ev("b.a+0", b={"a": Decimal("12345678901234567890123456789012335")}) == \
        "12345678901234567890123456789012340"   # kept ...1233 (odd): rounds up
    assert ev("-b.a", b={"a": Decimal("12345678901234567890123456789012345")}) == \
        "-12345678901234567890123456789012340"
    # a bare input is exact (no operation, no rounding)
    assert ev("b.a", b={"a": Decimal("12345678901234567890123456789012345")}) == \
        "12345678901234567890123456789012345"


def test_division_by_zero():
    assert code_of(lambda: ev("1/0")) == "DIVISION_BY_ZERO"
    assert code_of(lambda: ev("0/0")) == "DIVISION_BY_ZERO"
    assert code_of(lambda: ev("b.a/(b.b-b.b)", b={"a": Decimal("5"), "b": Decimal("7.25")})) == "DIVISION_BY_ZERO"


def test_canonical_strings():
    assert canon(Decimal("-0.000")) == "0"
    assert canon(Decimal("1E+3")) == "1000"
    assert canon(Decimal("2.50")) == "2.5"
    assert canon(Decimal("-0.0010")) == "-0.001"


# ==============================================================================================================
# Safety of the source itself (02 §12.2): no eval, exec, compile, dynamic import; no float (N3)
# ==============================================================================================================
PY_MODULES = [REPO / "packages/py/pg/prescribe/projection.py", REPO / "packages/py/pg/prescribe/projection_formulas.py"]


@pytest.mark.parametrize("path", PY_MODULES, ids=lambda p: p.name)
def test_no_dynamic_code_and_no_float(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec", "compile", "__import__", "float", "getattr", "setattr"}
        if isinstance(node, ast.Constant):
            assert not isinstance(node.value, float), f"float literal in {path.name}:{node.lineno}"


# ==============================================================================================================
# ST-01: the worked example of §5.9, by hand
# ==============================================================================================================
def test_st01_worked_example_expected():
    r = kitchen("expected")
    assert r["levers"] == {"adoption": "80", "effect": "3", "hours_saved_share": "70", "months": "3"}
    p = out(r, "problem")
    assert (p["before"], p["before_display"], p["before_tag"]) == ("33.9", "33.9%", "D")
    assert (p["value"], p["display"], p["tag"]) == ("33.0864", "33.1%", "A")
    assert (out(r, "gain")["value"], out(r, "gain")["display"]) == ("39540.96", "$39,541")
    assert (out(r, "revenue")["value"], out(r, "revenue")["display"]) == ("0", "$0")
    assert (out(r, "hours")["value"], out(r, "hours")["display"]) == ("50.4", "50 hours")
    assert (out(r, "people")["value"], out(r, "people")["display"]) == ("0.315", "0.3 full-time people")
    assert out(r, "people")["note_key"] == "redeploy_or_reduce"
    assert r["fte_hours_month"] == "160"
    pb = out(r, "payback")
    assert (pb["value"], pb["display"], pb["state"]) == ("14.70268674343076468851490994980809", "14.7 months", "ok")
    assert pb["internal"] is True
    cw = out(r, "cost_of_waiting")
    assert (cw["value"], cw["display"], cw["tag"]) == ("131220", "$131,220", "D")
    c = r["curve"]
    assert c["internal"] is True and c["state"] == "ok"
    mid = {p["m"]: p["mid"] for p in c["points"]}
    assert [mid[m] for m in (0, 1, 2, 3)] == ["-30000"] * 4          # nothing gained during the build
    assert mid[4] == "-29351.64" and mid[5] == "-27604.92" and mid[6] == "-24759.84"
    assert mid[14] == "-1999.2" and mid[15] == "845.88"
    assert c["break_even"] == {"early": 13, "mid": 15, "late": 17}
    assert math.ceil(Decimal(pb["value"])) == c["break_even"]["mid"]


def test_st01_cautious_and_ambitious():
    c = kitchen("cautious")
    assert out(c, "payback")["display"] == "43.8 months"
    assert c["curve"]["break_even"]["mid"] is None
    a = kitchen("ambitious")
    assert out(a, "payback")["display"] == "7.7 months"
    assert a["curve"]["break_even"]["mid"] == 8


# ==============================================================================================================
# ST-04: rounding at display only, half up; true minus
# ==============================================================================================================
@pytest.mark.parametrize("value,fmt_id,currency,unit_word,expected", [
    ("0.25", "people1", "USD", None, "0.3 full-time people"),
    ("0.95", "people1", "USD", None, "1.0 full-time person"),
    ("1", "people1", "USD", None, "1.0 full-time person"),
    ("33.05", "pct1", "USD", None, "33.1%"),
    ("-0.04", "pct1", "USD", None, "0.0%"),
    ("-3.25", "pct1", "USD", None, "−3.3%"),
    ("0.5", "money", "USD", None, "$1"),
    ("-0.4", "money", "USD", None, "$0"),
    ("-1099", "money", "USD", None, "−$1,099"),
    ("936000", "money", "INR", None, "₹9,36,000"),
    ("1234567.5", "money", "USD", None, "$1,234,568"),
    ("1", "hours", "USD", None, "1 hour"),
    ("1.4", "hours", "USD", None, "1 hour"),
    ("1250.5", "hours", "INR", None, "1,251 hours"),
    ("50.4", "hours", "USD", None, "50 hours"),
    ("14.75", "months", "USD", None, "14.8 months"),
    ("1209.5", "number", "USD", "visits", "1,210 visits"),
    ("125000", "number", "INR", "hours", "1,25,000 hours"),
    ("52", "number", "USD", None, "52"),
])
def test_st04_display_rounding(value, fmt_id, currency, unit_word, expected):
    assert pj.display(value, fmt_id, currency=currency, unit_word=unit_word) == expected


# ==============================================================================================================
# ST-09: division by zero in payback; other outputs unaffected
# ==============================================================================================================
def test_st09_no_net_monthly_gain():
    build = dict(KITCHEN_BUILD, running_monthly="3295.08")      # g = 39540.96 / 12 = 3295.08 = r
    r = kitchen("expected", builder_estimate=build)
    pb = out(r, "payback")
    assert (pb["state"], pb["value"], pb["display"], pb["copy_key"]) == ("cannot_compute", None, None, "payback_none")
    assert out(r, "gain")["display"] == "$39,541" and out(r, "hours")["state"] == "ok"
    assert r["curve"]["break_even"]["mid"] is None


def test_running_cost_above_gain_is_payback_none():
    r = kitchen("expected", builder_estimate=dict(KITCHEN_BUILD, running_monthly="5000"))
    assert (out(r, "payback")["state"], out(r, "payback")["copy_key"]) == ("cannot_compute", "payback_none")


def test_payback_long_and_curve_replacement():
    r = kitchen("cautious", builder_estimate=dict(KITCHEN_BUILD, running_monthly="1200"))
    pb = out(r, "payback")
    assert pb["state"] == "ok" and Decimal(pb["value"]) > 120 and pb["copy_key"] == "payback_long"
    assert pb["display"] is None
    # tiny build: the formula lands before G+2, so the curve's break-even month is shown instead
    r = kitchen("ambitious", builder_estimate=dict(KITCHEN_BUILD, cost_low="100", cost_high="300"))
    pb = out(r, "payback")
    assert r["payback_from_curve"] is True
    assert pb["value"] == str(r["curve"]["break_even"]["mid"]) and pb["display"] == f"{pb['value']}.0 months"


# ==============================================================================================================
# ST-10: range clamps; ST-11 scenario presets; ST-12 months from the build check
# ==============================================================================================================
@pytest.mark.parametrize("levers", [{"effect": "0.5"}, {"effect": "6.5"}, {"effect": "2.25"}, {"adoption": "35"},
                                    {"adoption": "110"}, {"months": "1"}, {"months": "7"}, {"months": "2.5"},
                                    {"effect": "3e0"}, {"effect": " 3"}, {"effect": "-1"}])
def test_st10_out_of_range_refused(levers):
    assert code_of(lambda: kitchen("expected", levers=levers)) == "OUT_OF_RANGE"


def test_st10_unknown_lever_refused():
    assert code_of(lambda: kitchen("expected", levers={"magic": "1"})) == "UNKNOWN_NAME"


def test_st11_scenario_presets_and_own_view():
    for sc, want in {"cautious": {"effect": "1.5", "adoption": "60", "months": "4"},
                     "expected": {"effect": "3", "adoption": "80", "months": "3"},
                     "ambitious": {"effect": "5", "adoption": "100", "months": "2"}}.items():
        r = kitchen(sc)
        assert r["scenario"] == sc and all(r["levers"][k] == v for k, v in want.items())
    own = kitchen("expected", levers={"effect": "4.5"})
    assert own["scenario"] == "own_view" and own["levers"]["effect"] == "4.5" and own["levers"]["adoption"] == "80"
    assert code_of(lambda: kitchen("optimistic")) == "BAD_SCENARIO"


@pytest.mark.parametrize("weeks,slider,presets", [
    ((6, 10), ("2", "6"), {"cautious": "4", "expected": "3", "ambitious": "2"}),
    ((1, 2), ("1", "4"), {"cautious": "2", "expected": "1", "ambitious": "1"}),
    ((30, 50), ("7", "12"), {"cautious": "12", "expected": "12", "ambitious": "7"}),
    ((40, 60), ("10", "12"), {"cautious": "12", "expected": "12", "ambitious": "10"}),
])
def test_st12_months_from_the_build_check(weeks, slider, presets):
    rng = pj.months_range(*weeks)
    assert (rng["min"], rng["max"], rng["step"]) == (*slider, "1")
    assert rng["presets"] == presets


# ==============================================================================================================
# ST-13 percent units; ST-14 facts are code-bound
# ==============================================================================================================
def test_st13_ratio_metric_enters_as_percent():
    base = dict(KITCHEN_BASELINE, problem_metric={"value": "0.339", "tag": "D", "family": "pct", "ratio": True})
    p = out(kitchen("expected", baseline=base), "problem")
    assert (p["before"], p["before_display"]) == ("33.9", "33.9%")


def test_st14_facts_are_code_bound():
    base = dict(KITCHEN_BASELINE, work_hours_month={"value": "90", "tag": "A"})
    assert code_of(lambda: kitchen("expected", baseline=base)) == "FACT_NOT_BINDABLE"
    r = kitchen("expected", facts={})
    for oid in ("hours", "people"):
        o = out(r, oid)
        assert (o["state"], o["value"], o["copy_key"]) == ("not_available", None, "hours_unknown")
    assert out(r, "gain")["display"] == "$39,541" and out(r, "payback")["state"] == "ok"


def test_missing_required_metric_refused():
    base = {k: v for k, v in KITCHEN_BASELINE.items() if k != "cost_year"}
    assert code_of(lambda: kitchen("expected", baseline=base)) == "MISSING_INPUT"


def test_bad_input_string_refused():
    base = dict(KITCHEN_BASELINE, cost_year={"value": "1,647,540", "tag": "D", "family": "money"})
    assert code_of(lambda: kitchen("expected", baseline=base)) == "BAD_INPUT"
    base = dict(KITCHEN_BASELINE, cost_year={"value": "1.6e6", "tag": "D", "family": "money"})
    assert code_of(lambda: kitchen("expected", baseline=base)) == "BAD_INPUT"


# ==============================================================================================================
# Registry rules: unregistered pattern or formula set; ST-08 and ST-15 lint
# ==============================================================================================================
def test_unregistered_pattern_and_formula_set_refused():
    assert code_of(lambda: pj.project("no_such_pattern", "expected", baseline=KITCHEN_BASELINE)) == "UNKNOWN_PATTERN"
    assert code_of(lambda: kitchen("expected", formula_set_id="fs_made_up")) == "UNKNOWN_FORMULA_SET"
    assert code_of(lambda: kitchen("expected", formula_set_id="fs_cash_speed_days")) == "FORMULA_SET_NOT_IN_PATTERN"
    assert code_of(lambda: kitchen("expected", ranges={"effect": "r_coll_days_smb"})) == "RANGE_NOT_IN_PATTERN"


def test_registry_lint_is_clean():
    assert pj.lint_registry() == []


def test_owner_2b_an_unsupported_range_is_only_ever_a_fixed_lever():
    """Owner answers 2b and 2c (2026-11-27): a range with no outside source is shown only as a fixed lever, never a
    slider. Every pattern passes; a planted unsupported range on a slider is a lint problem."""
    assert pj.lint_pattern_ranges() == []
    patterns = json.loads(json.dumps(pj.load_patterns()))
    pcw = next(p for p in patterns["patterns"] if p["id"] == "price_cost_watch")
    row = next(r for r in pcw["levers"]["effect"] if isinstance(r, dict))
    row.pop("display", None)
    problems = pj.lint_pattern_ranges(patterns)
    assert any("price_cost_watch" in p and "r_margin_pts_own_gap" in p and "fixed" in p for p in problems), problems


def test_owner_2c_price_cost_watch_effect_is_fixed_at_its_cautious_value():
    """r_margin_pts_own_gap was a slider from 0.5 to 3 points with no outside source; it is now fixed, at its old
    Cautious value (the least optimistic), in every scenario."""
    spec = pj.prepare("price_cost_watch", baseline={"scope_sales": "1000000", "total_sales": "1000000",
                                                     "problem_metric": "0.25", "problem_cost_year": "10000"},
                      country="US", currency="USD")
    lv = spec["levers"]["effect"]
    assert lv["display"] == "fixed"
    assert lv["min"] == lv["max"] == "0.5" and set(lv["presets"].values()) == {"0.5"}


@pytest.mark.parametrize("formula,needle", [
    ("b.nope*2", "b.nope"),                 # b. not declared
    ("l.nope*2", "l.nope"),                 # l. not declared
    ("o.revenue+1", "o.revenue"),           # o. of a later output
    ("build.weeks_low", "PARSE_ERROR"),     # build. outside build_fields
    ("o.hours*2", "o.hours"),               # ST-15: freed hours never monetised
    ("b.cost_year*0.5", "PARSE_ERROR"),     # ST-07
])
def test_st08_st15_lint_catches_planted_errors(formula, needle):
    reg = pj.load_projections()
    fs = json.loads(json.dumps(reg["formula_sets"]["fs_cost_cut_pct"]))
    for o in fs["outputs"]:
        if o["id"] == "gain":
            o["formula"] = formula
    problems = pj.lint_formula_set("fs_planted", fs, reg)
    assert any(needle in p for p in problems), problems


# ==============================================================================================================
# Internal-only outputs and tags (C7 #2; §5.1)
# ==============================================================================================================
def test_tags_and_internal_flags():
    r = kitchen("expected")
    for o in r["outputs"]:
        if o["id"] == "cost_of_waiting":
            assert o["tag"] == "D"
        else:
            assert o["tag"] == "A", o["id"]
        assert o["internal"] is (o["id"] == "payback"), o["id"]
    assert r["curve"]["internal"] is True


def test_the_registry_itself_says_payback_is_internal():
    """Owner answer 3c (2026-11-27): the file says it too, not only the code (C7 #2). An output that needs the
    builder's estimate without `internal: true` is a lint problem, and the flag stays internal in the output."""
    reg = pj.load_projections()
    payback = next(o for o in reg["standard_tail"] if o["id"] == "payback")
    assert payback.get("internal") is True
    planted = json.loads(json.dumps(reg))
    for o in planted["standard_tail"]:
        if o["id"] == "payback":
            o.pop("internal", None)
    assert any("payback" in p and "internal" in p for p in pj.lint_registry(planted))


def test_waits_for_estimate_without_a_builder_answer():
    r = kitchen("expected", builder_estimate=None)
    assert "months" not in r["levers"]
    pb = out(r, "payback")
    assert (pb["state"], pb["copy_key"], pb["value"]) == ("waits_for_estimate", "waiting_estimate", None)
    assert r["curve"]["state"] == "waits_for_estimate" and r["curve"]["points"] == []
    assert out(r, "gain")["display"] == "$39,541"


def test_india_basis_200_hours_and_lakh_grouping():
    r = kitchen("expected", country="IN", currency="INR")
    assert r["fte_hours_month"] == "200"
    assert out(r, "people")["value"] == "0.252" and out(r, "people")["display"] == "0.3 full-time people"
    assert out(r, "gain")["display"] == "₹39,541" and out(r, "cost_of_waiting")["display"] == "₹1,31,220"
    assert code_of(lambda: kitchen("expected", country="FR")) == "BAD_INPUT"


# ==============================================================================================================
# ST-02: payback agrees with the curve, every registered (pattern, formula set) at three scenarios
# ==============================================================================================================
SYN = {  # synthetic baseline values, scope units (percent inputs already in percent units)
    "cost_year": "1200000", "problem_metric": "31.5", "cap_year": "20000", "units": "18000",
    "scope_sales": "2500000", "total_sales": "4000000", "sales_year": "3600000", "days_metric": "52",
    "rate_on_cash": "9.5", "loss_year": "42000", "days_avoidable": "12", "balance": "640000", "qty_year": "8500",
    "loss_pct": "3.2", "price_per_unit": "410", "good_hours_year": "21000", "oee_pct": "58.4",
    "backlog_hours": "900", "margin_per_hour": "85", "rev_per_hour": "240", "overtime_hours_year": "1500",
    "overtime_rate": "42", "booked_year": "26000", "noshow_pct": "11.5", "rev_per_visit": "145",
    "margin_per_visit": "60", "channel_revenue": "2900000", "costly_share_pct": "48", "costly_fee_pct": "17",
    "cheap_fee_pct": "4", "revenue_base": "3100000", "unit_metric": "118.4", "cost_to_sell_pct": "12",
    "gap_year": "150000", "total_km": "1800000", "empty_pct": "27", "rev_per_loaded_km": "1.85",
    "making_cost_year": "950000", "efficiency_pct": "46.5", "lost_revenue_year": "380000",
    "gross_margin_pct": "62", "start_revenue": "5200000", "retention_pct": "84.5", "base_year": "1700000",
    "problem_cost_year": "96000",
}
SYN_FACTS = {"work_hours_month": "120", "allowance_pct": "1.5"}
SYN_MONEY_PROBLEM = {"fs_margin_points_loss": "64000", "fs_leak_recovery_pct": "-25000"}
SYN_BUILD = {"cost_low": "18000", "cost_high": "30000", "running_monthly": "350", "weeks_low": 6, "weeks_high": 10}


def synthetic_inputs(fs_id: str) -> tuple[dict, dict]:
    reg = pj.load_projections()
    fs = reg["formula_sets"][fs_id]
    baseline, facts = {}, {}
    for inp in fs["inputs"] + [{"id": "problem_cost_year", "class": "metric", "unit": "money"}]:
        iid, unit = inp["id"], inp.get("unit")
        if inp.get("class") == "fact":
            facts[iid] = {"value": SYN_FACTS[iid], "tag": "A"}
            continue
        value = SYN_MONEY_PROBLEM.get(fs_id, SYN[iid]) if iid == "problem_metric" and unit == "money" else SYN[iid]
        family = {"money": "money", "pct": "pct", "days": "days", "count": "count", "hours": "count"}.get(unit, "pct")
        baseline[iid] = {"value": value, "tag": "D", "family": family}
    facts["work_hours_month"] = {"value": SYN_FACTS["work_hours_month"], "tag": "A"}
    return baseline, facts


def registered_pairs() -> list[tuple[str, str]]:
    pats = pj.load_patterns()["patterns"]
    pairs = []
    for p in pats:
        for fs in pj.allowed_formula_sets(p):
            pairs.append((p["id"], fs))
    return pairs


def test_every_formula_set_is_reachable():
    sets = {fs for _, fs in registered_pairs()}
    assert sets == set(pj.load_projections()["formula_sets"]), set(pj.load_projections()["formula_sets"]) - sets


@pytest.mark.parametrize("pattern_id,fs_id", registered_pairs())
def test_st02_payback_agrees_with_the_curve(pattern_id, fs_id):
    baseline, facts = synthetic_inputs(fs_id)
    for sc in ("cautious", "expected", "ambitious"):
        r = pj.project(pattern_id, sc, baseline=baseline, levers=None, builder_estimate=SYN_BUILD, facts=facts,
                       country="US", currency="USD", formula_set_id=fs_id)
        pb, be = out(r, "payback"), r["curve"]["break_even"]["mid"]
        golive = int(r["levers"]["months"])
        if pb["state"] == "ok" and be is not None:
            assert math.ceil(Decimal(pb["value"])) == be, (sc, pb["value"], be)
        if pb["state"] == "ok" and not r["payback_from_curve"]:
            assert Decimal(pb["value"]) >= golive + 2
        for p in r["curve"]["points"][1:golive + 1]:      # nothing gained before go-live
            assert p["mid"] == r["curve"]["points"][0]["mid"]


# ==============================================================================================================
# ST-05: the parity fixture shared with the browser twin
# ==============================================================================================================
def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(obj) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def grid(rng: dict, n: int = 5) -> list[str]:
    lo, hi, step = Decimal(rng["min"]), Decimal(rng["max"]), Decimal(rng["step"])
    steps = int((hi - lo) / step)
    picks = sorted({round(i * steps / (n - 1)) for i in range(n)}) if steps else [0]
    return [canon(lo + step * k) for k in picks]


def arith_cases() -> list[dict]:
    rnd = random.Random(20261022)

    def num() -> str:
        digits = rnd.choice([1, 2, 3, 6, 12, 20, 34, 36])
        s = str(rnd.randrange(0, 10 ** digits))
        point = rnd.randrange(0, len(s) + 1)
        s = (s[:point] or "0") + ("." + s[point:] if point < len(s) else "")
        return ("-" if rnd.random() < 0.3 else "") + s

    cases = []
    for formula in ["b.a+b.b", "b.a-b.b", "b.a*b.b", "b.a/b.b", "-b.a", "min(b.a,b.b)", "max(b.a,b.b)",
                    "round(b.a,2)", "round(b.a)", "(b.a+b.b)*b.a/(b.b-12)"]:
        for _ in range(40):
            scope = {"a": num(), "b": num()}
            cases.append({"formula": formula, "b": scope})
    cases += [
        {"formula": "b.a+0", "b": {"a": "12345678901234567890123456789012345"}},
        {"formula": "b.a+0", "b": {"a": "12345678901234567890123456789012335"}},
        {"formula": "b.a*b.b", "b": {"a": "0.5", "b": "0.5"}},
        {"formula": "1/365", "b": {}}, {"formula": "2/12", "b": {}}, {"formula": "100/12", "b": {}},
        {"formula": "b.a/b.b", "b": {"a": "1", "b": "0"}}, {"formula": "b.a/b.b", "b": {"a": "0", "b": "0"}},
        {"formula": "b.a/b.b", "b": {"a": "-0", "b": "7"}},
        {"formula": "round(b.a,2)", "b": {"a": "-2.345"}}, {"formula": "round(b.a)", "b": {"a": "-0.5"}},
        {"formula": "b.a * 100 / 100", "b": {"a": "987654321098765432109876543210.987654321"}},
        {"formula": "b.missing", "b": {}},
    ]
    for c in cases:
        try:
            v = evaluate(parse(c["formula"]), {"b": {k: Decimal(x) for k, x in c["b"].items()}, "l": {}, "o": {},
                                               "build": {}})
            c["expected"] = {"value": canon(v)}
        except ProjectionError as e:
            c["expected"] = {"error": e.code}
    return cases


def format_cases() -> list[dict]:
    values = ["0", "0.5", "-0.5", "0.05", "-0.04", "1", "1.0", "1.04", "1.05", "0.95", "0.25", "33.05", "33.0864",
              "-1099", "-1099.5", "936000", "1234567.5", "99999.95", "120.04", "120.05", "-3.25", "1209.5",
              "12345678901234567890.5", "0.00000000001"]
    cases = []
    for v in values:
        for f, unit_word in [("money", None), ("pct1", None), ("hours", None), ("people1", None), ("months", None),
                             ("number", None), ("number", "visits"), ("number", "days")]:
            for cur in ("USD", "INR"):
                cases.append({"value": v, "format": f, "currency": cur, "unit_word": unit_word,
                              "expected": pj.display(v, f, currency=cur, unit_word=unit_word)})
    return cases


def projection_cases() -> tuple[dict, list[dict]]:
    specs, cases = {}, []

    def add(key, spec, lever_sets, full=True):
        specs.setdefault(key, spec)
        for name, lv in lever_sets:
            res = pj.compute(spec, lv)
            entry = {"spec": key, "name": name, "levers": lv}
            if full:
                entry["expected"] = res
            else:
                entry["expected_sha256"] = sha(res)
            cases.append(entry)

    for pattern_id, fs_id in registered_pairs():
        baseline, facts = synthetic_inputs(fs_id)
        spec = pj.prepare(pattern_id, baseline=baseline, builder_estimate=SYN_BUILD, facts=facts, country="US",
                          currency="USD", formula_set_id=fs_id)
        key = f"{pattern_id}/{fs_id}"
        presets = [(sc, pj.scenario_values(spec, sc)) for sc in ("cautious", "expected", "ambitious")]
        add(key, spec, presets)
        sliders = [k for k, v in spec["levers"].items() if v["display"] == "slider" and k != "months"]
        a, b = sliders[0], sliders[1] if len(sliders) > 1 else "months"
        grid_sets = []
        for va in grid(spec["levers"][a]):
            for vb in grid(spec["levers"][b]):
                lv = dict(pj.scenario_values(spec, "expected"), **{a: va, b: vb})
                grid_sets.append((f"grid {a}={va} {b}={vb}", lv))
        add(key, spec, grid_sets, full=False)

    # edge cases on the sample restaurant
    def kspec(**kw):
        args = dict(baseline=KITCHEN_BASELINE, builder_estimate=KITCHEN_BUILD, facts=KITCHEN_FACTS, country="US",
                    currency="USD")
        args.update(kw)
        return pj.prepare("kitchen_cost_tracker", **args)

    exp = lambda s: [("expected", pj.scenario_values(s, "expected"))]  # noqa: E731
    s = kspec(); add("edge/kitchen", s, [(sc, pj.scenario_values(s, sc)) for sc in ("cautious", "expected", "ambitious")]
                     + [("own view", dict(pj.scenario_values(s, "expected"), effect="6", adoption="40", months="6"))])
    s = kspec(builder_estimate=dict(KITCHEN_BUILD, running_monthly="3295.08")); add("edge/g_equals_r", s, exp(s))
    s = kspec(builder_estimate=dict(KITCHEN_BUILD, running_monthly="1200")); add("edge/payback_long", s,
                                                                                [("cautious", pj.scenario_values(s, "cautious"))])
    s = kspec(builder_estimate=dict(KITCHEN_BUILD, cost_low="100", cost_high="300")); add("edge/tiny_build", s,
                                                                                         [("ambitious", pj.scenario_values(s, "ambitious"))])
    s = kspec(builder_estimate=None); add("edge/no_builder", s, exp(s))
    s = kspec(facts={}); add("edge/no_hours", s, exp(s))
    s = kspec(country="IN", currency="INR"); add("edge/india", s, exp(s))
    s = kspec(baseline=dict(KITCHEN_BASELINE, cost_year={"value": "987654321098765432109876.54", "tag": "D",
                                                          "family": "money"})); add("edge/large", s, exp(s))
    s = kspec(baseline=dict(KITCHEN_BASELINE, cost_year={"value": "0", "tag": "D", "family": "money"}))
    add("edge/zero_cost", s, exp(s))
    s = kspec(baseline=dict(KITCHEN_BASELINE, problem_metric={"value": "-12.25", "tag": "D", "family": "pct"}))
    add("edge/negative_metric", s, exp(s))
    baseline, facts = synthetic_inputs("fs_cost_cut_pct_share")
    baseline["units"] = {"value": "0", "tag": "D", "family": "count"}
    s = pj.prepare(_pattern_for("fs_cost_cut_pct_share"), baseline=baseline,
                   builder_estimate=SYN_BUILD, facts=facts, country="US", currency="USD",
                   formula_set_id="fs_cost_cut_pct_share")
    add("edge/division_by_zero_units", s, exp(s))
    return specs, cases


def _pattern_for(fs_id: str) -> str:
    return next(p for p, f in registered_pairs() if f == fs_id)


def refused_levers() -> list[dict]:
    s = pj.prepare("kitchen_cost_tracker", baseline=KITCHEN_BASELINE, builder_estimate=KITCHEN_BUILD,
                   facts=KITCHEN_FACTS, country="US", currency="USD")
    base = pj.scenario_values(s, "expected")
    out_cases = []
    for bad in [{"effect": "0.5"}, {"effect": "6.5"}, {"effect": "2.25"}, {"adoption": "110"}, {"months": "7"},
                {"effect": "3e0"}, {"effect": "+3"}, {"magic": "1"}]:
        lv = dict(base, **bad)
        try:
            pj.compute(s, lv)
            code = None
        except ProjectionError as e:
            code = e.code
        out_cases.append({"levers": lv, "error": code})
    missing = dict(base)
    missing.pop("adoption")
    try:
        pj.compute(s, missing)
        code = None
    except ProjectionError as e:
        code = e.code
    out_cases.append({"levers": missing, "error": code})
    return [{"spec": s, "cases": out_cases}]


def build_fixture() -> dict:
    specs, cases = projection_cases()
    return {
        "about": "Parity fixture for the projection evaluator (10-TIVOR-SOLUTIONS §5.3, ST-05). Written by "
                 "development-and-testing/tests/prescribe/test_projection.py with PROJECTION_PARITY_WRITE=1; checked against the browser "
                 "twin by development-and-testing/tests/ui/projection.test.mjs. Synthetic data only.",
        "parse_errors": [{"formula": f, "error": "PARSE_ERROR"} for f in UNSAFE]
                        + [{"formula": "(" * 33 + "1" + ")" * 33, "error": "PARSE_ERROR"},
                           {"formula": "b.a+" * 150 + "1", "error": "PARSE_ERROR"}],
        "arith": arith_cases(),
        "formats": format_cases(),
        "refused": refused_levers(),
        "specs": specs,
        "cases": cases,
    }


def test_parity_fixture_is_current():
    fixture = build_fixture()
    text = json.dumps(fixture, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if os.environ.get("PROJECTION_PARITY_WRITE") == "1":
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(text, encoding="utf-8", newline="\n")
    assert FIXTURE.exists(), "run once with PROJECTION_PARITY_WRITE=1 to write the fixture"
    assert FIXTURE.read_text(encoding="utf-8") == text, "fixture is stale: rerun with PROJECTION_PARITY_WRITE=1"
    # every refused lever in the fixture is refused for the right reason
    codes = [c["error"] for c in fixture["refused"][0]["cases"]]
    assert codes == ["OUT_OF_RANGE"] * 7 + ["UNKNOWN_NAME", "MISSING_LEVER"]
