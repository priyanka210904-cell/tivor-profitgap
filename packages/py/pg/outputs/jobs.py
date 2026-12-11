"""Small shared reads: one job, one job-level step row, the stage-lock refusal."""

from __future__ import annotations

import uuid
from typing import Any

from pg.core.errors import TivorError, not_found

JOB_KEYS = ("id", "client_id", "code", "owner_id", "reviewer_id", "status", "delivered_at", "current_efm_id")
DONE = ("passed", "passed_marked", "skipped")            # services/orchestrator/engine.py DONE
NOT_STARTED = ("locked",)
DELIVERED = ("delivered", "recalled", "archived")
AFTER_APPROVAL = ("approved", "shipping") + DELIVERED


def is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError):
        return False


def load_job(conn, job_id: str, *, lock: bool = False) -> dict:
    """The job as a dict, or NOT_FOUND (a purged job is never found)."""
    if not is_uuid(job_id):
        raise not_found("job")
    row = conn.execute(
        f"""SELECT id::text, client_id::text, code, owner_id::text, reviewer_id::text, status::text, delivered_at,
                   current_efm_id::text FROM jobs WHERE id = %s AND status <> 'purged'{' FOR UPDATE' if lock else ''}""",
        (str(job_id),)).fetchone()
    if row is None:
        raise not_found("job")
    return dict(zip(JOB_KEYS, row))


def split(key: str) -> tuple[int, str | None]:
    digits = "".join(c for c in key if c.isdigit())
    rest = key[len(digits):] or None
    return int(digits), rest


def step_row(conn, job_id: str, key: str) -> dict | None:
    """The job-level row of one step (no file, no area), e.g. key "13" or "12b"; None when the job has none."""
    step_no, sub = split(key)
    row = conn.execute(
        """SELECT id::text, status::text, attempt, finished_at FROM job_steps
           WHERE job_id = %s AND step_no = %s AND sub_step IS NOT DISTINCT FROM %s
             AND file_id IS NULL AND area_key IS NULL LIMIT 1""",
        (job_id, step_no, sub)).fetchone()
    return None if row is None else {"id": row[0], "status": row[1], "attempt": row[2], "finished_at": row[3]}


def step_status(conn, job_id: str, key: str) -> str | None:
    row = step_row(conn, job_id, key)
    return None if row is None else row["status"]


def step_done(conn, job_id: str, key: str) -> bool:
    return step_status(conn, job_id, key) in DONE


def step_reached(conn, job_id: str, key: str) -> bool:
    """The step's row exists and is no longer locked: every gate before it has passed (W6)."""
    status = step_status(conn, job_id, key)
    return status is not None and status not in NOT_STARTED


def stage_locked(message: str, fix: str) -> TivorError:
    return TivorError("refused", "REFUSED_STAGE_LOCKED", message, fix)


def not_ready(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "INPUTS_NOT_READY", message, fix)


def step_text(status: str | None) -> str:
    """A step status in plain words (05 §3.2: no internal words)."""
    return {None: "not started", "locked": "not started", "ready": "waiting to start", "working": "in progress",
            "waiting_ai": "waiting for AI work", "waiting_person": "waiting for a person", "testing": "being checked",
            "gating": "being checked", "passed": "passed", "passed_marked": "passed, with parts marked "
            "\"Couldn't verify\"", "failed": "did not pass", "retrying": "trying again", "escalated":
            "waiting for a person's decision", "stale": "will run again", "skipped": "not needed"}.get(status, status or "")
