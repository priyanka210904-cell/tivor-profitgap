"""Contract v30 (§2 `inputs.pl_months`): the month each printed period column of a P&L names, read once by shared
code so neither engine parses a label (04 §6.3: `controls.periods[]` labels the record's `period[]`).

A label names one month only in the form "<month> <yyyy>": an English month name or its three-letter abbreviation
(any case, an optional "." after it), one space or "-", then a four-digit year; spaces around the label are ignored.
The column's date is the last day of that month ("Jan 2023" -> 2023-01-31). Every other label (a quarter, a year,
"Total", a two-digit year, a numeric month) names no single month. A file is by month only when every label names one
month and no month repeats; otherwise its value is None and it builds no rows (proposal 2026-10-28: never split or
guessed).
"""

from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any

_NAMES = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_NAMES.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})


def month_end(label: Any) -> date | None:
    if not isinstance(label, str):
        return None
    m = re.fullmatch(r"([A-Za-z]+)(\.?)([ -])(\d{4})", label.strip(" "))
    if not m or m.group(1).lower() not in _NAMES:
        return None
    if m.group(2) and m.group(1).lower() not in {a.lower() for a in calendar.month_abbr if a}:
        return None   # "." only after a three-letter abbreviation
    year, month = int(m.group(4)), _NAMES[m.group(1).lower()]
    return date(year, month, calendar.monthrange(year, month)[1])


def months(controls: dict | None) -> list[str] | None:
    """The ISO month-end of each period column, in column order, or None when the file is not by month."""
    labels = (controls or {}).get("periods")
    if not isinstance(labels, list) or not labels:
        return None
    ends = [month_end(x) for x in labels]
    if any(d is None for d in ends) or len(set(ends)) != len(ends):
        return None
    return [d.isoformat() for d in ends]


def read(manifest: dict) -> dict[str, list[str] | None]:
    """{file_id: months(controls)} for every `profit_and_loss` file of the manifest."""
    return {f["file_id"]: months(f.get("controls")) for f in manifest["files"] if f["doc_type"] == "profit_and_loss"}
