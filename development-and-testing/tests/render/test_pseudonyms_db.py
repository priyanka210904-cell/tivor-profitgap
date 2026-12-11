"""Task C item 1 (2026-11-20; Task C2: step 12 makes no alias): the `pseudonyms` rows written at step 7 and read by step 12 (02 §5.4 DDL, §5.2
per-client encryption; CLAUDE.md §9.2 item 77; D-63). Needs the local Postgres (devcontainer or `make dev`).

- step 7 writes one row per party: HMAC key, a letters-only pseudonym unique in the job, the printed name encrypted
  with the client's key and bound to its row (never stored plain);
- step 12 in "ai" mode reads the pseudonym only and never decrypts a name; "client" mode decrypts and groups people
  by their category label unless the client approved names (D-63);
- the build-check name scan decrypts the names (it read the stored bytes as text before).
Synthetic names only (S6).
"""

from __future__ import annotations

import json
import re
import uuid

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from pg.db.connect import connect
from services.api import mock

NAMES = [{"party_key": "PK-0001", "normalised": "acme drums ltd", "name_as_printed": "Acme Drums Ltd"},
         {"party_key": "PK-0002", "normalised": "jane example", "name_as_printed": "Jane Example"},
         {"party_key": "PK-0003", "normalised": "sam sample", "name_as_printed": "Sam Sample"}]
LABELS = [{"party_key": "PK-0001", "category": "raw_material", "payee_kind": "not_person"},
          {"party_key": "PK-0002", "category": "raw_material", "payee_kind": "person"},
          {"party_key": "PK-0003", "category": "freight_out", "payee_kind": "unconfirmed"}]


@pytest.fixture()
def job(tmp_path):
    step7 = tmp_path / "step7"
    step7.mkdir()
    (step7 / "names.json").write_text(json.dumps(NAMES), encoding="utf-8")
    pq.write_table(pa.Table.from_pylist(LABELS), step7 / "labels.parquet")
    with connect() as conn:
        jid = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                settings_snapshot)
               VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}') RETURNING id""",
            (mock.CLIENT_ID, f"PS-{uuid.uuid4().hex[:8]}", mock.ADMIN_ID, mock.REVIEWER_ID)).fetchone()[0])
    yield {"id": jid, "dir": tmp_path}
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (jid,))


def test_step_7_writes_encrypted_letters_only_pseudonyms_once(job):
    from pg.labels import db as labels_db

    with connect() as conn:
        assert labels_db.record_pseudonyms(conn, job["id"], job["dir"] / "step7") == {"written": 3, "collisions": []}
        assert labels_db.record_pseudonyms(conn, job["id"], job["dir"] / "step7")["written"] == 0   # a later try adds none
        rows = conn.execute("SELECT pseudonym, real_name_enc FROM pseudonyms WHERE job_id = %s",
                            (job["id"],)).fetchall()
    assert len({p for p, _ in rows}) == 3
    from pg.diagnose.placeholders import pseudonym
    assert {p for p, _ in rows} == {pseudonym(n["party_key"]) for n in NAMES}         # the alias steps 9-11 print
    assert all(not re.search(r"\d", p) for p, _ in rows)
    for _p, enc in rows:
        blob = bytes(enc)
        assert all(n["name_as_printed"].encode() not in blob for n in NAMES)                # never stored plain


def test_ai_mode_never_decrypts_and_client_mode_follows_d63(job):
    from pg.labels import db as labels_db
    from pg.render import load

    with connect() as conn:
        labels_db.record_pseudonyms(conn, job["id"], job["dir"] / "step7")
        ai = load.parties(conn, job["id"], mock.CLIENT_ID, job["dir"], "ai")
        client = load.parties(conn, job["id"], mock.CLIENT_ID, job["dir"], "client")
    assert set(ai) == {"PK-0001", "PK-0002", "PK-0003"}
    assert all(v["real_name"] == "" for v in ai.values())
    assert client["PK-0001"]["real_name"] == "Acme Drums Ltd"                       # confirmed not a person
    assert client["PK-0002"]["real_name"] == "Raw material and stock purchases"     # a person: grouped (D-63)
    assert client["PK-0003"]["real_name"] == "Freight and logistics"                # unconfirmed: never named
    assert {k: v["pseudonym"] for k, v in ai.items()} == {k: v["pseudonym"] for k, v in client.items()}


def test_the_build_check_name_scan_reads_the_decrypted_names(job):
    from pg.labels import db as labels_db
    from pg.prescribe.build_check import job_names

    with connect() as conn:
        labels_db.record_pseudonyms(conn, job["id"], job["dir"] / "step7")
        names = job_names(conn, job["id"])
    assert {"Acme Drums Ltd", "Jane Example", "Sam Sample"} <= set(names)


def _colliding_keys() -> tuple[str, str]:
    from pg.diagnose.placeholders import pseudonym

    seen: dict[str, str] = {}
    for i in range(1, 5000):
        k = f"PK-{i:04d}"
        if pseudonym(k) in seen:
            return seen[pseudonym(k)], k
        seen[pseudonym(k)] = k
    raise AssertionError("no collision found")


def test_two_parties_whose_first_alias_is_the_same_each_get_their_own(job):
    """D155, owner decision 2026-11-21 option (a): the alias is made unique in the job where step 7 makes it, so both
    parties are stored under different letters-only aliases and step 12 (which reads the table) prints each."""
    import pg.render as R
    from pg.diagnose.placeholders import pseudonym
    from pg.labels import db as labels_db
    from pg.render import load
    from tests.render import render_world as rw

    a, b = _colliding_keys()
    names = NAMES + [{"party_key": a, "normalised": "alpha traders", "name_as_printed": "Alpha Traders"},
                     {"party_key": b, "normalised": "beta traders", "name_as_printed": "Beta Traders"}]
    (job["dir"] / "step7" / "names.json").write_text(json.dumps(names), encoding="utf-8")
    with connect() as conn:
        out = labels_db.record_pseudonyms(conn, job["id"], job["dir"] / "step7")
        parties = load.parties(conn, job["id"], mock.CLIENT_ID, job["dir"], "ai")
        aliases = load.alias_map(conn, job["id"], mock.CLIENT_ID, job["dir"])
    assert out == {"written": 5, "collisions": []}
    assert aliases[a] != aliases[b] and pseudonym(a) == pseudonym(b)
    assert all(not re.search(r"\d", v) for v in aliases.values())
    shown = []
    for key in (a, b):
        filled = R.fill_section(f"{{{{p:{key}}}}}", R.RenderContext(rw.job(parties=parties), "s1", "ai"))
        assert filled.problems == [], key
        shown.append(filled.text.strip())
    assert shown == [aliases[a], aliases[b]]


def test_a_party_with_no_alias_row_is_refused_by_step_12_which_makes_none(job):
    """Task C2/C3: step 12 reads the table only. A party step 7 did not store (here: its row removed) is refused when
    cited, and step 12 writes no row."""
    import pg.render as R
    from pg.labels import db as labels_db
    from pg.render import load
    from tests.render import render_world as rw

    a, b = _colliding_keys()
    names = NAMES + [{"party_key": a, "normalised": "alpha traders", "name_as_printed": "Alpha Traders"},
                     {"party_key": b, "normalised": "beta traders", "name_as_printed": "Beta Traders"}]
    (job["dir"] / "step7" / "names.json").write_text(json.dumps(names), encoding="utf-8")
    with connect() as conn:
        labels_db.record_pseudonyms(conn, job["id"], job["dir"] / "step7")
        gone = load.alias_map(conn, job["id"], mock.CLIENT_ID, job["dir"])
        conn.execute("DELETE FROM pseudonyms WHERE job_id = %s AND pseudonym = ANY(%s)", (job["id"], [gone[a], gone[b]]))
        before = conn.execute("SELECT count(*) FROM pseudonyms WHERE job_id = %s", (job["id"],)).fetchone()[0]
        parties = load.parties(conn, job["id"], mock.CLIENT_ID, job["dir"], "ai")
        after = conn.execute("SELECT count(*) FROM pseudonyms WHERE job_id = %s", (job["id"],)).fetchone()[0]
    assert before == after == 3                                                     # step 12 wrote nothing
    for key in (a, b):
        filled = R.fill_section(f"{{{{p:{key}}}}}", R.RenderContext(rw.job(parties=parties), "s1", "ai"))
        assert [p.kind for p in filled.problems] == ["unknown_id"], key          # Task C3: the resolver's kind
