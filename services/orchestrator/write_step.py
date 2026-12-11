"""Step 12 Write, as the job engine runs it (04 step 12, §2.4, §14, §17; 02 §5.4 tasks, index one_writer_chain;
03 §5.4 claim rule 3; CLAUDE.md N1, N2, W1-W5, W13, §9.2 items 47, 66, 77, 93, 95, 107, 114, 118, 121, 128).
Register as STEP_DEFS["12"] = WriteStep().

The code half is pg.render (placeholders, numeral scan, lints, preview, playbook render); the job's data is read by
pg.render.load; each submission is checked by pg.render.submit.handle_draft (pg_submit_draft). This module runs the
writer chain, the tester and the gate.

Once G11 passed for the job's current locked version (step 11's row passed on that version and the issue ledger's
gate passes), per try of the whole document:

    1. ONE writer task chain per locked version: the parent `write_playbook` task (no input, parent_task_id NULL;
       the partial unique index one_writer_chain refuses a second live parent for the same job and version).
       Claiming it makes the claimer the chain owner (services/orchestrator/queue/claim.take_chain).
    2. The sections, one sub-task at a time and in order, each to the chain owner only (`chain_owner`; anyone
       else's claim is refused REFUSED_SECOND_WRITER) and each in a fresh session (`differ_session_from` = every
       earlier task of the chain): s1 … s11, then, only once G10b passed (sub-step 10b's row is done), `s12_intro`
       and one `s12_<solution_id>` per solution whose solution_test passed (none: no section-12 sub-task, code
       prints the fixed line), then the Solution panel (`write_panel`). Each is served the attacked findings and
       storyline with their caveats, the analyst's recommendations, actions and levers, the answers record, the
       metric catalogue, the playbook structure, the tested solutions, the fact-file excerpt and the outline of the
       sections already written (route claims_package / fact_sheet). The task's section travels in its
       independence group (`<job>/write/v<n>/<section_id>`): the server, never the AI, says what is written.
    3. When every section is accepted: the preview (pg.render.preview_text: numbers filled by code, parties as
       pseudonyms, never shown to a client) and the Solution panel filled the same way go to `write_test`
       (write_test@v2, test_findings.v1, standard) in a fresh session that differs from every writer session, a
       different person preferred, route rendered_text with the findings list; never the writer's drafts, basis or
       notes (ROUTES["12"]).
    4. Gate (§14.4 and the step-12 gate): every section passes pg.render.check_submission again on today's data,
       no section relies on a finding that changed since it was accepted, the preview fills with no problem, every
       caveat a person required is printed, and the tester's checklist is all ok with no blocking finding. Then the
       delivery files are rendered into storage under jobs/<job>/write/v<n>/out/: playbook.md (placeholders),
       playbook.filled.md, playbook.html, playbook.docx / playbook.pdf where pandoc / WeasyPrint exist (else
       render.json records "not rendered here", never faked), solution_panel.json and claims.json.
    5. A failed gate records the failing sections (each failing check names its `section`); the next try re-queues
       ONLY those plus any section relying on a changed finding, and keeps every other accepted section. The whole
       document is one try of the shared step-12/13 counter (`retry_limit.write`, 2; engine.py); a step-13 failure
       that names sections in its checks (`section`) re-queues those the same way. After the limit the step is
       escalated to a person (engine). It never passes while a section or the tester is open.
    6. A person's `reassign_writer` (pg_task_reassign with a person, recorded in human_decisions and listed for
       sign-off) is applied here: the old parent and its open sections are cancelled, a new parent is created for
       the new person (already theirs), finished sections are kept, and the rest come to the new person. It is
       allowed only once code has found the chain owner gone (`chain_owner_gone`, Task H): a section waits and the
       owner released it, or the owner has no human signal in `presence` for AWAY_HOURS. While the work is open
       (the engine's `while_open` hook) the step records that finding once per chain parent (audit
       `write.chain_owner_away`), so the job owner or an
       admin can act on it; the reason is carried into the decision and printed on the sign-off list.
    7. A new locked version (Task H, 04 §10.4 rule 4, items 93 and 95): the new chain takes over, from the last
       version that had a chain, every section that was done there and whose cited values did not change
       (`pg.render.carry`: the exact model rows behind every placeholder and claim cite, and the findings it relies
       on); only the others are written again.
    8. After the tries, a person may edit the text (`edit_text`, services/orchestrator/edit_text.py): while that
       decision is open, the sections the failed gate named wait for the person, never for the writer; then the
       tester and the gate run as for any try.

Defaults (owner can change): a tester finding that names no section (its record_ids hold section ids) re-queues
every section; checklist answers other than ok / not_applicable with no blocking finding re-queue every section;
the delivery title is "Turnaround playbook"; AWAY_HOURS = 2 (04 step 12 "Chain owner gone", item 95).
"""

from __future__ import annotations

import re

import json
import re
import tempfile
from datetime import date
from pathlib import Path

import psycopg

from pg.core.errors import TivorError
from pg.core.log import get_logger
from pg.diagnose.scope import GateError
from pg.render.load import FIXED_SECTIONS
from pg.render.submit import read_section, section_of, store_section
from services.orchestrator.analyse_step import (_current_version, _slices, fact_file_text, files_slice_text,
                                                metric_catalogue_text, not_received_lines, record_schema_text,
                                                schema_text)
from services.orchestrator.edit_text import editing
from services.orchestrator.engine import DONE, GateResult, StepCtx
from services.orchestrator.routes import tester_routes

log = get_logger(__name__)

NO_MODEL = "No locked model yet: step 8 has not built one, so the playbook cannot be written."
SECTION = dict(kind="write_playbook", role_class="worker", prompt_id="write_playbook", prompt_version="v6",
               schema_id="writer_playbook", schema_version="v2", model_tier="judgment", priority=200)
PANEL = dict(kind="write_panel", role_class="worker", prompt_id="write_panel", prompt_version="v4",
             schema_id="writer_panel", schema_version="v2", model_tier="judgment", priority=200)
TEST = dict(kind="write_test", role_class="tester", prompt_id="write_test", prompt_version="v2",
            schema_id="test_findings", schema_version="v1", model_tier="standard", priority=200)
WRITERS = ("write_playbook", "write_panel")
OPEN = ("queued", "claimed")
ACCEPTED = ("submitted", "accepted")
LIVE_PARENT = ("queued", "claimed", "submitted", "accepted")
TESTER_KEYS = ("every_sentence_backed", "caveats_kept", "assumptions_labelled", "actions_complete",
               "rec_follows_evidence", "rec_strongest", "rec_counter_evidence", "rec_options_neutral",
               "absence_claims_checked", "open_readings_contained", "no_assumption_in_headline", "periods_comparable",
               "against_and_change_shown", "never_break_rules_strong", "no_internal_ids", "only_passed_solutions",
               "no_selling_outside_s12", "s12_story_order")                                  # write_test@v2 [6]
# Reshape R12-1 (owner 2026-12-08: "cut AI where code covers"): the checklist keys whose risk code's own gate checks
# already cover (lints, lost-caveat and action checks above) never fail the gate on the tester's word alone; the
# tester's note goes to the sign-off list. Judgement keys fail only together with a blocking finding.
CODE_OWNED_KEYS = frozenset({"caveats_kept", "assumptions_labelled", "actions_complete", "absence_claims_checked",
                             "open_readings_contained", "no_assumption_in_headline", "no_internal_ids",
                             "only_passed_solutions", "no_selling_outside_s12", "s12_story_order"})
TITLE = "Turnaround playbook"
AWAY_HOURS = 2                     # 04 step 12 "Chain owner gone" (CLAUDE.md §9.2 item 95; default, owner can change)
RELEASED = ("released_limit", "released_stuck", "released_other")
CLIENT_DATA = ('<client_document kind="{kind}">', "</client_document>")


def _group(job_id: str, version: int, name: str) -> str:
    return f"{job_id}/write/v{version}/{name}"


def out_prefix(job_id: str, version: int) -> str:
    return f"jobs/{job_id}/write/v{version}/out"


VISUAL_COPY = "visual_copy"           # under out_prefix: never in render.json's delivered files


def signoff_key(job_id: str, version: int) -> str:
    """Task C3: the step-12 "Things to look at" items of the delivered render (read by the sign-off list)."""
    return f"{out_prefix(job_id, version)}/signoff_items.json"


# --- what the job holds ----------------------------------------------------------------------------------------

def _row_status(conn, job_id: str, step_no: int, sub: str | None = None) -> tuple[str | None, int | None]:
    row = conn.execute("""SELECT status::text, efm_version FROM job_steps WHERE job_id = %s AND step_no = %s
                            AND sub_step IS NOT DISTINCT FROM %s AND file_id IS NULL AND area_key IS NULL""",
                       (job_id, step_no, sub)).fetchone()
    return (row[0], row[1]) if row else (None, None)


def not_ready(conn, job_id: str, version: int) -> str | None:
    """Why the writer cannot start on this version (None = G11 passed on it)."""
    from services.orchestrator.attack_step import g11

    status, efm = _row_status(conn, job_id, 11)
    if status not in DONE or (efm is not None and efm != version):
        return f"Waiting for gate G11 (step 11) on locked version {version}."
    if status == "passed_marked":   # a person marked step 11 "Couldn't verify" (CLAUDE.md §9.2 item 55): its open
        return None                 # issues ship as known gaps on the sign-off list; the writer may start
    try:
        with conn.transaction():
            passed = g11(conn, job_id)["passed"]
    except (psycopg.Error, OSError, TivorError, GateError) as exc:     # a gate that cannot run waits
        log.error("step 12 could not read gate G11", extra={"job_id": job_id, "error": type(exc).__name__})
        return "Gate G11 could not be read. It will be read again on the next pass."
    return None if passed else f"Gate G11 has not passed on locked version {version}."


def s12_open(conn, job_id: str) -> bool:
    """Section 12 and the panel wait for G10b (sub-step 10b's row done); sections 1-11 do not."""
    return _row_status(conn, job_id, 10, "b")[0] in DONE


def chain_tasks(conn, job_id: str, version: int) -> list[dict]:
    rows = conn.execute(
        """SELECT id::text, kind, status::text, parent_task_id::text, chain_owner::text, independence_group,
                  created_at FROM tasks WHERE job_id = %s AND step_no = 12 AND efm_version = %s
           ORDER BY created_at, id""", (job_id, version)).fetchall()
    keys = ("id", "kind", "status", "parent", "owner", "group", "created_at")
    out = [dict(zip(keys, r)) for r in rows]
    for t in out:
        t["section"] = section_of(t["group"]) if t["parent"] else None
    return out


def live_parent(tasks: list[dict]) -> dict | None:
    return next((t for t in tasks if t["kind"] == "write_playbook" and t["parent"] is None
                 and t["status"] in LIVE_PARENT), None)


def redo_marks(conn, job_id: str) -> dict[str, tuple]:
    """Sections failed gates sent back: {section_id: (latest decided_at, notes of that gate)}, over every failed gate
    of step 12 and of step 13 (a step-13 failure comes back to step 12). "*" = every section. A section counts as
    written again only with a submission posted after its latest send-back."""
    marks: dict[str, tuple] = {}
    for checks, at in conn.execute(
            """SELECT g.checks, g.decided_at FROM gate_results g JOIN job_steps s ON s.id = g.job_step_id
               WHERE s.job_id = %s AND s.step_no IN (12, 13) AND s.sub_step IS NULL AND s.file_id IS NULL
                 AND s.area_key IS NULL AND g.passed = false ORDER BY g.decided_at""", (job_id,)).fetchall():
        notes: dict[str, list] = {}
        failed = [c for c in checks or [] if c.get("section") and not c.get("pass", False)]
        # Owner decision 2026-12-04: a failed tester checklist item ("tester:*", section "*") re-queues only the
        # sections the same gate's findings name, when it names any (tester_problems now writes it that way; this
        # reads gates recorded before the change the same way, without altering them).
        named = [c["section"] for c in failed if c["section"] != "*"]
        for c in failed:
            targets = ([s for s in dict.fromkeys(named)] if c["section"] == "*" and named
                       and str(c.get("check_id") or "").startswith("tester:") else [c["section"]])
            for sid in targets:
                notes.setdefault(sid, []).append(c.get("note") or c.get("check_id"))
        failed_keys = {str(c.get("check_id"))[7:] for c in failed if str(c.get("check_id") or "").startswith("tester:")}
        if failed_keys and set(notes) != {"*"}:
            # a failed checklist item whose backing findings were marked minor names those sections too, so the
            # rewrite reaches them (J-2026-41D95A 2026-12-05: caveats_kept failed on section 2's findings while only
            # sections 1 and 5 were re-queued; PROGRESS D175)
            for sid, ns in _tester_sections(conn, job_id, at, failed_keys).items():
                notes.setdefault(sid, []).extend(ns)
        if set(notes) == {"*"} and all(str(c.get("check_id") or "").startswith("tester:") for c in failed):
            # the tester failed a checklist item and named the sections only in its non-blocking findings (gates
            # recorded before tester_problems read those): re-queue only those sections, each with its findings
            # (J-2026-41D95A 2026-12-05; owner decision 2026-12-04 read the same way; PROGRESS D171)
            by_section = _tester_sections(conn, job_id, at)
            if by_section:
                notes = {sid: notes["*"] + ns for sid, ns in by_section.items()}
        for sid, ns in notes.items():
            marks[sid] = (at, ns)
    return marks


def _refusal_notes(conn, task_ids: list[str]) -> list[str]:
    """The server's reasons for this section's refused submissions since its last accepted one, so the next writer
    sees what was refused (the gate records only "submission refused"; J-2026-41D95A 2026-12-05, PROGRESS D171)."""
    if not task_ids:
        return []
    out: list[str] = []
    for (reasons,) in conn.execute("SELECT reasons FROM submissions WHERE task_id = ANY(%s::uuid[]) AND verdict::text "
                                   "= 'rejected' ORDER BY received_at", (task_ids,)).fetchall():
        for r in reasons or []:
            probs = ((r or {}).get("details") or {}).get("problems") or [r or {}]
            for p in probs:
                msg = f"refused before ({p.get('reason') or r.get('reason')}): {p.get('message') or r.get('message') or ''}"
                if msg not in out:
                    out.append(msg[:300])
    return out[:12]


SECTION_ID = re.compile(r"^(panel|s\d+[a-z0-9_]*)$")


def finding_notes(payload: dict | None, blocking: bool) -> dict[str, list[str]]:
    """{section: [the tester's finding texts]} for the findings that name a section in their record ids."""
    out: dict[str, list[str]] = {}
    for f in (payload or {}).get("findings") or []:
        if blocking != (f.get("severity") == "blocking"):
            continue
        for r in f.get("record_ids") or []:
            if SECTION_ID.match(str(r)):
                out.setdefault(r, []).append(f"tester ({f.get('severity')}, {f.get('kind')}): {f.get('text') or ''}")
    return out


# which checklist item a finding kind backs (the write_test brief's checklist keys)
FINDING_CHECK = {"lost_caveat": "caveats_kept", "period_mismatch": "periods_comparable",
                 "option_missing": "rec_options_neutral", "options_not_neutral": "rec_options_neutral",
                 "leading_wording": "rec_options_neutral", "unsupported_claim": "every_sentence_backed",
                 "absence_claim_false": "absence_claims_checked", "open_reading_used": "open_readings_contained"}


def _tester_sections(conn, job_id: str, at, only_checks: set[str] | None = None) -> dict[str, list[str]]:
    from services.orchestrator.queue.results import accepted_payload

    row = conn.execute("""SELECT id::text FROM tasks WHERE job_id = %s AND step_no = 12 AND kind = 'write_test'
                            AND status IN ('submitted', 'accepted') AND created_at <= %s
                          ORDER BY created_at DESC LIMIT 1""",
                       (job_id, at)).fetchone()
    if row is None:
        return {}
    try:
        payload = accepted_payload(conn, row[0])
    except (OSError, KeyError, ValueError):
        return {}
    if only_checks is not None:
        payload = dict(payload or {}, findings=[f for f in (payload or {}).get("findings") or []
                                                if FINDING_CHECK.get(str(f.get("kind"))) in only_checks])
    return finding_notes(payload, blocking=False)


def _record(conn, job_id: str, version: int, task_id: str) -> dict | None:
    try:
        return read_section(conn, job_id, version, task_id)
    except (OSError, KeyError, ValueError):
        return None


def section_states(conn, world, tasks: list[dict], order: list[str]) -> dict[str, dict]:
    """Per section: `done` (an accepted submission whose owner checks ran, newer than any send-back, relying on no
    changed finding), `open`, or `pending`; with the accepted record when done."""
    from pg.render.load import findings_fingerprint

    marks = redo_marks(conn, world.job_id)
    every = marks.get("*")
    out: dict[str, dict] = {}
    for sid in order:
        mine = [t for t in tasks if t["section"] == sid]
        if any(t["status"] in OPEN for t in mine):
            out[sid] = {"state": "open"}
            continue
        hits = [m for m in (marks.get(sid), every) if m]
        mark = max(m[0] for m in hits) if hits else None
        # a send-back that an accepted submission of this section already answered is not a problem to fix now
        # (J-2026-41D95A 2026-12-05: an old "*" gate's notes reached the panel writer after a later step-13 send-back)
        answered = max((t["created_at"] for t in mine if t["status"] in ACCEPTED), default=None)
        notes = [n for m in hits if answered is None or m[0] > answered for n in m[1]]
        notes += _refusal_notes(conn, [t["id"] for t in mine if t["status"] == "rejected"
                                       and (answered is None or t["created_at"] > answered)])
        state = {"state": "pending", "notes": notes}
        for t in reversed(mine):
            if t["status"] not in ACCEPTED or (mark is not None and t["created_at"] < mark):
                continue
            rec = _record(conn, world.job_id, world.version, t["id"])
            if rec is None:
                state["notes"] = notes + ["the section's owner checks did not run"]
                break
            if rec["findings_fingerprint"] != findings_fingerprint(world, rec["finding_refs"]):
                state = {"state": "pending", "notes": notes + ["a finding this section relies on changed"],
                         "changed": True}
                break
            state = {"state": "done", "record": rec, "task_id": t["id"]}
            break
        out[sid] = state
    return out


def locked_sections(tasks: list[dict], states: dict[str, dict], testers: list[dict]) -> frozenset[str]:
    """Reshape R12-2: sections that already passed a check unchanged. A done section whose accepted submission is
    older than the latest accepted check (`testers[-1]`) was read by it and not written since. The next check is told
    to judge only the other sections (and how they fit the locked ones); any blocking finding still fails the gate.
    Before the first check nothing is locked."""
    if not testers:
        return frozenset()
    before = testers[-1].get("created_at")
    if before is None:
        return frozenset()
    made = {t["id"]: t["created_at"] for t in tasks}
    return frozenset(sid for sid, st in states.items()
                     if st.get("state") == "done" and made.get(st.get("task_id")) is not None
                     and made[st["task_id"]] < before)


def section_order(world, open12: bool) -> list[str]:
    order = list(FIXED_SECTIONS)
    if not open12:
        return order
    tested = world.tested_solutions()
    if tested:
        order += ["s12_intro"] + [f"s12_{sid}" for sid in tested]
    return order + ["panel"]


# --- the chain owner gone (04 step 12; item 95) ---------------------------------------------------------------

def chain_owner_gone(conn, job_id: str, version: int | None = None) -> dict | None:
    """Code's finding that the writer chain's owner is gone (04 step 12 "Chain owner gone"): the live chain of the
    version (default: the latest version with a chain) has a section waiting, and either the owner released that
    section (its last lease ended released_*) or the owner's last human signal (table `presence`) is older than
    AWAY_HOURS, or there is none. Returns {"owner", "parent", "why": "released" | "away", "note"} or None."""
    if version is None:
        row = conn.execute("""SELECT max(efm_version) FROM tasks WHERE job_id = %s AND step_no = 12
                                AND kind = 'write_playbook' AND parent_task_id IS NULL""", (job_id,)).fetchone()
        version = row[0] if row else None
        if version is None:
            return None
    tasks = chain_tasks(conn, job_id, version)
    parent = live_parent(tasks)
    if parent is None or parent["owner"] is None:
        return None
    lapsed = {r[0] for r in conn.execute(           # claimed, but the claim's lease ran out (03 §5.5)
        """SELECT task_id::text FROM leases WHERE task_id = ANY(%s::uuid[]) AND ended_at IS NULL
             AND expires_at < now()""", ([t["id"] for t in tasks],)).fetchall()}
    waiting = [t for t in tasks if t["parent"] == parent["id"]
               and (t["status"] == "queued" or (t["status"] == "claimed" and t["id"] in lapsed))]
    if not waiting:
        return None
    last = conn.execute("""SELECT l.end_reason FROM leases l WHERE l.task_id = ANY(%s::uuid[]) AND l.user_id = %s
                           ORDER BY l.claimed_at DESC LIMIT 1""",
                        ([t["id"] for t in waiting], parent["owner"])).fetchone()
    base = {"owner": parent["owner"], "parent": parent["id"]}
    if last and last[0] in RELEASED:
        return dict(base, why="released", note="the writer released the writing")
    seen = conn.execute("""SELECT last_human_signal_at < now() - make_interval(hours => %s) FROM presence
                           WHERE user_id = %s""", (AWAY_HOURS, parent["owner"])).fetchone()
    if seen is None or seen[0]:
        return dict(base, why="away", note=f"the writer had not been seen for over {AWAY_HOURS} hours while "
                                           "sections waited")
    return None


def record_owner_gone(conn, job: dict, version: int) -> dict | None:
    """Record code's finding once per chain parent (audit `write.chain_owner_away`) so the job owner or an admin can
    hand the chain over; NOTIFY job_changed the first time."""
    from pg.audit import append

    gone = chain_owner_gone(conn, job["id"], version)
    if gone is None:
        return None
    tag = f"chain {gone['parent']}: "
    seen = conn.execute("""SELECT 1 FROM audit_events WHERE job_id = %s AND action = 'write.chain_owner_away'
                             AND reason LIKE %s LIMIT 1""", (job["id"], tag + "%")).fetchone()
    if seen is None:
        append(conn, actor_kind="code", channel="code", action="write.chain_owner_away", outcome="ok",
               job_id=job["id"], client_id=job["client_id"], reason=tag + gone["note"])
        conn.execute("SELECT pg_notify('job_changed', %s)", (job["id"],))
    return gone


# --- the inputs (03 §6.4: claims_package and fact_sheet for the writer; rendered_text for the tester) ------------

def proof_refs(world, evidence) -> tuple[list[str], list[str]]:
    """(the proof items served to the writer and tester, the file proofs left out) of one recommendation (gap 2,
    owner 2026-11-23). A metric proof is served as its id; a file proof (a frozen record id, or a locator object with
    its file_id) is served as the exact {{src:<file_id>:<place>}} code built from the frozen record's locator, so the
    writer copies it. A file proof with no usable place is left out (and listed for sign-off), never guessed."""
    from pg.render import sources as SR

    served: list[str] = []
    left_out: list[str] = []
    places = getattr(world, "proof_sources", None) or {}
    for e in evidence or []:
        ref = e.get("ref")
        if e.get("kind") != "file_locator":
            served.append(str(ref))
            continue
        ph = (SR.src_placeholder(ref.get("file_id"), ref) if isinstance(ref, dict) else places.get(str(ref)))
        if ph:
            served.append(ph)
        else:
            left_out.append(json.dumps(ref, sort_keys=True) if isinstance(ref, dict) else str(ref))
    return served, left_out


def proofs_left_out(world) -> list[dict]:
    """Gap 2: one sign-off item (04 §16, group final_checks) per recommendation with file proofs left out of the
    writer's inputs because their place cannot be linked."""
    words = str(world.job.copy.get("proof_place_signoff") or "")
    places = world.job.copy.get("proof_place_signoff_places") or {}
    out = []
    for r in world.recommendations:
        _, left = proof_refs(world, (r.get("recommendation") or {}).get("evidence"))
        if left:
            out.append({"group": "final_checks", "check_id": "proof_place", "section": None,
                        "text": words.replace("‹rec›", str(r["rec_id"])).replace("‹n›", str(len(left)))
                        .replace("‹places›", str(places.get("one" if len(left) == 1 else "many") or ""))})
    return out


def _render(world, text: str) -> str:
    from pg.diagnose.placeholders import render

    try:
        return render(text or "", world.pgjob.locked_model(), mode="ai", aliases=world.pgjob.aliases(),
                      defs=world.pgjob.display_definition)       # the product registry, never Diagnose's copy
    except (KeyError, ValueError, TypeError) as exc:
        return f"[could not be filled: {type(exc).__name__}]"


def answers_text(conn, job_id: str) -> str:
    lines = ["Answers record (each question: status, the option applied, our recommended option):"]
    try:
        with conn.transaction():
            rows = conn.execute(
                """SELECT q.ordinal, q.kind, q.status, q.answer, q.conservative_option,
                          (SELECT r.option_id FROM recommendations r WHERE r.subject_type = 'question'
                             AND r.subject_id = q.id AND r.status = 'shown' LIMIT 1)
                   FROM questions q WHERE q.job_id = %s AND q.status <> 'draft' ORDER BY q.ordinal""",
                (job_id,)).fetchall()
    except psycopg.Error as exc:
        log.error("step 12 could not read the answers record", extra={"job_id": job_id, "error": type(exc).__name__})
        return "\n".join(lines + ["(the answers record could not be read; ask the job owner)"])
    for n, kind, status, answer, safe, rec in rows:
        applied = answer if status == "answered" else f"skipped, the cautious option {safe.strip()} applied"
        lines.append(f"question {n} ({kind}) | {status} | applied: {applied} | we recommended: {rec or 'none shown'}")
    if len(lines) == 1:
        lines.append("(no question was asked)")
    return "\n".join(lines)


def chain_text(conn, world) -> str:
    """The writer chain's shared inputs (write_playbook@v5 [3])."""
    from pg.render.document import section_titles

    lines = [f"Writer inputs for locked version {world.version}. Every figure is a placeholder; cite findings by "
             "their id (F…) or by the figures they cite.", "", "Storyline:"]
    lines += [f"- {s}" for s in world.storyline] or ["(none given)"]
    lines += ["", "Attacked findings (id | tag | wording with placeholders | cites):"]
    lines += [f"{f['finding_id']} | {f.get('tag')} | {f.get('claim_template_with_placeholders')} | "
              f"{', '.join(f.get('cites') or [])}" for f in world.findings]
    lines += ["", "Caveats a person required (carry each with its finding):"]
    lines += [f"{c['claim_id']} | {c['text']}" for c in world.caveats] or ["(none)"]
    lines += ["", "The analyst's recommendations (rec id | subject | strength | recommended option | why | proof | "
              "against this | what would change it):"]
    for r in world.recommendations:
        b = r.get("recommendation") or {}
        lines.append(" | ".join([r["rec_id"], str(r.get("subject")), str(b.get("strength")),
                                 str(b.get("recommended_option_key")), b.get("reasoning_tpl") or "",
                                 ", ".join(proof_refs(world, b.get("evidence"))[0]),
                                 b.get("counter_evidence_tpl") or "", b.get("would_change_if_tpl") or ""]))
    lines += ["", "The analyst's actions (action id | owner role | target metric | by):"]
    lines += [f"{a.get('action_id')} | {a.get('owner_role')} | {a.get('target_metric')} | {a.get('by')}"
              for a in world.actions] or ["(none)"]
    lines += ["", "Levers (lever id | action | metric | target basis | target):"]
    lines += [f"{v.get('lever_id')} | {v.get('action_id')} | {v.get('metric_ref')} | {v.get('target_basis')} | "
              f"{v.get('target_ref')}" for v in world.levers] or ["(none)"]
    lines += ["", answers_text(conn, world.job_id), "",
              metric_catalogue_text(dict(world.job.model), world.version, with_not_measurable=True,
                                    names={k: str(d.get("display_name")) for k, d in world.job.metric_defs.items()
                                           if d.get("display_name")}), "",
              "Placeholders: {{m:<metric_id>@<period_id>}}, {{t:<table_id>@<period_id>}}, {{f:<fact_id>}}, "
              "{{x:<check>@<period_id>}}, {{p:<party_key>}}, {{src:<file_id>:<place>}} (copy it from the proof as "
              "given), {{block:target_and_date:<action_id>}}, "
              "{{block:turnaround}}; section 12 only: the parts listed in your brief (04 §14.2).", "",
              "Playbook structure (section id | title):"]
    lines += [f"{k} | {v}" for k, v in section_titles(world.job.copy).items() if k != "s2a"]
    lines += ["s2a is printed by code from the tested forecasts: never write it.", "",
              "Solutions served (solution id | test verdict | name | tested story, placeholders only):"]
    for sid, s in world.solutions.items():
        story = json.dumps((s.get("story") or {}).get("story") or {}, sort_keys=True, ensure_ascii=False)
        lines.append(f"{sid} | {_solution_state(s)}{'' if s['verdict'] == 'pass' else ': write nothing for it'} | "
                     f"{s.get('name') or '-'} | {story if s['verdict'] == 'pass' else '-'}")
    if not world.solutions:
        lines.append("(none: there is no section 12 to write; code prints a fixed line)")
    lines += ["", recheck_text(conn, world.job_id)]
    return "\n".join(lines)


def _solution_state(s: dict) -> str:
    """The served solution's state in words: a pass, a tested manual_only choice (10 §4.5: no software suggested,
    nothing in section 12), or not passed."""
    if s["verdict"] == "pass":
        return "pass"
    return "manual_only (no software suggested for this problem)" if s.get("manual_only") else "did not pass"


def recheck_text(conn, job_id: str) -> str:
    """write_playbook@v5 [3] (change request 2026-11-22 A-4, A-9, H-9; owner approved v5 2026-12-02): on a quarterly
    re-check job, the flag, the earlier job's code and section 1a exactly as code prints it; else the flag alone."""
    from pg.rediagnosis.view import since_last_time
    from pg.render.document import section_1a_markdown

    view = since_last_time(conn, job_id)
    if view is None:
        return "is_recheck: no"
    code = conn.execute("SELECT code FROM jobs WHERE id = %s", (view["baseline_job_id"],)).fetchone()
    return "\n".join(["is_recheck: yes", f"Earlier job: {code[0] if code else view['baseline_job_id']}",
                      "Section 1a \"Since last time\" as code printed it (read it; never rewrite or repeat it; it "
                      "comes before your section 1):", "", section_1a_markdown(view)])


def _outline(record: dict) -> str:
    md = record["markdown_with_placeholders"]
    heads = [ln.strip() for ln in md.splitlines() if ln.lstrip().startswith("#")]
    body = next((ln.strip() for ln in md.splitlines() if ln.strip() and not ln.lstrip().startswith("#")), "")
    return f"{' / '.join(heads) or '(no heading)'} | {body[:200]}"


def task_line(sid: str, order: list[str], states: dict[str, dict], world) -> str:
    from pg.render.document import section_titles

    titles = section_titles(world.job.copy)
    title = ("Solution panel (top of the dashboard)" if sid == "panel" else titles.get(sid) or
             (titles["s12"] + (" — opening" if sid == "s12_intro" else f" — solution {sid[4:]}")))
    lines = [f"Your section: {sid} ({title}). Write only this section; set section_id to \"{sid}\"."]
    before = [s for s in order if s != sid and states.get(s, {}).get("state") == "done"
              and (sid == "panel" or order.index(s) < order.index(sid))]
    lines.append("Outline of the sections already written (headings | first line, as written):")
    lines += [f"- {s}: {_outline(states[s]['record'])}" for s in before] or ["(none yet)"]
    notes = states.get(sid, {}).get("notes") or []
    if notes:
        lines.append("Problems to fix from the last try of this section:")
        lines += [f"- {n}" for n in notes]
    return "\n".join(lines)


def pay_run_sections(caveat: dict, order: list[str], states: dict[str, dict]) -> list[str]:
    """X-21: the sections that print a payroll figure of the caveat's year (any format modifier)."""
    return [s for s in order if s != "panel" and any(
        re.search(re.escape(f) + r"[}|]", states[s]["record"]["markdown_with_placeholders"]) for f in caveat["figures"])]


def tester_text(world) -> str:
    lines = ["The findings list (attacked findings, numbers filled by code) with the caveats a person required:"]
    lines += [f"{f['finding_id']} ({f.get('tag')}): {_render(world, f.get('claim_template_with_placeholders'))}"
              for f in world.findings]
    lines += [f"caveat for {c['claim_id']}: {c['text']}" for c in world.caveats]
    lines += ["", "The analyst's recommendations with their code-confirmed proof:"]
    for r in world.recommendations:
        b = r.get("recommendation") or {}
        lines.append(f"{r['rec_id']} ({r.get('subject')}): {b.get('strength')}; why: {_render(world, b.get('reasoning_tpl'))}"
                     f"; proof: {', '.join(_render(world, x) for x in proof_refs(world, b.get('evidence'))[0])}"
                     f"; against this: {_render(world, b.get('counter_evidence_tpl'))}"
                     f"; what would change it: {_render(world, b.get('would_change_if_tpl'))}")
    lines += ["", "The analyst's actions (action | owner role | target metric | by):"]
    lines += [f"{a.get('action_id')} | {a.get('owner_role')} | {a.get('target_metric')} | {a.get('by')}"
              for a in world.actions] or ["(none)"]
    lines += ["", "Each served solution's solution_test verdict:"]
    lines += [f"{sid}: {_solution_state(s)}" for sid, s in world.solutions.items()]
    lines += ["(no solution served)"] if not world.solutions else []
    lines += ["", "In findings, name the section(s) a finding is about in record_ids (for example s4 or panel)."]
    return "\n".join(lines)


# --- the step ---------------------------------------------------------------------------------------------------

def absences_text(world) -> str:
    """D127 default (owner can change): the writer is served what an absence claim must cite (04 §12.3, SCHEMAS
    §11.5): the files list's "Not received" line and the record field names, in the same words write_test and
    step 10 receive them, from what load_world loaded (pg.analysis.step10_data)."""
    return "\n".join(not_received_lines(list(getattr(world, "not_received_items", None) or []))
                     + ["", schema_text(dict(getattr(world, "record_schema", None) or {}))])


def writer_rules_text(world) -> str:
    """The rules pg.render.check_submission (and step 13's S-7) refuse a section for that no other input stated, with
    the ids they accept, served to every writer sub-task so a try is not lost learning them from a refusal (steps 12
    and 13 share two tries). J-2026-41D95A, 2026-12-03, as analyse_step.SERVER_RULES and
    solutions_step.wording_rules_text: the brief named the main period, the owner's P/L rule and the check
    placeholders, but no input gave the period, the periods or the check ids, nor the word lists code refuses."""
    from pg.diagnose.locked_view import LockedView
    from pg.prescribe.dashboard_spec import SELLING_TERMS
    from pg.prescribe.radar import BANNED_WORDS
    from pg.prescribe.solutions import AGENT, HYPE, PROBLEM_WORDS_EXEMPT, SELLING, STAFF
    from pg.render.crosscheck import selling_terms
    from pg.render.lints import GLOSSARY, SELLING_1_11, VAGUE_NOUNS, writer_rules
    from pg.render.placeholders import parse

    model = dict(world.job.model)
    cal = world.job.calendar
    main = LockedView(model, country=cal.country, fy_start_month=cal.fy_start_month,
                      fy_week_end=cal.fy_week_end).main_period()
    rule = writer_rules()["owner_formula"]
    own, std = rule["metric"], rule["standard_metric"]
    own_periods = sorted({m["period"] for m in model.get("metrics") or [] if m.get("id") == own
                          and m.get("status") != "not_measurable" and m.get("value") is not None})
    flagged = sorted({str(c["period"]) for c in model.get("caveats") or []
                      if c.get("kind") == rule["conflict_caveat"] and c.get("period")})
    checks = sorted(f"{x.get('id')}@{x.get('period')} | {x.get('result')}" for x in model.get("xtests") or []
                    if parse(f"{{{{x:{x.get('id')}@{x.get('period')}}}}}")[0])

    def lower(words) -> list[str]:
        return sorted({str(w).lower() for w in words})

    fixed = lower(SELLING_1_11 + tuple(selling_terms()))
    panel = lower(SELLING_1_11 + tuple(selling_terms()) + SELLING_TERMS)
    s12 = [w for w in lower(SELLING) if w not in PROBLEM_WORDS_EXEMPT]
    plain = lower(w for w in BANNED_WORDS if w not in AGENT and w not in HYPE)
    lines = ["Rules the server checks on every section (each breach refuses the section; the whole document has two "
             "tries, shared with the final checks):"]
    lines.append(f"- Main period: {main} (the latest full fiscal year in these records). Use it for "
                 "{{t:projection_<solution_id>@<period_id>}}. Never write a change from a full year to a part year or "
                 "a quarter; compare year with year and quarter with quarter." if main else
                 "- Main period: none (the model declares no fiscal year).")
    lines.append("- No digits and no number words in the text, figures only through placeholders: never zero, one, "
                 "two, three ... nineteen, twenty, thirty ... ninety, hundred, thousand, million, billion, lakh, "
                 "crore, dozen, percent, per cent, half, halved, double, doubled, triple, tripled, twice, thrice, nor "
                 "'a third of' or 'a quarter of' (write both, a pair, several, more than once, repeated, a part of). "
                 "'one of', 'no one', 'anyone' and 'the first quarter of {{m:…}}' are fine.")
    lines.append("- No ids in the prose: never X-<n>, F<n>, R-<n>, Q-<n>, M<n>, 'option A', a gate id or a task id. "
                 "Ids go only in claims[].cites and the ref fields.")
    # J-2026-41D95A 2026-12-05: writers cited recommendation ids (R_DUP) and made-up ids (F-0002) in claims[].cites
    # and lost the try; say which ids a cite takes and what a recommendation's sentences cite instead (PROGRESS D171)
    found = ", ".join(sorted(str(f.get("finding_id")) for f in world.findings if f.get("finding_id")))
    lines.append(f"- claims[].cites takes only finding ids exactly as served ({found or 'none'}), m:<metric_id>@<period_id>, "
                 "x:<check id>@<period_id> and a client fact as f:<its code> (for example f:F-0002, never the bare "
                 "F-0002 the findings list). A recommendation id is never a cite: a sentence about a "
                 "recommendation cites the findings and figures it rests on:")
    for r in world.recommendations:
        proof = [e.get("ref") for e in (r.get("recommendation") or {}).get("evidence") or [] if e.get("ref")]
        lines.append(f"  - {r['rec_id']}: cite {', '.join(list(r.get('finding_ids') or []) + proof) or 'its findings'}")
    # J-2026-41D95A 2026-12-07: each section's writer chose its own option set and order for the same choice, so the
    # tester failed every try on rec_options_neutral; give every writer the analyst's options in one fixed order
    # (leave-as-is first, the recommended option last) to list wherever that choice is shown (PROGRESS D176)
    lines.append("- Wherever a choice below is shown, list exactly these options, in this order, worded as here (a "
                 "lever its finding names differently is worded as the finding names it), each with one effect and "
                 "one downside; add no option and drop none:")
    for r in world.recommendations:
        opts = list(r.get("options") or [])
        rec_key = (r.get("recommendation") or {}).get("recommended_option_key")
        last = [o for o in opts if o.get("option_key") == rec_key]
        first = [o for o in opts if o.get("option_key") == "dont" and o not in last]
        middle = [o for o in opts if o not in first and o not in last]
        ordered = first + middle + last
        if ordered:
            lines.append(f"  - {r.get('subject', r['rec_id']).split(':')[-1]}: " + "; ".join(
                f"({i}) {o.get('label')}" + (" (recommended)" if o in last else "") for i, o in enumerate(ordered, 1)))
    # J-2026-41D95A 2026-12-05: the playbook tester failed four tries on the same consistency points across
    # sections; each rewriter saw only its own section, so state the document-wide conventions once (PROGRESS D173)
    lines += ["- The same in every section (the tester compares sections with each other):",
              "  - A choice's options are listed in the same order wherever the choice appears, the recommended "
              "option last, with the same options each time (include leaving things as they are wherever the "
              "choice is shown). Every option gets one effect and one downside in the same pattern; none gets only "
              "a rebuttal.",
              "  - A recommended option is worded the same in every section and names the records it means (for "
              "example the profit and loss statement, the sales register and supplier bills), never 'the wider "
              "records'.",
              "  - Write a money placeholder without |fmt=: code picks the format, so one figure prints the same "
              "everywhere.",
              "  - A caveat a finding or the review carries goes with that point wherever the point is made, "
              "the Solution panel's 'What went wrong' bullets included.",
              "  - When a year in the records covers a shorter span than the main year, never compare the two: no "
              "rise, fall, 'no fall', 'against' or 'versus' between them. Give the main-year figure, and if the "
              "shorter year's figure is shown at all, say it is for reference only because that year covers a "
              "shorter span (the server refuses a sentence whose direction the figures do not support).",
              "  - Keep every action's layout exactly: its heading '#### <the action> (owner: <the owner role>)', "
              "then {{block:target_and_date:<action id>}} alone on its own line with no words before or after it "
              "on that line (no 'Target and date' label). {{block:turnaround}} goes only in the Solution panel, "
              "alone on its line. Code prints both blocks.",
              "  - When an action has no set target, write after its block exactly: 'The <the owner role in its "
              "heading> sets the target level and date at review.' (for example 'The accounts person sets the target "
              "level and date at review.'). Never claim the action names a target or what it aims to move, and "
              "never name a different person than the heading's owner.",
              "  - When a ranking (for example 'the largest named use of cash') rests on assumed labels, say so in "
              "the same sentence every time the ranking is stated. A review caveat on a recommendation goes with it "
              "in every bottom line too.",
              "  - Name a lever the way its finding names it (if the finding says cap, write cap, not stop), and "
              "rank actions in the bottom line only as the strengths rank them.",
              # D180 (J-2026-41D95A, 2026-12-07): writers kept saying 'the related party also paid in' beside a nil
              # money-from-the-related-party figure, the Solution panel led with a weak step, and 'What would change
              # this' paraphrased the analyst's condition; each failed the tester in several rounds.
              "  - A figure can be nil (zero). Before saying money came in or went out a certain way, check that its "
              "figure is not nil; for a nil figure write that none came in (or went out) that way, never that it "
              "'also paid in', 'came in' or 'was received'.",
              "  - The Solution panel's bottom line leads with the same strongest step as section 1's bottom line "
              "(the step of highest strength), never a weaker one.",
              "  - In 'What would change this', use the condition exactly as the analyst's recommendation states it "
              "(for example 'shows no fall in profit'), never a looser paraphrase such as 'earns a sound profit'.",
              "  - Code's target line may read that the target and date are set at review. Then, in a separate "
              "sentence of your own after the block (tagged and cited like any other), say the actions name what "
              "they aim to move and the owner sets the level and date at review; in the roadmap, one such sentence "
              "says the quarters are filled in once those dates are set."]
    lines.append("- Each sentence with {{m:<metric_id>@<period_id>}} names that metric by its name in the metric "
                 "catalogue (any case); in the middle of a sentence write that name in lower case. Never "
                 f"{', '.join(VAGUE_NOUNS)} without a placeholder or a metric name in the same sentence. Explain each "
                 f"of these the first time a section uses it, in that sentence (in brackets or after a dash): "
                 f"{', '.join(GLOSSARY)}.")
    lines.append(f"- Sections 1 to 11, never these words: {', '.join(fixed)}. The Solution panel, never these: "
                 f"{', '.join(panel)} (naming a record such as the purchase register is fine in sections 1 to 11, "
                 "never in the panel).")
    lines.append(f"- Section 12's own text, never: {', '.join(s12)} (before {{{{block:solution_recommendation:…}}}} "
                 f"{', '.join(sorted(PROBLEM_WORDS_EXEMPT))} may describe the problem); never "
                 f"{', '.join(lower(HYPE))} (write would or could); never {', '.join(lower(STAFF))} (say hours freed); "
                 f"never {', '.join(lower(AGENT))} (say AI assistant); never {', '.join(plain)}.")
    lines.append(f"- Owner's own P/L (R-103): a section citing {', '.join(rule['profit_metrics'])} for a period also "
                 f"cites {{{{m:{own}@<that period>}}}} where it has a figure. Periods where it has one: "
                 f"{', '.join(own_periods) or f'none (it is not measurable here, so do not cite {own})'}."
                 + (f" Where the model flags it as differing from {std} ({', '.join(flagged)}), one sentence cites "
                    f"both {{{{m:{own}@<period>}}}} and {{{{m:{std}@<period>}}}}." if flagged else ""))
    lines += ["- Checks of the locked model (cite as {{x:<check id>@<period_id>}} and x:<check id>@<period_id>; only "
              "these; check id@period | result):"] + ([f"  {c}" for c in checks] or ["  (none)"])
    return "\n".join(lines)



def _parallel_write_jobs() -> set[str]:
    """PG_PARALLEL_WRITE_JOBS (comma-separated job ids), from the environment or, for an engine started before the
    setting was added, from the repo's .env."""
    import os
    from pathlib import Path
    raw = os.environ.get("PG_PARALLEL_WRITE_JOBS")
    if raw is None:
        env = Path(__file__).resolve().parents[2] / ".env"
        raw = next((ln.split("=", 1)[1] for ln in env.read_text(encoding="utf-8").splitlines()
                    if ln.startswith("PG_PARALLEL_WRITE_JOBS=")), "") if env.exists() else ""
    return {j.strip() for j in raw.split(",") if j.strip()}

class WriteStep:
    key = "12"

    @staticmethod
    def _world(ctx: StepCtx, version: int):
        from pg.render.load import load_world
        try:
            with ctx.conn.transaction():
                return load_world(ctx.conn, ctx.job["id"], version)
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 12 could not read the job", extra={"job_id": ctx.job["id"], "efm_version": version,
                                                               "error": type(exc).__name__, "detail": str(exc)[:300]})
            return None

    # --- reassign_writer (04 step 12 "Chain owner gone") ----------------------------------------------------------
    def apply_reassign(self, ctx: StepCtx, version: int) -> list[str]:
        """Apply every recorded `reassign_writer` decision once: cancel the old parent and its open sections, create
        a new parent owned by the new person, keep the finished sections. Returns the decision ids applied."""
        from pg.audit import append
        from services.orchestrator.queue import post_task

        conn, job_id = ctx.conn, ctx.job["id"]
        done = {r[0].split(" ", 2)[1].rstrip(":") for r in conn.execute(
            """SELECT reason FROM audit_events WHERE job_id = %s AND action = 'write.chain_reassigned'
                 AND reason LIKE 'decision %%'""", (job_id,)).fetchall()}
        applied = []
        for did, payload in conn.execute(
                """SELECT d.id::text, d.payload_enc FROM human_decisions d JOIN job_steps s ON s.id = d.job_step_id
                   WHERE d.job_id = %s AND d.kind = 'reassign_writer' AND s.step_no = 12
                   ORDER BY d.decided_at, d.id""", (job_id,)).fetchall():
            if did in done:
                continue
            to_user = json.loads(bytes(payload)).get("to_user")
            tasks = chain_tasks(conn, job_id, version)
            old = live_parent(tasks)
            note = "nothing to hand over on this version"
            if old is not None and to_user:
                for t in tasks:
                    if t["parent"] == old["id"] and t["status"] in OPEN:
                        conn.execute("UPDATE leases SET ended_at = now(), end_reason = 'reassigned' "
                                     "WHERE task_id = %s AND ended_at IS NULL", (t["id"],))
                        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE id = %s", (t["id"],))
                conn.execute("UPDATE tasks SET status = 'cancelled' WHERE id = %s", (old["id"],))
                new = post_task(conn, job_id=job_id, step_no=12, input_slice_ids=[], efm_version=version,
                                independence_group=_group(job_id, version, "chain"), **SECTION)
                conn.execute("UPDATE tasks SET chain_owner = %s, status = 'accepted' WHERE id = %s", (to_user, new))
                kept = sum(1 for t in tasks if t["section"] and t["status"] in ACCEPTED)
                note = f"the writing chain was handed to another writer; {kept} finished section(s) kept"
            append(conn, actor_kind="code", channel="code", action="write.chain_reassigned", outcome="ok",
                   job_id=job_id, client_id=ctx.job["client_id"], reason=f"decision {did}: {note}")
            applied.append(did)
        return applied

    # --- carry unchanged sections to a new locked version (Task H; 04 §10.4 rule 4; items 93, 95) -------------------
    def carry_sections(self, ctx: StepCtx, world, parent: dict, tasks: list[dict], order: list[str]) -> list[str]:
        """Take over, from the last earlier version that had a chain, every section of `order` that has no task on
        this version yet, was done there, and whose cited values and findings did not change. A carried section is a
        task of this version's chain (accepted, owned by the chain owner, served the inputs it was written from) with
        its record copied to this version; the gate checks it again like any other. Returns the carried section ids."""
        from pg.audit import append
        from pg.render.carry import changed_cites
        from pg.render.load import findings_fingerprint
        from services.orchestrator.queue import post_task

        conn, job_id = ctx.conn, ctx.job["id"]
        have = {t["section"] for t in tasks if t["section"]}
        todo = [sid for sid in order if sid not in have]
        if not todo:
            return []
        prev = conn.execute(
            """SELECT max(efm_version) FROM tasks WHERE job_id = %s AND step_no = 12 AND parent_task_id IS NOT NULL
                 AND kind = ANY(%s) AND status = ANY(%s::task_status_t[]) AND efm_version < %s""",
            (job_id, list(WRITERS), list(ACCEPTED), world.version)).fetchone()[0]
        if prev is None:
            return []
        old = self._world(ctx, prev)
        if old is None:                                    # the earlier version cannot be read: write it all again
            return []
        old_tasks = chain_tasks(conn, job_id, prev)
        states = section_states(conn, old, old_tasks, todo)
        cites_of = {f["finding_id"]: list(f.get("cites") or []) for f in world.findings + old.findings}
        carried = []
        for sid in todo:
            st = states.get(sid) or {}
            if st.get("state") != "done":
                continue
            rec = st["record"]
            refs = list(rec.get("finding_refs") or [])
            probe = dict(rec, claims=list(rec.get("claims") or [])
                         + [{"cites": cites_of.get(r, [])} for r in refs])     # and the figures its findings cite
            if changed_cites(probe, old.job, world.job):
                continue
            if findings_fingerprint(world, refs) != findings_fingerprint(old, refs):
                continue
            served = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s",
                                  (st["task_id"],)).fetchone()[0]
            new = post_task(conn, job_id=job_id, step_no=12, input_slice_ids=served or [], efm_version=world.version,
                            independence_group=_group(job_id, world.version, sid), chain_owner=parent["owner"],
                            parent_task_id=parent["id"], **(PANEL if sid == "panel" else SECTION))
            conn.execute("UPDATE tasks SET status = 'accepted' WHERE id = %s", (new,))
            body = dict(rec, task_id=new, efm_version=world.version, carried_from=st["task_id"],
                        findings_fingerprint=findings_fingerprint(world, refs))
            store_section(conn, job_id, world.version, new, body)
            append(conn, actor_kind="code", channel="code", action="write.section_carried", outcome="ok",
                   job_id=job_id, client_id=ctx.job["client_id"], task_id=new,
                   reason=f"section {sid}: unchanged from locked version {prev} to {world.version}")
            carried.append(sid)
        return carried

    # --- the work ---------------------------------------------------------------------------------------------------
    def _section_spec(self, ctx: StepCtx, world, sid: str, parent: dict, tasks: list[dict], order: list[str],
                      states: dict[str, dict]) -> dict:
        conn, job_id = ctx.conn, ctx.job["id"]
        inputs = (_slices(conn, job_id, "claims_package", "claims_package", chain_text(conn, world))
                  + _slices(conn, job_id, "fact_sheet", "fact_sheet", fact_file_text(conn, ctx.job["client_id"]))
                  + _slices(conn, job_id, "claims_package", "claims_package", absences_text(world))
                  + _slices(conn, job_id, "claims_package", "claims_package", writer_rules_text(world))
                  + _slices(conn, job_id, "claims_package", "claims_package", task_line(sid, order, states, world)))
        earlier = [t["id"] for t in tasks if t["kind"] in WRITERS]
        return dict(PANEL if sid == "panel" else SECTION, input_slice_ids=inputs, efm_version=world.version,
                    independence_group=_group(job_id, world.version, sid), chain_owner=parent["owner"],
                    parent_task_id=parent["id"], differ_session_from=earlier)

    def _tester_spec(self, ctx: StepCtx, world, tasks: list[dict], states: dict[str, dict]) -> dict | None:
        import pg.render as R

        conn, job_id = ctx.conn, ctx.job["id"]
        sections = {sid: st["record"]["markdown_with_placeholders"] for sid, st in states.items() if sid != "panel"}
        preview = R.preview_text(sections, world.job, section_2a=world.section_2a)
        panel = R.fill_section(states["panel"]["record"]["markdown_with_placeholders"],
                               R.RenderContext(world.job, "panel", "ai"), wrap="plain")
        rendered = "\n".join([
            "The playbook and the Solution panel as the client will read them (a preview, never shown to a client: "
            "numbers filled by code, parties as pseudonyms). Check every sentence against the findings list.",
            CLIENT_DATA[0].format(kind="rendered_playbook"), preview.markdown, "", "## Solution panel", "",
            panel.text, CLIENT_DATA[1]])
        done_checks = [t for t in tasks if t["kind"] == "write_test" and t["status"] in ACCEPTED]
        locked = locked_sections(tasks, states, done_checks)
        focus = ("" if not locked else
                 "\n\nAlready checked and unchanged since the last check: " + ", ".join(sorted(locked))
                 + ". Judge only the other sections, and how they fit with these. Raise a blocking finding on an "
                   "unchanged section only if it is a real error, not a matter of wording.")
        inputs = (_slices(conn, job_id, "rendered_text", "rendered_text", rendered)
                  + _slices(conn, job_id, "rendered_text", "rendered_text", tester_text(world) + focus)
                  + _slices(conn, job_id, "rendered_text", "rendered_text",
                            files_slice_text(conn, job_id) + "\n\n" + record_schema_text(conn, job_id)))
        writers = [t["id"] for t in tasks if t["kind"] in WRITERS]
        return dict(TEST, input_slice_ids=inputs, efm_version=world.version,
                    independence_group=_group(job_id, world.version, "test"), differ_session_from=writers,
                    prefer_other_person_from=writers, **tester_routes("12"))

    def _next(self, ctx: StepCtx) -> list[dict]:
        conn, job_id = ctx.conn, ctx.job["id"]
        version = _current_version(conn, job_id)
        if version is None or not_ready(conn, job_id, version):
            return []
        world = self._world(ctx, version)
        if world is None:
            return []
        self.apply_reassign(ctx, version)
        tasks = chain_tasks(conn, job_id, version)
        parent = live_parent(tasks)
        if parent is None:
            return [dict(SECTION, input_slice_ids=[], efm_version=version,
                         independence_group=_group(job_id, version, "chain"))]
        if parent["owner"] is None or parent["status"] in OPEN or any(t["status"] in OPEN for t in tasks):
            return []                                     # waiting for a writer to take the chain, or for open work
        open12 = s12_open(conn, job_id)
        order = section_order(world, open12)
        if self.carry_sections(ctx, world, parent, tasks, order):
            tasks = chain_tasks(conn, job_id, version)
        states = section_states(conn, world, tasks, order)
        pending = [sid for sid in order if states[sid]["state"] != "done"]
        if pending and editing(conn, job_id):
            return []                                     # the person edits these sections (edit_text, Task H)
        if pending:
            # Owner decision 2026-12-03 (J-2026-41D95A only, client waiting): the jobs named in
            # PG_PARALLEL_WRITE_JOBS post every pending section at once (the panel still waits for the sections);
            # every other job keeps one section at a time (CLAUDE.md §9.2 items 66, 95).
            if job_id in _parallel_write_jobs():
                body = [sid for sid in pending if sid != "panel"]
                return [self._section_spec(ctx, world, sid, parent, tasks, order, states) for sid in (body or pending)]
            return [self._section_spec(ctx, world, pending[0], parent, tasks, order, states)]
        if not open12 or any(t["kind"] == "write_test" for t in ctx.tasks):
            return []
        return [self._tester_spec(ctx, world, tasks, states)]

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        try:
            with ctx.conn.transaction():          # a savepoint: half-built inputs never stay behind
                return self._next(ctx)
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 12 could not prepare the writing", extra={"job_id": ctx.job["id"],
                                                                       "error": type(exc).__name__,
                                                                       "detail": str(exc)[:300]})
            return []

    def while_open(self, ctx: StepCtx) -> None:
        """The engine's hook while this try's work is open (Task H): record once that the chain owner is gone, so
        the job owner or an admin can hand the chain over. Never changes the step."""
        try:
            with ctx.conn.transaction():
                version = _current_version(ctx.conn, ctx.job["id"])
                if version is not None:
                    record_owner_gone(ctx.conn, ctx.job, version)
        except psycopg.Error as exc:
            log.error("step 12 could not check the writer's presence", extra={"job_id": ctx.job["id"],
                                                                              "error": type(exc).__name__})

    def followups(self, ctx: StepCtx) -> list[dict]:
        """Called when none of this try's work is open: the next section, then the tester."""
        return self.make_tasks(ctx)

    # --- the gate ---------------------------------------------------------------------------------------------------
    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        version = _current_version(conn, job_id)
        if version is None:
            return GateResult.blocked(NO_MODEL)
        why = not_ready(conn, job_id, version)
        if why:
            return GateResult.blocked(why)
        world = self._world(ctx, version)
        if world is None:
            return GateResult.blocked("The writer's inputs could not be read. They will be read again on the next pass.")
        tasks = chain_tasks(conn, job_id, version)
        parent = live_parent(tasks)
        if parent is None or parent["owner"] is None or parent["status"] in OPEN:
            return GateResult.blocked("Waiting for a writer to take this job's writing chain.")
        if any(t["status"] in OPEN for t in tasks):
            return GateResult.blocked("Writing or its check is still open.")
        open12 = s12_open(conn, job_id)
        order = section_order(world, open12)
        states = section_states(conn, world, tasks, order)
        pending = [sid for sid in order if states[sid]["state"] != "done"]
        if pending and editing(conn, job_id):
            return GateResult.blocked(f"Waiting for a person to edit section(s) {', '.join(pending)}.")
        if pending:
            return GateResult.blocked(f"Waiting for section(s) {', '.join(pending)} to be written.")
        if not open12:
            return GateResult.blocked("Sections 1 to 11 are written; section 12 and the Solution panel wait for gate "
                                      "G10b (sub-step 10b).")
        testers = [t for t in ctx.tasks if t["kind"] == "write_test" and t["status"] in ACCEPTED]
        if not testers:
            return GateResult.blocked("Waiting for the check of the rendered text (write_test).")
        try:
            with conn.transaction():
                return self._decide(ctx, world, order, states, testers[-1]["id"])
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 12 could not run its gate", extra={"job_id": job_id, "error": type(exc).__name__,
                                                               "detail": str(exc)[:300]})
            return GateResult.blocked("The step-12 gate could not run. It will run again on the next pass.")

    @staticmethod
    def code_problems(conn, world, order: list[str], states: dict[str, dict]) -> tuple[list[dict], object]:
        import pg.render as R
        from pg.render.load import cite_scope
        from pg.render.submit import inputs_text

        fails: list[dict] = []
        scope = cite_scope(world)

        def fail(sid: str, kind: str, note: str) -> None:
            fails.append({"check_id": f"{sid}:{kind}", "pass": False, "note": note[:300], "section": sid})

        for sid in order:
            rec = states[sid]["record"]
            served = conn.execute("SELECT input_slice_ids::text[] FROM tasks WHERE id = %s",
                                  (states[sid]["task_id"],)).fetchone()[0]
            problems = R.check_submission(rec, R.RenderContext(world.job, sid, "ai"), carried=world.carried,
                                          inputs_text=inputs_text(conn, served),
                                          quote_corpus=getattr(world, "quote_corpus", ()) or (),
                                          open_reading_cites=world.open_reading_cites, cite_scope=scope)
            for p in problems:
                if p.kind == "account_number":       # 04 §15 S-5, reported under its final-check id (Task C)
                    fails.append({"check_id": "S-5", "pass": False, "note": f"{p.reason}: {p.message}"[:300],
                                  "section": sid})
                    continue
                fail(sid, p.kind, f"{p.reason}: {p.message}")
        sections = {sid: states[sid]["record"]["markdown_with_placeholders"] for sid in order if sid != "panel"}
        preview = R.preview_text(sections, world.job, section_2a=world.section_2a)
        for p in preview.problems:
            if p.kind == "account_number":           # S-5 backstop on the rendered text (Task C2)
                fails.append({"check_id": "S-5", "pass": False, "note": f"{p.reason}: {p.message}"[:300],
                              "section": p.section_id if p.section_id in order else "*"})
                continue
            fail(p.section_id if p.section_id in order else "*", p.kind, f"{p.reason}: {p.message}")
        printed = {m for md in sections.values() for m in re.findall(r"\{\{block:caveat:([^}]+)\}\}", md or "")}
        for c in world.caveats:
            if c["text"] and c["text"] not in preview.markdown and c["claim_id"] not in printed:
                if c.get("figures") is not None:   # X-21: only where a payroll figure of that year is printed
                    for sid in pay_run_sections(c, order, states):
                        fail(sid, "lost_caveat", f"{c['claim_id']}: payroll figures of this year are printed "
                                                 f"without the note \"{c['text']}\".")
                    continue
                relying = [s for s in order if c["claim_id"] in states[s]["record"].get("finding_refs", [])]
                for sid in relying or ["s11"]:
                    fail(sid, "lost_caveat", f"The caveat a person required for finding {c['claim_id']} is not "
                                             "printed with it.")
        return fails, preview

    @staticmethod
    def signoff_items(world, order: list[str], states: dict[str, dict]) -> list[dict]:
        """Task C3: the sign-off items step 12 adds (04 §16): an account-like number the job does not know, per
        section, left as printed and not an S-5 failure (writer_rules `account_numbers.unknown_run`, default)."""
        from pg.render import redact

        known = world.job.account_numbers
        return [item for sid in order
                for item in redact.signoff_items(states[sid]["record"]["markdown_with_placeholders"], sid, known)
                ] + proofs_left_out(world)

    @staticmethod
    def tester_problems(payload: dict | None, order: list[str]) -> list[dict]:
        """The tester's blocking problems (reshape R12-1). Every blocking finding fails the gate. A cosmetic finding,
        a checklist `problem` on a key code owns, or one on a judgement key with no blocking finding goes to the
        sign-off list (`tester_notes`)."""
        return WriteStep.tester_split(payload, order)[0]

    @staticmethod
    def tester_split(payload: dict | None, order: list[str]) -> tuple[list[dict], list[dict]]:
        if payload is None:
            return [{"check_id": "tester_result", "pass": False, "note": "the tester's result could not be read",
                     "section": "*"}], []
        fails: list[dict] = []
        notes: list[dict] = []

        def note(sid: str | None, kind: str, text: str) -> None:
            notes.append({"group": "final_checks", "check_id": f"tester:{kind}", "section": sid,
                          "text": f"The checker noted: {text}"[:400]})

        blocking = []
        for f in payload.get("findings") or []:
            named = [r for r in f.get("record_ids") or [] if r in order]
            text = f.get("text") or ""
            if f.get("severity") != "blocking":
                note(named[0] if named else None, f.get("kind") or "finding", text)
                continue
            blocking.append(f)
            for sid in named or ["*"]:
                fails.append({"check_id": f"{sid}:{f.get('kind')}", "pass": False, "section": sid, "note": text})
        checklist = payload.get("checklist") or {}
        for key in TESTER_KEYS:
            item = checklist.get(key)
            if item is not None and item.get("verdict") in ("ok", "not_applicable"):
                continue
            why = (item or {}).get("note") or f"{key} was not confirmed by the tester"
            if key in CODE_OWNED_KEYS or not blocking:
                note(None, key, why)
            else:
                fails.append({"check_id": f"tester:{key}", "pass": False, "section": "*", "note": why})
        return fails, notes

    def _decide(self, ctx: StepCtx, world, order: list[str], states: dict[str, dict], tester_id: str) -> GateResult:
        from services.orchestrator.queue.results import accepted_payload

        fails, _ = self.code_problems(ctx.conn, world, order, states)
        tester_fails, self._tester_notes = self.tester_split(accepted_payload(ctx.conn, tester_id), order)
        fails += tester_fails
        if fails:
            return GateResult.failed(fails)
        return self._deliver(ctx, world, order, states, tester_id)

    @staticmethod
    def _task_f_job(conn, world, order: list[str], states: dict[str, dict]):
        """Task F (02 §12.3): store one `playbook_action` recommendation row per analyst action (proof confirmed by
        code; an unconfirmable one is stored `blocked` and the render then refuses the action, W-21), and load the
        records code prints: the confirmed actions, the radar part and the section 11 parts (client file names)."""
        from dataclasses import replace

        from pg.render import content_db
        from pg.render.load import task_f

        task_by_action = {a.get("action_id"): states[sid]["task_id"] for sid in order
                          for a in states[sid]["record"].get("actions") or [] if a.get("action_id")}
        first = next((states[sid]["task_id"] for sid in order if states[sid].get("task_id")), None)
        content_db.store_playbook_actions(conn, world, first, task_by_action=task_by_action)
        fields = task_f(conn, world.job_id, world.job, [a.get("action_id") for a in world.actions], world.section_2a,
                        "client")
        return replace(world.job, **fields)

    @staticmethod
    def unconfirmed_actions(world, job) -> list[dict]:
        """W-21 at step 12: every analyst action needs a confirmed `playbook_action` recommendation (every proof row
        confirmed by code), whether or not the text prints it. A blocked row stays on record and is listed on the
        sign-off list (04 §16 group 10, pg.prescribe.recommend.signoff_group10)."""
        out = []
        for a in world.actions or []:
            aid = a.get("action_id")
            row = (job.playbook_actions or {}).get(aid)
            if row is None or row.status != "shown":
                why = "no recommendation was carried from step 10" if row is None else (row.reason or row.status)
                out.append({"check_id": f"action_unconfirmed:{aid}", "pass": False, "section": "*",
                            "note": f"EVIDENCE_UNCONFIRMED: action {aid} has no confirmed recommendation: {why}"[:300]})
        return out

    @staticmethod
    def _visual_copy(conn, world, playbook, job, filled: bytes, prefix: str) -> None:
        """The copy step 13's visual tester looks at (pg.render.alias_copy; D147): same playbook, same render, names
        swapped. copy.json says why there is none; a copy that differs in anything but names is never stored."""
        import hashlib

        import pg.render as R
        from pg.crypto.files import file_name
        from pg.render import alias_copy
        from pg.storage import put_bytes

        files = {r[0]: file_name(conn, r[0]) for r in conn.execute(
            "SELECT id::text FROM files WHERE job_id = %s", (world.job_id,)).fetchall()}
        copy_job, swaps = alias_copy.aliased(job, world.job, files, world.client_name)
        meta = {"of_sha256": hashlib.sha256(filled).hexdigest(), "problem": None, "pdf_sha256": None}
        with tempfile.TemporaryDirectory() as tmp:
            made = R.render_playbook(playbook, copy_job, tmp, title=TITLE, client_name=alias_copy.CLIENT,
                                     generated_on=date.today().isoformat())
            text = b"" if made.problems else Path(made.files["filled_md"]).read_bytes()
            if made.problems:
                meta["problem"] = "the copy with aliases could not be made: " + made.problems[0].message[:200]
            elif alias_copy.differs(filled.decode("utf-8"), text.decode("utf-8"), swaps):
                meta["problem"] = "the copy with aliases differs from the playbook in more than names"
            else:
                put_bytes(f"{prefix}/{VISUAL_COPY}/playbook.filled.md", text)
                if "pdf" in made.files:
                    pdf = Path(made.files["pdf"]).read_bytes()
                    put_bytes(f"{prefix}/{VISUAL_COPY}/playbook.pdf", pdf)
                    meta["pdf_sha256"] = hashlib.sha256(pdf).hexdigest()
        put_bytes(f"{prefix}/{VISUAL_COPY}/copy.json", json.dumps(meta, sort_keys=True).encode())

    def _deliver(self, ctx: StepCtx, world, order: list[str], states: dict[str, dict], tester_id: str) -> GateResult:
        """The delivery render, only after the tester passed on the preview (E2E A1)."""
        from dataclasses import replace

        import pg.render as R
        from pg.attack import ledger
        from pg.render.load import load_world
        from pg.storage import put_bytes

        job_id = ctx.job["id"]
        sections = {sid: states[sid]["record"]["markdown_with_placeholders"] for sid in order if sid != "panel"}
        # the gate's world is the AI's (aliases only): the client's copy needs the client's names (§9.2 item 77)
        client = load_world(ctx.conn, job_id, world.version, mode="client").job
        job = replace(self._task_f_job(ctx.conn, world, order, states), parties=client.parties,
                      source_links=client.source_links, source_entries=client.source_entries)
        unconfirmed = self.unconfirmed_actions(world, job)
        if unconfirmed:
            return GateResult.failed(unconfirmed)
        playbook = R.assemble_playbook(sections, job, section_2a=world.section_2a)
        prefix = out_prefix(job_id, world.version)
        with tempfile.TemporaryDirectory() as tmp:
            from pg.render import content_db

            result = R.render_playbook(playbook, job, tmp, title=TITLE, client_name=world.client_name,
                                       generated_on=date.today().isoformat(),
                                       decisions_record=content_db.differing_decisions(ctx.conn, job_id, job.copy),
                                       block6=content_db.radar_block(ctx.conn, job_id), check_block6=True)
            if result.problems:
                return GateResult.failed([{"check_id": f"{p.section_id}:{p.kind}", "pass": False, "section":
                                           p.section_id if p.section_id in order else "*",
                                           "note": f"{p.reason}: {p.message}"[:300]} for p in result.problems])
            for path in result.files.values():
                put_bytes(f"{prefix}/{Path(path).name}", Path(path).read_bytes())
            filled_bytes = Path(result.files["filled_md"]).read_bytes()
            filled = Path(result.files["filled_md"]).read_text(encoding="utf-8")
        self._visual_copy(ctx.conn, world, playbook, job, filled_bytes, prefix)
        panel_rec = states["panel"]["record"]
        panel_filled = R.fill_section(panel_rec["markdown_with_placeholders"],
                                      R.RenderContext(job, "panel", "client"), wrap="plain")
        if panel_filled.problems:
            return GateResult.failed([{"check_id": f"panel:{p.kind}", "pass": False, "section": "panel",
                                       "note": f"{p.reason}: {p.message}"[:300]} for p in panel_filled.problems])
        visible = [sid for sid in world.tested_solutions() if world.job.solutions[sid].client_visible]
        from pg.prescribe.handoff import QUIET_LINK
        targets = {}                       # each plan action's target-and-date line, for 12b's plan (U-REC-10)
        for a in panel_rec["actions"]:
            line = R.fill_section(f"{{{{block:target_and_date:{a['action_id']}}}}}",
                                  R.RenderContext(job, "panel", "client"), wrap="plain")
            if not line.problems:
                targets[a["action_id"]] = line.text
        panel = {"section_id": "panel", "efm_version": world.version,
                 "efm_sha256": world.job.model.get("efm_sha256"),
                 "markdown_with_placeholders": panel_rec["markdown_with_placeholders"],
                 "filled": panel_filled.text, "claims": panel_rec["claims"], "actions": panel_rec["actions"],
                 "targets": targets, "quiet_link": QUIET_LINK if visible else None}
        claims = [dict(c, section_id=sid) for sid in order for c in states[sid]["record"]["claims"]]
        look = self.signoff_items(world, order, states) + list(getattr(self, "_tester_notes", []) or [])
        put_bytes(signoff_key(job_id, world.version), json.dumps(look, sort_keys=True, ensure_ascii=False,
                                                                 indent=1).encode())
        render = {"files": sorted(Path(p).name for p in result.files.values()) + ["solution_panel.json",
                                                                                 "claims.json", "signoff_items.json"],
                  "not_rendered": result.not_rendered, "efm_version": world.version,
                  "sections": {sid: states[sid]["task_id"] for sid in order}, "tester_task": tester_id}
        for name, body in (("solution_panel.json", panel), ("claims.json", claims), ("render.json", render)):
            put_bytes(f"{prefix}/{name}", json.dumps(body, sort_keys=True, ensure_ascii=False, indent=1).encode())
        missing = ledger.confirm_caveats(world.pgjob, filled)        # records caveat_printed for the red team ledger
        world.pgjob.flush()
        if missing:
            return GateResult.failed([{"check_id": f"s11:lost_caveat:{i}", "pass": False, "section": "s11",
                                       "note": f"issue {i}: its caveat is not in the delivered text"} for i in missing])
        nr = "; ".join(f"{k}: {v}" for k, v in sorted(result.not_rendered.items())) or "DOCX and PDF rendered"
        return GateResult.passed([
            {"check_id": "code_checks", "pass": True, "note": f"{len(order)} sections: numeral scan clean, every "
             "placeholder resolves, the §14.4 and §17.1a lints clean, no finding changed, every caveat printed"},
            {"check_id": "tester", "pass": True, "evidence_key": f"tasks/{tester_id}",
             "note": "write_test on the rendered preview: checklist all ok, no blocking finding"},
            {"check_id": "render", "pass": True, "evidence_key": prefix, "note": f"playbook.md, playbook.filled.md, "
             f"playbook.html, solution_panel.json, claims.json written; {nr}"},
        ])
