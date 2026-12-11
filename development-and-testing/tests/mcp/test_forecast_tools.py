"""Prescribe P4-c: the What's coming chat tools (03 §8.9d; 15-FORECAST-TEAM §13.1 tools #127-#135; CLAUDE.md §9.2
items 126, 132; W4; U2; N3).

    #127 pg_forecast_list           R  members
    #128 pg_forecast_get            R  members
    #129 pg_forecast_backtest_get   R  members (technical words only in this view)
    #130 pg_forecast_impacts_list   R  members        include shown | all (held back with reasons only with all)
    #131 pg_forecast_action_preview R  members        code works it out; REFUSED_ROLE while a forecast_write lease is held
    #132 pg_submit_forecast_write   W  lease holder   the shared submit pipeline -> forecast_impacts.handle_forecast_write
    #133 pg_forecast_event_add_prepare -> pg_forecast_event_add   P -> H (the model cannot commit: NONCE_MISSING)
    #134 pg_forecast_lastcheck_get  R  members
    #135 pg_forecast_track_record   R  admin          counts only, no client names

Synthetic data only; the job is the G10c world of development-and-testing/tests/prescribe/test_forecast_step.py.
"""

from __future__ import annotations

import json
import uuid

import mcp.types as mtypes
import pytest

from pg.db.connect import connect
from services.mcp.dev_tokens import mint_dev_token
from tests.conftest import session_call
from tests.mcp.test_queue import _call, _new_analyst, _reason
from tests.prescribe.test_forecast_step import forecasts, metrics_registry, step10, storage_dir, world  # noqa: F401
from tests.prescribe.test_whats_coming_view import (drop_facts, held_back_ids, no_raw_numbers, pass_g10c, shown_ids,
                                                    texts)
from tests.ui.test_ui_static import banned_words, find_banned

MEMBER_TOOLS = {"pg_forecast_list", "pg_forecast_get", "pg_forecast_backtest_get", "pg_forecast_impacts_list",
                "pg_forecast_action_preview", "pg_forecast_lastcheck_get"}
EVENT_TOOLS = {"pg_forecast_event_add_prepare", "pg_forecast_event_add"}
ADMIN_TOOLS = {"pg_forecast_track_record"}
EVENT = {"kind": "stated_event", "direction": "in", "amount": "25000", "date": "2024-03-15",
         "label": "Advance from the new distributor", "one_off": "yes", "source": "stated"}


def _tools(url: str, email: str) -> dict:
    return {t.name: t for t in session_call(url, lambda s: s.list_tools(),
                                            mint_dev_token(email, "claude-code-dev")).tools}


def _email(user_id: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT email FROM users WHERE id = %s", (user_id,)).fetchone()[0]


def _accept_form():
    async def answer(context, params: mtypes.ElicitRequestParams):
        answer.seen.append(params.message)
        return mtypes.ElicitResult(action="accept", content={"confirm": True})
    answer.seen = []
    return answer


@pytest.fixture()
def shown(world, step10, forecasts):
    pass_g10c(world.job_id)
    with connect() as conn:
        conn.execute("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
                        VALUES (%s, now(), 'web_heartbeat') ON CONFLICT DO NOTHING""", (world.owner_id,))
    yield world
    with connect() as conn:
        drop_facts(conn, world.client_id)
        conn.execute("DELETE FROM intents WHERE user_id = %s", (world.owner_id,))
        conn.execute("DELETE FROM presence WHERE user_id = %s", (world.owner_id,))
        conn.execute("DELETE FROM ai_connections WHERE user_id = %s", (world.owner_id,))


# --- who sees which tool; the catalogue contract --------------------------------------------------------------------

def test_members_see_the_read_tools_and_admins_also_the_track_record(mcp_url: str) -> None:
    with connect() as conn:
        analyst, builder = _new_analyst(conn), _new_analyst(conn, roles=("builder",), member_of=None)
    names = set(_tools(mcp_url, analyst))
    assert MEMBER_TOOLS | EVENT_TOOLS | {"pg_submit_forecast_write"} <= names
    assert not ADMIN_TOOLS & names
    assert MEMBER_TOOLS | EVENT_TOOLS | ADMIN_TOOLS <= set(_tools(mcp_url, "admin@tivor.local"))
    assert not (MEMBER_TOOLS | EVENT_TOOLS | ADMIN_TOOLS) & set(_tools(mcp_url, builder))


def test_the_tools_carry_the_catalogue_contract(mcp_url: str) -> None:
    tools = _tools(mcp_url, "admin@tivor.local")
    props = {n: set(tools[n].input_schema["properties"]) for n in MEMBER_TOOLS | EVENT_TOOLS | ADMIN_TOOLS}
    assert props["pg_forecast_list"] == {"job_id"}
    assert props["pg_forecast_get"] == {"forecast_id"}
    assert props["pg_forecast_backtest_get"] == {"forecast_id", "page"}
    assert props["pg_forecast_impacts_list"] == {"job_id", "include"}
    assert props["pg_forecast_action_preview"] == {"impact_id", "actions"}
    assert props["pg_forecast_event_add_prepare"] == {"job_id", "kind", "direction", "amount", "date", "label",
                                                      "one_off", "source"}
    assert props["pg_forecast_event_add"] == {"intent_id", "nonce"}
    assert props["pg_forecast_lastcheck_get"] == {"job_id"}
    assert props["pg_forecast_track_record"] == {"filter", "page"}
    assert tools["pg_forecast_event_add"].meta["ui"]["visibility"] == ["app"]
    submit = tools["pg_submit_forecast_write"].input_schema
    assert set(submit["required"]) == {"task_id", "session_id"} and submit["additionalProperties"] is False
    assert {"impacts", "not_chosen_impacts", "not_chosen_actions"} <= set(submit["properties"])


def test_the_submit_tool_runs_the_owners_handler_through_the_shared_pipeline() -> None:
    from services.mcp.tools.partner_submit import PARTNER_TOOLS, SPECS

    row = next(r for r in PARTNER_TOOLS if r[0] == "pg_submit_forecast_write")
    assert row[1] == ("forecast_write.v1",) and row[2] == ("pg.prescribe.forecast_impacts", "handle_forecast_write")
    assert SPECS["pg_submit_forecast_write"].handler_hook == row[2]


def test_the_contract_lock_has_every_new_tool_added_only() -> None:
    from services.mcp.contract_lock import LOCK, current, problems

    locked = json.loads(LOCK.read_text(encoding="utf-8"))
    assert problems(locked, current()) == []
    classes = {n: locked["tools"][n]["class"] for n in MEMBER_TOOLS | EVENT_TOOLS | ADMIN_TOOLS |
               {"pg_submit_forecast_write"}}
    assert classes["pg_forecast_event_add_prepare"] == "P" and classes["pg_forecast_event_add"] == "H"
    assert classes["pg_submit_forecast_write"] == "W"
    assert {classes[n] for n in MEMBER_TOOLS | ADMIN_TOOLS} == {"R"}


# --- #127 / #130 reads ------------------------------------------------------------------------------------------

def test_the_forecast_list_reads_in_plain_words_with_counts(mcp_url: str, shown) -> None:
    out = _call(mcp_url, _email(shown.owner_id), "pg_forecast_list", {"job_id": shown.job_id})
    assert not out.is_error, out
    body = out.structured_content
    assert body["impacts_shown"] == "3" and body["impacts_held_back"] == "2"
    statuses = {s["status"] for s in body["series"]}
    assert statuses == {"forecast", "cant_forecast"}
    no_raw_numbers(body)
    assert find_banned("\n".join(texts(body)), banned_words()) == []


def test_impacts_shown_never_lists_held_back_ones_and_all_does_with_reasons(mcp_url: str, shown) -> None:
    email = _email(shown.owner_id)
    only = _call(mcp_url, email, "pg_forecast_impacts_list", {"job_id": shown.job_id, "include": "shown"})
    assert not only.is_error, only
    dump = json.dumps(only.structured_content)
    assert {i["impact_id"] for i in only.structured_content["impacts"]} == shown_ids(shown.job_id)
    assert not any(h in dump for h in held_back_ids(shown.job_id))
    every = _call(mcp_url, email, "pg_forecast_impacts_list", {"job_id": shown.job_id, "include": "all"})
    held = every.structured_content["held_back"]
    assert {i["impact_id"] for i in held} == held_back_ids(shown.job_id) and all(i["reason_text"] for i in held)
    no_raw_numbers(every.structured_content)


# --- #131 the what-if -------------------------------------------------------------------------------------------

def _first_action(job_id: str) -> tuple[str, str]:
    with connect() as conn:
        iid, aid = conn.execute(
            """SELECT i.id::text, a.action_id FROM forecast_actions a JOIN forecast_impacts i ON i.id = a.impact_id
               WHERE i.job_id = %s AND i.status = 'shown' ORDER BY i.display_order, a.code_rank LIMIT 1""",
            (job_id,)).fetchone()
    return iid, f"{iid}:{aid}"


def test_the_what_if_is_worked_out_by_code_and_refused_while_writing(mcp_url: str, shown) -> None:
    email = _email(shown.owner_id)
    iid, key = _first_action(shown.job_id)
    args = {"impact_id": iid, "actions": [{"action_key": key, "scenario": "expected"}]}
    out = _call(mcp_url, email, "pg_forecast_action_preview", args)
    assert not out.is_error, out
    assert out.structured_content["label"] == "Forecast" and out.structured_content["saved"] is False
    with connect() as conn:                      # the person now holds a live forecast_write lease
        task = conn.execute("SELECT id FROM tasks WHERE job_id = %s AND kind = 'forecast_write' LIMIT 1",
                            (shown.job_id,)).fetchone()[0]
        ws = conn.execute(
            """INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
               VALUES (%s, (SELECT client_id FROM oauth_clients LIMIT 1), 'claude', 'claude_code', %s,
                       now() + interval '1 hour') RETURNING id""",
            (shown.owner_id, f"canary-{uuid.uuid4().hex[:6]}")).fetchone()[0]
        conn.execute("""INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id,
                                            work_token_hash, expires_at)
                        VALUES (%s, %s, 'claude', (SELECT client_id FROM oauth_clients LIMIT 1), %s, %s,
                                now() + interval '15 min')""", (task, shown.owner_id, ws, b"y"))
    assert _reason(_call(mcp_url, email, "pg_forecast_action_preview", args)) == "REFUSED_ROLE"
    with connect() as conn:
        conn.execute("UPDATE leases SET ended_at = now(), end_reason = 'released_stuck' WHERE work_session_id = %s", (ws,))


# --- #133 known event: prepare -> the person confirms (W4) -----------------------------------------------------------

def test_the_model_cannot_commit_an_event(mcp_url: str, shown) -> None:
    email = _email(shown.owner_id)
    for args in ({"intent_id": str(uuid.uuid4())}, {"intent_id": str(uuid.uuid4()), "nonce": "guess"}):
        assert _reason(_call(mcp_url, email, "pg_forecast_event_add", args)) == "NONCE_MISSING"
    pending = _call(mcp_url, email, "pg_forecast_event_add_prepare", {"job_id": shown.job_id, **EVENT})
    assert not pending.is_error, pending
    assert pending.structured_content["status"] == "pending"
    assert "nonce" not in json.dumps(pending.model_dump(mode="json"))
    assert _reason(_call(mcp_url, email, "pg_forecast_event_add",
                         {"intent_id": pending.structured_content["intent_id"]})) == "NONCE_MISSING"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM client_facts WHERE client_id = %s AND kind = 'known_event'",
                            (shown.client_id,)).fetchone()[0] == 0


def test_the_person_confirms_and_the_event_is_recorded(mcp_url: str, shown) -> None:
    form = _accept_form()
    r = session_call(mcp_url, lambda s: s.call_tool("pg_forecast_event_add_prepare",
                                                    {"job_id": shown.job_id, **EVENT}),
                     mint_dev_token(_email(shown.owner_id), "claude-code-dev"), elicitation_callback=form)
    assert not r.is_error, r
    assert r.structured_content["status"] == "confirmed"
    assert form.seen and "Advance from the new distributor" in form.seen[0]
    with connect() as conn:
        row = conn.execute("""SELECT kind, confidence FROM client_facts WHERE client_id = %s
                              ORDER BY id DESC LIMIT 1""", (shown.client_id,)).fetchone()
    assert row == ("known_event", "owner_stated")


def test_a_recurring_event_is_refused_at_prepare(mcp_url: str, shown) -> None:
    r = _call(mcp_url, _email(shown.owner_id), "pg_forecast_event_add_prepare",
              {"job_id": shown.job_id, **EVENT, "one_off": "no"})
    assert _reason(r) == "SCHEMA"


# --- #134 / #135 -------------------------------------------------------------------------------------------------

def test_last_check_on_a_first_job_says_there_is_nothing_yet(mcp_url: str, shown) -> None:
    out = _call(mcp_url, _email(shown.owner_id), "pg_forecast_lastcheck_get", {"job_id": shown.job_id})
    assert not out.is_error, out
    assert out.structured_content["forecasts"] == [] and out.structured_content["note"]


def test_the_track_record_is_admin_only_and_names_no_client(mcp_url: str, shown) -> None:
    assert _reason(_call(mcp_url, _email(shown.owner_id), "pg_forecast_track_record", {"page": 1})) in (
        "REFUSED_ROLE", "NOT_FOUND")
    out = _call(mcp_url, "admin@tivor.local", "pg_forecast_track_record", {"page": 1})
    assert not out.is_error, out
    body = out.structured_content
    assert {"by_series", "by_rule", "by_word", "flags"} <= set(body)
    with connect() as conn:
        name = conn.execute("SELECT name FROM clients WHERE id = %s", (shown.client_id,)).fetchone()[0]
    assert name.lower() not in json.dumps(body).lower()
    no_raw_numbers(body)
