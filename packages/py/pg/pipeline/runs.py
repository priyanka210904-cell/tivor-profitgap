"""A pipeline run's folder and its run.json.

    data/pipeline/<run id>/
        run.json        the client, the files, and each step's result (pg.pipeline.result.StepResult)
        files/          the original files, as uploaded or copied from a sample
        readings/       step 4 and 5: both readings of each file, the gate report, the tester's task and answer
        job/            steps 6 to 8: job.json, facts.json, files/, step6/, step7/, step8/ (pg.freeze, pg.labels, pg.efm)
        db.json         step 10: the database rows this run was recorded under (job, client, people)

A run is synthetic data only: it is created from a sample under development-and-testing/testdata/ or from files a developer uploads.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pg.core.env import setting
from pg.core.registry import ROOT

US_LOCALE = {"country": "US", "decimal": ".", "grouping": "3-3", "date_order": "MDY", "fy_start": "01-01"}
IN_LOCALE = {"country": "IN", "decimal": ".", "grouping": "2-2-3", "date_order": "DMY", "fy_start": "04-01"}

# A sample is a synthetic job under development-and-testing/testdata/: its source files, its job.json and facts.json, and the recorded
# answers that stand in for AI sessions and a person (replay/).
SAMPLES = {
    "us": ROOT / "development-and-testing" / "testdata" / "sample78",
    "mfg": ROOT / "development-and-testing" / "testdata" / "sample_mfg",
    "in": ROOT / "development-and-testing" / "testdata" / "sample_in",
}
FORMATS = {".csv": "csv", ".tsv": "tsv", ".txt": "txt", ".pdf": "pdf", ".xlsx": "xlsx", ".xlsm": "xlsm",
           ".docx": "docx"}


class RunError(ValueError):
    pass


@dataclass
class Run:
    id: str
    created_at: str
    label: str
    client: dict[str, Any]
    job: dict[str, Any]
    files: list[dict[str, Any]]
    sample: str | None = None
    status: str = "new"
    steps: list[dict[str, Any]] = field(default_factory=list)

    @property
    def dir(self) -> Path:
        return root() / self.id

    @property
    def readings_root(self) -> Path:
        return self.dir / "readings"

    @property
    def job_dir(self) -> Path:
        return self.dir / "job"

    @property
    def sample_dir(self) -> Path | None:
        return SAMPLES[self.sample] if self.sample else None

    def file_path(self, f: dict) -> Path:
        return self.dir / f["path"]

    def step(self, key: str) -> dict | None:
        return next((s for s in self.steps if s["key"] == key), None)


def root() -> Path:
    path = Path(setting("PIPELINE_DIR", "data/pipeline"))
    return path if path.is_absolute() else ROOT / path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def _client_from_job(job: dict) -> dict[str, Any]:
    locale = IN_LOCALE if job["country"] == "IN" else US_LOCALE
    return {"name": job["client_name"], "country": job["country"], "currency": job["currency"],
            "fy_start_month": job["fy_start_month"], "locale": dict(locale)}


def create(*, files: list[Path], client: dict[str, Any] | None = None, label: str | None = None,
           sample: str | None = None, job: dict[str, Any] | None = None) -> Run:
    """A new run with copies of `files`. `client` defaults to a synthetic US client."""
    if not files:
        raise RunError("a run needs at least one file")
    run_id = _new_id()
    if job is not None:  # a sample's job: its code gets the run's tag, since a job code is unique in the database
        job = {**job, "job_code": f"{job['job_code']}-{run_id[-6:].upper()}"}
    else:
        job = {"client_code": "C-PIPE", "client_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"tivor-pipeline/{run_id}")),
               "client_name": (client or {}).get("name", "Pipeline test client (synthetic)"),
               "country": (client or {}).get("country", "US"), "currency": (client or {}).get("currency", "USD"),
               "fy_start_month": (client or {}).get("fy_start_month", 1), "is_synthetic": True,
               "job_code": f"J-P{run_id[-6:].upper()}", "job_id": str(uuid.uuid4())}
    run = Run(id=run_id, created_at=_now(), label=label or f"{len(files)} file(s)", client=client or _client_from_job(job),
              job=job, files=[], sample=sample)
    (run.dir / "files").mkdir(parents=True)
    for n, src in enumerate(files, start=1):
        fmt = FORMATS.get(src.suffix.lower())
        if fmt is None:
            shutil.rmtree(run.dir)
            raise RunError(f"{src.name}: this file type is not read yet ({', '.join(sorted(FORMATS))})")
        dest = run.dir / "files" / src.name
        shutil.copyfile(src, dest)
        data = dest.read_bytes()
        run.files.append({"id": f"F{n}", "name": src.name, "format": fmt, "path": f"files/{src.name}",
                          "sha256": hashlib.sha256(data).hexdigest(), "size": str(len(data))})
    save(run)
    return run


def from_sample(name: str) -> Run:
    """A run on a sample's source files, with the sample's job, facts and recorded answers."""
    if name not in SAMPLES:
        raise RunError(f"unknown sample {name!r}; choose one of: {', '.join(SAMPLES)}")
    sample = SAMPLES[name]
    job = json.loads((sample / "job.json").read_text(encoding="utf-8"))
    files = sorted((sample / "source").iterdir())
    return create(files=files, client=_client_from_job(job), label=f"Sample: {job['client_name']}", sample=name,
                  job=job)


def save(run: Run) -> None:
    run.dir.mkdir(parents=True, exist_ok=True)
    tmp = run.dir / "run.json.tmp"
    tmp.write_text(json.dumps(asdict(run), indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(run.dir / "run.json")


def load(run_id: str) -> Run:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", run_id):
        raise RunError("not a run id")
    path = root() / run_id / "run.json"
    if not path.is_file():
        raise RunError(f"no run {run_id}")
    return Run(**json.loads(path.read_text(encoding="utf-8")))


def all_runs() -> list[Run]:
    if not root().is_dir():
        return []
    runs = []
    for p in sorted(root().iterdir(), reverse=True):
        if (p / "run.json").is_file():
            runs.append(load(p.name))
    return runs


def artifact(run: Run, rel: str) -> Path:
    """A file inside the run's folder (refuses anything outside it)."""
    path = (run.dir / rel).resolve()
    if run.dir.resolve() not in path.parents or not path.is_file():
        raise RunError("no such file in this run")
    return path
