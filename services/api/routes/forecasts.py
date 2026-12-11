"""What's coming (sub-step 10c) on the web (02 §19.5 forecasts.* rows; 15-FORECAST-TEAM §13.3, §13.4; CLAUDE.md §9.2
item 132; U2, U7, N3, S3, S4):

    forecasts.list          GET  /api/jobs/{job_id}/forecasts                  forecast.list_view        MCP #127
    forecasts.get           GET  /api/forecasts/{forecast_id}                   forecast.view             MCP #128
    forecasts.backtest      GET  /api/forecasts/{forecast_id}/backtest?page=    forecast.backtest_view    MCP #129
    forecasts.impacts       GET  /api/jobs/{job_id}/forecast-impacts?include=   forecast.impacts_view     MCP #130
    forecasts.actionPreview POST /api/forecast-impacts/{impact_id}/preview      forecast.preview          MCP #131
    forecasts.eventAdd      POST /api/jobs/{job_id}/forecast-events             forecast.event_add        MCP #133
    forecasts.lastcheck     GET  /api/jobs/{job_id}/forecast-lastcheck          forecast.lastcheck_view   MCP #134
    forecasts.trackRecord   GET  /api/admin/forecast-track-record               forecast.track_record_view MCP #135

Every route runs as the signed-in person under row-level security (a job, forecast or impact they cannot see is
"not found"). Adding a known event is the person's own click (the web is the human door; chat goes through
prepare -> confirm); the person's request is checked on their own connection, then code writes the client fact.
Keys are camelCase and every number is a string (N3). The words and figures come from
pg.prescribe.whats_coming_view (code).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.prescribe import whats_coming_view as wc
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.api.routes.jobs import load_job
from services.api.routes.solutions import web

router = APIRouter(tags=["forecasts"], dependencies=[Depends(require_csrf)])


def _forecast(conn, forecast_id: str, ctx: Ctx) -> dict:
    row = wc.load_forecast(conn, forecast_id)          # row-level security: another client's forecast is not found
    ctx.job_id, ctx.client_id = row["job_id"], row["client_id"]
    return row


@router.get("/api/jobs/{job_id}/forecasts")
def forecasts_list(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        return Done(web(wc.forecast_list(conn, job["id"])))

    return run_action(user, "forecast.list_view", work)


@router.get("/api/forecasts/{forecast_id}")
def forecasts_get(forecast_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        row = _forecast(conn, forecast_id, ctx)
        return Done(web(wc.forecast_detail(conn, row["id"])))

    return run_action(user, "forecast.view", work)


@router.get("/api/forecasts/{forecast_id}/backtest")
def forecasts_backtest(forecast_id: str, page: int = 1, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        row = _forecast(conn, forecast_id, ctx)
        return Done(web(wc.backtest_view(conn, row["id"], page)))

    return run_action(user, "forecast.backtest_view", work)


@router.get("/api/jobs/{job_id}/forecast-impacts")
def forecasts_impacts(job_id: str, include: Literal["shown", "all"] = "shown", user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        return Done(web(wc.impacts_view(conn, job["id"], include)), audit_reason=include)

    return run_action(user, "forecast.impacts_view", work)


class PreviewBody(BaseModel):
    """15 §13.4: {"actions": [{action_key, scenario} | {action_key, levers{lever_id: value}}]}; values are text."""
    model_config = ConfigDict(extra="forbid")
    actions: list[dict[str, Any]]


@router.post("/api/forecast-impacts/{impact_id}/preview")
def forecasts_preview(impact_id: str, body: PreviewBody, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        row = wc.load_impact(conn, impact_id)
        ctx.job_id, ctx.client_id = row["job_id"], row["client_id"]
        if wc.holds_forecast_write(conn, user.user_id):
            raise TivorError("refused", "REFUSED_ROLE", "A what-if can't be run while you hold a What's coming "
                             "writing task.", "Submit or release that task first.")
        return Done(web(wc.action_preview(conn, row["id"], body.actions)))

    return run_action(user, "forecast.preview", work)


class EventBody(BaseModel):
    """15 §13.1 #133: one-off events only; the amount and date exactly as the person gave them."""
    model_config = ConfigDict(extra="forbid")
    kind: str
    direction: str | None = None
    amount: Any = None
    date: str | None = None
    label: str | None = None
    one_off: str | None = None
    source: Any = None


@router.post("/api/jobs/{job_id}/forecast-events")
def forecasts_event_add(job_id: str, body: EventBody, user: WebUser = Depends(current_user),
                        key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        args = {k: v for k, v in body.model_dump().items() if v is not None}
        wc.check_event(conn, job["id"], args, user_id=user.user_id, roles=user.roles)
        with connect() as code:                         # code writes the client fact after the person's checks
            out = wc.add_event(code, job["id"], args, user_id=user.user_id, roles=user.roles, via="web")
        return Done(web(out), audit_reason=f"{out['kind']} {out['fact_code']}")

    return run_action(user, "forecast.event_add", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/forecast-events")


@router.get("/api/jobs/{job_id}/forecast-lastcheck")
def forecasts_lastcheck(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        return Done(web(wc.lastcheck_view(conn, job["id"])))

    return run_action(user, "forecast.lastcheck_view", work)


@router.get("/api/admin/forecast-track-record")
def forecasts_track_record(series: str | None = None, method: str | None = None, rule: str | None = None,
                           page: int = 1, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        return Done(web(wc.track_record(conn, roles=user.roles, series=series, method=method, rule=rule,
                                        page=page)))

    return run_action(user, "forecast.track_record_view", work)


__all__ = ["router"]
