"""Owner decision 5 of 2026-12-01: the B4 column headings are approved for all 15 registered tables
(build/notes/registry-review-remaining-drafts-2026-12-01.md, section B4). They live next to each table in
registry/metrics.yaml (`headings`: the row key first, then one per column id), and `{{t:<table>@<period>}}` prints the
locked model's own table (a list of rows per period, as both engines compute it) under those headings.

Row names: a party through the party rule (§9.2 item 77: pseudonym for the AI, real name for the client); a category
by its label in registry/labels.yaml; a month by its period label. Cells: formatted by pg.core.format from the
column's registered type. The model gives table cells no V/D/A tag, so a cell is tagged D ("calculated"), and the
row of money whose label question timed out (`unsorted_assumed`) A (default, owner can change). Synthetic data only."""

from __future__ import annotations

import copy
import re

import pytest
import yaml

from pg.core.registry import ROOT
from pg.render.placeholders import RenderContext, fill
from tests.render import render_world as rw

APPROVED = {          # the B4 table of the review sheet, word for word
    "category_out": ["What the money went on", "Amount"],
    "category_in": ["Where the money came from", "Amount"],
    "bank_in_by_category": ["Money into the bank, by kind", "Amount"],
    "bank_out_by_category": ["Money out of the bank, by kind", "Amount"],
    "party_days_to_pay": ["Customer", "Days to pay"],
    "daily_sales_party": ["Customer", "Sales per day"],
    "party_collections": ["Customer", "Invoiced", "Paid"],
    "individuals_by_category": ["What it was for", "People paid", "Payments", "Amount"],
    "facilities": ["Loan", "Drawn", "Repaid", "Interest"],
    "days_to_get_paid_by_segment": ["Kind of customer", "Days to get paid"],
    "month_wise": ["Month", "Sales invoiced", "Running costs", "Left after running costs"],
    "top_customers": ["Customer", "Sales invoiced", "Invoices"],
    "top_suppliers": ["Supplier", "Bills", "Number of bills"],
    "related_party_flows": ["Related party", "Money in", "Money out"],
    "party_bank_flows": ["Who", "Money in", "Money out"],
}


def _tables() -> dict[str, dict]:
    doc = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))
    return {t["id"]: t for t in doc["tables"]}


def test_every_registered_table_has_the_approved_headings_for_its_key_and_every_column():
    tables = _tables()
    assert set(tables) == set(APPROVED)
    for tid, t in tables.items():
        heads = t.get("headings")
        assert isinstance(heads, dict), tid
        assert list(heads)[0] == "key", tid
        assert set(heads) == {"key"} | {c["id"] for c in t["columns"]}, tid
        assert list(heads.values()) == APPROVED[tid], tid


def test_the_headings_are_plain_words():
    from pg.prescribe.radar import BANNED_WORDS

    for tid, t in _tables().items():
        for h in t["headings"].values():
            assert not re.search(r"\d", h), (tid, h)
            assert not [w for w in BANNED_WORDS if re.search(rf"\b{re.escape(w)}\b", h, re.I)], (tid, h)


def _model_with(table: str, rows: list[dict]) -> dict:
    model = rw.us_model()
    model["tables"] = {table: {"FY2025": rows, "ALL": rows}}
    return model


def _fill(text: str, model: dict, mode: str = "client") -> tuple[str, list]:
    out = fill(text, RenderContext(job=rw.job(model=model), section_id="s3", mode=mode), wrap="plain")
    return out.text, list(out.problems)


def test_a_party_table_prints_under_its_headings_with_the_real_name_for_the_client():
    rows = [{"key": "PK-0031", "revenue_invoiced": "400.000000", "invoice_count": "3", "share": "0.8000000000"},
            {"key": "PK-0007", "revenue_invoiced": "100.000000", "invoice_count": "1", "share": "0.2000000000"}]
    text, problems = _fill("{{t:top_customers@FY2025}}", _model_with("top_customers", rows))
    assert problems == []
    lines = text.strip().splitlines()
    assert lines[0] == "| Customer | Sales invoiced | Invoices |"
    assert lines[2].startswith("| Northwind Mills | $400 ") and lines[2].rstrip().endswith("| 3 (calculated) |")
    assert "Harbor Freight Lines" in lines[3]
    assert len(lines) == 4                                          # the share column is not printed


def test_the_ai_sees_the_pseudonym_never_the_real_name():
    rows = [{"key": "PK-0031", "revenue_invoiced": "400.000000", "invoice_count": "3", "share": "1.0000000000"}]
    text, problems = _fill("{{t:top_customers@FY2025}}", _model_with("top_customers", rows), mode="ai")
    assert problems == [] and "Customer BC" in text and "Northwind" not in text


def test_a_category_table_prints_the_label_and_tags_the_timed_out_row_as_an_assumption():
    rows = [{"key": "owner_drawings", "amount": "250.000000", "share": "0.5000000000"},
            {"key": "unsorted_assumed", "amount": "250.000000", "share": "0.5000000000"}]
    text, problems = _fill("{{t:category_out@FY2025}}", _model_with("category_out", rows))
    assert problems == []
    lines = text.strip().splitlines()
    assert lines[0] == "| What the money went on | Amount |"
    assert lines[2] == "| Owner drawings | $250 (calculated) |"
    assert lines[3].startswith("| Unsorted, assumed |") and lines[3].endswith("(assumption) |")


def test_a_month_table_prints_period_labels_and_every_column():
    rows = [{"key": "M2025-03", "revenue_invoiced": "500.000000", "operating_spend": "200.000000",
             "operating_net": "300.000000"}]
    text, problems = _fill("{{t:month_wise@FY2025}}", _model_with("month_wise", rows))
    assert problems == []
    lines = text.strip().splitlines()
    assert lines[0] == "| Month | Sales invoiced | Running costs | Left after running costs |"
    assert lines[2].startswith("| Mar 2025 | $500 ")


def test_an_unknown_category_or_party_is_refused_never_guessed():
    for table, key in (("category_out", "no_such_category"), ("top_customers", "PK-9999")):
        row = {"key": key, "amount": "1.000000", "revenue_invoiced": "1.000000", "invoice_count": "1"}
        _, problems = _fill(f"{{{{t:{table}@FY2025}}}}", _model_with(table, [row]))
        assert [p.kind for p in problems] == ["unknown_id"], (table, problems)


def test_a_period_the_table_does_not_have_is_refused():
    rows = [{"key": "owner_drawings", "amount": "1.000000"}]
    _, problems = _fill("{{t:category_out@FY2024}}", _model_with("category_out", rows))
    assert [p.kind for p in problems] == ["unknown_id"]


def test_a_table_the_registry_does_not_list_is_refused():
    model = rw.us_model()
    model["tables"] = {"sources_uses": {"FY2025": [{"key": "x", "amount": "1.000000"}]}}
    _, problems = _fill("{{t:sources_uses@FY2025}}", model)
    assert [p.kind for p in problems] == ["unknown_id"]


@pytest.mark.parametrize("table", sorted(APPROVED))
def test_an_empty_period_prints_the_headings_only(table):
    text, problems = _fill(f"{{{{t:{table}@FY2025}}}}", _model_with(table, []))
    assert problems == []
    assert text.strip().splitlines()[0] == "| " + " | ".join(APPROVED[table]) + " |"


def test_the_old_shape_with_its_own_columns_still_prints():
    text, problems = _fill("{{t:top_customers@FY2025}}", copy.deepcopy(rw.us_model()))
    assert problems == [] and text.strip().splitlines()[0] == "| Customer | Revenue invoiced |"
