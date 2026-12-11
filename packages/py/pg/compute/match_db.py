"""Sub-step 8a in the database (8a.6; spec C7 #29 §8): proposals, the per-payment view, and a person's rejection.

    record_submission(conn, task, payload, check_out, efm_version)   # one match_proposals row per item, + audit
    view(conn, job_id, filter)                                        # pg_matching_get and GET .../matching
    reject_check(conn, user, job_id, receipt_id, reason)              # pg_match_reject_prepare and the web route
    reject_apply(conn, user, job_id, receipt_id, reason, via)         # pg_match_reject (human commit)

The step's files are still the stand-in for the locked model (`pg.efm.verify.job_dir_of`), as for steps 6-8; the
proposals, decisions and audit rows are database rows. No amount is ever stored: every amount shown is code's display
string of a frozen record or of step 8's locked open amount (pg.core.format). The AI's prose is encrypted (S3).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from pg.audit import append, sha256_of
from pg.compute.match_check import load_book
from pg.core import canonical
from pg.core.errors import TivorError
from pg.core.format import fmt
from pg.crypto.envelope import encrypt_value
from pg.crypto.keys import client_dek

FILTERS = ("accepted", "refused", "unclear", "unmatched", "all")


def _job(conn, job_id: str) -> tuple[str, str]:
    row = conn.execute("SELECT client_id::text, owner_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job code with pg_home.")
    return row[0], row[1]


def record_submission(conn, task: dict, payload: dict, check_out: dict, efm_version: int,
                      user_id: str | None = None) -> list[dict[str, Any]]:
    """Store every item of a match_propose submission, refused ones included (spec §5.3), and audit them (S4)."""
    job_id, client_id = str(task["job_id"]), str(task["client_id"])
    dek, _ = client_dek(conn, client_id)
    rows = []
    for item, result in zip(payload["items"], check_out["items"]):
        pid = str(uuid.uuid4())
        m = item.get("match") or {}
        status = "refused" if result["status"] == "refused" else "submitted"
        conn.execute(
            """INSERT INTO match_proposals (id, job_id, client_id, task_id, proposal_key, efm_version, receipt_record_id,
                                            outcome, invoice_record_ids, allocation, deduction_record_ids,
                                            deduction_kinds, party_link_fact_id, reasoning_enc, status,
                                            refusal_reason, check_sha256)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (pid, job_id, client_id, task["id"], result["proposal_id"], efm_version, item["receipt_id"],
             item["outcome"], m.get("invoice_ids", []), m.get("allocation"),
             [d["record_id"] for d in m.get("deductions", [])], [d["kind"] for d in m.get("deductions", [])],
             m.get("party_link_fact_id"),
             encrypt_value(dek, item["reasoning_tpl"].encode("utf-8"), table="match_proposals",
                           column="reasoning_enc", row_id=pid),
             status, result["reason"], bytes.fromhex(canonical.digest(result))))
        if status == "refused":
            append(conn, actor_kind="code", channel="code", action="match.proposal_refused", outcome="refused",
                   job_id=job_id, client_id=client_id, task_id=str(task["id"]), user_id=user_id,
                   output_sha256=bytes.fromhex(canonical.digest({"proposal_id": result["proposal_id"]})),
                   reason=result["reason"])
        rows.append({"proposal_id": result["proposal_id"], "receipt_id": item["receipt_id"], "status": status,
                     "reason": result["reason"]})
    append(conn, actor_kind="ai_session", channel="mcp", action="match.proposals_submit",
           outcome="ok" if check_out["passed"] else "refused", job_id=job_id, client_id=client_id,
           task_id=str(task["id"]), user_id=user_id, input_sha256=sha256_of(payload),
           output_sha256=bytes.fromhex(canonical.digest(rows)))
    return rows


def _proposals(conn, job_id: str) -> dict[str, dict]:
    """The latest proposal per payment, newest first wins."""
    out: dict[str, dict] = {}
    for rid, key, outcome, status, reason, invoices, deductions in conn.execute(
            """SELECT receipt_record_id, proposal_key, outcome, status, refusal_reason, invoice_record_ids,
                      deduction_record_ids FROM match_proposals WHERE job_id = %s ORDER BY created_at, id""",
            (job_id,)).fetchall():
        out[rid] = {"proposal_id": key, "outcome": outcome, "status": status, "reason": reason,
                    "invoice_ids": list(invoices), "deduction_ids": list(deductions)}
    return out


TIE_WORDS = {"exact": "Pays these invoices exactly.", "tolerance": "Pays these invoices within the small difference "
             "allowed; the difference is recorded, not netted.", "partial": "Part-pays this invoice.",
             "accepted": "Pays these invoices exactly, with the deductions named (checked by code)."}


def view(conn, job_id: str, filter: str = "all") -> dict[str, Any]:
    if filter not in FILTERS:
        raise TivorError("invalid", "SCHEMA", f"filter must be one of {', '.join(FILTERS)}.",
                         "Pass one of the listed filters.")
    from pg.efm.verify import job_dir_of
    client_id, _ = _job(conn, job_id)
    book = load_book(job_dir_of(conn, job_id))
    proposals = _proposals(conn, job_id)
    ambiguous = {a["receipt_id"] for a in book.matching.get("ambiguous_receipts", [])}

    def money(rid: str) -> str | None:
        r = book.records.get(rid)
        return fmt(r.amount, "money_full", currency=book.currency) if r else None

    rows = []
    for m in book.matching["matches"]:
        rows.append({"receipt_id": m["receipt_id"], "amount": money(m["receipt_id"]),
                     "status": "accepted" if m["pass"] == "accepted" else "matched",
                     "how": m["pass"], "source": m.get("source", "code"),
                     "invoices": [{"invoice_id": i, "invoice_no": book.records[i].invoice_no, "amount": money(i)}
                                  for i in m["invoice_ids"] if i in book.records],
                     "deductions": [{"record_id": d, "amount": money(d)} for d in m.get("deduction_ids", [])],
                     "tie": TIE_WORDS.get(m["pass"]), "proposal_id": None, "question_id": None})
    for rid in book.matching["unmatched_receipts"]:
        p = proposals.get(rid)
        status = ("refused" if p and p["status"] == "refused" else "unclear" if rid in ambiguous or
                  (p and p["outcome"] == "unclear") else "unmatched")
        rows.append({"receipt_id": rid, "amount": money(rid), "status": status, "how": None, "source": None,
                     "invoices": [{"invoice_id": i, "invoice_no": book.records[i].invoice_no, "amount": money(i)}
                                  for i in (p or {}).get("invoice_ids", []) if i in book.records],
                     "deductions": [{"record_id": d, "amount": money(d)} for d in (p or {}).get("deduction_ids", [])],
                     "tie": ("Two invoice sets fit; a person chooses." if rid in ambiguous else
                             f"Refused: {p['reason']}." if p and p["status"] == "refused" else None),
                     "proposal_id": (p or {}).get("proposal_id"), "question_id": None})
    keep = {"all": None, "accepted": {"accepted"}, "refused": {"refused"}, "unclear": {"unclear"},
            "unmatched": {"unmatched", "unclear", "refused"}}[filter]
    rows = [r for r in sorted(rows, key=lambda r: r["receipt_id"]) if keep is None or r["status"] in keep]
    return {"job_id": job_id, "client_id": client_id, "payments": rows}


def reject_check(conn, user, job_id: str, receipt_id: str, reason: str) -> dict[str, Any]:
    """A person rejects a match accepted from a proposal (Q11 / D11): the owner or an analyst on the job, with a
    reason. Returns what the confirm card shows."""
    client_id, owner_id = _job(conn, job_id)
    roles = set(getattr(user, "roles", ()) or ())
    if user.user_id != owner_id and "analyst" not in roles and "admin" not in roles:
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an analyst on the job rejects a match.",
                         "Ask the job owner.")
    if not (reason or "").strip():
        raise TivorError("invalid", "SCHEMA", "A reason is needed to reject a match.", "Ask the person why.")
    row = conn.execute("""SELECT proposal_key FROM match_proposals WHERE job_id = %s AND receipt_record_id = %s
                          AND status = 'accepted' ORDER BY created_at DESC LIMIT 1""", (job_id, receipt_id)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That payment has no match accepted from a proposal.",
                         "List the payments with pg_matching_get.")
    return {"client_id": client_id, "proposal_id": row[0],
            "summary": f"Reject the match of payment {receipt_id} (proposal {row[0]}). Its figures are worked out "
                       "again in a new model version, and the rejection is listed for sign-off."}


def reject_apply(conn, user, job_id: str, receipt_id: str, reason: str, via: str, *,
                 audit: bool = True) -> dict[str, Any]:
    """`audit`: the MCP commit writes its own audit row; the web route's pipeline writes one for the action."""
    info = reject_check(conn, user, job_id, receipt_id, reason)
    dek, _ = client_dek(conn, info["client_id"])
    did = str(uuid.uuid4())
    payload = json.dumps({"receipt_id": receipt_id, "proposal_id": info["proposal_id"], "reason": reason.strip()},
                         sort_keys=True).encode("utf-8")
    conn.execute("""INSERT INTO human_decisions (id, job_id, kind, payload_enc, decided_by, via)
                    VALUES (%s, %s, 'reject_match', %s, %s, %s)""",
                 (did, job_id, encrypt_value(dek, payload, table="human_decisions", column="payload_enc", row_id=did),
                  user.user_id, via))
    conn.execute("""UPDATE match_proposals SET status = 'superseded' WHERE job_id = %s AND receipt_record_id = %s
                    AND status = 'accepted'""", (job_id, receipt_id))
    if audit:
        append(conn, actor_kind="person", channel="mcp", action="matching.reject", outcome="ok", job_id=job_id,
               client_id=info["client_id"], user_id=user.user_id,
               output_sha256=bytes.fromhex(canonical.digest({"receipt_id": receipt_id, "decision_id": did})))
    return {"receipt_id": receipt_id, "proposal_id": info["proposal_id"], "decision_id": did, "status": "rejected"}


def mark_tested(conn, job_id: str, accepted_receipts: list[str]) -> None:
    """Gate G8a passed: proposed matches that are in the accepted list become `accepted`; every other proposal of the
    passing try becomes `tested` (spec §8.1 statuses)."""
    conn.execute("""UPDATE match_proposals SET status = 'accepted' WHERE job_id = %s AND status = 'submitted'
                    AND outcome = 'match' AND receipt_record_id = ANY(%s)""", (job_id, accepted_receipts))
    conn.execute("UPDATE match_proposals SET status = 'tested' WHERE job_id = %s AND status = 'submitted'", (job_id,))


def _question_key(client_id: str, job_id: str, qid: str) -> str:
    return f"c/{client_id}/j/{job_id}/matching/questions/{qid}.json"


def record_questions(conn, job_id: str, questions: list[dict], task_of: dict[str, str]) -> dict[str, str]:
    """Each question of the 8a question builder as a step-9 question (kind fork, origin matching; owner decision D8):
    status `draft` until step 9 words it (questions_write) and checks it (questions_test). What each option means and
    its effects (code's figures from both engines) are kept with it as an encrypted object, never as typed text; the
    AI's recommendation is recorded only when code confirmed it (W13), against the worker task that made it."""
    from pg import storage
    from pg.crypto.envelope import encrypt_object
    client_id, _ = _job(conn, job_id)
    dek, version = client_dek(conn, client_id)
    out = {}
    for n, q in enumerate(questions, start=1):
        fork = f"8a:{q['subject']}"
        found = conn.execute("SELECT id::text FROM questions WHERE job_id = %s AND fork_key = %s",
                             (job_id, fork)).fetchone()
        if found:
            out[fork] = found[0]
            continue
        qid = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO questions (id, job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                      conservative_option, status)
               VALUES (%s, %s, %s, %s, 'fork', 8, %s, %s, 'A', 'draft')""",
            (qid, job_id, client_id, fork, 800 + n,
             encrypt_value(dek, q["text_tpl"].encode("utf-8"), table="questions", column="text_enc", row_id=qid)))
        rec = q.get("recommendation")
        for o in q["options"]:
            conn.execute(
                """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                                 effect_none_reason, recommended) VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (qid, client_id, o["id"],
                 encrypt_value(dek, o["label"].encode("utf-8"), table="question_options", column="label_enc",
                               row_id=f"{qid}:{o['id']}"),
                 f"match:{qid}:{o['id']}" if o.get("effect") else None,
                 None if o.get("effect") else "no_figure_yet",
                 bool(rec) and rec["recommended_option_key"] == o["id"]))
        task = task_of.get(q["receipt_id"])
        if rec and task:
            _record_recommendation(conn, dek, job_id, client_id, qid, rec, task)
        storage.put_bytes(_question_key(client_id, job_id, qid),
                          encrypt_object(dek, canonical.dumps(q), key_version=version, bind=f"match_questions/{qid}"))
        out[fork] = qid
    return out


def _record_recommendation(conn, dek: bytes, job_id: str, client_id: str, qid: str, rec: dict, task_id: str) -> None:
    rid = str(uuid.uuid4())

    def enc(column: str, text: str) -> bytes:
        return encrypt_value(dek, text.encode("utf-8"), table="recommendations", column=column, row_id=rid)
    conn.execute(
        """INSERT INTO recommendations (id, job_id, client_id, subject_type, subject_id, option_id, strength,
                                        reasoning_enc, counter_evidence_enc, flip_condition_enc, created_by_task, status)
           VALUES (%s, %s, %s, 'question', %s, %s, %s, %s, %s, %s, %s, 'shown')""",
        (rid, job_id, client_id, qid, rec["recommended_option_key"], rec["strength"],
         enc("reasoning_enc", rec["reasoning_tpl"]), enc("counter_evidence_enc", rec["counter_evidence_tpl"]),
         enc("flip_condition_enc", rec["would_change_if_tpl"]), task_id))
    for n, e in enumerate(rec.get("evidence", []), start=1):
        ref = json.dumps(e["ref"], sort_keys=True)
        conn.execute(               # printed_value: the characters code re-read at the place, or the model's figure
            """INSERT INTO recommendation_evidence (rec_id, client_id, ordinal, kind, ref, printed_value_enc, confirmed,
                                                    confirmed_at) VALUES (%s, %s, %s, %s, %s, %s, true, now())""",
            (rid, client_id, n, e["kind"], ref,
             encrypt_value(dek, e["printed_value"].encode("utf-8"), table="recommendation_evidence",
                           column="printed_value_enc", row_id=f"{rid}:{n}")))
