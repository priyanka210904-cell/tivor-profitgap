"""Step 3 reading-plan tools (03 §8.4): #29 pg_recipe_get (R), #30 pg_recipe_confirm_prepare -> pg_recipe_confirm.

The job owner confirms a reading plan once per new file format, after code's tie-out and the page-image check
passed. Nothing here edits a recipe: a wrong one goes back to the recipe worker through the gate. The logic is
services/orchestrator/recipe_step.py, shared with the web routes (recipe.get / recipe.confirm / recipe.map).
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
from services.orchestrator.recipe_step import confirm_apply, confirm_check, map_apply, map_check, recipe_view


class RecipeView(TypedDict):
    job_id: str
    file_id: str
    step_status: str
    waiting_for: str | None
    recipe_id: str | None
    recipe_status: str | None
    recipe: dict | None
    tie_out: dict | None
    tester_checklist: dict | None


@mcp.catalog_tool
def pg_recipe_get(job_id: str, file_id: str) -> RecipeView:
    me = current_caller()
    with connect() as conn:
        view = recipe_view(conn, me, file_id, job_id)
    return {k: view[k] for k in RecipeView.__annotations__}


intents.register(Action("pg_recipe_confirm_prepare", "pg_recipe_confirm", confirm_check, confirm_apply))


def _ask(ctx: Context, recipe_id: str):
    return intents.ask(ctx, "pg_recipe_confirm_prepare", {"recipe_id": recipe_id})


@mcp.catalog_tool
async def pg_recipe_confirm_prepare(recipe_id: str,
                                    answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask)]) -> Prepared:
    return await intents.finish("pg_recipe_confirm_prepare", {"recipe_id": recipe_id}, answer)


@mcp.catalog_tool
def pg_recipe_confirm(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_recipe_confirm", intent_id, nonce, via="panel")


# --- #31 map the columns by hand (after three failed tries) -------------------------------------------------

intents.register(Action("pg_recipe_map_prepare", "pg_recipe_map", map_check, map_apply))


def _ask_map(ctx: Context, file_id: str, column_map: dict[str, str]):
    return intents.ask(ctx, "pg_recipe_map_prepare", {"file_id": file_id, "column_map": column_map})


@mcp.catalog_tool
async def pg_recipe_map_prepare(file_id: str, column_map: dict[str, str],
                                answer: Annotated[ElicitationResult[ConfirmForm], Resolve(_ask_map)]) -> Prepared:
    return await intents.finish("pg_recipe_map_prepare", {"file_id": file_id, "column_map": column_map}, answer)


@mcp.catalog_tool
def pg_recipe_map(intent_id: str, nonce: str = "") -> Committed:
    me = current_caller()
    with connect() as conn:
        return intents.commit(conn, me, "pg_recipe_map", intent_id, nonce, via="panel")
