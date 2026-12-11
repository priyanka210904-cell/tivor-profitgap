"""Prescribe P3-b: the step-10b chat tools (03 §8 #111-#118, #124-#126; CLAUDE.md §9.2 items 121, 126; W4).

    #111 pg_solutions_list    R  members           part a's list_solutions (fake here)
    #112 pg_solution_get      R  members           part a's get_solution (fake here)
    #113 pg_projection_preview R members           code computes from the solution's projection spec; a value outside
                                                   its range -> SCHEMA; refused (REFUSED_ROLE) in a design_solution task
    #114 pg_submit_solution   W  lease holder      partner submit -> pg.prescribe.solutions.handle_solution
    #115 pg_submit_build_spec W  lease holder      partner submit -> pg.prescribe.solutions.handle_build_spec
    #116 pg_build_checks_list R  builder, admin
    #117 pg_build_check_get   R  builder, admin
    #118 pg_build_check_answer_prepare -> pg_build_check_answer   P -> H (the model cannot commit: NONCE_MISSING)
    #124 pg_opportunities_list R admin, builder
    #125 pg_opportunity_update_prepare -> pg_opportunity_update   P -> H
    #126 pg_build_check_remind D owner, admin      once per 4 hours per check (RATE_LIMITED)

Part a builds pg.prescribe.solutions in parallel: these tests put a fake module in its place (sys.modules) and say
so. The build check itself (pg.prescribe.build_check) is real. Synthetic data only.
"""

from __future__ import annotations

import copy
import json
import sys
import types
import uuid

import mcp.types as mtypes
import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from tests.conftest import session_call
from tests.mcp.test_queue import _call, _new_analyst, _reason, _session, _user_id
from tests.prescribe.test_build_check import part_a_projection  # noqa: F401  (autouse: part a's real apply)
from tests.prescribe.test_build_check import NOT_NOW, YES, client_name, make_check
from tests.prescribe.test_projection import KITCHEN_BASELINE, KITCHEN_BUILD, KITCHEN_FACTS

PART_A = "pg.prescribe.solutions"


def _tools(url: str, email: str) -> dict:
    return {t.name: t for t in session_call(url, lambda s: s.list_tools(), mint_dev_token(email, "claude-code-dev")).tools}


def _error(result) -> dict:
    assert result.is_error, result
    return json.loads(result.content[0].text)["error"]


def _accept(confirm: bool = True):
    async def answer(context, params: mtypes.ElicitRequestParams):
        answer.seen.append(params.message)
        return mtypes.ElicitResult(action="accept", content={"confirm": confirm})
    answer.seen = []
    return answer


def _call_form(url, email, name, args, form):
    return session_call(url, lambda s: s.call_tool(name, args), mint_dev_token(email, "claude-code-dev"),
                        elicitation_callback=form)


def _spec() -> dict:
    from pg.prescribe import projection as pj
    return pj.prepare("kitchen_cost_tracker", baseline=KITCHEN_BASELINE, builder_estimate=KITCHEN_BUILD,
                      facts=KITCHEN_FACTS, country="US", currency="USD")


@pytest.fixture()
def fake_solutions(monkeypatch):
    """A stand-in for part a's pg.prescribe.solutions (list_solutions, get_solution, handle_*)."""
    seen: dict = {"list": [], "get": [], "submit": []}
    mod = types.ModuleType(PART_A)

    def list_solutions(conn, job_id, *, viewer_roles, include_unconfirmed):
        seen["list"].append((job_id, tuple(viewer_roles), include_unconfirmed))
        return [{"solution_id": "s-1", "problem_id": "F-1", "name": "Kitchen cost tracker", "status": "confirmed",
                 "status_text": "Confirmed", "kinds": ["software"], "client_visible": True, "left_out_reason": None,
                 "ordinal": 1,
                 "estimate": {"weeks": "6–10 weeks", "cost": "$24,000–$36,000", "internal": True}}]

    def get_solution(conn, solution_id, *, viewer_roles):
        seen["get"].append((solution_id, tuple(viewer_roles)))
        return {"solution_id": solution_id, "name": "Kitchen cost tracker", "status": "confirmed",
                "story": {"why_it_keeps_happening": "Costs are only looked at once a month."},
                "projection": {"spec": _spec()},
                "build_check": {"status": "answered", "answer": "yes", "weeks": "6–10 weeks",
                                "cost": {"display": "$24,000–$36,000", "internal": True}}}

    def handle_solution(conn, task, payload):
        seen["submit"].append(("solution", task["id"]))
        return {"solutions": {"stored": len(payload.get("solutions", []))}}

    def handle_build_spec(conn, task, payload):
        seen["submit"].append(("build_spec", task["id"]))
        return {"build_check": {"opened": True}}

    mod.list_solutions, mod.get_solution = list_solutions, get_solution
    mod.handle_solution, mod.handle_build_spec = handle_solution, handle_build_spec
    monkeypatch.setitem(sys.modules, PART_A, mod)
    yield seen


@pytest.fixture()
def check():
    """An analyst owns a running job whose solution waits for its build check; a fresh builder exists."""
    with connect() as conn:
        owner = _new_analyst(conn)
        builder = _new_analyst(conn, roles=("builder",), member_of=None)
        ids = make_check(conn, owner_id=_user_id_in(conn, owner))
    yield ids | {"owner": owner, "builder": builder}
    with connect() as conn:
        conn.execute("UPDATE build_checks SET status = 'cancelled' WHERE id = %s AND status = 'waiting'", (ids["check"],))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (ids["job"],))


def _user_id_in(conn, email: str) -> str:
    return str(conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()[0])


# --- who sees which tool (03 §4.6; the pack's roles) -------------------------------------------------------------------

BUILDER_TOOLS = {"pg_build_checks_list", "pg_build_check_get", "pg_build_check_answer_prepare",
                 "pg_build_check_answer", "pg_opportunities_list", "pg_opportunity_update_prepare",
                 "pg_opportunity_update"}
MEMBER_TOOLS = {"pg_solutions_list", "pg_solution_get", "pg_projection_preview"}


def test_a_builder_sees_the_build_check_and_board_tools_only(mcp_url: str, check) -> None:
    names = set(_tools(mcp_url, check["builder"]))
    assert BUILDER_TOOLS <= names
    assert not (MEMBER_TOOLS | {"pg_build_check_remind", "pg_submit_solution", "pg_submit_build_spec"}) & names


def test_an_analyst_sees_the_solution_tools_but_not_the_builder_tools(mcp_url: str, check) -> None:
    names = set(_tools(mcp_url, check["owner"]))
    assert MEMBER_TOOLS | {"pg_build_check_remind", "pg_submit_solution", "pg_submit_build_spec"} <= names
    assert not BUILDER_TOOLS & names


def test_an_admin_sees_every_one(mcp_url: str) -> None:
    assert BUILDER_TOOLS | MEMBER_TOOLS | {"pg_build_check_remind"} <= set(_tools(mcp_url, "admin@tivor.local"))


def test_the_tools_carry_the_catalogue_contract(mcp_url: str) -> None:
    tools = _tools(mcp_url, "admin@tivor.local")
    assert set(tools["pg_solutions_list"].input_schema["properties"]) == {"job_id"}
    assert set(tools["pg_solution_get"].input_schema["properties"]) == {"solution_id"}
    assert set(tools["pg_projection_preview"].input_schema["properties"]) == {"solution_id", "scenario", "levers"}
    assert set(tools["pg_build_checks_list"].input_schema["properties"]) == {"filter", "page"}
    assert set(tools["pg_build_check_get"].input_schema["properties"]) == {"build_check_id"}
    assert set(tools["pg_build_check_answer_prepare"].input_schema["properties"]) == {
        "build_check_id", "answer", "weeks_low", "weeks_high", "cost_low", "cost_high", "running_monthly", "team",
        "risks", "reuse", "reason"}
    assert set(tools["pg_build_check_answer"].input_schema["properties"]) == {"intent_id", "nonce"}
    assert set(tools["pg_opportunities_list"].input_schema["properties"]) == {"filter", "page"}
    assert set(tools["pg_opportunity_update_prepare"].input_schema["properties"]) == {"opportunity_id", "stage", "note"}
    assert set(tools["pg_build_check_remind"].input_schema["properties"]) == {"build_check_id"}
    for h in ("pg_build_check_answer", "pg_opportunity_update"):
        assert tools[h].meta["ui"]["visibility"] == ["app"]
    for name in ("pg_submit_solution", "pg_submit_build_spec"):
        schema = tools[name].input_schema
        assert set(schema["required"]) == {"task_id", "session_id"} and schema["additionalProperties"] is False


# --- #116 / #117 the queue and the card -----------------------------------------------------------------------------------

def test_the_builder_reads_the_queue_and_the_card_without_client_names(mcp_url: str, check) -> None:
    out = _call(mcp_url, check["builder"], "pg_build_checks_list", {"filter": "waiting", "page": 1})
    assert not out.is_error, out
    body = out.structured_content
    assert {"checks", "next_check_at", "message", "counts"} <= set(body)
    card = _call(mcp_url, check["builder"], "pg_build_check_get", {"build_check_id": check["check"]})
    assert not card.is_error, card
    c = card.structured_content
    assert c["name"] == "Collections assistant" and c["suggested_build_time"]["text"].startswith("Suggested: ")
    with connect() as conn:
        name = client_name(conn)
    assert name.lower() not in json.dumps(body).lower() + json.dumps(c).lower()


def test_an_analyst_cannot_read_a_card(mcp_url: str, check) -> None:
    assert _error(_call(mcp_url, check["owner"], "pg_build_check_get",
                        {"build_check_id": check["check"]}))["reason"] == "REFUSED_ROLE"


# --- #118 answer: prepare -> the person confirms (W4) -------------------------------------------------------------------

def test_the_model_cannot_commit_an_answer(mcp_url: str, check) -> None:
    for args in ({"intent_id": str(uuid.uuid4())}, {"intent_id": str(uuid.uuid4()), "nonce": "guess"}):
        assert _reason(_call(mcp_url, check["builder"], "pg_build_check_answer", args)) == "NONCE_MISSING"
    with connect() as conn:
        assert conn.execute("SELECT status FROM build_checks WHERE id = %s", (check["check"],)).fetchone()[0] == "waiting"


def test_prepare_without_a_form_changes_nothing(mcp_url: str, check) -> None:
    r = _call(mcp_url, check["builder"], "pg_build_check_answer_prepare", {"build_check_id": check["check"], **YES})
    assert not r.is_error, r
    out = r.structured_content
    assert out["status"] == "pending" and out["confirm_url"].endswith(out["intent_id"])
    assert "nonce" not in json.dumps(r.model_dump(mode="json"))
    with connect() as conn:
        assert conn.execute("SELECT status FROM build_checks WHERE id = %s", (check["check"],)).fetchone()[0] == "waiting"


def test_the_builder_confirms_in_the_form_and_the_answer_is_saved(mcp_url: str, check) -> None:
    form = _accept()
    r = _call_form(mcp_url, check["builder"], "pg_build_check_answer_prepare", {"build_check_id": check["check"], **YES},
                   form)
    assert not r.is_error, r
    assert r.structured_content["status"] == "confirmed"
    assert form.seen and "Yes, we can build it" in form.seen[0] and "6–8 weeks" in form.seen[0]
    with connect() as conn:
        row = conn.execute("SELECT answer, answered_via FROM build_checks WHERE id = %s", (check["check"],)).fetchone()
        sol = conn.execute("SELECT status, client_visible FROM solutions WHERE id = %s", (check["solution"],)).fetchone()
        opp = conn.execute("SELECT stage FROM opportunities WHERE build_check_id = %s", (check["check"],)).fetchone()
    assert row == ("yes", "elicitation") and sol == ("confirmed", True) and opp == ("proposed",)


def test_the_panel_commits_with_the_nonce(mcp_url: str, check) -> None:
    from services.mcp import intents
    from services.mcp.caller import load_caller

    caller = load_caller(_user_id(check["builder"]), "claude-code-dev")
    with connect() as conn:
        intent_id, nonce = intents.create(conn, caller, "pg_build_check_answer_prepare",
                                          {"build_check_id": check["check"], **NOT_NOW})
    r = _call(mcp_url, check["builder"], "pg_build_check_answer", {"intent_id": intent_id, "nonce": nonce})
    assert not r.is_error, r
    with connect() as conn:
        assert conn.execute("SELECT answer, answered_via FROM build_checks WHERE id = %s",
                            (check["check"],)).fetchone() == ("not_now", "panel")


def test_a_bad_answer_is_refused_at_prepare(mcp_url: str, check) -> None:
    bad = {"build_check_id": check["check"], **{k: v for k, v in YES.items() if k != "team"}}
    assert _reason(_call(mcp_url, check["builder"], "pg_build_check_answer_prepare", bad)) == "SCHEMA"
    assert _reason(_call(mcp_url, check["builder"], "pg_build_check_answer_prepare",
                         {"build_check_id": check["check"], "answer": "partner"})) == "SCHEMA"


def test_an_analyst_cannot_answer(mcp_url: str, check) -> None:
    r = _call(mcp_url, check["owner"], "pg_build_check_answer_prepare", {"build_check_id": check["check"], **YES})
    assert _reason(r) == "REFUSED_ROLE"


# --- #126 remind -------------------------------------------------------------------------------------------------------------

def test_the_job_owner_reminds_once_in_four_hours(mcp_url: str, check) -> None:
    r = _call(mcp_url, check["owner"], "pg_build_check_remind", {"build_check_id": check["check"]})
    assert not r.is_error, r
    assert r.structured_content["reminded"] is True
    again = _call(mcp_url, "admin@tivor.local", "pg_build_check_remind", {"build_check_id": check["check"]})
    assert _reason(again) == "RATE_LIMITED"


def test_a_builder_cannot_remind(mcp_url: str, check) -> None:
    assert _reason(_call(mcp_url, check["builder"], "pg_build_check_remind",
                         {"build_check_id": check["check"]})) == "REFUSED_ROLE"


# --- #124 / #125 the Opportunities board ----------------------------------------------------------------------------------

@pytest.fixture()
def opp(check):
    from pg.prescribe import build_check as bcm
    with connect() as conn:
        bcm.answer(conn, check["check"], user_id=_user_id_in(conn, check["builder"]), roles=("builder",), args=YES,
                   via="web")
        oid = str(conn.execute("SELECT id FROM opportunities WHERE build_check_id = %s", (check["check"],)).fetchone()[0])
    return check | {"opp": oid}


def test_the_board_for_a_builder_has_codes_not_names(mcp_url: str, opp) -> None:
    out = _call(mcp_url, opp["builder"], "pg_opportunities_list", {"filter": {"stage": "proposed"}, "page": 1})
    assert not out.is_error, out
    body = out.structured_content
    assert any(o["opportunity_id"] == opp["opp"] for o in body["opportunities"])
    assert all(o["stage"] == "proposed" for o in body["opportunities"])
    with connect() as conn:
        assert client_name(conn).lower() not in json.dumps(body).lower()
    admin = _call(mcp_url, "admin@tivor.local", "pg_opportunities_list", {"page": 1}).structured_content
    mine = [o for o in admin["opportunities"] if o["opportunity_id"] == opp["opp"]]
    assert mine and mine[0]["client_name"]


def test_a_stage_moves_only_when_the_person_confirms(mcp_url: str, opp) -> None:
    args = {"opportunity_id": opp["opp"], "stage": "building", "note": "Kick-off booked for Monday"}
    pending = _call(mcp_url, opp["builder"], "pg_opportunity_update_prepare", args).structured_content
    assert pending["status"] == "pending"
    assert _reason(_call(mcp_url, opp["builder"], "pg_opportunity_update",
                         {"intent_id": pending["intent_id"]})) == "NONCE_MISSING"
    with connect() as conn:
        assert conn.execute("SELECT stage FROM opportunities WHERE id = %s", (opp["opp"],)).fetchone()[0] == "proposed"
    r = _call_form(mcp_url, opp["builder"], "pg_opportunity_update_prepare", args, _accept())
    assert r.structured_content["status"] == "confirmed", r
    with connect() as conn:
        assert conn.execute("SELECT stage FROM opportunities WHERE id = %s", (opp["opp"],)).fetchone()[0] == "building"


def test_a_stage_move_without_a_note_is_refused(mcp_url: str, opp) -> None:
    r = _call(mcp_url, opp["builder"], "pg_opportunity_update_prepare",
              {"opportunity_id": opp["opp"], "stage": "building", "note": ""})
    assert _reason(r) == "SCHEMA"


# --- #111 / #112 / #113 solutions and the what-if --------------------------------------------------------------------------

def test_solutions_list_reads_part_a_for_members(mcp_url: str, check, fake_solutions) -> None:
    out = _call(mcp_url, check["owner"], "pg_solutions_list", {"job_id": check["job"]})
    assert not out.is_error, out
    body = out.structured_content
    assert body["ready"] is True and body["solutions"][0]["name"] == "Kitchen cost tracker"
    assert "estimate" not in body["solutions"][0]                  # internal figures: builder view and sign-off only
    assert fake_solutions["list"] == [(check["job"], ("analyst",), True)]
    admin = _call(mcp_url, "admin@tivor.local", "pg_solutions_list", {"job_id": check["job"]}).structured_content
    assert admin["solutions"][0]["estimate"]["cost"] == "$24,000–$36,000"


def test_solutions_list_without_part_a_says_so(mcp_url: str, check, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, PART_A, None)
    out = _call(mcp_url, check["owner"], "pg_solutions_list", {"job_id": check["job"]}).structured_content
    assert out["ready"] is False and out["solutions"] == [] and out["note"]


def test_solution_get_checks_membership(mcp_url: str, check, fake_solutions) -> None:
    out = _call(mcp_url, check["owner"], "pg_solution_get", {"solution_id": check["solution"]})
    assert not out.is_error, out
    sol = out.structured_content["solution"]
    assert sol["name"] == "Kitchen cost tracker" and "cost" not in sol["build_check"]
    assert _error(_call(mcp_url, check["owner"], "pg_solution_get",
                        {"solution_id": str(uuid.uuid4())}))["reason"] == "NOT_FOUND"
    with connect() as conn:
        stranger = _new_analyst(conn, member_of=None)
        conn.execute("""INSERT INTO settings (key, value) VALUES ('client_visibility', '"members_only"')
                        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
    try:
        assert _error(_call(mcp_url, stranger, "pg_solution_get",
                            {"solution_id": check["solution"]}))["reason"] == "NOT_MEMBER"
    finally:
        with connect() as conn:
            conn.execute("""UPDATE settings SET value = '"all_team"' WHERE key = 'client_visibility'""")


def test_the_what_if_is_worked_out_by_code(mcp_url: str, check, fake_solutions) -> None:
    out = _call(mcp_url, check["owner"], "pg_projection_preview",
                {"solution_id": check["solution"], "scenario": "expected"})
    assert not out.is_error, out
    body = out.structured_content
    gain = next(o for o in body["outputs"] if o["id"] == "gain")
    assert gain["display"] == "$39,541" and gain["tag"] == "A"
    assert body["note"].startswith("Projection, not a promise.")
    assert not any(o["id"] == "payback" for o in body["outputs"]), "payback is internal (C7 #2)"
    assert "curve" not in body
    own = _call(mcp_url, check["owner"], "pg_projection_preview",
                {"solution_id": check["solution"], "levers": {"effect": "4"}}).structured_content
    assert own["scenario"] == "own_view"
    admin = _call(mcp_url, "admin@tivor.local", "pg_projection_preview",
                  {"solution_id": check["solution"], "scenario": "expected"}).structured_content
    assert any(o["id"] == "payback" for o in admin["outputs"]) and admin["curve"]["internal"] is True


@pytest.mark.parametrize("args", [{"levers": {"effect": "6.5"}}, {"levers": {"effect": "2.25"}},
                                  {"levers": {"magic": "1"}}, {"scenario": "best"}, {}])
def test_a_what_if_outside_the_ranges_is_refused(mcp_url: str, check, fake_solutions, args) -> None:
    out = _call(mcp_url, check["owner"], "pg_projection_preview", {"solution_id": check["solution"], **args})
    assert _reason(out) == "SCHEMA"


def test_no_what_if_inside_a_design_solution_task(mcp_url: str, check, fake_solutions) -> None:
    from services.orchestrator.queue import post_task

    with connect() as conn:
        task = post_task(conn, job_id=check["job"], step_no=10, sub_step="b", kind="design_solution",
                         role_class="worker", input_slice_ids=[], prompt_id="design_solution", prompt_version="v1",
                         schema_id="solution", schema_version="v1", model_tier="judgment", priority=100,
                         efm_version=1)
    ws = _session(mcp_url, check["owner"])
    claim = _call(mcp_url, check["owner"], "pg_task_claim", {"session_id": ws, "task_id": task})
    assert not claim.is_error, claim
    try:
        out = _call(mcp_url, check["owner"], "pg_projection_preview",
                    {"solution_id": check["solution"], "scenario": "expected"})
        assert _reason(out) == "REFUSED_ROLE"
    finally:
        with connect() as conn:
            conn.execute("UPDATE leases SET ended_at = now(), end_reason = 'released_other' WHERE task_id = %s "
                         "AND ended_at IS NULL", (task,))
            conn.execute("UPDATE tasks SET status = 'cancelled' WHERE id = %s", (task,))


# --- #114 / #115 the submit tools reach part a's handlers -----------------------------------------------------------------

def _post(job: str, kind: str, schema: str) -> str:
    from services.orchestrator.queue import post_task

    with connect() as conn:
        return post_task(conn, job_id=job, step_no=10, sub_step="b", kind=kind, role_class="worker",
                         input_slice_ids=[], prompt_id=kind, prompt_version="v1", schema_id=schema,
                         schema_version="v1", model_tier="standard", priority=100, efm_version=1)


def test_submit_tools_are_registered_with_their_owner_handlers() -> None:
    from services.mcp.tools.partner_submit import SPECS

    assert SPECS["pg_submit_solution"].schemas == frozenset({"solution.v1"})
    assert SPECS["pg_submit_build_spec"].schemas == frozenset({"build_spec.v1"})
    assert SPECS["pg_submit_solution"].handler_hook == ("pg.prescribe.solutions", "handle_solution")
    assert SPECS["pg_submit_build_spec"].handler_hook == ("pg.prescribe.solutions", "handle_build_spec")


def test_a_build_spec_with_a_typed_number_is_refused_before_part_a(mcp_url: str, check, fake_solutions) -> None:
    task = _post(check["job"], "build_spec", "build_spec")
    ws = _session(mcp_url, check["owner"])
    assert not _call(mcp_url, check["owner"], "pg_task_claim", {"session_id": ws, "task_id": task}).is_error
    payload = {"solution_id": "sol-1", "problem_summary_tpl": "Customers pay 30 days late.", "scale_refs": [],
               "what_it_does_tpl": ["a", "b", "c"], "users": [{"role_tpl": "Owner", "use_tpl": "Reads it"}],
               "data_in": [], "data_out": [], "integrations": [], "hardware": [], "ai_parts": [],
               "out_of_scope_tpl": [], "builder_questions_tpl": [],
               "reuse": {"past_builds": [], "components": [], "none_found": "yes"},
               "recommendation": {}, "basis": "x", "model_self_report": "test-model", "canaries_seen": []}
    r = _call(mcp_url, check["owner"], "pg_submit_build_spec", {"task_id": task, "session_id": ws, **copy.deepcopy(payload)})
    assert _reason(r) in ("SCHEMA", "NUMERAL_SCAN")
    assert fake_solutions["submit"] == []
