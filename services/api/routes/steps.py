"""Steps 2 and 3 on the web (02 §19.5, §19.6; registry/actions.yaml; 05 §6.4.4):

    scope.get       GET  /api/jobs/{job_id}/scope            what we'll look at (job#scope)
    scope.confirm   POST /api/jobs/{job_id}/scope            "Yes, look at these" (job#scope-confirm)
    recipe.get      GET  /api/files/{file_id}/recipe         how we'll read this kind of file (questions#recipe)
    recipe.confirm  POST /api/recipes/{recipe_id}/confirm    "Looks right" (questions#recipe-confirm)
    recipe.map      POST /api/files/{file_id}/column-map     map the columns by hand (questions#column-map)

The logic is the same code the chat tools run (services/orchestrator/scope_step.py and recipe_step.py: one copy, so
web and chat refuse and decide the same way). Writes need the CSRF token and an Idempotency-Key; only the job owner
confirms; every call is audited through `run_action` (refusals too). Words on the page say "reading plan" or "how
we'll read this kind of file", never the technical word (05 §3.2).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from pg.core.errors import TivorError
from pg.scope import MAX_ADDED
from services.api.auth import require_csrf
from services.api.deps import WebUser, current_user
from services.api.idempotency import Ctx, Done, idempotency_key, run_action
from services.api.routes.jobs import load_job
from services.orchestrator import recipe_step, scope_step
from services.orchestrator.areas import AREAS

router = APIRouter(tags=["steps"], dependencies=[Depends(require_csrf)])   # CSRF on every write (GETs pass)


# ---- scope -------------------------------------------------------------------------------------------------------

def _area(area_id: str) -> dict:
    return {"id": area_id, "name": scope_step.NAMES[area_id]}


def scope_web(conn, user: WebUser, job_id: str) -> dict:
    """The web view of step 2 (also the `scope` block of jobs.get)."""
    v = scope_step.scope_view(conn, user, job_id)
    weak = set(v["weak_unticked"])
    ready = v["status"] == "waiting_person" and bool(v["proposed"]) and bool(v["blind_list"])
    listed = set(v["agreed"]) | {d["area_id"] for d in v["differences"]}
    message = ("We'll look at these areas." if v["status"] == "passed" else
               "Check the list, then press the button." if ready else
               "Two separate readings of the problem are still being done.")
    return {"jobId": job_id, "status": v["status"], "ready": ready, "confirmed": v["status"] == "passed",
            "canConfirm": ready and v["owner_id"] == user.user_id, "problemSentence": v["problem_sentence"],
            "agreed": [_area(a) | {"ticked": a not in weak} for a in v["agreed"]],
            "differences": [_area(d["area_id"]) | {"proposedBy": d["proposed_by"], "reason": d["reason"]}
                            for d in v["differences"]],
            "others": [_area(a[0]) for a in AREAS if a[0] not in listed],
            "maxAdd": str(MAX_ADDED),
            "confirmedAreas": [_area(a) for a in v["confirmed"]], "message": message}


@router.get("/api/jobs/{job_id}/scope")
def scope_get(job_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        load_job(conn, job_id, ctx)
        return Done(scope_web(conn, user, job_id))

    return run_action(user, "scope.get", work)


class ScopeConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choices: dict[str, Literal["include", "leave_out"]] = Field(default_factory=dict)
    add: list[str] = Field(default_factory=list, max_length=3)


@router.post("/api/jobs/{job_id}/scope")
def scope_confirm(job_id: str, body: ScopeConfirm, user: WebUser = Depends(current_user),
                  key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        load_job(conn, job_id, ctx)
        out = scope_step.confirm_apply(conn, user, {"job_id": job_id, **body.model_dump()}, "web")
        return Done({"scope": {"areas": out["areas"], "names": [scope_step.NAMES[a] for a in out["areas"]],
                               "confirmed": True, "message": "Saved. We'll look at these areas."}},
                    audit_reason=",".join(out["areas"]))

    return run_action(user, "scope.confirm", work, key=key, body=body.model_dump(),
                      path=f"/api/jobs/{job_id}/scope")


# ---- reading plan (recipe) ---------------------------------------------------------------------------------------

def _map_fields(recipe: dict) -> list[str]:
    """The fields the hand-map form offers: every field of the plan's doc type (04 §6.3) and the plan's own columns
    (batch 5: only the failed plan's columns were offered, so a field it missed could not be mapped)."""
    from pg.recipes.grammar import COMMON_FIELDS, DOC_TYPE_FIELDS
    own = set((recipe.get("columns") or {}).keys())
    return sorted(own | DOC_TYPE_FIELDS.get(recipe.get("doc_type"), set()) | (COMMON_FIELDS if own else set()))


def _preview(p: dict | None) -> dict | None:
    """What the plan reads, for the person who confirms it (reading.preview_of), in the web's names."""
    if not p:
        return None
    return {"fields": p["fields"], "rows": p["records"], "recordCount": p["record_count"],
            "rowsSkipped": p["rows_skipped"], "balances": p["balances"],
            "totals": [{"label": t["label"], "amounts": t["amounts"], "addsUp": t["adds_up"]} for t in p["totals"]]}


def recipe_web(conn, user: WebUser, file_id: str, ctx: Ctx | None = None) -> dict:
    v = recipe_step.recipe_view(conn, user, file_id)
    if ctx is not None:
        load_job(conn, v["job_id"], ctx)
    tie = v["tie_out"]
    checklist = v["tester_checklist"] or {}
    waiting = v["step_status"] == "waiting_person" and v["recipe_status"] == "tested"
    is_owner = v["owner_id"] == user.user_id
    return {"fileId": file_id, "jobId": v["job_id"], "status": v["step_status"], "waitingFor": v["waiting_for"],
            "readingPlanId": v["recipe_id"], "planStatus": v["recipe_status"],
            "addsUp": None if tie is None else tie["passed"],
            "addsUpChecks": [{"id": c["check_id"], "passed": bool(c.get("pass")), "note": c.get("note") or ""}
                             for c in (tie or {}).get("checks", [])],
            "pageCheck": [{"item": k, "ok": x["verdict"] != "problem", "note": x.get("note") or ""}
                          for k, x in checklist.items()],
            "columns": _map_fields(v["recipe"] or {}),
            "preview": _preview((tie or {}).get("preview")),
            "twin": (tie or {}).get("twin"),
            "canConfirm": waiting and is_owner, "canMapColumns": v["can_map_columns"] and is_owner,
            "message": ("We corrected how we read this file: both readings now agree and every check passes. Check "
                        "it, then confirm it once." if waiting and v.get("corrected") else
                        "Check how we'll read this kind of file, then confirm it once." if waiting else
                        "We couldn't read this file after three tries. Tell us which column holds what."
                        if v["can_map_columns"] else
                        "We're still working out how to read this kind of file." if v["step_status"] != "passed"
                        else "We know how to read this kind of file.")}


def _name_job(conn, ctx: Ctx, job: tuple[str, str] | None) -> None:
    if job is not None:
        ctx.job_id, ctx.client_id = job


@router.get("/api/files/{file_id}/recipe")
def recipe_get(file_id: str, user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        return Done(recipe_web(conn, user, file_id, ctx))

    return run_action(user, "recipe.get", work)


class RecipeConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/api/recipes/{recipe_id}/confirm")
def recipe_confirm(recipe_id: str, body: RecipeConfirm, user: WebUser = Depends(current_user),
                   key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        try:
            info = recipe_step.confirm_check(conn, user, {"recipe_id": recipe_id})
        except TivorError:
            _name_job(conn, ctx, recipe_step.recipe_job(conn, recipe_id=recipe_id))    # the refusal's audit row
            raise
        load_job(conn, info["job_id"], ctx)
        recipe_step.confirm_apply(conn, user, {"recipe_id": recipe_id}, "web")
        return Done({"readingPlan": {"id": recipe_id, "confirmed": True,
                                     "message": "Saved. We'll read files like this one the same way."}})

    return run_action(user, "recipe.confirm", work, key=key, body=body.model_dump(),
                      path=f"/api/recipes/{recipe_id}/confirm")


class ColumnMap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column_map: dict[str, str] = Field(min_length=1)


@router.post("/api/files/{file_id}/column-map")
def recipe_map(file_id: str, body: ColumnMap, user: WebUser = Depends(current_user),
               key: str = Depends(idempotency_key)):
    def work(conn, ctx: Ctx) -> Done:
        try:
            info = recipe_step.map_check(conn, user, {"file_id": file_id, "column_map": body.column_map})
        except TivorError:
            _name_job(conn, ctx, recipe_step.recipe_job(conn, file_id=file_id))          # the refusal's audit row
            raise
        load_job(conn, info["job_id"], ctx)
        out = recipe_step.map_apply(conn, user, {"file_id": file_id, "column_map": body.column_map}, "web")
        return Done({"readingPlan": {"id": out["recipe_id"], "confirmed": False,
                                     "message": "Saved. We'll read the file again with your columns and check it "
                                                "the same way."}})

    return run_action(user, "recipe.map", work, key=key, body=body.model_dump(),
                      path=f"/api/files/{file_id}/column-map")
