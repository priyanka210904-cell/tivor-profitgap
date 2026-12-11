"""Shared set-up for the contract v34 tests: the synthetic job of development-and-testing/testdata/sample_v34 with its
test registry. Used by each engine's own test (never comparing one engine with the other) and by the parity test."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

from pg.compute.inputs import load_inputs
from pg.core.registry import REGISTRY_DIR

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "development-and-testing" / "testdata" / "sample_v34"
KEY = json.loads((SAMPLE / "key.json").read_text(encoding="utf-8"))


def _builder():
    spec = importlib.util.spec_from_file_location("sample_v34_build", SAMPLE / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def job(tmp: Path, change=None):
    """(inputs, job_dir). `change(files)` may edit the FILES list of build.py before the job is built (invalid input)."""
    mod = _builder()
    if change is not None:
        change(mod.FILES)
    job_dir = mod.build(tmp / "job")
    reg = tmp / "registry"
    shutil.copytree(REGISTRY_DIR, reg)
    shutil.copy(SAMPLE / "metrics.yaml", reg / "metrics.yaml")
    return load_inputs(job_dir, registry_dir=reg), job_dir


def check_against_key(payload: dict) -> list[str]:
    """Every difference between an engine's payload and the hand-worked key."""
    got = {f"{m['id']}@{m['period']}": m for m in payload["metrics"]}
    problems = []
    for k, v in KEY["metrics"].items():
        m = got.get(k)
        if m is None or m["status"] != "ok" or m["value"] != v:
            problems.append(f"{k}: want {v}, got {m and (m['value'], m['status'], m['reason'])}")
    for k, reason in KEY["not_measurable"].items():
        m = got.get(k)
        if m is None or m["status"] != "not_measurable" or m["reason"] != reason:
            problems.append(f"{k}: want not_measurable {reason}, got {m and (m['value'], m['status'], m['reason'])}")
    if payload.get("record_tables") != KEY["record_tables"]:
        problems.append(f"record_tables: want {KEY['record_tables']}, got {payload.get('record_tables')}")
    return problems
