"""Step 12b in chat (03 §8.9c #107-#110; 09 §5; panel C15; CLAUDE.md §9.2 items 116, 117):

    #107 pg_modules_list            R  members   G12b (read)  the sections allowed for this job, each figure's status
    #108 pg_dashboard_spec_get      R  members   G12b (read)  the layout, its code checks, the dashboard check, edits
    #109 pg_dashboard_edit_prepare -> pg_dashboard_edit
                                    P -> H  owner, analyst on the job   code re-validates the whole layout
    #110 pg_submit_dashboard_spec   W  lease holder (compose_dashboard)  V-02 ... V-18, then stored as a draft

The checks live in pg.prescribe.dashboard_spec, shared with the web twins `modules.list`, `dashboard.spec`,
`dashboard.edit`. Step 12b composes and tests the page (services/orchestrator/dashboard_step.py); #107/#108 refuse with
REFUSED_STAGE_LOCKED until the step is reached.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.db.connect import connect
from pg.outputs import jobs as J
from pg.prescribe import dashboard_spec as DS
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.mcp.tools.partner_submit import _make, _union_schema

STEP = "12b"


def _job(conn, me, job_id: str) -> dict:
    job = J.load_job(conn, job_id)
    require_client(conn, me, job["client_id"])
    if not J.step_reached(conn, job["id"], STEP):
        raise J.stage_locked("The dashboard step has not started for this job.",
                             "It starts after the playbook is written and checked.")
    return job


@mcp.catalog_tool
def pg_modules_list(job_id: str) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        job = _job(conn, me, job_id)
        ctx, served = DS.context_for_job(conn, job)
    served["not_for_proof"] = DS.assumption_refs(ctx)
    served["note"] = ("Only sections marked offered may be used. A section that is not offered names the records "
                      "it needs; ask the client for them in two versions. A section whose metrics list is empty "
                      "draws only its table: give it metric_refs [] and cite its proof items instead. A proof item "
                      "cites only a proved figure: a figure in not_for_proof is an assumption and is refused as "
                      "proof (check V-15), even where the Solution panel cites it. In the money flow and the largest "
                      "payments table each row carries the tag of its own figure: a sorted kind of payment or "
                      "receipt is tagged by its own category total, and only the money not yet sorted is tagged A; "
                      "a total that includes that unsorted money is A.")
    return {"job_id": job["id"], **{k: (str(v) if isinstance(v, int) and not isinstance(v, bool) else v)
                                    for k, v in served.items()}}


@mcp.catalog_tool
def pg_dashboard_spec_get(job_id: str, version: int | None = None) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        return DS.get_spec(conn, _job(conn, me, job_id), version)


# --- #109 -------------------------------------------------------------------------------------------------------

def _edit_check(conn, me, args: dict) -> dict:
    info = DS.edit_check(conn, me, args)
    require_client(conn, me, info["client_id"])
    return {"summary": info["summary"], "client_id": info["client_id"]}


intents.register(Action("pg_dashboard_edit_prepare", "pg_dashboard_edit", _edit_check, DS.edit_apply))


def _ask_edit(ctx: Context, job_id: str, spec_version: int, edits: list[dict[str, Any]]):
    return intents.ask(ctx, "pg_dashboard_edit_prepare",
                       {"job_id": job_id, "spec_version": spec_version, "edits": edits})


@mcp.catalog_tool
async def pg_dashboard_edit_prepare(job_id: str, spec_version: int, edits: list[dict[str, Any]],
                                    confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_edit)]) -> Prepared:
    return await intents.finish("pg_dashboard_edit_prepare",
                                {"job_id": job_id, "spec_version": spec_version, "edits": edits}, confirm)


@mcp.catalog_tool
def pg_dashboard_edit(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_dashboard_edit", intent_id, nonce, via="panel")


# --- #110 -------------------------------------------------------------------------------------------------------

SCHEMAS = ("dashboard_spec.v1", "dashboard_spec.v2")     # v2: kpis 1-6 (owner item J2, 2026-12-03)
_submit, SPEC = _make("pg_submit_dashboard_spec", SCHEMAS, ("pg.prescribe.dashboard_spec", "handle_dashboard_spec"))
pg_submit_dashboard_spec = mcp.catalog_tool(_submit)
mcp.advertise_input("pg_submit_dashboard_spec", _union_schema(SCHEMAS))

__all__ = ["pg_modules_list", "pg_dashboard_spec_get", "pg_dashboard_edit_prepare", "pg_dashboard_edit",
           "pg_submit_dashboard_spec"]
