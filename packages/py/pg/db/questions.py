"""Questions in the database, shared by chat and web (U7; 02 §19 `questions.list`, `questions.answer`; 03 #42, #43):

    job_row(conn, job_id)                                   # (client id, owner id, code) or NOT_FOUND
    rows(conn, client_id, job_id, statuses)                 # questions with options and the shown recommendation
    answer_check(conn, user, job_id, answers, finish)       # what the confirm card says; refuses what does not fit
    answer_apply(conn, user, job_id, answers, finish, via)  # saves the answers (history kept; decision 9)

`answers` items are {"q_id", "choice", "note"?, "reason"?, "account_class"?}. `account_class` is for step 7's
account-class questions only: the option "Choose its class from the list" needs one of `registry/labels.yaml`
`account_classes`, saved as a `decide_label` decision `{"q_id", "account_class"}` (the form step 7 reads,
pg.labels.db.read_answers). Callers check the client first: the MCP tools with
`require_client`, the web routes through row-level security. Questions are shown only once tested (status open,
answered or assumed). A choice that differs from the shown recommendation needs the person's reason (item 107).
Text columns written encrypted (step 7, CLAUDE.md S3) are decrypted with the client's key.
"""

from __future__ import annotations

import uuid
from typing import Any

from pg.core.errors import TivorError
from pg.crypto.envelope import COLUMN_VERSION, open_text
from pg.crypto.keys import client_dek

SHOWN = ("open", "answered", "assumed")
CLASS_FORK = "7:account_class:"     # step 7's "Which class does this account belong to?" (fork_key, pg.labels.db)


def account_classes() -> dict[str, str]:
    """The classes a person may pick for an account (registry/labels.yaml `account_classes`): key -> plain label."""
    from pg.labels.registry import load_labels
    return {k: c.label for k, c in load_labels().account_classes.items()}


def class_question(conn, client_id: str, job_id: str, q_id: str) -> dict | None:
    """Step 7's own question (its stored sidecar) when `q_id` is an account-class question, else None."""
    row = conn.execute("SELECT fork_key FROM questions WHERE id::text = %s AND job_id = %s",
                       (str(q_id), job_id)).fetchone()
    if row is None or not (row[0] or "").startswith(CLASS_FORK):
        return None
    from pg.labels.db import _sidecar
    dek, _ = client_dek(conn, client_id, create=False)
    return _sidecar(dek, client_id, job_id, str(q_id))["question"]


def needs_class(question: dict, choice: str | None) -> bool:
    """The option of an account-class question that leaves the class to the person ("Choose its class from the list")."""
    opt = next((o for o in question.get("options", []) if o["id"] == choice), None)
    return opt is not None and opt.get("account_class") is None


def _text(value) -> str | None:
    return bytes(value).decode("utf-8", "replace") if value is not None else None


def open_column(conn, client_id: str, value, *, table: str, column: str, row_id: str) -> str | None:
    """A text column: decrypted with the client's key when it holds an encrypted value, else read as written."""
    if value is None or not bytes(value).startswith(COLUMN_VERSION):
        return _text(value)
    dek, _ = client_dek(conn, client_id, create=False)
    return open_text(dek, value, table=table, column=column, row_id=row_id)


def is_uuid(text: Any) -> bool:
    """Checked before a `::uuid` cast: a failed cast would abort the caller's transaction."""
    try:
        uuid.UUID(str(text))
        return True
    except ValueError:
        return False


def job_row(conn, job_id: str) -> tuple[str, str, str]:
    row = conn.execute("SELECT client_id::text, owner_id::text, code FROM jobs WHERE id = %s::uuid",
                       (job_id,)).fetchone() if is_uuid(job_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
    return row


def recommendation(conn, subject_type: str, subject_id: str) -> dict | None:
    """The shown recommendation of a subject, with its proof items in order (status `shown` only: code confirmed it)."""
    rec = conn.execute(
        """SELECT id::text, option_id, strength, reasoning_enc, counter_evidence_enc, flip_condition_enc,
                  client_id::text FROM recommendations
           WHERE subject_type = %s AND subject_id = %s AND status = 'shown'""", (subject_type, subject_id)).fetchone()
    if rec is None:
        return None
    rid, client = rec[0], rec[6]
    proof = [{"ordinal": n, "kind": k, "ref": ref, "confirmed": ok,
              "printed_value": open_column(conn, client, pv, table="recommendation_evidence",
                                           column="printed_value_enc", row_id=f"{rid}:{n}")}
             for n, k, ref, pv, ok in conn.execute(
                 """SELECT ordinal, kind, ref, printed_value_enc, confirmed FROM recommendation_evidence
                    WHERE rec_id = %s ORDER BY ordinal""", (rid,)).fetchall()]

    def text(i: int, column: str) -> str | None:
        return open_column(conn, client, rec[i], table="recommendations", column=column, row_id=rid)

    return {"id": rid, "option_key": rec[1], "strength": rec[2], "why": text(3, "reasoning_enc"), "proof": proof,
            "counter_evidence": text(4, "counter_evidence_enc"), "would_change_if": text(5, "flip_condition_enc")}


def rows(conn, client_id: str, job_id: str, statuses: tuple[str, ...] = SHOWN) -> list[dict[str, Any]]:
    out = []
    for qid, kind, step, text, status, answer in conn.execute(
            """SELECT id::text, kind, origin_step, text_enc, status, answer FROM questions
               WHERE job_id = %s AND status = ANY(%s) ORDER BY ordinal""", (job_id, list(statuses))).fetchall():
        options = [{"option_key": k.strip(),
                    "label": open_column(conn, client_id, label, table="question_options", column="label_enc",
                                         row_id=f"{qid}:{k}"),
                    "effect_ref": ref, "effect_none_reason": none}
                   for k, label, ref, none in conn.execute(
                       """SELECT option_key, label_enc, effect_ref, effect_none_reason FROM question_options
                          WHERE question_id = %s ORDER BY option_key""", (qid,)).fetchall()]
        one = {"q_id": qid, "kind": kind, "step": step, "status": status, "answer": answer,
               "text": open_column(conn, client_id, text, table="questions", column="text_enc", row_id=qid),
               "options": options, "recommendation": recommendation(conn, "question", qid)}
        cq = class_question(conn, client_id, job_id, qid) if step == 7 else None
        if cq is not None:     # the option that leaves the class to the person needs one picked from this list
            for o in options:
                o["needs"] = "class" if needs_class(cq, o["option_key"]) else None
            one["classes"] = [{"key": k, "label": v} for k, v in sorted(account_classes().items())]
            one["account"] = cq.get("account")
        out.append(one)
    return out


def answer_check(conn, user, job_id: str, answers: list[dict], finish: bool = False) -> dict:
    client_id, owner_id, code = job_row(conn, job_id)
    roles = set(getattr(user, "roles", ()) or ())
    if user.user_id != owner_id and "analyst" not in roles and "admin" not in roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an analyst on the job answers questions.",
                         "Ask the job owner.")
    if conn.execute("SELECT 1 FROM approvals WHERE job_id = %s AND decision = 'approved'",
                    (job_id,)).fetchone():               # decision 9: answers change only until sign-off
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The job is signed off: its answers can no longer change.",
                         "Start a new job to look at this again.")
    if not answers and not finish:
        raise TivorError("invalid", "SCHEMA", "No answers were given.", "Pass at least one answer.")
    lines = []
    for a in answers:
        q = conn.execute("SELECT status, text_enc, id::text FROM questions WHERE id::text = %s AND job_id = %s",
                         (str(a.get("q_id")), job_id)).fetchone()
        if q is None:
            raise TivorError("not_found", "NOT_FOUND", "One of those questions was not found.", "List them with pg_questions.")
        if q[0] not in SHOWN:
            raise TivorError("changed", "VERSION_MOVED", "That question is not ready to answer yet.",
                             "List them again with pg_questions.")
        keys = [r[0].strip() for r in conn.execute("SELECT option_key FROM question_options WHERE question_id::text = %s",
                                                   (str(a["q_id"]),))]
        choice = a.get("choice")
        if q[0] != "open":             # decision 9: a late or changed answer, until sign-off; the history is kept
            last = conn.execute("""SELECT answer, answered_by FROM question_answers WHERE question_id::text = %s
                                   ORDER BY answered_at DESC, id DESC LIMIT 1""", (str(a["q_id"]),)).fetchone()
            if last and last[0] == choice and last[1] is not None:
                raise TivorError("changed", "VERSION_MOVED", "That question already has this answer.",
                                 "Choose a different option to change it.")
        if choice not in keys + ["assumption"]:
            raise TivorError("invalid", "SCHEMA", f"Choice {choice!r} is not an option of that question.",
                             f"Choose one of: {', '.join(keys)}, or assumption.")
        rec = conn.execute("""SELECT option_id FROM recommendations WHERE subject_type = 'question'
                                AND subject_id::text = %s AND status = 'shown'""", (str(a["q_id"]),)).fetchone()
        if rec and choice not in (rec[0], "assumption") and not (a.get("reason") or "").strip():
            raise TivorError("invalid", "SCHEMA", "A choice different from our recommendation needs the person's reason.",
                             "Ask the person why, and pass it as reason.")
        shown = open_column(conn, client_id, q[1], table="questions", column="text_enc", row_id=q[2]) or ""
        cls = a.get("account_class")
        cq = class_question(conn, client_id, job_id, a["q_id"])
        if cq is not None and needs_class(cq, choice):
            classes = account_classes()
            if cls not in classes:
                raise TivorError("invalid", "SCHEMA", "This choice needs the account's class, picked from the list.",
                                 f"Pass account_class as one of: {', '.join(sorted(classes))}.")
            lines.append(f"{shown[:80]} ({cq.get('account')}) -> {choice}: {classes[cls]}")
            continue
        if cls is not None:
            raise TivorError("invalid", "SCHEMA", "Only the choice that asks for an account's class takes a class.",
                             "Leave account_class out for this answer.")
        lines.append(f"{shown[:80]} -> {choice}")
    return {"client_id": client_id, "summary": f"Job {code}: save these answers: " + "; ".join(lines) +
            (" Then finish the questions." if finish else "")}


def answer_apply(conn, user, job_id: str, answers: list[dict], finish: bool, via: str) -> dict:
    answer_check(conn, user, job_id, answers, finish)
    saved = []
    for a in answers:
        choice, note = a["choice"], (a.get("note") or "").strip() or None
        conn.execute(
            """INSERT INTO question_answers (question_id, client_id, answer, note_enc, answered_by, via)
               SELECT id, client_id, %s, %s, %s, %s FROM questions WHERE id::text = %s""",
            (choice, note.encode() if note else None, user.user_id, via, str(a["q_id"])))
        conn.execute(
            """UPDATE questions SET answer = %s, status = %s, note_enc = %s, answered_by = %s, answered_via = %s,
                                    answered_at = now() WHERE id::text = %s""",
            (choice, "assumed" if choice == "assumption" else "answered", note.encode() if note else None,
             user.user_id, via, str(a["q_id"])))
        reason = (a.get("reason") or "").strip()
        conn.execute(
            """UPDATE recommendations SET decided_option_id = %s, followed = (option_id = %s),
                      override_reason_enc = CASE WHEN option_id = %s THEN NULL ELSE %s END,
                      decided_by = %s, decided_at = now()
               WHERE subject_type = 'question' AND subject_id::text = %s AND status = 'shown'""",
            (choice, choice, choice, reason.encode() if reason else b"skipped: conservative option applied",
             user.user_id, str(a["q_id"])))
        one = {"q_id": a["q_id"], "choice": choice}
        if a.get("account_class") is not None:   # answer_check allowed it: the choice asks for the account's class
            one["account_class"] = a["account_class"]
            _save_class(conn, user, job_id, str(a["q_id"]), a["account_class"], via)
        saved.append(one)
    if finish:      # "Send answers" (questions.finish): the person is done with this sitting (02 §5.5 finished_at)
        conn.execute("UPDATE questions SET finished_at = now() WHERE job_id = %s AND finished_at IS NULL", (job_id,))
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    return {"saved": saved, "finish": bool(finish)}


def _save_class(conn, user, job_id: str, q_id: str, account_class: str, via: str) -> None:
    """The person's class for an account, as step 7 reads it: a `decide_label` decision `{"q_id", "account_class"}`,
    encrypted with the client's key and bound to its row (S3), like pg.labels.decide writes a category."""
    import json
    from pg.crypto.envelope import encrypt_value
    client_id = job_row(conn, job_id)[0]
    dek, _ = client_dek(conn, client_id)
    step = conn.execute("""SELECT id FROM job_steps WHERE job_id = %s AND step_no = 7 AND sub_step IS NULL
                           AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    did = str(uuid.uuid4())
    payload = json.dumps({"q_id": q_id, "account_class": account_class}, sort_keys=True).encode("utf-8")
    conn.execute("""INSERT INTO human_decisions (id, job_id, job_step_id, kind, payload_enc, decided_by, via)
                    VALUES (%s, %s, %s, 'decide_label', %s, %s, %s)""",
                 (did, job_id, step[0] if step else None,
                  encrypt_value(dek, payload, table="human_decisions", column="payload_enc", row_id=did),
                  user.user_id, via))


def finish(conn, user, job_id: str) -> dict:
    """questions.finish (02 §19): the person is done with this sitting. Each answer was saved when picked; this marks
    the answered questions finished and wakes the engine so the step that asked looks again."""
    answer_check(conn, user, job_id, [], True)
    cur = conn.execute("""UPDATE questions SET finished_at = now() WHERE job_id = %s
                            AND status IN ('answered', 'assumed') AND finished_at IS NULL""", (job_id,))
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    return {"finished": cur.rowcount}
