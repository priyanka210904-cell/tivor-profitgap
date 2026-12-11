"""Client dashboard viewers (02 §19.5 `viewers.list`, `viewers.invite`, `viewers.suspend`; CLAUDE.md §9.2 item 74).

The MCP twins are #94 pg_viewers_list and #95 pg_viewer_change_prepare -> pg_viewer_change; the web routes can call
the same functions. Callers check who may act (analysts and admins; suspending: admins only) and that the person may
see the client.

Honest state: the viewer sign-in (`/v1/viewer/auth/*`, WorkOS) and invite emails are not built. An invite adds the
`client_viewers` row with a placeholder sign-in id `invite:<id>` (as `team.invite` does for team members) and reports
`email_sent: false`; such a viewer is shown as "invited" until a real sign-in replaces the placeholder.
"""

from __future__ import annotations

import re
import uuid

from pg.core.errors import TivorError

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _status(status: str, workos_user_id: str) -> str:
    if status == "active" and workos_user_id.startswith("invite:"):
        return "invited"
    return status


def list_viewers(conn, client_id: str) -> list[dict]:
    rows = conn.execute(
        """SELECT v.id::text, v.email::text, v.status, v.workos_user_id, u.display_name, v.created_at
           FROM client_viewers v LEFT JOIN users u ON u.id = v.invited_by
           WHERE v.client_id = %s ORDER BY v.created_at""", (client_id,)).fetchall()
    return [{"id": vid, "email": email, "status": _status(status, wid), "invited_by": by or "",
             "invited_at": at.isoformat()} for vid, email, status, wid, by, at in rows]


def check_invite(conn, client_id: str, email: str) -> str:
    email = (email or "").strip()
    if not EMAIL.match(email):
        raise TivorError("invalid", "SCHEMA", "That email address does not look right.",
                         "Use the email address the person gave you.",
                         details={"field_errors": [{"field": "email", "problem": "not an email address"}]})
    if conn.execute("SELECT 1 FROM client_viewers WHERE client_id = %s AND email = %s",
                    (client_id, email)).fetchone():
        raise TivorError("invalid", "SCHEMA", "This person can already see this client's dashboard.",
                         "Pick someone else, or suspend and invite again.",
                         details={"field_errors": [{"field": "email", "problem": "already a viewer"}]})
    return email


def invite(conn, client_id: str, email: str, invited_by: str) -> dict:
    email = check_invite(conn, client_id, email)
    vid = str(uuid.uuid4())
    conn.execute("""INSERT INTO client_viewers (id, client_id, workos_user_id, email, invited_by)
                    VALUES (%s, %s, %s, %s, %s)""", (vid, client_id, f"invite:{vid}", email, invited_by))
    return {"viewer_id": vid, "email": email, "status": "invited", "email_sent": False,
            "note": "The viewer is added. Invite emails and the viewer sign-in page are not built yet, so nothing "
                    "was sent; tell the person yourself."}


def check_suspend(conn, client_id: str, viewer_id: str) -> tuple[str, str]:
    try:
        row = conn.execute("SELECT email::text, status FROM client_viewers WHERE id = %s::uuid AND client_id = %s",
                           (str(uuid.UUID(str(viewer_id))), client_id)).fetchone()
    except ValueError:
        row = None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That viewer was not found for this client.",
                         "List the viewers with pg_viewers_list and pick one.")
    if row[1] == "suspended":
        raise TivorError("changed", "VERSION_MOVED", "This viewer is already suspended.", "Nothing to do.")
    return row


def suspend(conn, client_id: str, viewer_id: str) -> dict:
    email, _ = check_suspend(conn, client_id, viewer_id)
    vid = str(uuid.UUID(str(viewer_id)))
    conn.execute("UPDATE client_viewers SET status = 'suspended' WHERE id = %s", (vid,))
    conn.execute("UPDATE web_sessions SET revoked_at = now() WHERE viewer_id = %s AND revoked_at IS NULL", (vid,))
    return {"viewer_id": vid, "email": email, "status": "suspended"}
