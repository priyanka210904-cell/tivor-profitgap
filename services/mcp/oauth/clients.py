"""Which AI app is asking (03 §4.5; 02 §7.3, §7.5): rows in `oauth_clients`.

- Pre-registered clients (Tivor's org connectors, Claude Code / Codex dev clients) are approved when created.
  Confidential ones get a secret, shown once; only its SHA-256 is stored.
- DCR (RFC 7591) and CIMD (client_id = https URL of a metadata document) registrations land `pending`; nothing works
  until an admin approves them (Settings > Team), which also sets the vendor tag. Blocking revokes every refresh
  token of the app at once.
- Redirect URIs must match exactly, except loopback addresses (127.0.0.1, localhost, [::1]) whose port may differ
  (RFC 8252 §7.3; Claude Code and Codex pick a free port).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import urllib.request
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

from pg.audit import append
from pg.auth import clock
from pg.db.connect import connect
from services.mcp import settings

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1")
VENDORS = ("claude", "chatgpt")
CIMD_MAX_BYTES = 5 * 1024
CIMD_TIMEOUT_S = 5
# claude.ai refuses Python's default "Python-urllib" identity (HTTP 403), which left Claude Code "not known to Tivor"
# on every sign-in. A plain, honest name for this fetch is enough.
CIMD_USER_AGENT = "Tivor-OAuth/1.0 (client metadata fetch)"


class RegistrationError(ValueError):
    """A registration request is not acceptable; `error` is the RFC 7591 error code."""

    def __init__(self, error: str, description: str) -> None:
        super().__init__(description)
        self.error, self.description = error, description


@dataclass(frozen=True)
class Client:
    client_id: str
    display_name: str
    vendor: str | None
    registration: str
    org_connector: bool
    redirect_uris: tuple[str, ...]
    status: str
    secret_hash: bytes | None

    @property
    def confidential(self) -> bool:
        return self.secret_hash is not None


def _hash(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _row_to_client(row) -> Client:
    return Client(row[0], row[1], row[2], row[3], row[4], tuple(row[5]), row[6],
                  bytes(row[7]) if row[7] is not None else None)


_SELECT = ("SELECT client_id, display_name, vendor::text, registration, org_connector, redirect_uris, status, "
           "client_secret_hash, metadata_fetched_at FROM oauth_clients WHERE client_id = %s")


def get(client_id: str) -> Client | None:
    with connect() as conn:
        row = conn.execute(_SELECT, (client_id,)).fetchone()
    return _row_to_client(row) if row else None


def check_secret(client: Client, secret: str | None) -> bool:
    if client.secret_hash is None:
        return True                                   # public client (PKCE is its proof)
    return bool(secret) and hmac.compare_digest(client.secret_hash, _hash(secret))


# ---------- redirect URIs ----------

def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def redirect_allowed(client: Client, uri: str) -> bool:
    if uri in client.redirect_uris:
        return True
    try:
        req = urlsplit(uri)
        req_port = req.port
    except ValueError:
        return False
    if req.scheme != "http" or not _is_loopback(req.hostname) or req.fragment:
        return False
    for reg in client.redirect_uris:                  # RFC 8252 §7.3: any port on a registered loopback redirect
        r = urlsplit(reg)
        if (r.scheme == "http" and _is_loopback(r.hostname) and r.hostname == req.hostname
                and r.path == req.path and r.query == req.query):
            return req_port is None or 0 < req_port < 65536
    return False


def check_redirect_for_registration(uri: str) -> None:
    """DCR/CIMD redirect rule: https anywhere, or http only on a loopback address; never a fragment."""
    try:
        parts = urlsplit(uri)
        parts.port
    except ValueError:
        raise RegistrationError("invalid_redirect_uri", "A redirect address is not a valid URL.")
    if parts.fragment or not parts.netloc:
        raise RegistrationError("invalid_redirect_uri", "A redirect address is not a valid URL.")
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and _is_loopback(parts.hostname):
        return
    raise RegistrationError("invalid_redirect_uri",
                            "Redirect addresses must use https, or http on this computer (127.0.0.1 or localhost).")


def suggested_vendor(redirect_uris) -> str | None:
    """A hint for the admin only (vendor is set at approval): claude.ai / chatgpt.com callbacks."""
    for uri in redirect_uris:
        host = urlsplit(uri).hostname or ""
        if host.endswith("claude.ai") or host.endswith("anthropic.com"):
            return "claude"
        if host.endswith("chatgpt.com") or host.endswith("openai.com"):
            return "chatgpt"
    return None


# ---------- registration ----------

def _metadata_subset(meta: dict) -> dict:
    keep = ("client_name", "client_uri", "logo_uri", "redirect_uris", "grant_types", "response_types",
            "token_endpoint_auth_method", "scope", "software_id", "software_version")
    return {k: meta[k] for k in keep if k in meta}


def register_dcr(meta: dict, ip_hash: bytes | None = None) -> dict:
    """RFC 7591 registration. Public clients only (auth method `none`); lands `pending`."""
    if not isinstance(meta, dict):
        raise RegistrationError("invalid_client_metadata", "The registration body must be a JSON object.")
    uris = meta.get("redirect_uris")
    if not isinstance(uris, list) or not uris or not all(isinstance(u, str) for u in uris) or len(uris) > 10:
        raise RegistrationError("invalid_redirect_uri", "Give one to ten redirect addresses.")
    for uri in uris:
        check_redirect_for_registration(uri)
    method = meta.get("token_endpoint_auth_method", "none")
    if method != "none":
        raise RegistrationError("invalid_client_metadata",
                                "Only public clients (token_endpoint_auth_method 'none', with PKCE) can register.")
    grants = meta.get("grant_types", ["authorization_code"])
    if not isinstance(grants, list) or not set(grants) <= {"authorization_code", "refresh_token"}:
        raise RegistrationError("invalid_client_metadata", "Only authorization_code and refresh_token are allowed.")
    if meta.get("response_types", ["code"]) != ["code"]:
        raise RegistrationError("invalid_client_metadata", "Only response type 'code' is allowed.")
    name = str(meta.get("client_name") or "Unnamed AI app")[:120]
    client_id = "dcr_" + secrets.token_urlsafe(18)
    now = clock.now()
    with connect() as conn:
        conn.execute(
            """INSERT INTO oauth_clients (client_id, display_name, vendor, registration, org_connector, redirect_uris,
                                          status, metadata, created_at)
               VALUES (%s, %s, NULL, 'dcr', false, %s, 'pending', %s::jsonb, %s)""",
            (client_id, name, uris, json.dumps(_metadata_subset(meta)), now))
        approved = _local_auto_approve(conn, client_id, name, uris)
        append(conn, actor_kind="system", channel="web", action="oauth.register", outcome="ok",
               oauth_client_id=client_id, ip_hash=ip_hash,
               reason=(f"new AI app registered; approved automatically on this local stack as {approved}"
                       if approved else "new AI app registered; waiting for an admin"))
    return {"client_id": client_id, "client_id_issued_at": int(now.timestamp()), "client_name": name,
            "redirect_uris": uris, "grant_types": grants, "response_types": ["code"],
            "token_endpoint_auth_method": "none"}


def _local_auto_approve(conn, client_id: str, name: str, uris: list[str]) -> str | None:
    """On a local or test stack only (PG_ENV local/test; AUTO_APPROVE_AI_APPS=off turns it off): a new Claude or
    ChatGPT/Codex app that signs in to this laptop through a loopback address is approved at once, by the seed admin,
    so `claude mcp add` works without a trip to Settings > Team. Everywhere else a registration waits for an admin
    (02 §7.3), and an app whose vendor its name does not say always waits."""
    from pg.auth.config import is_local
    from pg.core.env import setting

    if not is_local() or setting("AUTO_APPROVE_AI_APPS", "on").lower() == "off":
        return None
    if not all(urlsplit(u).hostname in ("127.0.0.1", "localhost", "::1") for u in uris):
        return None
    low = name.lower()
    vendor = "claude" if "claude" in low else "chatgpt" if any(w in low for w in ("chatgpt", "codex", "openai")) \
        else None
    admin = conn.execute("""SELECT id::text FROM users WHERE 'admin' = ANY(roles::text[]) AND status = 'active'
                            AND email::text LIKE %s ORDER BY created_at LIMIT 1""", ("%@tivor.local",)).fetchone()
    if vendor is None or admin is None:
        return None
    return vendor if approve(conn, client_id, vendor, admin[0]) else None


def is_cimd_client_id(client_id: str) -> bool:
    try:
        parts = urlsplit(client_id)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.netloc) and parts.path not in ("", "/") and not parts.fragment


def fetch_metadata_document(url: str) -> dict:
    """Fetch a CIMD document: https only, no credentials sent, small, short timeout. Replaced in tests."""
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": CIMD_USER_AGENT})
    with urllib.request.urlopen(req, timeout=CIMD_TIMEOUT_S) as resp:          # noqa: S310 (https checked above)
        body = resp.read(CIMD_MAX_BYTES + 1)
    if len(body) > CIMD_MAX_BYTES:
        raise RegistrationError("invalid_client_metadata", "The client metadata document is too large.")
    return json.loads(body)


def resolve_cimd(client_id: str) -> Client | None:
    """Look up a CIMD client, fetching its document when unseen or older than 24 h. New ones land `pending`.
    Returns None when the document cannot be fetched or is not valid."""
    existing = get(client_id)
    with connect() as conn:
        fetched = conn.execute("SELECT metadata_fetched_at FROM oauth_clients WHERE client_id = %s",
                               (client_id,)).fetchone()
    fresh = (fetched is not None and fetched[0] is not None
             and clock.now() - fetched[0] < timedelta(hours=settings.CIMD_CACHE_HOURS))
    if existing is not None and (fresh or existing.status == "blocked"):
        return existing
    try:
        doc = fetch_metadata_document(client_id)
        if not isinstance(doc, dict) or doc.get("client_id") != client_id:
            raise RegistrationError("invalid_client_metadata", "client_id in the document does not match its URL.")
        uris = doc.get("redirect_uris")
        if not isinstance(uris, list) or not uris:
            raise RegistrationError("invalid_redirect_uri", "The document lists no redirect addresses.")
        for uri in uris:
            check_redirect_for_registration(uri)
        if doc.get("token_endpoint_auth_method", "none") != "none":
            raise RegistrationError("invalid_client_metadata", "Only public CIMD clients are supported.")
    except Exception as exc:                         # keep the cached row (if any); never trust a bad document
        # Say why in the server log: a silent failure here shows the person only "This AI app is not known to Tivor"
        print(f"Tivor sign-in: could not use the AI app's identity document {client_id}: {exc}", flush=True)
        return existing
    name = str(doc.get("client_name") or client_id)[:120]
    with connect() as conn:
        conn.execute(
            """INSERT INTO oauth_clients (client_id, display_name, vendor, registration, org_connector, redirect_uris,
                                          status, metadata, metadata_fetched_at)
               VALUES (%s, %s, NULL, 'cimd', false, %s, 'pending', %s::jsonb, %s)
               ON CONFLICT (client_id) DO UPDATE SET display_name = EXCLUDED.display_name,
                     redirect_uris = EXCLUDED.redirect_uris, metadata = EXCLUDED.metadata,
                     metadata_fetched_at = EXCLUDED.metadata_fetched_at""",
            (client_id, name, uris, json.dumps(_metadata_subset(doc)), clock.now()))
        approved = None
        if existing is None or existing.status == "pending":   # same local-only rule as DCR (Claude Code may use CIMD)
            approved = _local_auto_approve(conn, client_id, name, uris)
        if existing is None:
            append(conn, actor_kind="system", channel="web", action="oauth.register", outcome="ok",
                   oauth_client_id=client_id,
                   reason=(f"new AI app (CIMD) seen; approved automatically on this local stack as {approved}"
                           if approved else "new AI app (CIMD) seen; waiting for an admin"))
    return get(client_id)


def register_preregistered(client_id: str, display_name: str, *, vendor: str, org_connector: bool,
                           redirect_uris: list[str], confidential: bool = True,
                           approved_by: str | None = None) -> str | None:
    """Create an approved pre-registered client (Tivor's org connectors). Returns the new client secret once
    (confidential clients), or None for a public client. Only the secret's hash is stored."""
    if vendor not in VENDORS:
        raise ValueError(f"vendor must be one of {VENDORS}")
    secret = secrets.token_urlsafe(32) if confidential else None
    with connect() as conn:
        conn.execute(
            """INSERT INTO oauth_clients (client_id, display_name, vendor, registration, org_connector, redirect_uris,
                                          status, approved_by, approved_at, client_secret_hash)
               VALUES (%s, %s, %s::vendor_t, 'pre_registered', %s, %s, 'approved', %s, %s, %s)""",
            (client_id, display_name, vendor, org_connector, redirect_uris, approved_by, clock.now(),
             _hash(secret) if secret else None))
        append(conn, actor_kind="system", channel="system", action="oauth.register", outcome="ok",
               oauth_client_id=client_id, reason="pre-registered AI app created")
    return secret


# ---------- admin decisions ----------

def list_clients() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            """SELECT client_id, display_name, vendor::text, registration, org_connector, redirect_uris, status,
                      created_at, approved_at FROM oauth_clients ORDER BY (status = 'pending') DESC, created_at DESC"""
        ).fetchall()
    return [{"client_id": r[0], "display_name": r[1], "vendor": r[2], "registration": r[3], "org_connector": r[4],
             "redirect_uris": list(r[5]), "status": r[6], "suggested_vendor": suggested_vendor(r[5]),
             "created_at": r[7].isoformat() if r[7] else None,
             "approved_at": r[8].isoformat() if r[8] else None} for r in rows]


def approve(conn, client_id: str, vendor: str, admin_id: str) -> bool:
    if vendor not in VENDORS:
        raise ValueError("vendor")
    cur = conn.execute(
        """UPDATE oauth_clients SET status = 'approved', vendor = %s::vendor_t, approved_by = %s, approved_at = %s,
                  blocked_by = NULL, blocked_at = NULL WHERE client_id = %s""",
        (vendor, admin_id, clock.now(), client_id))
    return cur.rowcount == 1


def block(conn, client_id: str, admin_id: str) -> bool:
    now = clock.now()
    cur = conn.execute("UPDATE oauth_clients SET status = 'blocked', blocked_by = %s, blocked_at = %s "
                       "WHERE client_id = %s", (admin_id, now, client_id))
    if cur.rowcount != 1:
        return False
    conn.execute("UPDATE refresh_tokens SET revoked_at = %s WHERE client_id = %s AND revoked_at IS NULL",
                 (now, client_id))
    return True