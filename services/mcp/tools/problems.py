"""#86 pg_report_problem (03 §8.9a, class D: direct write, no lease, audited, rate-limited; 07 §16.2).

The person's AI describes a problem in plain words. The text is untrusted data: it is stored, never followed, never
echoed back and never put in the alert. It may not hold typed figures (the numeral scan of 04 §14.3; a figure is
named with a {{m:…}} placeholder, NN-19). The ticket stores the text and the reporter's last 20 audit row ids (ids
only, 07 §16.2), encrypted with the client key when a job is named. Every active admin gets an in-app triage alert
with the kind and ticket id only. No email is sent (there is no send tool, W11).

`open_tickets(conn, viewer_id)` is the admin read for the web console or a runbook (no new screen in this part).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Literal, TypedDict

from pg.audit import append
from pg.core.errors import TivorError
from pg.crypto.envelope import decrypt_value, encrypt_value
from pg.crypto.keys import client_dek
from pg.db.connect import connect
from services.mcp.caller import current_caller, visible_clients
from services.mcp.server import mcp
from services.mcp.submit import numeral_scan

REPORTS_PER_HOUR = 10              # per person; default, owner can change
MAX_TEXT = 2000
RECENT_AUDIT_ROWS = 20

KIND_WORDS = {"wrong_number": "a wrong number", "wrong_words": "wrong words", "stuck": "stuck work",
              "access": "an access problem", "other": "a problem"}


def _seal(conn, client_id: str | None, ticket_id: str, payload: dict) -> bytes:
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    if client_id is None:
        return data
    dek, _ = client_dek(conn, client_id)
    return encrypt_value(dek, data, table="problem_tickets", column="text_enc", row_id=ticket_id)


def _open(conn, client_id: str | None, ticket_id: str, blob) -> dict:
    data = bytes(blob)
    if client_id is not None:
        dek, _ = client_dek(conn, client_id, create=False)
        data = decrypt_value(dek, data, table="problem_tickets", column="text_enc", row_id=ticket_id)
    try:
        payload = json.loads(data)
    except ValueError:
        payload = {"text": data.decode("utf-8", "replace")}
    return payload if isinstance(payload, dict) else {"text": str(payload)}


class ReportResult(TypedDict):
    ticket_id: str
    status: str
    note: str


def _job_not_found() -> TivorError:
    return TivorError("not_found", "NOT_FOUND", "That job was not found.",
                      "Report the problem without a job, using kind access if it is about something you cannot see.")


@mcp.catalog_tool
def pg_report_problem(kind: Literal["wrong_number", "wrong_words", "stuck", "access", "other"], text: str,
                      job_id: str | None = None) -> ReportResult:
    me = current_caller()
    text = (text or "").strip()
    if not text or len(text) > MAX_TEXT:
        raise TivorError("invalid", "SCHEMA", "The problem description is empty or too long.",
                         f"Describe the problem in plain words, in at most {MAX_TEXT} characters.",
                         retryable=True, details={"field_errors": ["text"]})
    if kind not in KIND_WORDS:
        raise TivorError("invalid", "SCHEMA", "That kind of problem is not known.",
                         "Use wrong_number, wrong_words, stuck, access or other.", retryable=True,
                         details={"field_errors": ["kind"]})
    if numeral_scan(text):
        raise TivorError("invalid", "NUMERAL_SCAN", "The description has typed figures.",
                         "Describe the problem in words without client figures; name a Tivor figure with its "
                         "{{m:…}} placeholder.", retryable=True)
    with connect() as conn:
        client_id = job_code = None
        if job_id is not None:
            try:
                row = conn.execute("SELECT id::text, client_id::text, code FROM jobs WHERE id = %s",
                                   (uuid.UUID(str(job_id)),)).fetchone()
            except ValueError:
                row = None
            if row is None or row[1] not in visible_clients(conn, me.user_id):
                raise _job_not_found()
            job_id, client_id, job_code = row
        recent = conn.execute(
            "SELECT count(*) FROM problem_tickets WHERE reported_by = %s AND created_at > now() - interval '1 hour'",
            (me.user_id,)).fetchone()[0]
        if recent >= REPORTS_PER_HOUR:
            raise TivorError("rate_limited", "RATE_LIMITED", "Too many problem reports in the last hour.",
                             "The earlier reports reached the team; wait before sending another.", retryable=True,
                             details={"retry_after_s": 3600})
        seqs = [r[0] for r in conn.execute(
            "SELECT seq FROM audit_events WHERE user_id = %s ORDER BY seq DESC LIMIT %s",
            (me.user_id, RECENT_AUDIT_ROWS)).fetchall()]
        ticket_id = str(uuid.uuid4())
        sealed = _seal(conn, client_id, ticket_id, {"text": text, "recent_audit_seqs": seqs})
        conn.execute("""INSERT INTO problem_tickets (id, reported_by, job_id, client_id, via, kind, text_enc)
                        VALUES (%s, %s, %s, %s, 'mcp', %s, %s)""",
                     (ticket_id, me.user_id, job_id, client_id, kind, sealed))
        alert = (f"{me.display_name} reported {KIND_WORDS[kind]}"
                 + (f" on job {job_code}" if job_code else "") + f". Ticket {ticket_id}.")
        for (admin_id,) in conn.execute(
                "SELECT id FROM users WHERE 'admin' = ANY(roles) AND status = 'active'").fetchall():
            conn.execute("""INSERT INTO notifications (user_id, job_id, kind, text)
                            VALUES (%s, %s, 'problem_reported', %s)""", (admin_id, job_id, alert))
        append(conn, actor_kind="ai_session", channel="mcp", action="problems.report", outcome="ok",
               user_id=me.user_id, vendor=me.vendor, oauth_client_id=me.oauth_client_id, client_id=client_id,
               job_id=job_id, input_sha256=hashlib.sha256(text.encode("utf-8")).digest(),
               output_sha256=hashlib.sha256(ticket_id.encode()).digest())
    return {"ticket_id": ticket_id, "status": "open",
            "note": "Reported. The Tivor team sees it; nothing else changed."}


def open_tickets(conn, viewer_id: str, *, status: str | None = None) -> list[dict]:
    """Problem tickets for an admin (newest first), text opened. Anyone else is refused REFUSED_ROLE."""
    row = conn.execute("SELECT 'admin' = ANY(roles) AND status = 'active' FROM users WHERE id = %s",
                       (viewer_id,)).fetchone()
    if not row or not row[0]:
        raise TivorError("refused", "REFUSED_ROLE", "Only an admin can read problem reports.",
                         "Ask an admin to look at the report.")
    rows = conn.execute(
        """SELECT t.id::text, t.reported_by::text, u.display_name, t.job_id::text, j.code, t.client_id::text,
                  t.via, t.kind, t.severity, t.status, t.created_at, t.text_enc
           FROM problem_tickets t JOIN users u ON u.id = t.reported_by LEFT JOIN jobs j ON j.id = t.job_id
           WHERE %s::text IS NULL OR t.status = %s ORDER BY t.created_at DESC""", (status, status)).fetchall()
    out = []
    for (tid, by, by_name, jid, code, cid, via, kind, severity, st, created, blob) in rows:
        try:
            payload = _open(conn, cid, tid, blob)
        except Exception:       # a shredded client key: the ticket stays, its text cannot be opened
            payload = {"text": None}
        out.append({"id": tid, "reported_by": by, "reported_by_name": by_name, "job_id": jid, "job_code": code,
                    "client_id": cid, "via": via, "kind": kind, "severity": severity, "status": st,
                    "created_at": created.isoformat(), "text": payload.get("text"),
                    "recent_audit_seqs": payload.get("recent_audit_seqs", [])})
    return out
