"""Step 0 Client checklist through the job engine (04 §3 step 0, gate G0; services/orchestrator/checklist_step.py).

The code parts are tested in tests/checklist; this file runs the step the way the engine does: skipped when files
are attached, waiting ("blocked") with a reason while the client has no sources, then worker → code checks → a
separate tester → gate, with the draft stored for a person to send. A draft that breaks code's rules gets no tester
and costs a try. Submissions are recorded the way the submit pipeline leaves them (tests/prescribe/test_radar.py).
"""

from __future__ import annotations

import json
import uuid

import pytest

from pg.checklist.build import BEST, RECORDS, copy
from pg.db.connect import connect
from pg.storage import get_bytes
from services.api import mock
from services.api.routes.clients import SourceIn, add_sources
from services.orchestrator import engine
from services.orchestrator.checklist_step import ChecklistStep
from tests.orchestrator.test_engine import FakeStep, add_file
from tests.prescribe.test_radar import _accept

DEFS = {"0": ChecklistStep(), "1": FakeStep("1", ["person"])}      # step 1 never runs past here in these tests

BANK = SourceIn(kind="bank", system="bank", label="Current account ending 0001")
TALLY = SourceIn(kind="accounting", system="tally", label="Tally books")


@pytest.fixture(autouse=True)
def _cancel_test_jobs():
    yield
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'K0-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'K0-%' AND status <> 'cancelled'")


def _job(*sources: SourceIn) -> str:
    """A job created before its files arrive ("Ask the client first"), on its own synthetic client."""
    with connect() as conn:
        client = str(conn.execute(
            """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                    created_by)
               VALUES (%s, %s, 'IN', 'textiles', 'INR', 4, '{"grouping": "2-2-3", "decimal": ".", "date_order": "DMY"}',
                       true, %s) RETURNING id""",
            (f"C-K{uuid.uuid4().hex[:5].upper()}", "Sample Looms (synthetic test)", mock.ANALYST_ID)).fetchone()[0])
        add_sources(conn, client, list(sources), mock.ANALYST_ID)
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot)
               VALUES (%s, %s, %s, %s, %s, 'claude', 'waiting_files', %s::jsonb) RETURNING id""",
            (client, f"K0-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID, b"synthetic test problem",
             json.dumps({"retry_limit": {"default": 3, "write": 2}}))).fetchone()[0])
        engine.start_job(conn, job)
    return job


def _run(job: str) -> None:
    for _ in range(30):
        with connect() as conn:
            if not engine.tick(conn, job, DEFS):
                return


def _step0(job: str) -> tuple[str, int, str | None, str | None]:
    with connect() as conn:
        return conn.execute("""SELECT status::text, attempt, skip_reason, escalation_note FROM job_steps
                               WHERE job_id = %s AND step_no = 0 AND file_id IS NULL""", (job,)).fetchone()


def _open_tasks(job: str) -> dict[str, dict]:
    with connect() as conn:
        rows = conn.execute("""SELECT id::text, kind, differ_session_from FROM tasks
                               WHERE job_id = %s AND step_no = 0 AND status = 'queued'""", (job,)).fetchall()
    return {k: {"id": i, "differ": [str(x) for x in (d or [])]} for i, k, d in rows}


def _source_ids(job: str) -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute(
            """SELECT s.id::text FROM client_sources s JOIN jobs j ON j.client_id = s.client_id WHERE j.id = %s
               AND s.retired_at IS NULL ORDER BY s.added_at, s.id""", (job,)).fetchall()]


def _draft(job: str, *, body: str | None = None) -> dict:
    bank, tally = _source_ids(job)
    return {"subject": "Records for your review",
            "body": body or f"Hello,\n\n{BEST}\n\nPlease send:\n{RECORDS}\n\nThank you.",
            "per_system_lines": [
                {"system_id": bank, "line": "the bank's PDF statement and the Excel or CSV download"},
                {"system_id": tally, "line": "Tally as PDF and as an Excel or XML export"}]}


TESTER_OK = {"checklist": {k: {"verdict": "ok", "note": "Looked at every line."}
                           for k in ("covered", "two_formats", "no_figures", "not_misleading")},
             "findings": [], "verifications": [], "verdict": "pass", "basis": "Every line checked.",
             "model_self_report": "synthetic-test-model", "canaries_seen": []}


def _accept_task(task_id: str, payload: dict) -> None:
    with connect() as conn:
        _accept(conn, task_id, payload)


def test_a_job_started_with_files_skips_step_0():
    job = _job(BANK, TALLY)
    add_file(job)
    _run(job)
    status, _, reason, _ = _step0(job)
    assert (status, reason) == ("skipped", "files_attached")
    assert _open_tasks(job) == {}


def test_a_client_with_no_sources_waits_and_says_why_never_passes():
    job = _job()
    _run(job)
    status, _, _, note = _step0(job)
    assert status == "working" and note.startswith("blocked:") and "systems and bank accounts" in note
    assert _open_tasks(job) == {}


def test_draft_then_separate_check_then_the_draft_is_stored_for_a_person_to_send():
    job = _job(BANK, TALLY)
    _run(job)
    assert _step0(job)[0] == "waiting_ai"
    tasks = _open_tasks(job)
    assert set(tasks) == {"checklist_email"}
    _accept_task(tasks["checklist_email"]["id"], _draft(job))
    _run(job)
    tasks = _open_tasks(job)
    assert set(tasks) == {"checklist_test"}                     # the tester comes only after code's checks pass
    with connect() as conn:
        email_task = conn.execute("""SELECT id::text FROM tasks WHERE job_id = %s AND kind = 'checklist_email'""",
                                  (job,)).fetchone()[0]
    assert tasks["checklist_test"]["differ"] == [email_task]   # a separate session from the writer
    _accept_task(tasks["checklist_test"]["id"], TESTER_OK)
    _run(job)
    assert _step0(job)[0] == "passed"
    email = json.loads(get_bytes(f"jobs/{job}/checklist/email.json"))
    assert copy("best_practice_two_versions") in email["body"]   # word for word, put in by code
    assert BANK.label in email["body"] and TALLY.label in email["body"]
    assert len(json.loads(get_bytes(f"jobs/{job}/checklist/checklist.json"))) == 2


def test_a_draft_that_types_the_sentence_itself_gets_no_tester_and_costs_a_try():
    job = _job(BANK, TALLY)
    _run(job)
    typed = f"Hello,\n\n{copy('best_practice_two_versions')}\n\nPlease send:\n{RECORDS}\n\nThank you."
    _accept_task(_open_tasks(job)["checklist_email"]["id"], _draft(job, body=typed))
    _run(job)
    assert "checklist_test" not in _open_tasks(job)
    status, attempt, _, _ = _step0(job)
    assert attempt >= 2 and status in ("waiting_ai", "ready")  # a new try was posted for the writer
    with connect() as conn:
        failed = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.job_id = %s AND s.step_no = 0 AND NOT g.passed""", (job,)).fetchall()
    assert failed and any(c["check_id"] == "email_rules" for c in failed[0][0])
