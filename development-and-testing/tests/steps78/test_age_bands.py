"""Contract v34, choice A4b (owner 2026-11-14): a printed ageing bucket maps to a band of `receivable_age_bands` only
when its day range is printed exactly; anything else stays unmapped ("") and is never guessed. Shared code, read once,
so neither engine parses a bucket label."""

import pytest

from pg.compute.age_bands import band

EDGES = [30, 60, 90]


@pytest.mark.parametrize("label, expected", [
    ("0-30", "0-30"), ("0 - 30 days", "0-30"), ("31-60", "31-60"), ("31 – 60 Days", "31-60"), ("61-90", "61-90"),
    ("Over 90", "over-90"), ("over 90 days", "over-90"), ("> 90", "over-90"), ("90+", "over-90"),
    ("More than 90 days", "over-90")])
def test_a_bucket_printing_a_bands_exact_range_maps_to_it(label, expected):
    assert band(label, EDGES) == expected


@pytest.mark.parametrize("label", ["Current", "Not due", "1-30", "30-60", "91-120", "Over 120", "0-45", "", None, "Total"])
def test_any_other_bucket_stays_unmapped(label):
    assert band(label, EDGES) == ""


def test_bands_follow_the_setting():
    assert band("0-45", [45, 90]) == "0-45" and band("46-90", [45, 90]) == "46-90" and band("over 90", [45, 90]) == "over-90"


def test_read_maps_every_printed_bucket_of_each_ageing_file():
    from pg.compute.age_bands import read
    got = read({"F9": ["0-30", "Over 90", "0-30", "Current"]}, EDGES)
    assert got == {"F9": {"0-30": "0-30", "Current": "", "Over 90": "over-90"}}
