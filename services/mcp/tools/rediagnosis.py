"""Quarterly re-check tools (change request 2026-11-22 A-12; add-on F-11 §7; numbers provisional until 03 §8):

    #224 pg_rediagnosis_get          R  members   job_id: "Since last time"; client_id: the plan and its drafts
    #225 pg_rediagnosis_report_get   R  members   the before-and-after report record and its checks
    #235 pg_rediagnosis_restatement_confirm_prepare -> pg_rediagnosis_restatement_confirm   P -> H (H-3)
    #236 pg_rediagnosis_restart_prepare -> pg_rediagnosis_restart   P -> H (a lapsed plan; owner decision 2026-12-02)

The same code as the web routes (pg.rediagnosis.actions and .view), so web and chat give the same answers (U7). No
tool here computes a change, chooses a word, sends an email or confirms on the person's behalf.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.rediagnosis import actions as A
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.mcp.tools.radar import load_job


@mcp.catalog_tool
def pg_rediagnosis_get(job_id: str | None = None, client_id: str | None = None) -> dict[str, Any]:
    from pg.rediagnosis.view import since_last_time

    me = current_caller()
    if (job_id is None) == (client_id is None):
        raise TivorError("invalid", "SCHEMA", "Give either job_id or client_id.",
                         "Pass the re-check job's id, or the client's id for the plan.")
    with connect() as conn:
        if client_id is not None:
            require_client(conn, me, client_id)
            return A.plan_view(conn, client_id)
        jid, cid, _owner = load_job(conn, job_id)
        require_client(conn, me, cid)
        view = since_last_time(conn, jid)
        if view is None:
            return {"job_id": jid, "is_recheck": False,
                    "note": "This job is not a quarterly re-check, so there is nothing to compare."}
        return dict(view, is_recheck=True)


@mcp.catalog_tool
def pg_rediagnosis_report_get(job_id: str) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        jid, cid, _owner = load_job(conn, job_id)
        require_client(conn, me, cid)
        return A.report_view(conn, jid)


def _check(conn, me, args: dict) -> dict:
    info = A.restatement_check(conn, me.user_id, me.roles, args.get("job_id", ""), args.get("metric_id", ""),
                               args.get("period", ""))
    require_client(conn, me, info["client_id"])
    return {"client_id": info["client_id"], "summary": info["summary"]}


def _apply(conn, me, args: dict, via: str) -> dict:
    require_client(conn, me, _check(conn, me, args)["client_id"])
    return A.restatement_apply(conn, me.user_id, me.roles, args["job_id"], args["metric_id"], args["period"])


intents.register(Action("pg_rediagnosis_restatement_confirm_prepare", "pg_rediagnosis_restatement_confirm",
                        _check, _apply))


def _ask(ctx: Context, job_id: str, metric_id: str, period: str):
    return intents.ask(ctx, "pg_rediagnosis_restatement_confirm_prepare",
                       {"job_id": job_id, "metric_id": metric_id, "period": period})


@mcp.catalog_tool
async def pg_rediagnosis_restatement_confirm_prepare(
        job_id: str, metric_id: str, period: str,
        answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask)]) -> Prepared:
    return await intents.finish("pg_rediagnosis_restatement_confirm_prepare",
                                {"job_id": job_id, "metric_id": metric_id, "period": period}, answer)


@mcp.catalog_tool
def pg_rediagnosis_restatement_confirm(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_rediagnosis_restatement_confirm", intent_id, nonce, via="panel")


def _restart_check(conn, me, args: dict) -> dict:
    require_client(conn, me, args.get("client_id", ""))
    info = A.restart_check(conn, me.user_id, me.roles, args.get("client_id", ""))
    return {"client_id": info["client_id"], "summary": info["summary"]}


def _restart_apply(conn, me, args: dict, via: str) -> dict:
    _restart_check(conn, me, args)
    return A.restart_apply(conn, me.user_id, me.roles, args["client_id"])


intents.register(Action("pg_rediagnosis_restart_prepare", "pg_rediagnosis_restart", _restart_check, _restart_apply))


def _ask_restart(ctx: Context, client_id: str):
    return intents.ask(ctx, "pg_rediagnosis_restart_prepare", {"client_id": client_id})


@mcp.catalog_tool
async def pg_rediagnosis_restart_prepare(
        client_id: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_restart)]) -> Prepared:
    return await intents.finish("pg_rediagnosis_restart_prepare", {"client_id": client_id}, answer)


@mcp.catalog_tool
def pg_rediagnosis_restart(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_rediagnosis_restart", intent_id, nonce, via="panel")


__all__ = ["pg_rediagnosis_get", "pg_rediagnosis_report_get", "pg_rediagnosis_restatement_confirm_prepare",
           "pg_rediagnosis_restatement_confirm", "pg_rediagnosis_restart_prepare", "pg_rediagnosis_restart"]
