"""Outputs, sign-off send-back and job-level actions in chat (03 §8.6, §8.1 round 2; 02 §19.5):

    #47 pg_render_link                    L  members       G12, G13   link to the rendered dashboard or playbook
    #48 pg_final_check_status             R  members       G13        code checks and visual-check flags
    #50 pg_signoff_send_back_prepare -> pg_signoff_send_back
                                          P -> H  eligible approver  G14  an `approvals` row `sent_back`, no password
    #51 pg_ship_status                    R  members       G15        publishing, outside probe, fingerprints, draft
    #52 pg_client_email_link              L  owner         G15        opens the draft in the person's own mail app
    #53 pg_learn_status                   R  members       G15        reading plans kept, labels, facts
    #97 pg_publication_withdraw_prepare -> pg_publication_withdraw     P -> H  owner, admin
    #98 pg_job_cancel_prepare -> pg_job_cancel                         P -> H  admin

The code is shared with the web twins in `pg.outputs` (delivery.py, actions.py). Step 15 is built
(services/orchestrator/ship_step.py); steps 12b and 13 may not be: these tools refuse with REFUSED_STAGE_LOCKED before
a gate is reached and say so when a gate was reached but nothing was made; nothing is invented. No tool here sends email or approves anything (W4, W11).
"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.db.connect import connect
from pg.outputs import actions as A
from pg.outputs import delivery as D
from pg.outputs import jobs as J
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared


def _job(conn, me, job_id: str) -> dict:
    job = J.load_job(conn, job_id)
    require_client(conn, me, job["client_id"])
    return job


def _commit(commit_tool: str, intent_id: str, nonce: str) -> dict:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, commit_tool, intent_id, nonce, via="panel")


# --- #47, #48, #51, #52, #53 ----------------------------------------------------------------------------------

class RenderLink(TypedDict):
    job_id: str
    kind: str
    link: str
    fingerprint: str | None
    made_at: str
    note: str


@mcp.catalog_tool
def pg_render_link(job_id: str, kind: str) -> RenderLink:
    me = current_caller()
    with connect() as conn:
        return D.render_link(conn, _job(conn, me, job_id), kind)


class FinalChecks(TypedDict):
    job_id: str
    state: str
    passed: bool
    code_checks: list[dict]
    visual_check_flags: list[dict]
    note: str


@mcp.catalog_tool
def pg_final_check_status(job_id: str) -> FinalChecks:
    me = current_caller()
    with connect() as conn:
        return D.final_checks(conn, _job(conn, me, job_id))


class ShipStatus(TypedDict):
    job_id: str
    job_state: str
    step_state: str
    publications: list[dict]
    fingerprints: dict[str, Any]
    email_draft: str
    note: str


@mcp.catalog_tool
def pg_ship_status(job_id: str) -> ShipStatus:
    me = current_caller()
    with connect() as conn:
        return D.ship_status(conn, _job(conn, me, job_id))


class EmailLink(TypedDict):
    job_id: str
    link: str
    message: str


@mcp.catalog_tool
def pg_client_email_link(job_id: str) -> EmailLink:
    me = current_caller()
    with connect() as conn:
        return D.email_link(conn, _job(conn, me, job_id), me.user_id)


class LearnStatus(TypedDict):
    job_id: str
    reading_plans_kept: list[dict]
    labels_remembered: str
    facts_recorded: str
    note: str


@mcp.catalog_tool
def pg_learn_status(job_id: str) -> LearnStatus:
    me = current_caller()
    with connect() as conn:
        return D.learn_status(conn, _job(conn, me, job_id))


# --- #50 send back -------------------------------------------------------------------------------------------

def _with_client(check):
    def run(conn, me, args: dict) -> dict:
        info = check(conn, me, args)
        require_client(conn, me, info["client_id"])
        return {"summary": info["summary"], "client_id": info["client_id"]}
    return run


intents.register(Action("pg_signoff_send_back_prepare", "pg_signoff_send_back", _with_client(A.send_back_check),
                        A.send_back_apply))


def _ask_send_back(ctx: Context, job_id: str, back_to_step: int, reason: str):
    return intents.ask(ctx, "pg_signoff_send_back_prepare",
                       {"job_id": job_id, "back_to_step": back_to_step, "reason": reason})


@mcp.catalog_tool
async def pg_signoff_send_back_prepare(
        job_id: str, back_to_step: int, reason: str,
        confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_send_back)]) -> Prepared:
    return await intents.finish("pg_signoff_send_back_prepare",
                                {"job_id": job_id, "back_to_step": back_to_step, "reason": reason}, confirm)


@mcp.catalog_tool
def pg_signoff_send_back(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_signoff_send_back", intent_id, nonce)


# --- #97 withdraw a publication ------------------------------------------------------------------------------

intents.register(Action("pg_publication_withdraw_prepare", "pg_publication_withdraw", _with_client(A.withdraw_check),
                        A.withdraw_apply))


def _ask_withdraw(ctx: Context, job_id: str, reason: str):
    return intents.ask(ctx, "pg_publication_withdraw_prepare", {"job_id": job_id, "reason": reason})


@mcp.catalog_tool
async def pg_publication_withdraw_prepare(
        job_id: str, reason: str,
        confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_withdraw)]) -> Prepared:
    return await intents.finish("pg_publication_withdraw_prepare", {"job_id": job_id, "reason": reason}, confirm)


@mcp.catalog_tool
def pg_publication_withdraw(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_publication_withdraw", intent_id, nonce)


# --- #98 cancel a job ------------------------------------------------------------------------------------------

intents.register(Action("pg_job_cancel_prepare", "pg_job_cancel", _with_client(A.cancel_check), A.cancel_apply))


def _ask_cancel(ctx: Context, job_id: str, reason: str):
    return intents.ask(ctx, "pg_job_cancel_prepare", {"job_id": job_id, "reason": reason})


@mcp.catalog_tool
async def pg_job_cancel_prepare(job_id: str, reason: str,
                                confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_cancel)]) -> Prepared:
    return await intents.finish("pg_job_cancel_prepare", {"job_id": job_id, "reason": reason}, confirm)


@mcp.catalog_tool
def pg_job_cancel(intent_id: str, nonce: str = "") -> Committed:
    return _commit("pg_job_cancel", intent_id, nonce)


__all__ = ["pg_render_link", "pg_final_check_status", "pg_ship_status", "pg_client_email_link", "pg_learn_status",
           "pg_signoff_send_back_prepare", "pg_signoff_send_back", "pg_publication_withdraw_prepare",
           "pg_publication_withdraw", "pg_job_cancel_prepare", "pg_job_cancel"]
