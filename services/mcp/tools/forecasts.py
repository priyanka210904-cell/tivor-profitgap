"""Sub-step 10c "What's coming" in chat (03 §8.9d; 15-FORECAST-TEAM §13.1 tools #127-#135; CLAUDE.md §9.2 items 126,
132; W4; N3; U2):

    #127 pg_forecast_list           R  members   series, track records, can't-forecast notes, impact counts
    #128 pg_forecast_get            R  members   one forecast in full (display strings only)
    #129 pg_forecast_backtest_get   R  members   "How we tested this" (technical words allowed only here)
    #130 pg_forecast_impacts_list   R  members   include shown | all (held back with reasons only with all)
    #131 pg_forecast_action_preview R  members   code works out the impact with the actions applied; nothing saved;
                                                 REFUSED_ROLE for a person holding a forecast_write lease
    #132 pg_submit_forecast_write   W            registered in partner_submit.py (owner: handle_forecast_write)
    #133 pg_forecast_event_add_prepare -> pg_forecast_event_add   P -> H (the model cannot commit: NONCE_MISSING)
    #134 pg_forecast_lastcheck_get  R  members   re-check jobs: how the last forecasts did
    #135 pg_forecast_track_record   R  admin     counts across re-check jobs; no client names

The figures and words come from pg.prescribe.whats_coming_view (code); this module checks who may ask and passes the
display strings on. No tool sends a forecast or an impact to a client, approves one, or changes a method, a range
or a likelihood (03 §8.10).
"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.prescribe import whats_coming_view as wc
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.mcp.tools.radar import load_job

EVENT_ARGS = ("job_id", "kind", "direction", "amount", "date", "label", "one_off", "source")


def _job(conn, me, job_id: str) -> str:
    jid, client_id, _owner = load_job(conn, job_id)
    require_client(conn, me, client_id)
    return jid


# --- #127 / #128 / #129 ------------------------------------------------------------------------------------------

@mcp.catalog_tool
def pg_forecast_list(job_id: str) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        return wc.forecast_list(conn, _job(conn, me, job_id))


@mcp.catalog_tool
def pg_forecast_get(forecast_id: str) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        row = wc.load_forecast(conn, forecast_id)
        require_client(conn, me, row["client_id"])
        return wc.forecast_detail(conn, row["id"])


@mcp.catalog_tool
def pg_forecast_backtest_get(forecast_id: str, page: int = 1) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        row = wc.load_forecast(conn, forecast_id)
        require_client(conn, me, row["client_id"])
        return wc.backtest_view(conn, row["id"], page)


# --- #130 / #131 ---------------------------------------------------------------------------------------------------

@mcp.catalog_tool
def pg_forecast_impacts_list(job_id: str, include: str = "shown") -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        return wc.impacts_view(conn, _job(conn, me, job_id), include)


def preview(conn, user_id: str, impact_id: str, actions: Any) -> dict:
    """#131: refused while the person holds a forecast_write lease (the AI never tunes a forecast it words)."""
    if wc.holds_forecast_write(conn, user_id):
        raise TivorError("refused", "REFUSED_ROLE", "A what-if can't be run while you hold a What's coming writing "
                         "task.", "Submit or release that task first.")
    return wc.action_preview(conn, impact_id, actions)


@mcp.catalog_tool
def pg_forecast_action_preview(impact_id: str, actions: list[dict[str, Any]]) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        row = wc.load_impact(conn, impact_id)
        require_client(conn, me, row["client_id"])
        return preview(conn, me.user_id, row["id"], actions)


# --- #133 a known event: prepare -> the person confirms ---------------------------------------------------------------

def _event_check(conn, me, args: dict) -> dict:
    jid, client_id, _owner = load_job(conn, args.get("job_id"))
    require_client(conn, me, client_id)
    info = wc.check_event(conn, jid, {k: v for k, v in args.items() if k != "job_id"}, user_id=me.user_id,
                          roles=me.roles)
    return {"summary": info["summary"], "client_id": info["client_id"]}


def _event_apply(conn, me, args: dict, via: str) -> dict:
    return wc.add_event(conn, args["job_id"], {k: v for k, v in args.items() if k != "job_id"}, user_id=me.user_id,
                        roles=me.roles, via=via)


intents.register(Action("pg_forecast_event_add_prepare", "pg_forecast_event_add", _event_check, _event_apply))


def _event_args(**kw) -> dict:
    return {k: v for k, v in kw.items() if k in EVENT_ARGS and v is not None}


def _ask_event(ctx: Context, job_id: str, kind: str, amount: str, label: str, one_off: str,
               source: Any, direction: str | None = None, date: str | None = None):
    return intents.ask(ctx, "pg_forecast_event_add_prepare", _event_args(
        job_id=job_id, kind=kind, direction=direction, amount=amount, date=date, label=label, one_off=one_off,
        source=source))


@mcp.catalog_tool
async def pg_forecast_event_add_prepare(
        job_id: str, kind: str, amount: str, label: str, one_off: str, source: str | dict[str, Any],
        confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_event)],
        direction: str | None = None, date: str | None = None) -> Prepared:
    args = _event_args(job_id=job_id, kind=kind, direction=direction, amount=amount, date=date, label=label,
                       one_off=one_off, source=source)
    return await intents.finish("pg_forecast_event_add_prepare", args, confirm)


@mcp.catalog_tool
def pg_forecast_event_add(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_forecast_event_add", intent_id, nonce, via="panel")


# --- #134 / #135 ---------------------------------------------------------------------------------------------------

@mcp.catalog_tool
def pg_forecast_lastcheck_get(job_id: str) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        return wc.lastcheck_view(conn, _job(conn, me, job_id))


class TrackFilter(TypedDict, total=False):
    series: str
    method: str
    rule: str


@mcp.catalog_tool
def pg_forecast_track_record(filter: TrackFilter | None = None, page: int = 1) -> dict[str, Any]:
    me = current_caller()
    f = filter or {}
    with connect() as conn:
        return wc.track_record(conn, roles=me.roles, series=f.get("series"), method=f.get("method"),
                               rule=f.get("rule"), page=page)


__all__ = ["pg_forecast_list", "pg_forecast_get", "pg_forecast_backtest_get", "pg_forecast_impacts_list",
           "pg_forecast_action_preview", "pg_forecast_event_add_prepare", "pg_forecast_event_add",
           "pg_forecast_lastcheck_get", "pg_forecast_track_record", "preview"]
