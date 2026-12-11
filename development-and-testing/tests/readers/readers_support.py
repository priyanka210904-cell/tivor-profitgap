"""Helpers for the reader tests (steps 4 and 5, SPC-RNG): both readings of a synthetic corpus file with its saved
recipe pair, and the comparison with its answer key. Kept out of conftest.py so no other conftest can shadow them."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "packages" / "py"), str(ROOT / "development-and-testing" / "tests")]
os.environ.setdefault("RENDER_CHECK", "off")

SYNTHETIC = ROOT / "development-and-testing" / "testdata" / "synthetic"
PAIRS = {  # corpus file -> its saved recipe pair
    "trial_balance_2023.xlsx": "synthetic_trial_balance",
    "profit_and_loss_by_month_2023.xlsx": "synthetic_profit_and_loss",
    "qb_general_ledger_2023.xlsx": "synthetic_general_ledger",
    "sales_register_2023.xlsx": "synthetic_sales_register",
    "credit_union_statement_feb2024.docx": "synthetic_credit_union",
    "ap_ledger_coastal_packaging_2023.docx": "synthetic_ap_ledger",
    "balance_sheet_2023.pdf": "synthetic_balance_sheet",
    "meridian_card_statement_may2024.pdf": "synthetic_card_statement",
    "pacific_business_checking_apr2024.pdf": "synthetic_business_checking",
    "summit_checking_statement_dec2023.pdf": "synthetic_sectioned_checking",
}
LOCALE = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"}


def recipes(pair: str) -> tuple[dict, dict]:
    from pg.recipes import templates
    return templates()[pair]


@functools.lru_cache(maxsize=None)
def _read(path: str, pair: str | None) -> str:
    from pg.parsers import inventory_a, read_a
    from pg.parsers_b import inventory_b, read_b
    data = Path(path).read_bytes()
    fmt, sha = path.rsplit(".", 1)[1], hashlib.sha256(data).hexdigest()
    ctx = {"job_id": "test", "file_id": "f", "file_sha256": sha, "doc": Path(path).name, "format": fmt,
           "currency": "USD", "locale": LOCALE}
    ra, rb = recipes(pair) if pair else (None, None)
    inv_a, inv_b = inventory_a(data, fmt, sha), inventory_b(data, fmt, sha)
    return json.dumps({"ext_a": read_a(inv_a, ra, ctx), "inv_a": inv_a, "ext_b": read_b(inv_b, rb, ctx), "inv_b": inv_b})


def read(name: str, folder: str = "corpus") -> dict:
    """Both readings of a corpus (or variants) file with its saved recipe pair. A fresh copy each call."""
    base = SYNTHETIC / ("variants/corpus" if folder == "variants" else "corpus")
    return json.loads(_read(str(base / name), PAIRS.get(name)))


def truth(name: str, folder: str = "corpus") -> dict:
    base = SYNTHETIC / ("variants/truth" if folder == "variants" else "truth")
    return json.loads((base / f"{name}.json").read_text("utf-8"))


# ---- comparing a reading with an answer key: keys are in cents (`_cents`), months as "YYYY-MM" ----

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}


def cents(v) -> int | None:
    if v is None:
        return None
    d = Decimal(v) * 100
    assert d == d.to_integral(), f"{v} has more than 2 decimals"
    return int(d)


def month_key(label: str) -> str:
    m = re.search(r"([A-Za-z]+)\s+(\d{4})", label)
    return f"{m.group(2)}-{MONTHS[m.group(1).lower()]:02d}" if m and m.group(1).lower() in MONTHS else label


def _same(a, b) -> bool:
    empty = (None, "", [], {})
    return (a in empty and b in empty) or a == b


def compare(extraction: dict, truth: dict) -> list[str]:
    """Differences (empty = the reading equals the key)."""
    problems = []
    if extraction["status"] != truth["status"]:
        return [f"status {extraction['status']} vs key {truth['status']}"]
    recs, keys = extraction["records"], truth["records"]
    if len(recs) != len(keys):
        problems.append(f"{len(recs)} records vs key {len(keys)}")
    for i, (r, k) in enumerate(zip(recs, keys)):
        for field, want in k.items():
            if field.endswith("_issue"):  # the key's own note on a trap, not a field
                continue
            name = field.removesuffix("_cents")
            got = r.get(name)
            if field.endswith("_cents"):
                got = [cents(x) for x in got] if isinstance(got, list) else cents(got)
            if not _same(got, want):
                problems.append(f"record {i + 1} {name}: {got!r} vs key {want!r}")
    problems += _controls(extraction["controls"], truth["controls"])
    return problems


def _controls(c: dict, key: dict) -> list[str]:
    out = []
    for field, want in key.items():
        name = field.removesuffix("_cents")
        got = c.get(name)
        if field == "accounts":  # the key lists leaf accounts; a parent account's printed total has no beginning
            got = [{"account": a, "beginning_balance_cents": cents(v.get("beginning")), "total_cents": cents(v.get("total")),
                    "ending_balance_cents": cents(v.get("ending"))} for a, v in (got or {}).items() if "beginning" in v]
        elif field == "group_totals":
            got = {g: cents(v) for g, v in (got or {}).items()}
        elif field == "daily_balances":
            got = [{"date": x["date"], "balance_cents": cents(x["balance"])} for x in (got or [])]
        elif field == "section_totals":
            got = {s: cents(v) for s, v in (got or {}).items()}
        elif field == "period_totals":
            got = {month_key(k): cents(v) for k, v in (got or {}).items()}
        elif field.endswith("_cents"):
            got = [cents(x) for x in got] if isinstance(got, list) else cents(got)
        if not _same(got, want):
            out.append(f"control {name}: {str(got)[:160]} vs key {str(want)[:160]}")
    return out
