"""Claiming AI work: the 9 claim rules of 03 §5.4 / 02 §10.2, checked in one transaction with
`SELECT … FOR UPDATE SKIP LOCKED`, so two sessions can never hold the same task. Analysis work also needs the
analysis input gate to pass again, now, for the task's exact model version (Task 1; PROGRESS D16).

Every refusal is a TivorError with the spec's reason code; the MCP layer audits it.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from typing import Any

from pg.analysis.input_gate import GateActor, require_admitted
from pg.core.errors import TivorError
from services.orchestrator.queue import LEASE_MINUTES, MAX_ACTIVE_TASKS_PER_JOB, is_analysis_work

PRESENCE_WINDOW_MINUTES = 15            # 03 §7.2 `presence_window_minutes`
EMPTY_CLAIMS_LIMIT = 10                 # 03 §4.8: more than 10 empty claims in 10 minutes -> RATE_LIMITED
WORKER_CLASSES = ("worker", "voter", "resolver")
SKIPPABLE = ("refused", "changed")      # this task may not be taken now; an automatic pick tries the next one


@dataclass(frozen=True)
class Claimer:
    """What the queue needs to know about the person claiming. Built by the MCP layer from the caller."""
    user_id: str
    roles: tuple[str, ...]
    vendor: str | None
    oauth_client_id: str
    plan_tag: str
    client_ids: tuple[str, ...]


def refused(reason: str, message: str, fix: str, retryable: bool = False) -> TivorError:
    return TivorError("refused", reason, message, fix, retryable)


def queue_empty() -> TivorError:
    return TivorError("not_found", "QUEUE_EMPTY", "There is no AI work for you right now.",
                      "Nothing to do. Stop now; do not wait or retry.")


# --- person-level rules (7 and 8) -----------------------------------------------------------------------

def presence_rule() -> str:
    """Owner decision 2026-11-05 (replaces the default of CLAUDE.md §9.2 item 11; setting PRESENCE_RULE in .env):
    `session` (default): a person's own connected Claude or ChatGPT session works the queue on its own; the claim
    needs that person's live work session (as every claim does), not a separate "I'm here" signal every 15 minutes.
    There is still no AI without a person's session (W8): Tivor holds no AI keys, and a session stops when the
    queue is empty (QUEUE_EMPTY and its rate limit). `human_signal`: item 11 as written (a web heartbeat, a human
    commit or pg_checkin in the last 15 minutes)."""
    from pg.core.env import setting

    rule = setting("PRESENCE_RULE", "session").lower()
    return rule if rule in ("session", "human_signal") else "session"


def working_hours_enforced() -> bool:
    """WORKING_HOURS in .env: `on` checks each person's working-hours window (item 11), `off` does not. Default:
    off on a local or test stack (a developer tests at any hour; owner 2026-11-05), on everywhere else."""
    from pg.auth.config import is_local
    from pg.core.env import setting

    value = setting("WORKING_HOURS", "off" if is_local() else "on").lower()
    return value != "off"


def check_person(conn, who: Claimer) -> None:
    """Rule 8 (presence and working hours) and rule 7 (lease cap, monthly budget)."""
    present = conn.execute(
        """SELECT p.last_human_signal_at > now() - make_interval(mins => %s),
                  CASE WHEN (u.working_hours->>'start')::time <= (u.working_hours->>'end')::time
                       THEN (now() AT TIME ZONE (u.working_hours->>'tz'))::time
                            BETWEEN (u.working_hours->>'start')::time AND (u.working_hours->>'end')::time
                       ELSE (now() AT TIME ZONE (u.working_hours->>'tz'))::time >= (u.working_hours->>'start')::time
                            OR (now() AT TIME ZONE (u.working_hours->>'tz'))::time <= (u.working_hours->>'end')::time
                  END
           FROM users u LEFT JOIN presence p ON p.user_id = u.id WHERE u.id = %s""",
        (PRESENCE_WINDOW_MINUTES, who.user_id),
    ).fetchone()
    if presence_rule() == "human_signal" and (not present or not present[0]):
        raise refused("REFUSED_PRESENCE", "Tivor needs to see that you are at your desk before AI work starts.",
                      "Open Tivor or press 'I'm here' (pg_checkin_prepare), then try again.", True)
    if present is not None and working_hours_enforced() and not present[1]:
        raise refused("REFUSED_PRESENCE", "It is outside your working hours, so AI work is paused.",
                      "Try again during your working hours, or ask an admin to change them.")
    # A hold counts only until it ends or expires, whichever is first: one the sweeper closed days late (the engine
    # was off) is not billed for those days. J-2026-AFE04F: a 15-minute hold was counted as 66.1 hours.
    cap = conn.execute(
        """SELECT (SELECT count(*) FROM leases WHERE user_id = u.id AND ended_at IS NULL) >= u.max_leases,
                  coalesce((SELECT sum(extract(epoch FROM least(coalesce(ended_at, now()), expires_at) - claimed_at)) / 3600
                            FROM leases WHERE user_id = u.id AND claimed_at >= date_trunc('month', now())), 0)
                      >= u.monthly_ai_hours_budget
           FROM users u WHERE u.id = %s""", (who.user_id,),
    ).fetchone()
    if cap[0]:
        raise refused("REFUSED_LEASE_CAP", "You already hold as much AI work as one person may hold at once.",
                      "Finish or release some of it (pg_task_release), then try again.")
    if cap[1]:
        raise refused("REFUSED_BUDGET", "You have used this month's AI-work hours.",
                      "Ask an admin to raise your monthly budget.")


def check_rate_limit(conn, who: Claimer) -> None:
    empties = conn.execute(
        """SELECT count(*) FROM audit_events WHERE user_id = %s AND action = 'tool.pg_task_claim'
             AND reason = 'QUEUE_EMPTY' AND at > now() - interval '10 minutes'""", (who.user_id,),
    ).fetchone()[0]
    if empties >= EMPTY_CLAIMS_LIMIT:
        raise TivorError("rate_limited", "RATE_LIMITED", "Nothing to do. Stop for now.",
                         "Do not ask for AI work again until the person asks you to.")


# --- task-level rules (1–6 and 9) -----------------------------------------------------------------------

def check_task(conn, who: Claimer, task: dict[str, Any], session_uuid) -> bool:
    """Raise the first rule the task breaks. Returns True if this person did a related task (same_person)."""
    if task["vendor_required"] != who.vendor:                                                    # rule 1
        raise refused("REFUSED_WRONG_AI", f"This job runs on {task['vendor_required']}, not on your AI app.",
                      "Ask a teammate who uses that AI, or the job owner can switch unclaimed work.")
    if task["client_id"] not in who.client_ids:                                                  # rule 2
        raise refused("NOT_MEMBER", "You are not on this client's team.",
                      "Ask an admin to add you to the client.")
    if set(who.roles) == {"reviewer"} and task["role_class"] != "tester":                       # rule 3
        raise refused("REFUSED_MAKER_CHECKER", "Reviewers take only checking work.",
                      "Pick a checking task, or ask an analyst to take this one.")
    if task["reviewer_id"] == who.user_id and task["role_class"] in WORKER_CLASSES:
        raise refused("REFUSED_MAKER_CHECKER", "You review this job, so you cannot do its own work.",
                      "Leave this work to someone else; you will approve it later.")
    if task["chain_owner"] and task["chain_owner"] != who.user_id:
        raise refused("REFUSED_SECOND_WRITER", "Another person is writing this job's playbook.",
                      "Leave the writing to them.")
    if not task["is_synthetic"] and who.plan_tag != "business_verified":                         # rule 4
        raise refused("REFUSED_PLAN", "Real client work needs your company Claude or ChatGPT seat.",
                      "Connect Tivor through your company workspace, or ask an admin to verify your seat.")
    related = task["differ_session_from"] or []                                                  # rule 5
    if related:
        clash = conn.execute(
            """SELECT bool_or(work_session_id = %s), bool_or(user_id = %s AND ended_at IS NULL)
               FROM leases WHERE task_id = ANY(%s::uuid[])""", (session_uuid, who.user_id, related),
        ).fetchone()
        if clash[0] or clash[1]:
            raise refused("REFUSED_SAME_SESSION", "This check must be done in a fresh chat, separate from the work "
                          "it checks.", "Start a new chat or sub-agent, call pg_session_start, then claim it there.")
    same_person = False
    others_first = task["prefer_other_person_from"] or []                                        # rule 6
    if others_first:
        did = conn.execute("SELECT EXISTS (SELECT 1 FROM leases WHERE task_id = ANY(%s::uuid[]) AND user_id = %s)",
                           (others_first, who.user_id)).fetchone()[0]
        if did and task["other_person_only"]:                                   # person_rule = require (AI-14)
            raise refused("REFUSED_PREFER_OTHER_PERSON",
                          "A different person must check this: you did the work it checks.",
                          "Leave it to a colleague and pick other work.")
        if did and task["window_minutes_left"] is not None and _someone_else_online(conn, who, task):
            minutes = max(1, int(task["window_minutes_left"]))
            raise refused("REFUSED_PREFER_OTHER_PERSON",
                          f"A colleague gets the first chance to check this ({minutes} min left).",
                          f"Try again in {minutes} minutes in a fresh chat, or pick other work.", True)
        same_person = did
    busy = conn.execute(                                                                         # rule 9
        """SELECT count(*) FROM leases l JOIN tasks t ON t.id = l.task_id
           WHERE t.job_id = %s AND l.ended_at IS NULL""", (task["job_id"],),
    ).fetchone()[0]
    if busy >= MAX_ACTIVE_TASKS_PER_JOB:
        raise refused("JOB_BUSY", "This job already has as much AI work running as it allows.",
                      "Pick work from another job, or try again shortly.", True)
    return same_person


def _someone_else_online(conn, who: Claimer, task: dict[str, Any]) -> bool:
    """The "other person first" window (03 §6.3, W3: a different person is preferred, not required) only makes sense
    while a colleague could take the check: another active person on the client's team with a work session on the
    same AI used within the presence window. With nobody else there (a team of one, or the others away), waiting
    only stops the job, so the same person may take it now in a fresh session; it is still listed as a same-person
    check on the sign-off list (item 63)."""
    return bool(conn.execute(
        """SELECT EXISTS (SELECT 1 FROM work_sessions ws JOIN users u ON u.id = ws.user_id
                          JOIN client_members m ON m.user_id = u.id AND m.client_id = %s
                          WHERE ws.user_id <> %s AND u.status = 'active' AND ws.vendor = %s::vendor_t
                            AND ws.expires_at > now()
                            AND ws.last_used_at > now() - make_interval(mins => %s))""",
        (task["client_id"], who.user_id, task["vendor_required"], PRESENCE_WINDOW_MINUTES)).fetchone()[0])


def check_analysis_admission(conn, who: Claimer, task: dict[str, Any]) -> None:
    """Analysis work is handed out only while the gate still passes its exact model version. The gate runs again
    now (a pass at posting time is never reused) and its decision stays on record even when the claim is refused.
    REVIEW or FAIL raises REFUSED_STAGE_LOCKED, a version that moved raises VERSION_MOVED; a gate that cannot
    decide raises INTERNAL."""
    if not is_analysis_work(task["step_no"], task["kind"], task["sub_step"]):
        return
    if task["efm_version"] is None:
        raise refused("REFUSED_STAGE_LOCKED", "This analysis work does not say which locked numbers it reads.",
                      "Leave it. The job owner must post it again for the exact version.")
    require_admitted(conn, task["job_id"], task["efm_version"],
                     actor=GateActor("person", "mcp", who.user_id, who.client_ids), purpose="task.claim")


_CANDIDATES = """
    SELECT t.id::text AS id, t.job_id::text AS job_id, t.client_id::text AS client_id, t.step_no, t.kind,
           t.role_class, t.vendor_required::text AS vendor_required, t.chain_owner::text AS chain_owner,
           t.parent_task_id::text AS parent_task_id,
           t.differ_session_from::text[] AS differ_session_from,
           t.prefer_other_person_from::text[] AS prefer_other_person_from,
           t.person_exclusive_until = 'infinity' AS other_person_only,
           CASE WHEN t.person_exclusive_until > now() AND t.person_exclusive_until <> 'infinity'
                THEN extract(epoch FROM t.person_exclusive_until - now()) / 60 END AS window_minutes_left,
           t.route_required::text[] AS route_required, t.route_forbidden::text[] AS route_forbidden,
           t.prompt_id, t.prompt_version, t.schema_id, t.schema_version, t.model_tier::text AS model_tier,
           cardinality(t.input_slice_ids) AS input_count, t.attempt, t.efm_version, js.sub_step,
           j.reviewer_id::text AS reviewer_id, c.is_synthetic
    FROM tasks t JOIN jobs j ON j.id = t.job_id JOIN clients c ON c.id = t.client_id
         JOIN job_steps js ON js.id = t.job_step_id
    WHERE t.status = 'queued' AND j.status NOT IN ('cancelled', 'archived', 'purged') {filter}
    ORDER BY j.clock_started_at ASC NULLS LAST,
             CASE WHEN t.step_no = ANY(%(reading)s::smallint[]) THEN 300
                  WHEN t.step_no = %(gate)s AND t.role_class = 'tester' THEN 250
                  WHEN t.step_no = %(analysis)s THEN 200
                  ELSE 100 END DESC,
             t.priority DESC, t.attempt ASC, t.created_at ASC
    FOR UPDATE OF t SKIP LOCKED
"""
# 02 §10.6 critical-path bonus: reading (step 3 recipe, step 4 read) 300, extraction-gate testers 250, analysis 200,
# everything else 100. The size bonus and the attempt penalty are already in the task's stored `priority`
# (set by the poster); here fewer attempts only break ties.
READING_STEPS = [3, 4]
GATE_TESTER_STEP = 5
ANALYSIS_STEP = 10
_ORDER_PARAMS = {"reading": READING_STEPS, "gate": GATE_TESTER_STEP, "analysis": ANALYSIS_STEP}


def _candidates(conn, task_id: str | None, kind: str | None, lock: bool = True) -> list[dict[str, Any]]:
    """Queued work in priority order (02 §10.6): the job whose clock has run longest first (a job whose clock
    has not started comes last), then the critical path, then the stored priority, then fewer attempts, then
    the task created first."""
    params: dict[str, Any] = dict(_ORDER_PARAMS)
    clauses = []
    if task_id:
        clauses.append("AND t.id = %(task_id)s::uuid")
        params["task_id"] = task_id
    if kind:
        clauses.append("AND t.kind = %(kind)s")
        params["kind"] = kind
    sql = _CANDIDATES.format(filter=" ".join(clauses))
    if not lock:
        sql = sql.replace("FOR UPDATE OF t SKIP LOCKED", "")
    cur = conn.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]





def claimable(conn, who: Claimer, session_uuid, kind: str | None = None) -> list[dict[str, Any]]:
    """The queued tasks this session may claim now (task-level rules applied; nothing is locked)."""
    out = []
    for task in _candidates(conn, None, kind, lock=False):
        try:
            check_task(conn, who, task, session_uuid)
        except TivorError:
            continue
        out.append(task)
    return out


def claim(conn, who: Claimer, session_uuid, task_id: str | None = None, kind: str | None = None) -> dict[str, Any]:
    """Claim one task (the named one, or the best one this session may take). Returns the lease summary."""
    check_rate_limit(conn, who)
    check_person(conn, who)
    candidates = _candidates(conn, task_id, kind)
    if not candidates and task_id:                # another session took it first: the queue may still hold work
        raise TivorError("not_found", "NOT_FOUND", "This piece of AI work is not available: another session may "
                         "have taken it.", "Claim again without a task id to get the next one.", True)
    if not candidates:
        raise queue_empty()
    chosen, same_person, first_refusal = None, False, None
    for task in candidates:
        try:
            same_person = check_task(conn, who, task, session_uuid)
            check_analysis_admission(conn, who, task)
            chosen = task
            break
        except TivorError as err:
            if err.code not in SKIPPABLE:
                raise
            first_refusal = first_refusal or err
    if chosen is None:
        if task_id:
            raise first_refusal
        raise queue_empty()
    token = secrets.token_urlsafe(32)
    lease = conn.execute(
        """INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id, work_token_hash, expires_at)
           VALUES (%s, %s, %s::vendor_t, %s, %s, %s, now() + make_interval(mins => %s))
           RETURNING expires_at""",
        (chosen["id"], who.user_id, who.vendor, who.oauth_client_id, session_uuid,
         hashlib.sha256(token.encode()).digest(), LEASE_MINUTES),
    ).fetchone()
    conn.execute("UPDATE tasks SET status = 'claimed', same_person = same_person OR %s WHERE id = %s",
                 (same_person, chosen["id"]))
    took_chain = take_chain(conn, who, chosen)
    return {
        "task_id": chosen["id"], "job_id": chosen["job_id"], "step": chosen["step_no"], "kind": chosen["kind"],
        "role_class": chosen["role_class"], "attempt": chosen["attempt"], "model_tier": chosen["model_tier"],
        "brief": f"{chosen['prompt_id']}@{chosen['prompt_version']}",
        "output_schema": f"{chosen['schema_id']}@{chosen['schema_version']}",
        "route_required": chosen["route_required"], "route_forbidden": chosen["route_forbidden"],
        "inputs": chosen["input_count"], "hold_expires_at": lease[0].isoformat(),
        "needs_fresh_chat": bool(chosen["differ_session_from"]), "same_person": same_person,
        "next": CHAIN_TAKEN if took_chain else
        "Call pg_task_brief, then pg_task_inputs. Heartbeat at least every 60 seconds.",
    }


CHAIN_TAKEN = ("You now write this job's playbook. Its sections come to you one at a time, each in a fresh chat "
               "(pg_session_start). Stop now; claim the first section in a new chat.")


def take_chain(conn, who: Claimer, task: dict[str, Any]) -> bool:
    """04 step 12 (CLAUDE.md §9.2 items 66, 95): the parent of a writer chain (a `write_playbook` task with no
    parent) has no input and no output of its own. Claiming it makes the claimer the chain owner: code records
    `chain_owner` and closes the parent at once (status `accepted`, the hold ended), so it stays the job's one live
    chain for its locked version (index one_writer_chain) while the step posts the sections to that person only.
    Default, owner can change: the parent is closed at claim rather than held for the whole chain (a hold lasts
    15 minutes; the sections are done in separate fresh chats)."""
    if task["kind"] != "write_playbook" or task.get("parent_task_id") or task.get("efm_version") is None:
        return False                     # a chain parent always names its locked version (02 tasks.efm_version)
    conn.execute("UPDATE tasks SET chain_owner = %s, status = 'accepted' WHERE id = %s", (who.user_id, task["id"]))
    conn.execute("UPDATE leases SET ended_at = now(), end_reason = 'submitted' WHERE task_id = %s AND ended_at IS NULL",
                 (task["id"],))
    conn.execute("SELECT pg_notify('job_changed', %s)", (task["job_id"],))
    return True
