"""Prepare -> confirm pairs (03 §8.1): #81 pg_checkin_prepare -> pg_checkin, #90 pg_escalation_decide_prepare ->
pg_escalation_decide. Each P tool only records a request and asks the person; each H tool is the panel's commit
and needs the one-time nonce the model never sees."""

from __future__ import annotations

from typing import Annotated, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.audit import append
from pg.core.errors import TivorError
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.orchestrator import engine, intake_confirm
from pg.db.connect import connect


class Prepared(TypedDict, total=False):
    status: str                      # confirmed | not_confirmed | pending
    intent_id: str
    expires_at: str
    confirm_url: str
    message: str
    result: dict


class Committed(TypedDict, total=False):
    status: str                      # confirmed | already_confirmed
    intent_id: str
    result: dict


def _commit(commit_tool: str, intent_id: str, nonce: str) -> dict:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, commit_tool, intent_id, nonce, via="panel")


# --- #81 "I'm here" -----------------------------------------------------------------------------------------

def _checkin_check(conn, me, args: dict) -> dict:
    return {"summary": "I'm here: confirm you are at your desk. Tivor hands out AI work only while you are here "
                       "(15 minutes from now, inside your working hours)."}


def _checkin_apply(conn, me, args: dict, via: str) -> dict:
    conn.execute(
        """INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind) VALUES (%s, now(), 'checkin')
           ON CONFLICT (user_id) DO UPDATE SET last_human_signal_at = now(), last_signal_kind = 'checkin'""",
        (me.user_id,))
    return {"present_for_minutes": 15}


intents.register(Action("pg_checkin_prepare", "pg_checkin", _checkin_check, _checkin_apply))


def _ask_checkin(ctx: Context):
    return intents.ask(ctx, "pg_checkin_prepare", {})


@mcp.catalog_tool
async def pg_checkin_prepare(answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_checkin)]) -> Prepared:
    return await intents.finish("pg_checkin_prepare", {}, answer)


@mcp.catalog_tool
def pg_checkin(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_checkin", intent_id, nonce)


# --- #90 decide an escalated item -----------------------------------------------------------------------------

def _escalation(conn, me, escalation_id: str) -> tuple:
    try:
        row = conn.execute(
            """SELECT e.job_id::text, j.client_id::text, j.code, j.owner_id::text, s.step_no, s.sub_step, e.choices,
                      e.closed_at FROM escalations e JOIN jobs j ON j.id = e.job_id
                      JOIN job_steps s ON s.id = e.job_step_id WHERE e.id = %s::uuid""", (escalation_id,)).fetchone()
    except Exception:
        row = None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That decision card was not found.", "Open the job again.")
    require_client(conn, me, row[1])
    return row


def _escalation_check(conn, me, args: dict) -> dict:
    job_id, client_id, code, owner_id, step_no, sub, choices, closed_at = _escalation(conn, me, args.get("escalation_id", ""))
    if closed_at is not None:
        raise TivorError("changed", "VERSION_MOVED", "Someone already decided this.", "Open the job again.")
    if me.user_id != owner_id and "admin" not in me.roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin can decide this.",
                         "Ask the job owner or an admin.")
    choice = args.get("choice")
    if choice not in choices:
        raise TivorError("invalid", "SCHEMA", "That choice is not offered for this step.",
                         f"Choose one of: {', '.join(choices)}.")
    reason = (args.get("reason") or "").strip()
    return {"client_id": client_id,
            "summary": f"Job {code}, step {step_no}{sub or ''}: {choice.replace('_', ' ')}."
                       + (f" Your reason: {reason}" if reason else "")}


def _escalation_apply(conn, me, args: dict, via: str) -> dict:
    decision = engine.decide_escalation(conn, args["escalation_id"], decided_by=me.user_id, kind=args["choice"],
                                        via=via, note=(args.get("reason") or "").strip())
    return {"decision_id": decision, "choice": args["choice"]}


intents.register(Action("pg_escalation_decide_prepare", "pg_escalation_decide", _escalation_check, _escalation_apply))


def _intake_check(conn, me, args: dict) -> dict:
    """#25: the same rules as the web route (services.orchestrator.intake_confirm), for the job owner only."""
    checked = intake_confirm.check(conn, me.user_id, args.get("file_id", ""), args.get("label"), args.get("twin_of"))
    require_client(conn, me, checked["file"]["client_id"])
    return {"client_id": checked["file"]["client_id"], "summary": checked["summary"]}


def _intake_apply(conn, me, args: dict, via: str) -> dict:
    out = intake_confirm.apply(conn, me.user_id, args["file_id"], args["label"], args.get("twin_of"), via)
    append(conn, actor_kind="person", channel="mcp", action="intake.confirm", outcome="ok", user_id=me.user_id,
           job_id=out["job_id"], client_id=out["client_id"], reason=out["label"]["kind"])
    return {"file_id": out["file_id"], "label": out["label"], "twin_of": out["twin_of"]}


intents.register(Action("pg_intake_confirm_prepare", "pg_intake_confirm", _intake_check, _intake_apply))


def _ask_intake(ctx: Context, file_id: str, label: dict, twin_of: str | None = None):
    return intents.ask(ctx, "pg_intake_confirm_prepare", {"file_id": file_id, "label": label, "twin_of": twin_of})


@mcp.catalog_tool
async def pg_intake_confirm_prepare(
        file_id: str, label: dict, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_intake)],
        twin_of: str | None = None) -> Prepared:
    return await intents.finish("pg_intake_confirm_prepare", {"file_id": file_id, "label": label, "twin_of": twin_of},
                                answer)


@mcp.catalog_tool
def pg_intake_confirm(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_intake_confirm", intent_id, nonce)


def _ask_escalation(ctx: Context, escalation_id: str, choice: str, reason: str = ""):
    return intents.ask(ctx, "pg_escalation_decide_prepare",
                       {"escalation_id": escalation_id, "choice": choice, "reason": reason})


@mcp.catalog_tool
async def pg_escalation_decide_prepare(
        escalation_id: str, choice: str,
        answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_escalation)], reason: str = "") -> Prepared:
    return await intents.finish("pg_escalation_decide_prepare",
                                {"escalation_id": escalation_id, "choice": choice, "reason": reason}, answer)


@mcp.catalog_tool
def pg_escalation_decide(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_escalation_decide", intent_id, nonce)
