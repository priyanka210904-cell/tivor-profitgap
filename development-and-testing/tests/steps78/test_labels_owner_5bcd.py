"""Owner answers 5b, 5c and 5d on registry/labels.yaml (build/notes/registry-review-labels-2026-11-27.md, 2026-11-27).

5b: GST or sales tax, and income tax, come out of operating spend; payroll tax and TDS stay in.
5d: US categories: card or merchant settlements in (own category and own metric, beside customer receipts),
    merchant or processor fees out, payroll tax.
Expected flags are the owner's answers, written here, never read back from the file under test.
"""

from __future__ import annotations

import yaml

from pg.labels.registry import load_labels
from pg.labels.step7 import hard_rule
from registry_copy import ROOT as REPO

REG = load_labels()


def _rec(description: str, direction: str = "out", norm: str = "some payee") -> dict:
    return {"description": description, "direction": direction, "norm": norm}


def _cat(description: str, direction: str = "out", *, lenders=(), related=(), norm: str = "some payee"):
    rule = hard_rule(_rec(description, direction, norm), REG, set(lenders), set(related))
    return rule.category if rule else None


def test_5b_gst_or_sales_tax_and_income_tax_are_not_operating_spend():
    assert REG.categories["sales_tax_paid"].direction == "out" and not REG.categories["sales_tax_paid"].operating
    assert REG.categories["income_tax_paid"].direction == "out" and not REG.categories["income_tax_paid"].operating


def test_5b_payroll_tax_and_other_taxes_stay_in_operating_spend():
    assert REG.categories["payroll_tax"].operating and REG.categories["taxes_paid"].operating
    assert "TDS" in REG.categories["taxes_paid"].label


def test_5b_gst_wording_is_sales_tax_and_tds_wording_stays_in_taxes_paid():
    assert _cat("GST PAYMENT CHALLAN 0042") == "sales_tax_paid"
    assert _cat("TDS DEPOSIT Q2") == "taxes_paid"
    assert _cat("GST REFUND", direction="in") is None          # money in: no tax-paid rule applies


def test_5d_us_categories_exist_with_the_answered_flags():
    card, fees = REG.categories["card_settlements_in"], REG.categories["merchant_fees"]
    assert (card.direction, card.operating, card.sensitive) == ("in", False, False)
    assert (fees.direction, fees.operating) == ("out", True)
    assert REG.categories["payroll_tax"].direction == "out"


def test_5d_card_settlements_have_their_own_metric_beside_customer_receipts():
    metrics = yaml.safe_load((REPO / "registry" / "metrics.yaml").read_text(encoding="utf-8"))["metrics"]
    by_id = {m["id"]: m for m in metrics}
    m = by_id["card_settlements_total"]
    assert "category = card_settlements_in" in m["formula"] and "direction = in" in m["formula"]
    # customer receipts and invoice matching stay as they were (answer 5d-card)
    assert by_id["customer_receipts_total"]["formula"] == (
        "sum(records where doc_type = bank and direction = in and category = customer_receipts)")


def test_the_file_records_the_answers_it_applies():
    raw = yaml.safe_load((REPO / "registry" / "labels.yaml").read_text(encoding="utf-8"))
    decided = {c["decision"] for c in raw.get("owner_changes") or []}
    assert {"5b", "5d"} <= decided


# ---- 5c and 5b-us: unclear wording goes to a person (answers 5c-words, 5b-us) ----
LENDER = "first harbor bank"


def _rule(description: str, direction: str = "out"):
    return hard_rule(_rec(description, direction, norm=LENDER), REG, {LENDER}, set())


def test_5c_only_clear_principal_words_keep_the_principal_rule():
    for words in ("ACH DEBIT FIRST HARBOR BANK PRINCIPAL REF 1", "FIRST HARBOR BANK PRIN PMT",
                  "FIRST HARBOR BANK LOAN REPAYMENT", "FIRST HARBOR BANK LOAN REPAY 0423"):
        assert _rule(words).category == "loan_principal_repaid", words
    assert _rule("ACH DEBIT FIRST HARBOR BANK INTEREST REF 2").category == "interest_paid"


def test_5c_any_other_lender_wording_goes_to_a_person():
    for words in ("FIRST HARBOR BANK EMI 0423", "FIRST HARBOR BANK INSTALMENT 7", "FIRST HARBOR BANK CHGS",
                  "FIRST HARBOR BANK INT 0423", "PC repayment REF 5623"):
        rule = _rule(words)
        assert rule.ask and rule.category is None, words
        assert set(rule.options) == {"loan_principal_repaid", "interest_paid", "bank_charges"}
    assert _rule("WIRE IN FIRST HARBOR BANK ADVANCE", direction="in").category == "financing_in"   # money in: unchanged


def test_5b_us_tax_payments_that_dont_say_which_tax_go_to_a_person():
    for words in ("ACH DEBIT OHIO DEPT OF TAXATION ID 2320", "EFTPS FEDERAL TAX 941", "ACH DEBIT IRS USATAXPYMT ID 77"):
        rule = hard_rule(_rec(words), REG, set(), set())
        assert rule.ask and set(rule.options) == {"payroll_tax", "income_tax_paid", "sales_tax_paid"}, words


def test_an_ask_rule_that_names_a_category_or_a_wrong_way_option_is_refused(tmp_path):
    import pytest

    raw = yaml.safe_load((REPO / "registry" / "labels.yaml").read_text(encoding="utf-8"))
    for bad in ({"id": "x", "direction": "out", "ask": "person", "category": "taxes_paid"},
                {"id": "x", "direction": "out", "ask": "person", "options": ["customer_receipts"]},
                {"id": "x", "direction": "out", "category": "taxes_paid", "options": ["payroll_tax"]}):
        doc = dict(raw, rules=raw["rules"] + [bad])
        (tmp_path / "labels.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
        with pytest.raises(ValueError):
            load_labels(tmp_path)


def test_5b_us_on_a_whole_step_7_run_the_tax_payee_is_a_person_question(tmp_path):
    """The US sample (development-and-testing/testdata/sample78): OHIO DEPT OF TAXATION is no longer labelled by a
    rule. It is voted on, queued with the reason `unclear_wording`, offered the tax options, and labelled by the
    person's recorded answer; label memory never answers it."""
    import json

    from helpers import job_through_step7

    job_dir, _, _, r7 = job_through_step7(tmp_path)
    out = job_dir / "step7"
    names = {n["party_key"]: n for n in json.loads((out / "names.json").read_text(encoding="utf-8"))}
    pk = next(k for k, n in names.items() if n["name_as_printed"] == "OHIO DEPT OF TAXATION")
    q = next(q for q in json.loads((out / "questions.json").read_text(encoding="utf-8")) if q["subject"] == f"party:{pk}")
    assert "unclear_wording" in q["why_queued"]
    offered = [o["category"] for o in q["options"]]
    assert offered[0] == "unsorted_assumed" and {"payroll_tax", "income_tax_paid"} <= set(offered)
    assert q["answer"]["category"] == "taxes_paid"
    lines = [v for v in json.loads((out / "labels.json").read_text(encoding="utf-8")).values() if v["party_key"] == pk]
    assert lines and {(v["category"], v["label_source"], v["tag"]) for v in lines} == {("taxes_paid", "person", "V")}
    assert r7["status"] == "passed", r7["problems"]
