"""Identity, team and admin tools (03 §8.2, §8.8, §8.9, §8.9a, round-2 additions): #2 pg_connection_status,
#4 pg_connect_instructions, #5 pg_disconnect_prepare -> pg_disconnect, #6 pg_account_link, #7 pg_open_in_web,
#75 pg_asks_list, #76 pg_team_list, #77 pg_team_change_prepare -> pg_team_change, #78 pg_settings_get and
pg_settings_change_prepare -> pg_settings_change, #79 pg_audit_query and pg_audit_export_link, #84 pg_signoff_remind,
#94 pg_viewers_list, #95 pg_viewer_change_prepare -> pg_viewer_change, #101 pg_notification_prefs_prepare ->
pg_notification_prefs.

Each tool is the twin of a web action (02 §19.5) and reuses its code where the web code exists. Commits need the
person: a model call of an H tool is refused with NONCE_MISSING; a confirm form answered by the person commits.
Needs the local database (development-and-testing/tests/mcp/conftest.py).
"""

from __future__ import annotations

import json
import uuid

import mcp.types as types
import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from tests.conftest import session_call
from tests.mcp.test_queue import _new_analyst, _reason

ADMIN, ANALYST, REVIEWER = "admin@tivor.local", "analyst@tivor.local", "reviewer@tivor.local"
NEW_TOOLS = {"pg_connection_status", "pg_connect_instructions", "pg_disconnect_prepare", "pg_account_link",
             "pg_open_in_web", "pg_asks_list", "pg_team_list", "pg_team_change_prepare", "pg_settings_get",
             "pg_settings_change_prepare", "pg_audit_query", "pg_audit_export_link", "pg_signoff_remind",
             "pg_viewers_list", "pg_viewer_change_prepare", "pg_notification_prefs_prepare"}
ADMIN_ONLY = {"pg_team_list", "pg_team_change_prepare", "pg_settings_change_prepare", "pg_audit_export_link"}


def _call(url, email, name, args=None, elicit=None):
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


def _tools(url, email) -> set[str]:
    return {t.name for t in session_call(url, lambda s: s.list_tools(), mint_dev_token(email, "claude-code-dev")).tools}


def _accept():
    async def answer(context, params):
        return types.ElicitResult(action="accept", content={"confirm": True})
    return answer


def _out(result) -> dict:
    assert not result.is_error, result.content[0].text if result.content else result
    return result.structured_content


def _uid(email: str) -> str:
    with connect() as conn:
        return str(conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()[0])


@pytest.fixture()
def review_job():
    """A synthetic job waiting for sign-off, run by the demo analyst, with the demo reviewer picked."""
    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot) VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'in_review', '{}')
               RETURNING id""", (mock.CLIENT_ID, f"R-{uuid.uuid4().hex[:8]}", mock.ANALYST_ID,
                                 mock.REVIEWER_ID)).fetchone()[0])
    yield job
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))


# --- who sees what -------------------------------------------------------------------------------------------

def test_admin_sees_every_new_tool_and_others_only_theirs(mcp_url: str) -> None:
    assert NEW_TOOLS <= _tools(mcp_url, ADMIN)
    analyst = _tools(mcp_url, ANALYST)
    assert not analyst & ADMIN_ONLY
    # "admin (others read-only)" and "admin (others: own rows)": everyone else may read (03 §8.9).
    assert {"pg_settings_get", "pg_audit_query", "pg_connection_status", "pg_asks_list", "pg_viewers_list",
            "pg_viewer_change_prepare", "pg_notification_prefs_prepare"} <= analyst
    reviewer = _tools(mcp_url, REVIEWER)
    assert {"pg_settings_get", "pg_audit_query"} <= reviewer and not reviewer & {"pg_viewers_list"}


def test_admin_only_tools_refuse_others(mcp_url: str) -> None:
    for name, args in (("pg_team_list", {}), ("pg_audit_export_link", {}),
                       ("pg_settings_change_prepare", {"changes": {"approver_rule": "admins_only"}}),
                       ("pg_team_change_prepare", {"action": "set_budget", "user": ANALYST, "value": "12"})):
        assert _reason(_call(mcp_url, ANALYST, name, args)) == "REFUSED_ROLE", name


def test_every_commit_tool_refuses_the_model(mcp_url: str) -> None:
    for name in ("pg_disconnect", "pg_team_change", "pg_settings_change", "pg_viewer_change",
                 "pg_notification_prefs"):
        assert _reason(_call(mcp_url, ADMIN, name, {"intent_id": str(uuid.uuid4())})) == "NONCE_MISSING", name


# --- #2, #4, #6, #7: connection and links --------------------------------------------------------------------

def test_connection_status_shows_my_connection_and_team_capacity(mcp_url: str) -> None:
    out = _out(_call(mcp_url, ANALYST, "pg_connection_status"))
    assert out["mine"]["vendor"] == "claude" and out["mine"]["plan_tag"] in (
        "business_verified", "business_declared", "unverified")
    for key in ("people_present", "open_sessions", "ai_work_waiting", "ai_work_waiting_for_my_ai"):
        assert isinstance(out["team"][key], str) and out["team"][key].isdigit()   # counts as strings (N3)


def test_connect_instructions_are_the_web_text_with_the_mcp_address(mcp_url: str) -> None:
    from services.api.routes.ai import INSTRUCTIONS

    out = _out(_call(mcp_url, ANALYST, "pg_connect_instructions", {"app": "claude_code"}))
    assert out["steps"] == INSTRUCTIONS["claude_code"]
    assert out["mcp_url"] == mcp_url and out["commands"] == [f"claude mcp add --transport http tivor {mcp_url}"]
    assert _call(mcp_url, ANALYST, "pg_connect_instructions", {"app": "toaster"}).is_error


def test_account_link_points_to_the_web_and_never_takes_a_password(mcp_url: str) -> None:
    out = _out(_call(mcp_url, ANALYST, "pg_account_link", {"kind": "lost_device"}))
    assert out["link"].endswith("/login") and out["recovery_page_built"] is False
    assert "admin" in out["note"].lower()


def test_open_in_web_gives_a_deep_link_only(mcp_url: str) -> None:
    out = _out(_call(mcp_url, ANALYST, "pg_open_in_web", {"screen": "job", "ids": {"job_id": mock.JOB_ID}}))
    assert out["link"].endswith(f"/jobs/{mock.JOB_ID}")
    assert _out(_call(mcp_url, ANALYST, "pg_open_in_web", {"screen": "rules"}))["link"].endswith("/settings#rules")
    assert _reason(_call(mcp_url, ANALYST, "pg_open_in_web", {"screen": "job", "ids": {}})) == "SCHEMA"
    assert _reason(_call(mcp_url, ANALYST, "pg_open_in_web", {"screen": "job", "ids": {"job_id": "x/../y"}})) == "SCHEMA"


# --- #5 disconnect --------------------------------------------------------------------------------------------

def test_disconnect_revokes_this_ai_and_returns_held_work(mcp_url: str) -> None:
    with connect() as conn:
        email = _new_analyst(conn)
    _out(_call(mcp_url, email, "pg_whoami"))                           # the connection row exists now
    pending = _out(_call(mcp_url, email, "pg_disconnect_prepare"))
    assert pending["status"] == "pending" and pending["confirm_url"].endswith(pending["intent_id"])
    with connect() as conn:                                            # nothing changed yet
        assert conn.execute("SELECT status FROM ai_connections WHERE user_id = %s", (_uid(email),)).fetchone()[0] \
            == "connected"
    out = _out(_call(mcp_url, email, "pg_disconnect_prepare", elicit=_accept()))
    assert out["status"] == "confirmed" and out["result"]["disconnected"] == ["claude"]
    with connect() as conn:
        assert conn.execute("SELECT status FROM ai_connections WHERE user_id = %s", (_uid(email),)).fetchone()[0] \
            == "disconnected"


# --- #75 asks -------------------------------------------------------------------------------------------------

def test_asks_list_is_honest_that_the_web_box_is_not_built(mcp_url: str) -> None:
    out = _out(_call(mcp_url, ANALYST, "pg_asks_list"))
    assert out["items"] == [] and out["built"] is False


# --- #76, #77 team ------------------------------------------------------------------------------------------

def test_team_list_shows_people_usage_and_connections(mcp_url: str) -> None:
    out = _out(_call(mcp_url, ADMIN, "pg_team_list"))
    me = next((p for p in out["people"] if p["email"] == ADMIN), None)
    if me is None:            # newest first, 50 a page: in a full run the seed admin is older than 50 test users
        assert out["more"] is True and len(out["people"]) == 50
        me = out["people"][0]
    else:
        assert "admin" in me["roles"]
    assert me["roles"] and me["budget_hours"] and me["used_hours"] and me["active_jobs"].isdigit()
    assert isinstance(me["connections"], list)


def test_team_change_refuses_suspending_yourself(mcp_url: str) -> None:
    assert _reason(_call(mcp_url, ADMIN, "pg_team_change_prepare",
                         {"action": "suspend", "user": ADMIN}, elicit=_accept())) == "REFUSED_ROLE"


def test_team_change_refuses_removing_the_last_admin() -> None:
    from services.mcp.caller import Caller
    from services.mcp.tools import admin

    me = Caller(user_id=mock.ADMIN_ID, email=ADMIN, display_name="a", roles=("admin",), oauth_client_id="x",
                vendor="claude", plan_tag="unverified", client_ids=())
    with connect() as conn:
        conn.execute("""UPDATE users SET status = 'suspended' WHERE 'admin' = ANY(roles) AND id <> %s""",
                     (mock.ADMIN_ID,))
        with pytest.raises(Exception) as e:
            admin._team_check(conn, me, {"action": "change_role", "user": ADMIN, "role": "analyst", "value": ""})
        assert getattr(e.value, "reason", None) == "REFUSED_ROLE"
        conn.rollback()


def test_team_change_sets_a_budget_only_after_the_person_confirms(mcp_url: str) -> None:
    with connect() as conn:
        email = _new_analyst(conn)
    pending = _out(_call(mcp_url, ADMIN, "pg_team_change_prepare",
                         {"action": "set_budget", "user": email, "value": "12.5"}))
    assert pending["status"] == "pending"
    with connect() as conn:
        assert str(conn.execute("SELECT monthly_ai_hours_budget FROM users WHERE email = %s",
                                (email,)).fetchone()[0]) == "40.0"
    out = _out(_call(mcp_url, ADMIN, "pg_team_change_prepare",
                     {"action": "set_budget", "user": email, "value": "12.5"}, elicit=_accept()))
    assert out["status"] == "confirmed"
    with connect() as conn:
        assert str(conn.execute("SELECT monthly_ai_hours_budget FROM users WHERE email = %s",
                                (email,)).fetchone()[0]) == "12.5"
    assert _reason(_call(mcp_url, ADMIN, "pg_team_change_prepare",
                         {"action": "set_budget", "user": email, "value": "lots"}, elicit=_accept())) == "SCHEMA"


def test_reset_code_device_is_refused_honestly(mcp_url: str) -> None:
    r = _call(mcp_url, ADMIN, "pg_team_change_prepare", {"action": "reset_code_device", "user": ANALYST})
    assert _reason(r) == "REFUSED_FLAG"


def test_invite_adds_the_person_and_says_no_email_was_sent(mcp_url: str) -> None:
    email = f"inv-{uuid.uuid4().hex[:8]}@example.test"
    out = _out(_call(mcp_url, ADMIN, "pg_team_change_prepare",
                     {"action": "invite", "user": email, "role": "reviewer", "value": "New Reviewer"},
                     elicit=_accept()))
    assert out["status"] == "confirmed" and out["result"]["email_sent"] is False
    with connect() as conn:
        assert conn.execute("SELECT roles::text[] FROM users WHERE email = %s", (email,)).fetchone()[0] == ["reviewer"]


# --- #78 settings ---------------------------------------------------------------------------------------------

def test_settings_get_lets_others_read_but_not_change(mcp_url: str) -> None:
    out = _out(_call(mcp_url, ANALYST, "pg_settings_get"))
    assert out["can_edit"] is False and any(r["key"] == "approver_rule" for r in out["rules"])
    assert all(r["canChange"] is False for r in out["rules"])
    assert _out(_call(mcp_url, ADMIN, "pg_settings_get"))["can_edit"] is True


def test_settings_change_is_range_checked_and_saved_on_confirm(mcp_url: str) -> None:
    assert _reason(_call(mcp_url, ADMIN, "pg_settings_change_prepare",
                         {"changes": {"approver_rule": "anyone"}}, elicit=_accept())) == "SCHEMA"
    assert _reason(_call(mcp_url, ADMIN, "pg_settings_change_prepare",
                         {"changes": {"no_such_rule": "1"}}, elicit=_accept())) == "SCHEMA"
    with connect() as conn:
        before = conn.execute("SELECT value FROM settings WHERE key = 'approver_rule'").fetchone()
    try:
        out = _out(_call(mcp_url, ADMIN, "pg_settings_change_prepare",
                         {"changes": {"approver_rule": "admins_only"}}, elicit=_accept()))
        assert out["status"] == "confirmed" and out["result"]["changed"] == ["approver_rule"]
        with connect() as conn:
            assert conn.execute("SELECT value FROM settings WHERE key = 'approver_rule'").fetchone()[0] == "admins_only"
    finally:
        with connect() as conn:
            conn.execute("UPDATE settings SET value = %s::jsonb WHERE key = 'approver_rule'",
                         (json.dumps(before[0] if before else "any_eligible"),))


# --- #79 activity log -----------------------------------------------------------------------------------------

def test_audit_query_shows_others_only_their_own_rows(mcp_url: str) -> None:
    _out(_call(mcp_url, ANALYST, "pg_whoami"))
    out = _out(_call(mcp_url, ANALYST, "pg_audit_query"))
    assert out["items"] and all(i["who"] == out["items"][0]["who"] for i in out["items"])
    assert _reason(_call(mcp_url, ANALYST, "pg_audit_query", {"filter": {"user": mock.ADMIN_ID}})) == "REFUSED_ROLE"


def test_audit_query_filters_by_tool_and_outcome_and_lists_refusals(mcp_url: str) -> None:
    _call(mcp_url, ANALYST, "pg_team_list")                            # refused, and logged
    out = _out(_call(mcp_url, ADMIN, "pg_audit_query",
                     {"filter": {"user": mock.ANALYST_ID, "tool": "pg_team_list", "outcome": "refused"}}))
    assert out["items"] and all(i["outcome"] == "refused" for i in out["items"])
    assert "Not allowed" in out["items"][0]["text"]


def test_audit_export_link_is_honest_that_the_file_is_not_built(mcp_url: str) -> None:
    out = _out(_call(mcp_url, ADMIN, "pg_audit_export_link", {"filter": {"outcome": "refused"}}))
    assert out["file_ready"] is False and out["link"].endswith("/settings#activity")


# --- #84 sign-off reminder ------------------------------------------------------------------------------------

def test_signoff_remind_is_for_the_job_owner_once_per_four_hours(mcp_url: str, review_job: str) -> None:
    assert _reason(_call(mcp_url, ADMIN, "pg_signoff_remind", {"job_id": review_job})) == "REFUSED_ROLE"
    out = _out(_call(mcp_url, ANALYST, "pg_signoff_remind", {"job_id": review_job}))
    assert out["reminded"] is True and out["email_sent"] is False
    with connect() as conn:
        rows = conn.execute("SELECT user_id::text, kind, text FROM notifications WHERE job_id = %s",
                            (review_job,)).fetchall()
    assert rows == [(mock.REVIEWER_ID, "signoff_needed", rows[0][2])]
    assert "client" not in rows[0][2].lower()
    assert _reason(_call(mcp_url, ANALYST, "pg_signoff_remind", {"job_id": review_job})) == "RATE_LIMITED"


def test_signoff_remind_waits_for_the_review_stage(mcp_url: str, review_job: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'running' WHERE id = %s", (review_job,))
    assert _reason(_call(mcp_url, ANALYST, "pg_signoff_remind", {"job_id": review_job})) == "REFUSED_STAGE_LOCKED"


# --- #94, #95 client viewers ----------------------------------------------------------------------------------

def test_viewer_invite_then_list_then_suspend_by_admin_only(mcp_url: str) -> None:
    email = f"viewer-{uuid.uuid4().hex[:8]}@example.test"
    out = _out(_call(mcp_url, ANALYST, "pg_viewer_change_prepare",
                     {"client_id": mock.CLIENT_ID, "action": "invite", "email": email}, elicit=_accept()))
    assert out["status"] == "confirmed" and out["result"]["email_sent"] is False
    viewers = _out(_call(mcp_url, ANALYST, "pg_viewers_list", {"client_id": mock.CLIENT_ID}))["viewers"]
    mine = next(v for v in viewers if v["email"] == email)
    assert mine["status"] == "invited"
    assert _reason(_call(mcp_url, ANALYST, "pg_viewer_change_prepare",
                         {"client_id": mock.CLIENT_ID, "action": "invite", "email": email}, elicit=_accept())) == "SCHEMA"
    assert _reason(_call(mcp_url, ANALYST, "pg_viewer_change_prepare",
                         {"client_id": mock.CLIENT_ID, "action": "suspend", "viewer_id": mine["id"]},
                         elicit=_accept())) == "REFUSED_ROLE"
    _out(_call(mcp_url, ADMIN, "pg_viewer_change_prepare",
               {"client_id": mock.CLIENT_ID, "action": "suspend", "viewer_id": mine["id"]}, elicit=_accept()))
    viewers = _out(_call(mcp_url, ADMIN, "pg_viewers_list", {"client_id": mock.CLIENT_ID}))["viewers"]
    assert next(v for v in viewers if v["email"] == email)["status"] == "suspended"


def test_viewers_of_a_client_you_cannot_see_are_refused(mcp_url: str) -> None:
    with connect() as conn:
        email = _new_analyst(conn, member_of=None)
        conn.execute("UPDATE settings SET value = '\"members_only\"' WHERE key = 'client_visibility'")
    try:
        assert _reason(_call(mcp_url, email, "pg_viewers_list", {"client_id": mock.CLIENT_ID})) == "NOT_MEMBER"
    finally:
        with connect() as conn:
            conn.execute("UPDATE settings SET value = '\"all_team\"' WHERE key = 'client_visibility'")


# --- #101 notification settings ---------------------------------------------------------------------------------

def test_notification_prefs_are_saved_on_confirm_and_unknown_kinds_refused(mcp_url: str) -> None:
    with connect() as conn:
        email = _new_analyst(conn)
    assert _reason(_call(mcp_url, email, "pg_notification_prefs_prepare",
                         {"changes": {"pizza_ready": False}}, elicit=_accept())) == "SCHEMA"
    out = _out(_call(mcp_url, email, "pg_notification_prefs_prepare",
                     {"changes": {"questions_ready": False, "heads_up_digest": True}}, elicit=_accept()))
    assert out["status"] == "confirmed"
    with connect() as conn:
        rows = dict(conn.execute("SELECT kind, email FROM notification_prefs WHERE user_id = %s",
                                 (_uid(email),)).fetchall())
    assert rows == {"questions_ready": False, "heads_up_digest": True}
