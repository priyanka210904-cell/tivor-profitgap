"""X-21 pay runs per fiscal year (04 §10.5; draft rule od-1203-6)."""
from pg.xtests import PAY_RUN_CAVEAT, pay_run_rows


def _m(**by_year):
    return {("pay_run_count", y): {"value": str(n), "status": "measured"} for y, n in by_year.items()}


def test_an_extra_fortnightly_run_is_a_question_and_a_normal_year_passes() -> None:
    rows = dict(pay_run_rows(_m(FY24=26, FY25=27), ["FY24", "FY25", "FY26"]))
    assert rows["FY24"]["extra"] == 0 and rows["FY24"]["frequency"] == "fortnightly"
    assert rows["FY25"] == {"pay_runs": 27, "standard": 26, "frequency": "fortnightly", "extra": 1}
    assert "FY26" not in rows                      # no payroll count, no row
    assert PAY_RUN_CAVEAT[1] == "This period holds an extra pay run"


def test_a_missing_monthly_run_and_an_unclear_count() -> None:
    rows = dict(pay_run_rows(_m(FY24=11, FY25=40), ["FY24", "FY25"]))
    assert rows["FY24"]["extra"] == -1 and rows["FY25"]["extra"] == 0


def test_step12_flags_only_sections_printing_that_years_payroll() -> None:
    from pg.render.load import pay_run_caveats
    from services.orchestrator.write_step import pay_run_sections
    cav = pay_run_caveats({"caveats": [{"kind": "pay_run_count", "period": "FY25", "metrics": ["payroll_total"],
                                         "text": PAY_RUN_CAVEAT[1]}, {"kind": "coverage", "text": "x"}]})
    assert [c["claim_id"] for c in cav] == ["pay_run_count@FY25"]
    md = {"s3": "Pay {{m:payroll_total@FY25|fmt=money_short}}", "s4": "{{m:payroll_total@FY25Q1}}",
          "s5": "{{m:payroll_total@FY24}}", "panel": "{{m:payroll_total@FY25}}"}
    states = {k: {"record": {"markdown_with_placeholders": v}} for k, v in md.items()}
    assert pay_run_sections(cav[0], list(md), states) == ["s3"]
