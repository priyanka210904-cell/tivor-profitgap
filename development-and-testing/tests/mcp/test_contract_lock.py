"""KM-16: the MCP contract is add-only (03 AI-27; CLAUDE.md §3.3). Renaming a tool fails CI."""

from __future__ import annotations

import copy
import json

from services.mcp.contract_lock import LOCK, current, problems


def test_the_server_matches_the_lock() -> None:
    assert LOCK.exists(), "run python app.py contract-lock"
    assert problems(json.loads(LOCK.read_text(encoding="utf-8")), current()) == []


def test_renaming_or_removing_is_caught() -> None:
    locked = json.loads(LOCK.read_text(encoding="utf-8"))
    now = copy.deepcopy(locked)
    now["tools"]["pg_whoami_v2"] = now["tools"].pop("pg_whoami")
    found = problems(locked, now)
    assert "pg_whoami: removed or renamed (tools are add-only)" in found


def test_removing_or_retyping_a_field_and_adding_a_required_one_are_caught() -> None:
    locked = json.loads(LOCK.read_text(encoding="utf-8"))
    now = copy.deepcopy(locked)
    fields = now["tools"]["pg_submit_scope"]["fields"]
    fields.pop("areas")
    fields["basis"] = "different"
    now["tools"]["pg_task_claim"]["required"].append("brand_new")
    found = problems(locked, now)
    assert "pg_submit_scope.areas: input field removed" in found
    assert "pg_submit_scope.basis: input field changed" in found
    assert "pg_task_claim.brand_new: a new required field breaks existing callers" in found


def test_every_confirm_tool_is_hidden_from_the_ai() -> None:
    """CLAUDE.md W4: a person's confirm (class H) is called by the panel only; no other tool is app-only."""
    from services.mcp import tools  # noqa: F401  (registers every tool)
    from services.mcp.pack import PACK
    from services.mcp.server import mcp

    served = {t.name: ((t.meta or {}).get("ui") or {}).get("visibility") for t in mcp._tool_manager.list_tools()}
    assert {n for n, v in served.items() if v == ["app"]} == {n for n in served if PACK.tools[n]["class"] == "H"}


def test_recipe_extensions_only_gained_optional_keys() -> None:
    """34be2749 added `regions` and `column_keys` (named `column_settings` on that branch) to pg_submit_recipe.recipe_extensions. That is add-only: every key
    the locked field had is still there with the same shape, nothing new is required, and a payload valid before (only
    the old keys) is still valid. The lock entry was updated once for it (recipe templates branch, 2026-12-02)."""
    from jsonschema import Draft202012Validator

    from pg.schemas import bundled

    field = bundled("ai/recipe.v1")["properties"]["recipe_extensions"]
    old_keys = {"control_rows", "continuation", "line_patterns", "wide", "year", "context", "constants", "column_output"}
    assert old_keys <= set(field["properties"]) and not field.get("required")
    before = {"column_output": {"S No.": False}, "control_rows": [{"name": "total", "when": {}, "fields": {"x": "A"}}],
              "constants": {"currency": "INR"}}
    assert list(Draft202012Validator(field).iter_errors(before)) == []
    now = {**before, "regions": [{"id": "r1", "start_regex": "^Date"}], "column_keys": {"year": {"format": "FY"}}}
    assert list(Draft202012Validator(field).iter_errors(now)) == []
