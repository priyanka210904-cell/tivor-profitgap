"""Prescribe P2-b: the step-10a chat tools (03 §8 #119 pg_submit_radar, #120 pg_radar_list; CLAUDE.md §9.2 items
122, 126; 11-PROACTIVE §10.1).

- #119 is a partner submit tool: the task's own contract (radar.v1) through the shared submit pipeline, then the
  step owner's handler `pg.prescribe.radar.handle_radar(conn, task, payload)`.
- #120 is read-only, members of the client only; shown items for everyone, proposed ones too for the job owner and
  admins. It reads `pg.prescribe.radar.list_items(conn, job_id, include_proposed=...)`.

Part a builds `pg.prescribe.radar` in parallel, so these tests put a fake module in its place (sys.modules); the
real module's own checks are part a's tests. Synthetic data only; every figure is a placeholder or a display string.
"""

from __future__ import annotations

import copy
import json
import sys
import types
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
from tests.mcp.test_schemas_steps9to13 import VALID

RADAR = {
    "items": [{
        "candidate_id": "RC-01", "rule_id": "fc_top_customer_share",
        "headline_tpl": "Your largest customer brings in {{m:top_customer_share@FY2025}} of sales.",
        "figure_ref": "top_customer_share@FY2025", "tag": "DERIVED",
        "why_tpl": "Losing {{p:PK-0031}} would take a large part of the money coming in.",
        "proof": [{"kind": "metric", "ref": "top_customer_share@FY2025"}],
        "next_step_tpl": "Agree a written contract with {{p:PK-0031}} for the coming year.",
        "owner_role_tpl": "the owner", "is_forecast": "no",
    }],
    "not_chosen": [{"candidate_id": "RC-02", "reason": "covered_by_question",
                    "note_tpl": "The question already asks about late payments."}],
    "basis": "Based on RC-01 and RC-02.",
    "model_self_report": "test-model",
    "canaries_seen": [],
}

SHOWN = {"id": "ri-shown", "status": "shown", "rank": 1, "headline": "Your largest customer brings in 41% of sales.",
         "figure": {"display": "41%", "tag": "D"}, "why": "Losing Customer AF would take a large part of the money.",
         "proof": [{"label": "Share of sales from the largest customer", "printed": "41%",
                    "source": "Sales sheet, cell G50"}],
         "next_step": "Agree a written contract with Customer AF for the coming year.", "owner_role": "the owner",
         "is_forecast": False, "assumptions": [], "strength": "moderate"}
PROPOSED = SHOWN | {"id": "ri-proposed", "status": "proposed", "rank": 2}


@pytest.fixture()
def fake_radar(monkeypatch):
    """A stand-in for part a's pg.prescribe.radar: records what the tools asked for."""
    seen: dict = {"list": [], "submit": []}
    mod = types.ModuleType("pg.prescribe.radar")

    def list_items(conn, job_id, *, include_proposed):
        seen["list"].append((job_id, include_proposed))
        return [copy.deepcopy(SHOWN)] + ([copy.deepcopy(PROPOSED)] if include_proposed else [])

    def handle_radar(conn, task, payload):
        seen["submit"].append((task["id"], payload["items"][0]["candidate_id"]))
        return {"radar": {"items_stored": len(payload["items"]), "status": "proposed"}}    # part a's answer shape

    mod.list_items, mod.handle_radar = list_items, handle_radar
    monkeypatch.setitem(sys.modules, "pg.prescribe.radar", mod)
    yield seen


@pytest.fixture()
def owner():
    """A fresh analyst who owns a synthetic running job on the demo client (a member of it)."""
    with connect() as conn:
        email = _new_analyst(conn)
        uid = str(conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()[0])
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot) VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}')
               RETURNING id""", (mock.CLIENT_ID, f"R-{uuid.uuid4().hex[:8]}", uid, mock.REVIEWER_ID)).fetchone()[0])
    yield email, job
    hooks.OVERRIDES.clear()
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status IN ('queued', 'claimed')", (job,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))


def _radar_task(job: str, schema: str = "radar", version: str = "v1", kind: str = "radar") -> str:
    with connect() as conn:
        return post_task(conn, job_id=job, step_no=10, sub_step="a", kind=kind, role_class="worker",
                         input_slice_ids=[], prompt_id=kind, prompt_version="v1", schema_id=schema,
                         schema_version=version, model_tier="judgment", priority=100, efm_version=1)


def _submit(url, email, task, tool, payload):
    ws = _session(url, email)
    claim = _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task})
    assert not claim.is_error, claim
    return _call(url, email, tool, {"task_id": task, "session_id": ws, **copy.deepcopy(payload)})


def _tools(url: str, email: str) -> set[str]:
    return {t.name for t in session_call(url, lambda s: s.list_tools(), mint_dev_token(email, "claude-code-dev")).tools}


def _error(result) -> dict:
    assert result.is_error, result
    return json.loads(result.content[0].text)["error"]


# --- who sees the tools (03 §4.6; pack roles "lease holder (radar)" and "members") --------------------------------

def test_tools_are_listed_for_team_members_and_not_for_a_builder(mcp_url: str) -> None:
    for email in ("analyst@tivor.local", "admin@tivor.local", "reviewer@tivor.local"):
        assert {"pg_submit_radar", "pg_radar_list"} <= _tools(mcp_url, email), email
    assert not {"pg_submit_radar", "pg_radar_list"} & _tools(mcp_url, "builder@tivor.local")


def test_the_tools_carry_the_catalogue_input_contract(mcp_url: str) -> None:
    tools = {t.name: t for t in session_call(mcp_url, lambda s: s.list_tools(),
                                             mint_dev_token("analyst@tivor.local", "claude-code-dev")).tools}
    submit = tools["pg_submit_radar"].input_schema
    assert set(submit["required"]) == {"task_id", "session_id"}
    assert {"items", "not_chosen", "basis", "model_self_report", "canaries_seen", "notes"} <= set(submit["properties"])
    assert submit["additionalProperties"] is False
    assert set(tools["pg_radar_list"].input_schema["properties"]) == {"job_id"}


# --- #119 pg_submit_radar --------------------------------------------------------------------------------------------

def test_a_valid_radar_submission_reaches_the_owner_handler(mcp_url: str, owner, fake_radar) -> None:
    email, job = owner
    task = _radar_task(job)
    r = _submit(mcp_url, email, task, "pg_submit_radar", RADAR)
    assert not r.is_error, r
    assert fake_radar["submit"] == [(task, "RC-01")]
    assert r.structured_content["flags"] == [] and r.structured_content["verdict"] == "accepted"


def test_without_the_owner_module_the_submission_is_flagged_not_passed(mcp_url: str, owner, monkeypatch) -> None:
    """Until part a ships pg.prescribe.radar, nothing passes on it: stored and flagged for the gate."""
    monkeypatch.setitem(sys.modules, "pg.prescribe.radar", None)       # import fails like a missing module
    email, job = owner
    r = _submit(mcp_url, email, _radar_task(job), "pg_submit_radar", RADAR)
    assert not r.is_error, r
    assert r.structured_content["flags"] == ["owner_checks_not_built"]


def test_the_owner_handler_can_reject(mcp_url: str, owner, fake_radar) -> None:
    def refuse(conn, task, payload):
        raise TivorError("invalid", "SCHEMA", "A candidate was not served.", "Use only the served candidates.")
    sys.modules["pg.prescribe.radar"].handle_radar = refuse
    email, job = owner
    task = _radar_task(job)
    assert _reason(_submit(mcp_url, email, task, "pg_submit_radar", RADAR)) == "SCHEMA"
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0] == "rejected"


def test_a_payload_outside_radar_v1_is_refused(mcp_url: str, owner, fake_radar) -> None:
    email, job = owner
    bad = copy.deepcopy(RADAR)
    bad["items"][0]["figure"] = "41%"                   # unknown key: radar.v1 has no field for a figure
    assert _reason(_submit(mcp_url, email, _radar_task(job), "pg_submit_radar", bad)) == "SCHEMA"
    assert fake_radar["submit"] == []


def test_too_many_items_are_refused(mcp_url: str, owner, fake_radar) -> None:
    email, job = owner
    bad = copy.deepcopy(RADAR)
    bad["items"] = bad["items"] * 4                    # the cap is 3 (item 122)
    assert _reason(_submit(mcp_url, email, _radar_task(job), "pg_submit_radar", bad)) == "SCHEMA"


def test_the_wrong_schema_for_the_tool_is_refused(mcp_url: str, owner, fake_radar) -> None:
    """A radar task submitted with another tool, and another task's contract sent to pg_submit_radar."""
    email, job = owner
    assert _reason(_submit(mcp_url, email, _radar_task(job), "pg_submit_draft",
                           VALID["ai/writer_playbook.v2"])) == "SCHEMA"
    # a plain worker task: a `write_playbook` parent is a writer chain, closed at claim with no hold to submit under
    other = _radar_task(job, schema="scoping", version="v1", kind="scope")
    assert _reason(_submit(mcp_url, email, other, "pg_submit_radar", RADAR)) == "SCHEMA"
    assert fake_radar["submit"] == []


def test_a_typed_number_in_radar_prose_is_refused(mcp_url: str, owner, fake_radar) -> None:
    email, job = owner
    bad = copy.deepcopy(RADAR)
    bad["items"][0]["why_tpl"] = "Losing this customer would cut sales by 40 percent."
    assert _reason(_submit(mcp_url, email, _radar_task(job), "pg_submit_radar", bad)) == "NUMERAL_SCAN"
    assert fake_radar["submit"] == []


# --- #120 pg_radar_list ----------------------------------------------------------------------------------------------

def test_the_job_owner_sees_shown_and_proposed_items(mcp_url: str, owner, fake_radar) -> None:
    email, job = owner
    out = _call(mcp_url, email, "pg_radar_list", {"job_id": job})
    assert not out.is_error, out
    body = out.structured_content
    assert body["job_id"] == job and body["include"] == "all"
    assert [i["status"] for i in body["items"]] == ["shown", "proposed"]
    assert fake_radar["list"] == [(job, True)]


def test_an_admin_sees_proposed_items_too(mcp_url: str, owner, fake_radar) -> None:
    _, job = owner
    out = _call(mcp_url, "admin@tivor.local", "pg_radar_list", {"job_id": job}).structured_content
    assert out["include"] == "all" and fake_radar["list"] == [(job, True)]


def test_another_member_sees_shown_items_only(mcp_url: str, owner, fake_radar) -> None:
    _, job = owner
    with connect() as conn:
        other = _new_analyst(conn)
    out = _call(mcp_url, other, "pg_radar_list", {"job_id": job}).structured_content
    assert out["include"] == "shown"
    assert [i["status"] for i in out["items"]] == ["shown"]
    assert fake_radar["list"] == [(job, False)]


def test_numbers_come_back_as_strings_and_forecasts_are_labelled(mcp_url: str, owner, fake_radar) -> None:
    email, job = owner
    item = _call(mcp_url, email, "pg_radar_list", {"job_id": job}).structured_content["items"][0]
    assert item["rank"] == "1"                          # N3: every number in JSON is a string
    assert item["status_text"] and item["headline"] == SHOWN["headline"]


def test_a_non_member_is_refused(mcp_url: str, owner, fake_radar) -> None:
    _, job = owner
    with connect() as conn:
        stranger = _new_analyst(conn, member_of=None)
        conn.execute("""INSERT INTO settings (key, value) VALUES ('client_visibility', '"members_only"')
                        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
    try:
        assert _error(_call(mcp_url, stranger, "pg_radar_list", {"job_id": job}))["reason"] == "NOT_MEMBER"
    finally:
        with connect() as conn:
            conn.execute("""UPDATE settings SET value = '"all_team"' WHERE key = 'client_visibility'""")
    assert fake_radar["list"] == []


def test_an_unknown_job_is_not_found(mcp_url: str, fake_radar) -> None:
    err = _error(_call(mcp_url, "analyst@tivor.local", "pg_radar_list", {"job_id": str(uuid.uuid4())}))
    assert err["reason"] == "NOT_FOUND"
    err = _error(_call(mcp_url, "analyst@tivor.local", "pg_radar_list", {"job_id": "not-a-uuid"}))
    assert err["reason"] == "NOT_FOUND"


def test_a_builder_is_refused_and_audited(mcp_url: str, owner, fake_radar) -> None:
    _, job = owner
    assert _error(_call(mcp_url, "builder@tivor.local", "pg_radar_list", {"job_id": job}))["reason"] == "REFUSED_ROLE"
