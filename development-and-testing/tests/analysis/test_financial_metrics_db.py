"""Task 2, financial metrics, against a real Postgres: Task 1 must pass first, results are stored in metric_runs /
metric_results with full lineage, repeats are idempotent, the locked model never changes. Synthetic data only."""

from __future__ import annotations

import hashlib
import time
import uuid

import psycopg
import pytest

from pg import storage
from pg.analysis import financial_metrics as fm
from pg.core.errors import TivorError
from pg.db.connect import connect
from tests.analysis import model_builder as mb
from tests.analysis.conftest import build_world, remove_world
from tests.registry_copy import require_registered

REVENUE = {"FY2021": "1000.000000", "FY2022": "1200.000000", "FY2023": "900.000000"}
METRIC_DOC = mb.base_doc(revenue=REVENUE, extra_metrics=(
    mb.derived("revenue_growth_pct", "FY2022", "0.2000000000", ["revenue_invoiced"]),
    mb.derived("revenue_growth_pct", "FY2023", "-0.2500000000", ["revenue_invoiced"]),
    mb.proven("operating_margin", "FY2022", "300.000000"),
))
ASK = dict(metric_ids=["revenue_growth_pct", "margin_before_interest_pct", "gross_margin_pct", "ebitda_margin_pct",
                       "pat_margin_pct", "cogs_pct_of_revenue"], periods=["FY2021", "FY2022", "FY2023"])


@pytest.fixture()
def mworld(database, storage_dir, metrics_registry):
    # The financial-metrics feature (Task 2) computes the draft registry's P&L ids (build/registry-drafts/
    # metrics.yaml); registry/metrics.yaml defines none of them, so the gate refuses this model: a registry gap
    # (D137), never a stand-in registry.
    require_registered(*{m['id'] for m in METRIC_DOC['metrics']})
    with connect() as conn:
        w = build_world(conn, METRIC_DOC)
    yield w
    with connect() as conn:
        remove_world(conn, w)


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _calc(w, **kw):
    with connect() as conn:
        return fm.calculate_metrics(conn, w.job_id, 1, **{**ASK, **kw})


def _row(run, metric_id, period):
    return next(r for r in run.results if r.metric_id == metric_id and r.period == period)


def test_pass_calculates_and_stores_with_full_lineage(mworld):
    run = _calc(mworld)
    assert not run.reused and run.efm_version == 1 and run.efm_sha256 == mworld.sha
    assert run.engine_version == "financial_metrics@1" and run.definitions_source == "draft"
    latest_pass = _sql("""SELECT g.id::text FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                          WHERE s.job_id = %s AND g.gate_key = 'G10-input' AND g.outcome = 'pass'
                          ORDER BY g.attempt DESC LIMIT 1""", (mworld.job_id,))[0][0]
    assert run.gate_result_id == latest_pass

    g22 = _row(run, "revenue_growth_pct", "FY2022")
    assert (g22.calculation_status, g22.value, g22.display_text) == ("calculated", "0.2000000000", "+20.0%")
    assert [i.period for i in g22.inputs] == ["FY2022", "FY2021"]
    assert all(i.provenance["locators_ref"] for i in g22.inputs)
    assert _row(run, "revenue_growth_pct", "FY2021").reason_code == "PREVIOUS_YEAR_MISSING"
    assert _row(run, "margin_before_interest_pct", "FY2022").reason_code == "NOT_IN_MODEL"
    assert _row(run, "gross_margin_pct", "FY2022").reason_code == "INPUT_MISSING"     # no gross_profit in the model

    stored = _sql("""SELECT r.metric_id, r.period, r.value::text, r.value_text, r.calculation_status, r.reason_code,
                            r.formula_version, r.inputs, m.efm_version, m.efm_sha256, m.gate_result_id::text,
                            r.calculated_at IS NOT NULL
                     FROM metric_results r JOIN metric_runs m ON m.id = r.run_id
                     WHERE m.id = %s ORDER BY r.ordinal""", (run.run_id,))
    assert len(stored) == 6 * 3
    row = next(s for s in stored if s[0] == "revenue_growth_pct" and s[1] == "FY2022")
    assert row[2:7] == ("0.2000000000", "0.2000000000", "calculated", "OK", "revenue_growth_pct@1")
    assert [i["period"] for i in row[7]] == ["FY2022", "FY2021"] and row[7][1]["value"] == "1000.000000"
    assert (row[8], bytes(row[9]).hex(), row[10], row[11]) == (1, mworld.sha, run.gate_result_id, True)
    audit = _sql("SELECT outcome::text, reason, output_sha256 FROM audit_events WHERE job_id = %s "
                 "AND action = 'metrics.calculate'", (mworld.job_id,))
    assert len(audit) == 1 and audit[0][0] == "ok" and bytes(audit[0][2]).hex() == run.result_sha256


def test_repeat_returns_the_same_run_without_duplicates(mworld):
    first = _calc(mworld)
    second = _calc(mworld)
    assert second.reused and second.run_id == first.run_id and second.result_sha256 == first.result_sha256
    assert _sql("SELECT count(*) FROM metric_runs WHERE job_id = %s", (mworld.job_id,))[0][0] == 1
    other = _calc(mworld, metric_ids=["revenue_growth_pct"])           # a different request is a new run
    assert not other.reused and other.run_id != first.run_id


@pytest.mark.parametrize("make_not_pass,status", [
    (lambda w: _sql("""INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                              conservative_option, status)
                       VALUES (%s, %s, %s, 'fork', 9, 1, %s, 'A', 'open')""",
                    (w.job_id, w.client_id, f"fork-{uuid.uuid4().hex[:6]}", b"synthetic question")), "REVIEW"),
    (lambda w: _sql("DELETE FROM human_decisions WHERE job_id = %s", (w.job_id,)), "FAIL"),
])
def test_review_or_fail_from_task1_calculates_nothing(mworld, make_not_pass, status):
    make_not_pass(mworld)
    with pytest.raises(TivorError) as err:
        _calc(mworld)
    assert err.value.reason == "REFUSED_STAGE_LOCKED" and err.value.details["status"] == status
    assert _sql("SELECT count(*) FROM metric_runs WHERE job_id = %s", (mworld.job_id,))[0][0] == 0
    refused = _sql("SELECT outcome::text FROM audit_events WHERE job_id = %s AND action = 'metrics.calculate'",
                   (mworld.job_id,))
    assert refused == [("refused",)]                              # recorded by the gate, nothing calculated


@pytest.mark.parametrize("version", [2, 0])
def test_missing_or_invalid_model_version(mworld, version):
    with pytest.raises(TivorError) as err:
        with connect() as conn:
            fm.calculate_metrics(conn, mworld.job_id, version, **ASK)
    assert err.value.reason in ("REFUSED_STAGE_LOCKED", "SCHEMA")
    assert _sql("SELECT count(*) FROM metric_runs WHERE job_id = %s", (mworld.job_id,))[0][0] == 0


def test_eligibility_changing_during_the_calculation_stores_nothing(mworld, monkeypatch):
    real = fm.calculate

    def calculate_then_new_version(*args, **kwargs):
        out = real(*args, **kwargs)
        _sql("""INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                          engine_sql_sha, engines_equal, xtests_passed, registry_sha)
                SELECT job_id, client_id, 2, fact_store_id, sha256, r2_key, engine_py_sha, engine_sql_sha, true,
                       true, registry_sha FROM efm_versions WHERE id = %s""", (mworld.model_id,))
        return out

    monkeypatch.setattr(fm, "calculate", calculate_then_new_version)
    with pytest.raises(TivorError) as err:
        _calc(mworld)
    assert err.value.reason == "VERSION_MOVED"
    assert _sql("SELECT count(*) FROM metric_runs WHERE job_id = %s", (mworld.job_id,))[0][0] == 0


def test_real_client_gets_no_draft_metrics(mworld):
    _sql("UPDATE clients SET is_synthetic = false WHERE id = %s", (mworld.client_id,))
    run = _calc(mworld)
    assert {r.reason_code for r in run.results} == {"REGISTRY_NOT_APPROVED"}     # every definition is a draft
    assert all(r.value is None and r.calculation_status == "unavailable" for r in run.results)


def test_the_locked_model_is_unchanged_and_results_are_append_only(mworld):
    def snapshot():
        return (_sql("SELECT * FROM efm_versions WHERE id = %s", (mworld.model_id,)),
                hashlib.sha256(storage.get_bytes(mworld.model_key)).hexdigest())

    before = snapshot()
    run = _calc(mworld)
    assert snapshot() == before
    for statement in ("UPDATE metric_runs SET engine_version = 'x' WHERE id = %s",
                      "UPDATE metric_results SET value_text = '1' WHERE run_id = %s"):
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            _sql(statement, (run.run_id,))


def test_two_runs_in_one_transaction_both_run_and_never_hang(mworld):
    """Regression (audit 2026-10-12): the second call used to wait 10 s for the audit lock, then hang for ever; later
    it was refused (TRANSACTION_ORDER). Now (2026-11-30) the gate decides inside the caller's transaction
    (require_admitted_in_transaction), so both runs go through at once and commit together."""
    started = time.monotonic()
    with connect() as conn:
        first = fm.calculate_metrics(conn, mworld.job_id, 1, metric_ids=["revenue_growth_pct"])
        second = fm.calculate_metrics(conn, mworld.job_id, 1, metric_ids=["margin_before_interest_pct"])
    assert time.monotonic() - started < 5
    assert first.run_id != second.run_id
    assert _sql("SELECT count(*) FROM metric_runs WHERE job_id = %s", (mworld.job_id,))[0][0] == 2


def test_migration_applied(database):
    names = {r[0] for r in _sql("SELECT filename FROM schema_migrations")}
    assert "0005_metric_results.sql" in names
