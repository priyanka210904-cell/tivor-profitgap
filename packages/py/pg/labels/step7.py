"""Step 7: label every transaction (04-PIPELINE.md §3 step 7, §8, §9; CLAUDE.md §9.2 items 40, 57, 61, 92).

Order, cheapest and most reliable first:
  1. hard rules (labels.yaml) and fact-file rules, per bank line;
  2. the client's fact file (`classification` facts), per name;
  3. label memory: the client's own rows, then cross-client rows confirmed in >= 2 clients;
  4. a vote of 3 separate fresh AI sessions (3 prompt variants); only a unanimous vote is accepted;
  5. the person queue: split votes, sensitive classes, and names above the money threshold labelled only
     by the vote, biggest money first. Unanswered: the conservative option (unsorted, tagged A).
Then the money-weighted tester (and its rules), the X-17 lexicon scan on the final labels, and gate G7 (a pure
function of the evidence).

Each try writes a new folder `step7/runs/R<run>/A<attempt>/`, sealed with `try.json` (summary, status and a SHA-256
of every file) and never written again; `step7/` holds a copy of the latest try for the steps that follow.

    result = run_step7_with_retries(job_dir, job=job, facts=facts, memory=memory, provider=provider, answers=answers)
    (one try: run_step7(..., attempt=n, send_back=..., previous_failing=...))
"""

from __future__ import annotations

import hashlib
import random
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from pg import audit
from pg.compute.inputs import labels_digest, latest_fact_store
from pg.core import canonical
from pg.core.decimal_ctx import D, fixed
from pg.core.periods import calendar_of, fiscal_years, resolve
from pg.core.registry import load_yaml, settings
from pg.freeze.locator import OriginalReader
from pg.freeze.store import inventory_ids_of, load_manifest, locator_of, printed_of, read_records, verify
from pg.labels import carry
from pg.labels import tasks as T
from pg.labels.memory import LabelMemory
from pg.labels.names import apply_aliases, assign_party_keys, extract_name, normalise, reference_payee
from pg.labels.registry import LabelsRegistry, load_labels

LABELS_SCHEMA = pa.schema([("record_id", pa.string()), ("file_id", pa.string()), ("party_key", pa.string()),
                           ("category", pa.string()), ("label_source", pa.string()), ("tag", pa.string()),
                           ("hold", pa.string()), ("account_class", pa.string()), ("as_at", pa.string()),
                           ("feeds", pa.string()), ("bank_account", pa.string()),
                           ("payee_kind", pa.string())])   # contract v19 (part 4.6c): the person vote, on bank lines
# Owner decision 2026-10-17: a bank-class ledger and a bank statement of the same dates never both feed the figures;
# a person confirms which one does. `feeds = no` marks the file that does not (both engines leave its rows out).
BANK_SOURCE_CHOICES = ("statement", "ledger", "both")
AGEING_CLASS_CHOICES = ("receivables", "payables", "leave_out")   # contract v34, choice A4a (owner 2026-11-14)
PAYMENT_SOURCE_CHOICES = ("records", "count")   # owner, 2026-11-14 (refines B4): a payment register counts only
                                                # where a person chose it, for dates no bank statement covers
# Owner decision A1 (a), 2026-10-16: trial-balance and general-ledger accounts get a class from labels.yaml
# `account_classes`, only through a person-confirmed `classification` fact or a person's answer.
ACCOUNT_TYPES = ("trial_balance", "general_ledger", "balance_sheet")   # v31: a balance sheet's lines, as a TB's
DATED_TYPES = {"trial_balance": "trial balance", "balance_sheet": "balance sheet",
               "ageing": "ageing list"}   # contract v34: an ageing list is dated as a balance sheet is   # A2 (c): "as at" date
UNCLASSIFIED = "unclassified"
# 06 W-21: a judgement whose recommendation was blocked is listed for sign-off with exactly this line
NO_RECOMMENDATION_PROVED = "No recommendation: we couldn't prove one"
ZERO = Decimal(0)
CANNOT = "CANNOT_DETERMINE"
STRONG_SOURCES = ("rule", "fact", "memory", "person", "tester_rule")
# 04 §3 step 7 "Retries" and §2.4: failures another try can fix (a fresh vote, a fresh tester session).
RETRYABLE = frozenset({"vote_submissions_accepted", "tester_accepted", "tester_found_no_wrong_label",
                       "person_vote_submissions_accepted"})
# Item 92: checks that only a person's pending answers hold open.
WAITING = frozenset({"queue_settled", "names_above_threshold_labelled"})


@dataclass
class NameInfo:
    norm: str
    party_key: str = ""
    printed: str = ""
    records: list[dict[str, Any]] = field(default_factory=list)
    has_invoices: bool = False
    value_in: Decimal = ZERO
    value_out: Decimal = ZERO
    category: str | None = None

    @property
    def directions(self) -> set[str]:
        return {r["direction"] for r in self.records}

    def direction_word(self) -> str:
        d = self.directions
        return "both" if len(d) == 2 else ("in_only" if d == {"in"} else "out_only")


@dataclass
class Label:
    category: str
    source: str
    tag: str = "V"
    hold: str = "no"


def hard_rule(rec: dict, reg: LabelsRegistry, lenders: set[str], related: set[str]):
    """The first hard rule of labels.yaml that fits one line (04 §9.2 step 1: first match wins), or None."""
    for rule in reg.rules:
        if rule.direction != rec["direction"]:
            continue
        if rule.fact == "lender" and rec["norm"] not in lenders:
            continue
        if rule.fact == "related_party" and rec["norm"] not in related:
            continue
        if rule.regex and not rule.regex.search(rec["description"]):
            continue
        return rule
    return None


def _fact_names(facts: list[dict], kind: str, reg: LabelsRegistry, subject: str | None = None) -> set[str]:
    return {normalise(f["value"]["v"], reg) for f in facts
            if f["kind"] == kind and f["status"] == "active" and (subject is None or f["subject"] == subject)}


def rekey_answers(answers: list[dict], key_of: dict[str, str], aliases: dict[str, str], reg) -> None:
    """Point each answer saved with its name (`party_name`) at that name's key in this try. `key_of`: normalised
    name (after aliases) -> party key. A name that is no longer a party gets a key no question has, so the answer is
    refused and listed, never applied to another name. Answers saved without a name keep their key."""
    for a in answers:
        if a.get("party_name"):
            norm = apply_aliases(normalise(a["party_name"], reg), aliases)
            a["party_key"] = key_of.get(norm, f"PK-GONE:{a['party_name']}")


def _fact_backing(facts: list[dict], reg: LabelsRegistry):
    """`backing(label, norm)` -> the id of the active, person-recorded fact a line's label rests on, else None.

    A label rests on a fact when it came from that fact (`fact:<id>`, a `classification`) or from a hard rule that
    needs a fact-file list (`related_party`, `lender`) whose fact names this line's party (04 §9.2). Only facts with a
    `recorded_by` (entered by a person) count; any other label, including votes, memory and pattern rules, never does.
    """
    by_id, by_norm = {}, {}
    for f in facts:
        if f.get("status") != "active" or not f.get("recorded_by"):
            continue
        if f["kind"] == "classification":
            by_id[f["fact_id"]] = normalise(f["subject"], reg)
        elif f["kind"] == "related_party" or (f["kind"] == "routing" and f["subject"] == "lender"):
            by_norm.setdefault(("related_party" if f["kind"] == "related_party" else "lender",
                                normalise(f["value"]["v"], reg)), f["fact_id"])
    rule_fact = {r.id: r.fact for r in reg.rules if r.fact}

    def backing(label: Label | None, norm: str) -> str | None:
        if label is None:
            return None
        kind, _, ref = label.source.partition(":")
        if kind == "fact":
            return ref if by_id.get(ref) == norm else None
        if kind == "rule" and ref in rule_fact:
            return by_norm.get((rule_fact[ref], norm))
        return None
    return backing


def _covering(names: list[NameInfo], attr: str, share: Decimal) -> set[str]:
    """Party keys of the largest names that together cover `share` of the value (stop at the name that crosses)."""
    ranked = sorted((n for n in names if getattr(n, attr) > 0), key=lambda n: (-getattr(n, attr), n.party_key))
    total = sum((getattr(n, attr) for n in ranked), ZERO)
    out, running = set(), ZERO
    for n in ranked:
        if total == 0 or running >= total * share:
            break
        out.add(n.party_key)
        running += getattr(n, attr)
    return out


def _in_x17_scope(rec: dict, lab: "Label", scope: set[str], info: "NameInfo") -> bool:
    """A bank line is scanned when it can count in customer collections or operating spend (04 §9.5, E2E C5): its
    category is in scope, or it is money in left `unknown` / `unsorted_assumed` from a name with invoices, which the
    matching rule may still take as a customer receipt (CONTRACT.md §4)."""
    if lab.category in scope:
        return True
    if rec["direction"] == "in" and lab.category == "related_party_in":
        return True    # owner decision Q15 (2026-10-22): a person may re-sort it as a customer's payment routed through
                       # the related party, which then goes to matching and sub-step 8a
    return rec["direction"] == "in" and lab.category in ("unknown", "unsorted_assumed") and info.has_invoices


def _lexicon_hit(text: str, terms: list[str]) -> str | None:
    for term in terms:
        if re.search(rf"\b{re.escape(term)}\b", text, re.IGNORECASE):
            return term
    return None


def _submit_checked(provider, task: dict, check, submissions: list[dict]) -> tuple[str, dict, list[str]]:
    """Submit a task; a bad shape gets one re-ask with the validator message (04 §2.4), which is not a try.
    A second bad shape, a refusal or wrong work stands as a rejected submission (a failed try)."""
    session, sub = provider.submit(task)
    problems = check(sub, session)
    if T.is_bad_shape(problems):
        submissions.append({"task_id": task["task_id"], "session": session, "canary": T.session_canary(session),
                            "verdict": "reasked", "reasons": problems})
        session, sub = provider.submit(dict(task, reask={"validator_message": problems}))
        problems = check(sub, session)
    submissions.append({"task_id": task["task_id"], "session": session, "canary": T.session_canary(session),
                        "verdict": "rejected" if problems else "accepted", "reasons": problems})
    return session, sub, problems


class Step7Error(RuntimeError):
    pass


TRY_FILE = "try.json"


def new_run_dir(job_dir: Path) -> Path:
    """`step7/runs/R<nn>/`: one folder per run of step 7. A re-run (stale step, CLAUDE.md §9.2 item 93) counts its
    tries from 1 again, so a try is identified by (run, attempt), as `gate_results` and `submissions` are (02 §5)."""
    runs = job_dir / "step7" / "runs"
    taken = [int(d.name[1:]) for d in runs.glob("R*") if d.is_dir() and d.name[1:].isdigit()] if runs.exists() else []
    run_dir = runs / f"R{max(taken, default=0) + 1:02d}"
    run_dir.mkdir(parents=True)
    return run_dir


def _file_hashes(try_dir: Path) -> dict[str, str]:
    return {f.relative_to(try_dir).as_posix(): canonical.sha256_hex(f.read_bytes())
            for f in sorted(try_dir.rglob("*")) if f.is_file() and f.name != TRY_FILE}


def _seal(try_dir: Path, result: dict, attempt: int, send_back: frozenset[str],
          by_hand: frozenset[str] = frozenset()) -> None:
    """Close a try: its summary, its status and a SHA-256 of every file it wrote. Nothing writes to it afterwards."""
    canonical.write(try_dir / TRY_FILE, {
        "run": try_dir.parent.name, "attempt": attempt, "status": result["status"], "problems": result["problems"],
        "failing_set": result.get("failing_set"), "sent_back": sorted(send_back),
        **({"by_hand": sorted(by_hand)} if by_hand else {}), "files": _file_hashes(try_dir)})


def verify_try(try_dir: Path) -> list[str]:
    """Problems if a sealed try was changed after it closed (a file edited, added or removed); empty if untouched."""
    sealed = canonical.read(try_dir / TRY_FILE)["files"]
    now = _file_hashes(try_dir)
    problems = [f"{name}: changed after the try closed" for name in sorted(set(sealed) & set(now)) if sealed[name] != now[name]]
    problems += [f"{name}: removed after the try closed" for name in sorted(set(sealed) - set(now))]
    problems += [f"{name}: added after the try closed" for name in sorted(set(now) - set(sealed))]
    return problems


def _publish(try_dir: Path, step_dir: Path) -> None:
    """Make this try the current one: `step7/` holds a copy of its files (what step 8 and the rest read). Only the
    copies are replaced; `step7/runs/` (every try ever made) is never touched."""
    for entry in step_dir.iterdir():
        if entry.name == "runs":
            continue
        shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
    shutil.copytree(try_dir, step_dir, dirs_exist_ok=True)


def run_step7_with_retries(job_dir: Path, *, registry_dir: Path | None = None, extra_tries: int = 0,
                           **kwargs) -> dict[str, Any]:
    """Run step 7 up to the retry limit (04 §2.4, §3 step 7 "Retries"): names the tester found wrong go back to a
    fresh vote; the same failing set twice in a row escalates at once. Each try is kept, unchanged, in
    `step7/runs/R<nn>/A<n>/`; the run's tries are listed in its `attempts.json` (copied to `step7/attempts.json`).
    `extra_tries`: tries a person granted on the escalation card (`send_back`, 04 §3.18; item 78)."""
    limit = int(settings(registry_dir)["retry_limit"]["default"]) + extra_tries
    run_dir = new_run_dir(job_dir)
    send_back: frozenset[str] = frozenset()
    previous = None
    history = []
    for attempt in range(1, limit + 1):
        result = run_step7(job_dir, attempt=attempt, send_back=send_back, previous_failing=previous,
                           registry_dir=registry_dir, try_dir=run_dir / f"A{attempt}", max_tries=limit, **kwargs)
        history.append({"attempt": attempt, "status": result["status"], "problems": result["problems"],
                        "failing_set": result.get("failing_set"), "sent_back": sorted(send_back),
                        "try_dir": (run_dir / f"A{attempt}").relative_to(job_dir / "step7").as_posix()})
        if result["status"] != "retrying":
            break
        send_back = send_back | frozenset(result["failing_set"]["wrong_label_names"])
        previous = result["failing_set"]
    canonical.write(run_dir / "attempts.json", history)
    canonical.write(job_dir / "step7" / "attempts.json", history)
    return result


def run_step7(job_dir: Path, *, job: dict, facts: list[dict], memory: LabelMemory, provider,
              answers: list[dict] | None = None, timeout_elapsed: bool = False, attempt: int = 1,
              send_back: frozenset[str] = frozenset(), previous_failing: dict | None = None,
              originals_dir: Path | None = None, registry_dir: Path | None = None,
              try_dir: Path | None = None, by_hand: frozenset[str] = frozenset(),
              max_tries: int | None = None) -> dict[str, Any]:
    """One try of step 7. `send_back`: party keys a tester found wrongly labelled on an earlier try; they skip
    label memory and go to the fresh vote. `previous_failing`: the earlier try's failing set (stagnation check).
    `answers`: label answers carry `party_key` + `category`; X-17 answers carry `record_id` + `option`.
    `originals_dir`: where the original files are kept (default `<job>/files`); recommendation proof is re-read there.
    `try_dir`: the new folder this try writes (default: a new run's `A<attempt>`); it must not exist yet.
    `by_hand`: party keys a person chose to label by hand on the escalation card (04 §3.18 `label_by_hand`; owner
    2026-10-27): they skip label memory and the vote and become label questions for the person, largest money first.
    `max_tries`: the try limit when a person granted extra tries (default: the `retry_limit` setting)."""
    out = try_dir or new_run_dir(job_dir) / f"A{attempt}"
    if out.exists():
        raise Step7Error(f"{out} already holds a try; a try is never written twice")
    (out / "tasks").mkdir(parents=True)

    def finish(result: dict[str, Any]) -> dict[str, Any]:
        _seal(out, result, attempt, send_back, by_hand)
        _publish(out, job_dir / "step7")
        return result

    reg = load_labels(registry_dir)
    st = settings(registry_dir)
    ls = st["labels"]
    store = latest_fact_store(job_dir)

    # ---- 0. the locked data must still match its fingerprint (04 P6-1) ----
    changed = verify(store)
    if changed:
        result = {"gate": "G7", "status": "escalated", "passed": False, "checks": {"data_locked": False},
                  "problems": changed, "escalation": {"choices": ["report_bug"],
                                                      "recommendation": None, "text": "The locked data changed after step 6."}}
        canonical.write(out / "gate.json", result)
        return finish(result)

    manifest = load_manifest(store)
    reader = OriginalReader(store, originals_dir or job_dir / "files")
    label_answers = [a for a in answers or [] if "party_key" in a and "is_person" not in a]
    person_answers = [a for a in answers or [] if "party_key" in a and "is_person" in a]   # part 4.6
    x17_answers = [a for a in answers or [] if "record_id" in a and not a.get("resort")]
    resort_answers = [a for a in answers or [] if "record_id" in a and a.get("resort")]   # owner decision X2 (a)
    account_answers = [a for a in answers or [] if "account_key" in a]                    # owner decision A1 (a)
    date_answers = [a for a in answers or [] if "file_id" in a and "as_at" in a]          # owner decision A2 (c)
    source_answers = [a for a in answers or [] if "bank_source" in a]                     # owner decision 2026-10-17
    stmt_answers = [a for a in answers or [] if "statement_account" in a]                 # owner, 2026-10-28 (v29)
    payment_answers = [a for a in answers or [] if "payment_source" in a]                 # owner, 2026-11-14 (B4)
    ageing_answers = [a for a in answers or [] if "ageing_class" in a]                    # owner, 2026-11-14 (A4a)
    bank, sales, other, ledger = [], [], [], []   # other §6.3 types are frozen and carried to the model, not labelled
    cards: list[dict] = []                        # contract v29: card lines are labelled like bank lines (owner 2026-10-28)
    purchases: list[dict] = []                    # decision 17 stage 2: bills keyed by their supplier, as sales are
    payments: list[dict] = []                     # contract v34: a payment register, keyed by its payee
    ageings: list[dict] = []                      # contract v34: an ageing list, keyed by its party
    book_rows: dict[str, list[dict]] = {}         # decision 17 stage 1: account ledgers, by file
    for f in manifest["files"]:
        rows = read_records(store / "records" / f"{f['file_id']}.parquet")
        if f["doc_type"] in ACCOUNT_TYPES:
            ledger.extend(dict(r, doc_type=f["doc_type"], **({"account": r["label"]}   # v31: its printed line name
                                                             if f["doc_type"] == "balance_sheet" else {}))
                          for r in rows)
            continue
        if f["doc_type"] == "account_ledger":    # an account keyed by its printed name (owner rule 2026-10-16)
            name = f["controls"]["ledger_name"]["printed"]
            book_rows[f["file_id"]] = rows
            ledger.extend(dict(r, doc_type="account_ledger", account=name) for r in rows)
            continue
        {"bank_statement": bank, "sales_register": sales, "purchase_register": purchases,
         "credit_card_statement": cards, "payment_register": payments,
         "ageing": ageings}.get(f["doc_type"], other).extend(rows)

    # ---- 0b. account classes (A1) and, for bank-class ledgers, which file feeds each bank account (2026-10-17) ----
    # Decided before labelling, because a bank-class ledger's lines are labelled like bank lines. Its questions are
    # numbered and added to the queue after the label questions (step 7b below).
    acct_q, acct_signoff, acct_rejected, acct_waiting = [], [], [], []
    accounts = _classify_accounts(ledger, facts, reg, account_answers, acct_q, job, acct_signoff, acct_rejected,
                                  acct_waiting, timeout_elapsed=timeout_elapsed)
    bank_books = sorted(fid for fid, rows in book_rows.items()
                        if rows and accounts["by_record"][rows[0]["record_id"]][0] == "bank")
    sources = _bank_sources(manifest, bank_books, facts, source_answers, job, acct_q, acct_signoff, acct_rejected,
                            acct_waiting, timeout_elapsed=timeout_elapsed)
    not_feeding = sources["not_feeding"]
    separate = sources["separate"]   # owner decision C, 2026-10-20: bank books a person said are another account
    stmt_accounts = _statement_accounts(manifest, not_feeding, facts, stmt_answers, job, acct_q, acct_signoff,
                                        acct_rejected, acct_waiting, timeout_elapsed=timeout_elapsed)
    card_of = {r["file_id"]: r.get("card_last4") or "" for r in cards}
    pay_src = _payment_sources(manifest, payments, bank_books, not_feeding, facts, payment_answers, job, acct_q,
                               acct_signoff, acct_rejected, acct_waiting, timeout_elapsed=timeout_elapsed)
    counted = pay_src["counted"]
    ageing = _ageing_classes(manifest, facts, ageing_answers, job, acct_q, acct_signoff, acct_rejected, acct_waiting,
                             timeout_elapsed=timeout_elapsed)
    book_waiting = [q["question_id"] for q in acct_q
                    if q["question_id"] in acct_waiting and "account_ledger" in q.get("doc_types", ())]
    if book_waiting:
        # Item 92: whether a ledger is a bank book (so which lines are bank lines) depends on these answers, so nothing
        # is labelled, voted on or checked until a person gives them. The questions are written now, so the person
        # sees them at once; before 2026-11-19 they were only written after the votes and the label check, which then
        # waited on an empty sample (J-2026-A7D807). Questions about other accounts never change which lines are
        # labelled, so they hold the step as before without stopping the votes.
        result = {"gate": "G7", "attempt": attempt, "status": "waiting_person", "passed": False,
                  "checks": {"queue_settled": False}, "problems": ["queue_settled"],
                  "waiting_for": "account_questions", "waiting_questions": list(acct_waiting)}
        canonical.write(out / "questions.json", acct_q)
        canonical.write(out / "names.json", [])
        # Each ledger line with its account's class as it stands (a book still waiting is `unclassified`, tagged A,
        # never a bank line); bank and other lines get their labels only once the step goes on.
        held = {}
        for r in ledger:
            cls, source, tag = accounts["by_record"][r["record_id"]]
            held[r["record_id"]] = {"party_key": None, "category": "n/a", "label_source": source, "tag": tag,
                                    "hold": "no", "account_class": cls, "as_at": "",
                                    "feeds": "no" if r["file_id"] in not_feeding else "yes", "bank_account": "",
                                    "payee_kind": "n/a"}
        canonical.write(out / "labels.json", held)
        canonical.write(out / "new_facts.json", accounts["new_facts"] + sources["new_facts"]
                        + pay_src["new_facts"] + ageing["new_facts"])
        canonical.write(out / "signoff_items.json",
                        acct_signoff + [{"kind": "rejected_answer", **r} for r in acct_rejected])
        canonical.write(out / "gate.json", result)
        return finish(result)

    def account_of(fid: str) -> str:
        """CONTRACT v7/v29 `bank_account`: `book:<file_id>` for a separate bank book, `statement:<file_id>` for a bank
        statement that is not the first account (v29), `card:<last4>` on card lines, `main` for every other bank line."""
        if fid in card_of:
            return f"card:{card_of[fid]}"
        return f"book:{fid}" if fid in separate else stmt_accounts.get(fid, "main")

    # ---- 1. names and party keys ----
    aliases = {normalise(f["subject"], reg): normalise(f["value"]["v"], reg)
               for f in facts if f["kind"] == "alias" and f["status"] == "active"}
    lenders = _fact_names(facts, "routing", reg, subject="lender")
    related = _fact_names(facts, "related_party", reg)
    classified = {normalise(f["subject"], reg): (f["value"]["v"], f["fact_id"]) for f in facts
                  if f["kind"] == "classification" and f["status"] == "active"}
    names: dict[str, NameInfo] = {}
    recs: list[dict[str, Any]] = []
    for r in bank + cards:
        if r["file_id"] in not_feeding:
            continue                              # a person chose the bank book for this account
        if r["file_id"] in card_of:               # v29: a card amount is the change in the balance OWED; money out = +
            r = dict(r, amount=-r["amount"])
        narration = r["description"] or ""       # a line of a "checks paid" list prints no description (null, N5)
        ref = (r.get("check_number") or "").strip()   # an Indian bank prints the payee of a transfer in its Ref No.
        printed_name = reference_payee(ref, narration) or extract_name(narration, reg)   # column (J-2026-41D95A)
        if ref and re.search(r"[A-Za-z]", ref):  # the reference words reach the rules and the votes too
            narration = f"{narration} {' '.join(ref.split())}".strip()
        norm = apply_aliases(normalise(printed_name, reg), aliases)
        info = names.setdefault(norm, NameInfo(norm, printed=printed_name))
        rec = {"record_id": r["record_id"], "file_id": r["file_id"], "seq": r["seq"], "date": r["date"],
               "direction": "out" if r["amount"] < 0 else "in", "abs_amount": abs(r["amount"]),
               "description": narration, "printed": printed_of(r), "locator": locator_of(r),
               "inventory_ids": inventory_ids_of(r), "norm": norm}
        info.records.append(rec)
        recs.append(rec)
    book_line_ids = set()
    for fid in bank_books:                        # a bank-class ledger that feeds is a bank record (04 §9.2)
        if fid in not_feeding:
            continue
        for r in book_rows[fid]:
            if r["is_composite"]:
                continue                          # only the parts of an "(as per details)" voucher count (04 A-14)
            amount = (r["debit"] or ZERO) - (r["credit"] or ZERO)   # a debit to the bank account is money in
            printed_name = r["party"] or ""
            norm = apply_aliases(normalise(printed_name, reg), aliases)
            info = names.setdefault(norm, NameInfo(norm, printed=printed_name))
            pr = printed_of(r)
            rec = {"record_id": r["record_id"], "file_id": r["file_id"], "seq": r["seq"], "date": r["date"],
                   "direction": "out" if amount < 0 else "in", "abs_amount": abs(amount),
                   # the hard rules read the voucher type too ("Contra" -> own-account transfer, 04 §9.2)
                   "description": " ".join(x for x in (r["voucher_type"], r["party"], r["description"]) if x),
                   "printed": dict(pr, amount=pr.get("debit") if r["debit"] else pr.get("credit"),
                                   description=" ".join(x for x in (pr.get("voucher_type"), pr.get("party"),
                                                                    r["description"]) if x)),
                   "locator": locator_of(r), "inventory_ids": inventory_ids_of(r), "norm": norm}
            info.records.append(rec)
            recs.append(rec)
            book_line_ids.add(r["record_id"])
    payment_line_ids = set()
    for r in payments:                            # owner, 2026-11-14: a payment a person counted (dates no bank statement
        if r["record_id"] not in counted:         # covers) is sorted exactly as a bank payment is
            continue
        printed_name = r["payee"] or ""
        norm = apply_aliases(normalise(printed_name, reg), aliases)
        info = names.setdefault(norm, NameInfo(norm, printed=printed_name))
        pr = printed_of(r)
        rec = {"record_id": r["record_id"], "file_id": r["file_id"], "seq": r["seq"], "date": r["date"],
               "direction": "out", "abs_amount": abs(r["amount"]),
               "description": " ".join(x for x in (r["payee"], r["reference"]) if x),
               "printed": dict(pr, description=" ".join(x for x in (pr.get("payee"), pr.get("reference")) if x)),
               "locator": locator_of(r), "inventory_ids": inventory_ids_of(r), "norm": norm}
        info.records.append(rec)
        recs.append(rec)
        payment_line_ids.add(r["record_id"])
    for r in sales:
        norm = apply_aliases(normalise(r["customer"], reg), aliases)
        names.setdefault(norm, NameInfo(norm, printed=r["customer"])).has_invoices = True
    for r in purchases:   # decision 17 stage 2: a supplier's bills share the key its bank payments get (same name rules)
        norm = apply_aliases(normalise(r["vendor"], reg), aliases)
        names.setdefault(norm, NameInfo(norm, printed=r["vendor"]))
    for r in ageings:     # contract v34: an ageing party shares the key its bank lines and invoices get
        norm = apply_aliases(normalise(r["party"] or "", reg), aliases)
        names.setdefault(norm, NameInfo(norm, printed=r["party"] or ""))
    for r in payments:    # contract v34: a payee shares the key its bank payments get (same name rules)
        norm = apply_aliases(normalise(r["payee"] or "", reg), aliases)
        names.setdefault(norm, NameInfo(norm, printed=r["payee"] or ""))
    keys = assign_party_keys(set(names))
    for norm, info in names.items():
        info.party_key = keys[norm]
        info.records.sort(key=lambda x: x["seq"])
    by_pk = {i.party_key: i for i in names.values()}
    # A stored answer follows its name, not its key: an alias fact merges two names, and keys can move with it. An
    # answer whose name is no longer a party here is refused below ("no open ... question") and listed, never applied
    # to another name. Answers saved without a name keep their key as before.
    rekey_answers(label_answers + person_answers, {n: i.party_key for n, i in names.items()}, aliases, reg)
    labels: dict[str, Label] = {}

    # ---- 2. hard rules and fact-file rules, per line ----
    asked: dict[str, Any] = {}   # record_id -> the `ask: person` rule that matched it (owner answers 5c, 5b-us)
    for rec in recs:
        rule = hard_rule(rec, reg, lenders, related)
        if rule is not None and rule.ask:
            asked[rec["record_id"]] = rule
        elif rule is not None:
            labels[rec["record_id"]] = Label(rule.category, f"rule:{rule.id}")

    def asked_rules(info: NameInfo) -> list:
        return [asked[r["record_id"]] for r in info.records if r["record_id"] in asked]

    def label_name(info: NameInfo, category: str, source: str, tag: str = "V", overwrite_sources=(),
                   direction: str | None = None) -> None:
        cat = reg.categories[category]
        for rec in info.records:
            cur = labels.get(rec["record_id"])
            if direction and rec["direction"] != direction:   # a per-direction question labels its own lines only
                continue
            if (cur is None or cur.source.split(":")[0] in overwrite_sources) and cat.allows(rec["direction"]):
                labels[rec["record_id"]] = Label(category, source, tag)

    # ---- 3. fact file and label memory, per name ----
    memory_hits = {}
    for info in names.values():
        if not info.records or all(r["record_id"] in labels for r in info.records):
            continue
        if info.norm in classified and classified[info.norm][0] in reg.categories:
            label_name(info, classified[info.norm][0], f"fact:{classified[info.norm][1]}")
            continue
        if info.party_key in send_back or info.party_key in by_hand:
            continue  # wrong per the tester: back to a vote (04 §9.4); or a person labels it by hand (04 §3.18)
        if asked_rules(info):
            continue  # unclear wording: the vote gives a recommendation and a person decides; memory never does
        hit = memory.lookup(info.norm)
        if hit:
            memory_hits[info.party_key] = hit.scope
            label_name(info, hit.category, f"memory:{hit.scope}")

    # ---- 4. the vote ----
    unsettled = [i for i in names.values() if any(r["record_id"] not in labels for r in i.records)]
    hand_names = sorted((i for i in unsettled if i.party_key in by_hand), key=lambda i: i.party_key)
    vote_names = sorted((i for i in unsettled if i.party_key not in by_hand), key=lambda i: i.party_key)
    # Phase C (owner 2026-11-19): a name whose lines are exactly as in the previous round keeps that round's three
    # accepted votes; a name a tester sent back, or one whose lines changed, is voted on afresh (pg.labels.carry)
    carried_rows: list[dict[str, Any]] = []
    carried = carry.previous_votes(job_dir) if ls.get("carry_votes", True) not in (False, "no", "off") else {}
    current = carry.rows_by_id(store, manifest) if carried else {}

    def carried_for(info: NameInfo, field: str) -> dict[int, str] | None:
        c = carried.get(info.norm)
        if not c or not c.get(field) or info.party_key in send_back or info.party_key in by_hand:
            return None
        rows = [current[r["record_id"]] for r in info.records if r["record_id"] in current]
        if len(rows) != len(info.records) or carry.fingerprint(rows, info.has_invoices) != c["fp"]:
            return None
        carried_rows.append({"party_key": info.party_key, "normalised": info.norm, "kind": field, "from_run": c["run"],
                             "votes": {str(k): v for k, v in sorted(c[field].items())}})
        return dict(c[field])

    votes: dict[str, dict[int, str]] = {i.party_key: {} for i in vote_names}
    fresh_names = []
    for info in vote_names:
        kept = carried_for(info, "votes")
        if kept:
            votes[info.party_key] = kept
        else:
            fresh_names.append(info)
    # The person vote (D-63; owner 2026-10-24) is asked in the same three sessions as the label vote (owner,
    # 2026-12-09): one task per batch and variant answers the label of each name that needs one and, for each payee
    # with money out, whether it is a natural person. Every payee with money out is asked, whatever labelled its
    # money, unless the client's own memory answers it; a payee with no printed name is not asked.
    persons: dict[str, dict[str, str]] = {}
    person_names = []
    for info in sorted(names.values(), key=lambda i: i.party_key):
        if not any(r["direction"] == "out" for r in info.records):
            continue
        remembered = memory.lookup_person(info.norm) if hasattr(memory, "lookup_person") else None
        if remembered:
            persons[info.party_key] = {"is_person": remembered, "source": "memory"}
        elif info.printed.strip():
            person_names.append(info)
        else:
            persons[info.party_key] = {"is_person": "unconfirmed", "source": "no_printed_name"}
    person_votes: dict[str, dict[int, str]] = {i.party_key: {} for i in person_names}
    fresh_persons = []
    for info in person_names:            # Phase C: unchanged payees keep the previous round's three person votes
        kept = carried_for(info, "persons")
        if kept:
            person_votes[info.party_key] = kept
        else:
            fresh_persons.append(info)
    ask = {i.party_key: i for i in fresh_names} | {i.party_key: i for i in fresh_persons}
    vote_tasks = T.make_vote_tasks(job["job_code"], [ask[k] for k in sorted(ask)], int(ls["vote_batch_size"]),
                                   attempt, label_keys={i.party_key for i in fresh_names},
                                   person_keys={i.party_key for i in fresh_persons})
    person_tasks: list[dict[str, Any]] = []            # no separate person tasks any more (kept for the outputs)
    person_rows: list[dict[str, Any]] = []
    sessions: dict[str, str] = {}
    vote_rows, submissions = [], []
    directions = {i.party_key: i.directions for i in vote_names}
    if hasattr(provider, "prepare"):   # the queue posts the whole batch at once (services/orchestrator/steps78.py)
        provider.prepare(vote_tasks)
    for task in vote_tasks:
        canonical.write(out / "tasks" / f"{task['task_id']}.json", {k: v for k, v in task.items() if k != "inputs"})
        (out / "tasks" / f"{task['task_id']}.inputs.txt").write_text(task["inputs"], encoding="utf-8")
        session, sub, problems = _submit_checked(
            provider, task, lambda sb, ss, t=task: T.check_vote(t, sb, reg, directions, sessions, ss), submissions)
        if problems:
            continue
        sessions[task["task_id"]] = session
        variant = int(task["kind"][-1])
        for v in sub["votes"]:
            votes[v["party_key"]][variant] = v["category"]
            vote_rows.append({"party_key": v["party_key"], "task_id": task["task_id"], "category": v["category"]})
        for v in sub.get("persons", []):
            person_votes[v["party_key"]][variant] = v["is_person"]
            person_rows.append({"party_key": v["party_key"], "task_id": task["task_id"], "is_person": v["is_person"]})
        if sub.get("notes", {}).get("injection_suspect") == "yes":
            submissions[-1]["injection_suspect"] = sub["notes"]["text"]
    unanimous: dict[str, str] = {}
    for pk, vs in votes.items():
        cats = [vs.get(v) for v in (1, 2, 3)]
        if None not in cats and len(set(cats)) == 1 and cats[0] != CANNOT:
            unanimous[pk] = cats[0]
            label_name(by_pk[pk], cats[0], "vote:unanimous")

    # ---- 5. the money threshold (04 §9.4) ----
    own = ("own_transfer_in", "own_transfer_out")
    for info in names.values():
        for rec in info.records:
            if labels.get(rec["record_id"]) and labels[rec["record_id"]].category in own:
                continue
            if rec["direction"] == "in":
                info.value_in += rec["abs_amount"]
            else:
                info.value_out += rec["abs_amount"]
    named = [i for i in names.values() if i.records]
    total_in = sum((i.value_in for i in named), ZERO)
    total_out = sum((i.value_out for i in named), ZERO)
    share = D(ls["money_threshold_share"])
    required = {i.party_key for i in named if (total_in and i.value_in >= total_in * share)
                or (total_out and i.value_out >= total_out * share)}
    required |= _covering(named, "value_in", D(ls["coverage_share"])) | _covering(named, "value_out", D(ls["coverage_share"]))

    # ---- 6. the person queue (label questions) ----
    questions: list[dict[str, Any]] = []
    for info in vote_names:
        pk = info.party_key
        reasons = []
        if pk not in unanimous:
            reasons.append("split_vote")
        else:
            if reg.categories[unanimous[pk]].sensitive:
                reasons.append("sensitive_class")
            if pk in required:
                reasons.append("vote_only_above_threshold")
        unclear = asked_rules(info)
        if unclear:
            reasons.append("unclear_wording")
        if reasons:
            questions.append(_label_question(info, votes[pk], unanimous.get(pk), reasons, pk in required, reg, reader,
                                             ask_options=_ask_options(unclear)))
    for info in hand_names:   # 04 §3.18 label_by_hand: no vote; a person decides, and the step waits for it
        # every category is money in or money out: a name with both is asked once per direction (J-2026-C5111D)
        ways = sorted(info.directions) if len(info.directions) == 2 else [None]
        for way in ways:
            questions.append(_label_question(info, {}, None, ["by_hand"], True, reg, reader, direction=way,
                                             ask_options=_ask_options(asked_rules(info))))
    questions.sort(key=lambda q: (-D(q["money"]), q["subject"]))
    for n, q in enumerate(questions, start=1):
        q["question_id"] = f"Q7-{n:04d}"

    # ---- 7. apply the person's decisions, then the conservative option where none came ----
    signoff: list[dict[str, Any]] = []
    rejected_answers = []
    by_subject = {(q["subject"], q.get("direction")): q for q in questions}
    for q in questions:
        if q["recommendation_blocked"]:   # 04 §6.8 rule 1: the block is logged and listed for sign-off
            signoff.append({"kind": "recommendation_blocked", "subject": q["subject"], "question_id": q["question_id"],
                            "text": NO_RECOMMENDATION_PROVED})
    # an answer that names its direction is the newer form (a name asked per direction): it is applied last and wins
    for a in sorted(label_answers, key=lambda a: a.get("direction") is not None):
        way = a.get("direction")
        if way is None and a["category"] in reg.categories and reg.categories[a["category"]].direction in ("in", "out"):
            way = reg.categories[a["category"]].direction
        q = by_subject.get((f"party:{a['party_key']}", way)) or by_subject.get((f"party:{a['party_key']}", None))
        problem = None
        if q is None:
            problem = "no open label question for this name"
        elif a["category"] not in reg.categories or a["category"] == "unknown":
            problem = f"{a['category']!r} is not a category"
        elif not any(reg.categories[a["category"]].allows(d)
                     for d in ([q["direction"]] if q.get("direction") else by_pk[a["party_key"]].directions)):
            problem = f"{a['category']!r} does not fit the direction of this name's money"
        elif q["recommendation"] and a["category"] != q["recommendation"]["category"] and not a.get("reason"):
            problem = "a reason is needed when choosing differently from our recommendation"
        if problem:
            rejected_answers.append({"party_key": a["party_key"], "problem": problem})
            continue
        rec_cat = q["recommendation"]["category"] if q["recommendation"] else None
        followed = None if rec_cat is None else (a["category"] == rec_cat)
        option = next((o["id"] for o in q["options"] if o["category"] == a["category"]), "by_hand")
        q["answer"] = {"choice": option, "category": a["category"], "by": a.get("by"), "via": "web",
                       "followed": followed, "override_reason": a.get("reason")}
        if a["category"] == "unsorted_assumed":
            label_name(by_pk[a["party_key"]], "unsorted_assumed", "person", "A", overwrite_sources=("vote", "person"),
                       direction=q.get("direction"))
        else:
            label_name(by_pk[a["party_key"]], a["category"], "person", "V", overwrite_sources=("vote", "person"),
                       direction=q.get("direction"))
        if followed is False:
            signoff.append({"kind": "label_differs_from_recommendation", "subject": q["subject"],
                            "question_id": q["question_id"], "reason": a.get("reason")})
    waiting = []
    for q in questions:
        if q["answer"] is not None:
            continue
        info = by_pk[q["subject"].split(":", 1)[1]]
        if not timeout_elapsed:
            if q["blocks_gate"]:
                waiting.append(q["question_id"])   # item 92: a question the gate needs holds the step
            else:
                # Item 42: it becomes an assumption only after the timeout; 04 §11.3: it never holds the step.
                # Until then a vote label on the name stays, tagged A, because no person has confirmed it.
                for rec in info.records:
                    lab = labels.get(rec["record_id"])
                    if lab is not None and lab.source.startswith("vote"):
                        lab.tag = "A"
                signoff.append({"kind": "label_question_pending", "subject": q["subject"], "question_id": q["question_id"],
                                "text": "This question is waiting for an answer; the name's money is not confirmed yet."})
            continue
        how = "timed_out" if q["blocks_gate"] else "deferred_as_assumption"
        q["answer"] = {"choice": "assumption", "category": "unsorted_assumed", "by": None, "via": "timeout",
                       "followed": None, "override_reason": None}
        label_name(info, "unsorted_assumed", f"question:{how}", "A", overwrite_sources=("vote",),
                   direction=q.get("direction"))
        signoff.append({"kind": how, "subject": q["subject"], "question_id": q["question_id"],
                        "text": "No answer came; the money is shown as unsorted and marked as an assumption."})
    for rec in recs:  # lines no source could label
        labels.setdefault(rec["record_id"], Label("unknown", "none", "A"))

    # ---- 7a. the person vote's result (asked with the label vote in step 4): only a unanimous yes or no counts;
    # anything else becomes a person question, which never holds the step (the payee stays grouped until answered).
    if carried_rows:
        canonical.write(out / "carried_votes.json", carried_rows)
    answered = {a["party_key"]: a for a in person_answers}
    for info in person_names:
        pk = info.party_key
        got = [person_votes[pk].get(v) for v in (1, 2, 3)]
        if None not in got and len(set(got)) == 1 and got[0] in ("yes", "no"):
            persons[pk] = {"is_person": got[0], "source": "vote"}
            continue
        # stored as a `label` question (02 kinds) of origin `person`; "Not sure" = option A, a person, so the payee
        # stays grouped (the privacy-safe side, D-63)
        q = {"kind": "label", "origin": "person", "origin_step": 7, "subject": f"person:{pk}", "party_key": pk,
             "text_tpl": f"Is {{{{p:{pk}}}}} a person (an individual) or a business?",
             "options": [{"id": "A", "is_person": "yes", "label": "A person"},
                         {"id": "B", "is_person": "no", "label": "A business or other body"}],
             "conservative_option": "A",
             "votes": {str(v): person_votes[pk].get(v) for v in (1, 2, 3)},
             "money": fixed(info.value_out, 2), "blocks_gate": False, "recommendation": None,
             "recommendation_blocked": False, "why_queued": ["split_vote"], "answer": None,
             "question_id": f"Q7-{len(questions) + 1:04d}"}
        a = answered.get(pk)
        if a and a["is_person"] in ("yes", "no"):
            q["answer"] = {"choice": "A" if a["is_person"] == "yes" else "B", "is_person": a["is_person"],
                           "by": a.get("by"), "via": "web"}
            persons[pk] = {"is_person": a["is_person"], "source": "person"}
        else:
            if a:
                rejected_answers.append({"party_key": pk, "problem": f"{a['is_person']!r} is not yes or no"})
            persons[pk] = {"is_person": "unconfirmed", "source": "question_open"}
            signoff.append({"kind": "person_question_pending", "subject": q["subject"], "question_id": q["question_id"],
                            "text": "Nobody has said yet whether this payee is a person, so it is shown in a group."})
        questions.append(q)
    asked = {i.party_key for i in person_names}
    for a in person_answers:
        if a["party_key"] not in asked:
            rejected_answers.append({"party_key": a["party_key"], "problem": "no open person question for this payee"})

    # ---- 7b. the account-class and bank-source questions decided in 0b join the queue after the label questions ----
    renumber = {}
    for q in acct_q:
        renumber[q["question_id"]] = f"Q7-{len(questions) + 1:04d}"
        q["question_id"] = renumber[q["question_id"]]
        questions.append(q)
    waiting += [renumber.get(i, i) for i in acct_waiting]
    signoff += [dict(x, question_id=renumber[x["question_id"]]) if x.get("question_id") in renumber else x
                for x in acct_signoff]
    rejected_answers += acct_rejected
    # ---- 7c. the date each trial balance is "as at" (owner decision A2 (c)) ----
    tb_dates = _trial_balance_dates(manifest, facts, job, date_answers, questions, signoff, rejected_answers, waiting,
                                    timeout_elapsed=timeout_elapsed)

    # ---- 8. the tester: a money-weighted sample of names (04 §9.4) ----
    weights = sorted(named, key=lambda i: (-(i.value_in + i.value_out), i.party_key))
    top = _covering([NameInfo(i.norm, i.party_key, value_in=i.value_in + i.value_out) for i in named], "value_in",
                    D(ls["test_top_share"]))
    rest = [i.party_key for i in weights if i.party_key not in top]
    seed = int(hashlib.sha256(f"{job['job_id']}:label_test".encode()).hexdigest(), 16)
    picked = sorted(random.Random(seed).sample(rest, min(int(ls["test_random_names"]), len(rest))))
    sample = [by_pk[pk] for pk in sorted(top | set(picked))]
    record_cats = {rid: lab.category for rid, lab in labels.items()}
    test_task = T.make_test_task(job["job_code"], sample, [t["task_id"] for t in vote_tasks], reg, record_cats, attempt)
    sample_ids = {r["record_id"] for i in sample for r in i.records}
    if not sample_ids:
        # Nothing to re-judge: no line in this job needs a category. A check of an empty sample proves nothing, so
        # none is posted; the evidence says so and the reviewer sees it at sign-off (2026-11-19, J-2026-A7D807).
        tsession, tproblems = None, []
        tsub = {"verdict": "not_run", "findings": [], "checklist": {}}
        signoff.append({"kind": "label_check_not_needed",
                        "text": "No money lines needed a category in this job, so there was nothing for the separate "
                                "label check to look at."})
    else:
        canonical.write(out / "tasks" / f"{test_task['task_id']}.json",
                        {k: v for k, v in test_task.items() if k != "inputs"})
        (out / "tasks" / f"{test_task['task_id']}.inputs.txt").write_text(test_task["inputs"], encoding="utf-8")
        if hasattr(provider, "prepare"):
            provider.prepare([test_task])
        tsession, tsub, tproblems = _submit_checked(
            provider, test_task, lambda sb, ss: T.check_test(test_task, sb, sample_ids, sessions, ss), submissions)
    wrong_names, wrong_findings = set(), []
    backing = _fact_backing(facts, reg)
    if not tproblems:
        for f in tsub["findings"]:
            if f["kind"] != "label":
                continue
            rule = T.parse_rule(T.rule_test(f)) if f["rule"] else None
            applied = rule is not None and rule[1] in reg.categories
            if rule:
                hits = [rec for rec in recs if rule[0].lower() in rec["description"].lower()
                        and reg.categories[rule[1]].allows(rec["direction"])] if applied else []
                for rec in hits:
                    labels[rec["record_id"]] = Label(rule[1], f"tester_rule:{f['finding_id']}")
                _audit_tester_rule(job_dir, job, test_task["task_id"], attempt, tsession, f, hits, applied)
            if not applied:
                cited = [rec for rec in recs if rec["record_id"] in f["record_ids"]]
                fact_ids = [backing(labels.get(rec["record_id"]), rec["norm"]) for rec in cited]
                if f.get("severity") == "cosmetic" and cited and all(fact_ids):
                    # owner decision 2026-11-11: a cosmetic finding on lines sorted from a fact a person recorded does
                    # not fail the gate; it goes to the sign-off list. Blocking findings, and any cited line not
                    # sorted from such a fact, still count as wrong labels below.
                    signoff.append({"kind": "label_check_not_proven_fact_backed", "finding_id": f["finding_id"],
                                    "party_keys": sorted({names[rec["norm"]].party_key for rec in cited}),
                                    "fact_ids": sorted(set(fact_ids)), "record_ids": sorted(f["record_ids"]),
                                    "text": "The separate check could not prove this category from the bank lines "
                                            "alone; it rests on a fact a person recorded. Please confirm it."})
                    continue
                # W13, the person decides (kamal 7239f02): a doubt about lines a person labelled, with no rule code can
                # apply, cannot be settled by another vote; it goes on the sign-off list instead of holding the step
                mine = [rec for rec in cited if (lab := labels.get(rec["record_id"])) is not None and lab.source == "person"]
                if mine and len(mine) == len(cited):
                    signoff.append({"kind": "tester_questioned_person_label", "finding_id": f["finding_id"],
                                    "party_keys": sorted({names[r["norm"]].party_key for r in mine}),
                                    "record_ids": sorted(r["record_id"] for r in mine),
                                    "text": "The label check doubted a category a person chose; the person's "
                                            "choice stands. The reviewer sees it at sign-off."})
                    continue
                # 2026-11-19 (J-2026-A7D807, user-approved): a cosmetic note on lines that are already "unsorted,
                # assumed" (tagged A, listed for sign-off) names no wrong label: there is no firm label to be wrong,
                # and another vote cannot settle a question that already timed out. It goes on the sign-off list.
                # Blocking findings, and a note that also cites any firmly labelled line, still count below.
                assumed = [rec for rec in cited
                           if (lab := labels.get(rec["record_id"])) is not None and lab.category == "unsorted_assumed"]
                if f.get("severity") == "cosmetic" and cited and len(assumed) == len(cited):
                    signoff.append({"kind": "label_check_note_on_assumed_lines", "finding_id": f["finding_id"],
                                    "party_keys": sorted({names[rec["norm"]].party_key for rec in cited}),
                                    "record_ids": sorted(f["record_ids"]), "note": f["text"],
                                    "text": "The label check suggested a category for lines left unsorted as an "
                                            "assumption. They stay unsorted; please confirm or sort them."})
                    continue
                pks = sorted({names[rec["norm"]].party_key for rec in cited})
                wrong_names.update(pks)
                if pks:
                    wrong_findings.append({"finding_id": f["finding_id"], "rule": T.rule_test(f), "party_keys": pks})

    # ---- 9. X-17 composition lexicon scan (04 §9.5, E2E C5), on the FINAL labels ----
    # After the tester's rules, so a re-label can neither skip a line nor release a held advance (X17-T01).
    terms = reg.lexicon_for(job["country"]) + sorted(f["value"]["v"] for f in facts
                                                      if f["kind"] == "related_party" and f["status"] == "active")
    scope = set(reg.x17_scope) | {k for k, c in reg.categories.items() if c.operating}
    x17 = []
    for rec in recs:
        lab = labels[rec["record_id"]]
        if not _in_x17_scope(rec, lab, scope, names[rec["norm"]]):
            continue
        term = _lexicon_hit(rec["description"], terms)
        if term:
            kind = "payment" if rec["direction"] != "in" else (
                "related_receipt" if lab.category == "related_party_in" else "receipt")
            x17.append({"record_id": rec["record_id"], "term": term, "category": lab.category, "kind": kind})
            if kind == "receipt":
                lab.hold = "yes"  # kept out of customer collections until a person answers (04 X17-T01); money from a
                                  # related party (Q15) is not in customer collections, so nothing is held
    for r in sales:
        term = _lexicon_hit(_invoice_text(r), terms)
        if term:
            x17.append({"record_id": r["record_id"], "term": term, "category": "n/a", "kind": "invoice"})
    for hit in x17:
        q = _x17_question(hit, by_pk, recs, sales)
        q["question_id"] = f"Q7-{len(questions) + 1:04d}"
        questions.append(q)
        hit["question_id"] = q["question_id"]
    rejected_answers += _apply_x17_answers(questions, x17, x17_answers, labels, signoff,
                                           timeout_elapsed=timeout_elapsed, audit_to=(job_dir, job, attempt))
    excluded = _excluded_invoices(facts, sales, signoff)
    rejected_answers += _resort_lines(questions, x17, resort_answers, labels, reg,
                                      {r["record_id"]: r["direction"] for r in recs}, excluded, signoff,
                                      timeout_elapsed=timeout_elapsed)

    # ---- 10. the evidence and gate G7 ----
    # Split votes on names above the money threshold that no person has labelled (04 §3.18a, step-7 first row).
    split_above = sorted(q["subject"].split(":", 1)[1] for q in questions
                         if "split_vote" in q.get("why_queued", ()) and q["blocks_gate"]
                         and (q["answer"] is None or q["answer"]["via"] == "timeout"))
    evidence = _evidence(recs, labels, names, required, reg, ls, questions, x17, waiting, wrong_names,
                         tsub if not tproblems else None, submissions, vote_tasks,
                         split_above=split_above, wrong_findings=wrong_findings)
    evidence["accounts"] = accounts["summary"]
    evidence["bank_sources"] = sources["summary"]
    evidence["payment_sources"] = pay_src["summary"]
    evidence["ageing_classes"] = ageing["summary"]
    evidence["trial_balances"] = tb_dates["summary"]
    gate = gate7(evidence)
    problems = set(gate["problems"])
    vote_kind = {t["task_id"]: t["kind"] for t in vote_tasks + person_tasks}
    failing = {"problems": sorted(problems), "wrong_label_names": sorted(wrong_names),
               "rejected": sorted(vote_kind.get(s["task_id"], "label_test")
                                  for s in submissions if s["verdict"] == "rejected")}
    max_attempts = max_tries or int(st["retry_limit"]["default"])   # max_tries: the limit with tries a person granted
    reason = None
    if gate["passed"]:
        status = "passed"
    elif problems - RETRYABLE - (WAITING if waiting else frozenset()):
        status, reason = "escalated", "not_retryable"   # another vote cannot fix this: a person decides
    elif problems & RETRYABLE:
        if previous_failing == failing:
            status, reason = "escalated", "stagnation"   # 04 §2.4: the same failing set twice in a row
        elif attempt >= max_attempts:
            status, reason = "escalated", "tries_used"
        else:
            status = "retrying"
    else:
        status = "waiting_person"   # only the person's answers are missing (item 92): hold, don't escalate
    result = {"gate": "G7", "attempt": attempt, "status": status, **gate}
    if not gate["passed"]:
        result["failing_set"] = failing
    if status == "escalated":
        minutes = st["step_minutes"]["7"]["machine"]
        card = _escalation(evidence, gate["problems"], registry_dir,
                           CardContext(by_pk, questions, recs, reader, attempt, max_attempts, (minutes[0], minutes[1])))
        result["escalation"] = dict(card, reason=reason)
        if card["recommendation_blocked"]:   # ESC-T02: the block is logged
            blocked = card["recommendation_blocked"]
            audit.append(job_dir, audit.event(
                action="escalation.recommendation_blocked", actor_kind="code", channel="code", outcome="refused",
                client_id=job.get("client_id"), job_id=job["job_id"], attempt=attempt,
                input_sha256=audit.sha256_of(card["proof"]), output_sha256=audit.sha256_of(blocked["unconfirmed"]),
                reason=f"step 7 escalation: recommendation {blocked['rule_id']} not shown because {blocked['reason']}"))
            signoff.append({"kind": "recommendation_blocked", "subject": "escalation:step7",
                            "text": NO_RECOMMENDATION_PROVED})

    # ---- 11. write everything ----
    pk_of = {r["record_id"]: names[r["norm"]].party_key for r in recs}
    file_of = {r["record_id"]: r["file_id"] for r in recs}
    none = {"account_class": "n/a", "as_at": "", "feeds": "yes", "bank_account": "", "payee_kind": "n/a"}
    kind_of = {"yes": "person", "no": "not_person"}   # contract v19: anything else is `unconfirmed`
    rows = [{"record_id": rid, "file_id": file_of[rid], "party_key": pk_of[rid], "category": lab.category,
             "label_source": lab.source, "tag": lab.tag, "hold": lab.hold, **none,
             "payee_kind": kind_of.get(persons.get(pk_of[rid], {}).get("is_person"), "unconfirmed"),
             # a bank line, or a counted payment-register line (contract v34: `bank_account` "" on payment rows)
             "bank_account": "" if rid in payment_line_ids else account_of(file_of[rid]),
             **({"account_class": "bank"} if rid in book_line_ids else {})} for rid, lab in labels.items()]
    for r in bank:    # a bank statement a person chose not to use for its account (owner decision 2026-10-17)
        if r["file_id"] in not_feeding:
            rows.append({"record_id": r["record_id"], "file_id": r["file_id"], "party_key": None, "category": "n/a",
                         "label_source": "not_used:bank_source", "tag": "V", "hold": "no", "account_class": "n/a",
                         "as_at": "", "feeds": "no", "bank_account": "main", "payee_kind": "unconfirmed"})
    for r in sales:   # an invoice a person excluded from sales is held: both engines leave it out (CONTRACT §2.1 v3)
        fid = excluded.get(r["record_id"])
        rows.append({"record_id": r["record_id"], "file_id": r["file_id"],
                     "party_key": keys[apply_aliases(normalise(r["customer"], reg), aliases)],
                     "category": "n/a", "label_source": f"fact:{fid}" if fid else "not_labelled", "tag": "V",
                     "hold": "yes" if fid else "no", **none})
    for r in purchases:   # a bill: its supplier's key; nothing to sort (contract v10 reads category n/a)
        rows.append({"record_id": r["record_id"], "file_id": r["file_id"],
                     "party_key": keys[apply_aliases(normalise(r["vendor"], reg), aliases)],
                     "category": "n/a", "label_source": "not_labelled", "tag": "V", "hold": "no", **none})
    for r in (x for x in payments if x["record_id"] not in counted):   # counted ones are written above
        # owner decision B4 (contract v34): a payment register counts only where a person chose it over
        rows.append({"record_id": r["record_id"], "file_id": r["file_id"],   # the bank for that period; until then
                     "party_key": keys[apply_aliases(normalise(r["payee"] or "", reg), aliases)],   # it is kept as
                     "category": "n/a", "label_source": "not_used:payment_register", "tag": "V",    # records only
                     "hold": "no", **none, "feeds": "no", "payee_kind": "unconfirmed"})
    for r in ageings:     # contract v34 (A4a, A4b): its party, the class a person gave, the "as at" date a person or
        cls = ageing["by_file"].get(r["file_id"], "n/a")   # the file gave; unanswered, both stay empty: no rows
        rows.append({"record_id": r["record_id"], "file_id": r["file_id"],
                     "party_key": keys[apply_aliases(normalise(r["party"] or "", reg), aliases)],
                     "category": "n/a", "label_source": "not_labelled", "tag": "V", "hold": "no", **none,
                     "account_class": cls, "as_at": tb_dates["by_file"].get(r["file_id"], "")})
    for r in other:   # no party key: step 7 reads no names from these types yet (#4)
        rows.append({"record_id": r["record_id"], "file_id": r["file_id"], "party_key": None,
                     "category": "n/a", "label_source": "not_labelled", "tag": "V", "hold": "no", **none})
    for r in ledger:  # trial-balance, general-ledger and account-ledger lines: their account's class (A1 (a))
        if r["record_id"] in book_line_ids:
            continue      # a bank book's line: written above with its bank label
        cls, source, tag = accounts["by_record"][r["record_id"]]
        rows.append({"record_id": r["record_id"], "file_id": r["file_id"], "party_key": None, "category": "n/a",
                     "label_source": source, "tag": tag, "hold": "no", "account_class": cls,
                     "as_at": tb_dates["by_file"].get(r["file_id"], ""),   # "" = not used (A2: never guessed)
                     "feeds": "no" if r["file_id"] in not_feeding else "yes",
                     "bank_account": account_of(r["file_id"]) if cls == "bank" else "", "payee_kind": "n/a"})
    rows.sort(key=lambda x: x["record_id"])
    pq.write_table(pa.Table.from_pylist(rows, schema=LABELS_SCHEMA), out / "labels.parquet")
    # What this gate result vouches for: step 8 refuses to compute if either fingerprint changed (audit fix 2).
    result["fact_store"] = manifest["merkle_root"]
    result["labels_sha256"] = labels_digest(out / "labels.parquet")
    canonical.write(out / "labels.json", {r["record_id"]: {k: r[k] for k in (
        "party_key", "category", "label_source", "tag", "hold", "account_class", "as_at", "feeds", "bank_account",
        "payee_kind")}
        for r in rows})
    # Classification facts a person confirmed in this run; the caller adds them to the client's fact file (04 §8).
    canonical.write(out / "new_facts.json", accounts["new_facts"] + tb_dates["new_facts"] + sources["new_facts"]
                + pay_src["new_facts"] + ageing["new_facts"])
    # `normalised`: the name label memory and the vote rows key on (HMAC with the client's key, 02 §5.4 label_votes)
    canonical.write(out / "names.json", sorted(({"party_key": i.party_key, "name_as_printed": i.printed,
                                                 "normalised": i.norm,
                                                 "money_in": fixed(i.value_in, 2), "money_out": fixed(i.value_out, 2),
                                                 "has_invoices": i.has_invoices, "above_threshold": i.party_key in required,
                                                 # part 4.6 (D-63): yes | no | unconfirmed, and what decided it
                                                 "is_person": persons.get(i.party_key, {}).get("is_person", "not_asked"),
                                                 "person_source": persons.get(i.party_key, {}).get("source", "no_money_out")}
                                                for i in names.values()), key=lambda x: x["party_key"]))
    canonical.write(out / "label_votes.json", sorted(vote_rows, key=lambda v: (v["party_key"], v["task_id"])))
    canonical.write(out / "person_votes.json", sorted(person_rows, key=lambda v: (v["party_key"], v["task_id"])))
    canonical.write(out / "submissions.json", submissions)
    canonical.write(out / "questions.json", questions)
    canonical.write(out / "signoff_items.json", signoff + [{"kind": "rejected_answer", **r} for r in rejected_answers])
    canonical.write(out / "evidence.json", evidence)
    canonical.write(out / "gate.json", result)
    return finish(result)


def _audit_tester_rule(job_dir: Path, job: dict, task_id: str, attempt: int, session: str, finding: dict,
                       hits: list[dict], applied: bool) -> None:
    """One audit row per tester rule (S4; 02 §8; 04 §9.4 D-45): the rule id, how many records code applied it to,
    the tester's task, try and work session, and the outcome. The rule text can quote client narration, so only its
    hash is logged; the records it changed are logged as a hash of their ids (02 §8: ids and hashes only)."""
    fid = finding["finding_id"]
    reason = (f"tester rule {fid} from work session {session} applied to {len(hits)} records" if applied else
              f"tester rule {fid} from work session {session} not applied: its category is not in labels.yaml")
    audit.append(job_dir, audit.event(
        action="labels.tester_rule.apply", actor_kind="code", channel="code", outcome="ok" if applied else "refused",
        client_id=job.get("client_id"), job_id=job["job_id"], task_id=task_id, attempt=attempt,
        input_sha256=audit.sha256_of({"finding_id": fid, "rule": finding["rule"]}),
        output_sha256=audit.sha256_of(sorted(r["record_id"] for r in hits)), reason=reason))


def _locator_items(records: list[dict], reader: OriginalReader) -> list[dict[str, Any]]:
    """Proof items for lines, largest first. Code re-reads each amount at its locator in the original file (04 §6.8
    rule 1); `printed_value` is what it read there, and the item is confirmed only when that equals the printed amount
    of the locked record."""
    items = []
    for r in sorted(records, key=lambda r: (-r["abs_amount"], r["seq"])):
        seen = reader.reread(r["file_id"], r["locator"], printed=r["printed"].get("amount"),
                             inventory_ids=r.get("inventory_ids"))
        items.append({"kind": "file_locator", "ref": dict(r["locator"], file_id=r["file_id"]), "record_id": r["record_id"],
                      "printed_value": seen, "confirmed": seen is not None and seen == r["printed"]["amount"]})
    return items


def _evidence_items(info: NameInfo, reader: OriginalReader, n: int = 3) -> list[dict[str, Any]]:
    """Proof for a recommendation about a name: its largest lines, re-read in the original."""
    return _locator_items(sorted(info.records, key=lambda r: (-r["abs_amount"], r["seq"]))[:n], reader)


def _ask_options(rules: list) -> tuple[str, ...]:
    """The options the matching `ask: person` rules always offer, first rule first, each once."""
    out: list[str] = []
    for rule in rules:
        out += [o for o in rule.options if o not in out]
    return tuple(out)


def _label_question(info: NameInfo, votes: dict[int, str], unanimous: str | None, reasons: list[str],
                    blocks: bool, reg: LabelsRegistry, reader: OriginalReader,
                    direction: str | None = None, ask_options: tuple[str, ...] = ()) -> dict[str, Any]:
    """`direction`: "in" or "out" when a name with money both ways is asked once per direction (by hand).
    `ask_options`: categories an `ask: person` rule always offers; the vote's top category keeps its place first."""
    counted: dict[str, int] = {}
    for v in (1, 2, 3):
        c = votes.get(v)
        if c and c != CANNOT:
            counted[c] = counted.get(c, 0) + 1
    candidates = sorted(counted, key=lambda c: (-counted[c], c))[:3]
    if ask_options:
        way = direction or ("in" if info.directions == {"in"} else "out" if info.directions == {"out"} else None)
        fits = [o for o in ask_options if way is None or reg.categories[o].allows(way)]
        candidates = (candidates[:1] + [o for o in fits if o not in candidates[:1]])[:3]
    if not candidates:
        candidates = ["other_income" if (direction or ("in" if "in" in info.directions else "out")) == "in"
                      else "other_out"]
    options = [{"id": "A", "label": "Leave it unsorted for now (shown as an assumption)", "category": "unsorted_assumed",
                "effect_ref": None, "effect_none_reason": "no_figure_yet"}]
    for letter, cat in zip("BCD", candidates):
        options.append({"id": letter, "label": reg.categories[cat].label, "category": cat,
                        "effect_ref": None, "effect_none_reason": "no_figure_yet"})
    rec = blocked = None
    top = candidates[0] if counted else None
    evidence = _evidence_items(info, reader) if top and (unanimous or counted[top] >= 2) else []
    if evidence and not all(e["confirmed"] for e in evidence):
        # 04 §6.8 rule 1: a recommendation with any unconfirmable citation is never shown
        blocked = {"reason": "a cited figure could not be read in the original file", "evidence": evidence}
    elif evidence:
        strength = "moderate" if unanimous else "weak"  # a non-unanimous vote alone is never strong (04 §9, §6.8)
        rec = {"option": next(o["id"] for o in options if o["category"] == top), "category": top, "strength": strength,
               "reasoning_tpl": ("The separate checks all chose this category from the descriptions."
                                 if unanimous else "Most of the separate checks chose this category; the others did not agree."),
               "evidence": evidence,
               "counter_evidence_tpl": ("This category changes which money counts as trade, so a person confirms it."
                                        if "sensitive_class" in reasons else
                                        "The bank wording does not say which kind of payment this is, so a person decides."
                                        if "unclear_wording" in reasons else
                                        "The label rests only on AI votes; no person has confirmed this name before."),
               "would_change_if_tpl": f"An invoice, contract or statement naming {{{{p:{info.party_key}}}}} would settle it.",
               "rule_id": "label_vote_rule"}
    money = {"in": info.value_in, "out": info.value_out}.get(direction, info.value_in + info.value_out)
    text = {"in": f"How should the money received from {{{{p:{info.party_key}}}}} be sorted?",
            "out": f"How should the money paid to {{{{p:{info.party_key}}}}} be sorted?"}.get(
        direction, f"How should the money with {{{{p:{info.party_key}}}}} be sorted?")
    return {"question_id": None, "kind": "label", "origin": "label", "origin_step": 7, "subject": f"party:{info.party_key}",
            **({"direction": direction} if direction else {}),
            "text_tpl": text,
            "why_queued": reasons, "blocks_gate": blocks, "money": fixed(money, 2),
            "votes": {f"variant_{v}": votes.get(v) for v in (1, 2, 3)},
            "options": options, "conservative_option": "A", "recommendation": rec, "recommendation_blocked": blocked,
            "no_recommendation_text": None if rec else "We don't have a recommendation for this one.",
            "answer": None}


def _apply_x17_answers(questions: list[dict], x17: list[dict], answers: list[dict], labels: dict[str, Label],
                       signoff: list[dict], *, timeout_elapsed: bool = False,
                       audit_to: tuple[Path, dict, int] | None = None) -> list[dict]:
    """Apply the person's answers to X-17 questions (04 §9.5, X17-T01) and return the rejected ones.

    Receipts: A keeps it out of customer collections (held); B says it pays invoices (released for matching);
    C says it is an advance or deposit (held for good, never matched). An unanswered receipt question stays pending
    (the receipt held) until `questions_timeout_minutes` has passed; then option A is applied as an assumption and
    listed for sign-off (items 42, 57).

    Payments and invoices (developer's proposal 2026-10-14, not in the pack; the effect of an answer is an owner
    decision): no answer changes any money. An invoice is never taken out of sales by an answer, because no
    confirmed exclusion rule exists. "Yes" / "No" (and "not an ordinary sale") are recorded and listed for a person's
    review; "Not sure" or no answer stay pending for a person; "an ordinary sale" needs nothing more. An answer that
    is not one of the question's options is rejected and listed, and the question stays pending.

    Every question and hit gets a `review_status` (answered | pending | needs_review | deferred_assumption), and every
    answer applied or refused is written to the audit log with ids only (S4; 02 §8)."""
    def log(outcome: str, rid: str, payload: dict, reason: str) -> None:
        if audit_to is None:
            return
        job_dir, job, attempt = audit_to
        audit.append(job_dir, audit.event(
            action="labels.x17_answer.apply", actor_kind="code", channel="code", outcome=outcome,
            client_id=job.get("client_id"), job_id=job["job_id"], attempt=attempt,
            input_sha256=audit.sha256_of(payload), output_sha256=audit.sha256_of({"record_id": rid}), reason=reason))

    by_record = {h["record_id"]: h for h in x17}
    qs = {q["subject"]: q for q in questions if q.get("check") == "X-17"}
    rejected = []
    for a in answers:
        rid = a["record_id"]
        q, hit = qs.get(f"record:{rid}"), by_record.get(rid)
        problem = None
        if q is None:
            problem = "no open X-17 question for this record"
        elif a.get("option") not in {o["id"] for o in q["options"]}:
            problem = f"{a.get('option')!r} is not an option of this question"
        if problem:
            rejected.append({"record_id": rid, "problem": problem})
            # the submitted value is free text: the log keeps only its hash (input_sha256), never the text
            log("refused", rid, a, f"X-17 answer on record {rid} refused: "
                                   + ("no open X-17 question for this record" if q is None else "not one of the question's options"))
            continue
        q["answer"] = {"choice": a["option"], "by": a.get("by"), "via": "web", "followed": None,
                       "override_reason": a.get("reason")}
        log("ok", rid, a, f"X-17 answer {a['option']} on record {rid} (question {q['question_id']}) applied")
        if hit["kind"] == "receipt" and a["option"] in ("B", "C"):
            lab = labels[rid]
            labels[rid] = Label(lab.category, "person", "V", hold="no" if a["option"] == "B" else "yes")
        elif hit["kind"] == "related_receipt":
            # owner decision Q15: B re-sorts it as a customer receipt (released for matching and sub-step 8a); A keeps
            # it as money from the related party. Either way a person said so.
            lab = labels[rid]
            labels[rid] = Label("customer_receipts" if a["option"] == "B" else lab.category, "person", "V", hold="no")
    for q in qs.values():
        hit = by_record[q["subject"].split(":", 1)[1]]
        choice = q["answer"]["choice"] if q["answer"] else None
        if hit["kind"] == "related_receipt":
            if choice is not None:
                status = "answered"
            elif timeout_elapsed:
                status = "deferred_assumption"
                q["answer"] = {"choice": "assumption", "option": q["conservative_option"], "by": None,
                               "via": "timeout", "followed": None, "override_reason": None}
                signoff.append({"kind": "deferred_as_assumption", "subject": q["subject"], "question_id": q["question_id"],
                                "text": "No answer came; this money stays sorted as money from the related party, "
                                        "marked as an assumption."})
            else:
                status = "pending"
                signoff.append({"kind": "x17_pending_review", "subject": q["subject"], "question_id": q["question_id"],
                                "text": "This money from a related party is waiting for an answer; it stays sorted "
                                        "as money from the related party until then."})
        elif hit["kind"] == "receipt":
            if choice is not None:
                status = "answered"
            elif timeout_elapsed:
                status = "deferred_assumption"
                q["answer"] = {"choice": "assumption", "option": q["conservative_option"], "by": None,
                               "via": "timeout", "followed": None, "override_reason": None}
                signoff.append({"kind": "deferred_as_assumption", "subject": q["subject"], "question_id": q["question_id"],
                                "text": "No answer came; this receipt stays out of customer collections, marked as an assumption."})
            else:
                status = "pending"
                signoff.append({"kind": "x17_pending_review", "subject": q["subject"], "question_id": q["question_id"],
                                "text": "This receipt is waiting for an answer; it stays out of customer collections until then."})
        elif hit["kind"] == "payment" and (choice == "A" or (choice is None and timeout_elapsed)):
            # Owner decision 2 (X1 a, 2026-10-15): the pack's safe option (04 §11.3) "keep it out": the payment leaves
            # its category for "unsorted, assumed", tagged A, and is listed for sign-off
            rid = q["subject"].split(":", 1)[1]
            how = "not_sure" if choice == "A" else "timeout"
            labels[rid] = Label("unsorted_assumed", f"question:x17_{how}", "A", hold=labels[rid].hold)
            if choice is None:
                q["answer"] = {"choice": "assumption", "option": q["conservative_option"], "by": None,
                               "via": "timeout", "followed": None, "override_reason": None}
            status = "deferred_assumption"
            signoff.append({"kind": "x17_kept_out", "subject": q["subject"], "question_id": q["question_id"],
                            "record_id": rid,
                            "text": "Not sure or no answer: this payment is kept out of its category and shown as "
                                    "unsorted, marked as an assumption."})
        elif choice is None or choice == "A":
            status = "pending"
            signoff.append({"kind": "x17_pending_review", "subject": q["subject"], "question_id": q["question_id"],
                            "text": "This line is waiting for a person to review it; nothing in the money was changed."})
        elif hit["kind"] == "invoice" and choice == "B":
            status = "answered"
        else:
            status = "needs_review"
            signoff.append({"kind": "x17_answer_needs_review", "subject": q["subject"], "question_id": q["question_id"],
                            "answer": choice,
                            "text": "The answer is recorded; a person decides what it changes. Nothing in the money "
                                    "was changed automatically."})
        q["review_status"] = hit["review_status"] = status
    return rejected


def _invoice_text(r: dict) -> str:
    """An invoice's customer and descriptions: its nested lines, or (one row per line) its own description."""
    lines = r.get("lines") or [{"description": r.get("description")}]
    return " ".join(x for x in [r["customer"]] + [ln.get("description") for ln in lines] if x)


def _excluded_invoices(facts: list[dict], sales: list[dict], signoff: list[dict]) -> dict[str, str]:
    """Owner decision 2026-10-15, X3 (b): an invoice leaves sales only through an `exclusion` fact (04 §8) that a
    person recorded. Reading (developer's, listed in PROGRESS.md): `subject` = the invoice number as printed,
    `value.v = "sales"`; `recorded_by` must name a person. Returns record id -> fact id; every case is listed."""
    by_no: dict[str, list[str]] = {}
    for r in sales:
        by_no.setdefault(r["invoice_no"], []).append(r["record_id"])
    out: dict[str, str] = {}
    for f in facts:
        if f["kind"] != "exclusion" or f["status"] != "active":
            continue
        fid = f["fact_id"]
        if f["value"].get("v") != "sales":
            signoff.append({"kind": "exclusion_fact_not_built", "fact_id": fid,
                            "text": "Only exclusions from sales are built; this exclusion fact was not applied."})
        elif not f.get("recorded_by"):
            signoff.append({"kind": "exclusion_fact_unconfirmed", "fact_id": fid,
                            "text": "No person recorded this exclusion fact, so the invoice stays in sales."})
        elif not by_no.get(f["subject"]):
            signoff.append({"kind": "exclusion_fact_matched_nothing", "fact_id": fid,
                            "text": "This exclusion fact names an invoice number that is not in the sales register."})
        else:
            for rid in by_no[f["subject"]]:
                out[rid] = fid
                signoff.append({"kind": "invoice_excluded", "record_id": rid, "fact_id": fid,
                                "text": "This invoice is taken out of sales: a person recorded an exclusion fact."})
    return out


RESORT_TEXT = {
    "payment": "This payment was reviewed. Which category should it be in?",
    "invoice": ("This invoice was reviewed as not an ordinary sale. Keep it in sales, or take it out? Taking it out "
                "needs an exclusion fact recorded by a person."),
}


def _resort_lines(questions: list[dict], x17: list[dict], answers: list[dict], labels: dict[str, Label],
                  reg: LabelsRegistry, direction_of: dict[str, str], excluded: dict[str, str], signoff: list[dict], *,
                  timeout_elapsed: bool) -> list[dict]:
    """Owner decision 2026-10-15, X2 (a): a reviewed answer on a payment or invoice hit (`needs_review`) sends the
    line to the question queue to be re-sorted. Payments: the person picks the category (or the safe option, unsorted
    and tagged A, after the timeout; 04 §11.3). Invoices: keep it in sales, or take it out, which happens only
    through a person-confirmed exclusion fact (X3 (b)); no timeout effect for invoices (owner: decision 4 wins over
    decision 2 for invoices, 2026-10-15).
    Returns the answers refused."""
    open_q: dict[str, tuple[dict, dict]] = {}
    for hit in x17:
        if hit.get("review_status") != "needs_review":
            continue
        rid = hit["record_id"]
        if hit["kind"] == "invoice":
            options = [{"id": "A", "label": "Keep it in sales", "category": None},
                       {"id": "B", "label": "Take it out of sales (a person records an exclusion fact for it)",
                        "category": None}]
        else:
            current = labels[rid].category
            options = [{"id": "A", "label": "Leave it unsorted for now (shown as an assumption)",
                        "category": "unsorted_assumed"},
                       {"id": "B", "label": f"Keep it as {reg.categories[current].label}", "category": current}]
        for o in options:
            o.update(effect_ref=None, effect_none_reason="no_figure_yet")
        q = {"question_id": f"Q7-{len(questions) + 1:04d}", "kind": "label", "origin": "label", "origin_step": 7,
             "subject": f"record:{rid}", "check": "X-17-resort", "resort_of": hit["question_id"],
             "text_tpl": RESORT_TEXT["invoice" if hit["kind"] == "invoice" else "payment"], "blocks_gate": False,
             "money": None, "options": options, "conservative_option": "A", "recommendation": None,
             "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}
        questions.append(q)
        open_q[rid] = (q, hit)
    rejected = []
    for a in answers:
        rid = a["record_id"]
        q, hit = open_q.get(rid, (None, None))
        category, problem = None, None
        if q is None:
            problem = "no open re-sort question for this record"
        elif a.get("option") == "by_hand" and hit["kind"] != "invoice":
            category = a.get("category")
            if category not in reg.categories or category in ("unknown", "unsorted_assumed"):
                problem = f"{category!r} is not a category"
            elif not reg.categories[category].allows(direction_of[rid]):
                problem = f"{category!r} does not fit the direction of this line's money"
        elif a.get("option") in {o["id"] for o in q["options"]}:
            category = next(o["category"] for o in q["options"] if o["id"] == a["option"])
        else:
            problem = f"{a.get('option')!r} is not an option of this question"
        if problem:
            rejected.append({"record_id": rid, "problem": problem})
            continue
        q["answer"] = {"choice": a["option"], "category": category, "by": a.get("by"), "via": "web",
                       "followed": None, "override_reason": a.get("reason")}
        if hit["kind"] != "invoice":
            labels[rid] = Label(category, "person", "A" if category == "unsorted_assumed" else "V", hold=labels[rid].hold)
    for rid, (q, hit) in open_q.items():
        choice = q["answer"]["choice"] if q["answer"] else None
        if hit["kind"] == "invoice":
            if choice is None:
                status = "pending"
                signoff.append({"kind": "x17_resort_pending", "record_id": rid, "question_id": q["question_id"],
                                "text": "This invoice is waiting for a person to decide whether it stays in sales."})
            elif choice == "B" and rid not in excluded:
                status = "needs_exclusion_fact"
                signoff.append({"kind": "x17_resort_needs_exclusion_fact", "record_id": rid,
                                "question_id": q["question_id"],
                                "text": "A person chose to take this invoice out of sales; it stays in sales until "
                                        "a person records an exclusion fact for it."})
            else:
                status = "answered"
        elif choice is not None:
            status = "answered"
            signoff.append({"kind": "x17_resorted", "record_id": rid, "question_id": q["question_id"],
                            "text": "A person re-sorted this payment after reviewing it."})
        elif timeout_elapsed:
            status = "deferred_assumption"
            labels[rid] = Label("unsorted_assumed", "question:x17_resort_timeout", "A", hold=labels[rid].hold)
            q["answer"] = {"choice": "assumption", "option": "A", "category": "unsorted_assumed", "by": None,
                           "via": "timeout", "followed": None, "override_reason": None}
            signoff.append({"kind": "x17_resort_deferred", "record_id": rid, "question_id": q["question_id"],
                            "text": "No answer came; this payment is shown as unsorted, marked as an assumption."})
        else:
            status = "pending"
            signoff.append({"kind": "x17_resort_pending", "record_id": rid, "question_id": q["question_id"],
                            "text": "This payment is waiting for a person to re-sort it; its category is unchanged "
                                    "until then."})
        q["review_status"] = status
    return rejected


def _x17_question(hit: dict, by_pk: dict, recs: list, sales: list) -> dict[str, Any]:
    is_bank = hit["category"] != "n/a"
    subject = f"record:{hit['record_id']}"
    def opts(*labels: str) -> list[dict[str, Any]]:
        return [{"id": k, "label": t, "effect_ref": None, "effect_none_reason": "no_figure_yet"} for k, t in zip("ABC", labels)]
    not_sure = "Not sure: leave it for a person to review"
    if hit.get("kind") == "related_receipt":
        # Owner decision Q15 (2026-10-22): a payment routed through the related party may be a customer's payment
        text = "This money came from a related party. Does it pay a customer's invoices?"
        options = opts("No: keep it as money from the related party",
                       "Yes: it pays a customer's invoices (sort it as customer receipts)")
    elif is_bank and hit.get("kind") == "payment":
        # Wording approved by the owner (decision 11, 2026-10-15); "Not sure" applies the safe option (decision 2)
        text = "Does this payment relate to an invoice?"
        options = opts("Not sure: leave it unsorted for now (shown as an assumption)", "Yes", "No")
    elif is_bank:
        text = "This receipt's description mentions a word that often means it is not a payment for goods sold. Is it a payment for invoices?"
        options = opts("Keep it out of customer collections until it is confirmed", "Yes, it pays invoices",
                       "No, it is an advance or deposit for future sales")
    else:
        text = "This invoice mentions a word that often means it is not an ordinary sale. Is it an ordinary sale?"
        options = opts(not_sure, "Yes, it is an ordinary sale", "No, it is not an ordinary sale")
    return {"question_id": None, "kind": "label", "origin": "label", "origin_step": 7, "subject": subject,
            "check": "X-17", "term": hit["term"], "text_tpl": text, "blocks_gate": False, "money": None,
            "options": options, "conservative_option": "A", "recommendation": None,
            "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}


def _account_fact(job: dict, account: str, cls: str, reg: LabelsRegistry, answer: dict) -> dict[str, Any]:
    """The `classification` fact (04 §8) a person's answer creates; the fact file is append-only, so the caller adds it."""
    fid = "F-" + hashlib.sha256(f"{job['job_id']}:{account}:{cls}:{answer['by']}".encode()).hexdigest()[:10]
    return {"fact_id": fid, "client_id": job.get("client_id"), "job_id": job["job_id"], "kind": "classification",
            "subject": account, "statement": f"{account} is classed as: {reg.account_classes[cls].label}.",
            "value": {"type": "enum", "v": cls}, "scope": {"periods": []},
            "source": {"who": "worker", "channel": "web", "date": answer.get("at"), "evidence_ref": None},
            "confidence": "worker_assumed", "status": "active", "supersedes": None,
            "recorded_by": answer["by"], "recorded_at": answer.get("at")}


def _classify_accounts(ledger: list[dict], facts: list[dict], reg: LabelsRegistry, answers: list[dict],
                       questions: list[dict], job: dict, signoff: list[dict], rejected: list[dict], waiting: list[str],
                       *, timeout_elapsed: bool) -> dict[str, Any]:
    """Owner decision A1 (a), 2026-10-16: each trial-balance or general-ledger account gets its class from a
    person-confirmed `classification` fact whose value is one of `account_classes`, or from a person's answer.
    An account with no such fact (or with facts that disagree) becomes a question that holds the step (item 92);
    no answer by the timeout leaves it `unclassified`, tagged A, listed for sign-off. Nothing is guessed."""
    by_fact: dict[str, dict[str, list[str]]] = {}
    for f in facts:
        if f["kind"] == "classification" and f["status"] == "active" and f.get("recorded_by") \
                and f["value"].get("v") in reg.account_classes:
            by_fact.setdefault(normalise(f["subject"], reg), {}).setdefault(f["value"]["v"], []).append(f["fact_id"])
    accounts: dict[str, dict[str, Any]] = {}
    for r in ledger:
        norm = normalise(r["account"] or "", reg)
        a = accounts.setdefault(norm, {"account": r["account"], "records": [], "money": ZERO,
                                       "doc_types": set()})
        a["records"].append(r)
        a["doc_types"].add(r["doc_type"])
        if r["doc_type"] == "trial_balance":
            a["money"] += abs((r["debit"] or ZERO) - (r["credit"] or ZERO))
        elif r["doc_type"] == "account_ledger":
            if not r["parent_record_id"]:
                a["money"] += abs((r["debit"] or ZERO) - (r["credit"] or ZERO))
        else:
            a["money"] += abs(r["amount"] or ZERO)
    for n, norm in enumerate(sorted(accounts), start=1):
        accounts[norm]["key"] = f"ACC-{n:04d}"
    decided: dict[str, tuple[str, str, str]] = {}   # account key -> (class, label source, tag)
    asked: dict[str, dict] = {}
    for norm in sorted(accounts, key=lambda k: (-accounts[k]["money"], k)):
        a, found = accounts[norm], by_fact.get(norm, {})
        if len(found) == 1:
            cls, ids = next(iter(found.items()))
            decided[a["key"]] = (cls, f"fact:{sorted(ids)[0]}", "V")
            continue
        q = {"question_id": f"Q7-{len(questions) + 1:04d}", "kind": "label", "origin": "account_class",
             "origin_step": 7, "subject": f"account:{a['key']}", "account": a["account"],
             "doc_types": sorted(a["doc_types"]),
             "text_tpl": "Which class does this account belong to?",
             "why_queued": ["facts_disagree"] if found else ["no_fact"], "blocks_gate": True,
             "money": fixed(a["money"], 2), "facts": sorted(i for ids in found.values() for i in ids),
             "options": [{"id": "A", "label": "Leave it unclassified for now (shown as an assumption)",
                          "account_class": UNCLASSIFIED, "effect_ref": None, "effect_none_reason": "no_figure_yet"},
                         {"id": "B", "label": "Choose its class from the list", "account_class": None,
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"}],
             "conservative_option": "A", "recommendation": None, "recommendation_blocked": None,
             "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}
        questions.append(q)
        asked[a["key"]] = q
    new_facts: list[dict] = []
    key_to = {a["key"]: a for a in accounts.values()}
    for ans in answers:
        key, cls = ans.get("account_key"), ans.get("account_class")
        q = asked.get(key)
        problem = None
        if q is None:
            problem = "no open class question for this account"
        elif not ans.get("by"):
            problem = "a named person must answer"
        elif cls != UNCLASSIFIED and cls not in reg.account_classes:
            problem = f"{cls!r} is not an account class"
        if problem:
            rejected.append({"account_key": key, "problem": problem})
            continue
        q["answer"] = {"choice": "A" if cls == UNCLASSIFIED else "B", "account_class": cls, "by": ans["by"],
                       "via": "web", "followed": None, "override_reason": ans.get("reason")}
        if cls == UNCLASSIFIED:
            decided[key] = (UNCLASSIFIED, "person", "A")
            signoff.append({"kind": "account_unclassified", "account": key_to[key]["account"], "account_key": key,
                            "question_id": q["question_id"], "text": "A person left this account unclassified; "
                            "figures and checks that need its class treat it as unknown."})
        else:
            decided[key] = (cls, "person", "V")
            new_facts.append(_account_fact(job, key_to[key]["account"], cls, reg, ans))
    for key, q in asked.items():
        if q["answer"] is not None:
            continue
        # A possible bank book (an `account_ledger` with lines) holds the step past the timeout (2026-11-19, job
        # J-2026-A7D807): left `unclassified`, none of its lines needs a category, so every label check passed on
        # nothing and step 7 "passed" with 616 bank-book lines unlabelled. Only a person may leave it unclassified
        # (option A); the timeout never does. Deviation from item 92's timeout, listed for the owner.
        book = "account_ledger" in key_to[key]["doc_types"] and bool(key_to[key]["records"])
        if not timeout_elapsed or book:
            waiting.append(q["question_id"])   # item 92: the gate needs it, so it holds the step
            decided[key] = (UNCLASSIFIED, "none", "A")
            continue
        q["answer"] = {"choice": "assumption", "account_class": UNCLASSIFIED, "by": None, "via": "timeout",
                       "followed": None, "override_reason": None}
        decided[key] = (UNCLASSIFIED, "question:timed_out", "A")
        signoff.append({"kind": "account_unclassified", "account": key_to[key]["account"], "account_key": key,
                        "question_id": q["question_id"],
                        "text": "No answer came; the account is unclassified and marked as an assumption."})
    by_record = {r["record_id"]: decided[a["key"]] for a in accounts.values() for r in a["records"]}
    summary = [{"account_key": a["key"], "account": a["account"], "doc_types": sorted(a["doc_types"]),
                "account_class": decided[a["key"]][0], "label_source": decided[a["key"]][1],
                "tag": decided[a["key"]][2], "records": len(a["records"])}
               for a in sorted(accounts.values(), key=lambda x: x["key"])]
    return {"by_record": by_record, "summary": summary, "new_facts": new_facts}


def _bank_sources(manifest: dict, bank_books: list[str], facts: list[dict], answers: list[dict], job: dict,
                  questions: list[dict], signoff: list[dict], rejected: list[dict], waiting: list[str], *,
                  timeout_elapsed: bool) -> dict[str, Any]:
    """Owner decision 2026-10-17: when a bank-class ledger and a bank statement overlap in dates, a person confirms which
    one feeds that account's figures (`statement`, `ledger`, or `both` when they are different accounts); the answer is
    kept as a fact keyed by the two files' content hashes. Code never adds both on its own: with no answer by the
    timeout the bank statement feeds (the bank's own record; a developer default listed for the owner), listed for
    sign-off."""
    files = {f["file_id"]: f for f in manifest["files"]}
    statements = [f for f in manifest["files"] if f["doc_type"] == "bank_statement" and f["period_start"]]
    pairs = [(b, st["file_id"]) for b in bank_books if files[b]["period_start"] for st in statements
             if st["period_start"] <= files[b]["period_end"] and files[b]["period_start"] <= st["period_end"]]
    decided: dict[tuple[str, str], tuple[str, str]] = {}
    asked: dict[str, tuple[dict, str, tuple[str, str]]] = {}
    new_facts: list[dict] = []
    for b, st in pairs:
        subject = f"bank_source:{files[b]['source_sha256']}:{files[st]['source_sha256']}"
        found: dict[str, list[str]] = {}
        for x in facts:
            if x["kind"] == "question_answer" and x["status"] == "active" and x.get("recorded_by") \
                    and x["subject"] == subject and (x.get("value") or {}).get("v") in BANK_SOURCE_CHOICES:
                found.setdefault(x["value"]["v"], []).append(x["fact_id"])
        if len(found) == 1:
            choice, ids = next(iter(found.items()))
            decided[(b, st)] = (choice, f"fact:{sorted(ids)[0]}")
            continue
        key = f"{b}|{st}"
        q = {"question_id": f"Q7-{len(questions) + 1:04d}", "kind": "intake", "origin": "bank_source",
             "origin_step": 7, "subject": f"files:{key}", "files": [files[b]["doc"], files[st]["doc"]],
             "text_tpl": "This bank book and this bank statement cover the same dates. Which one should the figures "
                         "use for this bank account?",
             "why_queued": ["facts_disagree"] if found else ["no_fact"], "blocks_gate": True, "money": None,
             "facts": sorted(i for ids in found.values() for i in ids),
             "options": [{"id": "A", "label": "Same account: use the bank statement", "choice": "statement",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"},
                         {"id": "B", "label": "Same account: use the bank book", "choice": "ledger",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"},
                         {"id": "C", "label": "Different accounts: use both", "choice": "both",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"}],
             "conservative_option": "A", "recommendation": None, "recommendation_blocked": None,
             "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}
        questions.append(q)
        asked[key] = (q, subject, (b, st))
    for ans in answers:
        key, choice = ans.get("bank_source"), ans.get("choice")
        problem = None
        if key not in asked:
            problem = "no open bank-source question for these files"
        elif not ans.get("by"):
            problem = "a named person must answer"
        elif choice not in BANK_SOURCE_CHOICES:
            problem = f"{choice!r} is not one of {', '.join(BANK_SOURCE_CHOICES)}"
        if problem:
            rejected.append({"bank_source": key, "problem": problem})
            continue
        q, subject, pair = asked[key]
        q["answer"] = {"choice": next(o["id"] for o in q["options"] if o["choice"] == choice), "by": ans["by"],
                       "via": "web", "followed": None, "override_reason": ans.get("reason")}
        decided[pair] = (choice, "person")
        new_facts.append({
            "fact_id": "F-" + hashlib.sha256(f"{job['job_id']}:{subject}:{choice}:{ans['by']}".encode()).hexdigest()[:10],
            "client_id": job.get("client_id"), "job_id": job["job_id"], "kind": "question_answer", "subject": subject,
            "statement": f"For the bank account in {files[pair[0]]['doc']} and {files[pair[1]]['doc']}, the figures use: "
                         f"{choice}.", "value": {"type": "enum", "v": choice}, "scope": {"periods": []},
            "source": {"who": "worker", "channel": "web", "date": ans.get("at"), "evidence_ref": None},
            "confidence": "worker_assumed", "status": "active", "supersedes": None,
            "recorded_by": ans["by"], "recorded_at": ans.get("at")})
    for key, (q, _, pair) in asked.items():
        if q["answer"] is not None:
            continue
        if not timeout_elapsed:
            waiting.append(q["question_id"])   # item 92: the figures depend on it, so it holds the step
            decided[pair] = ("statement", "waiting")
            continue
        q["answer"] = {"choice": "assumption", "by": None, "via": "timeout", "followed": None, "override_reason": None}
        decided[pair] = ("statement", "question:timed_out")
        signoff.append({"kind": "bank_source_assumed", "subject": q["subject"], "question_id": q["question_id"],
                        "text": "No one said which file feeds this bank account; the bank statement is used. The bank "
                                "book is left out of the figures and is not compared with the statement."})
    not_feeding, separate = set(), set()
    for (b, st), (choice, _) in decided.items():
        if choice == "statement":
            not_feeding.add(b)
        elif choice == "ledger":
            not_feeding.add(st)
        else:                              # "both": two different accounts, each with its own balance (decision C)
            separate.add(b)
    summary = [{"bank_book": b, "bank_statement": st, "choice": decided[(b, st)][0], "source": decided[(b, st)][1]}
               for b, st in pairs]
    return {"not_feeding": not_feeding, "separate": separate - not_feeding, "summary": summary, "new_facts": new_facts}


def _ageing_classes(manifest: dict, facts: list[dict], answers: list[dict], job: dict, questions: list[dict],
                    signoff: list[dict], rejected: list[dict], waiting: list[str], *,
                    timeout_elapsed: bool) -> dict[str, Any]:
    """Contract v34, choice A4a (owner 2026-11-14): a person says once per ageing list whether it is money owed to the
    business (`receivables`) or by it (`payables`); the answer is kept as a fact keyed by the file's content hash. Never
    guessed from the parties: with no answer by the timeout the list is left out (no rows) and listed for sign-off."""
    by_file: dict[str, str] = {}
    asked: dict[str, tuple[dict, str]] = {}
    summary, new_facts = [], []
    for f in (f for f in manifest["files"] if f["doc_type"] == "ageing"):
        fid, subject = f["file_id"], f"ageing_class:{f['source_sha256']}"
        found: dict[str, list[str]] = {}
        for x in facts:
            if x["kind"] == "question_answer" and x["status"] == "active" and x.get("recorded_by") \
                    and x["subject"] == subject and (x.get("value") or {}).get("v") in AGEING_CLASS_CHOICES:
                found.setdefault(x["value"]["v"], []).append(x["fact_id"])
        if len(found) == 1:
            choice, ids = next(iter(found.items()))
            if choice != "leave_out":
                by_file[fid] = choice
            summary.append({"file_id": fid, "choice": choice, "source": f"fact:{sorted(ids)[0]}"})
            continue
        q = {"question_id": f"Q7-{len(questions) + 1:04d}", "kind": "intake", "origin": "ageing_class",
             "origin_step": 7, "subject": f"ageing:{fid}", "file_id": fid, "files": [f["doc"]],
             "text_tpl": "Is this ageing list money customers owe the business, or money the business owes?",
             "why_queued": ["facts_disagree"] if found else ["no_fact"], "blocks_gate": True, "money": None,
             "facts": sorted(i for ids in found.values() for i in ids),
             "options": [{"id": "A", "label": "Money customers owe (receivables)", "choice": "receivables",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"},
                         {"id": "B", "label": "Money the business owes (payables)", "choice": "payables",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"},
                         {"id": "C", "label": "Not sure: leave it out of the figures", "choice": "leave_out",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"}],
             "conservative_option": "C", "recommendation": None, "recommendation_blocked": None,
             "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}
        questions.append(q)
        asked[fid] = (q, subject)
    files = {f["file_id"]: f for f in manifest["files"]}
    for ans in answers:
        fid, choice = ans.get("ageing_class"), ans.get("choice")
        problem = None
        if fid not in asked:
            problem = "no open ageing question for this file"
        elif not ans.get("by"):
            problem = "a named person must answer"
        elif choice not in AGEING_CLASS_CHOICES:
            problem = f"{choice!r} is not one of {', '.join(AGEING_CLASS_CHOICES)}"
        if problem:
            rejected.append({"ageing_class": fid, "problem": problem})
            continue
        q, subject = asked[fid]
        q["answer"] = {"choice": next(o["id"] for o in q["options"] if o["choice"] == choice), "by": ans["by"],
                       "via": "web", "followed": None, "override_reason": ans.get("reason")}
        if choice != "leave_out":
            by_file[fid] = choice
        summary.append({"file_id": fid, "choice": choice, "source": "person"})
        new_facts.append({
            "fact_id": "F-" + hashlib.sha256(f"{job['job_id']}:{subject}:{choice}:{ans['by']}".encode()).hexdigest()[:10],
            "client_id": job.get("client_id"), "job_id": job["job_id"], "kind": "question_answer", "subject": subject,
            "statement": f"The ageing list {files[fid]['doc']} is: {choice}.", "value": {"type": "enum", "v": choice},
            "scope": {"periods": []},
            "source": {"who": "worker", "channel": "web", "date": ans.get("at"), "evidence_ref": None},
            "confidence": "worker_assumed", "status": "active", "supersedes": None,
            "recorded_by": ans["by"], "recorded_at": ans.get("at")})
    for fid, (q, _) in asked.items():
        if q["answer"] is not None:
            continue
        if not timeout_elapsed:
            waiting.append(q["question_id"])   # item 92: the figures depend on it, so it holds the step
            continue
        q["answer"] = {"choice": "assumption", "by": None, "via": "timeout", "followed": None, "override_reason": None}
        summary.append({"file_id": fid, "choice": "leave_out", "source": "question:timed_out"})
        signoff.append({"kind": "ageing_class_assumed", "subject": q["subject"], "question_id": q["question_id"],
                        "text": "No one said whether this ageing list is money owed to the business or by it; it is "
                                "left out of the figures."})
    return {"by_file": by_file, "summary": summary, "new_facts": new_facts}


def _payment_sources(manifest: dict, payments: list[dict], bank_books: list[str], not_feeding: set[str],
                     facts: list[dict], answers: list[dict], job: dict, questions: list[dict], signoff: list[dict],
                     rejected: list[dict], waiting: list[str], *, timeout_elapsed: bool) -> dict[str, Any]:
    """Owner decision 2026-11-14 (refines B4, contract v34): a payment register counts only where a person chose it,
    and only for payments dated where no bank statement (or bank book that feeds) covers the date; where a bank file
    covers a date the bank always counts and the register stays records only, so nothing is counted twice. One
    question per register that has such payments; the answer is kept as a fact keyed by the file's content hash. With
    no answer by the timeout the register stays records only (the cautious choice), listed for sign-off."""
    files = {f["file_id"]: f for f in manifest["files"]}
    spans = [(f["period_start"], f["period_end"]) for f in manifest["files"]
             if f["file_id"] not in not_feeding and f["period_start"]
             and (f["doc_type"] == "bank_statement" or f["file_id"] in bank_books)]
    uncovered: dict[str, list[str]] = {}
    for r in payments:
        day = r["date"].isoformat() if r["date"] is not None else None
        if day is not None and not any(a <= day <= z for a, z in spans):
            uncovered.setdefault(r["file_id"], []).append(r["record_id"])
    counted: set[str] = set()
    asked: dict[str, tuple[dict, str]] = {}
    summary, new_facts = [], []
    for fid in sorted(uncovered):
        subject = f"payment_source:{files[fid]['source_sha256']}"
        found: dict[str, list[str]] = {}
        for x in facts:
            if x["kind"] == "question_answer" and x["status"] == "active" and x.get("recorded_by") \
                    and x["subject"] == subject and (x.get("value") or {}).get("v") in PAYMENT_SOURCE_CHOICES:
                found.setdefault(x["value"]["v"], []).append(x["fact_id"])
        if len(found) == 1:
            choice, ids = next(iter(found.items()))
            summary.append({"file_id": fid, "choice": choice, "source": f"fact:{sorted(ids)[0]}"})
            if choice == "count":
                counted.update(uncovered[fid])
            continue
        q = {"question_id": f"Q7-{len(questions) + 1:04d}", "kind": "intake", "origin": "payment_source",
             "origin_step": 7, "subject": f"file:{fid}", "files": [files[fid]["doc"]],
             "text_tpl": "No bank statement covers some dates of this payment register. Should the figures count "
                         "its payments on those dates?",
             "why_queued": ["facts_disagree"] if found else ["no_fact"], "blocks_gate": True, "money": None,
             "facts": sorted(i for ids in found.values() for i in ids),
             "options": [{"id": "A", "label": "No: keep it as records only", "choice": "records",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"},
                         {"id": "B", "label": "Yes: count its payments on those dates", "choice": "count",
                          "effect_ref": None, "effect_none_reason": "no_figure_yet"}],
             "conservative_option": "A", "recommendation": None, "recommendation_blocked": None,
             "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}
        questions.append(q)
        asked[fid] = (q, subject)
    for ans in answers:
        fid, choice = ans.get("payment_source"), ans.get("choice")
        problem = None
        if fid not in asked:
            problem = "no open payment-register question for this file"
        elif not ans.get("by"):
            problem = "a named person must answer"
        elif choice not in PAYMENT_SOURCE_CHOICES:
            problem = f"{choice!r} is not one of {', '.join(PAYMENT_SOURCE_CHOICES)}"
        if problem:
            rejected.append({"payment_source": fid, "problem": problem})
            continue
        q, subject = asked[fid]
        q["answer"] = {"choice": next(o["id"] for o in q["options"] if o["choice"] == choice), "by": ans["by"],
                       "via": "web", "followed": None, "override_reason": ans.get("reason")}
        summary.append({"file_id": fid, "choice": choice, "source": "person"})
        if choice == "count":
            counted.update(uncovered[fid])
        new_facts.append({
            "fact_id": "F-" + hashlib.sha256(f"{job['job_id']}:{subject}:{choice}:{ans['by']}".encode()).hexdigest()[:10],
            "client_id": job.get("client_id"), "job_id": job["job_id"], "kind": "question_answer", "subject": subject,
            "statement": f"For the dates no bank statement covers, the payment register {files[fid]['doc']} is: "
                         f"{choice}.", "value": {"type": "enum", "v": choice}, "scope": {"periods": []},
            "source": {"who": "worker", "channel": "web", "date": ans.get("at"), "evidence_ref": None},
            "confidence": "worker_assumed", "status": "active", "supersedes": None,
            "recorded_by": ans["by"], "recorded_at": ans.get("at")})
    for fid, (q, _) in asked.items():
        if q["answer"] is not None:
            continue
        if not timeout_elapsed:
            waiting.append(q["question_id"])   # item 92: the figures depend on it, so it holds the step
            continue
        q["answer"] = {"choice": "assumption", "by": None, "via": "timeout", "followed": None, "override_reason": None}
        summary.append({"file_id": fid, "choice": "records", "source": "question:timed_out"})
        signoff.append({"kind": "payment_source_assumed", "subject": q["subject"], "question_id": q["question_id"],
                        "text": "No one said whether to count this payment register on the dates no bank statement "
                                "covers; it is kept as records only."})
    return {"counted": counted, "summary": summary, "new_facts": new_facts}


def _statement_accounts(manifest: dict, not_feeding: set[str], facts: list[dict], answers: list[dict], job: dict,
                        questions: list[dict], signoff: list[dict], rejected: list[dict], waiting: list[str], *,
                        timeout_elapsed: bool) -> dict[str, str]:
    """Owner, 2026-10-28 (contract v29): which bank statements are one bank account. In date order, a statement joins
    an earlier account when it chains exactly: its printed opening balance equals that account's last printed closing
    balance and it starts after that statement ends. Otherwise a person answers "a different account" or "the same
    account as ..., a month is missing"; with no answer by the timeout it is a different account, listed for sign-off.
    The earliest account is `main` (so a one-account job is unchanged); every other is `statement:<its first file>`."""
    files = sorted((f for f in manifest["files"] if f["doc_type"] == "bank_statement" and f["period_start"]
                    and f["file_id"] not in not_feeding), key=lambda f: (f["period_start"], f["file_id"]))
    chains: list[dict[str, Any]] = []        # {"key": first file id, "last": latest statement, "members": file ids}

    def printed(f: dict, name: str) -> Decimal | None:
        v = (f.get("controls") or {}).get(name)
        return D(v) if isinstance(v, str) and v.strip() else None

    def open_chain(f: dict) -> None:
        chains.append({"key": f["file_id"], "last": f, "members": [f["file_id"]]})

    def join(c: dict, f: dict) -> None:
        c["last"] = f
        c["members"].append(f["file_id"])

    for f in files:
        opening = printed(f, "opening_balance")
        fits = [c for c in chains if c["last"]["period_end"] < f["period_start"] and opening is not None
                and printed(c["last"], "closing_balance") == opening]
        if not chains:
            open_chain(f)
            continue
        if len(fits) == 1:
            join(fits[0], f)
            continue
        subject = f"statement_account:{f['source_sha256']}"
        choices = {"different"} | {f"same:{c['key']}" for c in chains}
        found = sorted({x["value"]["v"] for x in facts if x["kind"] == "question_answer" and x["status"] == "active"
                        and x.get("recorded_by") and x["subject"] == subject
                        and (x.get("value") or {}).get("v") in choices})
        ans = next((a for a in answers if a.get("statement_account") == f["file_id"]), None)
        options = [{"id": "A", "label": "A different bank account", "choice": "different",
                    "effect_ref": None, "effect_none_reason": "no_figure_yet"}]
        for c in chains[:3]:
            options.append({"id": "BCD"[len(options) - 1], "choice": f"same:{c['key']}",
                            "label": f"The same account as {c['last']['doc']} (a month is missing between them)",
                            "effect_ref": None, "effect_none_reason": "no_figure_yet"})
        q = {"question_id": f"Q7-{len(questions) + 1:04d}", "kind": "intake", "origin": "statement_account",
             "origin_step": 7, "subject": f"file:{f['file_id']}", "files": [f["doc"]],
             "text_tpl": "This bank statement does not continue any earlier statement (its opening balance is not an "
                         "earlier closing balance). Which bank account is it?",
             "why_queued": ["facts_disagree"] if len(found) > 1 else ["no_fact"], "blocks_gate": True, "money": None,
             "facts": [], "options": options, "conservative_option": "A", "recommendation": None,
             "recommendation_blocked": None, "no_recommendation_text": "We don't have a recommendation for this one.",
             "answer": None}
        choice = found[0] if len(found) == 1 else None
        if ans is not None:
            if not ans.get("by"):
                rejected.append({"statement_account": f["file_id"], "problem": "a named person must answer"})
            elif ans.get("choice") not in {o["choice"] for o in options}:
                rejected.append({"statement_account": f["file_id"], "problem": f"{ans.get('choice')!r} is not an option"})
            else:
                choice = ans["choice"]
                questions.append(q)
                q["answer"] = {"choice": next(o["id"] for o in options if o["choice"] == choice), "by": ans["by"],
                               "via": "web", "followed": None, "override_reason": ans.get("reason")}
        if choice is None:
            questions.append(q)
            if not timeout_elapsed:
                waiting.append(q["question_id"])   # item 92: the balances depend on it, so it holds the step
            else:
                q["answer"] = {"choice": "assumption", "by": None, "via": "timeout", "followed": None,
                               "override_reason": None}
                signoff.append({"kind": "statement_account_assumed", "subject": q["subject"],
                                "question_id": q["question_id"],
                                "text": "No one said which bank account this statement belongs to; it is kept as a "
                                        "separate account with its own balance."})
            choice = "different"
        if choice == "different":
            open_chain(f)
        else:
            join(next(c for c in chains if c["key"] == choice.split(":", 1)[1]), f)
    return {fid: ("main" if n == 0 else f"statement:{c['key']}") for n, c in enumerate(chains) for fid in c["members"]}


def _job_fiscal_years(manifest: dict, job: dict) -> list[tuple[str, date, date]]:
    """(id, start, end) of every fiscal year the job's dated files touch, oldest first."""
    cal = calendar_of(job)
    dated = [f for f in manifest["files"] if f["period_start"]]
    if not dated:
        return []
    first = min(date.fromisoformat(f["period_start"]) for f in dated)
    last = max(date.fromisoformat(f["period_end"]) for f in dated)
    return [(fy, *resolve(cal, fy)) for fy in fiscal_years(cal, first, last)]


def _trial_balance_dates(manifest: dict, facts: list[dict], job: dict, answers: list[dict], questions: list[dict],
                         signoff: list[dict], rejected: list[dict], waiting: list[str], *,
                         timeout_elapsed: bool) -> dict[str, Any]:
    """Owner decision A2 (c), 2026-10-16: the date a trial balance is "as at" is its printed date when there is one
    (checked at step 6 and G6); otherwise a person confirms it, and the answer is kept as a fact keyed by the file's
    content hash. No answer: the trial balance is not used. No date is ever invented."""
    fys = _job_fiscal_years(manifest, job)
    lo, hi = (fys[0][1], fys[-1][2]) if fys else (None, None)
    by_file: dict[str, str] = {}
    summary, new_facts, asked = [], [], {}
    for f in (f for f in manifest["files"] if f["doc_type"] in DATED_TYPES):   # v31: balance sheets as TBs
        kind, what = f["doc_type"], DATED_TYPES[f["doc_type"]]
        fid, subject = f["file_id"], f"{kind}_as_at:{f['source_sha256']}"
        found: dict[str, list[str]] = {}
        for x in facts:
            if x["kind"] == "question_answer" and x["status"] == "active" and x.get("recorded_by") \
                    and x["subject"] == subject and (x.get("value") or {}).get("type") == "date":
                found.setdefault(x["value"]["v"], []).append(x["fact_id"])
        printed = (f.get("controls") or {}).get("as_at")
        if printed:
            by_file[fid] = printed["value"]
            summary.append({"file_id": fid, "doc": f["doc"], "as_at": printed["value"], "source": "printed"})
            for other, ids in sorted(found.items()):
                if other != printed["value"]:
                    for i in sorted(ids):
                        signoff.append({"kind": f"{kind}_date_differs", "file_id": fid, "printed": printed["value"],
                                        "fact_id": i, "fact_date": other,
                                        "text": f"A fact gives this {what} a different date from the one it "
                                                "prints; the printed date is used."})
            continue
        if len(found) == 1:
            iso, ids = next(iter(found.items()))
            by_file[fid] = iso
            summary.append({"file_id": fid, "doc": f["doc"], "as_at": iso, "source": f"fact:{sorted(ids)[0]}"})
            continue
        ends = [end.isoformat() for _, _, end in reversed(fys)][:2]
        options = [{"id": "A", "label": f"Don't use this {what} for now", "as_at": None,
                    "effect_ref": None, "effect_none_reason": "no_figure_yet"}]
        for letter, (iso, fy) in zip("BC", [(e, next(i for i, _, end in fys if end.isoformat() == e)) for e in ends]):
            options.append({"id": letter, "label": f"As at the end of {fy}", "as_at": iso,
                            "effect_ref": None, "effect_none_reason": "no_figure_yet"})
        options.append({"id": "BCD"[len(options) - 1], "label": "Another date (type it)", "as_at": "other",
                        "effect_ref": None, "effect_none_reason": "no_figure_yet"})
        q = {"question_id": f"Q7-{len(questions) + 1:04d}", "kind": "intake", "origin": f"{kind}_date",
             "origin_step": 7, "subject": f"file:{fid}", "file_id": fid, "doc": f["doc"],
             "text_tpl": f"This {what} does not print the date it is \"as at\". Which date is it?",
             "why_queued": ["facts_disagree"] if found else ["no_printed_date"], "blocks_gate": True, "money": None,
             "facts": sorted(i for ids in found.values() for i in ids), "options": options,
             "conservative_option": "A", "recommendation": None, "recommendation_blocked": None,
             "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}
        questions.append(q)
        asked[fid] = (q, subject, f, kind, what)
    for ans in answers:
        fid, iso = ans.get("file_id"), ans.get("as_at")
        problem, picked = None, None
        if fid not in asked:
            problem = "no open date question for this file"
        elif not ans.get("by"):
            problem = "a named person must answer"
        elif iso is not None:
            try:
                picked = date.fromisoformat(iso) if isinstance(iso, str) and len(iso) == 10 else None
            except ValueError:
                picked = None
            if picked is None:
                problem = f"{iso!r} is not a real date (YYYY-MM-DD)"
            elif lo is None or not lo <= picked <= hi:
                problem = f"{iso} is outside the job's fiscal years"
        if problem:
            rejected.append({"file_id": fid, "problem": problem})
            continue
        q, subject, f, kind, what = asked[fid]
        opt = next((o["id"] for o in q["options"] if o["as_at"] == iso), q["options"][-1]["id"] if iso else "A")
        q["answer"] = {"choice": opt, "as_at": iso, "by": ans["by"], "via": "web", "followed": None,
                       "override_reason": ans.get("reason")}
        if iso is None:
            signoff.append({"kind": f"{kind}_not_used", "file_id": fid, "question_id": q["question_id"],
                            "text": f"A person chose not to use this {what}; nothing is read from it."})
            summary.append({"file_id": fid, "doc": f["doc"], "as_at": None, "source": "person"})
            continue
        by_file[fid] = iso
        summary.append({"file_id": fid, "doc": f["doc"], "as_at": iso, "source": "person"})
        new_facts.append({
            "fact_id": "F-" + hashlib.sha256(f"{job['job_id']}:{subject}:{iso}:{ans['by']}".encode()).hexdigest()[:10],
            "client_id": job.get("client_id"), "job_id": job["job_id"], "kind": "question_answer", "subject": subject,
            "statement": f"The {what} {f['doc']} is as at {iso}.", "value": {"type": "date", "v": iso},
            "scope": {"periods": []}, "source": {"who": "worker", "channel": "web", "date": ans.get("at"),
                                                 "evidence_ref": f["source_sha256"]},
            "confidence": "worker_assumed", "status": "active", "supersedes": None,
            "recorded_by": ans["by"], "recorded_at": ans.get("at")})
    for fid, (q, _, f, kind, what) in asked.items():
        if q["answer"] is not None:
            continue
        if not timeout_elapsed:
            waiting.append(q["question_id"])   # item 92: step 8 needs the date, so the question holds the step
            summary.append({"file_id": fid, "doc": f["doc"], "as_at": None, "source": "waiting"})
            continue
        q["answer"] = {"choice": "assumption", "as_at": None, "by": None, "via": "timeout", "followed": None,
                       "override_reason": None}
        summary.append({"file_id": fid, "doc": f["doc"], "as_at": None, "source": "question:timed_out"})
        signoff.append({"kind": f"{kind}_not_used", "file_id": fid, "question_id": q["question_id"],
                        "text": f"No one confirmed this {what}'s date, so nothing is read from it."})
    return {"by_file": by_file, "summary": sorted(summary, key=lambda s: s["file_id"]), "new_facts": new_facts}


def _evidence(recs, labels, names, required, reg, ls, questions, x17, waiting, wrong_names, tsub, submissions,
              vote_tasks, split_above=(), wrong_findings=()) -> dict[str, Any]:
    """Everything gate G7 decides on, as plain data (so the gate can be re-run later and give the same answer)."""
    own = ("own_transfer_in", "own_transfer_out")
    by_cat_in: dict[str, Decimal] = {}
    by_cat_out: dict[str, Decimal] = {}
    money_in = money_out = operating_direct = ZERO
    # 04 §9.1: every money movement gets exactly one category from labels.yaml. A line with no label row, a null
    # category or a key labels.yaml does not define is unlabelled and blocks G7 (it is still counted in money in/out,
    # so X-01/X-02 cannot balance around it). `unknown` IS a defined category: 04 §9.3 allows it below the money
    # threshold only; above it, `names_above_threshold_labelled` blocks.
    unlabelled, unknown_lines = [], []
    for rec in recs:
        lab = labels.get(rec["record_id"])
        valid = lab is not None and lab.category in reg.categories
        if not valid:
            unlabelled.append(rec["record_id"])
        elif lab.category == "unknown":
            unknown_lines.append(rec["record_id"])
        if valid and lab.category in own:
            continue
        if rec["direction"] == "in":
            money_in += rec["abs_amount"]
            if valid:
                by_cat_in[lab.category] = by_cat_in.get(lab.category, ZERO) + rec["abs_amount"]
        else:
            money_out += rec["abs_amount"]
            if valid:
                by_cat_out[lab.category] = by_cat_out.get(lab.category, ZERO) + rec["abs_amount"]
                if reg.categories[lab.category].operating:
                    operating_direct += rec["abs_amount"]
    required_names = []
    for info in names.values():
        if info.party_key in required:
            labs = [labels.get(r["record_id"]) for r in info.records]
            cats = sorted({lab.category if lab is not None and lab.category in reg.categories else "(unlabelled)"
                           for lab in labs})
            srcs = sorted({lab.source.split(":")[0] if lab is not None else "none" for lab in labs})
            required_names.append({"party_key": info.party_key, "categories": cats, "sources": srcs})
    vote_ids = {t["task_id"] for t in vote_tasks}
    # `other_within_share` fails: the names whose money sits in `other_out`, largest first, just enough of them that
    # the rest is within the share. They go on the escalation card's label-by-hand queue (04 §3.18): without them the
    # card listed no names, `label_by_hand` was refused, and a send-back voted the same names into `other` again.
    other_cap = money_out * D(ls["other_max_share_of_parent"])
    other_left, over_share = by_cat_out.get("other_out", ZERO), []
    if other_left > other_cap:
        in_other = []
        for info in names.values():
            amt = sum((r["abs_amount"] for r in info.records if r["direction"] != "in"
                       and (lab := labels.get(r["record_id"])) is not None and lab.category == "other_out"), ZERO)
            if amt > ZERO and info.party_key:
                in_other.append((amt, info.party_key))
        for amt, pk in sorted(in_other, key=lambda x: (-x[0], x[1])):
            if other_left <= other_cap:
                break
            over_share.append(pk)
            other_left -= amt
    return {
        "money_in": fixed(money_in, 6), "money_out": fixed(money_out, 6),
        "in_by_category": {k: fixed(v, 6) for k, v in sorted(by_cat_in.items())},
        "out_by_category": {k: fixed(v, 6) for k, v in sorted(by_cat_out.items())},
        "operating_by_category": fixed(sum((v for k, v in by_cat_out.items() if reg.categories[k].operating), ZERO), 6),
        "operating_direct": fixed(operating_direct, 6),
        "other_out": fixed(by_cat_out.get("other_out", ZERO), 6),
        "other_max_share": ls["other_max_share_of_parent"],
        "unlabelled": sorted(unlabelled),
        "unknown_lines": sorted(unknown_lines),
        "required_names": sorted(required_names, key=lambda x: x["party_key"]),
        "waiting_questions": waiting,
        "x17_hits": x17,
        "tester": None if tsub is None else {"verdict": tsub["verdict"], "findings": len(tsub["findings"]),
                                            "checklist": {k: v["verdict"] for k, v in tsub["checklist"].items()},
                                            **({"note": tsub["note"]} if tsub.get("note") else {})},
        "wrong_label_names": sorted(wrong_names),
        "wrong_label_findings": list(wrong_findings),
        "split_votes_above_threshold": list(split_above),
        "other_over_share_names": sorted(over_share),
        # Only the final verdict counts: a re-asked submission that then passed is accepted (04 §2.4).
        "vote_tasks_rejected": sorted(s["task_id"] for s in submissions
                                      if s["task_id"] in vote_ids and s["verdict"] == "rejected"),
        # part 4.6: the person vote's tasks (their ids start T7-PERSON-)
        "person_tasks_rejected": sorted(s["task_id"] for s in submissions
                                        if s["task_id"].startswith("T7-PERSON-") and s["verdict"] == "rejected"),
        "questions_open_blocking": [q["question_id"] for q in questions if q["blocks_gate"] and q["answer"] is None],
    }


def gate7(ev: dict[str, Any]) -> dict[str, Any]:
    """Gate G7 (04 §3 step 7, §9.5). A pure function of the stored evidence."""
    sum_in = sum((D(v) for v in ev["in_by_category"].values()), ZERO)
    sum_out = sum((D(v) for v in ev["out_by_category"].values()), ZERO)
    # Above the money threshold a name needs a real label: `unknown` or an unlabelled line blocks (04 §9.3, §9.5);
    # `unsorted_assumed` from a timed-out question counts as labelled, tagged A (source "question").
    required_ok = all(set(n["sources"]) <= {*STRONG_SOURCES, "question"}
                      and not {"unknown", "(unlabelled)"} & set(n["categories"])
                      for n in ev["required_names"])
    checks = {
        "data_locked": True,
        "every_line_labelled": not ev["unlabelled"],
        "names_above_threshold_labelled": required_ok,
        "x01_categories_equal_money_out": sum_out == D(ev["money_out"])
                                          and D(ev["operating_by_category"]) == D(ev["operating_direct"]),
        "x02_split_equals_money_in_and_out": sum_in == D(ev["money_in"]) and sum_out == D(ev["money_out"]),
        "x17_hits_turned_into_questions": all(h.get("question_id") for h in ev["x17_hits"]),
        "other_within_share": D(ev["other_out"]) <= D(ev["money_out"]) * D(ev["other_max_share"]),
        "vote_submissions_accepted": not ev["vote_tasks_rejected"],
        "person_vote_submissions_accepted": not ev.get("person_tasks_rejected", []),
        "tester_accepted": ev["tester"] is not None,
        "tester_found_no_wrong_label": not ev["wrong_label_names"],
        "queue_settled": not ev["questions_open_blocking"],
    }
    problems = [k for k, ok in checks.items() if not ok]
    return {"passed": not problems, "checks": checks, "problems": problems}


def _situations(ev: dict[str, Any]) -> list[str]:
    """The step-7 situations of 04 §3.18a that the stored evidence shows."""
    found = []
    if ev.get("split_votes_above_threshold"):
        found.append("split_votes_above_threshold")
    wf = ev.get("wrong_label_findings") or []
    if ev["wrong_label_names"] and wf and all(f["rule"] for f in wf) and len({f["rule"] for f in wf}) == 1:
        found.append("tester_wrong_labels_share_pattern")   # every wrong label follows the one rule the tester stated
    return found


@dataclass
class CardContext:
    """What an escalation card is built from: the names (with their lines and money), the questions (with the
    votes), every bank line, the reader of the original files, the try counter, and one more try's machine minutes."""
    by_pk: dict[str, NameInfo]
    questions: list[dict[str, Any]]
    recs: list[dict[str, Any]]
    reader: OriginalReader
    attempt: int = 1
    max_attempts: int = 3
    added_minutes: tuple[str, str] = ("10", "20")


def _proof(situation: str, ev: dict[str, Any], ctx: CardContext) -> list[dict[str, Any]]:
    """The proof the 04 §3.18a table names for a step-7 situation, taken from the stored evidence.

    Split votes: each name, its money and the three votes. A name's money is code's sum of its locked bank lines
    (tag D; the locked model, where `{{m:…}}` figures live, is only built at step 8), backed by its largest lines
    re-read in the original. Tester pattern: the rule and every line it hits, each re-read in the original."""
    if situation == "split_votes_above_threshold":
        votes = {q["subject"]: q.get("votes") for q in ctx.questions}
        out = []
        for pk in ev["split_votes_above_threshold"]:
            info = ctx.by_pk[pk]
            out.append({"kind": "split_vote_name", "party_key": pk, "name_as_printed": info.printed,
                        "money_in": fixed(info.value_in, 2), "money_out": fixed(info.value_out, 2), "money_tag": "D",
                        "money_basis": "the sum of this name's locked bank lines", "record_count": len(info.records),
                        "votes": votes.get(f"party:{pk}"), "evidence": _evidence_items(info, ctx.reader)})
        return out
    findings = ev["wrong_label_findings"]
    ruled = [f for f in findings if f.get("rule") and T.parse_rule(f["rule"])]
    if not ruled:                                     # the tester named the records, not a pattern: its names are the
        pks = sorted({pk for f in findings for pk in f["party_keys"] if pk in ctx.by_pk})   # proof
        return [{"kind": "tester_names", "finding_ids": [f["finding_id"] for f in findings],
                 "names": [ctx.by_pk[pk].printed for pk in pks]}]
    rule = ruled[0]["rule"]
    text = T.parse_rule(rule)[0].lower()
    hits = [r for r in ctx.recs if text in r["description"].lower()]
    return [{"kind": "tester_rule", "rule": rule, "finding_ids": [f["finding_id"] for f in findings],
             "records_hit": len(hits), "evidence": _locator_items(hits, ctx.reader)}]


def _effects(ev: dict[str, Any], problems: list[str], ctx: CardContext) -> dict[str, dict[str, Any]]:
    """Each choice's effect, worked out by code (04 §3.18a "Effects shown per choice"; §6.8 rule 4).

    `label_by_hand`: the names that go to the person's label queue (split votes above the threshold and names the
    tester found wrong) with their money (tag D, code's sum of their locked lines). `send_back`: the tries left on the
    counter, the failing checks, and one more try's machine minutes from 04 §3 step 7 (an estimate); every send-back
    is one extra try granted by the job owner or an admin and listed on the sign-off list (§9.2 item 78)."""
    queue = sorted(set(ev.get("split_votes_above_threshold", [])) | set(ev["wrong_label_names"])
                   | set(ev.get("other_over_share_names", [])))
    names = [{"party_key": pk, "name_as_printed": ctx.by_pk[pk].printed, "money_in": fixed(ctx.by_pk[pk].value_in, 2),
              "money_out": fixed(ctx.by_pk[pk].value_out, 2)} for pk in queue]
    return {
        "label_by_hand": {"names": names, "name_count": len(names),
                          "money_in": fixed(sum((ctx.by_pk[pk].value_in for pk in queue), ZERO), 2),
                          "money_out": fixed(sum((ctx.by_pk[pk].value_out for pk in queue), ZERO), 2),
                          "money_tag": "D"},
        "send_back": {"tries_left": max(0, ctx.max_attempts - ctx.attempt), "failing_checks": list(problems),
                      "added_minutes": {"low": ctx.added_minutes[0], "high": ctx.added_minutes[1],
                                        "basis": "one more step-7 try's machine time (04 §3 step 7, an estimate)"},
                      "extra_try_granted_by": "the job owner or an admin", "listed_on_signoff": True},
    }


def _escalation(ev: dict[str, Any], problems: list[str], registry_dir: Path | None, ctx: CardContext) -> dict[str, Any]:
    """The step-7 escalation card (04 §3.18, §3.18a). The first rule in the table whose situation the evidence
    shows picks the recommendation and its proof. Code confirms every cited figure first: with any unconfirmed (or
    nothing to cite) the card keeps the choices and the proof but shows no recommendation (ESC-T02). With no
    matching rule the card says so and shows the evidence."""
    rules = [r for r in load_yaml("escalation_rules.yaml", registry_dir)["rules"] if r["step"] == "7"]
    found = _situations(ev)
    rule = next((r for r in rules if r["situation"] in found), None)
    card = {"step": 7, "choices": ["label_by_hand", "send_back"], "situation": rule["situation"] if rule else None,
            "situations_found": found, "failing_checks": list(problems),
            "subjects": {"split_votes_above_threshold": ev.get("split_votes_above_threshold", []),
                         "wrong_label_names": ev["wrong_label_names"],
                         "other_over_share_names": ev.get("other_over_share_names", []),
                         "vote_tasks_rejected": ev["vote_tasks_rejected"]},
            "proof": _proof(rule["situation"], ev, ctx) if rule else [],
            "recommendation": None, "recommendation_blocked": None}
    # Options in the fixed order of the 04 §3.18 table, each with its effect; the recommended one is only marked.
    effects = _effects(ev, problems, ctx)
    card["options"] = [{"choice": c, "recommended": False, "effect": effects[c]} for c in card["choices"]]
    cited = [e for item in card["proof"] for e in item["evidence"]]
    if rule and cited and all(e["confirmed"] for e in cited):
        card["recommendation"] = {"option": rule["recommend"], "strength": rule["strength"], "rule_id": rule["id"],
                                  "reasoning_tpl": rule["reasoning_tpl"], "counter_evidence_tpl": rule["counter_evidence_tpl"],
                                  "would_change_if_tpl": rule["would_change_if_tpl"]}
        for o in card["options"]:
            o["recommended"] = o["choice"] == rule["recommend"]
        return card
    if rule:
        card["recommendation_blocked"] = {
            "rule_id": rule["id"],
            "reason": "a cited figure could not be read in the original file" if cited else "there is no figure to cite",
            "unconfirmed": [e["record_id"] for e in cited if not e["confirmed"]]}
    card["no_recommendation_text"] = "We don't have a recommendation for this one."
    return card
