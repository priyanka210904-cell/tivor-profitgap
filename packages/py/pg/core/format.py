"""The one number formatter (04-PIPELINE.md §14.5). Every number a person sees comes from here.

    fmt(Decimal("3078720"), "money", currency="INR")        -> '₹30,78,720'
    fmt(Decimal("3078720"), "money_short", currency="USD")  -> '$3.08M'

Rounds half-up at display time only; negatives use the true minus sign before the symbol (−₹12.5 L).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

from pg.core.registry import load_yaml

MINUS = "−"
SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "AED": "AED ", "SGD": "S$", "AUD": "A$",
           "CAD": "C$"}   # every figure is shown in its own currency, never the job's


@lru_cache(maxsize=1)
def short_bounds() -> tuple[Decimal, Decimal]:
    """(short_crore_from, short_million_from): where money_short switches unit, from registry/format.yaml (04 §14.5)."""
    reg = load_yaml("format.yaml")
    return Decimal(reg["short_crore_from"]), Decimal(reg["short_million_from"])


def _round(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _group(int_digits: str, indian: bool) -> str:
    """Add thousands separators: Western 1,234,567 or Indian 12,34,567."""
    if not indian or len(int_digits) <= 3:
        out = ""
        while len(int_digits) > 3:
            out = "," + int_digits[-3:] + out
            int_digits = int_digits[:-3]
        return int_digits + out
    head, tail = int_digits[:-3], int_digits[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def _number(value: Decimal, places: int, indian: bool) -> tuple[bool, str]:
    """Return (is_negative, grouped absolute number with `places` decimals)."""
    rounded = _round(value, places)
    negative = rounded < 0
    text = f"{abs(rounded):f}"
    int_part, _, frac = text.partition(".")
    grouped = _group(int_part, indian)
    return negative, grouped + ("." + frac if places > 0 else "")


def _money(value: Decimal, currency: str, places: int, divisor: Decimal = Decimal(1), suffix: str = "") -> str:
    if currency not in SYMBOLS:
        raise ValueError(f"unknown currency {currency!r}")
    negative, num = _number(value / divisor, places, indian=(currency == "INR"))
    return f"{MINUS if negative else ''}{SYMBOLS[currency]}{num}{suffix}"


def fmt(value: Decimal | str, fmt_id: str, *, currency: str | None = None,
        precision: int = 1, sign: bool = False) -> str:
    """Format a number for display.

    fmt_id: money, money_full, money_lakh, money_cr, money_k, money_m, money_short,
            pct, points, count, days, ratio.
    currency: a key of SYMBOLS (needed for money formats; INR picks Indian grouping and lakh / crore).
    precision, sign: used by `pct` (precision 0 or 1) and `points` (precision 0, 1 or 2; always signed).
    `points` (04 §14.5, 15 §5.13): a change between two percentages, stored as a fraction difference
    (0.35 − 0.40 = −0.05) and shown in percentage points: "−5.0 pts".
    """
    v = Decimal(value) if isinstance(value, str) else value
    if not isinstance(v, Decimal):
        raise TypeError("fmt() takes a Decimal or a decimal string, never a float")

    if fmt_id == "money":
        return _money(v, _need(currency), 0)
    if fmt_id == "money_full":
        return _money(v, _need(currency), 2)
    if fmt_id == "money_lakh":
        return _money(v, _need_inr(currency), 1, Decimal("100000"), " L")
    if fmt_id == "money_cr":
        return _money(v, _need_inr(currency), 2, Decimal("10000000"), " Cr")
    if fmt_id == "money_k":
        return _money(v, _need_usd(currency), 1, Decimal("1000"), "K")
    if fmt_id == "money_m":
        return _money(v, _need_usd(currency), 2, Decimal("1000000"), "M")
    if fmt_id == "money_short":
        cur = _need(currency)
        crore_from, million_from = short_bounds()
        if cur == "INR":
            short_id = "money_lakh" if abs(v) < crore_from else "money_cr"
        else:
            short_id = "money_k" if abs(v) < million_from else "money_m"
        # a non-zero amount whose short form rounds to nothing ("₹0.0 L") prints in full instead, so the same
        # figure never reads as zero in one place and as rupees in another (J-2026-41D95A 2026-12-05; PROGRESS D170)
        if v != 0 and _round(v / (Decimal("100000") if short_id == "money_lakh" else Decimal("1000")
                                  if short_id == "money_k" else Decimal("1")), 1) == 0:
            return fmt(v, "money", currency=cur)
        return fmt(v, short_id, currency=cur)
    if fmt_id == "pct":
        if precision not in (0, 1):
            raise ValueError("pct precision must be 0 or 1")
        negative, num = _number(v * 100, precision, indian=False)
        is_zero = _round(v * 100, precision) == 0
        prefix = MINUS if negative else ("+" if sign and not is_zero else "")
        return f"{prefix}{num}%"
    if fmt_id == "points":
        if precision not in (0, 1, 2):
            raise ValueError("points precision must be 0, 1 or 2")
        negative, num = _number(v * 100, precision, indian=False)
        is_zero = _round(v * 100, precision) == 0
        prefix = MINUS if negative else ("" if is_zero else "+")
        return f"{prefix}{num} pts"
    if fmt_id == "count":
        negative, num = _number(v, 0, indian=(currency == "INR"))
        return f"{MINUS if negative else ''}{num}"
    if fmt_id == "days":
        n = _round(v, 0)
        word = "day" if abs(n) == 1 else "days"
        return f"{MINUS if n < 0 else ''}{abs(n)} {word}"
    if fmt_id == "ratio":
        negative, num = _number(v, 2, indian=False)
        return f"{MINUS if negative else ''}{num}×"
    raise ValueError(f"unknown format id {fmt_id!r}")


def _need(currency: str | None) -> str:
    if currency not in SYMBOLS:
        raise ValueError(f"a money format needs a known currency ({', '.join(SYMBOLS)}), got {currency!r}")
    return currency


def _need_inr(currency: str | None) -> str:
    if currency != "INR":
        raise ValueError("lakh and crore formats are for INR only")
    return currency


def _need_usd(currency: str | None) -> str:
    if currency not in SYMBOLS or currency == "INR":
        raise ValueError("thousand and million formats are for currencies other than INR")
    return currency
