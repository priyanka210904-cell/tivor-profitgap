"""`pc_interest` (04 §10.2) with the owner's answer of 2026-10-24: bank lines labelled interest paid whose party is the
lender of a ledger a person classed packing-credit loan; bank lines only, so a part of `interest_cost` and the ledger's
own interest rows are never added. Contract v20 (`inputs.facilities`, `facility_type`), both engines.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: day offsets from 1 Mar 2022, a US calendar year, amounts in
cents; P2's account ledger is printed with P2's name). Expected values are worked out here.
"""

from __future__ import annotations

from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq

from pg.compute.inputs import load_inputs
from test_match_check import _job
from test_purchase_rows import _both

INV = [(0, "P1", 10_000)]
BANK = [(1, "P1", 10_000, "customer_receipts"), (2, "P2", 500_000, "financing_in"),
        (30, "P2", -1_000, "interest_paid"), (31, "P3", -500, "interest_paid")]
LEDGER = {"party": "P2", "rows": [(2, None, 500_000, "Drawdown"), (30, 1_000, None, "Interest")]}


def _classed(jd, cls="packing_credit_loan"):
    path = jd / "step7" / "labels.parquet"
    rows = pq.read_table(path).to_pylist()
    for r in rows:
        if r["file_id"] == "F3":
            r["account_class"] = cls
    pq.write_table(pa.Table.from_pylist(rows, schema=pq.read_schema(path)), path)
    return jd


def _m(payload, mid, period="FY2022"):
    return Decimal(next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)["value"])


def test_interest_to_the_packing_credit_lender_counts_in_both_engines(tmp_path) -> None:
    jd = _classed(_job(tmp_path, INV, BANK, ledger=LEDGER))
    assert load_inputs(jd).facilities == {"packing_credit": ["P2"]}
    p = _both(jd)
    assert _m(p, "pc_interest") == Decimal("10.00")              # P2's bank interest only
    assert _m(p, "interest_cost") == Decimal("15.00")            # a part of interest paid
    # the ledger's own "Interest" row (10.00) repeats the bank payment and is never added: still 10.00, not 20.00


def test_without_a_ledger_classed_packing_credit_nothing_counts(tmp_path) -> None:
    jd = _classed(_job(tmp_path, INV, BANK, ledger=LEDGER), cls="loans")
    assert load_inputs(jd).facilities == {"packing_credit": []}
    assert _m(_both(jd), "pc_interest") == Decimal("0")


def test_other_lenders_interest_never_counts(tmp_path) -> None:
    bank = [b for b in BANK if b[1] != "P2" or b[3] != "interest_paid"]   # P2 paid no interest from the bank
    p = _both(_classed(_job(tmp_path, INV, bank, ledger=LEDGER)))
    assert _m(p, "pc_interest") == Decimal("0") and _m(p, "interest_cost") == Decimal("5.00")
