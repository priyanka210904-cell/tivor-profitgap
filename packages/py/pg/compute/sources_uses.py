"""The sources-and-uses table (04 §10.2 `sources_uses`; 04 §19.2a rows `{side, group, amount}`; item 7.6).

Built by shared code from what both engines agreed on, never by an engine: per fiscal year and all years, the sources
are the opening bank balance and the money in per label category; the uses are the money out per label category and
the closing bank balance (owner's answers of 2026-10-23: groups are label categories, every bank row included, own
transfers too). Opening + sources = uses + closing must hold exactly; a difference is shown, never plugged (N6).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pg.core.decimal_ctx import D

OPENING, CLOSING = "opening_cash", "closing_cash"


def build(payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Period id -> rows `{side: source|use, group, amount}` (amount: the agreed string, or None when not measurable).
    Sources: opening cash, then each money-in category; uses: each money-out category, then closing cash; categories
    in key order."""
    metrics = {(m["id"], m["period"]): m["value"] for m in payload["metrics"]}
    ins, outs = payload["tables"]["bank_in_by_category"], payload["tables"]["bank_out_by_category"]
    out = {}
    for p in sorted(ins):
        rows = [{"side": "source", "group": OPENING, "amount": metrics.get((OPENING, p))}]
        rows += [{"side": "source", "group": r["key"], "amount": r["amount"]} for r in sorted(ins[p], key=lambda r: r["key"])]
        rows += [{"side": "use", "group": r["key"], "amount": r["amount"]} for r in sorted(outs[p], key=lambda r: r["key"])]
        rows.append({"side": "use", "group": CLOSING, "amount": metrics.get((CLOSING, p))})
        out[p] = rows
    return out


def difference(rows: list[dict[str, Any]]) -> Decimal | None:
    """Opening + sources − uses − closing, exactly; None when any amount is not measurable. 0 means the table ties."""
    if any(r["amount"] is None for r in rows):
        return None
    return sum((D(r["amount"]) if r["side"] == "source" else -D(r["amount"]) for r in rows), Decimal(0))
