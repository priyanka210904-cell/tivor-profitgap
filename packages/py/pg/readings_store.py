"""Steps 3-5's reading objects at rest, encrypted with the client's data key (02 §5.2; CLAUDE.md S3).

    save(job_id, file_id, conn=None, extraction_a=..., gate_report=...)   # one encrypted object per name
    load(job_id, file_id, name, conn=None)    # the object, or None when nothing is stored under that name
    reencrypt_legacy(conn, job_id)            # on request: an encrypted copy of every plain object of a job

What is stored: everything `services.orchestrator.reading.save_readings` keeps for a file (both readers'
extractions and inventories, recipe B, the step-5 verification plan, the gate report, diagnosis results, the
before/after backups of a corrected plan). They hold the client's printed values, so each is encrypted with the
client's data key at `c/<client>/j/<job>/readings/<file>/<name>.json`, bound to `readings:<job>:<file>:<name>`: a
blob copied to another job, file or name does not open, and a changed blob raises DecryptError.

Objects written before this module (plain JSON at `jobs/<job>/files/<file>/<name>.json`) still load: a plain object
is accepted only under that legacy key, never under `c/…` (the rule of pg.crypto.files). The plain copies are not
deleted (CLAUDE.md §0 item 21); `reencrypt_legacy` writes the encrypted copy, which load then prefers. Once a
client is crypto-shredded nothing of theirs loads, legacy plain copies included (KeyShreddedError).

No connection given: a short-lived autocommit connection is opened for the job's client and key (the job's client
never changes, so it is remembered per process; the key itself is never cached here, pg.crypto.keys owns that).
"""

from __future__ import annotations

import json
import re
import threading
from contextlib import contextmanager

from pg import storage
from pg.crypto import DecryptError, KeyShreddedError
from pg.crypto.envelope import decrypt_object, encrypt_object, is_encrypted_object
from pg.crypto.keys import client_dek

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]*$")
_clients: dict[str, str] = {}             # job id -> client id (a job's client never changes)
_lock = threading.Lock()


def dump(value) -> bytes:
    """The stored JSON form (the same bytes the plain objects had)."""
    return json.dumps(value, sort_keys=True, indent=1, default=str, ensure_ascii=False).encode()


def _check_name(name: str) -> str:
    if not _NAME.match(name or ""):
        raise ValueError(f"a reading's name must be letters, digits, '.', '_', '@' or '-', not {name!r}")
    return name


def legacy_key(job_id: str, file_id: str, name: str) -> str:
    return f"jobs/{job_id}/files/{file_id}/{name}.json"


def key(client_id: str, job_id: str, file_id: str, name: str) -> str:
    return f"c/{client_id}/j/{job_id}/readings/{file_id}/{_check_name(name)}.json"


def bind(job_id: str, file_id: str, name: str) -> str:
    return f"readings:{job_id}:{file_id}:{name}"


@contextmanager
def _connection(conn):
    if conn is not None:
        yield conn
        return
    from pg.db.connect import connect
    with connect(autocommit=True) as own:
        own.execute("SET lock_timeout = '10s'")     # never wait forever on a key another transaction is making
        yield own


def _client(conn, job_id: str) -> str | None:
    job_id = str(job_id)
    with _lock:
        if job_id in _clients:
            return _clients[job_id]
    from pg.db.questions import is_uuid
    if not is_uuid(job_id):
        return None
    row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None:
        return None
    with _lock:
        _clients[job_id] = row[0]
    return row[0]


def _refuse_if_shredded(conn, client_id: str) -> None:
    row = conn.execute("SELECT shredded_at FROM client_key_shreds WHERE client_id = %s", (client_id,)).fetchone()
    if row is not None:
        raise KeyShreddedError(f"This client's key was destroyed on {row[0]:%Y-%m-%d} (crypto-shred). "
                               "Its readings can never be read again.")


def save(job_id: str, file_id: str, conn=None, **objs) -> list[str]:
    """Encrypt and store each named object; returns the storage keys. Never writes a plain object."""
    for name in objs:
        _check_name(name)
    if not objs:
        return []
    job_id, file_id = str(job_id), str(file_id)
    with _connection(conn) as c:
        client_id = _client(c, job_id)
        if client_id is None:
            raise LookupError(f"no job {job_id!r}: a reading is stored only for a job of a known client")
        dek, key_version = client_dek(c, client_id)
    keys = []
    for name, obj in objs.items():
        k = key(client_id, job_id, file_id, name)
        storage.put_bytes(k, encrypt_object(dek, dump(obj), key_version=key_version,
                                            bind=bind(job_id, file_id, name)))
        keys.append(k)
    return keys


def _get(k: str) -> bytes | None:
    try:
        return storage.get_bytes(k)
    except (FileNotFoundError, OSError, KeyError):
        return None


def load(job_id: str, file_id: str, name: str, conn=None):
    """The object stored under `name`, or None when none is. Raises DecryptError for a changed, copied or plain
    object under `c/…`, and KeyShreddedError once the client was crypto-shredded."""
    _check_name(name)
    job_id, file_id = str(job_id), str(file_id)
    with _connection(conn) as c:
        client_id = _client(c, job_id)
        if client_id is not None:
            _refuse_if_shredded(c, client_id)
            blob = _get(key(client_id, job_id, file_id, name))
            if blob is not None:
                if not is_encrypted_object(blob):
                    raise DecryptError("A stored client reading is not encrypted; refusing to use it.")
                dek, _ = client_dek(c, client_id, create=False)
                return json.loads(decrypt_object(dek, blob, bind=bind(job_id, file_id, name)))
        blob = _get(legacy_key(job_id, file_id, name))
        if blob is None:
            return None
        if is_encrypted_object(blob):          # never written this way; opened only with the job's own key
            if client_id is None:
                raise DecryptError("An encrypted reading of an unknown job cannot be opened.")
            dek, _ = client_dek(c, client_id, create=False)
            return json.loads(decrypt_object(dek, blob, bind=bind(job_id, file_id, name)))
        return json.loads(blob)                # legacy plain object (written before readings were encrypted)


def legacy_objects(job_id: str) -> list[tuple[str, str]]:
    """(file id, name) of every legacy object of a job under `jobs/<job>/files/` (local storage only)."""
    from pathlib import Path
    root = Path(storage._path(f"jobs/{job_id}/files"))
    if not root.is_dir():
        return []
    return sorted((p.parent.name, p.stem) for p in root.glob("*/*.json") if _NAME.match(p.stem))


def reencrypt_legacy(conn, job_id: str, *, names: list[tuple[str, str]] | None = None) -> dict:
    """Write an encrypted copy of each plain legacy object of a job (one that has none yet). The plain copies stay
    where they are: deleting them is the owner's decision (CLAUDE.md §0 item 21). Returns {"copied", "skipped"}."""
    job_id = str(job_id)
    client_id = _client(conn, job_id)
    if client_id is None:
        raise LookupError(f"no job {job_id!r}")
    _refuse_if_shredded(conn, client_id)
    copied, skipped = [], []
    for file_id, name in (names if names is not None else legacy_objects(job_id)):
        blob = _get(legacy_key(job_id, file_id, name))
        if blob is None or is_encrypted_object(blob) or _get(key(client_id, job_id, file_id, name)) is not None:
            skipped.append(f"{file_id}/{name}")
            continue
        save(job_id, file_id, conn=conn, **{name: json.loads(blob)})
        copied.append(f"{file_id}/{name}")
    return {"copied": copied, "skipped": skipped}
