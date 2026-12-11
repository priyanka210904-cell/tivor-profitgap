"""Task work (03 §8.7): #54 pg_tasks_list, #55 pg_task_claim, #58 pg_task_heartbeat, #59 pg_task_release.

The queue rules live in services/orchestrator/queue; these tools only check the session and translate.
Expired leases are swept in their own transaction first, so a later refusal never rolls the sweep back.
"""

from __future__ import annotations

from typing import Literal, TypedDict

from pg.db.connect import connect
from services.mcp.caller import Caller, current_caller
from services.mcp.server import mcp
from services.mcp.sessions import require_session
from services.orchestrator.queue.claim import Claimer, check_person, claim, claimable
from services.orchestrator.queue.leases import expire_leases, heartbeat, release

NOTHING_TO_DO = "Nothing to do. Stop now; do not wait or retry."


def _claimer(me: Caller) -> Claimer:
    return Claimer(user_id=me.user_id, roles=me.roles, vendor=me.vendor, oauth_client_id=me.oauth_client_id,
                   plan_tag=me.plan_tag, client_ids=me.client_ids)


def _sweep() -> None:
    with connect() as conn:
        expire_leases(conn)


class TaskCard(TypedDict):
    task_id: str
    job_id: str
    step: int
    kind: str
    role_class: str
    model_tier: str
    needs_fresh_chat: bool


class TaskList(TypedDict):
    tasks: list[TaskCard]
    advice: str


@mcp.catalog_tool
def pg_tasks_list(session_id: str, kind: str | None = None) -> TaskList:
    me = current_caller()
    _sweep()
    with connect() as conn:
        session = require_session(conn, me, session_id)
        check_person(conn, _claimer(me))
        tasks = claimable(conn, _claimer(me), session, kind)
    cards = [{"task_id": t["id"], "job_id": t["job_id"], "step": t["step_no"], "kind": t["kind"],
              "role_class": t["role_class"], "model_tier": t["model_tier"],
              "needs_fresh_chat": bool(t["differ_session_from"])} for t in tasks]
    advice = NOTHING_TO_DO if not cards else "Claim one with pg_task_claim. Take only work you can finish."
    return {"tasks": cards, "advice": advice}


class Claimed(TypedDict):
    task_id: str
    job_id: str
    step: int
    kind: str
    role_class: str
    attempt: int
    model_tier: str
    brief: str
    output_schema: str
    route_required: list[str]
    route_forbidden: list[str]
    inputs: int
    hold_expires_at: str
    needs_fresh_chat: bool
    same_person: bool
    next: str


@mcp.catalog_tool
def pg_task_claim(session_id: str, task_id: str | None = None, kind: str | None = None) -> Claimed:
    me = current_caller()
    _sweep()
    with connect() as conn:
        session = require_session(conn, me, session_id)
        return claim(conn, _claimer(me), session, task_id, kind)


class Held(TypedDict):
    task_id: str
    hold_expires_at: str


@mcp.catalog_tool
def pg_task_heartbeat(task_id: str, session_id: str) -> Held:
    me = current_caller()
    _sweep()
    with connect() as conn:
        session = require_session(conn, me, session_id)
        return {"task_id": task_id, "hold_expires_at": heartbeat(conn, task_id, me.user_id, session)}


class Released(TypedDict):
    task_id: str
    back_in_queue: bool


@mcp.catalog_tool
def pg_task_release(task_id: str, session_id: str, reason: Literal["limit", "stuck", "other"]) -> Released:
    me = current_caller()
    _sweep()
    with connect() as conn:
        session = require_session(conn, me, session_id)
        release(conn, task_id, me.user_id, session, reason)
    return {"task_id": task_id, "back_in_queue": True}
