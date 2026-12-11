"""KM-10: prepare -> human commit (03 §8.1 classes P and H; 02 §10; CLAUDE.md W4).

AI-08: a model-path call to an H tool is refused (NONCE_MISSING). A P tool creates a 10-minute intent and asks the
person through an MCP elicitation form; only the person's answer commits. Without forms, the P tool returns a
confirm link and changes nothing. The panel path commits with the one-time nonce, which never appears in any tool
result. Expired intents, other people's intents and a choice the card does not offer are refused.
"""

from __future__ import annotations

import json

import mcp.types as types
import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from tests.mcp.conftest import session_call
from tests.mcp.test_queue import _clean_queue, _new_analyst, _reason, _user_id


def _accept(confirm: bool = True):
    async def answer(context, params: types.ElicitRequestParams):
        answer.seen.append(params.message)
        return types.ElicitResult(action="accept", content={"confirm": confirm})
    answer.seen = []
    return answer


def _decline():
    async def answer(context, params):
        return types.ElicitResult(action="decline")
    return answer


def _call(url, email, name, args=None, elicit=None):
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=elicit)


@pytest.fixture()
def person() -> str:
    with connect() as conn:
        email = _new_analyst(conn)
        conn.execute("DELETE FROM presence WHERE user_id = (SELECT id FROM users WHERE email = %s)", (email,))
    return email


def _presence(email: str):
    with connect() as conn:
        return conn.execute("""SELECT p.last_signal_kind FROM presence p JOIN users u ON u.id = p.user_id
                               WHERE u.email = %s""", (email,)).fetchone()


def _intents(email: str) -> list[tuple]:
    with connect() as conn:
        return conn.execute(
            """SELECT tool, committed_via, expires_at > now() FROM intents i JOIN users u ON u.id = i.user_id
               WHERE u.email = %s ORDER BY i.created_at""", (email,)).fetchall()


# --- AI-08: the model cannot commit --------------------------------------------------------------------------

def test_model_call_to_a_commit_tool_is_refused(mcp_url: str, person: str) -> None:
    r = _call(mcp_url, person, "pg_checkin", {"intent_id": "00000000-0000-4000-8000-000000000000"})
    assert _reason(r) == "NONCE_MISSING"
    r = _call(mcp_url, person, "pg_checkin", {"intent_id": "00000000-0000-4000-8000-000000000000", "nonce": "guess"})
    assert _reason(r) == "NONCE_MISSING"
    assert _presence(person) is None


def test_commit_tools_are_marked_app_only(mcp_url: str, person: str) -> None:
    tools = session_call(mcp_url, lambda s: s.list_tools(), mint_dev_token(person, "claude-code-dev")).tools
    h = {t.name: t for t in tools if t.name in ("pg_checkin", "pg_escalation_decide")}
    assert set(h) == {"pg_checkin", "pg_escalation_decide"}
    for tool in h.values():
        assert tool.meta["ui"]["visibility"] == ["app"]


# --- the person confirms in the app's form (elicitation) ------------------------------------------------------

def test_checkin_confirmed_in_the_form_refreshes_presence(mcp_url: str, person: str) -> None:
    form = _accept()
    r = _call(mcp_url, person, "pg_checkin_prepare", elicit=form)
    assert not r.is_error, r
    out = r.structured_content
    assert out["status"] == "confirmed"
    assert "nonce" not in json.dumps(r.model_dump(mode="json"))          # the nonce never reaches the model
    assert form.seen and "here" in form.seen[0].lower()
    assert _presence(person) == ("checkin",)
    assert _intents(person)[0][:2] == ("pg_checkin_prepare", "elicitation")


def test_declined_form_changes_nothing(mcp_url: str, person: str) -> None:
    r = _call(mcp_url, person, "pg_checkin_prepare", elicit=_decline())
    assert r.structured_content["status"] == "not_confirmed"
    assert _presence(person) is None
    assert _intents(person)[0][1] is None


def test_unticked_confirm_box_changes_nothing(mcp_url: str, person: str) -> None:
    r = _call(mcp_url, person, "pg_checkin_prepare", elicit=_accept(confirm=False))
    assert r.structured_content["status"] == "not_confirmed"
    assert _presence(person) is None


def test_without_forms_the_prepare_tool_returns_a_confirm_link(mcp_url: str, person: str) -> None:
    r = _call(mcp_url, person, "pg_checkin_prepare")                   # client cannot show forms
    out = r.structured_content
    assert out["status"] == "pending"
    assert out["confirm_url"].endswith(f"/confirm/{out['intent_id']}")
    assert "nonce" not in json.dumps(r.model_dump(mode="json"))
    assert _presence(person) is None


# --- the panel path: intent id + one-time nonce -----------------------------------------------------------------

def _prepared(email: str, tool: str = "pg_checkin_prepare", args: dict | None = None) -> tuple[str, str]:
    from services.mcp import intents
    from services.mcp.caller import load_caller

    caller = load_caller(_user_id(email), "claude-code-dev")
    with connect() as conn:
        return intents.create(conn, caller, tool, args or {})


def test_panel_commit_with_the_nonce(mcp_url: str, person: str) -> None:
    intent_id, nonce = _prepared(person)
    r = _call(mcp_url, person, "pg_checkin", {"intent_id": intent_id, "nonce": nonce})
    assert not r.is_error, r
    assert _presence(person) == ("checkin",)
    assert _intents(person)[0][1] == "panel"
    again = _call(mcp_url, person, "pg_checkin", {"intent_id": intent_id, "nonce": nonce})
    assert again.structured_content["status"] == "already_confirmed"   # one-time: nothing runs twice


def test_expired_intent_is_refused(mcp_url: str, person: str) -> None:
    intent_id, nonce = _prepared(person)
    with connect() as conn:
        conn.execute("UPDATE intents SET expires_at = now() - interval '1 second' WHERE id = %s", (intent_id,))
    assert _reason(_call(mcp_url, person, "pg_checkin", {"intent_id": intent_id, "nonce": nonce})) == "INTENT_EXPIRED"
    assert _presence(person) is None


def test_another_persons_intent_is_not_found(mcp_url: str, person: str) -> None:
    intent_id, nonce = _prepared(person)
    with connect() as conn:
        other = _new_analyst(conn)
    assert _reason(_call(mcp_url, other, "pg_checkin", {"intent_id": intent_id, "nonce": nonce})) == "NOT_FOUND"


def test_intent_for_another_tool_is_not_found(mcp_url: str, person: str) -> None:
    intent_id, nonce = _prepared(person, "pg_escalation_decide_prepare", {"escalation_id": "x", "choice": "send_back"})
    assert _reason(_call(mcp_url, person, "pg_checkin", {"intent_id": intent_id, "nonce": nonce})) == "NOT_FOUND"


# --- an escalation decided through prepare -> confirm ---------------------------------------------------------

def _escalated_job() -> tuple[str, str]:
    """A synthetic job whose step 2 is escalated after three failed tries (engine KM-09). Owner: the analyst."""
    import uuid

    from services.orchestrator import engine
    from tests.orchestrator.test_engine import FakeStep, _defs, _new_job, _run

    job = _new_job()
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, _defs(s2=FakeStep("2", ["fail:a", "fail:b", "fail:c"])))
    with connect() as conn:
        esc = conn.execute("SELECT id::text FROM escalations WHERE job_id = %s AND closed_at IS NULL", (job,)).fetchone()[0]
    return job, esc


def test_escalation_decided_through_the_form(mcp_url: str) -> None:
    job, esc = _escalated_job()
    owner = "analyst@tivor.local"
    r = _call(mcp_url, owner, "pg_escalation_decide_prepare", {"escalation_id": esc, "choice": "send_back",
                                                                "reason": "One more try with the new file"},
              elicit=_accept())
    assert not r.is_error, r
    assert r.structured_content["status"] == "confirmed"
    with connect() as conn:
        closed, kind = conn.execute(
            """SELECT e.closed_at IS NOT NULL, d.kind FROM escalations e JOIN human_decisions d ON d.id = e.decision_id
               WHERE e.id = %s""", (esc,)).fetchone()
        status = conn.execute("SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 2", (job,)).fetchone()[0]
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))
    assert closed and kind == "send_back" and status == "retrying"


def test_a_choice_the_card_does_not_offer_is_refused_at_prepare(mcp_url: str) -> None:
    job, esc = _escalated_job()
    r = _call(mcp_url, "analyst@tivor.local", "pg_escalation_decide_prepare",
              {"escalation_id": esc, "choice": "mark_unproven", "reason": "x"}, elicit=_accept())
    assert _reason(r) == "SCHEMA"
    with connect() as conn:
        assert conn.execute("SELECT closed_at FROM escalations WHERE id = %s", (esc,)).fetchone()[0] is None
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))


def test_only_the_job_owner_or_an_admin_may_decide(mcp_url: str, person: str) -> None:
    job, esc = _escalated_job()
    r = _call(mcp_url, person, "pg_escalation_decide_prepare", {"escalation_id": esc, "choice": "send_back",
                                                                 "reason": "x"}, elicit=_accept())
    assert _reason(r) in ("REFUSED_ROLE", "NOT_MEMBER")
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))
