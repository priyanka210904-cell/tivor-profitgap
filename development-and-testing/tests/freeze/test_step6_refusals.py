"""Step 6 on real export registers and a Tally bank book (J-2026-A7D807, 2026-11-18).

- An invoice whose amount is printed only on a later line of the invoice keeps those characters as `amount#<line>`;
  that one part is the amount's printed text (N4). An amount printed over several lines keeps every part, in
  line-number order, and the parts must add up exactly to the stored value (owner, 2026-11-24).
- A refusal names the files whose readings it refused, so the step-6 card can send them back to step 5.
- Step 5's A-11 asks an account ledger for what the freeze needs (its printed name and its positive side), so a
  diagnosis can still add them to the reading plan instead of the freeze stopping.
"""

import hashlib
from decimal import Decimal

import pytest

from pg.checks import layer_a
from pg.freeze import trace
from pg.freeze.locator import OriginalReader, all_parts_printed
from pg.freeze.store import (FIELDS, FreezeError, _check_envelopes, _printed_money, freeze, is_money_out, parts_add_up,
                             printed_parts)
from services.orchestrator.engine import refused_files
from services.orchestrator.freeze_step import _code_trace


def test_one_later_line_holds_the_printed_amount() -> None:
    assert _printed_money({"amount#5": "12521", "date": "29.04.2024"}, "amount") == "12521"
    assert printed_parts({"amount": "-", "amount#2": "12521"}, "amount") == ["12521"]      # a dash holds no amount
    assert _printed_money({}, "amount") is None


def test_every_printed_part_is_kept_in_line_number_order() -> None:
    assert printed_parts({"amount#10": "4", "amount#2": "2", "amount": "100.00", "amount#9": "3"}, "amount") == \
        ["100.00", "2", "3", "4"]
    assert printed_parts({"amount#3": "100", "amount#5": "200", "description#4": "x"}, "amount") == ["100", "200"]
    assert printed_parts({"amount_out": "5", "amount_out#2": "6"}, "amount") == ["5", "6"]


@pytest.mark.parametrize("parts,value,scale,ok", [
    (["100", "200"], "300", "units", True), (["100", "200"], "100", "units", False),
    (["100", "200"], "300.01", "units", False), (["100", "200"], "-300", "units", False),     # no money-out column: wrong sign
    (["1,00,000.50", "(0.50)"], "100000", "units", True),                                     # brackets are negative
    (["300.00 Dr", "100.00 Cr"], "200", "units", True), (["300.00 Dr", "100.00 Cr"], "400", "units", False),
    (["1,234", "2,345"], "3579", "units", True), (["1,234", "2,345"], "3.579", "units", True),  # style undecided
    (["1,234", "2,345"], "3580", "units", False), (["1.234,50", "0,50"], "1235", "units", True),
    (["1.5", "2.5"], "4000", "thousands", True), (["1.5", "2.5"], "4", "thousands", False),
    (["1.5", "2.5"], "4", "no such scale", False), (["100", "see note"], "100", "units", False),
])
def test_the_parts_must_add_up_exactly(parts, value, scale, ok) -> None:
    assert parts_add_up(parts, Decimal(value), scale) is ok


CSV_TEXT = ("Date,Invoice,Customer,Amount\n05.04.2024,7,Alpine,100.00\n,,more,200.00\n"
            "06.04.2024,8,Baltic,\n,,more,50.00\nTotal,,,350.00\n")


def test_only_a_money_out_column_has_the_opposite_sign() -> None:
    parts = ["100", "200"]
    assert parts_add_up(parts, Decimal("-300"), money_out=True)
    assert not parts_add_up(parts, Decimal("300"), money_out=True)           # money out must be stored negative
    assert is_money_out({"amount": "100", "amount_out": "100", "amount_out#2": "200"}, "amount")
    for other in ({"amount": "100", "amount#2": "200"}, {"amount_in": "100", "amount_in#2": "200"},
                  {"amount_out": "100", "amount_in#2": "200"}):
        assert not is_money_out(other, "amount")
    assert not is_money_out({"amount_out": "100", "balance": "5"}, "balance")


def _bank(side: str, amount: str) -> dict:
    row = {n: None for n, k in FIELDS["bank_statement"] if k != "C"}
    rec = {**row, "record_id": "F1-R0001", "seq": 1, "locator": {"kind": "csv", "line": 2, "field": 1}, "flags": [],
           "inventory_ids": [], "date": "2024-04-05", "amount": amount,
           "printed": {"date": "05.04.2024", side: "100.00", f"{side}#2": "200.00"}}
    return {"file_id": "F1", "doc_type": "bank_statement", "status": "extracted", "controls": {}, "records": [rec],
            "scale_printed": "units"}


@pytest.mark.parametrize("side,amount,ok", [("amount_in", "300.00", True), ("amount_in", "-300.00", False),
                                            ("amount_out", "-300.00", True), ("amount_out", "300.00", False)])
def test_a_wrong_sign_split_amount_is_refused(side, amount, ok) -> None:
    """A split amount in a money-in column stored negative (or a money-out one stored positive) never freezes."""
    if ok:
        _check_envelopes([_bank(side, amount)], {"F1": "full"})
        return
    with pytest.raises(FreezeError, match="do not add up to the stored value"):
        _check_envelopes([_bank(side, amount)], {"F1": "full"})


def _rec(seq: int, line: int, date: str, inv: str, amount: str, printed: dict, ids: list[str]) -> dict:
    row = {n: None for n, k in FIELDS["sales_register"] if k != "C"}
    return {**row, "record_id": f"F1-R{seq}", "seq": seq, "locator": {"kind": "csv", "line": line, "field": 1},
            "printed": {"date": date, "invoice_no": inv, **printed}, "flags": [], "inventory_ids": ids,
            "date": "2024-04-0" + date[1], "invoice_no": inv, "amount": amount, "lines": []}


def _register() -> dict:
    from pg.freeze.handoff import for_freeze
    recs = [_rec(1, 2, "05.04.2024", "7", "300.00", {"amount": "100.00", "amount#2": "200.00"},
                 ["C000005", "C000006", "C000007", "C000008", "C000009", "C000010"]),
            _rec(2, 4, "06.04.2024", "8", "50.00", {"amount#2": "50.00"},
                 ["C000011", "C000012", "C000013", "C000014", "C000015"])]
    env = {"file_id": "F1", "doc": "F1.csv", "doc_type": "sales_register", "status": "extracted", "currency": "INR",
           "file_sha256": hashlib.sha256(CSV_TEXT.encode()).hexdigest(), "scale_printed": "units",
           "controls": {"printed_grand_total": "350.00"}, "records": recs}
    return {**env, "records": for_freeze(env, None)["records"]}


def test_step6_refuses_parts_that_do_not_add_up_and_writes_nothing(tmp_path) -> None:
    env = _register()
    env["records"][0]["amount"] = "100.00"                  # the first part alone, as step 6 used to accept
    with pytest.raises(FreezeError, match=r"printed over 2 lines \(100\.00 \+ 200\.00\)") as e:
        freeze(tmp_path / "v1", [env], job_id="J", trust={"F1": "single"})
    assert e.value.files == ("F1",) and not (tmp_path / "v1").exists()


def _traced(tmp_path, text: str = CSV_TEXT, change=None):
    env = _register()
    env["file_sha256"] = hashlib.sha256(text.encode()).hexdigest()
    if change:
        change(env)
    store, doc = tmp_path / "v1", tmp_path / "F1.csv"
    doc.write_bytes(text.encode())
    freeze(store, [env], job_id="J", trust={"F1": "single"})
    ids, originals = ["F1-R0001", "F1-R0002"], {"F1": doc}
    inputs = trace.task_inputs(store, ids)
    gate = trace.gate(store, trace.standin_tester(inputs, originals), originals, ids)
    return inputs, gate, _code_trace(OriginalReader(store, tmp_path), store, ids)


def test_step6_re_reads_every_part_on_its_own_line(tmp_path) -> None:
    inputs, gate, code = _traced(tmp_path)
    assert inputs[0]["amount"] == "100.00 + 200.00" and inputs[0]["amount_lines"] == ["100.00", "200.00"]
    assert inputs[1]["amount"] == "50.00"                   # printed only on the invoice's later line
    assert gate["passed"], gate["problems"]
    assert code == []


def test_step6_catches_a_part_the_original_does_not_print(tmp_path) -> None:
    def other_parts(env):                                   # still adds up to the stored 300.00
        env["records"][0]["printed"]["amount#2"] = "201.00"
        env["records"][0]["printed"]["amount"] = "99.00"
    _, gate, code = _traced(tmp_path, change=other_parts)
    assert not gate["passed"] and "every part" in gate["problems"][0]
    assert len(code) == 1 and "F1-R0001" in code[0]


def test_one_printed_cell_never_proves_two_parts(tmp_path) -> None:
    assert all_parts_printed(["100", "100"], ["100", "x", "100"])
    assert not all_parts_printed(["100", "100"], ["100", "x"])
    assert not all_parts_printed(["100"], ["2,100", "100.50", "1001"])       # some digits of another amount
    assert all_parts_printed(["100.00"], ["Total 100.00."])


def _ledger(controls: dict) -> dict:
    return {"file_id": "F1", "doc_type": "account_ledger", "status": "extracted", "records": [], "controls": controls}


def test_a_refusal_names_the_files_it_refused() -> None:
    with pytest.raises(FreezeError) as e:
        _check_envelopes([_ledger({})], {"F1": "full"})
    assert e.value.files == ("F1",) and "ledger_name" in str(e.value)


def test_step5_asks_an_account_ledger_for_its_name_and_side() -> None:
    bare = {"doc_type": "account_ledger", "flags": [], "controls": {"opening_balance": "1", "closing_balance": "2"}}
    check = layer_a._flags_and_controls(bare)
    assert check["passed"] is False
    assert any("ledger_name" in p for p in check["evidence"]["problems"])
    assert any("balance_side_positive" in p for p in check["evidence"]["problems"])
    named = {**bare, "controls": {**bare["controls"], "balance_side_positive": "Dr",
                                  "ledger_name": {"printed": "Canara Bank Book",
                                                  "locator": {"kind": "csv", "line": 1, "field": 1}}}}
    problems = layer_a._flags_and_controls(named)["evidence"]["problems"]
    assert not any("ledger_name" in p or "balance_side_positive" in p for p in problems)


class _Conn:
    def __init__(self, checks) -> None:
        self.checks = checks

    def execute(self, sql, args):
        rows = [(self.checks,)] if self.checks is not None else []
        return type("R", (), {"fetchone": lambda _s: rows[0] if rows else None})()


def test_the_step6_card_reads_the_refused_files_from_the_latest_try() -> None:
    assert refused_files(_Conn([{"check_id": "freeze", "pass": False, "evidence": {"files": ["F1"]}}]), "s") == ["F1"]
    assert refused_files(_Conn([{"check_id": "g6:code", "pass": False}]), "s") == []
    assert refused_files(_Conn(None), "s") == []


def test_a_tsv_original_is_re_read_on_tabs_not_commas(tmp_path) -> None:
    """A bank statement saved as tab-separated text (an `.xls` that is really TSV): the step-6 re-reader split it on
    commas, so a record's field came back None and G6 failed (found None) on a correct lock."""
    from pg.freeze.locator import csv_lines
    text = ("Txn Date\tDescription\tDebit\tCredit\tBalance\n"
            "20 Aug 2024\tBY TRANSFER, IMPS\t \t1.00\t1.00\n28 Aug 2024\tUPI\t \t2,321.90\t2,322.90\n")
    lines = csv_lines(text.encode(), "F1.tsv")
    assert lines[1][3] == "1.00" and lines[2][3] == "2,321.90" and lines[2][4] == "2,322.90"
    assert csv_lines(CSV_TEXT.encode(), "F1.csv")[1] == ["05.04.2024", "7", "Alpine", "100.00"]
