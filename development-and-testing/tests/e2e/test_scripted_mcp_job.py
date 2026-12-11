"""Scripted end-to-end run through the real MCP server with no AI (07 §4.2 "Nightly"; 08 Phase 3 part F).

Two people's scripted clients (development-and-testing/tests/e2e/mcp_client.py) do the AI work of steps 2 and 3 on a synthetic CSV with the
real step definitions and the real readers, from recorded answers; the job owner confirms through the confirm form;
the engine opens step 4 and posts reader B. A second run submits planted wrong answers, which must be refused:
a scope naming an area that does not exist, and a reading plan with two columns swapped (the tie-out fails it, so
no page check is asked for and step 3 does not pass).
"""

from __future__ import annotations

import copy
import uuid

import pytest

from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine
from services.orchestrator.queue.dev import add_file
from services.orchestrator.steps_registry import STEP_DEFS
from tests.e2e.mcp_client import ScriptedMcpClient, fixtures
from tests.mcp.test_queue import _new_analyst
from tests.orchestrator.test_engine import FakeStep, _steps
from tests.orchestrator.test_read_gate import CSV, RECIPE, _fresh_format

OWNER = "analyst@tivor.local"
DEFS = {**STEP_DEFS, "0": FakeStep("0"), "1": FakeStep("1")}        # intake (steps 0-1) is not built yet
GOOD = {**fixtures("demo"), "recipe": {"basis": "Header row and the first lines of the sample.", "recipe": RECIPE}}


def _tick(job: str) -> None:
    for _ in range(40):
        with connect() as conn:
            if not engine.tick(conn, job, DEFS):
                return


def _job() -> str:
    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, 'We work hard but there is no profit and no cash. (synthetic)', 'claude',
                       'running', '{}', now(), now()) RETURNING id""",
            (mock.CLIENT_ID, f"E-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
        engine.start_job(conn, job)
    add_file(job, CSV)
    _tick(job)
    return job


def _queued(job: str, kind: str) -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute(
            "SELECT id::text FROM tasks WHERE job_id = %s AND kind = %s AND status = 'queued'", (job, kind))]


@pytest.fixture()
def people(database, mcp_url: str):          # database: the seeded demo client the analysts join (fresh DB)
    _fresh_format()
    with connect() as conn:
        a, b = _new_analyst(conn), _new_analyst(conn)
    yield ScriptedMcpClient(mcp_url, a), ScriptedMcpClient(mcp_url, b), ScriptedMcpClient(mcp_url, OWNER)
    _fresh_format()
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'E-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'E-%' AND status <> 'cancelled'")


def _scope(job: str, a: ScriptedMcpClient, b: ScriptedMcpClient, owner: ScriptedMcpClient) -> None:
    assert [r["result"] for r in a.work({"scope"}, GOOD)] == ["accepted"]
    assert [r["result"] for r in b.work({"scope_blind"}, GOOD)] == ["accepted"]
    _tick(job)
    diff = owner.call("pg_scope_get", {"job_id": job}).structured_content["differences"]
    r = owner.confirm("pg_scope_confirm_prepare", {"job_id": job, "choices": {d["area_id"]: "include" for d in diff}})
    assert r.structured_content["status"] == "confirmed", r
    _tick(job)
    assert _steps(job)["2"][0] == "passed"


def test_a_synthetic_job_runs_steps_2_and_3_through_the_scripted_client(people) -> None:
    a, b, owner = people
    job = _job()
    _scope(job, a, b, owner)

    assert [r["result"] for r in a.work({"recipe"}, GOOD)] == ["accepted"]
    _tick(job)
    assert [r["result"] for r in b.work({"recipe_test"}, GOOD)] == ["accepted"]
    _tick(job)
    with connect() as conn:
        recipe_id = conn.execute("""SELECT r.id::text FROM recipes r JOIN tasks t ON t.id = r.proposed_task_id
                                    WHERE t.job_id = %s AND r.status = 'tested'""", (job,)).fetchone()[0]
    assert owner.confirm("pg_recipe_confirm_prepare", {"recipe_id": recipe_id}).structured_content["status"] \
        == "confirmed"
    _tick(job)
    assert _steps(job)["3"][0] == "passed"
    assert _queued(job, "read_b"), "step 4 asks a second reader"
    assert a.work({"scope", "recipe"}, GOOD) == []                    # nothing left it can do: it stops, never loops


def test_planted_wrong_answers_are_refused(people) -> None:
    a, b, owner = people
    job = _job()
    bad_scope = copy.deepcopy(GOOD["scope"])
    bad_scope["areas"][0]["area_id"] = "M99"                          # not an area on the list
    assert [r["result"] for r in a.work({"scope"}, {"scope": bad_scope})] != ["accepted"]
    with connect() as conn:
        assert conn.execute("""SELECT count(*) FROM submissions s JOIN tasks t ON t.id = s.task_id
                               WHERE t.job_id = %s AND s.verdict = 'accepted'""", (job,)).fetchone()[0] == 0
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))     # its blind check is not wanted

    job = _job()
    _scope(job, a, b, owner)
    swapped = copy.deepcopy(GOOD["recipe"])
    swapped["recipe"]["columns"]["amount_out"], swapped["recipe"]["columns"]["amount_in"] = {"col": 5}, {"col": 4}
    a.work({"recipe"}, {"recipe": swapped}, max_tasks=1)
    _tick(job)
    assert _steps(job)["3"][0] != "passed"
    assert not _queued(job, "recipe_test"), "a plan that does not tie out is never sent for a page check"
