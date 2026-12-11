"""Step 3 uses a library template by itself (owner decision 2026-12-01, recipe templates batch 2).

When a reading plan pair from Tivor's library (pg/recipes/templates) reads a newly uploaded file and BOTH readers
pass every layer-(a) check on it, step 3 saves the pair as that format's template and asks no AI to write a plan:
step 3 is skipped, step 4 reads with the pair and step 5 proves the reading in full, as for any saved template.
Otherwise step 3 runs as before (the AI writer gets the library draft, if any). PDF never (owner, 2026-11-27).
Environment LIBRARY_TEMPLATES: auto (default) | draft_only.

Synthetic data only (S6).
"""

from __future__ import annotations

import hashlib

from tests.readers.readers_support import LOCALE, SYNTHETIC

from services.orchestrator.recipe_step import library_pair, pair_problems


def _src(name: str, data: bytes | None = None) -> dict:
    path = SYNTHETIC / "corpus" / name
    data = path.read_bytes() if data is None else data
    fmt, sha = name.rsplit(".", 1)[1], hashlib.sha256(data).hexdigest()
    return {"data": data, "format": fmt, "sha256": sha,
            "ctx": {"job_id": "test", "file_id": "f", "file_sha256": sha, "doc": name, "format": fmt,
                    "currency": "USD", "locale": LOCALE}}


def test_a_library_pair_that_both_readers_pass_is_found():
    found = library_pair(_src("trial_balance_2023.xlsx"))
    assert found is not None
    name, plan_a, plan_b = found
    assert plan_a["format"] == "xlsx" and plan_b["format"] == "xlsx"
    assert pair_problems(_src("trial_balance_2023.xlsx"), plan_a, plan_b) == []


def test_no_pair_for_a_layout_none_of_them_reads():
    odd = b"Notes about the year\nWe moved office in May\nNothing else to report\n"
    assert library_pair(_src("odd_notes.csv", odd)) is None


def test_pdf_is_never_matched():
    assert library_pair(_src("balance_sheet_2023.pdf")) is None


def test_a_pair_whose_reader_b_fails_is_not_used():
    found = library_pair(_src("trial_balance_2023.xlsx"))
    _, plan_a, plan_b = found
    broken_b = {**plan_b, "scale": {"default": "thousands"}}          # reader B now reads every value 1,000 times
    problems = pair_problems(_src("trial_balance_2023.xlsx"), plan_a, broken_b)
    assert problems and all(p.startswith("reader B") for p in problems), problems


INR = """Bank Statement - Current Account - SYNTHETIC TEST DATA
Account No. XXXXXX0001 | Currency INR | Statement period 2023-04-01 to 2023-04-30
Opening Balance,,,,1000.00
Date,Description,Debit,Credit,Balance
2023-04-01,RTGS CR TEST BUYER FICT,,500.00,1500.00
2023-04-03,NEFT DR TEST SUPPLIER FICT,200.25,,1299.75
Closing Balance,,,,1299.75
"""


def test_a_plan_made_for_the_exact_layout_wins_over_a_generic_one():
    src = _src("inr.csv", INR.encode())
    src["ctx"]["locale"] = {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY",
                            "fy_start": "04-01"}
    found = library_pair(src)
    assert found is not None and found[0] == "synthetic_inr_current_account_csv", found and found[0]
