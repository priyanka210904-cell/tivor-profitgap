"""Step 3's library draft (services/orchestrator/recipe_step.library_draft): a saved plan from pg/recipes/templates
is offered to the first try's writer only when it already reads the file and passes every layer-(a) check on it."""

from __future__ import annotations

import hashlib

from tests.readers.readers_support import LOCALE, SYNTHETIC

from services.orchestrator.recipe_step import draft_note, library_draft


def _src(name: str, data: bytes | None = None) -> dict:
    path = SYNTHETIC / "corpus" / name
    data = path.read_bytes() if data is None else data
    fmt, sha = name.rsplit(".", 1)[1], hashlib.sha256(data).hexdigest()
    return {"data": data, "format": fmt, "sha256": sha,
            "ctx": {"job_id": "test", "file_id": "f", "file_sha256": sha, "doc": name, "format": fmt,
                    "currency": "USD", "locale": LOCALE}}


def test_a_library_plan_that_reads_the_file_is_offered():
    found = library_draft(_src("trial_balance_2023.xlsx"))
    assert found is not None
    name, plan = found
    assert plan["format"] == "xlsx"
    note = draft_note(name, plan)
    assert name in note and "correct what does not fit" in note


def test_no_plan_is_offered_for_a_layout_none_of_them_reads():
    odd = b"Notes about the year\nWe moved office in May\nNothing else to report\n"
    assert library_draft(_src("odd_notes.csv", odd)) is None


def test_pdf_is_never_offered_a_draft():
    assert library_draft(_src("balance_sheet_2023.pdf")) is None
