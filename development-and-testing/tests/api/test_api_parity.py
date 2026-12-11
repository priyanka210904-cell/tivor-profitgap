"""The parity test (02 §19.7, the only definition; CLAUDE.md U7). Skeleton for Phase 2; it hardens as tools arrive.

1. Every action has a web control AND an MCP tool or panel, unless its class is one of the three exceptions of
   02 §19.1 (web_only, ai_only, client_facing). This is a hard failure: the registry must say how both doors reach
   every action.
2. Every MCP tool the registry names exists in the MCP server today (contract.lock.json, the frozen catalogue of
   tools that are built). Tools planned for later phases are listed as xfail with the reason, never passed.
3. Every MCP tool that exists maps to an action, except the ai_only task-work tools.
4. Every web control id exists in the console (apps/web/src, `data-action="<id>"`). Part E builds the console in
   parallel; missing ids are xfail with the reason until the screens land.
"""

from __future__ import annotations

import functools
import json
import re

import pytest
import yaml

from tests.api.conftest import REPO

ACTIONS = yaml.safe_load((REPO / "registry/actions.yaml").read_text(encoding="utf-8"))
LOCK = json.loads((REPO / "services/mcp/contract.lock.json").read_text(encoding="utf-8"))["tools"]
AI_ONLY_TOOLS = {"pg_session_start", "pg_tasks_list", "pg_task_claim", "pg_task_brief", "pg_task_inputs",
                 "pg_task_heartbeat", "pg_poll"}
# Chat tools with no web action yet, each with its reason (a spec gap for 02 §19.5, reported here, not hidden).
CHAT_ONLY_TOOLS = {
    "pg_account_link": "tool #6: Tivor has no self-service recovery page, so the tool only links to the sign-in page "
                       "and says an admin resets the password or code device (dev-copy, 2026-11-03)",
}
# Spec gaps found while writing the registry (reported, not hidden): actions 02 §19.5 lists with neither a web
# control nor an exception class.
SPEC_GAPS = {
    "panel.data": "02 §19.5 lists panel.data (the panels' own data fetch, C1-C14) with no web control and no "
                  "exception class in 02 §19.1; the owner should add it to an exception class or name a control",
}


@pytest.mark.parametrize("action", ACTIONS, ids=lambda a: a["id"])
def test_action_has_both_doors_or_a_named_exception(action):
    if action["id"] in SPEC_GAPS:
        pytest.xfail(SPEC_GAPS[action["id"]])
    cls = action["class"]
    if cls == "normal":
        assert action["web"], f"{action['id']}: no web control"
        assert action["mcp"] or action["panel"], f"{action['id']}: no MCP tool or panel"
    elif cls == "web_only":
        assert action["web"] and not action["mcp"], f"{action['id']}: web_only means a web control and no tool"
    elif cls == "client_facing":
        assert not action["mcp"], f"{action['id']}: client pages have no team MCP tool"


def _named_tools() -> list[tuple[str, str]]:
    return [(a["id"], t) for a in ACTIONS for t in a["mcp"]]


@pytest.mark.parametrize("pair", _named_tools(), ids=lambda p: f"{p[0]}:{p[1]}")
def test_named_mcp_tool_exists_today(pair):
    action_id, tool = pair
    if tool not in LOCK:
        pytest.xfail(f"{tool} (for {action_id}) is in the 03 §8 catalogue but not built yet (not in contract.lock.json)")
    assert LOCK[tool]["class"] in ("R", "P", "H", "L", "D", "W")


def test_every_built_tool_maps_to_an_action():
    named = {t for _, t in _named_tools()}
    orphans = sorted(t for t in LOCK if t not in named and t not in AI_ONLY_TOOLS and t not in CHAT_ONLY_TOOLS
                     and not t.startswith("pg_submit_"))
    assert not orphans, f"MCP tools with no action in registry/actions.yaml: {orphans}"


@functools.lru_cache(maxsize=1)
def _console_ids() -> frozenset[str]:
    ids: set[str] = set()
    src = REPO / "apps/web/src"
    for path in list(src.rglob("*.ts")) + list(src.rglob("*.html")) + list((REPO / "apps/web").glob("*.html")):
        ids |= set(re.findall(r"""data-action=["']([^"']+)["']""", path.read_text(encoding="utf-8", errors="replace")))
        ids |= set(re.findall(r"""["']data-action["']\s*[:,]\s*["']([^"']+)["']""",
                              path.read_text(encoding="utf-8", errors="replace")))
    return frozenset(ids)


@pytest.mark.parametrize("action", [a for a in ACTIONS if a["web"]], ids=lambda a: a["id"])
def test_web_control_exists_in_the_console(action):
    if action["web"] not in _console_ids():
        pytest.xfail(f"web control {action['web']!r} not in apps/web yet (part E builds the screens)")
