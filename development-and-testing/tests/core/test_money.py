"""pg.core.money.parse_money: the one money parser (CLAUDE.md N3, §3.3; 04 §5.2 money grammar). Synthetic values."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pg.core.money import Money, MoneyParseError, parse_money


@pytest.mark.parametrize("printed, kwargs, value", [
    ("45,049.00", {}, "45049.00"),
    ("(1,234.00)", {}, "-1234.00"),
    ("1,234.56-", {}, "-1234.56"),
    ("−500.00", {}, "-500.00"),
    ("$3,078,720", {}, "3078720"),
    ("₹30,78,720.00", {"grouping": "2-2-3"}, "3078720.00"),
    ("12,34,567.00", {"grouping": "2-2-3"}, "1234567.00"),
    ("45,049.00 Dr", {}, "45049.00"),
    ("45,049.00 Cr", {}, "-45049.00"),
    ("1.234,50", {"decimal": ","}, "1234.50"),
    ("167.9", {"scale_factor": "lakhs"}, "16790000.0"),
])
def test_exact_amounts(printed, kwargs, value) -> None:
    m = parse_money(printed, currency="INR" if "₹" in printed else "USD", **kwargs)
    assert m.value == Decimal(value) and m.printed == printed


@pytest.mark.parametrize("printed, kwargs", [
    ("1,2.00", {}),                       # invalid grouping
    ("5015,45,049.00", {}),               # a voucher number glued to an amount
    ("12,345,678.00", {"grouping": "2-2-3"}),   # Western grouping where the client prints Indian
    ("hello", {}),
    ("-", {}),
])
def test_never_guesses(printed, kwargs) -> None:
    with pytest.raises(MoneyParseError):
        parse_money(printed, currency="USD", **kwargs)


def test_money_holds_no_float() -> None:
    with pytest.raises(TypeError):
        Money(1.5, "1.50", "units", "USD")  # noqa: rule-check guard
    assert parse_money("1.50", currency="USD").to_json() == {"value": "1.50", "printed": "1.50",
                                                             "scale_factor": "units", "currency": "USD"}
