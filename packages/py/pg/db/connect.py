"""The one way to connect to Postgres. The address comes from DATABASE_URL in .env."""

from __future__ import annotations

import psycopg

from pg.core.env import require_env


def connect(autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(require_env("DATABASE_URL"), autocommit=autocommit)


def ping() -> bool:
    """True if the database answers. Never raises."""
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False
