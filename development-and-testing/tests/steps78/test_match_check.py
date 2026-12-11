"""Sub-step 8a's tie checker (8a.2; spec C7 #29 §5; MATCH-T10, T11, T12, T17).

Each job is synthetic (S6): CSV originals are written to the job's `files/` folder and frozen exactly as step 6 does,
so every amount the checker uses is re-read at its locator in the original (N1). The locked step-8 matching is the
agreed output of engine 1 over the same job. Expected results come from the amounts the tests write.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import date, timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pg.compute import match_check as M
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical
from pg.freeze.store import freeze
from pg.labels.names import normalise
from pg.labels.registry import load_labels

LABELS_SCHEMA = pa.schema([("record_id", pa.string()), ("file_id", pa.string()), ("party_key", pa.string()),
                           ("category", pa.string()), ("label_source", pa.string()), ("tag", pa.string()),
                           ("hold", pa.string())])
D0 = date(2022, 3, 1)
NAMES = {"P1": "Pacific Foods LLC", "P2": "Pacific Foods Holdings LLC", "P3": "Unrelated Co"}


def _money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def _csv(rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue().encode("utf-8")


def _job(base, invoices, bank, holds=(), facts=(), ledger=None):
    """invoices: [(day, party, cents)] (negative = credit note); bank: [(day, party, cents, category)].
    ledger: None, or one customer's account ledger in the client's books (04 §6.3 `account_ledger`, printed Dr
    positive, opening 0.00) as {"party": "P1", "rows": [(day, debit_cents | None, credit_cents | None, description)]};
    its rows name the customer as printed, so the tie checker links them to it (match_check `_party_of_ledger`).
    With a ledger the labels carry step 7's full columns (pg.labels.step7), which ledger rows need.
    Writes the originals, freezes them, labels them, and returns the job folder."""
    srows, brows, srecs, brecs, labels, bal = [["invoice_no", "date", "customer", "amount"]], \
        [["date", "description", "amount", "balance"]], [], [], [], 0
    for n, (day, pk, cents) in enumerate(invoices, start=1):
        rid, d = f"F2-R{n:04d}", (D0 + timedelta(days=day)).isoformat()
        srows.append([f"INV-{n:04d}", d, NAMES[pk], _money(cents)])
        srecs.append({"record_id": rid, "seq": n, "locator": {"kind": "csv", "line": n + 1, "field": 4},
                      "printed": {"date": d, "amount": _money(cents)}, "flags": [], "invoice_no": f"INV-{n:04d}",
                      "date": d, "customer": NAMES[pk], "amount": _plain(cents),
                      "units_from_text": None, "lines": [{"qty": "1", "unit": "case", "rate": _plain(cents),
                                                         "value": _plain(cents), "description": "item"}]})
        labels.append({"record_id": rid, "file_id": "F2", "party_key": pk, "category": "n/a",
                       "label_source": "not_labelled", "tag": "V", "hold": "no"})
    for n, (day, pk, cents, cat, *narr) in enumerate(sorted(bank, key=lambda x: x[0]), start=1):
        rid, d = f"F1-R{n:04d}", (D0 + timedelta(days=day)).isoformat()
        bal += cents
        brows.append([d, narr[0] if narr else f"LINE {n} {NAMES[pk]}", _money(cents), _money(bal)])
        brecs.append({"record_id": rid, "seq": n, "locator": {"kind": "csv", "line": n + 1, "field": 3},
                      "printed": {"date": d, "amount": _money(cents), "balance": _money(bal)}, "flags": [], "date": d,
                      "description": narr[0] if narr else f"LINE {n}", "amount": _plain(cents), "group": None, "check_number": None,
                      "balance": _plain(bal)})
        labels.append({"record_id": rid, "file_id": "F1", "party_key": pk, "category": cat, "label_source": "test",
                       "tag": "V", "hold": "yes" if rid in holds else "no"})
    lrecs, lcontrols = [], None
    if ledger:
        lrows = [["Ledger", NAMES[ledger["party"]]], ["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"],
                 ["", "Opening Balance", "", "", "0.00", ""]]
        run = tot_d = tot_c = 0
        for n, (day, dr, cr, desc) in enumerate(ledger["rows"], start=1):
            rid, d = f"F3-R{n:04d}", (D0 + timedelta(days=day)).isoformat()
            lrows.append([d, NAMES[ledger["party"]], "Journal", str(n), _money(dr) if dr else "", _money(cr) if cr else ""])
            run, tot_d, tot_c = run + (dr or 0) - (cr or 0), tot_d + (dr or 0), tot_c + (cr or 0)
            lrecs.append({"record_id": rid, "seq": n, "date": d, "voucher_type": "Journal", "voucher_no": str(n),
                          "ref": None, "party": NAMES[ledger["party"]], "description": desc,
                          "debit": _plain(dr) if dr else None, "credit": _plain(cr) if cr else None,
                          "is_composite": False, "parent_record_id": None, "flags": [],
                          "locator": {"kind": "csv", "line": len(lrows), "field": 5 if dr else 6},
                          "printed": {"date": d, "voucher_type": "Journal", "voucher_no": str(n),
                                      "party": NAMES[ledger["party"]],
                                      **({"debit": _money(dr)} if dr else {}), **({"credit": _money(cr)} if cr else {})}})
            labels.append({"record_id": rid, "file_id": "F3", "party_key": "", "category": "n/a",
                           "label_source": "test", "tag": "V", "hold": "no"})
        lrows.append(["", "Closing Balance", "", "", _money(run), ""])
        lcontrols = {"balance_side_positive": "Dr", "opening_balance": "0.00", "closing_balance": _plain(run),
                     "total_debit": _plain(tot_d), "total_credit": _plain(tot_c),
                     "ledger_name": {"printed": NAMES[ledger["party"]], "locator": {"kind": "csv", "line": 1, "field": 2}}}
    (base / "files").mkdir(parents=True)
    (base / "step7").mkdir()
    docs = {"F1": ("bank.csv", _csv(brows)), "F2": ("sales.csv", _csv(srows))}
    if ledger:
        docs["F3"] = ("ledger.csv", _csv(lrows))
    for doc, data in docs.values():
        (base / "files" / doc).write_bytes(data)
    (base / "job.json").write_text(json.dumps({"job_id": "J-C", "job_code": "J-C", "country": "US", "currency": "USD",
                                               "fy_start_month": 1}), encoding="utf-8")

    def env(fid, dt, recs, controls=None):
        doc, data = docs[fid]
        return {"file_id": fid, "doc": doc, "doc_type": dt, "status": "extracted",
                "file_sha256": hashlib.sha256(data).hexdigest(), "currency": "USD", "records": recs,
                "controls": controls or {}}
    envs = [env("F1", "bank_statement", brecs), env("F2", "sales_register", srecs)]
    if ledger:
        envs.append(env("F3", "account_ledger", lrecs, lcontrols))
    freeze(base / "step6" / "fact_store" / "v1", envs, job_id="J-C", trust={e["file_id"]: "single" for e in envs})
    if ledger:
        from pg.labels.step7 import LABELS_SCHEMA as FULL
        rows = [dict(r, account_class="n/a", as_at="", feeds="yes", bank_account="main" if r["file_id"] == "F1" else "")
                for r in labels]
        pq.write_table(pa.Table.from_pylist(sorted(rows, key=lambda r: r["record_id"]), schema=FULL),
                       base / "step7" / "labels.parquet")
    else:
        pq.write_table(pa.Table.from_pylist(sorted(labels, key=lambda r: r["record_id"]), schema=LABELS_SCHEMA),
                       base / "step7" / "labels.parquet")
    reg = load_labels()
    canonical.write(base / "step7" / "names.json", [{"party_key": k, "name_as_printed": v, "normalised": normalise(v, reg)}
                                                    for k, v in NAMES.items()])
    (base / "facts.json").write_text(json.dumps(list(facts)), encoding="utf-8")
    return base


def _plain(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def _book(job):
    inputs = load_inputs(job)
    p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    assert canonical.dumps(p1) == canonical.dumps(p2)          # the locked step-8 output both engines agree on
    return M.load_book(job, engine_payload=p1)


def _match(receipt, invoices, allocation="all_full", deductions=(), link=None):
    return {"receipt_id": receipt, "outcome": "match", "reasoning_tpl": "x", "evidence": [{"kind": "record", "ref": receipt}],
            "match": {"invoice_ids": list(invoices), "allocation": allocation,
                      "deductions": [{"record_id": r, "kind": k} for r, k in deductions],
                      "party_link_fact_id": link, "situation": ["bundled_payment"]}}


# A 100.00 and B 50.00 to P1, a credit note C of 5.00 to P1, E 79.00 to P1, F 150.00 to P2;
# bank: R1 145.00 from P1, R2 144.00 from P1, a 1.00 bank charge, R4 150.00 from P3 (none of them ties in passes 1-3)
INV = [(0, "P1", 10_000), (1, "P1", 5_000), (2, "P1", -500), (3, "P1", 7_900), (4, "P2", 15_000)]
BANK = [(10, "P1", 14_500, "customer_receipts"), (11, "P1", 14_400, "customer_receipts"),
        (12, "P1", -100, "bank_charges"), (13, "P3", 15_000, "customer_receipts")]


@pytest.fixture()
def book(tmp_path):
    return _book(_job(tmp_path, INV, BANK))


def test_the_sample_payments_are_unmatched_after_passes_1_to_3(book) -> None:
    assert book.matching["unmatched_receipts"] == ["F1-R0001", "F1-R0002", "F1-R0004"]


def test_a_bundle_with_a_credit_note_that_ties_is_accepted_with_no_amounts(book) -> None:
    out = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")])])
    assert out["passed"] and out["refused"] == []
    assert out["accepted"] == [{"receipt_id": "F1-R0001", "invoice_ids": ["F2-R0001", "F2-R0002"],
                                "allocation": "all_full", "deduction_ids": ["F2-R0003"], "party_link_fact_id": None,
                                "source": "proposal", "proposal_id": "MP-0001", "question_id": None}]


def test_matchT10_one_cent_off_is_refused_and_the_whole_submission_fails(book) -> None:
    out = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")]),
                         _match("F1-R0002", ["F2-R0004"])])                  # 144.00 is not E's 79.00
    assert [(x["receipt_id"], x["status"], x["reason"]) for x in out["items"]] == \
        [("F1-R0001", "accepted", None), ("F1-R0002", "refused", "MATCH_NOT_TIED")]
    assert out["passed"] is False and out["accepted"] == []                 # D2 (a): nothing is kept


def test_last_partial_ties_and_a_full_last_invoice_is_misstated(book) -> None:
    ok = M.check(book, [_match("F1-R0002", ["F2-R0001", "F2-R0004"], allocation="last_partial")])    # 144 = 100 + 44 of 79
    assert ok["passed"]
    bad = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], allocation="last_partial",
                                deductions=[("F2-R0003", "credit_note")])])                        # rest = 50 = B
    assert (bad["passed"], bad["refused"][0]["reason"]) == (False, "MATCH_ALLOCATION_MISSTATED")


@pytest.mark.parametrize("deduction, reason", [
    (("F9-R0001", "credit_note"), "MATCH_DEDUCTION_NOT_RECORD"),            # an invented "short payment"
    (("F1-R0002", "bank_charge"), "MATCH_DEDUCTION_WRONG_KIND"),            # a bank money-IN line named as a charge
    (("F2-R0003", "bank_charge"), "MATCH_DEDUCTION_WRONG_KIND"),            # a credit note named as a charge
    (("F2-R0003", "fx_difference"), "MATCH_CURRENCY_NO_RECORD"),            # D15 (b): later phase
])
def test_matchT11_a_deduction_must_be_a_record_of_its_kind(book, deduction, reason) -> None:
    out = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[deduction])])
    assert out["refused"][0]["reason"] == reason


def test_a_bank_charge_line_can_be_a_deduction(book) -> None:
    out = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], allocation="last_partial",
                                deductions=[("F1-R0003", "bank_charge")])])                        # 146 = 100 + 46 of 50
    assert out["passed"]


def test_matchT12_one_deduction_twice_or_one_invoice_overdrawn_is_refused(book) -> None:
    twice = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")]),
                           _match("F1-R0002", ["F2-R0004"], allocation="last_partial",
                                  deductions=[("F2-R0003", "credit_note")])])
    assert twice["refused"][0]["reason"] == "MATCH_DEDUCTION_REUSED"
    over = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")]),
                          _match("F1-R0002", ["F2-R0001", "F2-R0004"], allocation="last_partial")])
    assert over["refused"][0]["reason"] == "MATCH_INVOICE_OVERDRAWN"       # A was paid in full by the first


def test_matchT17_a_held_or_part_paid_receipt_is_not_eligible(tmp_path) -> None:
    held = _book(_job(tmp_path / "held", INV, BANK, holds={"F1-R0001"}))   # open X-17 question or an advance
    out = M.check(held, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")])])
    assert out["refused"][0]["reason"] == "MATCH_RECEIPT_NOT_ELIGIBLE"
    part = _book(_job(tmp_path / "part", [(0, "P1", 10_000)], [(10, "P1", 4_000, "customer_receipts")]))
    assert part.matching["matches"][0]["pass"] == "partial"                 # pass 3: Q3b decision 2, never reopened
    out = M.check(part, [_match("F1-R0001", ["F2-R0001"], allocation="last_partial")])
    assert out["refused"][0]["reason"] == "MATCH_RECEIPT_NOT_ELIGIBLE"


def test_an_ambiguous_payment_is_not_eligible(tmp_path) -> None:
    amb = _book(_job(tmp_path, [(0, "P1", 10_000), (1, "P1", 10_000)], [(10, "P1", 10_000, "customer_receipts")]))
    assert amb.matching["ambiguous_receipts"]
    out = M.check(amb, [_match("F1-R0001", ["F2-R0001"])])
    assert out["refused"][0]["reason"] == "MATCH_RECEIPT_NOT_ELIGIBLE"      # it goes to a person (D3), not to 8a


def test_another_partys_invoice_needs_a_confirmed_link_fact(tmp_path) -> None:
    fact = {"fact_id": "F-0901", "kind": "alias", "subject": NAMES["P3"], "value": {"type": "text", "v": NAMES["P2"]},
            "status": "active", "recorded_by": "00000000-0000-4000-8000-000000000002"}
    no_fact = _book(_job(tmp_path / "a", INV, BANK))
    assert M.check(no_fact, [_match("F1-R0004", ["F2-R0005"], link="F-0901")])["refused"][0]["reason"] == \
        "MATCH_PARTY_UNLINKED"
    unconfirmed = _book(_job(tmp_path / "b", INV, BANK, facts=[dict(fact, recorded_by=None)]))
    assert M.check(unconfirmed, [_match("F1-R0004", ["F2-R0005"], link="F-0901")])["refused"][0]["reason"] == \
        "MATCH_PARTY_UNLINKED"
    linked = _book(_job(tmp_path / "c", INV, BANK, facts=[fact]))
    assert M.check(linked, [_match("F1-R0004", ["F2-R0005"], link="F-0901")])["passed"]


def test_more_than_five_invoices_are_refused(tmp_path) -> None:
    inv = [(n, "P1", 1_000) for n in range(6)]
    b = _book(_job(tmp_path, inv, [(10, "P1", 6_100, "customer_receipts")]))
    out = M.check(b, [_match("F1-R0001", [f"F2-R{n:04d}" for n in range(1, 7)])])
    assert out["refused"][0]["reason"] == "MATCH_TOO_MANY_INVOICES"


def test_an_amount_the_original_no_longer_shows_is_refused(tmp_path) -> None:
    job = _job(tmp_path, INV, BANK)
    b = _book(job)
    (job / "files" / "sales.csv").write_bytes((job / "files" / "sales.csv").read_bytes() + b"tampered\n")
    out = M.check(b, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")])])
    assert out["refused"][0]["reason"] == "LOCATOR_MISMATCH"


def test_an_id_the_task_was_not_served_is_refused(book) -> None:
    out = M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")])],
                  served={"F1-R0001", "F2-R0001", "F2-R0002"})
    assert (out["refused"][0]["reason"], "F2-R0003" in out["refused"][0]["detail"]) == ("SCHEMA", True)


def test_an_unclear_item_with_a_set_that_does_not_tie_is_refused(book) -> None:
    good = {"set_key": "S1", "invoice_ids": ["F2-R0001", "F2-R0002"], "allocation": "all_full",
            "deductions": [{"record_id": "F2-R0003", "kind": "credit_note"}]}
    item = {"receipt_id": "F1-R0001", "outcome": "unclear", "reasoning_tpl": "x", "evidence": [],
            "unclear": {"candidate_sets": [good], "missing_record_tpl": ""}}
    out = M.check(book, [item])
    assert out["passed"] and out["items"][0]["candidate_sets"][0]["invoice_ids"] == ["F2-R0001", "F2-R0002"]
    bad = dict(item, unclear={"candidate_sets": [dict(good, deductions=[])], "missing_record_tpl": ""})
    assert M.check(book, [bad])["refused"][0]["reason"] == "MATCH_NOT_TIED"


def test_nothing_is_written_by_a_check(book, tmp_path) -> None:
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()}
    M.check(book, [_match("F1-R0001", ["F2-R0001", "F2-R0002"], deductions=[("F2-R0003", "credit_note")])])
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*") if p.is_file()} == before


def test_an_ambiguous_payment_may_only_get_a_recommendation(tmp_path) -> None:
    """Spec §7.2 item 4: the AI recommends one of code's combinations for an ambiguous payment; it never matches it
    and never adds sets of its own."""
    amb = _book(_job(tmp_path, [(0, "P1", 10_000), (1, "P1", 10_000)], [(10, "P1", 10_000, "customer_receipts")]))
    recommend = {"receipt_id": "F1-R0001", "outcome": "unclear", "reasoning_tpl": "x", "evidence": [],
                 "unclear": {"candidate_sets": [], "missing_record_tpl": ""}}
    assert M.check(amb, [recommend])["passed"]
    own = dict(recommend, unclear={"candidate_sets": [{"set_key": "S1", "invoice_ids": ["F2-R0001"],
                                                       "allocation": "all_full", "deductions": []}],
                                   "missing_record_tpl": ""})
    assert M.check(amb, [own])["refused"][0]["reason"] == "MATCH_RECEIPT_NOT_ELIGIBLE"
