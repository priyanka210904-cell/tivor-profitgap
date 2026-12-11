"""Notification settings and the sign-off reminder (05 §12; 02 §19.5 `notifications.prefs`, `signoff.remind`).

MCP twins: #101 pg_notification_prefs_prepare -> pg_notification_prefs and #84 pg_signoff_remind. The web routes
(`/api/me/notifications`, `/api/jobs/{job_id}/signoff/remind`) are not built yet and can call these functions.

Honest state: Tivor sends no email yet (no email service is built), and no tool may send one (CLAUDE.md W11). The
email switches are stored for when system emails exist; in-app notices are always on. The reminder is an in-app
notice to the reviewer, with the job code only (no client name, no figures).
"""

from __future__ import annotations

from datetime import timedelta

from pg.audit import append
from pg.core.errors import TivorError
from pg.db.questions import is_uuid

# 05 §12: the five kinds, plus the kinds of the owner's second request (6.7.7; 02 owns notification_prefs.kind).
KINDS = ("questions_ready", "signoff_needed", "files_missing", "waiting_ai", "escalated",
         "build_check_waiting", "heads_up_digest", "opportunity_changed")
REMIND_HOURS = 4                     # 03 #84 and 05 §12: once per 4 hours per job


def _bad(problem: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", f"That notification setting is not allowed: {problem}.",
                      f"Use the kinds: {', '.join(KINDS)}, each with email on (true) or off (false).",
                      details={"field_errors": [{"field": "changes", "problem": problem}]})


def check_prefs(changes: dict) -> dict[str, bool]:
    if not isinstance(changes, dict) or not changes:
        raise _bad("nothing to change")
    for kind, on in changes.items():
        if kind not in KINDS:
            raise _bad(f"unknown kind {kind}")
        if not isinstance(on, bool):
            raise _bad(f"{kind} must be true or false")
    return dict(changes)


def prefs(conn, user_id: str) -> dict[str, bool]:
    found = dict(conn.execute("SELECT kind, email FROM notification_prefs WHERE user_id = %s", (user_id,)).fetchall())
    return {k: found.get(k, True) for k in KINDS}          # default: on (05 §12)


def save_prefs(conn, user_id: str, changes: dict) -> dict:
    for kind, on in check_prefs(changes).items():
        conn.execute("""INSERT INTO notification_prefs (user_id, kind, email) VALUES (%s, %s, %s)
                        ON CONFLICT (user_id, kind) DO UPDATE SET email = EXCLUDED.email""", (user_id, kind, on))
    return {"email": prefs(conn, user_id), "in_app": "always on",
            "note": "Saved. Tivor does not send emails yet; these switches apply once system emails exist."}


# ---- sign-off reminder -------------------------------------------------------------------------------------------

def _job(conn, job_id: str) -> tuple:
    row = conn.execute("""SELECT id::text, client_id::text, code, owner_id::text, reviewer_id::text, status::text
                          FROM jobs WHERE id = %s::uuid FOR UPDATE""", (job_id,)).fetchone() if is_uuid(job_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
    return row


def remind_signoff(conn, job_id: str, user_id: str, channel: str = "mcp") -> dict:
    """Remind the reviewer that a job waits for sign-off. Only the job owner; only while the job is in review (G14);
    at most once per 4 hours per job (counted from the audit log, so web and chat share the limit)."""
    jid, client_id, code, owner_id, reviewer_id, status = _job(conn, job_id)
    if user_id != owner_id:
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running this job can send this reminder.",
                         "Ask the person running the job.")
    if status != "in_review":
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This job is not waiting for sign-off.",
                         "You can remind the reviewer once the final checks have passed.")
    if reviewer_id is None:
        raise TivorError("not_found", "NOT_FOUND", "No reviewer was picked for this job.",
                         "Pick a reviewer on the job page first.")
    last = conn.execute("""SELECT max(at), now() FROM audit_events WHERE job_id = %s AND action = 'signoff.remind'
                           AND outcome = 'ok'""", (jid,)).fetchone()
    if last[0] is not None and last[1] - last[0] < timedelta(hours=REMIND_HOURS):
        nxt = last[0] + timedelta(hours=REMIND_HOURS)
        raise TivorError("rate_limited", "RATE_LIMITED", "The reviewer was reminded less than 4 hours ago.",
                         "You can remind them again later.", retryable=True,
                         details={"retry_after_s": str(max(1, int((nxt - last[1]).total_seconds()))),
                                  "next_allowed_at": nxt.isoformat()})
    conn.execute("""INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, %s, 'signoff_needed', %s)""",
                 (reviewer_id, jid, f"Reminder: job {code} is waiting for your sign-off."))
    append(conn, actor_kind="person", channel=channel, action="signoff.remind", outcome="ok", user_id=user_id,
           job_id=jid, client_id=client_id, reason="reminded the reviewer")
    now = last[1]
    return {"job_id": jid, "reminded": True, "email_sent": False,
            "next_allowed_at": (now + timedelta(hours=REMIND_HOURS)).isoformat(),
            "message": "We reminded the reviewer in Tivor. You can remind them again in 4 hours."}
