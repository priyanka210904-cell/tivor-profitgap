"""The thin Tivor authorization server over HTTP (02 §7.5; 03 §4.2-4.4) and the admin decision on AI apps.

    GET  /.well-known/oauth-authorization-server   RFC 8414 metadata (same JSON at /.well-known/openid-configuration)
    GET  /oauth2/jwks                              public signing keys (ES256)
    GET  /oauth2/authorize                         sign-in + consent page (email, password, 6-digit code; Allow/Cancel)
    POST /oauth2/authorize                         -> 302 redirect_uri?code&state&iss   (RFC 9207 `iss`)
    POST /oauth2/token                             authorization_code (PKCE S256) | refresh_token (rotating)
    POST /oauth2/register                          DCR (RFC 7591): lands `pending` until an admin approves
    POST /oauth2/revoke                            RFC 7009
    GET  /api/team/ai-apps                         admin: every AI app, pending first
    POST /api/team/ai-apps/approve {client_id, vendor}   admin: approve (sets the vendor tag); audited team.change
    POST /api/team/ai-apps/block   {client_id}           admin: block (revokes its refresh tokens); audited

Sign-in reuses the dev login stub (pg.auth.provider(): password + TOTP, same lockout); WorkOS replaces the provider
later. Refuses to start without OAUTH_SIGNING_KEY_FILE (S1). Unknown, pending and blocked apps get 401; a bad
redirect address gets 400 and is never redirected to.
"""

from __future__ import annotations

import base64
import hmac
import html
import secrets
from urllib.parse import parse_qs, unquote, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict

from pg.audit import append, append_now
from pg.auth import provider
from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from services.api.auth import ip_hash, require_csrf
from services.api.deps import WebUser, current_user
from services.mcp import settings
from services.mcp.oauth import clients, keys, tokens

FORM_CSRF_COOKIE = "tivor_oauth_csrf"
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
AUTH_PARAMS = ("response_type", "client_id", "redirect_uri", "code_challenge", "code_challenge_method", "scope",
               "state", "resource")


def startup_check() -> None:
    """Refuse to start without the signing key (S1)."""
    keys.load_signing_key()


router = APIRouter(on_startup=[startup_check])


# ---------- metadata ----------

def _metadata() -> dict:
    iss = settings.issuer_url().rstrip("/")
    return {
        "issuer": settings.issuer_url(),
        "authorization_endpoint": f"{iss}/oauth2/authorize",
        "token_endpoint": f"{iss}/oauth2/token",
        "registration_endpoint": f"{iss}/oauth2/register",
        "revocation_endpoint": f"{iss}/oauth2/revoke",
        "jwks_uri": f"{iss}/oauth2/jwks",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_basic", "client_secret_post"],
        "revocation_endpoint_auth_methods_supported": ["none", "client_secret_basic", "client_secret_post"],
        "scopes_supported": list(settings.SCOPES_SUPPORTED),
        "authorization_response_iss_parameter_supported": True,
        "client_id_metadata_document_supported": True,
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": [keys.ALGORITHM],
    }


@router.get("/.well-known/oauth-authorization-server")
def as_metadata() -> dict:
    return _metadata()


@router.get("/.well-known/openid-configuration")
def oidc_metadata() -> dict:
    return _metadata()


@router.get("/oauth2/jwks")
def jwks() -> dict:
    return keys.load_signing_key().jwks()


# ---------- authorize ----------

class _PageError(Exception):
    def __init__(self, status: int, title: str, text: str) -> None:
        self.status, self.title, self.text = status, title, text


class _RedirectError(Exception):
    def __init__(self, error: str, description: str) -> None:
        self.error, self.description = error, description


def _lookup(client_id: str) -> clients.Client | None:
    if not client_id:
        return None
    if clients.is_cimd_client_id(client_id):
        return clients.resolve_cimd(client_id)
    return clients.get(client_id)


def _validate(params: dict) -> clients.Client:
    """Checks in the order RFC 6749 §4.1.2.1 needs: client and redirect first (never redirect to an unchecked
    address), then the app's status, then errors that go back to the app."""
    client = _lookup(params.get("client_id", ""))
    if client is None:
        raise _PageError(401, "This AI app is not known to Tivor",
                         "Tivor does not know this AI app. Ask your Tivor admin to add it.")
    if not params.get("redirect_uri") or not clients.redirect_allowed(client, params["redirect_uri"]):
        raise _PageError(400, "This sign-in link is not valid",
                         "The AI app asked to send you back to an address Tivor does not know. Nothing was shared.")
    if client.status == "pending":
        raise _PageError(401, "Waiting for your admin",
                         f"{client.display_name} is new to Tivor. An admin must approve it in Settings > Team "
                         "before it can connect. Ask your admin, then try again.")
    if client.status != "approved":
        raise _PageError(401, "This AI app is blocked",
                         f"An admin has blocked {client.display_name} in Tivor. Ask your admin if you need it.")
    if params.get("response_type") != "code":
        raise _RedirectError("unsupported_response_type", "only response_type=code is supported")
    if not params.get("code_challenge") or params.get("code_challenge_method") != "S256":
        raise _RedirectError("invalid_request", "PKCE with code_challenge_method=S256 is required")
    scope = params.get("scope") or settings.DEFAULT_SCOPE
    if not set(scope.split()) <= set(settings.SCOPES_SUPPORTED) or "pg.read" not in scope.split():
        raise _RedirectError("invalid_scope", "unknown scope, or pg.read missing")
    if (params.get("resource") or settings.public_url()) != settings.public_url():
        raise _RedirectError("invalid_target", "tokens are issued only for the Tivor MCP server")
    return client


def _back_to_app(redirect_uri: str, query: dict) -> RedirectResponse:
    parts = urlsplit(redirect_uri)
    q = parts.query + ("&" if parts.query else "") + urlencode({k: v for k, v in query.items() if v is not None})
    return RedirectResponse(urlunsplit((parts.scheme, parts.netloc, parts.path, q, "")), status_code=302,
                            headers=NO_STORE)


def _page(status: int, title: str, body: str, set_csrf: str | None = None) -> HTMLResponse:
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)} - Tivor</title>
<style>body{{font-family:Inter,system-ui,sans-serif;max-width:28rem;margin:3rem auto;padding:0 1rem;color:#111;
background:#fff}}label{{display:block;margin:.8rem 0 .2rem}}input{{width:100%;padding:.5rem;box-sizing:border-box}}
button{{margin:1rem .5rem 0 0;padding:.6rem 1.2rem}}.err{{border:1px solid #111;padding:.6rem}}</style></head>
<body><h1>{html.escape(title)}</h1>{body}</body></html>"""
    resp = HTMLResponse(doc, status_code=status, headers=NO_STORE | {"X-Frame-Options": "DENY"})
    if set_csrf:
        resp.set_cookie(FORM_CSRF_COOKIE, set_csrf, httponly=True, samesite="strict", path="/oauth2",
                        secure=urlsplit(settings.issuer_url()).scheme == "https")
    return resp


def _form(client: clients.Client, params: dict, csrf: str, error: str | None, status: int = 200) -> HTMLResponse:
    hidden = "".join(f'<input type="hidden" name="{k}" value="{html.escape(params[k])}">'
                     for k in AUTH_PARAMS if params.get(k) is not None)
    err = f'<p class="err" role="alert">{html.escape(error)}</p>' if error else ""
    name = html.escape(client.display_name)
    body = f"""{err}<p><strong>{name}</strong> wants to work in Tivor as you. It will be able to:</p>
<ul><li>see the jobs and clients you can see;</li><li>pick up AI tasks and send results;</li>
<li>prepare actions that <strong>you</strong> confirm.</li></ul>
<p>It can never approve a job or see your password.</p>
<form method="post" action="/oauth2/authorize">{hidden}<input type="hidden" name="csrf" value="{html.escape(csrf)}">
<label for="email">Email</label><input id="email" name="email" type="email" autocomplete="username">
<label for="password">Password</label><input id="password" name="password" type="password"
 autocomplete="current-password">
<label for="code">6-digit code from your app</label><input id="code" name="code" inputmode="numeric"
 autocomplete="one-time-code" maxlength="6">
<button type="submit" name="decision" value="allow">Allow</button>
<button type="submit" name="decision" value="cancel">Cancel</button></form>"""
    return _page(status, "Connect your AI to Tivor", body, set_csrf=csrf)


def _audit_now(request: Request, action: str, outcome: str, *, user_id=None, client_id=None, reason=None) -> None:
    append_now(actor_kind="person" if user_id else "system", channel="web", action=action, outcome=outcome,
               user_id=user_id, oauth_client_id=client_id, reason=reason, ip_hash=ip_hash(request))


@router.get("/oauth2/authorize")
def authorize_page(request: Request):
    params = {k: request.query_params.get(k) for k in AUTH_PARAMS}
    try:
        client = _validate(params)
    except _PageError as e:
        _audit_now(request, "oauth.authorize", "refused", client_id=params.get("client_id"), reason=e.title)
        return _page(e.status, e.title, f"<p>{html.escape(e.text)}</p>")
    except _RedirectError as e:
        return _back_to_app(params["redirect_uri"], {"error": e.error, "error_description": e.description,
                                                     "state": params.get("state"), "iss": settings.issuer_url()})
    return _form(client, params, secrets.token_urlsafe(24), None)


async def _form_body(request: Request) -> dict:
    raw = (await request.body()).decode("utf-8", "replace")
    return {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}


@router.post("/oauth2/authorize")
async def authorize_submit(request: Request):
    form = await _form_body(request)
    params = {k: form.get(k) for k in AUTH_PARAMS}
    try:
        client = _validate(params)
    except _PageError as e:
        _audit_now(request, "oauth.authorize", "refused", client_id=params.get("client_id"), reason=e.title)
        return _page(e.status, e.title, f"<p>{html.escape(e.text)}</p>")
    except _RedirectError as e:
        return _back_to_app(params["redirect_uri"], {"error": e.error, "error_description": e.description,
                                                     "state": params.get("state"), "iss": settings.issuer_url()})
    cookie = request.cookies.get(FORM_CSRF_COOKIE, "")
    if not cookie or not hmac.compare_digest(cookie.encode(), (form.get("csrf") or "").encode()):
        _audit_now(request, "oauth.authorize", "refused", client_id=client.client_id,
                   reason="missing or wrong page token")
        return _page(400, "This page is out of date", "<p>Go back to your AI app and connect Tivor again.</p>")
    back = {"state": params.get("state"), "iss": settings.issuer_url()}
    if form.get("decision") != "allow":
        _audit_now(request, "oauth.authorize", "refused", client_id=client.client_id, reason="person pressed Cancel")
        return _back_to_app(params["redirect_uri"], {"error": "access_denied"} | back)

    p = provider()
    code = error = None
    with connect() as conn:
        check = p.authenticate_password(conn, (form.get("email") or "").strip(), form.get("password") or "")
        user_id = check.user_id
        if check.ok:
            check = p.verify_totp(conn, user_id, (form.get("code") or "").strip())
        if check.ok:
            code = tokens.create_code(conn, client_id=client.client_id, user_id=user_id,
                                      redirect_uri=params["redirect_uri"], code_challenge=params["code_challenge"],
                                      scope=params.get("scope") or settings.DEFAULT_SCOPE,
                                      resource=params.get("resource") or settings.public_url())
            append(conn, actor_kind="person", channel="web", action="oauth.authorize", outcome="ok",
                   user_id=user_id, oauth_client_id=client.client_id, ip_hash=ip_hash(request))
        else:
            error = ("Too many wrong tries. Your account is locked for 15 minutes." if check.locked_until
                     else "That email, password or code didn't work. Check them and try again.")
            append(conn, actor_kind="person" if user_id else "system", channel="web", action="oauth.authorize",
                   outcome="refused", user_id=user_id, oauth_client_id=client.client_id,
                   reason="locked" if check.locked_until else "wrong email, password or code", ip_hash=ip_hash(request))
    if code is None:
        return _form(client, params, secrets.token_urlsafe(24), error, status=429 if "locked" in error else 401)
    return _back_to_app(params["redirect_uri"], {"code": code} | back)


# ---------- token ----------

def _oauth_error(error: str, description: str, status: int = 400) -> JSONResponse:
    headers = dict(NO_STORE)
    if status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="tivor"'
    return JSONResponse({"error": error, "error_description": description}, status_code=status, headers=headers)


def _client_credentials(request: Request, form: dict) -> tuple[str, str | None]:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            cid, _, secret = base64.b64decode(header[6:]).decode("utf-8").partition(":")
            return unquote(cid), unquote(secret)
        except Exception:
            return "", None
    return form.get("client_id") or "", form.get("client_secret")


def _authenticated_client(request: Request, form: dict) -> clients.Client:
    client_id, secret = _client_credentials(request, form)
    client = clients.get(client_id) if client_id else None
    if client is None:
        raise tokens.GrantError("invalid_client", "AI app is not registered with Tivor", 401)
    if client.status != "approved":
        raise tokens.GrantError("invalid_client", f"AI app is {client.status}", 401)
    if not clients.check_secret(client, secret):
        raise tokens.GrantError("invalid_client", "AI app secret missing or wrong", 401)
    return client


@router.post("/oauth2/token")
async def token(request: Request):
    form = await _form_body(request)
    grant = form.get("grant_type")
    client_id = None
    result: dict | None = None
    refusal: tokens.GrantError | None = None
    issued = None
    try:
        client = _authenticated_client(request, form)
        client_id = client.client_id
        with connect() as conn:                       # commits even when refused: a tried code stays used
            try:
                if grant == "authorization_code":
                    issued = tokens.redeem_code(conn, code=form.get("code") or "", client_id=client.client_id,
                                                redirect_uri=form.get("redirect_uri") or "",
                                                verifier=form.get("code_verifier") or "",
                                                resource=form.get("resource") or settings.public_url())
                    if conn.execute("SELECT status FROM users WHERE id = %s",
                                    (issued.user_id,)).fetchone()[0] != "active":
                        raise tokens.GrantError("invalid_grant", "person is not an active Tivor user")
                    refresh = tokens.issue_refresh(conn, issued) if issued.family_id else None
                elif grant == "refresh_token":
                    issued, refresh = tokens.rotate_refresh(conn, form.get("refresh_token") or "", client.client_id)
                    if form.get("resource") and form["resource"] != issued.resource:
                        raise tokens.GrantError("invalid_target", "resource differs from the original sign-in")
                else:
                    raise tokens.GrantError("unsupported_grant_type", "grant type not supported")
                result = {"access_token": tokens.mint_access_token(issued.user_id, client.client_id, issued.scope,
                                                                   audience=issued.resource),
                          "token_type": "Bearer", "expires_in": settings.ACCESS_TTL_SECONDS, "scope": issued.scope}
                if refresh:
                    result["refresh_token"] = refresh
                append(conn, actor_kind="person", channel="web", action="oauth.token", outcome="ok",
                       user_id=issued.user_id, oauth_client_id=client.client_id, reason=grant)
            except tokens.GrantError as e:
                refusal = e
                append(conn, actor_kind="system", channel="web", action="oauth.token", outcome="refused",
                       oauth_client_id=client.client_id, reason=e.reason)
    except tokens.GrantError as e:
        refusal = e
        _audit_now(request, "oauth.token", "refused", client_id=client_id or form.get("client_id"), reason=e.reason)
    if refusal is not None:
        return _oauth_error(refusal.error, refusal.reason, refusal.status)
    return JSONResponse(result, headers=NO_STORE)


@router.post("/oauth2/revoke")
async def revoke(request: Request):
    form = await _form_body(request)
    client_id, _ = _client_credentials(request, form)
    with connect() as conn:
        tokens.revoke_refresh(conn, form.get("token") or "", client_id or None)
        append(conn, actor_kind="system", channel="web", action="oauth.revoke", outcome="ok",
               oauth_client_id=client_id or None)
    return JSONResponse({}, headers=NO_STORE)


@router.post("/oauth2/register")
async def register(request: Request):
    try:
        meta = await request.json()
    except Exception:
        return _oauth_error("invalid_client_metadata", "The body must be JSON.")
    try:
        out = clients.register_dcr(meta, ip_hash=ip_hash(request))
    except clients.RegistrationError as e:
        _audit_now(request, "oauth.register", "refused", reason=e.description)
        return _oauth_error(e.error, e.description)
    return JSONResponse(out, status_code=201, headers=NO_STORE)


# ---------- admin: approve or block AI apps (02 §7.3; action team.change, approve_ai_app) ----------

class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApproveIn(_Body):
    client_id: str
    vendor: str


class BlockIn(_Body):
    client_id: str


def _require_admin(request: Request, user: WebUser, what: str) -> None:
    if "admin" not in user.roles:
        append_now(actor_kind="person", channel="web", action="team.change", outcome="refused", user_id=user.user_id,
                   reason=f"{what}: only an admin can decide on AI apps", ip_hash=ip_hash(request))
        raise TivorError("refused", "REFUSED_ROLE", "Only an admin can approve or block AI apps.",
                         "Ask your Tivor admin.")


@router.get("/api/team/ai-apps")
def list_ai_apps(request: Request, user: WebUser = Depends(current_user)) -> dict:
    _require_admin(request, user, "list_ai_apps")
    return {"apps": clients.list_clients()}


@router.post("/api/team/ai-apps/approve", dependencies=[Depends(require_csrf)])
def approve_ai_app(body: ApproveIn, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _require_admin(request, user, "approve_ai_app")
    if body.vendor not in clients.VENDORS:
        raise TivorError("invalid", "SCHEMA", "Pick Claude or ChatGPT for this AI app.", "Choose the app's maker.")
    with connect() as conn:
        if not clients.approve(conn, body.client_id, body.vendor, user.user_id):
            raise not_found("AI app")
        append(conn, actor_kind="person", channel="web", action="team.change", outcome="ok", user_id=user.user_id,
               oauth_client_id=body.client_id, reason=f"approve_ai_app vendor={body.vendor}",
               ip_hash=ip_hash(request))
    return {"client_id": body.client_id, "status": "approved", "vendor": body.vendor}


@router.post("/api/team/ai-apps/block", dependencies=[Depends(require_csrf)])
def block_ai_app(body: BlockIn, request: Request, user: WebUser = Depends(current_user)) -> dict:
    _require_admin(request, user, "block_ai_app")
    with connect() as conn:
        if not clients.block(conn, body.client_id, user.user_id):
            raise not_found("AI app")
        append(conn, actor_kind="person", channel="web", action="team.change", outcome="ok", user_id=user.user_id,
               oauth_client_id=body.client_id, reason="block_ai_app (its refresh tokens revoked)",
               ip_hash=ip_hash(request))
    return {"client_id": body.client_id, "status": "blocked"}
