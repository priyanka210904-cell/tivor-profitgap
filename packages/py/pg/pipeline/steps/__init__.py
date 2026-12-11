"""The pipeline's steps, in order. Each module has KEY, NUMBER, NAME and run(run) -> StepResult.

    read      4   Two independent readers           pg.parsers.reading
    gate      5   Prove the reading                 pg.checks.extraction_gate
    freeze    6   Lock the data                     pg.freeze.step6
    labels    7   Label transactions                pg.labels.step7
    compute   8   Compute twice (+ 8a matching)     pg.efm.step8
    prepare   10  Checks before analysis + Prepare  pg.analysis.input_gate, pg.analysis.prepare

Modules are imported when a step runs, so listing the steps needs none of their libraries (Parquet, DuckDB, Postgres).
"""

from __future__ import annotations

import importlib
from types import ModuleType

STEPS = [  # key, number, name (the same as each module's KEY, NUMBER, NAME; a test keeps them equal)
    ("read", "4", "Two independent readers"),
    ("gate", "5", "Prove the reading"),
    ("freeze", "6", "Lock the data"),
    ("labels", "7", "Label transactions"),
    ("compute", "8", "Compute twice"),
    ("prepare", "10", "Checks before analysis + Prepare"),
]
KEYS = [key for key, _, _ in STEPS]


def module(key: str) -> ModuleType:
    if key not in KEYS:
        raise KeyError(f"no step {key!r}; steps: {', '.join(KEYS)}")
    return importlib.import_module(f"pg.pipeline.steps.{key}")
