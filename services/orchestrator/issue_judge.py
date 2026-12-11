"""A person decides a step-11 judgement issue (04 §13.4, CLAUDE.md §9.2 items 62 and 107): one code path for the web
(`issues.judge`, POST /api/jobs/{job_id}/issues/{issue_id}/judge) and for chat (tool #46 `pg_issue_judge_prepare` ->
`pg_issue_judge`), so both give the same answers (U7).

    cards(conn, client_id, job_id)                        the judgement issues waiting for the person, as question items
    rule(kind=, status=, decision=, recommended=, reason=) the checks every channel applies
    apply(conn, user_id, job_id, client_id, issue_id, decision, reason, via)   record it (caller checked who may decide)

Only judgement-type issues are decided by a person; evidence issues close only when code re-checks them. The
decision is stored in `human_decisions` (kind judge_issue); step 11 carries it into its ledger (PgJob.apply_judgments).

J-2026-41D95A (2026-12-03): the web page already sent judgements to this route, but no route existed and the
questions list never showed the issues, so a job whose step 11 waited for a person could not move from the web.
"""

from __future__ import annotations

import json

from pg.audit import append
from pg.core.errors import TivorError
from pg.db import questions as Q

OPTIONS = ("uphold", "uphold_with_caveat", "withdraw")                       # 04 §13.4 (analyst_respond judgment)
LABELS = {"uphold": "Keep the finding as written", "uphold_with_caveat": "Keep it with a printed caveat",
          "withdraw": "Drop the finding and every sentence citing it"}      # = pg.attack.submit.JUDGE_LABELS
SEVERITY_WORDS = {"blocker": "Must be decided", "major": "Must be decided", "minor": "Worth a look"}


def rule(*, kind: str, status: str, decision: str, recommended: str | None, reason: str) -> None:
    if kind != "judgment":
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "This issue is closed by a code check, not by a person.",
                         "Only judgement-type issues are decided here.")
    if status not in ("open", "replied"):
        raise TivorError("changed", "VERSION_MOVED", "This issue is already closed.", "Read the issues again.")
    if decision not in OPTIONS:
        raise TivorError("invalid", "SCHEMA", "That is not one of the choices for a judgement issue.",
                         f"Choose one of: {', '.join(OPTIONS)}.")
    if recommended and decision != recommended and not (reason or "").strip():
        raise TivorError("invalid", "SCHEMA", "Tell us why you chose differently from our recommendation.",
                         "Add a short reason, or choose our recommendation.")


def _text(raw) -> str:
    if raw is None:
        return ""
    return bytes(raw).decode("utf-8", errors="replace") if isinstance(raw, (bytes, memoryview)) else str(raw)


def cards(conn, client_id: str, job_id: str) -> list[dict]:
    """The open or replied judgement issues of the job, newest round last, each shaped as a questions-page item."""
    out = []
    for iid, severity, finding_kind, text, rnd, status in conn.execute(
            """SELECT id::text, severity, finding_kind, text_enc, round, status FROM issues
               WHERE job_id = %s AND kind = 'judgment' AND status IN ('open', 'replied')
               ORDER BY CASE severity WHEN 'blocker' THEN 0 WHEN 'major' THEN 1 ELSE 2 END, round, id""",
            (job_id,)).fetchall():
        out.append({"q_id": iid, "issue_id": iid, "kind": "judgment", "step": 11, "status": status, "answer": None,
                    "severity": severity, "finding_kind": finding_kind, "round": rnd,
                    "text": f"{SEVERITY_WORDS.get(severity, '')}: {_text(text)}".strip(": "),
                    "options": [{"option_key": k, "label": LABELS[k], "effect_ref": None,
                                 "effect_none_reason": "not_a_number"} for k in OPTIONS],
                    "recommendation": Q.recommendation(conn, "issue", iid)})
    return out


def recommended(conn, issue_id: str) -> tuple[str | None, str | None]:
    rec = Q.recommendation(conn, "issue", issue_id)
    return (rec["id"], rec["option_key"]) if rec else (None, None)


def check(conn, job_id: str, issue_id: str, decision: str, reason: str) -> tuple[str | None, str | None]:
    row = conn.execute("SELECT kind, status FROM issues WHERE id = %s::uuid AND job_id = %s::uuid",
                       (issue_id, job_id)).fetchone() if Q.is_uuid(issue_id) else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That issue was not found in this job.", "Read the issues again.")
    rec_id, rec_option = recommended(conn, issue_id)
    rule(kind=row[0], status=row[1], decision=decision, recommended=rec_option, reason=reason)
    return rec_id, rec_option


def apply(conn, user_id: str, job_id: str, client_id: str, issue_id: str, decision: str, reason: str,
          via: str, channel: str, audit: bool = True) -> dict:
    """`audit=False` when the caller writes the audit row itself (the web's run_action does)."""
    from pg.prescribe.recommend import record_choice
    reason = (reason or "").strip()
    rec_id, rec_option = check(conn, job_id, issue_id, decision, reason)
    if rec_id:
        record_choice(conn, rec_id, user_id, decision, reason or None, via=channel)
    followed = None if not rec_option else decision == rec_option
    payload = json.dumps({"issue_id": issue_id, "decision": decision, "note": reason,
                          "recommended": rec_option, "followed": followed}, sort_keys=True).encode()
    decision_id = conn.execute(
        """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
           VALUES (%s, NULL, 'judge_issue', %s, %s, %s) RETURNING id""",
        (job_id, payload, user_id, via)).fetchone()[0]
    conn.execute("""UPDATE issues SET status = 'judged', closed_by_user = %s, closed_at = now() WHERE id = %s""",
                 (user_id, issue_id))
    if audit:
        append(conn, actor_kind="person", channel=channel, action="issues.judge", outcome="ok", user_id=user_id,
               job_id=job_id, client_id=client_id, reason=decision)
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    return {"decision_id": str(decision_id), "decision": decision, "followed": followed}
