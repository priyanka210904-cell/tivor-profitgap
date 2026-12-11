"""D153: steps 2, 9 and 10 use the one numeral scan of 04 §14.3, not a list of their own.

The Diagnose stream had its own scan (`pg.diagnose.placeholders.numeral_scan`) with its own exceptions: "paid twice"
and "billed twice" passed there but are refused by §14.3 (`pg.render.numeral_scan`), so a step-9 question or a step-10
finding could carry a number word that step 12 refuses. The Diagnose scan now returns exactly what §14.3 returns (plus
its one extra refusal, a broken placeholder, which §14.3 leaves to the placeholder check). Synthetic text only.
"""

from __future__ import annotations

import pytest

from pg.diagnose import placeholders
from pg.render.numeral_scan import scan, tokens

TEXTS = (
    "Rent was {{m:category_out[rent]@FY2023}} in the last full year.",
    "The same invoice was paid twice.",
    "The customer was billed twice for one delivery.",
    "Sales doubled in {{m:revenue_invoiced@FY2023}}.",
    "One of the suppliers is late; someone should call them.",
    "Payments run quarter by quarter.",
    "Cash fell in the first quarter of {{m:revenue_invoiced@FY2023}}.",
    "Cash fell in the first quarter.",
    "Section 3 and Q2 of FY2023 show it.",
    "There is one more payday before the end of the month.",
    "A third of the money goes to rent.",
    "Margins fell by 12% after the price change.",
    "Supplier {{p:pk1}} was paid {{m:category_out[rent]@FY2023}}.",
)


@pytest.mark.parametrize("text", TEXTS)
def test_the_diagnose_scan_returns_what_the_14_3_scan_returns(text):
    assert placeholders.numeral_scan(text) == tokens(scan(text))


@pytest.mark.parametrize("text", ("The same invoice was paid twice.", "The customer was billed twice."))
def test_paid_twice_and_billed_twice_are_refused_as_in_step_12(text):
    assert placeholders.numeral_scan(text) == ["twice"]


def test_a_broken_placeholder_is_still_refused():
    assert "broken placeholder" in placeholders.numeral_scan("Rent was {{m:category_out[rent]@FY2023} last year.")


def test_the_diagnose_stream_has_no_list_of_its_own():
    for name in ("NUMBER_WORDS", "EXCEPTIONS", "_FRACTION", "_NW"):
        assert not hasattr(placeholders, name), name
