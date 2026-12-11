"""Part 4.2 (2026-10-24): X-08 (04 §10.5: customer collections ≤ revenue_invoiced + opening receivables) with the owner's
answer of 2026-10-24: the opening receivable is the opening balance, on the year's first day, of the customer's locked
account ledger (class receivables) whose covered period as step 1 recorded it (decision 7.2) includes that day; a paying
customer without one keeps X-08 not measurable with the reason. X-09's exchange-rate part is not measurable.

Synthetic jobs (development-and-testing/tests/steps78/test_match_check.py `_job`: day offsets from 1 Mar 2022, a US calendar year, amounts in
cents; the customer ledger is printed Dr positive with an opening of 0.00). Expected values are worked out here.
"""

from __future__ import annotations

from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq

from pg.compute import coverage
from pg.compute.inputs import load_inputs
from pg.core import canonical
from pg.core.decimal_ctx import D
from pg.core.registry import settings
from pg.efm.step8 import customer_ledgers_for_x08
from pg.labels.registry import load_labels
from pg.labels.names import normalise
from pg.xtests import run_xtests
from test_match_check import NAMES, _job
from test_purchase_rows import _both

FYS = ["FY2022", "FY2023"]
# both files cover both years (a figure needs every source file it names to cover its period, `sources_required`):
# a 2023 invoice to P3 that nobody pays, and a 2022 bank charge
INV = [(280, "P1", 10_000), (400, "P3", 2_000)]          # 7 Dec 2022: 100.00 to P1; 5 Apr 2023: 20.00 to P3
CHARGE = (5, "P3", -1_000, "bank_charges")               # 6 Mar 2022
PAID = (310, "P1", 10_000, "customer_receipts")          # 6 Jan 2023: P1 pays its invoice (FY2023)


def _x08(jd, ledger_class="receivables", record=(date(2022, 3, 1), date(2023, 12, 31))):
    """X-08's rows by period, with step 8's customer-ledger list built by step 8's own function."""
    path = jd / "step7" / "labels.parquet"
    rows = pq.read_table(path).to_pylist()
    for r in rows:
        if r["file_id"] == "F3":
            r["account_class"] = ledger_class
    pq.write_table(pa.Table.from_pylist(rows, schema=pq.read_schema(path)), path)
    inputs = load_inputs(jd)
    if record:
        sha = {f["file_id"]: f["source_sha256"] for f in inputs.manifest["files"]}
        coverage.write_evidence(jd, [(sha["F3"], *record)])
    payload = _both(jd)
    reg = load_labels()
    names7 = canonical.read(jd / "step7" / "names.json")
    led = customer_ledgers_for_x08(jd, inputs, payload, {"F3": normalise(NAMES["P1"], reg)},
                                   {normalise(x["name_as_printed"], reg): x["party_key"] for x in names7})
    st, band = settings(), settings()["xtests"]["interest_band_us"]
    xt = run_xtests(payload, fiscal_years=FYS, facts=[], tolerance=D(st["cross_metric_tolerance"]),
                    interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
                    matched_share_floor=D(st["matching"]["question_below_matched_share"]),
                    operating={k for k, c in load_labels().categories.items() if c.operating}, step7_x17=[],
                    doc_types={f["doc_type"] for f in inputs.manifest["files"]}, period_range=inputs.period_range,
                    customer_ledgers=led)
    return {x["period"]: x for x in xt if x["id"] == "X-08"}, led


def _ledger(*rows):
    return {"party": "P1", "rows": list(rows)}


def test_a_customer_paying_what_it_owed_at_the_year_start_passes(tmp_path) -> None:
    jd = _job(tmp_path, INV, [CHARGE, PAID], ledger=_ledger((280, 10_000, None, "Invoice"), (310, None, 10_000, "Receipt")))
    x, led = _x08(jd)
    assert led == [{"file_id": "F3", "party_key": "P1", "side": "Dr", "covers_first_day": ["FY2023"]}]
    r = x["FY2023"]
    assert (r["result"], r["type"]) == ("pass", "block")
    assert r["detail"]["customers"] == [{"party_key": "P1", "collections": "100.000000", "invoiced": "0.000000",
                                         "opening_receivable": "100.000000", "ledger": "F3", "ok": True}]


def test_a_year_with_no_ledger_lines_takes_the_earlier_years_closing(tmp_path) -> None:
    jd = _job(tmp_path, INV, [CHARGE, PAID], ledger=_ledger((280, 10_000, None, "Invoice")))   # no 2023 line
    x, _ = _x08(jd)
    r = x["FY2023"]
    assert r["result"] == "pass" and r["detail"]["customers"][0]["opening_receivable"] == "100.000000"


def test_paid_more_than_invoiced_plus_what_it_owed_blocks(tmp_path) -> None:
    jd = _job(tmp_path, INV, [CHARGE, PAID], ledger=_ledger((280, 5_000, None, "Invoice")))   # the ledger says only 50.00
    x, _ = _x08(jd)
    assert x["FY2023"]["result"] == "fail" and x["FY2023"]["detail"]["customers"][0]["ok"] is False


def test_a_paying_customer_without_a_ledger_is_not_measurable_with_the_reason(tmp_path) -> None:
    jd = _job(tmp_path, INV + [(285, "P2", 15_000)], [CHARGE, PAID, (312, "P2", 15_000, "customer_receipts")],
              ledger=_ledger((280, 10_000, None, "Invoice")))
    x, _ = _x08(jd)
    assert x["FY2023"]["result"] == "not_measurable"
    assert x["FY2023"]["detail"]["reason"] == "no locked customer ledger for P2"


def test_a_ledger_whose_period_is_not_recorded_or_not_a_receivable_proves_nothing(tmp_path) -> None:
    jd = _job(tmp_path / "a", INV, [CHARGE, PAID], ledger=_ledger((280, 10_000, None, "Invoice")))
    x, _ = _x08(jd, record=None)                                     # step 1 recorded no period: decision 7.2
    assert x["FY2023"]["result"] == "not_measurable"
    assert "recorded period does not include the year's first day for P1" in x["FY2023"]["detail"]["reason"]
    jd = _job(tmp_path / "b", INV, [CHARGE, PAID], ledger=_ledger((280, 10_000, None, "Invoice")))
    x, led = _x08(jd, ledger_class="n/a")                            # not a customer ledger
    assert led == [] and x["FY2023"]["detail"]["reason"] == "no locked customer ledger for P1"


def test_x09_says_the_exchange_rate_part_is_not_measurable(tmp_path) -> None:
    jd = _job(tmp_path, INV, [CHARGE, PAID], ledger=_ledger((280, 10_000, None, "Invoice")))
    st, band = settings(), settings()["xtests"]["interest_band_us"]
    inputs = load_inputs(jd)
    xt = run_xtests(_both(jd), fiscal_years=FYS, facts=[], tolerance=D(st["cross_metric_tolerance"]),
                    interest_band=(D(band[0]), D(band[1])), x07_drop=D(st["xtests"]["x07_interest_drop"]),
                    matched_share_floor=D(st["matching"]["question_below_matched_share"]),
                    operating=set(), step7_x17=[], doc_types=set(), period_range=inputs.period_range)
    for x in (x for x in xt if x["id"] == "X-09"):
        assert x["detail"]["fx_realised_rate"]["result"] == "not_measurable"
