"""Load the synthetic demo data (`python app.py seed`). Safe to run more than once.

Inserts the demo users, client and job from services/api/mock.py, and copies the synthetic demo files into FILES_DIR.
`files` table rows are not seeded: their names must be encrypted, which is not built yet (Dev 2).
"""

from __future__ import annotations

import hashlib
import json
import shutil

from pg.db.connect import connect
from services.api import mock
from services.api.routes.uploads import files_dir
from services.mcp.dev_seed import seed_mcp_dev

WORKING_HOURS = json.dumps({"tz": "UTC", "start": "07:00", "end": "21:00"})
US_LOCALE = json.dumps({"decimal": ".", "grouping": "3-3", "date_order": "MDY"})


def seed_database() -> None:
    client = mock.CLIENTS[mock.CLIENT_ID]
    job = mock.JOBS[mock.JOB_ID]
    from services.api.routes.settings import seed_settings

    with connect() as conn:
        seed_settings(conn)                           # registry/settings.yaml defaults (02 §5.6); keeps edits
        for u in mock.USERS:
            conn.execute(
                """INSERT INTO users (id, workos_user_id, email, display_name, roles, working_hours)
                   VALUES (%s, %s, %s, %s, %s::role_t[], %s::jsonb)
                   ON CONFLICT (id) DO NOTHING""",
                (u["id"], f"local-seed-{u['roles'][0]}", u["email"], u["display_name"], u["roles"], WORKING_HOURS),
            )
        conn.execute(
            """INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month,
                                    locale, is_synthetic, created_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, true, %s)
               ON CONFLICT (id) DO NOTHING""",
            (client["id"], client["code"], client["name"], client["country"], client["industry_group"],
             client["currency"], client["fy_start_month"], US_LOCALE, mock.ADMIN_ID),
        )
        conn.execute(
            """INSERT INTO jobs (id, client_id, code, owner_id, reviewer_id)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (id) DO NOTHING""",
            (job["id"], job["client_id"], job["code"], job["owner_id"], job["reviewer_id"]),
        )


def copy_files() -> None:
    target_dir = files_dir()
    for f in mock.FILES.values():
        source = mock.file_path(f)
        if not source.exists():
            print(f"  missing {source} (skipped)")
            continue
        sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
        shutil.copyfile(source, target_dir / sha256)
        print(f"  {f['name']}  ->  {target_dir / sha256}")


if __name__ == "__main__":
    seed_database()
    seed_mcp_dev()
    print("database: 4 demo users, 1 synthetic client, 1 job, dev AI apps for the MCP server")
    print("files:")
    copy_files()
