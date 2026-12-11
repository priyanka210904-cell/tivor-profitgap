"""The one result shape of the final checks and the inputs they read (04 §15; step 13).

Every check returns one or more results of the shape other gates use (`{check_id, pass, note}`), plus:

    status    "passed" | "failed" | "not_run"      (never "passed" for a check that did not run)
    pass      True | False | None                   (None = not run: never counted as a pass)
    section   the playbook section a failure names (s1 … s11, s12_*, panel); step 12 re-queues it (redo_marks)
    send_to   where a failure goes: "12" (the writer's text or its render), "12b" (the dashboard spec),
              "wait" (something outside steps 12/12b must settle first: the step waits, no try is used)

Pure: no database, no storage. `pg.final_checks.load` builds a Bundle from one job.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

PASSED, FAILED, NOT_RUN = "passed", "failed", "not_run"

# 04 §15 O10 names "at least" these preview strings; registry/copy.yaml `preview_only` (which holds them plus the
# skeleton preview's markers) is used when present, this minimum list otherwise (default, owner can change).
PREVIEW_ONLY_MINIMUM = ("DESIGN PREVIEW", "SAMPLE DATA", "made up", "sample client")


def ok(check_id: str, note: str) -> dict:
    return {"check_id": check_id, "pass": True, "status": PASSED, "note": note[:500]}


def bad(check_id: str, note: str, *, section: str | None = None, send_to: str = "12") -> dict:
    out = {"check_id": check_id, "pass": False, "status": FAILED, "note": note[:500], "send_to": send_to}
    if section:
        out["section"] = section
    return out


def not_run(check_id: str, reason: str) -> dict:
    """A check whose input cannot be produced here. Never a pass; listed for the reviewer (or holds the step)."""
    return {"check_id": check_id, "pass": None, "status": NOT_RUN, "note": f"not run: {reason}"[:500]}


@dataclass
class Dashboard:
    """What step 12b made for the dashboard (any part may be missing). `html` is the client-mode render."""
    data: Mapping[str, Any] | None = None           # data.json (figure objects, 04 §19.3)
    provenance: Mapping[str, Any] | None = None     # provenance.json
    spec: Mapping[str, Any] | None = None           # the built dashboard.spec.v1 instance
    html: str | None = None                         # the dashboard rendered in client mode


@dataclass
class Bundle:
    """Everything the code checks read for one job and one locked version."""
    job: Any                                         # pg.render.JobData (job.model is the locked model)
    version: int
    efm_sha256: str                                  # the current locked model's fingerprint (efm_versions)
    sections: dict[str, dict]                        # section id -> the accepted writer record (panel included)
    inputs_text: dict[str, str] = field(default_factory=dict)       # section id -> what its writer was served
    carried: Mapping[str, Any] = field(default_factory=dict)        # rec id -> CarriedRecommendation
    open_reading_cites: list[str] = field(default_factory=list)
    section_2a: Mapping[str, Any] | None = None
    playbook_md: str | None = None                   # stored by step 12 (jobs/<job>/write/v<n>/out/)
    filled_md: str | None = None
    html: str | None = None
    panel: Mapping[str, Any] | None = None           # solution_panel.json
    not_rendered: Mapping[str, str] = field(default_factory=dict)   # render.json "not_rendered"
    docx: bytes | None = None
    pdf: bytes | None = None
    dashboard: Dashboard | None = None
    dashboard_missing: str = "no dashboard was made for this job"
    registry_ids: frozenset | None = None            # the approved metric registry's ids (None: not approved)
    job_registry_sha: str | None = None
    g11_problems: list[str] = field(default_factory=list)          # gate G11 as it stands now ([] = clear)
    open_questions: list[str] = field(default_factory=list)        # questions neither answered nor assumed
    unconfirmed_recs: list[str] = field(default_factory=list)      # shown recommendations with unconfirmed proof
    preview_strings: tuple[str, ...] = PREVIEW_ONLY_MINIMUM
    preview_source: str = "04 §15 O10 minimum list (registry/copy.yaml has no preview_only key yet)"
