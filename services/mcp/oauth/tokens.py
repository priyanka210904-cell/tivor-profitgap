"""Codes and tokens of the thin authorization server (03 §4.4; 02 §7.5).

- Authorization code: 256-bit random, single use, 5 minutes, bound to client, redirect URI, PKCE S256 challenge,
  scope and resource. Stored as SHA-256 only. A second use refuses and revokes what the first use issued.
- Access token: JWT, ES256, `aud` = the MCP URL, `iss` = the issuer, `sub`, `client_id`, `scope`, 10 minutes.
- Refresh token: 256-bit random, hash only, issued with `offline_access`. Rotating and one-time: each use returns a
  successor; a rotated (or revoked) token presented again revokes its whole family. 30 days idle, 90 days absolute.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta

import jwt

from pg.auth import clock
from services.mcp import settings
from services.mcp.oauth import keys


class GrantError(Exception):
    """Token request refused; `error` is the RFC 6749 error code, `reason` plain words for the audit log."""

    def __init__(self, error: str, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.error, self.reason, self.status = error, reason, status


@dataclass(frozen=True)
class Issued:
    user_id: str
    client_id: str
    scope: str
    resource: str
    family_id: str | None


def _hash(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def s256(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode().rstrip("=")


def valid_verifier(verifier: str | None) -> bool:
    """RFC 7636 §4.1: 43-128 characters of [A-Z a-z 0-9 - . _ ~]."""
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
    return bool(verifier) and 43 <= len(verifier) <= 128 and set(verifier) <= allowed


# ---------- authorization codes ----------

def create_code(conn, *, client_id: str, user_id: str, redirect_uri: str, code_challenge: str, scope: str,
                resource: str) -> str:
    code = secrets.token_urlsafe(32)
    now = clock.now()
    conn.execute(
        """INSERT INTO oauth_auth_codes (code_hash, client_id, user_id, redirect_uri, code_challenge, scope, resource,
                                         created_at, expires_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (_hash(code), client_id, user_id, redirect_uri, code_challenge, scope, resource, now,
         now + timedelta(seconds=settings.CODE_TTL_SECONDS)))
    return code


def redeem_code(conn, *, code: str, client_id: str, redirect_uri: str, verifier: str, resource: str) -> Issued:
    """Check and burn a code (any attempt uses it up). Raises GrantError."""
    row = conn.execute(
        """SELECT client_id, user_id::text, redirect_uri, code_challenge, scope, resource, expires_at, used_at,
                  family_id::text FROM oauth_auth_codes WHERE code_hash = %s FOR UPDATE""", (_hash(code),)).fetchone()
    if row is None:
        raise GrantError("invalid_grant", "unknown authorization code")
    c_client, user_id, c_redirect, challenge, scope, c_resource, expires_at, used_at, family = row
    now = clock.now()
    if used_at is not None:
        if family:                                    # replay: kill whatever the first use issued (RFC 6749 §4.1.2)
            revoke_family(conn, family)
        raise GrantError("invalid_grant", "authorization code used twice")
    conn.execute("UPDATE oauth_auth_codes SET used_at = %s WHERE code_hash = %s", (now, _hash(code)))
    if c_client != client_id:
        raise GrantError("invalid_grant", "authorization code belongs to another AI app")
    if now >= expires_at:
        raise GrantError("invalid_grant", "authorization code expired")
    if redirect_uri != c_redirect:
        raise GrantError("invalid_grant", "redirect address differs from the authorization request")
    if not valid_verifier(verifier) or not hmac.compare_digest(s256(verifier), challenge):
        raise GrantError("invalid_grant", "PKCE code verifier does not match")
    if resource != c_resource:
        raise GrantError("invalid_target", "resource differs from the authorization request")
    family_id = str(uuid.uuid4()) if "offline_access" in scope.split() else None
    if family_id:
        conn.execute("UPDATE oauth_auth_codes SET family_id = %s WHERE code_hash = %s", (family_id, _hash(code)))
    return Issued(user_id, client_id, scope, c_resource, family_id)


# ---------- access tokens ----------

def mint_access_token(user_id: str, client_id: str, scope: str, *, audience: str | None = None,
                      issuer: str | None = None, ttl_seconds: int | None = None,
                      signing_key: keys.SigningKey | None = None) -> str:
    key = signing_key or keys.load_signing_key()
    now = int(time.time())
    claims = {"iss": issuer or settings.issuer_url(), "aud": audience or settings.public_url(), "sub": user_id,
              "client_id": client_id, "scope": scope, "iat": now,
              "exp": now + (ttl_seconds if ttl_seconds is not None else settings.ACCESS_TTL_SECONDS),
              "jti": secrets.token_urlsafe(16)}
    return jwt.encode(claims, key.private_key, algorithm=keys.ALGORITHM, headers={"kid": key.kid, "typ": "at+jwt"})


# ---------- refresh tokens ----------

def issue_refresh(conn, issued: Issued, family_started_at=None) -> str:
    raw = secrets.token_urlsafe(32)
    now = clock.now()
    started = family_started_at or now
    expires = min(now + timedelta(days=settings.REFRESH_IDLE_DAYS),
                  started + timedelta(days=settings.REFRESH_ABSOLUTE_DAYS))
    conn.execute(
        """INSERT INTO refresh_tokens (token_hash, user_id, client_id, issued_at, expires_at, family_id,
                                       family_started_at, scope, resource)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (_hash(raw), issued.user_id, issued.client_id, now, expires, issued.family_id, started, issued.scope,
         issued.resource))
    return raw


def revoke_family(conn, family_id: str) -> None:
    conn.execute("UPDATE refresh_tokens SET revoked_at = %s WHERE family_id = %s AND revoked_at IS NULL",
                 (clock.now(), family_id))


def rotate_refresh(conn, raw: str, client_id: str) -> tuple[Issued, str]:
    """Use a refresh token once: returns (grant, successor). Reuse of a rotated token revokes the family."""
    row = conn.execute(
        """SELECT r.user_id::text, r.client_id, r.expires_at, r.revoked_at, r.rotated_at, r.family_id::text,
                  r.family_started_at, r.scope, r.resource, u.status
             FROM refresh_tokens r JOIN users u ON u.id = r.user_id WHERE r.token_hash = %s FOR UPDATE OF r""",
        (_hash(raw),)).fetchone()
    if row is None:
        raise GrantError("invalid_grant", "unknown refresh token")
    user_id, r_client, expires_at, revoked_at, rotated_at, family, started, scope, resource, user_status = row
    now = clock.now()
    if r_client != client_id:
        raise GrantError("invalid_grant", "refresh token belongs to another AI app")
    if rotated_at is not None or revoked_at is not None:
        if family:
            revoke_family(conn, family)
        raise GrantError("invalid_grant", "refresh token already used or revoked; its sign-in is now revoked")
    if now >= expires_at:
        raise GrantError("invalid_grant", "refresh token expired")
    if user_status != "active":
        if family:
            revoke_family(conn, family)
        raise GrantError("invalid_grant", "person is not an active Tivor user")
    conn.execute("UPDATE refresh_tokens SET rotated_at = %s, last_used_at = %s, revoked_at = %s WHERE token_hash = %s",
                 (now, now, now, _hash(raw)))
    issued = Issued(user_id, client_id, scope, resource, family)
    return issued, issue_refresh(conn, issued, family_started_at=started)


def revoke_refresh(conn, raw: str, client_id: str | None) -> None:
    """RFC 7009: revoke one refresh token (and its family). Unknown tokens are ignored."""
    row = conn.execute("SELECT client_id, family_id::text FROM refresh_tokens WHERE token_hash = %s",
                       (_hash(raw),)).fetchone()
    if row is None or (client_id and row[0] != client_id):
        return
    if row[1]:
        revoke_family(conn, row[1])
    else:
        conn.execute("UPDATE refresh_tokens SET revoked_at = %s WHERE token_hash = %s AND revoked_at IS NULL",
                     (clock.now(), _hash(raw)))
