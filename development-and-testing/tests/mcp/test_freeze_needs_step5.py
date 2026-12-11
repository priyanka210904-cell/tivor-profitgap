"""06 S-14 and X-10: the numbers cannot be locked (step 6) while step 5 has not passed, through the web route or chat.

S-14: `pg_freeze` is refused before step 5 passes. X-10: while step 5 is escalated (money that does not tie, §9.2 item
55) the job cannot reach step 6 by any door: the engine keeps step 6 locked, and the re-lock request
(`pg_freeze_prepare` / POST /api/jobs/{job_id}/refreeze, one implementation, U7) is refused. The second test covers
the case the step-6 guard alone would miss: step 6 was escalated earlier, then step 5 went back (a late file or a
send-back, §9.2 items 35 and 93); a re-lock must wait for step 5 again (W6, stages lock in order).
"""

from __future__ import annotations

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api.routes import escalations as esc_routes
from services.orchestrator import engine
from tests.mcp.test_compute_freeze_tools import _escalate_step6, _row6, _user, _web
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job)
from tests.mcp.test_questions_tools import _accept, _call
from tests.mcp.test_queue import _reason


def _row5(job_id: str) -> str:
    with connect() as conn:
        return conn.execute("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 5
                               AND sub_step IS NULL AND file_id IS NULL""", (job_id,)).fetchone()[0]


def _set5(job_id: str, status: str) -> None:
    with connect() as conn:
        conn.execute("""UPDATE job_steps SET status = %s WHERE job_id = %s AND step_no = 5 AND sub_step IS NULL
                        AND file_id IS NULL""", (status, job_id))


@pytest.fixture()
def owned_at5(person):      # noqa: F811
    """The person owns the job; steps 0-4 passed, the clock started; step 5 is set by each test."""
    email, job_id = person
    uid, _ = _user(email)
    with connect() as conn:
        conn.execute("UPDATE jobs SET owner_id = %s, clock_started_at = now() WHERE id = %s", (uid, job_id))
        engine.start_job(conn, job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                        AND sub_step IS NULL AND step_no <= 4""", (job_id,))
    return email, job_id


def _refused_everywhere(mcp_url, email: str, job_id: str, key: str) -> None:
    r = _call(mcp_url, email, "pg_freeze_prepare", {"job_id": job_id}, elicit=_accept())
    assert _reason(r) == "REFUSED_STAGE_LOCKED", r
    with pytest.raises(TivorError) as e:
        esc_routes.freeze_redo(job_id, user=_web(email), key=key)
    assert e.value.reason == "REFUSED_STAGE_LOCKED"


def test_x10_step5_escalated_the_job_cannot_reach_step6(mcp_url, owned_at5):
    email, job_id = owned_at5
    _set5(job_id, "escalated")
    with connect() as conn:
        engine.tick(conn, job_id)
    assert _row6(job_id)[0] == "locked"                   # the engine does not open it
    _refused_everywhere(mcp_url, email, job_id, "k-s14-esc")
    assert (_row5(job_id), _row6(job_id)[0]) == ("escalated", "locked")    # nothing moved


def test_s14_a_relock_waits_when_step5_went_back_after_step6_escalated(mcp_url, owned_at5):
    email, job_id = owned_at5
    _set5(job_id, "passed")
    _escalate_step6(job_id)                               # a step-6 card is open: re-lock would be allowed now
    _set5(job_id, "ready")                                # then step 5 goes back (a late file, a send-back)
    _refused_everywhere(mcp_url, email, job_id, "k-s14-back")
    assert _row6(job_id)[0] == "escalated"                # the card stays for the person; nothing locked
