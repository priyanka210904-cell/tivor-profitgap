"""Panel C20 "What's coming", server side (B-5; 15-FORECAST-TEAM §13.2; 03 §9.3, §9.4, §9.6; 02 §19.2 Auth row and
§19.5 `panel.data`; 05 UI-P04; CLAUDE.md S3, S4, W11).

1. The MCP server serves the panel: `ui://pg/whats-coming@1` is listed and read as one HTML document with MIME type
   `text/html;profile=mcp-app` and `_meta.ui.csp` (Chart.js only from cdnjs; data only from our API).
2. The detail path: a C20 tool result carries a panel token in its `_meta` (never in what the model reads as content):
   5 minutes, read-only, one scope (`job:<id>`, or `team` for an admin's track record), stored only as a hash.
3. `GET /api/panel/*` takes that token (Bearer) from the two sandbox origins only, answers with the same display strings
   as the chat tools, refuses another job (REFUSED_SCOPE), an expired or unknown token (SESSION_EXPIRED) and any other
   origin (REFUSED_SCOPE), and logs every read per panel token. A panel token opens nothing else.

Synthetic data only: the G10c world of tests/prescribe/test_forecast_step.py, as in tests/mcp/test_forecast_tools.py.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta

import pytest

from pg.db.connect import connect
from services.mcp.intents import app_url
from tests.conftest import session_call
from tests.mcp.test_forecast_tools import _email, shown  # noqa: F401
from tests.mcp.test_queue import _call, _new_analyst
from tests.prescribe.test_forecast_step import forecasts, metrics_registry, step10, storage_dir, world  # noqa: F401
from tests.prescribe.test_whats_coming_view import no_raw_numbers

URI = "ui://pg/whats-coming@1"
CLAUDE_ORIGIN = "https://0f3a9c1d.claudemcpcontent.com"
STUB = "<!doctype html><html><head><title>What's coming</title></head><body><main id='app'></main></body></html>"


@pytest.fixture()
def panels_dir(tmp_path, monkeypatch):
    """A built panel bundle stand-in: the server reads apps/panels/dist unless PANELS_DIR names another folder."""
    (tmp_path / "whats-coming.html").write_text(STUB, encoding="utf-8")
    monkeypatch.setenv("PANELS_DIR", str(tmp_path))
    monkeypatch.setenv("API_URL", "https://api.tivor.test")
    return tmp_path


@pytest.fixture()
def api():
    from fastapi.testclient import TestClient

    from services.api.main import app

    with TestClient(app) as c:
        yield c


def _panel_meta(result) -> dict:
    meta = result.meta or {}
    return meta.get("pg/panel") or {}


def _token_for(mcp_url, email, tool="pg_forecast_list", **args) -> str:
    out = _call(mcp_url, email, tool, args)
    assert not out.is_error, out
    tok = _panel_meta(out).get("token")
    assert tok, out.meta
    return tok


def _get(api, path, token, origin=CLAUDE_ORIGIN, **params):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if origin:
        headers["Origin"] = origin
    return api.get(path, params=params, headers=headers)


def _reason(r) -> str:
    return r.json()["error"]["reason"]


# --- 1. the panel resource ------------------------------------------------------------------------------------------

def test_the_server_lists_the_whats_coming_panel(mcp_url, panels_dir):
    from services.mcp.dev_tokens import mint_dev_token

    with connect() as conn:
        email = _new_analyst(conn)
    listed = session_call(mcp_url, lambda s: s.list_resources(), mint_dev_token(email, "claude-code-dev")).resources
    mine = [r for r in listed if str(r.uri) == URI]
    assert len(mine) == 1 and mine[0].mime_type == "text/html;profile=mcp-app"


def test_reading_the_panel_returns_one_html_document_with_its_csp(mcp_url, panels_dir):
    from services.mcp.dev_tokens import mint_dev_token

    with connect() as conn:
        email = _new_analyst(conn)
    read = session_call(mcp_url, lambda s: s.read_resource(URI), mint_dev_token(email, "claude-code-dev"))
    (content,) = read.contents
    assert content.mime_type == "text/html;profile=mcp-app"
    assert content.text == STUB
    csp = (content.meta or {})["ui"]["csp"]
    assert csp["resourceDomains"] == ["https://cdnjs.cloudflare.com",     # Chart.js 4.4.1 (03 §9.3)
                                      "https://fonts.googleapis.com", "https://fonts.gstatic.com"]
    # Inter and IBM Plex Mono (U4), the one font service tokens.css loads (03 §13 privacy rule)
    assert csp["connectDomains"] == ["https://api.tivor.test"]            # the detail path only (03 §9.4)


def test_reading_the_panel_without_a_built_bundle_says_so(mcp_url, tmp_path, monkeypatch):
    from services.mcp.dev_tokens import mint_dev_token

    monkeypatch.setenv("PANELS_DIR", str(tmp_path))                     # empty: nothing built
    with connect() as conn:
        email = _new_analyst(conn)

    async def read(s):
        try:
            await s.read_resource(URI)
        except Exception as exc:                                        # the SDK raises the server's error
            return str(exc)
        return "read"

    said = session_call(mcp_url, read, mint_dev_token(email, "claude-code-dev"))
    assert said != "read" and "not built" in said


# --- 2. the panel token in the tool result -------------------------------------------------------------------------

def test_a_c20_tool_result_carries_a_job_panel_token_the_model_does_not_read(mcp_url, panels_dir, shown):
    out = _call(mcp_url, _email(shown.owner_id), "pg_forecast_list", {"job_id": shown.job_id})
    assert not out.is_error, out
    panel = _panel_meta(out)
    assert set(panel) == {"token", "api", "expiresAt", "admin", "web"} and panel["api"] == "https://api.tivor.test/api/panel"
    assert panel["admin"] is False                                         # the tab only; #135 checks the role itself
    assert panel["web"] == f"{app_url()}/jobs/{shown.job_id}#whats-coming"  # "Open in web" (15 §13.2)
    model_sees = json.dumps(out.structured_content) + "".join(getattr(c, "text", "") for c in out.content)
    assert panel["token"] not in model_sees                                # only the panel gets it (03 §9.4)
    with connect() as conn:
        row = conn.execute("""SELECT scope, job_id::text, expires_at - created_at, user_id::text FROM panel_tokens
                              WHERE token_hash = %s""",
                           (hashlib.sha256(panel["token"].encode()).digest(),)).fetchone()
        raw = conn.execute("SELECT count(*) FROM panel_tokens WHERE token_hash = %s",
                           (panel["token"].encode(),)).fetchone()[0]
    assert row[:3] == (f"job:{shown.job_id}", shown.job_id, timedelta(minutes=5)) and row[3] == shown.owner_id
    assert raw == 0                                                        # the raw token is never stored


def test_every_job_scoped_c20_tool_carries_a_token_for_its_own_job(mcp_url, panels_dir, shown):
    email = _email(shown.owner_id)
    with connect() as conn:
        fid = conn.execute("SELECT id::text FROM forecasts WHERE job_id = %s LIMIT 1", (shown.job_id,)).fetchone()[0]
    for tool, args in (("pg_forecast_impacts_list", {"job_id": shown.job_id}),
                       ("pg_forecast_lastcheck_get", {"job_id": shown.job_id}),
                       ("pg_forecast_get", {"forecast_id": fid}),
                       ("pg_forecast_backtest_get", {"forecast_id": fid})):
        tok = _token_for(mcp_url, email, tool, **args)
        with connect() as conn:
            scope = conn.execute("SELECT scope FROM panel_tokens WHERE token_hash = %s",
                                 (hashlib.sha256(tok.encode()).digest(),)).fetchone()[0]
        assert scope == f"job:{shown.job_id}", tool


def test_a_refused_call_carries_no_token(mcp_url, panels_dir, shown):
    with connect() as conn:
        outsider = _new_analyst(conn, roles=("builder",), member_of=None)   # sees no client's forecasts
    out = _call(mcp_url, outsider, "pg_forecast_list", {"job_id": shown.job_id})
    assert out.is_error and _panel_meta(out) == {}


def test_tools_without_a_panel_carry_no_token(mcp_url, panels_dir):
    with connect() as conn:
        email = _new_analyst(conn)
    out = _call(mcp_url, email, "pg_whoami")
    assert not out.is_error and _panel_meta(out) == {}


# --- 3. the panel API ----------------------------------------------------------------------------------------------

def test_the_panel_reads_the_same_strings_as_the_chat_tools(mcp_url, panels_dir, shown, api):
    email = _email(shown.owner_id)
    tok = _token_for(mcp_url, email, job_id=shown.job_id)
    r = _get(api, "/api/panel/forecast", tok, job_id=shown.job_id)
    assert r.status_code == 200, r.text
    assert r.headers["access-control-allow-origin"] == CLAUDE_ORIGIN
    body = r.json()
    listed = _call(mcp_url, email, "pg_forecast_list", {"job_id": shown.job_id}).structured_content
    impacts = _call(mcp_url, email, "pg_forecast_impacts_list", {"job_id": shown.job_id}).structured_content
    last = _call(mcp_url, email, "pg_forecast_lastcheck_get", {"job_id": shown.job_id}).structured_content
    assert set(body) == {"list", "impacts", "lastcheck", "series", "extras"}   # the tools' answers, plus one key
    assert body["list"] == listed and body["impacts"] == impacts and body["lastcheck"] == last
    fids = [s["forecast_id"] for s in listed["series"] if s.get("forecast_id")]
    assert fids and [d["forecast_id"] for d in body["series"]] == fids
    one = _call(mcp_url, email, "pg_forecast_get", {"forecast_id": fids[0]}).structured_content
    assert body["series"][0] == one
    no_raw_numbers(body)


def test_how_we_tested_this_is_read_for_a_forecast_of_the_tokens_job(mcp_url, panels_dir, shown, api):
    email = _email(shown.owner_id)
    with connect() as conn:
        fid = conn.execute("SELECT id::text FROM forecasts WHERE job_id = %s LIMIT 1", (shown.job_id,)).fetchone()[0]
    tok = _token_for(mcp_url, email, job_id=shown.job_id)
    r = _get(api, "/api/panel/forecast-backtest", tok, forecast_id=fid, page="1")
    assert r.status_code == 200, r.text
    chat = _call(mcp_url, email, "pg_forecast_backtest_get", {"forecast_id": fid, "page": 1}).structured_content
    assert r.json() == chat


def test_every_panel_read_is_logged_with_its_token(mcp_url, panels_dir, shown, api):
    tok = _token_for(mcp_url, _email(shown.owner_id), job_id=shown.job_id)
    with connect() as conn:
        tid = conn.execute("SELECT id::text FROM panel_tokens WHERE token_hash = %s",
                           (hashlib.sha256(tok.encode()).digest(),)).fetchone()[0]
    assert _get(api, "/api/panel/forecast", tok, job_id=shown.job_id).status_code == 200
    with connect() as conn:
        rows = conn.execute("""SELECT outcome::text, user_id::text, job_id::text, channel::text FROM audit_events
                               WHERE action = 'panel.data' AND reason LIKE %s""", (f"%{tid}%",)).fetchall()
    assert rows == [("ok", shown.owner_id, shown.job_id, "web")]


def test_no_token_or_an_unknown_one_is_refused(api, panels_dir, shown):
    r = _get(api, "/api/panel/forecast", None, job_id=shown.job_id)
    assert r.status_code == 401 and _reason(r) == "SESSION_EXPIRED"
    r = _get(api, "/api/panel/forecast", "pt_" + uuid.uuid4().hex, job_id=shown.job_id)
    assert r.status_code == 401 and _reason(r) == "SESSION_EXPIRED"


def test_a_token_after_five_minutes_is_refused(mcp_url, panels_dir, shown, api):
    tok = _token_for(mcp_url, _email(shown.owner_id), job_id=shown.job_id)
    with connect() as conn:
        conn.execute("UPDATE panel_tokens SET expires_at = now() - interval '1 second' WHERE token_hash = %s",
                     (hashlib.sha256(tok.encode()).digest(),))
    r = _get(api, "/api/panel/forecast", tok, job_id=shown.job_id)
    assert r.status_code == 401 and _reason(r) == "SESSION_EXPIRED"


def test_a_token_for_one_job_cannot_read_another(mcp_url, panels_dir, shown, api):
    tok = _token_for(mcp_url, _email(shown.owner_id), job_id=shown.job_id)
    with connect() as conn:
        other = conn.execute("SELECT id::text FROM jobs WHERE id <> %s LIMIT 1", (shown.job_id,)).fetchone()[0]
    r = _get(api, "/api/panel/forecast", tok, job_id=other)
    assert r.status_code == 403 and _reason(r) == "REFUSED_SCOPE"
    with connect() as conn:
        fid = conn.execute("SELECT id::text FROM forecasts WHERE job_id <> %s LIMIT 1", (shown.job_id,)).fetchone()
    if fid:
        r = _get(api, "/api/panel/forecast-backtest", tok, forecast_id=fid[0])
        assert r.status_code == 403 and _reason(r) == "REFUSED_SCOPE"


def test_only_the_sandbox_origins_may_read(mcp_url, panels_dir, shown, api, monkeypatch):
    tok = _token_for(mcp_url, _email(shown.owner_id), job_id=shown.job_id)
    for origin in ("https://evil.example", "https://claudemcpcontent.com.evil.example", None):
        r = _get(api, "/api/panel/forecast", tok, origin=origin, job_id=shown.job_id)
        assert r.status_code == 403 and _reason(r) == "REFUSED_SCOPE", origin
        assert "access-control-allow-origin" not in r.headers
    monkeypatch.setenv("PANEL_ORIGINS", "https://tivor-panels.chatgpt.example")     # ChatGPT's ui.domain, set per env
    r = _get(api, "/api/panel/forecast", tok, origin="https://tivor-panels.chatgpt.example", job_id=shown.job_id)
    assert r.status_code == 200


def test_the_preflight_answers_only_a_sandbox_origin(api, panels_dir):
    ok = api.options("/api/panel/forecast", headers={"Origin": CLAUDE_ORIGIN, "Access-Control-Request-Method": "GET",
                                                     "Access-Control-Request-Headers": "authorization"})
    assert ok.status_code == 204 and ok.headers["access-control-allow-origin"] == CLAUDE_ORIGIN
    assert ok.headers["access-control-allow-methods"] == "GET"
    bad = api.options("/api/panel/forecast", headers={"Origin": "https://evil.example",
                                                      "Access-Control-Request-Method": "GET"})
    assert bad.status_code == 403 and "access-control-allow-origin" not in bad.headers


def test_a_panel_token_opens_nothing_outside_the_panel_api(mcp_url, panels_dir, shown, api):
    tok = _token_for(mcp_url, _email(shown.owner_id), job_id=shown.job_id)
    r = api.get(f"/api/jobs/{shown.job_id}/forecasts", headers={"Authorization": f"Bearer {tok}",
                                                                  "Origin": CLAUDE_ORIGIN})
    assert r.status_code == 401


def test_a_suspended_person_s_token_stops_working(mcp_url, panels_dir, shown, api):
    with connect() as conn:
        email = _new_analyst(conn, member_of=shown.client_id)
        uid = conn.execute("SELECT id::text FROM users WHERE email = %s", (email,)).fetchone()[0]
    tok = _token_for(mcp_url, email, job_id=shown.job_id)
    assert _get(api, "/api/panel/forecast", tok, job_id=shown.job_id).status_code == 200
    with connect() as conn:
        conn.execute("UPDATE users SET status = 'suspended' WHERE id = %s", (uid,))
    r = _get(api, "/api/panel/forecast", tok, job_id=shown.job_id)
    assert r.status_code == 401 and _reason(r) == "SESSION_EXPIRED"


def test_the_track_record_tab_needs_an_admins_team_token(mcp_url, panels_dir, shown, api):
    email = _email(shown.owner_id)
    job_tok = _token_for(mcp_url, email, job_id=shown.job_id)
    r = _get(api, "/api/panel/forecast-track-record", job_tok)
    assert r.status_code == 403 and _reason(r) == "REFUSED_SCOPE"
    with connect() as conn:
        admin = _new_analyst(conn, roles=("admin",), member_of=None)
    out = _call(mcp_url, admin, "pg_forecast_track_record", {})
    assert not out.is_error, out
    tok = _panel_meta(out)["token"]
    with connect() as conn:
        scope = conn.execute("SELECT scope FROM panel_tokens WHERE token_hash = %s",
                             (hashlib.sha256(tok.encode()).digest(),)).fetchone()[0]
    assert scope == "team"
    assert _panel_meta(out)["admin"] is True and _panel_meta(out)["web"] == f"{app_url()}/opportunities"
    r = _get(api, "/api/panel/forecast-track-record", tok)
    assert r.status_code == 200 and r.json() == out.structured_content
    r = _get(api, "/api/panel/forecast", tok, job_id=shown.job_id)
    assert r.status_code == 403 and _reason(r) == "REFUSED_SCOPE"


def test_the_panel_api_is_read_only(mcp_url, panels_dir, shown, api):
    tok = _token_for(mcp_url, _email(shown.owner_id), job_id=shown.job_id)
    r = api.post("/api/panel/forecast", params={"job_id": shown.job_id},
                 headers={"Authorization": f"Bearer {tok}", "Origin": CLAUDE_ORIGIN})
    assert r.status_code == 405
