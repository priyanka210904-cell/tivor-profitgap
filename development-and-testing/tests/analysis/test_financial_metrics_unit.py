"""Task 2, financial metrics: the pure calculation and the formula subset, with no database. Synthetic data only.

The synthetic model is a US calendar-year client (FY2021-FY2023) whose figures are made up for the tests.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from pg.analysis import financial_metrics as fm
from pg.analysis import metric_formula as mf
from tests.analysis.model_builder import base_doc, derived, proven

SYNTHETIC = fm.ClientForm("US", 1, True)
REAL = fm.ClientForm("US", 1, False)
REVENUE = {"FY2021": "1000.000000", "FY2022": "1200.000000", "FY2023": "900.000000"}


@pytest.fixture(scope="module")
def defs() -> fm.Definitions:
    return fm.load_definitions()


def doc(**kw):
    kw.setdefault("revenue", REVENUE)
    return base_doc(**kw)


def one(d, defs, metric_id, period, form=SYNTHETIC, outside=False) -> fm.MetricResult:
    (r,) = fm.calculate(d, defs, form, [metric_id], [period], outside_model=outside)
    return r


def metric(d, metric_id, period):
    return next(m for m in d["metrics"] if m["id"] == metric_id and m["period"] == period)


# --- revenue growth -----------------------------------------------------------------------------------------------

def test_growth_read_from_the_model_and_confirmed(defs):
    d = doc(extra_metrics=(derived("revenue_growth_pct", "FY2022", "0.2000000000", ["revenue_invoiced"]),))
    r = one(d, defs, "revenue_growth_pct", "FY2022")
    assert (r.calculation_status, r.reason_code, r.value) == ("calculated", "OK", "0.2000000000")
    assert (r.figure_status, r.tag, r.unit, r.scale, r.rounding) == ("derived", "D", "pct", 10, "ROUND_HALF_EVEN")
    assert r.display_text == "+20.0%" and r.formula_version == "revenue_growth_pct@1"
    assert [(i.ref, i.period, i.value) for i in r.inputs] == [
        ("revenue_invoiced", "FY2022", "1200.000000"), ("revenue_invoiced@PREV", "FY2021", "1000.000000")]
    # separate lineage for each year, copied verbatim from the model
    assert r.inputs[0].provenance == metric(d, "revenue_invoiced", "FY2022")["provenance"]
    assert r.inputs[1].provenance == metric(d, "revenue_invoiced", "FY2021")["provenance"]
    assert r.inputs[0].provenance["locators_ref"] != r.inputs[1].provenance["locators_ref"]


def test_growth_not_in_the_model_is_unavailable_never_invented(defs):
    r = one(doc(), defs, "revenue_growth_pct", "FY2022")
    assert (r.calculation_status, r.reason_code, r.value) == ("unavailable", "NOT_IN_MODEL", None)
    assert r.figure_status == "not_measurable" and r.inputs                 # inputs kept for the reader


def test_growth_outside_the_model_only_with_the_owner_exception(defs):
    r = one(doc(), defs, "revenue_growth_pct", "FY2023", outside=True)
    assert (r.calculation_status, r.value, r.display_text) == ("calculated", "-0.2500000000", "−25.0%")
    assert "COMPUTED_OUTSIDE_MODEL" in r.review_flags and (r.figure_status, r.tag) == ("derived", "D")


def test_model_value_that_disagrees_is_a_mismatch_not_a_correction(defs):
    d = doc(extra_metrics=(derived("revenue_growth_pct", "FY2022", "0.2100000000", ["revenue_invoiced"]),))
    r = one(d, defs, "revenue_growth_pct", "FY2022")
    assert (r.calculation_status, r.reason_code, r.value) == ("mismatch", "MODEL_VALUE_DIFFERS", None)
    assert "0.2100000000" in r.explanation and "0.2000000000" in r.explanation
    assert metric(d, "revenue_growth_pct", "FY2022")["value"] == "0.2100000000"      # the model is untouched


def test_first_year_has_no_previous_year(defs):
    r = one(doc(), defs, "revenue_growth_pct", "FY2021", outside=True)
    assert (r.calculation_status, r.reason_code, r.value) == ("missing", "PREVIOUS_YEAR_MISSING", None)


@pytest.mark.parametrize("prev,reason", [("0.000000", "BASE_ZERO"), ("-50.000000", "BASE_NEGATIVE")])
def test_previous_year_zero_or_negative_is_not_applicable(defs, prev, reason):
    d = doc(revenue={**REVENUE, "FY2021": prev})
    r = one(d, defs, "revenue_growth_pct", "FY2022", outside=True)
    assert (r.calculation_status, r.reason_code, r.value) == ("not_applicable", reason, None)


def test_previous_year_revenue_absent_from_a_declared_year(defs):
    d = doc()
    d["metrics"] = [m for m in d["metrics"] if not (m["id"] == "revenue_invoiced" and m["period"] == "FY2021")]
    r = one(d, defs, "revenue_growth_pct", "FY2022", outside=True)
    assert (r.calculation_status, r.reason_code) == ("missing", "INPUT_MISSING")


def test_part_year_is_not_compared(defs):
    d = doc()
    d["periods"].append("FY2024Q1")
    d["metrics"].append(proven("revenue_invoiced", "FY2024Q1", "300.000000"))
    r = one(d, defs, "revenue_growth_pct", "FY2024Q1", outside=True)
    assert (r.calculation_status, r.reason_code) == ("not_applicable", "PERIOD_NOT_FULL_YEAR")


# --- input edge cases ---------------------------------------------------------------------------------------------

def _change_input(change):
    d = doc()
    change(metric(d, "revenue_invoiced", "FY2021"))
    return d


@pytest.mark.parametrize("change,status,reason", [
    (lambda m: m.update(status="not_measurable", tag=None, value=None), "not_applicable", "INPUT_NOT_MEASURABLE"),
    (lambda m: m.update(value="1000.5"), "invalid", "INPUT_INVALID"),
    (lambda m: m.update(value="1e3"), "invalid", "INPUT_INVALID"),
    (lambda m: m.update(value=1000), "invalid", "INPUT_INVALID"),
    (lambda m: m.update(type="ratio", value="0.5000000000"), "invalid", "UNIT_MISMATCH"),
    (lambda m: m.update(currency="INR"), "invalid", "CURRENCY_MISMATCH"),
    (lambda m: m.update(provenance=None), "invalid", "LINEAGE_MISSING"),
    (lambda m: m["provenance"].pop("locators_ref"), "invalid", "LINEAGE_MISSING"),
])
def test_bad_inputs_are_named_never_zeroed(defs, change, status, reason):
    r = one(_change_input(change), defs, "revenue_growth_pct", "FY2022", outside=True)
    assert (r.calculation_status, r.reason_code, r.value, r.display_text) == (status, reason, None, None)


def test_negative_results_are_kept(defs):
    d = doc(extra_metrics=(proven("operating_margin", "FY2022", "-240.000000"),))
    r = one(d, defs, "margin_before_interest_pct", "FY2022", outside=True)
    assert (r.calculation_status, r.value, r.display_text) == ("calculated", "-0.2000000000", "−20.0%")


def test_implausible_values_are_kept_and_flagged(defs):
    d = doc(extra_metrics=(proven("operating_margin", "FY2022", "1800.000000"),))
    r = one(d, defs, "margin_before_interest_pct", "FY2022", outside=True)
    assert r.value == "1.5000000000" and "MARGIN_ABOVE_LIMIT" in r.review_flags
    d = doc(revenue={**REVENUE, "FY2021": "100.000000"})
    g = one(d, defs, "revenue_growth_pct", "FY2022", outside=True)
    assert g.value == "11.0000000000" and "GROWTH_ABOVE_LIMIT" in g.review_flags


def test_zero_revenue_denominator(defs):
    d = doc(revenue={**REVENUE, "FY2022": "0.000000"}, extra_metrics=(proven("operating_margin", "FY2022", "5.000000"),))
    r = one(d, defs, "margin_before_interest_pct", "FY2022", outside=True)
    assert (r.calculation_status, r.reason_code, r.value) == ("not_applicable", "BASE_ZERO", None)


def test_interest_cover_rules(defs):
    def cover(margin, interest):
        d = doc(extra_metrics=(proven("operating_margin", "FY2022", margin), proven("interest_cost", "FY2022", interest)))
        return one(d, defs, "interest_cover", "FY2022", outside=True)

    ok = cover("300.000000", "120.000000")
    assert (ok.value, ok.display_text, ok.unit) == ("2.5000000000", "2.50×", "ratio")
    assert cover("-10.000000", "120.000000").reason_code == "RESULT_BEFORE_INTEREST_NEGATIVE"
    assert cover("300.000000", "0.000000").reason_code == "BASE_ZERO"


def test_raw_material_ratio_needs_a_declared_tax_basis(defs):
    d = doc(extra_metrics=(proven("raw_material_spend", "FY2022", "400.000000"),))
    r = one(d, defs, "rm_pct_of_sales", "FY2022", outside=True)
    assert (r.calculation_status, r.reason_code) == ("unavailable", "TAX_BASIS_UNDECLARED")


# --- metrics that cannot be calculated, unknown ids, periods, approval ------------------------------------------

@pytest.mark.parametrize("metric_id", ["gross_margin_pct", "ebitda_margin_pct", "pat_margin_pct", "cogs_pct_of_revenue"])
def test_proposed_margins_without_their_inputs_are_missing_never_invented(defs, metric_id):
    """Undefined until 2026-10-21, now owner proposals: the synthetic model has no cogs, gross_profit, ebitda or
    pat, so nothing is calculated, even with the owner exception to compute outside the model."""
    r = one(doc(), defs, metric_id, "FY2022", outside=True)
    assert (r.calculation_status, r.reason_code, r.value) == ("missing", "INPUT_MISSING", None)
    assert r.explanation


def test_gross_margin_in_the_model_without_its_inputs_is_not_confirmed(defs):
    r = one(doc(), defs, "gross_margin_pct", "FY2022")        # base_doc holds a synthetic gross_margin_pct
    assert r.reason_code == "INPUT_MISSING" and r.value is None


@pytest.mark.parametrize("metric_id,period,status,reason", [
    ("revenue_growth_percent", "FY2022", "unavailable", "METRIC_UNKNOWN"),
    ("revenue_invoiced", "FY2022", "unavailable", "SOURCE_VALUE_NOT_CALCULATED"),
    ("revenue_growth_pct", "FY2030", "missing", "PERIOD_NOT_IN_MODEL"),
    ("revenue_growth_pct", "FY21-22", "invalid", "PERIOD_ID_INVALID"),
    ("revenue_growth_pct", "ALL", "invalid", "PERIOD_ID_INVALID"),
    ("revenue_growth_pct", "", "invalid", "PERIOD_ID_INVALID"),
])
def test_unknown_metric_and_bad_period(defs, metric_id, period, status, reason):
    r = one(doc(), defs, metric_id, period, outside=True)
    assert (r.calculation_status, r.reason_code, r.value) == (status, reason, None)


def test_draft_definitions_are_refused_for_real_clients(defs):
    d = doc(extra_metrics=(derived("revenue_growth_pct", "FY2022", "0.2000000000", ["revenue_invoiced"]),))
    r = one(d, defs, "revenue_growth_pct", "FY2022", form=REAL)
    assert (r.calculation_status, r.reason_code) == ("unavailable", "REGISTRY_NOT_APPROVED")


def test_tax_basis_mismatch_is_invalid(tmp_path: Path):
    text = fm.DRAFT_FILE.read_text(encoding="utf-8").replace(
        "    tax_basis: excl_tax          # inherits revenue_invoiced's basis; operating_spend's basis is still undeclared",
        "    tax_basis: incl_tax")
    path = tmp_path / "metrics.yaml"
    path.write_text(text, encoding="utf-8")
    d = doc(extra_metrics=(proven("operating_margin", "FY2022", "300.000000"),))
    r = one(d, fm.load_definitions(path), "margin_before_interest_pct", "FY2022", outside=True)
    assert (r.calculation_status, r.reason_code) == ("invalid", "TAX_BASIS_MISMATCH")


# --- precision, rounding, repeatability ---------------------------------------------------------------------------

def test_exact_decimal_and_half_even_rounding():
    f = mf.parse("ratio(metric(a), metric(b))")
    a, b = mf.MetricRef("a", None, None), mf.MetricRef("b", None, None)
    assert mf.evaluate(f, {a: Decimal("0.000001"), b: Decimal("32")}.__getitem__) == Decimal("0.0000000312")
    assert mf.evaluate(f, {a: Decimal("0.000003"), b: Decimal("32")}.__getitem__) == Decimal("0.0000000938")
    assert mf.evaluate(f, {a: Decimal("1"), b: Decimal("3")}.__getitem__) == Decimal("0.3333333333")
    big = mf.parse("metric(a) - metric(b)")                       # no rounding of + and -
    assert mf.evaluate(big, {a: Decimal("99999999999999999999.000001"), b: Decimal("0.000001")}.__getitem__) == \
        Decimal("99999999999999999999.000000")
    with pytest.raises(TypeError):
        mf.evaluate(f, {a: 1.5, b: Decimal("3")}.__getitem__)    # a float never enters


def test_growth_matches_a_hand_computed_exact_value(defs):
    d = doc(revenue={**REVENUE, "FY2021": "3000.000000", "FY2022": "4000.000001"})
    r = one(d, defs, "revenue_growth_pct", "FY2022", outside=True)
    expected = ((Decimal("4000.000001") - Decimal("3000.000000")) / Decimal("3000.000000")).quantize(
        Decimal("1E-10"), rounding="ROUND_HALF_EVEN")
    assert r.value == f"{expected:f}" == "0.3333333337"
    assert r.display_text == "+33.3%"                            # display rounding only in pg.core.format


def test_identical_inputs_give_identical_results(defs):
    ids = ["revenue_growth_pct", "margin_before_interest_pct", "gross_margin_pct"]
    d = doc(extra_metrics=(proven("operating_margin", "FY2022", "300.000000"),))
    first = fm.calculate(d, defs, SYNTHETIC, ids, ["FY2022", "FY2023"], outside_model=True)
    second = fm.calculate(copy.deepcopy(d), defs, SYNTHETIC, ids, ["FY2022", "FY2023"], outside_model=True)
    assert first == second and fm.result_sha256(first) == fm.result_sha256(second)
    changed = replace(first[0], formula_version="revenue_growth_pct@2")
    assert fm.result_sha256((changed,) + first[1:]) != fm.result_sha256(first)


def test_one_row_per_metric_and_period_in_request_order(defs):
    rows = fm.calculate(doc(), defs, SYNTHETIC, ["pat_margin_pct", "revenue_growth_pct"], ["FY2022", "FY2023"])
    assert [(r.metric_id, r.period) for r in rows] == [
        ("pat_margin_pct", "FY2022"), ("pat_margin_pct", "FY2023"),
        ("revenue_growth_pct", "FY2022"), ("revenue_growth_pct", "FY2023")]


def test_the_model_document_is_not_changed(defs):
    d = doc(extra_metrics=(derived("revenue_growth_pct", "FY2022", "0.2100000000", ["revenue_invoiced"]),))
    before = copy.deepcopy(d)
    fm.calculate(d, defs, SYNTHETIC, [m for m in defs.by_id], list(d["periods"]), outside_model=True)
    assert d == before


# --- the formula subset and the definitions lint -------------------------------------------------------------------

def test_formula_refs():
    f = mf.parse("ratio(metric(revenue_invoiced) - metric(revenue_invoiced@PREV), metric(revenue_invoiced@PREV))")
    assert [r.label() for r in mf.refs(f)] == ["revenue_invoiced", "revenue_invoiced@PREV"]
    assert mf.refs(mf.parse("metric(category_out[salaries]@FY24-25)"))[0] == mf.MetricRef("category_out", "salaries",
                                                                                         "FY24-25")


@pytest.mark.parametrize("text,code", [
    ("sum(records where doc_type = bank)", "RECORD_LEVEL_NOT_ALLOWED"),
    ("if_present(metric(a), metric(b))", "RECORD_LEVEL_NOT_ALLOWED"),
    ("sqrt(metric(a))", "UNKNOWN_FUNCTION"),
    ("metric(a) * 1e3", "FORMULA_SYNTAX"),
    ("ratio(metric(a))", "FORMULA_SYNTAX"),
    ("metric(a) +", "FORMULA_SYNTAX"),
    ("(metric(a)", "FORMULA_SYNTAX"),
    ("", "FORMULA_SYNTAX"),
])
def test_formula_refusals(text, code):
    with pytest.raises(mf.FormulaError) as err:
        mf.parse(text)
    assert err.value.reason_code == code


def test_division_by_zero_is_explicit():
    f = mf.parse("metric(a) / metric(b)")
    with pytest.raises(mf.ZeroDenominator):
        mf.evaluate(f, lambda r: Decimal("0") if r.metric_id == "b" else Decimal("1"))


@pytest.mark.parametrize("old,new,message", [
    ('growth_max: "5"', "growth_max: 5.5", "float"),
    ("status: proposed", "status: maybe", "unknown status"),
    ('base: "revenue_invoiced@PREV"', 'base: "revenue_invoiced@FY2020"', "does not read"),
    ("metric(revenue_invoiced) - metric(revenue_invoiced@PREV)", "metric(net_sales) - metric(revenue_invoiced@PREV)",
     "not a defined input"),
])
def test_definitions_lint(tmp_path: Path, old, new, message):
    text = fm.DRAFT_FILE.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "metrics.yaml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        fm.load_definitions(path)


def test_draft_definitions_and_their_fingerprint(defs):
    assert defs.source == "draft" and len(defs.sha256) == 64
    assert {d.id for d in defs.by_id.values() if d.status == "undefined"} == set()
    assert {defs.by_id[m].status for m in ("gross_margin_pct", "ebitda_margin_pct", "pat_margin_pct",
                                          "cogs_pct_of_revenue")} == {"proposed"}
    assert defs.by_id["revenue_growth_pct"].status == "proposed"          # calculated is never "approved"
