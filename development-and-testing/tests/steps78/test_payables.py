"""Part A5 (2026-10-24): bills due (04 §10.2 `payables_due`; fact kind `payment_terms`, owner-approved) with the owner's
answers of 2026-10-24: supplier bills settled by payments to the same supplier by 04 §10.2b's rules mirrored; a bill's
due date = bill date + the supplier's terms, else + its median days to pay over its own fully settled bills (D), else
no due date; open bills on the period's last day by when they fall due. Contract v24, both engines.

The Indian sample's bank-statement version (development-and-testing/tests/steps78/ledger_fixture.py) plus a made-up purchase register whose
first three Prime Packaging bills equal its April, May and June 2023 payments. Expected values are worked out here.
"""

from __future__ import annotations

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical

PERSON = "00000000-0000-4000-8000-000000000002"
BILLS = [("01-04-2023", "PP/1", "Prime Packaging", "1", "lot", "128244.98"),     # paid 11-04-2023: 10 days
         ("01-05-2023", "PP/2", "Prime Packaging", "1", "lot", "82216.56"),      # paid 11-05-2023: 10 days
         ("21-05-2023", "PP/3", "Prime Packaging", "1", "lot", "102682.14"),     # paid 11-06-2023: 21 days
         ("20-03-2024", "PP/4", "Prime Packaging", "1", "lot", "5000.00"),       # unpaid: due 30-03 by median (10)
         ("25-03-2024", "PP/5", "Prime Packaging", "1", "lot", "3000.00"),       # unpaid: due 04-04 by median
         ("01-03-2024", "SC/1", "Shakti Chemicals Pvt Ltd", "1", "lot", "1000.00"),   # unpaid: terms 45 -> 15-04
         ("10-03-2024", "NT/1", "Nova Traders", "1", "lot", "700.00")]           # unpaid: no payments, no terms
TERMS = {"fact_id": "F-9001", "kind": "payment_terms", "subject": "Shakti Chemicals Pvt Ltd", "statement": "synthetic",
         "value": {"type": "count", "v": "45"}, "scope": {"periods": []}, "status": "active", "recorded_by": PERSON}


def _payload(tmp_path, facts=(TERMS,)):
    job_dir, job, r6 = LF.job_with_files(tmp_path, [LF.purchase_register("F9", BILLS)], extra_facts=list(facts))
    assert r6["status"] == "passed", r6["problems"]
    r7 = LF.step7(job_dir, job, tmp_path, timeout=True)
    assert r7["status"] == "passed", r7["problems"]
    inputs = load_inputs(job_dir)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    return p1


def test_payments_settle_the_same_suppliers_bills_by_the_mirrored_rule(tmp_path) -> None:
    m = _payload(tmp_path)["supplier_matching"]
    assert sorted((x["pass"], x["bill_ids"], x["difference"]) for x in m["matches"]) == [
        ("exact", ["F9-R0001"], "0.000000"), ("exact", ["F9-R0002"], "0.000000"), ("exact", ["F9-R0003"], "0.000000")]
    assert m["ambiguous_payments"] == []


def test_open_bills_on_the_year_end_by_when_they_fall_due(tmp_path) -> None:
    rows = _payload(tmp_path)["payables_due"]["FY23-24"]                  # 31 Mar 2024
    assert rows == [
        {"band": "overdue", "amount": "5000.000000", "bills": 1, "by_median": 1},      # due 30 Mar
        {"band": "due-0-30", "amount": "4000.000000", "bills": 2, "by_median": 1},     # 4 Apr (median), 15 Apr (terms)
        {"band": "no-due-date", "amount": "700.000000", "bills": 1, "by_median": 0}]   # Nova Traders


def test_without_a_terms_fact_and_no_settled_bills_a_bill_has_no_due_date(tmp_path) -> None:
    rows = {r["band"]: r for r in _payload(tmp_path, facts=())["payables_due"]["FY23-24"]}
    assert rows["no-due-date"]["amount"] == "1700.000000"               # Shakti (no terms now) + Nova Traders
    assert rows["no-due-date"]["bills"] == 2
