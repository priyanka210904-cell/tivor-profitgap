"""What one pipeline step did, in the shape the console shows (no formatting left to the browser).

A step's result has:
  status     passed | failed | waiting_person | blocked | not_run | error
  summary    one plain sentence
  checks     the step's gate checks: [{id, ok, text}]  (ok is True, False, or None when the check did not apply)
  facts      short label/value pairs: [{label, value}]
  tables     the data at this point: [{title, columns, rows, note}]   (rows are lists of strings)
  files      what the step wrote, relative to the run folder: [{label, path}]  (open them in full from the console)
  stand_ins  every part done by a stand-in instead of an AI session or a person, in plain words
  problems   why the step did not pass
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

PASSED, FAILED, WAITING_PERSON, BLOCKED, NOT_RUN, ERROR = (
    "passed", "failed", "waiting_person", "blocked", "not_run", "error")


@dataclass
class StepResult:
    key: str
    number: str
    name: str
    status: str = NOT_RUN
    summary: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)
    facts: list[dict[str, str]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    files: list[dict[str, str]] = field(default_factory=list)
    stand_ins: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    started_at: str | None = None
    seconds: str | None = None

    def check(self, check_id: str, ok: bool | None, text: str) -> None:
        self.checks.append({"id": check_id, "ok": ok, "text": text})

    def fact(self, label: str, value: Any) -> None:
        self.facts.append({"label": label, "value": "" if value is None else str(value)})

    def table(self, title: str, columns: list[str], rows: list[list[Any]], note: str | None = None) -> None:
        self.tables.append({"title": title, "columns": columns,
                            "rows": [["" if v is None else str(v) for v in row] for row in rows], "note": note})

    def file(self, label: str, path: str) -> None:
        self.files.append({"label": label, "path": path})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StepResult":
        return cls(**data)
