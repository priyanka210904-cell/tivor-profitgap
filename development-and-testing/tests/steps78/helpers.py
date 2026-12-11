"""Builders shared by the step 6–8 tests. Everything runs in a temporary folder, never in data/."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from scripts import sample_steps as S

SAMPLE = S.SAMPLE
KEY = json.loads((SAMPLE / "key.json").read_text(encoding="utf-8"))


def job_through_step7(base: Path, **step7_kwargs) -> tuple[Path, dict, dict, dict]:
    """A fresh job folder in `base` with steps 6 and 7 run on the committed sample."""
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    r6 = S.step6(job_dir, job)
    r7 = S.step7(job_dir, job, data_dir=base, **step7_kwargs)
    return job_dir, job, r6, r7


def copy_job(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    return dst
