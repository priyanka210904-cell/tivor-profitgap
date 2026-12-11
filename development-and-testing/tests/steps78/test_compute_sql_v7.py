"""Engine 2 (pg.compute_sql, DuckDB SQL), contract v7: `bank_account` groups in opening/closing balances (§3, with the
v7 amendment of 2026-10-20 for a year with no bank records) and the `bank_files` payload section (§7).

Imports only engine 2 (never engine 1; CONTRACT.md §1, §8). Expected values come from the fixture's own printed lines
and controls: the Indian sample's bank statement CSV (`development-and-testing/testdata/sample_in/statement/source`) and the made-up bank
book's printed opening, totals and closing (ledger_fixture). Never from an engine.
"""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

import ledger_fixture as LF
from pg.compute_sql import engine
from test_compute_sql_ledgers import BOOK_NAME, _answer, _book, _ctl, _inputs, _m, _money

STATEMENT_CSV = LF.SAMPLE / "source" / "bank_statement_FY23-24_to_FY26-27Q1.csv"
YEARS = {"FY23-24": (date(2023, 4, 1), date(2024, 3, 31)), "FY24-25": (date(2024, 4, 1), date(2025, 3, 31)),
         "FY25-26": (date(2025, 4, 1), date(2026, 3, 31)), "FY26-27": (date(2026, 4, 1), date(2027, 3, 31))}


# ------------------------------------------------------------------------------ the statement's printed lines

def _num(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _statement():
    """(printed opening, [(date, amount, balance)]) from the statement CSV as printed (lakh grouping, DD-MM-YYYY)."""
    with STATEMENT_CSV.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    opening = next(_num(r["Balance"]) for r in rows if r["Narration"] == "OPENING BALANCE")
    lines = [(date.fromisoformat(LF.iso(r["Date"])), _num(r["Amount"]), _num(r["Balance"]))
             for r in rows if r["Amount"].strip()]
    return opening, lines


def _close(lines, end):
    return [b for d, _, b in lines if d <= end][-1]


def _open(opening, lines, start):
    before = [b for d, _, b in lines if d < start]
    return before[-1] if before else opening


# ------------------------------------------------------------------------------ jobs

def _book_inputs(base: Path, choice: str, side: str = "Dr"):
    return _inputs(base, [_book(side)], facts=[LF.classification("F-0202", BOOK_NAME, "bank")],
                   answers=[_answer(choice)], timeout=False)


def _set_labels(inp, accounts: dict[str, str] | None):
    """Rewrite the labels' `bank_account` per file (`None`: drop the column, as an older labels file)."""
    t = pq.read_table(inp.labels_path)
    if "bank_account" in t.column_names:
        t = t.drop(["bank_account"])
    if accounts is not None:
        vals = [accounts.get(f, "") for f in t.column("file_id").to_pylist()]
        t = t.append_column("bank_account", pa.array(vals, pa.string()))
    pq.write_table(t, inp.labels_path)


def _records(inp, fid: str) -> Path:
    return Path(inp.fact_store_dir) / "records" / f"{fid}.parquet"


def _bf(payload, fid):
    return next(e for e in payload["bank_files"] if e["file_id"] == fid)


# ------------------------------------------------------------------------------ version

def test_payload_is_contract_version_7(tmp_path):
    assert engine.run(_inputs(tmp_path, []))["contract_version"] == "40"


# ------------------------------------------------------------------------------ §3 one account: as the statement prints

def test_one_account_opening_and_closing_follow_the_printed_statement(tmp_path):
    opening, lines = _statement()
    p = engine.run(_inputs(tmp_path, []))
    for fy, (start, end) in YEARS.items():
        assert _m(p, "opening_cash", fy)["value"] == _money(_open(opening, lines, start)), fy
        assert _m(p, "closing_cash", fy)["value"] == _money(_close(lines, end)), fy
        assert _m(p, "closing_cash", fy)["record_count"] == 1
    assert _m(p, "opening_cash", "FY23-24")["value"] == "1250000.000000"


# ------------------------------------------------------------------------------ §3 two accounts ("use both")

def _both(tmp_path, accounts={"F1": "main", "F5": "book:F5"}):
    inp = _book_inputs(tmp_path, "both")
    _set_labels(inp, accounts)
    return engine.run(inp)


def test_two_accounts_are_each_carried_and_added_at_a_year_end(tmp_path):
    opening, lines = _statement()
    book = _ctl(_book())
    p = _both(tmp_path)
    start, end = YEARS["FY24-25"]
    # closing: the statement's last printed balance of the year + the book's printed closing
    assert _m(p, "closing_cash", "FY24-25")["value"] == \
        _money(_close(lines, end) + Decimal(book["closing_balance"]))
    assert _m(p, "closing_cash", "FY24-25")["record_count"] == 2          # one row per account
    # opening: the statement's balance before the year + the book's balance before its first line (printed opening)
    assert _m(p, "opening_cash", "FY24-25")["value"] == \
        _money(_open(opening, lines, start) + Decimal(book["opening_balance"]))
    # later years: the book has no more lines, so it carries its printed closing
    s26, e26 = YEARS["FY25-26"]
    assert _m(p, "closing_cash", "FY25-26")["value"] == _money(_close(lines, e26) + Decimal(book["closing_balance"]))
    assert _m(p, "opening_cash", "FY25-26")["value"] == \
        _money(_open(opening, lines, s26) + Decimal(book["closing_balance"]))


def test_an_account_whose_first_line_is_after_the_period_gives_its_balance_before_that_line(tmp_path):
    opening, lines = _statement()
    book = _ctl(_book())
    p = _both(tmp_path)
    start, end = YEARS["FY23-24"]               # the book's first line is 02-04-2024, after this year's end
    assert _m(p, "closing_cash", "FY23-24")["value"] == \
        _money(_close(lines, end) + Decimal(book["opening_balance"])) == "9261212.550000"
    assert _m(p, "closing_cash", "FY23-24")["record_count"] == 2
    assert _m(p, "opening_cash", "FY23-24")["value"] == \
        _money(opening + Decimal(book["opening_balance"])) == "2500000.000000"


def test_a_labels_file_without_bank_account_reads_every_bank_row_as_main(tmp_path):
    _, lines = _statement()
    p = _both(tmp_path, accounts=None)
    # one chain: the last bank line of FY24-25 is the statement's March 2025 line (the book's lines are all April 2024)
    assert _m(p, "closing_cash", "FY24-25")["value"] == _money(_close(lines, YEARS["FY24-25"][1]))
    assert _m(p, "closing_cash", "FY24-25")["record_count"] == 1
    assert {e["file_id"]: e["bank_account"] for e in p["bank_files"]} == {"F1": "main", "F5": "main"}


# ------------------------------------------------------------------------------ §3 v7 amendment: a year with no records

def test_after_a_year_with_no_bank_records_the_opening_is_the_later_statements_own(tmp_path):
    """Two statements of one account with FY24-25 missing between them: FY25-26 opens at the later file's own
    opening (the balance before its first line), not at the earlier file's FY23-24 closing."""
    opening, lines = _statement()
    inp = _inputs(tmp_path, [])
    f1 = pq.read_table(_records(inp, "F1"))
    d = f1.column("date")
    early = f1.filter(pc.less_equal(d, pa.scalar(date(2024, 3, 31))))
    later = f1.filter(pc.greater_equal(d, pa.scalar(date(2025, 4, 1))))
    later = later.set_column(later.column_names.index("file_id"), "file_id",
                             pa.array(["F7"] * later.num_rows, pa.string()))
    pq.write_table(early, _records(inp, "F1"))
    pq.write_table(later, _records(inp, "F7"))
    files = inp.manifest["files"]
    f1m = next(f for f in files if f["file_id"] == "F1")
    files.append(dict(f1m, file_id="F7", period_start="2025-04-01", period_end=f1m["period_end"]))
    f1m["period_end"] = "2024-03-31"
    labels = pq.read_table(inp.labels_path)
    later_ids = set(later.column("record_id").to_pylist())
    fids = ["F7" if r in later_ids else f for r, f in zip(labels.column("record_id").to_pylist(),
                                                          labels.column("file_id").to_pylist())]
    labels = labels.set_column(labels.column_names.index("file_id"), "file_id", pa.array(fids, pa.string()))
    pq.write_table(labels, inp.labels_path)

    p = engine.run(inp)
    s26, _ = YEARS["FY25-26"]
    # the later file's own opening = the printed balance of the last line before it (the dropped year's last line)
    later_opening = _open(opening, lines, s26)
    first_d, first_amt, first_bal = next(x for x in lines if x[0] >= s26)
    assert later_opening == first_bal - first_amt
    assert _m(p, "opening_cash", "FY25-26")["value"] == _money(later_opening)
    assert _m(p, "opening_cash", "FY25-26")["value"] != _money(_close(lines, YEARS["FY23-24"][1]))
    assert _m(p, "opening_cash", "FY25-26Q1")["value"] == _money(later_opening)
    # the gap year itself has no bank source; the earlier year is unchanged
    assert _m(p, "opening_cash", "FY24-25")["reason"] == "source_missing"
    assert _m(p, "closing_cash", "FY23-24")["value"] == _money(_close(lines, YEARS["FY23-24"][1]))
    assert [e["file_id"] for e in p["bank_files"]] == ["F1", "F7"]
    assert list(_bf(p, "F7")["periods"]) == ["FY25-26", "FY26-27"]


# ------------------------------------------------------------------------------ §7 bank_files

def test_bank_files_for_the_feeding_statement_match_its_printed_lines(tmp_path):
    _, lines = _statement()
    p = engine.run(_inputs(tmp_path, []))
    [e] = p["bank_files"]
    assert (e["file_id"], e["feeds"], e["bank_account"]) == ("F1", "yes", "main")
    assert list(e["periods"]) == list(YEARS)
    for fy, (start, end) in YEARS.items():
        inside = [a for d, a, _ in lines if start <= d <= end]
        assert e["periods"][fy] == {"money_in": _money(sum((a for a in inside if a > 0), Decimal(0))),
                                    "money_out": _money(-sum((a for a in inside if a < 0), Decimal(0))),
                                    "closing": _money(_close(lines, end))}, fy
    assert e["periods"]["FY26-27"]["closing"] == "45985623.820000"


def test_a_bank_book_that_does_not_feed_is_still_in_bank_files(tmp_path):
    book = _ctl(_book())
    p = engine.run(_book_inputs(tmp_path, "statement"))
    assert [(e["file_id"], e["feeds"], e["bank_account"]) for e in p["bank_files"]] == \
        [("F1", "yes", "main"), ("F5", "no", "main")]
    # money in / out = the printed totals (own-account Contra included; the composite counted once, by its parts)
    assert _bf(p, "F5")["periods"] == {"FY24-25": {
        "money_in": _money(book["total_debit"]), "money_out": _money(book["total_credit"]),
        "closing": _money(book["closing_balance"])}}
    assert _bf(p, "F5")["periods"]["FY24-25"]["money_out"] == "166200.000000"


def test_a_cr_side_bank_book_closes_on_the_money_side(tmp_path):
    book = _ctl(_book(side="Cr"))
    p = engine.run(_book_inputs(tmp_path, "ledger", side="Cr"))
    e = _bf(p, "F5")
    assert e["feeds"] == "yes"
    assert e["periods"]["FY24-25"] == {"money_in": _money(book["total_debit"]),
                                       "money_out": _money(book["total_credit"]),
                                       "closing": _money(-Decimal(book["closing_balance"]))}
    assert e["periods"]["FY24-25"]["closing"] == "-581150.000000"
    assert _bf(p, "F1")["feeds"] == "no"          # the statement does not feed, and is still listed


def test_null_statement_balances_give_a_null_closing(tmp_path):
    _, lines = _statement()
    inp = _book_inputs(tmp_path, "ledger")         # the statement does not feed, so no metric reads its balances
    t = pq.read_table(_records(inp, "F1"))
    i = t.column_names.index("balance")
    t = t.set_column(i, t.schema.field(i), pa.nulls(t.num_rows, t.schema.field(i).type))
    pq.write_table(t, _records(inp, "F1"))
    p = engine.run(inp)
    for fy, (start, end) in YEARS.items():
        y = _bf(p, "F1")["periods"][fy]
        assert y["closing"] is None
        inside = [a for d, a, _ in lines if start <= d <= end]
        assert y["money_in"] == _money(sum((a for a in inside if a > 0), Decimal(0)))


def test_a_non_feeding_book_without_a_side_has_no_closing(tmp_path):
    book = _ctl(_book())
    inp = _book_inputs(tmp_path, "statement")
    del next(f for f in inp.manifest["files"] if f["file_id"] == "F5")["controls"]["balance_side_positive"]
    y = _bf(engine.run(inp), "F5")["periods"]["FY24-25"]
    assert y == {"money_in": _money(book["total_debit"]), "money_out": _money(book["total_credit"]), "closing": None}
