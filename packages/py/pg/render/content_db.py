"""Task F, the database side of pg.render.content: the records code prints in the playbook (02 §12.3; 04 §16 group 10,
§17.1; 11 §3.11).

    store_playbook_actions   step 12: one `playbook_action` recommendation row per analyst action, from the step-10
                             recommendation the action carries (subject "action:<id>"). store_recommendation confirms
                             every proof row; an unconfirmable one stores the row `blocked` (never shown) and it is
                             listed on the sign-off list (group 10). Ranked strongest first. Idempotent per EFM version.
    load_playbook_actions    action id -> content.PlaybookAction (the live row of each action).
    differing_decisions      the answers record: every recommendation a person decided against, with the reason.
    file_checks              the latest `file_verification.summary_text` per file, and whether it came in one version.
    radar_block              dashboard block 6's data (pg.prescribe.handoff), plus checked_count from the G10a evidence.
    content                  all of it as content.Content.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from pg.render.content import Content, DifferingDecision, FileCheck, PlaybookAction

STRENGTH_ORDER = {"strong": 0, "moderate": 1, "weak": 2}
ACTION_NS = uuid.UUID("6f1c3c1e-8a52-5f0e-9a7b-2b5d0c7e4f10")       # fixed namespace for action subject ids


def action_subject_id(job_id: str, action_id: str) -> str:
    """`recommendations.subject_id` is a uuid; an analyst action id ("A1") becomes uuid5(job, action)."""
    return str(uuid.uuid5(ACTION_NS, f"{job_id}:{action_id}"))


def _carried_recs(world) -> dict[str, dict]:
    out = {}
    for r in world.recommendations or []:
        subject = str(r.get("subject") or "")
        if subject.startswith("action:"):
            out[subject.split(":", 1)[1]] = r.get("recommendation") or {}
    return out


def _evidence(e: dict) -> dict:
    """A step-10 proof item as store_recommendation takes it (metric refs without the `m:` prefix; as pg.attack)."""
    ref = e.get("ref")
    if e.get("kind") == "metric" and isinstance(ref, str) and ref.startswith("m:"):
        ref = ref[2:]
    return {k: v for k, v in e.items() if k in ("kind", "ref")} | {"ref": ref}


def store_playbook_actions(conn, world, created_by_task: str, *, task_by_action: dict[str, str] | None = None
                           ) -> dict[str, str]:
    """Store (or reuse, for this EFM version) the `playbook_action` row of every analyst action that carries a
    step-10 recommendation. Returns action id -> status. An action with no recommendation gets no row, so the
    render refuses it (W-21)."""
    from pg.prescribe.recommend import store_recommendation

    job_id = str(world.job_id)
    recs = _carried_recs(world)
    out: dict[str, str] = {}
    stored: list[tuple[str, str, str]] = []                 # (action id, rec id, strength)
    admitted = None                     # one admission inside the caller's transaction (it may hold audit rows)
    for action in world.actions or []:
        aid = action.get("action_id")
        body = recs.get(aid)
        if not aid or body is None:
            continue
        sid = action_subject_id(job_id, aid)
        row = conn.execute(
            """SELECT id::text, status, strength FROM recommendations WHERE job_id = %s AND subject_type =
                 'playbook_action' AND subject_id = %s AND efm_version = %s AND status IN ('shown', 'blocked')
               ORDER BY created_at DESC LIMIT 1""", (job_id, sid, world.version)).fetchone()
        if row is None:
            if admitted is None:
                from pg.analysis.input_gate import require_admitted_in_transaction

                admitted = require_admitted_in_transaction(conn, job_id, world.version, purpose="prescribe.recommend")
            rec = store_recommendation(
                conn, job_id=job_id, efm_version=world.version, subject_type="playbook_action", subject_id=sid,
                options=[], recommended_option_key=None, strength=str(body.get("strength") or "weak"),
                reasoning_tpl=str(body.get("reasoning_tpl") or ""),
                counter_evidence_tpl=str(body.get("counter_evidence_tpl") or ""),
                would_change_if_tpl=str(body.get("would_change_if_tpl") or ""),
                evidence=[_evidence(e) for e in body.get("evidence") or []],
                created_by_task=(task_by_action or {}).get(aid) or created_by_task, admitted=admitted)
            row = (rec.rec_id, rec.status, rec.strength)
        out[aid] = row[1]
        stored.append((aid, row[0], row[2]))
    order = {a.get("action_id"): n for n, a in enumerate(world.actions or [])}
    for rank, (_, rec_id, _) in enumerate(sorted(stored, key=lambda s: (STRENGTH_ORDER.get(s[2], 9),
                                                                       order.get(s[0], 0))), 1):
        conn.execute("UPDATE recommendations SET rank = %s WHERE id = %s", (rank, rec_id))
    return out


def load_playbook_actions(conn, job_id: str, action_ids) -> dict[str, PlaybookAction]:
    from pg.prescribe.recommend import _block_reason

    out: dict[str, PlaybookAction] = {}
    for aid in action_ids:
        row = conn.execute(
            """SELECT id::text, status, strength, rank FROM recommendations WHERE job_id = %s AND subject_type =
                 'playbook_action' AND subject_id = %s AND status <> 'superseded' ORDER BY created_at DESC LIMIT 1""",
            (str(job_id), action_subject_id(str(job_id), aid))).fetchone()
        if row is None:
            continue
        proof = conn.execute("""SELECT printed_value_enc, confirmed, confirm_note FROM recommendation_evidence
                                WHERE rec_id = %s ORDER BY ordinal""", (row[0],)).fetchall()
        printed = tuple(bytes(p).decode("utf-8", "replace") for p, ok, _ in proof if p is not None and ok)
        reason = None
        if row[1] != "shown":
            reason = _block_reason([{"confirmed": ok, "reason": note} for _, ok, note in proof])
        out[aid] = PlaybookAction(aid, row[1], row[2], row[3], printed, reason)
    return out


# --- the answers record: decisions against our recommendation (04 §16 group 10) ----------------------------------

def _plain_option(key: str | None, copy) -> str:
    if not key:
        return copy["decision_option_none"]
    return copy.get(f"decision_option_{key}") or key.replace("_", " ")


def _no_placeholder(text: str | None) -> str | None:
    return text if text and "{{" not in text else None


def differing_decisions(conn, job_id: str, copy) -> tuple[DifferingDecision, ...]:
    from pg.db.questions import open_column
    from pg.prescribe.recommend import signoff_group10

    client = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (str(job_id),)).fetchone()[0]
    out = []
    for g in signoff_group10(conn, str(job_id)):
        if g["kind"] != "decided_against":
            continue
        what = copy.get(f"decision_subject_{g['subject_type']}") or g["subject_type"].replace("_", " ")
        rec, chosen = _plain_option(g["recommended"], copy), _plain_option(g.get("chosen"), copy)
        if g["subject_type"] == "question":
            q = conn.execute("SELECT text_enc FROM questions WHERE id = %s", (g["subject_id"],)).fetchone()
            text = _no_placeholder(open_column(conn, client, q[0], table="questions", column="text_enc",
                                               row_id=g["subject_id"])) if q else None
            what = f"{what} \"{text}\"" if text else what
            labels = {}
            for k, lab in conn.execute("SELECT option_key, label_enc FROM question_options WHERE question_id = %s",
                                       (g["subject_id"],)).fetchall():
                labels[k.strip()] = _no_placeholder(open_column(conn, client, lab, table="question_options",
                                                                column="label_enc", row_id=f"{g['subject_id']}:{k}"))
            rec = labels.get(g["recommended"] or "") or rec
            chosen = labels.get(g.get("chosen") or "") or chosen
        out.append(DifferingDecision(what, rec, chosen, g.get("reason") or ""))
    # A question nobody answered in time took its cautious option (§9.2 item 92). When we recommended a different
    # option, that also differs from our recommendation and must be listed here, never "every decision followed".
    rows = conn.execute(
        """SELECT q.id::text, q.text_enc, q.conservative_option,
                  (SELECT o.option_key FROM question_options o WHERE o.question_id = q.id AND o.recommended LIMIT 1)
             FROM questions q WHERE q.job_id = %s AND q.status = 'assumed' ORDER BY q.ordinal""",
        (str(job_id),)).fetchall()
    for qid, text_enc, cautious, recommended in rows:
        if not recommended or not cautious or recommended.strip() == cautious.strip():
            continue
        text = _no_placeholder(open_column(conn, client, text_enc, table="questions", column="text_enc",
                                           row_id=qid)) if text_enc else None
        what = copy.get("decision_subject_question") or "The question"
        what = f"{what} \"{text}\"" if text else what
        labels = {}
        for k, lab in conn.execute("SELECT option_key, label_enc FROM question_options WHERE question_id = %s",
                                   (qid,)).fetchall():
            labels[k.strip()] = _no_placeholder(open_column(conn, client, lab, table="question_options",
                                                            column="label_enc", row_id=f"{qid}:{k}"))
        out.append(DifferingDecision(what, labels.get(recommended.strip()) or _plain_option(recommended, copy),
                                     labels.get(cautious.strip()) or _plain_option(cautious, copy),
                                     copy.get("decision_reason_unanswered")
                                     or "not answered in time, so the cautious choice was applied"))
    return tuple(out)


# --- "How we checked this" (02 §12.3) ------------------------------------------------------------------------------

def file_checks(conn, job_id: str, mode: str = "client") -> tuple[FileCheck, ...]:
    from pg.crypto.files import read_name

    out = []
    for fid, client, name_enc, twin, summary in conn.execute(
            """SELECT DISTINCT ON (v.file_id) v.file_id::text, f.client_id::text, f.original_name_enc,
                      f.twin_group_id, v.summary_text
                 FROM file_verification v JOIN files f ON f.id = v.file_id
                WHERE v.job_id = %s ORDER BY v.file_id, v.attempt DESC""", (str(job_id),)).fetchall():
        name = read_name(conn, client, fid, name_enc) if mode == "client" else None
        out.append(FileCheck(summary, twin is None, name))
    return tuple(sorted(out, key=lambda f: (f.name or "", f.summary_text)))


# --- dashboard block 6's data (11 §3.11) --------------------------------------------------------------------------

def radar_block(conn, job_id: str) -> dict[str, Any]:
    from pg.prescribe.handoff import _radar_block

    block = dict(_radar_block(conn, str(job_id)))
    row = conn.execute(
        """SELECT g.checks FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
            WHERE s.job_id = %s AND s.step_no = 10 AND s.sub_step = 'a' AND s.file_id IS NULL AND s.area_key IS NULL
              AND g.passed ORDER BY g.decided_at DESC LIMIT 1""", (str(job_id),)).fetchone()
    for check in (row[0] if row else []) or []:
        if check.get("check_id") == "evidence":
            n = json.loads(check.get("note") or "{}").get("rules_applicable")
            if n is not None:
                block["checked_count"] = str(n)
    return block


def content(conn, job_id: str, copy, *, mode: str = "client", forecast_assumptions=()) -> Content:
    return Content(radar=radar_block(conn, job_id), decisions=differing_decisions(conn, job_id, copy),
                   file_checks=file_checks(conn, job_id, mode), forecast_assumptions=tuple(forecast_assumptions))
