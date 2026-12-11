"""Step 13 (final checks) for the playbook (Task G; 04 §3 step 13, §15; 02 §9, §12.3).

Worker: code. The gate reads what step 12 delivered for the current locked version (playbook.md, playbook.filled.md,
playbook.html, render_map.json and, where the server image made them, playbook.docx and playbook.pdf) and runs
pg.render.crosscheck: O1, O2, O3, O4, O8, O9, N-1, S-1, S-4…S-8, R-096 and G6-1…G6-4 on the shared render map,
read by step 13's own readers, with the red-team ledger (O8) and the job's questions (O9). It writes the final-check
report (`final_checks.json`, next to step 12's files).

Outcome:
- O8 or O9 fails (an open red-team issue or question) -> `blocked`, saying why: rewriting closes neither, so no try is
  used (owner, 2026-11-25);
- any other code check fails -> `failed`: a failure that belongs to one section carries its key, so step 12 writes only
  that section again; one about whole files carries none, so step 12's tester and render run again; the engine sends the job back to step 12 on the shared step 12/13 counter of 2
  tries (04 §2.4; engine._fail), then escalates; a person's send-back grants one more try on that counter;
- every failure is caused by the dashboard (`send_to: 12b`): the engine sends the job back to step 12b;
- every code check passes but a pending check is not on the closed list MAY_BE_MISSING, or step 12b stored no page
  files -> `blocked`, naming what it waits for;
- everything else passed: the delivered files are recorded in `renders` (record_renders), the checks that did not run
  are written as not run and listed for sign-off (final_check_flags), and the step passes (D145; deviation from 04 §3
  step 13).

The visual tester (`final_visual_test`, 04 §15, S-2, S-3; Task VT): when step 12 delivered `playbook.pdf` for the
current locked version, make_tasks posts one tester task whose inputs are an image of every page of its copy with
aliases (route page_image; D147: never the delivered PDF), in a fresh session that is not a writer's (routes "13"). Its flags (§15 "Flags go to step 12 (fixable)
or to the sign-off list"):
- a blocking finding, or a checklist item not confirmed, fails the gate with a `section` key: the page's section
  (code finds the last section heading printed on or before the flagged page), else the section the finding names,
  else "*"; write_step.redo_marks re-queues that section in step 12 on the shared counter;
- a cosmetic finding goes onto the sign-off list (04 §16 group 8 "Final-check tester flags not fixed":
  final_check_flags, read by services/mcp/tools/signoff.look_list), as does every flag of the latest tester run.
Every finding is also stored in `findings` (read by pg.outputs.delivery.final_checks). Where no PDF was rendered (no
WeasyPrint here) the PDF part is pending, and so is the dashboard part (the tester compares the two).
The dashboard part (04 §15 "screenshots of every dashboard section at both widths"): after the PDF pages, the same task
is served screenshots of 12b's current page built again with aliases (dashboard_step.aliased_files; never the
delivered page), at desktop and phone width, cut into parts and numbered on after the last PDF page, each locator
saying what it shows. A blocking finding on a dashboard image goes back to step 12b (send_to "12b"); a cosmetic one
goes onto the sign-off list. Where this server cannot draw the page, the task holds the PDF pages only and the
dashboard part stays pending with the reason (on the closed list).

The drawn page (O5, O7): step 12b's three page files are drawn in headless Chromium with the built dashboard bundle
(pg.render.pageshot, no network); a failure there is the dashboard's (sent back to 12b). Where this server has no
browser or no built bundle, O5 and O7 stay pending with that reason (on the closed list, listed for sign-off).
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import psycopg

from pg.core.errors import TivorError
from pg.core.log import get_logger
from services.orchestrator.engine import GateResult, StepCtx

log = get_logger(__name__)
REPORT = "final_checks.json"
# The closed list (owner, 2026-11-24, D145): the only checks that may be missing when step 13 passes, each listed for
# sign-off. All need the drawn page, which nothing draws yet (members confirmed by the owner). It can never hold
# O1, N-1, G6-1, G6-2, G6-4 or their dashboard, Word or PDF parts, O8, O9 or S-6. UI-D02's drawn part joined it
# on 2026-12-02 (owner answer U1, build/notes/approval-pack-2026-12-02.md): every pg.render.crosscheck.DRAWN check.
MAY_BE_MISSING = frozenset({"S-2", "S-3", "O3 (dashboard)", "O5", "O7", "O10", "R-096 (stale deploy)",
                            "R-096 (dashboard drawing)", "G6-6", "final_visual_test (dashboard screenshots)",
                            "UI-D02 (dashboard drawing)"})
VISUAL = dict(kind="final_visual_test", role_class="tester", prompt_id="final_visual_test", prompt_version="v2",
              schema_id="test_findings", schema_version="v1", model_tier="standard", priority=200)
VISUAL_KEYS = ("same_values", "wording")                    # final_visual_test@v2 [6]
DASHBOARD_PART = "final_visual_test (dashboard screenshots)"
NO_DASH_SHOTS = "the dashboard could not be drawn for the visual tester when its work was posted (see the log)"

# 02 §14.2 (AI tasks of steps 9-13 see aliases) against 04 §15 (the visual tester sees every PDF page): the tester is
# served step 12's copy with aliases (owner, 2026-11-25; D147), never the delivered PDF. A copy that still prints a
# real party name, or none, is never served and step 13 waits. Every code check reads the delivered files.
NAMES_IN_PDF = ("the copy for the visual tester still prints a real party name, which AI tasks of steps 9 to 13 may "
                "not see (D147)")
NO_PDF = "playbook.pdf was not rendered here (needs WeasyPrint: server image / CI)"
NO_COPY = "step 12 stored no copy with aliases of this playbook for the visual tester (D147)"


WAITS = ("O8", "O9")                 # an open red-team issue or question: step 13 waits (owner, 2026-11-25)


def _section_rows(check: dict, writer_sections: list[str]) -> list[dict]:
    """A failed check with the section step 12 must write again. Section 12's heading stands for all its writer parts
    (as for the visual tester); a section code writes is not sent back to a writer, so it loses its key."""
    sid = check.get("section")
    if check["pass"] or sid is None or sid in writer_sections:
        return [check]
    bare = {k: v for k, v in check.items() if k != "section"}
    parts = [s for s in writer_sections if s.startswith("s12_")] if sid == "s12" else []
    return [dict(bare, section=s) for s in parts] or [bare]


def report_key(job_id: str, version: int) -> str:
    from services.orchestrator.write_step import out_prefix

    return f"{out_prefix(job_id, version)}/{REPORT}"


class FinalCheckStep:
    key = "13"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        """The visual tester on the PDF pages of step 12's copy with aliases and, after them, the dashboard's
        screenshots with aliases; [] when there is no PDF copy to serve (the gate then lists both parts as pending).
        Where the dashboard cannot be drawn here, the task holds the PDF pages only."""
        from services.orchestrator.analyse_step import _current_version
        from services.orchestrator.routes import tester_routes

        conn, job_id = ctx.conn, ctx.job["id"]
        version = _current_version(conn, job_id)
        if version is None:
            return []
        try:
            with conn.transaction():
                pdf, _ = visual_copy(conn, job_id, version)
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 13 could not check the party names", extra={"job_id": job_id,
                                                                        "error": type(exc).__name__})
            return []
        if pdf is None:
            return []
        try:
            inputs = _page_slices(conn, job_id, pdf)
        except (ValueError, OSError, RuntimeError) as exc:
            log.error("step 13 could not draw the PDF pages", extra={"job_id": job_id, "error": type(exc).__name__})
            return []
        if not inputs:
            return []
        try:                         # then the dashboard, numbered after the last PDF page (none: that part waits)
            with conn.transaction():
                shots, why = _dashboard_slices(conn, job_id, version, first=len(inputs) + 1)
        except (psycopg.Error, OSError, ValueError, TivorError, subprocess.SubprocessError) as exc:
            shots, why = [], f"the dashboard could not be drawn ({type(exc).__name__})"
        if why:
            log.error("step 13 serves the PDF pages without the dashboard", extra={"job_id": job_id, "why": why})
        inputs += shots
        writers = [r[0] for r in conn.execute(
            """SELECT id::text FROM tasks WHERE job_id = %s AND step_no = 12 AND efm_version = %s
                 AND kind IN ('write_playbook', 'write_panel') ORDER BY created_at, id""", (job_id, version)).fetchall()]
        return [dict(VISUAL, input_slice_ids=inputs, efm_version=version,
                     independence_group=f"{job_id}/final/v{version}/visual", differ_session_from=writers,
                     prefer_other_person_from=writers, **tester_routes("13"))]

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        try:
            with conn.transaction():
                visual = [t for t in ctx.tasks if t["kind"] == "final_visual_test"]
                return self._decide(conn, job_id, visual[-1]["id"] if visual else None)
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 13 could not run its checks", extra={"job_id": job_id, "error": type(exc).__name__,
                                                                 "detail": str(exc)[:300]})
            return GateResult.blocked("The final checks could not run. They will run again on the next pass.")

    @staticmethod
    def _red_team(conn, job_id: str) -> dict | None:
        """The step-11 state and issue ledger (pg.attack.ledger), read only. None when they cannot be read (O8 then
        stays pending, never passed)."""
        from pg.attack import ledger
        from pg.attack.pgjob import PgJob

        try:
            with conn.transaction():
                pj = PgJob(conn, job_id)
                return {"step": (pj.state().get("steps") or {}).get("attack"), "issues": ledger.issues(pj)}
        except (psycopg.Error, OSError, KeyError, ValueError, TypeError, TivorError) as exc:
            log.error("step 13 could not read the red-team ledger", extra={"job_id": job_id,
                                                                           "error": type(exc).__name__})
            return None

    @staticmethod
    def _questions(conn, job_id: str) -> list | None:
        try:
            with conn.transaction():
                rows = conn.execute("""SELECT id::text, ordinal, kind::text, status::text FROM questions
                                        WHERE job_id = %s ORDER BY ordinal, id""", (job_id,)).fetchall()
        except psycopg.Error as exc:
            log.error("step 13 could not read the questions", extra={"job_id": job_id, "error": type(exc).__name__})
            return None
        return [{"id": r[0], "ordinal": r[1], "kind": r[2], "status": r[3]} for r in rows]

    @staticmethod
    def _decide(conn, job_id: str, visual_task: str | None = None) -> GateResult:
        from pg.prescribe import dashdata
        from pg.render import crosscheck
        from pg.render.load import load_world
        from pg.storage import get_bytes, put_bytes
        from services.orchestrator.write_step import out_prefix

        world = load_world(conn, job_id, mode="client")
        prefix = out_prefix(job_id, world.version)
        try:
            render = json.loads(get_bytes(f"{prefix}/render.json"))
            text = {n: get_bytes(f"{prefix}/{n}").decode("utf-8")
                    for n in ("playbook.md", "playbook.filled.md", "playbook.html", "render_map.json")}
        except (FileNotFoundError, OSError, ValueError) as exc:
            return GateResult.failed([{"check_id": "render", "pass": False,
                                       "note": f"step 12's delivered files for version {world.version} are not "
                                               f"all there ({type(exc).__name__})"}])
        job = {"id": job_id, "client_id": world.client_id}
        files = dashdata.read(conn, job, world.version)
        with tempfile.TemporaryDirectory() as tmp:
            drawn = _draw(job_id, files, Path(tmp) / "page")
            paths = {}
            for kind, name in (("docx", "playbook.docx"), ("pdf", "playbook.pdf")):
                if name in render.get("files", []):
                    paths[kind] = Path(tmp) / name
                    paths[kind].write_bytes(get_bytes(f"{prefix}/{name}"))
            rep = crosscheck.run(crosscheck.Inputs(
                playbook_md=text["playbook.md"], filled_md=text["playbook.filled.md"],
                render_map=json.loads(text["render_map.json"]), job=world.job, html=text["playbook.html"],
                docx_path=paths.get("docx"), pdf_path=paths.get("pdf"), quote_corpus=tuple(world.quote_corpus),
                dashboard=dashdata.crosscheck_input(files) if files is not None else None,
                red_team=FinalCheckStep._red_team(conn, job_id), questions=FinalCheckStep._questions(conn, job_id),
                model_record=_model_record(conn, job_id, world.version), panel=_panel(conn, world, render, prefix),
                drawn=drawn))
            visual_fails, flags, shown = [], [], {}
            if visual_task is not None:
                payload = _accepted(conn, visual_task)
                copy_pdf, _ = visual_copy(conn, job_id, world.version)
                copy_path = Path(tmp) / "visual_copy.pdf"                # the pages the tester numbered
                if copy_pdf is not None:
                    copy_path.write_bytes(copy_pdf)
                sections = _page_sections(copy_path if copy_pdf is not None else None, world.job.copy, _writer_sections(conn, world))
                shown = dashboard_images(conn, visual_task)
                visual_fails, flags = visual_problems(payload, sections, shown)
                _store_findings(conn, job_id, visual_task, payload)
                if not shown:
                    rep.wait(DASHBOARD_PART, _no_shots_why(files))
            else:
                _, why = visual_copy(conn, job_id, world.version)
                rep.wait("final_visual_test (PDF pages)", why or "the page images of the copy could not be drawn")
                rep.wait(DASHBOARD_PART, "the visual tester compares the dashboard with the PDF pages and is posted "
                                         "only with them: " + (why or "the page images of the copy could not be drawn"))
        if files is not None:
            rep.add("page solutions", _page_solutions(conn, job_id, files),
                    "block 7 of spec.json holds exactly the confirmed solutions")
            rep.add("U-REC-10 (panel plan)", _page_plan(conn, job_id, files, prefix),
                    "the panel's plan on the page is the playbook's confirmed action blocks, in the panel's order")
        checks = [dict(c, send_to="12b") if not c["pass"] and c["note"].startswith(crosscheck.checks.DASHBOARD) else c
                  for c in rep.checks]
        checks = [x for c in checks for x in _section_rows(c, _writer_sections(conn, world))] + visual_fails
        body = {"efm_version": world.version, "checks": checks, "pending": rep.pending,
                "visual_test": {"task_id": visual_task, "flags": flags,
                                "dashboard": (f"{len(shown)} dashboard image(s) served after the PDF pages" if shown
                                              else next((p["why"] for p in rep.pending
                                                         if p["check_id"] == DASHBOARD_PART), ""))},
                "dashboard": ("no page files (step 12b): every dashboard part is pending" if files is None else
                              "data.json, provenance.json and spec.json compared; "
                              + (f"the drawn page is pending: {drawn.not_run}" if drawn.not_run else
                                 "the page drawn in headless Chromium (O5, O7)"))}
        held = [p for p in rep.pending if p["check_id"] not in MAY_BE_MISSING]
        body["may_pass"] = not (rep.failed or visual_fails or held or files is None)
        put_bytes(report_key(job_id, world.version),
                  json.dumps(body, sort_keys=True, ensure_ascii=False, indent=1).encode())
        waits = [c for c in rep.failed if c["check_id"] in WAITS]
        if waits:
            return GateResult.blocked("Waiting, no try is used: " + "; ".join(f"{c['check_id']}: {c['note']}" for c in waits))
        if rep.failed or visual_fails:
            return GateResult.failed(checks)
        if held or files is None:
            tools = "; ".join(f"playbook.{k}: {v}" for k, v in sorted((render.get("not_rendered") or {}).items()))
            return GateResult.blocked(("Waiting for the Word and PDF tools, no try is used. Step 12 did not make "
                                       f"them on this server ({tools}); install pandoc and WeasyPrint where the "
                                       "engine runs, then step 12's files must be made again. " if tools else "")
                                      + "Every code check passed; waiting for: "
                                      + "; ".join(f"{p['check_id']} ({p['why']})" for p in held or rep.pending))
        try:
            record_renders(conn, job_id, world.version, files, {
                n: get_bytes(f"{prefix}/{n}") for n in ("playbook.docx", "playbook.pdf")})
        except FileNotFoundError:
            return GateResult.blocked("Every code check passed, but the Word or PDF playbook is not stored.")
        return GateResult.passed(checks + [{"check_id": p["check_id"], "pass": None, "not_run": True,
                                            "note": "NOT RUN: " + p["why"]} for p in rep.pending])


def _draw(job_id: str, files: dict | None, out: Path):
    """12b's page files drawn in headless Chromium (pg.render.pageshot; O5, O7). None when 12b stored none; a Drawn
    with `not_run` when this server has no browser or no built bundle (O5 and O7 then stay pending, never passed)."""
    from pg.render import pageshot

    if files is None:
        return None
    try:
        return pageshot.draw(files, out)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        log.error("step 13 could not draw the dashboard", extra={"job_id": job_id, "error": type(exc).__name__})
        return pageshot.Drawn(not_run=f"the page could not be drawn ({type(exc).__name__})")


# --- the visual tester (04 §15; Task VT) -----------------------------------------------------------------------

def visual_copy(conn, job_id: str, version: int) -> tuple[bytes | None, str | None]:
    """(the PDF the visual tester may see, why there is none). It must be the copy of the delivered text, and print no
    party's real name, in its text or on its pages (a category label printed in place of a name is not one)."""
    import hashlib

    from pg.labels.registry import load_labels
    from pg.render import alias_copy, readback
    from pg.render.load import load_world
    from pg.storage import get_bytes
    from services.orchestrator.write_step import VISUAL_COPY, out_prefix

    prefix = out_prefix(job_id, version)
    try:
        if "playbook.pdf" not in json.loads(get_bytes(f"{prefix}/render.json")).get("files", []):
            return None, NO_PDF
        meta = json.loads(get_bytes(f"{prefix}/{VISUAL_COPY}/copy.json"))
        if meta.get("problem"):
            return None, meta["problem"]
        pdf = get_bytes(f"{prefix}/{VISUAL_COPY}/playbook.pdf")
        text = get_bytes(f"{prefix}/{VISUAL_COPY}/playbook.filled.md").decode("utf-8")
        of = hashlib.sha256(get_bytes(f"{prefix}/playbook.filled.md")).hexdigest()
    except (FileNotFoundError, OSError, ValueError):
        return None, NO_COPY
    if meta.get("of_sha256") != of or meta.get("pdf_sha256") != hashlib.sha256(pdf).hexdigest():
        return None, NO_COPY
    labels = {c.label for c in load_labels().categories.values()}
    parties = load_world(conn, job_id, version, mode="client").job.parties.values()
    names = {p.get("real_name") for p in parties} - labels - {None, ""}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "copy.pdf"
        path.write_bytes(pdf)
        pages = "\n".join(readback.pdf_pages(path))
    return (None, NAMES_IN_PDF) if alias_copy.printed(f"{text}\n{pages}", names) else (pdf, None)


def _model_record(conn, job_id: str, version: int) -> dict | None:
    """What the rows say of the job's current locked model; None when `version` is not the current one (O2 waits)."""
    row = conn.execute("""SELECT e.version, encode(e.sha256, 'hex'), e.registry_sha, j.registry_sha FROM jobs j
                            JOIN efm_versions e ON e.id = j.current_efm_id WHERE j.id = %s""", (job_id,)).fetchone()
    if row is None or int(row[0]) != int(version):
        return None
    return {"efm_sha256": row[1], "registry_sha": row[2], "job_registry_sha": row[3]}


def _panel(conn, world, render: dict, prefix: str) -> dict | None:
    """Step 12's stored Solution panel, and the accepted panel text filled from the locked model now."""
    import pg.render as R
    from pg.storage import get_bytes
    from services.orchestrator.write_step import _record

    try:
        stored = json.loads(get_bytes(f"{prefix}/solution_panel.json"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    task = (render.get("sections") or {}).get("panel")
    record = _record(conn, world.job_id, world.version, task) if task else None
    if record is None:
        return None
    now = R.fill_section(record["markdown_with_placeholders"], R.RenderContext(world.job, "panel", "client"),
                         wrap="plain")
    return {"stored": stored.get("filled"), "stored_markdown": stored.get("markdown_with_placeholders"),
            "efm_sha256": stored.get("efm_sha256"), "quiet_link": stored.get("quiet_link"),
            "accepted": record["markdown_with_placeholders"],
            "fresh": now.text, "problems": [p.message for p in now.problems],
            "figures": [{"section": "panel", "raw": f.raw, "text": f.text, "tag": f.tag} for f in now.figures]}


def _page_solutions(conn, job_id: str, files: dict[str, bytes]) -> list[str]:
    from pg.render.crosscheck.checks import DASHBOARD

    shown = sorted(t["solution_id"] for t in (json.loads(files["spec.json"]).get("fixes") or {}).get("tabs") or [])
    now = sorted(r[0] for r in conn.execute("""SELECT id::text FROM solutions WHERE job_id = %s AND client_visible
                                                 AND status <> 'superseded'""", (job_id,)).fetchall())
    return [] if shown == now else [f"{DASHBOARD}block 7 shows {len(shown)} solution(s) but the confirmed ones are "
                                    f"now {len(now)}: the page must be built again"]


def _runs_text(runs) -> str:
    if isinstance(runs, str) or runs is None:
        return runs or ""
    return "".join(str(r.get("text") or "") for r in runs if isinstance(r, dict) and "figure" not in r)


def _page_plan(conn, job_id: str, files: dict[str, bytes], prefix: str) -> list[str]:
    """06 U-REC-10 (owner answer W5-Q1): the dashboard panel's plan is, action by action and in the checked panel's
    order, the confirmed `playbook_action` block the playbook's action rests on: the same row, strength, Why, Against
    this, What would change this and proof items; every metric proof item opens a provenance entry."""
    import re

    from pg.prescribe.handoff import actions
    from pg.render.content_db import action_subject_id
    from pg.render.crosscheck.checks import DASHBOARD
    from pg.storage import get_bytes

    try:
        panel = json.loads(get_bytes(f"{prefix}/solution_panel.json"))
    except (FileNotFoundError, OSError, ValueError):
        return [f"{DASHBOARD}step 12's Solution panel is not stored, so the plan cannot be compared"]
    page = (json.loads(files["spec.json"]).get("solutions_panel") or {}).get("actions") or []
    entries = (json.loads(files["provenance.json"]).get("entries") or {})
    rows = {b.get("subject_id"): b for b in actions(conn, job_id, "playbook_action")}
    want = [str(a["action_id"]) for a in sorted(panel.get("actions") or [], key=lambda a: int(str(a.get("order") or 0)))]
    got = [str(a.get("action_id")) for a in page]
    if got != want:
        return [f"{DASHBOARD}the panel's plan shows actions {got or 'none'} but the playbook's panel has {want}"]

    def plain(t):
        return re.sub(r"\{\{[^{}]*\}\}", "", t or "")

    fails = []
    for a in page:
        aid, row = a["action_id"], rows.get(action_subject_id(job_id, a["action_id"]))
        if row is None or a.get("rec_id") != row.get("rec_id"):
            fails.append(f"{DASHBOARD}plan action {aid} is not its confirmed playbook_action row")
            continue
        mind = row.get("what_would_change_our_mind") or {}
        for part, page_text, row_text in (("strength", a.get("strength"), (row.get("recommendation") or {}).get("strength")),
                                          ("Why", _runs_text(a.get("why")), plain(row.get("why"))),
                                          ("Against this", _runs_text(a.get("against")), plain(mind.get("counter_evidence"))),
                                          ("What would change this", _runs_text(a.get("would_change_our_mind")),
                                           plain(mind.get("would_change_if")))):
            if (page_text or "") != (row_text or ""):
                fails.append(f"{DASHBOARD}plan action {aid}: its {part} is not the playbook's")
        want_proof = [f"{(p.get('link') or {}).get('metric_id')}@{(p.get('link') or {}).get('period_id')}"
                      if p.get("kind") == "metric" else p.get("printed_value") for p in row.get("proof") or []]
        got_proof = [f"{p['figure'].get('id')}@{p['figure'].get('period')}" if p.get("figure") else p.get("printed_value")
                     for p in a.get("proof") or []]
        if got_proof != want_proof:
            fails.append(f"{DASHBOARD}plan action {aid}: its proof items are not the playbook's")
        for p in a.get("proof") or []:
            prov = (p.get("figure") or {}).get("prov")
            if p.get("figure") and prov not in entries:
                fails.append(f"{DASHBOARD}plan action {aid}: proof {prov} does not open where the number came from")
    return fails


def record_renders(conn, job_id: str, version: int, files: dict[str, bytes], playbook: dict[str, bytes]) -> None:
    """One `renders` row per delivered file, tied to the locked model: what step 15 publishes (pg.publish.ship) and
    the sign-off links open. The fingerprint is of the stored file's own bytes; spec.json is recorded too. Running
    again on the same files adds nothing."""
    import hashlib

    from pg.prescribe import dashdata
    from services.orchestrator.write_step import out_prefix

    efm_id, client_id = conn.execute("SELECT id, client_id FROM efm_versions WHERE job_id = %s AND version = %s",
                                     (job_id, version)).fetchone()
    rows = [(dashdata.RENDER_KINDS[n], dashdata.file_key(job_id, version, n), b) for n, b in files.items()]
    rows += [({"playbook.docx": "playbook_docx", "playbook.pdf": "playbook_pdf"}[n],
              f"{out_prefix(job_id, version)}/{n}", b) for n, b in playbook.items()]
    for kind, key, data in rows:
        sha = hashlib.sha256(data).digest()
        last = conn.execute("""SELECT r2_key, sha256 FROM renders WHERE job_id = %s AND efm_id = %s AND kind = %s
                               ORDER BY created_at DESC, id DESC LIMIT 1""", (job_id, efm_id, kind)).fetchone()
        if last is None or (last[0], bytes(last[1])) != (key, sha):
            conn.execute("""INSERT INTO renders (job_id, client_id, efm_id, kind, r2_key, sha256, checks)
                            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)""",
                         (job_id, client_id, efm_id, kind, key, sha,
                          json.dumps({"final_checks": report_key(job_id, version)})))


def _page_slices(conn, job_id: str, pdf: bytes) -> list[str]:
    """One page_image slice per PDF page (locator {"page": n}, 1-based), drawn by code from the copy with aliases."""
    from pg.parsers_b.images import page_images
    from services.orchestrator.queue.slices import add_slice

    return [add_slice(conn, job_id=job_id, kind="screenshot", route="page_image", content=png,
                      locator_range=locator) for locator, png in page_images(pdf, "pdf")]


def _dashboard_slices(conn, job_id: str, version: int, *, first: int) -> tuple[list[str], str | None]:
    """(slice ids, why none) for the dashboard part of the visual tester (04 §15: "screenshots of every dashboard
    section at both widths"): 12b's current layout for this version built again with aliases (02 §14.2, D147; never
    the delivered page), drawn at desktop and phone width, each screenshot cut into parts, numbered from `first`
    (after the PDF pages) with what each shows in its locator ({"page": n, "dashboard": ...})."""
    from pg.prescribe import dashboard_spec as DS
    from pg.render import pageshot
    from services.orchestrator.dashboard_step import aliased_files, drawn_slices, job_context

    why = pageshot.why_not()
    if why:
        return [], why
    row = next((r for r in DS.spec_rows(conn, job_id)
                if r["status"] == "current" and r["efm_version"] == version), None)
    if row is None:
        return [], f"step 12b has no current dashboard layout on locked version {version}"
    job, vctx, served = job_context(conn, job_id, confirm=True)
    _built, files, why = aliased_files(conn, job, vctx, served, row)
    if files is None:
        return [], why
    shots, _words, why = drawn_slices(conn, job_id, files, first=first, label=True)
    return shots, why


def dashboard_images(conn, task_id: str) -> dict[int, str]:
    """{image number: what it shows} for the dashboard images among a visual tester task's inputs."""
    rows = conn.execute("""SELECT s.locator_range FROM tasks t JOIN slices s ON s.id = ANY(t.input_slice_ids)
                            WHERE t.id = %s""", (task_id,)).fetchall()
    return {int(loc["page"]): str(loc["dashboard"]) for (loc,) in rows
            if isinstance(loc, dict) and loc.get("dashboard") and isinstance(loc.get("page"), int)}


def _no_shots_why(files: dict | None) -> str:
    from pg.render import pageshot

    if files is None:
        return "step 12b stored no page files"
    return pageshot.why_not() or NO_DASH_SHOTS


def _accepted(conn, task_id: str) -> dict | None:
    from services.orchestrator.queue.results import accepted_payload

    try:
        return accepted_payload(conn, task_id)
    except (FileNotFoundError, OSError, ValueError):
        return None


def _writer_sections(conn, world) -> list[str]:
    from services.orchestrator.write_step import s12_open, section_order

    return section_order(world, s12_open(conn, world.job_id))


def _page_sections(pdf_path, copy, writer_sections: list[str]) -> dict[int, list[str]]:
    """{page (1-based): the step-12 sections printed there}: each page belongs to the last section heading printed on
    or before it (headings from registry/copy.yaml, document order). Section 12's heading maps to its writer parts;
    a code-written section (2a) or the pages before section 1 map to nothing (the finding then falls back)."""
    from pg.render import readback
    from pg.render.document import section_titles

    if pdf_path is None:
        return {}
    try:
        pages = readback.pdf_pages(pdf_path)
    except (OSError, ValueError, RuntimeError):
        return {}
    titles = [(sid, readback.normalise(t)) for sid, t in section_titles(copy).items() if t]
    out, current = {}, None
    for n, text in enumerate(pages, 1):
        if readback.is_contents_page(text):
            continue
        body = readback.normalise(text)
        hits = [(body.rfind(t), sid) for sid, t in titles if t and t in body]
        if hits:
            current = max(hits)[1]
        if current == "s12":
            out[n] = [sid for sid in writer_sections if sid.startswith("s12_")]
        elif current in writer_sections:
            out[n] = [current]
    return out


def visual_problems(payload: dict | None, page_sections: dict[int, list[str]],
                    dashboard: dict[int, str] | None = None) -> tuple[list[dict], list[dict]]:
    """(failed checks for the gate, every flag for the report and the sign-off list). Blocking findings and checklist
    items not confirmed go back to step 12 with a `section` key; a blocking finding on a dashboard image (`dashboard`:
    {image number: what it shows}) goes back to step 12b (send_to "12b"); cosmetic findings only go to the sign-off
    list."""
    dashboard = dashboard or {}
    if payload is None:
        return ([{"check_id": "visual:tester_result", "pass": False, "section": "*",
                  "note": "the visual tester's result could not be read"}], [])
    fails, flags = [], []
    named = {sid for v in page_sections.values() for sid in v}
    checklist = payload.get("checklist") or {}
    located = any(f.get("severity") == "blocking" for f in payload.get("findings") or [])
    for key in VISUAL_KEYS:                 # a "problem" a blocking finding already locates is not counted twice
        item = checklist.get(key)
        if item is None or (item.get("verdict") not in ("ok", "not_applicable") and not located):
            note = (item or {}).get("note") or f"{key} was not confirmed by the visual tester"
            fails.append({"check_id": f"visual:{key}", "pass": False, "section": "*", "note": note})
            flags.append({"severity": "blocking", "kind": key, "page": None, "sections": ["*"], "text": note})
    for f in payload.get("findings") or []:
        loc = f.get("locator") or {}
        page = loc.get("page") if loc.get("kind") == "pdf" else None
        if isinstance(page, int) and page in dashboard:
            flag = {"severity": f.get("severity"), "kind": f.get("kind"), "page": page, "dashboard": dashboard[page],
                    "sections": [], "text": f.get("text") or ""}
            flags.append(flag)
            if f.get("severity") == "blocking":
                fails.append({"check_id": f"visual:dashboard:{f.get('kind')}", "pass": False, "send_to": "12b",
                              "note": f"Visual check, dashboard image {page} ({dashboard[page]}): {flag['text']}"})
            continue
        sections = ((page_sections.get(page) if isinstance(page, int) else None)
                    or [r for r in f.get("record_ids") or [] if r in named] or ["*"])
        flag = {"severity": f.get("severity"), "kind": f.get("kind"), "page": page, "sections": sections,
                "text": f.get("text") or ""}
        flags.append(flag)
        if f.get("severity") == "blocking":
            where = f"PDF page {page}" if page is not None else "the PDF"
            for sid in sections:
                fails.append({"check_id": f"visual:{sid}:{f.get('kind')}", "pass": False, "section": sid,
                              "note": f"Visual check, {where}: {flag['text']}"})
    return fails, flags


def _store_findings(conn, job_id: str, task_id: str, payload: dict | None) -> None:
    """Each finding once in `findings` (category = its kind; status open)."""
    if payload is None or conn.execute("SELECT 1 FROM findings WHERE task_id = %s LIMIT 1", (task_id,)).fetchone():
        return
    client_id = conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    for f in payload.get("findings") or []:
        conn.execute("""INSERT INTO findings (job_id, client_id, task_id, severity, category, locator)
                        VALUES (%s, %s, %s, %s, %s, %s::jsonb)""",
                     (job_id, client_id, task_id, f.get("severity"), str(f.get("kind")),
                      json.dumps(f.get("locator")) if f.get("locator") is not None else None))


def final_check_flags(conn, job_id: str) -> list[dict]:
    """04 §16 group 8, for the sign-off list: every flag of the latest visual tester run (a later run on a re-written
    playbook replaces an earlier one), and every check of the latest report that did not run (D145)."""
    from pg.storage import get_bytes

    rows = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                           WHERE j.id = %s""", (job_id,)).fetchall()
    if not rows:
        return []
    try:
        body = json.loads(get_bytes(report_key(job_id, int(rows[0][0]))))
    except (FileNotFoundError, OSError, ValueError):
        return []
    out = []
    for f in (body.get("visual_test") or {}).get("flags") or []:
        where = (f"dashboard image {f['page']} ({f['dashboard']})" if f.get("dashboard") else
                 f"PDF page {f['page']}" if f.get("page") is not None else "the PDF")
        what = "must be fixed" if f.get("severity") == "blocking" else "small"
        out.append({"group": "final_check_flags",
                    "text": f"Final visual check, {where} ({what}): {f.get('text') or f.get('kind')}", "detail": f})
    out += [{"group": "final_check_flags", "text": f"Final check {p['check_id']} did not run: {p['why']}.",
             "detail": p} for p in (body.get("pending") or []) if body.get("may_pass")]
    return out
