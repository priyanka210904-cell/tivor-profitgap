"""Task 2 QA: independent verification of every formula against expectations computed WITHOUT the engine
(Python Fraction + a hand-written half-even rounding), on a clearly synthetic INR fixture.

SYNTHETIC QA FIXTURE (test data only, never real company records, never written to a locked model):
    Indian client, fiscal year April-March. FY23-24 revenue ₹8,00,000; FY24-25 revenue ₹10,00,000,
    COGS ₹6,00,000, gross profit ₹4,00,000, EBITDA ₹2,00,000, PAT ₹1,00,000.

Gross margin, EBITDA margin, PAT margin and COGS/revenue are `undefined` in the approved specification (no
gross_profit / cogs / ebitda / pat exist in the locked-model contract). The approved engine must therefore refuse
them. Their formula mechanics are verified separately with TEST-ONLY definitions in a temporary file.
"""

from __future__ import annotations

import copy
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import psycopg
import pytest

from pg.analysis import financial_metrics as fm
from tests.analysis.model_builder import derived, proven

INR = fm.ClientForm("IN", 4, True)
PREV, CUR = "FY23-24", "FY24-25"
FIXTURE = {"revenue_invoiced": {PREV: "800000.000000", CUR: "1000000.000000"},
           "pl_income": {PREV: "800000.000000", CUR: "1000000.000000"},     # the P&L's income section
           "cogs": {CUR: "600000.000000"}, "gross_profit": {CUR: "400000.000000"},
           "ebitda": {CUR: "200000.000000"}, "pat": {CUR: "100000.000000"}}


# --- the independent oracle -----------------------------------------------------------------------------------

def oracle_ratio(numerator: str, denominator: str, places: int = 10) -> str:
    """Exact rational division, then round half to even at `places`, by integer arithmetic only."""
    x = Fraction(numerator) / Fraction(denominator)
    scaled = x * 10 ** places
    floor = scaled.numerator // scaled.denominator
    rest = scaled - floor
    if rest > Fraction(1, 2) or (rest == Fraction(1, 2) and floor % 2 == 1):
        floor += 1
    sign = "-" if floor < 0 else ""
    digits = str(abs(floor)).rjust(places + 1, "0")
    return f"{sign}{digits[:-places]}.{digits[-places:]}"


def oracle_growth(cur: str, prev: str) -> str:
    return oracle_ratio(str(Fraction(cur) - Fraction(prev)), prev)


def test_the_oracle_itself():
    assert oracle_ratio("1", "3") == "0.3333333333"
    assert oracle_ratio("2", "3") == "0.6666666667"
    assert oracle_ratio("0.000001", "32") == "0.0000000312"    # tie -> even
    assert oracle_ratio("0.000003", "32") == "0.0000000938"    # tie -> even (7 is odd)
    assert oracle_ratio("-1", "8") == "-0.1250000000"


# --- fixture builders -----------------------------------------------------------------------------------------

def fixture_doc(values=FIXTURE, extra=()) -> dict:
    metrics = [proven(mid, period, value) for mid, by_period in values.items() for period, value in by_period.items()]
    metrics.extend(copy.deepcopy(list(extra)))
    return {"efm_version": 1, "efm_sha256": "", "job_id": "J-QA-0001",
            "built_from": {"fact_store": "fs-1:qa", "fact_file": "ff-1:qa", "registry": "reg-1:qa",
                           "industry_config": "generic@1:qa", "code_sha": "qa"},
            "currency": "INR", "periods": [PREV, CUR], "metrics": metrics, "xtests": []}


@pytest.fixture(scope="module")
def approved() -> fm.Definitions:
    return fm.load_definitions()                      # the real draft file, unchanged


CANDIDATES = {"gross_margin_pct": "gross_profit", "ebitda_margin_pct": "ebitda", "pat_margin_pct": "pat",
              "cogs_pct_of_revenue": "cogs"}


@pytest.fixture(scope="module")
def test_only() -> fm.Definitions:
    """The four candidate formulas of the user's specification. Since 2026-10-21 they are owner proposals in the
    draft registry itself (user decision; the denominator is P&L income since the owner's approval of 2026-11-24), so the real drafts are used; the test below pins the formulas."""
    return fm.load_definitions()


def test_the_registry_proposals_are_exactly_the_specification_candidates(approved):
    for metric_id, numerator in CANDIDATES.items():
        d = approved.by_id[metric_id]
        assert (d.status, d.base, d.formula) == (
            "proposed", "pl_income", f"ratio(metric({numerator}), metric(pl_income))")


def calc(d, defs, metric_id, period=CUR, outside=True, form=INR) -> fm.MetricResult:
    (r,) = fm.calculate(d, defs, form, [metric_id], [period], outside_model=outside)
    return r


# --- 1. formula verification on the fixture --------------------------------------------------------------------

def test_revenue_growth_25_percent_with_the_approved_definition(approved):
    r = calc(fixture_doc(), approved, "revenue_growth_pct")
    assert r.value == oracle_growth("1000000.000000", "800000.000000") == "0.2500000000"
    assert (r.unit, r.scale, r.rounding, r.display_text) == ("pct", 10, "ROUND_HALF_EVEN", "+25.0%")
    assert Fraction(r.value) * 100 == 25                   # stored as a fraction; ×100 only for display
    # current year -> CUR, previous year -> PREV (Indian April-March), each with its own lineage
    assert [(i.ref, i.period, i.value) for i in r.inputs] == [
        ("revenue_invoiced", CUR, "1000000.000000"), ("revenue_invoiced@PREV", PREV, "800000.000000")]
    assert [i.provenance["locators_ref"] for i in r.inputs] == [
        f"prov/revenue_invoiced/{CUR}.json", f"prov/revenue_invoiced/{PREV}.json"]
    assert all(i.currency == "INR" and i.unit == "money" for i in r.inputs)


def test_growth_held_by_the_model_is_confirmed_not_recomputed_over_it(approved):
    d = fixture_doc(extra=(derived("revenue_growth_pct", CUR, "0.2500000000", ["revenue_invoiced"]),))
    r = calc(d, approved, "revenue_growth_pct", outside=False)
    assert (r.calculation_status, r.value, r.reason_code) == ("calculated", "0.2500000000", "OK")


@pytest.mark.parametrize("metric_id", ["gross_margin_pct", "ebitda_margin_pct", "pat_margin_pct",
                                       "cogs_pct_of_revenue"])
def test_proposed_margins_are_drafts_a_real_client_never_gets(approved, metric_id):
    """Were undefined until 2026-10-21; now owner proposals (user decision). A synthetic client gets the value;
    a real client gets nothing until the owner approves the registry."""
    r = calc(fixture_doc(), approved, metric_id)
    assert r.calculation_status == "calculated"
    real = calc(fixture_doc(), approved, metric_id, form=fm.ClientForm("IN", 4, False))
    assert (real.calculation_status, real.reason_code, real.value) == ("unavailable", "REGISTRY_NOT_APPROVED", None)


@pytest.mark.parametrize("metric_id,numerator,expected,display", [
    ("gross_margin_pct", "gross_profit", "0.4000000000", "+40.0%"),
    ("ebitda_margin_pct", "ebitda", "0.2000000000", "+20.0%"),
    ("pat_margin_pct", "pat", "0.1000000000", "+10.0%"),
    ("cogs_pct_of_revenue", "cogs", "0.6000000000", "60.0%"),
])
def test_candidate_formulas_with_test_only_definitions(test_only, metric_id, numerator, expected, display):
    r = calc(fixture_doc(), test_only, metric_id)
    assert r.value == oracle_ratio(FIXTURE[numerator][CUR], FIXTURE["pl_income"][CUR]) == expected
    assert (r.calculation_status, r.display_text, r.unit) == ("calculated", display, "pct")
    assert [i.metric_id for i in r.inputs] == [numerator, "pl_income"]      # numerator, then denominator
    assert all(i.period == CUR for i in r.inputs)                                   # no previous-year input


def test_gross_profit_is_used_as_an_input_not_rebuilt_from_revenue_minus_cogs(test_only):
    values = copy.deepcopy(FIXTURE)
    values["gross_profit"][CUR] = "390000.000000"          # deliberately ≠ revenue − COGS
    r = calc(fixture_doc(values), test_only, "gross_margin_pct")
    assert r.value == oracle_ratio("390000.000000", "1000000.000000") == "0.3900000000"


@pytest.mark.parametrize("cur,prev", [
    ("1000000.000001", "300000.000000"),      # repeating decimal
    ("32.000001", "32.000000"),               # exact half at the 11th place -> half even
    ("32.000003", "32.000000"),
    ("123456789012345.678901", "98765432109876.543210"),
])
def test_growth_precision_against_the_oracle(approved, cur, prev):
    values = {"revenue_invoiced": {PREV: prev, CUR: cur}}
    r = calc(fixture_doc(values), approved, "revenue_growth_pct")
    assert r.value == oracle_growth(cur, prev)


def test_a_result_that_rounds_to_zero_is_stored_as_canonical_zero(approved):
    """QA defect 1: -1e-11 rounds to zero at scale 10 and must not be stored as "-0.0000000000"."""
    values = {"revenue_invoiced": {PREV: "100000.000000", CUR: "99999.999999"}}
    r = calc(fixture_doc(values), approved, "revenue_growth_pct")
    assert r.value == oracle_growth("99999.999999", "100000.000000") == "0.0000000000"
    assert r.display_text == "0.0%"


@pytest.mark.parametrize("old,new,message", [
    ("    periods: year\n", "    periods: yearly\n", "periods"),                     # QA defect 2
    ("    review: growth\n", "    review: growths\n", "review"),                     # QA defect 2
    ('    base: "revenue_invoiced@PREV"\n', "", "base"),                              # QA defect 3
])
def test_definition_typos_are_refused(tmp_path: Path, old, new, message):
    text = fm.DRAFT_FILE.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "metric_definitions_v2.yaml"   # not metrics.yaml: that is the approved registry the gate reads
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        fm.load_definitions(path)


# --- 2. edge cases on the fixture -----------------------------------------------------------------------------

def _without(metric_id, period):
    values = copy.deepcopy(FIXTURE)
    del values[metric_id][period]
    return values


@pytest.mark.parametrize("metric_id,values,status,reason", [
    ("gross_margin_pct", {**FIXTURE, "pl_income": {PREV: "800000.000000", CUR: "0.000000"}},
     "not_applicable", "BASE_ZERO"),
    ("revenue_growth_pct", {**FIXTURE, "revenue_invoiced": {PREV: "0.000000", CUR: "1000000.000000"}},
     "not_applicable", "BASE_ZERO"),
    ("gross_margin_pct", _without("gross_profit", CUR), "missing", "INPUT_MISSING"),
    ("revenue_growth_pct", _without("revenue_invoiced", PREV), "missing", "INPUT_MISSING"),
])
def test_zero_and_missing_never_become_zero(test_only, metric_id, values, status, reason):
    r = calc(fixture_doc(values), test_only, metric_id)
    assert (r.calculation_status, r.reason_code, r.value, r.display_text) == (status, reason, None, None)


def test_missing_previous_year_period(approved):
    d = fixture_doc({"revenue_invoiced": {CUR: "1000000.000000"}})
    d["periods"] = [CUR]
    r = calc(d, approved, "revenue_growth_pct")
    assert (r.calculation_status, r.reason_code, r.value) == ("missing", "PREVIOUS_YEAR_MISSING", None)


def test_negative_valid_values_are_kept(test_only, approved):
    values = copy.deepcopy(FIXTURE)
    values["pat"][CUR] = "-100000.000000"                  # a loss
    r = calc(fixture_doc(values), test_only, "pat_margin_pct")
    assert (r.value, r.display_text) == (oracle_ratio("-100000.000000", "1000000.000000"), "−10.0%")
    values["revenue_invoiced"] = {PREV: "1000000.000000", CUR: "800000.000000"}      # falling sales
    g = calc(fixture_doc(values), approved, "revenue_growth_pct")
    assert (g.value, g.display_text) == (oracle_growth("800000.000000", "1000000.000000"), "−20.0%")


@pytest.mark.parametrize("change,status,reason", [
    (lambda m: m.update(currency="USD"), "invalid", "CURRENCY_MISMATCH"),
    (lambda m: m.update(type="count", value="100000"), "invalid", "UNIT_MISMATCH"),
    (lambda m: m.update(value="100000.00"), "invalid", "INPUT_INVALID"),
    (lambda m: m.update(value="1,00,000.000000"), "invalid", "INPUT_INVALID"),
    (lambda m: m.update(value=100000), "invalid", "INPUT_INVALID"),
    (lambda m: m.update(provenance=None), "invalid", "LINEAGE_MISSING"),
])
def test_inconsistent_invalid_or_untraceable_inputs(test_only, change, status, reason):
    d = fixture_doc()
    change(next(m for m in d["metrics"] if m["id"] == "pat"))
    r = calc(d, test_only, "pat_margin_pct")
    assert (r.calculation_status, r.reason_code, r.value) == (status, reason, None)


@pytest.mark.parametrize("metric_id,period,reason", [("net_margin_pct", CUR, "METRIC_UNKNOWN"),
                                                     ("revenue_growth_pct", "FY2025", "PERIOD_ID_INVALID"),
                                                     ("revenue_growth_pct", "FY25-26", "PERIOD_NOT_IN_MODEL")])
def test_unknown_metric_and_wrong_period(approved, metric_id, period, reason):
    assert calc(fixture_doc(), approved, metric_id, period).reason_code == reason


# --- 3. integrity ----------------------------------------------------------------------------------------------

def test_identical_inputs_identical_results_and_rule_versions_are_traceable(approved, tmp_path: Path):
    d = fixture_doc()
    ids = ["revenue_growth_pct", "gross_margin_pct", "pat_margin_pct"]
    a = fm.calculate(d, approved, INR, ids, [PREV, CUR], outside_model=True)
    b = fm.calculate(copy.deepcopy(d), approved, INR, ids, [PREV, CUR], outside_model=True)
    assert a == b and fm.result_sha256(a) == fm.result_sha256(b)
    changed = tmp_path / "metrics.yaml"                     # a definition change is a different rule fingerprint
    changed.write_text(fm.DRAFT_FILE.read_text(encoding="utf-8").replace('margin_max: "1"', 'margin_max: "2"'),
                       encoding="utf-8")
    assert fm.load_definitions(changed).sha256 != approved.sha256
    assert {r.formula_version for r in a if r.formula_version} == {
        "revenue_growth_pct@1", "gross_margin_pct@2", "pat_margin_pct@2"}
    assert fm.ENGINE_VERSION == "financial_metrics@1"       # rounding policy lives with the engine version


def test_inputs_are_copied_verbatim_and_the_model_is_not_changed(test_only):
    d = fixture_doc()
    before = copy.deepcopy(d)
    r = calc(d, test_only, "cogs_pct_of_revenue")
    assert d == before
    held = {(m["id"], m["period"]): m for m in d["metrics"]}
    for i in r.inputs:
        m = held[(i.metric_id, i.period)]
        assert (i.value, i.status, i.tag, i.provenance) == (m["value"], m["status"], m["tag"], m["provenance"])


def test_no_float_enters_the_calculation(approved):
    d = fixture_doc()
    next(m for m in d["metrics"] if m["period"] == PREV)["value"] = 800000.0
    r = calc(d, approved, "revenue_growth_pct")
    assert (r.calculation_status, r.reason_code, r.value) == ("invalid", "INPUT_INVALID", None)


# --- 4. database: repository error, definition change (Postgres) ---------------------------------------------

@pytest.fixture()
def qa_world(database, storage_dir, metrics_registry):
    # The financial-metrics feature (Task 2) computes the draft registry's P&L ids (build/registry-drafts/
    # metrics.yaml); registry/metrics.yaml defines none of them, so the gate refuses this model: a registry gap
    # (D137), never a stand-in registry.
    from tests.analysis.test_financial_metrics_db import METRIC_DOC as _DOC
    from tests.registry_copy import require_registered

    require_registered(*{m['id'] for m in _DOC['metrics']})
    from pg.db.connect import connect
    from tests.analysis.conftest import build_world, remove_world
    from tests.analysis.test_financial_metrics_db import METRIC_DOC

    with connect() as conn:
        w = build_world(conn, METRIC_DOC)
    yield w
    with connect() as conn:
        remove_world(conn, w)


def _runs(job_id):
    from pg.db.connect import connect

    with connect() as conn:
        return conn.execute("SELECT count(*) FROM metric_runs WHERE job_id = %s", (job_id,)).fetchone()[0]


def test_repository_error_stores_nothing_and_returns_no_result(qa_world, monkeypatch):
    from pg.db.connect import connect
    from pg.db.queries import financial_metrics as q

    def broken(*a, **k):
        raise psycopg.OperationalError("simulated database failure")

    monkeypatch.setattr(q, "insert_results", broken)
    with pytest.raises(psycopg.OperationalError):
        with connect() as conn:
            fm.calculate_metrics(conn, qa_world.job_id, 1, metric_ids=["revenue_growth_pct"])
    assert _runs(qa_world.job_id) == 0                     # the run row was rolled back with the failure


def test_definition_change_makes_a_new_traceable_run(qa_world, monkeypatch, tmp_path: Path):
    from pg.db.connect import connect

    with connect() as conn:
        first = fm.calculate_metrics(conn, qa_world.job_id, 1, metric_ids=["revenue_growth_pct"])
    text = fm.DRAFT_FILE.read_text(encoding="utf-8").replace("    version: 1\n    display_name: \"Sales growth\"",
                                                              "    version: 2\n    display_name: \"Sales growth\"")
    path = tmp_path / "metric_definitions_v2.yaml"   # not metrics.yaml: that is the approved registry the gate reads
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(fm, "load_definitions", lambda path_=None: _REAL_LOAD(path))
    with connect() as conn:
        second = fm.calculate_metrics(conn, qa_world.job_id, 1, metric_ids=["revenue_growth_pct"])
    assert not second.reused and second.run_id != first.run_id
    assert second.definitions_sha256 != first.definitions_sha256
    assert {r.formula_version for r in second.results} == {"revenue_growth_pct@2"}
    assert {r.formula_version for r in first.results} == {"revenue_growth_pct@1"}


_REAL_LOAD = fm.load_definitions
