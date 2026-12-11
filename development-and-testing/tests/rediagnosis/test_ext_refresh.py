"""Outside sources: who may ask a source again, the engine's pass, and the owner's approval from the registry
(change request 2026-11-22 B1-B4; add-on C-10 §5, §7; actions ext.sources.list and ext.refresh, tools #172 and #174).
Each refusal is fed the case it exists to stop; every fetch goes through a recorded response, never the network."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import date
from pathlib import Path

import psycopg
import pytest
import yaml

from pg.core.errors import TivorError
from pg.ext import actions as A
from pg.ext import registry as REG
from pg.ext import store

from tests.rediagnosis.test_ext import QUARTERS, SOURCE, Opener, bls_json

REPO = Path(__file__).resolve().parents[3]
FILE_SOURCE = "rbi.dbie.manual_file"
TODAY = date(2026, 11, 27)


@pytest.fixture
def conn(database, tmp_path, monkeypatch):
    from pg.crypto.fake_kms import create_key_file
    key = tmp_path / "kms.key"
    create_key_file(key)
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(key))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("BLS_API_KEY", "test-key")
    monkeypatch.delenv("PG_ENV", raising=False)
    A._failed_at.clear()
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()
    A._failed_at.clear()


def _user(conn, roles: str = "{admin}") -> tuple[str, str]:
    email = f"ext-{uuid.uuid4().hex[:10]}@tivor.local"
    uid = conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                          VALUES (%s, %s, 'Person', %s, '{"tz":"UTC","start":"00:00","end":"23:59"}')
                          RETURNING id::text""", (f"test-{email}", email, roles)).fetchone()[0]
    return uid, email


def _approved(conn) -> str:
    store.sync_sources(conn)
    uid, _ = _user(conn)
    store.approve(conn, SOURCE, uid)
    return uid


def _reg_with(**changes) -> REG.Registry:
    reg = REG.load()
    sources = {k: dict(v) for k, v in reg.sources.items()}
    sources[SOURCE].update(changes)
    return replace(reg, sources=sources)


# ---- who may ask, and for what ----------------------------------------------------------------------------------------

def test_only_an_admin_may_ask_a_source_again(conn):
    _approved(conn)
    analyst, _ = _user(conn, "{analyst}")
    with pytest.raises(TivorError) as e:
        A.refresh_apply(conn, analyst, ["analyst"], SOURCE)
    assert e.value.reason == "REFUSED_ROLE"


def test_a_source_the_owner_has_not_approved_is_refused(conn):
    store.sync_sources(conn)
    with pytest.raises(TivorError, match="not approved"):
        A.refresh_check(conn, ["admin"], SOURCE)
    assert conn.execute("SELECT count(*) FROM ext_refresh_requests WHERE source_id = %s", (SOURCE,)).fetchone()[0] == 0


def test_a_file_only_source_and_an_unknown_id_are_refused(conn):
    store.sync_sources(conn)
    with pytest.raises(TivorError, match="uploads"):
        A.refresh_check(conn, ["admin"], FILE_SOURCE)
    with pytest.raises(TivorError):                                   # no URL, no free text: only a registered id
        A.refresh_check(conn, ["admin"], "https://example.com/data.json")


def test_asking_twice_while_one_waits_returns_the_waiting_request(conn):
    admin = _approved(conn)
    one = A.refresh_apply(conn, admin, ["admin"], SOURCE)
    two = A.refresh_apply(conn, admin, ["admin"], SOURCE)
    assert one["request_id"] == two["request_id"] and one["state"] == "waiting"
    assert conn.execute("""SELECT count(*) FROM ext_refresh_requests
                           WHERE source_id = %s AND done_at IS NULL""", (SOURCE,)).fetchone()[0] == 1


# ---- the engine's pass ------------------------------------------------------------------------------------------------

def test_the_pass_fetches_a_request_and_closes_it_with_its_outcome(conn):
    admin = _approved(conn)
    A.refresh_apply(conn, admin, ["admin"], SOURCE)
    op = Opener(bls_json(QUARTERS))
    done = A.refresh_due(conn, TODAY, opener=op)
    assert done["requests"] == 1 and done["changed"] == 1 and done["asked"] == 0    # fresh now: not asked twice
    assert all(m == "GET" for m, _ in op.urls) and len(op.urls) == 1
    outcome, fid = conn.execute("""SELECT outcome, fetch_id FROM ext_refresh_requests
                                   WHERE source_id = %s""", (SOURCE,)).fetchone()
    assert outcome == "changed" and fid is not None
    listed = {s["source_id"]: s for s in A.sources_list(conn)["sources"]}[SOURCE]
    assert listed["last_request"]["state"] == "changed" and listed["latest"]["routes"] == "one source"


def test_unchanged_bytes_store_nothing_new(conn):
    admin = _approved(conn)
    A.refresh_due(conn, TODAY, opener=Opener(bls_json(QUARTERS)))
    before = conn.execute("SELECT count(*) FROM ext_fetch WHERE source_id = %s", (SOURCE,)).fetchone()[0]
    A.refresh_apply(conn, admin, ["admin"], SOURCE)
    A.refresh_due(conn, TODAY, opener=Opener(bls_json(QUARTERS)))
    assert conn.execute("SELECT count(*) FROM ext_fetch WHERE source_id = %s", (SOURCE,)).fetchone()[0] == before
    assert conn.execute("""SELECT outcome FROM ext_refresh_requests WHERE source_id = %s
                           ORDER BY requested_at DESC LIMIT 1""", (SOURCE,)).fetchone()[0] == "unchanged"


def test_a_revision_is_a_new_fetch_and_the_old_one_stays(conn):
    _approved(conn)
    A.refresh_due(conn, TODAY, opener=Opener(bls_json(QUARTERS)))
    first = conn.execute("SELECT max(fetch_id) FROM ext_fetch WHERE source_id = %s", (SOURCE,)).fetchone()[0]
    later = date(2026, 12, 10)                                           # past the 7-day default: due again
    A.refresh_due(conn, later, opener=Opener(bls_json({**QUARTERS, "2026-09": "23.80"})))
    ids = [r[0] for r in conn.execute("SELECT fetch_id FROM ext_fetch WHERE source_id = %s ORDER BY fetch_id",
                                      (SOURCE,)).fetchall()]
    assert ids[0] == first and len(ids) == 2


def test_an_outage_is_said_kept_for_later_and_not_retried_every_pass(conn):
    admin = _approved(conn)
    A.refresh_apply(conn, admin, ["admin"], SOURCE)

    class Down:
        calls = 0

        def __call__(self, req, timeout=None):
            Down.calls += 1
            raise OSError("publisher down")

    done = A.refresh_due(conn, TODAY, opener=Down())
    assert done["failed"] >= 1
    assert conn.execute("""SELECT outcome FROM ext_refresh_requests WHERE source_id = %s""",
                        (SOURCE,)).fetchone()[0] == "failed"
    assert conn.execute("SELECT count(*) FROM ext_fetch WHERE source_id = %s", (SOURCE,)).fetchone()[0] == 0
    calls = Down.calls
    A.refresh_due(conn, TODAY, opener=Down())                            # the next pass a moment later: backs off
    assert Down.calls == calls


def test_the_refresh_interval_is_the_setting(conn):
    _approved(conn)
    A.refresh_due(conn, TODAY, opener=Opener(bls_json(QUARTERS)))
    conn.execute("""INSERT INTO settings (key, value) VALUES ('ext_refresh_days', '30')
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
    op = Opener(bls_json(QUARTERS))
    assert A.refresh_due(conn, date(2026, 12, 10), opener=op)["asked"] == 0 and not op.urls   # 13 days < 30


# ---- approval is the owner's, in the registry ---------------------------------------------------------------------------

def test_the_registry_refuses_an_approved_source_without_who_and_when():
    doc = yaml.safe_load((REPO / "build/registry-drafts/benchmarks.yaml").read_text("utf-8"))
    doc["sources"][0]["status"] = "approved"
    assert any("approved_by" in p for p in REG.check(doc))
    doc["sources"][0].update(approved_by="owner@tivor.local", approved_on="2026-12-01")
    assert not any("approved_by" in p for p in REG.check(doc))


def test_the_pass_records_the_registry_approval_of_a_known_person_only(conn):
    _, email = _user(conn)
    store.sync_sources(conn, _reg_with(status="approved", approved_by="nobody@tivor.local", approved_on="2026-12-01"))
    assert conn.execute("SELECT status FROM ext_source WHERE source_id = %s", (SOURCE,)).fetchone()[0] == "pending"
    reg = _reg_with(status="approved", approved_by=email.upper(), approved_on="2026-12-01")
    listed = {s["source_id"]: s for s in A.sources_list(conn, reg)["sources"]}[SOURCE]
    assert "account" in listed["waiting_for"] and not listed["can_refresh"]
    store.sync_sources(conn, reg)
    status, on = conn.execute("SELECT status, approved_at::date FROM ext_source WHERE source_id = %s",
                              (SOURCE,)).fetchone()
    assert status == "approved" and on == date(2026, 12, 1)


def test_no_tool_or_route_approves_a_source():
    actions = yaml.safe_load((REPO / "registry/actions.yaml").read_text("utf-8"))
    ext = [a for a in actions if a["id"].startswith("ext.")]
    assert {a["id"] for a in ext} == {"ext.sources.list", "ext.refresh", "ext.register"}
    tools = [t for a in ext for t in a["mcp"]]
    assert not [t for t in tools if "approve" in t or "url" in t]
    src = (REPO / "services/api/routes/ext.py").read_text("utf-8")
    assert "approve\")" not in src and "/approve" not in src


def test_migration_gives_the_web_and_chat_roles_no_write_on_the_store():
    sql = (REPO / "db/migrations/0039_ext_refresh_requests.sql").read_text("utf-8")
    grants = [line for line in sql.splitlines() if line.startswith("GRANT")]
    assert grants == ["GRANT SELECT, INSERT ON ext_refresh_requests TO tivor_api, tivor_mcp;",
                      "GRANT INSERT ON ext_client_reference TO tivor_api, tivor_mcp;"]    # one client's rows, under RLS
    assert not [g for g in grants if any(t in g for t in ("ext_source", "ext_fetch", "ext_obs", "UPDATE", "DELETE"))]
