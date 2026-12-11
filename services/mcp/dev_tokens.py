"""Dev token stub: signed tokens with the same claims a WorkOS access token carries (03 §4.4).

Local development only: the MCP server accepts these HS256 tokens only when PG_ENV is local or test. Real
sign-in is OAuth 2.1 (services/mcp/oauth, the thin authorization server; WorkOS AuthKit later), same claims.

    python -m services.mcp.dev_tokens --user analyst@tivor.local [--client <id>]   (default: services/mcp/dev_config.json)
"""

from __future__ import annotations

import argparse
import time

import jwt

from pg.db.connect import connect
from services.mcp import settings

ALGORITHM = "HS256"
DEFAULT_TTL_SECONDS = 600          # 10 minutes (03 §4.4)
DEFAULT_SCOPES = ("pg.read", "pg.task", "pg.prepare", "pg.commit", "pg.review", "offline_access")


def mint_dev_token(email: str, client_id: str, *, ttl_seconds: int = DEFAULT_TTL_SECONDS,
                   scopes: tuple[str, ...] = DEFAULT_SCOPES, audience: str | None = None,
                   issuer: str | None = None) -> str:
    secret = settings.dev_jwt_secret()          # refuses before anything else if the secret is missing
    with connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()
    if row is None:
        raise SystemExit(f"No user with email {email}. Run: python app.py seed")
    now = int(time.time())
    claims = {
        "iss": issuer or settings.issuer_url(),
        "aud": audience or settings.public_url(),
        "sub": str(row[0]),
        "client_id": client_id,
        "scope": " ".join(scopes),
        "iat": now,
        "exp": now + ttl_seconds,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def main() -> None:
    parser = argparse.ArgumentParser(description="Print a dev token for the local MCP server.")
    parser.add_argument("--user", default="analyst@tivor.local")
    from services.mcp.dev_config import DEV_CLIENT

    parser.add_argument("--client", default=DEV_CLIENT)
    parser.add_argument("--ttl", type=int, default=DEFAULT_TTL_SECONDS, help="lifetime in seconds")
    args = parser.parse_args()
    print(mint_dev_token(args.user, args.client, ttl_seconds=args.ttl))


if __name__ == "__main__":
    main()
