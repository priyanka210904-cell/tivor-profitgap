"""Step 7's owner checks on AI submissions through the MCP server (03 §8.7).

    handle_labels(conn, ctx)       pg_submit_labels, classify.v1 (a label vote, 04 §9.2; tool #66), or person.v1
                                   (a person vote, part 4.6; owner-approved 2026-10-24)
    handle_label_test(conn, ctx)   pg_submit_test_findings for a `label_test` task (test_findings.v1; tool #64)

Called by the submit pipeline (services/mcp/submit.py) after its own checks: schema, the work session, canaries of
related sessions, the route actually served, the model deny list. These handlers add step 7's checks against what the
task actually served (its input slices), with the same functions step 7 uses (pg.labels.tasks.check_vote /
check_test): every served name voted on exactly once and nothing else, every quote exact text of the inputs, every
category a labels.yaml category; for the tester, every record cited was in the served sample and a rule has the form
code can apply. A refusal raises TivorError and lists every problem.

What a submission check cannot see: a vote's category against the direction of the name's money is checked here only
when the served inputs show the direction (vote variant 2); step 7's gate re-runs check_vote on every vote with the
locked records, so no vote passes on direction unchecked.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pg.compute_sql.submit import refuse
from pg.core.errors import TivorError
from pg.labels import tasks as T
from pg.labels.registry import load_labels

DIRECTIONS = {"in_only": {"in"}, "out_only": {"out"}, "both": {"in", "out"}}


def served_text(conn, task_id: str) -> str:
    """Every input this task serves, as the AI reads it (pg.labels.tasks.client_document wrappers), in order."""
    from services.orchestrator.queue.slices import read_slice

    ids = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (task_id,)).fetchone()[0]
    parts = []
    for sid in ids:
        meta, content = read_slice(conn, sid)
        if not meta["image"]:
            parts.append(content)
    return "\n".join(parts)


_OPEN = re.compile(r'<client_document id="[^"]*" sha256="[0-9a-f]{64}">\n')
_CLOSE = "\n</client_document>"
# how services/mcp/briefs.py wrap_client_document escapes the tags inside the slice it serves
_ESCAPED = (("<\\/client_document", "</client_document"), ("<\\client_document", "<client_document"))


def served_items(text: str) -> list[dict[str, Any]]:
    """The JSON items inside the task's client_document wrappers: the slice as stored, or as pg_task_inputs serves it
    (the server fences the slice in its own wrapper and escapes the tags inside, CLAUDE.md W11). The innermost block
    of each wrapper holds the items."""
    for escaped, plain in _ESCAPED:
        text = text.replace(escaped, plain)
    items: list[dict[str, Any]] = []
    for m in _OPEN.finditer(text):
        end = text.find(_CLOSE, m.end())
        if end < 0:
            continue
        body = text[m.end():end]
        if _OPEN.search(body):
            continue                              # an outer wrapper: its inner block is read on its own
        try:
            items += json.loads(body)
        except ValueError:
            continue                              # not a block of items
    return items


def handle_labels(conn, ctx) -> dict[str, Any] | None:
    task = ctx.task
    if task["kind"] not in ("label_vote", "person_vote"):
        raise TivorError("invalid", "SCHEMA", "Only label votes and person votes are submitted with this tool.",
                         "Use the submit tool your brief names.")
    text = served_text(conn, task["id"])
    names = served_items(text)
    if not names:
        raise TivorError("invalid", "INPUTS_NOT_READY", "This task served no names to vote on.",
                         "Tell an admin: the task has no inputs.")
    if task["kind"] == "person_vote":
        as_task = {"party_keys": [n["party_key"] for n in names], "inputs": text, "differ_session_from": []}
        problems = T.check_person(as_task, ctx.payload, sessions={}, session_id="")
        if problems:
            raise _refusal(problems, coverage=("no answer for", "more than one answer for"))
        return None
    # direction only where the served inputs show it (variant 2); otherwise both, and the gate checks it
    directions = {n["party_key"]: DIRECTIONS.get(n.get("direction"), {"in", "out"}) for n in names}
    as_task = {"party_keys": [n["party_key"] for n in names], "inputs": text, "differ_session_from": []}
    if any("ask" in n for n in names):    # classify.v2: the label vote and the person vote in one session (2026-12-09)
        as_task |= {"party_keys": [n["party_key"] for n in names if "label" in n.get("ask", [])],
                    "person_keys": [n["party_key"] for n in names if "person" in n.get("ask", [])]}
    problems = T.check_vote(as_task, ctx.payload, load_labels(), directions, sessions={}, session_id="")
    if problems:
        raise _refusal(problems, coverage=("no vote for", "more than one vote for", "no answer for",
                                            "more than one answer for"))
    return None


def _refusal(problems: list[str], *, coverage: tuple[str, ...]) -> TivorError:
    """The refusal of a vote. When every problem is a shape problem (an inexact quote, a missing, extra or
    repeated vote, an unknown category), it is marked `reaskable`: the submit pipeline gives it the same one free
    re-ask as a schema problem (04 §2.4, §2.6), as step 7's own check does (pg.labels.step7._submit_checked).
    A wrong-direction category or a refusal is never reaskable."""
    err = refuse(problems, coverage=coverage, evidence=("the quote is not exact text",))
    err.details["reaskable"] = T.is_bad_shape(problems)
    return err


def handle_label_test(conn, ctx) -> dict[str, Any] | None:
    task = ctx.task
    text = served_text(conn, task["id"])
    record_ids = {ln["record_id"] for item in served_items(text) for ln in item.get("lines", []) if "record_id" in ln}
    if not record_ids:
        raise TivorError("invalid", "INPUTS_NOT_READY", "This task served no sample to check.",
                         "Tell an admin: the task has no inputs.")
    as_task = {"differ_session_from": []}
    problems = T.check_test(as_task, ctx.payload, record_ids, sessions={}, session_id="")
    if problems:
        raise refuse(problems, evidence=("was not in the sample",))
    return None
