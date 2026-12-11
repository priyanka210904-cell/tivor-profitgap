"""Per-request database connections for the API (02 §5.3; CLAUDE.md S3).

    with rls_connection(user.user_id) as conn:      # role tivor_api, app.user_id set
        conn.execute("SELECT ... FROM jobs ...")    # row-level security decides which rows exist

The connection is opened for this one request and closed at the end of the block. Before it is handed out it runs
`SET ROLE tivor_api`, `set_config('app.user_id', <id>, false)` and clears `app.client_id` (that one is only for a
worker running one job), and commits that setup. They are session settings on purpose: a `conn.commit()` or
`conn.rollback()` inside the block never drops the connection back to the login role, so row-level security stays on
for every statement of the request. Nothing outlives the request because the connection is closed.

On leaving the block the open transaction commits; on any exception it rolls back (and the exception goes on).
For a refused-and-logged request (S3, S4) write the audit row and call `conn.commit()` before raising, or the
rollback removes the row.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Iterator

import psycopg

from pg.db.connect import connect

API_ROLE = "tivor_api"


@contextmanager
def rls_connection(user_id: str) -> Iterator[psycopg.Connection]:
    user_id = str(uuid.UUID(str(user_id)))              # refuse anything that is not a uuid before it reaches SQL
    with connect() as conn:                             # commits on success, rolls back on error, then closes
        conn.execute(f"SET ROLE {API_ROLE}")
        conn.execute("SELECT set_config('app.user_id', %s, false), set_config('app.client_id', '', false)",
                     (user_id,))
        conn.commit()                                   # a later rollback cannot undo the role switch
        yield conn
