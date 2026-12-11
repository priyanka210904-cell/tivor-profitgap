"""Steps 3-5's reading objects are encrypted with the client's data key (CLAUDE.md S3; pg.readings_store), checked
without a database: the job -> client lookup and the client's key are stand-ins, the storage and the cipher are
real. The same rules against Postgres: tests/api/test_readings_encrypted.py.

Before 2026-12-02 `services.orchestrator.reading.save_readings` wrote every reading as plain JSON at
`jobs/<job>/files/<file>/<name>.json`: both extractions, both inventories, the gate report, all with the client's
printed values in clear."""

from __future__ import annotations

import json
import os
import secrets
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pg import readings_store, storage
from pg.crypto import DecryptError, KeyShreddedError
from services.orchestrator import reading

CLIENT, OTHER_CLIENT = str(uuid.uuid4()), str(uuid.uuid4())


class _Conn:
    """Answers the two questions the store asks the database: a job's client, and whether a client was shredded."""

    def __init__(self, jobs: dict[str, str], shredded: set[str]):
        self.jobs, self.shredded = jobs, shredded

    def execute(self, sql, params=()):
        rows = []
        if "FROM jobs" in sql and params[0] in self.jobs:
            rows = [(self.jobs[params[0]],)]
        elif "client_key_shreds" in sql and params[0] in self.shredded:
            rows = [(datetime(2026, 12, 1, tzinfo=timezone.utc),)]
        return type("R", (), {"fetchone": lambda s: rows[0] if rows else None})()


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    jobs = {str(uuid.uuid4()): CLIENT, str(uuid.uuid4()): CLIENT, str(uuid.uuid4()): OTHER_CLIENT}
    shredded: set[str] = set()
    keys = {CLIENT: secrets.token_bytes(32), OTHER_CLIENT: secrets.token_bytes(32)}
    conn = _Conn(jobs, shredded)

    @contextmanager
    def _connection(given):
        yield given if given is not None else conn

    def _dek(c, client_id, *, create=True):
        if client_id in shredded:
            raise KeyShreddedError("shredded")
        return keys[client_id], 1

    monkeypatch.setattr(readings_store, "_connection", _connection, raising=False)
    monkeypatch.setattr(readings_store, "client_dek", _dek, raising=False)
    monkeypatch.setattr(readings_store, "_clients", {}, raising=False)
    j1, j2, j3 = jobs
    return {"jobs": (j1, j2, j3), "shredded": shredded, "root": tmp_path / "files"}


def _marker() -> str:
    return f"{secrets.randbelow(10 ** 9):09d}.{secrets.randbelow(100):02d}"


def _reading(value: str) -> dict:
    return {"status": "extracted", "records": [{"record_id": "R-001", "amount": {"printed": value, "value": value},
                                                "narration": "Sale to buyer Rāmesh"}],
            "controls": {"closing_balance": value}}


def _stored_holding(root: Path, text: str) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file() and text.encode() in p.read_bytes()]


def _new_key(job, fid, name) -> str:
    return readings_store.key(CLIENT, job, fid, name)


def test_no_printed_client_value_is_stored_in_clear(world):
    job, fid, value = world["jobs"][0], str(uuid.uuid4()), _marker()
    reading.save_readings(job, fid, extraction_a=_reading(value), gate_report={"result": "PASSED", "total": value})
    assert _stored_holding(world["root"], value) == []                     # S3: nowhere in clear
    assert _stored_holding(world["root"], "Sale to buyer") == []
    assert storage.get_bytes(_new_key(job, fid, "extraction_a"))[:8] == b"TIVORENC"


def test_load_returns_exactly_what_was_saved(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    obj = _reading(_marker())
    reading.save_readings(job, fid, extraction_a=obj, recipe_b=None)
    assert reading.load(job, fid, "extraction_a") == obj
    assert reading.load(job, fid, "recipe_b") is None
    assert reading.load(job, fid, "never_saved") is None                   # nothing stored is None, not a guess


def test_a_changed_blob_raises(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    reading.save_readings(job, fid, extraction_a=_reading(_marker()))
    path = Path(storage._path(_new_key(job, fid, "extraction_a")))
    blob = bytearray(path.read_bytes())
    blob[-5] ^= 0x01
    path.write_bytes(bytes(blob))
    with pytest.raises(DecryptError):
        reading.load(job, fid, "extraction_a")


@pytest.mark.parametrize("where", ["other_name", "other_file", "other_job"])
def test_an_object_copied_elsewhere_does_not_open(world, where):
    job, job2, _ = world["jobs"]
    fid = str(uuid.uuid4())
    reading.save_readings(job, fid, extraction_a=_reading(_marker()))
    blob = storage.get_bytes(_new_key(job, fid, "extraction_a"))
    to = {"other_name": (job, fid, "extraction_b"), "other_file": (job, str(uuid.uuid4()), "extraction_a"),
          "other_job": (job2, fid, "extraction_a")}[where]
    storage.put_bytes(_new_key(*to), blob)
    with pytest.raises(DecryptError):
        reading.load(*to)


def test_a_legacy_plain_object_still_loads(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    obj = {"result": "PASSED", "layers": {"a": "pass"}}
    storage.put_bytes(f"jobs/{job}/files/{fid}/gate_report.json", json.dumps(obj).encode())
    assert reading.load(job, fid, "gate_report") == obj


def test_a_new_save_wins_over_the_legacy_copy_and_leaves_it_in_place(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    storage.put_bytes(f"jobs/{job}/files/{fid}/gate_report.json", b'{"result": "FAILED"}')
    reading.save_readings(job, fid, gate_report={"result": "PASSED"})
    assert reading.load(job, fid, "gate_report") == {"result": "PASSED"}
    assert storage.get_bytes(f"jobs/{job}/files/{fid}/gate_report.json") == b'{"result": "FAILED"}'   # never deleted


def test_a_plain_object_under_the_client_prefix_is_refused(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    storage.put_bytes(_new_key(job, fid, "extraction_a"), json.dumps(_reading("1.00")).encode())
    with pytest.raises(DecryptError):
        reading.load(job, fid, "extraction_a")


def test_a_shredded_clients_readings_can_no_longer_be_read(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    reading.save_readings(job, fid, extraction_a=_reading(_marker()))
    storage.put_bytes(f"jobs/{job}/files/{fid}/gate_report.json", b'{"result": "PASSED"}')   # a legacy plain copy
    world["shredded"].add(CLIENT)
    with pytest.raises(KeyShreddedError):
        reading.load(job, fid, "extraction_a")
    with pytest.raises(KeyShreddedError):                                  # the legacy copy is refused too
        reading.load(job, fid, "gate_report")
    with pytest.raises(KeyShreddedError):
        reading.save_readings(job, fid, extraction_b=_reading("2.00"))


def test_a_name_that_could_leave_the_folder_is_refused(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    with pytest.raises(ValueError):
        reading.save_readings(job, fid, **{"../x": {}})
    with pytest.raises(ValueError):
        reading.load(job, fid, "../../c/x")


def test_reencrypt_legacy_copies_and_keeps_the_plain_object(world):
    job, fid = world["jobs"][0], str(uuid.uuid4())
    value = _marker()
    storage.put_bytes(f"jobs/{job}/files/{fid}/extraction_a.json", json.dumps(_reading(value)).encode())
    out = readings_store.reencrypt_legacy(_conn(world), job)
    assert out["copied"] == [f"{fid}/extraction_a"]
    assert storage.get_bytes(_new_key(job, fid, "extraction_a"))[:8] == b"TIVORENC"
    assert value.encode() in storage.get_bytes(f"jobs/{job}/files/{fid}/extraction_a.json")   # left for the owner
    assert reading.load(job, fid, "extraction_a") == _reading(value)
    assert readings_store.reencrypt_legacy(_conn(world), job)["copied"] == []                  # once only


def _conn(world):
    with readings_store._connection(None) as c:
        return c
