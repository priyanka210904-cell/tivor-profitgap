"""AES-256-GCM with a client data key (02 §5.2).

Objects (files): 4 MiB chunks; nonce = 8 random bytes per object + 4-byte chunk counter; the last chunk is flagged
in its associated data so truncation is detected. Header: magic, format version, key version, SHA-256 of the
plaintext, nonce prefix, chunk size. Every chunk's associated data also holds the header and a `bind` string (the
file id), so a blob cannot be swapped onto another file row.

    blob = encrypt_object(dek, data, key_version=1, bind=file_id)
    decrypt_object(dek, blob, bind=file_id) == data

Columns: random 12-byte nonce, associated data `table:column:row_id`.
"""

from __future__ import annotations

import hashlib
import secrets
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from pg.crypto import DecryptError

MAGIC = b"TIVORENC"
FORMAT_VERSION = 1
CHUNK = 4 * 1024 * 1024
_HEADER = struct.Struct(">8sBI32s8sI")          # magic, version, key_version, sha256, nonce prefix, chunk size
_TAG = 16
COLUMN_VERSION = b"\x01"


def is_encrypted_object(blob: bytes) -> bool:
    return bytes(blob[:len(MAGIC)]) == MAGIC


def _aad(header: bytes, bind: str, counter: int, last: bool) -> bytes:
    return header + bind.encode("utf-8") + struct.pack(">IB", counter, 1 if last else 0)


def encrypt_object(dek: bytes, data: bytes, *, key_version: int, bind: str, chunk_size: int = CHUNK) -> bytes:
    prefix = secrets.token_bytes(8)
    header = _HEADER.pack(MAGIC, FORMAT_VERSION, key_version, hashlib.sha256(data).digest(), prefix, chunk_size)
    aead = AESGCM(dek)
    out = [header]
    pieces = [data[i:i + chunk_size] for i in range(0, len(data), chunk_size)] or [b""]
    for counter, piece in enumerate(pieces):
        last = counter == len(pieces) - 1
        ct = aead.encrypt(prefix + struct.pack(">I", counter), piece, _aad(header, bind, counter, last))
        out.append(struct.pack(">I", len(ct)) + ct)
    return b"".join(out)


def decrypt_object(dek: bytes, blob: bytes, *, bind: str) -> bytes:
    blob = bytes(blob)
    if len(blob) < _HEADER.size or not is_encrypted_object(blob):
        raise DecryptError("Not an encrypted Tivor object.")
    _, version, _, sha, prefix, _ = _HEADER.unpack_from(blob, 0)
    if version != FORMAT_VERSION:
        raise DecryptError(f"Unknown encrypted-object version {version}.")
    header = blob[:_HEADER.size]
    aead = AESGCM(dek)
    pos, counter, parts, saw_last = _HEADER.size, 0, [], False
    while pos < len(blob):
        if pos + 4 > len(blob):
            raise DecryptError("The encrypted file is cut short.")
        (n,) = struct.unpack_from(">I", blob, pos)
        ct = blob[pos + 4:pos + 4 + n]
        if len(ct) != n or n < _TAG:
            raise DecryptError("The encrypted file is cut short.")
        pos += 4 + n
        last = pos == len(blob)
        try:
            parts.append(aead.decrypt(prefix + struct.pack(">I", counter), ct, _aad(header, bind, counter, last)))
        except InvalidTag:
            raise DecryptError("The file does not open with this client's key (wrong client, changed or cut "
                               "short).") from None
        saw_last = last
        counter += 1
    if not saw_last:
        raise DecryptError("The encrypted file is cut short.")
    data = b"".join(parts)
    if hashlib.sha256(data).digest() != sha:
        raise DecryptError("The opened file does not match its recorded SHA-256.")
    return data


def encrypt_value(dek: bytes, value: bytes, *, table: str, column: str, row_id: str) -> bytes:
    nonce = secrets.token_bytes(12)
    return COLUMN_VERSION + nonce + AESGCM(dek).encrypt(nonce, value, f"{table}:{column}:{row_id}".encode("utf-8"))


def decrypt_value(dek: bytes, blob: bytes, *, table: str, column: str, row_id: str) -> bytes:
    blob = bytes(blob)
    if not blob.startswith(COLUMN_VERSION) or len(blob) < 1 + 12 + _TAG:
        raise DecryptError("Not an encrypted column value.")
    try:
        return AESGCM(dek).decrypt(blob[1:13], blob[13:], f"{table}:{column}:{row_id}".encode("utf-8"))
    except InvalidTag:
        raise DecryptError("The value does not open with this client's key for this row.") from None


def open_text(dek: bytes | None, value, *, table: str, column: str, row_id: str) -> str | None:
    """A text column as plain words: decrypted when it holds an encrypted value (it starts with the column version
    byte, which no plain UTF-8 text starts with), else read as written. Some tools still write their `*_enc` columns
    plain; this reads both while they move to encryption (CLAUDE.md S3)."""
    if value is None:
        return None
    blob = bytes(value)
    if dek is not None and blob.startswith(COLUMN_VERSION):
        blob = decrypt_value(dek, blob, table=table, column=column, row_id=row_id)
    return blob.decode("utf-8", "replace")
