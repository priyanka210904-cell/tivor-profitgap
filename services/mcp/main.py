"""The MCP server app. Start: `python app.py mcp`, then point an MCP client at http://127.0.0.1:8001/mcp

Sign-in: every request needs a bearer token (03 §4). Locally that is a dev token: `python app.py token`.
Tools live in services/mcp/tools/, one module per catalogue group; their text comes from the served pack.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from services.mcp import settings, tools  # noqa: F401  (tools: registers every tool on `mcp`)
from services.mcp.pack import PACK
from services.mcp.server import mcp

# Built before the app so the session manager exists; mounted sub-apps don't get their own lifespan run.
mcp_app = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=settings.stateless())


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Tivor MCP", version=PACK.descriptions_version, lifespan=lifespan)
app.mount("/", mcp_app)
