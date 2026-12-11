"""Quarterly re-check reminder, rule fu_rediagnosis_quarter (change request A-3, A-4; add-on F-11 FT-91, FT-94;
CLAUDE.md §9.2 item 135, owner 2026-12-02): due 15 days after the client's fiscal quarter that ends on or after the
latest delivery, in the person's time zone; nudges on days 7 and 14, lapsed at 45. Code only; nothing sends email."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from pg.rediagnosis import schedule as s

UTC = timezone.utc


def test_due_fifteen_days_after_the_quarter_closes_with_nudges_and_lapse():
    d = s.plan_dates(datetime(2026, 8, 20, 9, 0, tzinfo=UTC), "Asia/Kolkata")      # calendar quarter ends 30 Sep
    assert d.due == date(2026, 10, 15)
    assert d.nudges == (date(2026, 10, 22), date(2026, 10, 29))
    assert d.lapse == date(2026, 11, 29)


@pytest.mark.parametrize("delivered,fy_start,due", [
    (date(2026, 8, 20), 4, date(2026, 10, 15)),      # India, Apr-Mar: Q2 ends 30 Sep
    (date(2026, 8, 20), 7, date(2026, 10, 15)),      # Jul-Jun: Q1 ends 30 Sep
    (date(2026, 8, 20), 2, date(2026, 11, 15)),      # Feb-Jan: Q3 ends 31 Oct
    (date(2026, 9, 30), 1, date(2026, 10, 15)),      # delivered on the last day: that quarter
    (date(2026, 10, 1), 1, date(2027, 1, 15)),       # the day after: the next quarter
    (date(2027, 2, 3), 4, date(2027, 4, 15)),        # India Q4 ends 31 Mar
])
def test_the_quarter_is_the_clients_own_fiscal_quarter(delivered, fy_start, due):
    at = datetime(delivered.year, delivered.month, delivered.day, 6, 0, tzinfo=UTC)
    assert s.plan_dates(at, "UTC", fy_start_month=fy_start).due == due


def test_the_period_and_the_days_are_settings():
    at = datetime(2026, 8, 20, 6, 0, tzinfo=UTC)
    assert s.plan_dates(at, "UTC", s.Settings(rediag_close_days=0)).due == date(2026, 9, 30)
    assert s.plan_dates(at, "UTC", s.Settings(rediag_months=6, rediag_close_days=30), fy_start_month=4).due \
        == date(2026, 10, 30)                                                    # half year Apr-Sep
    with pytest.raises(ValueError):
        s.Settings(rediag_close_days=90)


def test_the_date_is_the_persons_local_date():   # FT-91: delivered 31 Dec late evening UTC
    at = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)
    assert s.plan_dates(at, "Asia/Kolkata").due == date(2027, 4, 15)      # 1 Jan in India: the quarter to 31 Mar
    assert s.plan_dates(at, "America/New_York").due == date(2027, 1, 15)  # still 31 Dec in New York


def test_month_end_falls_back_to_the_last_day():
    assert s.add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert s.add_months(date(2027, 11, 30), 3) == date(2028, 2, 29)


def test_repeating_counts_only_the_latest_delivery():
    d = s.plan_dates([datetime(2026, 2, 1, tzinfo=UTC), datetime(2026, 5, 10, tzinfo=UTC)], "UTC")
    assert d.due == date(2026, 7, 15)


@pytest.mark.parametrize("today,files,state,nudge", [
    (date(2026, 10, 14), False, "scheduled", None),
    (date(2026, 10, 15), False, "due", None),
    (date(2026, 10, 22), False, "due", 1),
    (date(2026, 10, 29), False, "due", 2),
    (date(2026, 11, 28), False, "due", None),
    (date(2026, 11, 29), False, "lapsed", None),     # FT-94
    (date(2026, 11, 29), True, "running", None),
])
def test_state_on_each_day(today, files, state, nudge):
    d = s.plan_dates(datetime(2026, 8, 20, 9, 0, tzinfo=UTC), "UTC")
    assert s.state_on(today, d, files) == (state, nudge)


def test_bad_settings_and_naive_times_are_refused():
    with pytest.raises(ValueError):
        s.Settings(rediag_lapse_days=10)
    with pytest.raises(ValueError):
        s.plan_dates(datetime(2026, 8, 20), "UTC")
    with pytest.raises(ValueError):
        s.plan_dates([], "UTC")


def test_the_module_cannot_send_email():   # W11, FT-93
    src = (s.__file__ and open(s.__file__, encoding="utf-8").read())
    assert "smtplib" not in src and "send_mail" not in src


def test_a_first_quarter_window_keeps_an_overlap_with_last_quarter():
    # H-3 needs an overlap: in Q1 the year to date is the new quarter alone, so the window starts one quarter earlier
    from pg.core.periods import Calendar
    from pg.rediagnosis import plans as P

    india = Calendar("IN", 4)
    assert P.records_window(india, date(2026, 7, 20)) == {"quarter": "FY26-27Q1", "from": "2026-01-01",
                                                          "to": "2026-06-30", "first_quarter": "yes"}
    assert P.records_window(india, date(2026, 10, 20)) == {"quarter": "FY26-27Q2", "from": "2026-04-01",
                                                           "to": "2026-09-30"}
    us = Calendar("US", 1)
    assert P.records_window(us, date(2026, 4, 10))["from"] == "2025-10-01"
    body = P.email_draft("Quarter Traders (synthetic)", P.records_window(india, date(2026, 7, 20)), [])["body"]
    assert "also covers the last quarter of the year before" in body
