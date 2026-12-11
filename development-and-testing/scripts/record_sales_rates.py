"""Record the rates a sales register converts at, for a file that prints its converted totals but not the rate.

    python development-and-testing/scripts/record_sales_rates.py <job id> <file id> EUR=90 USD=81

Recorded as the job owner (client_facts kind `rate`); step 8 reads them through pg.compute.inputs.with_person_rates.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def load_env() -> None:
    env = Path(__file__).resolve().parents[2] / ".env"
    for line in env.read_text(encoding="utf-8-sig").splitlines() if env.exists() else []:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


if __name__ == "__main__":
    load_env()
    from pg.db.connect import connect
    from pg.facts import record_rate

    if len(sys.argv) < 4:
        sys.exit("usage: record_sales_rates.py <job id> <file id> CUR=rate [CUR=rate ...]")
    job, file_id, pairs = sys.argv[1], sys.argv[2], sys.argv[3:]
    with connect() as conn:
        job_id, client_id, owner_id = conn.execute(
            "SELECT id::text, client_id::text, owner_id::text FROM jobs WHERE id::text = %s OR code = %s",
            (job, job)).fetchone()
        if not conn.execute("SELECT 1 FROM files WHERE id::text = %s", (file_id,)).fetchone():
            sys.exit(f"no file {file_id}")
        for pair in pairs:
            cur, _, rate = pair.partition("=")
            code = record_rate(conn, client_id, job_id, file_id, cur.strip().upper(), rate.strip(), user_id=owner_id)
            print(f"{file_id} {cur}: " + (f"rate {rate} recorded ({code})" if code else "already recorded"))
