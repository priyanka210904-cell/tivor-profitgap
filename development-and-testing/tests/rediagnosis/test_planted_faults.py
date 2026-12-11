"""H-14: planted faults. Every one must be caught on every run; anything less blocks release (change request
2026-11-22): all seven, the seventh ("a benchmark over the wrong months") with slice 4. Synthetic figures only."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pg.rediagnosis import compare as c
from pg.rediagnosis.compare_sql import EnginesDiffer, both_engines

BASIS = c.Basis("m@1", "quarter", "INR", 0, ("Acme Pvt Ltd",), 4, "labels-7")
IN = {"country": "IN", "fy_start_month": 4}
Q1, Q2, Q3 = "FY26-27Q1", "FY26-27Q2", "FY26-27Q3"


def fig(value, period=Q2, metric="sales", unit="money", display=None, missing=()):
    return c.Figure(metric, period, value, unit, display or value, "V", BASIS, missing)


def caught_flipped_sign():
    row = c.compare_figure(fig("100", Q1), fig("120"), "up_good", "quarter")
    with pytest.raises(EnginesDiffer):
        both_engines([replace(row, change_dec="-20")])


def caught_shifted_quarter():
    with pytest.raises(c.ShiftedPeriod):
        c.compare_sets([fig("100", Q1)], [fig("120", Q3)], [("quarter", Q1, Q3)], {"sales": "up_good"}, **IN)


def caught_restated_invoice():
    result = c.compare_sets([fig("5000", Q1)], [fig("5250", Q1), fig("6000")], [("quarter", Q1, Q2)],
                            {"sales": "up_good"}, **IN)
    assert result.held and result.restatements[0].value_before == "5000"


def caught_rounding_flip():
    row = c.compare_figure(fig("0.12449", Q1, unit="pct", display="12.4%"),
                           fig("0.12451", unit="pct", display="12.4%"), "up_good", "quarter")
    assert row.wording == "about the same" and row.direction == "same"


def caught_reversed_direction_table():
    # A cost metric registered the wrong way round must not read "improved" when costs rose: the direction comes
    # from registry/metrics.yaml polarity, and up_bad with a rise is "worse".
    assert c.compare_figure(fig("100", Q1, "costs"), fig("130", metric="costs"), "up_bad", "quarter").direction == "worse"
    with pytest.raises(ValueError):
        c.compare_figure(fig("100", Q1), fig("130"), "up_great", "quarter")   # an unknown polarity is refused


def caught_benchmark_over_the_wrong_months():
    from decimal import Decimal

    from pg.ext import compare as X
    from pg.ext import registry as REG
    reg = REG.load()
    pairing = dict(next(iter(reg.pairings.values())), status="approved", confirmed_by="owner")
    source = dict(reg.sources[pairing["source_id"]], source_id=pairing["source_id"])
    client = {"comparable": True, "period_before": "FY25-26Q2", "period_after": "FY26-27Q2", "pct_change": "0.06"}
    # the publisher's values cover Jun-Aug, one month off the client's Jul-Sep quarters
    shifted = {f"{y}-{m:02d}": Decimal("100") + m for y in (2025, 2026) for m in (6, 7, 8)}
    line = X.build_line(reg, pairing, source, client, shifted, (1, "data through 2026-08"), country="IN",
                        fy_start_month=4, metric_name="pay per hour")
    assert not line.comparable and "did not publish" in line.text


def caught_missing_month():
    row = c.compare_figure(fig("100", Q1), fig("60", missing=("Sep",)), "up_good", "quarter")
    assert not row.comparable and row.direction is None and row.pct_change is None


def caught_missing_account():
    # H-4 per account (2026-12-02): a bank statement left out this quarter; the other account still chains exactly
    items = c.chain_bank_accounts([("main", "150000.25"), ("statement:F2", "100000.25")],
                                  [("main", "150000.25")])
    from pg.rediagnosis.compare_sql import carry_overs_both_engines
    broken = carry_overs_both_engines(items)
    assert [b.account for b in broken] == ["bank account statement:F2 (not in this quarter's records)"]


def caught_one_cent_on_one_account():
    items = c.chain_bank_accounts([("main", "150000.25"), ("statement:F2", "100000.25")],
                                  [("main", "150000.25"), ("statement:F9", "100000.24")])
    from pg.rediagnosis.compare_sql import carry_overs_both_engines
    (broken,) = carry_overs_both_engines(items)
    assert broken.difference == "-0.01"


def caught_seasonal_dip_called_a_decline():
    # H-12 (change request: "a seasonal dip called a decline"): sales fell from the busy quarter but rose on the same
    # quarter last year; the headline must not read "worse"
    q = c.compare_figure(fig("150", Q1, "revenue_invoiced"), fig("120", metric="revenue_invoiced"), "up_good", "quarter")
    y = c.compare_figure(fig("100", "FY25-26Q2", "revenue_invoiced"), fig("120", metric="revenue_invoiced"), "up_good",
                         "year_on_year")
    rows = [{"metric_id": r.metric_id, "view": r.view, "direction": r.direction, "comparable": r.comparable}
            for r in (q, y)]
    assert q.direction == "worse"
    (head,) = c.headline_rows(rows)
    assert head["direction"] == "improved" and head["headline_view"] == "year_on_year"


FAULTS = {
    "flipped_sign": caught_flipped_sign,
    "shifted_quarter": caught_shifted_quarter,
    "restated_invoice": caught_restated_invoice,
    "rounding_flip": caught_rounding_flip,
    "reversed_direction_table": caught_reversed_direction_table,
    "missing_month": caught_missing_month,
    "benchmark_over_the_wrong_months": caught_benchmark_over_the_wrong_months,
    # added 2026-12-02 with H-4 per account (beyond the change request's seven)
    "missing_account": caught_missing_account,
    "one_cent_on_one_account": caught_one_cent_on_one_account,
    "seasonal_dip_called_a_decline": caught_seasonal_dip_called_a_decline,
}

CHANGE_REQUEST_SEVEN = {"flipped_sign", "shifted_quarter", "restated_invoice", "rounding_flip",
                        "reversed_direction_table", "benchmark_over_the_wrong_months", "missing_month"}


@pytest.mark.parametrize("name", sorted(FAULTS))
def test_each_planted_fault_is_caught(name):
    FAULTS[name]()


def test_all_seven_faults_are_planted():
    assert CHANGE_REQUEST_SEVEN <= set(FAULTS)
