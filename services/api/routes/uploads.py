"""Uploads and upload links (02 §6, §19.5, §19.6; 05 §6.8; CLAUDE.md S2, S3, items 29, 103, 105).

Files never pass through chat (S2): the web drop area or the person's own 30-minute upload link sends them here,
and they are stored encrypted with the client's key at once (`pg.crypto.files.store_file`).

    POST /api/jobs/{job_id}/uploads           uploads.create
         - multipart form with `file` (simple drop area): stores it now -> 201 {"file": {...}}
         - JSON {"name", "size_bytes", "sha256"[, "link_token"]}: an upload in parts
           -> 201 {"upload_id", "parts": [{"n", "url", "expires_at"}], "part_size"}
    PUT  /api/uploads/{upload_id}/parts/{n}   the part URLs (local stand-in for presigned R2 URLs; body = bytes;
                                              kept encrypted with the client key until complete)
    POST /api/uploads/{upload_id}/complete    uploads.complete {"parts": [{"n", "etag"}], "sha256"} -> {"file": {...}}
    POST /api/jobs/{job_id}/upload-links      uploadLinks.create -> {"link": "<app>/u/<token>", "expires_at"}
    POST /api/upload-links/{token}/open       uploadLinks.open {"code": "123456"} -> {"job_id", "expires_at", ...}

An upload link works for 30 minutes, only for the person who made it, and only after their 6-digit code. Files sent
through it carry `via = 'upload_link'` (pass `link_token` to uploads.create, or `link_token` as a form field).
Accepted types are exactly 02 §6; anything else is refused with SCHEMA. Scans and photos are stored and marked
"Can't read scans yet: please also send a digital version".
"""

from __future__ import annotations

import hashlib
import logging
import math
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from pg.core.env import setting
from pg.core.errors import TivorError, not_found
from pg.crypto.envelope import decrypt_object, decrypt_value, encrypt_object, encrypt_value
from pg.crypto.files import SCAN_NOTE, accepted, refuse_type, store_file
from pg.crypto.keys import client_dek
from pg import storage
from services.api.deps import WebUser, audit, current_user, require_roles, user_conn

router = APIRouter(tags=["uploads"])
log = logging.getLogger(__name__)

UPLOAD_LINK_MINUTES = 30                 # CLAUDE.md item 29
PART_URL_MINUTES = 15                    # 02 §6
PART_SIZE = 16 * 1024 * 1024             # 02 §19.6 "part_size": "16777216"
MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024  # 02 §6: 2 GB per file
UPLOADERS = ("analyst", "admin")         # 02 §19.5 uploads.create / uploadLinks.create: N, A
CLOSED = ("in_review", "approved", "shipping", "delivered", "recalled", "cancelled", "archived", "purged")
KIND = {"csv": "CSV", "tsv": "TSV", "txt": "Text", "xlsx": "Excel", "xlsm": "Excel", "xls": "Excel",
        "xlsb": "Excel", "docx": "Word", "doc": "Word (.doc)", "pdf": "PDF", "xml_tally": "Tally XML",
        "ofx": "Bank file (OFX)", "xbrl": "XBRL", "ixbrl": "Inline XBRL", "image": "Scan or photo"}
EXPIRED = "This link has expired. Ask for a new one in chat, or add files on the job page."


class UploadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    size_bytes: str
    sha256: str
    link_token: str | None = None


class PartRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n: int
    etag: str


class UploadComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parts: list[PartRef]
    sha256: str


class LinkOpen(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str


# --- helpers ----------------------------------------------------------------------------------------------------

def files_dir() -> Path:
    """The local storage folder (kept for development-and-testing/scripts/seed.py, which copies the mock demo files)."""
    path = Path(setting("FILES_DIR", "data/files"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _app_url() -> str:
    return setting("APP_URL", "http://localhost:5173").rstrip("/")


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def _refuse(user: WebUser, action: str, err: TivorError, *, client_id: str | None = None,
            job_id: str | None = None) -> TivorError:
    """Log the refusal in its own transaction (S4: refusals are logged too), then hand back the error to raise."""
    with user_conn(user) as conn:
        audit(conn, user, action, "refused", reason=err.reason, client_id=client_id, job_id=job_id)
    return err


def _job(conn, user: WebUser, job_id: str, action: str) -> tuple[str, str]:
    """(client_id, status) of a job this person can see and add files to."""
    try:
        require_roles(user, *UPLOADERS)
    except TivorError as err:
        raise _refuse(user, action, err, job_id=None) from None
    row = conn.execute("SELECT client_id::text, status::text FROM jobs WHERE id = %s",
                       (job_id,)).fetchone() if _is_uuid(job_id) else None
    if row is None:
        raise _refuse(user, action, not_found("job"))
    if row[1] in CLOSED:
        raise _refuse(user, action, TivorError(
            "refused", "REFUSED_STAGE_LOCKED", "This job is closed for new files.",
            "Start a new job for these files."), client_id=row[0], job_id=job_id)
    return row[0], row[1]


def _link(conn, user: WebUser, token: str, action: str, *, must_be_open: bool) -> dict:
    row = conn.execute(
        """SELECT id::text, job_id::text, client_id::text, created_by::text, expires_at, revoked_at, opened_at,
                  max_files, used_files FROM upload_links WHERE token_hash = %s""", (_token_hash(token),)).fetchone()
    if row is None:
        raise _refuse(user, action, not_found("upload link"))
    link = dict(zip(("id", "job_id", "client_id", "created_by", "expires_at", "revoked_at", "opened_at",
                     "max_files", "used_files"), row))
    ids = {"client_id": link["client_id"], "job_id": link["job_id"]}
    if link["created_by"] != user.user_id:
        raise _refuse(user, action, TivorError("refused", "NOT_MEMBER", "This link was made for someone else.",
                                               "Ask for your own link in chat, or add files on the job page."), **ids)
    if link["revoked_at"] is not None or link["expires_at"] <= datetime.now(timezone.utc):
        raise _refuse(user, action, TivorError("refused", "INTENT_EXPIRED", EXPIRED,
                                               "Ask for a new link in chat."), **ids)
    if must_be_open and link["opened_at"] is None:
        raise _refuse(user, action, TivorError("refused", "REFUSED_SCOPE", "Enter your 6-digit code first.",
                                               "Open the link and type the code from your authenticator app."), **ids)
    if must_be_open and link["used_files"] >= link["max_files"]:
        raise _refuse(user, action, TivorError("refused", "REFUSED_SCOPE", "This link has taken all the files it "
                                               "can.", "Ask for a new link in chat."), **ids)
    return link


def _verify_code(conn, user_id: str, code: str) -> bool:
    """The person's 6-digit code (part B: pg.auth.totp.verify). Missing module = refuse, never let through."""
    try:
        from pg.auth.totp import verify
    except ImportError:
        return False
    return bool(verify(conn, user_id, code))


def _file_out(conn, file_id: str) -> dict:
    status, fmt, trust, size = conn.execute(
        "SELECT status, format::text, trust::text, size_bytes FROM files WHERE id = %s", (file_id,)).fetchone()
    out = {"id": file_id, "status": status, "kind": KIND.get(fmt or "", "Unknown"), "trust": trust,
           "size_bytes": str(size)}
    if status == "accepted_not_read":
        out["note"] = SCAN_NOTE
    return out


def _check_name(user: WebUser, name: str, action: str, **ids) -> None:
    if not accepted(name):
        raise _refuse(user, action, refuse_type(name), **ids)


def _dek(conn, user: WebUser, client_id: str, action: str, job_id: str | None = None) -> tuple[bytes, int]:
    """The client's data key, or a logged plain refusal (e.g. the key was wrapped by another KMS key: REFUSED_PREFLIGHT
    with a fix hint, never a 500)."""
    try:
        return client_dek(conn, client_id)
    except TivorError as err:
        raise _refuse(user, action, err, client_id=client_id, job_id=job_id) from None


def _store(conn, user: WebUser, job_id: str, client_id: str, name: str, data: bytes, via: str, action: str) -> str:
    try:
        return store_file(conn, job_id, name, data, via, user.user_id)
    except TivorError as err:
        raise _refuse(user, action, err, client_id=client_id, job_id=job_id) from None


def _identify_now(user: WebUser, job_id: str, file_id: str) -> None:
    """After the response: code's intake facts (kind, period, currency), so the Files table fills in without waiting
    for the engine. Step 1 runs the same code again (same bytes, same facts) and adds the tester's check."""
    from services.orchestrator.intake_step import identify_file
    try:
        with user_conn(user) as conn:
            row = conn.execute("SELECT status FROM files WHERE id = %s", (file_id,)).fetchone()
            if row and row[0] == "fingerprinted":                # scans are stored, not read (item 105)
                identify_file(conn, job_id, file_id)
    except Exception:                                            # never fails the upload: step 1 runs it anyway
        log.exception("intake after upload failed for file %s", file_id)


# --- uploads.create ---------------------------------------------------------------------------------------------

@router.post("/api/jobs/{job_id}/uploads", status_code=201)
async def upload_create(job_id: str, request: Request, background: BackgroundTasks,
                        user: WebUser = Depends(current_user)):
    action = "uploads.create"
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise _refuse(user, action, TivorError("invalid", "SCHEMA", "No file was sent.", "Choose a file and try "
                                                   "again.", details={"field_errors": [{"field": "file",
                                                                                         "problem": "missing"}]}))
        name, data = upload.filename or "", await upload.read()
        token = form.get("link_token")
        with user_conn(user) as conn:
            client_id, _ = _job(conn, user, job_id, action)
            _check_name(user, name, action, client_id=client_id, job_id=job_id)
            if len(data) > MAX_FILE_BYTES:
                raise _refuse(user, action, TivorError("invalid", "SCHEMA", "This file is over 2 GB.",
                                                       "Split it, or ask us for help."), client_id=client_id,
                              job_id=job_id)
            via = "web"
            link = None
            if token:
                link = _link(conn, user, str(token), action, must_be_open=True)
                if link["job_id"] != job_id:
                    raise _refuse(user, action, not_found("upload link"))
                via = "upload_link"
            file_id = _store(conn, user, job_id, client_id, name, data, via, action)
            if link:
                conn.execute("UPDATE upload_links SET used_files = used_files + 1 WHERE id = %s", (link["id"],))
            audit(conn, user, action, "ok", client_id=client_id, job_id=job_id)
            background.add_task(_identify_now, user, job_id, file_id)
            return {"file": _file_out(conn, file_id)}

    try:
        body = UploadCreate.model_validate(await request.json())
    except Exception as exc:
        errors = exc.errors() if hasattr(exc, "errors") else [{"loc": ("body",), "msg": "not JSON"}]
        raise _refuse(user, action, TivorError(
            "invalid", "SCHEMA", "Some fields are missing or not allowed.", "Check the highlighted fields and try "
            "again.", details={"field_errors": [{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]}
                                                for e in errors]})) from None
    if not body.size_bytes.isdigit() or int(body.size_bytes) > MAX_FILE_BYTES or len(body.sha256) != 64:
        raise _refuse(user, action, TivorError("invalid", "SCHEMA", "The file size or fingerprint is not valid.",
                                               "Choose the file again.", details={"field_errors": [
                                                   {"field": "size_bytes", "problem": "digits, at most 2 GB"},
                                                   {"field": "sha256", "problem": "64 hex characters"}]}))
    try:
        sha = bytes.fromhex(body.sha256)
    except ValueError:
        raise _refuse(user, action, TivorError("invalid", "SCHEMA", "The file fingerprint is not valid.",
                                               "Choose the file again.")) from None
    size = int(body.size_bytes)
    with user_conn(user) as conn:
        client_id, _ = _job(conn, user, job_id, action)
        _check_name(user, body.name, action, client_id=client_id, job_id=job_id)
        if conn.execute("SELECT 1 FROM files WHERE job_id = %s AND sha256 = %s", (job_id, sha)).fetchone():
            raise _refuse(user, action, TivorError("changed", "DUPLICATE_FILE", "This file is already in the job.",
                                                   "Nothing to do: it is already there."),
                          client_id=client_id, job_id=job_id)
        via, link_id = "web", None
        if body.link_token:
            link = _link(conn, user, body.link_token, action, must_be_open=True)
            if link["job_id"] != job_id:
                raise _refuse(user, action, not_found("upload link"))
            via, link_id = "upload_link", link["id"]
        dek, _ = _dek(conn, user, client_id, action, job_id)
        parts = max(1, math.ceil(size / PART_SIZE))
        upload_id = str(conn.execute("SELECT gen_random_uuid()").fetchone()[0])
        expires = conn.execute(
            """INSERT INTO uploads (id, job_id, client_id, created_by, via, upload_link_id, name_enc, size_bytes,
                                    sha256, part_size, parts_expected, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s))
               RETURNING expires_at""",
            (upload_id, job_id, client_id, user.user_id, via, link_id,
             encrypt_value(dek, body.name.encode("utf-8"), table="uploads", column="name_enc", row_id=upload_id),
             size, sha, PART_SIZE, parts, PART_URL_MINUTES)).fetchone()[0]
        audit(conn, user, action, "ok", client_id=client_id, job_id=job_id)
    return {"upload_id": upload_id, "part_size": str(PART_SIZE),
            "parts": [{"n": n, "url": f"/api/uploads/{upload_id}/parts/{n}", "expires_at": expires.isoformat()}
                      for n in range(1, parts + 1)]}


def _upload(conn, user: WebUser, upload_id: str, action: str) -> dict:
    row = None
    if _is_uuid(upload_id):
        row = conn.execute(
            """SELECT u.job_id::text, u.client_id::text, u.created_by::text, u.via, u.upload_link_id::text,
                      u.name_enc, u.size_bytes, u.sha256, u.parts_expected, u.parts_received, u.expires_at,
                      u.file_id::text FROM uploads u WHERE u.id = %s""", (upload_id,)).fetchone()
    if row is None or row[2] != user.user_id:
        raise _refuse(user, action, not_found("upload"))
    up = dict(zip(("job_id", "client_id", "created_by", "via", "link_id", "name_enc", "size_bytes", "sha256",
                   "parts_expected", "parts_received", "expires_at", "file_id"), row))
    ids = {"client_id": up["client_id"], "job_id": up["job_id"]}
    if up["file_id"] is not None:
        raise _refuse(user, action, TivorError("changed", "DUPLICATE_FILE", "This file is already in the job.",
                                               "Nothing to do: it is already there."), **ids)
    if up["expires_at"] <= datetime.now(timezone.utc):
        raise _refuse(user, action, TivorError("refused", "INTENT_EXPIRED", "This upload took too long and expired.",
                                               "Drop the file again."), **ids)
    return up


def _part_key(client_id: str, upload_id: str, n: int) -> str:
    return f"c/{client_id}/inbox/{upload_id}/{n}"


@router.put("/api/uploads/{upload_id}/parts/{n}")
async def upload_part(upload_id: str, n: int, request: Request, user: WebUser = Depends(current_user)):
    action = "uploads.part"
    data = await request.body()
    with user_conn(user) as conn:
        up = _upload(conn, user, upload_id, action)
        if not 1 <= n <= up["parts_expected"] or len(data) > PART_SIZE:
            raise _refuse(user, action, TivorError("invalid", "SCHEMA", "That part does not belong to this upload.",
                                                   "Drop the file again."), client_id=up["client_id"],
                          job_id=up["job_id"])
        dek, key_version = _dek(conn, user, up["client_id"], action, up["job_id"])
        storage.put_bytes(_part_key(up["client_id"], upload_id, n),
                          encrypt_object(dek, data, key_version=key_version, bind=f"{upload_id}:{n}"))
        conn.execute("""UPDATE uploads SET parts_received = array(SELECT DISTINCT unnest(parts_received || %s::int)
                                                                   ORDER BY 1) WHERE id = %s""", (n, upload_id))
    etag = hashlib.md5(data, usedforsecurity=False).hexdigest()       # 02 §16.5: ETag = MD5 of the part
    return JSONResponse({"n": n, "etag": etag}, headers={"ETag": etag})


@router.post("/api/uploads/{upload_id}/complete", status_code=201)
def upload_complete(upload_id: str, body: UploadComplete, background: BackgroundTasks,
                    user: WebUser = Depends(current_user)):
    action = "uploads.complete"
    with user_conn(user) as conn:
        up = _upload(conn, user, upload_id, action)
        ids = {"client_id": up["client_id"], "job_id": up["job_id"]}
        _job(conn, user, up["job_id"], action)
        wanted = list(range(1, up["parts_expected"] + 1))
        if sorted(p.n for p in body.parts) != wanted or sorted(up["parts_received"] or []) != wanted:
            raise _refuse(user, action, TivorError("invalid", "SCHEMA", "Some parts of the file did not arrive.",
                                                   "Drop the file again."), **ids)
        dek, _ = _dek(conn, user, up["client_id"], action, up["job_id"])
        chunks = {}
        for n in wanted:
            chunks[n] = decrypt_object(dek, storage.get_bytes(_part_key(up["client_id"], upload_id, n)),
                                       bind=f"{upload_id}:{n}")
        etags = {p.n: p.etag for p in body.parts}
        if any(hashlib.md5(chunks[n], usedforsecurity=False).hexdigest() != etags[n] for n in wanted):
            raise _refuse(user, action, TivorError("invalid", "SCHEMA", "The file changed on the way.",
                                                   "Drop the file again."), **ids)
        data = b"".join(chunks[n] for n in wanted)
        digest = hashlib.sha256(data).digest()
        if digest != bytes(up["sha256"]) or body.sha256.lower() != digest.hex() or len(data) != up["size_bytes"]:
            raise _refuse(user, action, TivorError("invalid", "SCHEMA", "The file changed on the way: its "
                                                   "fingerprint does not match.", "Drop the file again."), **ids)
        name = decrypt_value(dek, bytes(up["name_enc"]), table="uploads", column="name_enc",
                             row_id=upload_id).decode("utf-8")
        file_id = _store(conn, user, up["job_id"], up["client_id"], name, data, up["via"], action)
        conn.execute("UPDATE uploads SET file_id = %s WHERE id = %s", (file_id, upload_id))
        if up["link_id"]:
            conn.execute("UPDATE upload_links SET used_files = used_files + 1 WHERE id = %s", (up["link_id"],))
        audit(conn, user, action, "ok", **ids)
        background.add_task(_identify_now, user, up["job_id"], file_id)
        return {"file": _file_out(conn, file_id)}


# --- upload links -----------------------------------------------------------------------------------------------

@router.post("/api/jobs/{job_id}/upload-links", status_code=201)
def upload_link_create(job_id: str, user: WebUser = Depends(current_user)):
    action = "uploadLinks.create"
    token = secrets.token_urlsafe(32)
    with user_conn(user) as conn:
        client_id, _ = _job(conn, user, job_id, action)
        expires = conn.execute(
            """INSERT INTO upload_links (job_id, client_id, created_by, token_hash, expires_at)
               VALUES (%s, %s, %s, %s, now() + make_interval(mins => %s)) RETURNING expires_at""",
            (job_id, client_id, user.user_id, _token_hash(token), UPLOAD_LINK_MINUTES)).fetchone()[0]
        audit(conn, user, action, "ok", client_id=client_id, job_id=job_id)
    return {"link": f"{_app_url()}/u/{token}", "expires_at": expires.isoformat(),
            "note": "This link works for 30 minutes and only for you, after your 6-digit code."}


@router.post("/api/upload-links/{token}/open")
def upload_link_open(token: str, body: LinkOpen, user: WebUser = Depends(current_user)):
    action = "uploadLinks.open"
    with user_conn(user) as conn:
        link = _link(conn, user, token, action, must_be_open=False)
        ids = {"client_id": link["client_id"], "job_id": link["job_id"]}
        if not (body.code.isdigit() and len(body.code) == 6 and _verify_code(conn, user.user_id, body.code)):
            raise _refuse(user, action, TivorError("refused", "REFUSED_SCOPE", "That code didn't work. Check your "
                                                   "authenticator app and try again.", "Type the 6-digit code from "
                                                   "your authenticator app.", retryable=True), **ids)
        conn.execute("UPDATE upload_links SET opened_at = coalesce(opened_at, now()) WHERE id = %s", (link["id"],))
        audit(conn, user, action, "ok", **ids)
        files_left = link["max_files"] - link["used_files"]
    return {"job_id": link["job_id"], "expires_at": link["expires_at"].isoformat(), "files_left": str(files_left),
            "link_token": token}

