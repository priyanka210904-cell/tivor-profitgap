"""The steps the console runs for real (today: 6 and 7). Every other step is still a placeholder.

Steps 0-5 (reading the files) are not built yet, so only a job with a synthetic sample behind it has checked
files to lock: the Indian demo job runs on development-and-testing/testdata/sample_in (the pack's Indian synthetic set, 06 §3.5 G-IN) and
the US demo job on development-and-testing/testdata/sample78. A job without one stops at step 6 and says why.

STAND-INS (labelled on screen): the three AI votes and the separate AI check are recorded answers played back
(each sample's replay/ folder), because the AI connection is not built yet. The person is real: they answer the
step-7 questions in the console. Their answers are kept in data/console/<job code>/answers.json.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from pg import audit
from pg.compute.inputs import latest_fact_store
from pg.core.errors import TivorError, not_found
from pg.core.format import fmt
from pg.core.registry import ROOT, settings
from pg.freeze.store import load_manifest, read_records
from pg.labels.registry import load_labels
from pg.labels.step7 import run_step7_with_retries
from pg.labels.tasks import ReplayProvider
from services.orchestrator.compute_status import (  # noqa: F401  (moved there; kept importable from here)
    CHECK8_TEXT, STALE_TEXT, STEP8_TEXT, TRUST, XTEST_TEXT, view as _compute_view)

DATA = ROOT / "data"                    # tests point this at a temporary folder
SAMPLES = {"00000000-0000-4000-8000-0000000000a2": ROOT / "development-and-testing" / "testdata" / "sample_in",   # demo job -> its sample
           "00000000-0000-4000-8000-0000000000a1": ROOT / "development-and-testing" / "testdata" / "sample78"}
PERSON = "00000000-0000-4000-8000-000000000002"   # STAND-IN until sign-in exists: the demo analyst answers


def _samples():
    """The sample runner (development-and-testing/scripts/sample_steps.py), loaded only when the demo console runs a
    step: the server image has no development-and-testing/ folder, and the API must still import there."""
    from scripts import sample_steps
    return sample_steps


def now() -> datetime:                  # tests replace this to move the clock
    return datetime.now(timezone.utc)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True), encoding="utf-8")


def sample_for(job: dict) -> Path | None:
    return SAMPLES.get(job["id"])


KIND = {"bank_statement": "Bank statement", "sales_register": "Sales register"}


def checked_files(job: dict) -> list[dict]:
    """The files steps 6 and 7 lock and read for this job (the sample's proved files; empty without a sample)."""
    sample = sample_for(job)
    if sample is None:
        return []
    out = []
    for p in sorted((sample / "proved").glob("*.extraction.json")):
        env = _read(p)
        out.append({"file_id": env["file_id"], "name": env["doc"], "read": True,
                    "kind": KIND.get(env["doc_type"], env["doc_type"].replace("_", " ").capitalize()),
                    "records": str(len(env["records"]))})
    return out


def job_dir(job: dict) -> Path:
    return DATA / "jobs" / job["code"]


def _store(job: dict) -> Path:
    return DATA / "console" / job["code"] / "answers.json"


def _answers(job: dict) -> dict:
    p = _store(job)
    store = _read(p) if p.exists() else {"label": [], "x17": [], "first_asked_at": None}
    store.setdefault("resort", [])        # re-sort answers (owner decision X2 (a), 2026-10-15)
    store.setdefault("escalation", [])    # decisions on step 7's escalation cards (04 §3.18; owner 2026-10-27)
    store.setdefault("intake", [])        # account class, trial-balance date and bank source answers (S7-2)
    store.setdefault("person", [])        # is a payee a person? (D-63, part 4.6; the screen built 2026-10-27)
    return store


# ---------------------------------------------------------------- running the steps

def run_step6(job: dict) -> tuple[str, str]:
    """Lock the checked files. Runs once per job: the numbers, once locked, are not locked again."""
    sample = sample_for(job)
    if sample is None:
        return "waiting_files", ("No checked files yet: reading the numbers (steps 0 to 5) is not built yet, "
                                 "so only the demo job has files to lock.")
    jd = job_dir(job)
    gate = jd / "step6" / "gate.json"
    if gate.exists() and _read(gate).get("status") == "passed":
        return "passed", "The numbers are locked so they can't change."
    S = _samples()
    jd, sample_job = S.prepare(regenerate=False, data_dir=DATA, sample=sample)
    r6 = S.step6(jd, sample_job, sample=sample)
    return r6["status"], ("The numbers are locked so they can't change." if r6["status"] == "passed"
                          else "Locking the numbers stopped: " + "; ".join(r6["problems"]))


def run_step7(job: dict) -> tuple[str, str]:
    """Sort every bank line, with the person's answers so far. The question clock starts at the first run that asks."""
    sample = sample_for(job)
    jd = job_dir(job)
    if sample is None or not (jd / "step6" / "gate.json").exists():
        return "locked", "Waits for the numbers to be locked."
    store = _answers(job)
    limit = int(settings()["questions_timeout_minutes"])
    first = store["first_asked_at"]
    elapsed = first is not None and (now() - datetime.fromisoformat(first)).total_seconds() >= limit * 60
    sample_job = _read(jd / "job.json")
    answers = [{**a, "by": PERSON} for a in store["label"] + store["x17"] + store["resort"]]
    answers += [{**a["answer"], "by": PERSON} for a in store["intake"]]   # S7-2: in step 7's own answer formats
    answers += [{"party_key": a["party_key"], "is_person": a["is_person"], "by": PERSON} for a in store["person"]]
    # 04 §3.18 (owner 2026-10-27): each decision on an escalation card grants one more try; `label_by_hand` sends the
    # card's names to the person's questions on every later try
    decisions = store["escalation"]
    by_hand = frozenset(n for d in decisions if d["choice"] == "label_by_hand" for n in d["names"])
    r7 = run_step7_with_retries(jd, job=sample_job, facts=_read(jd / "facts.json"),
                                memory=_samples().memory_for(sample_job, DATA, sample), provider=ReplayProvider(sample / "replay"),
                                answers=answers, timeout_elapsed=elapsed, extra_tries=len(decisions), by_hand=by_hand)
    if first is None and _read(jd / "step7" / "questions.json"):
        store["first_asked_at"] = now().isoformat()
        _write(_store(job), store)
    return r7["status"], STATUS_TEXT.get(r7["status"], r7["status"])


STATUS_TEXT = {
    "passed": "Every bank line is sorted and the totals add up.",
    "waiting_person": "Waiting for you: some questions need an answer.",
    "escalated": "Stopped: a person needs to decide what happens next.",
    "retrying": "Trying again with the names that were found wrong.",
}

# ---------------------------------------------------------------- what the screen shows

CHECK_TEXT = {
    "data_locked": "The locked numbers have not changed since they were locked.",
    "every_line_labelled": "Every bank line has a category.",
    "names_above_threshold_labelled": "Every name with a large share of the money has a confirmed category.",
    "x01_categories_equal_money_out": "Money out, added up by category, equals the total money out.",
    "x02_split_equals_money_in_and_out": "Money in and money out, split by category, equal the bank totals.",
    "x17_hits_turned_into_questions": "Every receipt or invoice with a warning word became a question.",
    "other_within_share": "\"Other\" stays within its allowed share.",
    "vote_submissions_accepted": "The three separate AI sortings were complete and valid.",
    "person_vote_submissions_accepted": "The three separate AI answers on which payees are people were complete and valid.",
    "tester_accepted": "A separate check, done a different way, was complete and valid.",
    "tester_found_no_wrong_label": "That separate check found no wrongly sorted name.",
    "queue_settled": "No question that holds this up is still open.",
}
_P = re.compile(r"\{\{p:([A-Z0-9-]+)\}\}")


def _fill(text: str | None, names: dict[str, str]) -> str | None:
    """Party placeholders become the name as printed on the bank statement (the team sees real names, item 40)."""
    return None if text is None else _P.sub(lambda m: names.get(m.group(1), "this name"), text)


def _money(value: str | None, currency: str) -> str | None:
    return None if value is None else fmt(Decimal(value), "money", currency=currency)


def step7_view(job: dict) -> dict:
    jd = job_dir(job)
    out = jd / "step7"
    status = job["steps"][7]
    if not (out / "gate.json").exists() or status in ("locked", "ready"):
        return {"ran": False, "status": status, "status_text": "Not run yet.", "stand_ins": STAND_INS}
    currency = _read(jd / "job.json")["currency"]
    reg = load_labels()
    gate, ev = _read(out / "gate.json"), _read(out / "evidence.json")
    names = {n["party_key"]: n["name_as_printed"] for n in _read(out / "names.json")}
    files = {f["file_id"]: f["doc"] for f in _read(sorted((jd / "step6" / "fact_store").glob("v*"))[-1] / "manifest.json")["files"]}
    store = _answers(job)
    given = {a["question_id"]: a for a in store["label"] + store["x17"] + store["resort"]}

    def rows(by_cat: dict[str, str]) -> list[dict]:
        return [{"category": k, "label": reg.categories[k].label, "amount": _money(v, currency)}
                for k, v in sorted(by_cat.items(), key=lambda kv: -Decimal(kv[1]))]

    labels = _read(out / "labels.json")
    store_dir = latest_fact_store(jd)
    records = {r["record_id"]: r for f in load_manifest(store_dir)["files"]
               for r in read_records(store_dir / "records" / f"{f['file_id']}.parquet")}
    money_of = {n["party_key"]: n for n in _read(out / "names.json")}
    hit_kind = {h["record_id"]: h["kind"] for h in ev.get("x17_hits", [])}

    questions = []
    intake_given = {a["subject"]: a for a in store["intake"]}
    person_given = {a["subject"]: a for a in store["person"]}
    for q in _read(out / "questions.json"):
        if q.get("origin") in INTAKE_ORIGINS:      # S7-2: decided before the labels (decision 17; 2026-10-17)
            questions.append(_intake_view(q, intake_given.get(q["subject"]), reg, jd))
            continue
        if q.get("origin") == "person":
            # part 4.6 (D-63): the screen uses step 7's own question text and options (owner, 2026-10-27); it never
            # holds the step
            questions.append(_person_view(q, person_given.get(q["subject"]), names, currency))
            continue
        word = q.get("check") == "X-17"
        resort = q.get("check") == "X-17-resort"
        rid = q["subject"].split(":", 1)[1]
        rec = q.get("recommendation")
        answer = given.get(q["question_id"])
        # item 92 / 04 §11.3: no answer by the timeout -> the conservative option was applied, tagged A
        timed_out = answer is None and ((q.get("answer") or {}).get("via") == "timeout"
                                        or q.get("review_status") == "deferred_assumption")
        questions.append({
            "timed_out": timed_out, "timed_out_text": TIMED_OUT_TEXT if timed_out else None,
            "question_id": q["question_id"], "kind": "warning_word" if word else "resort" if resort else "label",
            "text": _fill(q["text_tpl"], names), "word": q.get("term"),
            "money": _money(q.get("money"), currency), "blocks": bool(q.get("blocks_gate")),
            # W13 / item 107: every option with its effect, worked out by code, worded the same way for each
            "options": [{"id": o["id"], "label": o["label"], "category": o.get("category"),
                         "effect": (_x17_effect(o["id"], hit_kind.get(rid), _signed(records[rid]), currency) if word else
                                    _resort_effect(o, hit_kind.get(rid), _signed(records[rid]), reg, currency) if resort else
                                    _label_effect(o.get("category"), money_of[rid], reg, currency)),
                         # item 57: no model figure exists before step 8, so the option says so instead of a figure
                         "effect_note": EFFECT_NOTE if o.get("effect_none_reason") == "no_figure_yet" else None}
                        for o in q["options"]],
            "other_categories": ([] if word or (resort and hit_kind.get(rid) == "invoice")
                                 else _fits(q, _directions_of_record(records[rid]) if resort else _directions(q, out), reg)),
            "recommendation": None if not rec else {
                "option": rec["option"], "label": next(o["label"] for o in q["options"] if o["id"] == rec["option"]),
                "strength": rec["strength"], "why": _fill(rec.get("reasoning_tpl"), names),
                "would_change": _fill(rec.get("would_change_if_tpl"), names),
                "counter": _fill(rec.get("counter_evidence_tpl"), names),
                "proof": [{"shows": e["printed_value"],
                           "where": f"{files.get(e['ref']['file_id'], e['ref']['file_id'])}, line {e['ref']['line']}"}
                          for e in rec["evidence"]]},
            "no_recommendation": q.get("no_recommendation_text"),
            "answer": None if answer is None else {"option": answer.get("option"), "category": answer.get("category"),
                                                   "reason": answer.get("reason"), "at": answer["at"]},
        })
    limit = int(settings()["questions_timeout_minutes"])
    counts = {"open": str(sum(1 for q in questions if q["answer"] is None and not q["timed_out"])),
              "timed_out": str(sum(1 for q in questions if q["timed_out"])),
              "answered": str(sum(1 for q in questions if q["answer"] is not None))}
    return {
        "ran": True, "counts": counts, "status": gate["status"], "status_text": STATUS_TEXT.get(gate["status"], gate["status"]),
        "checks": [{"id": k, "ok": ok, "text": CHECK_TEXT.get(k, k)} for k, ok in gate["checks"].items()],
        "money_in": rows(ev["in_by_category"]), "money_out": rows(ev["out_by_category"]),
        "money_in_total": _money(ev["money_in"], currency), "money_out_total": _money(ev["money_out"], currency),
        "set_aside": _set_aside(labels, records, currency),
        "questions": questions,
        "questions_since": store["first_asked_at"], "timeout_minutes": str(limit),
        "sign_off": [_signoff_text(s, names) for s in _read(out / "signoff_items.json")] + _escalation_signoff(store),
        "escalation": _escalation_view(gate, store, names, files, currency),
        "tries": str(len(_read(out / "attempts.json"))),
        "stand_ins": STAND_INS,
    }


CHOICE_TEXT = {"label_by_hand": "Sort these names yourself", "send_back": "Try once more"}


def _escalation_view(gate: dict, store: dict, names: dict[str, str], files: dict[str, str], currency: str) -> dict | None:
    """The step-7 escalation card (04 §3.18, §3.18a; UI-C11): the choices first, each with its effect worked out by
    code; then our recommendation, why, the proof (each figure read again in the original file) and what would change
    our mind. With no confirmed proof the card says it has no recommendation. Plain words only (05 §3.2)."""
    card = gate.get("escalation")
    if gate.get("status") != "escalated" or not card:
        return None

    reg = load_labels()

    def where(e: dict) -> str:
        return f"{files.get(e['ref']['file_id'], e['ref']['file_id'])}, line {e['ref']['line']}"

    options = []
    for o in card["options"]:
        eff = o["effect"]
        if o["choice"] == "label_by_hand":
            count = len(eff["names"])
            text = (f"{count} {'name goes' if count == 1 else 'names go'} to your questions, largest money first: "
                    + ", ".join(n["name_as_printed"] for n in eff["names"])
                    + f". Money in {_money(eff['money_in'], currency)}, money out {_money(eff['money_out'], currency)} "
                      "(added up from their locked bank lines). No new AI sorting is asked for them.")
        else:
            text = (f"One more try. Tries left before this one: {eff['tries_left']}. Still not met: "
                    + "; ".join(CHECK_TEXT.get(c, c).rstrip(".") for c in eff["failing_checks"])
                    + f". Adds about {eff['added_minutes']['low']} to {eff['added_minutes']['high']} minutes. "
                      "The extra try is shown to the reviewer at sign-off.")
        options.append({"choice": o["choice"], "label": CHOICE_TEXT[o["choice"]], "effect": text,
                        "recommended": o["recommended"]})
    rec = card.get("recommendation")
    proof = []
    for item in card["proof"]:
        if item["kind"] == "split_vote_name":
            what = (f"{item['name_as_printed']}: money in {_money(item['money_in'], currency)}, money out "
                    f"{_money(item['money_out'], currency)}; the three separate sortings said "
                    + ", ".join(reg.categories[v].label if v in reg.categories else "nothing"
                                for v in (item.get("votes") or {}).values()))
        else:
            what = f"The rule found: {item['rule']}; it applies to {item['records_hit']} lines"
        proof.append({"what": what, "lines": [{"shows": e["printed_value"], "where": where(e)} for e in item["evidence"]]})
    key = _card_key(gate)
    decided = next((d for d in store["escalation"] if d["card"] == key), None)
    return {
        "card": key, "options": options,
        "recommendation": None if not rec else {
            "choice": rec["option"], "label": CHOICE_TEXT[rec["option"]], "strength": rec["strength"],
            "why": _fill(rec["reasoning_tpl"], names), "counter": _fill(rec["counter_evidence_tpl"], names),
            "would_change": _fill(rec["would_change_if_tpl"], names)},
        "no_recommendation": card.get("no_recommendation_text"),
        "proof": proof,
        "decision": None if decided is None else {k: decided[k] for k in ("choice", "reason", "at")},
    }


def _card_key(gate: dict) -> str:
    """One card per stopped try: the same card again after an extra try is a new card to decide."""
    return audit.sha256_of({"attempt": gate["attempt"], "card": gate["escalation"]})


def decide_step7_escalation(job: dict, *, choice: str, reason: str | None) -> dict:
    """`escalation.decide` for step 7 on the console (04 §3.18; owner 2026-10-27): check one decision, keep it, and
    write one audit row whatever the outcome (S4). A choice against our recommendation needs a reason (item 107)."""
    payload = {"choice": choice, "reason": reason}
    try:
        saved = _check_escalation(job, choice, reason)
    except TivorError as e:
        _audit_escalation(job, "refused", payload, None, f"step 7: decision refused ({e.reason})")
        raise
    _audit_escalation(job, "ok", payload, saved, f"step 7: {choice}")
    return saved


def _check_escalation(job: dict, choice: str, reason: str | None) -> dict:
    out = job_dir(job) / "step7"
    gate = _read(out / "gate.json") if (out / "gate.json").exists() else {}
    card = gate.get("escalation")
    if job["steps"][7] != "escalated" or gate.get("status") != "escalated" or not card:
        raise TivorError("changed", "NOT_READY", "Step 7 has not stopped, so there is nothing to decide.",
                         "Reload the page to see where the job is.")
    store = _answers(job)
    key = _card_key(gate)
    if any(d["card"] == key for d in store["escalation"]):
        raise TivorError("changed", "ALREADY_ANSWERED", "Someone already decided this.", "Reload the page to see it.")
    if choice not in card["choices"]:
        raise _invalid("That choice is not offered here.", "Pick one of the listed choices.")
    reason = (reason or "").strip() or None
    rec = (card.get("recommendation") or {}).get("option")
    if rec and choice != rec and not reason:
        raise _invalid("Tell us why you chose differently.", "Write a short reason; it is shown to the reviewer at sign-off.")
    names = []
    if choice == "label_by_hand":
        names = [n["party_key"] for o in card["options"] if o["choice"] == "label_by_hand" for n in o["effect"]["names"]]
        if not names:
            raise _invalid("There are no names on this card to sort by hand.", "Choose to try once more instead.")
    saved = {"card": key, "choice": choice, "reason": reason, "names": names, "recommended": rec,
             "followed": None if rec is None else choice == rec, "at": now().isoformat()}
    store["escalation"].append(saved)
    _write(_store(job), store)
    return saved


def _audit_escalation(job: dict, outcome: str, payload: dict, saved: dict | None, reason: str) -> None:
    audit.append(job_dir(job), audit.event(
        action="escalation.decide", actor_kind="person", channel="web", outcome=outcome, user_id=PERSON,
        role="analyst", client_id=job["client_id"], job_id=job["id"], input_sha256=audit.sha256_of(payload),
        output_sha256=audit.sha256_of(saved) if saved else None, reason=reason))


def _escalation_signoff(store: dict) -> list[str]:
    """Item 78 and item 107: every extra try a person granted, and every choice against our recommendation."""
    out = []
    for d in store["escalation"]:
        out.append(f"Step 7 stopped and a person chose: {CHOICE_TEXT[d['choice']].lower()} (one extra try granted).")
        if d["followed"] is False:
            out.append(f"Chose differently from our recommendation on step 7. Their reason: {d['reason']}")
    return out


TIMED_OUT_TEXT = ("No answer came in time, so the safe choice was applied: this is shown as an assumption and listed "
                  "for the reviewer at sign-off. You can still answer it.")
EFFECT_NOTE = "The dashboard figures themselves are worked out at the next step, from the answers given here."


DATE_ORIGINS = ("trial_balance_date", "balance_sheet_date", "ageing_date")   # ageing_date: contract v34
INTAKE_ORIGINS = ("account_class", *DATE_ORIGINS, "bank_source",
                  "ageing_class", "payment_source")   # contract v34 (A4a; owner 2026-11-14, B4)
INTAKE_TEXT = {
    "account_class": "Which class does the account \"{account}\" belong to? It appears in: {docs}.",
    "trial_balance_date": "The trial balance \"{doc}\" does not print the date it is \"as at\". Which date is it?",
    "balance_sheet_date": "The balance sheet \"{doc}\" does not print the date it is \"as at\". Which date is it?",
    "bank_source": "The bank book \"{book}\" and the bank statement \"{statement}\" cover the same dates. Which one "
                   "should the figures use for this bank account?",
    "ageing_date": "The ageing list \"{doc}\" does not print the date it is \"as at\". Which date is it?",
    "ageing_class": "Is the ageing list \"{doc}\" money customers owe the business, or money the business owes?",
    "payment_source": "No bank statement covers some dates of the payment register \"{doc}\". Should the figures "
                      "count its payments on those dates?",
}
DOC_WORDS = {"trial_balance": "a trial balance", "general_ledger": "a general ledger", "account_ledger": "an account ledger",
             "balance_sheet": "a balance sheet"}


def _intake_view(q: dict, answer: dict | None, reg, jd: Path) -> dict:
    """An account-class, trial-balance-date or bank-source question (04 §9; decision 17, owner decisions A1, A2 and
    2026-10-17): the choices step 7 offers, with no recommendation (none is built for these, 04 §6.8)."""
    origin = q["origin"]
    if origin == "account_class":
        text = INTAKE_TEXT[origin].format(account=q["account"],
                                          docs=", ".join(DOC_WORDS.get(d, d) for d in q["doc_types"]))
    elif origin in DATE_ORIGINS:
        text = INTAKE_TEXT[origin].format(doc=q["doc"])
    elif origin in ("ageing_class", "payment_source"):
        text = INTAKE_TEXT[origin].format(doc=q["files"][0])
    else:
        text = INTAKE_TEXT[origin].format(book=q["files"][0], statement=q["files"][1])
    timed_out = answer is None and (q.get("answer") or {}).get("via") == "timeout"
    out = {"question_id": q["question_id"], "kind": origin, "text": text, "word": None,
           "money": None, "blocks": bool(q.get("blocks_gate")),
           "timed_out": timed_out, "timed_out_text": TIMED_OUT_TEXT if timed_out else None,
           "options": [{"id": o["id"], "label": o["label"], "category": None, "effect": "", "effect_note": EFFECT_NOTE,
                        # the choice that needs more from the person: a class from the list, or a typed date
                        "needs": ("class" if origin == "account_class" and o.get("account_class") is None else
                                  "date" if o.get("as_at") == "other" else None)}
                       for o in q["options"]],
           "other_categories": [], "recommendation": None, "no_recommendation": q.get("no_recommendation_text"),
           "answer": None if answer is None else {"option": answer["option"], "category": answer.get("shown"),
                                                  "reason": answer.get("reason"), "at": answer["at"]}}
    if origin == "account_class":      # option B: the class is picked from the list (labels.yaml account_classes)
        out["classes"] = [{"class": k, "label": c.label} for k, c in sorted(reg.account_classes.items())]
    if origin in DATE_ORIGINS:
        lo, hi = _date_range(jd)
        out["date_range"] = {"from": lo, "to": hi}
    return out


def _person_view(q: dict, answer: dict | None, names: dict[str, str], currency: str) -> dict:
    """Is this payee a person? (D-63; step 7 part 4.6): step 7's own question text and options (owner, 2026-10-27).
    "Not sure" leaves the payee grouped with other individuals, the privacy-safe side."""
    timed_out = answer is None and (q.get("answer") or {}).get("via") == "timeout"
    return {"question_id": q["question_id"], "kind": "person", "text": _fill(q["text_tpl"], names), "word": None,
            "money": _money(q.get("money"), currency), "blocks": bool(q.get("blocks_gate")),
            "timed_out": timed_out, "timed_out_text": TIMED_OUT_TEXT if timed_out else None,
            "options": [{"id": o["id"], "label": o["label"], "category": None, "effect": "", "effect_note": EFFECT_NOTE}
                        for o in q["options"]],
            "other_categories": [], "recommendation": None, "no_recommendation": q.get("no_recommendation_text"),
            "answer": None if answer is None else {"option": answer["option"], "category": None,
                                                   "reason": answer.get("reason"), "at": answer["at"]}}


def _check_person(q: dict, store: dict, option: str | None, reason: str | None) -> dict:
    if any(a["subject"] == q["subject"] for a in store["person"]):
        raise TivorError("changed", "ALREADY_ANSWERED", "This question already has an answer.",
                         "Reload the page to see it.")
    chosen = next((o for o in q["options"] if o["id"] == option), None)
    if chosen is None:
        raise _invalid("That is not one of the choices for this question.", "Pick one of the listed choices.")
    saved = {"question_id": q["question_id"], "subject": q["subject"], "party_key": q["party_key"],
             "is_person": chosen["is_person"], "option": option, "reason": reason, "at": now().isoformat()}
    store["person"].append(saved)
    return saved


def _date_range(jd: Path) -> tuple[str | None, str | None]:
    """The first and last day of the job's fiscal years: a typed trial-balance date must fall inside them."""
    from pg.labels.step7 import _job_fiscal_years
    manifest = load_manifest(latest_fact_store(jd))
    fys = _job_fiscal_years(manifest, _read(jd / "job.json"))
    return (fys[0][1].isoformat(), fys[-1][2].isoformat()) if fys else (None, None)


def _check_intake(job: dict, q: dict, store: dict, *, option: str | None, account_class: str | None,
                  as_at: str | None, reason: str | None) -> dict:
    """S7-2: one answer to an account-class, trial-balance-date or bank-source question, kept in step 7's own answer
    format (`account_key`/`account_class`, `file_id`/`as_at`, `bank_source`/`choice`)."""
    origin = q["origin"]
    if any(a["subject"] == q["subject"] for a in store["intake"]):
        raise TivorError("changed", "ALREADY_ANSWERED", "This question already has an answer.",
                         "Reload the page to see it.")
    chosen = next((o for o in q["options"] if o["id"] == option), None)
    if chosen is None:
        raise _invalid("That is not one of the choices for this question.", "Pick one of the listed choices.")
    key = q["subject"].split(":", 1)[1]
    if origin == "account_class":
        if chosen["account_class"] is None:          # "Choose its class from the list"
            classes = load_labels().account_classes
            if account_class not in classes:
                raise _invalid("Choose the account's class from the list.", "Pick a class from the list.")
            cls, shown = account_class, classes[account_class].label
        else:
            cls, shown = chosen["account_class"], chosen["label"]
        answer = {"account_key": key, "account_class": cls}
    elif origin in DATE_ORIGINS:
        iso = chosen["as_at"]
        if iso == "other":                            # "Another date (type it)"
            lo, hi = _date_range(job_dir(job))
            try:
                picked = datetime.fromisoformat(as_at or "").date() if len(as_at or "") == 10 else None
            except ValueError:
                picked = None
            if picked is None:
                raise _invalid("Type the date as year-month-day, for example 2024-03-31.", "Type a real date.")
            if lo is None or not lo <= picked.isoformat() <= hi:
                raise _invalid(f"The date must fall inside the job's years ({lo} to {hi}).", "Type a date inside them.")
            iso = picked.isoformat()
        answer, shown = {"file_id": q["file_id"], "as_at": iso}, (iso or chosen["label"])
    elif origin in ("ageing_class", "payment_source"):   # contract v34: keyed by the file, as step 7 reads them
        answer, shown = {origin: key, "choice": chosen["choice"]}, chosen["label"]
    else:
        answer, shown = {"bank_source": key, "choice": chosen["choice"]}, chosen["label"]
    saved = {"question_id": q["question_id"], "subject": q["subject"], "origin": origin, "option": option,
             "answer": answer, "shown": shown, "reason": reason, "at": now().isoformat()}
    store["intake"].append(saved)
    return saved


def _label_effect(category: str | None, name: dict, reg, currency: str) -> str:
    """What choosing this category does to the name's money: the amount is code's sum of the name's locked lines."""
    money_in, money_out = Decimal(name["money_in"]), Decimal(name["money_out"])
    if category in (None, "unsorted_assumed"):
        return f"{_money(str(money_in + money_out), currency)} stays unsorted and is shown as an assumption."
    cat = reg.categories[category]
    amount = money_in if cat.allows("in") and not cat.allows("out") else money_out if cat.allows("out") and not cat.allows("in") \
        else money_in + money_out
    text = f"{_money(str(amount), currency)} is counted as {cat.label}."
    if category == "customer_receipts":
        return text + " It counts as customer collections where it matches invoices."
    if category.startswith("own_transfer"):
        return text + " It is left out of money in and money out."
    if cat.allows("in") and not cat.allows("out"):
        return text + " It is never counted as customer collections."
    return text + (" It counts in operating spend." if cat.operating else " It is not counted in operating spend.")


def _x17_effect(option: str, kind: str | None, amount: Decimal, currency: str) -> str:
    """What each answer to a warning-word question does (how step 7 applies it: 04 §9.5, X17-T01; owner decision
    X2 (a): a reviewed payment or invoice answer opens a re-sort question)."""
    shown = _money(str(abs(amount)), currency)
    if kind == "payment":   # owner decisions 2 and 3 (2026-10-15)
        return (f"{shown} leaves its category and is shown as unsorted, marked as an assumption." if option == "A" else
                "No figure changes now: the line goes to your questions to be re-sorted.")
    if kind == "invoice":
        return {"A": "No figure changes: it waits for a person to review it.",
                "B": "No figure changes: it stays an ordinary sale."}.get(
            option, "No figure changes now: the invoice goes to your questions, to keep it in sales or take it out.")
    return {"A": f"{shown} stays out of customer collections until it is confirmed.",
            "B": f"{shown} can count as customer collections where it matches invoices.",
            "C": f"{shown} stays out of customer collections for good, as an advance or deposit."}.get(
        option, "No figure changes.")


def _resort_effect(option: dict, kind: str | None, amount: Decimal, reg, currency: str) -> str:
    """Re-sort questions (owner decision X2 (a)): a payment's new category, or an invoice kept in / taken out of sales."""
    if kind == "invoice":
        return ("The invoice stays in sales." if option["id"] == "A" else
                "The invoice stays in sales until a person records an exclusion fact for it; then it leaves sales and "
                "every figure built on sales.")
    money = str(abs(amount))
    return _label_effect(option.get("category"),
                         {"money_in": money if amount > 0 else "0", "money_out": money if amount < 0 else "0"},
                         reg, currency)


def _signed(record: dict) -> Decimal:
    """A locked line's money, signed as step 7 signs it: the printed `amount`, or for an account-ledger line (a Tally
    bank book, decision 17 stage 1) debit minus credit, a debit to the bank account being money in."""
    if "amount" in record and record["amount"] is not None:
        return record["amount"]
    return (record.get("debit") or Decimal(0)) - (record.get("credit") or Decimal(0))


def _directions_of_record(record: dict) -> set[str]:
    return {"in" if _signed(record) >= 0 else "out"}


def _set_aside(labels: dict, records: dict, currency: str) -> list[dict]:
    """Money step 7 sorted but the figures leave out: own-account transfers, and receipts held out of collections."""
    def total(ids) -> Decimal:
        return sum((abs(_signed(records[r])) for r in ids), Decimal(0))
    own_in = [r for r, lab in labels.items() if lab["category"] == "own_transfer_in"]
    own_out = [r for r, lab in labels.items() if lab["category"] == "own_transfer_out"]
    held = [r for r, lab in labels.items() if lab["hold"] == "yes"]
    rows = [("own_transfer_in", own_in, "Moved in from the client's own accounts: not counted as money in"),
            ("own_transfer_out", own_out, "Moved out to the client's own accounts: not counted as money out"),
            ("held", held, "Receipts kept out of customer collections (an advance, a deposit or an open question); "
                           "they stay in money in")]
    return [{"what": what, "label": label, "lines": str(len(ids)), "amount": _money(str(total(ids)), currency)}
            for what, ids, label in rows if ids]


STAND_INS = ("Stand-ins: the three AI sortings and the separate AI check are recorded answers played back, "
             "because the AI connection is not built yet. Your answers here are real.")


def _signoff_text(item: dict, names: dict[str, str]) -> str:
    if item.get("text"):
        return _fill(item["text"], names)
    if item["kind"] == "label_differs_from_recommendation":
        return f"{item['question_id']}: you chose differently from our recommendation. Your reason: {item.get('reason')}"
    if item["kind"] == "rejected_answer":
        return f"An answer was not used: {item.get('problem')}"
    return item["kind"].replace("_", " ")


def _directions(q: dict, out: Path) -> set[str]:
    pk = q["subject"].split(":", 1)[1]
    n = next(n for n in _read(out / "names.json") if n["party_key"] == pk)
    return {d for d, v in (("in", n["money_in"]), ("out", n["money_out"])) if Decimal(v) > 0}


def _fits(q: dict, dirs: set[str], reg) -> list[dict]:
    """Every category this money could be (for "Something else"); never `unknown`."""
    listed = {o.get("category") for o in q["options"]}
    return [{"category": k, "label": c.label} for k, c in sorted(reg.categories.items())
            if k not in listed and k not in ("unknown", "unsorted_assumed") and any(c.allows(d) for d in dirs)]


# ---------------------------------------------------------------- the person's answer

def _record(job: dict, record_id: str) -> dict | None:
    store_dir = latest_fact_store(job_dir(job))
    for f in load_manifest(store_dir)["files"]:
        if f["doc_type"] == "bank_statement":
            for r in read_records(store_dir / "records" / f"{f['file_id']}.parquet"):
                if r["record_id"] == record_id:
                    return r
    return None


def _invalid(message: str, fix: str) -> TivorError:
    return TivorError("invalid", "INVALID", message, fix)


def answer_step7(job: dict, question_id: str, *, option: str | None, category: str | None,
                 reason: str | None, account_class: str | None = None, as_at: str | None = None) -> None:
    """`labels.decide`: check one answer, keep it, and write one audit row whatever the outcome (S4; 02 §8)."""
    payload = {"question_id": question_id, "option": option, "category": category, "reason": reason,
               "account_class": account_class, "as_at": as_at}
    try:
        saved = _check_and_keep(job, question_id, option=option, category=category, reason=reason,
                                account_class=account_class, as_at=as_at)
    except TivorError as e:
        _audit(job, "refused", payload, None, f"{question_id}: answer refused ({e.reason})")
        raise
    _audit(job, "ok", payload, saved, f"{question_id}: answer saved")


def _audit(job: dict, outcome: str, payload: dict, saved: dict | None, reason: str) -> None:
    """Ids and hashes only: the person's reason is free text, so it reaches the log only inside `input_sha256`."""
    audit.append(job_dir(job), audit.event(
        action="labels.decide", actor_kind="person", channel="web", outcome=outcome, user_id=PERSON, role="analyst",
        client_id=job["client_id"], job_id=job["id"], input_sha256=audit.sha256_of(payload),
        output_sha256=audit.sha256_of(saved) if saved else None, reason=reason))


def _check_and_keep(job: dict, question_id: str, *, option: str | None, category: str | None,
                    reason: str | None, account_class: str | None = None, as_at: str | None = None) -> dict:
    out = job_dir(job) / "step7"
    if job["steps"][7] in ("locked", "ready") or not (out / "questions.json").exists():
        raise TivorError("changed", "NOT_READY", "This step has not asked any questions yet.", "Run the steps first.")
    q = next((x for x in _read(out / "questions.json") if x["question_id"] == question_id), None)
    if q is None:
        raise not_found("question")
    store = _answers(job)
    if any(a["question_id"] == question_id for a in store["label"] + store["x17"] + store["resort"]):
        raise TivorError("changed", "ALREADY_ANSWERED", "This question already has an answer.",
                         "Reload the page to see it.")
    reason = (reason or "").strip() or None
    if q.get("origin") == "person":                # D-63: is this payee a person?
        saved = _check_person(q, store, option, reason)
        _write(_store(job), store)
        return saved
    if q.get("origin") in INTAKE_ORIGINS:          # S7-2
        saved = _check_intake(job, q, store, option=option, account_class=account_class, as_at=as_at, reason=reason)
        _write(_store(job), store)
        return saved
    if (option is None) == (category is None):
        raise _invalid("Choose one of the options, or one category under \"Something else\".", "Pick one and try again.")
    rec = q.get("recommendation")
    stamp = now().isoformat()
    if q.get("check") == "X-17-resort":
        rid = q["subject"].split(":", 1)[1]
        if option is not None and option not in {o["id"] for o in q["options"]}:
            raise _invalid("That is not one of the choices for this question.", "Pick one of the listed choices.")
        if category is not None:     # "Something else": only for a payment, and it must fit the money's direction
            reg = load_labels()
            record = _record(job, rid)
            if record is None or q["options"][0].get("category") is None:
                raise _invalid("An invoice can only be kept in sales or taken out.", "Pick one of the listed choices.")
            if category not in reg.categories or category in ("unknown", "unsorted_assumed"):
                raise _invalid("That is not a category we use.", "Pick a category from the list.")
            if not any(reg.categories[category].allows(d) for d in _directions_of_record(record)):
                raise _invalid("That category does not fit this money: money in can't be a kind of money out, "
                               "and money out can't be a kind of money in.", "Pick a category that fits.")
        saved = {"question_id": question_id, "record_id": rid, "resort": True, "option": option or "by_hand",
                 "category": category, "reason": reason, "at": stamp}
        store["resort"].append(saved)
    elif q.get("check") == "X-17":
        if option not in {o["id"] for o in q["options"]}:
            raise _invalid("That is not one of the choices for this question.", "Pick one of the listed choices.")
        saved = {"question_id": question_id, "record_id": q["subject"].split(":", 1)[1],
                 "option": option, "reason": reason, "at": stamp}
        store["x17"].append(saved)
    else:
        reg = load_labels()
        if option is not None:
            chosen = next((o for o in q["options"] if o["id"] == option), None)
            if chosen is None:
                raise _invalid("That is not one of the choices for this question.", "Pick one of the listed choices.")
            category = chosen["category"]
        elif category not in reg.categories or category in ("unknown", "unsorted_assumed"):
            raise _invalid("That is not a category we use.", "Pick a category from the list.")
        if not any(reg.categories[category].allows(d) for d in _directions(q, out)):
            raise _invalid("That category does not fit this money: money in can't be a kind of money out, "
                           "and money out can't be a kind of money in.", "Pick a category that fits.")
        if rec and category != rec["category"] and not reason:
            raise _invalid("Please say why you chose differently from our recommendation.",
                           "Write a short reason; it is shown to the reviewer at sign-off.")
        saved = {"question_id": question_id, "party_key": q["subject"].split(":", 1)[1],
                 "category": category, "option": option or "by_hand", "reason": reason, "at": stamp}
        store["label"].append(saved)
    _write(_store(job), store)
    return saved


# ---------------------------------------------------------------- step 8: computing every figure twice

def run_step8(job: dict) -> tuple[str, str]:
    """Compute every figure twice (both results must be byte-equal) and lock the numbers. Needs step 7 passed.
    STAND-IN: the separate AI check of step 8 is the sample's recorded answers (development-and-testing/testdata/<sample>/replay)."""
    from pg.efm.step8 import run_step8 as step8
    sample = sample_for(job)
    jd = job_dir(job)
    g7 = jd / "step7" / "gate.json"
    if sample is None or not g7.exists() or _read(g7).get("status") != "passed":
        return "locked", "Waits for every bank line to be sorted."
    r8 = step8(jd, replay_dir=sample / "replay")
    return r8["status"], STEP8_TEXT.get(r8["status"], r8["status"])


CONSOLE_STAND_INS = ("Stand-in: the separate AI check is recorded answers played back, because the AI connection is "
                     "not built yet. Both calculations are real.")


def compute_view(job: dict) -> dict:
    """`compute.status` (02 §19) for the console's file job: services.orchestrator.compute_status.view, the one
    implementation the MCP tool pg_compute_status also uses."""
    return _compute_view(job_dir(job), job["steps"][8], stand_ins=CONSOLE_STAND_INS)
