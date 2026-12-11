"""KM-15: CI runs a job with no AI. The scripted worker (services/mcp/scripted.py) does the AI work of steps 2
and 3 from replay fixtures, through the real MCP server, as two different people; the owner confirms through the
confirm form; the engine walks the job until step 4 opens. Step 3's missing partner parts use the same test
doubles as development-and-testing/tests/orchestrator/test_recipe.py.
"""

from __future__ import annotations

import uuid

import mcp.types as types

from pg.db.connect import connect
from services.api import mock
from services.mcp import scripted
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator import engine, hooks
from services.orchestrator.recipe_step import RecipeStep
from services.orchestrator.scope_step import ScopeStep
from tests.conftest import session_call
from tests.mcp.test_queue import _new_analyst
from tests.orchestrator.test_engine import FakeStep, _steps, add_file
from tests.orchestrator.test_recipe import _doubles

FIXTURES = scripted.load_fixtures("development-and-testing/tests/fixtures/replay/demo")
DEFS = {"0": FakeStep("0"), "1": FakeStep("1"), "2": ScopeStep(), "3": RecipeStep()}
OWNER = "analyst@tivor.local"


def _tick(job: str) -> None:
    for _ in range(30):
        with connect() as conn:
            if not engine.tick(conn, job, DEFS):
                return


def _confirm(url: str, tool: str, args: dict) -> None:
    async def yes(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    r = session_call(url, lambda s: s.call_tool(tool, args), mint_dev_token(OWNER, "claude-code-dev"),
                     elicitation_callback=yes)
    assert r.structured_content["status"] == "confirmed", r


def test_a_job_runs_steps_2_and_3_with_no_ai(mcp_url: str) -> None:
    assert {"scope", "scope_blind", "recipe", "recipe_test"} <= set(FIXTURES)
    _doubles(f"fp-{uuid.uuid4().hex}")
    try:
        with connect() as conn:
            a, b = _new_analyst(conn), _new_analyst(conn)
            job = str(conn.execute(
                """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                     settings_snapshot, files_complete_at, clock_started_at)
                   VALUES (%s, %s, %s, %s, 'We work hard but there is no profit and no cash. (synthetic)', 'claude',
                           'running', '{}', now(), now()) RETURNING id""",
                (mock.CLIENT_ID, f"C-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
            engine.start_job(conn, job)
        add_file(job, "bank_statement.csv")
        _tick(job)
        worker = lambda email, kinds: scripted.run(mcp_url, mint_dev_token(email, "claude-code-dev"), FIXTURES, kinds)

        assert [r["result"] for r in worker(a, {"scope"})] == ["accepted"]
        assert [r["result"] for r in worker(b, {"scope_blind"})] == ["accepted"]
        _tick(job)
        assert _steps(job)["2"][0] == "waiting_person"
        diff = session_call(mcp_url, lambda s: s.call_tool("pg_scope_get", {"job_id": job}),
                            mint_dev_token(OWNER, "claude-code-dev")).structured_content["differences"]
        _confirm(mcp_url, "pg_scope_confirm_prepare",
                 {"job_id": job, "choices": {d["area_id"]: "include" for d in diff}})
        _tick(job)
        assert _steps(job)["2"][0] == "passed"

        assert [r["result"] for r in worker(a, {"recipe"})] == ["accepted"]
        _tick(job)
        assert [r["result"] for r in worker(b, {"recipe_test"})] == ["accepted"]
        _tick(job)
        with connect() as conn:
            recipe_id = conn.execute("""SELECT r.id::text FROM recipes r JOIN tasks t ON t.id = r.proposed_task_id
                                        WHERE t.job_id = %s""", (job,)).fetchone()[0]
        _confirm(mcp_url, "pg_recipe_confirm_prepare", {"recipe_id": recipe_id})
        _tick(job)
        steps = _steps(job)
        assert steps["3"][0] == "passed" and steps["4"][0] == "ready"
        assert worker(a, None) == []                       # nothing left the script can do: it stops, never loops
    finally:
        hooks.OVERRIDES.clear()
        with connect() as conn:
            conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'C-%' AND status <> 'cancelled'")
