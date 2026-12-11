"""The developer pipeline (pg.pipeline): its step list, steps 4-5 on the US sample against the proved readings,
the step-5 -> step-6 hand-over, and run storage refusing paths outside a run. Synthetic data only (development-and-testing/testdata/sample78).
Steps 6-10 need Parquet, DuckDB and Postgres; `python app.py pipeline sample us` runs them end to end."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from pg.pipeline import runner, runs
from pg.pipeline.result import PASSED
from pg.pipeline.steps import KEYS, STEPS, module

ROOT = Path(__file__).resolve().parents[3]
PROVED = ROOT / "development-and-testing" / "testdata" / "sample78" / "proved"
FIELDS = ("date", "description", "amount", "amount_in", "amount_out", "balance", "invoice_no", "customer", "check_number")


def test_step_list_matches_each_module():
    # Read each module's KEY, NUMBER, NAME without importing it (steps 6-10 need Parquet, DuckDB, Postgres).
    for key, number, name in STEPS:
        tree = ast.parse((ROOT / "packages/py/pg/pipeline/steps" / f"{key}.py").read_text(encoding="utf-8"))
        names = next(ast.literal_eval(n.value) for n in tree.body
                     if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Tuple)
                     and [t.id for t in n.targets[0].elts] == ["KEY", "NUMBER", "NAME"])
        assert names == (key, number, name)
        assert any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body), key
    assert KEYS == ["read", "gate", "freeze", "labels", "compute", "prepare"]


@pytest.fixture()
def us_run(tmp_path, monkeypatch):
    monkeypatch.setenv("PIPELINE_DIR", str(tmp_path))
    run = runs.from_sample("us")
    for key in ("read", "gate"):  # steps 4 and 5 only: they need no Parquet, DuckDB or Postgres
        result = module(key).run(run)
        run.steps.append(result.to_dict())
        assert result.status == PASSED, (key, result.summary, result.problems)
    return run


def _records(path: Path) -> dict[int, dict]:
    return {r["seq"]: r for r in json.loads(path.read_text(encoding="utf-8"))["records"]}


def test_readers_reproduce_the_proved_readings(us_run):
    for fid in ("F1", "F2"):
        got = _records(Path(us_run.readings_root) / us_run.id / fid / "extraction_a.json")
        want = _records(PROVED / f"{fid}.extraction.json")
        assert got.keys() == want.keys(), fid
        diffs = [(fid, seq, f) for seq, r in want.items() for f in FIELDS if r.get(f) != got[seq].get(f)]
        assert diffs == []


def test_gate_trust_is_one_source_for_one_version_files(us_run):
    gate = next(s for s in us_run.steps if s["key"] == "gate")
    words = json.dumps(gate)
    assert "Checked: one source" in words and "Fully checked" not in words


def test_handoff_gives_freeze_full_records(us_run):
    pytest.importorskip("pyarrow")
    from pg.freeze.handoff import for_freeze  # imports pg.freeze (Parquet)
    base = Path(us_run.readings_root) / us_run.id / "F2"
    ext = json.loads((base / "extraction_a.json").read_text(encoding="utf-8"))
    inv = json.loads((base / "inventory_a.json").read_text(encoding="utf-8"))
    out = for_freeze(ext, inv)
    assert out["records"] and all(r["record_id"].startswith("F2-R") for r in out["records"])
    assert all(r.get("locator") for r in out["records"])


def test_handoff_keeps_the_printed_amount_of_in_out_columns():
    """A statement with separate money-in and money-out columns: the freeze needs the amount's printed characters
    (store.validate: "money field 'amount' has no printed characters" stopped step 6 on such files)."""
    pytest.importorskip("pyarrow")
    from pg.freeze.handoff import for_freeze

    ext = {"file_id": "F4", "doc_type": "bank_statement", "records": [
        {"seq": 1, "locator": {"kind": "pdf", "page": 1}, "amount": "-120.50", "printed": {"amount_out": "120.50"}},
        {"seq": 2, "locator": {"kind": "pdf", "page": 1}, "amount": "80.00", "printed": {"amount_in": "80.00"}},
        {"seq": 3, "locator": {"kind": "pdf", "page": 1}, "amount": "5.00", "printed": {"amount": "5.00"}}]}
    out = [r["printed"]["amount"] for r in for_freeze(ext, None)["records"]]
    assert out == ["120.50", "80.00", "5.00"]


INR_CURRENT_ACCOUNT = """Bank Statement - Current Account - Test Traders (Fictional) - SYNTHETIC TEST DATA
Account No. XXXXXX0001 | Currency INR | Statement period 2023-04-01 to 2023-04-30
Opening Balance,,,,1000.00
Date,Description,Debit,Credit,Balance
2023-04-01,RTGS CR TEST BUYER FICT,,500.00,1500.00
2023-04-03,NEFT DR TEST SUPPLIER FICT,200.25,,1299.75
2023-04-30,BANK CHARGES,9.75,,1290.00
Closing Balance,,,,1290.00
"""


def test_an_inr_current_account_csv_is_read_twice_and_proved(tmp_path, monkeypatch):
    """Recipe templates/synthetic_inr_current_account_csv.json: two title lines, the opening balance above the
    column headers, Debit and Credit columns, the closing balance in a row of its own."""
    monkeypatch.setenv("PIPELINE_DIR", str(tmp_path / "runs"))
    src = tmp_path / "inr_current_account.csv"
    src.write_text(INR_CURRENT_ACCOUNT, encoding="utf-8")
    run = runs.create(files=[src], client={"name": "Test Traders (synthetic)", "country": "IN", "currency": "INR",
                                           "fy_start_month": 4, "locale": dict(runs.IN_LOCALE)})
    for key in ("read", "gate"):
        result = module(key).run(run)
        run.steps.append(result.to_dict())
        assert result.status == PASSED, (key, result.summary, result.problems)
    base = Path(run.readings_root) / run.id / "F1"
    for side in ("a", "b"):
        ext = json.loads((base / f"extraction_{side}.json").read_text(encoding="utf-8"))
        assert [(r["date"], r["amount"]) for r in ext["records"]] == [
            ("2023-04-01", "500.00"), ("2023-04-03", "-200.25"), ("2023-04-30", "-9.75")], side


def test_artifact_refuses_paths_outside_the_run(us_run):
    with pytest.raises(runs.RunError):
        runs.artifact(us_run, "../../etc/passwd")
    assert runs.artifact(us_run, "run.json").name == "run.json"


def test_start_index_resumes_at_first_unpassed_step(us_run):
    assert runner._start_index(us_run, None) == KEYS.index("freeze")
    with pytest.raises(runs.RunError):
        runner._start_index(us_run, "nope")


def test_a_sheet_plan_may_name_columns_by_letter_and_its_header_with_spaces(tmp_path):
    """J-2026-AFE04F's sales register plan: header written space-separated ("Invoice_No Invoice_Date ...") and
    columns as the sheet's letters ("C", "D"). The reader matched only comma-joined headers and numbered columns,
    so the plan failed twice, then the engine stopped with a TypeError on every pass."""
    import hashlib

    import openpyxl

    from pg.parsers import inventory_a
    from pg.recipes import validate
    from pg.recipes.reader_interpret import interpret

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "All Sales"
    ws.append(["Company", "Invoice_No", "Invoice_Date", "Customer_Name", "Invoice_Total_INR"])
    ws.append(["Test Co (synthetic)", "S-1", "2025-04-01", "Buyer One", "100.00"])
    ws.append(["Test Co (synthetic)", "S-2", "2025-04-02", "Buyer Two", "250.50"])
    path = tmp_path / "sales.xlsx"
    wb.save(path)
    recipe = validate({
        "schema": "pg.recipe.v1", "recipe_id": "R-test-A", "version": 1, "format": "xlsx", "doc_type": "sales_register",
        "format_fingerprint": {"doc_type": "sales_register", "header_regex": "^Company Invoice_No Invoice_Date"},
        "regions": [{"id": "s", "where": {"sheet": "All Sales", "range": "used"},
                     "header_row_regex": "^Company Invoice_No Invoice_Date"}],
        "columns": {"invoice_no": {"col": "B"}, "date": {"col": "C", "format": "YYYY-MM-DD"},
                    "customer": {"col": "D"}, "amount": {"col": "E"}},
        "sign": {"convention": "signed_amount"}, "row_classes": [{"class": "record", "when": "default"}]})
    data = path.read_bytes()
    inv = inventory_a(data, "xlsx", hashlib.sha256(data).hexdigest())
    ctx = {"job_id": None, "file_id": "F1", "file_sha256": hashlib.sha256(data).hexdigest(), "doc": None,
           "format": "xlsx", "currency": "INR", "locale": {"decimal": ".", "date_order": "DMY"}}
    out = interpret(recipe, inv, ctx, "A")
    assert out["status"] == "extracted"
    assert [(r["invoice_no"], r["date"], r["amount"]) for r in out["records"]] == [
        ("S-1", "2025-04-01", "100.00"), ("S-2", "2025-04-02", "250.50")]


def test_a_three_year_sheet_keeps_its_last_year_and_still_flags_a_typed_year(tmp_path):
    """J-2026-AFE04F: invoices of FY23-24 to FY25-26 span 2023-2026; every 2026 date was flagged date_out_of_range
    (more than a year from the column's middle). A year apart from the run of years is still flagged."""
    import hashlib
    from datetime import date

    import openpyxl

    from pg.parsers import inventory_a

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Invoice_No", "Invoice_Date", "Amount"])
    for n, d in enumerate([date(2023, 4, 1), date(2024, 1, 5), date(2024, 6, 1), date(2025, 2, 1), date(2025, 9, 1),
                           date(2026, 1, 1), date(2026, 3, 31), date(2062, 1, 1)], start=1):
        ws.append([f"S-{n}", d, "10.00"])
    path = tmp_path / "three_years.xlsx"
    wb.save(path)
    data = path.read_bytes()
    inv = inventory_a(data, "xlsx", hashlib.sha256(data).hexdigest())
    flagged = {c["value"][:4] for c in inv["cells"].values() if c.get("kind") == "date"
               and "date_out_of_range" in c.get("flags", [])}
    assert flagged == {"2062"}


def test_a_plan_may_read_extra_money_columns_without_keeping_them():
    """J-2026-AFE04F: a sales register's CGST/SGST/IGST and received columns are no record field, so an AI plan could
    not cover them (A-10). With "output": false any name is allowed, as the reader and saved templates already do."""
    from pg.recipes.grammar import check_recipe
    base = {"schema": "pg.recipe.v1", "recipe_id": "R-t", "version": 1, "format": "xlsx", "doc_type": "sales_register",
            "sign": {"convention": "signed_amount"}, "row_classes": [{"class": "record", "when": "default"}]}
    kept = dict(base, columns={"invoice_no": {"col": 1}, "amount": {"col": 2}, "cgst": {"col": 3, "output": False}})
    assert not [p for p in check_recipe(kept) if "cgst" in p]
    wrong = dict(base, columns={"invoice_no": {"col": 1}, "amount": {"col": 2}, "cgst": {"col": 3}})
    assert any("cgst" in p and "output" in p for p in check_recipe(wrong))



def test_a_row_condition_may_name_a_mapped_column_that_is_not_kept():
    """J-2026-AFE04F: the one unlabelled total row of a sales register is the only row with a value in the No.of FCL
    column (read, not kept). A row condition on it was refused as "not a record field"; the reader supports it."""
    from pg.recipes.grammar import check_recipe
    base = {"schema": "pg.recipe.v1", "recipe_id": "R-t", "version": 1, "format": "xlsx", "doc_type": "sales_register",
            "sign": {"convention": "signed_amount"},
            "columns": {"invoice_no": {"col": 1}, "amount": {"col": 2}, "fcl": {"col": 3, "output": False}}}
    cond = {"all": [{"field": "invoice_no", "op": "empty"}, {"field": "fcl", "op": "nonempty"}]}
    ok = dict(base, row_classes=[{"class": "total", "when": cond}, {"class": "record", "when": "default"}])
    assert not [p for p in check_recipe(ok) if "fcl" in p]
    unknown = dict(base, row_classes=[{"class": "total", "when": {"field": "nope", "op": "empty"}},
                                      {"class": "record", "when": "default"}])
    assert any("nope" in p for p in check_recipe(unknown))


def test_a_plan_without_row_classes_reads_every_row_as_a_record(tmp_path):
    """J-2026-93FC53: reader B's plan came without row_classes (the grammar allows that: every row is a record) and
    the reader stopped with a KeyError, so step 4 could never be evaluated."""
    import hashlib

    import openpyxl

    from pg.parsers import inventory_a
    from pg.recipes.reader_interpret import interpret

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Invoice_No", "Invoice_Date", "Amount"])
    ws.append(["S-1", "2025-04-01", "100.00"])
    ws.append(["S-2", "2025-04-02", "250.50"])
    path = tmp_path / "plain.xlsx"
    wb.save(path)
    data = path.read_bytes()
    recipe = {"schema": "pg.recipe.v1", "recipe_id": "R-t", "version": 1, "format": "xlsx", "doc_type": "sales_register",
              "regions": [{"id": "s", "where": {"sheet": "Sheet", "range": "used"}, "header_row_regex": "^Invoice_No"}],
              "columns": {"invoice_no": {"col": "A"}, "date": {"col": "B", "format": "YYYY-MM-DD"},
                          "amount": {"col": "C"}}, "sign": {"convention": "signed_amount"}}
    inv = inventory_a(data, "xlsx", hashlib.sha256(data).hexdigest())
    ctx = {"job_id": None, "file_id": "F1", "file_sha256": hashlib.sha256(data).hexdigest(), "doc": None,
           "format": "xlsx", "currency": "INR", "locale": {"decimal": ".", "date_order": "DMY"}}
    out = interpret(recipe, inv, ctx, "B")
    assert [r["invoice_no"] for r in out["records"]] == ["S-1", "S-2"]

def test_step4_never_says_a_file_was_read_when_no_reader_could_read_it(tmp_path, monkeypatch):
    # A layout with no saved recipe pair: both readers answer "cannot extract" (04 §6.1). Step 4 records that
    # honestly; it must not claim the file was read twice (found 2026-11-03 in the console: "0 of 6 read" with a ✓).
    monkeypatch.setenv("PIPELINE_DIR", str(tmp_path))
    odd = tmp_path / "unknown_layout.csv"
    odd.write_text("Colour,Shape\nnone,square\n", encoding="utf-8")
    run = runs.create(files=[odd])
    result = module("read").run(run)
    checks = {c["id"]: c for c in result.checks}
    assert result.summary.startswith("0 of 1 files")
    assert checks["two_readings"]["text"] != "Every file was read twice, by two separate engines and recipes."
    assert checks["all_files_read"]["ok"] is False
