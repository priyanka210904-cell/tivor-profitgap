"""Write an encrypted copy of every plain step 3-5 reading object of older jobs (pg.readings_store).

    python development-and-testing/scripts/reencrypt_readings.py --job <job id> [--job ...]
    python development-and-testing/scripts/reencrypt_readings.py --all

Before 2026-12-02 readings were stored as plain JSON at `jobs/<job>/files/<file>/<name>.json`. This writes the
encrypted copy at `c/<client>/j/<job>/readings/<file>/<name>.json`, which `load` then prefers. The plain copies are
NOT deleted (CLAUDE.md §0 item 21): removing them is the owner's decision. Local (filesystem) storage only: the
object listing walks FILES_DIR. Runs on request; nothing calls it automatically.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "packages" / "py"), str(REPO)]

from pg import readings_store, storage  # noqa: E402
from pg.db.connect import connect  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--job", action="append", default=[], help="a job id (repeatable)")
    ap.add_argument("--all", action="store_true", help="every job with plain readings under jobs/")
    args = ap.parse_args(argv)
    jobs = list(args.job)
    if args.all:
        root = Path(storage._path("jobs"))
        jobs += sorted(p.name for p in root.iterdir() if (p / "files").is_dir()) if root.is_dir() else []
    if not jobs:
        ap.error("name --job <id> or --all")
    failed = 0
    with connect() as conn:
        for job in jobs:
            try:
                out = readings_store.reencrypt_legacy(conn, job)
                conn.commit()
            except Exception as err:            # one job's problem (unknown job, shredded client) never stops the rest
                conn.rollback()
                failed += 1
                print(f"{job}: not done: {err}")
                continue
            print(f"{job}: {len(out['copied'])} encrypted copies written, {len(out['skipped'])} skipped "
                  "(plain copies kept)")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
