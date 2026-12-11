"""X-20 (04 §10.5; E2E C3): a ratio is printed only on a valid base. A ratio metric names its base; when that base is
zero, negative or not measurable, the ratio must be withheld (not measurable with the reason), never printed. Both
engines already withhold it; X-20 checks the agreed output, so a printed ratio on a bad base blocks the gate."""

from __future__ import annotations

from pg.xtests import x20_rows

BASES = {"margin_before_interest_pct": "revenue_invoiced"}


def _m(mid, period, value, status="verified"):
    return {"id": mid, "period": period, "value": value, "status": status}


def _row(metrics):
    rows = x20_rows({(m["id"], m["period"]): m for m in metrics}, ["FY2023"], BASES)
    assert [r["id"] for r in rows] == ["X-20"] and rows[0]["period"] == "FY2023"
    return rows[0]


def test_a_ratio_on_a_positive_base_passes():
    row = _row([_m("margin_before_interest_pct", "FY2023", "0.1000000000"), _m("revenue_invoiced", "FY2023", "500.000000")])
    assert row["result"] == "pass" and row["type"] == "block"


def test_a_ratio_withheld_on_a_zero_base_passes():
    row = _row([_m("margin_before_interest_pct", "FY2023", None, "not_measurable"), _m("revenue_invoiced", "FY2023", "0.000000")])
    assert row["result"] == "pass"


def test_a_ratio_printed_on_a_zero_base_blocks():
    row = _row([_m("margin_before_interest_pct", "FY2023", "0.1000000000"), _m("revenue_invoiced", "FY2023", "0.000000")])
    assert row["result"] == "fail" and row["detail"]["printed_on_bad_base"] == ["margin_before_interest_pct"]


def test_a_ratio_printed_on_a_negative_base_blocks():
    row = _row([_m("margin_before_interest_pct", "FY2023", "0.1000000000"), _m("revenue_invoiced", "FY2023", "-5.000000")])
    assert row["result"] == "fail"


def test_a_ratio_printed_on_a_base_that_is_not_measurable_blocks():
    row = _row([_m("margin_before_interest_pct", "FY2023", "0.1000000000"),
                _m("revenue_invoiced", "FY2023", None, "not_measurable")])
    assert row["result"] == "fail"
