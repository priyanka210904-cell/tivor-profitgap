"""Launch gate `stored_payloads_encrypted` (owner decision 2026-11-23; PROGRESS D4; build/reports/step12-gap-audit.md
O-5; CLAUDE.md S3): every stored AI submission, and every accepted playbook section, is encrypted at rest with its
client's key (02 §5.2), like client files (pg.crypto.files).

- `pg.crypto.sealed`: one object per key under `c/<client>/`, sealed with that client's key and bound to its key, so
  a blob moved to another key or another client does not open; a plain object under `c/` is refused; objects
  written before this (plain, under any other key) still read, as pg.crypto.files does; crypto-shred closes them.
- The submit pipeline stores every payload at `c/<client>/submissions/<sha256 of the payload>`, ciphertext only.
- Step 12's accepted sections are stored at `c/<client>/j/<job>/write/v<n>/sections/<task>.json`, ciphertext only;
  sections stored before still read from their old key.

Made-up data only (S6).
"""

from __future__ import annotations

import hashlib
import json

import pytest

from pg import storage
from pg.crypto import DecryptError, KeyShreddedError
from pg.crypto.envelope import MAGIC
from pg.crypto.keys import client_dek, shred_client
from pg.db.connect import connect
from tests.security.crypto.conftest import new_client_job

MARKER = b"Harbor Supply synthetic payload 7731"


def _body() -> bytes:
    return json.dumps({"note": MARKER.decode(), "model_self_report": "replay"}, sort_keys=True).encode()


# --- the sealed-object helper --------------------------------------------------------------------------------

def test_a_sealed_object_is_ciphertext_on_disk_and_reads_back(world) -> None:
    from pg.crypto import sealed
    client_id, job_id, _ = world
    key = sealed.client_key(client_id, "submissions", hashlib.sha256(_body()).hexdigest())
    assert key == f"c/{client_id}/submissions/{hashlib.sha256(_body()).hexdigest()}"
    with connect() as conn:
        sealed.put(conn, key, _body())
        assert sealed.get(conn, key) == _body()
    blob = storage.get_bytes(key)
    assert blob.startswith(MAGIC) and MARKER not in blob


def test_another_clients_key_cannot_open_it(world) -> None:
    from pg.crypto import sealed
    client_id, _, owner = world
    with connect() as conn:
        other, _ = new_client_job(conn, owner)
        client_dek(conn, other)                                    # the other client has a key of its own
        key = sealed.client_key(client_id, "submissions", "a" * 64)
        sealed.put(conn, key, _body())
        moved = sealed.client_key(other, "submissions", "a" * 64)
        storage.put_bytes(moved, storage.get_bytes(key))           # the same blob placed under the other client
        with pytest.raises(DecryptError):
            sealed.get(conn, moved)
        storage.put_bytes(sealed.client_key(client_id, "submissions", "b" * 64), storage.get_bytes(key))
        with pytest.raises(DecryptError):                         # bound to its key: a copy under another key fails
            sealed.get(conn, sealed.client_key(client_id, "submissions", "b" * 64))


def test_a_plain_object_under_a_client_key_is_refused_and_an_old_plain_key_still_reads(world) -> None:
    from pg.crypto import sealed
    client_id, _, _ = world
    with connect() as conn:
        key = sealed.client_key(client_id, "submissions", "c" * 64)
        storage.put_bytes(key, _body())
        with pytest.raises(DecryptError):
            sealed.get(conn, key)
        storage.put_bytes("submissions/" + "d" * 64, _body())      # written before encryption existed
        assert sealed.get(conn, "submissions/" + "d" * 64) == _body()


def test_a_sealed_object_is_refused_a_key_outside_its_client(world) -> None:
    from pg.crypto import sealed
    with connect() as conn:
        with pytest.raises(ValueError):
            sealed.put(conn, "submissions/" + "e" * 64, _body())   # never written outside c/<client>/


def test_crypto_shred_closes_every_sealed_object(world) -> None:
    from pg.crypto import sealed
    client_id, _, _ = world
    with connect() as conn:
        key = sealed.client_key(client_id, "submissions", "f" * 64)
        sealed.put(conn, key, _body())
        shred_client(conn, client_id)
    with connect() as conn:
        with pytest.raises(KeyShreddedError):
            sealed.get(conn, key)


# --- step 12's section records ----------------------------------------------------------------------------------

def test_an_accepted_section_is_stored_encrypted_under_its_client(world) -> None:
    from pg.render.submit import read_section, store_section
    client_id, job_id, _ = world
    record = {"task_id": "t-1", "section_id": "s01", "markdown_with_placeholders": MARKER.decode()}
    with connect() as conn:
        key = store_section(conn, job_id, 3, "t-1", record)
        assert key == f"c/{client_id}/j/{job_id}/write/v3/sections/t-1.json"
        assert read_section(conn, job_id, 3, "t-1") == record
        assert read_section(conn, job_id, 3, "t-missing") is None
    blob = storage.get_bytes(key)
    assert blob.startswith(MAGIC) and MARKER not in blob


def test_a_section_stored_before_encryption_still_reads(world) -> None:
    from pg.render.submit import read_section, section_key
    _, job_id, _ = world
    record = {"task_id": "t-2", "section_id": "s02"}
    storage.put_bytes(section_key(job_id, 1, "t-2"), json.dumps(record).encode())
    with connect() as conn:
        assert read_section(conn, job_id, 1, "t-2") == record


def test_the_code_says_stored_submissions_are_encrypted() -> None:
    from services.mcp import submit
    assert submit.STORED_PAYLOADS_ENCRYPTED is True
