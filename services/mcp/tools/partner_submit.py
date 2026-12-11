"""The step owners' submit tools (03 §8.7), registered on the MCP server by its owner (KM-13/14):
#63 pg_submit_reading, #65 pg_submit_resolution, #66 pg_submit_labels, #92 pg_submit_recompute,
#67 pg_submit_questions, #68 pg_submit_analysis, #69 pg_submit_attack and pg_submit_reply, #70 pg_submit_draft,
#119 pg_submit_radar (Prescribe step 10a), #114 pg_submit_solution and #115 pg_submit_build_spec (step 10b),
#132 pg_submit_forecast_write (step 10c), #93 pg_submit_diagnosis (step 5).

Each goes through the shared submit pipeline (services/mcp/submit.py). The schema is the task's own
`schema_id`.`schema_version` (one tool serves several versions, e.g. analyst_tree.v1/.v2 and breadth.v1), limited
to the versions listed here. After the server's checks, the step owner's handler runs (its code checks: locator
re-reads, evidence confirmation, …); until the owner ships it, the submission is stored and flagged
`owner_checks_not_built`, and the owner's gate must run those checks before anything passes.
"""

from __future__ import annotations

import inspect
from typing import Any

from pg.schemas import bundled
from services.mcp.server import mcp
from services.mcp.submit import SubmitSpec, submit
from services.mcp.tools.submit import TASK_ARGS, Submitted

PARTNER_TOOLS: list[tuple[str, tuple[str, ...], tuple[str, str]]] = [
    ("pg_submit_reading", ("reading.v1",), ("pg.parsers_b.submit", "handle_reading")),
    ("pg_submit_resolution", ("resolution.v1",), ("pg.compare.submit", "handle_resolution")),
    ("pg_submit_labels", ("classify.v1", "classify.v2", "person.v1"), ("pg.labels.submit", "handle_labels")),   # person.v1: part 4.6
    ("pg_submit_recompute", ("recompute.v1",), ("pg.compute_sql.submit", "handle_recompute")),
    ("pg_submit_questions", ("fork_writer.v1", "fork_writer.v2"), ("pg.questions.submit", "handle_questions")),
    ("pg_submit_analysis", ("analyst_tree.v1", "analyst_tree.v2", "breadth.v1"), ("pg.analysis.submit", "handle_analysis")),
    ("pg_submit_attack", ("redteam.v1", "redteam.v2", "redteam.v3", "redteam_claims.v1", "redteam_claims.v2",
                          "redteam_claims.v3"),                    # v3: k1_checks + confirmations (RT-D1, D116)
     ("pg.attack.submit", "handle_attack")),
    ("pg_submit_reply", ("analyst_respond.v1", "analyst_respond.v2"), ("pg.attack.submit", "handle_reply")),
    ("pg_submit_draft", ("writer_playbook.v1", "writer_playbook.v2", "writer_panel.v1", "writer_panel.v2"),
     ("pg.render.submit", "handle_draft")),
    # #119 (step 10a). The owner's handler is pg.prescribe.radar.handle_radar(conn, task, payload); the adapter in
    # services/mcp/tools/radar.py calls it and flags owner_checks_not_built while it does not exist yet.
    ("pg_submit_radar", ("radar.v1",), ("services.mcp.tools.radar", "submit_handler")),
    # #114 and #115 (step 10b): the owner's handlers in pg.prescribe.solutions (Prescribe P3 part a).
    ("pg_submit_solution", ("solution.v1",), ("pg.prescribe.solutions", "handle_solution")),
    ("pg_submit_build_spec", ("build_spec.v1",), ("pg.prescribe.solutions", "handle_build_spec")),
    # #132 (step 10c): the owner's handler runs the C-F1..C-F10 checks (Prescribe P4 part b).
    ("pg_submit_forecast_write", ("forecast_write.v1",), ("pg.prescribe.forecast_impacts", "handle_forecast_write")),
    # #93 (step 5, 04 §4.8): the handler applies the RFC 6902 patch to the recipe, validates it against recipe.v1 and
    # re-proves the whole file. It is not built yet, so a diagnosis is stored and flagged owner_checks_not_built; the
    # step-5 gate never passes a file on it. (No diagnose task is posted by the step-5 orchestrator yet either.)
    ("pg_submit_diagnosis", ("recon_diagnosis.v1",), ("pg.checks.diagnosis", "handle_diagnosis")),
]


def _union_schema(schema_ids: tuple[str, ...]) -> dict[str, Any]:
    """What the model sees: task_id, session_id and every top-level field of the accepted contracts. The exact
    contract for the task is the one its brief shows (pg_task_brief); the server validates against that one."""
    props: dict[str, Any] = {}
    defs: dict[str, Any] = {}
    for sid in reversed(schema_ids):   # newest contract wins on shared fields (v1 issues lacked issue_id, finding_kind)
        contract = bundled(f"ai/{sid}")
        for key, value in contract["properties"].items():
            props.setdefault(key, value)
        defs.update(contract.get("$defs", {}))
    schema = {"type": "object", "additionalProperties": False, "properties": TASK_ARGS | props,
              "required": ["task_id", "session_id"],
              "description": f"Fields of the output contract your brief shows ({', '.join(schema_ids)})."}
    if defs:
        schema["$defs"] = defs
    return schema


def _make(name: str, schema_ids: tuple[str, ...], hook: tuple[str, str]):
    spec = SubmitSpec(tool=name, schema=None, schemas=frozenset(schema_ids), handler_hook=hook)
    fields = list(_union_schema(schema_ids)["properties"])[2:]

    def tool(**kwargs: Any) -> Submitted:
        task_id, session_id = kwargs.pop("task_id"), kwargs.pop("session_id")
        return submit(task_id, session_id, {k: v for k, v in kwargs.items() if v is not None}, spec)

    params = [inspect.Parameter("task_id", inspect.Parameter.KEYWORD_ONLY, annotation=str),
              inspect.Parameter("session_id", inspect.Parameter.KEYWORD_ONLY, annotation=str)]
    params += [inspect.Parameter(f, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=Any) for f in fields]
    tool.__name__ = tool.__qualname__ = name
    tool.__signature__ = inspect.Signature(params, return_annotation=Submitted)
    tool.__annotations__ = {"task_id": str, "session_id": str, **{f: Any for f in fields}, "return": Submitted}
    return tool, spec


SPECS: dict[str, SubmitSpec] = {}
for _name, _schemas, _hook in PARTNER_TOOLS:
    _fn, SPECS[_name] = _make(_name, _schemas, _hook)
    mcp.catalog_tool(_fn)
    mcp.advertise_input(_name, _union_schema(_schemas))
