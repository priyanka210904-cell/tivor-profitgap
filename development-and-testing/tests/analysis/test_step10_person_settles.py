"""Step 10 waits for a person, not for code, when every failing critical check before analysis is a person's to
settle (2026-11-20): the release of the checked numbers (A01-A05: a Reviewer or Admin who is not the job owner) and
required figures with no value (S09: step 10 asks the step-8 questions, hold / send back / go ahead, for a model
recorded before step 8 asked them). Anything else stays blocked. Code never answers for the person.
Needs DATABASE_URL (TEST_DATABASE_URL). Synthetic data only.
"""

from __future__ import annotations

import pytest

from pg.analysis.input_gate import release_for_analysis
from pg.db.connect import connect
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from tests.analysis import model_builder as mb
from tests.analysis.conftest import build_world, remove_world

DEFS = {"10": AnalyseStep()}
FORK = "8:S09:required_missing@revenue_invoiced@FY2021"


def _sql(statement: str, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _start(w):
    _sql("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
    with connect() as conn:
        engine.start_job(conn, w.job_id)
    return w


def _settle(w) -> None:
    for _ in range(10):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, DEFS):
                return
    raise AssertionError("the engine kept changing the job")


def _step10(w) -> tuple:
    return _sql("""SELECT status::text, coalesce(escalation_note, '') FROM job_steps WHERE job_id = %s
                   AND step_no = 10 AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (w.job_id,))[0]


def _last_waiting_note(w) -> str:
    return _sql("""SELECT reason FROM audit_events WHERE job_id = %s AND action = 'step.waiting_person'
                   ORDER BY seq DESC LIMIT 1""", (w.job_id,))[0][0]


@pytest.fixture()
def job(world):
    return _start(world)


@pytest.fixture()
def sales_missing_job(database, storage_dir, metrics_registry):
    doc = mb.base_doc()
    m = next(x for x in doc["metrics"] if x["id"] == "revenue_invoiced" and x["period"] == "FY2021")
    m.update(value=None, status="not_measurable", reason="no_printed_rate", tag=None)
    with connect() as conn:
        w = build_world(conn, doc)
    yield _start(w)
    with connect() as conn:
        conn.execute("DELETE FROM question_answers WHERE question_id IN (SELECT id FROM questions WHERE job_id = %s)",
                     (w.job_id,))
        conn.execute("DELETE FROM question_options WHERE question_id IN (SELECT id FROM questions WHERE job_id = %s)",
                     (w.job_id,))
        conn.execute("DELETE FROM client_keys WHERE client_id = %s", (w.client_id,))
        remove_world(conn, w)


def _answer(w, option: str, by: str | None) -> None:
    """A named person answers through the web's own code (pg.db.questions.answer_apply); with `by` None, an answer
    row with no person behind it (what code must never count)."""
    if by is None:
        _sql("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                SELECT id, client_id, %s, NULL, 'web' FROM questions WHERE job_id = %s AND fork_key = %s""",
             (option, w.job_id, FORK))
        return
    from types import SimpleNamespace
    from pg.db.questions import answer_apply
    qid = _sql("SELECT id::text FROM questions WHERE job_id = %s AND fork_key = %s", (w.job_id, FORK))[0][0]
    with connect() as conn:
        answer_apply(conn, SimpleNamespace(user_id=by, roles=["analyst"]), w.job_id, [{"q_id": qid, "choice": option}],
                     False, "web")


def test_no_release_waits_for_a_reviewer_and_their_release_opens_the_analysis(job):
    _sql("DELETE FROM human_decisions WHERE job_id = %s AND kind = 'release_for_analysis'", (job.job_id,))
    _settle(job)
    assert _step10(job)[0] == "waiting_person"
    assert "releases the checked numbers" in _last_waiting_note(job)
    with connect() as conn:
        with pytest.raises(Exception) as err:                 # the job owner cannot release their own job (W3)
            release_for_analysis(conn, job.job_id, 1, job.owner_id, via="web")
        assert getattr(err.value, "reason", "") == "REFUSED_MAKER_CHECKER"
    with connect() as conn:
        release_for_analysis(conn, job.job_id, 1, job.reviewer_id, via="web")
    _settle(job)
    assert _step10(job)[0] == "waiting_ai"


def test_a_missing_required_figure_asks_a_person_and_only_their_go_ahead_admits_it(sales_missing_job):
    w = sales_missing_job
    _settle(w)
    assert _step10(w)[0] == "waiting_person"
    assert "revenue_invoiced@FY2021" in _last_waiting_note(w)
    rows = _sql("SELECT kind, origin_step, status::text, conservative_option FROM questions WHERE job_id = %s "
                "AND fork_key = %s", (w.job_id, FORK))
    assert rows == [("gap", 8, "open", "A")]
    assert sorted(r[0] for r in _sql("""SELECT option_key FROM question_options o JOIN questions q
                                        ON q.id = o.question_id WHERE q.job_id = %s""", (w.job_id,))) == ["A", "B", "C"]
    _settle(w)                                                # asked once, never twice
    assert _sql("SELECT count(*) FROM questions WHERE job_id = %s", (w.job_id,))[0][0] == 1
    _answer(w, "C", None)                                     # code never answers for the person
    _settle(w)
    assert _step10(w)[0] == "waiting_person"
    _answer(w, "C", w.owner_id)                               # a named person goes ahead without it
    _settle(w)
    assert _step10(w)[0] == "waiting_ai"


def test_a_persons_send_back_fails_the_try(sales_missing_job):
    w = sales_missing_job
    _settle(w)
    _answer(w, "B", w.owner_id)
    _settle(w)
    assert _step10(w)[0] == "escalated"                      # each try fails, then a person decides (04 §2.4)


def test_the_blind_analysis_is_posted_when_the_locked_model_is_stored_encrypted(job):
    """Step 8 stores the model encrypted with the client's key (S3). Step 10 reads it through the gate's own reader
    when it builds the blind analysis; a plain storage read failed ("not UTF-8") and broke every tick (2026-11-20)."""
    from pg import storage
    from pg.crypto.envelope import encrypt_object
    from pg.crypto.keys import client_dek

    with connect() as conn:
        dek, version = client_dek(conn, job.client_id)
    plain = storage.get_bytes(job.model_key)
    storage.put_bytes(job.model_key, encrypt_object(dek, plain, key_version=version, bind=job.model_key))
    try:
        _settle(job)
        assert _step10(job)[0] == "waiting_ai"
        assert _sql("SELECT kind, status::text FROM tasks WHERE job_id = %s AND step_no = 10", (job.job_id,)) == \
            [("analyse_blind", "queued")]
    finally:
        _sql("DELETE FROM client_keys WHERE client_id = %s", (job.client_id,))
