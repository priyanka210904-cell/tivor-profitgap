"""Engine 1's own invoice ↔ receipt matching (04-PIPELINE.md §10.2b; CONTRACT.md §4, §4.1).

Sets `matched = "invoice"` on every matched receipt and returns the matching block of the payload.
Nothing is netted: a tolerance difference is recorded, never added to revenue or spend.

Contract v8 (§4.1): a receipt that more than one invoice set fits in pass 1 or 2 is ambiguous and is left unmatched
for a person (owner decision Q16); a person's choice is applied as a pinned match; pass 4 applies sub-step 8a's
accepted list after pass 3, re-checking every tie from this engine's own record table. A pin or an accepted entry that
does not hold stops the engine with an error (it was checked before the engines ran, so reaching here is a bug).
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from itertools import combinations
from typing import Any

from pg.core import canonical
from pg.core.decimal_ctx import fixed

ZERO = Decimal(0)


class MatchInputError(ValueError):
    """A pinned or accepted match the record table does not support (CONTRACT §4.1 items 2-3)."""


def match_receipts(rows: list, s, all_range, accepted: list[dict] | None = None,
                   pinned: list[dict] | None = None, settled: dict | None = None) -> dict[str, Any]:
    """Only rows dated inside the job's periods take part (CONTRACT.md §4, v3; 04 §10.2b item 1).
    `settled` (contract v13, `days_to_pay`): when given, filled with receipt id -> [(invoice id, the amount that match
    settled on it)], the change in the invoice's `open` the match makes; the returned section is unchanged."""
    accepted, pinned = list(accepted or []), list(pinned or [])
    record_table = {r.record_id: r for r in rows}           # deductions may be any record-table row (§4.1 item 3)
    rows = [r for r in rows if all_range[0] <= r.date <= all_range[1]]
    by_party_sales: dict[str, list] = {}
    for r in rows:
        if r.doc_type == "sales" and r.direction == "in":
            by_party_sales.setdefault(r.party_key, []).append(r)
    for invs in by_party_sales.values():
        invs.sort(key=lambda r: (r.date, r.invoice_no, r.record_id))
    open_amt = {r.record_id: r.amount for invs in by_party_sales.values() for r in invs}
    invoice = {r.record_id: r for invs in by_party_sales.values() for r in invs}

    def is_receipt(r) -> bool:
        if r.doc_type != "bank" or r.direction != "in" or r.amount <= 0 or r.hold != "no":
            return False
        if r.category == "customer_receipts":
            return True
        return r.category in ("unknown", "unsorted_assumed") and r.party_key in by_party_sales

    receipts = sorted((r for r in rows if is_receipt(r)), key=lambda r: (r.date, r.seq, r.record_id))
    receipt = {r.record_id: r for r in receipts}
    order = {r.record_id: n for n, r in enumerate(receipts)}

    def window(r, days_before_invoice: int, days_after_invoice: int):
        return r.date - timedelta(days=days_after_invoice), r.date + timedelta(days=days_before_invoice)

    def candidates(r, days_before_invoice: int, days_after_invoice: int, need_open_at_least: Decimal | None = None):
        lo, hi = window(r, days_before_invoice, days_after_invoice)
        return [i for i in by_party_sales.get(r.party_key, [])
                if open_amt[i.record_id] > 0 and lo <= i.date <= hi
                and (need_open_at_least is None or open_amt[i.record_id] >= need_open_at_least)]

    matches: dict[str, dict[str, Any]] = {}
    capped: set[str] = set()   # receipts the limit cut off in a pass that then did not match them (CONTRACT §4, v4)
    ambiguous: dict[str, dict[str, Any]] = {}

    def record(r, pas: str, ids: list[str], diff: Decimal, source: str, deductions: list[str] | None = None) -> None:
        matches[r.record_id] = {"receipt_id": r.record_id, "pass": pas, "invoice_ids": ids,
                                "difference": fixed(diff, 6), "deduction_ids": list(deductions or []),
                                "source": source}

    def search(r, cands, accept, pas: str) -> None:
        """§4.1 item 1: every qualifying combination; one matches, two or more make the receipt ambiguous."""
        cut = len(cands) > s.max_candidates
        cands = cands[: s.max_candidates]
        found = []
        for k in range(1, s.max_invoices_per_receipt + 1):
            for combo in combinations(cands, k):
                diff = accept(r.amount, sum((open_amt[i.record_id] for i in combo), ZERO))
                if diff is not None:
                    found.append((combo, diff))
        if len(found) == 1:
            combo, diff = found[0]
            if settled is not None:
                settled[r.record_id] = [(i.record_id, open_amt[i.record_id]) for i in combo]
            for i in combo:
                open_amt[i.record_id] = ZERO
            record(r, pas, [i.record_id for i in combo], diff, "code")
            return
        if len(found) > 1:
            ambiguous[r.record_id] = {"receipt_id": r.record_id, "pass": pas,
                                      "combinations": [[i.record_id for i in combo] for combo, _ in found[:3]]}
        if cut:
            capped.add(r.record_id)

    def exact(amt, tot):
        return ZERO if amt == tot else None

    def tolerance(amt, tot):
        return (amt - tot) if abs(amt - tot) <= tot * s.tolerance_share else None

    pins: dict[str, dict] = {}
    for p in pinned:
        if p["receipt_id"] not in receipt:
            raise MatchInputError(f"pinned match {p['receipt_id']}: not a receipt")
        if p["receipt_id"] in pins:
            raise MatchInputError(f"pinned match {p['receipt_id']}: pinned twice")
        if p.get("pass") not in ("exact", "tolerance"):
            raise MatchInputError(f"pinned match {p['receipt_id']}: unknown pass {p.get('pass')!r}")
        pins[p["receipt_id"]] = p

    def apply_pin(r, p: dict, days_before: int, days_after: int, accept) -> None:
        """§4.1 item 2."""
        ids = list(p["invoice_ids"])
        if not 1 <= len(ids) <= s.max_invoices_per_receipt or len(set(ids)) != len(ids):
            raise MatchInputError(f"pinned match {r.record_id}: wrong number of invoices")
        lo, hi = window(r, days_before, days_after)
        for iid in ids:
            inv = invoice.get(iid)
            if inv is None or inv.party_key != r.party_key or open_amt[iid] <= 0 or not lo <= inv.date <= hi:
                raise MatchInputError(f"pinned match {r.record_id}: invoice {iid} is not a candidate")
        diff = accept(r.amount, sum((open_amt[i] for i in ids), ZERO))
        if diff is None:
            raise MatchInputError(f"pinned match {r.record_id}: the chosen invoices do not qualify")
        if settled is not None:
            settled[r.record_id] = [(iid, open_amt[iid]) for iid in ids]
        for iid in ids:
            open_amt[iid] = ZERO
        record(r, p["pass"], ids, diff, "answer")

    # Pass 1, exact
    for r in receipts:
        if r.record_id in pins:
            if pins[r.record_id]["pass"] == "exact":
                apply_pin(r, pins[r.record_id], s.exact_days_before_invoice, s.exact_days_after_invoice, exact)
            continue
        search(r, candidates(r, s.exact_days_before_invoice, s.exact_days_after_invoice), exact, "exact")
    # Pass 2, tolerance
    for r in receipts:
        if r.record_id in matches or r.record_id in ambiguous:
            continue
        if r.record_id in pins:
            apply_pin(r, pins[r.record_id], s.tolerance_days_before_invoice, s.tolerance_days_after_invoice, tolerance)
            continue
        search(r, candidates(r, s.tolerance_days_before_invoice, s.tolerance_days_after_invoice), tolerance,
               "tolerance")
    # Pass 3, part payment
    for r in receipts:
        if r.record_id in matches or r.record_id in ambiguous:
            continue
        cands = candidates(r, s.exact_days_before_invoice, s.exact_days_after_invoice, need_open_at_least=r.amount)
        if cands:
            inv = cands[0]
            open_amt[inv.record_id] -= r.amount
            if settled is not None:
                settled[r.record_id] = [(inv.record_id, r.amount)]
            record(r, "partial", [inv.record_id], ZERO, "code")

    # Pass 4, accepted (§4.1 item 3)
    in_matches = {x["receipt_id"] for x in matches.values()} | {i for x in matches.values() for i in x["invoice_ids"]}
    in_matches |= {e["receipt_id"] for e in accepted} | {i for e in accepted for i in e["invoice_ids"]}
    seen_receipts: set[str] = set()
    used_deductions: set[str] = set()

    def receipt_order(e: dict):
        if e["receipt_id"] not in receipt:
            raise MatchInputError(f"accepted match {e['receipt_id']}: not a receipt")
        return order[e["receipt_id"]]

    for e in sorted(accepted, key=receipt_order):
        rid = e["receipt_id"]

        def fail(why: str):
            raise MatchInputError(f"accepted match {rid}: {why}")

        r = receipt[rid]
        if rid in matches or rid in ambiguous or rid in seen_receipts:
            fail("the receipt is already matched, ambiguous or listed twice")
        seen_receipts.add(rid)
        ids = list(e["invoice_ids"])
        if not 1 <= len(ids) <= s.max_invoices_per_receipt or len(set(ids)) != len(ids):
            fail("wrong number of invoices")
        for iid in ids:
            inv = invoice.get(iid)
            if inv is None or open_amt[iid] <= 0:
                fail(f"invoice {iid} is not an open invoice in the job's periods")
            if inv.party_key != r.party_key and not (isinstance(e.get("party_link_fact_id"), str)
                                                     and e["party_link_fact_id"]):
                fail(f"invoice {iid} belongs to another party and no link fact is named")
        deductions = e.get("deduction_ids", [])
        if not isinstance(deductions, list):
            fail("deduction_ids is not a list")
        total_d = ZERO
        for did in deductions:
            row = record_table.get(did)
            if row is None or did == rid or did in ids or did in in_matches or did in used_deductions:
                fail(f"deduction {did} is not usable")
            used_deductions.add(did)
            total_d += row.amount
        opens = [open_amt[i] for i in ids]
        paid = r.amount + total_d
        if e.get("allocation") == "all_full":
            if paid != sum(opens, ZERO):
                fail("does not tie")
            if settled is not None:
                settled[rid] = list(zip(ids, opens))
            for iid in ids:
                open_amt[iid] = ZERO
        elif e.get("allocation") == "last_partial":
            rest = paid - sum(opens[:-1], ZERO)
            if not ZERO < rest < opens[-1]:
                fail("does not tie")
            if settled is not None:
                settled[rid] = list(zip(ids[:-1], opens[:-1])) + [(ids[-1], rest)]
            for iid in ids[:-1]:
                open_amt[iid] = ZERO
            open_amt[ids[-1]] = opens[-1] - rest
        else:
            fail(f"unknown allocation {e.get('allocation')!r}")
        record(r, "accepted", ids, ZERO, e["source"], deductions)

    for r in receipts:
        if r.record_id in matches:
            r.matched = "invoice"
    return {
        "matches": [matches[k] for k in sorted(matches)],
        "unmatched_receipts": sorted(r.record_id for r in receipts if r.record_id not in matches),
        "open_invoices": [{"invoice_id": k, "open_amount": fixed(v, 6)} for k, v in sorted(open_amt.items()) if v > 0],
        "capped_receipts": sorted(capped),
        "ambiguous_receipts": [ambiguous[k] for k in sorted(ambiguous)],
        "accepted_list_sha256": canonical.sha256_hex(canonical.dumps(accepted)),
        "pinned_list_sha256": canonical.sha256_hex(canonical.dumps(pinned)),
    }
