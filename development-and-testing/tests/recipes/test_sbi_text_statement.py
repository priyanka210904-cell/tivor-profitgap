"""Library plan sbi_text_statement_tsv: an Indian bank's account statement downloaded as tab-separated text (often
named .xls). An account block, "Opening Balance as on <date>", Start Date / End Date, sometimes a note line, then
Txn Date, Value Date, Description, Ref No./Cheque No., Branch Code, Debit, Credit, Balance and a footer line.

Without it the AI plans left Branch Code unread, so A-10 found one number per line not used (J-2026-41D95A,
2026-12-02: 164 and 299 unused). Step 3 now finds this pair in the library on the first try. Synthetic file."""

from __future__ import annotations

import hashlib

from services.orchestrator.recipe_step import library_pair, pair_problems

ROWS = [("1 Apr 2025", "BULK POSTING-CR EXAMPLE TRADERS", " / ", "16899", "", "2,000.00", "12,000.00"),
        ("2 Apr 2025", "TO TRANSFER-INB", "730699976CHS9916337 TRANSFER TO 30552730897 /", "99922", "1,500.50", "",
         "10,499.50"),
        ("3 Apr 2025", "MIN BAL CHGS---", " / ", "99999", "118.00", "", "10,381.50")]


def statement(note: bool = False) -> bytes:
    head = ["Account Name       :\tEXAMPLE TRADERS", "Address            :\t1 MAIN ROAD", "Date               :\t2 Dec 2026",
            "Account Number     :\t_00000012345678901", "Opening Balance as on 1 Apr 2025        :\t10,000.00",
            "Start Date          :\t1 Apr 2025 ", "End Date            :\t31 Mar 2026 ", ""]
    if note:
        head += [" The number of transactions in this statement  exceeds 299 entries."]
    header = "Txn Date\tValue Date\tDescription\tRef No./Cheque No.\tBranch Code\t        Debit\tCredit\tBalance\t"
    body = [f"{d}  \t{d}  \t   {desc}--\t{ref}\t{br}\t{dr}\t{cr}\t{bal}" for d, desc, ref, br, dr, cr, bal in ROWS]
    foot = ["", "**This is a computer generated statement and does not require a signature"]
    return "\n".join(head + [header] + body + foot).encode("utf-8")


def src(data: bytes) -> dict:
    sha = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": "x", "file_id": "F1", "file_sha256": sha, "doc": "F1", "format": "tsv", "currency": "INR",
           "locale": {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY", "fy_start": "04-01"}}
    return {"data": data, "format": "tsv", "sha256": sha, "ctx": ctx}


def test_the_library_finds_the_sbi_pair_and_both_readers_pass_every_check():
    for data in (statement(), statement(note=True)):
        found = library_pair(src(data))
        assert found is not None and found[0] == "sbi_text_statement_tsv"
        assert pair_problems(src(data), found[1], found[2]) == []


def test_branch_code_and_reference_are_read_but_not_output_and_the_balances_tie():
    from services.orchestrator.reading import reading_a

    _name, plan_a, _plan_b = library_pair(src(statement()))
    inv, ext = reading_a(src(statement()), plan_a)
    assert [r["amount"] for r in ext["records"]] == ["2000.00", "-1500.50", "-118.00"]
    assert ext["controls"]["opening_balance"] == "10000.00" and ext["controls"]["closing_balance"] == "10381.50"
    assert plan_a["columns"]["branch_code"]["output"] is False and "output" not in plan_a["columns"]["check_number"]
