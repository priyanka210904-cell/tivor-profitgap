"""Kept for existing imports: the fixtures and helpers live in development-and-testing/tests/conftest.py.

On harshan the database is not set up for every test (steps 6-8 run on files); these MCP tests need it, so the
`database` fixture is switched on here for this folder only, once per run, before any of its tests.
"""

import pytest

from tests.conftest import session_call  # noqa: F401


@pytest.fixture(scope="session", autouse=True)
def _database_for_mcp_tests(database) -> None:
    """Migrate and seed the local database before the MCP tests (development-and-testing/tests/conftest.py `database`)."""
