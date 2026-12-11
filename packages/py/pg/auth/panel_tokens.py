"""Panel tokens: the in-chat panels' key to the detail path (03 §9.4; 02 §19.2 Auth row; migration 0033).

    raw, row = issue(conn, user_id=..., scope="job:<id>", job_id=..., client_id=..., panel="ui://pg/whats-coming@1")
    holder = check(conn, raw)      # {"id", "user_id", "scope", "job_id", "client_id"} or None (unknown, expired,
                                   # or the person is no longer active)

5 minutes, read-only, one scope. Only the SHA-256 of the token is stored; the raw token travels once, in the tool
result's _meta, to the panel.
"""

from __future__ import annotations

import hashlib
import secrets

LIFETIME = "5 minutes"
PREFIX = "pt_"


def _hash(raw: str) -> bytes:
    return hashlib.sha256(raw.encode("utf-8")).digest()


def issue(conn, *, user_id: str, scope: str, panel: str, job_id: str | None = None, client_id: str | None = None,
          oauth_client_id: str | None = None) -> tuple[str, dict]:
    if (scope == "team") != (job_id is None) or (scope != "team" and scope != f"job:{job_id}"):
        raise ValueError(f"panel token scope {scope!r} does not match job {job_id!r}")
    raw = PREFIX + secrets.token_urlsafe(32)
    tid, expires = conn.execute(
        f"""INSERT INTO panel_tokens (token_hash, user_id, scope, job_id, client_id, panel, oauth_client_id,
                                      created_at, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, now(), now() + interval '{LIFETIME}')
            RETURNING id::text, expires_at""",
        (_hash(raw), user_id, scope, job_id, client_id, panel, oauth_client_id)).fetchone()
    return raw, {"id": tid, "expires_at": expires}


def check(conn, raw: str | None) -> dict | None:
    if not raw or not raw.startswith(PREFIX):
        return None
    row = conn.execute(
        """SELECT t.id::text, t.user_id::text, t.scope, t.job_id::text, t.client_id::text
           FROM panel_tokens t JOIN users u ON u.id = t.user_id
           WHERE t.token_hash = %s AND t.expires_at > now() AND u.status = 'active'""", (_hash(raw),)).fetchone()
    return dict(zip(("id", "user_id", "scope", "job_id", "client_id"), row)) if row else None
