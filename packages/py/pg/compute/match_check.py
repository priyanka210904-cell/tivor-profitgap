"""Sub-step 8a's tie checker (spec C7 #29 §5; 8a.2): does a proposed invoice-to-payment match tie exactly?

    book = load_book(job_dir)                       # the locked records, labels, facts and step 8's locked matching
    out = check(book, items, served=ids)            # items: `match_proposals.v1` items (no amounts in them)

Pure code over the frozen records and the locked step-8 output. It is a validator, not a third engine: it decides only
whether each proposal ties, and builds nothing (no record, no figure; spec §5.2 item 9). Every amount is read from
the frozen records and re-read at its locator in the original file (N1); a mismatch refuses (`LOCATOR_MISMATCH`).

The tie (§5.1): R = the receipt, D = the deductions' amounts (always added), O(i) = an invoice's open amount in the
locked step-8 output after passes 1-3, reduced by the proposals already accepted in this check (applied in receipt
order, §5.2 item 8).
  all_full      R + D = O(I1) + ... + O(In), exactly;
  last_partial  rest = R + D - (O(I1) + ... + O(In-1)), and 0 < rest < O(In) (rest = O(In) is mis-stated: all_full).

Each refusal has one reason code from the approved closed list (§5.3). Where the spec is silent, the reading this
module follows is in `READINGS` (listed for the owner in build/PROGRESS.md).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from pg.compute.inputs import latest_fact_store, load_inputs
from pg.core import canonical
from pg.freeze.locator import OriginalReader
from pg.freeze.store import inventory_ids_of, load_manifest, read_records
from pg.labels.names import normalise
from pg.labels.registry import load_labels

ZERO = Decimal(0)

CODES = ("MATCH_NOT_TIED", "MATCH_DEDUCTION_NOT_RECORD", "MATCH_DEDUCTION_WRONG_KIND", "MATCH_DEDUCTION_REUSED",
         "MATCH_INVOICE_OVERDRAWN", "MATCH_PARTY_UNLINKED", "MATCH_CURRENCY_NO_RECORD", "MATCH_RECEIPT_NOT_ELIGIBLE",
         "MATCH_TOO_MANY_INVOICES", "MATCH_ALLOCATION_MISSTATED", "LOCATOR_MISMATCH", "SCHEMA")

READINGS = (
    "A receipt is eligible only when the locked step-8 output lists it as unmatched and not ambiguous (a capped "
    "receipt a later pass matched, a part payment included, is not: Q3b decision 2).",
    "An ambiguous payment (two code combinations fit) may appear only as an `unclear` item with no sets of its own: "
    "the AI recommends one of code's combinations, never proposes a match (spec §7.2 item 4).",
    "An id the task was not served, or an invoice id that is not a sales invoice, is a shape error (`SCHEMA`, 04 §2.6 "
    "'every id cited is in the served slice'); an invoice outside the job's periods is `MATCH_RECEIPT_NOT_ELIGIBLE` "
    "(spec MATCH-T17).",
    "A deduction dated outside 7 days before to 180 days after every one of the proposal's invoices is "
    "`MATCH_DEDUCTION_WRONG_KIND` (it does not relate to these invoices).",
    "A deduction's party is its label's party key; for a ledger row with none, the party its printed name has in "
    "step 7's names; with neither it cannot be linked (`MATCH_PARTY_UNLINKED`).",
    "A link fact counts when it is active, recorded by a person, of kind alias or related_party, and joins the two "
    "parties: an alias whose two names are the two parties, or a related party that is one of them.",
    "`unclear` candidate sets are checked against the open amounts after every accepted proposal of the submission; "
    "they are not applied (a person answers them).",
)


class MatchCheckError(ValueError):
    pass


@dataclass
class Rec:
    record_id: str
    file_id: str
    doc_type: str                 # bank | sales | ledger | gl (as the engines' record table, CONTRACT §2.1)
    date: date
    amount: Decimal               # unsigned
    direction: str                # in | out
    party_key: str
    printed_key: str              # the printed field holding the amount
    printed: str | None
    locator: dict
    party_name: str = ""          # the printed party or customer (a ledger row with no label party is linked by it)
    invoice_no: str = ""          # a sales row's invoice number, as printed (for the question's words)
    description: str = ""         # the narration as printed (bank and ledger description, general-ledger memo): client
                                  # text, served to 8a wrapped as a client document (W11), never followed
    inventory_ids: tuple = ()     # the cells of the original the record was read from (04 §6.2; PDF, Word, Excel)


@dataclass
class Book:
    records: dict[str, Rec]
    matching: dict[str, Any]                         # the locked step-8 matching block
    open_amounts: dict[str, Decimal]
    all_range: tuple[date, date]
    window: tuple[int, int]                          # days before the invoice, days after (the exact-match window)
    max_invoices: int
    party_names: dict[str, str]                      # party key -> normalised name
    facts: list[dict]
    reader: Any
    currency: str
    locked: set[str] = field(default_factory=set)    # receipts and invoices of every locked match


def _rec(f: dict, r: dict, lab: dict) -> Rec:
    kind, printed = f["doc_type"], json.loads(r["printed_json"])
    if kind == "bank_statement" or (kind == "account_ledger" and lab.get("account_class") == "bank"):
        if kind == "bank_statement":
            signed, key = r["amount"], "amount"
        else:
            signed = (r["debit"] or ZERO) - (r["credit"] or ZERO)
            key = "debit" if r["debit"] is not None else "credit"
        doc = "bank"
    elif kind == "sales_register":
        signed, key, doc = r["amount"], "amount", "sales"
    elif kind in ("account_ledger", "general_ledger"):
        if kind == "general_ledger":
            signed, key = r["amount"], "amount"
        else:
            signed = (r["debit"] or ZERO) - (r["credit"] or ZERO)
            key = "debit" if r["debit"] is not None else "credit"
        doc = "ledger" if kind == "account_ledger" else "gl"
    else:
        signed, key, doc = r.get("amount") or ZERO, "amount", kind
    return Rec(r["record_id"], f["file_id"], doc, r["date"], abs(signed), "in" if signed >= 0 else "out",
               lab.get("party_key") or "", key, printed.get(key), json.loads(r["locator_json"]),
               r.get("party") or r.get("customer") or "", r.get("invoice_no") or "",
               r.get("description") or r.get("memo") or "", tuple(inventory_ids_of(r)))


def base_versions(job_dir: Path) -> list[Path]:
    """Model versions in order, without those sub-step 8a's own rebuild made."""
    own = job_dir / "step8a" / "rebuilt_versions.json"
    skip = set(canonical.read(own)) if own.exists() else set()
    return [v for v in sorted((job_dir / "step8" / "efm").glob("v*"), key=lambda p: int(p.name[1:]))
            if int(v.name[1:]) not in skip]


def load_book(job_dir: Path, *, engine_payload: dict | None = None, originals_dir: Path | None = None) -> Book:
    """Everything the check reads, from the job's locked data and step 8's locked output (the agreed engine payload
    of the base model version unless one is given: the latest one sub-step 8a's own rebuild did not make, listed in
    `step8a/rebuilt_versions.json`; so a round's own matches are never taken as given, while a version step 8 built
    from a person's answers is the base of a second round)."""
    import pyarrow.parquet as pq
    inputs = load_inputs(job_dir)
    store = latest_fact_store(job_dir)
    labels = {x["record_id"]: x for x in pq.read_table(job_dir / "step7" / "labels.parquet").to_pylist()}
    records: dict[str, Rec] = {}
    for f in load_manifest(store)["files"]:
        for r in read_records(store / "records" / f"{f['file_id']}.parquet"):
            if r.get("is_composite"):
                continue                               # an "(as per details)" voucher: only its parts carry money
            if "date" not in r:
                continue                               # a statement line (financial_statements, balance sheet, P&L,
                                                       # trial balance) is dated by its period, not a payment or an
                                                       # invoice: nothing to match (seed run J-2026-RIL001, 2026-11-26)
            records[r["record_id"]] = _rec(f, r, labels.get(r["record_id"], {}))
    if engine_payload is None:
        versions = base_versions(job_dir)
        if not versions:
            raise MatchCheckError("step 8 has built no model version")
        engine_payload = canonical.read(versions[-1] / "engine_payload.json")
    m = engine_payload["matching"]
    names = canonical.read(job_dir / "step7" / "names.json")
    s = inputs.matching
    return Book(records=records, matching=m,
                open_amounts={o["invoice_id"]: Decimal(o["open_amount"]) for o in m["open_invoices"]},
                all_range=inputs.all_range, window=(s.exact_days_before_invoice, s.exact_days_after_invoice),
                max_invoices=s.max_invoices_per_receipt,
                party_names={n["party_key"]: n.get("normalised") or n["name_as_printed"] for n in names},
                facts=json.loads((job_dir / "facts.json").read_text(encoding="utf-8")),
                reader=OriginalReader(store, originals_dir or job_dir / "files"), currency=inputs.currency,
                locked={x["receipt_id"] for x in m["matches"]} | {i for x in m["matches"] for i in x["invoice_ids"]})


class _Refuse(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code, self.detail = code, detail


def _linked(book: Book, a: str, b: str, fact_id: str | None) -> bool:
    if a == b:
        return True
    if not fact_id:
        return False
    fact = next((x for x in book.facts if x.get("fact_id") == fact_id), None)
    if fact is None or fact.get("status") != "active" or not fact.get("recorded_by") \
            or fact.get("kind") not in ("alias", "related_party"):
        return False
    reg = load_labels()
    na, nb = book.party_names.get(a), book.party_names.get(b)
    named = normalise(str((fact.get("value") or {}).get("v", "")), reg)
    if fact["kind"] == "alias":
        return {normalise(str(fact.get("subject", "")), reg), named} == {na, nb}
    return named in (na, nb)


class _Run:
    def __init__(self, book: Book, served: set[str] | None) -> None:
        self.book, self.served = book, served
        self.open = dict(book.open_amounts)
        self.used_deductions: set[str] = set()
        self.accepted_ids: set[str] = set()     # receipts and invoices of the proposals accepted so far

    def money(self, rid: str, role: str) -> Rec:
        r = self.book.records.get(rid)
        if r is None:
            raise _Refuse("MATCH_DEDUCTION_NOT_RECORD" if role == "deduction" else "SCHEMA",
                          f"{rid} is not a frozen record")
        if self.served is not None and rid not in self.served:
            raise _Refuse("SCHEMA", f"{rid} was not served to this task")
        seen = self.book.reader.reread(r.file_id, r.locator, r.printed, list(r.inventory_ids))
        if seen is None or seen != r.printed:
            raise _Refuse("LOCATOR_MISMATCH", f"{rid}: the original does not show the frozen amount")
        return r

    def receipt(self, rid: str, *, recommend_only: bool = False) -> Rec:
        """`recommend_only`: an `unclear` item with no sets of its own, which is how the AI recommends one of code's
        combinations for an ambiguous payment (spec §7.2 item 4: a recommendation, never a match)."""
        m = self.book.matching
        ambiguous = {a["receipt_id"] for a in m.get("ambiguous_receipts", [])}
        if rid not in set(m["unmatched_receipts"]) or rid in self.accepted_ids or (rid in ambiguous and not recommend_only):
            raise _Refuse("MATCH_RECEIPT_NOT_ELIGIBLE", f"{rid} is not an unmatched receipt this item may propose for")
        return self.money(rid, "receipt")

    def tie(self, r: Rec, s: dict) -> tuple[list[str], list[str], dict[str, Decimal]]:
        """Check one set (`match` or an `unclear` candidate set) against the current open amounts. Returns the invoice
        ids, the deduction ids and the open amounts it would leave; raises _Refuse."""
        b = self.book
        ids = list(s["invoice_ids"])
        if not ids or len(ids) > b.max_invoices:
            raise _Refuse("MATCH_TOO_MANY_INVOICES", f"{len(ids)} invoices (at most {b.max_invoices})")
        if len(set(ids)) != len(ids):
            raise _Refuse("SCHEMA", "an invoice is listed twice")
        invs = []
        for iid in ids:
            inv = self.money(iid, "invoice")
            if inv.doc_type != "sales" or inv.direction != "in":
                raise _Refuse("SCHEMA", f"{iid} is not an invoice")
            if not b.all_range[0] <= inv.date <= b.all_range[1]:
                raise _Refuse("MATCH_RECEIPT_NOT_ELIGIBLE", f"{iid} is outside the job's periods")   # spec MATCH-T17
            if self.open.get(iid, ZERO) <= 0:
                raise _Refuse("MATCH_INVOICE_OVERDRAWN", f"{iid} has nothing open")
            if not _linked(b, r.party_key, inv.party_key, s.get("party_link_fact_id")):
                raise _Refuse("MATCH_PARTY_UNLINKED", f"{iid} belongs to another party with no confirmed link")
            invs.append(inv)
        total_d, dids = ZERO, []
        for d in s.get("deductions") or []:
            rec = self.money(d["record_id"], "deduction")
            if d["kind"] == "fx_difference":
                raise _Refuse("MATCH_CURRENCY_NO_RECORD", "matching across currencies is left to a later phase (D15)")
            allowed = {"credit_note": rec.doc_type == "sales" and rec.direction == "out",
                       "bank_charge": rec.doc_type == "bank" and rec.direction == "out",
                       "tds_withheld": rec.doc_type in ("ledger", "gl"),
                       "discount_allowed": rec.doc_type in ("ledger", "gl"),
                       "claim_or_debit_note": rec.doc_type in ("ledger", "gl", "sales")}
            if not allowed.get(d["kind"], False):
                raise _Refuse("MATCH_DEDUCTION_WRONG_KIND", f"{rec.record_id} is not a {d['kind']} record")
            lo, hi = b.window
            if not any(inv.date - timedelta(days=lo) <= rec.date <= inv.date + timedelta(days=hi) for inv in invs):
                raise _Refuse("MATCH_DEDUCTION_WRONG_KIND", f"{rec.record_id} is outside the date window of these invoices")
            party = rec.party_key or self._party_of_ledger(rec)
            if not party or not _linked(b, r.party_key, party, s.get("party_link_fact_id")):
                raise _Refuse("MATCH_PARTY_UNLINKED", f"{rec.record_id} belongs to another party with no confirmed link")
            if rec.record_id in self.used_deductions or rec.record_id in dids or rec.record_id in b.locked \
                    or rec.record_id in self.accepted_ids or rec.record_id == r.record_id or rec.record_id in ids:
                raise _Refuse("MATCH_DEDUCTION_REUSED", f"{rec.record_id} is already used")
            dids.append(rec.record_id)
            total_d += rec.amount
        opens = [self.open[i] for i in ids]
        paid, after = r.amount + total_d, {}
        if s["allocation"] == "all_full":
            if paid != sum(opens, ZERO):
                raise _Refuse("MATCH_NOT_TIED", "the receipt and deductions do not equal the invoices' open amounts")
            after = {i: ZERO for i in ids}
        elif s["allocation"] == "last_partial":
            rest = paid - sum(opens[:-1], ZERO)
            if rest == opens[-1]:
                raise _Refuse("MATCH_ALLOCATION_MISSTATED", "it pays the last invoice in full: all_full")
            if not ZERO < rest < opens[-1]:
                raise _Refuse("MATCH_NOT_TIED", "what is left for the last invoice is not part of its open amount")
            after = {i: ZERO for i in ids[:-1]} | {ids[-1]: opens[-1] - rest}
        else:
            raise _Refuse("SCHEMA", f"unknown allocation {s['allocation']!r}")
        return ids, dids, after

    def _party_of_ledger(self, rec: Rec) -> str:
        """A row with no label party (a ledger line): the party whose normalised name is its printed party's."""
        if not rec.party_name:
            return ""
        norm = normalise(rec.party_name, load_labels())
        return next((k for k, n in sorted(self.book.party_names.items()) if n == norm), "")


def check(book: Book, items: list[dict], *, served: set[str] | None = None,
          proposal_ids: list[str] | None = None) -> dict[str, Any]:
    """Check every item of one submission. A submission passes only when no item is refused (owner decision D2 (a))."""
    run = _Run(book, served)
    pid = {id(it): (proposal_ids[n] if proposal_ids else f"MP-{n + 1:04d}") for n, it in enumerate(items)}
    seen_receipts: set[str] = set()
    results: dict[int, dict[str, Any]] = {}
    accepted: list[dict[str, Any]] = []

    def order(it: dict):
        rec = book.records.get(it["receipt_id"])
        return (rec.date, it["receipt_id"]) if rec else (date.max, it["receipt_id"])

    def refuse(it, e: _Refuse, set_key: str | None = None) -> None:
        results[id(it)] = {"receipt_id": it["receipt_id"], "proposal_id": pid[id(it)], "outcome": it["outcome"],
                           "status": "refused", "reason": e.code, "detail": e.detail, "set_key": set_key}

    # matches first, in receipt order (§5.2 item 8), so the open amounts carry from one to the next
    for it in sorted((x for x in items if x["outcome"] == "match"), key=order):
        try:
            if it["receipt_id"] in seen_receipts:
                raise _Refuse("MATCH_RECEIPT_NOT_ELIGIBLE", f"{it['receipt_id']} is proposed twice")
            seen_receipts.add(it["receipt_id"])
            r = run.receipt(it["receipt_id"])
            ids, dids, after = run.tie(r, it["match"])
        except _Refuse as e:
            refuse(it, e)
            continue
        run.open.update(after)
        run.used_deductions.update(dids)
        run.accepted_ids.update([it["receipt_id"], *ids])
        entry = {"receipt_id": it["receipt_id"], "invoice_ids": ids, "allocation": it["match"]["allocation"],
                 "deduction_ids": dids, "party_link_fact_id": it["match"].get("party_link_fact_id"),
                 "source": "proposal", "proposal_id": pid[id(it)], "question_id": None}
        accepted.append(entry)
        results[id(it)] = {"receipt_id": it["receipt_id"], "proposal_id": pid[id(it)], "outcome": "match",
                           "status": "accepted", "reason": None, "detail": "ties exactly", "set_key": None}
    for it in (x for x in items if x["outcome"] != "match"):
        try:
            if it["receipt_id"] in seen_receipts:
                raise _Refuse("MATCH_RECEIPT_NOT_ELIGIBLE", f"{it['receipt_id']} is proposed twice")
            seen_receipts.add(it["receipt_id"])
            own_sets = (it.get("unclear") or {}).get("candidate_sets", []) if it["outcome"] == "unclear" else []
            r = run.receipt(it["receipt_id"], recommend_only=it["outcome"] == "unclear" and not own_sets)
            sets = []
            for cs in (it.get("unclear") or {}).get("candidate_sets", []) if it["outcome"] == "unclear" else []:
                try:
                    ids, dids, _ = run.tie(r, cs)
                except _Refuse as e:
                    raise _Refuse(e.code, f"set {cs.get('set_key')}: {e.detail}") from None
                sets.append({"set_key": cs["set_key"], "invoice_ids": ids, "deduction_ids": dids,
                             "allocation": cs["allocation"], "party_link_fact_id": cs.get("party_link_fact_id")})
        except _Refuse as e:
            refuse(it, e)
            continue
        results[id(it)] = {"receipt_id": it["receipt_id"], "proposal_id": pid[id(it)], "outcome": it["outcome"],
                           "status": "noted", "reason": None, "detail": "eligible", "set_key": None,
                           **({"candidate_sets": sets} if it["outcome"] == "unclear" else {})}
    out = [results[id(it)] for it in items]
    refused = [x for x in out if x["status"] == "refused"]
    accepted.sort(key=lambda e: e["receipt_id"])
    return {"passed": not refused, "items": out, "refused": refused,
            "accepted": accepted if not refused else [], "readings": list(READINGS)}
