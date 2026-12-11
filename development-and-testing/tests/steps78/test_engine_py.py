"""Engine 1 (Python) against the independent answer key (06 U-CMPT-04, U-CMPT-05; 04 §10.2b matching)."""

from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from helpers import KEY, SAMPLE
from pg.compute.inputs import load_inputs
from pg.compute_py.engine import div_half_even, run
from pg.core import canonical


@pytest.fixture(scope="module")
def fixture_job(tmp_path_factory):
    import runpy
    out = tmp_path_factory.mktemp("engine") / "job"
    runpy.run_path(str(SAMPLE / "engine_fixture.py"), run_name="not_main")["build"](out)
    return out


@pytest.fixture(scope="module")
def payload(fixture_job):
    return run(load_inputs(fixture_job))


def test_every_key_value_matches(payload):
    vals = {(m["id"], m["period"]): m["value"] for m in payload["metrics"]}
    for period, metrics in KEY["metrics"].items():
        for mid, true in metrics.items():
            got = Decimal(vals[(mid, period)])
            places = Decimal("1") if mid in ("invoice_count", "units_sold") else Decimal("0.01")
            assert str(got.quantize(places)) == true, (mid, period, got, true)


def test_matching_reproduces_the_planted_payments(payload):
    found = {m["receipt_id"]: m["invoice_ids"] for m in payload["matching"]["matches"]}
    assert found == KEY["matches"]
    assert payload["matching"]["unmatched_receipts"] == []          # the advance is held, never matched
    passes = {m["pass"] for m in payload["matching"]["matches"]}
    assert passes == {"exact", "tolerance", "partial"}


def test_non_customer_money_is_not_customer_collections(payload):
    """U-CMPT-04 / R-039."""
    v = {(m["id"], m["period"]): Decimal(m["value"]) for m in payload["metrics"] if m["value"] is not None}
    for p in ("FY2022", "FY2023"):
        non_customer = v[("government_receipts", p)] + v[("tax_refunds", p)] + v[("side_sales", p)]
        assert non_customer > 0 or p == "FY2022"
        assert v[("customer_collections", p)] <= v[("customer_receipts_total", p)]


def test_units_come_from_invoice_lines(payload):
    """U-CMPT-05 / R-040: counted from the printed line quantities, never converted."""
    v = {(m["id"], m["period"]): m["value"] for m in payload["metrics"]}
    assert v[("units_sold", "FY2023")] == KEY["metrics"]["FY2023"]["units_sold"]


def test_debt_is_not_measurable_without_a_lender_statement(payload):
    """R-038 / C-T03: never worked out from drawn minus repaid."""
    for m in payload["metrics"]:
        if m["id"] == "debt_outstanding":
            assert m["status"] == "not_measurable" and m["reason"] == "source_missing" and m["value"] is None


def test_payload_is_canonical_and_reproducible(fixture_job, payload):
    assert canonical.dumps(payload) == canonical.dumps(run(load_inputs(fixture_job)))
    for m in payload["metrics"]:
        assert m["value"] not in ("-0", "-0.000000", "-0.0000000000")   # never a negative zero


def _reference(a: Fraction, places: int) -> Decimal:
    """Exact half-even rounding done with fractions, independent of the engine's integer method."""
    scaled = a * 10 ** places
    floor = scaled.numerator // scaled.denominator if scaled >= 0 else -((-scaled.numerator) // scaled.denominator)
    rest = abs(scaled - floor)
    n = abs(floor)
    if rest > Fraction(1, 2) or (rest == Fraction(1, 2) and n % 2 == 1):
        n += 1
    return Decimal(n if scaled >= 0 else -n).scaleb(-places)


@settings(max_examples=300, deadline=None)
@given(st.integers(-10**14, 10**14), st.integers(1, 10**12), st.booleans())
def test_division_is_exact_half_even(a_cents, b_cents, negative_base):
    a, b = Decimal(a_cents).scaleb(-2), Decimal(b_cents).scaleb(-6) * (-1 if negative_base else 1)
    got = div_half_even(a, b)
    want = _reference(Fraction(a_cents, 100) / (Fraction(b_cents, 10**6) * (-1 if negative_base else 1)), 10)
    assert got == want and got.as_tuple().exponent == -10


def test_division_ties_go_to_even():
    assert div_half_even(Decimal("1"), Decimal("8"), 2) == Decimal("0.12")       # 0.125 -> 0.12
    assert div_half_even(Decimal("3"), Decimal("8"), 2) == Decimal("0.38")       # 0.375 -> 0.38
    assert div_half_even(Decimal("-1"), Decimal("8"), 2) == Decimal("-0.12")
    assert Decimal("0.125").quantize(Decimal("0.01"), ROUND_HALF_EVEN) == Decimal("0.12")


def test_a_zero_receipt_is_never_matched(tmp_path):
    """CONTRACT v2 §2.1/§4 (audit finding P1): a $0.00 bank line is `in` and is never matched to an invoice."""
    import runpy
    import pyarrow as pa
    import pyarrow.parquet as pq
    job = runpy.run_path(str(SAMPLE / "engine_fixture.py"), run_name="x")["build"](tmp_path / "job")
    f1 = next((job / "step6" / "fact_store").glob("v*")) / "records" / "F1.parquet"
    t = pq.read_table(f1)
    amounts = t.column("amount").to_pylist()
    rid = next(iter(KEY["matches"]))   # a receipt the key says pays an invoice
    idx = t.column("record_id").to_pylist().index(rid)
    amounts[idx] = Decimal("0")
    pq.write_table(t.set_column(t.schema.get_field_index("amount"), "amount",
                                pa.array(amounts, t.schema.field("amount").type)), f1)
    p = run(load_inputs(job))
    assert rid not in {m["receipt_id"] for m in p["matching"]["matches"]}
    assert rid not in p["matching"]["unmatched_receipts"]      # not a receipt at all: it carries no money
