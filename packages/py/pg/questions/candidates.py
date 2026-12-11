"""Step 9's question candidates in the database (04 §3 step 9, §11.2-§11.3; CLAUDE.md §9.2 item 57).

A candidate is a `questions` row in status `draft` (one model for every question) with its 2-4 `question_options`
rows, plus what code knows about it and never shows as typed text, kept as an encrypted object next to it (S3):

    {"effects": {"A": ["<metric_id>@<period_id>", ...], ...},   # the figures code worked out for each option
     "blocking_metric_ids": ["<metric_id>@<period_id>", ...],   # figures that depend on the answer (from the model)
     "subject_kind": "ordinary" | "named_person_payment" | "tax_status" | "payroll_status" | "legal_status",
     "neutral_option": "A" | None,
     "evidence": [{"kind": "metric", "ref": "<metric_id>@<period_id>"}, ...]}   # proof the writer may cite

    save_candidate(conn, job_id, fork_key=..., kind=..., origin_step=..., text=..., options=[...],
                   conservative_option="A", code={...})         # code raises a question (idempotent on fork_key)
    draft_questions(conn, job_id)                               # the candidates step 9 serves to the writer
    raise_from_step8(conn, job_id)                              # step 8's question-type X-test results (K1, A3)
    locked_model(conn, job_id)                                  # (handle, model doc) of the current locked version

Draft questions raised by earlier steps (e.g. sub-step 8a's matching questions) are candidates too: step 9 words
and tests every draft question of the job. Without a stored code part a candidate has no effect figures, no blocking
figures and an ordinary subject.

Not built yet (reported): the fork finder with alternative model builds (`questions.build`, 04 §3 step 9 "Worker"),
which would call save_candidate with each option's effects.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from pg.core.errors import TivorError

SUBJECT_KINDS = ("ordinary", "named_person_payment", "tax_status", "payroll_status", "legal_status")
KINDS = ("fork", "intake", "sorting", "label", "scope", "gap")
OPTION_KEYS = ("A", "B", "C", "D")


def _key(client_id: str, job_id: str, qid: str) -> str:
    return f"c/{client_id}/j/{job_id}/questions/{qid}.json"


def _client(conn, job_id: str) -> str:
    row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job id.")
    return row[0]


def _check_code(code: dict, keys: list[str]) -> dict:
    out = {"effects": {k: list(v) for k, v in (code.get("effects") or {}).items()},
           "blocking_metric_ids": list(code.get("blocking_metric_ids") or []),
           "subject_kind": code.get("subject_kind") or "ordinary",
           "neutral_option": code.get("neutral_option"),
           "evidence": list(code.get("evidence") or [])}
    if out["subject_kind"] not in SUBJECT_KINDS:
        raise ValueError(f"subject_kind must be one of {SUBJECT_KINDS}")
    if out["neutral_option"] is not None and out["neutral_option"] not in keys:
        raise ValueError("neutral_option must be one of the options")
    if set(out["effects"]) - set(keys):
        raise ValueError("effects name an option that does not exist")
    return out


def save_candidate(conn, job_id: str, *, fork_key: str, kind: str, origin_step: int, text: str, options: list[dict],
                   conservative_option: str, code: dict | None = None) -> str:
    """Raise one question as a step-9 candidate (status draft). Each option is {option_key, label, effect_ref} or
    {option_key, label, effect_none_reason}. Idempotent on (job, fork_key): an existing question is returned as is."""
    from pg import storage
    from pg.core import canonical
    from pg.crypto.envelope import encrypt_object, encrypt_value
    from pg.crypto.keys import client_dek

    found = conn.execute("SELECT id::text FROM questions WHERE job_id = %s AND fork_key = %s",
                         (job_id, fork_key)).fetchone()
    if found:
        return found[0]
    keys = [o["option_key"] for o in options]
    if kind not in KINDS or not 2 <= len(options) <= 4 or keys != list(OPTION_KEYS[:len(keys)]) \
            or conservative_option not in keys:
        raise ValueError("a question has a known kind, 2 to 4 options A.. in order, and a conservative option")
    for o in options:
        if (o.get("effect_ref") is None) == (o.get("effect_none_reason") is None):
            raise ValueError(f"option {o['option_key']} needs an effect reference or the reason it has none")
    part = _check_code(code or {}, keys)
    client_id = _client(conn, job_id)
    dek, version = client_dek(conn, client_id)
    qid = str(uuid.uuid4())
    ordinal = conn.execute("SELECT coalesce(max(ordinal), 0) + 1 FROM questions WHERE job_id = %s",
                           (job_id,)).fetchone()[0]
    conn.execute(
        """INSERT INTO questions (id, job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                  conservative_option, status)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'draft')""",
        (qid, job_id, client_id, fork_key, kind, origin_step, ordinal,
         encrypt_value(dek, text.encode("utf-8"), table="questions", column="text_enc", row_id=qid),
         conservative_option))
    for o in options:
        conn.execute(
            """INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                             effect_none_reason) VALUES (%s, %s, %s, %s, %s, %s)""",
            (qid, client_id, o["option_key"],
             encrypt_value(dek, o["label"].encode("utf-8"), table="question_options", column="label_enc",
                           row_id=f"{qid}:{o['option_key']}"),
             o.get("effect_ref"), o.get("effect_none_reason")))
    storage.put_bytes(_key(client_id, job_id, qid), encrypt_object(dek, canonical.dumps(part), key_version=version,
                                                                   bind=f"questions/{qid}"))
    return qid


def code_part(conn, client_id: str, job_id: str, qid: str) -> dict:
    """What code knows about a question (empty defaults when nothing was stored)."""
    from pg import storage
    from pg.crypto.envelope import decrypt_object
    from pg.crypto.keys import client_dek

    try:
        blob = storage.get_bytes(_key(client_id, job_id, qid))
    except (OSError, KeyError):
        return _check_code({}, [])
    dek, _ = client_dek(conn, client_id, create=False)
    return json.loads(decrypt_object(dek, blob, bind=f"questions/{qid}"))


def draft_questions(conn, job_id: str) -> list[dict[str, Any]]:
    """Every draft question of the job, in order, with its options (as stored) and code's part."""
    from pg.db.questions import open_column

    client_id = _client(conn, job_id)
    out = []
    for qid, fork_key, kind, step, text, conservative in conn.execute(
            """SELECT id::text, fork_key, kind, origin_step, text_enc, conservative_option FROM questions
               WHERE job_id = %s AND status = 'draft' ORDER BY ordinal, id""", (job_id,)).fetchall():
        options = [{"option_key": k.strip(), "effect_ref": ref, "effect_none_reason": none,
                    "label": open_column(conn, client_id, label, table="question_options", column="label_enc",
                                         row_id=f"{qid}:{k.strip()}")}
                   for k, label, ref, none in conn.execute(
                       """SELECT option_key, label_enc, effect_ref, effect_none_reason FROM question_options
                          WHERE question_id = %s ORDER BY option_key""", (qid,)).fetchall()]
        out.append({"question_id": qid, "fork_key": fork_key, "kind": kind, "origin_step": step,
                    "text": open_column(conn, client_id, text, table="questions", column="text_enc", row_id=qid),
                    "conservative_option": conservative.strip(), "options": options,
                    "code": code_part(conn, client_id, job_id, qid)})
    return out


def raise_from_step8(conn, job_id: str) -> int:
    """Step 8's question-type X-test results that carry a question (owner decisions A3, K1: `gap_question`) become
    step-9 candidates. Nothing to do when step 8's files are not there. Returns how many were raised now."""
    from pg.core import canonical
    from pg.efm.verify import job_dir_of

    try:
        path = job_dir_of(conn, job_id) / "step8" / "xtest_questions.json"
    except TivorError:
        return 0
    if not path.exists():
        return 0
    n = 0
    for row in canonical.read(path):
        q = row.get("question") if isinstance(row, dict) else None
        if not isinstance(q, dict):
            continue
        fork_key = f"9:xtest:{row.get('id')}:{row.get('period') or q.get('subject') or ''}"
        if conn.execute("SELECT 1 FROM questions WHERE job_id = %s AND fork_key = %s", (job_id, fork_key)).fetchone():
            continue
        save_candidate(conn, job_id, fork_key=fork_key, kind=q.get("kind", "gap"), origin_step=8, text=q["text_tpl"],
                       options=[{"option_key": o["id"], "label": o["label"], "effect_ref": o.get("effect_ref"),
                                 "effect_none_reason": None if o.get("effect_ref") else
                                 (o.get("effect_none_reason") or "no_figure_yet")} for o in q["options"]],
                       conservative_option=q["conservative_option"])
        n += 1
    return n


def locked_model(conn, job_id: str):
    """(handle, doc) of the job's current locked model version, re-verified against its fingerprint, or (None, None)
    when step 8 has not locked one. Step 9 reads the locked model directly (N12): the analysis input gate admits a
    version only after step 9 is finished (its check V06), so it cannot be the door here. The handle has the shape
    pg.prescribe.recommend.confirm_evidence takes (`admitted=`); it carries no gate decision."""
    from pg.analysis.input_gate import AdmittedModel, read_admitted_model

    row = conn.execute("""SELECT e.id::text, e.version, e.sha256, e.r2_key FROM jobs j
                          JOIN efm_versions e ON e.id = j.current_efm_id WHERE j.id = %s""", (job_id,)).fetchone()
    if row is None:
        return None, None
    handle = AdmittedModel(job_id=job_id, efm_version_id=row[0], efm_version=row[1],
                           efm_sha256=bytes(row[2]).hex(), r2_key=row[3], gate_result_id="")
    return handle, read_admitted_model(handle, conn)     # same connection: the row may be this tick's, uncommitted
