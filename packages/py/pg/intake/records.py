"""Missing-record rule MR-02 (11 §5.3; 09 §4.6): the records the client's industry pack marks `required` that no file
of the job is. A pure function, shared by the Job page's "What we need from you" and chat. Records whose doc type
Tivor cannot recognise yet (empty `doc_types`) are never asked here: they are accepted and stored (MR-12).
A missing record never holds the clock (11 §5.1)."""
from __future__ import annotations

# File kinds (files.kind_detected, pg.intake.identify) that count as each 04 §6.3 doc type.
COUNTS_AS = {
    "bank_statement": {"bank_statement", "bank_book"},
    "profit_and_loss": {"profit_and_loss", "financial_statements", "annual_report"},
    "balance_sheet": {"balance_sheet", "financial_statements", "annual_report"},
}


def has(doc_type: str, kinds: set[str]) -> bool:
    return bool(COUNTS_AS.get(doc_type, {doc_type}) & kinds)


def missing_required(pack: dict, kinds: set[str]) -> list[dict]:
    """Each `required` record of the pack with a doc type no file covers, in the pack's order, with the doc types
    still missing."""
    out = []
    for r in pack.get("records_needed") or []:
        types = list(r.get("doc_types") or [])
        if r.get("priority") != "required" or not types:
            continue
        lacking = [t for t in types if not has(t, kinds)]
        if lacking:
            out.append({"record_id": r["record_id"], "label": r.get("label") or r["record_id"],
                        "two_versions": list(r.get("two_versions") or []), "missing": lacking,
                        "unlocks": list(r.get("unlocks") or [])})
    return out


def ask_text(rec: dict) -> str:
    """The one-line item (11 §5.4): names both formats where two exist."""
    v = rec["two_versions"]
    fmt = f" ({v[0]} and {v[1]})" if len(v) >= 2 else (f" ({v[0]})" if v else "")
    return (f"Ask the client for the {rec['label'][:1].lower() + rec['label'][1:]}{fmt}: without it, parts of the "
            "dashboard show \"Not measurable from these files\".")
