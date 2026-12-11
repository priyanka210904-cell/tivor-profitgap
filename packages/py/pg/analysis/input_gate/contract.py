"""The locked financial model (EFM) contract the analysis input gate checks against. Pure functions only.

Sources: build/04-PIPELINE.md §10.3 (the model file), §7.3 (figure status and V / D / A), §10.2 (metric
types and scales), §10.4 rule 2 (canonical JSON, money at scale 6, ratios at scale 10); CLAUDE.md §9.3
(period ids) and N3 (no floats). Where the spec leaves a point open, it is decided once, here, and listed
in build/PROGRESS.md (S-1 fingerprint, S-2 required keys, S-3 provenance files, S-6 job id).
"""

from __future__ import annotations

import calendar
import hashlib
import json
import posixpath
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from pg.audit import canonical_json

# --- the model file (04 §10.3) ------------------------------------------------------------------------

# S-2: §10.3 does not mark keys required or optional. Required = what the gate needs to identify the version
# and read every figure with its period and proof; optional = sections that may be empty in a valid model.
REQUIRED_FIELDS: dict[str, type] = {
    "efm_version": int, "efm_sha256": str, "job_id": str, "built_from": dict,
    "currency": str, "periods": list, "metrics": list, "xtests": list,
}
OPTIONAL_FIELDS: dict[str, type] = {
    "tables": dict, "findings": list, "levers": list, "scenarios": list, "targets": list,
    "caveats": list, "facts_cited": list, "gate_deltas": list,
    "required_metrics": list,       # S09: figure ids the builder requires for every period (Task 1, 2026-10-22)
}
BUILT_FROM_FIELDS = ("fact_store", "fact_file", "registry", "industry_config", "code_sha")
METRIC_FIELDS = ("id", "period", "value", "type", "status", "tag", "provenance", "depends_on")
PROVENANCE_FIELDS = ("query_id", "record_count", "locators_ref")

# 04 §7.3: status -> tag. not_measurable shows "—" (no tag): stored as null.
STATUS_TAG: dict[str, str | None] = {
    "verified": "V", "single_source": "V", "repaired": "V",
    "derived": "D",
    "unproven": "A", "assumption": "A", "projection": "A",
    "not_measurable": None,
}
PROVEN_STATUSES = frozenset({"verified", "single_source", "repaired"})     # tag V: read from the frozen records

# 04 §10.2: metric types and stored scale (money 6; ratio and pct 10; count 0). per_unit has no scale in the
# spec, so only "a plain decimal string" is checked; a table metric's value is a structure, not a number.
# days: the owner-approved type of the engine contract v13 (packages/py/pg/compute/CONTRACT.md: scale 10;
# display format `days`, 04 §14.5); added for step 8's model on 2026-10-28 (owner).
# quantity: the owner-approved type of the engine contract v25 (CONTRACT.md §6: scale 6; `material_quantity`,
# `units_sold`; owner, 2026-10-24).
METRIC_TYPES = frozenset({"money", "ratio", "pct", "count", "per_unit", "table", "days", "quantity"})
VALUE_SCALE = {"money": 6, "ratio": 10, "pct": 10, "count": 0, "days": 10, "quantity": 6}
_DECIMAL = re.compile(r"^-?(0|[1-9][0-9]*)(\.([0-9]+))?$")

DEPENDENCY_PREFIXES = ("file:", "fact:")      # 04 §10.3 example: "file:F3", "fact:F-0042"; else a metric id


class ModelFileError(ValueError):
    """The stored bytes are not a readable model file. `reason_code` is stable for the gate's results."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.reason_code = reason_code


def _no_float(text: str) -> Any:
    raise ModelFileError("FLOAT_IN_FILE", f"The value {text} is a JSON number with a decimal point. "
                                          "Money and ratios must be decimal strings (rule N3).")


def _no_constant(text: str) -> Any:
    raise ModelFileError("FLOAT_IN_FILE", f"The value {text} is not allowed in a model file (rule N3).")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise ModelFileError("DUPLICATE_KEY", f"The key {key!r} appears twice in one object.")
        seen[key] = value
    return seen


def parse_strict(raw: bytes) -> Any:
    """Parse JSON that must hold no floats, NaN or duplicate keys. Raises ModelFileError."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ModelFileError("NOT_UTF8", "The file is not UTF-8 text.") from exc
    try:
        return json.loads(text, parse_float=_no_float, parse_constant=_no_constant,
                          object_pairs_hook=_no_duplicate_keys)
    except json.JSONDecodeError as exc:
        raise ModelFileError("INVALID_JSON", f"The file is not valid JSON (line {exc.lineno}).") from exc


def canonical_bytes(doc: dict[str, Any]) -> bytes:
    """Canonical JSON (sorted keys, no spaces, UTF-8): the one form the model file is stored in (04 §10.4)."""
    return canonical_json(doc)


def model_sha256(doc: dict[str, Any]) -> str:
    """S-1: the model fingerprint = SHA-256 of the canonical JSON of the file without its own `efm_sha256`
    key (the file cannot contain a hash of itself). Hex, lower case. Step 8 (Dev 1) must write the same."""
    body = {k: v for k, v in doc.items() if k != "efm_sha256"}
    return hashlib.sha256(canonical_json(body)).hexdigest()


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def value_problem(metric_type: str, status: str, value: Any) -> str | None:
    """None when `value` is stored the way §10.4 rule 2 says, else a plain reason. Compared as text only."""
    if status == "not_measurable":
        return None if value is None else "a not-measurable figure must have no value"
    if value is None:
        return "the value is missing"
    if metric_type == "table":
        return None if isinstance(value, (dict, list)) else "a table figure must hold a table"
    if not isinstance(value, str):
        return "the value must be a decimal string"
    match = _DECIMAL.match(value)
    if not match:
        return "the value is not a plain decimal string"
    scale = VALUE_SCALE.get(metric_type)
    if scale is None:
        return None
    places = len(match.group(3) or "")
    if places != scale:
        return f"a {metric_type} value must have exactly {scale} decimal places"
    return None


def provenance_key(model_key: str, locators_ref: str) -> str | None:
    """S-3: a metric's `locators_ref` is a path relative to the folder of the model file. Returns the full
    storage key, or None when the path would leave that folder."""
    folder = posixpath.dirname(model_key)
    if not locators_ref or locators_ref.startswith("/") or "\\" in locators_ref or ".." in locators_ref.split("/"):
        return None
    key = posixpath.normpath(posixpath.join(folder, locators_ref))
    if not key.startswith(folder + "/" if folder else ""):
        return None
    return key


def fact_store_ref(version: int, merkle_root: bytes) -> str:
    """How the model file names its fact store (04 §10.3 `built_from.fact_store`: "fs-1:<merkle>")."""
    return f"fs-{version}:{merkle_root.hex()}"


# --- period ids (CLAUDE.md §9.3) -----------------------------------------------------------------------

@dataclass(frozen=True)
class Period:
    kind: str                 # "year" | "quarter" | "month" | "all"
    start: date | None        # first day covered (None for "all")
    end: date | None          # last day covered
    year_id: str | None       # the fiscal-year id this period belongs to


_YEAR_TWO = re.compile(r"^FY([0-9]{2})-([0-9]{2})(?:Q([1-4]))?$")
_YEAR_FOUR = re.compile(r"^FY([0-9]{4})(?:Q([1-4]))?$")
_MONTH = re.compile(r"^M([0-9]{4})-(0[1-9]|1[0-2])$")


def uses_two_digit_years(country: str, fy_start_month: int) -> bool:
    """§9.3: Indian clients (April–March, or any start other than January) use FY24-25; US and calendar
    clients use FY2025, the fiscal year ENDING in that year."""
    return country == "IN" and fy_start_month != 1


def _add_months(d: date, months: int) -> date:
    total = d.year * 12 + (d.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def _week_calendar(fy_start_month: int, fy_week_end: str | None):
    """A 52/53-week client's calendar in pg.core.periods (the one definition of the rule; owner 2026-11-26)."""
    if not fy_week_end:
        return None
    from pg.core.periods import Calendar
    return Calendar("US", fy_start_month, fy_week_end)   # the country changes ids only, never dates


def fiscal_start_year(d: date, fy_start_month: int, fy_week_end: str | None = None) -> int:
    if (cal := _week_calendar(fy_start_month, fy_week_end)) is not None:
        from pg.core.periods import fy_start_year
        return fy_start_year(cal, d)
    return d.year if d.month >= fy_start_month else d.year - 1


def fiscal_year_id(start_year: int, *, country: str, fy_start_month: int, fy_week_end: str | None = None) -> str:
    """The id of the fiscal year starting in start_year. A 52/53-week year (fy_week_end) keeps the same ids."""
    if uses_two_digit_years(country, fy_start_month):
        return f"FY{start_year % 100:02d}-{(start_year + 1) % 100:02d}"
    return f"FY{start_year if fy_start_month == 1 else start_year + 1}"


def fiscal_year_bounds(start_year: int, fy_start_month: int, fy_week_end: str | None = None) -> tuple[date, date]:
    if (cal := _week_calendar(fy_start_month, fy_week_end)) is not None:
        from pg.core.periods import year_bounds
        return year_bounds(cal, start_year)
    first = date(start_year, fy_start_month, 1)
    return first, _add_months(first, 12) - timedelta(days=1)


def fiscal_years_between(first: date, last: date, *, country: str, fy_start_month: int,
                         fy_week_end: str | None = None) -> list[str]:
    """Every fiscal-year id that the dates first..last touch, oldest first."""
    years = range(fiscal_start_year(first, fy_start_month, fy_week_end),
                  fiscal_start_year(last, fy_start_month, fy_week_end) + 1)
    return [fiscal_year_id(y, country=country, fy_start_month=fy_start_month) for y in years]


def _century(two_digits: int) -> int:
    return 1900 + two_digits if two_digits >= 50 else 2000 + two_digits     # A-06: dates from 1950


def parse_period(period_id: Any, *, country: str, fy_start_month: int, fy_week_end: str | None = None) -> Period | None:
    """The period an id names, or None if the id is not valid for this client. Refused (None): week ids
    (Tivor Live only), LATESTQ (must be resolved before the model is built), the other client form."""
    if not isinstance(period_id, str):
        return None
    if period_id == "ALL":
        return Period("all", None, None, None)
    two = uses_two_digit_years(country, fy_start_month)
    month = _MONTH.match(period_id)
    if month:
        first = date(int(month.group(1)), int(month.group(2)), 1)
        last = date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])
        start_year = fiscal_start_year(first, fy_start_month, fy_week_end)
        return Period("month", first, last,
                      fiscal_year_id(start_year, country=country, fy_start_month=fy_start_month))
    year_two, year_four = _YEAR_TWO.match(period_id), _YEAR_FOUR.match(period_id)
    if two and year_two:
        start_two, end_two = int(year_two.group(1)), int(year_two.group(2))
        if end_two != (start_two + 1) % 100:
            return None
        start_year, quarter = _century(start_two), year_two.group(3)
    elif not two and year_four:
        end_year, quarter = int(year_four.group(1)), year_four.group(2)
        start_year = end_year if fy_start_month == 1 else end_year - 1
    else:
        return None
    year_id = fiscal_year_id(start_year, country=country, fy_start_month=fy_start_month)
    first, last = fiscal_year_bounds(start_year, fy_start_month, fy_week_end)
    if quarter is None:
        return Period("year", first, last, year_id)
    if (cal := _week_calendar(fy_start_month, fy_week_end)) is not None:
        from pg.core.periods import quarter_bounds
        return Period("quarter", *quarter_bounds(cal, start_year, int(quarter)), year_id)
    q_first = _add_months(first, 3 * (int(quarter) - 1))
    return Period("quarter", q_first, _add_months(q_first, 3) - timedelta(days=1), year_id)
