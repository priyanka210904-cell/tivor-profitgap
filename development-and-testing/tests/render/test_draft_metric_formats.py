"""Every draft metric's display form prints through the playbook renderer and the step-13 cross-check (owner,
2026-11-25). The live form is `display`, `display_precision`, `display_sign`. Made-up values."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from pg.render.crosscheck import values as V
from pg.render.placeholders import format_value

ROOT = Path(__file__).resolve().parents[3]
_DOC = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))
MOVED = {"cogs", "gross_profit", "gross_margin_pct", "cogs_pct_of_revenue", "cash_buffer_days", "operating_expenses"}
DRAFTS = {m["id"]: m for m in _DOC["draft_metrics"]} | {m["id"]: m for m in _DOC["metrics"] if m["id"] in MOVED}
# (the six moved to the live metrics on 2026-12-01, task D3; their display forms are the ones approved 2026-11-25)
MINUS = "−"


def both(mid, value):
    d = DRAFTS[mid]
    text, problem = format_value(value, d["type"], None, d, "USD")
    assert problem is None, (mid, problem)
    assert V.display(value, d["type"], None, d, "USD") == text
    return text


@pytest.mark.parametrize("mid", sorted(DRAFTS))
def test_every_draft_metric_prints(mid):
    d = DRAFTS[mid]
    assert isinstance(d["display"], str)
    # a count of days is a whole count; every other type also takes a negative value with the true minus sign
    assert both(mid, "12" if d["display"] == "days" else "0.1234")
    if d["display"] != "days":
        assert both(mid, "-0.1234" if d["display"] not in ("money", "money_short") else "-1234.00").startswith(MINUS)


SIGNED = {"revenue_growth_pct", "gross_margin_pct", "ebitda_margin_pct", "ebit_margin_pct", "pat_margin_pct"}


def test_the_signed_percentages_are_the_five_and_every_one_names_its_precision():
    pct = {m: d for m, d in DRAFTS.items() if d["display"] == "pct"}
    assert {m for m, d in pct.items() if d["display_sign"]} == SIGNED
    assert all(d["display_precision"] == 1 and isinstance(d["display_sign"], bool) for d in pct.values())
    assert all("display_sign" not in d for m, d in DRAFTS.items() if m not in pct)


@pytest.mark.parametrize("mid", sorted(SIGNED))
def test_a_signed_percentage_shows_its_plus_and_keeps_its_minus(mid):
    assert both(mid, "0.1234") == "+12.3%"
    assert both(mid, "-0.1234") == MINUS + "12.3%"


@pytest.mark.parametrize("mid", ["cogs_pct_of_revenue", "borrowing_rate"])
def test_an_unsigned_percentage_shows_no_plus_and_keeps_its_minus(mid):
    assert both(mid, "0.1234") == "12.3%"
    assert both(mid, "-0.1234") == MINUS + "12.3%"
