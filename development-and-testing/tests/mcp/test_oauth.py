"""Phase 3 part A: OAuth 2.1 for the MCP server with the thin Tivor authorization server (02 §7.5, 03 §4).

The authorization server (AS) runs inside the API (services/api/routes/oauth.py); the MCP server is the resource
server (services/mcp/auth.py) and checks the AS's ES256 tokens through its public keys (JWKS). Covers AT-3.1
(unregistered client and wrong audience -> 401) plus the 03 §4.2 rules: PKCE S256 only, `iss` in the authorization
response, audience binding, refresh rotation, pending registrations, no token passthrough.

Synthetic people only; their passwords and code secrets are made fresh by the dev login stub (never hardcoded).
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
import pytest
import uvicorn
from fastapi.testclient import TestClient

from pg.db.connect import connect
from tests.mcp.conftest import session_call

REPO = Path(__file__).resolve().parents[3]
PEOPLE = {
    "worker": ("00000000-0000-4000-8000-00000000a311", "oauth-worker@tivor.local", ["analyst"]),
    "admin": ("00000000-0000-4000-8000-00000000a312", "oauth-admin@tivor.local", ["admin"]),
}
LOOPBACK = "http://127.0.0.1:53682/callback"          # Claude Code picks any free port (RFC 8252)


# ---------- fixtures ----------

class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def advance(self, **delta) -> None:
        self.now = self.now + timedelta(**delta)

    def unix(self) -> int:
        return int(self.now.timestamp())


@pytest.fixture(scope="module")
def signing_key_file(tmp_path_factory) -> str:
    """A fresh ES256 key for this run, made by the same command an operator uses (no key is checked in)."""
    from services.mcp.oauth import keys

    path = tmp_path_factory.mktemp("oauth") / "signing-key.pem"
    keys.create_key_file(path)
    return str(path)


@pytest.fixture(scope="module")
def auth_server(mcp_url, signing_key_file) -> str:
    """The API (with the authorization server) on a real port, so the MCP server can fetch its JWKS."""
    saved = {k: os.environ.get(k) for k in ("OAUTH_SIGNING_KEY_FILE", "MCP_JWKS_URL", "PG_ENV")}
    os.environ["OAUTH_SIGNING_KEY_FILE"] = signing_key_file
    os.environ["PG_ENV"] = "local"
    if not os.environ.get("WEB_SESSION_SECRET"):
        os.environ["WEB_SESSION_SECRET"] = secrets.token_urlsafe(48)
    from services.api.main import app

    with socket_port() as port:
        pass
    os.environ["MCP_JWKS_URL"] = f"http://127.0.0.1:{port}/oauth2/jwks"
    from services.mcp import auth as rs

    rs.reset_jwks_cache()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            pytest.fail("API (authorization server) did not start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    rs.reset_jwks_cache()


class socket_port:
    def __enter__(self) -> int:
        import socket

        self.s = socket.socket()
        self.s.bind(("127.0.0.1", 0))
        return self.s.getsockname()[1]

    def __exit__(self, *exc) -> None:
        self.s.close()


@pytest.fixture
def clock():
    """Injectable sign-in clock (02 §16.5): each test gets its own 30-second code window, so codes never clash."""
    from pg.auth import clock as auth_clock

    base = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=secrets.randbelow(3000) + 1)
    base = base - timedelta(seconds=int(base.timestamp()) % 30)
    c = Clock(base)
    auth_clock.set_clock(lambda: c.now)
    yield c
    auth_clock.set_clock(None)


@pytest.fixture
def people(clock):
    from pg.auth import dev_stub

    out = {}
    with connect() as conn:
        for name, (uid, email, roles) in PEOPLE.items():
            conn.execute(
                """INSERT INTO users (id, workos_user_id, email, display_name, roles, working_hours)
                   VALUES (%s, %s, %s, %s, %s::role_t[], '{"tz":"UTC","start":"00:00","end":"23:59"}')
                   ON CONFLICT (id) DO UPDATE SET roles = EXCLUDED.roles, status = 'active'""",
                (uid, f"dev_{uid}", email, f"OAuth test {name}", roles))
            password, secret = dev_stub.provision(conn, uid)
            out[name] = {"id": uid, "email": email, "password": password, "secret": secret}
    return out


@pytest.fixture
def api(auth_server):
    from services.api.main import app

    return TestClient(app, base_url=auth_server, follow_redirects=False)


# ---------- helpers ----------

def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def code_now(person, clock, steps: int = 0) -> str:
    from pg.auth.totp import code_at

    return code_at(person["secret"], clock.unix() + 30 * steps)


def auth_params(client_id: str, challenge: str, *, redirect_uri: str = LOOPBACK, method: str = "S256",
                scope: str = "pg.read pg.task offline_access", resource: str | None = None, state: str = "st-1"):
    from services.mcp import settings

    params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
              "code_challenge": challenge, "code_challenge_method": method, "scope": scope, "state": state,
              "resource": resource or settings.public_url()}
    return {k: v for k, v in params.items() if v is not None}


def authorize(api, person, clock, client_id: str, challenge: str, **kw):
    """Open the sign-in page, then sign in with password + code and press Allow. Returns the final response."""
    params = auth_params(client_id, challenge, **kw)
    page = api.get("/oauth2/authorize?" + urlencode(params))
    if page.status_code != 200:
        return page
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)
    assert csrf, "the sign-in page must carry a form token"
    clock.advance(seconds=30)                      # a fresh 30-second window: a code is good only once
    form = params | {"csrf": csrf.group(1), "email": person["email"], "password": person["password"],
                     "code": code_now(person, clock), "decision": "allow"}
    return api.post("/oauth2/authorize", data=form)


def code_from(r) -> dict:
    assert r.status_code in (302, 303), (r.status_code, r.text[:400])
    loc = r.headers["location"]
    q = {k: v[0] for k, v in parse_qs(urlsplit(loc).query).items()}
    return {"location": loc, **q}


def exchange(api, code: str, verifier: str, *, client_id: str = "claude-code-dev", redirect_uri: str = LOOPBACK,
             resource: str | None = None, extra: dict | None = None):
    from services.mcp import settings

    form = {"grant_type": "authorization_code", "code": code, "code_verifier": verifier, "client_id": client_id,
            "redirect_uri": redirect_uri, "resource": resource or settings.public_url()} | (extra or {})
    return api.post("/oauth2/token", data=form)


def refresh(api, token: str, client_id: str = "claude-code-dev", extra: dict | None = None):
    return api.post("/oauth2/token", data={"grant_type": "refresh_token", "refresh_token": token,
                                           "client_id": client_id} | (extra or {}))


def full_flow(api, person, clock, client_id: str = "claude-code-dev", scope: str = "pg.read pg.task offline_access",
              extra: dict | None = None) -> dict:
    verifier, challenge = pkce()
    got = code_from(authorize(api, person, clock, client_id, challenge, scope=scope))
    r = exchange(api, got["code"], verifier, client_id=client_id, extra=extra)
    assert r.status_code == 200, r.text
    return r.json()


def whoami(mcp_url: str, token: str):
    return session_call(mcp_url, lambda s: s.call_tool("pg_whoami", {}), token)


def initialize_status(mcp_url: str, token: str) -> int:
    """Raw `initialize` over real HTTP to the running MCP server (not an in-process client: a successful
    initialize opens a session on the server's own event loop)."""
    import httpx

    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
    r = httpx.post(mcp_url, json=body, timeout=30, headers={"Authorization": f"Bearer {token}",
                                                            "Accept": "application/json, text/event-stream"})
    return r.status_code


def admin_session(api, person, clock) -> dict:
    """Sign the admin in on the web (part B's dev login) and return the CSRF header for admin calls."""
    r = api.get("/api/csrf")
    h = {"X-CSRF-Token": r.json()["csrf_token"]}
    r = api.post("/api/auth/password", headers=h, json={"email": person["email"], "password": person["password"]})
    assert r.status_code == 200, r.text
    clock.advance(seconds=30)
    r = api.post("/api/auth/totp", headers=h, json={"pending_token": r.json()["pending_token"],
                                                    "code": code_now(person, clock)})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def last_seq() -> int:
    with connect() as conn:
        return conn.execute("SELECT coalesce(max(seq), 0) FROM audit_events").fetchone()[0]


def audit_since(seq: int, action_prefix: str) -> list[tuple]:
    with connect() as conn:
        return conn.execute("SELECT action, outcome::text, reason, oauth_client_id FROM audit_events "
                            "WHERE seq > %s AND action LIKE %s ORDER BY seq", (seq, action_prefix + "%")).fetchall()


def register(api, redirect_uris=(LOOPBACK,), name: str = "Some new AI app"):
    return api.post("/oauth2/register", json={"client_name": name, "redirect_uris": list(redirect_uris),
                                              "grant_types": ["authorization_code", "refresh_token"],
                                              "response_types": ["code"], "token_endpoint_auth_method": "none"})


# ---------- discovery ----------

def test_metadata_and_jwks(api):
    from services.mcp import settings

    for path in ("/.well-known/oauth-authorization-server", "/.well-known/openid-configuration"):
        r = api.get(path)
        assert r.status_code == 200, path
        doc = r.json()
        assert doc["issuer"] == settings.issuer_url()
        assert doc["code_challenge_methods_supported"] == ["S256"]
        assert doc["authorization_response_iss_parameter_supported"] is True
        assert doc["response_types_supported"] == ["code"]
        assert {"authorization_code", "refresh_token"} <= set(doc["grant_types_supported"])
        for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint", "revocation_endpoint",
                    "jwks_uri"):
            assert doc[key].startswith(settings.issuer_url()), key
    keys = api.get("/oauth2/jwks").json()["keys"]
    assert keys and all(k["kty"] == "EC" and k["crv"] == "P-256" and k["kid"] and "d" not in k for k in keys)


# ---------- the full flow ----------

def test_full_code_pkce_flow_token_accepted_by_mcp(api, people, clock, mcp_url):
    from services.mcp import settings

    verifier, challenge = pkce()
    before = last_seq()
    got = code_from(authorize(api, people["worker"], clock, "claude-code-dev", challenge, state="xyz"))
    assert got["location"].startswith(LOOPBACK)
    assert got["state"] == "xyz"
    assert got["iss"] == settings.issuer_url()                     # RFC 9207

    r = exchange(api, got["code"], verifier)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "Bearer" and body["expires_in"] == 600 and body["refresh_token"]
    assert r.headers.get("cache-control") == "no-store"
    head = jwt.get_unverified_header(body["access_token"])
    assert head["alg"] == "ES256" and head["kid"]
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    assert claims["aud"] == settings.public_url() and claims["iss"] == settings.issuer_url()
    assert claims["sub"] == people["worker"]["id"] and claims["client_id"] == "claude-code-dev"
    assert claims["exp"] - claims["iat"] == 600                     # 10 minutes (03 §4.4)

    result = whoami(mcp_url, body["access_token"])
    assert not result.is_error, result
    assert result.structured_content["email"] == people["worker"]["email"]
    assert result.structured_content["vendor"] == "claude"          # from the client row, never the model
    assert result.structured_content["plan_tag"] == "unverified"
    actions = [a[0] for a in audit_since(before, "oauth.")]
    assert "oauth.authorize" in actions and "oauth.token" in actions


def test_wrong_verifier_refused_and_code_burned(api, people, clock):
    verifier, challenge = pkce()
    got = code_from(authorize(api, people["worker"], clock, "claude-code-dev", challenge))
    r = exchange(api, got["code"], "wrong-" + verifier)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    r = exchange(api, got["code"], verifier)                        # one try per code
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


@pytest.mark.parametrize("method", ["plain", None])
def test_pkce_s256_is_required(api, people, clock, method):
    verifier, challenge = pkce()
    params = auth_params("claude-code-dev", verifier if method == "plain" else challenge, method=method)
    if method is None:
        params.pop("code_challenge")
    r = api.get("/oauth2/authorize?" + urlencode(params))
    got = code_from(r)
    assert got["error"] == "invalid_request" and "code" not in got


def test_code_reuse_refused_and_revokes_its_tokens(api, people, clock):
    verifier, challenge = pkce()
    got = code_from(authorize(api, people["worker"], clock, "claude-code-dev", challenge))
    first = exchange(api, got["code"], verifier)
    assert first.status_code == 200
    again = exchange(api, got["code"], verifier)
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant"
    r = refresh(api, first.json()["refresh_token"])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_code_expires(api, people, clock):
    verifier, challenge = pkce()
    got = code_from(authorize(api, people["worker"], clock, "claude-code-dev", challenge))
    clock.advance(minutes=6)
    r = exchange(api, got["code"], verifier)
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_redirect_uri_must_match_registration(api, people, clock):
    verifier, challenge = pkce()
    r = api.get("/oauth2/authorize?" + urlencode(auth_params("claude-code-dev", challenge,
                                                              redirect_uri="https://evil.example/cb")))
    assert r.status_code == 400 and "location" not in r.headers      # never redirect to an unknown address
    got = code_from(authorize(api, people["worker"], clock, "claude-code-dev", challenge,
                              redirect_uri="http://127.0.0.1:61000/callback"))   # any loopback port is fine
    r = exchange(api, got["code"], verifier, redirect_uri=LOOPBACK)  # must repeat the same redirect_uri
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_wrong_password_or_code_gets_no_code(api, people, clock):
    verifier, challenge = pkce()
    params = auth_params("claude-code-dev", challenge)
    page = api.get("/oauth2/authorize?" + urlencode(params))
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    form = params | {"csrf": csrf, "email": people["worker"]["email"], "password": "not-the-password",
                     "code": code_now(people["worker"], clock), "decision": "allow"}
    r = api.post("/oauth2/authorize", data=form)
    assert r.status_code == 401 and "location" not in r.headers
    form["password"] = people["worker"]["password"]
    form["csrf"] = "forged"
    r = api.post("/oauth2/authorize", data=form)
    assert r.status_code == 400 and "location" not in r.headers


def test_cancel_returns_access_denied_with_iss(api, people, clock):
    from services.mcp import settings

    verifier, challenge = pkce()
    params = auth_params("claude-code-dev", challenge)
    page = api.get("/oauth2/authorize?" + urlencode(params))
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    got = code_from(api.post("/oauth2/authorize", data=params | {"csrf": csrf, "decision": "cancel"}))
    assert got["error"] == "access_denied" and got["iss"] == settings.issuer_url() and "code" not in got


# ---------- AT-3.1: audience, issuer, signature ----------

def test_at31_wrong_audience_refused(api, people, clock, mcp_url):
    verifier, challenge = pkce()
    got = code_from(authorize(api, people["worker"], clock, "claude-code-dev", challenge))
    r = exchange(api, got["code"], verifier, resource="http://elsewhere.example/mcp")
    assert r.status_code == 400 and r.json()["error"] == "invalid_target"

    from services.mcp.oauth import tokens

    bad = tokens.mint_access_token(people["worker"]["id"], "claude-code-dev", "pg.read",
                                   audience="http://elsewhere.example/mcp")
    before = last_seq()
    assert initialize_status(mcp_url, bad) == 401
    assert any(a[0] == "auth.token" and a[1] == "refused" for a in audit_since(before, "auth.token"))


def test_at31_wrong_issuer_refused(auth_server, people, mcp_url):
    from services.mcp.oauth import tokens

    bad = tokens.mint_access_token(people["worker"]["id"], "claude-code-dev", "pg.read",
                                   issuer="http://evil.example")
    assert initialize_status(mcp_url, bad) == 401


def test_token_signed_with_another_key_refused(auth_server, people, mcp_url):
    from cryptography.hazmat.primitives.asymmetric import ec

    from services.mcp import settings
    from services.mcp.oauth import keys

    real = keys.load_signing_key()
    other = ec.generate_private_key(ec.SECP256R1())
    now = int(time.time())
    claims = {"iss": settings.issuer_url(), "aud": settings.public_url(), "sub": people["worker"]["id"],
              "client_id": "claude-code-dev", "scope": "pg.read", "iat": now, "exp": now + 600}
    forged = jwt.encode(claims, other, algorithm="ES256", headers={"kid": real.kid})
    assert initialize_status(mcp_url, forged) == 401


# ---------- clients: unregistered, pending, blocked, DCR, admin approval ----------

def test_at31_unregistered_client_refused(api, people, clock, mcp_url):
    verifier, challenge = pkce()
    r = api.get("/oauth2/authorize?" + urlencode(auth_params("no-such-app", challenge)))
    assert r.status_code == 401 and "location" not in r.headers
    r = exchange(api, "whatever", verifier, client_id="no-such-app")
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"

    from services.mcp.oauth import tokens

    token = tokens.mint_access_token(people["worker"]["id"], "no-such-app", "pg.read")
    assert initialize_status(mcp_url, token) == 401


def test_dcr_lands_pending_then_admin_approval_makes_it_work(api, people, clock, mcp_url):
    r = register(api)
    assert r.status_code == 201, r.text
    client_id = r.json()["client_id"]
    assert r.json()["redirect_uris"] == [LOOPBACK] and "client_secret" not in r.json()
    with connect() as conn:
        row = conn.execute("SELECT status, registration, vendor FROM oauth_clients WHERE client_id = %s",
                           (client_id,)).fetchone()
    assert row == ("pending", "dcr", None)

    verifier, challenge = pkce()
    r = api.get("/oauth2/authorize?" + urlencode(auth_params(client_id, challenge)))
    assert r.status_code == 401 and "admin" in r.text.lower()        # plain words: an admin must approve it

    # A non-admin cannot approve.
    worker = TestClient(api.app, base_url=str(api.base_url), follow_redirects=False)
    h = admin_session(worker, people["worker"], clock)
    r = worker.post("/api/team/ai-apps/approve", headers=h, json={"client_id": client_id, "vendor": "claude"})
    assert r.status_code == 403

    before = last_seq()
    h = admin_session(api, people["admin"], clock)
    listed = api.get("/api/team/ai-apps").json()["apps"]
    assert any(a["client_id"] == client_id and a["status"] == "pending" for a in listed)
    r = api.post("/api/team/ai-apps/approve", headers=h, json={"client_id": client_id, "vendor": "claude"})
    assert r.status_code == 200, r.text
    rows = audit_since(before, "team.change")
    assert rows and rows[-1][1] == "ok" and rows[-1][3] == client_id and "approve" in rows[-1][2]

    body = full_flow(api, people["worker"], clock, client_id=client_id)
    result = whoami(mcp_url, body["access_token"])
    assert not result.is_error, result
    assert result.structured_content["vendor"] == "claude"


def test_blocked_client_refused_everywhere(api, people, clock, mcp_url):
    client_id = register(api).json()["client_id"]
    h = admin_session(api, people["admin"], clock)
    assert api.post("/api/team/ai-apps/approve", headers=h,
                    json={"client_id": client_id, "vendor": "chatgpt"}).status_code == 200
    body = full_flow(api, people["worker"], clock, client_id=client_id)
    assert initialize_status(mcp_url, body["access_token"]) == 200

    assert api.post("/api/team/ai-apps/block", headers=h, json={"client_id": client_id}).status_code == 200
    assert initialize_status(mcp_url, body["access_token"]) == 401     # live tokens stop at once
    r = refresh(api, body["refresh_token"], client_id=client_id)
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"
    verifier, challenge = pkce()
    assert api.get("/oauth2/authorize?" + urlencode(auth_params(client_id, challenge))).status_code == 401
    with connect() as conn:
        live = conn.execute("SELECT count(*) FROM refresh_tokens WHERE client_id = %s AND revoked_at IS NULL",
                            (client_id,)).fetchone()[0]
    assert live == 0


@pytest.mark.parametrize("uri", ["http://evil.example/cb", "ftp://x/cb", "not a url", "https://x.example/cb#frag"])
def test_dcr_refuses_unsafe_redirects(api, uri):
    r = register(api, redirect_uris=[uri])
    assert r.status_code == 400 and r.json()["error"] == "invalid_redirect_uri"


def test_cimd_registration_lands_pending(api, monkeypatch):
    """CIMD: the client_id is an https URL to its metadata document; first sight creates a pending row."""
    from services.mcp.oauth import clients

    client_id = f"https://ai-app.example/{secrets.token_hex(4)}/client.json"
    doc = {"client_id": client_id, "client_name": "Example AI app", "redirect_uris": [LOOPBACK],
           "token_endpoint_auth_method": "none"}
    monkeypatch.setattr(clients, "fetch_metadata_document", lambda url: doc)
    verifier, challenge = pkce()
    r = api.get("/oauth2/authorize?" + urlencode(auth_params(client_id, challenge)))
    assert r.status_code == 401
    with connect() as conn:
        row = conn.execute("SELECT status, registration, display_name, redirect_uris FROM oauth_clients "
                           "WHERE client_id = %s", (client_id,)).fetchone()
    assert row == ("pending", "cimd", "Example AI app", [LOOPBACK])


def test_preregistered_org_connector_is_confidential_and_business_verified(api, people, clock, mcp_url):
    from services.mcp.oauth import clients

    client_id = f"tivor-org-test-{secrets.token_hex(4)}"
    secret = clients.register_preregistered(client_id, "Claude Team connector (test)", vendor="claude",
                                            org_connector=True, redirect_uris=[LOOPBACK])
    with connect() as conn:
        stored = conn.execute("SELECT status, client_secret_hash FROM oauth_clients WHERE client_id = %s",
                              (client_id,)).fetchone()
    assert stored[0] == "approved" and bytes(stored[1]) != secret.encode()      # only a hash is kept

    verifier, challenge = pkce()
    got = code_from(authorize(api, people["worker"], clock, client_id, challenge))
    r = exchange(api, got["code"], verifier, client_id=client_id)                  # no secret
    assert r.status_code == 401 and r.json()["error"] == "invalid_client"

    body = full_flow(api, people["worker"], clock, client_id=client_id, extra={"client_secret": secret})
    result = whoami(mcp_url, body["access_token"])
    assert result.structured_content["plan_tag"] == "business_verified"


# ---------- refresh tokens ----------

def test_refresh_rotates_and_old_token_refused(api, people, clock, mcp_url):
    body = full_flow(api, people["worker"], clock)
    old = body["refresh_token"]
    r = refresh(api, old)
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["refresh_token"] != old and new["access_token"] != body["access_token"]
    assert not whoami(mcp_url, new["access_token"]).is_error

    with connect() as conn:                                     # hashes only (03 §4.4, S5)
        assert conn.execute("SELECT count(*) FROM refresh_tokens WHERE token_hash = %s",
                            (hashlib.sha256(new["refresh_token"].encode()).digest(),)).fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM refresh_tokens WHERE token_hash = %s",
                            (new["refresh_token"].encode(),)).fetchone()[0] == 0

    r = refresh(api, old)                                       # the rotated token is dead ...
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    r = refresh(api, new["refresh_token"])                      # ... and its reuse revoked the whole family
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_refresh_token_bound_to_its_client(api, people, clock):
    body = full_flow(api, people["worker"], clock)
    r = refresh(api, body["refresh_token"], client_id="codex-dev")
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_refresh_idle_expiry(api, people, clock):
    body = full_flow(api, people["worker"], clock)
    clock.advance(days=31)
    r = refresh(api, body["refresh_token"])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_revoke_endpoint(api, people, clock):
    body = full_flow(api, people["worker"], clock)
    r = api.post("/oauth2/revoke", data={"token": body["refresh_token"], "client_id": "claude-code-dev"})
    assert r.status_code == 200
    r = refresh(api, body["refresh_token"])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


def test_no_refresh_token_without_offline_access(api, people, clock):
    body = full_flow(api, people["worker"], clock, scope="pg.read pg.task")
    assert "refresh_token" not in body


def test_suspended_person_cannot_refresh(api, people, clock):
    body = full_flow(api, people["worker"], clock)
    with connect() as conn:
        conn.execute("UPDATE users SET status = 'suspended' WHERE id = %s", (people["worker"]["id"],))
    try:
        r = refresh(api, body["refresh_token"])
        assert r.status_code == 400 and r.json()["error"] == "invalid_grant"
    finally:
        with connect() as conn:
            conn.execute("UPDATE users SET status = 'active' WHERE id = %s", (people["worker"]["id"],))


# ---------- dev tokens only in local/test; no fallback key; no passthrough ----------

def test_dev_hs256_token_only_in_local_and_test(monkeypatch, auth_server):
    from services.mcp import auth as rs
    from services.mcp.dev_tokens import mint_dev_token

    token = mint_dev_token("analyst@tivor.local", "claude-code-dev")
    for env in ("local", "test"):
        monkeypatch.setenv("PG_ENV", env)
        assert rs.check_token(token).client_id == "claude-code-dev"
    for env in ("staging", "production"):
        monkeypatch.setenv("PG_ENV", env)
        with pytest.raises(rs.Refused):
            rs.check_token(token)


def test_alg_none_refused(auth_server, people):
    from services.mcp import auth as rs
    from services.mcp import settings

    now = int(time.time())
    claims = {"iss": settings.issuer_url(), "aud": settings.public_url(), "sub": people["worker"]["id"],
              "client_id": "claude-code-dev", "scope": "pg.read", "iat": now, "exp": now + 600}
    unsigned = jwt.encode(claims, None, algorithm="none")
    with pytest.raises(rs.Refused):
        rs.check_token(unsigned)


def test_refuses_to_start_without_signing_key(monkeypatch, tmp_path):
    from pg.core.env import MissingSettingError
    from services.api.routes import oauth as routes
    from services.mcp.oauth import keys

    monkeypatch.delenv("OAUTH_SIGNING_KEY_FILE", raising=False)
    with pytest.raises(MissingSettingError):
        keys.load_signing_key()
    with pytest.raises(MissingSettingError):
        routes.startup_check()
    monkeypatch.setenv("OAUTH_SIGNING_KEY_FILE", str(tmp_path / "missing.pem"))
    with pytest.raises(RuntimeError):
        keys.load_signing_key()


def test_token_is_never_forwarded(api, people, clock, mcp_url, monkeypatch):
    """03 §4.2: the server never forwards the worker's token. Record every outgoing HTTP request the process makes
    while the MCP server checks a token (its JWKS fetch included) and look for the token in any of them."""
    import urllib.request

    import httpx

    from services.mcp import auth as rs

    body = full_flow(api, people["worker"], clock)
    token = body["access_token"]
    seen: list[str] = []
    real_open = urllib.request.OpenerDirector.open

    def spy_open(self, fullurl, data=None, *a, **kw):
        req = fullurl if isinstance(fullurl, urllib.request.Request) else urllib.request.Request(fullurl)
        seen.append(f"{req.full_url} {dict(req.header_items())} {data!r}")
        return real_open(self, fullurl, data, *a, **kw)

    real_send, real_async_send = httpx.Client.send, httpx.AsyncClient.send

    def spy_send(self, request, *a, **kw):
        seen.append(f"{request.url} {dict(request.headers)} {request.content!r}")
        return real_send(self, request, *a, **kw)

    async def spy_async_send(self, request, *a, **kw):
        seen.append(f"{request.url} {dict(request.headers)} {request.content!r}")
        return await real_async_send(self, request, *a, **kw)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", spy_open)
    monkeypatch.setattr(httpx.Client, "send", spy_send)
    monkeypatch.setattr(httpx.AsyncClient, "send", spy_async_send)
    rs.reset_jwks_cache()                                     # force a fresh JWKS fetch inside this test
    assert not whoami(mcp_url, token).is_error

    mcp_origin = mcp_url.rsplit("/mcp", 1)[0]
    outgoing = [s for s in seen if not s.startswith(mcp_origin)]          # the test's own calls to the MCP server
    assert any("/oauth2/jwks" in s for s in outgoing), "the JWKS fetch should have been recorded"
    assert not [s for s in outgoing if token in s], "the bearer token left the MCP server"

    # And nothing in the MCP server code builds an Authorization header for an outgoing call. (scripted.py is the
    # scripted test *client* and team_setup.py prints the `claude mcp add` command; neither runs in the server.)
    clients_not_server = {"scripted.py", "team_setup.py"}
    for path in (REPO / "services" / "mcp").rglob("*.py"):
        if path.name not in clients_not_server:
            assert not re.search(r"""["']Authorization["']|Authorization:\s*Bearer""",
                                 path.read_text(encoding="utf-8")), path


def test_access_token_stops_after_disconnect_until_the_person_signs_in_again(api, people, clock, mcp_url):
    """pg_disconnect / ai.disconnect revoke the app's refresh tokens; a still-valid access token must not keep
    working (nor quietly mark the connection 'connected' again) until a new sign-in issues a new refresh token."""
    client_id = register(api).json()["client_id"]
    h = admin_session(api, people["admin"], clock)
    assert api.post("/api/team/ai-apps/approve", headers=h,
                    json={"client_id": client_id, "vendor": "claude"}).status_code == 200
    body = full_flow(api, people["worker"], clock, client_id=client_id)
    assert not whoami(mcp_url, body["access_token"]).is_error
    with connect() as conn:   # what the disconnect does to this app's sign-in
        conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE client_id = %s AND revoked_at IS NULL",
                     (client_id,))
        conn.execute("UPDATE ai_connections SET status = 'disconnected' WHERE oauth_client_id = %s", (client_id,))
    after = whoami(mcp_url, body["access_token"])
    assert after.is_error and "SESSION_EXPIRED" in str(after.content)
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM ai_connections WHERE oauth_client_id = %s",
                            (client_id,)).fetchone()[0] == "disconnected"
    again = full_flow(api, people["worker"], clock, client_id=client_id)
    assert not whoami(mcp_url, again["access_token"]).is_error
