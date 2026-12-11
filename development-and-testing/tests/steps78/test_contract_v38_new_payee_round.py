"""Contract v38 (2026-12-01): `new_party_sum/count(w)` and `round_sum/count(s)`, and the five fraud-check metrics built on
them (new_payees_amount/share, round_amount_payments_amount/count/share). Both engines on the synthetic jobs of
test_match_check `_job` (1 Mar 2022 onward); `_both` fails when the engines differ. Expected values are worked out
here from the planted amounts, never read from an engine.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from pg.compute.formula import parse
from test_match_check import NAMES, _job
from test_purchase_rows import _both

INV = [(0, "P1", 10_000)]
RECEIPT = (1, "P1", 10_000, "customer_receipts")


@pytest.fixture()
def p4(monkeypatch):
    """A fourth payee for these tests only (test_match_check names three)."""
    monkeypatch.setitem(NAMES, "P4", "Harbor Supply Co")


def _m(payload, mid, period):
    m = next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)
    return (Decimal(m["value"]) if m["value"] is not None else None), m.get("reason")


def test_the_words_parse():
    for f in ("new_party_sum(365)(records where doc_type = bank)", "new_party_count(0)(records where doc_type = bank)",
              "round_sum(1000)(records where doc_type = bank)", "round_count(5)(records where doc_type = bank)",
              "round_sum(currency)(records where doc_type = bank)"):
        assert parse(f)["op"] == "agg"
    assert parse("round_count(currency)(records where doc_type = bank)")["n"] == "currency"


def test_the_round_step_follows_the_currency():
    from pg.compute.formula import ROUND_STEP
    assert ROUND_STEP == {"USD": 1000, "INR": 10000}


def test_round_amounts_in_both_engines(tmp_path) -> None:
    # a US job, step 1,000 dollars. out: 1,000.00 (round), 2,500.00 (not), 30,000.00 (round), 999.00 (below one
    # step), 1,000.50 (not)
    bank = [RECEIPT] + [(10 + i, "P2", -c, "raw_material") for i, c in
                        enumerate((100_000, 250_000, 3_000_000, 99_900, 100_050))]
    p = _both(_job(tmp_path, INV, bank))
    assert p["contract_version"] == "40"
    assert _m(p, "round_amount_payments_count", "FY2022")[0] == Decimal(2)
    assert _m(p, "round_amount_payments_amount", "FY2022")[0] == Decimal("31000.00")
    out = Decimal("1000.00") + Decimal("2500.00") + Decimal("30000.00") + Decimal("999.00") + Decimal("1000.50")
    share = _m(p, "round_amount_payments_share", "FY2022")[0]
    assert share == (Decimal("31000.00") / out).quantize(Decimal("1e-10"))


def test_no_payee_is_new_before_the_records_reach_back_a_year(tmp_path) -> None:
    """Data from 1 Mar 2022: inside the first 365 days nobody can be called new."""
    p = _both(_job(tmp_path, INV, [RECEIPT, (30, "P2", -50_000, "raw_material"), (200, "P3", -70_000, "raw_material")]))
    assert _m(p, "new_payees_amount", "FY2022")[0] == Decimal("0")


def test_a_new_payee_after_a_year_of_records(tmp_path, p4) -> None:
    # P2 paid on day 10 and day 400 (gap 390 > 365: new again), P3 first paid on day 380 (new),
    # P2 again on day 420 (20 days after day 400: not new), P4 on day 100 (inside the first year: not counted)
    bank = [RECEIPT, (10, "P2", -50_000, "raw_material"), (100, "P4", -10_000, "raw_material"),
            (380, "P3", -70_000, "raw_material"), (400, "P2", -60_000, "raw_material"),
            (420, "P2", -80_000, "raw_material")]
    p = _both(_job(tmp_path, INV, bank))
    assert _m(p, "new_payees_amount", "FY2023")[0] == Decimal("700.00") + Decimal("600.00")
    assert _m(p, "new_payees_amount", "FY2022")[0] == Decimal("0")
    out_2023 = Decimal("700.00") + Decimal("600.00") + Decimal("800.00")
    assert _m(p, "new_payees_share", "FY2023")[0] == (Decimal("1300.00") / out_2023).quantize(Decimal("1e-10"))


def test_own_transfers_and_receipts_are_never_new_payees(tmp_path, p4) -> None:
    bank = [RECEIPT, (10, "P2", -50_000, "raw_material"), (380, "P3", -70_000, "own_transfer_out"),
            (390, "P4", 70_000, "customer_receipts")]
    p = _both(_job(tmp_path, INV, bank))
    assert _m(p, "new_payees_amount", "FY2023")[0] == Decimal("0")
