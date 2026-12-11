"""The scripted MCP test client for CI and the nightly run (08 Phase 3 part F; 07 §4.2 "Nightly").

A thin wrapper over services/mcp/scripted.py (KM-15): one person's connection to a Tivor MCP server that does
queued AI work from recorded answers, with no AI. It never confirms anything for a person (confirm forms are
answered only by `confirm`, which a test calls on behalf of the job owner, as the person would in Claude Code).

    client = ScriptedMcpClient(url, "analyst@tivor.local")
    client.work({"scope"}, fixtures)          # -> [{"task_id", "kind", "result"}]
    client.call("pg_scope_get", {"job_id": job})
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import mcp.types as types
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from services.mcp import scripted
from services.mcp.dev_tokens import mint_dev_token

REPLAY = Path(__file__).resolve().parents[1] / "fixtures" / "replay"


def fixtures(name: str = "demo") -> dict[str, dict]:
    """Recorded accepted answers, one per task kind (development-and-testing/tests/fixtures/replay/<name>/<kind>.json)."""
    return scripted.load_fixtures(REPLAY / name)


class ScriptedMcpClient:
    def __init__(self, url: str, email: str, oauth_client: str = "claude-code-dev") -> None:
        self.url, self.email, self.oauth_client = url, email, oauth_client

    def _token(self) -> str:
        return mint_dev_token(self.email, self.oauth_client)          # short-lived: mint per use

    def work(self, kinds: set[str] | None, answers: dict[str, dict], max_tasks: int = 20) -> list[dict]:
        """Do every queued task of these kinds that `answers` has an answer for (a fresh work session per task)."""
        return scripted.run(self.url, self._token(), answers, kinds, max_tasks)

    def _session(self, fn, elicitation_callback=None):
        async def run():
            async with create_mcp_http_client(headers={"Authorization": f"Bearer {self._token()}"}) as http:
                async with streamable_http_client(self.url, http_client=http) as (read, write):
                    async with ClientSession(read, write, elicitation_callback=elicitation_callback) as s:
                        await s.initialize()
                        return await fn(s)
        return asyncio.run(run())

    def call(self, tool: str, args: dict[str, Any] | None = None):
        """One tool call. Returns the SDK result (is_error, structured_content, content)."""
        return self._session(lambda s: s.call_tool(tool, args or {}))

    def confirm(self, prepare_tool: str, args: dict[str, Any]):
        """Run a prepare tool and tick Confirm in its form, as the person does. Only tests call this."""
        async def yes(context, params):
            return types.ElicitResult(action="accept", content={"confirm": True})
        return self._session(lambda s: s.call_tool(prepare_tool, args), elicitation_callback=yes)
