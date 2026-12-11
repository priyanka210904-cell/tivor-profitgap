"""Item 7.1: interest cover (04 §12 `interest_cover` = operating_margin ÷ interest_cost; 04 §10.2 "No negative cover
ratios": not_measurable when the result before interest is negative, and the text says the business did not cover
its interest; U-RND-05; contract v11 `cover_ratio`).

Expected values come from answer keys and the amounts the tests write, never from an engine: the Indian sample's key
(its generator's own revenue, operating spend and interest per period), and small synthetic jobs.
"""

from __future__ import annotations

import json
from decimal import ROUND_HALF_EVEN, Decimal

import pyarrow.parquet as pq

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.efm.build import build_efm
from test_match_check import _job as synthetic_job
from test_purchase_rows import _both, _job as sample_job

KEY = json.loads((LF.SAMPLE / "key.json").read_text(encoding="utf-8"))["metrics"]
FIXED_TEXT = "The business did not cover its interest: its margin before interest was negative."


def _m(payload, mid, period):
    m = next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)
    return m["value"], m.get("reason")


def test_interest_cover_is_the_margin_before_interest_over_interest_paid(tmp_path) -> None:
    p = _both(sample_job(tmp_path, []))
    checked = 0
    for period, want in KEY.items():
        if not (want.get("revenue_invoiced") and want.get("operating_spend") and want.get("interest_cost")):
            continue
        margin = Decimal(want["revenue_invoiced"]) - Decimal(want["operating_spend"])
        value, reason = _m(p, "interest_cover", period)
        if margin < 0:
            assert (value, reason) == (None, "numerator_negative"), period
        else:
            expected = (margin / Decimal(want["interest_cost"])).quantize(Decimal("1e-10"), ROUND_HALF_EVEN)
            assert Decimal(value) == expected, period
        checked += 1
    assert checked >= 10


# A 100.00 invoice; the bank pays 500.00 of raw material and 20.00 of interest: margin before interest −400.00.
INV = [(0, "P1", 10_000)]
LOSS = [(5, "P1", 10_000, "customer_receipts"), (10, "P2", -50_000, "raw_material"),
        (15, "P3", -2_000, "interest_paid")]


def test_a_negative_result_before_interest_gives_no_cover_ratio(tmp_path) -> None:
    p = _both(synthetic_job(tmp_path, INV, LOSS))
    assert _m(p, "interest_cover", "FY2022") == (None, "numerator_negative")     # never a negative ratio


def test_no_interest_paid_gives_no_cover_ratio_whatever_the_margin(tmp_path) -> None:
    no_interest = [b for b in LOSS if b[3] != "interest_paid"]
    p = _both(synthetic_job(tmp_path, INV, no_interest))
    assert _m(p, "interest_cover", "FY2022") == (None, "base_not_positive")


def test_a_zero_margin_is_a_cover_of_zero(tmp_path) -> None:
    even = [(5, "P1", 10_000, "customer_receipts"), (10, "P2", -10_000, "raw_material"),
            (15, "P3", -2_000, "interest_paid")]
    p = _both(synthetic_job(tmp_path, INV, even))
    assert Decimal(_m(p, "interest_cover", "FY2022")[0]) == 0


def test_the_model_carries_the_fixed_sentence_for_a_negative_result(tmp_path) -> None:
    jd = synthetic_job(tmp_path, INV, LOSS)
    inputs = load_inputs(jd)
    payload, provenance = engine_py.run_with_provenance(inputs)
    labels = {r["record_id"]: r for r in pq.read_table(inputs.labels_path).to_pylist()}
    job = json.loads((jd / "job.json").read_text(encoding="utf-8"))
    efm = build_efm(version=1, job=job, payload=payload, provenance=provenance, registry=inputs.registry, labels=labels,
                    manifest=inputs.manifest, facts_sha="0" * 64, registry_sha="0" * 64, xtests=[],
                    engine_payload_sha="0" * 64, period_range=inputs.period_range)
    fig = next(m for m in efm["metrics"] if m["id"] == "interest_cover" and m["period"] == "FY2022")
    assert (fig["status"], fig["value"], fig["reason"], fig["if_missing"]) == \
        ("not_measurable", None, "numerator_negative", FIXED_TEXT)
    other = next(m for m in efm["metrics"] if m["id"] == "debt_outstanding" and m["period"] == "FY2022")
    assert other["if_missing"].startswith("Needs the lender's statement")        # other reasons keep their own text
