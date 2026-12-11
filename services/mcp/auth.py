"""Token checks for the MCP server, the OAuth 2.1 resource server (03 §4.2–4.5).

The SDK serves the Protected Resource Metadata and answers 401 + WWW-Authenticate; this verifier decides
whether a bearer token is good. Every refusal is an audit row (CLAUDE.md S4).

- Real tokens: ES256 (or RS256) JWTs from the authorization server (the thin Tivor AS of 02 §7.5 locally, WorkOS
  AuthKit or the same thin AS later), checked against its public keys fetched from MCP_JWKS_URL.
- Dev tokens (HS256, `python app.py token`): accepted only when PG_ENV is local or test.
- No passthrough (03 §4.2): the token is only ever decoded here. It is never sent anywhere; the JWKS fetch
  carries no credentials.
"""

from __future__ import annotations

import threading

import anyio
import jwt
from mcp.server.auth.provider import AccessToken

from pg.audit import append_now
from pg.db.connect import connect
from services.mcp import settings
from services.mcp.dev_tokens import ALGORITHM as DEV_ALGORITHM

ASYMMETRIC = ("ES256", "RS256")
_jwks_lock = threading.Lock()
_jwks_clients: dict[str, jwt.PyJWKClient] = {}


class Refused(Exception):
    """A token was refused; `reason` is plain words for the audit log."""

    def __init__(self, reason: str, client_id: str | None = None) -> None:
        super().__init__(reason)
        self.reason, self.client_id = reason, client_id


def check_token(token: str) -> AccessToken:
    """Verify signature, iss, aud, exp; refuse unknown or unapproved AI apps and suspended people."""
    try:
        alg = jwt.get_unverified_header(token).get("alg")
        if alg in ASYMMETRIC:
            key, algorithms = _jwks_client().get_signing_key_from_jwt(token).key, [alg]
        elif alg == DEV_ALGORITHM:
            if not settings.dev_tokens_allowed():
                raise Refused("dev tokens are accepted only in local development")
            key, algorithms = settings.dev_jwt_secret(), [DEV_ALGORITHM]
        else:
            raise Refused("token is not signed in a way Tivor accepts")
        claims = jwt.decode(
            token, key, algorithms=algorithms,
            audience=settings.public_url(), issuer=settings.issuer_url(),
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except jwt.PyJWKClientError as exc:
        raise Refused(f"could not check the token signature ({type(exc).__name__})")
    except jwt.ExpiredSignatureError:
        raise Refused("token expired")
    except jwt.InvalidAudienceError:
        raise Refused("token was made for a different server")
    except jwt.InvalidIssuerError:
        raise Refused("token came from an unknown sign-in server")
    except jwt.InvalidTokenError as exc:
        raise Refused(f"token is not valid ({type(exc).__name__})")

    client_id = claims.get("client_id")
    if not client_id:
        raise Refused("token names no AI app")
    with connect() as conn:
        app = conn.execute("SELECT status FROM oauth_clients WHERE client_id = %s", (client_id,)).fetchone()
        if app is None:
            raise Refused("AI app is not registered with Tivor", client_id)
        if app[0] != "approved":
            raise Refused(f"AI app is {app[0]}; an admin must approve it in Settings > Team", client_id)
        person = conn.execute("SELECT status FROM users WHERE id = %s", (claims["sub"],)).fetchone()
        if person is None or person[0] != "active":
            raise Refused("person is not an active Tivor user", client_id)

    return AccessToken(
        token=token, client_id=client_id, scopes=claims.get("scope", "").split(),
        expires_at=claims["exp"], resource=claims["aud"], subject=claims["sub"], claims=claims,
    )


def _jwks_client() -> jwt.PyJWKClient:
    """One cached key set per JWKS URL (keys cached 5 minutes; an unknown kid triggers one refetch)."""
    url = settings.jwks_url()
    with _jwks_lock:
        client = _jwks_clients.get(url)
        if client is None:
            client = _jwks_clients[url] = jwt.PyJWKClient(url, cache_keys=True, lifespan=300, timeout=5)
        return client


def reset_jwks_cache() -> None:
    with _jwks_lock:
        _jwks_clients.clear()


class OAuthTokenVerifier:
    """TokenVerifier for the MCP SDK. Returns None (→ 401) for every refused token, after auditing it."""

    async def verify_token(self, token: str) -> AccessToken | None:
        return await anyio.to_thread.run_sync(_verify_sync, token)


DevTokenVerifier = OAuthTokenVerifier          # old name, kept for existing imports


def _verify_sync(token: str) -> AccessToken | None:
    try:
        return check_token(token)
    except Refused as refusal:
        append_now(actor_kind="system", channel="mcp", action="auth.token", outcome="refused",
                   oauth_client_id=refusal.client_id, reason=refusal.reason)
        return None
