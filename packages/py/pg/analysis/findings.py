"""The step-10 hand-over to Prescribe (hook `step10_findings`, services/orchestrator/hooks.py).

    step10_findings(conn, job_id, efm_version)
        -> [{"task_id", "area_key", "payload"}, ...]   the ACCEPTED `analyse` submissions of exactly that version
        -> None                                        while none is accepted

One dict per accepted analysis task, oldest first. `area_key` is None: step 10 posts one job-level analysis (no
per-area tasks yet). `payload` is the stored submission in the shape pg.prescribe.inputs.step10_analysis reads:
analyst_tree.v2 as accepted (finding tags are the words VERIFIED / DERIVED / ASSUMPTION; every value is text, never
a float); an analyst_tree.v1 submission gets the v2 fields it lacks (`actions` and `levers` empty, `metric_gap` no).
A task posted for another version never counts. Read-only.
"""

from __future__ import annotations

import copy

from pg.analysis.step10_data import accepted_payload, step10_tasks
from pg.core.errors import TivorError

TAG_WORDS = {"V": "VERIFIED", "D": "DERIVED", "A": "ASSUMPTION"}


def _no_float(value, where: str) -> None:
    if isinstance(value, float):
        raise TivorError("invalid", "SCHEMA", f"The accepted analysis holds a float at {where}.",
                         "Tell an admin: a stored submission must hold text values only (rule N3).")
    if isinstance(value, dict):
        for k, v in value.items():
            _no_float(v, f"{where}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _no_float(v, f"{where}[{i}]")


def to_handover(payload: dict) -> dict:
    """The accepted payload in the analyst_tree.v2 shape Prescribe reads (a copy; the stored one is unchanged)."""
    out = copy.deepcopy(payload)
    out.setdefault("actions", [])
    out.setdefault("levers", [])
    for n in out.get("tree") or []:
        n.setdefault("metric_gap", "no")
    for f in out.get("findings") or []:
        f["tag"] = TAG_WORDS.get(f.get("tag"), f.get("tag"))
    _no_float(out, "payload")
    return out


def step10_findings(conn, job_id: str, efm_version: int) -> list[dict] | None:
    out = []
    for t in step10_tasks(conn, job_id, efm_version, "analyse"):
        if not t.accepted:
            continue
        payload = accepted_payload(conn, t.id)
        if payload is not None:
            out.append({"task_id": t.id, "area_key": None, "payload": to_handover(payload)})
    return out or None
