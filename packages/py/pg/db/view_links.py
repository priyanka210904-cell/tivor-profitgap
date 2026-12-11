"""Links that open an original file on Tivor's site, never through the AI (02 §13 "Raw downloads" and "Proof links";
S7-3, owner 2026-10-27). Shared by the web routes and the MCP tools (U7):

    for_file(conn, user, file_id, page)          # files.viewLink / #26 pg_file_view_link: an uploaded file
    for_evidence(conn, user, rec_id, ordinal)    # evidence.open / #103 pg_evidence_open: a proof item's place
    open_link(conn, user, token)                 # GET /api/view/{token}: the original bytes, once
    open_marked(conn, user, token)               # GET /api/view/{token}?show=place: the place marked, once

A link is single use, valid 5 minutes and bound to the person who asked; only its SHA-256 is stored (`view_links`).
Opening it decrypts the file on the fly and logs the file's hash (S4). When the link names a place it also carries
`marked_link` (the same token, `?show=place`): the server draws the page, or the rows around the place, with the
place marked (pg.proof_view; 02 §13 "Proof links"), only where exactly one cell is there and code can place it
exactly; otherwise nothing is marked and the page says why. The token works once, whichever of the two is opened.
A metric proof opens the figure's source sheet (`explore.figure`), which is not built yet.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import secrets
from datetime import datetime, timezone
from typing import Any

from pg.audit import append
from pg.core.errors import TivorError
from pg.db.questions import is_uuid

MINUTES = 5


def api_url() -> str:
    """Where the api. host is reached (CLAUDE.md §9.2 item 21); local development by default."""
    return os.environ.get("API_URL", "http://localhost:8000").rstrip("/")


def place_text(place: dict | None) -> str:
    """Where in the file, in plain words: page and line, or sheet and cell, or line (05 §5 "Proof item")."""
    if not place:
        return "the whole file"
    words = []
    keys = ((("sheet", "sheet"), ("cell", "cell")) if place.get("cell") not in (None, "")      # Excel: its address
            else (("sheet", "sheet"), ("page", "page"), ("line", "line"), ("field", "field"), ("row", "row")))
    for key, word in keys:
        if place.get(key) not in (None, ""):
            words.append(f"{word} {place[key]}")
    return ", ".join(words) or "the whole file"


def _make(conn, user, *, job_id: str, client_id: str, file_ref: str, place: dict | None,
          rec_id: str | None = None, ordinal: int | None = None) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    expires = conn.execute(          # the database clock sets both times, so the 5-minute rule holds exactly
        """INSERT INTO view_links (job_id, client_id, created_by, token_hash, file_ref, place, rec_id,
                                   evidence_ordinal, expires_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(mins => %s)) RETURNING expires_at""",
        (job_id, client_id, user.user_id, hashlib.sha256(token.encode()).digest(), file_ref,
         json.dumps(place) if place else None, rec_id, ordinal, MINUTES)).fetchone()[0]
    link = f"{api_url()}/api/view/{token}"
    out = {"link": link, "expires_at": expires.isoformat(), "place": place_text(place), "single_use": True}
    if place:
        out["marked_link"] = f"{link}?show=place"     # the same single-use token: the place marked (pg.proof_view)
    return out


def for_file(conn, user, file_id: str, page: str | None = None) -> dict[str, Any]:
    """An uploaded file (a `files` row), optionally at a page."""
    row = conn.execute("SELECT job_id::text, client_id::text FROM files WHERE id = %s::uuid",
                       (file_id,)).fetchone() if is_uuid(file_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That file was not found.", "Check the file in the job's file list.")
    return _make(conn, user, job_id=row[0], client_id=row[1], file_ref=file_id,
                 place={"page": str(page)} if page not in (None, "") else None)


def for_evidence(conn, user, rec_id: str, ordinal: int) -> dict[str, Any]:
    """A proof item of a shown recommendation: the original at the place code re-read it (04 §6.8 rule 1)."""
    rec = conn.execute("""SELECT job_id::text, client_id::text FROM recommendations
                          WHERE id = %s::uuid AND status = 'shown'""", (rec_id,)).fetchone() if is_uuid(rec_id) else None
    item = None if rec is None else conn.execute(
        "SELECT kind, ref FROM recommendation_evidence WHERE rec_id = %s AND ordinal = %s", (rec_id, ordinal)).fetchone()
    if item is None:
        raise TivorError("not_found", "NOT_FOUND", "That proof item was not found.", "Open the question again.")
    if item[0] != "file_locator":
        raise TivorError("invalid", "INPUTS_NOT_READY", "Opening where a figure came from is not built yet.",
                         "The proof line shows the figure and its source in words.")
    ref = item[1] if isinstance(item[1], dict) else json.loads(item[1])
    place = {k: v for k, v in ref.items() if k != "file_id"}     # the whole address, so one cell can be found
    return _make(conn, user, job_id=rec[0], client_id=rec[1], file_ref=str(ref["file_id"]), place=place,
                 rec_id=rec_id, ordinal=ordinal)


def _original(conn, job_id: str, file_ref: str) -> tuple[bytes, str, str]:
    """(bytes, name, SHA-256 hex) of the original: an uploaded file decrypted from storage, or a locked file in the
    job's folder (steps 6-8 stand-in) checked against the hash step 6 recorded for it."""
    if is_uuid(file_ref):
        from pg.crypto.files import file_name, read_file
        data = read_file(conn, file_ref)
        return data, file_name(conn, file_ref), hashlib.sha256(data).hexdigest()
    from pg.compute.inputs import latest_fact_store
    from pg.efm.verify import job_dir_of
    from pg.freeze.store import load_manifest
    jd = job_dir_of(conn, job_id)
    f = next((f for f in load_manifest(latest_fact_store(jd))["files"] if f["file_id"] == file_ref), None)
    if f is None:
        raise TivorError("not_found", "NOT_FOUND", "That file was not found.", "Open the question again.")
    data = (jd / "files" / f["doc"]).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != f["source_sha256"]:
        raise TivorError("changed", "VERSION_MOVED", "The file no longer matches the one we locked.",
                         "Tell an admin: the job's files changed after they were locked.")
    return data, f["doc"], digest


def _consume(conn, user, token: str) -> tuple:
    """The link's row, marked used: refused if it is someone else's, of a client the person can no longer see (the
    row is hidden by row-level security, and checked again here), expired or used."""
    row = conn.execute(
        """SELECT id::text, job_id::text, client_id::text, created_by::text, file_ref, place, expires_at, used_at,
                  rec_id::text, evidence_ordinal, can_see_client(client_id)
           FROM view_links WHERE token_hash = %s""", (hashlib.sha256(token.encode()).digest(),)).fetchone()
    if row is None or row[3] != user.user_id or row[10] is not True:
        raise TivorError("not_found", "NOT_FOUND", "This link does not work for you.", "Open the proof again.")
    link_id, job_id, client_id, _, file_ref, place, expires, used, rec_id, ordinal, _ = row
    if used is not None:
        raise TivorError("session_expired", "SESSION_EXPIRED", "This link was already used (it works once).", "Open the proof again for a new link.")
    if expires <= datetime.now(timezone.utc):
        raise TivorError("session_expired", "SESSION_EXPIRED", "This link has expired (it works for 5 minutes).",
                         "Open the proof again for a new link.")
    conn.execute("UPDATE view_links SET used_at = now() WHERE id = %s", (link_id,))
    place = place if isinstance(place, dict) or place is None else json.loads(place)
    return job_id, client_id, file_ref, place, rec_id, ordinal


def open_link(conn, user, token: str) -> dict[str, Any]:
    """The original behind a link, once: refused if it is someone else's, expired or used. Logged with the hash."""
    job_id, client_id, file_ref, place, _, _ = _consume(conn, user, token)
    data, name, digest = _original(conn, job_id, file_ref)
    append(conn, actor_kind="person", channel="web", action="files.view", outcome="ok", user_id=user.user_id,
           job_id=job_id, client_id=client_id, input_sha256=bytes.fromhex(digest), reason=place_text(place))
    return {"bytes": data, "name": name, "sha256": digest, "place": place_text(place),
            "content_type": mimetypes.guess_type(name)[0] or "application/octet-stream"}


FORMATS = {"csv", "tsv", "txt", "pdf", "xlsx", "xlsm", "xls", "xlsb", "docx", "doc"}


def _inventory(conn, job_id: str, file_ref: str, data: bytes, name: str, digest: str) -> tuple[str | None, dict | None]:
    """(format, engine A's inventory of exactly these bytes): the one step 4 stored (pg.inventories), or for a locked
    file the one step 6 put beside it; for a job read before inventories were stored, built again from the original
    as the re-read service does (pg.checks.locator). A stored inventory that does not match its file is never used."""
    from pg import inventories
    from pg.parsers import inventory_a

    if is_uuid(file_ref):
        row = conn.execute("SELECT format::text FROM files WHERE id = %s", (file_ref,)).fetchone()
        fmt = row[0] if row else None
        try:
            stored = inventories.load(conn, file_ref, "A")
        except inventories.InventoryMismatch:
            return fmt, None
    else:
        from pg.efm.verify import job_dir_of
        fmt = name.rsplit(".", 1)[-1].lower() if "." in name else None
        try:
            stored = inventories.read_sidecar(job_dir_of(conn, job_id) / "files" / name)
        except inventories.InventoryMismatch:
            return fmt, None
    if stored is not None:
        return fmt, (stored if stored.get("file_sha256") in (None, digest) else None)
    if fmt not in FORMATS:
        return fmt, None
    try:
        return fmt, inventory_a(data, fmt, digest, render_check=False)
    except Exception:          # no engine A reads this file: the place is named in words, nothing is marked
        return fmt, None


def _cited(conn, client_id: str, rec_id: str | None, ordinal: int | None) -> str | None:
    """The printed characters code confirmed for this proof item (04 §6.8 rule 1); None for a plain file link."""
    if rec_id is None:
        return None
    from pg.db.questions import open_column

    row = conn.execute("SELECT printed_value_enc FROM recommendation_evidence WHERE rec_id = %s AND ordinal = %s",
                       (rec_id, ordinal)).fetchone()
    if row is None or row[0] is None:
        return None
    return open_column(conn, client_id, row[0], table="recommendation_evidence", column="printed_value_enc",
                       row_id=f"{rec_id}:{ordinal}")


def open_marked(conn, user, token: str) -> dict[str, Any]:
    """The place behind a link, marked, once: the same refusals and the same log line as open_link (its reason adds
    "marked" or "not marked"). A page the server drew around a picture; the browser computes and formats nothing."""
    from pg import proof_view

    job_id, client_id, file_ref, place, rec_id, ordinal = _consume(conn, user, token)
    data, name, digest = _original(conn, job_id, file_ref)
    fmt, inventory = _inventory(conn, job_id, file_ref, data, name, digest)
    shown = proof_view.show(data, fmt or "", inventory, place, expect=_cited(conn, client_id, rec_id, ordinal))
    words = place_text(place)
    append(conn, actor_kind="person", channel="web", action="files.view", outcome="ok", user_id=user.user_id,
           job_id=job_id, client_id=client_id, input_sha256=bytes.fromhex(digest),
           reason=f"{words}; {'marked' if shown.marked else 'not marked'}")
    return {"html": proof_view.page(name, words, shown), "marked": shown.marked, "note": shown.note, "name": name,
            "sha256": digest, "place": words}
