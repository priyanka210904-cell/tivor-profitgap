"""AT-2.3 (ciphertext at rest, per-client key, crypto-shred) and AT-2.10 (every type accepted; scans stored, not
read) against the filesystem store and the fake KMS (02 §5.2, §6, §16.5; CLAUDE.md S1, S3, items 32, 103, 105)."""

from __future__ import annotations

import hashlib
import json

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import load_der_public_key

from pg import storage
from pg.core.env import MissingSettingError
from pg.core.errors import TivorError
from pg.crypto import CryptoError, DecryptError, KeyDisabledError, KeyShreddedError, get_kms
from pg.crypto.envelope import MAGIC, decrypt_object, encrypt_object
from pg.crypto.fake_kms import FakeKms, create_key_file
from pg.crypto.files import ACCEPTED_EXTENSIONS, SCAN_NOTE, file_name, read_file, shred_client, store_file
from pg.crypto.keys import client_dek, drop_cache
from pg.db.connect import connect
from tests.security.crypto.conftest import new_client_job
from tests.security.crypto.samples import MARKER, SAMPLES, SCANS

CSV = SAMPLES[".csv"]


def _row(conn, file_id: str) -> dict:
    cols = ("client_id", "r2_key", "sha256", "size_bytes", "original_name_enc", "status", "trust", "source_type",
            "format", "original_ext", "via")
    row = conn.execute(f"SELECT client_id::text, r2_key, sha256, size_bytes, original_name_enc, status, "
                       f"trust::text, source_type::text, format::text, original_ext, via FROM files WHERE id = %s",
                       (file_id,)).fetchone()
    return dict(zip(cols, row))


# --- AT-2.3 -------------------------------------------------------------------------------------------------

def test_bytes_on_disk_are_ciphertext_not_the_file(world) -> None:
    client_id, job_id, owner = world
    with connect() as conn:
        file_id = store_file(conn, job_id, "Harbor bank Apr-2024.csv", CSV, "web", owner)
        row = _row(conn, file_id)
    blob = storage.get_bytes(row["r2_key"])                    # the raw bytes on disk
    assert row["r2_key"] == f"c/{client_id}/j/{job_id}/raw/{hashlib.sha256(CSV).hexdigest()}"
    assert blob.startswith(MAGIC)
    assert MARKER not in blob and b"Synthetic sale" not in blob and CSV not in blob
    assert b"Harbor bank" not in bytes(row["original_name_enc"])
    assert bytes(row["sha256"]) == hashlib.sha256(CSV).digest() and row["size_bytes"] == len(CSV)
    with connect() as conn:
        wrapped = bytes(conn.execute("SELECT dek_wrapped FROM client_keys WHERE client_id = %s",
                                     (client_id,)).fetchone()[0])
    assert len(wrapped) > 32                                     # only the wrapped key is stored


def test_round_trip_and_name(world) -> None:
    _, job_id, owner = world
    with connect() as conn:
        file_id = store_file(conn, job_id, "Harbor bank Apr-2024.csv", CSV, "upload_link", owner)
        assert read_file(conn, file_id) == CSV
        assert file_name(conn, file_id) == "Harbor bank Apr-2024.csv"
        row = _row(conn, file_id)
    assert (row["format"], row["source_type"], row["status"], row["via"], row["original_ext"]) == \
        ("csv", "export", "fingerprinted", "upload_link", ".csv")


def test_large_object_round_trips_in_chunks_and_detects_truncation() -> None:
    dek = bytes(range(32))
    data = MARKER * 5000
    blob = encrypt_object(dek, data, key_version=1, bind="f-1", chunk_size=4096)
    assert decrypt_object(dek, blob, bind="f-1") == data
    with pytest.raises(DecryptError):
        decrypt_object(dek, blob[:-4100], bind="f-1")             # last chunk dropped
    with pytest.raises(DecryptError):
        decrypt_object(dek, blob, bind="f-2")                     # moved onto another file
    tampered = bytearray(blob)
    tampered[-1] ^= 1
    with pytest.raises(DecryptError):
        decrypt_object(dek, bytes(tampered), bind="f-1")


def test_another_clients_key_cannot_open_the_file(world) -> None:
    _, job_id, owner = world
    with connect() as conn:
        file_id = store_file(conn, job_id, "a.csv", CSV, "web", owner)
        other_client, _ = new_client_job(conn, owner)
        client_dek(conn, other_client)                           # the other client has its own key
        conn.execute("UPDATE files SET client_id = %s WHERE id = %s", (other_client, file_id))
        with pytest.raises(DecryptError):
            read_file(conn, file_id)
        conn.rollback()


def test_wrapped_key_cannot_be_unwrapped_for_another_client(world) -> None:
    client_id, job_id, owner = world
    with connect() as conn:
        file_id = store_file(conn, job_id, "a.csv", CSV, "web", owner)
        other_client, _ = new_client_job(conn, owner)
        wrapped = conn.execute("SELECT kms_key_arn, dek_wrapped FROM client_keys WHERE client_id = %s",
                               (client_id,)).fetchone()
        conn.execute("INSERT INTO client_keys (client_id, kms_key_arn, dek_wrapped) VALUES (%s, %s, %s)",
                     (other_client, wrapped[0], wrapped[1]))       # copy A's wrapped key onto B
        conn.execute("UPDATE files SET client_id = %s WHERE id = %s", (other_client, file_id))
        with pytest.raises(DecryptError):                          # KMS context says client A, not B
            read_file(conn, file_id)
        conn.rollback()


def test_shred_makes_every_file_unreadable(world) -> None:
    client_id, job_id, owner = world
    with connect() as conn:
        f1 = store_file(conn, job_id, "a.csv", CSV, "web", owner)
        f2 = store_file(conn, job_id, "b.pdf", SAMPLES[".pdf"], "web", owner)
        assert read_file(conn, f1) == CSV                          # warms the in-memory key cache
    with connect() as conn:
        shred_client(conn, client_id, owner)
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM client_keys WHERE client_id = %s", (client_id,)).fetchone() is None
        days = conn.execute("SELECT extract(day FROM complete_after - shredded_at) FROM client_key_shreds "
                            "WHERE client_id = %s", (client_id,)).fetchone()[0]
        assert int(days) == 35                                     # CLAUDE.md item 32
        for fid in (f1, f2):
            with pytest.raises(KeyShreddedError, match="destroyed"):
                read_file(conn, fid)
        assert MARKER not in storage.get_bytes(_row(conn, f1)["r2_key"])   # the noise is still there
        with pytest.raises(KeyShreddedError):                      # never a new key for a shredded client
            store_file(conn, job_id, "c.csv", CSV + b"x", "web", owner)


def test_legacy_plain_rows_still_read_but_not_under_the_encrypted_prefix(world) -> None:
    client_id, job_id, _ = world
    data = b"date,amount\n04/01/2024,1.00\n" + MARKER
    digest = hashlib.sha256(data).digest()
    storage.put_bytes(f"files/{digest.hex()}", data)
    with connect() as conn:
        legacy = str(conn.execute(
            """INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, r2_key, sha256,
                                  size_bytes, original_ext, status, via)
               VALUES (%s, %s, 'export', 'csv', %s, %s, %s, %s, '.csv', 'fingerprinted', 'web') RETURNING id""",
            (job_id, client_id, b"legacy.csv", f"files/{digest.hex()}", digest, len(data))).fetchone()[0])
        assert read_file(conn, legacy) == data and file_name(conn, legacy) == "legacy.csv"
        storage.put_bytes(f"c/{client_id}/j/{job_id}/raw/{digest.hex()}", data)
        conn.execute("UPDATE files SET r2_key = %s WHERE id = %s", (f"c/{client_id}/j/{job_id}/raw/{digest.hex()}",
                                                                   legacy))
        with pytest.raises(DecryptError):
            read_file(conn, legacy)


def test_duplicate_in_the_same_job_is_refused(world) -> None:
    _, job_id, owner = world
    with connect() as conn:
        store_file(conn, job_id, "a.csv", CSV, "web", owner)
        with pytest.raises(TivorError) as err:
            store_file(conn, job_id, "copy of a.csv", CSV, "web", owner)
    assert err.value.reason == "DUPLICATE_FILE"


# --- fake KMS (02 §16.5) and S1 ---------------------------------------------------------------------------------

def test_fake_kms_refuses_without_its_key_file(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("FAKE_KMS_KEY_FILE")
    with pytest.raises(MissingSettingError):
        get_kms()
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(tmp_path / "missing.key"))
    with pytest.raises(MissingSettingError, match="does not exist"):
        get_kms()
    for env in ("staging", "production"):
        monkeypatch.setenv("PG_ENV", env)
        with pytest.raises(CryptoError):
            get_kms()


def test_fake_kms_surface(tmp_path) -> None:
    path = tmp_path / "k.key"
    key_id = create_key_file(path)
    with pytest.raises(CryptoError):
        create_key_file(path)                                     # never overwrites a key file
    assert json.loads(path.read_text())["key_id"] == key_id
    kms = FakeKms(path)
    ctx = {"client_id": "c-1", "env": "local"}
    dek, wrapped = kms.generate_data_key(key_id, ctx)
    assert len(dek) == 32 and dek not in wrapped
    assert kms.decrypt(wrapped, ctx) == dek
    with pytest.raises(DecryptError):
        kms.decrypt(wrapped, {"client_id": "c-2", "env": "local"})
    other = tmp_path / "other.key"
    create_key_file(other)
    with pytest.raises(CryptoError):                              # another master key cannot unwrap it
        FakeKms(other).decrypt(wrapped, ctx)
    sig = kms.sign(key_id, b"approval record")
    load_der_public_key(kms.get_public_key(key_id)).verify(sig, b"approval record", ec.ECDSA(hashes.SHA256()))
    kms.disable_key(key_id)
    with pytest.raises(KeyDisabledError):
        kms.decrypt(wrapped, ctx)
    with pytest.raises(KeyDisabledError):
        FakeKms(path).generate_data_key(key_id, ctx)


def test_store_refuses_when_the_kms_is_missing(world, monkeypatch) -> None:
    _, job_id, owner = world
    drop_cache()
    monkeypatch.delenv("FAKE_KMS_KEY_FILE")
    with connect() as conn:
        with pytest.raises(MissingSettingError):
            store_file(conn, job_id, "a.csv", CSV, "web", owner)
        conn.rollback()


# --- AT-2.10 -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(SCANS))
def test_scans_and_photos_are_stored_not_read(world, name: str) -> None:
    _, job_id, owner = world
    with connect() as conn:
        file_id = store_file(conn, job_id, name, SCANS[name], "web", owner)
        row = _row(conn, file_id)
        assert read_file(conn, file_id) == SCANS[name]            # kept byte for byte
    assert (row["status"], row["trust"], row["source_type"]) == ("accepted_not_read", "not_supported", "scan")
    assert row["format"] == ("pdf" if name.endswith(".pdf") else "image")
    assert SCAN_NOTE == "Can't read scans yet: please also send a digital version"


def test_a_pdf_with_a_text_layer_is_a_document(world) -> None:
    _, job_id, owner = world
    with connect() as conn:
        row = _row(conn, store_file(conn, job_id, "statement.pdf", SAMPLES[".pdf"], "web", owner))
    assert (row["format"], row["source_type"], row["status"]) == ("pdf", "document", "fingerprinted")


def test_every_accepted_extension_is_accepted(world) -> None:
    assert ACCEPTED_EXTENSIONS == (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls", ".xlsb", ".xml", ".xbrl", ".htm",
                                   ".html", ".ofx", ".qfx", ".qbo", ".pdf", ".docx", ".doc", ".jpg", ".jpeg",
                                   ".png", ".heic", ".tif", ".tiff", ".zip")          # 02 §6, in order
    assert set(SAMPLES) == set(ACCEPTED_EXTENSIONS)
    _, job_id, owner = world
    expected = {".xlsx": "xlsx", ".xlsm": "xlsm", ".xls": "xls", ".xlsb": "xlsb", ".docx": "docx", ".doc": "doc",
                ".ofx": "ofx", ".qfx": "ofx", ".qbo": "ofx", ".xml": "xml_tally", ".xbrl": "xbrl", ".htm": "ixbrl",
                ".html": "ixbrl", ".csv": "csv", ".tsv": "tsv", ".txt": "txt", ".pdf": "pdf"}
    with connect() as conn:
        for ext, data in SAMPLES.items():
            name = f"Sample{ext.upper()}{ext}"
            row = _row(conn, store_file(conn, job_id, name, data, "web", owner))
            assert row["original_ext"] == ext
            if ext in expected:
                assert row["format"] == expected[ext], ext
            assert MARKER not in storage.get_bytes(row["r2_key"]), ext


@pytest.mark.parametrize("name", ["setup.exe", "notes.rtf", "archive.rar", "script.js", "no-extension", "x.numbers"])
def test_other_types_are_refused(world, name: str) -> None:
    _, job_id, owner = world
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            store_file(conn, job_id, name, CSV, "web", owner)
    assert (err.value.code, err.value.reason) == ("invalid", "SCHEMA")
