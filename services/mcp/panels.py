"""In-chat panels served by the MCP server (03 §9.3, §9.4, §9.6; MCP Apps): the `ui://` resources and the panel token
that a panel's tool result carries.

There is no Python `registerAppResource`, so each panel is declared by hand: listed and read as one HTML document
with MIME type `text/html;profile=mcp-app` and `_meta.ui.csp` (connectDomains: our API only, for the detail path;
resourceDomains: cdnjs for Chart.js 4.4.1 with SRI, and Google Fonts for the Inter and IBM Plex Mono that
tokens.css imports: U4; 03 allows no font service but that one). The bundle is built by `apps/panels` (vite build) into
`apps/panels/dist/<file>`; PANELS_DIR names another folder. A panel that was not built is refused, never faked.

A tool whose catalogue `_meta.ui.resourceUri` is a panel with a detail path gets a panel token in its result `_meta`
under "pg/panel" (03 §9.4): 5 minutes, read-only, scope `job:<id>` (or `team` for an admin's track record). The
token goes only in `_meta`, never in the content the model reads. Built now: C20 "What's coming".
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver.exceptions import ResourceError
from mcp.server.mcpserver.resources import FunctionResource

from pg.auth import panel_tokens
from pg.db.connect import connect

REPO = Path(__file__).resolve().parents[2]
MIME = "text/html;profile=mcp-app"
CDNJS = "https://cdnjs.cloudflare.com"
FONTS = ["https://fonts.googleapis.com", "https://fonts.gstatic.com"]   # the stylesheet, then its font files


PANELS: dict[str, dict[str, Any]] = {
    "ui://pg/whats-coming@1": {"file": "whats-coming.html", "name": "whats-coming", "title": "What's coming",
                               "description": "Panel C20: forecasts, impacts and actions now, as code worked them "
                                              "out (15-FORECAST-TEAM §13.2).",
                               "detail": True},
}

# How a C20 tool's job is found from its arguments; the track record is the admin's team scope.
JOB_FROM = {"job_id": "SELECT id::text, client_id::text FROM jobs WHERE id = %s",
            "forecast_id": "SELECT job_id::text, client_id::text FROM forecasts WHERE id = %s",
            "impact_id": "SELECT job_id::text, client_id::text FROM forecast_impacts WHERE id = %s"}
TEAM_TOOLS = {"pg_forecast_track_record"}


def panels_dir() -> Path:
    return Path(os.environ.get("PANELS_DIR") or REPO / "apps" / "panels" / "dist")


def api_url() -> str:
    return os.environ.get("API_URL", "http://localhost:8000").rstrip("/")


def ui_meta() -> dict[str, Any]:
    return {"ui": {"csp": {"connectDomains": [api_url()], "resourceDomains": [CDNJS, *FONTS]}}}


def html(uri: str) -> str:
    panel = PANELS[uri]
    path = panels_dir() / panel["file"]
    if not path.is_file():
        raise ResourceError(f"Panel {panel['name']} is not built here (run the apps/panels build).")
    return path.read_text(encoding="utf-8")


def register(server) -> None:
    for uri, p in PANELS.items():
        server.add_resource(FunctionResource(uri=uri, name=p["name"], title=p["title"], description=p["description"],
                                             mime_type=MIME, meta=ui_meta(), fn=lambda u=uri: html(u)))


def is_panel(uri: str) -> bool:
    return uri in PANELS


def _scope(conn, name: str, arguments: dict[str, Any], caller) -> tuple[str, str | None, str | None] | None:
    if name in TEAM_TOOLS:
        return ("team", None, None) if caller.has_role("admin") else None
    for key, sql in JOB_FROM.items():
        if arguments.get(key):
            try:
                row = conn.execute(sql, (str(arguments[key]),)).fetchone()
            except Exception:                                    # a malformed id: the tool already refused it
                return None
            return (f"job:{row[0]}", row[0], row[1]) if row else None
    return None


def token_meta(name: str, entry: dict[str, Any], arguments: dict[str, Any], caller) -> dict[str, Any] | None:
    """The "pg/panel" _meta for a successful call of a tool with a detail-path panel, or None."""
    uri = ((entry.get("_meta") or {}).get("ui") or {}).get("resourceUri")
    if uri not in PANELS or not PANELS[uri].get("detail"):
        return None
    with connect() as conn:
        found = _scope(conn, name, arguments, caller)
        if found is None:
            return None
        scope, job_id, client_id = found
        raw, row = panel_tokens.issue(conn, user_id=caller.user_id, scope=scope, panel=uri, job_id=job_id,
                                      client_id=client_id, oauth_client_id=caller.oauth_client_id)
    from services.mcp.intents import app_url

    web = f"{app_url()}/jobs/{job_id}#whats-coming" if job_id else f"{app_url()}/opportunities"   # "Open in web"
    return {"token": raw, "api": f"{api_url()}/api/panel",
            "expiresAt": row["expires_at"].isoformat().replace("+00:00", "Z"),
            "admin": bool(caller.has_role("admin")),    # shows the Track record tab; #135 still checks the role itself
            "web": web}
