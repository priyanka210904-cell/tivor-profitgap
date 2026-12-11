"""Step 4a: step 6's locked data in the database and object storage (02 §5.1, §5.4 fact_store_versions; S3).

The Indian synthetic sample (06 §3.5 G-IN) is frozen by step 6, then recorded. Expected values come from the
sample's own extraction files and the frozen folder, never from the code under test.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pg import storage
from pg.compute.inputs import latest_fact_store
from pg.core.registry import ROOT
from pg.crypto.envelope import decrypt_object, is_encrypted_object
from pg.crypto import KeyShreddedError
from pg.crypto.keys import KeyMismatchError, client_dek
from pg.db.connect import connect
from pg.freeze import db as fact_db
from pg.freeze.store import verify
from scripts import sample_steps as S
from services.orchestrator import engine
from services.orchestrator.steps78 import FreezeStep
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)

SAMPLE_IN = ROOT / "development-and-testing" / "testdata" / "sample_in"


@pytest.fixture()
def frozen(person, tmp_path, monkeypatch):                  # noqa: F811
    """The person's job, the Indian sample frozen by step 6 into its folder, storage in a temporary folder."""
    _, job_id = person
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("TIVOR_DATA_DIR", str(tmp_path / "data"))
    jd, job = S.prepare(regenerate=False, data_dir=tmp_path / "data", sample=SAMPLE_IN)
    assert S.step6(jd, job, sample=SAMPLE_IN)["status"] == "passed"
    with connect() as conn:
        code = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    jd = jd.rename(jd.parent / code)
    return job_id, latest_fact_store(jd)


def _record(job_id, store):
    with connect() as conn:
        return fact_db.record(conn, job_id, store, trace_passed=True)


def test_the_row_holds_the_version_root_and_the_count_of_every_record(frozen) -> None:
    job_id, store = frozen
    fs_id = _record(job_id, store)
    manifest = json.loads((store / "manifest.json").read_text(encoding="utf-8"))
    count = sum(len(json.loads(p.read_text(encoding="utf-8"))["records"]) for p in (SAMPLE_IN / "proved").glob("*.json"))
    with connect() as conn:
        row = fact_db.latest(conn, job_id)
        assert (row["id"], row["version"], bytes(row["merkle_root"]).hex(), row["record_count"]) == \
            (fs_id, 1, manifest["merkle_root"], count)
        assert row["trace_sample_passed"] is True
        assert row["r2_prefix"] == f"c/{row['client_id']}/j/{job_id}/facts/fs-1"          # 02 §5.1
        assert fact_db.totals(conn, row) == {f["file_id"]: f["totals"] for f in manifest["files"]}


def test_every_stored_object_is_ciphertext_with_no_client_text(frozen) -> None:
    job_id, store = frozen
    _record(job_id, store)
    with connect() as conn:
        row = fact_db.latest(conn, job_id)
        totals_enc = bytes(row["totals_enc"])
    for rel in ["manifest.json"] + [f"records/{p.name}" for p in (store / "records").glob("*.parquet")]:
        blob = storage.get_bytes(f"{row['r2_prefix']}/{rel}")
        assert is_encrypted_object(blob), rel
        for plain in (b"Kaveri Foods", b"merkle_root", b"Sai Agro"):
            assert plain not in blob, (rel, plain)
    assert b"record_count" not in totals_enc


def test_a_fresh_load_gives_back_the_same_bytes_and_verifies(frozen, tmp_path) -> None:
    job_id, store = frozen
    _record(job_id, store)
    with connect() as conn:
        out = fact_db.load(conn, job_id, tmp_path / "cache")
    assert verify(out) == []
    for f in [Path("manifest.json")] + [Path("records") / p.name for p in (store / "records").glob("*.parquet")]:
        assert (out / f).read_bytes() == (store / f).read_bytes(), f


def test_a_tampered_object_is_refused_on_load(frozen, tmp_path) -> None:
    job_id, store = frozen
    _record(job_id, store)
    with connect() as conn:
        prefix = fact_db.latest(conn, job_id)["r2_prefix"]
    key = f"{prefix}/records/F1.parquet"
    blob = bytearray(storage.get_bytes(key))
    blob[-20] ^= 0xFF
    storage.put_bytes(key, bytes(blob))
    with connect() as conn, pytest.raises(Exception):
        fact_db.load(conn, job_id, tmp_path / "cache")


def test_another_clients_key_cannot_read_it(frozen) -> None:
    job_id, store = frozen
    _record(job_id, store)
    with connect() as conn:
        row = fact_db.latest(conn, job_id)
        # Other tests leave clients whose key was wrapped by another fake-KMS key or was shredded; skip those.
        dek = None
        for (other,) in conn.execute("SELECT id::text FROM clients WHERE id <> %s", (row["client_id"],)).fetchall():
            try:
                dek, _ = client_dek(conn, other)
                break
            except (KeyMismatchError, KeyShreddedError):
                continue
        if dek is None:
            pytest.skip("no other client with a key this server can open")
    with pytest.raises(Exception):
        decrypt_object(dek, storage.get_bytes(f"{row['r2_prefix']}/manifest.json"), bind=f"{row['id']}/manifest.json")


def test_recording_again_is_the_same_row_and_other_data_under_the_version_is_refused(frozen, tmp_path) -> None:
    job_id, store = frozen
    first = _record(job_id, store)
    assert _record(job_id, store) == first
    other = tmp_path / "other"
    import shutil
    shutil.copytree(store, other)
    manifest = json.loads((other / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"] = manifest["files"][:1]                     # a different store under the same version
    from pg.freeze.store import merkle_root
    manifest["merkle_root"] = merkle_root({f["file_id"]: f["sha256"] for f in manifest["files"]})
    (other / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for p in (other / "records").glob("*.parquet"):
        if p.stem != manifest["files"][0]["file_id"]:
            p.unlink()
    with pytest.raises(fact_db.FactStoreError):
        _record(job_id, other)


@pytest.mark.skip(reason="superseded by tests/orchestrator/test_read_gate.py::test_step6_locks_what_step5_proved: since 2bca874 step 6 locks only the files step 5 proved in the database and waits for its freeze_test tester; this setup (job-level rows set to passed, no step-5 readings) cannot reach it")
def test_the_engine_records_the_locked_data_when_step_6_passes(frozen) -> None:
    job_id, _ = frozen
    with connect() as conn:
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (job_id,))
        engine.start_job(conn, job_id)
        conn.execute("""UPDATE job_steps SET status = 'passed' WHERE job_id = %s AND file_id IS NULL
                        AND sub_step IS NULL AND step_no <= 5""", (job_id,))
    stand_in = {"6": FreezeStep()}       # passes from the freeze above on disk (the real step 6 needs step 5's readings)
    for _ in range(10):
        with connect() as conn:
            if not engine.tick(conn, job_id, defs=stand_in):
                break
    with connect() as conn:
        status = conn.execute("""SELECT status::text FROM job_steps WHERE job_id = %s AND step_no = 6
                                 AND sub_step IS NULL AND file_id IS NULL""", (job_id,)).fetchone()[0]
        checks = conn.execute("""SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
                                 WHERE s.job_id = %s AND s.step_no = 6""", (job_id,)).fetchone()[0]
        assert status == "passed" and fact_db.latest(conn, job_id) is not None
    assert any(c["check_id"] == "fact_store_recorded" and c["pass"] for c in checks)
