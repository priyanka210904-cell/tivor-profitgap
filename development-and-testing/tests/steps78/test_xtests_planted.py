"""Planted inconsistencies for the cross-metric tests X-01 ... X-08 (04 §10.5; 08 AT-5.5 "X-tests fire on planted
inconsistencies (interest falling while 'debt' rises)") and the no-plugs rule (08 AT-5.6; CLAUDE.md N6, 04 §10.5 X-03).

The job is the US synthetic sample (development-and-testing/tests/steps78/helpers.SAMPLE) taken through step 7. Unplanted, its X-tests give
the baseline asserted first: X-01 ... X-05 pass, X-06 asks (no lender statement), X-07 passes, X-08 is not measurable.
Each test then plants ONE change in what both engines computed (engine 1 and the real engine 2 both return the same
planted payload, so they still agree byte for byte and step 8 reaches the X-tests) and asserts that the X-test made
to catch it changes its result. Planted values are derived from the sample's own figures, never typed answers.
"""

from __future__ import annotations

import copy
import json
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from helpers import SAMPLE, copy_job, job_through_step7
from pg.compute_py import engine as engine_py
from pg.core.decimal_ctx import D, fixed
from pg.efm.step8 import run_step8

engine_sql = pytest.importorskip("pg.compute_sql.engine")
REPLAY = SAMPLE / "replay"
CENT = Decimal("0.01")


@pytest.fixture(scope="module")
def after7(tmp_path_factory):
    job_dir, _, _, r7 = job_through_step7(tmp_path_factory.mktemp("planted"))
    assert r7["status"] == "passed"
    return job_dir


def _run(after7, tmp_path, monkeypatch, plant=None):
    """Step 8 on a copy of the job; `plant(payload)` changes what both engines return. Returns (result, xtests)."""
    job_dir = copy_job(after7, tmp_path / "job")
    if plant is not None:
        real_py = engine_py.run_with_provenance

        def py(inputs):
            payload, provenance = real_py(inputs)
            payload = copy.deepcopy(payload)
            plant(payload)
            return payload, provenance

        def sql(inputs):
            payload = copy.deepcopy(engine_sql.run(inputs))
            plant(payload)
            return payload

        monkeypatch.setattr(engine_py, "run_with_provenance", py)
        result = run_step8(job_dir, replay_dir=REPLAY, engine_sql_run=sql)
    else:
        result = run_step8(job_dir, replay_dir=REPLAY)
    assert result.get("checks", {}).get("engines_byte_equal") is not False, result   # the plant is in both
    xtests = json.loads((job_dir / "step8" / "evidence.json").read_text(encoding="utf-8"))["xtests"]
    return result, {(x["id"], x["period"]): x for x in xtests}


def _metric(payload, mid, period) -> dict:
    return next(m for m in payload["metrics"] if m["id"] == mid and m["period"] == period)


def _shift(payload, mid, period, by: Decimal) -> None:
    m = _metric(payload, mid, period)
    m["value"] = fixed(D(m["value"]) + by, 6)


@pytest.fixture(scope="module")
def baseline(after7, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        return _run(after7, tmp_path_factory.mktemp("base"), mp)[1]
    finally:
        mp.undo()


def test_the_unplanted_sample_gives_the_baseline(baseline) -> None:
    for xid in ("X-01", "X-02", "X-03", "X-04"):
        assert baseline[(xid, "FY2023")]["result"] == "pass", xid
    assert baseline[("X-05", "FY2022->FY2023")]["result"] == "pass"
    assert baseline[("X-06", "FY2023")]["result"] == "question"
    assert baseline[("X-07", "FY2022->FY2023")]["result"] == "pass"
    assert baseline[("X-08", "FY2023")]["result"] == "not_measurable"


# ---------------------------------------------------------------- X-01 ... X-05: blocking, exact

def test_x01_operating_spend_one_cent_off_its_categories_blocks(after7, tmp_path, monkeypatch) -> None:
    r, x = _run(after7, tmp_path, monkeypatch, lambda p: _shift(p, "operating_spend", "FY2023", CENT))
    assert x[("X-01", "FY2023")]["result"] == "fail" and x[("X-02", "FY2023")]["result"] == "pass"
    assert r["status"] != "passed" and r["checks"]["x01_categories_equal_money_out"] is False


def test_x02_money_in_split_one_cent_off_blocks(after7, tmp_path, monkeypatch) -> None:
    def plant(p):
        row = p["tables"]["category_in"]["FY2023"][0]
        row["amount"] = fixed(D(row["amount"]) + CENT, 6)
    r, x = _run(after7, tmp_path, monkeypatch, plant)
    assert x[("X-02", "FY2023")]["result"] == "fail" and x[("X-01", "FY2023")]["result"] == "pass"
    assert r["status"] != "passed" and r["checks"]["all_blocking_xtests_pass"] is False


def test_x03_a_month_one_cent_off_the_years_revenue_blocks(after7, tmp_path, monkeypatch) -> None:
    def plant(p):
        row = next(r for r in p["tables"]["month_wise"]["FY2023"] if r["revenue_invoiced"])
        row["revenue_invoiced"] = fixed(D(row["revenue_invoiced"]) + CENT, 6)
    r, x = _run(after7, tmp_path, monkeypatch, plant)
    assert x[("X-03", "FY2023")]["result"] == "fail"
    assert r["status"] != "passed" and r["checks"]["all_blocking_xtests_pass"] is False


def test_x04_closing_one_cent_off_opening_plus_in_minus_out_blocks(after7, tmp_path, monkeypatch) -> None:
    r, x = _run(after7, tmp_path, monkeypatch, lambda p: _shift(p, "closing_cash", "FY2023", CENT))
    assert x[("X-04", "FY2023")]["result"] == "fail"
    assert r["status"] != "passed" and r["checks"]["x04_sources_equal_uses"] is False


def test_x05_next_years_opening_one_cent_off_the_closing_blocks(after7, tmp_path, monkeypatch) -> None:
    r, x = _run(after7, tmp_path, monkeypatch, lambda p: _shift(p, "opening_cash", "FY2023", -CENT))
    assert x[("X-05", "FY2022->FY2023")]["result"] == "fail"
    assert r["status"] != "passed" and r["checks"]["x05_closing_equals_next_opening"] is False


# ---------------------------------------------------------------- X-06 ... X-08: questions

def _debt(p, value: Decimal) -> None:
    m = _metric(p, "debt_outstanding", "FY2023")
    m.update(value=fixed(value, 6), status="ok", reason=None)


def _implied(x06: dict) -> list[Decimal]:
    return [D(v) for v in x06["detail"]["implied_average_balance"]]


def test_x06_debt_far_from_what_the_interest_implies_asks(after7, tmp_path, monkeypatch, baseline) -> None:
    too_big = max(_implied(baseline[("X-06", "FY2023")])) * 10
    r, x = _run(after7, tmp_path, monkeypatch, lambda p: _debt(p, too_big))
    assert x[("X-06", "FY2023")]["result"] == "question" and x[("X-06", "FY2023")]["type"] == "question"
    assert x[("X-06", "FY2023")]["detail"]["debt_outstanding"] == fixed(too_big, 6)


def test_x06_debt_inside_what_the_interest_implies_passes(after7, tmp_path, monkeypatch, baseline) -> None:
    lo, hi = sorted(_implied(baseline[("X-06", "FY2023")]))[0], sorted(_implied(baseline[("X-06", "FY2023")]))[-1]
    inside = ((lo + hi) / 2).quantize(CENT)
    r, x = _run(after7, tmp_path, monkeypatch, lambda p: _debt(p, inside))
    assert x[("X-06", "FY2023")]["result"] == "pass"


def test_x07_interest_falling_while_borrowing_rises_two_years_asks(after7, tmp_path, monkeypatch) -> None:
    """The pack's own example (08 AT-5.5): net borrowing up in both years (the sample's own figures, both positive)
    while interest falls to 40% of the year before, far past the set drop."""
    def plant(p):
        assert D(_metric(p, "net_borrowing_flow", "FY2022")["value"]) > 0
        assert D(_metric(p, "net_borrowing_flow", "FY2023")["value"]) > 0
        before = D(_metric(p, "interest_cost", "FY2022")["value"])
        _metric(p, "interest_cost", "FY2023")["value"] = fixed(before * Decimal("0.4"), 6)
    r, x = _run(after7, tmp_path, monkeypatch, plant)
    assert x[("X-07", "FY2022->FY2023")]["result"] == "question"
    assert x[("X-07", "FY2022->FY2023")]["type"] == "question"


def test_x08_is_never_a_silent_pass_while_opening_receivables_are_unknown(after7, tmp_path, monkeypatch) -> None:
    """X-08's inequality needs opening receivables, which these files do not hold: collections far above what was
    invoiced stays not measurable, with its reason; it is never shown as passed."""
    def plant(p):
        rev = D(_metric(p, "revenue_invoiced", "FY2023")["value"])
        _metric(p, "customer_collections", "FY2023")["value"] = fixed(rev * 2, 6)
    r, x = _run(after7, tmp_path, monkeypatch, plant)
    assert x[("X-08", "FY2023")]["result"] == "not_measurable"
    assert x[("X-08", "FY2023")]["detail"]["reason"]


# ---------------------------------------------------------------- AT-5.6: no plugs (N6)

def test_a_balancing_category_with_no_transaction_behind_it_blocks(after7, tmp_path, monkeypatch) -> None:
    """A 'rounding' line added to money out by category, with no record behind it, makes the categories differ from
    money out: X-01 and X-02 block. Nothing is forced to balance."""
    def plant(p):
        p["tables"]["category_out"]["FY2023"].append({"amount": "1.000000", "key": "rounding", "share": "0.0000000000"})
    r, x = _run(after7, tmp_path, monkeypatch, plant)
    assert x[("X-01", "FY2023")]["result"] == "fail" and x[("X-02", "FY2023")]["result"] == "fail"
    assert r["status"] != "passed"


def test_a_balancing_month_with_no_invoice_behind_it_blocks(after7, tmp_path, monkeypatch) -> None:
    """The pack's AT-5.6 check: a revenue line added to the months with no invoice behind it fails X-03."""
    def plant(p):
        p["tables"]["month_wise"]["FY2023"].append({"key": "M2023-12", "operating_net": "0.000000",
                                                    "operating_spend": "0.000000", "revenue_invoiced": "1.000000"})
    r, x = _run(after7, tmp_path, monkeypatch, plant)
    assert x[("X-03", "FY2023")]["result"] == "fail"
    assert r["status"] != "passed"


def test_a_balancing_record_added_to_the_locked_data_is_refused(after7, tmp_path) -> None:
    """A plug written into the locked data itself (a bank line no file holds) changes the frozen fingerprint: step 8
    refuses to compute at all."""
    job_dir = copy_job(after7, tmp_path / "job")
    store = sorted((job_dir / "step6" / "fact_store").glob("v*"))[-1]
    path = sorted((store / "records").glob("*.parquet"))[0]
    table = pq.read_table(path)
    plug = {c: table.column(c)[0].as_py() for c in table.schema.names}
    plug.update(record_id=plug["record_id"] + "-PLUG")
    pq.write_table(pa.concat_tables([table, pa.Table.from_pylist([plug], schema=table.schema)]), path)
    r = run_step8(job_dir, replay_dir=REPLAY)
    assert r["status"] == "escalated" and r["problems"] == [f"{path.stem}: content changed after it was locked"]
    assert not (job_dir / "step8" / "efm").exists() or not any((job_dir / "step8" / "efm").glob("v*/efm.json"))


# ---------------------------------------------------------------- X-20: a ratio printed on a bad base

def test_x20_runs_on_the_sample_and_passes(baseline) -> None:
    assert baseline[("X-20", "FY2023")]["result"] == "pass"


def test_x20_a_ratio_printed_on_a_zero_base_blocks(after7, tmp_path, monkeypatch) -> None:
    def plant(p):
        base = _metric(p, "revenue_invoiced", "FY2023")
        ratio = _metric(p, "margin_before_interest_pct", "FY2023")
        assert ratio["value"] is not None           # the sample prints this ratio
        base["value"] = fixed(Decimal("0"), 6)
    r, x = _run(after7, tmp_path, monkeypatch, plant)
    assert x[("X-20", "FY2023")]["result"] == "fail"
    assert r["status"] != "passed" and r["checks"]["all_blocking_xtests_pass"] is False
