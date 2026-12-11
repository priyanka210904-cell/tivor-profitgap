"""Run a pipeline run's steps in order, saving each step's result as it finishes.

    runner.run_all(run_id)            every step from the first that has not passed; stops at the first that does not
    runner.run_from(run_id, "labels") that step and the ones after it again (earlier results are kept)
    runner.review(run_id)             act as the reviewer at step 10, then run step 10 again
    runner.decide(run_id, name, choice)  a person's decision on an escalated file at step 5, then step 5 on again

    python -m pg.pipeline sample us      a new run on the US sample, all steps, printed step by step
    python -m pg.pipeline files a.csv b.pdf
    python -m pg.pipeline list
    python -m pg.pipeline review <run id> [--accept-gaps]
    python -m pg.pipeline decide <run id> <file name> send_back|exclude_file|mark_unproven
"""

from __future__ import annotations

import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from pg.pipeline import runs
from pg.pipeline.result import ERROR, NOT_RUN, PASSED, StepResult
from pg.pipeline.steps import KEYS, STEPS, module


def _start_index(run: runs.Run, key: str | None) -> int:
    if key is not None:
        if key not in KEYS:
            raise runs.RunError(f"no step {key!r}; steps: {', '.join(KEYS)}")
        return KEYS.index(key)
    done = {s["key"] for s in run.steps if s["status"] == PASSED}
    return next((i for i, k in enumerate(KEYS) if k not in done), len(KEYS))


def run_from(run_id: str, key: str | None = None, on_step=None) -> runs.Run:
    """Run the steps from `key` (default: the first not passed) to the end, or to the first that does not pass."""
    run = runs.load(run_id)
    start = _start_index(run, key)
    later = set(KEYS[start:])
    run.steps = [s for s in run.steps if s["key"] not in later]       # results after the restart point are replaced
    run.status = "running"
    runs.save(run)
    for key, number, name in STEPS[start:]:
        began = time.monotonic()
        started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            result = module(key).run(run)
        except Exception as exc:   # a crash (or a missing library) is shown on the step, with its trace
            result = StepResult(key, number, name, status=ERROR,
                                summary=f"The step crashed: {type(exc).__name__}: {exc}",
                                problems=[traceback.format_exc(limit=8)])
        result.started_at, result.seconds = started_at, f"{time.monotonic() - began:.1f}"
        run.steps.append(result.to_dict())
        runs.save(run)
        if on_step:
            on_step(result)
        if result.status != PASSED:
            break
    run.status = "passed" if len(run.steps) == len(STEPS) and all(s["status"] == PASSED for s in run.steps) \
        else run.steps[-1]["status"] if run.steps else NOT_RUN
    runs.save(run)
    return run


def run_all(run_id: str, on_step=None) -> runs.Run:
    return run_from(run_id, None, on_step)


def review(run_id: str, accept_gaps: bool = False, on_step=None) -> tuple[list[str], runs.Run]:
    run = runs.load(run_id)
    done = module("prepare").review(run, accept_gaps)
    return done, run_from(run_id, "prepare", on_step)


def decide(run_id: str, file_name: str, choice: str, on_step=None) -> tuple[str, runs.Run]:
    """A person's decision on one escalated file at step 5, then step 5 and the ones after it again."""
    done = module("gate").decide(runs.load(run_id), file_name, choice)
    return done, run_from(run_id, "gate", on_step)


def _print(result: StepResult) -> None:
    print(f"\nStep {result.number}  {result.name}: {result.status.upper()}  ({result.seconds} s)")
    print(f"  {result.summary}")
    for c in result.checks:
        mark = "ok " if c["ok"] else "-- " if c["ok"] is None else "NO "
        print(f"  {mark} {c['id']}: {c['text']}")
    for fact in result.facts:
        print(f"  {fact['label']}: {fact['value']}")
    for s in result.stand_ins:
        print(f"  stand-in: {s}")
    for p in result.problems[:5]:
        print(f"  problem: {p}")


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("sample", "files", "list", "rerun", "review", "decide"):
        print(__doc__)
        return 2
    if argv[0] == "list":
        for r in runs.all_runs():
            print(f"{r.id}  {r.status:<15} {r.label}")
        return 0
    if argv[0] == "review":
        done, run = review(argv[1], accept_gaps="--accept-gaps" in argv[2:])
        print("\n".join(done))
        _print(StepResult.from_dict(run.steps[-1]))
        return 0 if run.status == "passed" else 1
    if argv[0] == "decide":
        if len(argv) != 4:
            print("python -m pg.pipeline decide <run id> <file name> send_back|exclude_file|mark_unproven")
            return 2
        try:
            done, run = decide(argv[1], argv[2], argv[3], _print)
        except ValueError as err:    # the gate's refusal (e.g. the file still has tries left), in its own words
            print(f"Not done: {err}")
            return 1
        print(f"{done}\n\nRun {run.id}: {run.status}")
        return 0 if run.status == "passed" else 1
    if argv[0] == "rerun":
        run = run_from(argv[1], argv[2] if len(argv) > 2 else None, _print)
    else:
        new = runs.from_sample(argv[1] if len(argv) > 1 else "us") if argv[0] == "sample" \
            else runs.create(files=[Path(p) for p in argv[1:]])
        print(f"Run {new.id}: {new.label}  ({len(new.files)} files)\nFolder: {new.dir}")
        run = run_all(new.id, _print)
    print(f"\nRun {run.id}: {run.status}")
    return 0 if run.status == "passed" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
