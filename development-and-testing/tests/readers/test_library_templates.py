"""Tivor's library of reading plans reads the common layouts, and reads them right (recipe templates batches 3+).

Every sample under development-and-testing/testdata/library/<family>/ (made by make_samples.py; synthetic, S6) has
an answer key naming the library template that must read it. For each sample, step 3's own matcher
(recipe_step.library_pair) must choose that template; both readers must pass every layer-(a) check with it; the two
readings must agree record by record; and every record's date and signed amount (or the fields the key names, e.g.
a trial balance's account, debit and credit), and the opening and closing balances (or the controls the key names,
e.g. a trial balance's total debit and credit), must equal the answer key exactly, in both readings. Several samples
per family differ the way real exports differ (column names and order, title lines, 0.00 on the unused side, numbers
stored as text), so a pass means the one template covers the family, not one file.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from tests.readers.readers_support import ROOT

from services.orchestrator.recipe_step import library_pair, pair_problems
from services.orchestrator.reading import reading_a, reading_b

LIBRARY = ROOT / "development-and-testing" / "testdata" / "library"
SAMPLES = sorted(p for p in LIBRARY.glob("*/*") if p.suffix in (".csv", ".xlsx", ".xls", ".txt") and
                 (p.parent / f"{p.name}.truth.json").exists())
IN = {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY", "fy_start": "04-01"}
US = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"}


def _src(path: Path) -> dict:
    key = json.loads((path.parent / f"{path.name}.truth.json").read_text(encoding="utf-8"))
    data, fmt = path.read_bytes(), path.suffix[1:]
    sha = hashlib.sha256(data).hexdigest()
    locale = US if key.get("locale") == "US" else IN
    return {"data": data, "format": fmt, "sha256": sha,
            "ctx": {"job_id": "t", "file_id": "f", "file_sha256": sha, "doc": path.name, "format": fmt,
                    "currency": "USD" if locale is US else "INR", "locale": locale}}, key


def test_there_are_samples():
    assert len(SAMPLES) >= 4, SAMPLES


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_the_right_template_reads_the_sample_exactly(path: Path):
    src, key = _src(path)
    found = library_pair(src)
    assert found is not None, f"no library template reads {path.name}"
    name, plan_a, plan_b = found
    assert name == key["template"], f"{path.name} was matched by {name}, not {key['template']}"
    assert pair_problems(src, plan_a, plan_b) == []
    _, a = reading_a(src, plan_a)
    _, b = reading_b(src, plan_b)
    fields = key.get("fields", ["date", "amount"])     # a key may name its fields (a trial balance has no amount)
    got_a = [[_v(f, r.get(f)) for f in fields] for r in a["records"]]
    got_b = [[_v(f, r.get(f)) for f in fields] for r in b["records"]]
    assert got_a == got_b, "the two readings disagree"
    assert got_a == [[_v(f, x) for f, x in zip(fields, rec, strict=True)] for rec in key["records"]]   # exact values
    controls = {**{k: key[k] for k in ("opening_balance", "closing_balance") if key.get(k) is not None},
                **key.get("controls", {})}
    for k, v in controls.items():                     # both readings: the printed balances and totals, exact
        assert _d(a["controls"].get(k)) == Decimal(v), ("A", k, a["controls"].get(k))
        assert _d(b["controls"].get(k)) == Decimal(v), ("B", k, b["controls"].get(k))


MONEY = {"amount", "debit", "credit", "balance", "total", "value"}


def _v(field, v):
    """A money field compared as an exact Decimal (Excel drops trailing 0s: 1250.5 = 1250.50); anything else as text."""
    return _d(v) if field in MONEY else v


def _d(v):
    return None if v is None else Decimal(v)


def test_no_library_plan_holds_a_control_character():
    """A regex written as "\b" inside JSON source becomes a backspace (JSON's own escape): the pattern then never
    matches and the plan silently reads a line it was meant to leave out. Every string must be printable."""
    from pg.recipes import TEMPLATES

    def strings(x):
        if isinstance(x, dict):
            for v in x.values():
                yield from strings(v)
        elif isinstance(x, list):
            for v in x:
                yield from strings(v)
        elif isinstance(x, str):
            yield x
    bad = {p.name: s for p in TEMPLATES.glob("*.json") for s in strings(json.loads(p.read_text(encoding="utf-8")))
           if any(ord(c) < 32 for c in s)}
    assert bad == {}, bad
