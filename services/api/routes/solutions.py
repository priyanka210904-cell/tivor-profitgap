"""Step 10b on the web (02 §19.5; 10-TIVOR-SOLUTIONS §9.4; CLAUDE.md §0 items 4-6, §9.2 items 120, 121, 127):

    solutions.list      GET  /api/jobs/{job_id}/solutions                 solution.list_view     MCP #111
    solutions.get       GET  /api/solutions/{solution_id}                  solution.view          MCP #112
    projection.preview  GET  /api/solutions/{solution_id}/projection       projection.preview     MCP #113
                             ?scenario=cautious|expected|ambitious&l.<lever_id>=<value>
    buildChecks.list    GET  /api/build-checks?filter=waiting|answered|all  build_check.list_view  MCP #116
    buildChecks.get     GET  /api/build-checks/{build_check_id}            build_check.view       MCP #117
    buildCheck.answer   POST /api/build-checks/{build_check_id}/answer     build_check.answer     MCP #118
    buildCheck.remind   POST /api/build-checks/{build_check_id}/remind     build_check.remind     MCP #126
    opportunities.list  GET  /api/opportunities?stage=                     opportunity.list_view  MCP #124
    opportunity.update  POST /api/opportunities/{opportunity_id}/stage     opportunity.update     MCP #125

Every route runs as the signed-in person under row-level security. A builder sees build checks and the board, never
clients, jobs or solutions (a job or solution they cannot see is "not found"). Answering, reminding and moving a
stage are the person's own clicks (the web is the human door; chat goes through prepare -> confirm). Payback, the
24-month curve and the build price reach only builders, admins and reviewers (C7 #2). Keys are camelCase and every
number is a string (N3). The logic lives in pg.prescribe.build_check and part a's pg.prescribe.solutions.
"""

from __future__ import annotations

import importlib
import re
import uuid
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from pg.prescribe import build_check as bc
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.api.routes.jobs import load_job

router = APIRouter(tags=["solutions"], dependencies=[Depends(require_csrf)])

OWNER_MODULE = "pg.prescribe.solutions"
NOT_READY = "Nothing to show yet: this part of Tivor is still being built."


def _owner_module():
    try:
        return importlib.import_module(OWNER_MODULE)
    except ImportError as exc:
        if getattr(exc, "name", None) in (OWNER_MODULE, "pg.prescribe", None):
            return None
        raise


def _camel(key: str) -> str:
    return re.sub(r"_([a-z0-9])", lambda m: m.group(1).upper(), key)


def web(node: Any) -> Any:
    """camelCase keys; every number a string (N3); booleans and None unchanged."""
    if isinstance(node, bool) or node is None:
        return node
    if isinstance(node, (int, Decimal)):
        return str(node)
    if isinstance(node, float):                          # never expected: code hands over display strings
        raise TivorError("server", "INTERNAL", "A figure was not ready to show.", "Try again in a minute.",
                         retryable=True)
    if isinstance(node, dict):
        return {_camel(str(k)): web(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [web(v) for v in node]
    return node


def _for(user: WebUser, view: Any) -> Any:
    return web(view if bc.sees_internal(user.roles) else bc.client_safe(view))


def _load_solution(conn, solution_id: str, ctx: Ctx) -> dict:
    """The solution's job, through the person's own row-level security (a builder sees none)."""
    try:
        key = str(uuid.UUID(str(solution_id)))
    except ValueError:
        raise not_found("solution") from None
    row = conn.execute("SELECT id::text, job_id::text, client_id::text FROM solutions WHERE id = %s",
                       (key,)).fetchone()
    if row is None:
        raise not_found("solution")
    ctx.job_id, ctx.client_id = row[1], row[2]
    return {"id": row[0], "job_id": row[1], "client_id": row[2]}


def _check_ctx(conn, build_check_id: str, ctx: Ctx) -> dict:
    check = bc.load_check(conn, build_check_id)
    ctx.job_id, ctx.client_id = check["job_id"], check["client_id"]
    return check


# ---- solutions.list / solutions.get / projection.preview ----------------------------------------------------------

@router.get("/api/jobs/{job_id}/solutions")
def solutions_list(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        job = load_job(conn, job_id, ctx)
        module = _owner_module()
        if module is None or not hasattr(module, "list_solutions"):
            return Done({"jobId": job["id"], "ready": False, "solutions": [], "note": NOT_READY})
        rows = module.list_solutions(conn, job["id"], viewer_roles=tuple(user.roles), include_unconfirmed=True)
        items = [_for(user, dict(r)) for r in rows]
        note = "" if items else "No solutions for this job yet."
        return Done({"jobId": job["id"], "ready": True, "solutions": items, "note": note,
                     "quoteRequestTo": bc.quote_request_to(conn)})

    return run_action(user, "solution.list_view", work)


@router.get("/api/solutions/{solution_id}")
def solutions_get(solution_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        sol = _load_solution(conn, solution_id, ctx)
        module = _owner_module()
        if module is None or not hasattr(module, "get_solution"):
            return Done({"solutionId": sol["id"], "ready": False, "solution": None, "note": NOT_READY})
        full = module.get_solution(conn, sol["id"], viewer_roles=tuple(user.roles))
        return Done({"solutionId": sol["id"], "ready": True, "solution": _for(user, dict(full)),
                     "quoteRequestTo": bc.quote_request_to(conn), "note": ""})

    return run_action(user, "solution.view", work)


@router.get("/api/solutions/{solution_id}/projection")
def projection_preview(solution_id: str, request: Request,
                       scenario: Literal["cautious", "expected", "ambitious"] | None = None,
                       user: WebUser = Depends(current_user)):
    levers = {k[2:]: v for k, v in request.query_params.items() if k.startswith("l.") and len(k) > 2}

    def work(conn, ctx: Ctx) -> Done:
        sol = _load_solution(conn, solution_id, ctx)
        if scenario is None and not levers:
            bc.what_if({}, roles=user.roles, scenario=None, levers=None)       # refuses (SCHEMA)
        module = _owner_module()
        if module is None or not hasattr(module, "get_solution"):
            raise TivorError("invalid", "INPUTS_NOT_READY", NOT_READY, "Try again once the solution is ready.")
        full = dict(module.get_solution(conn, sol["id"], viewer_roles=tuple(user.roles)) or {})
        out = bc.what_if(full | {"solution_id": sol["id"]}, roles=user.roles, scenario=scenario,
                         levers=levers or None)
        return Done(web(out), audit_reason=out["scenario"])

    return run_action(user, "projection.preview", work)


# ---- buildChecks.list / buildChecks.get ------------------------------------------------------------------------

@router.get("/api/build-checks")
def build_checks_list(filter: Literal["waiting", "answered", "all"] = "waiting", page: int = 1, page_size: int = 20,
                      user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        return Done(web(bc.list_checks(conn, roles=user.roles, filter=filter, page=page, page_size=page_size)))

    return run_action(user, "build_check.list_view", work)


@router.get("/api/build-checks/{build_check_id}")
def build_checks_get(build_check_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        bc._require_builder(user.roles)
        _check_ctx(conn, build_check_id, ctx)
        return Done(web(bc.get_card(conn, build_check_id, roles=user.roles)))

    return run_action(user, "build_check.view", work)


# ---- buildCheck.answer / buildCheck.remind -----------------------------------------------------------------------

class AnswerBody(BaseModel):
    """10 §6.5: `yes` with the whole estimate, or `not_now` with its reason. No partner answer (C7 #7)."""
    model_config = ConfigDict(extra="forbid")
    answer: str
    weeks_low: str | None = None
    weeks_high: str | None = None
    cost_low: str | None = None
    cost_high: str | None = None
    running_monthly: str | None = None
    team: str | None = None
    risks: str | None = None
    reuse: str | None = None
    reason: str | None = None


@router.post("/api/build-checks/{build_check_id}/answer")
def build_check_answer(build_check_id: str, body: AnswerBody, user: WebUser = Depends(current_user),
                       key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        bc._require_builder(user.roles)
        _check_ctx(conn, build_check_id, ctx)
        args = {k: v for k, v in body.model_dump().items() if v is not None}
        out = bc.answer(conn, build_check_id, user_id=user.user_id, roles=user.roles, args=args, via="web",
                        audit=False, apply=False)
        # 0002 after build_checks: the answer is written under the builder's own row-level security; then code
        # (`buildcheck.apply`, for this check's client only) updates the solution and the board. A builder never
        # reads or writes solutions, projections or jobs.
        conn.commit()
        with connect() as code:
            applied = bc.apply_answer(code, out["build_check"]["id"], previous=out["previous"],
                                      late=out["build_check"]["late"])
        out["solution"] = {"status": applied["solution_status"]}
        out["opportunity"] = applied.get("opportunity")
        message = ("Saved. This solution can now be shown to the client once the job is approved."
                   if out["build_check"]["answer"] == "yes" else
                   "Saved. This solution will not be shown to the client.")
        view = {k: out[k] for k in ("build_check", "solution", "opportunity")} | {"message": message}
        return Done(web(view), audit_reason=out["audit_reason"])

    return run_action(user, "build_check.answer", work, key=key, body=body.model_dump(),
                      path=f"/api/build-checks/{build_check_id}/answer")


class RemindBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/api/build-checks/{build_check_id}/remind")
def build_check_remind(build_check_id: str, body: RemindBody | None = None, user: WebUser = Depends(current_user),
                       key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        _check_ctx(conn, build_check_id, ctx)
        out = bc.remind(conn, build_check_id, user_id=user.user_id, roles=user.roles, channel="web", audit=False)
        return Done(web(out), audit_reason=f"reminded {out['notified']} builders")

    return run_action(user, "build_check.remind", work, key=key, body={},
                      path=f"/api/build-checks/{build_check_id}/remind")


# ---- opportunities.list / opportunity.update ----------------------------------------------------------------------

@router.get("/api/opportunities")
def opportunities_list(stage: str | None = None, page: int = 1, page_size: int = 50,
                       user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        return Done(web(bc.list_opportunities(conn, roles=user.roles, stage=stage or None, page=page,
                                              page_size=page_size)))

    return run_action(user, "opportunity.list_view", work)


class StageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stage: str
    note: str = ""


@router.post("/api/opportunities/{opportunity_id}/stage")
def opportunity_update(opportunity_id: str, body: StageBody, user: WebUser = Depends(current_user),
                       key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        info = bc.check_opportunity_update(conn, opportunity_id, roles=user.roles, stage=body.stage, note=body.note)
        ctx.job_id, ctx.client_id = info["row"][3], info["row"][4]
        before = info["row"][5]
        out = bc.update_opportunity(conn, opportunity_id, user_id=user.user_id, roles=user.roles, stage=body.stage,
                                    note=body.note, via="web", audit=False)
        return Done(web(out), audit_reason=f"{before} -> {body.stage}")

    return run_action(user, "opportunity.update", work, key=key, body=body.model_dump(),
                      path=f"/api/opportunities/{opportunity_id}/stage")


__all__ = ["router", "web"]
