"""A date format with no day ("Mon YYYY", J-2026-844864's quarterly P&L "Period End" column: "Mar 2023").

The recipe schema allows the pattern; reading it used to fail on the missing day. A month names a day only where the
field says which: a period end is the month's last day, a period start its first. Anywhere else it is flagged (N5).
"""

from datetime import date

from pg.core.date_reading import read_with_format


def test_a_period_end_printed_as_a_month_is_the_months_last_day():
    assert read_with_format("Mar 2023", "Mon YYYY", month_end=True) == (date(2023, 3, 31), None)
    assert read_with_format("Feb 2024", "Mon YYYY", month_end=True) == (date(2024, 2, 29), None)    # leap year
    assert read_with_format("12/2025", "MM/YYYY", month_end=True) == (date(2025, 12, 31), None)


def test_a_period_start_printed_as_a_month_is_the_months_first_day():
    assert read_with_format("Jan 2023", "Mon YYYY", month_end=False) == (date(2023, 1, 1), None)


def test_a_month_without_saying_which_day_is_flagged_never_guessed():
    assert read_with_format("Mar 2023", "Mon YYYY") == (None, "date_impossible")
    assert read_with_format("Abc 2023", "Mon YYYY", month_end=True) == (None, "date_impossible")
    assert read_with_format("13/2023", "MM/YYYY", month_end=True) == (None, "date_impossible")


def test_formats_with_a_day_read_as_before():
    assert read_with_format("31-Mar-2023", "DD-Mon-YYYY") == (date(2023, 3, 31), None)
    assert read_with_format("31-Mar-2023", "DD-Mon-YYYY", month_end=False) == (date(2023, 3, 31), None)
