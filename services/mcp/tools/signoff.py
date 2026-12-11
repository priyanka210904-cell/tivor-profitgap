"""#49 pg_signoff_start (03 §8.6, R + L): the "Things to look at" list and a secure, single-use, 30-minute link to
Tivor's sign-off page. There is no approve tool: approval needs the person's password and one-time code on the
web (CLAUDE.md W4, D-18).

Refused (REFUSED_MAKER_CHECKER) for the job owner, analysts, and anyone who did worker, voter or resolver work on
the job; `approver_rule` may narrow it to the assigned reviewer or admins (CLAUDE.md §9.2 items 22, 69).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from typing import TypedDict

from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.labels.step7 import NO_RECOMMENDATION_PROVED
from pg.prescribe import handoff
from pg.prescribe.recommend import signoff_group10
from pg.crypto import sealed
from pg.storage import get_bytes
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import app_url
from services.mcp.server import mcp

LINK_MINUTES = 30
_EVERY = lambda r: f"A person turned \"Check every number\" {'on' if r == 'on' else 'off'}."  # noqa: E731
SWITCH_ACTIONS = {"jobs.aiSwitch": lambda r: f"A person switched waiting AI work to the other AI ({r}).",
                  "jobs.checkEveryNumber": _EVERY, "pg_job_check_every_number": _EVERY}


def _maker_checker() -> TivorError:
    return TivorError("refused", "REFUSED_MAKER_CHECKER",
                      "You cannot sign off this job: a different person must check work they did not make.",
                      "Ask an eligible reviewer or admin to start sign-off.")


def _setting(conn, key: str, default: str) -> str:
    row = conn.execute("SELECT value #>> '{}' FROM settings WHERE key = %s", (key,)).fetchone()
    return row[0] if row and row[0] else default


def check_eligible(conn, me, job: dict) -> None:
    if me.user_id == job["owner_id"] or not {"reviewer", "admin"} & set(me.roles):
        raise _maker_checker()
    rule = _setting(conn, "approver_rule", "any_eligible")
    if rule == "assigned_only" and me.user_id != job["reviewer_id"]:
        raise _maker_checker()
    if rule == "admins_only" and "admin" not in me.roles:
        raise _maker_checker()
    did_work = conn.execute(
        """SELECT 1 FROM submissions s JOIN tasks t ON t.id = s.task_id
           WHERE t.job_id = %s AND s.user_id = %s AND t.role_class IN ('worker', 'voter', 'resolver')
             AND s.verdict = 'accepted' LIMIT 1""", (job["id"], me.user_id)).fetchone()
    if not did_work:                                 # a person who edited the playbook text did writer work (Task H)
        did_work = any("section" in (json.loads(bytes(raw)) if raw else {}) for (raw,) in conn.execute(
            """SELECT payload_enc FROM human_decisions WHERE job_id = %s AND decided_by = %s AND kind = 'edit_text'""",
            (job["id"], me.user_id)).fetchall())
    if did_work:
        raise _maker_checker()


def look_list(conn, job_id: str, approver_id: str) -> list[dict]:
    """What the approver must look at (04 §16), from what the job recorded. Plain words, no internal ids."""
    items: list[dict] = []
    for kind, step, note in conn.execute(
            """SELECT d.kind, s.step_no::text || coalesce(s.sub_step, ''), d.payload_enc FROM human_decisions d
               LEFT JOIN job_steps s ON s.id = d.job_step_id WHERE d.job_id = %s
                 AND d.kind IN ('send_back', 'exclude_file', 'mark_unproven', 'retry', 'refreeze', 'reassign_writer',
                                'edit_text')
               ORDER BY d.decided_at""", (job_id,)).fetchall():
        reason = json.loads(bytes(note)).get("note", "") if note else ""
        items.append({"group": "decisions", "text": f"Step {step}: a person chose {kind.replace('_', ' ')}"
                      + (f" ({reason})" if reason else ".")})
    for action, reason in conn.execute(          # job switches a person made (03 #83, #105): listed for sign-off
            """SELECT action, reason FROM audit_events WHERE job_id = %s AND outcome = 'ok' AND action = ANY(%s)
               ORDER BY seq""", (job_id, list(SWITCH_ACTIONS))).fetchall():
        items.append({"group": "decisions", "text": SWITCH_ACTIONS[action](reason or "")})
    from pg.signoff.looklist import _g1_couldnt_verify             # the same group 1 as the hashed list (D-40):
    items += [{"group": "couldnt_verify", "text": i["text"]}            # files and areas marked "Couldn't verify"
              for i in _g1_couldnt_verify(conn, job_id)]
    group10 = {g["rec_id"]: g for g in signoff_group10(conn, job_id)}      # 04 §16 group 10 (recommend.py)
    for rec_id, subject, reason in conn.execute(
            """SELECT id::text, subject_type, override_reason_enc FROM recommendations WHERE job_id = %s
                 AND followed = false""", (job_id,)).fetchall():
        items.append({"group": "recommendation_not_followed",
                      "text": f"A {subject.replace('_', ' ')} was decided against our recommendation: "
                              f"{bytes(reason).decode('utf-8', 'replace')}", "detail": group10.get(rec_id)})
    for g in group10.values():
        if g["kind"] == "blocked":
            items.append({"group": "recommendation_blocked",
                          "text": f"{NO_RECOMMENDATION_PROVED} (a {g['subject_type'].replace('_', ' ')}): "
                                  f"{g['reason']}",
                          "detail": g})
    items += handoff.signoff_group12(conn, job_id)                     # 04 §16 group 12 (10 §6.7, §10)
    items += handoff.signoff_group15(conn, job_id)                     # group 15 radar items
    items += handoff.signoff_group16_items(conn, job_id)               # group 16 What's coming
    items += _step12_items(conn, job_id)                               # Task C3: step-12 items (e.g. S-5 backstop)
    from services.orchestrator.final_step import final_check_flags
    items += final_check_flags(conn, job_id)                           # 04 §16 group 8 (Task VT)
    from pg.signoff.looklist import _g3_assumptions                  # the same group 3 as the hashed list: skipped
    items += [{"group": "assumptions", "text": i["text"]}               # questions, owner-stated facts, projections
              for i in _g3_assumptions(conn, job_id)]                   # and the registry ranges they use
    for (n,) in conn.execute(                    # decision 9: a late or changed answer is listed for the reviewer
            """SELECT count(*) FROM (SELECT a.question_id FROM question_answers a JOIN questions q ON q.id = a.question_id
                                     WHERE q.job_id = %s GROUP BY a.question_id
                                     HAVING count(*) >= 2 AND bool_or(a.answered_by IS NOT NULL)) x""", (job_id,)):
        if n:
            items.append({"group": "changed_answers",
                          "text": f"{n} question(s) were answered again after their first answer (late or changed); "
                                  "the steps ran again with the new answers."})
    for kind, in conn.execute("SELECT kind FROM tasks WHERE job_id = %s AND same_person ORDER BY created_at", (job_id,)):
        items.append({"group": "same_person", "text": f"The {kind.replace('_', ' ')} check was done by the same person "
                                                      "in a separate session."})
    for kind, in conn.execute(
            """SELECT t.kind FROM submissions s JOIN tasks t ON t.id = s.task_id WHERE t.job_id = %s AND s.user_id = %s
                 AND t.role_class = 'tester' AND s.verdict = 'accepted'""", (job_id, approver_id)):
        items.append({"group": "your_own_checks", "text": f"You did the {kind.replace('_', ' ')} check on this job."})
    for key, kind, reasons in conn.execute(
            """SELECT s.payload_r2_key, t.kind, s.reasons FROM submissions s JOIN tasks t ON t.id = s.task_id
               WHERE t.job_id = %s AND s.verdict = 'accepted' ORDER BY s.received_at""", (job_id,)).fetchall():
        if any(r.get("flag") == "owner_checks_not_built" for r in reasons):
            items.append({"group": "checks_missing", "text": f"The {kind.replace('_', ' ')} work was stored before "
                                                             "its code checks existed."})
        try:
            notes = json.loads(sealed.get(conn, key)).get("notes") or {}
        except (FileNotFoundError, OSError, ValueError):
            notes = {}
        if notes.get("injection_suspect") == "yes":
            items.append({"group": "injection_suspect",
                          "text": f"The {kind.replace('_', ' ')} session reported that a client document seemed to "
                                  "give it instructions. Nothing in the job follows such instructions; please look."})
    return items


def _step12_items(conn, job_id: str) -> list[dict]:
    """The items step 12 wrote with its delivered render (write_step.signoff_key), for the passed step-12 row."""
    from services.orchestrator.write_step import signoff_key

    row = conn.execute(
        """SELECT efm_version FROM job_steps WHERE job_id = %s AND step_no = 12 AND sub_step IS NULL
             AND file_id IS NULL AND area_key IS NULL AND status = 'passed' AND efm_version IS NOT NULL
           ORDER BY efm_version DESC LIMIT 1""", (job_id,)).fetchone()
    if row is None:
        return []
    try:
        return list(json.loads(get_bytes(signoff_key(job_id, int(row[0])))))
    except FileNotFoundError:
        return []


class SignoffStart(TypedDict):
    job_id: str
    things_to_look_at: list[dict]
    link: str
    expires_at: str
    note: str


@mcp.catalog_tool
def pg_signoff_start(job_id: str) -> SignoffStart:
    me = current_caller()
    with connect() as conn:
        try:
            row = conn.execute("""SELECT id::text, client_id::text, owner_id::text, reviewer_id::text, status::text
                                  FROM jobs WHERE id = %s::uuid""", (job_id,)).fetchone()
        except Exception:
            row = None
        if row is None:
            raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
        job = dict(zip(("id", "client_id", "owner_id", "reviewer_id", "status"), row))
        require_client(conn, me, job["client_id"])
        check_eligible(conn, me, job)
        if job["status"] != "in_review":
            raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This job is not ready for sign-off yet.",
                             "Sign-off opens when the final checks have passed.")
        items = look_list(conn, job_id, me.user_id)
        token = secrets.token_urlsafe(32)
        expires = conn.execute(
            """INSERT INTO signoff_links (job_id, client_id, user_id, token_hash, look_list_sha256, expires_at)
               VALUES (%s, %s, %s, %s, %s, now() + make_interval(mins => %s)) RETURNING expires_at""",
            (job_id, job["client_id"], me.user_id, hashlib.sha256(token.encode()).digest(),
             hashlib.sha256(json.dumps(items, sort_keys=True).encode()).digest(), LINK_MINUTES)).fetchone()[0]
    return {"job_id": job_id, "things_to_look_at": items, "link": f"{app_url()}/signoff/{token}",
            "expires_at": expires.isoformat(),
            "note": "Approval happens only on that page, with your password and one-time code. There is no approve "
                    "tool; never type a password or code in this chat."}
