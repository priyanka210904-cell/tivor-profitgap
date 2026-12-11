"""Print the current 6-digit sign-in code of a synthetic dev login (no authenticator app needed).

    python development-and-testing/scripts/dev_code.py analyst@tivor.local

Local development only, like `python app.py dev-logins`: refuses when PG_ENV is staging or production, and refuses
any email that is not a synthetic `.local` address. The code changes every 30 seconds; type it in before it does.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "packages" / "py")]

from app import load_env  # noqa: E402

load_env()

from pg.auth import provider  # noqa: E402
from pg.auth.totp import code_at  # noqa: E402
from pg.db.connect import connect  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    email = argv[0]
    if not email.lower().endswith(".local"):
        print(f"Refused: dev codes are only for synthetic .local people ({email}).")
        return 1
    provider()                                       # refuses when PG_ENV is staging or production
    with connect() as conn:
        row = conn.execute("""SELECT d.totp_secret FROM users u JOIN dev_users d ON d.user_id = u.id
                               WHERE u.email = %s""", (email,)).fetchone()
    if row is None:
        print(f"No dev login for {email}. Run:  python app.py dev-logins --email {email}")
        return 1
    now = int(time.time())
    print(f"Code for {email}: {code_at(row[0], now)}  (valid for {30 - now % 30} more seconds)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
