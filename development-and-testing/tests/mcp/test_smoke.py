"""MCP server smoke test over real streamable HTTP, using the SDK's own client."""

from __future__ import annotations

from services.mcp.dev_tokens import mint_dev_token
from tests.mcp.conftest import session_call


def test_round_trip_with_a_read_only_tool(mcp_url: str) -> None:
    token = mint_dev_token("analyst@tivor.local", "claude-code-dev")
    tools = {t.name: t for t in session_call(mcp_url, lambda s: s.list_tools(), token).tools}
    ann = tools["pg_connection_test"].annotations
    assert (ann.read_only_hint, ann.destructive_hint, ann.open_world_hint) == (True, False, False)
    result = session_call(mcp_url, lambda s: s.call_tool("pg_connection_test", {}), token)
    assert not result.is_error and result.structured_content["ok"] is True
