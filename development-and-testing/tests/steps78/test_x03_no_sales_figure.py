"""X-03 (sales by month add up to the year): with no sales figure on either side there is nothing to compare, so the
row is not_measurable with its reason, never a "fail" (N5; C7 #28). Both the normal path and the "go ahead without bank
records" path (decision E) use the same rule. Any figure on either side is still compared exactly."""
import pytest

from pg.xtests import x03_row


def _metrics(value, reason=None, period="FY24-25"):
    return {("revenue_invoiced", period): {"id": "revenue_invoiced", "period": period, "value": value,
                                            "status": "not_measurable" if value is None else "computed",
                                            "reason": reason}}


def _months(*values):
    return [{"month": f"M2024-{i + 4:02d}", "revenue_invoiced": v} for i, v in enumerate(values)]


def test_no_printed_rate_on_both_sides_is_not_measurable_with_the_reason():
    result, detail = x03_row(_metrics(None, "no_printed_rate"), _months(None, None), "FY24-25")
    assert result == "not_measurable"
    assert detail["metric_reason"] == "no_printed_rate"
    assert detail["reason"] == "sales invoiced is not measurable for this period"
    assert detail["revenue_invoiced"] is None


def test_no_register_keeps_its_old_wording():
    result, detail = x03_row(_metrics(None, "source_missing"), _months(None), "FY24-25")
    assert result == "not_measurable"
    assert detail["reason"] == "no sales register is locked for this period" and "metric_reason" not in detail


def test_month_figures_without_a_year_figure_still_fail():
    result, _ = x03_row(_metrics(None, "no_printed_rate"), _months("100.000000", None), "FY24-25")
    assert result == "fail"


@pytest.mark.parametrize("months, expected", [
    (("100.000000", "50.500000"), "pass"),
    (("100.000000", "50.490000"), "fail"),     # one paisa short: never passed
])
def test_figures_on_both_sides_are_compared_exactly(months, expected):
    result, _ = x03_row(_metrics("150.500000"), _months(*months), "FY24-25")
    assert result == expected


def test_both_paths_use_the_same_rule():
    import inspect

    import pg.xtests as X
    # the identities moved into identity_rows() (Task G3: step 13 re-runs them); run_xtests calls it
    assert "identity_rows(" in inspect.getsource(X.run_xtests)
    src = inspect.getsource(X.identity_rows)
    assert src.count("x03_row(") == 2 and 'add("X-03"' in src and "sum_by_month=" not in src
