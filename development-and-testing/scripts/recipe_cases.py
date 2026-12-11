"""Recipe regression cases: every file a reading plan has been proved on becomes a case that later changes to the
readers, the interpreter or the checks must keep passing (accuracy work, 2026-11-27). A fix made for one bank's or
one package's layout must never break another's.

    python app.py recipe-case --file <file id> [--name <case name>]

writes <cases>/<name>/ with the original file, the confirmed reading plan (plan_a.json) and what code read with it
(expected.json: record count, printed controls, every layer-(a) check). <cases> is
development-and-testing/testdata/recipe_cases for a SYNTHETIC client, and testdata-private/recipe_cases (git-ignored)
for a real one: a real client's file never goes into this repo (CLAUDE.md S6). The test
development-and-testing/tests/readers/test_recipe_cases.py runs every case in both folders.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_CASES = ROOT / "development-and-testing" / "testdata" / "recipe_cases"
PRIVATE_CASES = ROOT / "testdata-private" / "recipe_cases"


def plan_for(conn, file_id: str) -> dict | None:
    """The plan reader A used for this file: the confirmed (or template) plan of its step 3, else the plan proved on
    it."""
    row = conn.execute(
        """SELECT r.body FROM recipes r JOIN tasks t ON t.id = r.proposed_task_id JOIN job_steps s ON s.id = t.job_step_id
           WHERE s.file_id = %s AND s.step_no = 3 AND r.status IN ('confirmed', 'template')
           ORDER BY r.confirmed_at DESC NULLS LAST LIMIT 1""", (file_id,)).fetchone()
    if row is None:
        row = conn.execute("""SELECT body FROM recipes WHERE proven_on_file_id = %s AND status IN ('confirmed', 'template')
                              ORDER BY version DESC LIMIT 1""", (file_id,)).fetchone()
    return row[0] if row else None


def expected_of(src: dict, plan: dict) -> dict:
    from pg.checks import layer_a
    from services.orchestrator.reading import reading_a

    inv, ext = reading_a(src, plan)
    if ext.get("status") != "extracted":
        raise SystemExit("This plan does not read the file now; a case is made only from a plan that works.")
    result = layer_a.run(ext, inv)
    return {"status": ext["status"], "records": len(ext["records"]),
            "controls": sorted(k for k in ext["controls"] if not k.startswith("_")),
            "checks": {c["check_id"]: c["passed"] is not False for c in result["checks"]}}


def export(conn, file_id: str, name: str | None = None) -> Path:
    from services.orchestrator.reading import source

    plan = plan_for(conn, file_id)
    if plan is None:
        raise SystemExit("No confirmed reading plan for this file yet (step 3 must have passed).")
    synthetic, original = conn.execute(
        """SELECT c.is_synthetic, f.original_ext FROM files f JOIN clients c ON c.id = f.client_id WHERE f.id = %s""",
        (file_id,)).fetchone()
    src = source(conn, file_id)
    name = re.sub(r"[^a-z0-9_-]+", "_", (name or f"{plan.get('doc_type', 'file')}_{src['format']}_{file_id[:8]}").lower())
    folder = (PUBLIC_CASES if synthetic else PRIVATE_CASES) / name
    folder.mkdir(parents=True, exist_ok=True)
    ext = (original or f".{src['format']}").lstrip(".")
    (folder / f"file.{ext}").write_bytes(src["data"])
    (folder / "plan_a.json").write_text(json.dumps(plan, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    meta = {"format": src["format"], "currency": src["ctx"]["currency"], "locale": src["ctx"]["locale"],
            "expected": expected_of(src, plan)}
    (folder / "expected.json").write_text(json.dumps(meta, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    return folder


def main(argv: list[str]) -> int:
    from pg.db.connect import connect

    if "--file" not in argv:
        print(__doc__)
        return 2
    file_id = argv[argv.index("--file") + 1]
    name = argv[argv.index("--name") + 1] if "--name" in argv else None
    with connect() as conn:
        folder = export(conn, file_id, name)
    where = "this repo (synthetic client)" if PUBLIC_CASES in folder.parents else "testdata-private (git-ignored)"
    print(f"Saved the case in {folder} ({where}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
