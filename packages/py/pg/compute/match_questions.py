"""Sub-step 8a's question builder (spec C7 #29 §6; 8a.5): a question for every payment 8a could not settle.

    out = build_questions(job_dir, book, check_out, items, accepted=check_out["accepted"])
    out["questions"]   one question per `unclear` item (an ambiguous payment included)
    out["resorts"]     every `not_invoice_payment` item: a step-7 re-sort question for that line (owner decision 3)

The question (§6.2, approved 2026-10-22): kind `fork`, origin `matching` (D8), asked in the step-9 sitting (its words
are written there by `questions_write`; this builds the options, their effects and the recommendation). Options in a
fixed order set by code: A "leave it unmatched" (the conservative option, D9 and Q16); B and C, each an invoice set:
code's own combinations for an ambiguous payment (applied as a person's pinned choice), otherwise the AI's candidate
sets that the tie checker proved; D "it is not a payment for invoices", which opens a re-sort question and never
re-labels anything by itself. The questions hold no gate (§6.2).

Effects (§6.2; owner decision 5): for every option, customer collections, the matched share and the after-interest
result of the payment's fiscal year, from BOTH engines run with that option applied (the agreed figure; an option the
engines do not agree on, or cannot compute, shows no figure, with the reason). Never typed by the AI.

Recommendation (W13, item 107): the AI's block is shown only when every piece of its proof is confirmed by code
(a record re-read at its locator in the original, a fact active and confirmed, a metric present in the model) and it
names an option of this question; otherwise it is blocked, never shown, and the question says so. No circular
evidence (04 §11.3): the question's `blocking_metric_ids` are the figures that depend on its answer (every metric
that counts matched receipts, and every metric derived from one, in each period holding the payment's date), worked
out by code from the registry's formulas; a recommendation citing one of them is blocked (MATCH-T18).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from pg.compute.formula import metric_refs, walk
from pg.compute.inputs import load_inputs
from pg.compute.match_check import Book
from pg.compute_py import engine as engine_py
from pg.compute_sql import engine as engine_sql
from pg.core import canonical

EFFECT_METRICS = ("customer_collections", "collections_matched_share", "after_interest_cash")
LEAVE = "Leave it unmatched: it is not counted as money collected from customers."
NOT_INVOICES = "It is not a payment for invoices (for example an advance or a loan)."


def _invoice_words(book: Book, ids: list[str], deductions: list[str]) -> str:
    def no(rid: str) -> str:
        return book.records[rid].invoice_no or rid

    def listed(xs: list[str]) -> str:
        return " and ".join(xs) if len(xs) < 3 else ", ".join(xs[:-1]) + " and " + xs[-1]
    text = "It pays " + listed([no(i) for i in ids])
    if deductions:
        text += ", less " + listed([no(d) for d in deductions])
    return text + "."


def _fiscal_year(inputs, day) -> str:
    for p in inputs.table_periods:
        if p != "ALL":
            lo, hi = inputs.period_range(p)
            if lo <= day <= hi:
                return p
    return "ALL"


def _figures(inputs, period: str) -> tuple[dict[str, str | None] | None, str | None]:
    """The effect figures from both engines, or (None, reason)."""
    try:
        p1, p2 = engine_py.run(inputs), engine_sql.run(inputs)
    except Exception as e:      # an option that does not hold stops the engines: no figure
        return None, f"the engines could not compute this option ({type(e).__name__})"
    if canonical.dumps(p1) != canonical.dumps(p2):
        return None, "the two engines do not agree on this option"
    vals = {(m["id"], m["period"]): m["value"] for m in p1["metrics"]}
    return {f"{mid}@{period}": vals.get((mid, period)) for mid in EFFECT_METRICS}, None


def _answer_dependent(registry) -> set[str]:
    """Metric ids whose value can change with a matching answer: those whose formula reads `matched`, and every metric
    built from one of them (through its formula's metric references)."""
    out = {mid for mid, md in registry.metrics.items() if any(n.get("field") == "matched" for n in walk(md.ast))}
    for mid in registry.order:                                  # dependencies first
        if metric_refs(registry.metrics[mid].ast) & out:
            out.add(mid)
    return out


def blocking_metric_ids(inputs, day) -> list[str]:
    """`metric@period` for every answer-dependent metric in every period of the model holding `day` (ALL included)."""
    periods = [p for p in inputs.table_periods if p == "ALL" or
               (lambda r: r[0] <= day <= r[1])(inputs.period_range(p))]
    return sorted(f"{mid}@{p}" for mid in _answer_dependent(inputs.registry) for p in periods)


def _confirm(book: Book, rec: dict | None, option_keys: list[str], model_metrics: dict[str, str],
             blocking: set[str]) -> tuple[dict | None, str | None]:
    if not rec:
        return None, None
    if rec.get("recommended_option_key") not in option_keys:
        return None, "the recommendation names an option this question does not have"
    confirmed = []
    for ev in rec.get("evidence", []):
        ref = ev.get("ref")
        if ev.get("kind") == "metric":
            if ref in blocking:
                return None, f"the figure {ref} depends on this question's answer, so it cannot prove it"
            if ref not in model_metrics:
                return None, f"the figure {ref} is not in the model"
            confirmed.append(dict(ev, printed_value=model_metrics[ref]))
            continue
        if ev.get("kind") == "file_locator":
            found, why = _reread(book, ref)
            if found is None:
                return None, why
            confirmed.append(dict(ev, ref=dict(ref, file_id=found[0]), printed_value=found[1]))
            continue
        return None, f"evidence of kind {ev.get('kind')!r} cannot be confirmed here"
    return dict(rec, evidence=confirmed), None


def _reread(book: Book, ref) -> tuple[tuple[str, str] | None, str | None]:
    """04 §6.8 rule 1: a cited place must be a cell or line of this job's files; code re-reads it and keeps the
    printed characters. An AI's locator names no file (the locked schema has no field for it): the place must exist
    in exactly one of the job's files (a place found in two files cannot say which one it proves, so it is blocked,
    never guessed). A locator code built itself may carry `file_id`; then that file only."""
    if not isinstance(ref, dict):
        return None, "a cited place in the original is not a locator"
    loc = {k: v for k, v in ref.items() if k != "file_id"}
    files = sorted({r.file_id for r in book.records.values()})
    if ref.get("file_id") is not None:
        if ref["file_id"] not in files:
            return None, f"a cited place names a file that is not in this job ({ref['file_id']})"
        files = [ref["file_id"]]
    hits = [(f, seen) for f in files if (seen := book.reader.reread(f, loc)) is not None]
    if not hits:
        return None, "a cited place in the original could not be read"
    if len(hits) > 1:
        return None, "a cited place exists in more than one file and names none of them"
    return hits[0], None


def _confirm_item_evidence(book: Book, item: dict) -> str | None:
    """The item's own proof (record ids re-read in the original; facts active and confirmed)."""
    for ev in item.get("evidence", []):
        ref = ev.get("ref")
        if ev.get("kind") == "record":
            r = book.records.get(ref) if isinstance(ref, str) else None
            if r is None or book.reader.reread(r.file_id, r.locator, r.printed, list(r.inventory_ids)) != r.printed:
                return f"the record {ref} could not be re-read in the original"
        elif ev.get("kind") == "fact":
            f = next((x for x in book.facts if x.get("fact_id") == ref), None)
            if f is None or f.get("status") != "active" or not f.get("recorded_by"):
                return f"the fact {ref} is not active and confirmed"
    return None


def build_questions(job_dir: Path, book: Book, check_out: dict, items: list[dict], *,
                    accepted: list[dict]) -> dict[str, Any]:
    inputs = load_inputs(job_dir)
    this_round = {e["receipt_id"] for e in accepted}     # the list on file may already hold this round's entries
    base = replace(inputs, accepted_matches=[e for e in inputs.accepted_matches if e["receipt_id"] not in this_round]
                   + list(accepted))
    ambiguous = {a["receipt_id"]: a for a in book.matching.get("ambiguous_receipts", [])}
    noted = {(x["receipt_id"], x["outcome"]): x for x in check_out["items"] if x["status"] == "noted"}
    questions, resorts = [], []
    base_cache: dict[str, tuple] = {}
    model_metrics: set[str] | None = None
    for it in items:
        rid = it["receipt_id"]
        if it["outcome"] == "not_invoice_payment" and (rid, "not_invoice_payment") in noted:
            resorts.append({"record_id": rid, "reasoning_tpl": it["reasoning_tpl"]})
            continue
        if it["outcome"] != "unclear" or (rid, "unclear") not in noted:
            continue
        period = _fiscal_year(inputs, book.records[rid].date)
        if period not in base_cache:
            base_cache[period] = _figures(base, period)
        base_figs, base_why = base_cache[period]
        options = [{"id": "A", "label": LEAVE, "kind": "leave_unmatched", "effect": base_figs,
                    "effect_none_reason": base_why}]
        if rid in ambiguous:
            sets = [{"invoice_ids": c, "deduction_ids": [], "pin": {"receipt_id": rid, "invoice_ids": c,
                                                                    "pass": ambiguous[rid]["pass"]}}
                    for c in ambiguous[rid]["combinations"][:2]]
        else:
            sets = [dict(s, pin=None) for s in noted[(rid, "unclear")].get("candidate_sets", [])]
        for key, s in zip("BC", sets):
            if s["pin"]:
                trial = replace(base, pinned_matches=list(base.pinned_matches) + [s["pin"]])
                apply = {"pin": s["pin"]}
            else:
                entry = {"receipt_id": rid, "invoice_ids": s["invoice_ids"], "allocation": s["allocation"],
                         "deduction_ids": s["deduction_ids"], "party_link_fact_id": s.get("party_link_fact_id"),
                         "source": "answer", "proposal_id": None, "question_id": None}
                trial = replace(base, accepted_matches=list(base.accepted_matches) + [entry])
                apply = {"accepted": entry}
            figs, why = _figures(trial, period)
            options.append({"id": key, "label": _invoice_words(book, s["invoice_ids"], s["deduction_ids"]),
                            "kind": "pays", "invoice_ids": s["invoice_ids"], "apply": apply, "effect": figs,
                            "effect_none_reason": why})
        options.append({"id": "BCD"[len(options) - 1], "label": NOT_INVOICES, "kind": "not_invoice_payment",
                        "effect": base_figs, "effect_none_reason": base_why})
        keys = [o["id"] for o in options]
        blocking = blocking_metric_ids(inputs, book.records[rid].date)
        if model_metrics is None and it.get("recommendation"):
            model_metrics = {f"{m['id']}@{m['period']}": m["value"] for m in engine_py.run(base)["metrics"]
                             if m["status"] != "not_measurable"}
        rec, blocked = _confirm(book, it.get("recommendation"), keys, model_metrics or {}, set(blocking))
        own = _confirm_item_evidence(book, it)
        if own and rec:
            rec, blocked = None, own
        questions.append({
            "kind": "fork", "origin": "matching", "origin_step": 8, "subject": f"record:{rid}", "receipt_id": rid,
            "period": period, "blocks_gate": False, "conservative_option": "A", "ambiguous": rid in ambiguous,
            "blocking_metric_ids": blocking,
            "text_tpl": "Which invoices does this payment pay?", "options": options,
            "missing_record_tpl": (it.get("unclear") or {}).get("missing_record_tpl") or None,
            "recommendation": rec, "recommendation_blocked": blocked,
            "no_recommendation_text": None if rec else "We don't have a recommendation for this one.",
            "answer": None})
    return {"questions": questions, "resorts": resorts}
