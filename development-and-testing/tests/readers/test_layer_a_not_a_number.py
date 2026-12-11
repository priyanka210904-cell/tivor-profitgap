"""Layer A never crashes on a value that is not a number. J-2026-45675F, 2026-11-13: an AI reading plan pointed a
printed total and the balances at text cells; A-03 and A-01 raised decimal.InvalidOperation, which stopped the job's
whole engine pass on every tick, so no step of the job moved for an hour. The checks must fail, not stop."""

from pg.checks import layer_a


def _reading(controls: dict) -> dict:
    return {"records": [{"record_id": "R-0001", "debit": "100.00", "credit": "0", "flags": []}],
            "controls": controls}


def test_a_printed_total_that_is_text_fails_the_footing():
    controls = {"printed_totals": [{"label": "Total", "fields": {"debit": "Total Pack"}, "sums": "all",
                                    "covers": ["R-0001"], "records_before": 1}]}
    footing, _ = layer_a._footing(_reading(controls)["records"], controls)
    assert footing["passed"] is False
    assert footing["evidence"]["problems"][0]["problem"] == "the printed total is not a number"


def test_a_balance_that_is_text_counts_as_missing():
    controls = {"opening_balance": "Opening Balance", "closing_balance": "100.00", "balance_side_positive": "Dr"}
    check = layer_a._control_totals(_reading(controls)["records"], controls)
    assert check["passed"] is False
    assert check["evidence"]["failed"][0]["problem"] == "a balance or an amount is missing"
