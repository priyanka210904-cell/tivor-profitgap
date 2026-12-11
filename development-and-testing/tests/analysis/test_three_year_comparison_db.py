"""Task 3 against a real Postgres: Task 1 admits, Task 2 calculates, Task 3 compares the years of that run. Task 3 only
reads: the locked model, Task 2's rows and the audit log are unchanged. Synthetic data only."""

from __future__ import annotations

import hashlib
import uuid
from fractions import Fraction

import pytest

from pg import storage
from pg.analysis import financial_metrics as fm
from pg.analysis import three_year_comparison as t3
from pg.analysis.input_gate import GateRequest, admit_now
from pg.core.errors import TivorError
from pg.db.connect import connect
from tests.analysis.conftest import build_world, remove_world
from tests.analysis.test_financial_metrics_db import METRIC_DOC


@pytest.fixture()
def cworld(database, storage_dir, metrics_registry):
    with connect() as conn:
        w = build_world(conn, METRIC_DOC)
    with connect() as conn:
        run = fm.calculate_metrics(conn, w.job_id, 1)
    yield w, run
    with connect() as conn:
        remove_world(conn, w)


def _sql(statement, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _compare(run_id):
    with connect() as conn:
        return t3.compare_periods(conn, run_id)


def _row(c, metric_id, period):
    return next(r for r in c.rows if r.metric_id == metric_id and r.current_period == period)


def test_compares_the_years_of_a_task2_run(cworld):
    w, run = cworld
    c = _compare(run.run_id)
    assert (c.run_id, c.efm_version_id, c.efm_version, c.efm_sha256) == (run.run_id, w.model_id, 1, w.sha)
    assert [p.period for p in c.periods] == ["FY2021", "FY2022", "FY2023"]
    assert {p.completeness for p in c.periods} == {"complete"} and c.three_year_complete

    rev = _row(c, "revenue_invoiced", "FY2022")               # read from the locked model, not recalculated
    assert (rev.previous_value, rev.current_value) == ("1000.000000", "1200.000000")
    assert Fraction(rev.absolute_change) == 200 and rev.pct_change == "0.2000000000"
    assert rev.current_lineage["locators_ref"] == "prov/revenue_invoiced/FY2022.json"

    growth = _row(c, "revenue_growth_pct", "FY2023")          # Task 2 rows: points movement
    assert (growth.previous_value, growth.current_value) == ("0.2000000000", "-0.2500000000")
    assert Fraction(growth.points_change) == Fraction("-0.45") and growth.display["points_change"] == "−45.0 pts vs FY2022"
    assert growth.current_source.startswith("metric_results:")

    gm = _row(c, "gross_margin_pct", "FY2023")                # undefined in Task 2 -> visible gap, never zero
    assert (gm.status, gm.reason_code, gm.points_change) == ("missing", "MISSING_VALUE", None)


def test_task3_is_read_only(cworld):
    w, run = cworld

    def snapshot():
        return (_sql("SELECT * FROM efm_versions WHERE id = %s", (w.model_id,)),
                hashlib.sha256(storage.get_bytes(w.model_key)).hexdigest(),
                _sql("SELECT * FROM metric_results r WHERE r.run_id = %s ORDER BY ordinal", (run.run_id,)),
                _sql("SELECT count(*) FROM audit_events"), _sql("SELECT count(*) FROM gate_results"))

    before = snapshot()
    _compare(run.run_id)
    _compare(run.run_id)
    assert snapshot() == before


def test_repeat_is_identical(cworld):
    _, run = cworld
    assert _compare(run.run_id).result_sha256() == _compare(run.run_id).result_sha256()


def test_refused_when_task1_no_longer_passes(cworld):
    w, run = cworld
    _sql("""INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                   conservative_option, status)
            VALUES (%s, %s, %s, 'fork', 9, 1, %s, 'A', 'open')""",
         (w.job_id, w.client_id, f"fork-{uuid.uuid4().hex[:6]}", b"synthetic question"))
    assert admit_now(GateRequest(w.job_id, 1)).status == "REVIEW"          # Task 1's latest decision is now REVIEW
    with pytest.raises(TivorError) as err:
        _compare(run.run_id)
    assert err.value.reason == "REFUSED_STAGE_LOCKED"


def test_refused_when_the_gate_would_no_longer_pass_even_before_it_runs_again(cworld):
    """D52 closed: a question opened after the gate's last PASS is seen at once. Task 3 re-evaluates the gate's
    evidence in memory (nothing recorded), so it still writes nothing."""
    w, run = cworld
    _sql("""INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                   conservative_option, status)
            VALUES (%s, %s, %s, 'fork', 9, 1, %s, 'A', 'open')""",
         (w.job_id, w.client_id, f"fork-{uuid.uuid4().hex[:6]}", b"synthetic question"))
    gates_before = _sql("SELECT count(*) FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id "
                        "WHERE s.job_id = %s", (w.job_id,))
    with pytest.raises(TivorError) as err:
        _compare(run.run_id)                                                # the gate has NOT been re-run
    assert err.value.reason == "REFUSED_STAGE_LOCKED" and err.value.details["status"] == "REVIEW"
    assert "QUESTIONS_OPEN" in err.value.details["reason_codes"]
    assert _sql("SELECT count(*) FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id "
                "WHERE s.job_id = %s", (w.job_id,)) == gates_before        # nothing recorded


def test_refused_when_the_version_moved(cworld):
    w, run = cworld
    _sql("""INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                      engine_sql_sha, engines_equal, xtests_passed, registry_sha)
            SELECT job_id, client_id, 2, fact_store_id, sha256, r2_key, engine_py_sha, engine_sql_sha, true, true,
                   registry_sha FROM efm_versions WHERE id = %s""", (w.model_id,))
    with pytest.raises(TivorError) as err:
        _compare(run.run_id)
    assert err.value.reason == "VERSION_MOVED"


def test_unknown_run(database):
    with pytest.raises(TivorError) as err:
        _compare(str(uuid.uuid4()))
    assert err.value.reason == "NOT_FOUND"


def test_task3_can_run_inside_the_same_transaction_as_task2(cworld):
    """Task 3 writes nothing and takes no lock, so it cannot hit the audit-lock wait that two Task 2 calls can."""
    w, _ = cworld
    with connect() as conn:
        run = fm.calculate_metrics(conn, w.job_id, 1, metric_ids=["revenue_growth_pct"])
        c = t3.compare_periods(conn, run.run_id)
    assert _row(c, "revenue_growth_pct", "FY2023").status == "calculated"
