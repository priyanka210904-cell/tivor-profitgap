"""Outside sources in chat (change request 2026-11-22 B1-B4; add-on C-10 §7, tool allocation of add-on 03):

    #172 pg_external_sources_list                              R       members   every registered source, its approval,
                                                                                 its newest fetch and the last request
    #174 pg_external_refresh_prepare -> pg_external_refresh    P -> H  admin     ask an approved source again
    #175 pg_external_register_prepare -> pg_external_register  P -> H  analyst, admin  record a public figure from a
                                                                                 file already uploaded to the client's
                                                                                 job; code reads the cell twice

The same code as the web routes (pg.ext.actions, pg.ext.references), so web and chat give the same answers (U7). No tool takes a URL
(W11, CT-82): a refresh names a registered source id, and only records a request; the engine fetches it with the
read-only adapter on its next pass. No tool approves a source: the owner approves it in the registry (C7 #31).
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.db.connect import connect
from pg.ext import actions as A
from pg.ext import references as R
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared


@mcp.catalog_tool
def pg_external_sources_list() -> dict[str, Any]:
    current_caller()
    with connect() as conn:
        return A.sources_list(conn)


def _check(conn, me, args: dict) -> dict:
    return {"summary": A.refresh_check(conn, me.roles, args.get("source_id", ""))["summary"]}


def _apply(conn, me, args: dict, via: str) -> dict:
    return A.refresh_apply(conn, me.user_id, me.roles, args["source_id"])


intents.register(Action("pg_external_refresh_prepare", "pg_external_refresh", _check, _apply))


def _ask(ctx: Context, source_id: str):
    return intents.ask(ctx, "pg_external_refresh_prepare", {"source_id": source_id})


@mcp.catalog_tool
async def pg_external_refresh_prepare(
        source_id: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask)]) -> Prepared:
    return await intents.finish("pg_external_refresh_prepare", {"source_id": source_id}, answer)


@mcp.catalog_tool
def pg_external_refresh(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_external_refresh", intent_id, nonce, via="panel")


REF_KEYS = ("file_id", "source_id", "client_metric", "label", "period", "unit", "downloaded_on", "sheet", "cell",
            "line", "field")


def _ref_check(conn, me, args: dict) -> dict:
    require_client(conn, me, args.get("client_id", ""))
    info = R.register_check(conn, me.roles, args["client_id"], args)
    return {"client_id": info["client_id"], "summary": info["summary"]}


def _ref_apply(conn, me, args: dict, via: str) -> dict:
    require_client(conn, me, args.get("client_id", ""))
    return R.register_apply(conn, me.user_id, me.roles, args["client_id"], args)


intents.register(Action("pg_external_register_prepare", "pg_external_register", _ref_check, _ref_apply))


def _ref_args(client_id: str, **kw) -> dict:
    return {"client_id": client_id, **{k: v for k, v in kw.items() if k in REF_KEYS and v is not None}}


def _ref_ask(ctx: Context, client_id: str, file_id: str, source_id: str, client_metric: str, label: str, period: str,
             unit: str, downloaded_on: str, sheet: str | None = None, cell: str | None = None,
             line: str | None = None, field: str | None = None):
    return intents.ask(ctx, "pg_external_register_prepare", _ref_args(
        client_id, file_id=file_id, source_id=source_id, client_metric=client_metric, label=label, period=period,
        unit=unit, downloaded_on=downloaded_on, sheet=sheet, cell=cell, line=line, field=field))


@mcp.catalog_tool
async def pg_external_register_prepare(
        client_id: str, file_id: str, source_id: str, client_metric: str, label: str, period: str, unit: str,
        downloaded_on: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ref_ask)],
        sheet: str | None = None, cell: str | None = None, line: str | None = None,
        field: str | None = None) -> Prepared:
    return await intents.finish("pg_external_register_prepare", _ref_args(
        client_id, file_id=file_id, source_id=source_id, client_metric=client_metric, label=label, period=period,
        unit=unit, downloaded_on=downloaded_on, sheet=sheet, cell=cell, line=line, field=field), answer)


@mcp.catalog_tool
def pg_external_register(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_external_register", intent_id, nonce, via="panel")


__all__ = ["pg_external_sources_list", "pg_external_refresh_prepare", "pg_external_refresh",
           "pg_external_register_prepare", "pg_external_register"]
