"""The owner checks of #70 `pg_submit_draft` for step 12 (04 step 12, §14.3, §14.4, §17.1a; CLAUDE.md N2, W4, W13,
§9.2 items 66, 95, 107, 118).

    handle_draft(conn, ctx)                   # the submit pipeline's handler(conn, SubmitContext)
    handle_draft(conn, task, payload)         # or directly, with the task row and the payload

What the server decides, never the submission: the section (the task's own section, carried in its independence
group `<job>/write/v<n>/<section_id>` set when the step posted it), the locked version (the task's efm_version, which
must still be the job's current one) and which solutions may have a section-12 part (only those whose
solution_test passed, read now). A submission naming another section, or a section-12 part for a solution that did
not pass its test (SOLUTION_NOT_TESTED), is refused; so is any problem pg.render.check_submission finds (the
numeral scan, every placeholder resolving in its section, the §14.4 / §17.1a lints). A refusal raises a
TivorError: the pipeline stores the rejected submission and the engine counts the failed try for the whole
document (04 §2.4; the step-12/13 counter).

On acceptance the section is stored as written, placeholders only (the text is checked to hold no typed number;
code fills every figure later), with the findings it relies on and their fingerprint, encrypted with the client's
key under `c/<client>/j/<job>/write/v<n>/sections/<task_id>.json` (store_section; pg.crypto.sealed; PROGRESS D4).
Sections stored before that, as plain bytes under `jobs/<job>/write/v<n>/sections/<task_id>.json` (section_key),
still read (read_section). The chain's parent takes no submission.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pg.audit import append
from pg.core.errors import TivorError

KINDS = {"write_playbook": "writer_playbook", "write_panel": "writer_panel"}
GROUP = re.compile(r"/write/v(\d+)/([a-z][a-z0-9_]{0,59})$")
NOT_SECTIONS = ("chain", "test")
REASON_ORDER = ("SOLUTION_NOT_TESTED", "NUMERAL_SCAN", "EVIDENCE_UNCONFIRMED", "OPEN_READING_AS_FACT",
                "ASSUMPTION_IN_HEADLINE", "INTERNAL_ID_IN_TEXT", "SCHEMA")


def section_key(job_id: str, version: int, task_id: str) -> str:
    """Where sections were stored before encryption (plain bytes); read_section still reads them."""
    return f"jobs/{job_id}/write/v{version}/sections/{task_id}.json"


def _client_of_job(conn, job_id: str) -> str:
    row = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job and try again.")
    return row[0]


def sealed_section_key(client_id: str, job_id: str, version: int, task_id: str) -> str:
    from pg.crypto import sealed
    return sealed.client_key(client_id, "j", job_id, "write", f"v{version}", "sections", f"{task_id}.json")


def store_section(conn, job_id: str, version: int, task_id: str, record: dict) -> str:
    """Store one accepted section record, encrypted with the job's client's key. Returns its key."""
    from pg.crypto import sealed
    key = sealed_section_key(_client_of_job(conn, job_id), job_id, version, task_id)
    sealed.put(conn, key, json.dumps(record, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return key


def read_section(conn, job_id: str, version: int, task_id: str) -> dict | None:
    """One accepted section record (None when none is stored). A stored record that does not decrypt raises."""
    from pg.crypto import sealed
    for key in (sealed_section_key(_client_of_job(conn, job_id), job_id, version, task_id),
                section_key(job_id, version, task_id)):
        try:
            raw = sealed.get(conn, key)
        except (FileNotFoundError, KeyError):
            continue
        return json.loads(raw)
    return None


def section_of(independence_group: str | None) -> str | None:
    m = GROUP.search(independence_group or "")
    if not m or m.group(2) in NOT_SECTIONS:
        return None
    return m.group(2)


def _unpack(task_or_ctx: Any, payload: dict | None) -> tuple[dict, dict]:
    if payload is None:
        return getattr(task_or_ctx, "task"), getattr(task_or_ctx, "payload")
    return task_or_ctx, payload


def _schema(message: str, fix: str = "Use the submit tool and output contract the brief names.") -> TivorError:
    return TivorError("invalid", "SCHEMA", message, fix)


def _task(conn, task_id: str) -> dict:
    row = conn.execute(
        """SELECT id::text, job_id::text, client_id::text, kind, step_no, efm_version, independence_group,
                  parent_task_id::text, schema_id, input_slice_ids::text[]
           FROM tasks WHERE id = %s::uuid""", (str(task_id),)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That piece of AI work was not found.",
                         "List your work with pg_tasks_list.")
    return dict(zip(("id", "job_id", "client_id", "kind", "step_no", "efm_version", "group", "parent", "schema_id",
                     "slices"), row))


def inputs_text(conn, slice_ids: list[str]) -> str:
    """What the server served this task (the numeral scan's allow-list checks locators and dates against it)."""
    from services.orchestrator.queue.slices import read_slice

    out = []
    for sid in slice_ids or []:
        _, content = read_slice(conn, sid)
        out.append(content if isinstance(content, str) else "")
    return "\n".join(out)


def refusal(problems: list) -> TivorError:
    reasons = [p.reason for p in problems]
    reason = next((r for r in REASON_ORDER if r in reasons), reasons[0])
    first = next(p for p in problems if p.reason == reason)
    n = len(problems)
    return TivorError("invalid", reason,
                      f"The section breaks {n} step-12 rule{'s' if n != 1 else ''}: {first.message}"
                      + (f" (and {n - 1} more)" if n > 1 else ""),
                      "Stop now. The section goes back for another try with these problems listed; the whole "
                      "document has two tries, then a person edits it.",
                      # one free re-ask in the same session (owner, 2026-12-09): the writer fixes the listed problems
                      # instead of the section costing one of the document's two tries
                      details={"problems": [p.as_dict() for p in problems], "reaskable": True})


def handle_draft(conn, task_or_ctx: Any, payload: dict | None = None) -> dict | None:
    """pg_submit_draft: the step-12 owner checks of one section (or the Solution panel). None = accepted."""
    import pg.render as R
    from pg.render.load import cite_scope, findings_fingerprint, finding_refs, load_world

    task, payload = _unpack(task_or_ctx, payload)
    t = _task(conn, task["id"])
    if t["step_no"] != 12 or t["kind"] not in KINDS or t["schema_id"] != KINDS[t["kind"]]:
        raise _schema("This piece of AI work is not submitted with this tool.")
    if t["parent"] is None:
        raise _schema("The writing chain's first task takes no submission: claiming it made you the writer.",
                      "Stop now. Claim the first section in a fresh chat.")
    section = section_of(t["group"])
    if section is None:
        raise _schema("This writing task names no section.", "Stop now. Tell the job owner.")
    if (section == "panel") != (t["kind"] == "write_panel"):
        raise _schema("This writing task and its section do not match.", "Stop now. Tell the job owner.")
    if payload.get("section_id") != section:
        raise _schema(f"This task is for section {section}, not {payload.get('section_id')!r}; write only the one "
                      "section the task names.", "Submit the named section, with section_id set to it.")
    world = load_world(conn, t["job_id"], t["efm_version"])
    if t["efm_version"] is None or world.current_version != t["efm_version"]:
        raise TivorError("changed", "STALE_EFM", "This work was made for an older version of the locked numbers.",
                         "Stop now; the step posts fresh work on the current version.")
    if section.startswith("s12_") and section != "s12_intro":
        sid = section[len("s12_"):]
        if (world.solutions.get(sid) or {}).get("verdict") != "pass":
            raise TivorError("invalid", "SOLUTION_NOT_TESTED",
                             "This section 12 part is for a solution that did not pass its test.",
                             "Stop now. Write no part for it; the step will not ask again.",
                             details={"solution_id": sid})
    ctx = R.RenderContext(world.job, section, "ai")
    problems = R.check_submission(payload, ctx, carried=world.carried, inputs_text=inputs_text(conn, t["slices"]),
                                  quote_corpus=world.quote_corpus, open_reading_cites=world.open_reading_cites,
                                  cite_scope=cite_scope(world))
    refs = finding_refs(world, payload.get("claims") or [])
    md = payload.get("markdown_with_placeholders") or ""
    for c in world.caveats:                  # checked here, not only at the gate (2026-12-09): a lost caveat is fixed
        if c.get("figures") is None and c["claim_id"] in refs and c["text"] and c["text"] not in md \
                and f"{{{{block:caveat:{c['claim_id']}}}}}" not in md:              # in the same session
            problems.append(R.Problem("SCHEMA", "lost_caveat", f"This section relies on finding {c['claim_id']}, which "
                                      f"a person kept with a caveat: print it with {{{{block:caveat:{c['claim_id']}}}}} "
                                      "in the same paragraph.", section))
    if problems:
        raise refusal(problems)

    record = {"task_id": t["id"], "section_id": section, "efm_version": t["efm_version"],
              "markdown_with_placeholders": payload["markdown_with_placeholders"],
              "claims": payload.get("claims") or [], "actions": payload.get("actions") or [],
              "finding_refs": refs, "findings_fingerprint": findings_fingerprint(world, refs)}
    store_section(conn, t["job_id"], t["efm_version"], t["id"], record)
    append(conn, actor_kind="code", channel="code", action="write.section_accepted", outcome="ok", job_id=t["job_id"],
           client_id=t["client_id"], task_id=t["id"], reason=f"section {section}, locked version {t['efm_version']}")
    return None
