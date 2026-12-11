"""Steps 3-5's reading objects at rest (services.orchestrator.reading.save_readings / load; pg.readings_store),
against Postgres with the real client keys: encrypted with the client's data key (CLAUDE.md S3), bound to job, file
and name, legacy plain objects of older jobs still read, a plain object under `c/…` refused, nothing readable after
crypto-shred. Without a database: tests/orchestrator/test_readings_encrypted_unit.py.

Before 2026-12-02 every reading was written as plain JSON at `jobs/<job>/files/<file>/<name>.json`."""

from __future__ import annotations

import json
import secrets
import uuid
from pathlib import Path

import pytest

from pg import readings_store, storage
from pg.crypto import DecryptError, KeyShreddedError
from pg.crypto.files import shred_client, store_file
from pg.db.connect import connect
from services.orchestrator.reading import load, save_readings
from tests.api.conftest import make_client, new_job

CSV = b"Date,Narration,Amount\n01/04/2024,Opening,100.00\n02/04/2024,Sale to buyer,4210.50\n"


def _job_file(api, world, **over) -> tuple[str, str, str]:
    job = new_job(api, world, **over)["id"]
    with connect() as conn:
        fid = store_file(conn, job, "bank.csv", CSV + f"# {uuid.uuid4().hex}\n".encode(), "web", world.owner.id)
        client = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job,)).fetchone()[0]
    return job, fid, client


def _reading(value: str) -> dict:
    return {"status": "extracted", "controls": {"closing_balance": value},
            "records": [{"record_id": "R-001", "amount": {"printed": value}, "narration": "Sale to buyer"}]}


def _marker() -> str:
    return f"{secrets.randbelow(10 ** 9):09d}.{secrets.randbelow(100):02d}"


def test_no_printed_client_value_is_stored_in_clear(api, world):
    job, fid, client = _job_file(api, world)
    value = _marker()
    save_readings(job, fid, extraction_a=_reading(value), gate_report={"result": "PASSED", "total": value})
    for name in ("extraction_a", "gate_report"):
        blob = storage.get_bytes(f"c/{client}/j/{job}/readings/{fid}/{name}.json")
        assert blob[:8] == b"TIVORENC" and value.encode() not in blob and b"Sale to buyer" not in blob
    with pytest.raises(FileNotFoundError):                         # nothing written at the old plain place
        storage.get_bytes(f"jobs/{job}/files/{fid}/extraction_a.json")


def test_load_returns_exactly_what_was_saved(api, world):
    job, fid, _ = _job_file(api, world)
    obj = _reading(_marker())
    save_readings(job, fid, extraction_a=obj)
    assert load(job, fid, "extraction_a") == obj
    assert load(job, fid, "extraction_b") is None


def test_a_changed_blob_raises(api, world):
    job, fid, client = _job_file(api, world)
    save_readings(job, fid, extraction_a=_reading(_marker()))
    path = Path(storage._path(f"c/{client}/j/{job}/readings/{fid}/extraction_a.json"))
    blob = bytearray(path.read_bytes())
    blob[-5] ^= 0x01
    path.write_bytes(bytes(blob))
    with pytest.raises(DecryptError):
        load(job, fid, "extraction_a")


@pytest.mark.parametrize("where", ["other_name", "other_file", "other_job"])
def test_an_object_copied_elsewhere_does_not_open(api, world, where):
    job, fid, client = _job_file(api, world)
    job2 = new_job(api, world)["id"]                               # the same client
    save_readings(job, fid, extraction_a=_reading(_marker()))
    blob = storage.get_bytes(f"c/{client}/j/{job}/readings/{fid}/extraction_a.json")
    to = {"other_name": (job, fid, "extraction_b"), "other_file": (job, str(uuid.uuid4()), "extraction_a"),
          "other_job": (job2, fid, "extraction_a")}[where]
    storage.put_bytes(f"c/{client}/j/{to[0]}/readings/{to[1]}/{to[2]}.json", blob)
    with pytest.raises(DecryptError):
        load(*to)


def test_a_legacy_plain_object_still_loads(api, world):
    job, fid, _ = _job_file(api, world)
    obj = {"result": "PASSED", "layers": {"a": "pass", "b": "pass", "c": "n/a_single_format", "d": "pass"}}
    storage.put_bytes(f"jobs/{job}/files/{fid}/gate_report.json", json.dumps(obj).encode())
    assert load(job, fid, "gate_report") == obj


def test_a_plain_object_under_the_client_prefix_is_refused(api, world):
    job, fid, client = _job_file(api, world)
    storage.put_bytes(f"c/{client}/j/{job}/readings/{fid}/extraction_a.json", json.dumps(_reading("1.00")).encode())
    with pytest.raises(DecryptError):
        load(job, fid, "extraction_a")


def test_reencrypt_legacy_writes_an_encrypted_copy_and_keeps_the_plain_one(api, world):
    job, fid, client = _job_file(api, world)
    value = _marker()
    storage.put_bytes(f"jobs/{job}/files/{fid}/extraction_a.json", json.dumps(_reading(value)).encode())
    with connect() as conn:
        out = readings_store.reencrypt_legacy(conn, job)
    assert out["copied"] == [f"{fid}/extraction_a"]
    assert value.encode() not in storage.get_bytes(f"c/{client}/j/{job}/readings/{fid}/extraction_a.json")
    assert value.encode() in storage.get_bytes(f"jobs/{job}/files/{fid}/extraction_a.json")     # the owner decides
    assert load(job, fid, "extraction_a") == _reading(value)


def test_a_shredded_clients_readings_can_no_longer_be_read(api, world):
    with connect() as conn:                     # a client of its own: `world` is shared by the whole session
        own = make_client(conn, world.admin.id, synthetic=True, tag=uuid.uuid4().hex[:8])
    job, fid, client = _job_file(api, world, client_id=own)
    save_readings(job, fid, extraction_a=_reading(_marker()))
    storage.put_bytes(f"jobs/{job}/files/{fid}/gate_report.json", b'{"result": "PASSED"}')     # a legacy plain copy
    with connect() as conn:
        shred_client(conn, client)
    with pytest.raises(KeyShreddedError):
        load(job, fid, "extraction_a")
    with pytest.raises(KeyShreddedError):
        load(job, fid, "gate_report")
    with pytest.raises(KeyShreddedError):
        save_readings(job, fid, extraction_b=_reading("2.00"))
