"""Sub-step 8a's candidate builder (spec C7 #29 §2; 8a.5): what each `match_propose` task is served.

    batches = build_batches(book, batch_size=25)
    for b in batches:   b["content"]  (the `match_candidates` slice: JSON text)   b["served"]  (every id it names)

Which payments go (§2.1): every payment the locked step-8 output left unmatched; an ambiguous one goes too, marked
`recommend_only` (the AI recommends one of code's combinations, it never proposes a match; §7.2 item 4). For each
payment the slice holds (§2.2): the payment as printed; every open invoice of its party and of every party linked to
it by a confirmed alias or related-party fact, with its open amount as a display string for reading only; the
candidate deductions of those parties dated 7 days before to 180 days after one of those invoices; the link facts
with their wording; the matching settings in plain words. Amounts appear only as the printed characters or code's
display strings: the AI names records by id and never types an amount (N1, N2).

Batching (§2.2, approved 2026-10-22): at most `batch_size` payments per task, and the payments of one party and of
its linked parties always in the same task, so one invoice is never offered to two tasks. A group of linked parties
with more payments than `batch_size` is one task of its own (keeping invoices in one task wins over the size).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pg.compute.match_check import Book, _linked
from pg.core import canonical
from pg.core.format import fmt
from pg.labels.names import normalise
from pg.labels.registry import load_labels


def _groups(book: Book, parties: set[str], invoiced: set[str]) -> list[set[str]]:
    """Paying parties joined into groups. An alias joins its two parties; a related-party fact joins the related
    party to every party with open invoices, only when the related party itself has a payment to match (a payment
    routed through it may pay any customer's invoices). Customers are never joined to each other through the related
    party."""
    parent: dict[str, str] = {}

    def find(p: str) -> str:
        parent.setdefault(p, p)
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    def join(a: str, b: str) -> None:
        parent[find(a)] = find(b)
    for p in parties:
        find(p)
    for f in book.facts:
        if f.get("kind") not in ("alias", "related_party"):
            continue
        for a in sorted(parties):
            if f["kind"] == "alias":
                for b in sorted(book.party_names):
                    if b != a and _linked(book, a, b, f["fact_id"]):
                        join(a, b)
            elif _is_named(book, a, f) and any(_linked(book, a, b, f["fact_id"]) for b in invoiced if b != a):
                for b in sorted(invoiced):
                    if b != a:
                        join(a, b)
    out: dict[str, set[str]] = {}
    for p in list(parent):
        out.setdefault(find(p), set()).add(p)
    return [g for g in out.values() if g & parties]


def _is_named(book: Book, party: str, fact: dict) -> bool:
    """The related-party fact names this party itself (it is the related party)."""
    named = normalise(str((fact.get("value") or {}).get("v", "")), load_labels())
    return named == book.party_names.get(party)


def _facts_linking(book: Book, group: set[str]) -> list[dict[str, Any]]:
    out = []
    for f in book.facts:
        if f.get("kind") not in ("alias", "related_party") or f.get("status") != "active" or not f.get("recorded_by"):
            continue
        if any(_linked(book, a, b, f["fact_id"]) for a in group for b in group if a != b):
            out.append({"fact_id": f["fact_id"], "kind": f["kind"], "wording": f.get("statement")
                        or f"{f.get('subject')}: {(f.get('value') or {}).get('v')}"})
    return sorted(out, key=lambda x: x["fact_id"])


def _payment(book: Book, rid: str, recommend_only: bool, combos: list | None) -> dict[str, Any]:
    r = book.records[rid]
    out = {"record_id": rid, "date": r.date.isoformat(), "description": r.description, "printed_amount": r.printed,
           "party_key": r.party_key, "file_id": r.file_id, "locator": r.locator, "recommend_only": recommend_only}
    if combos is not None:
        out["code_combinations"] = combos
    return out


def build_batches(book: Book, *, batch_size: int, only: set[str] | None = None) -> list[dict[str, Any]]:
    """`only`: serve just these unmatched payments (a second 8a round after a person's answers, spec §7.2 item 4)."""
    m = book.matching
    ambiguous = {a["receipt_id"]: a for a in m.get("ambiguous_receipts", [])}
    payments = [rid for rid in m["unmatched_receipts"] if rid in book.records and (only is None or rid in only)]
    by_party: dict[str, list[str]] = {}
    for rid in payments:
        by_party.setdefault(book.records[rid].party_key, []).append(rid)
    lo, hi = book.window
    invoices_of: dict[str, list] = {}
    deductions_of: dict[str, list] = {}
    for r in sorted(book.records.values(), key=lambda x: (x.date, x.record_id)):
        if r.doc_type == "sales" and r.direction == "in" and book.open_amounts.get(r.record_id, 0) > 0:
            invoices_of.setdefault(r.party_key, []).append(r)
        elif (r.doc_type == "sales" and r.direction == "out") or r.doc_type in ("ledger", "gl") \
                or (r.doc_type == "bank" and r.direction == "out"):
            if r.record_id not in book.locked:
                deductions_of.setdefault(r.party_key, []).append(r)
    groups = sorted(_groups(book, set(by_party), set(invoices_of)),
                    key=lambda g: min(min(by_party.get(p, ["~"])) for p in g))

    units = []
    for g in groups:
        rids = sorted((rid for p in g for rid in by_party.get(p, [])),
                      key=lambda x: (book.records[x].date, x))
        invs = sorted((i for p in g for i in invoices_of.get(p, [])), key=lambda i: (i.date, i.record_id))
        deds = sorted({d.record_id: d for p in g for d in deductions_of.get(p, [])
                       if any(i.date - timedelta(days=lo) <= d.date <= i.date + timedelta(days=hi) for i in invs)
                       }.values(), key=lambda d: (d.date, d.record_id))
        units.append({"payments": [_payment(book, rid, rid in ambiguous,
                                            ambiguous[rid]["combinations"] if rid in ambiguous else None)
                                   for rid in rids],
                      "invoices": [{"record_id": i.record_id, "invoice_no": i.invoice_no, "date": i.date.isoformat(),
                                    "party_key": i.party_key,
                                    "printed_amount": i.printed, "file_id": i.file_id, "locator": i.locator,
                                    "open_amount_display": fmt(book.open_amounts[i.record_id], "money_full",
                                                               currency=book.currency)}
                                   for i in invs],
                      "deductions": [{"record_id": d.record_id, "date": d.date.isoformat(), "party_key": d.party_key,
                                      "doc_type": d.doc_type, "invoice_no": d.invoice_no,
                                      "description": d.description, "printed_amount": d.printed, "file_id": d.file_id,
                                      "locator": d.locator} for d in deds],
                      "link_facts": _facts_linking(book, g)})
    # No open invoice anywhere in the job (a bank statement only, no sales register): nothing to match, so no task; the
    # payments stay unmatched as code found them. J-2026-AFE04F got 8 tasks, some over the 25-item answer limit.
    if not any(u["invoices"] for u in units):
        units = []

    batches: list[dict[str, Any]] = []
    current = None
    for u in units:
        if current is None or len(current["payments"]) + len(u["payments"]) > batch_size:
            current = {"payments": [], "invoices": [], "deductions": [], "link_facts": []}
            batches.append(current)
        for k in current:
            current[k].extend(u[k])
    settings_text = (f"A payment may pay up to {book.max_invoices} invoices. A deduction must be one of the records "
                     f"listed, dated from {lo} days before to {hi} days after the invoice it reduces. "
                     "Every match must tie exactly; code checks it.")
    out = []
    for b in batches:
        content = canonical.dumps(dict(b, matching_rules=settings_text)).decode("utf-8")
        served = {x["record_id"] for k in ("payments", "invoices", "deductions") for x in b[k]}
        out.append({"receipt_ids": [p["record_id"] for p in b["payments"]], "content": content, "served": served})
    return out
