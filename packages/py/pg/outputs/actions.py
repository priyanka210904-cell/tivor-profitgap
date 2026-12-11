"""Three job-level actions a person confirms (02 §19.5; 03 §8.6 #50, §8.1 #97, #98). Each is a check (refuses a bad
request; changes nothing) and an apply (the change itself), so the MCP prepare -> commit pair and the web route run
the same code (U7):

    send_back_check / send_back_apply   signoff.sendBack        #50  eligible approver, gate G14 (CLAUDE.md §9.2 #23)
    withdraw_check / withdraw_apply     publications.withdraw   #97  the job owner or an admin, a delivered job
    cancel_check / cancel_apply         jobs.cancel             #98  admin, never after delivery

`user` is anything with `user_id` and `roles` (services/mcp/caller.py Caller, or the web session user).

Send back: an `approvals` row with decision `sent_back`, the chosen step and the note (no password: item 23); every
step from the chosen one on that already ran turns stale with reason `send_back` (services/orchestrator/rerun.py;
item 93); the job goes back to running; the job owner gets an in-app notice (job code only, no figures).
Withdraw: the live publication is marked withdrawn and the job recalled. Taking the files off the dashboard site is
publishing's work, which is not built yet; the answer says so. Cancel: the job is cancelled and its waiting AI work
is cancelled; nothing is deleted.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable

from pg.audit import append
from pg.core.errors import TivorError
from pg.crypto.envelope import encrypt_value
from pg.crypto.keys import client_dek
from pg.outputs import jobs as J

BACK_TO = (5, 10, 12)                       # 04 step 14: send-back re-opens step 5, 10 or 12
NOTE_MAX = 2000
CANCELLABLE = ("draft", "waiting_files", "running", "waiting_ai", "waiting_human", "escalated", "in_review")


def _reason(text: Any, what: str) -> str:
    text = (text or "").strip() if isinstance(text, str) else ""
    if not text:
        raise TivorError("invalid", "SCHEMA", f"Say why, in your own words: {what} needs a reason.",
                         "Add the person's reason and try again.")
    if len(text) > NOTE_MAX:
        raise TivorError("invalid", "SCHEMA", "That note is too long.", f"Keep it under {NOTE_MAX} characters.")
    return text


# --- #50 send back --------------------------------------------------------------------------------------------

def _eligible(conn, user, job: dict) -> None:
    from services.mcp.tools.signoff import check_eligible     # the one maker-checker rule (CLAUDE.md §9.2 #22)
    check_eligible(conn, user, job)


def send_back_check(conn, user, args: dict, *, eligible: Callable | None = None) -> dict:
    job = J.load_job(conn, args.get("job_id"))
    (eligible or _eligible)(conn, user, job)
    if job["status"] != "in_review":
        raise J.stage_locked("This job is not waiting for sign-off, so it cannot be sent back.",
                             "Send back is possible while the job waits for sign-off.")
    try:
        step = int(str(args.get("back_to_step")))
    except ValueError:
        step = -1
    if step not in BACK_TO:
        raise TivorError("invalid", "SCHEMA", "A job can be sent back to step 5 (reading), 10 (analysis) or 12 "
                         "(writing).", "Pick one of 5, 10 or 12.")
    note = _reason(args.get("reason"), "sending back")
    return {"client_id": job["client_id"], "job": job, "back_to_step": step, "note": note,
            "summary": f"Send job {job['code']} back to step {step} with your note: {note}"}


def _look_list_sha(conn, job_id: str, user_id: str) -> bytes:
    try:
        from pg.signoff import looklist     # the list the engine stored, else the same list built now (04 §16)
        return bytes.fromhex((looklist.current(conn, job_id) or looklist.build(conn, job_id))["look_list_sha256"])
    except Exception:           # the list is a record of what was shown; its absence never blocks a send-back
        return hashlib.sha256(json.dumps([]).encode()).digest()


def send_back_apply(conn, user, args: dict, via: str, *, eligible: Callable | None = None,
                    audit: bool = True) -> dict:
    """`audit`: False when the caller writes the action's audit row itself (the web route's run_action)."""
    info = send_back_check(conn, user, args, eligible=eligible)
    job, step, note = info["job"], info["back_to_step"], info["note"]
    efm = conn.execute("SELECT sha256 FROM efm_versions WHERE job_id = %s ORDER BY version DESC LIMIT 1",
                       (job["id"],)).fetchone()
    if efm is None:
        raise J.not_ready("This job has no locked numbers to send back from.", "Open the job page to check its state.")
    approval_id = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
    dek, _ = client_dek(conn, job["client_id"])
    note_enc = encrypt_value(dek, note.encode("utf-8"), table="approvals", column="note_enc", row_id=approval_id)
    conn.execute(
        """INSERT INTO approvals (id, job_id, client_id, reviewer_id, efm_sha256, look_list_sha256, decision,
                                  back_to_step, note_enc, via) VALUES (%s, %s, %s, %s, %s, %s, 'sent_back', %s, %s, %s)""",
        (approval_id, job["id"], job["client_id"], user.user_id, efm[0], _look_list_sha(conn, job["id"], user.user_id),
         step, note_enc, via))
    if via == "web":            # the web role may not write job_steps (02 §5.3): the step-14 engine pre-pass
        marked = []             # (services/orchestrator/signoff_step.py) marks them stale on its next tick
    else:
        from services.orchestrator import rerun                # the one stale primitive (item 93)
        marked = rerun.mark_stale(conn, job["id"], from_step=str(step), reason="send_back")
    conn.execute("UPDATE jobs SET status = 'running' WHERE id = %s", (job["id"],))
    conn.execute("""INSERT INTO notifications (user_id, job_id, kind, text) VALUES (%s, %s, 'sent_back', %s)""",
                 (job["owner_id"], job["id"], f"Job {job['code']} was sent back to step {step} with a note."))
    if audit:
        append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="signoff.sendBack",
               outcome="ok", user_id=user.user_id, job_id=job["id"], client_id=job["client_id"],
               reason=f"sent back to step {step}")
    conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    return {"job_id": job["id"], "approval_id": approval_id, "back_to_step": str(step),
            "steps_to_run_again": str(len(marked)), "owner_told": True}


# --- #97 withdraw ---------------------------------------------------------------------------------------------

def withdraw_check(conn, user, args: dict) -> dict:
    job = J.load_job(conn, args.get("job_id"))
    if user.user_id != job["owner_id"] and "admin" not in user.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the person running this job or an admin can take its "
                         "dashboard offline.", "Ask the person running the job or an admin.")
    live = conn.execute("SELECT id::text FROM publications WHERE job_id = %s AND status = 'live'",
                        (job["id"],)).fetchall()
    if job["status"] != "delivered" or not live:
        raise J.stage_locked("This job has no live dashboard to take offline.",
                             "Only a delivered job with a live dashboard can be withdrawn.")
    note = _reason(args.get("reason"), "withdrawing")
    return {"client_id": job["client_id"], "job": job, "publications": [r[0] for r in live], "note": note,
            "summary": f"Take the dashboard and playbook of job {job['code']} offline. Your reason: {note}"}


def withdraw_apply(conn, user, args: dict, via: str) -> dict:
    info = withdraw_check(conn, user, args)
    job = info["job"]
    conn.execute("""UPDATE publications SET status = 'withdrawn', withdrawn_at = now()
                    WHERE job_id = %s AND status = 'live'""", (job["id"],))
    conn.execute("UPDATE jobs SET status = 'recalled' WHERE id = %s", (job["id"],))
    append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="publications.withdraw",
           outcome="ok", user_id=user.user_id, job_id=job["id"], client_id=job["client_id"],
           reason=f"withdrawn: {info['note'][:200]}")
    conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    return {"job_id": job["id"], "withdrawn": str(len(info["publications"])), "job_state": "recalled",
            "note": "The publication is marked withdrawn, so Tivor no longer serves its figures. Removing the "
                    "pages from the dashboard site is part of publishing, which is not built yet."}


# --- #98 cancel -----------------------------------------------------------------------------------------------

def cancel_check(conn, user, args: dict) -> dict:
    if "admin" not in user.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only an admin can cancel a job.", "Ask an admin.")
    job = J.load_job(conn, args.get("job_id"))
    if job["status"] not in CANCELLABLE:
        raise J.stage_locked("This job cannot be cancelled: it is already delivered, approved or closed.",
                             "After delivery, withdraw the publication instead.")
    note = _reason(args.get("reason"), "cancelling")
    return {"client_id": job["client_id"], "job": job, "note": note,
            "summary": f"Cancel job {job['code']}. Its waiting AI work stops; nothing is deleted. Your reason: {note}"}


def cancel_apply(conn, user, args: dict, via: str) -> dict:
    info = cancel_check(conn, user, args)
    job = info["job"]
    stopped = conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status = 'queued'""",
                           (job["id"],)).rowcount
    conn.execute("""UPDATE jobs SET status = 'cancelled', clock_stopped_at = coalesce(clock_stopped_at, now())
                    WHERE id = %s""", (job["id"],))
    append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="jobs.cancel", outcome="ok",
           user_id=user.user_id, job_id=job["id"], client_id=job["client_id"], reason=f"cancelled: {info['note'][:200]}")
    conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    return {"job_id": job["id"], "job_state": "cancelled", "ai_work_stopped": str(stopped)}
