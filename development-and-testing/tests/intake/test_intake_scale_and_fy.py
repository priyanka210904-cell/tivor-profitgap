"""Step 1 reads a scale note with a currency sign before the unit, and fiscal-year column headers (04 step 1: "period
from headers and dates ... scale notes"). Found 2026-11-13 on a public company's statements workbook ("Amounts in ₹
lakh"; columns "FY 2022-23 ... FY 2024-25"): code read plain units and no period."""

import pytest

from pg.intake.identify import find_period, find_units


@pytest.mark.parametrize("text, unit", [
    ("Amounts in ₹ lakh", "lakhs"), ("(Rs. in Crores)", "crores"), ("₹ in lakhs", "lakhs"),
    ("All figures in lakhs", "lakhs"), ("Amounts in INR crore", "crores"), ("in millions", "millions")])
def test_a_scale_note_is_read_with_a_currency_sign_before_the_unit(text, unit):
    assert find_units(text)[0] == unit


def test_a_lakh_inside_a_word_is_not_a_scale_note():
    assert find_units("Pallakh Traders paid in full")[0] == "units"


def test_indian_fiscal_years_in_column_headers_give_the_period():
    lines = [(0, 1, "Standalone Balance Sheet FY 2022-23 FY 2023-24 FY 2024-25")]
    assert find_period(lines, "DMY", fy_start_month=4) == ("2022-04-01", "2025-03-31", "fiscal_years_in_columns")


def test_us_fiscal_years_name_the_year_they_end():
    lines = [(0, 1, "Income statement FY2023 FY2024 FY2025")]
    assert find_period(lines, "MDY", fy_start_month=7) == ("2022-07-01", "2025-06-30", "fiscal_years_in_columns")


def test_without_the_clients_fiscal_year_start_the_labels_prove_nothing():
    lines = [(0, 1, "Standalone Balance Sheet FY 2022-23 FY 2023-24 FY 2024-25")]
    assert find_period(lines, "DMY") == (None, None, "none")


def test_a_label_spanning_two_years_with_a_january_year_start_is_not_trusted():
    lines = [(0, 1, "Balance Sheet FY 2022-23 FY 2023-24")]
    assert find_period(lines, "DMY", fy_start_month=1) == (None, None, "none")
