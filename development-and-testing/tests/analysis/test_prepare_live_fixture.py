"""The Prepare phase on the supplied locked-model fixture (Tivor_Locked_Financial_Model_Test.json, synthetic), against
a real Postgres: integrity against the external SHA-256 manifest, Task 1 gate, Task 2 metrics for all three years,
Task 3 comparison, and every negative case the fixture's README lists.

Expected values are worked out here from the fixture's BASE figures (revenue, cogs, employee cost, other operating
expenses, depreciation, interest, tax) with exact fractions, then also checked against the fixture's own stated
percentages. Synthetic data only: this proves the workflow and the arithmetic, not any company's figures.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from pg.analysis import financial_metrics as fm
from pg.analysis.input_gate import evidence
from pg.analysis.prepare import COMPLETED, STOPPED_AT_GATE, run_prepare
from pg.db.connect import connect
from tests.analysis import locked_model_loader as lml
from tests.analysis.conftest import remove_world

FX = lml.read_fixture()
ROWS = {lml.tivor_period(r["fiscal_year"])[0]: r for r in FX.data["financial_data"]}
P1, P2, P3 = list(ROWS)


def base(p: str) -> dict[str, Fraction]:
    r = ROWS[p]
    v = {k: Fraction(r[k]) for k in ("revenue", "cogs", "employee_cost", "other_operating_expenses",
                                    "depreciation_amortization", "interest_expense", "tax_expense")}
    v["gross_profit"] = v["revenue"] - v["cogs"]
    v["operating_expenses"] = v["employee_cost"] + v["other_operating_expenses"]
    v["ebitda"] = v["gross_profit"] - v["operating_expenses"]
    v["ebit"] = v["ebitda"] - v["depreciation_amortization"]
    v["profit_before_tax"] = v["ebit"] - v["interest_expense"]
    v["pat"] = v["profit_before_tax"] - v["tax_expense"]
    return v


MONEY = {"gross_profit": "gross_profit", "ebitda": "ebitda", "ebit": "ebit", "profit_before_tax": "profit_before_tax",
         "pat": "pat"}
PCT = {"gross_margin_pct": ("gross_profit", "gross_margin_pct"), "cogs_pct_of_revenue": ("cogs", "cogs_pct_revenue"),
       "ebitda_margin_pct": ("ebitda", "ebitda_margin_pct"), "ebit_margin_pct": ("ebit", "ebit_margin_pct"),
       "pat_margin_pct": ("pat", "pat_margin_pct")}


# What each approved formula reads (owner 2026-11-24): the old chain downward from revenue_invoiced fails these.
READS = {"gross_profit": {"pl_income", "cogs"}, "profit_before_tax": {"pl_net_result", "income_tax"},
         "ebit": {"profit_before_tax", "interest_expense"}, "ebitda": {"ebit", "depreciation_amortisation"},
         "pat": {"pl_net_result"}, "interest_coverage_ebit": {"ebit", "interest_expense"},
         "cogs_pct_of_revenue": {"cogs", "pl_income"},
         **{f"{m}_margin_pct": {x, "pl_income"} for m, x in (("gross", "gross_profit"), ("ebitda", "ebitda"),
                                                           ("ebit", "ebit"), ("pat", "pat"))}}


def expected_pct(metric_id: str, p: str) -> Fraction:
    return base(p)[PCT[metric_id][0]] / base(p)["revenue"]


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    """The real registry (Task G3): an approved copy of registry/metrics.yaml with a drift check."""
    from tests.registry_copy import use_real_registry

    return use_real_registry(tmp_path, monkeypatch)


@pytest.fixture()
def loaded(database, storage_dir, registry):
    # This model is P&L-shaped. Task 2 runs with its own definitions file, which holds the formulas of 2026-11-24.
    from tests.registry_copy import require_registered

    require_registered(*{m["id"] for m in lml.model_doc(FX, "J-LCHECK")["metrics"]})
    made = []

    def load(fx=FX, change=None) -> lml.Loaded:
        with connect() as conn:
            out = lml.load(conn, fx, change)
        made.append(out.world)
        return out
    yield load
    with connect() as conn:
        for w in made:
            remove_world(conn, w)


@pytest.fixture()
def done(loaded):
    result = run_prepare(loaded().world.job_id, 1)
    assert result.outcome == COMPLETED, result.error
    return result


def _t2(result, metric_id, p):
    return next(r for r in result.metrics.results if r.metric_id == metric_id and r.period == p)


def _reads(result, metric_id, p):
    r = _t2(result, metric_id, p)
    assert {i.ref for i in r.inputs} == READS[metric_id], metric_id


def _t3(result, metric_id, p):
    return next(r for r in result.comparison.rows if r.metric_id == metric_id and r.current_period == p)


def _metric_runs(job_id) -> int:
    with connect() as conn:
        return conn.execute("SELECT count(*) FROM metric_runs WHERE job_id = %s", (job_id,)).fetchone()[0]


# --- integrity and the fixture itself ------------------------------------------------------------------------------

def test_the_fixture_matches_its_external_manifest():
    assert FX.sha256 == lml.MANIFEST.read_text(encoding="utf-8").split()[0]
    assert FX.meta["model_id"] == "TIVOR-PREPARE-TEST-001" and FX.meta["model_version"] == "1.0.0"
    assert [P1, P2, P3] == ["FY23-24", "FY24-25", "FY25-26"]


def test_a_tampered_fixture_is_refused_before_anything_is_loaded():
    raw = FX.raw.replace(b'"revenue": 100000000.0', b'"revenue": 100000001.0', 1)
    assert raw != FX.raw
    with pytest.raises(lml.IntegrityError, match="was changed"):
        lml.read_fixture(raw=raw)


def test_a_missing_manifest_means_integrity_cannot_be_checked(tmp_path):
    with pytest.raises(lml.IntegrityError, match="No SHA-256 manifest"):
        lml.read_fixture(manifest=tmp_path / "absent.sha256")


@pytest.mark.parametrize("p", ["FY23-24", "FY24-25", "FY25-26"])
def test_the_fixtures_reported_totals_agree_with_their_own_parts(p):
    r = base(p)
    for field, mine in (("gross_profit", "gross_profit"), ("operating_expenses", "operating_expenses"),
                        ("ebitda", "ebitda"), ("ebit", "ebit"), ("profit_before_tax", "profit_before_tax"),
                        ("profit_after_tax", "pat")):
        assert Fraction(ROWS[p][field]) == r[mine], field


# --- the whole phase ----------------------------------------------------------------------------------------------

def test_the_gate_passes_on_tivors_records_and_the_phase_completes(done):
    assert (done.gate["status"], done.gate["checks_passed"], done.gate["checks_total"]) == ("PASS", 45, 45)
    assert done.metrics.gate_result_id == done.gate["gate_result_id"]
    assert done.comparison.run_id == done.metrics.run_id


@pytest.mark.parametrize("p", ["FY23-24", "FY24-25", "FY25-26"])
@pytest.mark.parametrize("metric_id", sorted(MONEY))
def test_task2_money_metrics_for_every_year(done, metric_id, p):
    r = _t2(done, metric_id, p)
    assert (r.calculation_status, r.value, r.currency) == ("calculated", lml.money(base(p)[MONEY[metric_id]]), "INR")
    _reads(done, metric_id, p)


@pytest.mark.parametrize("p", ["FY23-24", "FY24-25", "FY25-26"])
@pytest.mark.parametrize("metric_id", sorted(PCT))
def test_task2_margins_for_every_year_and_against_the_fixtures_own_figures(done, metric_id, p):
    r = _t2(done, metric_id, p)
    assert (r.calculation_status, r.value) == ("calculated", lml.frac10(expected_pct(metric_id, p)))
    _reads(done, metric_id, p)
    stated = Fraction(ROWS[p][PCT[metric_id][1]]) / 100           # the fixture's own (float-printed) percentage
    assert abs(Fraction(r.value) - stated) < Fraction(1, 10 ** 9)


@pytest.mark.parametrize("p", ["FY23-24", "FY24-25", "FY25-26"])
def test_task2_interest_coverage_on_the_ebit_basis(done, p):
    r = _t2(done, "interest_coverage_ebit", p)
    exact = base(p)["ebit"] / base(p)["interest_expense"]
    assert (r.calculation_status, r.value) == ("calculated", lml.frac10(exact))
    _reads(done, "interest_coverage_ebit", p)
    assert abs(Fraction(r.value) - Fraction(ROWS[p]["interest_coverage"])) < Fraction(1, 10 ** 9)


def test_task2_revenue_growth_uses_the_previous_fiscal_year(done):
    assert _t2(done, "revenue_growth_pct", P2).value == lml.frac10(Fraction(120, 100) - 1) == "0.2000000000"
    assert _t2(done, "revenue_growth_pct", P3).value == lml.frac10(Fraction(110, 120) - 1) == "-0.0833333333"
    assert _t2(done, "revenue_growth_pct", P1).reason_code == "PREVIOUS_YEAR_MISSING"


def test_task2_does_not_substitute_the_cash_metrics(done):
    """The spec's interest_cover is cash margin over cash interest; the fixture has no cash figures, so it is
    missing, never filled from the P&L coverage."""
    r = _t2(done, "interest_cover", P1)
    assert (r.calculation_status, r.value) == ("missing", None)


def test_task3_compares_task2s_output_for_every_year_pair(done):
    c = done.comparison
    assert [p.period for p in c.periods] == [P1, P2, P3] and c.three_year_complete
    for prev, cur in ((P1, P2), (P2, P3)):
        rev = _t3(done, "revenue_invoiced", cur)
        delta = base(cur)["revenue"] - base(prev)["revenue"]
        assert (rev.previous_period, rev.absolute_change, rev.pct_change) == (
            prev, lml.money(delta), lml.frac10(delta / base(prev)["revenue"]))
        for metric_id in [*PCT, "pat"]:
            _reads(done, metric_id, cur)
        for metric_id in PCT:                                   # margins: percentage points, never a relative %
            r = _t3(done, metric_id, cur)
            moved = Fraction(lml.frac10(expected_pct(metric_id, cur))) - Fraction(lml.frac10(expected_pct(metric_id, prev)))
            assert (r.comparison_type, Fraction(r.points_change), r.pct_change) == ("points", moved, None)
        pat = _t3(done, "pat", cur)
        assert pat.absolute_change == lml.money(base(cur)["pat"] - base(prev)["pat"])


def test_task3_keeps_sources_units_and_labels(done):
    rev = _t3(done, "revenue_invoiced", P2)
    assert rev.currency == "INR" and rev.current_lineage["locators_ref"] and rev.display["pct_change"] == "+20.0%"
    gm = _t3(done, "gross_margin_pct", P3)
    _reads(done, "gross_margin_pct", P3)
    assert gm.display["points_change"].startswith("−2.0 pts")      # 38.0% -> 36.0%


# --- every negative case of the fixture's README --------------------------------------------------------------------

def _stopped(result, job_id, reason):
    assert result.outcome == STOPPED_AT_GATE and reason in result.error["details"]["reason_codes"]
    assert result.metrics is None and result.comparison is None and _metric_runs(job_id) == 0


def test_missing_approval_stops_the_phase(loaded):
    fx = lml.variant(FX, lambda d: d["model_metadata"].update(approval_status="PENDING", approver_id=None))
    w = loaded(fx).world
    _stopped(run_prepare(w.job_id, 1), w.job_id, "RELEASE_MISSING")


def test_an_unlocked_model_is_never_a_locked_version(loaded):
    fx = lml.variant(FX, lambda d: d["model_metadata"].update(status="DRAFT", is_locked=False, read_only=False))
    w = loaded(fx).world
    result = run_prepare(w.job_id, 1)
    _stopped(result, w.job_id, "MODEL_NOT_FOUND")
    assert result.gate["status"] == "FAIL"


def test_a_failed_validation_stops_the_phase(loaded):
    fx = lml.variant(FX, lambda d: d["model_metadata"].update(validation_status="FAIL"))
    w = loaded(fx).world
    _stopped(run_prepare(w.job_id, 1), w.job_id, "COMPUTE_GATE_FAILED")


@pytest.mark.parametrize("field", ["cogs", "source_reference"])
def test_a_row_missing_a_required_field_is_refused_at_load(loaded, field):
    fx = lml.variant(FX, lambda d: d["financial_data"][1].pop(field))
    with pytest.raises(lml.SourceError, match=f"FY2024-25: {field} is missing"):
        loaded(fx)


def test_a_missing_fiscal_year_stops_the_phase(loaded):
    def drop_last(doc):
        doc["periods"] = doc["periods"][:2]
        doc["metrics"] = [m for m in doc["metrics"] if m["period"] in doc["periods"]]
    w = loaded(change=drop_last).world
    _stopped(run_prepare(w.job_id, 1), w.job_id, "PERIOD_MISSING")


def test_a_missing_currency_stops_the_phase(loaded):
    fx = lml.variant(FX, lambda d: d["model_metadata"].pop("currency"))
    w = loaded(fx).world
    _stopped(run_prepare(w.job_id, 1), w.job_id, "REQUIRED_FIELD_MISSING")


def test_a_model_changed_after_locking_stops_the_phase(loaded):
    import json
    from pg import storage
    from tests.analysis import model_builder as mb
    w = loaded().world
    doc = json.loads(storage.get_bytes(w.model_key))
    doc["metrics"][0]["value"] = "100000001.000000"
    storage.put_bytes(w.model_key, mb.seal(doc)[1])
    _stopped(run_prepare(w.job_id, 1), w.job_id, "MODEL_CHANGED")


def test_with_the_repository_as_it_is_the_phase_waits_for_a_person(loaded, monkeypatch, tmp_path):
    w = loaded().world
    monkeypatch.setattr(evidence, "METRICS_REGISTRY", tmp_path / "absent.yaml")
    result = run_prepare(w.job_id, 1)
    assert result.gate["status"] == "REVIEW"
    _stopped(result, w.job_id, "METRIC_REGISTRY_UNAVAILABLE")


# --- REVIEW -> a person's review input -> the phase proceeds --------------------------------------------------------

@pytest.fixture()
def no_registry(monkeypatch, tmp_path):
    """The repository as it is: no registry/metrics.yaml."""
    monkeypatch.setattr(evidence, "METRICS_REGISTRY", tmp_path / "absent.yaml")


def _confirm(w, user_id, via="web"):
    from pg.analysis.input_gate import confirm_metric_ids
    with connect() as conn:
        return confirm_metric_ids(conn, w.job_id, 1, user_id, via=via)


def test_review_stops_then_a_reviewers_confirmation_lets_the_phase_proceed(loaded, no_registry):
    w = loaded().world
    first = run_prepare(w.job_id, 1)
    _stopped(first, w.job_id, "METRIC_REGISTRY_UNAVAILABLE")                 # REVIEW: nothing downstream ran
    confirmed = _confirm(w, w.reviewer_id)
    assert "revenue_invoiced" in confirmed["metric_ids"] and confirmed["audit_seq"]
    second = run_prepare(w.job_id, 1)
    assert (second.outcome, second.gate["status"], second.gate["checks_passed"]) == (COMPLETED, "PASS", 45)
    assert _t2(second, "gross_margin_pct", P3).value == lml.frac10(expected_pct("gross_margin_pct", P3))
    _reads(second, "gross_margin_pct", P3)
    assert second.comparison.run_id == second.metrics.run_id


def test_the_job_owner_cannot_confirm_their_own_model(loaded, no_registry):
    from pg.core.errors import TivorError
    w = loaded().world
    with pytest.raises(TivorError) as err:
        _confirm(w, w.owner_id)
    assert err.value.reason == "REFUSED_MAKER_CHECKER"
    _stopped(run_prepare(w.job_id, 1), w.job_id, "METRIC_REGISTRY_UNAVAILABLE")


def test_a_confirmation_of_other_ids_or_without_its_audit_row_does_not_count(loaded, no_registry):
    w = loaded().world
    with connect() as conn:                                  # a decision row for a different id set, never audited
        conn.execute("""INSERT INTO human_decisions (job_id, kind, payload_enc, decided_by, via, efm_version_id)
                        VALUES (%s, 'confirm_metric_ids', %s, %s, 'web', %s)""",
                     (w.job_id, b"\x00" * 32, w.reviewer_id, w.model_id))
    _stopped(run_prepare(w.job_id, 1), w.job_id, "METRIC_REGISTRY_UNAVAILABLE")


def test_a_confirmation_only_counts_on_the_web_or_a_panel(loaded, no_registry):
    from pg.core.errors import TivorError
    w = loaded().world
    with pytest.raises(TivorError) as err:
        _confirm(w, w.reviewer_id, via="mcp")
    assert err.value.reason == "SCHEMA"


# --- the release action (the approval the gate's A01-A05 check) and S09 required figures -------------------------

def _release(w, user_id, via="web"):
    from pg.analysis.input_gate import release_for_analysis
    with connect() as conn:
        return release_for_analysis(conn, w.job_id, 1, user_id, via=via)


def test_the_loader_releases_through_the_release_action(loaded):
    w = loaded().world
    with connect() as conn:
        n = conn.execute("""SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'model.release'
                              AND outcome = 'ok' AND user_id = %s""", (w.job_id, w.reviewer_id)).fetchone()[0]
    assert n == 1
    assert run_prepare(w.job_id, 1).gate["status"] == "PASS"


@pytest.mark.parametrize("who,via,reason", [("owner", "web", "REFUSED_MAKER_CHECKER"),
                                            ("analyst", "web", "REFUSED_ROLE"),
                                            ("reviewer", "mcp", "SCHEMA")])
def test_only_a_reviewer_who_is_not_the_owner_can_release_on_the_web_or_a_panel(loaded, who, via, reason):
    from pg.core.errors import TivorError
    fx = lml.variant(FX, lambda d: d["model_metadata"].update(approval_status="PENDING", approver_id=None))
    w = loaded(fx).world
    user = {"owner": w.owner_id, "reviewer": w.reviewer_id}.get(who)
    if who == "analyst":
        with connect() as conn:
            user = lml._user(conn, "analyst")
    with pytest.raises(TivorError) as err:
        _release(w, user, via)
    assert err.value.reason == reason
    _stopped(run_prepare(w.job_id, 1), w.job_id, "RELEASE_MISSING")
    if who == "analyst":
        with connect() as conn:
            conn.execute("DELETE FROM users WHERE id = %s", (user,))


def test_releasing_then_running_completes_the_phase(loaded):
    fx = lml.variant(FX, lambda d: d["model_metadata"].update(approval_status="PENDING", approver_id=None))
    w = loaded(fx).world
    _stopped(run_prepare(w.job_id, 1), w.job_id, "RELEASE_MISSING")
    out = _release(w, w.reviewer_id, "panel")
    assert out["efm_version"] == 1 and out["audit_seq"]
    assert run_prepare(w.job_id, 1).outcome == COMPLETED


def test_a_changed_model_cannot_be_released(loaded):
    import json
    from pg import storage
    from pg.core.errors import TivorError
    from tests.analysis import model_builder as mb
    fx = lml.variant(FX, lambda d: d["model_metadata"].update(approval_status="PENDING", approver_id=None))
    w = loaded(fx).world
    doc = json.loads(storage.get_bytes(w.model_key))
    doc["metrics"][0]["value"] = "100000001.000000"
    storage.put_bytes(w.model_key, mb.seal(doc)[1])
    with pytest.raises(TivorError) as err:
        _release(w, w.reviewer_id)
    assert err.value.reason == "MODEL_CHANGED"


def test_the_fixtures_required_fields_are_declared_and_enforced_by_the_gate(loaded):
    def drop_cogs(doc):
        assert "cogs" in doc["required_metrics"]
        doc["metrics"] = [m for m in doc["metrics"] if not (m["id"] == "cogs" and m["period"] == P2)]
    w = loaded(change=drop_cogs).world
    result = run_prepare(w.job_id, 1)
    _stopped(result, w.job_id, "REQUIRED_FIGURE_MISSING")
    assert result.gate["status"] == "FAIL"
