"""Prescribe P3-b: the step-10b web actions (02 §19.5 rows solutions.list, solutions.get, projection.preview,
buildChecks.list, buildChecks.get, buildCheck.answer, buildCheck.remind, opportunities.list, opportunity.update;
10-TIVOR-SOLUTIONS §9.4; CLAUDE.md §0 items 4-6, §9.2 items 121, 127).

Every route runs as the signed-in person under row-level security (a builder sees build checks and the board, never
clients, jobs or solutions), audits under the registry's event name, sends every number as a string (N3) and only
plain words (U2). Writes need an Idempotency-Key. Part a's pg.prescribe.solutions is faked here (sys.modules); the
build check itself is real. Synthetic data only.
"""

from __future__ import annotations

import json
import sys
import types
import uuid

import pytest

from pg.db.connect import connect
from tests.api.conftest import assert_numbers_are_strings, audit_rows, sql
from tests.prescribe.test_build_check import part_a_projection  # noqa: F401  (autouse: part a's real apply)
from tests.prescribe.test_build_check import NOT_NOW, YES, make_check
from tests.prescribe.test_projection import KITCHEN_BASELINE, KITCHEN_BUILD, KITCHEN_FACTS
from tests.ui.test_ui_static import banned_words, find_banned

PART_A = "pg.prescribe.solutions"
BANNED = banned_words()

ROUTES = {
    ("GET", "/api/jobs/{job_id}/solutions"), ("GET", "/api/solutions/{solution_id}"),
    ("GET", "/api/solutions/{solution_id}/projection"), ("GET", "/api/build-checks"),
    ("GET", "/api/build-checks/{build_check_id}"), ("POST", "/api/build-checks/{build_check_id}/answer"),
    ("POST", "/api/build-checks/{build_check_id}/remind"), ("GET", "/api/opportunities"),
    ("POST", "/api/opportunities/{opportunity_id}/stage"),
}


@pytest.fixture()
def fake_solutions(monkeypatch):
    seen: dict = {"list": [], "get": []}
    mod = types.ModuleType(PART_A)

    def list_solutions(conn, job_id, *, viewer_roles, include_unconfirmed):
        seen["list"].append((job_id, tuple(viewer_roles), include_unconfirmed))
        return [{"solution_id": "s-1", "name": "Kitchen cost tracker", "status": "waiting_build_check",
                 "status_text": "Waiting for Tivor engineering", "kinds": ["software"], "client_visible": False,
                 "left_out_reason": None, "ordinal": 1,
                 "estimate": {"cost": "$24,000–$36,000", "internal": True}}]

    def get_solution(conn, solution_id, *, viewer_roles):
        from pg.prescribe import projection as pj
        seen["get"].append((solution_id, tuple(viewer_roles)))
        return {"solution_id": solution_id, "name": "Kitchen cost tracker", "status": "confirmed",
                "projection": {"spec": pj.prepare("kitchen_cost_tracker", baseline=KITCHEN_BASELINE,
                                                  builder_estimate=KITCHEN_BUILD, facts=KITCHEN_FACTS,
                                                  country="US", currency="USD")},
                "build_check": {"status": "answered", "cost": {"display": "$24,000–$36,000", "internal": True}}}

    mod.list_solutions, mod.get_solution = list_solutions, get_solution
    monkeypatch.setitem(sys.modules, PART_A, mod)
    return seen


@pytest.fixture()
def check(world):
    sql("""INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
        (world.synthetic_client, world.owner.id, world.admin.id), fetch=False)
    with connect() as conn:
        ids = make_check(conn, owner_id=world.owner.id, client_id=world.synthetic_client)
        ids["client_name"] = conn.execute("SELECT name FROM clients WHERE id = %s", (world.synthetic_client,)).fetchone()[0]
    yield ids
    sql("UPDATE build_checks SET status = 'cancelled' WHERE id = %s AND status = 'waiting'", (ids["check"],), fetch=False)
    sql("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (ids["job"],), fetch=False)


def _texts(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _texts(v)
    elif isinstance(node, list):
        for v in node:
            yield from _texts(v)


def _plain(body) -> None:
    """Plain words in every sentence the API sends to a screen (U2)."""
    sentences = [s for s in _texts(body) if " " in s]
    assert find_banned("\n".join(sentences), BANNED) == []


def test_the_routes_are_registered(api) -> None:
    from services.api.main import app

    found = set()

    def walk(items):
        for r in items:
            if hasattr(r, "original_router"):
                walk(r.original_router.routes)
            else:
                for m in getattr(r, "methods", None) or ():
                    found.add((m, r.path))

    walk(app.routes)
    assert ROUTES <= found


# --- buildChecks.list / buildChecks.get ------------------------------------------------------------------------------

def test_the_builder_reads_the_queue_and_card_without_client_names(api, world, check) -> None:
    r = api.as_(world.builder).get("/api/build-checks?filter=waiting&page=1&page_size=200")
    assert r.status_code == 200, r.text
    body = r.json()
    assert {"checks", "nextCheckAt", "message", "counts"} <= set(body)
    assert any(c["buildCheckId"] == check["check"] for c in body["checks"])
    card = api.get(f"/api/build-checks/{check['check']}")
    assert card.status_code == 200, card.text
    c = card.json()
    assert c["name"] == "Collections assistant" and c["suggestedBuildTime"]["text"].startswith("Suggested: ")
    assert c["clientCode"] == check["client_code"]
    for payload in (body, c):
        assert check["client_name"].lower() not in json.dumps(payload).lower()
        assert_numbers_are_strings(payload)
        _plain(payload)
    assert audit_rows(world.builder.id, "build_check.view")[-1][0] == "ok"
    assert audit_rows(world.builder.id, "build_check.list_view")[-1][0] == "ok"


def test_the_card_is_refused_to_an_analyst(api, world, check) -> None:
    r = api.as_(world.owner).get(f"/api/build-checks/{check['check']}")
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    assert audit_rows(world.owner.id, "build_check.view")[-1][0] == "refused"
    r = api.as_(world.owner).get("/api/build-checks")
    assert r.status_code == 403


def test_a_card_that_names_the_client_is_refused_even_to_a_builder(api, world) -> None:
    from tests.prescribe.test_build_check import spec_json

    with connect() as conn:
        name = conn.execute("SELECT name FROM clients WHERE id = %s", (world.synthetic_client,)).fetchone()[0]
        ids = make_check(conn, owner_id=world.owner.id, client_id=world.synthetic_client,
                         spec=spec_json(problem_summary=f"{name} has customers who pay late."))
    r = api.as_(world.builder).get(f"/api/build-checks/{ids['check']}")
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_PREFLIGHT"
    assert name.lower() not in r.text.lower()


def test_an_unknown_filter_is_refused(api, world) -> None:
    r = api.as_(world.builder).get("/api/build-checks?filter=partner")
    assert r.status_code == 422


# --- buildCheck.answer -------------------------------------------------------------------------------------------------

def test_the_builder_answers_yes(api, world, check) -> None:
    r = api.as_(world.builder).post(f"/api/build-checks/{check['check']}/answer", YES)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["buildCheck"]["status"] == "answered" and body["buildCheck"]["answer"] == "yes"
    assert body["buildCheck"]["followed"] is True and body["solution"]["status"] == "confirmed"
    assert_numbers_are_strings(body)
    sol = sql("SELECT status, client_visible FROM solutions WHERE id = %s", (check["solution"],))[0]
    opp = sql("SELECT stage FROM opportunities WHERE build_check_id = %s", (check["check"],))[0]
    assert sol == ("confirmed", True) and opp == ("proposed",)
    rows = audit_rows(world.builder.id, "build_check.answer")
    assert rows[-1][0] == "ok" and rows[-1][2] == check["job"]
    assert sum(1 for x in rows if x[2] == check["job"]) == 1            # one audit row per answer


def test_not_now_needs_its_reason_and_hides_the_solution(api, world, check) -> None:
    r = api.as_(world.builder).post(f"/api/build-checks/{check['check']}/answer", {"answer": "not_now"})
    assert r.status_code == 422 and r.json()["error"]["reason"] == "SCHEMA"
    r = api.post(f"/api/build-checks/{check['check']}/answer", NOT_NOW)
    assert r.status_code == 200, r.text
    assert sql("SELECT status, client_visible, left_out_reason FROM solutions WHERE id = %s",
               (check["solution"],))[0] == ("not_now", False, "not_now")


@pytest.mark.parametrize("body", [
    {**YES, "partner_note": "A partner would supply the scale."},
    {**YES, "weeks_low": "9", "weeks_high": "8"},
    {"answer": "partner", "reason": "A partner would build it."},
    {**YES, "cost_high": "2000000"},
])
def test_bad_answers_are_refused(api, world, check, body) -> None:
    r = api.as_(world.builder).post(f"/api/build-checks/{check['check']}/answer", body)
    assert r.status_code == 422, r.text
    assert sql("SELECT status FROM build_checks WHERE id = %s", (check["check"],))[0] == ("waiting",)


def test_analysts_and_reviewers_cannot_answer(api, world, check) -> None:
    for person in (world.owner, world.reviewer):
        r = api.as_(person).post(f"/api/build-checks/{check['check']}/answer", YES)
        assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE", r.text
    assert audit_rows(world.reviewer.id, "build_check.answer")[-1][0] == "refused"


def test_an_admin_may_answer_as_builder(api, world, check) -> None:
    r = api.as_(world.admin).post(f"/api/build-checks/{check['check']}/answer", YES)
    assert r.status_code == 200, r.text


def test_the_same_click_twice_is_one_answer(api, world, check) -> None:
    key = str(uuid.uuid4())
    a = api.as_(world.builder).post(f"/api/build-checks/{check['check']}/answer", YES, key=key)
    b = api.post(f"/api/build-checks/{check['check']}/answer", YES, key=key)
    assert a.status_code == b.status_code == 200 and b.headers.get("Idempotent-Replay") == "true"


def test_a_builder_only_person_cannot_approve_a_sign_off(api, world, check) -> None:
    r = api.as_(world.builder).post(f"/api/jobs/{check['job']}/signoff/approve",
                                    {"password": "x", "code": "123456", "ticked": True, "efm_sha256": "x",
                                     "look_list_sha256": "x"})
    assert r.status_code in (403, 404), r.text


# --- buildCheck.remind ----------------------------------------------------------------------------------------------

def test_the_job_owner_reminds_once_in_four_hours(api, world, check) -> None:
    r = api.as_(world.owner).post(f"/api/build-checks/{check['check']}/remind", {})
    assert r.status_code == 200, r.text
    assert r.json()["reminded"] is True
    assert_numbers_are_strings(r.json())
    again = api.as_(world.admin).post(f"/api/build-checks/{check['check']}/remind", {})
    assert again.status_code == 429 and again.json()["error"]["reason"] == "RATE_LIMITED"
    assert audit_rows(world.owner.id, "build_check.remind")[-1][0] == "ok"


def test_a_builder_or_another_analyst_cannot_remind(api, world, check) -> None:
    for person in (world.builder, world.analyst2):
        r = api.as_(person).post(f"/api/build-checks/{check['check']}/remind", {})
        assert r.status_code in (403, 404), r.text


# --- opportunities.list / opportunity.update -------------------------------------------------------------------------

@pytest.fixture()
def opp(api, world, check):
    r = api.as_(world.builder).post(f"/api/build-checks/{check['check']}/answer", YES)
    assert r.status_code == 200, r.text
    return check | {"opp": sql("SELECT id::text FROM opportunities WHERE build_check_id = %s", (check["check"],))[0][0]}


def test_the_board_shows_names_to_admins_and_codes_to_builders(api, world, opp) -> None:
    b = api.as_(world.builder).get("/api/opportunities?stage=proposed&page_size=500")
    assert b.status_code == 200, b.text
    mine = [o for o in b.json()["opportunities"] if o["opportunityId"] == opp["opp"]]
    assert mine and "clientName" not in mine[0] and mine[0]["clientCode"] == opp["client_code"]
    assert opp["client_name"].lower() not in b.text.lower()
    assert b.json()["quoteRequestTo"] == "info@tivor.us"
    a = api.as_(world.admin).get("/api/opportunities?page_size=500").json()
    mine = [o for o in a["opportunities"] if o["opportunityId"] == opp["opp"]]
    assert mine[0]["clientName"] == opp["client_name"]
    assert mine[0]["projected"]["note"] == "Projection, not a promise"
    for payload in (b.json(), a):
        assert_numbers_are_strings(payload)
        _plain(payload)
    assert audit_rows(world.builder.id, "opportunity.list_view")[-1][0] == "ok"


def test_the_board_is_refused_to_an_analyst(api, world) -> None:
    r = api.as_(world.owner).get("/api/opportunities")
    assert r.status_code == 403


def test_a_stage_move_needs_a_note(api, world, opp) -> None:
    r = api.as_(world.builder).post(f"/api/opportunities/{opp['opp']}/stage", {"stage": "building", "note": ""})
    assert r.status_code == 422
    r = api.post(f"/api/opportunities/{opp['opp']}/stage", {"stage": "won", "note": "They signed today"})
    assert r.status_code == 422
    r = api.post(f"/api/opportunities/{opp['opp']}/stage", {"stage": "building", "note": "Kick-off booked for Monday"})
    assert r.status_code == 200, r.text
    assert r.json()["opportunity"]["stage"] == "building"
    assert sql("SELECT stage FROM opportunities WHERE id = %s", (opp["opp"],))[0] == ("building",)
    assert audit_rows(world.builder.id, "opportunity.update")[-1][0] == "ok"


# --- solutions.list / solutions.get / projection.preview ----------------------------------------------------------------

def test_solutions_list_for_the_team(api, world, check, fake_solutions) -> None:
    r = api.as_(world.owner).get(f"/api/jobs/{check['job']}/solutions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ready"] is True and body["solutions"][0]["name"] == "Kitchen cost tracker"
    assert "estimate" not in body["solutions"][0]
    assert_numbers_are_strings(body)
    _plain(body)
    assert audit_rows(world.owner.id, "solution.list_view")[-1][0] == "ok"


def test_a_builder_never_reads_solutions(api, world, check, fake_solutions) -> None:
    r = api.as_(world.builder).get(f"/api/jobs/{check['job']}/solutions")
    assert r.status_code in (403, 404)
    r = api.get(f"/api/solutions/{check['solution']}")
    assert r.status_code in (403, 404)
    assert fake_solutions["list"] == [] and fake_solutions["get"] == []


def test_one_solution_and_its_what_if(api, world, check, fake_solutions) -> None:
    r = api.as_(world.owner).get(f"/api/solutions/{check['solution']}")
    assert r.status_code == 200, r.text
    assert "cost" not in r.json()["solution"]["buildCheck"]
    p = api.get(f"/api/solutions/{check['solution']}/projection?scenario=expected")
    assert p.status_code == 200, p.text
    body = p.json()
    assert next(o for o in body["outputs"] if o["id"] == "gain")["display"] == "$39,541"
    assert not any(o["id"] == "payback" for o in body["outputs"]) and "curve" not in body
    assert body["note"].startswith("Projection, not a promise.")
    own = api.get(f"/api/solutions/{check['solution']}/projection?l.effect=4")
    assert own.status_code == 200 and own.json()["scenario"] == "own_view"
    bad = api.get(f"/api/solutions/{check['solution']}/projection?l.effect=6.5")
    assert bad.status_code == 422 and bad.json()["error"]["reason"] == "SCHEMA"
    assert audit_rows(world.owner.id, "projection.preview")[-1][0] == "refused"
    admin = api.as_(world.admin).get(f"/api/solutions/{check['solution']}/projection?scenario=expected").json()
    assert any(o["id"] == "payback" for o in admin["outputs"])
