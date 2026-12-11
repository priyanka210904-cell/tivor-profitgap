"""Outside sources in chat (change request 2026-11-22 B1-B4; add-on 03 #172, #174): members read the list with the same
code as the web; asking again is admin-only, refuses the same cases as the web, and a model cannot commit it (the
commit is hidden and needs the panel's nonce). No tool approves a source or takes a web address."""

from __future__ import annotations

from pg.db.connect import connect
from pg.ext import actions as A
from pg.ext import store
from tests.mcp.test_forecast_tools import _tools
from tests.mcp.test_queue import _call, _new_analyst, _reason

SOURCE = "bls.ces.avg_hourly_earnings.retail_trade.nsa"


def test_members_see_the_list_and_the_commit_is_hidden(mcp_url: str) -> None:
    with connect() as conn:
        analyst = _new_analyst(conn)
    tools = _tools(mcp_url, analyst)
    assert "pg_external_sources_list" in tools
    commit = tools.get("pg_external_refresh")
    assert commit is None or (commit.meta or {}).get("ui", {}).get("visibility") == ["app"]
    assert not [t for t in tools if t.startswith("pg_external") and ("approve" in t or "url" in t)]


def test_chat_lists_what_the_web_lists(mcp_url: str) -> None:
    with connect() as conn:
        analyst = _new_analyst(conn)
        store.sync_sources(conn)
        expected = A.sources_list(conn)
    r = _call(mcp_url, analyst, "pg_external_sources_list", {})
    assert not r.is_error, r
    assert [s["source_id"] for s in r.structured_content["sources"]] == [s["source_id"] for s in expected["sources"]]


def test_an_analyst_is_refused_like_on_the_web_and_a_model_cannot_commit(mcp_url: str) -> None:
    with connect() as conn:
        analyst = _new_analyst(conn)
    r = _call(mcp_url, analyst, "pg_external_refresh_prepare", {"source_id": SOURCE})
    assert r.is_error and _reason(r) in ("REFUSED_ROLE", "UNKNOWN_TOOL")
    r = _call(mcp_url, analyst, "pg_external_refresh", {"intent_id": "00000000-0000-4000-8000-000000000000"})
    assert r.is_error and _reason(r) in ("REFUSED_ROLE", "NONCE_MISSING", "NOT_FOUND", "UNKNOWN_TOOL")


def test_registering_a_figure_takes_no_value_and_a_model_cannot_commit_it(mcp_url: str) -> None:
    from services.api import mock
    with connect() as conn:
        analyst = _new_analyst(conn)
    tools = _tools(mcp_url, analyst)
    prep = tools["pg_external_register_prepare"]
    assert "value" not in (prep.input_schema or {}).get("properties", {})
    r = _call(mcp_url, analyst, "pg_external_register_prepare",
              {"client_id": mock.CLIENT_ID, "file_id": "00000000-0000-4000-8000-000000000000",
               "source_id": "irs.soi.manual_file", "client_metric": "contribution_pct", "label": "Synthetic share",
               "period": "2025", "unit": "percent", "downloaded_on": "2026-11-20", "sheet": "Table 1", "cell": "B5"})
    assert r.is_error and _reason(r) in ("REFUSED_STAGE_LOCKED", "NOT_FOUND", "NOT_MEMBER")   # not approved / no file
    r = _call(mcp_url, analyst, "pg_external_register", {"intent_id": "00000000-0000-4000-8000-000000000000"})
    assert r.is_error and _reason(r) in ("NONCE_MISSING", "NOT_FOUND")
