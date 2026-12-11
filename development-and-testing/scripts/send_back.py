"""Record a job owner's "Try once more" (send_back) on a job's open escalation (local development only).

    python development-and-testing/scripts/send_back.py J-2026-RIL001 "why"

Calls the same engine.decide_escalation the job page uses (audited, listed for sign-off). The person is the job's
owner. Nothing is decided unless you run it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "packages" / "py"), str(ROOT)]
for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

from pg.db.connect import connect  # noqa: E402
from services.orchestrator import engine  # noqa: E402

code = sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__)
note = sys.argv[2] if len(sys.argv) > 2 else "try once more"
with connect() as conn:
    row = conn.execute("""SELECT e.id::text, j.owner_id::text FROM escalations e JOIN jobs j ON j.id = e.job_id
                          WHERE j.code = %s AND e.closed_at IS NULL ORDER BY e.opened_at DESC LIMIT 1""",
                       (code,)).fetchone()
    if row is None:
        sys.exit(f"{code}: no open escalation")
    engine.decide_escalation(conn, row[0], decided_by=row[1], kind="send_back", via="web", note=note)
    print(f"{code}: send back recorded (escalation {row[0]})")
