"""Owner decision 2026-12-01 (solution_patterns sheet items 7 and 8, kept under the ids the approved radar rules use):
`credit_note_amount` = the period's credit notes in the sales register, as a positive amount; `credit_note_rate` =
that amount divided by sales invoiced before credit notes. Both engines, byte-equal.

Synthetic job (`test_match_check._job`: a negative invoice is a credit note; day offsets from 1 Mar 2022, a US calendar
year, amounts in cents). Expected values are worked out here from the planted amounts, never read from an engine.
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

import yaml

from pg.compute.registry import load_metrics
from pg.core.registry import ROOT
from test_match_check import _job
from test_purchase_rows import _both, _m

INV = [(0, "P1", 10_000), (5, "P2", 40_000), (10, "P1", -2_000), (20, "P3", 50_000), (25, "P2", -3_000)]
BANK = [(30, "P1", 8_000, "customer_receipts")]


def test_both_are_defined_and_approved_and_no_longer_listed_as_blocked():
    doc = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))
    defs = {m["id"]: m for m in doc["metrics"]}
    for mid in ("credit_note_amount", "credit_note_rate", "invoiced_before_credit_notes"):
        assert defs[mid]["status"] == "approved" and defs[mid]["formula"], mid
        assert mid in load_metrics().metrics
    assert not {n["id"] for n in doc["metrics_needed"]} & {"credit_note_amount", "credit_note_rate"}


def test_both_engines_compute_credit_notes_and_their_rate(tmp_path):
    p = _both(_job(tmp_path, INV, BANK))
    amount, _ = _m(p, "credit_note_amount", "FY2022")
    rate, _ = _m(p, "credit_note_rate", "FY2022")
    notes = Decimal(2_000 + 3_000) / 100
    before = Decimal(10_000 + 40_000 + 50_000) / 100
    assert Decimal(amount) == notes                                           # positive, as the owner asked
    assert Decimal(rate) == (notes / before).quantize(Decimal("1e-10"), ROUND_HALF_EVEN)
    sales, _ = _m(p, "revenue_invoiced", "FY2022")
    assert Decimal(sales) == before - notes                                   # the same notes revenue nets off
