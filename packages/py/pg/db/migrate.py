"""Migration runner (`python app.py migrate`).

Applies db/migrations/NNNN_*.sql in order, each once, in its own transaction, recorded in
`schema_migrations`. Never edit an applied file: add a new numbered one (the runner stops if one changed).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from pg.db.connect import connect

REPO_ROOT = Path(__file__).resolve().parents[4]
MIGRATIONS_DIR = REPO_ROOT / "db" / "migrations"

TRACKING_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  filename   text PRIMARY KEY,
  sha256     text NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def migrate() -> list[str]:
    files = sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    applied_now: list[str] = []
    with connect(autocommit=True) as conn:
        conn.execute(TRACKING_TABLE)
        done = dict(conn.execute("SELECT filename, sha256 FROM schema_migrations").fetchall())
        for path in files:
            sql = path.read_text(encoding="utf-8")
            digest = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            if path.name in done:
                if done[path.name] != digest:
                    raise SystemExit(
                        f"{path.name} was changed after it was applied. "
                        f"Put the change in a new numbered file instead."
                    )
                continue
            with conn.transaction():
                conn.execute(sql)
                conn.execute(
                    "INSERT INTO schema_migrations (filename, sha256) VALUES (%s, %s)",
                    (path.name, digest),
                )
            applied_now.append(path.name)
    return applied_now


if __name__ == "__main__":
    new = migrate()
    if new:
        for name in new:
            print(f"applied  {name}")
    else:
        print("database is up to date")
