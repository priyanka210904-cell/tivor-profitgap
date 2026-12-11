"""Prescribe stage 9 "Size the business impact" (pg.prescribe.impact).

Spec: 10-TIVOR-SOLUTIONS §5.1-5.2 (problem_cost_year = the finding's own measured yearly cost, tag D;
cost_of_waiting = b.problem_cost_year, tag D, the same in every scenario), 04 §12.2 item 7 and the paragraph after
it ({{block:turnaround}} sums the lever effects worked out by code, tag A, against the problem's size; else
copy.turnaround_not_measurable), 04 §14.2 (block and pj grammar), CLAUDE.md N3 (no float), N6 (no plug: a
difference stays visible), N11 (tag + provenance), §0 item 17 (not measurable: reason + suggestions, never zero),
§9.2 item 106 (the two-versions sentence), item 129 (real clients refused while a registry is draft).

Pure tests on synthetic fixtures (CLAUDE.md S6): the locked model and the step-10 hand-over are built directly.
Expected values are worked out by hand in each test from the fixture's own strings, never from the code under test.
"""

from __future__ import annotations

import re

from decimal import Decimal

import pytest

from pg.core.errors import TivorError
from pg.prescribe import impact
from pg.prescribe.inputs import (
    LockedModel,
    ModelFigure,
    PrescribeInputs,
    Step10Action,
    Step10Analysis,
    Step10Finding,
    Step10Lever,
)

TWO_VERSIONS = ("Best results: send two versions of the same records, for example the bank statement as PDF and "
                "Excel, or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the "
                "errors that survived every other check.")


# --- synthetic fixture -------------------------------------------------------------------------------------------

def fig(metric_id, period, value, tag="V", type_="money", status=None, depends_on=()):
    status = status or {"V": "verified", "D": "derived", "A": "assumed", None: "not_measurable"}[tag]
    prov = {"query_id": f"q_{metric_id}", "record_count": 12, "locators_ref": f"loc_{metric_id}_{period}"}
    return ModelFigure(metric_id=metric_id, period=period, value=value, type=type_, status=status, tag=tag,
                       provenance=prov if tag in ("V", "D") else None, depends_on=tuple(depends_on))


FIGURES = (
    fig("revenue_invoiced", "FY2025", "1000000.000000"),
    fig("revenue_invoiced", "FY2024", "900000.000000"),
    fig("raw_material_spend", "FY2025", "420000.000000"),
    fig("raw_material_spend", "FY2024", "400000.000000"),
    fig("rm_pct_of_sales", "FY2025", "0.4200000000", "D", "pct", depends_on=("raw_material_spend", "revenue_invoiced")),
    fig("rm_pct_of_sales", "FY2024", "0.3800000000", "D", "pct", depends_on=("raw_material_spend", "revenue_invoiced")),
    fig("rm_overspend_year", "FY2025", "60000.000000", "D", depends_on=("rm_pct_of_sales", "revenue_invoiced")),
    fig("interest_cost", "FY2025", "50000.250000"),
    fig("interest_cost", "FY2024", "47500.000000"),
    fig("days_receivable", "FY2025", "61", "D", "count", depends_on=("revenue_invoiced",)),
    fig("late_fees_year", "FY2025", None, None, depends_on=("late_fee_income",)),
    fig("late_fee_income", "FY2025", None, None),
    fig("est_waste_year", "FY2025", "12000.000000", "A"),
    fig("rm_overspend_q", "FY2025Q1", "15000.000000", "D", depends_on=("rm_pct_of_sales",)),
)


def model(figures=FIGURES):
    return LockedModel(job_id="job-synth-1", efm_version_id="efmv-1", efm_version=3, efm_sha256="ab" * 32,
                       gate_result_id="gr-1", currency="USD", periods=("FY2024", "FY2025"), figures=tuple(figures))


def finding(fid, cites, area="M3"):
    return Step10Finding(finding_id=fid, area_key=area, task_id="t-analyse-1",
                         claim_template="{{m:rm_pct_of_sales@FY2025}} of sales went on raw material.",
                         cites=tuple(cites), tag="DERIVED")


F_RM = finding("F1", ["m:rm_pct_of_sales@FY2025", "m:rm_pct_of_sales@FY2024", "m:rm_overspend_year@FY2025"])
F_LATE = finding("F2", ["m:days_receivable@FY2025", "m:late_fees_year@FY2025"])
F_TWO = finding("F3", ["m:interest_cost@FY2025", "m:revenue_invoiced@FY2025"])
F_ASSUMED = finding("F4", ["m:est_waste_year@FY2025"])
F_QUARTER = finding("F5", ["m:rm_overspend_q@FY2025Q1"])
F_NONE = finding("F6", ["m:days_receivable@FY2025"])


def lever(lid, action, ref, basis, target, area="M3"):
    return Step10Lever(lever_id=lid, area_key=area, task_id="t-analyse-1", action_id=action, metric_ref=ref,
                       target_basis=basis, target_ref=target)


L_RM = lever("L1", "A1", "rm_pct_of_sales@FY2025", "past_period", "rm_pct_of_sales@FY2024")
L_SPEND = lever("L2", "A2", "raw_material_spend@FY2025", "past_period", "raw_material_spend@FY2024")
L_INT = lever("L3", "A3", "interest_cost@FY2025", "past_period", "interest_cost@FY2024")
L_BENCH = lever("L4", "A4", "rm_pct_of_sales@FY2025", "benchmark", "bm_rm_restaurants")
L_REVIEW = lever("L5", "A5", "interest_cost@FY2025", "set_at_review", None)
L_DAYS = lever("L6", "A6", "days_receivable@FY2025", "past_period", "days_receivable@FY2025")

ACTIONS = tuple(Step10Action(f"A{i}", "M3", "t-analyse-1", "owner", "rm_pct_of_sales", "next_quarter_end")
                for i in range(1, 7))


def inputs(figures=FIGURES, levers=(L_RM, L_SPEND, L_INT), findings=(F_RM, F_LATE, F_TWO, F_ASSUMED, F_QUARTER)):
    step10 = Step10Analysis(task_ids=("t-analyse-1",), findings=tuple(findings), actions=ACTIONS,
                            levers=tuple(levers))
    return PrescribeInputs(model=model(figures), areas=(), step10=step10, missing=())


# --- 1. problem_cost_year ----------------------------------------------------------------------------------------

def test_measured_cost_has_tag_d_and_provenance():
    got = impact.problem_cost_year(inputs(), F_RM, is_synthetic=True)
    assert got["status"] == "measured"
    assert got["value"] == "60000.000000" and Decimal(got["value"]) == Decimal("60000")
    assert got["display"] == "$60,000"
    assert got["tag"] == "D"                       # 10 §5.1: problem_cost_year / cost_of_waiting are D
    prov = got["provenance"]
    assert prov["metric_ref"] == "rm_overspend_year@FY2025"
    assert prov["metric_id"] == "rm_overspend_year" and prov["period"] == "FY2025"
    assert prov["efm_version"] == 3 and prov["efm_sha256"] == "ab" * 32
    assert prov["figure_tag"] == "D" and prov["figure_provenance"]["query_id"] == "q_rm_overspend_year"
    assert prov["finding_id"] == "F1"


def test_finding_by_id_and_explicit_binding():
    got = impact.problem_cost_year(inputs(), "F3", is_synthetic=True, metric_ref="interest_cost@FY2025")
    assert got["status"] == "measured" and got["value"] == "50000.250000" and got["display"] == "$50,000"
    assert got["tag"] == "D" and got["provenance"]["figure_tag"] == "V"


@pytest.mark.parametrize("f, kwargs, reason", [
    (F_LATE, {}, "FIGURE_NOT_MEASURABLE"),
    (F_TWO, {}, "COST_FIGURE_AMBIGUOUS"),
    (F_ASSUMED, {}, "NOT_PROVED"),
    (F_QUARTER, {}, "NOT_A_YEAR"),
    (F_NONE, {}, "NO_COST_FIGURE"),
    (F_RM, {"metric_ref": "CANNOT_DETERMINE"}, "CANNOT_DETERMINE"),
    (F_RM, {"metric_ref": "interest_cost@FY2025"}, "NOT_CITED"),
    (F_TWO, {"metric_ref": "revenue_invoiced@FY2023"}, "NOT_CITED"),
])
def test_not_measurable_has_reason_and_suggestions_never_zero(f, kwargs, reason):
    got = impact.problem_cost_year(inputs(findings=(F_RM, F_LATE, F_TWO, F_ASSUMED, F_QUARTER, F_NONE)), f,
                                   is_synthetic=True, **kwargs)
    assert got["status"] == "not_measurable"
    assert got["reason_code"] == reason
    assert got["reason"] and isinstance(got["reason"], str)
    assert got["value"] is None and got["display"] is None and got["tag"] is None      # never zero
    s = got["suggestions"]
    assert isinstance(s["records"], list) and s["records"]                      # which records would make it measurable
    assert s["how_to_get"]["two_versions"] == TWO_VERSIONS                       # item 106, verbatim
    assert len(s["how_to_get"]["ways"]) == 2
    assert "meanwhile" in s and isinstance(s["meanwhile"], list)
    assert s["meanwhile_line"]


def test_not_measurable_names_the_missing_records_and_what_can_be_said():
    got = impact.problem_cost_year(inputs(), F_LATE, is_synthetic=True)
    records = {(r["metric_id"], r["period"]) for r in got["suggestions"]["records"]}
    assert ("late_fees_year", "FY2025") in records and ("late_fee_income", "FY2025") in records
    meanwhile = got["suggestions"]["meanwhile"]
    assert [m["ref"] for m in meanwhile] == ["days_receivable@FY2025"]          # the proved figure it does cite
    assert meanwhile[0]["tag"] == "D" and meanwhile[0]["value"] == "61"


# --- 2. cost_of_waiting ------------------------------------------------------------------------------------------

def test_cost_of_waiting_is_problem_cost_tag_d_same_every_scenario():
    got = impact.cost_of_waiting(inputs(), F_RM, solution_id="sol_rm_01", is_synthetic=True)
    assert got["status"] == "measured"
    assert got["value"] == "60000.000000" and got["display"] == "$60,000" and got["tag"] == "D"
    assert got["formula"] == "b.problem_cost_year" and got["scenario_free"] is True
    assert set(got["by_scenario"]) == {"cautious", "expected", "ambitious"}
    assert {v["display"] for v in got["by_scenario"].values()} == {"$60,000"}
    assert got["provenance"]["metric_ref"] == "rm_overspend_year@FY2025"
    assert got["copy_key"] is None


def test_cost_of_waiting_not_measurable_uses_fixed_line():
    got = impact.cost_of_waiting(inputs(), F_LATE, solution_id="sol_late_01", is_synthetic=True)
    assert got["status"] == "not_measurable" and got["value"] is None and got["display"] is None
    assert got["copy_key"] == "cost_of_waiting_not_measurable"
    assert got["reason_code"] == "FIGURE_NOT_MEASURABLE" and got["suggestions"]["records"]


# --- 3. turnaround -----------------------------------------------------------------------------------------------

def test_turnaround_sum_exact_and_difference_visible():
    got = impact.turnaround(inputs(levers=(L_RM, L_INT)), F_RM, is_synthetic=True)
    assert got["status"] == "measured" and got["tag"] == "A" and got["copy_key"] is None
    by_id = {lv["lever_id"]: lv for lv in got["levers"]}
    # L1: (0.42 - 0.38) x 1,000,000 sales = 40,000 ; L3: 50,000.25 - 47,500 = 2,500.25
    assert Decimal(by_id["L1"]["effect"]["value"]) == Decimal("40000")
    assert Decimal(by_id["L3"]["effect"]["value"]) == Decimal("2500.25")
    assert by_id["L1"]["effect"]["tag"] == "A" and by_id["L1"]["target"]["tag"] == "D"
    assert by_id["L1"]["base"]["ref"] == "revenue_invoiced@FY2025"
    assert Decimal(got["sum"]["value"]) == Decimal("42500.25")
    assert got["sum"]["display"] == "$42,500"
    assert Decimal(got["problem_size"]["value"]) == Decimal("60000") and got["problem_size"]["tag"] == "D"
    assert Decimal(got["difference"]["value"]) == Decimal("60000") - Decimal("42500.25")    # 17,499.75, no plug
    assert got["covers"] == "partial"
    assert got["share_of_problem"]["value"] == "0.7083375000"                    # scale 10, exact here


def test_overlapping_levers_are_not_counted_twice():
    got = impact.turnaround(inputs(levers=(L_RM, L_SPEND, L_INT)), F_RM, is_synthetic=True)
    by_id = {lv["lever_id"]: lv for lv in got["levers"]}
    # L2 (raw material spend: 420,000 - 400,000 = 20,000) is part of the same money as L1 (raw material % of sales)
    assert Decimal(by_id["L2"]["effect"]["value"]) == Decimal("20000")             # shown, not hidden
    assert by_id["L1"]["counted"] is True and by_id["L2"]["counted"] is False
    assert by_id["L2"]["not_added_because"]["overlaps_with"] == "L1"
    assert Decimal(got["sum"]["value"]) == Decimal("42500.25")                     # 40,000 + 2,500.25 only
    assert len(got["overlaps"]) == 1
    ov = got["overlaps"][0]
    assert set(ov["lever_ids"]) == {"L1", "L2"} and ov["counted_lever_id"] == "L1"
    assert [n["lever_id"] for n in ov["not_added"]] == ["L2"]


def test_same_metric_levers_overlap_and_benchmark_is_tag_a():
    bm = {"bm_rm_restaurants": {"metric_id": "rm_pct_of_sales", "value": "0.3500000000",
                                "source": "synthetic benchmark for tests"}}
    got = impact.turnaround(inputs(levers=(L_RM, L_BENCH)), F_RM, is_synthetic=True, benchmarks=bm)
    by_id = {lv["lever_id"]: lv for lv in got["levers"]}
    assert Decimal(by_id["L4"]["effect"]["value"]) == Decimal("70000")             # 0.07 x 1,000,000
    assert by_id["L4"]["target"]["tag"] == "A"
    assert by_id["L4"]["counted"] is True and by_id["L1"]["counted"] is False
    assert Decimal(got["sum"]["value"]) == Decimal("70000")
    assert Decimal(got["difference"]["value"]) == Decimal("-10000")                # beyond the problem; kept visible
    assert got["covers"] == "beyond"


def test_turnaround_not_measurable_when_levers_cannot_be_sized():
    got = impact.turnaround(inputs(levers=(L_REVIEW, L_BENCH, L_DAYS)), F_RM, is_synthetic=True)
    assert got["status"] == "not_measurable"
    assert got["copy_key"] == "turnaround_not_measurable"
    assert got["reason_code"] == "NO_SIZABLE_LEVER"
    assert got["sum"] is None and got["difference"] is None
    reasons = {lv["lever_id"]: lv["reason_code"] for lv in got["levers"]}
    assert reasons == {"L5": "SET_AT_REVIEW", "L4": "BENCHMARK_NOT_AVAILABLE", "L6": "NOT_MONEY"}


def test_turnaround_no_levers_and_unmeasurable_problem():
    none = impact.turnaround(inputs(levers=()), F_RM, is_synthetic=True)
    assert none["status"] == "not_measurable" and none["reason_code"] == "NO_LEVERS"
    assert none["copy_key"] == "turnaround_not_measurable"
    late = impact.turnaround(inputs(), F_LATE, is_synthetic=True, levers=[L_INT])
    assert late["status"] == "not_measurable" and late["reason_code"] == "PROBLEM_NOT_MEASURABLE"
    assert late["problem"]["suggestions"]["records"]


# --- 4. placeholder-facing shape ---------------------------------------------------------------------------------

def test_placeholders_shape_for_the_writer():
    got = impact.placeholders(inputs(levers=(L_RM, L_INT)), is_synthetic=True, main_finding="F1",
                              solutions=[{"solution_id": "sol_rm_01", "finding_id": "F1"},
                                         {"solution_id": "sol_late_01", "finding_id": "F2"}])
    assert got["block"]["turnaround"]["status"] == "measured"
    assert got["b"]["sol_rm_01"]["problem_cost_year"]["value"] == "60000.000000"
    assert got["pj"]["sol_rm_01.cost_of_waiting"]["display"] == "$60,000"
    assert got["pj"]["sol_late_01.cost_of_waiting"]["copy_key"] == "cost_of_waiting_not_measurable"
    _assert_no_float(got)


def _assert_no_float(value):
    assert not isinstance(value, float)
    if isinstance(value, dict):
        for v in value.values():
            _assert_no_float(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _assert_no_float(v)


# --- 5. refusals -------------------------------------------------------------------------------------------------

def test_real_client_refused_while_registry_draft(monkeypatch, tmp_path):
    _plant_draft(monkeypatch, tmp_path, impact, "PROJECTIONS_FILE")
    with pytest.raises(TivorError) as e:
        impact.problem_cost_year(inputs(), F_RM, is_synthetic=False)
    assert e.value.code == "refused" and e.value.reason == "REFUSED_PREFLIGHT"
    assert "projections.yaml" in e.value.message and "draft" in e.value.message
    for call in (lambda: impact.turnaround(inputs(), F_RM, is_synthetic=False),
                 lambda: impact.cost_of_waiting(inputs(), F_RM, solution_id="s", is_synthetic=False),
                 lambda: impact.placeholders(inputs(), is_synthetic=False, main_finding="F1")):
        with pytest.raises(TivorError):
            call()


def test_real_client_allowed_once_every_registry_is_approved(monkeypatch):
    monkeypatch.setattr(impact, "registry_statuses", lambda: {"registry/projections.yaml": "approved",
                                                              "registry/metrics.yaml": "approved"})
    got = impact.problem_cost_year(inputs(), F_RM, is_synthetic=False)
    assert got["status"] == "measured"


def test_floats_are_refused():
    bad = tuple(f if f.metric_id != "rm_overspend_year" else
                ModelFigure(f.metric_id, f.period, 60000.0, f.type, f.status, f.tag, f.provenance, f.depends_on)
                for f in FIGURES)
    with pytest.raises(TivorError) as e:
        impact.problem_cost_year(inputs(figures=bad), F_RM, is_synthetic=True)
    assert e.value.reason == "SCHEMA"
    with pytest.raises(TivorError) as e:
        impact.turnaround(inputs(levers=(L_BENCH,)), F_RM, is_synthetic=True,
                          benchmarks={"bm_rm_restaurants": {"metric_id": "rm_pct_of_sales", "value": 0.35}})
    assert e.value.reason == "SCHEMA"


def _plant_draft(monkeypatch, tmp_path, module, attr: str) -> None:
    """The real registry file is approved (owner, 2026-11-27); this copy says draft, so the refusal can be shown."""
    src = getattr(module, attr)
    text = src.read_text(encoding="utf-8")
    assert re.search(r"(?m)^status: approved", text)
    draft = tmp_path / src.name
    draft.write_text(re.sub(r"(?m)^status: approved", "status: draft", text, count=1), encoding="utf-8")
    monkeypatch.setattr(module, attr, draft)
