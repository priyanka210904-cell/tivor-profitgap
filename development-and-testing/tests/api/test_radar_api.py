"""Prescribe P2-b: GET radar.list (02 §19.5 `GET /api/jobs/{job_id}/radar`, audit `radar.view`; 11-PROACTIVE §10.4
`?include=shown|all`; 05 §5.5 RadarRow, §6.4.9 card 3 "Also worth your attention").

Plain words only (U2, 05 §3.2: "radar" itself is a banned word on screens), every number a string (N3), audited
(S4), members of the client only (S3). Shown items for everyone; proposed ones too for the job owner and admins.

Part a builds `pg.prescribe.radar.list_items` in parallel, so these tests put a fake module in its place.
"""

from __future__ import annotations

import copy
import sys
import types
import uuid

import pytest

from tests.api.conftest import assert_numbers_are_strings, audit_rows, set_setting, sql
from tests.ui.test_ui_static import banned_words, find_banned

SHOWN = {"id": "ri-shown", "status": "shown", "rank": 1, "headline": "Your largest customer brings in 41% of sales.",
         "figure": {"display": "41%", "tag": "D"}, "why": "Losing Customer AF would take a large part of the money.",
         "proof": [{"label": "Share of sales from the largest customer", "printed": "41%",
                    "source": "Sales sheet, cell G50", "evidence_ordinal": 1}],
         "next_step": "Agree a written contract with Customer AF for the coming year.", "owner_role": "the owner",
         "is_forecast": False, "assumptions": [], "strength": "moderate"}
PROPOSED = SHOWN | {"id": "ri-proposed", "status": "proposed", "rank": 2}
PATH = "/api/jobs/{}/radar"


@pytest.fixture()
def fake_radar(monkeypatch):
    seen: list = []
    mod = types.ModuleType("pg.prescribe.radar")

    def list_items(conn, job_id, *, include_proposed):
        seen.append((job_id, include_proposed))
        return [copy.deepcopy(SHOWN)] + ([copy.deepcopy(PROPOSED)] if include_proposed else [])

    mod.list_items = list_items
    monkeypatch.setitem(sys.modules, "pg.prescribe.radar", mod)
    return seen


@pytest.fixture()
def job(world) -> str:
    jid = str(uuid.uuid4())
    sql("""INSERT INTO jobs (id, client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot)
           VALUES (%s, %s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}')""",
        (jid, world.synthetic_client, f"R-{uuid.uuid4().hex[:8]}", world.owner.id, world.reviewer.id), fetch=False)
    sql("""INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING""",
        (world.synthetic_client, world.owner.id, world.admin.id), fetch=False)
    yield jid
    sql("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (jid,), fetch=False)


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def test_the_route_is_registered(api) -> None:
    from services.api.main import app

    found = set()

    def walk(items):
        for r in items:
            if hasattr(r, "original_router"):            # newer FastAPI wraps included routers
                walk(r.original_router.routes)
            elif "GET" in (getattr(r, "methods", None) or ()):
                found.add(r.path)

    walk(app.routes)
    assert "/api/jobs/{job_id}/radar" in found


def test_the_job_owner_sees_shown_and_proposed_items_in_plain_words(api, world, job, fake_radar) -> None:
    r = api.as_(world.owner).get(PATH.format(job))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["jobId"] == job and body["include"] == "all" and body["ready"] is True
    assert [i["status"] for i in body["items"]] == ["shown", "proposed"]
    item = body["items"][0]
    for key in ("id", "headline", "why", "proof", "next", "who", "isForecast", "statusText", "figure"):
        assert key in item, key
    assert item["next"] == SHOWN["next_step"] and item["proof"][0]["evidenceOrdinal"] == "1"
    assert fake_radar == [(job, True)]
    assert_numbers_are_strings(body)
    assert find_banned("\n".join(_strings(body)), banned_words()) == []


def test_another_member_sees_shown_items_only(api, world, job, fake_radar) -> None:
    body = api.as_(world.analyst2).get(PATH.format(job)).json()
    assert body["include"] == "shown" and [i["status"] for i in body["items"]] == ["shown"]
    assert fake_radar == [(job, False)]


def test_an_admin_may_ask_for_all(api, world, job, fake_radar) -> None:
    body = api.as_(world.admin).get(PATH.format(job) + "?include=all").json()
    assert body["include"] == "all" and fake_radar == [(job, True)]


def test_shown_only_can_be_asked_for_by_the_owner(api, world, job, fake_radar) -> None:
    body = api.as_(world.owner).get(PATH.format(job) + "?include=shown").json()
    assert body["include"] == "shown" and fake_radar == [(job, False)]


def test_all_is_refused_for_someone_who_is_not_the_owner_or_an_admin(api, world, job, fake_radar) -> None:
    r = api.as_(world.analyst2).get(PATH.format(job) + "?include=all")
    assert r.status_code == 403, r.text
    err = r.json()["error"]
    assert err["reason"] == "REFUSED_ROLE" and find_banned(err["message"] + " " + err["fix"], banned_words()) == []
    assert fake_radar == []
    assert ("refused", "REFUSED_ROLE") in [(o, rs) for o, rs, *_ in audit_rows(world.analyst2.id, "radar.view")]


def test_an_unknown_include_value_is_refused(api, world, job, fake_radar) -> None:
    assert api.as_(world.owner).get(PATH.format(job) + "?include=everything").status_code == 422


def test_every_read_is_audited(api, world, job, fake_radar) -> None:
    before = len(audit_rows(world.owner.id, "radar.view"))
    api.as_(world.owner).get(PATH.format(job))
    rows = audit_rows(world.owner.id, "radar.view")
    assert len(rows) == before + 1
    outcome, _, job_id, client_id, _ = rows[-1]
    assert (outcome, job_id, client_id) == ("ok", job, world.synthetic_client)


def test_a_non_member_is_refused(api, world, job, fake_radar, keep_settings) -> None:
    set_setting("client_visibility", "members_only")
    sql("DELETE FROM client_members WHERE client_id = %s AND user_id = %s", (world.synthetic_client, world.analyst2.id),
        fetch=False)
    r = api.as_(world.analyst2).get(PATH.format(job))
    assert r.status_code == 404, r.text
    assert r.json()["error"]["reason"] == "NOT_FOUND"
    assert fake_radar == []
    assert audit_rows(world.analyst2.id, "radar.view")[-1][0] == "refused"


def test_an_unknown_job_is_not_found(api, world, fake_radar) -> None:
    assert api.as_(world.owner).get(PATH.format(uuid.uuid4())).status_code == 404


def test_before_the_owner_module_exists_the_answer_is_honest(api, world, job, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "pg.prescribe.radar", None)
    body = api.as_(world.owner).get(PATH.format(job)).json()
    assert body["ready"] is False and body["items"] == []
    assert body["note"] and find_banned(body["note"], banned_words()) == []
