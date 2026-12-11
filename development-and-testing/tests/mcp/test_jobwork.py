"""Jobs, clients, files and step status from chat (03 #9, #11-#14, #20-#23, #87): a person starts a job, sends files
through the upload link (dev stand-in: add_file), says all files are in; the clock starts and the steps show."""

from __future__ import annotations

import hashlib

import mcp.types as types

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator.queue.dev import add_file
from tests.conftest import session_call
from tests.mcp.test_queue import _new_analyst, _reason

OWNER, REVIEWER = "analyst@tivor.local", "reviewer@tivor.local"
CSV = "development-and-testing/tests/fixtures/files/bank_apr2024.csv"


def _call(url, email, name, args=None, elicit=True):
    async def yes(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=yes if elicit else None)


def _new_job(url) -> dict:
    r = _call(url, OWNER, "pg_job_create_prepare", {"client_id": mock.CLIENT_ID, "reviewer_id": mock.REVIEWER_ID,
                                                    "problem": "We work hard but there is no profit. (synthetic)"})
    assert r.structured_content["status"] == "confirmed", r
    return r.structured_content["result"]


def test_reviewer_candidates_never_include_the_caller(mcp_url: str) -> None:
    out = _call(mcp_url, OWNER, "pg_reviewer_candidates", {"client_id": mock.CLIENT_ID}).structured_content
    ids = [r["user_id"] for r in out["reviewers"]]
    assert mock.REVIEWER_ID in ids and mock.ANALYST_ID not in ids


def test_a_job_cannot_be_reviewed_by_its_owner(mcp_url: str) -> None:
    r = _call(mcp_url, "admin@tivor.local", "pg_job_create_prepare",
              {"client_id": mock.CLIENT_ID, "reviewer_id": mock.ADMIN_ID, "problem": "No profit and no cash. (synthetic)"})
    assert _reason(r) == "REFUSED_MAKER_CHECKER"


def test_start_a_job_send_files_and_start_the_clock(mcp_url: str) -> None:
    job = _new_job(mcp_url)
    cards = _call(mcp_url, OWNER, "pg_jobs_list", {"filter": "mine"}).structured_content["jobs"]
    assert any(c["job_id"] == job["job_id"] and c["stage"] == "Files" for c in cards)
    assert _reason(_call(mcp_url, OWNER, "pg_job_files_complete_prepare", {"job_id": job["job_id"]})) == "INPUTS_NOT_READY"

    link = _call(mcp_url, OWNER, "pg_upload_link_create", {"job_id": job["job_id"]}).structured_content
    token = link["link"].rsplit("/u/", 1)[1]
    with connect() as conn:
        row = conn.execute("SELECT round(extract(epoch FROM expires_at - now())) FROM upload_links WHERE token_hash = %s",
                           (hashlib.sha256(token.encode()).digest(),)).fetchone()
    assert row and 1700 <= row[0] <= 1800

    file_id, fmt = add_file(job["job_id"], CSV)
    files = _call(mcp_url, OWNER, "pg_files_list", {"job_id": job["job_id"]}).structured_content["files"]
    assert files[0]["file_id"] == file_id and files[0]["format"] == fmt == "csv"
    assert files[0]["versions"].startswith("One version only")

    with connect() as conn:
        stranger = _new_analyst(conn)
    assert _reason(_call(mcp_url, stranger, "pg_job_files_complete_prepare", {"job_id": job["job_id"]})) == "REFUSED_ROLE"
    r = _call(mcp_url, OWNER, "pg_job_files_complete_prepare", {"job_id": job["job_id"]})
    assert r.structured_content["status"] == "confirmed"
    with connect() as conn:
        status, clock = conn.execute("SELECT status::text, clock_started_at IS NOT NULL FROM jobs WHERE id = %s",
                                     (job["job_id"],)).fetchone()
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job["job_id"],))
    assert status == "running" and clock

    steps = _call(mcp_url, OWNER, "pg_gate_status", {"job_id": job["job_id"]}).structured_content["steps"]
    assert [s["step"] for s in steps][:3] == ["0", "1", "2"]
    step = _call(mcp_url, OWNER, "pg_step_get", {"job_id": job["job_id"], "step": "2"}).structured_content
    assert step["rows"][0]["status"] in ("locked", "ready")


def test_clients_are_listed_by_visibility(mcp_url: str) -> None:
    out = _call(mcp_url, OWNER, "pg_clients_list").structured_content["clients"]
    assert any(c["client_id"] == mock.CLIENT_ID and c["synthetic"] for c in out)
    detail = _call(mcp_url, OWNER, "pg_client_get", {"client_id": mock.CLIENT_ID}).structured_content
    assert detail["client"]["client_id"] == mock.CLIENT_ID


def _real_client_check(monkeypatch, *, production: bool, plan_tag: str = "business_verified"):
    """pg_job_create's check on the demo client made real for one rolled-back transaction."""
    from services.mcp.caller import Caller
    from services.mcp.tools.jobwork import _create_check

    if production:
        monkeypatch.setenv("PG_ENV", "production")
    me = Caller(user_id=mock.ANALYST_ID, email=OWNER, display_name="t", roles=("analyst",), oauth_client_id="t",
                vendor="claude", plan_tag=plan_tag, client_ids=(mock.CLIENT_ID,))
    args = {"client_id": mock.CLIENT_ID, "reviewer_id": mock.REVIEWER_ID, "problem": "No profit and no cash at all."}
    with connect() as conn:
        try:
            conn.execute("UPDATE clients SET is_synthetic = false WHERE id = %s", (mock.CLIENT_ID,))
            return _create_check(conn, me, args)
        finally:
            conn.rollback()


def test_in_production_chat_runs_the_web_preflight_for_a_real_client(monkeypatch) -> None:
    """Launch gate (owner, 2026-11-23): chat's job start (pg_job_create) refuses a real client in production exactly
    as the web's jobs.create does: paperwork, draft rule files, then the launch gates. It ran none of them before."""
    import pytest
    from pg.core.errors import TivorError
    from services.api.routes import jobs as jobs_routes
    from pg.core import launch_gate

    seen = []
    monkeypatch.setattr(jobs_routes, "check_paperwork", lambda conn, client_id, vendor: (seen.append((client_id, vendor)),
                                                                                         launch_gate.check()))
    with pytest.raises(TivorError) as e:
        _real_client_check(monkeypatch, production=True)
    assert seen == [(mock.CLIENT_ID, "claude")]
    assert e.value.reason == "REFUSED_PREFLIGHT" and e.value.details["check"] == "launch_gate"


def test_in_production_chat_refuses_a_real_client_without_a_verified_business_seat(monkeypatch) -> None:
    """W9 / R-065 on the chat path too (jobs.create already refuses it)."""
    import pytest
    from pg.core.errors import TivorError

    with pytest.raises(TivorError) as e:
        _real_client_check(monkeypatch, production=True, plan_tag="business_declared")
    assert e.value.reason == "REFUSED_PLAN"


def test_outside_production_chat_refuses_a_real_client_as_the_web_does(monkeypatch) -> None:
    """07 §2.4 rule 1: local and staging hold sample data only (jobs.create's synthetic_guard)."""
    import pytest
    from pg.core.errors import TivorError

    with pytest.raises(TivorError) as e:
        _real_client_check(monkeypatch, production=False)
    assert e.value.reason == "REFUSED_PREFLIGHT" and e.value.details["check"] == "synthetic_guard"


def test_a_test_client_needs_none_of_this(monkeypatch) -> None:
    from services.mcp.caller import Caller
    from services.mcp.tools.jobwork import _create_check

    monkeypatch.setenv("PG_ENV", "production")
    me = Caller(user_id=mock.ANALYST_ID, email=OWNER, display_name="t", roles=("analyst",), oauth_client_id="t",
                vendor="claude", plan_tag="unverified", client_ids=(mock.CLIENT_ID,))
    with connect() as conn:
        out = _create_check(conn, me, {"client_id": mock.CLIENT_ID, "reviewer_id": mock.REVIEWER_ID,
                                       "problem": "No profit and no cash at all."})
    assert out["client_id"] == mock.CLIENT_ID


def test_a_recheck_from_chat_names_a_delivered_job_of_the_same_client(mcp_url: str) -> None:
    """11 §7.8, §9.3: pg_job_create_prepare's optional recheck_of_job_id, checked as jobs.create checks it."""
    earlier = _new_job(mcp_url)["job_id"]
    args = {"client_id": mock.CLIENT_ID, "reviewer_id": mock.REVIEWER_ID,
            "problem": "Did the last forecast hold up? (synthetic)", "recheck_of_job_id": earlier}
    assert _reason(_call(mcp_url, OWNER, "pg_job_create_prepare", args)) == "SCHEMA"     # still running
    with connect() as conn:
        status = conn.execute("SELECT status::text FROM jobs WHERE id = %s", (earlier,)).fetchone()[0]
        conn.execute("UPDATE jobs SET status = 'delivered' WHERE id = %s", (earlier,))
    try:
        r = _call(mcp_url, OWNER, "pg_job_create_prepare", args)
        assert r.structured_content["status"] == "confirmed", r
        job = r.structured_content["result"]["job_id"]
        with connect() as conn:
            assert conn.execute("SELECT recheck_of_job_id::text FROM jobs WHERE id = %s", (job,)).fetchone()[0] == earlier
    finally:
        with connect() as conn:
            conn.execute("UPDATE jobs SET status = %s WHERE id = %s", (status, earlier))
