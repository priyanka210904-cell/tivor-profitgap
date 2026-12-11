"""The quarterly re-check's actions, shared by the web routes (services/api/routes/rediagnosis.py) and the chat tools
(services/mcp/tools/rediagnosis.py), so both doors give the same answers (U7).

    plan_view(conn, client_id)                                  the client's plan and its prepared drafts
    report_view(conn, job_id)                                   the before-and-after report record and its checks
    restatement_check(conn, user_id, roles, job_id, metric_id, period)   who may confirm, and what
    restatement_apply(conn, user_id, roles, job_id, metric_id, period)   H-3: a person confirms; both values stay
    recheck_target(conn, client_id, recheck_of_job_id)          the job a new re-check follows (web and chat start)
    restart_check(conn, user_id, roles, client_id)              who may restart a lapsed plan, and what it does
    restart_apply(conn, user_id, roles, client_id)              owner decision 2026-12-02: a person restarts it
"""

from __future__ import annotations

from typing import Any

from pg.core.errors import TivorError, not_found

PLAN_NONE = "No delivered job yet: the quarterly re-check starts after the first delivery."
REPORT_NONE = "The before-and-after report is made when this re-check job is approved."
PDF_NOT_HERE = "not rendered here: needs WeasyPrint (server image)"


def recheck_target(conn, client_id: str, recheck_of_job_id: str | None) -> str | None:
    """Starting a quarterly re-check (11 §7.8; change request A-12): the earlier job must be a delivered job of the
    same client. Returns its id, None when no re-check was asked for, or raises the same refusal on web and chat.
    One rule for both ways a re-check is started: pg.prescribe.lastcheck.check_recheck_of (merged 2026-12-03)."""
    from pg.prescribe.lastcheck import check_recheck_of

    return check_recheck_of(conn, client_id, recheck_of_job_id)


def plan_view(conn, client_id: str) -> dict[str, Any]:
    from pg.rediagnosis.plans import prepared

    row = conn.execute(
        """SELECT p.id::text, p.state, p.next_due, p.baseline_job_id::text, j.code, p.nudges_sent, p.lapsed_at,
                  p.recheck_job_id::text, p.prepared_enc IS NOT NULL, p.restart_offered_at, p.restarted_at
             FROM rediag_plans p JOIN jobs j ON j.id = p.baseline_job_id
            WHERE p.client_id = %s AND p.state <> 'paused' ORDER BY p.created_at DESC LIMIT 1""",
        (client_id,)).fetchone()
    if row is None:
        return {"client_id": client_id, "plan": None, "note": PLAN_NONE}
    plan = dict(zip(("id", "state", "next_due", "baseline_job_id", "baseline_job_code", "nudges_sent", "lapsed_at",
                     "recheck_job_id", "prepared", "restart_offered_at", "restarted_at"), row))
    plan["next_due"] = plan["next_due"].isoformat()
    for k in ("lapsed_at", "restart_offered_at", "restarted_at"):
        plan[k] = plan[k].isoformat() if plan[k] else None
    plan["can_restart"] = plan["state"] == "lapsed"
    drafts = prepared(conn, plan["id"]) if plan["prepared"] else None
    return {"client_id": client_id, "plan": plan, "drafts": drafts, "email_note": "We never send it; you do."}


def report_view(conn, job_id: str) -> dict[str, Any]:
    row = conn.execute(
        """SELECT id::text, encode(efm_sha256_before, 'hex'), encode(efm_sha256_after, 'hex'), pdf_r2_key IS NOT NULL,
                  checks, created_at, xlsx_r2_key IS NOT NULL
             FROM before_after_reports WHERE job_id = %s ORDER BY created_at DESC LIMIT 1""",
        (job_id,)).fetchone()
    if row is None:
        return {"job_id": job_id, "report": None, "note": REPORT_NONE}
    rep = dict(zip(("id", "fingerprint_before", "fingerprint_after", "pdf", "checks", "created_at", "excel"), row))
    rep["created_at"] = rep["created_at"].isoformat()
    rep["pdf"] = "ready" if rep["pdf"] else PDF_NOT_HERE
    rep["excel"] = "ready" if rep["excel"] else "No Excel copy for this report."
    return {"job_id": job_id, "report": rep}


def _job(conn, job_id: str) -> tuple[str, str, str, str | None]:
    row = conn.execute("SELECT id::text, client_id::text, owner_id::text, reviewer_id::text FROM jobs WHERE id::text = %s",
                       (str(job_id),)).fetchone()
    if row is None:
        raise not_found("job")
    return row


def restatement_check(conn, user_id: str, roles, job_id: str, metric_id: str, period: str) -> dict[str, Any]:
    jid, client_id, owner, reviewer = _job(conn, job_id)
    if user_id not in (owner, reviewer) and "admin" not in set(roles or ()):
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job, its reviewer or an admin "
                         "confirms a restatement.", "Ask one of them to confirm it.")
    row = conn.execute("""SELECT value_before::text, value_after::text FROM rediag_restatements
                          WHERE job_id = %s AND metric_id = %s AND period = %s AND confirmed_by IS NULL""",
                       (jid, metric_id, period)).fetchone()
    if row is None:
        raise not_found("restatement waiting for a person")
    return {"job_id": jid, "client_id": client_id, "before": row[0], "after": row[1],
            "summary": f"Confirm that {metric_id} for {period} changed from {row[0]} to {row[1]} in this quarter's "
                       "records. Both values stay on record."}


def restatement_apply(conn, user_id: str, roles, job_id: str, metric_id: str, period: str) -> dict[str, Any]:
    info = restatement_check(conn, user_id, roles, job_id, metric_id, period)
    conn.execute("""UPDATE rediag_restatements SET confirmed_by = %s, confirmed_at = now()
                    WHERE job_id = %s AND metric_id = %s AND period = %s AND confirmed_by IS NULL""",
                 (user_id, info["job_id"], metric_id, period))
    conn.execute("SELECT pg_notify('job_changed', %s)", (info["job_id"],))     # step 10's gate looks again
    return {"job_id": info["job_id"], "metric_id": metric_id, "period": period, "before": info["before"],
            "after": info["after"], "confirmed": True}


RESTART_SUMMARY = ("Restart quarterly tracking for {client}. The next re-check falls due {days} days after the next "
                   "fiscal quarter closes, counted from today. Nothing is sent to the client.")


def restart_check(conn, user_id: str, roles, client_id: str) -> dict[str, Any]:
    """Owner decision 2026-12-02 ("ask a person"): only a lapsed plan restarts, and only when the person who ran the
    delivered job or an admin says so. Never by itself."""
    import re

    if not re.fullmatch(r"[0-9a-fA-F-]{36}", client_id or ""):
        raise not_found("client")
    row = conn.execute(
        """SELECT p.id::text, p.state, j.owner_id::text, c.name FROM rediag_plans p
             JOIN jobs j ON j.id = p.baseline_job_id JOIN clients c ON c.id = p.client_id
            WHERE p.client_id = %s AND p.state <> 'paused' ORDER BY p.created_at DESC LIMIT 1""",
        (client_id,)).fetchone()
    if row is None:
        raise not_found("quarterly plan")
    plan_id, state, owner, name = row
    if user_id != owner and "admin" not in set(roles or ()):
        raise TivorError("refused", "REFUSED_ROLE", "Only the person who ran the delivered job or an admin restarts "
                         "quarterly tracking.", "Ask one of them to restart it.")
    if state != "lapsed":
        raise TivorError("changed", "VERSION_MOVED", "Quarterly tracking for this client has not lapsed, so there "
                         "is nothing to restart.", "Open the client's plan to see when the next re-check is due.")
    days = conn.execute("SELECT value FROM settings WHERE key = 'rediag_close_days'").fetchone()
    return {"plan_id": plan_id, "client_id": client_id,
            "summary": RESTART_SUMMARY.format(client=name, days=int(days[0]) if days else 15)}


def restart_apply(conn, user_id: str, roles, client_id: str) -> dict[str, Any]:
    info = restart_check(conn, user_id, roles, client_id)
    conn.execute(
        """UPDATE rediag_plans SET state = 'scheduled', lapsed_at = NULL, due_notified_at = NULL, nudges_sent = 0,
                  restart_offered_at = NULL, restarted_at = now(), restarted_by = %s
            WHERE id = %s AND state = 'lapsed'""", (user_id, info["plan_id"]))
    return {"client_id": client_id, "plan_id": info["plan_id"], "state": "scheduled", "restarted": True}
