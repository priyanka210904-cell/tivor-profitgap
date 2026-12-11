"""Shared test setup.

- Makes `pg` (packages/py), the repo root and development-and-testing/tests/steps78 importable (harshan; steps 6-8 run on files, no database).
- The database (migrated and seeded once), a real MCP server on a free port, and an MCP client helper (copied from
  kamal/mcp, 2026-10-21). Only the folders that need the database switch it on, in their own conftest.py
  (development-and-testing/tests/mcp, development-and-testing/tests/orchestrator). Every other test runs with no database and without the MCP libraries.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT = REPO_ROOT
for p in (str(ROOT / "packages" / "py"), str(ROOT), str(ROOT / "development-and-testing" / "tests" / "steps78")):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load_dotenv() -> None:
    """Same rule as app.py: .env fills settings that are not already set."""
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()
os.environ.pop("DEV_AUTO_SIGNIN", None)     # a developer's automatic sign-in (services/api/dev_signin.py): tests sign in


@pytest.fixture(autouse=True)
def _no_dev_auto_signin(monkeypatch):
    """Also per test: a module that reads .env on import (ops/audit/verify.py) puts DEV_AUTO_SIGNIN back after the
    pop above, and create_app() then refuses to start in staging or production (test_dev_routes, 2026-11-23).
    A test that needs it sets it itself."""
    monkeypatch.delenv("DEV_AUTO_SIGNIN", raising=False)


def _use_test_database() -> None:
    """TEST_DATABASE_URL (in .env, e.g. .../tivor_test): the tests run on a database of their own, created on first
    use, so their jobs never land in the development data. CI sets only DATABASE_URL (a fresh database per run)."""
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url or os.environ.get("DATABASE_URL") == test_url:
        return
    import psycopg

    base, _, name = test_url.rpartition("/")
    if not name.replace("_", "").isalnum():
        raise RuntimeError(f"TEST_DATABASE_URL must end in a plain database name, not {name!r}")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as admin:
        if admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is None:
            admin.execute(f'CREATE DATABASE "{name}"')
    os.environ["DATABASE_URL"] = test_url


_use_test_database()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# The test MCP server's address is fixed here, before any test imports server code: a module that reads the
# public URL at import time (the auth settings, the Protected Resource Metadata) must see this address, not the
# .env default (that is how CI got `localhost:8001` in the PRM document while the server ran on a random port).
MCP_PORT = int(os.environ.setdefault("TIVOR_TEST_MCP_PORT", str(_free_port())))   # once per run, even when
                                                     # this file is imported twice (as conftest and tests.conftest)
os.environ["MCP_PUBLIC_URL"] = f"http://127.0.0.1:{MCP_PORT}/mcp"
os.environ["MCP_ISSUER_URL"] = f"http://127.0.0.1:{MCP_PORT}"


@pytest.fixture(scope="session")
def database() -> None:
    """Migrate and seed the local database once per run (both are safe to repeat)."""
    from pg.db.connect import ping
    from pg.db.migrate import migrate

    if not ping():
        pytest.fail("No database. Start it with: python app.py db")
    migrate()
    from scripts.seed import seed_database
    from services.mcp.dev_seed import seed_mcp_dev

    seed_database()
    seed_mcp_dev()


@pytest.fixture(scope="session")
def mcp_url() -> Iterator[str]:
    import uvicorn

    port = MCP_PORT
    url = f"http://127.0.0.1:{port}/mcp"
    # The token audience must equal the server's public URL (03 §4.2); set again in case a test changed it.
    os.environ["MCP_PUBLIC_URL"] = url
    os.environ["MCP_ISSUER_URL"] = f"http://127.0.0.1:{port}"
    from services.mcp.main import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            pytest.fail("MCP server did not start")
        time.sleep(0.05)
    yield url
    server.should_exit = True
    thread.join(timeout=5)


def session_call(url: str, fn, token: str | None = None, elicitation_callback=None):
    """Open one MCP session (with a bearer token if given) and run fn(session).

    elicitation_callback answers the server's confirm forms, as the person would in Claude Code."""
    import asyncio

    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    async def run():
        headers = {"Authorization": f"Bearer {token}"} if token else None
        async with create_mcp_http_client(headers=headers) as http:
            async with streamable_http_client(url, http_client=http) as (read, write):
                async with ClientSession(read, write, elicitation_callback=elicitation_callback) as session:
                    await session.initialize()
                    return await fn(session)

    return asyncio.run(run())
