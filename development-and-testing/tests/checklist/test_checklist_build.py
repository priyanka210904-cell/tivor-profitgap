"""Step 0, the client checklist: the code parts (04 step 0; acceptance P0-1, P0-4). P0-2 and P0-5 (the numeral scan)
run in the submit pipeline (tests/mcp); P0-3 (the server never sends email) holds because no send tool exists."""

from __future__ import annotations

from pg.checklist.build import (BEST, RECORDS, checklist_rows, copy, gate_problems, record_list_block, render,
                                rows_for_ai)

SOURCES = [{"id": "s1", "kind": "bank", "system": "bank"}, {"id": "s2", "kind": "bank", "system": "bank"},
           {"id": "s3", "kind": "bank", "system": "bank"}, {"id": "s4", "kind": "accounting", "system": "tally"}]
LABELS = {"s1": "HDFC current account ending 4421", "s2": "ICICI savings ending 1188", "s3": "SBI cash credit",
          "s4": "Tally (Sai Traders)"}
LINES = [{"system_id": "s1", "line": "the bank's PDF statement and the Excel or CSV download"},
         {"system_id": "s2", "line": "the bank's PDF statement and the Excel or CSV download"},
         {"system_id": "s3", "line": "the bank's PDF statement and the Excel download"},
         {"system_id": "s4", "line": "Tally as PDF and as an Excel or XML export"}]
DRAFT = {"subject": "Records for your review", "body": f"Hello,\n\n{BEST}\n\nPlease send:\n{RECORDS}\n\nThank you.",
         "per_system_lines": LINES}


def test_three_banks_and_tally_make_four_lines_each_with_two_versions():
    """P0-1."""
    rows = checklist_rows(SOURCES)
    assert len(rows) == 4 and all(r["two_versions"] for r in rows)
    assert rows[3]["say_1"] == "Tally Excel or XML export" and rows[3]["say_2"] == "PDF"
    block = record_list_block(rows, LABELS).splitlines()
    assert len(block) == 5 and block[0] == "- HDFC current account ending 4421: Excel, CSV, OFX or QFX download and PDF"
    assert block[-1] == "- " + copy("scans_line")


def test_a_good_draft_passes_and_the_sentence_goes_in_word_for_word():
    rows = checklist_rows(SOURCES)
    assert gate_problems(DRAFT, rows, LABELS) == []
    body = render(DRAFT, rows, LABELS)["body"]
    assert copy("best_practice_two_versions") in body and BEST not in body and RECORDS not in body


def test_a_sentence_written_out_instead_of_the_block_fails_even_one_character_off():
    """P0-4: the AI never writes the sentence; a draft that does (even almost right) is refused."""
    sentence = copy("best_practice_two_versions").replace("caught", "catch")
    draft = {**DRAFT, "body": DRAFT["body"].replace(BEST, sentence)}
    assert any("exactly once" in p for p in gate_problems(draft, checklist_rows(SOURCES), LABELS))


def test_a_missing_line_or_one_version_only_fails():
    rows = checklist_rows(SOURCES)
    assert any("no line for source s3" in p for p in gate_problems({**DRAFT, "per_system_lines": LINES[:2] + LINES[3:]},
                                                                    rows, LABELS))
    one = [dict(LINES[0], line="please send the bank statement")] + LINES[1:]
    assert any("does not name both versions" in p for p in gate_problems({**DRAFT, "per_system_lines": one}, rows, LABELS))


def test_the_ai_never_sees_client_names_and_never_writes_them():
    rows = checklist_rows(SOURCES)
    shown = rows_for_ai(rows)
    assert not any(label in shown for label in LABELS.values())
    leaky = {**DRAFT, "body": DRAFT["body"] + "\nAlso the HDFC current account ending 4421 statement."}
    assert any("account name" in p for p in gate_problems(leaky, rows, LABELS))


def test_a_source_with_one_format_asks_for_a_digital_version():
    rows = checklist_rows([{"id": "o1", "kind": "other", "system": "paper"}])
    assert rows[0]["two_versions"] is False
    assert gate_problems({**DRAFT, "per_system_lines": [{"system_id": "o1", "line": "any digital version you have"}]},
                         rows, {}) == []
