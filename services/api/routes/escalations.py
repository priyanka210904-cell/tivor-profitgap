"""Deciding an escalated step on the web (02 §19 `escalation.decide`; 04 §3.18, §3.18a): the web twin of tool #90
(`pg_escalation_decide_prepare` -> `pg_escalation_decide`).

    POST /api/escalations/{escalation_id}/decide        escalation.decide
    POST /api/jobs/{job_id}/refreeze                     freeze.redo (twin of #38 pg_freeze_prepare -> pg_freeze)
    POST /api/files/{file_id}/intake-confirm             intake.confirm (twin of #25 pg_intake_confirm_prepare -> pg_intake_confirm)

Same code as the MCP tool (`services.orchestrator.engine.decide_escalation`), so web and chat give the same answers
(U7): only the choices the card offers, only the job owner or an admin, and a reason when the choice differs from our
recommendation (item 107). Row-level security keeps another client's card out of reach.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from pg.db.connect import connect
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.orchestrator import engine, intake_confirm, refreeze

router = APIRouter(tags=["escalations"], dependencies=[Depends(require_csrf)])


class DecideIn(BaseModel):
    choice: str
    reason: str = ""


@router.post("/api/escalations/{escalation_id}/decide")
def escalation_decide(escalation_id: str, body: DecideIn, user: WebUser = Depends(current_user),
                      key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        row = conn.execute("SELECT job_id::text, client_id::text FROM escalations WHERE id = %s::uuid",
                           (escalation_id,)).fetchone() if _uuid(escalation_id) else None
        if row is not None:
            ctx.job_id, ctx.client_id = row
        with connect() as code:                         # code writes the step rows after the person's checks (02 §5.3)
            decision = engine.decide_escalation(code, escalation_id, decided_by=user.user_id, kind=body.choice,
                                                via="web", note=body.reason.strip(), audit=False)
        return Done({"decision_id": decision, "choice": body.choice}, audit_reason=body.choice)
    return run_action(user, "escalation.decide", work, key=key, body=body.model_dump(),
                      path=f"/api/escalations/{escalation_id}/decide")


CHOICE_WORDS = {"send_back": "Try again", "exclude_file": "Leave this file out", "mark_unproven": "Mark it couldn't verify",
                "label_by_hand": "Sort these names yourself", "edit_text": "Edit the text",
                "edit_dashboard": "Fix the dashboard myself"}
# the reading-plan card (step 3) maps the columns and the "what is this file" card (step 1) gives the label; at step 7
# `label_by_hand` has no other card, so it stays on this one (04 §3.18)
ON_OTHER_CARDS = {"3": {"map_columns"}, "1": {"label_by_hand"}}
# words that depend on the step: at step 6 a send-back reads the refused files again at step 5 (engine.apply_decision)
STEP_WORDS = {("6", "send_back"): "Read these files again", ("6", "refreeze"): "Lock the numbers again",
              ("6", "report_bug"): "Report it as a fault"}


def escalation_cards(conn, job_id: str, user: WebUser) -> list[dict]:
    """The steps waiting for a person's decision (04 §3.18): what stopped, and the choices the card offers."""
    from pg.crypto.files import file_name

    rows = conn.execute(
        """SELECT e.id::text, s.step_no, s.sub_step, s.file_id::text, e.reason, e.choices, j.owner_id::text, s.id::text
           FROM escalations e JOIN job_steps s ON s.id = e.job_step_id JOIN jobs j ON j.id = s.job_id
           WHERE s.job_id = %s AND e.closed_at IS NULL ORDER BY s.step_no, s.file_id""", (job_id,)).fetchall()
    cards = []
    for eid, step_no, sub, file_id, reason, choices, owner, step_id in rows:
        offered = [c for c in choices if c not in ON_OTHER_CARDS.get(str(step_no), set())]
        cards.append({"id": eid, "step": f"{step_no}{sub or ''}", "fileName": file_name(conn, file_id) if file_id else None,
                      "reason": reason, "choices": [{"id": c, "label": STEP_WORDS.get((f"{step_no}{sub or ''}", c))
                                   or CHOICE_WORDS.get(c, c.replace("_", " "))} for c in offered],
                      "why": card_why(conn, step_id), "repeats": reason in REPEATING,
                      "canDecide": user.user_id == owner or "admin" in user.roles})
    return cards


# a card opened because the same failure came back, or a check with no second try failed: "Try again" alone repeats it
REPEATING = {"stop_failure", "stagnation"}


def card_why(conn, step_id: str) -> list[str]:
    """What stopped the step, in plain words: the notes of the latest try's failed checks that the step wrote for the
    person (`plain`: step 8's reason, pg.efm.step8.stop_reason). Other checks' notes are technical and stay off the
    card (05 §3.2). Before, the card said only "Step N stopped after its tries" (J-2026-844864, 2026-12-10)."""
    row = conn.execute("""SELECT checks FROM gate_results WHERE job_step_id = %s AND NOT passed
                          ORDER BY decided_at DESC LIMIT 1""", (step_id,)).fetchone()
    notes = [c.get("note") for c in (row[0] if row and isinstance(row[0], list) else [])
             if isinstance(c, dict) and c.get("plain") and not c.get("pass") and c.get("note")]
    return list(dict.fromkeys(notes))


class IntakeConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: dict
    twin_of: str | None = None


@router.post("/api/files/{file_id}/intake-confirm")
def intake_confirm_file(file_id: str, body: IntakeConfirmIn, user: WebUser = Depends(current_user),
                        key: str = Depends(idempotency_key)):
    """The job owner says what a file is, once a try of step 1 has failed (04 step 1, §3.18)."""
    def work(conn, ctx: Ctx) -> Done:
        checked = intake_confirm.check(conn, user.user_id, file_id, body.label, body.twin_of)   # row-level security
        ctx.job_id, ctx.client_id = checked["file"]["job_id"], checked["file"]["client_id"]
        with connect() as code:                         # code writes the step rows after the person's checks (02 §5.3)
            out = intake_confirm.apply(code, user.user_id, file_id, body.label, body.twin_of, "web")
        return Done({"file_id": file_id, "label": out["label"], "twin_of": out["twin_of"]},
                    audit_reason=out["label"]["kind"])
    return run_action(user, "intake.confirm", work, key=key, body=body.model_dump(),
                      path=f"/api/files/{file_id}/intake-confirm")


@router.post("/api/jobs/{job_id}/refreeze")
def freeze_redo(job_id: str, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    """`freeze.redo` (CLAUDE.md §9.2 item 39): lock the numbers again, only after a person's escalation decision at
    step 6; refused otherwise. Same code as the MCP commit (services.orchestrator.refreeze)."""
    def work(conn, ctx: Ctx) -> Done:
        if _uuid(job_id):
            row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s::uuid", (job_id,)).fetchone()
            ctx.job_id, ctx.client_id = job_id, row[0] if row else None
        out = refreeze.apply(conn, user.user_id, job_id, "web")
        return Done(out, audit_reason="refreeze")
    return run_action(user, "freeze.redo", work, key=key, body={}, path=f"/api/jobs/{job_id}/refreeze")


def _uuid(text: str) -> bool:
    import uuid
    try:
        uuid.UUID(text)
        return True
    except ValueError:
        return False
