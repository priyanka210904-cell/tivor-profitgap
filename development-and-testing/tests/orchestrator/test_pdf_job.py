"""A text PDF goes through steps 3-6 the way a CSV does (CLAUDE.md §9.2 item 103: every data type is an option). Found
2026-11-05: no PDF had ever passed step 3, because the plan schema refused a PDF's column places and page ranges.

The AI work goes through the real MCP server by scripted calls (no AI in CI), as tests/orchestrator/test_read_gate.py."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from pg.checks import layer_d
from pg.db.connect import connect
from pg.intake.fingerprint import layout_fingerprint
from pg.parsers import inventory_a
from pg.recipes import TEMPLATES, RecipeError, validate
from pg.recipes.grammar import recipe_guide
from pg.recipes.reader_interpret import row_text
from services.orchestrator.reading import load
from tests.mcp.test_queue import _new_analyst
from tests.orchestrator.test_read_gate import COMMON, OK, OK5, _confirm_recipe, _do, _job, _open, _tick, _steps

REPO = Path(__file__).resolve().parents[3]
PDF = "development-and-testing/testdata/synthetic/pdf/demo_checking_statement_jan2024.pdf"
PAIR = json.loads((TEMPLATES / "demo_bank_pdf.json").read_text(encoding="utf-8"))


def _fresh_pdf_format() -> None:
    data = (REPO / PDF).read_bytes()
    fp = layout_fingerprint(inventory_a(data, "pdf", hashlib.sha256(data).hexdigest()))
    with connect() as conn:
        conn.execute("UPDATE recipes SET status = 'retired' WHERE format_fingerprint = %s", (fp,))
        conn.execute("UPDATE recipe_templates SET status = 'retired' WHERE format_fingerprint = %s", (fp,))


@pytest.fixture(autouse=True)
def _pdf_format():
    _fresh_pdf_format()
    yield
    _fresh_pdf_format()


def _verifications(job: str, file_id: str) -> dict:
    with connect() as conn:
        attempt = conn.execute("SELECT attempt FROM job_steps WHERE job_id = %s AND step_no = 5 AND file_id = %s",
                               (job, file_id)).fetchone()[0]
    plan = load(job, file_id, f"verify_task_try{attempt}")
    ext, inv = load(job, file_id, "extraction_a"), load(job, file_id, "inventory_a")
    out = []
    for vid in (v for batch in plan["verify"] for v in batch):
        _, cid, _, _ = layer_d._value(ext, inv, vid)
        record_id, _, field = vid.rpartition(".")
        cell = inv["cells"][cid] if cid else None
        out.append({"inventory_id": cid or "", "record_id": record_id, "field": field,
                    "locator": {k: v for k, v in cell["locator"].items() if k != "field"} if cell else {"kind": "pdf", "page": 1},
                    "printed_value_seen": cell["printed_text"] if cell else "",
                    "agrees": "yes" if cell else "cannot_see"})
    return {"checklist": OK5, "findings": [], "verifications": out, "verdict": "pass", **COMMON}


@pytest.mark.xfail(strict=True, reason="frozen recipe schema (d3c0bf2, owner decision) has no PDF x-column shape; "
                                       "remove this mark when the schema is widened or a versioned recipe tool is "
                                       "approved")
def test_a_text_pdf_runs_steps_3_to_6_like_a_csv(mcp_url: str) -> None:
    with connect() as conn:
        a, b, c, d, e = (_new_analyst(conn) for _ in range(5))
    job, (f,) = _job(PDF)
    _tick(job)
    _do(mcp_url, a, _open(job, "recipe")[0], "pg_submit_recipe", {"recipe": copy.deepcopy(PAIR["recipe_a"]), **COMMON})
    _tick(job)
    assert _steps(job)["3"][0] != "retrying"
    _do(mcp_url, b, _open(job, "recipe_test")[0], "pg_submit_test_findings",
        {"checklist": OK, "findings": [], "verifications": [], "verdict": "pass", **COMMON})
    _tick(job)
    _confirm_recipe(mcp_url, job)
    _tick(job)
    assert _steps(job)["3"][0] == "passed"
    _do(mcp_url, c, _open(job, "read_b")[0], "pg_submit_recipe", {"recipe": copy.deepcopy(PAIR["recipe_b"]), **COMMON})
    _tick(job)
    assert _steps(job)["4"][0] == "passed"
    testers = _open(job, "extraction_test")
    assert testers
    _do(mcp_url, d, testers[0], "pg_submit_test_findings", _verifications(job, f))
    _tick(job)
    steps = _steps(job)
    assert steps["5"][0] == "passed" and steps["6"][0] == "waiting_ai"
    ok = {k: {"verdict": "ok", "note": ""} for k in ("all_20_found", "values_match")}
    _do(mcp_url, e, _open(job, "freeze_test")[0], "pg_submit_test_findings",
        {"checklist": ok, "findings": [], "verifications": [], "verdict": "pass", **COMMON})
    _tick(job)
    assert _steps(job)["6"][0] == "passed"


def test_the_plan_form_the_spec_shows_is_accepted_and_read():
    """04 §6.3: a PDF's column places are `pdf.column_x`, with regions on `pages`."""
    plan = copy.deepcopy(PAIR["recipe_a"])
    plan["pdf"] = {"column_x": [{"field": f, "x0": c["col"]["x"][0], "x1": c["col"]["x"][1]}
                                for f, c in plan.pop("columns").items()]}
    assert validate(plan)["columns"]["date"]["col"] == {"x": ["40", "120"]}


def test_a_plan_with_no_columns_at_all_is_still_refused():
    plan = copy.deepcopy(PAIR["recipe_a"])
    del plan["columns"]
    with pytest.raises(RecipeError):
        validate(plan)


def test_the_guide_tells_a_writer_how_a_pdf_plan_looks():
    guide = recipe_guide("pdf")
    assert '"pages": "all"' in guide and '"column_x"' in guide and "header_regex" in guide
    # owner, 2026-12-01 (option A, follow 04 §6.5.1): a place on the page is given only in pdf.column_x
    assert '"x": [' not in guide


def test_the_guide_describes_row_text_as_the_reader_builds_it():
    """Found 2026-11-05: the guide said a PDF row was joined by spaces, but the reader joins by commas, so a header
    pattern written from the guide could never match."""
    inv = inventory_a((REPO / PDF).read_bytes(), "pdf", "x")
    assert any("," in row_text(inv, r) and "Withdrawal" in row_text(inv, r) for r in inv["rows"])
    guide = recipe_guide("pdf")
    assert "joined by commas" in guide and "single spaces" not in guide and "Page footers" in guide


@pytest.mark.parametrize("seen, sent", [(4417, "4417"), ("4417", "4417"), ("AB12", "AB12"), ("CANNOT_DETERMINE", "CANNOT_DETERMINE"),
                                        (None, None), (True, True)])
def test_an_account_of_only_digits_stays_text(seen, sent):
    """Found 2026-11-05: an account ending in digits reached the tool as a number, so every statement that prints
    one was refused at step 1."""
    from services.mcp.tools.submit import _account_text
    assert _account_text(seen) == sent


def test_the_sample_shows_where_a_pdf_cell_sits_on_the_page():
    """Found 2026-11-05: PDF cells were lettered by their order in the row, so a balance in a row with an empty Amount
    looked like the Amount, and real Claude mapped opening balance and grand total to the wrong columns."""
    from services.orchestrator.views import view_lines
    inv = {"rows": [{"page": 1, "line": 5, "cells": ["C1"]}],
           "cells": {"C1": {"printed_text": "85,000.00",
                            "locator": {"kind": "pdf", "page": 1, "line": 5, "field": 3, "bbox": ["530.2", "1", "572.0", "2"]}}}}
    line = view_lines(inv, False)[0]
    assert "x530-572: 85,000.00" in line and "C: 85" not in line


def test_a_csv_cell_keeps_its_column_letter():
    from services.orchestrator.views import view_lines
    inv = {"rows": [{"line": 2, "cells": ["C1"]}],
           "cells": {"C1": {"printed_text": "85,000.00", "locator": {"kind": "csv", "line": 2, "field": 4}}}}
    assert "D: 85,000.00" in view_lines(inv, False)[0]


def test_the_guide_says_how_to_place_a_pdf_value():
    guide = recipe_guide("pdf")
    assert "x530-572" in guide
