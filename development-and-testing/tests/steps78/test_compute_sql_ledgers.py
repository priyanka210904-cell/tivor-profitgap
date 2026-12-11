"""Engine 2 (pg.compute_sql, DuckDB SQL), contract v6: general-ledger and account-ledger rows (decision 17 stage 1).

Imports only engine 2 (never engine 1; CONTRACT.md §1, §8). Expected values come from the made-up ledgers' own numbers
(the lines and the printed controls the fixture writes), never from either engine. The job is the pack's Indian
synthetic sample (06 §3.5 G-IN) with the ledgers added; the bank book `BANK` overlaps the sample's bank statement F1,
so a person chooses which one feeds (owner decision 2026-10-17; labels column `feeds`).
"""

from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

import ledger_fixture as LF
from pg.compute.inputs import load_inputs
from pg.compute_sql import engine
from test_decision17_stage1_step6_ledgers import BANK

ROOT = Path(__file__).resolve().parents[3]
BOOK_NAME = "Current account - bank"
LOAN_NAME = "Packing credit loan A/c"
FY = "FY24-25"
BANK_IDS = ("money_in", "money_out", "bank_in_total", "bank_out_total", "opening_cash", "closing_cash")


def _money(x) -> str:
    return f"{Decimal(x):.6f}"


# ------------------------------------------------------------------------------ builders

def _book(side="Dr", opening="1250000.00"):
    return LF.account_ledger("F5", BOOK_NAME, BANK, opening=opening, side=side)


LOAN_LINES = [
    {"date": "03-04-2024", "vch": "Receipt", "no": "7", "party": BOOK_NAME, "debit": "200000.00"},
    {"date": "15-04-2024", "vch": "Journal", "no": "8", "party": "PC interest", "credit": "12500.00"},
]


def _loan():
    return LF.account_ledger("F6", LOAN_NAME, LOAN_LINES, opening="2500000.00", side="Cr")


GL_LINES = [
    ("4000 Sales", "10-04-2024", "Sales", "1001", "Kaveri Foods Pvt Ltd", "", "-50000.00", "-50000.00"),
    ("4000 Sales", "20-04-2024", "Credit note", "1002", "Kaveri Foods Pvt Ltd", "", "20000.00", "-30000.00"),
]


def _gl():
    return LF.general_ledger("F4", GL_LINES)


def _answer(choice):
    return {"bank_source": "F5|F1", "choice": choice, "by": LF.PERSON}


def _registry(base: Path) -> Path:
    """The real registry plus test-only metrics over `ledger` and `gl` rows (no registry metric uses them yet)."""
    dst = base / "registry"
    dst.mkdir(parents=True)
    for name in ("labels.yaml", "settings.yaml"):
        shutil.copyfile(ROOT / "registry" / name, dst / name)
    doc = yaml.safe_load((ROOT / "registry" / "metrics.yaml").read_text(encoding="utf-8"))

    def m(mid, formula, typ="money", sources=()):
        return {"id": mid, "display_name": mid.replace("_", " "), "definition": "test", "includes": "test",
                "excludes": "test", "sources_required": list(sources), "if_missing": "test", "polarity": "neutral",
                "type": typ, "display": "count" if typ == "count" else "money_short", "formula": formula}
    doc["metrics"] += [
        m("t_led_in", "sum(records where doc_type = ledger and direction = in)"),
        m("t_led_out", "sum(records where doc_type = ledger and direction = out)"),
        m("t_led_open", "opening_balance(records where doc_type = ledger)"),
        m("t_led_close", "closing_balance(records where doc_type = ledger)"),
        m("t_led_lines", "count(records where doc_type = ledger)", "count"),
        m("t_led_loans_lines", "count(records where doc_type = ledger and account_class = loans)", "count"),
        m("t_led_covered", "count(records where doc_type = ledger)", "count", ["account_ledger"]),
        m("t_gl_in", "sum(records where doc_type = gl and direction = in)"),
        m("t_gl_out", "sum(records where doc_type = gl and direction = out)"),
        m("t_gl_close", "closing_balance(records where doc_type = gl)"),
        m("t_gl_lines", "count(records where doc_type = gl)", "count"),
        m("t_gl_covered", "count(records where doc_type = gl)", "count", ["general_ledger"]),
        m("t_bank_out_lines", "count(records where doc_type = bank and direction = out)", "count"),
        m("t_bank_class_lines", "count(records where doc_type = bank and account_class = bank)", "count"),
    ]
    (dst / "metrics.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return dst


def _job(base: Path, files, facts=(), answers=(), timeout=True):
    job_dir, job, r6 = LF.job_with_files(base, files, extra_facts=list(facts))
    assert r6["status"] == "passed", r6["problems"]
    LF.step7(job_dir, job, base, extra_answers=answers, timeout=timeout)
    return job_dir


def _inputs(base: Path, files, facts=(), answers=(), timeout=True):
    job_dir = _job(base, files, facts, answers, timeout)
    return load_inputs(job_dir, registry_dir=_registry(base))


def _run(base: Path, files, facts=(), answers=(), timeout=True):
    return engine.run(_inputs(base, files, facts, answers, timeout))


def _m(payload, mid, period=FY):
    return next(x for x in payload["metrics"] if x["id"] == mid and x["period"] == period)


def _book_job(base, choice, side="Dr"):
    return _run(base, [_book(side)], facts=[LF.classification("F-0202", BOOK_NAME, "bank")],
                answers=[_answer(choice)], timeout=False)


def _ctl(ledger) -> dict:
    return ledger["envelope"]["controls"]


# ------------------------------------------------------------------------------ version

def test_payload_is_contract_version_7(tmp_path):
    assert _run(tmp_path, [])["contract_version"] == "40"


# ------------------------------------------------------------------------------ a bank book chosen as the source

def test_a_chosen_bank_book_feeds_the_bank_figures_and_the_statement_does_not(tmp_path):
    book = _book()
    p = _book_job(tmp_path, "ledger")
    receipts = [Decimal(ln["debit"]) for ln in BANK if ln.get("debit")]
    assert receipts == [Decimal("835050.00")]
    assert _m(p, "money_in")["value"] == _money(receipts[0]) == "835050.000000"
    assert _m(p, "money_in")["record_count"] == 1
    assert _m(p, "bank_in_total")["value"] == _money(_ctl(book)["total_debit"])
    # all money out = the printed credit total; the Contra line (own-account transfer) is left out of money_out
    contra = sum(Decimal(ln["credit"]) for ln in BANK if ln["vch"] == "Contra")
    assert _m(p, "bank_out_total")["value"] == _money(_ctl(book)["total_credit"]) == "166200.000000"
    assert _m(p, "money_out")["value"] == _money(Decimal(_ctl(book)["total_credit"]) - contra)
    # opening and closing on the printed (Dr) side: the book's own printed opening and closing
    assert _m(p, "opening_cash")["value"] == _money(_ctl(book)["opening_balance"])
    assert _m(p, "closing_cash")["value"] == _money(_ctl(book)["closing_balance"]) == "1918850.000000"
    # the book's rows: its vouchers, less the one composite, plus that composite's parts
    n_rows = len(BANK) - 1 + len(next(ln for ln in BANK if ln.get("parts"))["parts"])
    assert _m(p, "t_bank_class_lines")["value"] == str(n_rows) == "5"
    # every bank row now comes from the book: the statement F1 says feeds = no and so covers nothing
    for mid in BANK_IDS:
        m = _m(p, mid, "FY23-24")
        assert (m["status"], m["reason"]) == ("not_measurable", "source_missing"), m


def test_composite_vouchers_are_skipped_and_their_parts_counted(tmp_path):
    p = _book_job(tmp_path, "ledger")
    composite = next(ln for ln in BANK if ln.get("parts"))
    plain_out = [ln for ln in BANK if ln.get("credit") and not ln.get("parts")]
    # money out lines: the plain credit vouchers plus each part of the composite, never the composite itself
    assert _m(p, "t_bank_out_lines")["value"] == str(len(plain_out) + len(composite["parts"])) == "4"
    assert _m(p, "bank_out_total")["record_count"] == 4
    parts_total = sum(Decimal(a) for _, _, a in composite["parts"])
    assert parts_total == Decimal(composite["credit"])
    # raw material and packing are the two parts' categories (labelled by step 7 like bank lines)
    assert _m(p, "raw_material_spend")["value"] == _money(composite["parts"][0][2])


def test_choosing_the_statement_leaves_the_bank_figures_as_without_the_book(tmp_path):
    base = _run(tmp_path / "base", [])
    p = _book_job(tmp_path / "statement", "statement")
    assert p["periods"] == base["periods"]
    assert [m for m in p["metrics"] if not m["id"].startswith("t_")] == \
        [m for m in base["metrics"] if not m["id"].startswith("t_")]
    assert p["tables"] == base["tables"]
    assert p["matching"] == base["matching"]
    assert _m(p, "t_bank_class_lines")["value"] == "0"


def test_a_cr_side_bank_book_is_an_overdraft_and_runs_negative(tmp_path):
    book = _book(side="Cr")
    p = _book_job(tmp_path, "ledger", side="Cr")
    # printed Cr opening 12,50,000.00 = an overdraft: money balance -12,50,000.00; debits still bring money in
    assert _m(p, "opening_cash")["value"] == _money(-Decimal(_ctl(book)["opening_balance"]))
    closing = -Decimal(_ctl(book)["opening_balance"]) + Decimal(_ctl(book)["total_debit"]) \
        - Decimal(_ctl(book)["total_credit"])
    assert _m(p, "closing_cash")["value"] == _money(closing) == "-581150.000000"
    assert _m(p, "closing_cash")["value"] == _money(-Decimal(_ctl(book)["closing_balance"]))
    assert _m(p, "money_in")["value"] == "835050.000000"


# ------------------------------------------------------------------------------ a loan ledger (not a bank)

def test_a_cr_side_loan_ledger_gives_ledger_rows_on_its_printed_side(tmp_path):
    loan = _loan()
    base = _run(tmp_path / "base", [])
    p = _run(tmp_path / "loan", [loan], facts=[LF.classification("F-0201", LOAN_NAME, "loans")])
    ctl = _ctl(loan)
    assert _m(p, "t_led_open")["value"] == _money(ctl["opening_balance"]) == "2500000.000000"
    assert _m(p, "t_led_close")["value"] == _money(ctl["closing_balance"]) == "2312500.000000"
    # a debit lowers a Cr-side balance (out), a credit raises it (in)
    assert _m(p, "t_led_out")["value"] == _money(ctl["total_debit"])
    assert _m(p, "t_led_in")["value"] == _money(ctl["total_credit"])
    assert _m(p, "t_led_lines")["value"] == "2" == _m(p, "t_led_loans_lines")["value"]
    # adds nothing to bank money in or out
    for mid in BANK_IDS:
        for period in p["periods"]:
            assert _m(p, mid, period) == _m(base, mid, period)
    assert p["matching"] == base["matching"]


def test_an_account_ledger_covers_by_its_dates(tmp_path):
    p = _run(tmp_path, [_loan()], facts=[LF.classification("F-0201", LOAN_NAME, "loans")])
    assert (_m(p, "t_led_covered")["status"], _m(p, "t_led_covered")["value"]) == ("ok", "2")
    assert (_m(p, "t_led_covered", "FY24-25Q1")["status"], _m(p, "t_led_covered", "FY24-25Q1")["value"]) == ("ok", "2")
    for period in ("FY23-24", "FY24-25Q2"):
        m = _m(p, "t_led_covered", period)
        assert (m["status"], m["reason"]) == ("not_measurable", "source_missing"), m


# ------------------------------------------------------------------------------ a general ledger

def test_a_general_ledger_gives_gl_rows_with_the_printed_sign(tmp_path):
    p = _run(tmp_path, [_gl()], facts=[LF.classification("F-0196", "4000 Sales", "revenue")])
    amounts = [Decimal(ln[6]) for ln in GL_LINES]
    assert _m(p, "t_gl_in")["value"] == _money(sum(a for a in amounts if a >= 0)) == "20000.000000"
    assert _m(p, "t_gl_out")["value"] == _money(-sum(a for a in amounts if a < 0)) == "50000.000000"
    assert _m(p, "t_gl_close")["value"] == _money(GL_LINES[-1][7]) == "-30000.000000"
    assert _m(p, "t_gl_lines")["value"] == "2"
    assert (_m(p, "t_gl_covered")["status"], _m(p, "t_gl_covered", "FY23-24")["reason"]) == ("ok", "source_missing")


# ------------------------------------------------------------------------------ refusals

@pytest.mark.parametrize("key,value", [("balance_side_positive", None), ("balance_side_positive", "Debit"),
                                       ("opening_balance", None)])
def test_a_ledger_in_the_table_without_its_side_or_opening_is_refused(tmp_path, key, value):
    inp = _inputs(tmp_path, [_loan()], facts=[LF.classification("F-0201", LOAN_NAME, "loans")])
    ctl = next(f for f in inp.manifest["files"] if f["file_id"] == "F6")["controls"]
    if value is None:
        del ctl[key]
    else:
        ctl[key] = value
    with pytest.raises(engine.EngineError, match=key):
        engine.run(inp)


def test_a_book_that_does_not_feed_needs_no_side(tmp_path):
    inp = _inputs(tmp_path, [_book()], facts=[LF.classification("F-0202", BOOK_NAME, "bank")],
                  answers=[_answer("statement")], timeout=False)
    del next(f for f in inp.manifest["files"] if f["file_id"] == "F5")["controls"]["balance_side_positive"]
    assert engine.run(inp)["contract_version"] == "40"


# ------------------------------------------------------------------------------ §7 `ledgers` (v6)

def _sum(lines, side):
    return sum((Decimal(ln[side]) for ln in lines if ln.get(side)), Decimal(0))


def test_a_job_without_account_ledgers_has_no_ledgers(tmp_path):
    assert _run(tmp_path, [])["ledgers"] == []


def test_a_general_ledger_is_not_in_ledgers(tmp_path):
    assert _run(tmp_path, [_gl()], facts=[LF.classification("F-0196", "4000 Sales", "revenue")])["ledgers"] == []


def test_the_loan_ledger_entry_runs_on_its_printed_cr_side(tmp_path):
    loan = _loan()
    ctl = _ctl(loan)
    p = _run(tmp_path, [loan], facts=[LF.classification("F-0201", LOAN_NAME, "loans")])
    assert p["ledgers"] == [{"file_id": "F6", "side": "Cr", "account_class": "loans", "periods": {
        FY: {"opening": _money(ctl["opening_balance"]), "closing": _money(ctl["closing_balance"]),
             "debits": _money(_sum(LOAN_LINES, "debit")), "credits": _money(_sum(LOAN_LINES, "credit"))}}}]
    e = p["ledgers"][0]["periods"][FY]
    assert (e["opening"], e["closing"], e["debits"], e["credits"]) == (
        "2500000.000000", "2312500.000000", "200000.000000", "12500.000000")


def test_the_chosen_bank_book_entry_is_on_the_printed_side_with_parts_not_composites(tmp_path):
    book = _book(side="Cr")
    ctl = _ctl(book)
    p = _book_job(tmp_path, "ledger", side="Cr")
    [e] = p["ledgers"]
    assert (e["file_id"], e["side"], e["account_class"], list(e["periods"])) == ("F5", "Cr", "bank", [FY])
    y = e["periods"][FY]
    # printed side (Cr), not the negated money balance of the bank rows; composite counted once, through its parts
    assert y == {"opening": _money(ctl["opening_balance"]), "closing": _money(ctl["closing_balance"]),
                 "debits": _money(ctl["total_debit"]), "credits": _money(ctl["total_credit"])}
    assert y["credits"] == _money(_sum(BANK, "credit")) == "166200.000000"


def test_the_dr_side_bank_book_entry(tmp_path):
    p = _book_job(tmp_path, "ledger")
    [e] = p["ledgers"]
    assert (e["side"], e["account_class"]) == ("Dr", "bank")
    assert e["periods"][FY]["closing"] == _money(_ctl(_book())["closing_balance"]) == "1918850.000000"


def test_a_bank_book_that_does_not_feed_has_no_entry(tmp_path):
    assert _book_job(tmp_path, "statement")["ledgers"] == []


def test_a_ledger_spanning_two_years_gets_both_with_carried_balances(tmp_path):
    lines = [
        {"date": "20-03-2024", "vch": "Receipt", "no": "1", "party": BOOK_NAME, "debit": "100000.00"},
        {"date": "03-04-2024", "vch": "Receipt", "no": "2", "party": BOOK_NAME, "debit": "200000.00"},
        {"date": "15-04-2024", "vch": "Journal", "no": "3", "party": "PC interest", "credit": "12500.00"},
    ]
    loan = LF.account_ledger("F6", LOAN_NAME, lines, opening="2500000.00", side="Cr")
    p = _run(tmp_path, [loan], facts=[LF.classification("F-0201", LOAN_NAME, "loans")])
    per = p["ledgers"][0]["periods"]
    assert list(per) == ["FY23-24", "FY24-25"]
    o = Decimal("2500000.00")
    after_y1 = o - Decimal("100000.00")                      # Cr side: a debit lowers the printed balance
    assert per["FY23-24"] == {"opening": _money(o), "closing": _money(after_y1),
                              "debits": _money("100000.00"), "credits": _money("0")}
    assert per["FY24-25"] == {"opening": _money(after_y1), "closing": _money(_ctl(loan)["closing_balance"]),
                              "debits": _money("200000.00"), "credits": _money("12500.00")}
