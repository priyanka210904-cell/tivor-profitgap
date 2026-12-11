"""The one decimal context for money maths (02-ARCHITECTURE.md §11.1; CLAUDE.md N3).

Import this module before doing any money arithmetic. Mixing a float with a Decimal raises
(`FloatOperation` trap), so a float can never slip into a money path unnoticed.

    from pg.core.decimal_ctx import D, fixed
    fixed(D("12.5"), 6)  -> "12.500000"
"""

from __future__ import annotations

import decimal
from decimal import ROUND_HALF_EVEN, Decimal

CTX = decimal.Context(
    prec=38,
    rounding=ROUND_HALF_EVEN,
    traps=[decimal.InvalidOperation, decimal.DivisionByZero, decimal.Overflow, decimal.FloatOperation],
)
decimal.setcontext(CTX)
decimal.DefaultContext = CTX

# Readers' contexts (moved here from pg.parsers on harshan, 2026-10-21: rules check PG002, one module owns contexts).
# EXCEL_15: a spreadsheet value with more than 15 significant digits is binary-float noise; Excel shows 15 digits,
# rounded half up (pg.standins.csv_exact, "float_noise_rounded").
EXCEL_15 = decimal.Context(prec=15, rounding=decimal.ROUND_HALF_UP)


def wide_context():
    """The money context with 50 digits of precision, for reading spreadsheet XML exactly (pg.standins.xlsx_exact)."""
    return decimal.localcontext(prec=50)


MONEY_SCALE = 6   # money: numeric(38,6) / decimal128(38,6) / DECIMAL(38,6)
RATIO_SCALE = 10  # ratios and percentages: scale 10, ROUND_HALF_EVEN (CLAUDE.md §9.2 item 2)


def D(text: str) -> Decimal:
    """Make a Decimal from a decimal string. Refuses floats and ints so money always starts as text."""
    if not isinstance(text, str):
        raise TypeError(f"D() takes a decimal string, got {type(text).__name__}")
    return Decimal(text)


def fixed(value: Decimal, places: int) -> str:
    """Write a Decimal with exactly `places` decimals, ROUND_HALF_EVEN, never "-0.000…"."""
    if not isinstance(value, Decimal):
        raise TypeError("fixed() takes a Decimal")
    q = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)
    if q == 0:
        q = abs(q)
    return f"{q:f}"
