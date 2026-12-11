"""The backend web server. Start: `python app.py api`. Try every endpoint: http://localhost:8000/docs

    services/api/routes/   the product API (02 §19): sign-in, clients, jobs, files, questions, settings, team, AI ...
    services/api/routes/pipeline.py   the console's Pipeline page: steps 4 to Prepare on synthetic files (developers)
    services/api/demo/     the demo console's mock API under /api/demo (developers)

The developer routes (pipeline, demo) need no sign-in and work on synthetic files only, so they are mounted only when
PG_ENV is local or test (the default). Staging and production never serve them.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from pg.auth.config import is_local
from pg.core.errors import TivorError
from pg.core.log import get_logger
from services.api.routes import activity, auth, clients, health, home, jobs, settings, uploads
from services.api.routes import ai as ai_routes, presence as presence_routes, team as team_routes
from services.api.routes import escalations as escalation_routes   # escalation.decide (harshan, item 1)
from services.api.routes import matching as matching_routes   # sub-step 8a (harshan, 8a.6)
from services.api.routes import monitor as monitor_routes
from services.api.routes import oauth as oauth_routes
from services.api.routes import questions as question_routes   # questions.list / questions.answer (harshan, S7-1)
from services.api.routes import labels as label_routes         # labels.decide: step 7's sort by hand on the web
from services.api.routes import view_links as view_link_routes   # files.viewLink / evidence.open (harshan, S7-3)
from services.api.routes import radar as radar_routes            # Prescribe P2-b (kamal)
from services.api.routes import solutions as solutions_routes    # Prescribe P3-b (kamal)
from services.api.routes import forecasts as forecasts_routes    # Prescribe P4-c (kamal)
from services.api.routes import steps as steps_routes            # steps 2-3 web confirm routes (kamal)
from services.api.routes import playbook_edit as playbook_edit_routes   # Task H item 1 (owner 2026-11-22)
from services.api.routes import dashboards as dashboards_routes  # dashboards.get + page gate (step 15)
from services.api.routes import viewers as viewer_routes  # viewers.login / list / invite / suspend (AT-7.1)
from services.api.routes import panel as panel_routes  # panel.data: the in-chat panels' detail path (C20)
from services.api.routes import rediagnosis as rediagnosis_routes   # quarterly re-check (change request 2026-11-22)
from services.api.routes import ext as ext_routes                   # outside sources (change request 2026-11-22 B)
from services.api.routes import drafts as draft_routes   # team drafts of the playbook and dashboard (D179)

log = get_logger("api")

PRODUCT_ROUTERS = (health.router, auth.router, clients.router, jobs.router, uploads.router, question_routes.router,
                   label_routes.router,
                   activity.router, home.router, settings.router, monitor_routes.router, ai_routes.router,
                   team_routes.router, presence_routes.router, oauth_routes.router, matching_routes.router,
                   escalation_routes.router, view_link_routes.router, radar_routes.router, solutions_routes.router,
                   forecasts_routes.router, steps_routes.router, playbook_edit_routes.router, dashboards_routes.router,
                   # dropped by merge 8603ac22, mounted again 2026-12-02:
                   viewer_routes.router, panel_routes.router, rediagnosis_routes.router, ext_routes.router,
                   draft_routes.router)


def developer_routers() -> tuple:
    """No sign-in, synthetic data from development-and-testing/testdata: local and test only. Imported only when mounted, so the
    production image needs nothing from development-and-testing/ (the demo console imports development-and-testing/scripts)."""
    from services.api import demo
    from services.api.routes import pipeline as pipeline_routes   # the console's Pipeline page (steps 4 to Prepare)
    return (pipeline_routes.router, demo.router)


async def tivor_error(_: Request, exc: TivorError) -> JSONResponse:
    return JSONResponse(exc.to_envelope(), status_code=exc.http_status)


async def bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    err = TivorError("invalid", "SCHEMA", "Some fields are missing or not allowed.",
                     "Check the highlighted fields and try again.",
                     details={"field_errors": [{"field": ".".join(map(str, e["loc"][1:])), "problem": e["msg"]}
                                               for e in exc.errors()]})
    return JSONResponse(err.to_envelope(), status_code=err.http_status)


async def unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unexpected error")
    err = TivorError("server", "INTERNAL", "Something went wrong on our side.", "Try again in a minute.", retryable=True)
    return JSONResponse(err.to_envelope(), status_code=500)


def create_app() -> FastAPI:
    """The API for the current PG_ENV: the product routes always, the developer routes only in local and test."""
    api = FastAPI(title="Tivor API", version="0.1.0",
                  description="The Tivor API. Locally it also serves the developer routes (pipeline, demo console).")
    for router in PRODUCT_ROUTERS + (developer_routers() if is_local() else ()):
        api.include_router(router)
    api.add_exception_handler(TivorError, tivor_error)
    api.add_exception_handler(RequestValidationError, bad_request)
    api.add_exception_handler(Exception, unexpected)
    from services.api import dev_signin
    dev_signin.install(api)                     # DEV_AUTO_SIGNIN: local development only (refused elsewhere)
    return api


app = create_app()
