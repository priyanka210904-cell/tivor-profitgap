"""A person's answers to sub-step 8a's questions, applied before step 10 (02 §9.2 "Answers rebuild the model";
04 step 9 gate; spec C7 #29 §6.2, §7.2 item 4; owner Q3b Decision 1; owner choice 2026-10-22: step 8 re-runs).

    out = apply(conn, job_id, job_dir)
    out["changed"]   True when the model must be built again (a person-decided match, or a skipped question whose
                     figures become assumptions)

What each answer does (the options built by pg.compute.match_questions, kept with each question):
    B / C, a set of invoices   a person-decided match: a pin (`pinned_matches`, an ambiguous payment's
                               combination) or an `accepted_matches` entry with `source = "answer"`. It is checked
                               again here by engine 1 before step 8 runs: a choice that no longer ties is refused and
                               the question re-opens (spec §6.2, §7.2 item 4)
    A, leave it unmatched      nothing is matched
    D, not for invoices        nothing is matched; listed as a re-sort request (a step-7 re-run, not built)
    skipped ("assumption")     the conservative option A is applied, never the recommended one (Q-T06); the figures
                               that count matched receipts in that payment's periods become assumptions (Q-T02)

Recorded and locked (Q3b Decision 1, audit fix 2): `step9/answers_applied.json` is the answers record (for each
question: answered or skipped, the option applied, our recommended option); every applied answer is an audit row
(`match.answer_apply`, S4); the fingerprints of both lists go to `step8a/lists_record.json`, which step 8 checks
(pg.efm.step8): a list changed outside this code makes step 8 refuse. After sign-off nothing is applied (decision 9).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from pg.audit import append
from pg.compute.inputs import load_inputs
from pg.compute_py import engine as engine_py
from pg.core import canonical
from pg.core.errors import TivorError
from pg.crypto.envelope import decrypt_object
from pg.crypto.keys import client_dek
from pg import storage

RECORD = ("step9", "answers_applied.json")
LISTS = ("step8a", "lists_record.json")


def lists_fingerprint(job_dir: Path) -> dict[str, str]:
    """The fingerprints of the two lists step 8 reads (as engine inputs: [] when a file is absent)."""
    def read(name: str, key: str) -> list:
        f = job_dir / "step8a" / name
        return canonical.read(f)[key] if f.exists() else []
    return {"accepted_sha256": canonical.sha256_hex(canonical.dumps(read("accepted_matches.json", "matches"))),
            "pinned_sha256": canonical.sha256_hex(canonical.dumps(read("pinned_matches.json", "pins")))}


EMPTY_LISTS = {"accepted_sha256": canonical.sha256_hex(canonical.dumps([])),
               "pinned_sha256": canonical.sha256_hex(canonical.dumps([]))}


def record_lists(job_dir: Path, by: str, conn=None, job_id: str | None = None) -> None:
    """Code wrote a list: record what step 8 may read (written only by 8a's gate and by `apply`). With a database
    connection the fingerprint also goes to the audit log, the anchor the engine's step 8 trusts (decision 19 (a));
    the file is the console's stand-in."""
    fingerprint = lists_fingerprint(job_dir)
    canonical.write(job_dir / LISTS[0] / LISTS[1], dict(fingerprint, written_by=by))
    if conn is not None:
        from pg.efm.trust import record_lists as record_in_audit
        record_in_audit(conn, job_id, fingerprint, by)


def signed_off(conn, job_id: str) -> bool:
    return conn.execute("SELECT 1 FROM approvals WHERE job_id = %s AND decision = 'approved'",
                        (job_id,)).fetchone() is not None


def _answered(conn, job_id: str) -> list[dict[str, Any]]:
    from pg.compute.match_db import _question_key
    rows = conn.execute(
        """SELECT q.id::text, q.client_id::text, q.status, q.answer, q.answered_by::text, q.answered_at,
                  (SELECT option_key FROM question_options o WHERE o.question_id = q.id AND o.recommended)
           FROM questions q WHERE q.job_id = %s AND q.fork_key LIKE '8a:record:%%'
             AND q.status IN ('answered', 'assumed') ORDER BY q.ordinal, q.id""", (job_id,)).fetchall()
    out = []
    for qid, client_id, status, answer, by, at, recommended in rows:
        dek, _ = client_dek(conn, client_id, create=False)
        q = json.loads(decrypt_object(dek, storage.get_bytes(_question_key(client_id, job_id, qid)),
                                      bind=f"match_questions/{qid}"))
        out.append({"question_id": qid, "status": status, "answer": answer, "answered_by": by,
                    "answered_at": at.isoformat() if at else None, "recommended": recommended, "q": q})
    return out


def _reopen(conn, job_id: str, client_id: str, qid: str, receipt_id: str) -> None:
    conn.execute("""UPDATE questions SET status = 'open', answer = NULL, answered_by = NULL, answered_via = NULL,
                    answered_at = NULL WHERE id = %s""", (qid,))
    append(conn, actor_kind="code", channel="code", action="match.answer_refused", outcome="refused",
           job_id=job_id, client_id=client_id,
           reason=f"question {qid}: the chosen invoices no longer tie for payment {receipt_id}; asked again")


def apply(conn, job_id: str, job_dir: Path) -> dict[str, Any]:
    if signed_off(conn, job_id):
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The job is signed off: answers can no longer change it.",
                         "Start a new job to look at the payments again.")
    client_id = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    answers = _answered(conn, job_id)
    acc_file = job_dir / "step8a" / "accepted_matches.json"
    acc_doc = canonical.read(acc_file) if acc_file.exists() else {"list_version": "1", "job_id": job_id,
                                                                  "matches": []}
    proposals = [e for e in acc_doc["matches"] if e.get("source") != "answer"]   # 8a's own; answers re-applied fresh
    accepted, pins, skipped, resorts, applied = list(proposals), [], {}, [], []
    inputs = load_inputs(job_dir)
    for a in answers:
        q, rid = a["q"], a["q"]["receipt_id"]
        key = "A" if a["status"] == "assumed" else a["answer"]
        option = next(o for o in q["options"] if o["id"] == key)
        if option["kind"] == "pays":
            entry = option["apply"]
            trial_acc = accepted + ([dict(entry["accepted"], question_id=a["question_id"])] if "accepted" in entry else [])
            trial_pins = pins + ([entry["pin"]] if "pin" in entry else [])
            try:
                engine_py.run(replace(inputs, accepted_matches=trial_acc, pinned_matches=trial_pins))
            except Exception:                                    # no longer ties: refused, asked again
                _reopen(conn, job_id, client_id, a["question_id"], rid)
                continue
            accepted, pins = trial_acc, trial_pins
        elif option["kind"] == "not_invoice_payment":
            resorts.append({"record_id": rid, "question_id": a["question_id"]})
        if a["status"] == "assumed":
            skipped[rid] = inputs_date(job_dir, rid)
        applied.append({"question_id": a["question_id"], "receipt_id": rid,
                        "status": "skipped" if a["status"] == "assumed" else "answered", "option_applied": key,
                        "recommended_option": a["recommended"], "answered_by": a["answered_by"],
                        "answered_at": a["answered_at"]})
        append(conn, actor_kind="code", channel="code", action="match.answer_apply", outcome="ok", job_id=job_id,
               client_id=client_id, reason=f"question {a['question_id']}: payment {rid}, option {key} applied"
                                           + (" (skipped: the careful option)" if a["status"] == "assumed" else ""))
    acc_file.parent.mkdir(parents=True, exist_ok=True)
    canonical.write(acc_file, dict(acc_doc, matches=accepted))
    canonical.write(job_dir / "step8a" / "pinned_matches.json", {"pins": pins})
    record_lists(job_dir, "answers", conn, job_id)
    record = {"answers": applied, "skipped_receipts": skipped, "resort_requests": resorts,
              "lists": lists_fingerprint(job_dir)}
    previous = canonical.read(job_dir.joinpath(*RECORD)) if job_dir.joinpath(*RECORD).exists() else None
    canonical.write(job_dir.joinpath(*RECORD), record)
    changed = previous is None and bool(pins or skipped or len(accepted) > len(proposals)) or \
        previous is not None and (previous["lists"] != record["lists"] or previous["skipped_receipts"] != skipped)
    return {"changed": changed, "applied": applied, "pins": pins, "accepted": accepted, "skipped": skipped}


def inputs_date(job_dir: Path, record_id: str) -> str:
    """A receipt's date as locked (ISO), for the assumption tag of a skipped question."""
    from pg.compute.inputs import latest_fact_store
    from pg.freeze.store import load_manifest, read_records
    store = latest_fact_store(job_dir)
    for f in load_manifest(store)["files"]:
        for r in read_records(store / "records" / f"{f['file_id']}.parquet"):
            if r["record_id"] == record_id:
                return r["date"].isoformat()
    raise KeyError(record_id)
