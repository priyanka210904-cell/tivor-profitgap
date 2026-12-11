"""Invoice-to-receipt matching as approved by the owner (CLAUDE.md §9.2 item 102; 04 §10.2b; CONTRACT.md §4).

Approved: exact party and amount first; then the same party within ±0.5% and a 120-day window; at most five invoices
per receipt; partial payments allowed; no silent netting of TDS, bank charges, short payments or other differences.
Every case runs on BOTH engines, which must give byte-identical output (04 §10.4 rule 2).
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.freeze.store import freeze

LABELS_SCHEMA = pa.schema([("record_id", pa.string()), ("file_id", pa.string()), ("party_key", pa.string()),
                           ("category", pa.string()), ("label_source", pa.string()), ("tag", pa.string()),
                           ("hold", pa.string())])
D0 = date(2022, 3, 1)


def _money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def _job(base, invoices, receipts):
    """invoices: [(days after D0, party, cents)], receipts: [(days after D0, party, cents)] — synthetic only."""
    srecs, brecs, labels, bal = [], [], [], 0
    for n, (day, pk, cents) in enumerate(invoices, start=1):
        rid, d = f"F2-R{n:04d}", (D0 + timedelta(days=day)).isoformat()
        srecs.append({"record_id": rid, "seq": n, "locator": {"kind": "csv", "line": n + 1, "field": 9},
                      "printed": {"date": d, "amount": _money(cents)}, "flags": [], "invoice_no": f"INV-{n:04d}",
                      "date": d, "customer": pk, "amount": _money(cents), "units_from_text": None,
                      "lines": [{"qty": "1", "unit": "case", "rate": _money(cents), "value": _money(cents),
                                 "description": "item"}]})
        labels.append({"record_id": rid, "file_id": "F2", "party_key": pk, "category": "n/a",
                       "label_source": "not_labelled", "tag": "V", "hold": "no"})
    for n, (day, pk, cents) in enumerate(sorted(receipts, key=lambda r: r[0]), start=1):
        rid, d = f"F1-R{n:04d}", (D0 + timedelta(days=day)).isoformat()
        bal += cents
        brecs.append({"record_id": rid, "seq": n, "locator": {"kind": "csv", "line": n + 2, "field": 3},
                      "printed": {"date": d, "amount": _money(cents), "balance": _money(bal)}, "flags": [], "date": d,
                      "description": f"RECEIPT {n}", "amount": _money(cents), "group": None, "check_number": None,
                      "balance": _money(bal)})
        labels.append({"record_id": rid, "file_id": "F1", "party_key": pk, "category": "customer_receipts",
                       "label_source": "test", "tag": "V", "hold": "no"})
    (base / "step7").mkdir(parents=True)
    (base / "job.json").write_text(json.dumps({"job_id": "J-M", "job_code": "J-M", "country": "US", "currency": "USD",
                                               "fy_start_month": 1}), encoding="utf-8")
    env = lambda fid, dt, recs: {"file_id": fid, "doc": fid, "doc_type": dt, "status": "extracted",  # noqa: E731
                                 "file_sha256": "0" * 64, "currency": "USD", "records": recs, "controls": {}}
    freeze(base / "step6" / "fact_store" / "v1", [env("F1", "bank_statement", brecs), env("F2", "sales_register", srecs)],
           job_id="J-M", trust={"F1": "single", "F2": "single"})
    pq.write_table(pa.Table.from_pylist(sorted(labels, key=lambda r: r["record_id"]), schema=LABELS_SCHEMA),
                   base / "step7" / "labels.parquet")
    return base


def _run(base, invoices, receipts):
    inputs = load_inputs(_job(base, invoices, receipts))
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2), "the two engines differ"
    m = p1["matching"]
    by_receipt = {x["receipt_id"]: x for x in m["matches"]}
    opens = {o["invoice_id"]: o["open_amount"] for o in m["open_invoices"]}
    metrics = {(x["id"], x["period"]): x["value"] for x in p1["metrics"]}
    return by_receipt, m["unmatched_receipts"], opens, metrics


# ---- exact party and amount first ----

def test_an_exact_match_is_taken_before_a_tolerance_match(tmp_path):
    # INV-0001 (older) is within 0.5% of the receipt; INV-0002 is exact. Exact wins.
    by, unmatched, opens, _ = _run(tmp_path, [(0, "P1", 100_400), (10, "P1", 100_000)], [(20, "P1", 100_000)])
    assert by["F1-R0001"]["pass"] == "exact" and by["F1-R0001"]["invoice_ids"] == ["F2-R0002"]
    assert by["F1-R0001"]["difference"] == "0.000000" and "F2-R0001" in opens


def test_only_the_same_party_matches(tmp_path):
    by, unmatched, opens, _ = _run(tmp_path, [(0, "P1", 100_000), (0, "P2", 50)], [(5, "P2", 100_000)])
    assert by == {} and unmatched == ["F1-R0001"] and "F2-R0001" in opens


# ---- the same party within ±0.5% and a 120-day window ----

@pytest.mark.parametrize("cents,matched,difference", [
    (100_500, "tolerance", "5.000000"),      # +0.5% exactly: matched, the difference recorded
    (99_500, "tolerance", "-5.000000"),      # -0.5% exactly: matched, the short payment recorded
    (100_501, None, None),                   # just over +0.5%: no match (larger than the invoice, so no part payment)
])
def test_the_half_percent_boundary(tmp_path, cents, matched, difference):
    by, unmatched, _, _ = _run(tmp_path, [(0, "P1", 100_000)], [(30, "P1", cents)])
    if matched:
        assert by["F1-R0001"]["pass"] == matched and by["F1-R0001"]["difference"] == difference
    else:
        assert by == {} and unmatched == ["F1-R0001"]


def test_just_under_minus_half_percent_is_a_part_payment_not_a_netted_match(tmp_path):
    by, _, opens, _ = _run(tmp_path, [(0, "P1", 100_000)], [(30, "P1", 99_499)])
    assert by["F1-R0001"]["pass"] == "partial" and by["F1-R0001"]["difference"] == "0.000000"
    assert opens == {"F2-R0001": "5.010000"}                  # the shortfall stays open, never netted


@pytest.mark.parametrize("days,matched", [(120, True), (121, False)])
def test_the_120_day_tolerance_window(tmp_path, days, matched):
    by, unmatched, _, _ = _run(tmp_path, [(0, "P1", 100_000)], [(days, "P1", 100_300)])
    assert (by.get("F1-R0001", {}).get("pass") == "tolerance") is matched
    assert (unmatched == ["F1-R0001"]) is (not matched)


# ---- at most five invoices per receipt ----

@pytest.mark.parametrize("count,matched", [(5, True), (6, False)])
def test_at_most_five_invoices_per_receipt(tmp_path, count, matched):
    invoices = [(i, "P1", 10_000) for i in range(count)]
    by, unmatched, opens, _ = _run(tmp_path, invoices, [(10, "P1", 10_000 * count)])
    if matched:
        assert by["F1-R0001"]["pass"] == "exact" and len(by["F1-R0001"]["invoice_ids"]) == 5 and opens == {}
    else:
        assert by == {} and unmatched == ["F1-R0001"] and len(opens) == 6


# ---- partial payments ----

def test_several_part_payments_reduce_one_invoice_and_the_rest_stays_open(tmp_path):
    by, _, opens, _ = _run(tmp_path, [(0, "P1", 100_000)], [(10, "P1", 40_000), (20, "P1", 30_000)])
    assert [by[r]["pass"] for r in ("F1-R0001", "F1-R0002")] == ["partial", "partial"]
    assert opens == {"F2-R0001": "300.000000"}


# ---- no silent netting: collections are the receipts, revenue is the invoices ----

def test_differences_are_recorded_and_never_netted_into_the_figures(tmp_path):
    invoices = [(0, "P1", 100_000), (0, "P2", 200_000)]
    receipts = [(30, "P1", 99_500),        # 0.5% short (e.g. bank charges): tolerance, difference -5.00
                (30, "P2", 150_000)]       # a large short payment (e.g. TDS deducted): part payment, rest open
    by, _, opens, metrics = _run(tmp_path, invoices, receipts)
    assert by["F1-R0001"]["difference"] == "-5.000000"
    assert opens == {"F2-R0002": "500.000000"}
    assert Decimal(metrics[("customer_collections", "ALL")]) == Decimal("2495.00")   # what was received
    assert Decimal(metrics[("revenue_invoiced", "ALL")]) == Decimal("3000.00")       # what was invoiced
