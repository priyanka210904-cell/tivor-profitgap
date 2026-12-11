"""Step 1 reads a statement's period from two labelled lines ("Start Date : 1 Apr 2024" / "End Date : 31 Mar 2025").
An Indian bank's text download prints its period that way, with other dates in the same head: the day it was
downloaded ("Date : 2 Dec 2026") and "Opening Balance as on 1 Apr 2024". Code took every date of the head and read
1 Apr 2024 to 2 Dec 2026, so step 1's period check failed against the tester (J-2026-41D95A, 2026-12-02). Synthetic."""

from __future__ import annotations

from pg.intake.identify import find_period

HEAD = """Account Name       :   EXAMPLE TRADERS
Address            :   1 MAIN ROAD
Date               :   2 Dec 2026
Account Number     :   _00000012345678901
Opening Balance as on 1 Apr 2024        :   0.00
Start Date          :   1 Apr 2024
End Date            :   31 Mar 2025
Txn Date  Value Date  Description  Ref No./Cheque No.  Branch Code  Debit  Credit  Balance
20 Aug 2024  20 Aug 2024  BY TRANSFER  REF1  21620    20,000.00  20,000.00
4 Mar 2025  4 Mar 2025  POS RENT  REF2  16899  323.91    19,676.09"""


def lines(text: str) -> list[tuple[int, int, str]]:
    return [(0, i, t) for i, t in enumerate(text.splitlines(), 1)]


def test_the_labelled_start_and_end_are_the_period_not_the_download_date():
    assert find_period(lines(HEAD), "DMY") == ("2024-04-01", "2025-03-31", "printed_range")


def test_other_label_words_read_the_same_way():
    text = HEAD.replace("Start Date ", "Period From").replace("End Date   ", "Period To  ")
    assert find_period(lines(text), "DMY") == ("2024-04-01", "2025-03-31", "printed_range")


def test_a_start_without_an_end_falls_back_as_before():
    text = "\n".join(t for t in HEAD.splitlines() if not t.startswith("End Date"))
    assert find_period(lines(text), "DMY")[2] != "printed_range"


def test_an_end_before_the_start_is_not_a_period():
    text = HEAD.replace("31 Mar 2025", "31 Mar 2023")
    assert find_period(lines(text), "DMY") != ("2024-04-01", "2023-03-31", "printed_range")
