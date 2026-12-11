"""Step 12 after its tries: the person edits the playbook text (Task H, owner decision 2026-11-22; 04 step 12
"Retries", §3.18 `edit_text`):

    #139 pg_playbook_sections_get        R       members        every section, its text with placeholders, problems
    #140 pg_playbook_edit_text_prepare -> pg_playbook_edit_text
                                         P -> H  owner, admin   one section; code runs the writer's checks again

Same code as the web routes `playbook.sections` and `playbook.editText` (services.orchestrator.edit_text), so web
and chat give the same answers (U7). A typed number is refused (NUMERAL_SCAN), like every writer lint.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.elicitation import ElicitationResult
from mcp.server.mcpserver import Context, Resolve

from pg.db.connect import connect
from services.mcp import intents
from services.mcp.caller import current_caller, require_client
from services.mcp.intents import Action, ConfirmForm
from services.mcp.server import mcp
from services.mcp.tools.confirm import Committed, Prepared
from services.orchestrator import edit_text as E


@mcp.catalog_tool
def pg_playbook_sections_get(job_id: str) -> dict[str, Any]:
    me = current_caller()
    with connect() as conn:
        out = E.view(conn, me, job_id)
        require_client(conn, me, out["client_id"])
    return out


def _check(conn, me, args: dict) -> dict:
    info = E.edit_check(conn, me, args)
    require_client(conn, me, info["client_id"])
    return {"summary": info["summary"], "client_id": info["client_id"]}


def _apply(conn, me, args: dict, via: str) -> dict:
    _check(conn, me, args)
    return E.edit_apply(conn, me, args, via)


intents.register(Action("pg_playbook_edit_text_prepare", "pg_playbook_edit_text", _check, _apply))


def _args(job_id: str, section_id: str, markdown_with_placeholders: str, claims: list[dict[str, Any]] | None) -> dict:
    out: dict[str, Any] = {"job_id": job_id, "section_id": section_id,
                           "markdown_with_placeholders": markdown_with_placeholders}
    if claims is not None:
        out["claims"] = claims
    return out


def _ask(ctx: Context, job_id: str, section_id: str, markdown_with_placeholders: str,
         claims: list[dict[str, Any]] | None = None):
    return intents.ask(ctx, "pg_playbook_edit_text_prepare",
                       _args(job_id, section_id, markdown_with_placeholders, claims))


@mcp.catalog_tool
async def pg_playbook_edit_text_prepare(job_id: str, section_id: str, markdown_with_placeholders: str,
                                        confirm: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask)],
                                        claims: list[dict[str, Any]] | None = None) -> Prepared:
    return await intents.finish("pg_playbook_edit_text_prepare",
                                _args(job_id, section_id, markdown_with_placeholders, claims), confirm)


@mcp.catalog_tool
def pg_playbook_edit_text(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_playbook_edit_text", intent_id, nonce, via="panel")


__all__ = ["pg_playbook_sections_get", "pg_playbook_edit_text_prepare", "pg_playbook_edit_text"]
