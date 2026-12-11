"""Step 6's locked data in the database and object storage (02 §5.1, §5.4 `fact_store_versions`; step 4a).

    fs_id = record(conn, job_id, store_dir, trace_passed=True)    # after the freeze passed
    store_dir = load(conn, job_id, dest_dir)                       # the latest version, checked, in a local folder

The database row and the stored objects are the record; a local folder is only a working copy, rebuilt from them and
refused unless every hash and the Merkle root match what step 6 recorded (CLAUDE.md N12: one locked set of numbers).
Every object is encrypted with the client's data key (02 §5.2, CLAUDE.md S3), bound to its row and path, stored at
`c/<client>/j/<job>/facts/fs-<version>/<path>` (02 §5.1). A version is recorded once: the same data again returns the
same row, different data under a recorded version is refused.
"""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from pg import storage
from pg.core import canonical
from pg.crypto.envelope import decrypt_object, decrypt_value, encrypt_object, encrypt_value
from pg.crypto.keys import client_dek
from pg.freeze.store import verify


class FactStoreError(RuntimeError):
    pass


def prefix(client_id: str, job_id: str, version: int) -> str:
    return f"c/{client_id}/j/{job_id}/facts/fs-{version}"


def _paths(manifest: dict) -> list[str]:
    return ["manifest.json"] + [f"records/{f['file_id']}.parquet" for f in manifest["files"]]


def record(conn, job_id: str, store_dir: Path, *, trace_passed: bool | None) -> str:
    """Record one frozen fact store (step 6) and store its files, encrypted. Returns the row id."""
    problems = verify(store_dir)
    if problems:
        raise FactStoreError(f"the fact store does not verify: {problems}")
    manifest = canonical.read(store_dir / "manifest.json")
    version, root = int(manifest["version"]), bytes.fromhex(manifest["merkle_root"])
    client_id = str(conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])
    found = conn.execute("SELECT id::text, merkle_root FROM fact_store_versions WHERE job_id = %s AND version = %s",
                         (job_id, version)).fetchone()
    if found:
        if bytes(found[1]) != root:
            raise FactStoreError(f"fact store version {version} is already recorded with different data")
        return found[0]
    fs_id = str(uuid.uuid4())
    dek, key_version = client_dek(conn, client_id)
    base = prefix(client_id, job_id, version)
    for rel in _paths(manifest):
        storage.put_bytes(f"{base}/{rel}", encrypt_object(dek, (store_dir / rel).read_bytes(), key_version=key_version,
                                                          bind=f"{fs_id}/{rel}"))
    totals = {f["file_id"]: f["totals"] for f in manifest["files"]}
    totals_enc = encrypt_value(dek, canonical.dumps(totals), table="fact_store_versions", column="totals_enc",
                               row_id=fs_id)
    record_count = sum(int(f["totals"]["record_count"]) for f in manifest["files"])
    conn.execute(
        """INSERT INTO fact_store_versions (id, job_id, client_id, version, merkle_root, record_count, totals_enc,
                                            r2_prefix, trace_sample_passed, code_version)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (fs_id, job_id, client_id, version, root, record_count, totals_enc, base, trace_passed,
         manifest["code_version"]))
    return fs_id


def latest(conn, job_id: str) -> dict | None:
    row = conn.execute(
        """SELECT id::text, client_id::text, version, merkle_root, record_count, totals_enc, r2_prefix,
                  trace_sample_passed FROM fact_store_versions WHERE job_id = %s ORDER BY version DESC LIMIT 1""",
        (job_id,)).fetchone()
    if row is None:
        return None
    keys = ("id", "client_id", "version", "merkle_root", "record_count", "totals_enc", "r2_prefix",
            "trace_sample_passed")
    return dict(zip(keys, row))


def totals(conn, row: dict) -> dict:
    dek, _ = client_dek(conn, row["client_id"], create=False)
    return json.loads(decrypt_value(dek, bytes(row["totals_enc"]), table="fact_store_versions",
                                    column="totals_enc", row_id=row["id"]).decode("utf-8"))


def load(conn, job_id: str, dest: Path) -> Path:
    """The job's latest fact store as a local folder `dest/v<version>`, rebuilt from storage when missing or not
    matching; refused unless every hash and the Merkle root match the recorded row."""
    row = latest(conn, job_id)
    if row is None:
        raise FactStoreError("no fact store is recorded for this job (step 6 has not passed)")
    out = dest / f"v{row['version']}"
    root = bytes(row["merkle_root"]).hex()
    if out.exists() and not verify(out) and canonical.read(out / "manifest.json")["merkle_root"] == root:
        return out
    dek, _ = client_dek(conn, row["client_id"], create=False)
    manifest_bytes = decrypt_object(dek, storage.get_bytes(f"{row['r2_prefix']}/manifest.json"),
                                    bind=f"{row['id']}/manifest.json")
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    tmp = dest / f"v{row['version']}.loading"
    if tmp.exists():
        shutil.rmtree(tmp)
    for rel in _paths(manifest):
        data = manifest_bytes if rel == "manifest.json" else decrypt_object(
            dek, storage.get_bytes(f"{row['r2_prefix']}/{rel}"), bind=f"{row['id']}/{rel}")
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp / rel).write_bytes(data)
    problems = verify(tmp)
    if problems or manifest["merkle_root"] != root:
        raise FactStoreError(f"the stored fact store does not match its recorded fingerprint: {problems or 'root'}")
    if out.exists():
        shutil.rmtree(out)
    tmp.rename(out)
    return out
