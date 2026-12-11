"""52/53-week fiscal years (owner, 2026-11-26: "go with option 1").

A client whose year ends on a weekday nearest its last month's last day (Crown Crafts: the Sunday nearest 31 March)
keeps the same period ids (FY2024, FY2024Q1); only their dates change. The year ends on that weekday nearest the
month end and starts the day after the year before ends. Months stay calendar months. Quarters stay three calendar
months, except that Q1 starts on the year's first day and Q4 ends on its last, so the four quarters cover the year.
A client without the setting is unchanged. Truth: Crown Crafts' public statements print these year ends and starts
(FY2024 2023-04-03..2024-03-31, FY2023 2022-04-04..2023-04-02, FY2022 2021-03-29..2022-04-03).
"""

from __future__ import annotations

from datetime import date

import pytest

from pg.core.periods import Calendar, fiscal_years, fy_start_year, job_periods, label, resolve

CROWN = Calendar("US", 4, "sunday")
PLAIN = Calendar("US", 4)


@pytest.mark.parametrize("fy, start, end", [
    ("FY2024", date(2023, 4, 3), date(2024, 3, 31)),
    ("FY2023", date(2022, 4, 4), date(2023, 4, 2)),
    ("FY2022", date(2021, 3, 29), date(2022, 4, 3)),
])
def test_a_year_ends_on_the_weekday_nearest_the_month_end_and_starts_the_day_after_the_last(fy, start, end):
    assert resolve(CROWN, fy) == (start, end)


def test_without_the_setting_nothing_changes():
    assert resolve(PLAIN, "FY2023") == (date(2022, 4, 1), date(2023, 3, 31))
    assert Calendar("US", 4) == Calendar("US", 4, None)


def test_a_day_belongs_to_the_year_its_dates_hold():
    assert fy_start_year(CROWN, date(2023, 4, 2)) == 2022       # last day of FY2023
    assert fy_start_year(CROWN, date(2023, 4, 3)) == 2023       # first day of FY2024
    assert fy_start_year(CROWN, date(2021, 3, 29)) == 2021      # first day of FY2022, still in March
    assert fy_start_year(CROWN, date(2021, 3, 28)) == 2020
    assert fiscal_years(CROWN, date(2021, 3, 29), date(2024, 3, 31)) == ["FY2022", "FY2023", "FY2024"]


def test_the_quarters_cover_the_year_exactly():
    qs = [resolve(CROWN, f"FY2023Q{q}") for q in range(1, 5)]
    assert qs[0] == (date(2022, 4, 4), date(2022, 6, 30))
    assert qs[3] == (date(2023, 1, 1), date(2023, 4, 2))
    assert qs[0][0] == resolve(CROWN, "FY2023")[0] and qs[3][1] == resolve(CROWN, "FY2023")[1]
    assert all((b[0] - a[1]).days == 1 for a, b in zip(qs, qs[1:]))
    assert resolve(CROWN, "FY2022Q1")[0] == date(2021, 3, 29)    # a year that starts in the month before


def test_months_stay_calendar_months():
    assert resolve(CROWN, "M2023-04") == (date(2023, 4, 1), date(2023, 4, 30))


def test_the_label_names_the_exact_last_day():
    assert label(CROWN, "FY2023") == "FY 2023 (ends 2 Apr 2023)"
    assert label(CROWN, "FY2024") == "FY 2024 (ends 31 Mar 2024)"
    assert label(PLAIN, "FY2023") == "FY 2023 (ends Mar 2023)"
    assert label(CROWN, "FY2023Q4") == "Q4 FY 2023"


def test_a_calendar_year_client_with_the_setting_and_an_indian_one():
    cal = Calendar("US", 1, "saturday")                    # the Saturday nearest 31 December
    assert resolve(cal, "FY2023") == (date(2023, 1, 1), date(2023, 12, 30))
    assert resolve(cal, "FY2022")[1] == date(2022, 12, 31)
    india = Calendar("IN", 4, "sunday")
    assert resolve(india, "FY22-23") == (date(2022, 4, 4), date(2023, 4, 2))


def test_job_periods_use_the_same_years():
    ps = job_periods(CROWN, date(2022, 4, 4), date(2024, 3, 31))
    assert ps[0] == "FY2023" and "FY2024Q4" in ps and ps[-1] == "ALL"


def test_an_unknown_weekday_is_refused():
    with pytest.raises(ValueError):
        resolve(Calendar("US", 4, "someday"), "FY2023")


# --- the other period readers give the same dates ---------------------------------------------------------------------

@pytest.mark.parametrize("pid", ["FY2022", "FY2023", "FY2024", "FY2023Q1", "FY2023Q4", "FY2022Q1"])
def test_the_analysis_and_diagnose_readers_agree_with_the_core(pid):
    from pg.analysis.input_gate import contract
    from pg.diagnose import periods as dp
    core = resolve(CROWN, pid)
    p = contract.parse_period(pid, country="US", fy_start_month=4, fy_week_end="sunday")
    assert (p.start, p.end) == core
    job = {"country": "US", "fy_start_month": 4, "fy_week_end": "sunday",
           "data_start": "2021-03-29", "data_end": "2024-03-31"}
    d = dp.resolve(pid, job)
    assert (d.start, d.end) == core
    assert contract.parse_period(pid, country="US", fy_start_month=4) is not None   # without it: month ends
    assert (contract.parse_period("FY2023", country="US", fy_start_month=4).end) == date(2023, 3, 31)


def test_the_files_years_are_the_three_statement_years_not_a_fourth():
    from pg.analysis.input_gate import contract
    years = contract.fiscal_years_between(date(2021, 3, 29), date(2024, 3, 31), country="US", fy_start_month=4,
                                          fy_week_end="sunday")
    assert years == ["FY2022", "FY2023", "FY2024"]
    # without the rule the three days 29-31 March 2021 make a fourth, empty year (P04 would then fail)
    assert contract.fiscal_years_between(date(2021, 3, 29), date(2024, 3, 31), country="US",
                                         fy_start_month=4)[0] == "FY2021"


def test_the_diagnose_label_names_the_exact_last_day():
    from pg.diagnose import periods as dp
    job = {"country": "US", "fy_start_month": 4, "fy_week_end": "sunday",
           "data_start": "2021-03-29", "data_end": "2024-03-31"}
    assert dp.resolve("FY2023", job).label == "FY 2023 (ends 2 Apr 2023)"


def test_target_and_follow_up_dates_use_the_real_ends():
    from pg.diagnose.analysis import by_date
    from pg.prescribe.followups import period_end_after
    assert by_date("next_year_end", date(2023, 3, 1), 4, "sunday") == date(2023, 4, 2)
    assert by_date("next_quarter_end", date(2023, 3, 1), 4, "sunday") == date(2023, 4, 2)
    assert by_date("next_quarter_end", date(2023, 4, 10), 4, "sunday") == date(2023, 6, 30)
    assert by_date("next_year_end", date(2023, 3, 1), 4) == date(2023, 3, 31)                # unchanged without
    assert period_end_after(date(2023, 4, 2), "next_year_end", 4, "sunday") == date(2024, 3, 31)  # strictly after
    assert period_end_after(date(2023, 3, 31), "next_quarter_end", 4, "sunday") == date(2023, 4, 2)
    assert period_end_after(date(2023, 3, 31), "next_quarter_end", 4) == date(2023, 6, 30)
