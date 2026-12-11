"""Synthetic job for contract v34 (the six record types step 8 did not read before): a bank statement next to one file of
each new type, frozen and labelled, ready for step 8. Every name and figure is made up (CLAUDE.md S6). The answer key
(`key.json`) was worked out by hand from the values below, independently of both engines (CONTRACT.md §8).

    python development-and-testing/testdata/sample_v34/build.py <out_dir>

Files: F1 bank_statement, F2 financial_statements, F3 payment_register, F4 payroll_register, F5 ageing (receivables),
F6 ageing (payables, one bucket "Current" that maps to no band), F7 government_tables, F8 sefa.
Contract v35 (2026-11-14) adds G1 ageing (receivables, as at 30 Jun 2023, the end of Q2 but not of the year), G2 and
G3 ageing (two payables lists as at the same day, never added together), and facts: Customer One's payment terms
(30 days) and segments (Customer One export, Customer Five domestic; Customer Five has no terms).
Contract v36 (2026-11-14): F2's printed totals per period, and G4, a second statement printing total_assets for the
same day (two statements are never added) and total_liabilities (printed by G4 alone).
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "packages" / "py")]

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from pg.freeze.store import FIELDS, freeze  # noqa: E402

JOB = {"client_code": "C-V34", "client_id": "00000000-0000-4000-8000-0000000000c9",
       "client_name": "Demo Ledger Co. (synthetic)", "country": "US", "currency": "USD", "fy_start_month": 1,
       "is_synthetic": True, "job_code": "J-V34-0001", "job_id": "00000000-0000-4000-8000-0000000000b9"}

LABELS_SCHEMA = pa.schema([(c, pa.string()) for c in (
    "record_id", "file_id", "party_key", "category", "label_source", "tag", "hold", "account_class", "as_at", "feeds",
    "bank_account", "payee_kind")])

# (file id, doc type, controls, [records as {field: value}], {record index: label overrides})
FILES = [
    ("F1", "bank_statement", {"opening_balance": "1000.00", "closing_balance": "3249.50"}, [
        {"date": "2023-01-05", "description": "DEPOSIT CUSTOMER ONE", "amount": "2500.00", "balance": "3500.00"},
        {"date": "2023-02-10", "description": "PAYMENT SUPPLIER TWO", "amount": "-1500.00", "balance": "2000.00"},
        {"date": "2023-05-20", "description": "PAYMENT SUPPLIER THREE", "amount": "-250.75", "balance": "1749.25"},
        {"date": "2023-11-30", "description": "DEPOSIT CUSTOMER ONE", "amount": "1500.25", "balance": "3249.50"}], {}),
    ("F2", "financial_statements", {   # contract v36: printed totals per period (04 §6.3), keyed by the period's last day
        "revenue": {"2023-12-31": "50000.00"}, "net_income": {"2023-12-31": "20000.00"},
        "total_assets": {"2023-12-31": "80000.00"}, "total_equity": {"2022-12-31": "55000.00"},
        "cash_beginning": {"2023-12-31": "1000.00"}, "cash_ending": {"2023-12-31": "4000.25"},
        "net_cash_operating": {"2023-12-31": "4200.50"}, "net_cash_financing": {"2023-12-31": "-1200.25"}}, [
        {"statement": "income_statement", "label": "Revenue", "period_start": "2023-01-01",
         "period_end": "2023-12-31", "value": "50000.00"},
        {"statement": "income_statement", "label": "Cost of sales", "period_start": "2023-01-01",
         "period_end": "2023-12-31", "value": "-30000.00"},
        {"statement": "cash_flow", "label": "Net cash from operations", "period_start": "2023-01-01",
         "period_end": "2023-12-31", "value": "4200.50"},
        {"statement": "cash_flow", "label": "Net cash from financing", "period_start": "2023-01-01",
         "period_end": "2023-12-31", "value": "-1200.25"},
        {"statement": "balance_sheet", "label": "Total assets", "period_start": "2023-12-31",
         "period_end": "2023-12-31", "value": "80000.00"},
        {"statement": "income_statement", "label": "Revenue (first half)", "period_start": "2023-01-01",
         "period_end": "2023-06-30", "value": "20000.00"}], {}),
    ("F3", "payment_register", {"total": "2750.74"}, [
        {"payee": "Supplier Two", "date": "2023-02-10", "amount": "1500.00", "reference": "CHK-101", "other": {}},
        {"payee": "Supplier Three", "date": "2023-05-20", "amount": "250.75", "reference": "CHK-102", "other": {}},
        {"payee": "Supplier Four", "date": "2023-08-01", "amount": "999.99", "reference": "CHK-103", "other": {}}],
     {2: {"feeds": "no"}}),
    ("F4", "payroll_register", {}, [
        {"employee_ref": "EMP-A", "period": "Mar 2023", "pay_date": "2023-03-31", "gross": "5200.00",
         "overtime": "450.50", "deductions": {"tax": "600.00"}, "net": "4600.00"},
        {"employee_ref": "EMP-B", "period": "Mar 2023", "pay_date": "2023-03-31", "gross": "3800.00",
         "overtime": None, "deductions": {"tax": "390.00"}, "net": "3410.00"},
        {"employee_ref": "EMP-A", "period": "Apr 2023", "pay_date": "2023-04-28", "gross": "5200.00",
         "overtime": "0.00", "deductions": {"tax": "600.00"}, "net": "4600.00"}], {}),
    ("F5", "ageing", {"grand_total": "1650.00"}, [
        {"party": "Customer One", "bucket": "0-30", "amount": "1000.00"},
        {"party": "Customer One", "bucket": "Over 90", "amount": "250.00"},
        {"party": "Customer Five", "bucket": "31-60", "amount": "400.00"}],
     {"*": {"account_class": "receivables", "as_at": "2023-12-31"}}),
    ("F6", "ageing", {"grand_total": "420.00"}, [
        {"party": "Supplier Two", "bucket": "Current", "amount": "300.00"},
        {"party": "Supplier Two", "bucket": "61-90", "amount": "120.00"}],
     {"*": {"account_class": "payables", "as_at": "2023-12-31"}}),
    ("F7", "government_tables", {"total": "60.00"}, [
        {"table": "Table 1", "line_label": "Receipts", "line_number": "1", "column": "This month", "value": "100.00"},
        {"table": "Table 1", "line_label": "Outlays", "line_number": "2", "column": "This month", "value": "-40.00"}],
     {}),
    ("F8", "sefa", {"total_federal_expenditures": "7500.00"}, [
        {"aln": "10.001", "program": "Program A", "federal_agency": "Agency One", "pass_through": "Direct",
         "amount": "5000.00"},
        {"aln": "20.002", "program": "Program B", "federal_agency": "Agency Two", "pass_through": "State",
         "amount": "2500.00"}], {}),
    ("G1", "ageing", {"grand_total": "500.00"}, [
        {"party": "Customer One", "bucket": "0-30", "amount": "500.00"}],
     {"*": {"account_class": "receivables", "as_at": "2023-06-30"}}),
    ("G2", "ageing", {"grand_total": "100.00"}, [
        {"party": "Supplier Two", "bucket": "0-30", "amount": "100.00"}],
     {"*": {"account_class": "payables", "as_at": "2023-06-30"}}),
    ("G3", "ageing", {"grand_total": "50.00"}, [
        {"party": "Supplier Four", "bucket": "31-60", "amount": "50.00"}],
     {"*": {"account_class": "payables", "as_at": "2023-06-30"}}),
    ("G4", "financial_statements", {"total_assets": {"2023-12-31": "80000.00"}, "total_liabilities": {"2023-12-31": "10.00"}}, [
        {"statement": "balance_sheet", "label": "Total liabilities", "period_start": "2023-12-31",
         "period_end": "2023-12-31", "value": "-10.00"}], {}),
]

# contract v35: facts read by shared code (pg.compute.fact_kinds) through step 7's names file
FACTS = [{"fact_id": "F-V35-T1", "kind": "payment_terms", "status": "active", "recorded_by": "tester",
          "subject": "Customer One", "value": {"v": "30"}},
         {"fact_id": "F-V35-S1", "kind": "segment", "status": "active", "recorded_by": "tester",
          "subject": "Customer One", "value": {"v": "export"}},
         {"fact_id": "F-V35-S2", "kind": "segment", "status": "active", "recorded_by": "tester",
          "subject": "Customer Five", "value": {"v": "domestic"}}]

PARTY = {"CUSTOMER ONE": "P001", "Customer One": "P001", "Customer Five": "P002", "SUPPLIER TWO": "P003",
         "Supplier Two": "P003", "SUPPLIER THREE": "P004", "Supplier Three": "P004", "Supplier Four": "P005"}


def _envelope(fid: str, doc_type: str, controls: dict, rows: list[dict]) -> dict:
    recs = []
    for n, row in enumerate(rows, 1):
        rec = {"record_id": f"{fid}-R{n:04d}", "seq": n, "locator": {"kind": "csv", "line": n + 1, "field": 1},
               "inventory_ids": [f"{fid}-C{n:04d}"], "printed": {}, "flags": []}
        for name, _ in FIELDS[doc_type]:
            rec[name] = row.get(name)
            if row.get(name) is not None and not isinstance(row[name], dict):
                rec["printed"][name] = str(row[name])
        recs.append(rec)
    return {"file_id": fid, "doc": f"{doc_type}.csv", "doc_type": doc_type, "file_sha256": fid.ljust(64, "0"),
            "status": "extracted", "currency": "USD", "controls": controls, "records": recs}


def _label(fid: str, doc_type: str, n: int, row: dict, overrides: dict) -> dict:
    name = row.get("description", "").replace("DEPOSIT ", "").replace("PAYMENT ", "") or row.get("payee") \
        or row.get("party") or ""
    category = {"bank_statement": "customer_receipts" if row.get("amount", "0")[0] != "-" else "raw_material",
                "payment_register": "raw_material"}.get(doc_type, "n/a")
    lab = {"record_id": f"{fid}-R{n:04d}", "file_id": fid, "party_key": PARTY.get(name, ""), "category": category,
           "label_source": "answer_key", "tag": "V", "hold": "no", "account_class": "n/a", "as_at": "",
           "feeds": "yes", "bank_account": "main" if doc_type == "bank_statement" else "",
           "payee_kind": "not_person" if doc_type in ("bank_statement", "payment_register") else "n/a"}
    lab.update(overrides.get("*", {}))
    lab.update(overrides.get(n - 1, {}))
    return lab


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "job.json").write_text(json.dumps(JOB, indent=1, sort_keys=True), encoding="utf-8")
    (out / "facts.json").write_text(json.dumps(FACTS, indent=1), encoding="utf-8")
    envs = [_envelope(fid, dt, c, rows) for fid, dt, c, rows, _ in FILES]
    freeze(out / "step6" / "fact_store" / "v1", envs, job_id=JOB["job_id"], trust={e["file_id"]: "single" for e in envs})
    labels = [_label(fid, dt, n, row, ov) for fid, dt, _, rows, ov in FILES for n, row in enumerate(rows, 1)]
    path = out / "step7" / "labels.parquet"
    path.parent.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(sorted(labels, key=lambda x: x["record_id"]), schema=LABELS_SCHEMA), path)
    from pg.labels.names import normalise
    from pg.labels.registry import load_labels
    reg = load_labels()
    names = sorted({(normalise(n, reg), k) for n, k in PARTY.items()})
    (path.parent / "names.json").write_text(json.dumps([{"normalised": n, "party_key": k} for n, k in names], indent=1),
                                            encoding="utf-8")
    return out


if __name__ == "__main__":
    print("sample_v34 ready:", build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "sample_v34"))
