"""Step 2 scope tools (03 §8.4): #27 pg_scope_get (R), #28 pg_scope_confirm_prepare -> pg_scope_confirm (P -> H).

The person confirms with one choice per difference between the two lists (include / leave_out); agreed areas the
first reading marked weak are shown unticked and included only when ticked; up to 3 more areas may be added
(6 at most). Nothing is chosen for the person. The logic is services/orchestrator/scope_step.py, shared with the web
routes (scope.get / scope.confirm).
"""

from __future__ import annotations

from typing import Annotated, TypedDict

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.db.connect import connect
from services.mcp import intents
from services.mcp.caller import current_caller
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.orchestrator.scope_step import confirm_apply, confirm_check, scope_view


class ScopeView(TypedDict):
    job_id: str
    status: str
    problem_sentence: str | None
    proposed: list[dict]
    blind_list: list[dict]
    agreed: list[str]
    differences: list[dict]
    weak_unticked: list[str]
    confirmed: list[str]
    next: str


@mcp.catalog_tool
def pg_scope_get(job_id: str) -> ScopeView:
    me = current_caller()
    with connect() as conn:
        view = scope_view(conn, me, job_id)
    view.pop("owner_id")
    return view


intents.register(Action("pg_scope_confirm_prepare", "pg_scope_confirm", confirm_check, confirm_apply))


def _ask(ctx: Context, job_id: str, choices: dict[str, str] | None = None, add: list[str] | None = None):
    return intents.ask(ctx, "pg_scope_confirm_prepare", {"job_id": job_id, "choices": choices or {}, "add": add or []})


@mcp.catalog_tool
async def pg_scope_confirm_prepare(
        job_id: str, answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask)],
        choices: dict[str, str] | None = None, add: list[str] | None = None) -> Prepared:
    return await intents.finish("pg_scope_confirm_prepare",
                                {"job_id": job_id, "choices": choices or {}, "add": add or []}, answer)


@mcp.catalog_tool
def pg_scope_confirm(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_scope_confirm", intent_id, nonce, via="panel")
