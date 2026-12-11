"""Planted cases for sub-step 8a (spec C7 #29 §9; MATCH-T01, T02, T03, T04, T05). Synthetic data only (S6).

Each case is a tiny job (invoices and bank lines in the form of development-and-testing/tests/steps78/test_match_check.py `_job`: day offset,
party, amount in integer cents), the proposal a correct AI would make, and the answer key. The key is worked out
here in integer cents from the planted amounts alone, never by the code under test (CLAUDE.md §4.4):

    deductions    each adds its amount to what was paid: a credit note printed -5.00 adds 5.00; a ledger row
                  (tax withheld) adds the amount printed on its debit or credit side
    all_full      every listed invoice's open amount becomes 0
    last_partial  rest = receipt + deductions - (open of every invoice but the last); the last invoice keeps
                  open - rest
    collections   customer collections of the year rise by the receipt's amount once it is matched

Run `python development-and-testing/testdata/match_planted/generate.py` to write cases.json; the test checks the file is what this writes.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALIAS = {"fact_id": "F-0901", "kind": "alias", "subject": "Unrelated Co",
         "value": {"type": "text", "v": "Pacific Foods Holdings LLC"}, "status": "active",
         "recorded_by": "00000000-0000-4000-8000-000000000002"}


def _key(case: dict) -> dict:
    inv = {f"F2-R{n:04d}": cents for n, (_, _, cents) in enumerate(case["invoices"], start=1)}
    bank = {f"F1-R{n:04d}": cents for n, (_, _, cents, *_) in enumerate(sorted(case["bank"], key=lambda b: b[0]),
                                                                          start=1)}
    led = {f"F3-R{n:04d}": (dr or cr) for n, (_, dr, cr, _) in enumerate((case.get("ledger") or {}).get("rows", []),
                                                                         start=1)}
    p = case["proposal"]
    paid = bank[p["receipt"]] + sum(led[d] if d in led else -inv[d] for d, _ in p["deductions"])
    opens = [inv[i] for i in p["invoices"]]
    if p["allocation"] == "all_full":
        assert paid == sum(opens), case["id"]
        after = {i: 0 for i in p["invoices"]}
    else:
        rest = paid - sum(opens[:-1])
        assert 0 < rest < opens[-1], case["id"]
        after = {i: 0 for i in p["invoices"][:-1]} | {p["invoices"][-1]: opens[-1] - rest}
    return {"receipt": p["receipt"], "open_after_cents": after, "collections_delta_cents": bank[p["receipt"]]}


CASES = [
    {"id": "bundle_with_credit_note", "test": "MATCH-T01",
     "about": "R1 145.00 pays A 100.00 and B 50.00 less the credit note C 5.00",
     "invoices": [[0, "P1", 10_000], [1, "P1", 5_000], [2, "P1", -500]],
     "bank": [[10, "P1", 14_500, "customer_receipts"]], "facts": [],
     "proposal": {"receipt": "F1-R0001", "invoices": ["F2-R0001", "F2-R0002"], "allocation": "all_full",
                  "deductions": [["F2-R0003", "credit_note"]], "link": None}},
    {"id": "tds_withheld_from_a_ledger_row", "test": "MATCH-T02",
     "about": "R1 900.00 pays A 600.00 and B 400.00; the customer withheld 100.00 tax, a credit in its ledger",
     "invoices": [[0, "P1", 60_000], [1, "P1", 40_000]],
     "bank": [[10, "P1", 90_000, "customer_receipts"]], "facts": [],
     "ledger": {"party": "P1", "rows": [[0, 60_000, None, "Sales A"], [1, 40_000, None, "Sales B"],
                                        [10, None, 90_000, "Received"], [10, None, 10_000, "TDS deducted"]]},
     "proposal": {"receipt": "F1-R0001", "invoices": ["F2-R0001", "F2-R0002"], "allocation": "all_full",
                  "deductions": [["F3-R0004", "tds_withheld"]], "link": None}},
    {"id": "last_partial", "test": "MATCH-T03",
     "about": "R1 144.00 pays A 100.00 in full and part of E 79.00",
     "invoices": [[0, "P1", 10_000], [3, "P1", 7_900]],
     "bank": [[11, "P1", 14_400, "customer_receipts"]], "facts": [],
     "proposal": {"receipt": "F1-R0001", "invoices": ["F2-R0001", "F2-R0002"], "allocation": "last_partial",
                  "deductions": [], "link": None}},
    {"id": "routed_through_alias", "test": "MATCH-T04",
     "about": "R1 150.00 from Unrelated Co pays F 150.00 of Pacific Foods Holdings LLC; a confirmed alias links them",
     "invoices": [[4, "P2", 15_000]],
     "bank": [[13, "P3", 15_000, "customer_receipts"]], "facts": [ALIAS],
     "proposal": {"receipt": "F1-R0001", "invoices": ["F2-R0001"], "allocation": "all_full", "deductions": [],
                  "link": "F-0901"}},
    {"id": "capped_exact_set_beyond_the_cut", "test": "MATCH-T05",
     "about": "fourteen open invoices; R1 777.77 is paid exactly by the two latest (333.33 + 444.44), which the "
              "12-invoice limit cut off",
     "invoices": [[d, "P1", 100] for d in range(12)] + [[12, "P1", 33_333], [13, "P1", 44_444]],
     "bank": [[20, "P1", 77_777, "customer_receipts"]], "facts": [],
     "proposal": {"receipt": "F1-R0001", "invoices": ["F2-R0013", "F2-R0014"], "allocation": "all_full",
                  "deductions": [], "link": None}},
]


def build() -> bytes:
    out = [dict(c, key=_key(c)) for c in CASES]
    return (json.dumps(out, indent=1, sort_keys=True) + "\n").encode("utf-8")


if __name__ == "__main__":
    (HERE / "cases.json").write_bytes(build())
