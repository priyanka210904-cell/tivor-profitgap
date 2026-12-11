"""Next steps and follow-ups in chat (03 §8.9c #106, #121-#123; 11-PROACTIVE §6, §7; panel C18):

    #106 pg_next_steps               R  all (own items; a builder sees build checks only)
    #121 pg_followups_list           R  members      due dates computed by code
    #122 pg_followup_done_prepare -> pg_followup_done   P -> H  owner, admin
    #123 pg_submit_followup_plan     W  lease holder (followup_plan)   code computes due dates, creates the rows

Shared code: pg.prescribe.next_steps and pg.prescribe.followups (web twins `nextSteps.get`, `followups.list`,
`followup.done`). Follow-ups exist once step 15 delivered a job and its follow-up plan passed code's checks
(pg.publish.followup posts the plan task); until then the answers say none are due.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.db.connect import connect
from pg.prescribe import followups as F
from pg.prescribe import next_steps as N
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.mcp.tools.partner_submit import _make, _union_schema


@mcp.catalog_tool
def pg_next_steps(scope: str = "mine", job_id: str | None = None, page: int = 1) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        return N.next_steps(conn, me, scope=scope, job_id=job_id, page=page, visible_clients=me.client_ids)


@mcp.catalog_tool
def pg_followups_list(filter: str = "mine", job_id: str | None = None, due_before: str | None = None) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        return F.list_followups(conn, me, filter=filter, job_id=job_id, due_before=due_before,
                                visible_clients=me.client_ids)


def _done_check(conn, me, args: dict) -> dict:
    info = F.done_check(conn, me, args)
    if "admin" not in me.roles:
        require_client(conn, me, info["client_id"])
    return {"summary": info["summary"], "client_id": info["client_id"]}


intents.register(Action("pg_followup_done_prepare", "pg_followup_done", _done_check, F.done_apply))


def _args(followup_id: str, outcome: str, note: str, snooze_days: int | None) -> dict:
    return {"followup_id": followup_id, "outcome": outcome, "note": note,
            **({"snooze_days": snooze_days} if snooze_days is not None else {})}


def _ask_done(ctx: Context, followup_id: str, outcome: str, note: str, snooze_days: int | None = None):
    return intents.ask(ctx, "pg_followup_done_prepare", _args(followup_id, outcome, note, snooze_days))


@mcp.catalog_tool
async def pg_followup_done_prepare(followup_id: str, outcome: str, note: str,
                                   confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_done)],
                                   snooze_days: int | None = None) -> Prepared:
    return await intents.finish("pg_followup_done_prepare", _args(followup_id, outcome, note, snooze_days), confirm)


@mcp.catalog_tool
def pg_followup_done(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_followup_done", intent_id, nonce, via="panel")


SCHEMAS = ("followup_plan.v1",)
_submit, SPEC = _make("pg_submit_followup_plan", SCHEMAS, ("pg.prescribe.followups", "handle_followup_plan"))
pg_submit_followup_plan = mcp.catalog_tool(_submit)
mcp.advertise_input("pg_submit_followup_plan", _union_schema(SCHEMAS))

__all__ = ["pg_next_steps", "pg_followups_list", "pg_followup_done_prepare", "pg_followup_done",
           "pg_submit_followup_plan"]
