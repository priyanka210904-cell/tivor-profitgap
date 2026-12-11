"""`freeze.redo` (02 §19: POST /api/jobs/{job_id}/refreeze; 03 tool #38 pg_freeze_prepare -> pg_freeze; CLAUDE.md
§9.2 item 39; 04 §3.18 step 6). One implementation for both callers (U7): the web route and the MCP human commit.

Locking the numbers (step 6) is automatic. This action exists only to lock them again after a person's escalation
decision at step 6, and is refused in every other case:

    check(conn, user_id, job_id)          # refuses, or returns {"client_id", "summary", "escalation_id", "after"}
    apply(conn, user_id, job_id, via)     # the decision and the re-run, in the caller's transaction

Allowed only when the job's step-6 row is stopped (`escalated`) with a step-6 escalation card, and only for the job
owner or an admin (engine.decide_escalation's rule). Two cases:

  - the card is still open: the person's decision is `refreeze` itself, recorded through engine.decide_escalation
    (a `human_decisions` row, the card closed), which makes step 6 run again;
  - the card was decided `report_bug` (the admin was asked to fix the cause; the job held): a new `refreeze`
    decision row is recorded, naming that card, and step 6 runs again.

What "runs again" means on this branch (no fake pass): engine.rerun gives the step-6 row one more try with
`rerun_reason = 'refreeze'` and status `ready`; the next engine tick runs step 6's own gate (steps78.FreezeStep, the
stand-in that passes only when the job's files hold a passed freeze, and records the locked data in
`fact_store_versions`), so a cause that was not fixed stops step 6 again. Steps 7 onward cannot have run while step 6
was stopped (W6), so nothing later is marked stale here; item 93's general stale machinery is not built on this
branch. Audited by the caller (the web route's run_action, or the MCP commit's intent rows) plus `freeze.redo`.
"""

from __future__ import annotations

import json
import uuid

from pg.audit import append
from pg.core.errors import TivorError
from services.orchestrator import engine

NOT_NOW = ("Locking the numbers again is only for after a person's decision on a stopped locking step. Locking is "
           "otherwise automatic.")


def _refused(message: str = NOT_NOW) -> TivorError:
    return TivorError("refused", "REFUSED_STAGE_LOCKED", message,
                      "Nothing to do now: the numbers are locked automatically when the reading steps pass.")


def check(conn, user_id: str, job_id: str) -> dict:
    try:
        uuid.UUID(str(job_id))
    except ValueError as e:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code.") from e
    job = engine._job(conn, job_id)
    roles = conn.execute("SELECT roles::text[] FROM users WHERE id = %s", (user_id,)).fetchone()
    if roles is None or (user_id != job["owner_id"] and "admin" not in roles[0]):
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin can lock the numbers again.",
                         "Ask the job owner or an admin.")
    if conn.execute("SELECT 1 FROM approvals WHERE job_id = %s AND decision = 'approved'", (job_id,)).fetchone():
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The job is signed off: its numbers can no longer change.",
                         "Start a new job to look at this again.")
    steps = engine._steps(conn, job_id)
    if not engine._prereqs_done(steps, "6"):          # 06 S-14, X-10: never before step 5 passes (W6, the engine's rule)
        raise _refused("Not every file has passed its checks yet: the numbers are locked only after they all have.")
    step = steps.get("6")
    if step is None or step["status"] != "escalated":
        raise _refused()
    esc = conn.execute(
        """SELECT e.id::text, e.closed_at IS NOT NULL, d.kind FROM escalations e
           LEFT JOIN human_decisions d ON d.id = e.decision_id
           WHERE e.job_step_id = %s ORDER BY e.opened_at DESC, e.id DESC LIMIT 1""", (step["id"],)).fetchone()
    if esc is None:
        raise _refused()
    esc_id, closed, decided = esc
    if closed and decided != "report_bug":
        raise _refused()
    after = "report_bug" if closed else "open_card"
    return {"client_id": job["client_id"], "escalation_id": esc_id, "after": after,
            "summary": "Lock this job's numbers again: the locking step runs once more through its own checks."}


def _decided_via(via: str) -> str:
    """human_decisions.via is web | panel | elicitation (0001); an MCP confirm without its door is the panel."""
    return via if via in ("web", "panel", "elicitation") else "panel"


def apply(conn, user_id: str, job_id: str, via: str) -> dict:
    info = check(conn, user_id, job_id)
    if info["after"] == "open_card":                 # the person's escalation decision is `refreeze` itself
        decision = engine.decide_escalation(conn, info["escalation_id"], decided_by=user_id, kind="refreeze",
                                            via=_decided_via(via), audit=False, apply=via != "web")
    else:                                            # after report_bug: the admin fixed the cause, the person decides
        job = engine._job(conn, job_id)
        step = engine._steps(conn, job_id)["6"]
        payload = json.dumps({"escalation_id": info["escalation_id"], "kind": "refreeze", "after": "report_bug"},
                             sort_keys=True).encode()
        decision = str(conn.execute(
            """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
               VALUES (%s, %s, 'refreeze', %s, %s, %s) RETURNING id""",
            (job_id, step["id"], payload, user_id, _decided_via(via))).fetchone()[0])
        if via == "web":                             # the web role may not write job_steps (02 §5.3): the
            conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))   # engine applies it on its next tick
        else:
            engine.rerun(conn, job, step, "refreeze")
    append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="freeze.redo", outcome="ok",
           user_id=user_id, job_id=job_id, client_id=info["client_id"], reason=info["after"])
    return {"job_id": job_id, "decision_id": decision, "step": "6", "status": "ready", "rerun_reason": "refreeze"}
