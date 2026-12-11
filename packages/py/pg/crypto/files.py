"""Client files at rest: encrypted with the client's data key (02 §5.2, §6; CLAUDE.md S2, S3, items 32, 103, 105).

    file_id = store_file(conn, job_id, "bank_apr.csv", data, via="web", uploaded_by=user_id)
    read_file(conn, file_id) == data
    shred_client(conn, client_id)          # crypto-shred: read_file now raises KeyShreddedError

- The format is detected from the content (`pg.intake.fingerprint.detect_format`), never the extension alone.
- Stored at `c/<client>/j/<job>/raw/<sha256>` (02 §5.1) as ciphertext only; the original name is encrypted too
  (`files.original_name_enc`, associated data `files:original_name_enc:<file id>`).
- Scans and photos (JPG, JPEG, PNG, HEIC, TIFF, and a PDF with no text layer) are accepted and stored, never read
  (status `accepted_not_read`, trust `not_supported`; the screens say SCAN_NOTE).
- Rows written before encryption existed (plain bytes under `files/<sha256>`, plain names) still read: an object
  without the encryption header is accepted only under a legacy key, never under `c/…`.
"""

from __future__ import annotations

import hashlib
import re
import uuid
import zlib
from pathlib import PurePath

from pg import storage
from pg.core.errors import TivorError
from pg.crypto import DecryptError
from pg.crypto.envelope import (decrypt_object, decrypt_value, encrypt_object, encrypt_value, is_encrypted_object,
                                COLUMN_VERSION)
from pg.crypto.keys import client_dek, shred_client  # noqa: F401  (shred_client is part of this module's surface)

SCAN_NOTE = "Can't read scans yet: please also send a digital version"

# 02 §6 "Accepted types": the one list, in the order of the canonical data-type table (CLAUDE.md item 103).
ACCEPTED_EXTENSIONS = (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls", ".xlsb", ".xml", ".xbrl", ".htm", ".html",
                       ".ofx", ".qfx", ".qbo", ".pdf", ".docx", ".doc", ".jpg", ".jpeg", ".png", ".heic", ".tif",
                       ".tiff", ".zip")
SCAN_EXTENSIONS = (".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff")
VIAS = ("web", "upload_link", "connector")
_HEIC_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1", b"heim", b"heis")
_DOCUMENT_FORMATS = ("pdf", "docx", "doc")


def refuse_type(name: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", "We can't take this kind of file.",
                      "Send Excel, CSV, PDF, Word, Tally, bank files (OFX), scans or photos.",
                      details={"field_errors": [{"field": "name", "problem": f"file type "
                                                 f"{PurePath(name).suffix.lower() or '(none)'} is not accepted"}]})


def accepted(name: str) -> bool:
    return PurePath(name).suffix.lower() in ACCEPTED_EXTENSIONS


def _pdf_has_text_layer(data: bytes) -> bool:
    """A PDF with fonts or text operators has a text layer; one with only images is a scan."""
    if b"/Font" in data:
        return True
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            inner = zlib.decompress(m.group(1))
        except zlib.error:
            continue
        if b"/Font" in inner or re.search(rb"\)\s*Tj|\]\s*TJ", inner):
            return True
    return False


def classify(data: bytes, name: str) -> dict:
    """{format (format_t or None), source (source_t), status, trust, scan} by content."""
    from pg.intake.fingerprint import detect_format

    ext = PurePath(name).suffix.lower()
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIC_BRANDS:
        fmt = "image"
    else:
        fmt = detect_format(data, name)
    if fmt == "pdf" and not _pdf_has_text_layer(data):
        return {"format": "pdf", "source": "scan", "status": "accepted_not_read", "trust": "not_supported",
                "scan": True}
    if fmt == "image":
        return {"format": "image", "source": "scan", "status": "accepted_not_read", "trust": "not_supported",
                "scan": True}
    status = "fingerprinted"
    if fmt == "xml":                                   # plain XML: XBRL / iXBRL by extension, else told later
        fmt = {".xbrl": "xbrl", ".htm": "ixbrl", ".html": "ixbrl"}.get(ext)
    elif fmt == "unknown":                             # a ZIP waits for `seal` to unpack it (02 §6)
        fmt, status = None, ("uploaded" if ext == ".zip" else "unknown")
    return {"format": fmt, "source": "document" if fmt in _DOCUMENT_FORMATS else "export", "status": status,
            "trust": "not_started", "scan": False}


def store_file(conn, job_id: str, name: str, data: bytes, via: str, uploaded_by: str | None) -> str:
    """Encrypt and store one file of a job; returns the new files.id. Refuses other types and duplicates."""
    if not accepted(name):
        raise refuse_type(name)
    if via not in VIAS:
        raise ValueError(f"via must be one of {VIAS}")
    row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the link or go back to Home.")
    client_id = row[0]
    digest = hashlib.sha256(data).digest()
    if conn.execute("SELECT 1 FROM files WHERE job_id = %s AND sha256 = %s", (job_id, digest)).fetchone():
        raise TivorError("changed", "DUPLICATE_FILE", "This file is already in the job.",
                         "Nothing to do: it is already there.")
    kind = classify(data, name)
    dek, key_version = client_dek(conn, client_id)
    file_id = str(uuid.uuid4())
    key = f"c/{client_id}/j/{job_id}/raw/{digest.hex()}"
    storage.put_bytes(key, encrypt_object(dek, data, key_version=key_version, bind=file_id))
    name_enc = encrypt_value(dek, PurePath(name).name.encode("utf-8"), table="files", column="original_name_enc",
                             row_id=file_id)
    conn.execute(
        """INSERT INTO files (id, job_id, client_id, source_type, format, original_name_enc, r2_key, sha256,
                              size_bytes, original_ext, status, trust, via, uploaded_by)
           VALUES (%s, %s, %s, %s::source_t, %s::format_t, %s, %s, %s, %s, %s, %s, %s::trust_t, %s, %s)""",
        (file_id, job_id, client_id, kind["source"], kind["format"], name_enc, key, digest, len(data),
         PurePath(name).suffix.lower(), kind["status"], kind["trust"], via, uploaded_by))
    return file_id


def read_file(conn, file_id: str) -> bytes:
    """The original bytes of a file. Raises KeyShreddedError after crypto-shred, DecryptError on a wrong key."""
    row = conn.execute("SELECT client_id::text, r2_key, sha256 FROM files WHERE id = %s", (file_id,)).fetchone()
    if row is None or row[1] is None:
        raise FileNotFoundError("the file's bytes are not stored")
    client_id, key, sha = row
    blob = storage.get_bytes(key)
    if not is_encrypted_object(blob):
        if key.startswith("c/"):
            raise DecryptError("A stored client file is not encrypted; refusing to use it.")
        return blob                                    # legacy plain row (before Phase 2)
    dek, _ = client_dek(conn, client_id, create=False)
    data = decrypt_object(dek, blob, bind=str(file_id))
    if hashlib.sha256(data).digest() != bytes(sha):
        raise DecryptError("The file does not match the SHA-256 recorded for it.")
    return data


def file_name(conn, file_id: str) -> str:
    """The original file name (decrypted; legacy plain names are returned as they are)."""
    row = conn.execute("SELECT client_id::text, original_name_enc FROM files WHERE id = %s", (file_id,)).fetchone()
    if row is None:
        raise FileNotFoundError("no such file")
    return read_name(conn, row[0], file_id, row[1])


def read_name(conn, client_id: str, file_id: str, name_enc) -> str:
    """One stored `original_name_enc` value, decrypted (for callers that already selected the row)."""
    blob = bytes(name_enc)
    if not blob.startswith(COLUMN_VERSION):
        return blob.decode("utf-8", "replace")
    dek, _ = client_dek(conn, client_id, create=False)
    return decrypt_value(dek, blob, table="files", column="original_name_enc", row_id=str(file_id)).decode("utf-8")
