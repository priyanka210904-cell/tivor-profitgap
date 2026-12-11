"""The owner checks of #69 `pg_submit_attack` (attack_story: redteam.v3; attack_claims: redteam_claims.v3) and
`pg_submit_reply` (analyst_reply: analyst_respond.v2) for step 11 (04 Step 11, §13.4).

    handle_attack(conn, ctx)                  # the submit pipeline's handler(conn, SubmitContext)
    handle_attack(conn, task, payload)        # or directly, with the task row and the payload
    handle_reply(conn, ctx) / handle_reply(conn, task, payload)

Each applies pg.attack.ledger's checks, unchanged, to the job's Postgres world through pg.attack.pgjob.PgJob:
a refusal raises a TivorError (the pipeline stores the rejected submission and the engine counts the failed try);
None = accepted. On acceptance the ledger's rows go into `issues` and the documents into storage, in a savepoint,
so a refusal leaves nothing behind. No path here sets a closed status (D-43): an attack only opens issues and
records confirmations (which only trigger code's own re-check), a reply only moves `open` to `replied`; code
re-checks of code's own issues close them as `fixed_verified` with closed_by_code. Judgment replies store their
recommendation block through pg.prescribe.recommend (code confirms every proof item first; W13), which
pg_issue_judge then shows to the person.

What the server decides, not the submission: the locked model (the task's own efm_version, also used as the
submission's efm_sha256) and the round (the task's independence group). A task of an older version or round is
refused (STALE_EFM / STALE_ROUND).

analyst_respond.v2 is read into the ledger's reply shape: `action` -> reply, `evidence_ids` -> pg_verify query ids
(VQ-…) and evidence refs. The ledger takes `evidence`, `fix` and `judgment`; a `caveat` action is refused by the
ledger's rule (a caveat is decided by a person's uphold_with_caveat and checked in the render, 04 §13.4).
The attack contracts need `k1_checks[]` (and `confirmations[]` from round 2), which redteam*.v2 do not list yet
(RT-D1; the v3 briefs and schemas wait for the owner's approval).
"""

from __future__ import annotations

from typing import Any

from pg.core.errors import TivorError
from pg.diagnose.scope import GateError

ATTACKERS = ("attack_story", "attack_claims")
REPLY = "analyst_reply"
SCHEMAS = {"attack_story": "redteam", "attack_claims": "redteam_claims", "analyst_reply": "analyst_respond"}
JUDGE_LABELS = {"uphold": "Keep the finding as written", "uphold_with_caveat": "Keep it with a printed caveat",
                "withdraw": "Drop the finding and every sentence citing it"}


def _unpack(task_or_ctx: Any, payload: dict | None) -> tuple[dict, dict]:
    if payload is None:
        return getattr(task_or_ctx, "task"), getattr(task_or_ctx, "payload")
    return task_or_ctx, payload


def _without_own_canary(conn, task_or_ctx: Any, payload: dict) -> dict:
    """canaries_seen lists canaries of EARLIER Tivor work the session saw; the session's own canary (from its own
    pg_session_start) is no such evidence. J-2026-41D95A (2026-12-03): a fresh session listed its own canary
    "brisk-gecko-35" and step 11 was refused SESSION_NOT_FRESH twice, which escalated the step."""
    sid = getattr(task_or_ctx, "session_uuid", None)
    seen = payload.get("canaries_seen")
    if sid is None or not seen:
        return payload
    row = conn.execute("SELECT canary FROM work_sessions WHERE id = %s", (sid,)).fetchone()
    if row is None or not row[0]:
        return payload
    return dict(payload, canaries_seen=[c for c in seen if c != row[0]])


def _schema_error(message: str) -> TivorError:
    return TivorError("invalid", "SCHEMA", message, "Use the submit tool and output contract the brief names.")


def refusal(err: GateError, what: str) -> TivorError:
    n = len(err.problems)
    return TivorError("invalid", err.code if err.code in ("STALE_EFM", "SESSION_NOT_FRESH") else "ATTACK_REFUSED",
                      f"The {what} breaks {n} step-11 rule{'s' if n != 1 else ''}: {err.problems[0]}"
                      + (f" (and {n - 1} more)" if n > 1 else "") + ".",
                      "Stop now. The work goes back for another try with these problems listed; after three tries "
                      "a person decides.",
                      # one free re-ask in the same session for a bad shape (owner, 2026-12-09); a stale version,
                      # a session that is not fresh or an escalation never gets one
                      details={"code": err.code, "problems": list(err.problems),
                               "reaskable": err.code not in ("STALE_EFM", "SESSION_NOT_FRESH", "ESCALATED",
                                                             "ALREADY_SUBMITTED", "STALE_ROUND")})


def _task(conn, task_id: str) -> dict:
    row = conn.execute("""SELECT id::text, job_id::text, kind, efm_version, independence_group, schema_id, step_no
                          FROM tasks WHERE id = %s::uuid""", (str(task_id),)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.",
                         "List your work with pg_tasks_list.")
    return dict(zip(("id", "job_id", "kind", "efm_version", "group", "schema_id", "step_no"), row))


def _open(conn, task: dict, kinds: tuple[str, ...]):
    from pg.attack import ledger
    from pg.attack.pgjob import PgJob

    t = _task(conn, task["id"])
    if t["step_no"] != 11 or t["kind"] not in kinds or t["schema_id"] != SCHEMAS[t["kind"]]:
        raise _schema_error("This piece of AI work is not submitted with this tool.")
    job = PgJob(conn, t["job_id"], t["efm_version"])
    if t["efm_version"] is None or t["efm_version"] != job.current_version:
        raise TivorError("changed", "STALE_EFM", "This work was made for an older version of the locked numbers.",
                         "Stop now; the step posts fresh work on the current version.")
    st = ledger._step(job)
    if not st or t["group"] != job.group(st["round"]):
        raise TivorError("changed", "STALE_ROUND", "This work belongs to an attack round that is over.",
                         "Stop now; the current round has its own fresh work.")
    return t, job


def handle_attack(conn, task_or_ctx: Any, payload: dict | None = None) -> dict | None:
    """pg_submit_attack: ledger.check_attack on the task's round package; accepted issues are stored `open`."""
    from pg.attack import ledger

    task, payload = _unpack(task_or_ctx, payload)
    payload = _without_own_canary(conn, task_or_ctx, payload)
    t, job = _open(conn, task, ATTACKERS)
    sub = dict(payload, efm_sha256=job.locked_model().efm["efm_sha256"])
    try:
        with conn.transaction():
            out = ledger.submit_attack(job, t["kind"], sub)
            rows = ledger.issues(job)
            for r in rows:
                if r["id"] in out["issues"]:
                    r["task_id"] = t["id"]
            ledger._save_issues(job, rows)
            job.sync_issues()
            job.audit("submitted", task=t["kind"], task_id=t["id"], round=out["round"], issues=out["issues"])
    except GateError as err:
        raise refusal(err, f"{t['kind'].replace('_', ' ')} submission") from err
    job.flush()
    return None


def _evidence(rec: dict | None) -> dict | None:
    from pg.attack.pgjob import metric_ref

    if not rec:
        return rec
    rec = dict(rec)
    rec["evidence"] = [dict(e, ref=metric_ref(e)) for e in rec.get("evidence") or []]
    return rec


def _ledger_reply(r: dict) -> dict:
    ev = [e for e in r.get("evidence_ids") or [] if isinstance(e, str)]
    out = {"issue_id": r.get("issue_id"), "reply": r.get("action"), "text": r.get("text"),
           "query_ids": [e for e in ev if e.startswith("VQ-")], "evidence_refs": [e for e in ev if not e.startswith("VQ-")],
           "revised_finding": r.get("revised_finding"), "recommendation": _evidence(r.get("recommendation"))}
    rr = r.get("revised_recommendation")
    out["revised_recommendation"] = dict(rr, recommendation=_evidence(rr.get("recommendation"))) if rr else None
    if r.get("action") == "caveat":
        out["caveat_tpl"] = r.get("text")
    return out


def _store_recommendations(conn, job, t: dict, replies: list[dict]) -> None:
    """W13: every judgment reply's recommendation block, confirmed by code before it can be shown."""
    from pg.attack import ledger
    from pg.prescribe.recommend import store_recommendation

    by_id = {i["id"]: i for i in ledger.issues(job)}
    for r in replies:
        if r["reply"] != "judgment":
            continue
        rec, issue = r["recommendation"], by_id[r["issue_id"]]
        stored = store_recommendation(
            conn, job_id=job.id, efm_version=job.version, subject_type="issue", subject_id=issue["db_id"],
            options=[{"key": k, "label": JUDGE_LABELS[k], "effect_none_reason": "not_a_number"}
                     for k in ledger.JUDGE_OPTIONS],
            recommended_option_key=rec.get("recommended_option_key"), strength=rec.get("strength"),
            reasoning_tpl=rec.get("reasoning_tpl"), counter_evidence_tpl=rec.get("counter_evidence_tpl"),
            would_change_if_tpl=rec.get("would_change_if_tpl"),
            evidence=[{"kind": "metric", "ref": e["ref"][2:] if e["ref"].startswith("m:") else e["ref"]}
                      if e.get("kind") == "metric" else {"kind": e.get("kind"), "ref": e.get("ref")}
                      for e in rec.get("evidence") or []],
            created_by_task=t["id"])
        if stored.status != "shown":
            raise GateError([f"reply to {r['issue_id']}: the recommendation's proof could not be confirmed by code: "
                             f"{stored.block_reason}"], "EVIDENCE_UNCONFIRMED")


def handle_reply(conn, task_or_ctx: Any, payload: dict | None = None) -> dict | None:
    """pg_submit_reply (analyst_reply, P-09 respond mode): ledger.submit_reply; answered issues become `replied`."""
    from pg.attack import ledger

    task, payload = _unpack(task_or_ctx, payload)
    payload = _without_own_canary(conn, task_or_ctx, payload)
    t, job = _open(conn, task, (REPLY,))
    replies = [_ledger_reply(r) for r in payload.get("replies") or [] if isinstance(r, dict)]
    sub = {"replies": replies, "model_self_report": payload.get("model_self_report"),
           "canaries_seen": payload.get("canaries_seen", [])}
    try:
        with conn.transaction():
            out = ledger.submit_reply(job, sub)
            job.sync_issues()
            _store_recommendations(conn, job, t, replies)
            job.audit("replied", task_id=t["id"], replied=out["replied"], closed_by_code=out["closed_by_code"])
    except GateError as err:
        raise refusal(err, "analyst reply") from err
    except TivorError as err:
        raise refusal(GateError([err.message], err.reason), "analyst reply") from err
    job.flush()
    return None
