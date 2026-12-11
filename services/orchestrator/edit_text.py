"""The person edits the playbook text after the retry limit (04 step 12 "Retries", §2.4, §3.18 `edit_text`; owner
decision 2026-11-22, Task H: a section editor on the web and a prepare -> confirm pair in chat; the edited text goes
back to the fresh-session tester and does not use a try).

    view(conn, me, job_id)                 # playbook.sections / pg_playbook_sections_get: every section, its text
                                           # as written (placeholders), whether it needs editing and why
    edit_check(conn, me, args)             # playbook.editText / pg_playbook_edit_text_prepare: refuses bad edits
    edit_apply(conn, me, args, via)        # the edit itself (pg_playbook_edit_text, or the web route)
    editing(conn, job_id)                  # the open edit_text decision, or None (write_step reads it)
    waiting(conn, job_id)                  # editing, and the fresh-session check has not started (the job page's to-do)

How it runs. Step 12 (or step 13, which loops back to 12) escalates after its tries; the card offers `edit_text`.
The job owner or an admin choosing it (engine.apply_decision) gives step 12 one more try, the same way a send-back
does, so the person's work uses no try of the shared counter. While that decision is open (made after the latest
failed gate of steps 12 and 13), step 12 posts no AI writing: the sections the failed gate named wait for the
person. Each section the person sends is checked by exactly the code that checks the writer's
(pg.render.check_submission: the numeral scan, every placeholder resolving in its section, the §14.4 and §17.1a
lints, every cite known), and refused with the same reason codes (a typed digit: NUMERAL_SCAN). An accepted edit
becomes a section of the chain (an accepted task, its record stored like a writer's, marked `edited_by`), is
recorded in human_decisions (kind edit_text, with the section) and is listed on the sign-off list. When no section
waits, step 12 posts `write_test` in a fresh session on the rendered text, and its gate runs as for any try.

Who: the job owner or an admin (the people who decide escalations, 04 §3.18). A person who edited the text did
writer work, so they cannot approve the job (signoff.check_eligible; CLAUDE.md §9.2 item 22).
"""

from __future__ import annotations

import json
import re
from typing import Any

from pg.audit import append
from pg.core.errors import TivorError

KIND = "edit_text"


def _job(conn, job_id: str) -> dict:
    from pg.db import questions as Q

    row = conn.execute("SELECT id::text, client_id::text, owner_id::text, code FROM jobs WHERE id = %s::uuid",
                       (job_id,)).fetchone() if Q.is_uuid(job_id or "") else None
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job id.")
    return dict(zip(("id", "client_id", "owner_id", "code"), row))


def _payload(raw) -> dict:
    try:
        return json.loads(bytes(raw)) if raw is not None else {}
    except (ValueError, TypeError):
        return {}


def editing(conn, job_id: str) -> dict | None:
    """The open `edit_text` card decision on step 12 or 13: made after the latest gate result of either step and
    after the current locked version was built. A later gate (the edited text failed again, or passed) or a new
    locked version closes it, so the writer chain runs as usual afterwards."""
    last_fail = conn.execute(
        """SELECT greatest(
             (SELECT max(g.decided_at) FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
              WHERE s.job_id = %s AND s.step_no IN (12, 13) AND s.sub_step IS NULL AND s.file_id IS NULL
                AND s.area_key IS NULL),
             (SELECT m.built_at FROM jobs j JOIN efm_versions m ON m.id = j.current_efm_id WHERE j.id = %s))""",
        (job_id, job_id)).fetchone()[0]
    for did, at, raw in conn.execute(
            """SELECT d.id::text, d.decided_at, d.payload_enc FROM human_decisions d
               JOIN job_steps s ON s.id = d.job_step_id
               WHERE d.job_id = %s AND d.kind = 'edit_text' AND s.step_no IN (12, 13) AND s.sub_step IS NULL
               ORDER BY d.decided_at DESC""", (job_id,)).fetchall():
        if "escalation_id" not in _payload(raw):
            continue                                      # an edit of one section, not the card's decision
        if last_fail is not None and at <= last_fail:
            return None                                   # checked since (passed or failed), or a new version
        if conn.execute("""SELECT 1 FROM human_decisions WHERE job_id = %s AND kind = 'send_back'
                             AND job_step_id = (SELECT job_step_id FROM human_decisions WHERE id = %s::uuid)
                             AND decided_at > %s LIMIT 1""", (job_id, did, at)).fetchone():
            return None                                   # the person switched back to the AI writer (use_ai)
        return {"decision_id": did, "decided_at": at}
    return None


def waiting(conn, job_id: str) -> bool:
    """A person's edit is still wanted: the decision is open and its check (`write_test`) was not posted since."""
    open_ = editing(conn, job_id)
    return open_ is not None and conn.execute(
        """SELECT 1 FROM tasks WHERE job_id = %s AND step_no = 12 AND kind = 'write_test' AND created_at > %s LIMIT 1""",
        (job_id, open_["decided_at"])).fetchone() is None


def _state(conn, job_id: str):
    """The current chain and its sections, as step 12 sees them."""
    from services.orchestrator.analyse_step import _current_version
    from services.orchestrator.write_step import (chain_tasks, live_parent, s12_open, section_order,
                                                  section_states)
    from pg.render.load import load_world

    version = _current_version(conn, job_id)
    if version is None:
        raise TivorError("invalid", "INPUTS_NOT_READY", "No locked numbers yet.", "Wait for step 8.")
    world = load_world(conn, job_id, version)
    tasks = chain_tasks(conn, job_id, version)
    parent = live_parent(tasks)
    order = section_order(world, s12_open(conn, job_id))
    states = section_states(conn, world, tasks, order)
    return world, tasks, parent, order, states


def _may_edit(me, job: dict) -> None:
    if me.user_id != job["owner_id"] and "admin" not in (me.roles or ()):
        raise TivorError("refused", "REFUSED_ROLE", "Only the job owner or an admin can edit the playbook text.",
                         "Ask the job owner or an admin.")


def _latest(conn, world, tasks: list[dict], sid: str) -> dict | None:
    """The section's latest stored record (the writer's or a person's), done or not, for the editor to start from."""
    from services.orchestrator.write_step import ACCEPTED, _record

    for t in reversed([t for t in tasks if t["section"] == sid and t["status"] in ACCEPTED]):
        rec = _record(conn, world.job_id, world.version, t["id"])
        if rec is not None:
            return dict(rec, task_id=t["id"])
    return None


def _figure_label(world, mid: str, pid: str) -> str:
    from pg.core import periods

    base, _, key = mid.partition("[")
    key = key.rstrip("]")
    name = (world.job.metric_defs.get(mid) or world.job.metric_defs.get(base) or {}).get("display_name") or \
        base.replace("_", " ")
    if key:
        party = world.job.parties.get(key) or {}
        name += f": {party.get('real_name') or party.get('pseudonym') or key.replace('_', ' ')}"
    return f"{name}, {periods.label(world.job.calendar, pid)}"


def figures(world) -> list[dict]:
    """Every measured figure of the locked model a section may use: its placeholder, its name and period, and the
    characters code prints for it. The browser shows these strings; it never formats or works out a number."""
    from pg.render import placeholders as P

    out, resolver = [], P._Resolver(P.RenderContext(world.job, "s1", "ai"), "plain")
    for row in world.job.model.get("metrics") or []:
        mid, pid, value, status = row.get("id") or "", row.get("period") or "", row.get("value"), row.get("status")
        code = f"{{{{m:{mid}@{pid}}}}}"
        found, bad = P.parse(code)
        if value is None or status == "not_measurable" or bad or len(found) != 1:
            continue
        _, prob = resolver.period(pid, code)
        text = prob or resolver.value_text(code, value, row.get("type") or "", status, row.get("tag"), None,
                                           resolver.defn(mid))
        if isinstance(text, str):
            out.append({"code": code, "label": _figure_label(world, mid, pid), "text": text})
    return out


def prints(world, sid: str, markdown: str) -> dict[str, str]:
    """What code prints for each placeholder already in the section: as the client will read it, else (a block that
    waits for a later check) as the tester's preview reads it. One that does not resolve is left out."""
    from pg.render import placeholders as P

    out: dict[str, str] = {}
    for ph in P.parse(markdown)[0]:
        for mode in ("client", "ai"):
            got = P.fill(ph.raw, P.RenderContext(world.job, sid, mode))
            if not got.problems:
                out[ph.raw] = got.text
                break
    return out


def view(conn, me, job_id: str, *, web: bool = False) -> dict:
    """The sections; with `web`, also what the editor screen shows: the figures a section may use, the printed text
    of each placeholder in it (client names included: the team may see them, an AI chat gets neither)."""
    from pg.render.document import section_titles

    job = _job(conn, job_id)
    world, tasks, _parent, order, states = _state(conn, job["id"])
    titles = section_titles(world.job.copy)
    out = []
    for sid in order:
        st = states.get(sid) or {}
        rec = st.get("record") or _latest(conn, world, tasks, sid) or {}
        out.append({"section_id": sid,
                    "title": "Solution panel" if sid == "panel" else titles.get(sid) or titles.get("s12") or sid,
                    "needs_edit": st.get("state") != "done", "problems": list(st.get("notes") or []),
                    "markdown_with_placeholders": rec.get("markdown_with_placeholders") or "",
                    "claims": rec.get("claims") or [], "edited_by_person": bool(rec.get("edited_by"))})
        if web:
            out[-1]["prints"] = prints(world, sid, out[-1]["markdown_with_placeholders"])
    owner = conn.execute("SELECT display_name FROM users WHERE id = %s", (job["owner_id"],)).fetchone()
    return {"job_id": job["id"], "client_id": job["client_id"], "editing": editing(conn, job["id"]) is not None,
            "can_edit": me.user_id == job["owner_id"] or "admin" in (me.roles or ()),
            "edit_by": owner[0] if owner else None, **({"figures": figures(world)} if web else {}),
            "efm_version": str(world.version), "sections": out,
            "note": "Write figures only as placeholders, for example {{m:revenue_invoiced@FY2025}}; code fills "
                    "every number. A typed number is refused."}


def _refusal(problems: list) -> TivorError:
    from pg.render.submit import refusal

    err = refusal(problems)
    return TivorError(err.code, err.reason, err.message.replace("The section", "Your edit", 1),
                      "Change the text and send it again: write every figure as a placeholder, cite only figures "
                      "and findings of this job.", details=err.details)


_REF = re.compile(r"^markdown_with_placeholders:(\d+)$")
_FIGURE = re.compile(r"\{\{m:([a-z0-9_]+@[A-Za-z0-9-]+)")


def realign(old_md: str, new_md: str, claims: list[dict], actions: list[dict]) -> tuple[list[dict], list[dict]]:
    """The web editor sends the edited text only. Claims and actions point at sentences by number, so an edit that
    adds or removes a sentence (an option a section left out, a caveat) would shift every later pointer. Match the
    edited sentences to the accepted ones by their text instead: an unchanged or reworded sentence keeps its claim,
    a new sentence gets a claim citing the figures it prints, and a removed sentence's claim goes
    (J-2026-41D95A 2026-12-07; PROGRESS D177). Code still checks every claim and figure afterwards."""
    import difflib

    from pg.render import sentences as S

    old = [s.text.strip() for s in S.split(old_md)]
    new = [s.text.strip() for s in S.split(new_md)]
    where: dict[int, int] = {}                                    # old 1-based -> new 1-based
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag in ("equal", "replace"):
            for k in range(min(i2 - i1, j2 - j1)):
                where[i1 + k + 1] = j1 + k + 1

    def moved(ref):
        m = _REF.match(str(ref or ""))
        if not m:
            return ref
        n = where.get(int(m.group(1)))
        return f"markdown_with_placeholders:{n}" if n else None

    out, covered, tags = [], set(), {}
    for c in claims:
        ref = moved(c.get("sentence_ref"))
        if ref is None:
            continue
        out.append(dict(c, sentence_ref=ref))
        covered.add(ref)
        for cite in c.get("cites") or []:
            tags.setdefault(cite, c.get("tag"))
    matched = set(where.values())
    for n, text in enumerate(new, 1):
        ref = f"markdown_with_placeholders:{n}"
        if ref in covered or n in matched:            # a kept sentence keeps exactly the claims it had (none, too)
            continue
        cites = [f"m:{f}" for f in dict.fromkeys(_FIGURE.findall(text))]
        tag = next((tags[c] for c in cites if tags.get(c)), "DERIVED") if cites else "NONE"
        out.append({"claim_id": f"e{n:02d}", "cites": cites, "sentence_ref": ref, "tag": tag})
    acts = []
    for a in actions:
        a = dict(a)
        for k, v in list(a.items()):
            if k.endswith("sentence_ref"):
                a[k] = moved(v)
        acts.append(a)
    return out, acts


def edit_check(conn, me, args: dict) -> dict:
    import pg.render as R
    from pg.render.load import cite_scope, finding_refs
    from pg.render.submit import inputs_text

    job = _job(conn, str(args.get("job_id") or ""))
    _may_edit(me, job)
    if editing(conn, job["id"]) is None:
        raise TivorError("refused", "REFUSED_STAGE_LOCKED", "The playbook text can be edited only after its tries "
                         "ran out and a person chose \"Edit the text\" on the decision card.",
                         "Open the job's decision card.")
    world, tasks, parent, order, states = _state(conn, job["id"])
    sid = str(args.get("section_id") or "")
    if sid not in order:
        raise TivorError("invalid", "SCHEMA", f"This playbook has no section {sid!r}.",
                         f"Choose one of: {', '.join(order)}.")
    if parent is None or parent["owner"] is None:
        raise TivorError("invalid", "INPUTS_NOT_READY", "This version has no writing chain yet.", "Wait for step 12.")
    md = str(args.get("markdown_with_placeholders") or "")
    if not md.strip():
        raise TivorError("invalid", "SCHEMA", "The section text is empty.", "Send the whole section text.")
    before = _latest(conn, world, tasks, sid) or {}
    claims = args.get("claims")
    if claims is None and before.get("markdown_with_placeholders"):
        kept, acts = realign(before["markdown_with_placeholders"], md, list(before.get("claims") or []),
                             list(before.get("actions") or []))
    else:
        kept, acts = (list(before.get("claims") or []) if claims is None else list(claims)), \
            list(before.get("actions") or [])
    payload = {"section_id": sid, "markdown_with_placeholders": md, "claims": kept, "actions": acts}
    served = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s",
                          (before["task_id"],)).fetchone()[0] if before.get("task_id") else []
    problems = R.check_submission(payload, R.RenderContext(world.job, sid, "ai"), carried=world.carried,
                                  inputs_text=inputs_text(conn, served or []), quote_corpus=world.quote_corpus,
                                  open_reading_cites=world.open_reading_cites, cite_scope=cite_scope(world))
    if problems:
        raise _refusal(problems)
    refs = finding_refs(world, payload["claims"])
    return {"client_id": job["client_id"], "job": job, "world": world, "parent": parent, "payload": payload,
            "refs": refs, "served": served or [], "order": order, "states": states,
            "summary": f"Job {job['code']}: replace the text of playbook section {sid} with your edit. Code checked "
                       "it; the whole playbook is checked again by a fresh AI session before delivery."}


def edit_apply(conn, me, args: dict, via: str) -> dict:
    from pg.render.load import findings_fingerprint
    from pg.render.submit import store_section
    from services.orchestrator.queue import post_task
    from services.orchestrator.write_step import PANEL, SECTION, _group

    info = edit_check(conn, me, args)
    job, world, parent, payload = info["job"], info["world"], info["parent"], info["payload"]
    sid = payload["section_id"]
    new = post_task(conn, job_id=job["id"], step_no=12, input_slice_ids=info["served"], efm_version=world.version,
                    independence_group=_group(job["id"], world.version, sid), chain_owner=parent["owner"],
                    parent_task_id=parent["id"], **(PANEL if sid == "panel" else SECTION))
    conn.execute("UPDATE tasks SET status = 'accepted' WHERE id = %s", (new,))
    record = dict(payload, task_id=new, efm_version=world.version, finding_refs=info["refs"],
                  findings_fingerprint=findings_fingerprint(world, info["refs"]), edited_by=me.user_id)
    store_section(conn, job["id"], world.version, new, record)
    step_id = conn.execute("""SELECT id FROM job_steps WHERE job_id = %s AND step_no = 12 AND sub_step IS NULL
                                AND file_id IS NULL AND area_key IS NULL""", (job["id"],)).fetchone()[0]
    conn.execute(
        """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
           VALUES (%s, %s, 'edit_text', %s, %s, %s)""",
        (job["id"], step_id, json.dumps({"section": sid, "task_id": new,
                                         "note": f"a person edited section {sid}"}, sort_keys=True).encode(),
         me.user_id, via if via in ("web", "mcp", "panel") else "web"))
    append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="playbook.edit_text",
           outcome="ok", user_id=me.user_id, job_id=job["id"], client_id=job["client_id"], task_id=new,
           reason=f"section {sid}, locked version {world.version}")
    conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    waiting = [s for s in info["order"] if s != sid and (info["states"].get(s) or {}).get("state") != "done"]
    return {"job_id": job["id"], "section_id": sid, "accepted": True, "still_to_edit": waiting}


def use_ai_check(conn, me, args: dict) -> dict:
    """playbook.useAi / pg_playbook_use_ai_prepare: the person who chose "edit the text myself" changes their mind
    and lets the AI writer take this same try instead (the card's other choice, `send_back`). No try is added: the
    edit decision already granted it. J-2026-41D95A (2026-12-03): the owner picked edit by mistake and had no way
    back short of writing every section by hand."""
    job = _job(conn, args["job_id"])
    _may_edit(me, job)
    open_ = editing(conn, job["id"])
    if open_ is None:
        raise TivorError("changed", "VERSION_MOVED", "The playbook is not waiting for your edits.",
                         "Read the job again.")
    return {"job": job, "client_id": job["client_id"], "open": open_,
            "summary": "Let the AI write the sections again (this try), instead of editing them yourself."}


def use_ai_apply(conn, me, args: dict, via: str) -> dict:
    info = use_ai_check(conn, me, args)
    job = info["job"]
    step_id = conn.execute("""SELECT job_step_id FROM human_decisions WHERE id = %s::uuid""",
                           (info["open"]["decision_id"],)).fetchone()[0]
    conn.execute(
        """INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
           VALUES (%s, %s, 'send_back', %s, %s, %s)""",
        (job["id"], step_id, json.dumps({"instead_of": info["open"]["decision_id"],
                                         "note": "the person let the AI write again instead of editing"},
                                        sort_keys=True).encode(),
         me.user_id, via if via in ("web", "mcp", "panel") else "web"))
    append(conn, actor_kind="person", channel="web" if via == "web" else "mcp", action="playbook.use_ai",
           outcome="ok", user_id=me.user_id, job_id=job["id"], client_id=job["client_id"],
           reason="AI writes this try instead of the person")
    conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    return {"job_id": job["id"], "ai_writes": True}
