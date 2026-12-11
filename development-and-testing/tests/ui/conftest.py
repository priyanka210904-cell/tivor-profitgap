"""development-and-testing/tests/ui: static checks of the web console. They read files only, so they do not need the database
fixture of development-and-testing/tests/conftest.py; this no-op override lets them run without Postgres."""

import pytest


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    return None
