"""Client data stored as one sealed object per key (02 §5.2; CLAUDE.md S3; launch gate `stored_payloads_encrypted`).

    key = client_key(client_id, "submissions", sha_hex)      # "c/<client>/submissions/<sha_hex>"
    put(conn, key, data)                                     # sealed with that client's key, bound to the key
    get(conn, key) -> bytes

- Every object `put` writes lives under `c/<client>/` and is encrypted with that client's data key; the key itself is
  the associated data, so a blob copied to another key, or under another client, does not open (DecryptError).
- An object under `c/` without the encryption header is refused (DecryptError), never read as plain bytes.
- Objects written before this existed (plain bytes under any key outside `c/`) still read unchanged, as
  pg.crypto.files reads its legacy rows. Nothing new is ever written there.
- After crypto-shred, `get` raises KeyShreddedError.
"""

from __future__ import annotations

import re

from pg import storage
from pg.crypto import DecryptError
from pg.crypto.envelope import decrypt_object, encrypt_object, is_encrypted_object
from pg.crypto.keys import client_dek

_CLIENT = re.compile(r"^c/([0-9a-fA-F-]{36})/")


def client_key(client_id: str, *parts: str) -> str:
    return "/".join(("c", str(client_id)) + tuple(str(p) for p in parts))


def client_of(key: str) -> str | None:
    m = _CLIENT.match(key)
    return m.group(1) if m else None


def put(conn, key: str, data: bytes) -> None:
    client_id = client_of(key)
    if client_id is None:
        raise ValueError(f"a sealed object must be stored under c/<client>/, not {key!r}")
    dek, key_version = client_dek(conn, client_id)
    storage.put_bytes(key, encrypt_object(dek, data, key_version=key_version, bind=key))


def get(conn, key: str) -> bytes:
    blob = storage.get_bytes(key)
    client_id = client_of(key)
    if client_id is None:
        if is_encrypted_object(blob):
            raise DecryptError("An encrypted object is stored outside its client's place; refusing to use it.")
        return blob                                       # written before encryption existed
    if not is_encrypted_object(blob):
        raise DecryptError("A stored client object is not encrypted; refusing to use it.")
    dek, _ = client_dek(conn, client_id, create=False)
    return decrypt_object(dek, blob, bind=key)
