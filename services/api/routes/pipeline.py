"""The console's Pipeline page: run a job from step 4 to Prepare on synthetic files and see every step's data.

    GET  /api/pipeline/samples                     the samples a run can start from
    GET  /api/pipeline/runs                        every run, newest first
    POST /api/pipeline/runs                        a new run: {"sample": "us"} (JSON) or files (multipart "files")
    GET  /api/pipeline/runs/{run_id}               the run: its files and each step's result (poll while running)
    POST /api/pipeline/runs/{run_id}/run           run again from a step: {"from_step": "labels"} (default: first not passed)
    POST /api/pipeline/runs/{run_id}/review        act as the reviewer at step 10, then run step 10 again
    GET  /api/pipeline/runs/{run_id}/file?path=…   one file the run wrote (JSON or text), to look at in full

Runs execute in the background; the page polls the run. Code: pg.pipeline. Synthetic data only.
"""

from __future__ import annotations

import json
import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict

from pg.core.errors import TivorError
from pg.pipeline import runner, runs
from pg.pipeline.steps import STEPS

router = APIRouter(prefix="/api/pipeline", tags=["pipeline (steps 4 to Prepare)"])
_busy: set[str] = set()
_lock = threading.Lock()
MAX_FILE_BYTES = 50 * 1024 * 1024


class RerunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_step: str | None = None


def _not_found(err: Exception) -> TivorError:
    return TivorError("not_found", "NOT_FOUND", str(err), "Pick a run from the list.")


def _load(run_id: str) -> runs.Run:
    try:
        return runs.load(run_id)
    except runs.RunError as e:
        raise _not_found(e)


def _view(run: runs.Run) -> dict:
    body = {k: v for k, v in run.__dict__.items()}
    body["running"] = run.id in _busy
    body["step_list"] = [{"key": k, "number": n, "name": name} for k, n, name in STEPS]
    return body


def _start(run_id: str, job) -> None:
    with _lock:
        if run_id in _busy:
            raise TivorError("changed", "BUSY", "This run is already running.", "Wait for it to finish.")
        _busy.add(run_id)

    def work():
        try:
            job()
        finally:
            _busy.discard(run_id)
    threading.Thread(target=work, daemon=True, name=f"pipeline-{run_id}").start()


@router.get("/samples")
def samples() -> dict:
    items = []
    for name, folder in runs.SAMPLES.items():
        job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        items.append({"name": name, "client": job["client_name"], "country": job["country"],
                      "files": sorted(p.name for p in (folder / "source").iterdir())})
    return {"items": items}


@router.get("/runs")
def list_runs() -> dict:
    return {"items": [{"id": r.id, "label": r.label, "status": r.status, "created_at": r.created_at,
                       "running": r.id in _busy,
                       "steps": [{"key": s["key"], "number": s["number"], "status": s["status"]} for s in r.steps]}
                      for r in runs.all_runs()]}


@router.post("/runs", status_code=201)
async def create_run(request: Request, files: list[UploadFile] | None = File(None)) -> dict:
    try:
        if files:
            folder = Path(tempfile.mkdtemp(prefix="pipeline-upload-"))
            paths = []
            for up in files:
                data = await up.read()
                if len(data) > MAX_FILE_BYTES:
                    raise TivorError("invalid", "TOO_LARGE", f"{up.filename} is larger than 50 MB.", "Send a smaller file.")
                path = folder / Path(up.filename or "file").name
                path.write_bytes(data)
                paths.append(path)
            run = runs.create(files=paths)
        else:
            body = await request.json()
            run = runs.from_sample(str(body.get("sample", "us")))
    except runs.RunError as e:
        raise TivorError("invalid", "RUN", str(e), "Pick a sample or upload CSV, Excel, Word or PDF files.")
    _start(run.id, lambda: runner.run_all(run.id))
    return _view(runs.load(run.id)) | {"running": True}


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    return _view(_load(run_id))


@router.post("/runs/{run_id}/run")
def rerun(run_id: str, body: RerunIn) -> dict:
    run = _load(run_id)
    if body.from_step is not None and body.from_step not in [k for k, _, _ in STEPS]:
        raise TivorError("invalid", "STEP", f"No step {body.from_step!r}.", "Pick a step from the list.")
    _start(run.id, lambda: runner.run_from(run.id, body.from_step))
    return _view(run) | {"running": True}


@router.post("/runs/{run_id}/review")
def review(run_id: str) -> dict:
    run = _load(run_id)
    if not (run.dir / "db.json").exists():
        raise TivorError("invalid", "NOT_READY", "Step 10 has not recorded this run's job yet.",
                         "Run the steps up to step 10 first.")
    _start(run.id, lambda: runner.review(run.id))
    return _view(run) | {"running": True}


@router.get("/runs/{run_id}/file", response_class=PlainTextResponse)
def run_file(run_id: str, path: str) -> PlainTextResponse:
    run = _load(run_id)
    try:
        target = runs.artifact(run, path)
    except runs.RunError as e:
        raise _not_found(e)
    if target.suffix.lower() not in (".json", ".csv", ".txt", ".tsv", ".md"):
        raise TivorError("invalid", "NOT_TEXT", "Only text files can be shown here.", "Open the run folder instead.")
    return PlainTextResponse(target.read_text(encoding="utf-8", errors="replace"),
                             media_type="application/json" if target.suffix == ".json" else "text/plain")
