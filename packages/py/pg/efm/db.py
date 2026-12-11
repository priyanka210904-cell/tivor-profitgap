"""Step 8's locked financial model in the database and object storage (02 §5.1, §5.4 `efm_versions`; step 4c).

    efm_id = record(conn, job_id, efm_dir, engine_py_sha=…, engine_sql_sha=…, engines_equal=…, xtests_passed=…)
    row = latest(conn, job_id)
    doc = read_model(conn, row)

The model file is stored at `c/<client>/j/<job>/efm/efm-v<n>.json` (02 §5.1), byte for byte as step 8 wrote it
(canonical JSON, 04 §10.4), with every figure's source-reference file next to it at its `locators_ref`; each object
is encrypted with the client's data key and bound to its storage key (CLAUDE.md S3). The analysis input gate reads
them back from there.

Before anything is stored, code checks what the row will vouch for: the file's fingerprint (`efm_sha256`, 04 §10.3),
that it names this job by its code and is in its client's currency, and that it was built from the fact store step 6 recorded for this job (the latest
one: N12, one locked set of numbers). A version is recorded once: the same model again returns the same row, a
different model under a recorded version is refused (rows are never changed: migration 0004).
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from pg import storage
from pg.core import canonical
from pg.crypto.envelope import decrypt_object, encrypt_object
from pg.crypto.keys import client_dek
from pg.efm.build import efm_hash_ok
from pg.freeze import db as fact_db


class ModelRecordError(RuntimeError):
    pass


def model_key(client_id: str, job_id: str, version: int) -> str:
    return f"c/{client_id}/j/{job_id}/efm/efm-v{version}.json"


def _put(dek: bytes, key_version: int, key: str, data: bytes) -> None:
    storage.put_bytes(key, encrypt_object(dek, data, key_version=key_version, bind=key))


def record(conn, job_id: str, efm_dir: Path, *, engine_py_sha: str, engine_sql_sha: str, engines_equal: bool,
           xtests_passed: bool) -> str:
    """Record one sealed model version (step 8) and store it, encrypted. Returns the efm_versions row id."""
    raw = (efm_dir / "efm.json").read_bytes()
    doc = json.loads(raw)
    if not efm_hash_ok(doc):
        raise ModelRecordError("the model file does not match its own fingerprint")
    if canonical.dumps(doc) != raw:
        raise ModelRecordError("the model file is not in canonical form")
    client_id, code, currency = (str(x) for x in conn.execute(
        "SELECT j.client_id, j.code, c.currency FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s",
        (job_id,)).fetchone())
    if doc["job_id"] != code:
        raise ModelRecordError(f"the model names job {doc['job_id']!r}, not this job ({code})")
    if doc["currency"] != currency:
        raise ModelRecordError(f"the model is in {doc['currency']}, but this job's client works in {currency}")
    fs = fact_db.latest(conn, job_id)
    if fs is None:
        raise ModelRecordError("no fact store is recorded for this job (step 6 has not passed)")
    if doc["built_from"]["fact_store"] != f"fs-{fs['version']}:{bytes(fs['merkle_root']).hex()}":
        raise ModelRecordError("the model was not built from the fact store step 6 recorded for this job")
    if engines_equal and engine_py_sha != engine_sql_sha:
        raise ModelRecordError("the engines are marked equal but their outputs differ")
    version, sha = int(doc["efm_version"]), bytes.fromhex(doc["efm_sha256"])
    found = conn.execute("SELECT id::text, sha256 FROM efm_versions WHERE job_id = %s AND version = %s",
                         (job_id, version)).fetchone()
    if found:
        if bytes(found[1]) != sha:
            raise ModelRecordError(f"model version {version} is already recorded with a different model")
        return found[0]
    dek, key_version = client_dek(conn, client_id)
    key = model_key(client_id, job_id, version)
    folder = key.rsplit("/", 1)[0]
    for m in doc["metrics"]:
        rel = m["provenance"]["locators_ref"]
        _put(dek, key_version, f"{folder}/{rel}", (efm_dir / rel).read_bytes())
    _put(dek, key_version, key, raw)
    efm_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO efm_versions (id, job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                     engine_sql_sha, engines_equal, xtests_passed, registry_sha)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (efm_id, job_id, client_id, version, fs["id"], sha, key, bytes.fromhex(engine_py_sha),
         bytes.fromhex(engine_sql_sha), engines_equal, xtests_passed,
         doc["built_from"]["registry"].rsplit(":", 1)[1]))
    return efm_id


def latest(conn, job_id: str) -> dict | None:
    row = conn.execute(
        """SELECT id::text, client_id::text, version, fact_store_id::text, sha256, r2_key, engines_equal,
                  xtests_passed, registry_sha FROM efm_versions WHERE job_id = %s ORDER BY version DESC LIMIT 1""",
        (job_id,)).fetchone()
    if row is None:
        return None
    keys = ("id", "client_id", "version", "fact_store_id", "sha256", "r2_key", "engines_equal", "xtests_passed",
            "registry_sha")
    return dict(zip(keys, row))


def read_model(conn, row: dict) -> bytes:
    """The stored model file's bytes, refused unless they match the recorded fingerprint."""
    dek, _ = client_dek(conn, row["client_id"], create=False)
    raw = decrypt_object(dek, storage.get_bytes(row["r2_key"]), bind=row["r2_key"])
    doc = json.loads(raw)
    if not efm_hash_ok(doc) or doc["efm_sha256"] != bytes(row["sha256"]).hex():
        raise ModelRecordError("the stored model does not match its recorded fingerprint")
    return raw
