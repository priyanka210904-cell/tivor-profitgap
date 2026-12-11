"""Console test of steps 4 and 5 on one file (a demo file or one uploaded from the computer).

Runs step 4 (two readers) and step 5 (gate: layers a, b, c and d, third method, diagnosis, tries) and returns
everything each step produced, so the console can show every step in order. A person's decisions are posted to
/decision; /gate checks every file of the job read so far, plus the checks across files. Layer (d) waits for the
tester: its task (page images, checklist, values to check) is returned, and the tester's submission is posted back
to /tester (a person in the console until Dev 4's AI tester is connected). Recipes: the saved pair that matches
the file, or both pasted in the console. Pasted recipes are checked and used for that run only; they are not saved (saving recipes is step 3).
"""

from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from pg.core.errors import TivorError, not_found
from pg.recipes import RecipeError, templates, validate
from services.api import mock
from services.api.demo.jobs import _job
from pg.checks import extraction_gate as gate_step
from pg.checks.extraction_gate import check_file, decide, submit_tester, tester_task
from pg.parsers.reading import read_file, readings_dir

router = APIRouter(tags=["demo console (mock): steps 4 and 5 on one file"])


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    by: str
    note: str = ""
    diff_id: str | None = None
    choice: str | None = None
    file_choice: str | None = None


class TestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe_a: dict | None = None
    recipe_b: dict | None = None


@router.get("/api/demo/recipes")
def list_recipes() -> dict:
    return {"items": [{"name": name, "recipe_a": a, "recipe_b": b} for name, (a, b) in templates().items()]}


@router.post("/api/demo/jobs/{job_id}/files/{file_id}/test")
def test_one_file(job_id: str, file_id: str, body: TestIn) -> dict:
    context = mock.job_context(_job(job_id))
    f = _file(context, file_id)
    if (body.recipe_a is None) != (body.recipe_b is None):
        raise TivorError("invalid", "RECIPE", "Paste both recipe A and recipe B, or neither.",
                         "Reader B needs its own recipe.")
    try:
        pasted = [validate(r) for r in (body.recipe_a, body.recipe_b) if r is not None]
    except RecipeError as e:
        raise TivorError("invalid", "RECIPE", f"Recipe not accepted: {e}", "Fix the recipe and run again.")
    try:
        reading = read_file(context, f, *pasted)
    except (ValueError, RuntimeError) as e:
        raise TivorError("invalid", "READ", f"The readers could not use this recipe: {e}", "Check the recipe.")
    return {"file": {**{k: v for k, v in f.items() if k != "path"}, "size_bytes": Path(f["path"]).stat().st_size,
                     "sha256": reading["extraction_a"]["file_sha256"]},
            "recipes": _recipes(pasted, reading), **reading, "gate": (gate := check_file(context, f)),
            "tester_task": tester_task(context, f) if gate["layers"]["d"]["result"] != "not_run" else None}


@router.post("/api/demo/jobs/{job_id}/files/{file_id}/tester")
def tester_submission(job_id: str, file_id: str, submission: dict) -> dict:
    context = mock.job_context(_job(job_id))
    f = _file(context, file_id)
    if tester_task(context, f) is None:
        raise TivorError("invalid", "TESTER", "There is no tester task for this file.", "Run steps 4 and 5 first.")
    try:
        return {"gate": submit_tester(context, f, submission)}
    except (TypeError, AttributeError, KeyError, ValueError) as e:
        raise TivorError("invalid", "TESTER", f"The tester's submission is not in the expected shape: {e}",
                         "Start from the template shown in the console.")


@router.post("/api/demo/jobs/{job_id}/files/{file_id}/decision")
def person_decision(job_id: str, file_id: str, body: DecisionIn) -> dict:
    """A person decides what the page shows at a difference, or what happens to an escalated file."""
    context = mock.job_context(_job(job_id))
    f = _file(context, file_id)
    if not (readings_dir(job_id, file_id) / "extraction_a.json").exists():
        raise TivorError("invalid", "DECISION", "This file has not been read yet.", "Run steps 4 and 5 first.")
    if not body.by.strip():
        raise TivorError("invalid", "DECISION", "A decision needs the person's name.", "Fill in who decides.")
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        return {"gate": decide(context, f, payload)}
    except (KeyError, ValueError) as e:
        raise TivorError("invalid", "DECISION", f"Decision not accepted: {e}", "Check the choice and try again.")


@router.post("/api/demo/jobs/{job_id}/gate")
def job_gate(job_id: str) -> dict:
    """Step 5 for every file of the job that has been read, plus the checks across files."""
    context = mock.job_context(_job(job_id))
    read = [f for f in context["files"] if (readings_dir(job_id, f["id"]) / "extraction_a.json").exists()]
    job = {**context, "files": read}
    status = gate_step.run(job)
    report = job["reports"][5]
    return {"status": status, "files": [{"file_id": r["file_id"], "name": r["name"], "result": r["result"],
                                         "layers": {k: (v["result"] if isinstance(v, dict) else v) for k, v in r["layers"].items()},
                                         "confidence": r["confidence"], "tries": {k: v for k, v in r["tries"].items() if k != "history"}}
                                        for r in report["files"]],
            "job_checks": report["job_checks"], "not_read": [f["name"] for f in context["files"] if f not in read]}


def _file(context: dict, file_id: str) -> dict:
    f = next((x for x in context["files"] if x["id"] == file_id), None)
    if f is None:
        raise not_found("file")
    return f


def _recipes(pasted: list[dict], reading: dict) -> dict:
    """Which recipes the readers used: pasted, the saved pair that matched the file, or none."""
    if pasted:
        return {"source": "pasted", "recipe_a": pasted[0], "recipe_b": pasted[1]}
    used = reading["extraction_a"]["reader"]["recipe"]
    for name, (a, b) in templates().items():
        if used == f"{a['recipe_id']}@{a['version']}":
            return {"source": f"saved pair '{name}' (matched the file's header)", "recipe_a": a, "recipe_b": b}
    reason = "no saved pair matches this file's header" if reading["inventory_a"] else "no reader for this format yet"
    return {"source": f"none: {reason}", "recipe_a": None, "recipe_b": None}
