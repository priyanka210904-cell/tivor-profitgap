"""The orchestrator engine tests run against the local database (copied from kamal/mcp, 2026-10-21).

On harshan the database is not set up for every test (steps 6-8 run on files); it is switched on here for this
folder only, once per run, before any of its tests.
"""

import pytest


@pytest.fixture(scope="session", autouse=True)
def _database_for_orchestrator_tests(database) -> None:
    """Migrate and seed the local database before the engine tests (development-and-testing/tests/conftest.py `database`)."""
