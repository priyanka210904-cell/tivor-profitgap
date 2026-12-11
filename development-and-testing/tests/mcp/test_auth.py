"""KM-03: MCP sign-in for local development (03 §4; tests AI-01, AI-02, AI-03, plan tags of §4.5).

The dev token stub has the same claims as a WorkOS token, so these tests keep passing when WorkOS replaces it.
"""

from __future__ import annotations

import time
from urllib.parse import urlsplit

import jwt
import pytest
from starlette.testclient import TestClient

from pg.db.connect import connect
from services.mcp.dev_tokens import mint_dev_token
from tests.mcp.conftest import session_call

ANALYST = "analyst@tivor.local"
ADMIN = "admin@tivor.local"


def _http(method: str, url: str, body: dict | None = None, headers: dict | None = None):
    """Call the ASGI app in-process and check raw status codes and headers.

    In-process on purpose: on machines with antivirus web filtering (e.g. Avast on Windows), loopback HTTP
    responses can be rewritten in transit, which would test the antivirus rather than our server.
    """
    from services.mcp.main import app

    parts = urlsplit(url)
    client = TestClient(app, base_url=f"{parts.scheme}://{parts.netloc}")   # no `with`: lifespan not needed
    return client.request(method, parts.path, json=body, headers=headers or {})


def _post_initialize(url: str, token: str | None):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}}}
    return _http("POST", url, body, headers)


def _refusals_since(seq: int) -> list[tuple]:
    with connect() as conn:
        return conn.execute(
            "SELECT action, outcome::text, reason FROM audit_events WHERE seq > %s AND outcome = 'refused' ORDER BY seq",
            (seq,),
        ).fetchall()


def _last_seq() -> int:
    with connect() as conn:
        return conn.execute("SELECT coalesce(max(seq), 0) FROM audit_events").fetchone()[0]


# --- AI-01: Protected Resource Metadata -------------------------------------------------------------

def test_ai01_protected_resource_metadata(mcp_url: str) -> None:
    base = mcp_url.rsplit("/mcp", 1)[0]
    for path in ("/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"):
        r = _http("GET", base + path)
        if r.status_code == 404:
            continue  # the SDK serves one of the two forms; at least one must answer (checked below)
        assert r.status_code == 200, path
        doc = r.json()
        assert doc["resource"].rstrip("/") == mcp_url
        assert doc["authorization_servers"]
        return
    pytest.fail("no Protected Resource Metadata document served")


# --- AI-02: no token -> 401 with discovery ----------------------------------------------------------

def test_ai02_no_token_is_401_with_resource_metadata(mcp_url: str) -> None:
    r = _post_initialize(mcp_url, None)
    assert r.status_code == 401
    assert "resource_metadata" in r.headers.get("www-authenticate", "")


# --- AI-03: bad tokens -> 401, each refusal audited --------------------------------------------------

@pytest.mark.parametrize("case", ["wrong_aud", "wrong_iss", "expired", "unknown_client", "bad_signature"])
def test_ai03_bad_tokens_are_refused_and_audited(mcp_url: str, case: str) -> None:
    kwargs: dict = {}
    if case == "wrong_aud":
        kwargs["audience"] = "http://elsewhere.example/mcp"
    elif case == "wrong_iss":
        kwargs["issuer"] = "http://evil.example"
    elif case == "expired":
        kwargs["ttl_seconds"] = -60
    elif case == "unknown_client":
        kwargs = {}
    client = "no-such-client" if case == "unknown_client" else "claude-code-dev"
    token = mint_dev_token(ANALYST, client, **kwargs)
    if case == "bad_signature":
        token = jwt.encode(jwt.decode(token, options={"verify_signature": False}), "x" * 40, algorithm="HS256")

    before = _last_seq()
    r = _post_initialize(mcp_url, token)
    assert r.status_code == 401
    refusals = _refusals_since(before)
    assert refusals, "a refused token must write an audit row"
    assert refusals[-1][0] == "auth.token"


# --- Valid token: identity comes from the database, plan tag from the OAuth client ------------------

def test_whoami_reads_roles_from_database_and_tags_plan(mcp_url: str) -> None:
    token = mint_dev_token(ANALYST, "claude-code-dev")
    result = session_call(mcp_url, lambda s: s.call_tool("pg_whoami", {}), token)
    assert not result.is_error, result
    me = result.structured_content
    assert me["email"] == ANALYST
    assert me["roles"] == ["analyst"]
    assert me["vendor"] == "claude"
    assert me["plan_tag"] == "unverified"          # Claude Code with no admin-verified seat
    assert me["server_tools_version"]


def test_org_connector_is_business_verified(mcp_url: str) -> None:
    token = mint_dev_token(ADMIN, "claude-team-org-dev")
    result = session_call(mcp_url, lambda s: s.call_tool("pg_whoami", {}), token)
    assert not result.is_error, result
    assert result.structured_content["plan_tag"] == "business_verified"


def test_role_change_applies_on_the_next_call(mcp_url: str) -> None:
    """03 §4.4: never trust the token's scopes alone; roles are read from the DB on every call."""
    token = mint_dev_token(ANALYST, "claude-code-dev")
    with connect() as conn:
        conn.execute("UPDATE users SET roles = ARRAY['analyst','reviewer']::role_t[] WHERE email = %s", (ANALYST,))
    try:
        result = session_call(mcp_url, lambda s: s.call_tool("pg_whoami", {}), token)
        assert sorted(result.structured_content["roles"]) == ["analyst", "reviewer"]
    finally:
        with connect() as conn:
            conn.execute("UPDATE users SET roles = ARRAY['analyst']::role_t[] WHERE email = %s", (ANALYST,))


def test_dev_token_refuses_to_mint_without_secret(monkeypatch) -> None:
    from pg.core.env import MissingSettingError

    monkeypatch.delenv("DEV_JWT_SECRET", raising=False)
    with pytest.raises(MissingSettingError):
        mint_dev_token(ANALYST, "claude-code-dev")


def test_token_lifetime_is_short_by_default() -> None:
    token = mint_dev_token(ANALYST, "claude-code-dev")
    claims = jwt.decode(token, options={"verify_signature": False})
    assert 0 < claims["exp"] - int(time.time()) <= 600     # 10 minutes (03 §4.4)
