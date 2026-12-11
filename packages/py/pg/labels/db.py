"""Step 7 in the database and object storage (02 §5.4 questions, question_options, question_answers, label_votes,
recommendations; §5.1 layout; step 4b of the MCP work).

    fork_of = record_questions(conn, job_id, questions, names)   # after a completed try: the questions it asks
    record_recommendations(...)                                   # (called by record_questions)
    record_timeouts(conn, job_id, questions, fork_of)             # questions the runner settled by the timeout
    record_votes(conn, job_id, out_dir, task_map)                 # label_votes, one row per vote
    record_outputs(conn, job_id, try_dir)                         # every file of the try, encrypted, in storage
    answers, first_asked = read_answers(conn, job_id)             # the person's answers, in run_step7's format

A question is known by its subject and its check (`fork_key` `7:<check>:<subject>`), never by its `Q7-nnnn` number,
which is renumbered on every try. Question text, option labels, recommendation text and proof values are encrypted
with the client's data key, bound to their row (CLAUDE.md S3); names in the text are rendered by code from the try's
names (step 7 shows real names, CLAUDE.md §9.2 item 40). What each option means to step 7 (its category, class,
choice or date) has no column, so it is kept with the question as an encrypted object
`c/<client>/j/<job>/labels/questions/<question id>.json`, written when the options are, never after an answer.

A person answers through `pg_answer` (an option key, or `assumption` = the conservative option). An answer that needs
more than an option key (a category typed by hand, an account's class, a date not offered) is a `human_decisions`
row (`decide_label` or `confirm_intake`) whose payload names the question (`q_id`); a decision on a question
replaces its option answer. Nothing here answers for a person: an unanswered question stays open until the runner's
timeout turns it into an assumption, which is then recorded with `via = 'timeout'` and no person.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from pathlib import Path
from typing import Any

from pg import storage
from pg.crypto.envelope import (COLUMN_VERSION, decrypt_object, decrypt_value, encrypt_object, encrypt_value,
                                 open_text)
from pg.crypto.keys import client_dek

STEP = 7
_PARTY = re.compile(r"\{\{p:([A-Za-z0-9_.:-]+)\}\}")


# ---------------------------------------------------------------- keys and encryption

def fork_key(q: dict) -> str:
    """A name asked once per direction (money both ways) has one question, and one key, per direction."""
    return f"{STEP}:{q.get('check') or q['origin']}:{q['subject']}" + (f":{q['direction']}" if q.get("direction") else "")


def option_row(question_id: str, key: str) -> str:
    """The row id an option's label is bound to (question_options has a two-column key)."""
    return f"{question_id}:{key}"


def evidence_row(rec_id: str, ordinal: int) -> str:
    return f"{rec_id}:{ordinal}"


def _client(conn, job_id: str) -> str:
    return str(conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0])


def _render(text: str | None, names: dict[str, str]) -> str:
    """Names are printed by code from the try's names, never by the AI (CLAUDE.md §9.2 item 77)."""
    return _PARTY.sub(lambda m: names.get(m.group(1), m.group(0)), text or "")


def _sidecar_key(client_id: str, job_id: str, question_id: str) -> str:
    return f"c/{client_id}/j/{job_id}/labels/questions/{question_id}.json"


def _put_sidecar(conn, client_id: str, job_id: str, question_id: str, body: dict) -> None:
    dek, version = client_dek(conn, client_id)
    data = json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    storage.put_bytes(_sidecar_key(client_id, job_id, question_id),
                      encrypt_object(dek, data, key_version=version, bind=f"questions/{question_id}"))


def _sidecar(dek: bytes, client_id: str, job_id: str, question_id: str) -> dict:
    blob = storage.get_bytes(_sidecar_key(client_id, job_id, question_id))
    return json.loads(decrypt_object(dek, blob, bind=f"questions/{question_id}").decode("utf-8"))


# ---------------------------------------------------------------- the questions a try asks

def record_questions(conn, job_id: str, questions: list[dict], names: dict[str, str], *, asked_at: str) -> dict[str, str]:
    """Write a completed try's questions. A new question is inserted open; an open one gets the try's text and options
    (a retry may vote differently); an answered or assumed one is never touched. Returns fork_key -> question id."""
    client_id = _client(conn, job_id)
    dek, _ = client_dek(conn, client_id)
    fork_of: dict[str, str] = {}
    for ordinal, q in enumerate(questions, start=1):
        fork = fork_key(q)
        found = conn.execute("SELECT id::text, status FROM questions WHERE job_id = %s AND fork_key = %s",
                             (job_id, fork)).fetchone()
        if found and found[1] == "assumed" and q.get("answer") is None and _timeout_only(conn, found[0]):
            # Settled only by the timeout, and step 7 now holds it again (a possible bank book, 2026-11-19): it is
            # open again so a person can answer it. Its timeout row stays in question_answers (history is kept).
            conn.execute("UPDATE questions SET status = 'open', answer = NULL, answered_at = NULL WHERE id = %s",
                         (found[0],))
            found = (found[0], "open")
        if found and found[1] in ("answered", "assumed"):
            fork_of[fork] = found[0]
            continue
        qid = found[0] if found else str(uuid.uuid4())
        text = encrypt_value(dek, _render(q["text_tpl"], names).encode("utf-8"), table="questions", column="text_enc",
                             row_id=qid)
        if found:
            first = _sidecar(dek, client_id, job_id, qid).get("asked_at", asked_at)
            conn.execute("UPDATE questions SET text_enc = %s, ordinal = %s WHERE id = %s", (text, ordinal, qid))
            conn.execute("DELETE FROM question_options WHERE question_id = %s", (qid,))
            conn.execute("""UPDATE recommendations SET status = 'superseded' WHERE subject_type = 'question'
                            AND subject_id = %s AND status <> 'superseded'""", (qid,))
        else:
            first = asked_at
            conn.execute(
                """INSERT INTO questions (id, job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                          conservative_option, status)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'open')""",
                (qid, job_id, client_id, fork, q["kind"], STEP, ordinal, text, q["conservative_option"]))
        rec = q.get("recommendation")
        for o in q["options"]:
            conn.execute(
                """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                                 effect_none_reason, recommended) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (qid, client_id, o["id"],
                 encrypt_value(dek, o["label"].encode("utf-8"), table="question_options", column="label_enc",
                               row_id=option_row(qid, o["id"])),
                 o.get("effect_ref"), None if o.get("effect_ref") else (o.get("effect_none_reason") or "no_figure_yet"),
                 bool(rec) and rec["option"] == o["id"]))
        if rec:
            _record_recommendation(conn, dek, job_id, client_id, qid, rec, names)
        _put_sidecar(conn, client_id, job_id, qid, {"fork_key": fork, "asked_at": first, "question": q,
                                                    **_subject_name(q, names)})
        fork_of[fork] = qid
    return fork_of


def _subject_name(q: dict, names: dict[str, str]) -> dict:
    """The name behind a party question's key, as printed when it was asked. An answer is applied by this name, never
    by the key alone: a key can move when a fact merges two names (an `alias`), and the answer must follow its name."""
    kind, _, subject = (q.get("subject") or "").partition(":")
    return {"subject_name": names[subject]} if kind == "party" and subject in names else {}


def _record_recommendation(conn, dek: bytes, job_id: str, client_id: str, qid: str, rec: dict,
                           names: dict[str, str]) -> None:
    """Step 7's recommendation (04 §6.8): shown only because every cited figure was re-read and confirmed by code in
    the runner; a blocked one is never written here (the runner lists it for sign-off)."""
    if not rec.get("evidence") or not all(e["confirmed"] for e in rec["evidence"]):
        return
    rid = str(uuid.uuid4())

    def enc(column: str, text: str | None) -> bytes:
        return encrypt_value(dek, _render(text, names).encode("utf-8"), table="recommendations", column=column,
                             row_id=rid)

    conn.execute(
        """INSERT INTO recommendations (id, job_id, client_id, subject_type, subject_id, option_id, strength,
                                        reasoning_enc, counter_evidence_enc, flip_condition_enc, created_by_rule, status)
           VALUES (%s, %s, %s, 'question', %s, %s, %s, %s, %s, %s, %s, 'shown')""",
        (rid, job_id, client_id, qid, rec["option"], rec["strength"], enc("reasoning_enc", rec["reasoning_tpl"]),
         enc("counter_evidence_enc", rec["counter_evidence_tpl"]), enc("flip_condition_enc", rec["would_change_if_tpl"]),
         rec["rule_id"]))
    for n, e in enumerate(rec["evidence"], start=1):
        ref = {k: v for k, v in e["ref"].items()}
        conn.execute(
            """INSERT INTO recommendation_evidence (rec_id, client_id, ordinal, kind, ref, printed_value_enc, confirmed,
                                                    confirmed_at) VALUES (%s, %s, %s, %s, %s, %s, true, now())""",
            (rid, client_id, n, e["kind"], json.dumps(ref, sort_keys=True),
             encrypt_value(dek, str(e["printed_value"]).encode("utf-8"), table="recommendation_evidence",
                           column="printed_value_enc", row_id=evidence_row(rid, n))))


def _timeout_only(conn, qid: str) -> bool:
    """No person ever answered this question: its only answers came from the timeout."""
    return conn.execute("""SELECT bool_and(answered_by IS NULL AND via = 'timeout') FROM question_answers
                           WHERE question_id = %s""", (qid,)).fetchone()[0] is True


def record_timeouts(conn, job_id: str, questions: list[dict], fork_of: dict[str, str]) -> int:
    """Questions the runner settled by the timeout (item 42): the conservative option, as an assumption, by no one."""
    n = 0
    for q in questions:
        a = q.get("answer") or {}
        qid = fork_of.get(fork_key(q))
        if a.get("via") != "timeout" or qid is None:
            continue
        done = conn.execute("""UPDATE questions SET answer = 'assumption', status = 'assumed', answered_at = now()
                               WHERE id = %s AND status = 'open' RETURNING client_id""", (qid,)).fetchone()
        if done:
            conn.execute("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                            VALUES (%s, %s, 'assumption', NULL, 'timeout')""", (qid, done[0]))
            n += 1
    return n


# ---------------------------------------------------------------- votes and outputs

def party_key_hash(dek: bytes, normalised_name: str) -> bytes:
    """02 §5.4: HMAC(client DEK, normalised name), the same key label memory and pseudonyms use."""
    return hmac.new(dek, normalised_name.encode("utf-8"), hashlib.sha256).digest()


def record_votes(conn, job_id: str, out_dir: Path, task_map: dict[str, str]) -> int:
    """One label_votes row per vote of the try (out_dir/label_votes.json), keyed to the queue task that voted.
    Votes from a step-7 task with no queue task (none in the engine) are refused, not guessed."""
    client_id = _client(conn, job_id)
    dek, _ = client_dek(conn, client_id)
    norm = {n["party_key"]: n["normalised"] for n in json.loads((out_dir / "names.json").read_text(encoding="utf-8"))}
    n = 0
    for v in json.loads((out_dir / "label_votes.json").read_text(encoding="utf-8")):
        task = task_map.get(v["task_id"])
        if task is None:
            raise ValueError(f"vote of step-7 task {v['task_id']} has no queue task")
        n += conn.execute(
            """INSERT INTO label_votes (job_id, client_id, party_key_hash, task_id, category) VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT DO NOTHING""",
            (job_id, client_id, party_key_hash(dek, norm[v["party_key"]]), task, v["category"])).rowcount
    return n


def pseudonym_row_id(job_id: str, key_hash: bytes) -> str:
    """The associated data of `pseudonyms.real_name_enc` (02 §5.2: bound to its row)."""
    return f"{job_id}:{key_hash.hex()}"


def record_pseudonyms(conn, job_id: str, out_dir: Path) -> dict[str, Any]:
    """02 §5.4 `pseudonyms` (CLAUDE.md §9.2 item 77; Task C, C2): one row per party of a completed step-7 try
    (out_dir/names.json), keyed by HMAC(client DEK, normalised name). `real_name_enc` = the name as printed, encrypted
    with the client's key and bound to the row (02 §5.2); it is decrypted only for a client render
    (pg.render.load, mode "client").

    The alias is made unique in the job here, where it is made (D155, owner decision 2026-11-21 option (a)):
    pg.diagnose.placeholders.pseudonym steps past every alias the job already holds, and steps 9 to 12 read it from
    this table. A party already recorded keeps its row. A row the database still refuses (UNIQUE (job_id, pseudonym),
    another writer at the same moment) is not stored and only logged; step 12 then refuses to print that party.
    Returns {"written": n, "collisions": [alias, …]}."""
    from pg.core.log import get_logger
    from pg.diagnose.placeholders import pseudonym

    client_id = _client(conn, job_id)
    dek, _ = client_dek(conn, client_id)
    names = [n for n in json.loads((out_dir / "names.json").read_text(encoding="utf-8")) if n.get("normalised")]
    stored = {bytes(h): p for h, p in conn.execute(
        "SELECT party_key_hash, pseudonym FROM pseudonyms WHERE job_id = %s", (job_id,)).fetchall()}
    taken = set(stored.values())
    written, collisions = 0, []
    for n in sorted(names, key=lambda x: x["party_key"]):
        h = party_key_hash(dek, n["normalised"])
        if h in stored:
            continue
        alias = pseudonym(n["party_key"], taken)
        enc = encrypt_value(dek, str(n["name_as_printed"]).encode("utf-8"), table="pseudonyms",
                            column="real_name_enc", row_id=pseudonym_row_id(job_id, h))
        n_rows = conn.execute(
            """INSERT INTO pseudonyms (job_id, client_id, party_key_hash, pseudonym, real_name_enc)
               VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""", (job_id, client_id, h, alias, enc)).rowcount
        stored[h] = alias
        taken.add(alias)
        if n_rows:
            written += n_rows
        else:
            collisions.append(alias)
    if collisions:
        get_logger(__name__).error("step 7: an alias row was refused by the database; not stored (PROGRESS.md D155)",
                                   extra={"job_id": job_id, "aliases": len(collisions)})
    return {"written": written, "collisions": sorted(collisions)}


def outputs_prefix(client_id: str, job_id: str, run: str) -> str:
    return f"c/{client_id}/j/{job_id}/labels/{run}"


def record_outputs(conn, job_id: str, try_dir: Path) -> str:
    """Every file of a completed try (labels, questions, votes, gate), encrypted with the client's key and bound to its
    path. Returns the prefix."""
    client_id = _client(conn, job_id)
    dek, version = client_dek(conn, client_id)
    base = outputs_prefix(client_id, job_id, try_dir.name)
    for p in sorted(x for x in try_dir.rglob("*") if x.is_file()):
        rel = p.relative_to(try_dir).as_posix()
        storage.put_bytes(f"{base}/{rel}", encrypt_object(dek, p.read_bytes(), key_version=version,
                                                          bind=f"labels/{try_dir.name}/{rel}"))
    return base


def read_output(conn, job_id: str, run: str, rel: str) -> bytes:
    client_id = _client(conn, job_id)
    dek, _ = client_dek(conn, client_id, create=False)
    return decrypt_object(dek, storage.get_bytes(f"{outputs_prefix(client_id, job_id, run)}/{rel}"),
                          bind=f"labels/{run}/{rel}")


# ---------------------------------------------------------------- the person's answers

def _decisions(conn, dek: bytes, job_id: str) -> dict[str, dict]:
    """The latest decide_label / confirm_intake decision per question id. The payload is JSON, encrypted and bound
    to its decision row, or plain (the other tools' decisions are written plain today)."""
    out: dict[str, dict] = {}
    for did, kind, payload, by, at in conn.execute(
            """SELECT id::text, kind, payload_enc, decided_by::text, decided_at FROM human_decisions
               WHERE job_id = %s AND kind IN ('decide_label', 'confirm_intake') ORDER BY decided_at, id""",
            (job_id,)).fetchall():
        blob = bytes(payload)
        if blob.startswith(COLUMN_VERSION):
            blob = decrypt_value(dek, blob, table="human_decisions", column="payload_enc", row_id=did)
        try:
            body = json.loads(blob.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(body, dict) and body.get("q_id"):
            out[str(body["q_id"])] = dict(body, by=by, at=at.isoformat(), kind=kind)
    return out


def _option(q: dict, key: str) -> dict | None:
    return next((o for o in q["options"] if o["id"] == key), None)


def _one(q: dict, choice: str | None, decision: dict | None, by: str, at: str, reason: str | None) -> dict | None:
    """One answer in run_step7's format, or None while the question still needs more from the person."""
    if choice == "assumption":
        choice = q["conservative_option"]
    opt = _option(q, choice) if choice else None
    subject = q["subject"].split(":", 1)[1]
    base = {"by": by, "at": at, **({"reason": reason} if reason else {})}
    check, origin = q.get("check"), q["origin"]
    if check == "X-17":
        return {"record_id": subject, "option": choice, **base} if opt else None
    if check == "X-17-resort":
        if decision and decision.get("category"):
            return {"record_id": subject, "resort": True, "option": "by_hand", "category": decision["category"], **base}
        return {"record_id": subject, "resort": True, "option": choice, "category": opt.get("category"), **base} \
            if opt else None
    if origin == "person":                 # part 4.6: is this payee a person?
        return {"party_key": subject, "is_person": opt["is_person"], **base} if opt else None
    if origin == "label":
        category = (decision or {}).get("category") or (opt or {}).get("category")
        way = {"direction": q["direction"]} if q.get("direction") else {}
        return {"party_key": subject, "category": category, **way, **base} if category else None
    if origin == "account_class":
        cls = (decision or {}).get("account_class") or (opt or {}).get("account_class")
        return {"account_key": subject, "account_class": cls, **base} if cls else None
    if origin == "bank_source":
        return {"bank_source": subject, "choice": opt["choice"], **base} if opt else None
    if origin == "ageing_class":            # contract v34, choice A4a: receivables or payables
        return {"ageing_class": subject, "choice": opt["choice"], **base} if opt else None
    if origin == "payment_source":          # owner, 2026-11-14 (B4): count a payment register where no bank covers it
        return {"payment_source": subject, "choice": opt["choice"], **base} if opt else None
    if origin in ("trial_balance_date", "balance_sheet_date", "ageing_date"):   # v34: an ageing list too   # v31: a balance sheet is dated as a TB
        if decision and "as_at" in decision:
            return {"file_id": q["file_id"], "as_at": decision["as_at"], **base}
        if opt is None or opt.get("as_at") == "other":
            return None                    # "another date": the date comes as a decision
        return {"file_id": q["file_id"], "as_at": opt.get("as_at"), **base}
    return None


def read_answers(conn, job_id: str) -> tuple[list[dict], str | None]:
    """The person's answers to step 7's questions, in run_step7's formats, and when the first question was asked
    (the questions timeout counts from then, item 42). Timeout assumptions are not returned: the runner re-derives
    them from the elapsed time."""
    row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    client_id = row[0]
    found = conn.execute(
        """SELECT q.id::text, a.answer, a.answered_by::text, a.answered_at, a.via
           FROM questions q LEFT JOIN LATERAL (
               SELECT answer, answered_by, answered_at, via FROM question_answers WHERE question_id = q.id
               ORDER BY answered_at DESC, id DESC LIMIT 1) a ON true
           WHERE q.job_id = %s AND q.origin_step = %s ORDER BY q.ordinal""",
        (job_id, STEP)).fetchall()
    if not found:
        return [], None
    dek, _ = client_dek(conn, client_id, create=False)
    decisions = _decisions(conn, dek, job_id)
    answers, first = [], None
    for qid, choice, by, answered_at, via in found:
        side = _sidecar(dek, client_id, job_id, qid)
        first = side["asked_at"] if first is None or side["asked_at"] < first else first
        q, decision = side["question"], decisions.get(qid)
        if decision is None and (via == "timeout" or choice is None):
            continue      # a person's category chosen after the timeout still counts (decision 9)
        at = answered_at.isoformat() if answered_at else None
        if decision and (at is None or decision["at"] >= at):
            by, at = decision["by"], decision["at"]
        reason = _override_reason(conn, dek, qid) or (decision or {}).get("reason")
        one = _one(q, choice, decision, by, at, reason)
        if one is not None:
            if "party_key" in one and side.get("subject_name"):
                one["party_name"] = side["subject_name"]     # step 7 applies it by this name (an alias may move keys)
            answers.append(one)
    return answers, first


def _override_reason(conn, dek: bytes, qid: str) -> str | None:
    """The person's reason for choosing differently from our recommendation (pg_answer stores it)."""
    row = conn.execute("""SELECT id::text, override_reason_enc FROM recommendations WHERE subject_type = 'question'
                          AND subject_id = %s AND status = 'shown' AND followed IS FALSE""", (qid,)).fetchone()
    if row is None:
        return None
    return open_text(dek, row[1], table="recommendations", column="override_reason_enc", row_id=row[0])
