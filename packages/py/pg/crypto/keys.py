"""Per-client data keys (02 §5.2; CLAUDE.md S3, item 32).

- `client_dek(conn, client_id)` -> (dek, key_version). The wrapped key lives in `client_keys` (one row per client),
  made on first use with KMS GenerateDataKey and encryption context {"client_id", "env"}. The plain key is held
  in memory only, at most 5 minutes per process, and never logged or written to disk.
- `shred_client(conn, client_id, by=None)` deletes the wrapped key (crypto-shred) and records when; every copy of
  that client's files is then unreadable noise, and no new key is ever made for the client.
"""

from __future__ import annotations

import hashlib
import threading
import time

from pg.core.errors import TivorError
from pg.crypto import CryptoError, KeyShreddedError, env_name, get_kms

DEK_CACHE_SECONDS = 300
BACKUP_EXPIRY_DAYS = 35            # CLAUDE.md item 32: no backup holding client_keys is kept longer
_cache: dict[tuple[str, bytes], tuple[bytes, int]] = {}      # expiry in monotonic nanoseconds
_lock = threading.Lock()


class KeyMismatchError(TivorError, CryptoError):
    """The client's stored key was wrapped by a KMS key this server does not have (for example the local database
    was seeded with another fake-KMS key file). A plain refusal from the closed list (02 §19.4), never a 500; code
    callers can still catch it as a CryptoError."""

    def __init__(self) -> None:
        super().__init__(
            "refused", "REFUSED_PREFLIGHT",
            "This client's files are locked with a key this server can't open, so nothing can be added or read yet.",
            "An admin must fix the server set-up: point FAKE_KMS_KEY_FILE in .env at the key file this database was "
            "set up with (locally), or reset the local database with `python app.py migrate` and "
            "`python app.py seed` so the client gets a new key. Staging and production: check the KMS key settings.")


def context(client_id: str) -> dict[str, str]:
    return {"client_id": str(client_id), "env": env_name()}


def _shredded(conn, client_id: str):
    return conn.execute("SELECT shredded_at FROM client_key_shreds WHERE client_id = %s", (client_id,)).fetchone()


def _refuse_shredded(when) -> None:
    raise KeyShreddedError(f"This client's key was destroyed on {when:%Y-%m-%d} (crypto-shred). "
                           "Its files can never be read again.")


def client_dek(conn, client_id: str, *, create: bool = True) -> tuple[bytes, int]:
    client_id = str(client_id)
    row = conn.execute("SELECT kms_key_arn, dek_wrapped, key_version FROM client_keys WHERE client_id = %s",
                       (client_id,)).fetchone()
    if row is None:
        shred = _shredded(conn, client_id)
        if shred is not None:
            _refuse_shredded(shred[0])
        if not create:
            raise KeyShreddedError("This client has no key, so nothing of theirs can be opened.")
        kms = get_kms()
        _, wrapped = kms.generate_data_key(kms.key_id, context(client_id))
        conn.execute("""INSERT INTO client_keys (client_id, kms_key_arn, dek_wrapped, key_version)
                        VALUES (%s, %s, %s, 1) ON CONFLICT (client_id) DO NOTHING""",
                     (client_id, kms.key_id, wrapped))
        row = conn.execute("SELECT kms_key_arn, dek_wrapped, key_version FROM client_keys WHERE client_id = %s",
                           (client_id,)).fetchone()
    _, wrapped, key_version = row
    wrapped = bytes(wrapped)
    slot = (client_id, hashlib.sha256(wrapped).digest())
    now = time.monotonic_ns()
    with _lock:
        hit = _cache.get(slot)
        if hit is not None and hit[1] > now:
            return hit[0], key_version
    try:
        dek = get_kms().decrypt(wrapped, context(client_id))
    except CryptoError as exc:
        if type(exc) is CryptoError:          # "Unknown KMS key": wrapped by a key this server does not hold
            raise KeyMismatchError() from None
        raise
    with _lock:
        _cache[slot] = (dek, now + DEK_CACHE_SECONDS * 1_000_000_000)
    return dek, key_version


def drop_cache(client_id: str | None = None) -> None:
    with _lock:
        for slot in [s for s in _cache if client_id is None or s[0] == str(client_id)]:
            del _cache[slot]


def shred_client(conn, client_id: str, by: str | None = None) -> None:
    client_id = str(client_id)
    row = conn.execute("DELETE FROM client_keys WHERE client_id = %s RETURNING kms_key_arn, key_version",
                       (client_id,)).fetchone()
    drop_cache(client_id)
    if row is None and _shredded(conn, client_id) is not None:
        return
    conn.execute("""INSERT INTO client_key_shreds (client_id, kms_key_arn, key_version, shredded_by, complete_after)
                    VALUES (%s, %s, %s, %s, now() + make_interval(days => %s))
                    ON CONFLICT (client_id) DO NOTHING""",
                 (client_id, row[0] if row else "none", row[1] if row else 0, by, BACKUP_EXPIRY_DAYS))
