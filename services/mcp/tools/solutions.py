"""Step 10b in chat (03 §8 #111-#118, #124-#126; CLAUDE.md §0 items 4-6, §9.2 items 120, 121, 126; W4):

    #111 pg_solutions_list      R  members         part a's pg.prescribe.solutions.list_solutions
    #112 pg_solution_get        R  members         part a's pg.prescribe.solutions.get_solution
    #113 pg_projection_preview  R  members         code computes (pg.prescribe.projection) from the solution's spec;
                                                   refused for a person holding a design_solution task
    #114 pg_submit_solution     W                  registered in partner_submit.py (owner: handle_solution)
    #115 pg_submit_build_spec   W                  registered in partner_submit.py (owner: handle_build_spec)
    #116 pg_build_checks_list   R  builder, admin  pg.prescribe.build_check.list_checks
    #117 pg_build_check_get     R  builder, admin  the card, never a client or party name
    #118 pg_build_check_answer_prepare -> pg_build_check_answer       P -> H (the model cannot commit)
    #124 pg_opportunities_list  R  admin, builder  client names to admins only
    #125 pg_opportunity_update_prepare -> pg_opportunity_update       P -> H
    #126 pg_build_check_remind  D  owner, admin    once per 4 hours per check; in-app only, no email

Payback, the 24-month curve and the build price are internal (C7 #2): only builders, admins and reviewers (the
builder view and sign-off) get them; everyone else gets `client_safe` views. Every number is a string (N3).
"""

from __future__ import annotations

import importlib
from typing import Annotated, Any, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from pg.prescribe import build_check as bc
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.mcp.tools.radar import as_strings, load_job

OWNER_MODULE = "pg.prescribe.solutions"
NOT_READY = "Nothing to show yet: this part of Tivor is still being built."


def owner_module():
    """Part a's pg.prescribe.solutions, or None while it is not built (a failure inside it is not hidden)."""
    try:
        return importlib.import_module(OWNER_MODULE)
    except ImportError as exc:
        if getattr(exc, "name", None) in (OWNER_MODULE, "pg.prescribe", None):
            return None
        raise


def _solution_row(conn, solution_id: str) -> tuple[str, str, str]:
    """(solution id, job id, client id), or NOT_FOUND."""
    import uuid

    try:
        key = str(uuid.UUID(str(solution_id)))
    except ValueError:
        raise not_found("solution") from None
    row = conn.execute("SELECT id::text, job_id::text, client_id::text FROM solutions WHERE id = %s",
                       (key,)).fetchone()
    if row is None:
        raise not_found("solution")
    return row


def view_for(roles, view: Any) -> Any:
    """Internal figures only for the builder view and sign-off (C7 #2)."""
    return as_strings(view if bc.sees_internal(roles) else bc.client_safe(view))


# --- #111 / #112 ------------------------------------------------------------------------------------------------

class SolutionList(TypedDict):
    job_id: str
    ready: bool
    solutions: list[dict]
    note: str


@mcp.catalog_tool
def pg_solutions_list(job_id: str) -> SolutionList:
    me = current_caller()
    with connect() as conn:
        job_id, client_id, _owner = load_job(conn, job_id)
        require_client(conn, me, client_id)
        module = owner_module()
        if module is None or not hasattr(module, "list_solutions"):
            return {"job_id": job_id, "ready": False, "solutions": [], "note": NOT_READY}
        rows = module.list_solutions(conn, job_id, viewer_roles=tuple(me.roles), include_unconfirmed=True)
    items = [view_for(me.roles, dict(r)) for r in rows]
    note = ("Only solutions Tivor engineering said yes to ever reach the client. A build price and payback never "
            "go into client text." if items else "No solutions for this job yet.")
    return {"job_id": job_id, "ready": True, "solutions": items, "note": note}


class SolutionGet(TypedDict):
    solution_id: str
    ready: bool
    solution: dict | None
    note: str


@mcp.catalog_tool
def pg_solution_get(solution_id: str) -> SolutionGet:
    me = current_caller()
    with connect() as conn:
        sid, _job, client_id = _solution_row(conn, solution_id)
        require_client(conn, me, client_id)
        module = owner_module()
        if module is None or not hasattr(module, "get_solution"):
            return {"solution_id": sid, "ready": False, "solution": None, "note": NOT_READY}
        sol = module.get_solution(conn, sid, viewer_roles=tuple(me.roles))
    return {"solution_id": sid, "ready": True, "solution": view_for(me.roles, dict(sol)),
            "note": "Quote figures exactly as given; a projection is a projection, not a promise."}


# --- #113 the what-if ---------------------------------------------------------------------------------------------

def preview(conn, roles, user_id: str, solution_id: str, scenario: str | None, levers: dict | None) -> dict:
    """#113: refused for a person holding a design_solution task (the AI never tunes a projection, NN-11); then
    code works it out (pg.prescribe.build_check.what_if) from part a's projection spec."""
    sid, _job, _client = _solution_row(conn, solution_id)
    holding = conn.execute(
        """SELECT 1 FROM leases l JOIN tasks t ON t.id = l.task_id
           WHERE l.user_id = %s AND l.ended_at IS NULL AND l.expires_at > now() AND t.kind = 'design_solution'
           LIMIT 1""", (user_id,)).fetchone()
    if holding:
        raise TivorError("refused", "REFUSED_ROLE", "A what-if can't be run while you hold a solution-writing task.",
                         "Submit or release that task first.")
    module = owner_module()
    if module is None or not hasattr(module, "get_solution"):
        raise TivorError("invalid", "INPUTS_NOT_READY", NOT_READY, "Try again once the solution is ready.")
    if scenario is None and not levers:
        bc.what_if({}, roles=roles, scenario=None, levers=None)    # refuses (SCHEMA) before reading anything
    sol = module.get_solution(conn, sid, viewer_roles=tuple(roles))
    return as_strings(bc.what_if(dict(sol or {}) | {"solution_id": sid}, roles=roles, scenario=scenario,
                                 levers=levers))


class Preview(TypedDict, total=False):
    solution_id: str
    scenario: str
    currency: str
    levers: dict
    outputs: list[dict]
    note: str
    redeploy_or_reduce: str
    curve: dict
    payback_from_curve: bool


@mcp.catalog_tool
def pg_projection_preview(solution_id: str, scenario: str | None = None,
                          levers: dict[str, str] | None = None) -> Preview:
    me = current_caller()
    with connect() as conn:
        _sid, _job, client_id = _solution_row(conn, solution_id)
        require_client(conn, me, client_id)
        return preview(conn, me.roles, me.user_id, solution_id, scenario, levers)


# --- #116 / #117 the builders' queue and card ----------------------------------------------------------------------

class CheckList(TypedDict):
    checks: list[dict]
    next_check_at: str | None
    message: str
    filter: str
    page: str
    has_more: bool
    counts: dict


@mcp.catalog_tool
def pg_build_checks_list(filter: str = "waiting", page: int = 1) -> CheckList:
    me = current_caller()
    with connect() as conn:
        return as_strings(bc.list_checks(conn, roles=me.roles, filter=filter, page=page))


@mcp.catalog_tool
def pg_build_check_get(build_check_id: str) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        return as_strings(bc.get_card(conn, build_check_id, roles=me.roles))


# --- #118 the answer: prepare -> the person confirms --------------------------------------------------------------

ANSWER_ARGS = ("build_check_id", "answer", "weeks_low", "weeks_high", "cost_low", "cost_high", "running_monthly",
               "team", "risks", "reuse", "reason")


def _answer_check(conn, me, args: dict) -> dict:
    info = bc.check_answer(conn, args.get("build_check_id"), roles=me.roles,
                           args={k: v for k, v in args.items() if k != "build_check_id"})
    return {"summary": info["summary"], "client_id": info["check"]["client_id"]}


def _answer_apply(conn, me, args: dict, via: str) -> dict:
    out = bc.answer(conn, args["build_check_id"], user_id=me.user_id, roles=me.roles,
                    args={k: v for k, v in args.items() if k != "build_check_id"}, via=via)
    return as_strings({k: out[k] for k in ("build_check", "solution", "opportunity")})


intents.register(Action("pg_build_check_answer_prepare", "pg_build_check_answer", _answer_check, _answer_apply))


def _answer_args(**kw) -> dict:
    return {k: v for k, v in kw.items() if k in ANSWER_ARGS and v is not None}


def _ask_answer(ctx: Context, build_check_id: str, answer: str, weeks_low: str | None = None,
                weeks_high: str | None = None, cost_low: str | None = None, cost_high: str | None = None,
                running_monthly: str | None = None, team: str | None = None, risks: str | None = None,
                reuse: str | None = None, reason: str | None = None):
    return intents.ask(ctx, "pg_build_check_answer_prepare", _answer_args(
        build_check_id=build_check_id, answer=answer, weeks_low=weeks_low, weeks_high=weeks_high, cost_low=cost_low,
        cost_high=cost_high, running_monthly=running_monthly, team=team, risks=risks, reuse=reuse, reason=reason))


@mcp.catalog_tool
async def pg_build_check_answer_prepare(
        build_check_id: str, answer: str,
        confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_answer)],
        weeks_low: str | None = None, weeks_high: str | None = None, cost_low: str | None = None,
        cost_high: str | None = None, running_monthly: str | None = None, team: str | None = None,
        risks: str | None = None, reuse: str | None = None, reason: str | None = None) -> Prepared:
    args = _answer_args(build_check_id=build_check_id, answer=answer, weeks_low=weeks_low, weeks_high=weeks_high,
                        cost_low=cost_low, cost_high=cost_high, running_monthly=running_monthly, team=team,
                        risks=risks, reuse=reuse, reason=reason)
    return await intents.finish("pg_build_check_answer_prepare", args, confirm)


@mcp.catalog_tool
def pg_build_check_answer(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_build_check_answer", intent_id, nonce, via="panel")


# --- #126 remind ---------------------------------------------------------------------------------------------------

class Reminded(TypedDict):
    build_check_id: str
    reminded: bool
    notified: str
    next_allowed_at: str
    message: str


@mcp.catalog_tool
def pg_build_check_remind(build_check_id: str) -> Reminded:
    me = current_caller()
    with connect() as conn:
        check = bc.load_check(conn, build_check_id)
        if not me.has_role("admin"):
            require_client(conn, me, check["client_id"])
        return as_strings(bc.remind(conn, build_check_id, user_id=me.user_id, roles=me.roles, channel="mcp"))


# --- #124 / #125 the Opportunities board --------------------------------------------------------------------------

class Board(TypedDict):
    opportunities: list[dict]
    page: str
    has_more: bool
    stages: list[dict]
    quote_request_to: str
    message: str
    note: str


@mcp.catalog_tool
def pg_opportunities_list(filter: dict[str, str] | None = None, page: int = 1) -> Board:
    me = current_caller()
    stage = (filter or {}).get("stage") or None
    with connect() as conn:
        return as_strings(bc.list_opportunities(conn, roles=me.roles, stage=stage, page=page))


def _move_check(conn, me, args: dict) -> dict:
    info = bc.check_opportunity_update(conn, args.get("opportunity_id"), roles=me.roles, stage=args.get("stage"),
                                       note=args.get("note"))
    return {"summary": info["summary"], "client_id": info["row"][4]}


def _move_apply(conn, me, args: dict, via: str) -> dict:
    return bc.update_opportunity(conn, args["opportunity_id"], user_id=me.user_id, roles=me.roles,
                                 stage=args["stage"], note=args["note"], via=via)


intents.register(Action("pg_opportunity_update_prepare", "pg_opportunity_update", _move_check, _move_apply))


def _ask_move(ctx: Context, opportunity_id: str, stage: str, note: str = ""):
    return intents.ask(ctx, "pg_opportunity_update_prepare",
                       {"opportunity_id": opportunity_id, "stage": stage, "note": note})


@mcp.catalog_tool
async def pg_opportunity_update_prepare(opportunity_id: str, stage: str,
                                        confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_move)],
                                        note: str = "") -> Prepared:
    return await intents.finish("pg_opportunity_update_prepare",
                                {"opportunity_id": opportunity_id, "stage": stage, "note": note}, confirm)


@mcp.catalog_tool
def pg_opportunity_update(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_opportunity_update", intent_id, nonce, via="panel")


__all__ = ["pg_solutions_list", "pg_solution_get", "pg_projection_preview", "pg_build_checks_list",
           "pg_build_check_get", "pg_build_check_answer_prepare", "pg_build_check_answer", "pg_build_check_remind",
           "pg_opportunities_list", "pg_opportunity_update_prepare", "pg_opportunity_update", "preview", "view_for",
           "owner_module"]
