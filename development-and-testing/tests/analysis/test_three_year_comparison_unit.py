"""Task 3, three-year comparison: period mapping, change calculations, comparability and warnings, with no
database. Expected values come from exact Fractions, independent of the module's Decimal code. Synthetic only.
"""

from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest

from pg.analysis import financial_metrics as fm
from pg.analysis import three_year_comparison as t3
from pg.core.format import fmt
from tests.analysis.model_builder import proven
from tests.analysis.test_financial_metrics_qa import oracle_ratio

INR = fm.ClientForm("IN", 4, True)
USD = fm.ClientForm("US", 1, True)
MODEL = {"revenue_invoiced": {"display_name": "Sales invoiced", "type": "money"}}
IN_FILES = [(date(2022, 4, 1), date(2025, 3, 31))]           # FY22-23 .. FY24-25 fully covered
US_FILES = [(date(2021, 1, 1), date(2023, 12, 31))]


def doc(revenue: dict[str, str], periods=None, currency="INR") -> dict:
    return {"currency": currency, "periods": list(periods or revenue),
            "metrics": [proven("revenue_invoiced", p, v) for p, v in revenue.items()]}


def t2(metric_id, period, value, unit="pct", status="calculated", reason="OK", version="v@1", currency=None):
    return {"id": f"r-{metric_id}-{period}", "metric_id": metric_id, "display_name": metric_id, "period": period,
            "unit": unit, "currency": currency, "value_text": value if status == "calculated" else None,
            "calculation_status": status, "reason_code": reason, "formula_version": version}


def build(d, form=INR, rows=(), files=IN_FILES, model=MODEL):
    return t3.build_comparison(d, form, list(rows), model, files)


def row(c, metric_id, period):
    return next(r for r in c.rows if r.metric_id == metric_id and r.current_period == period)


def codes(c):
    return [w.code for w in c.warnings]


# --- A. change calculations ---------------------------------------------------------------------------------

REV = {"FY22-23": "1000000.000000", "FY23-24": "1200000.000000", "FY24-25": "1200000.000000"}


def test_positive_absolute_and_percentage_change():
    c = build(doc(REV))
    r = row(c, "revenue_invoiced", "FY23-24")
    assert (r.status, r.comparison_type, r.previous_period) == ("calculated", "change", "FY22-23")
    assert Fraction(r.absolute_change) == Fraction("1200000") - Fraction("1000000")
    assert r.pct_change == oracle_ratio("200000.000000", "1000000.000000") == "0.2000000000"
    assert r.display["pct_change"] == "+20.0%" and r.display["absolute_change"] == "+₹2,00,000.00"
    assert r.points_change is None                                  # money is never given a points movement


def test_zero_change_is_a_real_zero_not_a_missing_value():
    r = row(build(doc(REV)), "revenue_invoiced", "FY24-25")
    assert (r.absolute_change, r.pct_change, r.display["pct_change"]) == ("0.000000", "0.0000000000", "0.0%")


def test_negative_change():
    d = doc({"FY22-23": "1000000.000000", "FY23-24": "800000.000000", "FY24-25": "800000.000000"})
    r = row(build(d), "revenue_invoiced", "FY23-24")
    assert Fraction(r.absolute_change) == Fraction(-200000)
    assert r.pct_change == oracle_ratio("-200000.000000", "1000000.000000") == "-0.2000000000"
    assert r.display["pct_change"] == "−20.0%" and r.display["absolute_change"].startswith("−")


@pytest.mark.parametrize("metric_id", ["gross_margin_pct", "ebitda_margin_pct", "pat_margin_pct", "revenue_growth_pct"])
def test_margin_movement_is_in_percentage_points(metric_id):
    rows = [t2(metric_id, "FY22-23", "0.4000000000"), t2(metric_id, "FY23-24", "0.3500000000"),
            t2(metric_id, "FY24-25", "0.3500000000")]
    c = build(doc(REV), rows=rows)
    r = row(c, metric_id, "FY23-24")
    assert (r.comparison_type, r.pct_change, r.absolute_change) == ("points", None, None)
    assert Fraction(r.points_change) == Fraction("0.35") - Fraction("0.40") == Fraction(-5, 100)
    assert r.display["points_change"] == "−5.0 pts vs FY22-23"            # not "−5%" and not ×100 twice
    assert row(c, metric_id, "FY24-25").display["points_change"] == "0.0 pts vs FY23-24"


def test_zero_previous_value_gives_no_percentage_but_keeps_the_absolute_change():
    r = row(build(doc({**REV, "FY22-23": "0.000000"})), "revenue_invoiced", "FY23-24")
    assert (r.status, r.reason_code, r.pct_change) == ("calculated", "BASE_ZERO", None)
    assert Fraction(r.absolute_change) == Fraction(1200000) and r.display["pct_change"] is None
    assert [w.code for w in r.warnings] == ["BASE_ZERO"]


def test_negative_previous_value_gives_no_percentage():
    r = row(build(doc({**REV, "FY22-23": "-50000.000000"})), "revenue_invoiced", "FY23-24")
    assert (r.reason_code, r.pct_change) == ("BASE_NEGATIVE", None)
    assert Fraction(r.absolute_change) == Fraction(1250000)


def test_zero_current_value_is_compared():
    r = row(build(doc({**REV, "FY23-24": "0.000000"})), "revenue_invoiced", "FY23-24")
    assert r.pct_change == "-1.0000000000" and r.display["pct_change"] == "−100.0%"


@pytest.mark.parametrize("prev,cur", [("300000.000000", "1000000.000001"), ("32.000000", "32.000001"),
                                      ("98765432109876.543210", "123456789012345.678901")])
def test_precision_against_the_oracle(prev, cur):
    r = row(build(doc({"FY22-23": prev, "FY23-24": cur, "FY24-25": cur})), "revenue_invoiced", "FY23-24")
    assert Fraction(r.absolute_change) == Fraction(cur) - Fraction(prev)
    assert r.pct_change == oracle_ratio(f"{Decimal(cur) - Decimal(prev):f}", prev)


def test_ratio_metric_gets_a_difference_only():
    rows = [t2("interest_cover", "FY22-23", "2.5000000000", unit="ratio"),
            t2("interest_cover", "FY23-24", "1.7500000000", unit="ratio")]
    r = row(build(doc(REV), rows=rows), "interest_cover", "FY23-24")
    assert (r.comparison_type, r.absolute_change, r.pct_change, r.points_change) == (
        "difference", "-0.7500000000", None, None)


# --- missing values never become zero --------------------------------------------------------------------------

def test_missing_current_value_from_task2():
    rows = [t2("gross_margin_pct", "FY22-23", "0.4000000000"),
            t2("gross_margin_pct", "FY23-24", None, status="unavailable", reason="METRIC_NOT_DEFINED")]
    r = row(build(doc(REV), rows=rows), "gross_margin_pct", "FY23-24")
    assert (r.status, r.reason_code, r.points_change, r.display) == ("missing", "MISSING_VALUE", None, {})
    assert "METRIC_NOT_DEFINED" in r.warnings[0].condition


def test_missing_previous_value_when_the_year_exists():
    d = doc(REV)
    d["metrics"] = [m for m in d["metrics"] if m["period"] != "FY22-23"]
    r = row(build(d), "revenue_invoiced", "FY23-24")
    assert (r.status, r.reason_code, r.absolute_change) == ("missing", "MISSING_VALUE", None)


def test_first_year_has_no_comparison():
    r = row(build(doc(REV)), "revenue_invoiced", "FY22-23")
    assert (r.status, r.reason_code, r.previous_period) == ("not_applicable", "NO_PREVIOUS_PERIOD", "FY21-22")


# --- B. period mapping ----------------------------------------------------------------------------------------

def test_chronological_order_where_text_sorting_is_wrong():
    revenue = {"FY00-01": "2.000000", "FY99-00": "1.000000", "FY01-02": "3.000000"}
    files = [(date(1999, 4, 1), date(2002, 3, 31))]
    c = build(doc(revenue), files=files)
    assert [p.period for p in c.periods] == ["FY99-00", "FY00-01", "FY01-02"]      # sorted() would give FY00-01 first
    assert row(c, "revenue_invoiced", "FY00-01").previous_period == "FY99-00"
    assert c.three_year_complete


def test_us_off_cycle_year_order_and_previous_year():
    usd = fm.ClientForm("US", 7, True)
    revenue = {"FY2024": "10.000000", "FY2023": "8.000000"}
    c = build(doc(revenue, currency="USD"), form=usd, files=[(date(2022, 7, 1), date(2024, 6, 30))])
    assert [(p.period, p.start) for p in c.periods] == [("FY2023", date(2022, 7, 1)), ("FY2024", date(2023, 7, 1))]
    assert row(c, "revenue_invoiced", "FY2024").pct_change == "0.2500000000"


def test_three_consecutive_complete_years_is_a_complete_three_year_comparison():
    c = build(doc(REV))
    assert c.three_year_complete and "INSUFFICIENT_HISTORY" not in codes(c)


def test_two_years_is_supported_but_labelled_insufficient():
    c = build(doc({"FY23-24": "1.000000", "FY24-25": "2.000000"}), files=[(date(2023, 4, 1), date(2025, 3, 31))])
    assert not c.three_year_complete and "INSUFFICIENT_HISTORY" in codes(c)
    assert row(c, "revenue_invoiced", "FY24-25").status == "calculated"


def test_more_than_three_years():
    revenue = {f"FY{y % 100:02d}-{(y + 1) % 100:02d}": f"{y - 2010}.000000" for y in range(2020, 2025)}
    c = build(doc(revenue), files=[(date(2020, 4, 1), date(2025, 3, 31))])
    assert len([r for r in c.rows if r.status == "calculated"]) == 4 and c.three_year_complete


def test_missing_year_in_the_middle_is_named_and_not_bridged():
    revenue = {"FY22-23": "1.000000", "FY24-25": "2.000000"}
    c = build(doc(revenue), files=IN_FILES)
    missing = next(w for w in c.warnings if w.code == "MISSING_EXPECTED_PERIOD")
    assert missing.periods == ("FY23-24",)
    r = row(c, "revenue_invoiced", "FY24-25")
    assert (r.status, r.reason_code, r.previous_period) == ("missing", "PREVIOUS_PERIOD_MISSING", "FY23-24")
    assert r.absolute_change is None                            # FY22-23 is never presented as the previous year


def test_duplicate_and_invalid_period_ids():
    d = doc(REV, periods=["FY22-23", "FY23-24", "FY23-24", "FY2025", "FY24-25"])
    c = build(d)
    assert "DUPLICATE_PERIOD" in codes(c) and "PERIOD_ID_INVALID" in codes(c)
    assert [p.period for p in c.periods] == ["FY22-23", "FY23-24", "FY24-25"]


def test_quarter_is_partial_and_never_compared_with_a_year():
    d = doc({**REV, "FY25-26Q1": "300000.000000"})
    c = build(d, files=[(date(2022, 4, 1), date(2025, 6, 30))])
    assert next(p for p in c.periods if p.period == "FY25-26Q1").completeness == "partial"
    assert "PARTIAL_PERIOD" in codes(c)
    assert all(r.current_period != "FY25-26Q1" for r in c.rows)


def test_partly_covered_year_is_partial_and_blocks_its_comparisons():
    c = build(doc(REV), files=[(date(2022, 4, 1), date(2024, 9, 30))])        # FY24-25 covered to September only
    p = next(p for p in c.periods if p.period == "FY24-25")
    assert p.completeness == "partial" and "2024-04-01 to 2024-09-30" in p.completeness_basis
    r = row(c, "revenue_invoiced", "FY24-25")
    assert (r.status, r.reason_code, r.absolute_change, r.pct_change) == ("not_applicable", "PARTIAL_PERIOD", None, None)
    assert not c.three_year_complete


def test_completeness_is_unknown_without_file_dates():
    c = build(doc(REV), files=[(date(2022, 4, 1), None)])
    assert {p.completeness for p in c.periods} == {"unknown"} and not c.three_year_complete
    r = row(c, "revenue_invoiced", "FY23-24")
    assert r.status == "calculated" and "COMPLETENESS_UNKNOWN" in [w.code for w in r.warnings]


# --- C. comparability -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change,code", [
    (dict(unit="ratio"), "INCOMPATIBLE_UNITS"),
    (dict(currency="USD"), "CURRENCY_MISMATCH"),
    (dict(version="v@2"), "FORMULA_VERSION_MISMATCH"),
])
def test_incomparable_values_are_blocked(change, code):
    prev = t2("m", "FY22-23", "0.4000000000")
    cur = t2("m", "FY23-24", "0.3500000000", **{**dict(unit="pct", version="v@1", currency=None), **change})
    r = row(build(doc(REV), rows=[prev, cur]), "m", "FY23-24")
    assert (r.status, r.reason_code, r.points_change, r.absolute_change) == ("invalid", code, None, None)


def test_gate_period_findings_are_passed_on():
    checks = [{"check_id": "P05", "status": "review", "reason_code": "COVERAGE_GAP", "explanation": "gap"},
              {"check_id": "P04", "status": "pass", "reason_code": "OK", "explanation": "ok"}]
    c = t3.build_comparison(doc(REV), INR, [], MODEL, IN_FILES, checks)
    assert "GATE_COVERAGE_GAP" in codes(c) and "GATE_OK" not in codes(c)


# --- D. warnings are complete, E. determinism and no mutation ---------------------------------------------------

def test_every_warning_names_its_subject_effect_and_remedy():
    d = doc({"FY22-23": "0.000000", "FY24-25": "2.000000", "FY25-26Q1": "1.000000"})
    c = build(d, files=[(date(2022, 4, 1), date(2025, 6, 30))])
    all_warnings = list(c.warnings) + [w for r in c.rows for w in r.warnings]
    assert all_warnings
    for w in all_warnings:
        assert w.condition and w.why and w.needed and w.effect in ("blocked", "limited", "allowed_with_caveat", "info")
        assert w.periods or w.metric_id
    out = c.to_dict()
    assert out["warnings"] and out["schema"] == "period_comparison.v1" and out["rule_version"] == "three_year_comparison@1"


def test_identical_inputs_give_identical_results_and_inputs_are_not_changed():
    d = doc(REV)
    rows = [t2("gross_margin_pct", "FY22-23", "0.4000000000"), t2("gross_margin_pct", "FY23-24", "0.3500000000")]
    before_d, before_rows = copy.deepcopy(d), copy.deepcopy(rows)
    a, b = build(d, rows=rows), build(copy.deepcopy(d), rows=copy.deepcopy(rows))
    assert a == b and a.result_sha256() == b.result_sha256()
    assert d == before_d and rows == before_rows


def test_lineage_points_back_to_the_sources():
    c = build(doc(REV), rows=[t2("gross_margin_pct", "FY22-23", "0.4"), t2("gross_margin_pct", "FY23-24", "0.3")])
    r = row(c, "revenue_invoiced", "FY23-24")
    assert r.current_source.endswith("#revenue_invoiced@FY23-24") and r.previous_lineage["locators_ref"]
    assert row(c, "gross_margin_pct", "FY23-24").current_source == "metric_results:r-gross_margin_pct-FY23-24"


# --- Phase 3 additions: worked examples, one period, input order ----------------------------------------------

def test_worked_example_revenue_100_to_120():
    d = doc({"FY22-23": "100.000000", "FY23-24": "120.000000", "FY24-25": "120.000000"})
    r = row(build(d), "revenue_invoiced", "FY23-24")
    assert (r.absolute_change, r.pct_change) == ("20.000000", "0.2000000000")          # +20 and +20 %
    assert (r.display["absolute_change"], r.display["pct_change"]) == ("+₹20.00", "+20.0%")


def test_worked_example_margin_15_to_12_percent():
    rows = [t2("gross_margin_pct", "FY22-23", "0.1500000000"), t2("gross_margin_pct", "FY23-24", "0.1200000000")]
    r = row(build(doc(REV), rows=rows), "gross_margin_pct", "FY23-24")
    assert r.points_change == "-0.0300000000"                                             # −3 percentage points
    assert r.display["points_change"] == "−3.0 pts vs FY22-23" and r.pct_change is None


def test_only_one_period():
    c = build(doc({"FY24-25": "5.000000"}), files=[(date(2024, 4, 1), date(2025, 3, 31))])
    (r,) = c.rows
    assert (r.status, r.reason_code) == ("not_applicable", "NO_PREVIOUS_PERIOD")
    assert not c.three_year_complete and "INSUFFICIENT_HISTORY" in codes(c)


def test_input_order_does_not_change_the_result():
    rows = [t2("gross_margin_pct", p, v) for p, v in
            (("FY22-23", "0.4000000000"), ("FY23-24", "0.3500000000"), ("FY24-25", "0.3000000000"))]
    forward = build(doc(REV), rows=rows)
    d = doc(REV)
    d["periods"].reverse()
    d["metrics"].reverse()
    backward = build(d, rows=list(reversed(rows)))
    assert backward.result_sha256() == forward.result_sha256()
    assert [p.period for p in backward.periods] == ["FY22-23", "FY23-24", "FY24-25"]


def test_a_year_missing_from_the_task2_run_is_a_visible_missing_row():
    """Audit gap: a Task 2 run with no row for a declared year must not be dropped silently."""
    rows = [t2("gross_margin_pct", "FY22-23", "0.4000000000"), t2("gross_margin_pct", "FY23-24", "0.3500000000")]
    c = build(doc(REV), rows=rows)                                       # the model declares FY24-25 too
    r = row(c, "gross_margin_pct", "FY24-25")
    assert (r.status, r.reason_code, r.current_value, r.points_change, r.display) == (
        "missing", "NOT_IN_TASK2_RUN", None, None, {})
    assert (r.previous_period, r.previous_value, r.unit, r.comparison_type) == ("FY23-24", "0.3500000000", "pct", "points")
    (w,) = r.warnings
    assert (w.code, w.metric_id, w.periods, w.effect) == ("MISSING_VALUE", "gross_margin_pct", ("FY24-25",), "blocked")
    assert row(c, "gross_margin_pct", "FY23-24").status == "calculated"     # the other years are unaffected


@pytest.mark.parametrize("change,reason", [
    (lambda m: m.update(value="1200000.5"), "INPUT_INVALID"),              # wrong scale (money must have 6 places)
    (lambda m: m.update(value="1,200,000.000000"), "INPUT_INVALID"),       # not an exact decimal string
    (lambda m: m.update(type="pct", value="0.5000000000"), "INPUT_INVALID"),   # wrong unit for the metric
    (lambda m: m.update(status="not_measurable", tag=None, value=None), "INPUT_NOT_MEASURABLE"),
])
def test_an_invalid_model_value_is_never_compared(change, reason):
    """Audit gap (criterion 6): a model value with the wrong scale, format or unit is read as not available, and
    every comparison that needs it is blocked, in both directions."""
    d = doc(REV)
    change(next(m for m in d["metrics"] if m["period"] == "FY23-24"))
    series = {s.period: s for s in t3.model_series(d, MODEL, "efm-1", ["FY22-23", "FY23-24", "FY24-25"])}
    assert (series["FY23-24"].value, series["FY23-24"].reason_code) == (None, reason)
    c = build(d)
    for period in ("FY23-24", "FY24-25"):                  # FY23-24 as current, then as previous
        r = row(c, "revenue_invoiced", period)
        assert (r.status, r.reason_code, r.absolute_change, r.pct_change) == ("missing", "MISSING_VALUE", None, None)
        assert r.warnings[0].effect == "blocked" and reason in r.warnings[0].condition


# --- the points display format -------------------------------------------------------------------------------

@pytest.mark.parametrize("value,precision,out", [("-0.05", 1, "−5.0 pts"), ("0.042", 1, "+4.2 pts"),
                                                 ("0", 1, "0.0 pts"), ("0.0025", 2, "+0.25 pts"),
                                                 ("-0.0000001", 1, "0.0 pts")])
def test_points_format(value, precision, out):
    assert fmt(Decimal(value), "points", precision=precision) == out


def test_points_format_refuses_float_and_bad_precision():
    with pytest.raises(TypeError):
        fmt(0.05, "points")
    with pytest.raises(ValueError):
        fmt(Decimal("0.05"), "points", precision=3)
