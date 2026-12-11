"""The panels' detail path (action `panel.data`, 02 §19.5; 03 §9.4; 05 UI-P04; CLAUDE.md S3, S4).

    GET /api/panel/forecast?job_id=                        C20: the list, every series in full, impacts, last check,
                                                           and `extras` (wc.panel_extras)
    GET /api/panel/forecast-backtest?forecast_id=&page=    C20 fullscreen "How we tested this"
    GET /api/panel/forecast-track-record?page=             C20 admin tab (team token)
    OPTIONS /api/panel/...                                 the browser's preflight

`Authorization: Bearer <panel token>` (pg.auth.panel_tokens; 5 minutes, read-only, one scope). Only from the two
sandbox origins: Claude's `<hash>.claudemcpcontent.com`, and ChatGPT's `ui.domain` named per deployment in
PANEL_ORIGINS (comma-separated). Another origin, another job or the wrong kind of token -> 403 REFUSED_SCOPE; a
missing, unknown or expired token, or a person no longer active -> 401 SESSION_EXPIRED. The data is read as the
token's person under row-level security, and every answer is exactly what the chat tool returns (the same display
strings, snake_case keys), so the panel draws chat results and detail data with one renderer. The one addition is
the forecast answer's `extras` key, which no chat tool carries, so the model's context is unchanged: chart sizing
values (code's exact decimals, used only to place marks; owner choice 2026-12-01, a recorded deviation), the
recommendation id and proof ordinals behind "See proof", the lever ranges behind "Try other values", and the
known events. Every read is audited with the token id.
"""

from __future__ import annotations

import os
import uuid
import re
from typing import Any, Callable

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from pg.audit import append
from pg.auth import panel_tokens
from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.prescribe import whats_coming_view as wc
from services.api.db import rls_connection

router = APIRouter(tags=["panel"])
CLAUDE_SANDBOX = re.compile(r"^https://[a-z0-9-]+\.claudemcpcontent\.com$")


def origin_ok(origin: str | None) -> bool:
    if not origin:
        return False
    extra = {o.strip().rstrip("/") for o in os.environ.get("PANEL_ORIGINS", "").split(",") if o.strip()}
    return bool(CLAUDE_SANDBOX.match(origin)) or origin in extra


def _cors(origin: str) -> dict[str, str]:
    return {"Access-Control-Allow-Origin": origin, "Vary": "Origin", "Cache-Control": "no-store"}


def _scope_error(message: str) -> TivorError:
    return TivorError("refused", "REFUSED_SCOPE", message, "Open the panel again from the chat.")


def _expired() -> TivorError:
    return TivorError("session_expired", "SESSION_EXPIRED", "This panel's access has ended.",
                      "Ask for the view again in the chat; panel access lasts 5 minutes.")


def _error(err: TivorError, origin: str | None) -> JSONResponse:
    headers = _cors(origin) if origin_ok(origin) else {"Cache-Control": "no-store"}
    return JSONResponse(err.to_envelope(), status_code=err.http_status, headers=headers)


def _serve(request: Request, view: str, scope_of: Callable[[Any], str | None],
           read: Callable[[Any, dict], Any]) -> Response:
    """Origin, token, scope, then the read as the token's person; one audit row per answer or refusal."""
    origin = request.headers.get("origin")
    if not origin_ok(origin):
        return _error(_scope_error("This panel can only be opened inside Claude or ChatGPT."), origin)
    auth = request.headers.get("authorization", "")
    raw = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    with connect() as conn:
        holder = panel_tokens.check(conn, raw)
    if holder is None:
        return _error(_expired(), origin)
    try:
        with rls_connection(holder["user_id"]) as conn:
            wanted = scope_of(conn)
            if wanted != holder["scope"]:
                append(conn, actor_kind="person", channel="web", action="panel.data", outcome="refused",
                       user_id=holder["user_id"], client_id=holder["client_id"], job_id=holder["job_id"],
                       reason=f"{view}: outside the scope of panel token {holder['id']}")
                conn.commit()
                raise _scope_error("This panel can only show the job it was opened for.")
            body = read(conn, holder)
            append(conn, actor_kind="person", channel="web", action="panel.data", outcome="ok",
                   user_id=holder["user_id"], client_id=holder["client_id"], job_id=holder["job_id"],
                   reason=f"{view} via panel token {holder['id']}")
    except TivorError as err:
        return _error(err, origin)
    return JSONResponse(body, headers=_cors(origin))


def _job_scope(conn, job_id: str) -> str | None:
    try:
        key = str(uuid.UUID(str(job_id)))
    except ValueError:
        return None
    row = conn.execute("SELECT id::text FROM jobs WHERE id = %s AND status <> 'purged'", (key,)).fetchone()
    return f"job:{row[0]}" if row else None                  # row-level security: another client's job is not found


@router.get("/api/panel/forecast")
def panel_forecast(job_id: str, request: Request):
    def read(conn, holder):
        jid = holder["job_id"]
        listed = wc.forecast_list(conn, jid)
        impacts = wc.impacts_view(conn, jid, "shown")
        return {"list": listed, "impacts": impacts, "lastcheck": wc.lastcheck_view(conn, jid),
                "series": [wc.forecast_detail(conn, s["forecast_id"]) for s in listed["series"]
                           if s.get("forecast_id")],
                "extras": wc.panel_extras(conn, jid, listed, impacts)}   # the panel only: sizing, proof, levers, events

    return _serve(request, "forecast", lambda conn: _job_scope(conn, job_id), read)


@router.get("/api/panel/forecast-backtest")
def panel_forecast_backtest(forecast_id: str, request: Request, page: int = 1):
    def scope(conn):
        try:
            return f"job:{wc.load_forecast(conn, forecast_id)['job_id']}"
        except TivorError:
            return None

    return _serve(request, "forecast-backtest", scope, lambda conn, _h: wc.backtest_view(conn, forecast_id, page))


@router.get("/api/panel/forecast-track-record")
def panel_forecast_track_record(request: Request, page: int = 1):
    def read(conn, holder):
        roles = conn.execute("SELECT roles::text[] FROM users WHERE id = %s", (holder["user_id"],)).fetchone()[0]
        return wc.track_record(conn, roles=roles, page=page)

    return _serve(request, "forecast-track-record", lambda conn: "team", read)


@router.options("/api/panel/{rest:path}", include_in_schema=False)
def panel_preflight(rest: str, request: Request):
    origin = request.headers.get("origin")
    if not origin_ok(origin):
        return _error(_scope_error("This panel can only be opened inside Claude or ChatGPT."), origin)
    return Response(status_code=204, headers={**_cors(origin), "Access-Control-Allow-Methods": "GET",
                                              "Access-Control-Allow-Headers": "authorization",
                                              "Access-Control-Max-Age": "300"})
