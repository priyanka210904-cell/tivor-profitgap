"""#41 pg_compute_status and #38 pg_freeze_prepare -> pg_freeze, with their web twins (02 §19 `compute.status`
GET /api/jobs/{job_id}/compute, `freeze.redo` POST /api/jobs/{job_id}/refreeze; U7: one implementation, both callers).

Freeze (CLAUDE.md §9.2 item 39; 04 §3.18 step 6): locking is automatic; a re-lock is allowed only after a person's
escalation decision at step 6, only for the job owner or an admin, through prepare -> the person's Confirm (a model
call to the commit is refused with NONCE_MISSING), audited. It re-opens the step-6 row through the engine
(engine.rerun, reason `refreeze`); step 6's own gate then decides again: nothing passes by default.
"""

from __future__ import annotations

import json

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api.deps import WebUser
from services.api.routes import escalations as esc_routes
from services.orchestrator import compute_status, engine
from services.orchestrator.engine import GateResult
from services.orchestrator.steps78 import FreezeStep
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job)
from tests.mcp.test_questions_tools import _accept, _call
from tests.mcp.test_queue import _reason


class _FailingFreeze:
    """Step 6 whose gate fails: a freeze failure is a bug, so the row stops after its one try (04 §2.4)."""
    key = "6"

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        return GateResult.failed([{"check_id": "merkle_root_recomputed", "pass": False, "evidence_key": "test",
                                   "note": "planted: the fingerprint does not recompute"}])


def _user(email: str) -> tuple[str, tuple[str, ...]]:
    with connect() as conn:
        uid, roles = conn.execute("SELECT id::text, roles::text[] FROM users WHERE email = %s", (email,)).fetchone()
    return uid, tuple(roles)


def _web(email: str) -> WebUser:
    uid, roles = _user(email)
    return WebUser(user_id=uid, email=email, display_name="t", roles=roles)


def _row6(job_id: str) -> tuple:
    with connect() as conn:
        return conn.execute("""SELECT status::text, rerun_reason, max_attempts FROM job_steps WHERE job_id = %s
                               AND step_no = 6 AND sub_step IS NULL AND file_id IS NULL""", (job_id,)).fetchone()


@pytest.fixture()
def owned(person):      # noqa: F811
    """The person owns the job; steps 0-5 passed, the clock started (other owners' steps)."""
    email, job_id = person
    uid, _ = _user(email)
    with connect() as conn:
        conn.execute("UPDATE jobs SET owner_id = %s, clock_started_at = now() WHERE id = %s", (uid, job_id))
        engine.start_job(conn, job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                        AND sub_step IS NULL AND step_no <= 5""", (job_id,))
    return email, job_id


def _escalate_step6(job_id: str) -> None:
    for _ in range(5):
        with connect() as conn:
            if not engine.tick(conn, job_id, defs={"6": _FailingFreeze()}):
                break
    assert _row6(job_id)[0] == "escalated"


# ---------------------------------------------------------------- #38 freeze.redo

def test_refreeze_is_refused_when_locking_is_automatic(mcp_url, owned):
    email, job_id = owned
    assert _row6(job_id)[0] == "locked"                       # no escalation at step 6: nothing to decide
    r = _call(mcp_url, email, "pg_freeze_prepare", {"job_id": job_id}, elicit=_accept())
    assert _reason(r) == "REFUSED_STAGE_LOCKED"
    with pytest.raises(TivorError) as e:
        esc_routes.freeze_redo(job_id, user=_web(email), key="k-refused-1")
    assert e.value.reason == "REFUSED_STAGE_LOCKED"


def test_step6_escalation_offers_report_bug_or_refreeze(owned):
    _, job_id = owned
    _escalate_step6(job_id)
    with connect() as conn:
        choices = conn.execute("""SELECT e.choices FROM escalations e JOIN job_steps s ON s.id = e.job_step_id
                                  WHERE e.job_id = %s AND s.step_no = 6""", (job_id,)).fetchone()[0]
    assert list(choices) == ["report_bug", "refreeze"]        # 04 §3.18, step 6 row


def test_a_model_cannot_commit_and_only_the_owner_or_an_admin_may_prepare(mcp_url, owned):
    email, job_id = owned
    _escalate_step6(job_id)
    assert _reason(_call(mcp_url, email, "pg_freeze",
                         {"intent_id": "00000000-0000-4000-8000-000000000999"})) == "NONCE_MISSING"
    with connect() as conn:                                   # someone else's job: not the owner, not an admin
        conn.execute("UPDATE jobs SET owner_id = (SELECT id FROM users WHERE email <> %s AND NOT ('admin' = ANY(roles)) "
                     "AND id <> (SELECT reviewer_id FROM jobs WHERE id = %s) LIMIT 1) WHERE id = %s",
                     (email, job_id, job_id))                 # never the job's reviewer (owner <> reviewer, maker-checker)
    assert _reason(_call(mcp_url, email, "pg_freeze_prepare", {"job_id": job_id}, elicit=_accept())) == "REFUSED_ROLE"
    assert _row6(job_id)[0] == "escalated"                    # nothing changed


def test_after_the_persons_decision_step6_runs_again_through_its_own_gate(mcp_url, owned):
    """The confirmed request records the person's `refreeze` decision on the step-6 card, closes it, audits it, and
    re-opens step 6 (ready, reason refreeze, one more try). With no locked files in this job, step 6's own gate (the
    stand-in) does not pass: it waits, never passes by default."""
    email, job_id = owned
    _escalate_step6(job_id)
    r = _call(mcp_url, email, "pg_freeze_prepare", {"job_id": job_id}, elicit=_accept())
    assert not r.is_error, r
    status, reason, max_attempts = _row6(job_id)
    assert (status, reason, max_attempts) == ("ready", "refreeze", 2)
    with connect() as conn:
        kinds = [k for (k,) in conn.execute("SELECT kind FROM human_decisions WHERE job_id = %s", (job_id,))]
        closed = conn.execute("SELECT closed_at IS NOT NULL FROM escalations WHERE job_id = %s", (job_id,)).fetchone()[0]
        audits = [a for (a,) in conn.execute("SELECT action FROM audit_events WHERE job_id = %s AND action = "
                                            "'freeze.redo'", (job_id,))]
    assert kinds == ["refreeze"] and closed and audits == ["freeze.redo"]
    for _ in range(5):
        with connect() as conn:                               # the stand-in step 6: no locked files, so it waits
            if not engine.tick(conn, job_id, defs={"6": FreezeStep()}):
                break
    assert _row6(job_id)[0] in ("working", "waiting_ai")      # blocked: no passed freeze in the job's files
    # once done, the same request is refused again: the card is decided and step 6 is no longer stopped
    assert _reason(_call(mcp_url, email, "pg_freeze_prepare", {"job_id": job_id}, elicit=_accept())) \
        == "REFUSED_STAGE_LOCKED"


def test_web_refreeze_after_report_bug(owned):
    """The person first chose `report_bug` (the job holds); once the cause is fixed, the web action records a
    `refreeze` decision naming that card and step 6 runs again."""
    email, job_id = owned
    _escalate_step6(job_id)
    uid, _ = _user(email)
    with connect() as conn:
        esc = conn.execute("SELECT id::text FROM escalations WHERE job_id = %s", (job_id,)).fetchone()[0]
        engine.decide_escalation(conn, esc, decided_by=uid, kind="report_bug", via="web")
    assert _row6(job_id)[0] == "escalated"                    # report_bug: the job holds
    out = json.loads(esc_routes.freeze_redo(job_id, user=_web(email), key="k-refreeze-web-1").body)
    assert out["rerun_reason"] == "refreeze" and _row6(job_id)[0] == "escalated"   # recorded; the web role may not
    with connect() as conn:                                   # write job_steps (02 §5.3): the engine applies it
        assert engine.apply_decided(conn, job_id) == ["refreeze"]
    assert _row6(job_id)[:2] == ("ready", "refreeze")
    with connect() as conn:
        rows = conn.execute("SELECT kind, payload_enc, via FROM human_decisions WHERE job_id = %s ORDER BY decided_at",
                            (job_id,)).fetchall()
    assert [(k, v) for k, _, v in rows] == [("report_bug", "web"), ("refreeze", "web")]
    assert json.loads(bytes(rows[1][1]))["escalation_id"] == esc


# ---------------------------------------------------------------- #41 compute.status

def test_compute_status_before_step8_ran(mcp_url, owned):
    email, job_id = owned
    r = _call(mcp_url, email, "pg_compute_status", {"job_id": job_id})
    assert not r.is_error, r
    st = r.structured_content["status"]
    assert st["ran"] is False and st["status"] == "locked" and "figures" not in st


def test_compute_status_is_the_web_routes_view_of_the_jobs_step8(mcp_url, owned, tmp_path, monkeypatch):
    """A job whose files hold a passed step 8 (the sample run by the file runner): chat shows exactly the web
    route's view of the same files (U7), both calculations agree, and every headline figure is a display string."""
    from tests.steps78.helpers import job_through_step7
    from pg.efm.step8 import run_step8
    from scripts import sample_steps as S

    email, job_id = owned
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path))
    job_dir, _, _, r7 = job_through_step7(tmp_path)
    assert r7["status"] == "passed"
    assert run_step8(job_dir, replay_dir=S.SAMPLE / "replay")["status"] == "passed"
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        job_dir.rename(job_dir.parent / code)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND step_no = 8 AND sub_step IS NULL
                        AND file_id IS NULL""", (job_id,))
    r = _call(mcp_url, email, "pg_compute_status", {"job_id": job_id})
    assert not r.is_error, r
    chat = r.structured_content["status"]
    assert chat == compute_status.view(tmp_path / "jobs" / code, "passed")          # the web route's function
    assert chat["ran"] is True and chat["both_agree"] is True
    assert all(c["display"] and c["trust"] for row in chat["headline"] for c in row["cells"].values())
    with connect() as conn:                                   # an answer after step 8: never shown as current
        conn.execute("""UPDATE job_steps SET status = 'stale' WHERE job_id = %s AND step_no = 8 AND sub_step IS NULL
                        AND file_id IS NULL""", (job_id,))
    assert _call(mcp_url, email, "pg_compute_status", {"job_id": job_id}).structured_content["status"]["ran"] is False

