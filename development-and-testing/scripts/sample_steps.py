"""Run steps 6, 7 and 8 on the synthetic sample (`python app.py sample`).

    python app.py sample              regenerate the sample, then run steps 6 -> 7 -> 8 on a fresh job folder
    python app.py sample --no-answers leave the label queue unanswered (step 7 waits for a person)
    python app.py sample --sample mfg run the second US sample (development-and-testing/testdata/sample_mfg); `in` runs the Indian one

Everything is written to data/jobs/<job code>/ (git-ignored). The AI sessions and the person are played by the
recorded submissions in development-and-testing/testdata/sample78/replay/ (no MCP server exists yet).
"""

from __future__ import annotations

import json
import runpy
import shutil
import sys
from pathlib import Path
from typing import Any

from pg.core.registry import ROOT, as_int, settings
from pg.freeze.step6 import run_step6
from pg.labels.memory import LabelMemory, dev_keys, seed
from pg.labels.names import normalise
from pg.labels.registry import load_labels
from pg.labels.step7 import run_step7_with_retries
from pg.labels.tasks import ReplayProvider

SAMPLE = ROOT / "development-and-testing" / "testdata" / "sample78"
SAMPLES = {"us": SAMPLE, "mfg": ROOT / "development-and-testing" / "testdata" / "sample_mfg", "in": ROOT / "development-and-testing" / "testdata" / "sample_in"}
DATA = ROOT / "data"


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(regenerate: bool = True, data_dir: Path = DATA, sample: Path = SAMPLE) -> tuple[Path, dict]:
    """`sample`: the sample folder (default the US sample; `development-and-testing/testdata/sample_in` is the Indian one)."""
    if regenerate:
        runpy.run_path(str(sample / "generate.py"), run_name="__main__")
    job = _read(sample / "job.json")
    job_dir = data_dir / "jobs" / job["job_code"]
    if job_dir.exists():
        shutil.rmtree(job_dir)
    (job_dir / "files").mkdir(parents=True)
    shutil.copyfile(sample / "job.json", job_dir / "job.json")
    shutil.copyfile(sample / "facts.json", job_dir / "facts.json")
    for src in (sample / "source").iterdir():
        shutil.copyfile(src, job_dir / "files" / src.name)
    return job_dir, job


def memory_for(job: dict, data_dir: Path = DATA, sample: Path = SAMPLE) -> LabelMemory:
    """The client's label memory, seeded with what the sample's earlier job confirmed."""
    client_key, platform_key = dev_keys(data_dir / "dev_keys.json", job["client_id"], is_synthetic=job["is_synthetic"])
    # Fresh stores for the sample, so re-runs do not accumulate learning from earlier sample runs.
    mem_dir = data_dir / "label_memory"
    if mem_dir.exists():
        shutil.rmtree(mem_dir)
    mem = LabelMemory(mem_dir / "clients" / f"{job['client_code']}.json", mem_dir / "platform.json", job["client_id"],
                      client_key, platform_key, as_int(settings()["labels"]["memory_min_clients"]))
    reg = load_labels()
    seed(mem, sample / "label_memory_seed.json", lambda n: normalise(n, reg))
    mem.save()
    return mem


def step6(job_dir: Path, job: dict, sample: Path = SAMPLE) -> dict:
    extractions = [_read(p) for p in sorted((sample / "proved").glob("*.extraction.json"))]
    originals = {e["file_id"]: job_dir / "files" / e["doc"] for e in extractions}
    return run_step6(job_dir, job=job, extractions=extractions, trust={e["file_id"]: "single" for e in extractions},
                     originals=originals)


def step7(job_dir: Path, job: dict, answers: bool = True, timeout_elapsed: bool | None = None,
          data_dir: Path = DATA, provider=None, answer_rows: list[dict] | None = None, sample: Path = SAMPLE) -> dict:
    replay = sample / "replay"
    if answer_rows is None:
        answer_rows = _read(replay / "label_answers.json")["answers"] if answers else []
        by = _read(replay / "label_answers.json")["decided_by"]
        for a in answer_rows:
            a["by"] = by
    return run_step7_with_retries(job_dir, job=job, facts=_read(job_dir / "facts.json"), memory=memory_for(job, data_dir, sample),
                                  provider=provider or ReplayProvider(replay), answers=answer_rows,
                                  timeout_elapsed=answers if timeout_elapsed is None else timeout_elapsed)


def report(name: str, result: dict) -> None:
    print(f"\n{name}: {result['status'].upper()}")
    for check, ok in result.get("checks", {}).items():
        print(f"  {'ok ' if ok else 'NO '} {check}")
    for p in result.get("problems", []):
        if p not in result.get("checks", {}):
            print(f"  problem: {p}")


def main(argv: list[str]) -> int:
    answers = "--no-answers" not in argv
    name = argv[argv.index("--sample") + 1] if "--sample" in argv and argv.index("--sample") + 1 < len(argv) else "us"
    if name not in SAMPLES:
        print(f"unknown sample {name!r}; choose one of: {', '.join(SAMPLES)}")
        return 2
    sample = SAMPLES[name]
    job_dir, job = prepare(sample=sample)
    r6 = step6(job_dir, job, sample=sample)
    report("Step 6 (lock the data)", r6)
    if r6["status"] != "passed":
        return 1
    r7 = step7(job_dir, job, answers=answers, sample=sample)
    report("Step 7 (label transactions)", r7)
    if r7["status"] != "passed":
        return 1
    try:
        from pg.efm.step8 import run_step8
    except ImportError:
        print("\nStep 8: not wired yet")
        return 0
    r8 = run_step8(job_dir, replay_dir=sample / "replay")
    report("Step 8 (compute twice)", r8)
    print(f"\nOutputs: {job_dir}")
    return 0 if r8["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
