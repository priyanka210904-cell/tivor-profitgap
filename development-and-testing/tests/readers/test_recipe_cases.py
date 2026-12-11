"""Every recipe regression case still reads exactly as when it was saved (development-and-testing/scripts/recipe_cases.py):
the same status and record count, the same printed controls, and no layer-(a) check that passed then fails now.
Cases come from development-and-testing/testdata/recipe_cases (synthetic) and testdata-private/recipe_cases (real,
git-ignored; skipped when absent)."""

from __future__ import annotations

import hashlib
import json

import pytest

from scripts.recipe_cases import PRIVATE_CASES, PUBLIC_CASES

CASES = sorted(p for root in (PUBLIC_CASES, PRIVATE_CASES) if root.is_dir() for p in root.iterdir()
               if (p / "plan_a.json").is_file())


@pytest.mark.parametrize("case", CASES or [None], ids=lambda p: p.name if p else "no-cases-yet")
def test_a_saved_case_reads_as_it_did(case):
    if case is None:
        pytest.skip("no recipe cases saved yet: python app.py recipe-case --file <id>")
    from pg.checks import layer_a
    from services.orchestrator.reading import reading_a

    meta = json.loads((case / "expected.json").read_text(encoding="utf-8"))
    data = next(case.glob("file.*")).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    src = {"data": data, "format": meta["format"], "sha256": sha,
           "ctx": {"job_id": "case", "file_id": case.name, "file_sha256": sha, "doc": case.name, "format": meta["format"],
                   "currency": meta["currency"], "locale": meta["locale"]}}
    inv, ext = reading_a(src, json.loads((case / "plan_a.json").read_text(encoding="utf-8")))
    want = meta["expected"]
    assert ext["status"] == want["status"]
    assert len(ext["records"]) == want["records"]
    assert sorted(k for k in ext["controls"] if not k.startswith("_")) == want["controls"]
    now = {c["check_id"]: c["passed"] is not False for c in layer_a.run(ext, inv)["checks"]}
    broke = [k for k, ok in want["checks"].items() if ok and not now.get(k, True)]
    assert not broke, f"checks that passed when the case was saved and fail now: {broke}"
