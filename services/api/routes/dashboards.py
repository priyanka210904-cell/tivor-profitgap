"""The dashboard data a signed-in reader is served (action `dashboards.get`, 02 §13.2, §19.5; 04 §19.3; CLAUDE.md S7),
and the dashboard page gate the step-15 probes check (02 §13.3; 04 §18.3 SH-T01).

    GET /v1/dashboards/{job_code}                      the live publication's manifest (fingerprints, no figures)
    GET /v1/dashboards/{job_code}/{name}               data.json | provenance.json | spec.json, the exact approved bytes
    GET /j/{job_code}  (and /j/{job_code}/...)         the dashboard page: signed out -> 302 to the sign-in page;
                                                       signed in -> the static shell (no figures; it fetches the data)

Signed out: the data addresses answer 401 (SESSION_EXPIRED) and the pages 302 to `<DASH_URL>/login`, never 200.
Signed in as a team member: the reader's own connection runs with row-level security (S3), so a job of a client
the reader may not see does not exist for them (404, audited as refused).
Signed in as a client viewer (services/api/routes/viewers.py; 02 §13.3 step 4): the viewer's connection runs as
role tivor_viewer, which reads no table; it calls viewer_dashboard() (db/migrations/0035_viewer_role.sql, D160), which
answers only for the viewer's own client. A job of another client is refused with 403 NOT_MEMBER and an audit row
(S3: "a cross-client request is refused and logged"). The approved bytes are decrypted on a service connection
scoped to the client id the function returned (the client key never reaches the viewer's role).
Only a `live` publication is served; a rolled-back one is not.

Honest state: viewer sign-in runs on the local dev login stub (WorkOS is proven on staging). 02 §5.3 names the role
`pg_viewer`; Postgres reserves the pg_ prefix, so it is tivor_viewer (as the other roles, 0000). In production the
page is served by the static dashboard host; this page gate is the local equivalent the probes run against.
"""

from __future__ import annotations

import hashlib
from contextlib import contextmanager

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from pg.core.errors import TivorError, not_found
from pg.db.connect import connect
from services.api.deps import WebUser, audit, user_conn
from services.api.routes.viewers import Viewer, audit_viewer, session_viewer, viewer_conn

router = APIRouter(tags=["dashboards"])
NAMES = ("data.json", "provenance.json", "spec.json")
EMPTY_SHELL = (b"<!doctype html><html lang=\"en\"><head><meta charset=\"UTF-8\"><title>Tivor dashboard</title></head>"
               b"<body><main id=\"app\"></main></body></html>")


def reader(request: Request) -> WebUser | Viewer:
    """The signed-in team member or client viewer; neither -> 401 SESSION_EXPIRED."""
    from services.api.auth import session_user

    who = session_user(request) or session_viewer(request)
    if who is None:
        raise TivorError("session_expired", "SESSION_EXPIRED", "Please sign in again.",
                         "Sign in with your password and 6-digit code.")
    return who


def _audit(conn, who, outcome: str, **kw) -> None:
    if isinstance(who, Viewer):
        audit_viewer(conn, who.viewer_id, "dashboards.get", outcome, **kw)
    else:
        audit(conn, who, "dashboards.get", outcome, **kw)


@contextmanager
def _conn(who, job_code: str):
    """The reader's connection (a viewer's: role tivor_viewer, which can only call viewer_dashboard)."""
    if isinstance(who, Viewer):
        with viewer_conn(who) as conn:
            yield conn
    else:
        with user_conn(who) as conn:
            yield conn


@contextmanager
def _key_conn(client_id: str):
    """A service connection scoped to one client (`app.client_id`), only to decrypt that client's approved bytes."""
    with connect() as conn:
        conn.execute("SET ROLE tivor_api")
        conn.execute("SELECT set_config('app.user_id', '', false), set_config('app.client_id', %s, false)",
                     (client_id,))
        yield conn


def _viewer_served(conn, who: Viewer, job_code: str) -> dict | None:
    """viewer_dashboard() for one job: another client's job -> 403 NOT_MEMBER (audited); none live -> None."""
    row = conn.execute("""SELECT belongs, job_id::text, client_id::text, publication_id::text, efm_sha256, files,
                                 published_at, is_current FROM viewer_dashboard(%s)""", (job_code,)).fetchone()
    if row is not None and row[0] == "other":
        audit_viewer(conn, who.viewer_id, "dashboards.get", "refused", client_id=who.client_id, job_id=row[1],
                     reason="a viewer asked for another client's dashboard")
        conn.commit()
        raise TivorError("refused", "NOT_MEMBER", "This dashboard belongs to another client.",
                         "Open the link your own team sent you.")
    if row is None or row[3] is None:
        return None
    return {"publication_id": row[3], "client_id": row[2], "job_id": row[1], "efm_sha256": row[4].hex(),
            "published_at": row[6].isoformat() if row[6] else None, "files": row[5] or {}, "current": bool(row[7])}


def _live(conn, who, job_code: str) -> dict:
    from pg.publish.ship import served

    pub = _viewer_served(conn, who, job_code) if isinstance(who, Viewer) else served(conn, job_code)
    if pub is None:
        _audit(conn, who, "refused", reason=f"no live dashboard for {job_code[:40]}")
        conn.commit()
        raise not_found("dashboard")
    return pub


@router.get("/v1/dashboards/{job_code}")
def dashboard_manifest(job_code: str, who=Depends(reader)):
    with _conn(who, job_code) as conn:
        pub = _live(conn, who, job_code)
        _audit(conn, who, "ok", job_id=pub["job_id"], client_id=pub["client_id"], reason="manifest")
        return {"job_code": job_code, "efm_sha256": pub["efm_sha256"], "published_at": pub["published_at"],
                "current": pub["current"],
                "files": {n: {"sha256": f["sha256"], "href": f"/v1/dashboards/{job_code}/{n}"}
                          for n, f in sorted(pub["files"].items())}}


@router.get("/v1/dashboards/{job_code}/{name}")
def dashboard_file(job_code: str, name: str, who=Depends(reader)):
    from pg.publish.ship import served_file

    if name not in NAMES:
        raise not_found("file")
    with _conn(who, job_code) as conn:
        pub = _live(conn, who, job_code)
        if isinstance(who, Viewer):
            with _key_conn(pub["client_id"]) as kc:
                data = served_file(kc, pub, name)
        else:
            data = served_file(conn, pub, name)
        if data is None:
            raise not_found("file")
        _audit(conn, who, "ok", job_id=pub["job_id"], client_id=pub["client_id"], reason=name)
        return Response(data, media_type="application/json",
                        headers={"Cache-Control": "no-store", "ETag": hashlib.sha256(data).hexdigest()})


def _shell() -> bytes:
    from pg.publish.probe import load_bundle

    data = load_bundle().files.get("index.html")
    return data if data is not None else EMPTY_SHELL


def _page(request: Request, job_code: str) -> Response:
    from pg.outputs.delivery import dash_url
    from services.api.auth import session_user

    if session_user(request) is None and session_viewer(request) is None:
        return RedirectResponse(f"{dash_url()}/login?next=/j/{job_code}", status_code=302)
    return HTMLResponse(_shell(), headers={"Cache-Control": "no-store"})


@router.get("/j/{job_code}", include_in_schema=False)
def dashboard_page(job_code: str, request: Request):
    return _page(request, job_code)


@router.get("/j/{job_code}/{rest:path}", include_in_schema=False)
def dashboard_page_any(job_code: str, rest: str, request: Request):
    return _page(request, job_code)


