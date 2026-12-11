"""Small helpers the step modules share."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from pg.core.format import fmt
from pg.pipeline.runs import Run


def spc_job(run: Run) -> dict:
    """The job as steps 4 and 5 take it: its files (with where they are), its client, and where readings go."""
    return {"id": run.id, "readings_root": str(run.readings_root), "client": run.client,
            "files": [{**f, "path": str(run.file_path(f))} for f in run.files]}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def rel(run: Run, path: Path) -> str:
    """A path inside the run folder, as the console links to it."""
    return path.relative_to(run.dir).as_posix()


def money(value: Any, currency: str) -> str:
    """A money string for the screen, to the cent, through the one formatter (pg.core.format)."""
    if value in (None, ""):
        return ""
    return fmt(Decimal(str(value)), "money_full", currency=currency)


def count(n: int, currency: str = "USD") -> str:
    return fmt(Decimal(n), "count", currency=currency)
