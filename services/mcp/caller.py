"""Who is calling: the person, their current roles, the AI app and its plan tag (03 §4.4–4.6).

Roles and client memberships are read from the database on every call, never from the token alone,
because a role may change after the token was issued. Vendor and plan tag come from the AI app's
registration, never from what the model says.
"""

from __future__ import annotations

from dataclasses import dataclass

from mcp.server.auth.middleware.auth_context import get_access_token

from pg.core.errors import TivorError
from pg.db.connect import connect

BUSINESS_PLANS = ("claude_team", "claude_enterprise", "chatgpt_business", "chatgpt_enterprise")


@dataclass(frozen=True)
class Caller:
    user_id: str
    email: str
    display_name: str
    roles: tuple[str, ...]
    oauth_client_id: str
    vendor: str | None
    plan_tag: str                      # business_verified | business_declared | unverified
    client_ids: tuple[str, ...]        # clients this person may see

    def has_role(self, *roles: str) -> bool:
        return any(r in self.roles for r in roles)


def current_caller() -> Caller:
    token = get_access_token()
    if token is None or not token.subject:
        raise TivorError("session_expired", "SESSION_EXPIRED", "You are not signed in to Tivor.",
                         "Reconnect Tivor in your AI app.")
    return load_caller(token.subject, token.client_id)


def load_caller(user_id: str, oauth_client_id: str) -> Caller:
    with connect() as conn:
        user = conn.execute(
            "SELECT id, email, display_name, roles::text[], status FROM users WHERE id = %s", (user_id,)
        ).fetchone()
        if user is None or user[4] != "active":
            raise TivorError("session_expired", "SESSION_EXPIRED", "This Tivor account is not active.",
                             "Ask an admin to check your account.")
        app = conn.execute(
            "SELECT vendor::text, org_connector FROM oauth_clients WHERE client_id = %s", (oauth_client_id,)
        ).fetchone()
        vendor, org_connector = (app[0], app[1]) if app else (None, False)
        _refuse_after_disconnect(conn, user_id, oauth_client_id)
        _record_connection(conn, user_id, oauth_client_id, vendor, org_connector)
        plan_tag = _plan_tag(conn, user_id, vendor, oauth_client_id, org_connector)
        roles = tuple(user[3])
        clients = visible_clients(conn, user_id)
    return Caller(user_id=str(user[0]), email=user[1], display_name=user[2], roles=roles,
                  oauth_client_id=oauth_client_id, vendor=vendor, plan_tag=plan_tag,
                  client_ids=clients)


def _refuse_after_disconnect(conn, user_id: str, oauth_client_id: str) -> None:
    """`pg_disconnect` / `ai.disconnect` revoke the app's refresh tokens, but an access token already issued stays
    valid until it expires. Refuse it: an app whose refresh tokens were all revoked is disconnected until the person
    signs in again (a new, unrevoked refresh token). Dev tokens issue no refresh tokens, so they are not affected."""
    row = conn.execute(
        """SELECT count(*), count(*) FILTER (WHERE revoked_at IS NULL) FROM refresh_tokens
           WHERE user_id = %s AND client_id = %s""", (user_id, oauth_client_id)).fetchone()
    if row[0] > 0 and row[1] == 0:
        raise TivorError("session_expired", "SESSION_EXPIRED", "This AI app was disconnected from Tivor.",
                         "Reconnect Tivor in your AI app.")


def _record_connection(conn, user_id: str, oauth_client_id: str, vendor: str | None, org_connector: bool) -> None:
    """Settings → My AI helper lists this connection (03 §4.5). At most one write a minute per person and app.
    A disconnected app stays disconnected until the person signs in again: only a sign-in made since then (an
    unrevoked refresh token) brings it back, never a request on the old sign-in (a dev token has no refresh token, so
    it stays out; a new one from worker-setup reconnects it there)."""
    row = conn.execute(
        """SELECT status, last_seen_at > now() - interval '60 seconds' FROM ai_connections
           WHERE user_id = %s AND oauth_client_id = %s ORDER BY last_seen_at DESC NULLS LAST LIMIT 1""",
        (user_id, oauth_client_id)).fetchone()
    if row is not None and row[0] != "connected" and not conn.execute(
            "SELECT 1 FROM refresh_tokens WHERE user_id = %s AND client_id = %s AND revoked_at IS NULL",
            (user_id, oauth_client_id)).fetchone():
        return
    if row is None or row[0] != "connected" or not row[1]:
        from services.api.routes.ai import record_connection

        record_connection(conn, user_id, oauth_client_id, vendor,
                          "business_verified" if org_connector else "unverified")


def _plan_tag(conn, user_id: str, vendor: str | None, oauth_client_id: str, org_connector: bool) -> str:
    """03 §4.5: org connector → business_verified; else the admin-verified seat record decides."""
    if org_connector:
        return "business_verified"
    row = conn.execute(
        """SELECT plan_declared::text, plan_verified_by FROM ai_connections
           WHERE user_id = %s AND oauth_client_id = %s AND status = 'connected'""",
        (user_id, oauth_client_id),
    ).fetchone()
    if row is None or row[0] not in BUSINESS_PLANS:
        return "unverified"
    return "business_verified" if row[1] is not None else "business_declared"


def visible_clients(conn, user_id: str) -> tuple[str, ...]:
    """The clients this person may see, by the database's own rule `can_see_client()` (02 §5.3)."""
    conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
    rows = conn.execute(
        "SELECT id::text FROM clients WHERE status = 'active' AND can_see_client(id) ORDER BY code"
    ).fetchall()
    return tuple(r[0] for r in rows)


def require_client(conn, caller: Caller, client_id: str) -> None:
    """Refuse (NOT_MEMBER) unless the caller may see this client (03 §5.4 rule 2)."""
    if str(client_id) not in visible_clients(conn, caller.user_id):
        raise TivorError("refused", "NOT_MEMBER", "You are not on this client's team.",
                         "Ask an admin to add you to the client, or pick one of your own jobs.")
