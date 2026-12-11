"""Record the job owner's "go ahead without bank records" (owner decision E) for every year step 8 asked about.

    python development-and-testing/scripts/go_ahead_no_bank.py <job id>

Step 8 blocks X-01, X-04 and X-05 for a fiscal year with no bank statement and asks `xtest:no_bank_records@<year>`;
the console does not show that question yet. This records the answer as the job owner, the way pg.xtests reads it,
so step 8's next try counts those rows as settled (not passed; they are listed for sign-off).
"""

from __future__ import annotations

import json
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
    from pg.efm.verify import job_dir_of
    from pg.facts import record_go_ahead

    if len(sys.argv) != 2:
        sys.exit("usage: go_ahead_no_bank.py <job id>")
    with connect() as conn:
        job_id, client_id, owner_id = conn.execute(
            "SELECT id::text, client_id::text, owner_id::text FROM jobs WHERE id::text = %s OR code = %s",
            (sys.argv[1], sys.argv[1])).fetchone()
        asked = job_dir_of(conn, job_id) / "step8" / "xtest_questions.json"
        if not asked.exists():
            sys.exit(f"step 8 has not asked anything yet ({asked} is missing)")
        prefix = "xtest:no_bank_records@"
        years = sorted({(q.get("question") or {}).get("subject", "")[len(prefix):]
                        for q in json.loads(asked.read_text(encoding="utf-8"))
                        if (q.get("question") or {}).get("subject", "").startswith(prefix)})
        if not years:
            sys.exit("step 8 did not ask about missing bank records")
        for y in years:
            code = record_go_ahead(conn, client_id, job_id, y, user_id=owner_id)
            print(f"{y}: " + (f"go ahead recorded ({code})" if code else "already recorded"))
