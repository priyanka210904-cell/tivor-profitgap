"""Quarterly re-check chat tools (change request 2026-11-22 A-12; numbers #224, #225, #235, #236 (owner 2026-12-03)): members see the read
tools; the comparison and the plan come from the same code as the web; a model cannot confirm a restatement on its
own (the commit is hidden and needs the panel's nonce). Synthetic seed client (mock.CLIENT_ID)."""

from __future__ import annotations

import json

from pg.db.connect import connect
from services.api import mock
from tests.mcp.test_forecast_tools import _tools
from tests.mcp.test_queue import _call, _new_analyst, _reason

READ = {"pg_rediagnosis_get", "pg_rediagnosis_report_get"}


def test_members_see_the_tools_and_the_commit_is_hidden_from_the_model(mcp_url: str) -> None:
    with connect() as conn:
        analyst = _new_analyst(conn)
    tools = _tools(mcp_url, analyst)
    assert READ | {"pg_rediagnosis_restatement_confirm_prepare"} <= set(tools)
    commit = tools.get("pg_rediagnosis_restatement_confirm")
    assert commit is None or (commit.meta or {}).get("ui", {}).get("visibility") == ["app"]


def test_the_plan_and_a_plain_note_for_a_job_that_rechecks_nothing(mcp_url: str) -> None:
    with connect() as conn:
        analyst = _new_analyst(conn)
        job = conn.execute("SELECT id::text FROM jobs WHERE client_id = %s ORDER BY created_at LIMIT 1",
                           (mock.CLIENT_ID,)).fetchone()[0]
    r = _call(mcp_url, analyst, "pg_rediagnosis_get", {"client_id": mock.CLIENT_ID})
    assert not r.is_error, r
    assert "plan" in r.structured_content
    r = _call(mcp_url, analyst, "pg_rediagnosis_get", {"job_id": job})
    assert not r.is_error and r.structured_content["is_recheck"] in (True, False)
    r = _call(mcp_url, analyst, "pg_rediagnosis_get", {})
    assert _reason(r) == "SCHEMA"


def test_a_model_cannot_commit_a_restatement(mcp_url: str) -> None:
    with connect() as conn:
        analyst = _new_analyst(conn)
    r = _call(mcp_url, analyst, "pg_rediagnosis_restatement_confirm", {"intent_id": "00000000-0000-4000-8000-000000000000"})
    assert r.is_error and _reason(r) in ("NONCE_MISSING", "NOT_FOUND", "UNKNOWN_TOOL")


def _delivered_job(conn) -> str:
    """A delivered job of the synthetic seed client to re-check (made here; the seed has none delivered)."""
    import secrets

    owner = conn.execute("SELECT owner_id::text, reviewer_id::text FROM jobs WHERE client_id = %s LIMIT 1",
                         (mock.CLIENT_ID,)).fetchone()
    return str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status,
                             delivered_at)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'delivered', now()) RETURNING id""",
        (mock.CLIENT_ID, f"J-RQ{secrets.token_hex(3).upper()}", owner[0], owner[1], b"synthetic")).fetchone()[0])


def test_chat_starts_a_recheck_like_the_web_and_refuses_the_same_jobs(mcp_url: str) -> None:
    # change request A-12 / U7: the start-recheck rule is pg.rediagnosis.actions.recheck_target on both doors
    from tests.mcp.test_client_file_tools import ANALYST, _accept, _call as call_as, _confirmed

    with connect() as conn:
        base = _delivered_job(conn)
        undelivered = conn.execute("SELECT id::text FROM jobs WHERE client_id = %s AND delivered_at IS NULL LIMIT 1",
                                   (mock.CLIENT_ID,)).fetchone()[0]
        conn.commit()
    args = {"client_id": mock.CLIENT_ID, "reviewer_id": mock.REVIEWER_ID,
            "problem": "Quarterly re-check of last quarter's delivery. (synthetic)"}
    made = _confirmed(mcp_url, ANALYST, "pg_job_create_prepare", dict(args, recheck_of_job_id=base))
    with connect() as conn:
        link = conn.execute("SELECT recheck_of_job_id::text FROM jobs WHERE id = %s", (made["job_id"],)).fetchone()[0]
    assert link == base
    for bad in (undelivered, "not-a-job-id"):
        r = call_as(mcp_url, ANALYST, "pg_job_create_prepare", dict(args, recheck_of_job_id=bad), elicit=_accept())
        body = json.loads(r.content[0].text)
        assert r.is_error and body["error"]["reason"] == "SCHEMA", body
        assert body["error"]["message"] == "A re-check must name an earlier job of this client that was delivered."


def test_the_shared_rule_is_the_one_the_web_uses() -> None:
    import inspect

    from services.api.routes import jobs as web
    from services.mcp.tools import jobwork as chat
    assert "recheck_target(" in inspect.getsource(web) and "recheck_target(" in inspect.getsource(chat)
