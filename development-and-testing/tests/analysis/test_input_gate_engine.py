"""The analysis input gate inside the job engine (02 §9.3): step 10's definition asks the gate in the tick's own
transaction, waits for a person on REVIEW, stays blocked on FAIL, never passes on its own (on PASS it posts the blind
analysis and waits for the AI work; development-and-testing/tests/analysis/test_analyse_step_work.py covers the rest), records a decision
only when it changes, and a gate that cannot decide never breaks the tick.
Needs DATABASE_URL. Synthetic data only.
"""

from __future__ import annotations

import uuid

import pytest

from pg import storage
from pg.analysis.input_gate import GateRequest, current_decision
from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from services.orchestrator.steps_registry import STEP_DEFS

DEFS = {"10": AnalyseStep()}


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


@pytest.fixture()
def job(world):
    _sql("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (world.job_id,))
    with connect() as conn:
        engine.start_job(conn, world.job_id)
    return world


def _tick(w) -> bool:
    with connect() as conn:
        return engine.tick(conn, w.job_id, DEFS)


def _settle(w) -> None:
    for _ in range(10):
        if not _tick(w):
            return
    raise AssertionError("the engine kept changing the job")


def _step10(w) -> tuple:
    return _sql("""SELECT status::text, coalesce(escalation_note, '') FROM job_steps WHERE job_id = %s AND step_no = 10 AND sub_step IS NULL
                     AND file_id IS NULL AND area_key IS NULL""", (w.job_id,))[0]


def _decisions(w) -> list[str]:
    return [r[0] for r in _sql("""SELECT g.outcome FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                  WHERE s.job_id = %s AND g.gate_key = 'G10-input' ORDER BY g.attempt""",
                               (w.job_id,))]


def _last_step_audit(w, status: str) -> str:
    return _sql("""SELECT reason FROM audit_events WHERE job_id = %s AND action = %s ORDER BY seq DESC LIMIT 1""",
                (w.job_id, f"step.{status}"))[0][0]


def _question(w):
    _sql("""INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                   conservative_option, status)
            VALUES (%s, %s, %s, 'fork', 9, 1, %s, 'A', 'open')""",
         (w.job_id, w.client_id, f"fork-{uuid.uuid4().hex[:6]}", b"synthetic question"))


def test_step_10_is_registered_with_the_engine():
    assert isinstance(STEP_DEFS.get("10"), AnalyseStep)


def test_a_pass_opens_analysis_but_the_step_never_passes_on_its_own(job):
    _settle(job)
    status, note = _step10(job)
    assert status == "waiting_ai"                    # the blind analysis of version 1 waits for an AI session
    assert _tasks(job) == [("analyse_blind", 1, "queued")]
    assert set(_decisions(job)) == {"pass"}          # posting runs the gate again for that version


def test_an_unchanged_decision_is_not_recorded_again(job):
    _settle(job)
    before = _decisions(job)
    for _ in range(3):
        assert _tick(job) is False                  # nothing changed: no new row, no new audit
    assert _decisions(job) == before


def test_review_waits_for_a_person_and_moves_on_once_settled(job):
    _question(job)
    _settle(job)
    status, note = _step10(job)
    assert status == "waiting_person" and "question" in _last_step_audit(job, "waiting_person")
    assert _sql("SELECT status::text FROM jobs WHERE id = %s", (job.job_id,))[0][0] == "waiting_human"
    _sql("DELETE FROM questions WHERE job_id = %s", (job.job_id,))
    _settle(job)
    assert _step10(job)[0] == "waiting_ai" and _decisions(job)[:2] == ["review", "pass"]


def test_fail_blocks_with_the_gates_reason(job):
    _sql("""INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                      engine_sql_sha, engines_equal, xtests_passed, registry_sha)
            SELECT job_id, client_id, 2, fact_store_id, sha256, r2_key, engine_py_sha, engine_sql_sha, true, true,
                   registry_sha FROM efm_versions WHERE id = %s""", (job.model_id,))
    _settle(job)                                     # the job still points at version 1, but version 2 exists
    status, note = _step10(job)
    assert status == "working" and note.startswith("blocked: Analysis is blocked for version 1")
    assert _decisions(job) == ["fail"]


def test_no_locked_model_yet_waits_without_asking_the_gate(job):
    _sql("UPDATE jobs SET current_efm_id = NULL WHERE id = %s", (job.job_id,))
    _settle(job)
    status, note = _step10(job)
    assert status == "working" and "No locked model" in note and _decisions(job) == []


def test_a_gate_that_cannot_decide_never_breaks_the_tick(job, monkeypatch):
    def broken(key):
        raise OSError("storage down")

    working = storage.get_bytes
    monkeypatch.setattr(storage, "get_bytes", broken)
    _settle(job)                                     # completes and commits: the failure stayed in a savepoint
    status, note = _step10(job)
    assert status == "working" and "could not run" in note and _decisions(job) == []
    monkeypatch.setattr(storage, "get_bytes", working)   # storage is back (undo() would also drop the fixtures')
    _settle(job)
    assert _decisions(job)[0] == "pass" and set(_decisions(job)) == {"pass"}


def test_current_decision_records_only_on_change(world):
    with connect() as conn:
        first = current_decision(conn, GateRequest(world.job_id, 1))
    with connect() as conn:
        again = current_decision(conn, GateRequest(world.job_id, 1))
    assert first.admitted and again.admitted and again.gate_result_id == first.gate_result_id
    _question(world)
    with connect() as conn:
        changed = current_decision(conn, GateRequest(world.job_id, 1))
    assert changed.status == "REVIEW" and changed.gate_result_id != first.gate_result_id
    assert _decisions(world) == ["pass", "review"]


# --- posting analysis work from inside a tick (the engine has already written audit rows in that transaction) -----

ANALYSE_SPEC = dict(kind="analyse", role_class="worker", vendor_required="claude", input_slice_ids=[],
                    prompt_id="analyse", prompt_version="v2", schema_id="analyst_tree", schema_version="v2",
                    model_tier="judgment", priority=100)


class PostsAnalysis(AnalyseStep):
    """What step 10 does once the analysis briefs exist: the work for the admitted version."""

    def analysis_tasks(self, ctx, version):
        return [dict(ANALYSE_SPEC, efm_version=version)]


def _tasks(w) -> list[tuple]:
    return _sql("SELECT kind, efm_version, status::text FROM tasks WHERE job_id = %s", (w.job_id,))


def test_analysis_work_is_posted_from_a_tick_for_the_admitted_version(job):
    with connect() as conn:
        engine.tick(conn, job.job_id, {"10": PostsAnalysis()})
    assert _tasks(job) == [("analyse", 1, "queued")]
    assert _step10(job)[0] in ("waiting_ai", "working")


def test_no_analysis_work_is_posted_while_the_gate_does_not_pass(job):
    _question(job)
    with connect() as conn:
        engine.tick(conn, job.job_id, {"10": PostsAnalysis()})
    assert _tasks(job) == []


def test_posting_inside_a_transaction_that_wrote_the_audit_log_decides_in_that_transaction(job):
    from pg.audit import append
    from pg.core.errors import TivorError
    from services.orchestrator.queue import post_task

    with connect() as conn:
        append(conn, actor_kind="code", channel="code", action="test.before_post", outcome="ok", job_id=job.job_id)
        task_id = post_task(conn, job_id=job.job_id, step_no=10, efm_version=1, **ANALYSE_SPEC)
    assert _tasks(job) == [("analyse", 1, "queued")] and task_id
    _question(job)
    with connect() as conn:
        append(conn, actor_kind="code", channel="code", action="test.before_post", outcome="ok", job_id=job.job_id)
        with pytest.raises(TivorError) as err:
            post_task(conn, job_id=job.job_id, step_no=10, efm_version=1, **ANALYSE_SPEC)
        assert err.value.reason == "REFUSED_STAGE_LOCKED"
    assert len(_tasks(job)) == 1
