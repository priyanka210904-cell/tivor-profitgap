"""MCP server settings. URLs are harmless (defaults allowed); the signing secret is required (CLAUDE.md S1)."""

from __future__ import annotations

from pg.core.env import require_env, setting


def public_url() -> str:
    """The MCP endpoint URL. Tokens must name exactly this URL as their audience (03 §4.2, RFC 8707)."""
    return setting("MCP_PUBLIC_URL", "http://127.0.0.1:8001/mcp")


def issuer_url() -> str:
    """The authorization server (token `iss`). Local dev: the API, which hosts the thin Tivor authorization server
    (02 §7.5) at /oauth2/*. Staging/production: https://auth.<domain> (WorkOS AuthKit or the same thin server)."""
    return setting("MCP_ISSUER_URL", "http://127.0.0.1:8000")


def dev_jwt_secret() -> str:
    """Signing key of the HS256 dev token stub (PG_ENV local/test only). No default: missing means stop."""
    return require_env("DEV_JWT_SECRET")


def stateless() -> bool:
    """MCP_STATELESS=true: no MCP session state (02 §10; scales across instances without sticky routing).
    Default false for the MVP's single instance: confirm forms (elicitation) in Claude Code need the session
    (protocol 2025-11-25 has no back-channel without it). PROGRESS.md D28."""
    return setting("MCP_STATELESS", "false").lower() in ("1", "true", "yes")


# --- OAuth 2.1 (03 §4, 02 §7.5). Lifetimes are defaults the owner can change; the signing key has no default. ---

ACCESS_TTL_SECONDS = 600                      # access token: 10 minutes (03 §4.4)
CODE_TTL_SECONDS = 300                        # authorization code: 5 minutes, single use
REFRESH_IDLE_DAYS = 30                        # refresh token: 30 days idle ...
REFRESH_ABSOLUTE_DAYS = 90                    # ... 90 days absolute (03 §4.4)
CIMD_CACHE_HOURS = 24                         # CIMD documents cached 24 h (02 §7.5)
SCOPES_SUPPORTED = ("pg.read", "pg.task", "pg.prepare", "pg.commit", "pg.review", "pg.admin", "offline_access")
DEFAULT_SCOPE = "pg.read pg.task pg.prepare pg.commit pg.review offline_access"


def jwks_url() -> str:
    """Where the resource server fetches the authorization server's public keys. Default: <issuer>/oauth2/jwks
    (the thin Tivor AS and WorkOS AuthKit both serve it there)."""
    return setting("MCP_JWKS_URL", issuer_url().rstrip("/") + "/oauth2/jwks")


def oauth_signing_key_file() -> str:
    """PEM file with the ES256 (P-256) private key of the thin authorization server. Required, no default (S1).
    Make one: python -m services.mcp.oauth.keys create data/oauth-signing-key.pem"""
    return require_env("OAUTH_SIGNING_KEY_FILE")


def dev_tokens_allowed() -> bool:
    """The HS256 dev token stub is accepted only when PG_ENV is local or test."""
    from pg.auth.config import is_local

    return is_local()
