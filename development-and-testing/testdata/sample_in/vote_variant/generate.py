"""The Indian sample's vote variant (part B5, owner 2026-10-27): the same files, facts and answer key as
`development-and-testing/testdata/sample_in`, but a label-memory seed without three of its payees, so step 7's vote of three fresh sessions,
its person queue and the person vote (D-63) run on the Indian set. Everything here is made up (CLAUDE.md S6).

Recorded answers (all synthetic): Annapurna Traders (PK-0001) and Swift Logistics (PK-0013) get unanimous votes;
Sunrise Estates (PK-0012) gets a split category vote (rent, rent, professional fees) and a split person vote (yes, no,
no), so both become person questions; the person answers rent and "a business". Annapurna Traders and Swift Logistics
are above the money threshold with a label from the vote only, so they also go to the person (04 §9.2 step 5), who
confirms the voted category. Every final category equals the one
the sample's key holds, so `key.json` is unchanged and still the truth for this variant.

Owner answer 5c (2026-11-27): the packing-credit lender (Packing Credit A/c, PK-0006) is voted on and asked too, as in
the sample itself: its "PC repayment" lines don't say PRINCIPAL. The votes and the person say loan principal repaid.

Writes, next to this file: label_memory_seed.json and replay/ (the label votes, person votes and answers of this
variant; the label tester and compute tester are the sample's own). Deterministic.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent
LEFT_OUT = {"Annapurna Traders", "Swift Logistics", "Sunrise Estates"}
PERSON = "00000000-0000-4000-8000-000000000002"
LENDER = {"PK-0006": "loan_principal_repaid"}   # owner answer 5c: unclear lender wording is voted on and asked
VOTES = {1: {"PK-0001": "customer_receipts", "PK-0012": "rent", "PK-0013": "freight_out"} | LENDER,
         2: {"PK-0001": "customer_receipts", "PK-0012": "rent", "PK-0013": "freight_out"} | LENDER,
         3: {"PK-0001": "customer_receipts", "PK-0012": "professional_fees", "PK-0013": "freight_out"} | LENDER}
QUOTES = {"PK-0001": "Annapurna Traders", "PK-0006": "Packing Credit A/c", "PK-0012": "Sunrise Estates",
          "PK-0013": "Swift Logistics"}
PERSON_VOTES = {1: {"Sunrise Estates": "yes"}, 2: {}, 3: {}}


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    seed = json.loads((SAMPLE / "label_memory_seed.json").read_text(encoding="utf-8"))
    dump(HERE / "label_memory_seed.json", {"client": [r for r in seed["client"] if r["name"] not in LEFT_OUT],
                                           "cross_client": seed["cross_client"]})
    for v, votes in VOTES.items():
        dump(HERE / "replay" / f"label_vote_{v}.json", {
            "task_kind": f"label_vote_{v}", "note": "Recorded stand-in for a fresh AI session (synthetic; part B5).",
            "submission": {"votes": [{"party_key": pk, "category": c, "reason_quote": QUOTES[pk]}
                                     for pk, c in sorted(votes.items())],
                           "basis": "Each category follows from the counterparty name quoted.",
                           "model_self_report": "replay-fixture", "canaries_seen": []}})
        dump(HERE / "replay" / f"person_vote_{v}.json", {
            "task_kind": f"person_vote_{v}",
            "note": "Recorded person votes (synthetic; part B5), keyed by the payee's printed name; every payee not "
                    "listed is answered 'no'.",
            "submission": {"by_name": PERSON_VOTES[v], "default": "no", "basis": "The payee names as printed.",
                           "model_self_report": "recorded-replay", "canaries_seen": []}})
    dump(HERE / "replay" / "label_answers.json", {
        "note": "Recorded person decisions on the label queue (synthetic; part B5).", "decided_by": PERSON,
        "answers": [{"party_key": "PK-0001", "category": "customer_receipts", "reason": None},
                    {"party_key": "PK-0006", "category": "loan_principal_repaid", "reason": None},
                    {"party_key": "PK-0012", "category": "rent", "reason": None},
                    {"party_key": "PK-0013", "category": "freight_out", "reason": None},
                    {"party_key": "PK-0012", "is_person": "no"}]})
    for name in ("label_test.json", "compute_test.json"):
        shutil.copyfile(SAMPLE / "replay" / name, HERE / "replay" / name)


if __name__ == "__main__":
    main()
