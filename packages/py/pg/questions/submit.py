"""The owner checks of #67 `pg_submit_questions` for step 9 (Questions for the person): task kind `questions_write`,
schema fork_writer.v2 (04 §3 step 9, §6.7-§6.8, §11.3-§11.4; CLAUDE.md N1, N2, W13; §9.2 items 57, 107).

    handle_questions(conn, ctx)                # the submit pipeline's handler(conn, SubmitContext)
    handle_questions(conn, task, payload)      # or directly, with the task row (at least its id) and the payload

The shared pipeline (services/mcp/submit.py) has already validated the payload against fork_writer.v2 and run the
route, canary, model and numeral checks on the *_tpl fields. This handler compares the submission with the job's
draft questions (pg.questions.candidates) and the current locked model, and refuses, with every problem listed in
plain words, a submission that breaks a rule:

    candidates   one wording per draft question, each once; no unknown question
    options      exactly the options code gave (the code-computed readings), in code's order (04 §11.3: 2-4)
    numbers      no typed number in any text the person sees, the option labels included (N2, Q-T01: NUMERAL_SCAN)
    figures      every {{m:<metric_id>@<period_id>}} resolves in the locked model; only {{m:…}} and {{p:…}}
    effects      an option's "What changes" uses exactly the effect figures code worked out for that option, in
                 code's order; an option with no figure yet names none
    proof        the recommended option is one of the options; proof items are metrics or locators only; no proof
                 figure depends on the answer itself (Q-T09: blocking_metric_ids); every cited figure is confirmed by
                 code at its source (W13, Q-T04, REC-T01/T02: EVIDENCE_UNCONFIRMED)

When it passes, the wording is stored on the draft questions (encrypted with the client's key, S3), the
recommendation block through pg.prescribe.recommend.store_recommendation (status shown only because every proof
item was confirmed; strength capped by code: 04 §6.8 rule 3, and Q-T08: an option that implies wrongdoing, or a
non-neutral option on a sensitive subject without only verified or derived proof, is weak), all inside a savepoint
so that a refusal leaves nothing behind. The questions stay `draft` (never shown) until step 9's tester passes them
(services/orchestrator/questions_step.py). A refusal raises a TivorError; the pipeline stores the rejected
submission and the engine counts it as a failed try (3 tries, then the person: 04 §2.4, W5).

Not handled yet (reported): `missing_reading:` notes (04 §11.3) are recorded in the audit row only; the question is
not held back by them.
"""

from __future__ import annotations

import re
from typing import Any

from pg.core.errors import TivorError

PURPOSE = "questions.submit"
KINDS = {"questions_write": ("fork_writer", ("v2",))}
SENSITIVE = ("named_person_payment", "tax_status", "payroll_status", "legal_status")
PLACEHOLDER = re.compile(r"\{\{\s*([a-z]+):([^|{}]*)((?:\|[^{}]*)?)\}\}")
METRIC = re.compile(r"^([a-z][a-z0-9_]*(?:\[[^\]]+\])?)@([A-Za-z0-9-]+)$")
PROOF_KINDS = ("metric", "file_locator")


def _unpack(task_or_ctx: Any, payload: dict | None) -> tuple[dict, dict]:
    if payload is None:
        return getattr(task_or_ctx, "task"), getattr(task_or_ctx, "payload")
    return task_or_ctx, payload


def _schema(message: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, "Use the submit tool and output contract the brief names.")


def _task(conn, task_id: str) -> dict:
    row = conn.execute("""SELECT id::text, job_id::text, kind, efm_version, schema_id, schema_version FROM tasks
                          WHERE id = %s::uuid""", (task_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.",
                         "List your work with pg_tasks_list.")
    return dict(zip(("id", "job_id", "kind", "efm_version", "schema_id", "schema_version"), row))


def _numeral_scan(text: str) -> list[str]:
    from services.mcp.submit import numeral_scan       # the one numeral rule of the submit path (04 §14.3)
    return numeral_scan(text or "")


def _metric_in(doc: dict, ref: str) -> bool:
    m = METRIC.match(ref)
    return bool(m) and any(x.get("id") == m.group(1) and x.get("period") == m.group(2) for x in doc["metrics"])


def _placeholders(text: str, where: str, doc: dict, out: list[str], *, alt: str | None = None) -> list[str]:
    """The {{m:…}} refs of a text, in order. Problems: unknown placeholder kinds, broken braces, figures not in the
    locked model, an `alt=` outside an effect line (or for another option)."""
    refs = []
    for kind, body, opts in PLACEHOLDER.findall(text or ""):
        body = body.strip()
        if kind == "p":
            continue
        if kind != "m":
            out.append(f"{where}: placeholder kind '{kind}:' is not used in questions; use m: for figures")
            continue
        if not _metric_in(doc, body):
            out.append(f"{where}: figure {body} is not in the locked model")
        given = dict(o.split("=", 1) for o in opts.strip("|").split("|") if "=" in o) if opts else {}
        if "alt" in given and given["alt"] != alt:
            out.append(f"{where}: {body} names another option's outcome (alt={given['alt']})")
        refs.append(body)
    if "{{" in PLACEHOLDER.sub("", text or "") or "}}" in PLACEHOLDER.sub("", text or ""):
        out.append(f"{where}: a placeholder is broken; write each as {{{{m:<metric_id>@<period_id>}}}}")
    return refs


def _texts(q: dict):
    yield "the question", q.get("text_tpl")
    yield "why we ask", q.get("why_we_ask_tpl")
    for o in q.get("options") or []:
        yield f"option {o.get('option_key')} label", o.get("label")
        yield f"option {o.get('option_key')} effect", o.get("effect_tpl")
    rec = q.get("recommendation") or {}
    for k, name in (("reasoning_tpl", "why"), ("counter_evidence_tpl", "counter-evidence"),
                    ("would_change_if_tpl", "what would change our mind")):
        yield f"recommendation {name}", rec.get(k)


def check_question(q: dict, cand: dict, doc: dict) -> tuple[list[str], list[str]]:
    """(typed-number problems, other problems) of one worded question against its candidate."""
    qid = cand["question_id"]
    typed: list[str] = []
    other: list[str] = []
    for where, text in _texts(q):
        hits = _numeral_scan(text or "")
        if hits:
            typed.append(f"{qid}: {where}: typed numbers ({', '.join(sorted(set(hits)))}); use a placeholder")
    want = [o["option_key"] for o in cand["options"]]
    got = [o.get("option_key") for o in q.get("options") or []]
    if got != want:
        other.append(f"{qid}: the options must be exactly {', '.join(want)}, in that order (code's readings)")
    for where, text in _texts(q):
        if "effect" not in where:
            _placeholders(text or "", f"{qid}: {where}", doc, other)
    by_key = {o["option_key"]: o for o in cand["options"]}
    effects = cand["code"].get("effects") or {}
    for o in q.get("options") or []:
        key = o.get("option_key")
        if key not in by_key:
            continue
        refs = _placeholders(o.get("effect_tpl") or "", f"{qid}: option {key} effect", doc, other, alt=key)
        served = effects.get(key, []) if by_key[key]["effect_ref"] else []
        if refs != served:
            other.append(f"{qid}: option {key}: 'What changes' must use exactly the figures code worked out for it "
                         f"({', '.join(served) or 'none: no figure yet'}), in that order")
    rec = q.get("recommendation") or {}
    if rec.get("recommended_option_key") not in want:
        other.append(f"{qid}: the recommended option must be one of {', '.join(want)}")
    blocking = set(cand["code"].get("blocking_metric_ids") or [])
    for i, ev in enumerate(rec.get("evidence") or [], start=1):
        if ev.get("kind") not in PROOF_KINDS:
            other.append(f"{qid}: proof item {i} must be a figure of the locked model or a place in a file")
        elif ev.get("kind") == "metric" and ev.get("ref") in blocking:
            other.append(f"{qid}: proof item {i} ({ev.get('ref')}) depends on the answer itself; cite a figure "
                         "that does not change with it")
    return typed, other


def _cap(q: dict, cand: dict, items: list[dict]) -> str:
    """Q-T08 (04 §11.3, fork_writer.v2): the strength code allows before the general caps of 04 §6.8 rule 3."""
    rec = q["recommendation"]
    strength = rec["strength"]
    key = rec["recommended_option_key"]
    option = next(o for o in q["options"] if o["option_key"] == key)
    if option.get("implies_wrongdoing") == "yes":
        return "weak"
    code = cand["code"]
    if code.get("subject_kind") in SENSITIVE and key != code.get("neutral_option") \
            and not all((i.get("tag") or "V") in ("V", "D") for i in items):
        return "weak"
    return strength


def _refuse(reason: str, problems: list[str]) -> TivorError:
    n = len(problems)
    return TivorError("invalid", reason,
                      f"The questions break {n} step-9 rule{'s' if n != 1 else ''}: {problems[0]}"
                      + (f" (and {n - 1} more)" if n > 1 else "") + ".",
                      "Stop now. The work goes back for another try with these problems listed; after three tries "
                      "a person decides.", details={"problems": problems})


def handle_questions(conn, task_or_ctx: Any, payload: dict | None = None) -> dict | None:
    """The owner handler of pg_submit_questions (#67). Raises a TivorError (the submission is rejected and counts as
    a try) when any step-9 rule is broken; returns None when accepted (the wording and recommendations are stored)."""
    from pg.audit import append
    from pg.prescribe.recommend import confirm_evidence
    from pg.questions import candidates as C

    task, payload = _unpack(task_or_ctx, payload)
    t = _task(conn, str(task["id"]))
    expected = KINDS.get(t["kind"])
    if expected is None:
        raise _schema("This piece of AI work is not step-9 question writing.")
    if t["schema_id"] != expected[0] or t["schema_version"] not in expected[1]:
        raise _schema(f"A {t['kind']} task is submitted as {expected[0]}.{'/'.join(expected[1])}.")
    handle, doc = C.locked_model(conn, t["job_id"])
    if handle is None:
        raise TivorError("changed", "VERSION_MOVED", "There is no locked model for these questions.",
                         "Stop now; the questions are written again once step 8 has locked the numbers.")
    if t["efm_version"] is not None and t["efm_version"] != handle.efm_version:
        raise TivorError("changed", "VERSION_MOVED",
                         f"These questions were written for locked version {t['efm_version']}, but the current one is "
                         f"{handle.efm_version}.", "Stop now; the questions are written again for the new version.")
    cands = {c["question_id"]: c for c in C.draft_questions(conn, t["job_id"])}
    typed: list[str] = []
    other: list[str] = []
    seen: set[str] = set()
    for q in payload.get("questions") or []:
        qid = str(q.get("question_id"))
        if qid not in cands:
            other.append(f"{qid}: not one of the questions served (or already shown)")
            continue
        if qid in seen:
            other.append(f"{qid}: worded twice")
            continue
        seen.add(qid)
        a, b = check_question(q, cands[qid], doc)
        typed += a
        other += b
    other += [f"{qid}: no wording was submitted for this question" for qid in cands if qid not in seen]
    if typed:
        raise _refuse("NUMERAL_SCAN", typed + other)
    if other:
        raise _refuse("SCHEMA", other)

    confirmed: dict[str, list[dict]] = {}
    unconfirmed: list[str] = []
    for q in payload["questions"]:
        qid = str(q["question_id"])
        try:
            items = confirm_evidence(conn, t["job_id"], handle.efm_version, q["recommendation"]["evidence"],
                                     admitted=handle)
        except TivorError as err:
            items = [{"confirmed": False, "reason": err.message, "ref": None}]
        confirmed[qid] = items
        unconfirmed += [f"{qid}: proof item {n} could not be confirmed ({i['reason']})"
                        for n, i in enumerate(items, start=1) if not i["confirmed"]]
    if unconfirmed:
        raise _refuse("EVIDENCE_UNCONFIRMED", unconfirmed)

    with conn.transaction():                     # a savepoint: a refusal below leaves nothing stored
        _store(conn, t, handle, payload, cands, confirmed)
        notes = (payload.get("notes") or {}).get("text") or ""
        missing = [line.strip() for line in notes.splitlines() if line.strip().startswith("missing_reading:")]
        append(conn, actor_kind="code", channel="code", action="questions.worded", outcome="ok", job_id=t["job_id"],
               task_id=t["id"], reason=f"{len(cands)} question(s) worded for locked version {handle.efm_version}; "
                                       "shown only after the tester passes them"
                                       + (f"; {len(missing)} missing reading note(s) recorded" if missing else ""))
    return None


def _store(conn, t: dict, handle, payload: dict, cands: dict, confirmed: dict) -> None:
    from pg import storage
    from pg.core import canonical
    from pg.crypto.envelope import encrypt_object, encrypt_value
    from pg.crypto.keys import client_dek
    from pg.prescribe.recommend import store_recommendation
    from pg.questions.candidates import _key

    client_id = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (t["job_id"],)).fetchone()[0]
    dek, key_version = client_dek(conn, client_id)
    parts: dict[str, dict] = {}
    for q in payload["questions"]:
        qid, cand, rec = str(q["question_id"]), cands[str(q["question_id"])], q["recommendation"]
        conn.execute("UPDATE questions SET text_enc = %s WHERE id = %s",
                     (encrypt_value(dek, q["text_tpl"].encode("utf-8"), table="questions", column="text_enc",
                                    row_id=qid), qid))
        for o in q["options"]:
            conn.execute("UPDATE question_options SET label_enc = %s WHERE question_id = %s AND option_key = %s",
                         (encrypt_value(dek, o["label"].encode("utf-8"), table="question_options", column="label_enc",
                                        row_id=f"{qid}:{o['option_key']}"), qid, o["option_key"]))
        stored = store_recommendation(
            conn, job_id=t["job_id"], efm_version=handle.efm_version, subject_type="question", subject_id=qid,
            options=[{"key": o["option_key"], "effect_ref": o["effect_ref"],
                      "effect_none_reason": o["effect_none_reason"]} for o in cand["options"]],
            recommended_option_key=rec["recommended_option_key"], strength=_cap(q, cand, confirmed[qid]),
            reasoning_tpl=rec["reasoning_tpl"], counter_evidence_tpl=rec["counter_evidence_tpl"],
            would_change_if_tpl=rec["would_change_if_tpl"], evidence=rec["evidence"], created_by_task=t["id"],
            admitted=handle)
        if stored.status != "shown":             # confirmed a moment ago; anything else is refused, never shown
            raise _refuse("EVIDENCE_UNCONFIRMED", [f"{qid}: {stored.block_reason}"])
        parts[qid] = dict(cand["code"], wording={"task_id": t["id"], "why_we_ask_tpl": q["why_we_ask_tpl"],
                                           "effects_tpl": {o["option_key"]: o["effect_tpl"] for o in q["options"]},
                                           "implies_wrongdoing": {o["option_key"]: o["implies_wrongdoing"]
                                                                  for o in q["options"]},
                                           "strength_submitted": rec["strength"], "strength": stored.strength})
    for qid, part in parts.items():              # only once every question was stored
        storage.put_bytes(_key(client_id, t["job_id"], qid),
                          encrypt_object(dek, canonical.dumps(part), key_version=key_version, bind=f"questions/{qid}"))
