"""Questions on the web (02 §19): the web twins of tools #42 and #43 (`pg_questions`, `pg_answer_prepare` ->
`pg_answer`), running the same code (`pg.db.questions`), so web and chat give the same answers (U7).

    GET  /api/jobs/{job_id}/questions        questions.list
    POST /api/jobs/{job_id}/answers          questions.answer
    POST /api/jobs/{job_id}/questions/finish questions.finish

The bodies follow 02 §19: each question's options first, in neutral order, each with its effect worked out by code
(or null with the reason), then the recommendation block (item 107; only one code confirmed is ever stored as shown),
each proof item with what it shows, where it is, and the link that opens the original (`open`, 02 §13 "Proof links").
A choice that differs from the recommendation needs a reason. Row-level security keeps another client's job out of
reach.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from pg.db import questions as Q
from services.orchestrator import intake_confirm
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action

router = APIRouter(tags=["questions"], dependencies=[Depends(require_csrf)])

NO_FIGURE_YET = "No figure yet: the figures are worked out at the next step, from the answers given here."
NOT_A_NUMBER = "This choice changes no figure."


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: str = Field(min_length=1, max_length=64)
    choice: str = Field(min_length=1, max_length=20)
    note: str | None = Field(default=None, max_length=500)
    reason: str | None = Field(default=None, max_length=500,
                               description="Needed when the choice differs from our recommendation.")
    account_class: str | None = Field(default=None, max_length=60,
                                      description="Step 7's account-class questions: the class picked from the list.")


class AnswersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[AnswerIn] = Field(default_factory=list, max_length=100)
    finish: bool = False


def _where(ref: dict, names: dict[str, str]) -> str:
    """Where a proof figure is, in plain words: the file's name, then page and line or sheet and cell."""
    parts = [names.get(str(ref.get("file_id")), str(ref.get("file_id", "")))]
    for key, word in (("sheet", "sheet"), ("page", "page"), ("cell", "cell"), ("line", "line"), ("row", "row")):
        if ref.get(key) not in (None, ""):
            parts.append(f"{word} {ref[key]}")
    return " · ".join(p for p in parts if p)


def _file_names(conn, client_id: str, job_id: str, refs: list[dict]) -> dict[str, str]:
    """File ids to the names people know: the uploaded file's name, else the locked file's document name."""
    from pg.compute.inputs import latest_fact_store
    from pg.efm.verify import job_dir_of
    from pg.freeze.store import load_manifest
    ids = {str(r.get("file_id")) for r in refs if r.get("file_id")}
    names: dict[str, str] = {}
    for fid in ids:
        row = conn.execute("SELECT original_name_enc FROM files WHERE id = %s::uuid AND job_id = %s",
                           (fid, job_id)).fetchone() if Q.is_uuid(fid) else None
        if row is not None:
            names[fid] = Q.open_column(conn, client_id, row[0], table="files", column="original_name_enc", row_id=fid)
    missing = ids - set(names)
    if missing:
        try:
            manifest = load_manifest(latest_fact_store(job_dir_of(conn, job_id)))
        except (FileNotFoundError, ValueError):   # no locked files yet: the id is shown as it is
            manifest = {"files": []}
        names.update({f["file_id"]: f["doc"] for f in manifest["files"] if f["file_id"] in missing})
    return names


def _view(conn, client_id: str, job_id: str) -> dict[str, Any]:
    from services.orchestrator import issue_judge
    # step 11's judgement issues are decided on this page too (issues.judge; same code as tool #46)
    questions = Q.rows(conn, client_id, job_id) + issue_judge.cards(conn, client_id, job_id)
    refs = [p["ref"] if isinstance(p["ref"], dict) else json.loads(p["ref"]) for q in questions if q["recommendation"]
            for p in q["recommendation"]["proof"] if p["kind"] == "file_locator"]
    names = _file_names(conn, client_id, job_id, refs)
    from pg.labels.decide import choices
    # step 7's open label questions may take any category of their direction ("choose another category")
    pick = choices(conn, job_id) if any(q["step"] == 7 and q["kind"] == "label" for q in questions) else {}
    out = []
    for q in questions:
        rec = q["recommendation"]
        out.append({
            **({"categories": pick[q["q_id"]]} if q["q_id"] in pick else {}),
            # step 7's account-class questions: the account it is about and the classes to pick from (option B)
            **({"classes": q["classes"], "account": q["account"]} if "classes" in q else {}),
            **({"issueId": q["issue_id"]} if "issue_id" in q else {}),
            "id": q["q_id"], "kind": q["kind"], "step": q["step"], "status": q["status"], "answer": q["answer"],
            "text": q["text"],
            "options": [{"key": o["option_key"], "label": o["label"], **({"needs": o["needs"]} if "needs" in o else {}),
                         "effect": {"display": None, "figure_id": o["effect_ref"]} if o["effect_ref"] else None,
                         "effect_note": None if o["effect_ref"] else
                         (NO_FIGURE_YET if o["effect_none_reason"] == "no_figure_yet" else NOT_A_NUMBER)}
                        for o in q["options"]],
            "recommendation": None if rec is None else {
                "id": rec["id"], "option": rec["option_key"], "strength": rec["strength"], "why": rec["why"],
                "proof": [_proof(rec["id"], p, names) for p in rec["proof"]],
                "counter_evidence": rec["counter_evidence"], "would_change_our_mind": rec["would_change_if"],
                "confirmed_by_code": all(p["confirmed"] for p in rec["proof"])},
        })
    return {"questions": out}


def _proof(rec_id: str, p: dict, names: dict[str, str]) -> dict[str, Any]:
    ref = p["ref"] if isinstance(p["ref"], dict) else json.loads(p["ref"]) if p["kind"] == "file_locator" else p["ref"]
    source = _where(ref, names) if p["kind"] == "file_locator" else f"figure {ref}"
    return {"kind": p["kind"], "display": p["printed_value"], "source": source,
            "open": f"/api/recommendations/{rec_id}/evidence/{p['ordinal']}/open"}


@router.get("/api/jobs/{job_id}/questions")
def questions_list(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        client_id, _, _ = Q.job_row(conn, job_id)
        ctx.client_id, ctx.job_id = client_id, job_id
        from services.api.routes.escalations import escalation_cards
        return Done({**_view(conn, client_id, job_id), "intakeCards": intake_confirm.cards(conn, job_id, user.user_id),
                     "escalationCards": escalation_cards(conn, job_id, user)})
    return run_action(user, "questions.list", work)


@router.post("/api/jobs/{job_id}/answers")
def questions_answer(job_id: str, body: AnswersIn, user: WebUser = Depends(current_user),
                     key: str = Depends(idempotency_key)):
    answers = [{"q_id": a.question_id, "choice": a.choice, "note": a.note, "reason": a.reason,
                **({"account_class": a.account_class} if a.account_class is not None else {})} for a in body.answers]

    def work(conn, ctx: Ctx) -> Done:
        client_id, _, _ = Q.job_row(conn, job_id)
        ctx.client_id, ctx.job_id = client_id, job_id
        out = Q.answer_apply(conn, user, job_id, answers, body.finish, "web")
        # the step that asked runs again on the engine's next look (pg_notify job_changed), with these answers
        return Done({"saved": len(out["saved"]), "recompute": "queued"}, audit_reason=f"{len(out['saved'])} answers")
    return run_action(user, "questions.answer", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/answers")


class JudgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choice: str
    reason: str = ""


@router.post("/api/jobs/{job_id}/issues/{issue_id}/judge")
def issue_judge_web(job_id: str, issue_id: str, body: JudgeIn, user: WebUser = Depends(current_user),
                    key: str = Depends(idempotency_key)):
    """`issues.judge`: the web twin of tool #46 (pg_issue_judge_prepare -> pg_issue_judge); same code
    (services.orchestrator.issue_judge). Only the job owner decides, as in chat."""
    from pg.core.errors import TivorError
    from services.orchestrator import issue_judge

    def work(conn, ctx: Ctx) -> Done:
        client_id, owner_id, _ = Q.job_row(conn, job_id)
        ctx.client_id, ctx.job_id = client_id, job_id
        if user.user_id != owner_id:
            raise TivorError("refused", "REFUSED_ROLE", "Only the person running the job can decide this.",
                             "Ask the job owner.")
        out = issue_judge.apply(conn, user.user_id, job_id, client_id, issue_id, body.choice, body.reason,
                                via="web", channel="web", audit=False)
        return Done(out, audit_reason=body.choice)
    return run_action(user, "issues.judge", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/issues/{issue_id}/judge")


@router.post("/api/jobs/{job_id}/questions/finish")
def questions_finish(job_id: str, user: WebUser = Depends(current_user), key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        client_id, _, _ = Q.job_row(conn, job_id)
        ctx.client_id, ctx.job_id = client_id, job_id
        out = Q.finish(conn, user, job_id)
        return Done(out, audit_reason=f"{out['finished']} answered questions finished")
    return run_action(user, "questions.finish", work, key=key, body={}, path=f"/api/jobs/{job_id}/questions/finish")
