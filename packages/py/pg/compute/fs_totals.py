"""Contract v36 (§2.3; owner 2026-11-14, B1): the audited statements' printed totals per period, read once by shared
code from each `financial_statements` file's frozen controls, so neither engine reads a control.

04 §6.3 keeps a statement's totals per period: control `<name>` = `{<period's last day, ISO>: <exact decimal string>}`
(the recipe stores each total under its column's `period_end`; `pg.recipes.grammar.recipe_guide`). Only the money
totals of `pg.compute.registry.PRINTED_TOTALS` are read. A file whose rows all say `feeds = no` is not used (v6). A
total printed as one value with no period, an entry whose key is not an ISO date, an empty value and a value with more
than 6 decimal places are left out
(never guessed): the figure that needs it is then not measurable (`source_missing`).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pg.compute.registry import PRINTED_TOTALS


def _iso(key: Any) -> str | None:
    try:
        return date.fromisoformat(key).isoformat() if isinstance(key, str) and len(key) == 10 else None
    except ValueError:
        return None


def _exact(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        d = Decimal(value.strip())
    except InvalidOperation:
        return None
    # money is exact at scale 6 (N3, §6): a value printed with more places cannot be held, so it is left out
    return value.strip() if d.is_finite() and d.as_tuple().exponent >= -6 else None


def read(manifest: dict, feeding: set[str]) -> dict[str, dict[str, dict[str, str]]]:
    """{total name: {period's last day: {file_id: exact value as printed}}} over the statement files in `feeding`."""
    out: dict[str, dict[str, dict[str, str]]] = {}
    for f in sorted(manifest["files"], key=lambda f: f["file_id"]):
        if f["doc_type"] != "financial_statements" or f["file_id"] not in feeding:
            continue
        for name, per_period in sorted((f.get("controls") or {}).items()):
            if name not in PRINTED_TOTALS or not isinstance(per_period, dict):
                continue
            for key, value in sorted(per_period.items()):
                day, exact = _iso(key), _exact(value)
                if day and exact is not None:
                    out.setdefault(name, {}).setdefault(day, {})[f["file_id"]] = exact
    return out
