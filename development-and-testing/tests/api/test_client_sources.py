"""clients.sources on the web (PUT /api/clients/{id}/sources; 02 §19.5, 05 §6.7.3) and sources on clients.create:
what step 0's checklist is built from (04 step 0). Without them a client added on the web has no sources and step 0
waits "blocked" for ever. The rule is shared with chat's pg_client_update (clients.plan_sources)."""

from __future__ import annotations

import uuid

from pg.checklist.build import checklist_rows
from pg.db.connect import connect
from tests.api.conftest import audit_rows, make_client, sql

BANK = {"kind": "bank", "system": "bank", "label": "Current account ending 0001"}
TALLY = {"kind": "accounting", "system": "tally", "label": "Tally books"}


def _client(world) -> str:
    with connect() as conn:
        return make_client(conn, world.admin.id, synthetic=True, tag=uuid.uuid4().hex[:6])


def _rows(cid: str) -> list[tuple]:
    return sql("""SELECT id::text, kind, system, retired_at IS NOT NULL FROM client_sources
                  WHERE client_id = %s ORDER BY added_at, id""", (cid,))


def test_an_analyst_adds_sources_and_the_client_page_lists_them(api, world):
    cid = _client(world)
    r = api.as_(world.owner).put(f"/api/clients/{cid}/sources", {"sources": [BANK, TALLY]})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == 2 and r.json()["retired"] == 0
    got = api.get(f"/api/clients/{cid}").json()["sources"]
    assert [(s["kind"], s["system"], s["label"]) for s in got] == [
        ("bank", "bank", BANK["label"]), ("accounting", "tally", TALLY["label"])]
    assert any(row[0] == "ok" and row[3] == cid for row in audit_rows(world.owner.id, "clients.sources"))


def test_the_list_is_the_full_list_a_left_out_source_is_retired_never_deleted(api, world):
    cid = _client(world)
    first = api.as_(world.owner).put(f"/api/clients/{cid}/sources", {"sources": [BANK, TALLY]}).json()["sources"]
    bank_id = next(s["id"] for s in first if s["kind"] == "bank")
    card = {"kind": "card", "system": "card"}
    r = api.put(f"/api/clients/{cid}/sources", {"sources": [{"id": bank_id}, card]})
    assert r.status_code == 200, r.text
    assert (r.json()["added"], r.json()["retired"]) == (1, 1)
    rows = _rows(cid)
    assert len(rows) == 3                                       # nothing deleted
    assert [(k, retired) for _, k, _, retired in rows] == [("bank", False), ("accounting", True), ("card", False)]
    assert [s["kind"] for s in r.json()["sources"]] == ["bank", "card"]


def test_an_id_from_another_client_is_refused_and_nothing_changes(api, world):
    cid, other = _client(world), _client(world)
    theirs = api.as_(world.owner).put(f"/api/clients/{other}/sources", {"sources": [BANK]}).json()["sources"][0]["id"]
    api.put(f"/api/clients/{cid}/sources", {"sources": [TALLY]})
    before = _rows(cid)
    r = api.put(f"/api/clients/{cid}/sources", {"sources": [{"id": theirs}]})
    assert r.status_code == 422 and r.json()["error"]["reason"] == "SCHEMA", r.text
    assert _rows(cid) == before


def test_a_bad_system_name_is_refused(api, world):
    cid = _client(world)
    r = api.as_(world.owner).put(f"/api/clients/{cid}/sources", {"sources": [{"kind": "bank", "system": "HDFC Bank!"}]})
    assert r.status_code == 422, r.text
    assert _rows(cid) == []


def test_reviewers_cannot_change_sources(api, world):
    cid = _client(world)
    r = api.as_(world.reviewer).put(f"/api/clients/{cid}/sources", {"sources": [BANK]})
    assert r.status_code in (403, 404), r.text               # refused by role, or the client is not theirs to see
    assert _rows(cid) == []


def test_a_client_added_on_the_web_with_sources_gets_a_checklist_line_per_source(api, world):
    """The web form now sends sources with clients.create; step 0 builds one line each, two versions named (P0-1)."""
    r = api.as_(world.owner).post("/api/clients", {
        "name": f"Sample Mills {uuid.uuid4().hex[:6]} (synthetic test)", "country": "IN", "industry_group": "textiles",
        "sources": [BANK, dict(BANK, label="Savings account ending 0002"), TALLY]})
    assert r.status_code == 201, r.text
    cid = r.json()["client"]["id"]
    srcs = api.get(f"/api/clients/{cid}").json()["sources"]
    rows = checklist_rows([{"id": s["id"], "kind": s["kind"], "system": s["system"]} for s in srcs])
    assert len(rows) == 3 and all(x["two_versions"] for x in rows)
