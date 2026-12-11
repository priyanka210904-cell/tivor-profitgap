"""Plug-in points for parts other owners build (02 §9.3 code jobs). Each hook names the module and function its
owner will provide; until it exists, `get()` returns None and the step that needs it waits ("blocked") and says
which part is missing. Nothing is faked and nothing passes without it.

    fingerprint(conn, file_id) -> str | None                     intake (step 1): the file's format fingerprint
    sample_slices(conn, job_id, file_id) -> list[str] | None      reader A's view of a sample (text_layer / cells)
    page_image_slices(conn, job_id, file_id) -> list[str] | None  page images of the same file (route page_image)
    file_source(conn, file_id) -> {"data", "format", "sha256", "ctx"}  the stored original (step 3's library match)
    tie_out(conn, file_id, recipe) -> {"passed": bool, "checks": [{check_id, pass, note}]}
                                                                  recipe.interpret + the layer-(a) checks (04 §4.2)
    verify_query(conn, job_id, query, blind, task_id) -> {"query_id", "rows", "truncated", "next_cursor"}
                                                                  the 04 §13.3 query language over the locked model
    step10_findings(conn, job_id, efm_version) -> list[{"task_id", "area_key", "payload"}] | None
                                                                  step 10 (Analyse): the ACCEPTED analyst_tree.v2
                                                                  submissions for that EFM version, one per area row
                                                                  (`payload` = the submission); None while nothing is
                                                                  accepted. Read by pg.prescribe.inputs (10a/10b/10c)
    locator_reread(conn, job_id, locator) -> str | None           `locator.reread` (02 §11.2, 04 §6.2, A-12): the
                                                                  characters printed at `locator` (an 04 §6.2 locator
                                                                  object naming `file_id`) in this job's stored
                                                                  original / frozen inventory; None when it is not a
                                                                  value cell or line of this job's files. Read by
                                                                  pg.prescribe.recommend (04 §6.8 rule 1)
"""

from __future__ import annotations

import importlib
from typing import Any, Callable

HOOKS: dict[str, tuple[str, str, str]] = {
    "fingerprint": ("pg.intake.fingerprint", "format_fingerprint", "intake's format fingerprint (step 1)"),
    "sample_slices": ("services.orchestrator.views", "sample_slices", "the reader that makes the file sample"),
    "page_image_slices": ("services.orchestrator.views", "page_image_slices", "page images of the file"),
    "tie_out": ("services.orchestrator.reading", "tie_out", "the recipe interpreter and its tie-out checks"),
    "file_source": ("services.orchestrator.reading", "source", "the stored original file"),
    "verify_query": ("pg.efm.verify", "run_query", "the locked-figures query engine"),
    "step10_findings": ("pg.analysis.findings", "step10_findings",
                        "the step-10 analysis (accepted findings, actions and levers)"),
    "locator_reread": ("pg.checks.locator", "reread", "the re-read service (locator.reread)"),
}
OVERRIDES: dict[str, Callable[..., Any]] = {}       # tests and dev tools only


def get(name: str) -> Callable[..., Any] | None:
    if name in OVERRIDES:
        return OVERRIDES[name]
    module, attr, _ = HOOKS[name]
    try:
        return getattr(importlib.import_module(module), attr, None)
    except ImportError:
        return None


def missing(name: str) -> str:
    return f"{HOOKS[name][2]} is not built yet"
