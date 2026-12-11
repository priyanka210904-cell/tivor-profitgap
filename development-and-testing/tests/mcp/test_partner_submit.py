"""KM-13/14: the step owners' submit tools (03 #63, #65-#70, #92). Each validates the task's own contract
(schema_id.version of the task), runs the shared pipeline, and reaches the owner's handler; without the handler the
submission is stored and flagged `owner_checks_not_built`.
"""

from __future__ import annotations

import copy
import uuid

import pytest

from pg.db.connect import connect
from pg.core.errors import TivorError
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator import hooks
from services.orchestrator.queue import post_task
from tests.conftest import session_call
from tests.mcp.test_queue import _call, _new_analyst, _reason, _session
from tests.mcp.test_schemas_steps4to8 import READING
from tests.mcp.test_schemas_steps9to13 import VALID

PARTNER = ["pg_submit_reading", "pg_submit_resolution", "pg_submit_labels", "pg_submit_recompute",
           "pg_submit_questions", "pg_submit_analysis", "pg_submit_attack", "pg_submit_reply", "pg_submit_draft"]


@pytest.fixture()
def person(database):  # noqa: ARG001  (migrated first: a shard may start here)
    with connect() as conn:
        email = _new_analyst(conn)
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot) VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}')
               RETURNING id""", (mock.CLIENT_ID, f"P-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
    yield email, job
    hooks.OVERRIDES.clear()
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status IN ('queued', 'claimed')", (job,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))


@pytest.fixture()
def analysis_job(person, tmp_path, monkeypatch):
    """A synthetic job whose locked model the analysis input gate admits (Priyanka's world, development-and-testing/tests/analysis)."""
    from pg.analysis.input_gate import evidence
    from tests.analysis import model_builder as mb
    from tests.analysis.conftest import build_world

    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    from tests.registry_copy import use_real_registry

    registry = use_real_registry(tmp_path, monkeypatch)   # the real registry (Task G3)
    with connect() as conn:
        w = build_world(conn)
    yield person[0], w.job_id
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status IN ('queued', 'claimed')",
                     (w.job_id,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (w.job_id,))   # leases keep the rows


def _task(job: str, step: int, kind: str, schema: str, version: str, prompt: str | None = None) -> str:
    with connect() as conn:
        return post_task(conn, job_id=job, step_no=step, kind=kind, role_class="worker", input_slice_ids=[],
                         prompt_id=prompt or kind, prompt_version="v1", schema_id=schema, schema_version=version,
                         model_tier="judgment", priority=100, efm_version=1 if step == 10 else None)


def _submit(url, email, task, tool, payload):
    ws = _session(url, email)
    assert not _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task}).is_error
    return _call(url, email, tool, {"task_id": task, "session_id": ws, **copy.deepcopy(payload)})


def test_every_partner_tool_is_listed(mcp_url: str, person) -> None:
    names = {t.name for t in session_call(mcp_url, lambda s: s.list_tools(),
                                          mint_dev_token(person[0], "claude-code-dev")).tools}
    assert set(PARTNER) <= names


def test_analysis_validates_the_tasks_own_version_and_runs_the_owner_checks(mcp_url: str, analysis_job) -> None:
    """The step-10 owner checks (pg.analysis.submit) now run: the schema-valid sample cites figures this model does
    not hold and has no accepted blind analysis to compare with, so it is refused (a failed try), never flagged."""
    email, job = analysis_job
    task = _task(job, 10, "analyse", "analyst_tree", "v2")
    r = _submit(mcp_url, email, task, "pg_submit_analysis", VALID["ai/analyst_tree.v2"])
    assert _reason(r) in {"ANALYSIS_REFUSED", "ABSENCE_CLAIM_FALSE", "EVIDENCE_UNCONFIRMED"}, r
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0] == "rejected"


def test_the_wrong_version_is_a_shape_problem(mcp_url: str, analysis_job) -> None:
    email, job = analysis_job
    task = _task(job, 10, "analyse", "analyst_tree", "v2")
    assert _reason(_submit(mcp_url, email, task, "pg_submit_analysis", VALID["ai/analyst_tree.v1"])) == "SCHEMA"


def test_the_wrong_tool_is_refused(mcp_url: str, analysis_job) -> None:
    email, job = analysis_job
    task = _task(job, 10, "analyse", "analyst_tree", "v2")
    assert _reason(_submit(mcp_url, email, task, "pg_submit_draft", VALID["ai/analyst_tree.v2"])) == "SCHEMA"


def test_the_owners_handler_runs_and_can_reject(mcp_url: str, person) -> None:
    email, job = person
    seen = {}

    def handle_reading(conn, ctx):                      # test double for the reader owner's locator re-read
        seen["records"] = len(ctx.payload["records"])
        raise TivorError("invalid", "LOCATOR_MISMATCH", "A value differs from what is printed at its place.",
                         "Stop now; the work goes back for another try.")
    hooks.OVERRIDES["handler:pg_submit_reading"] = handle_reading
    task = _task(job, 4, "read_b", "reading", "v1")
    assert _reason(_submit(mcp_url, email, task, "pg_submit_reading", READING)) == "LOCATOR_MISMATCH"
    assert seen["records"] == len(READING["records"])
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0] == "rejected"


def test_a_typed_number_in_writer_prose_is_refused(mcp_url: str, person) -> None:
    email, job = person
    task = _task(job, 12, "write_playbook", "writer_playbook", "v2", prompt="write_playbook")
    payload = copy.deepcopy(VALID["ai/writer_playbook.v2"])
    payload["markdown_with_placeholders"] = "Revenue fell by 12 percent last year."
    assert _reason(_submit(mcp_url, email, task, "pg_submit_draft", payload)) == "NUMERAL_SCAN"
