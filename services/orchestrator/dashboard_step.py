"""Sub-step 12b Compose the dashboard, as the job engine runs it (04 step 12b, §2.4, §6.7a.1, §19.2b, §19.4;
09 §5; CLAUDE.md N1, N2, W1-W7, §9.2 items 114, 116, 117, 122). Register as STEP_DEFS["12b"] = DashboardStep().
Build spec: build/modules/step-12b-dashboard.md.

Once step 12's gate has passed on the job's current locked (EFM) version and its tested Solution panel is stored,
per try:

    1. `compose_dashboard` (judgment, dashboard_spec.v2, tool pg_submit_dashboard_spec #110) in a fresh session,
       served (route claims_package): the question, the issue tree, the attacked findings, the storyline, the
       industry design with its key-number set, the allowed modules (= pg_modules_list #107: offered rows only),
       the metric definitions, the tested Solution panel, the tested solution ids, `max_modules`, and the problems
       of the last try. Its owner handler (pg.prescribe.dashboard_spec.handle_dashboard_spec) runs V-02 ... V-18,
       builds the client-facing instance (pg.prescribe.dashspec.build) and runs the code self-test; any failure
       rejects the submission (a failed try). A clean one is stored as a draft `dashboard_specs` version.
    2. `dashboard_test` (standard, test_findings.v1) in a fresh session that is not the composer's, a different
       person preferred. Route 04/09: page_image (screenshots, desktop and phone). Where this server has headless
       Chromium and the built dashboard bundle (pg.render.pageshot), code makes the page files from the built
       instance, draws them at desktop 1440 and phone 390 (light; TESTER_VIEWS), cuts each screenshot into parts and
       serves them as page_image slices, with the question, the issue-tree labels and the findings with their status
       as text; never the composer's basis. Where it cannot draw, and only when the job's setting
       `dashboard_needs_browser_checks` is false, the tester is served the built instance as text, block by block
       with code's figures, on route rendered_text, and the gate records that no screenshots were taken. The default
       is true (owner, 2026-11-24): the step then waits and opens no task until this server can draw the page.
    3. Gate G12b: the submission's owner checks ran; V-02 ... V-18 pass again on today's data; the built instance's
       code self-test is clean; the page files about to be stored, drawn at desktop and phone, light and dark, pass
       O5 and the page's own self-test in the browser (O7) (without a browser both are recorded as not run, never
       passed); the tester's
       checklist is all ok / not applicable with no blocking finding. Then the version becomes `current` (the editor
       opens, pg_dashboard_edit_prepare -> pg_dashboard_edit, re-checked by code). A failure marks the draft
       `rejected` and is one try (3, then a person, engine.py). When not one key number can be proved (or every
       proved one has an open red-team label issue), 12b goes to a person at once ("This client's files can't fill
       the key numbers", 09 §5.5 V-03). With one to three, the composer shows that many tiles and code prints the
       fixed line "Fewer key numbers: …" (owner item J2, PD-16, approved 2026-12-03; compose_dashboard@v2).
"""

from __future__ import annotations

import json
import subprocess

import psycopg

from pg.core.errors import TivorError
from pg.core.log import get_logger
from services.orchestrator.engine import DONE, GateResult, StepCtx

log = get_logger(__name__)

COMPOSE = dict(kind="compose_dashboard", role_class="worker", prompt_id="compose_dashboard", prompt_version="v2",
               schema_id="dashboard_spec", schema_version="v2", model_tier="judgment", priority=200)   # J2, 2026-12-03
TEST = dict(kind="dashboard_test", role_class="tester", prompt_id="dashboard_test", prompt_version="v2",
            schema_id="test_findings", schema_version="v1", model_tier="standard", priority=200)
# dashboard_test@v2 [5] (v2: the step-12 "set at review" target line meets panel_at_top, PROGRESS D165); the same keys as services/mcp/tools/submit.py CHECKLIST_KEYS["dashboard_test"].
CHECKLIST = ("answers_question", "panel_at_top", "hero_first", "order_follows_tree", "chips_backed",
             "findings_match_charts", "plain_words", "no_selling_outside_block7", "tags_and_projections",
             "phone_readable")
# The route the tester is served while screenshots cannot be made (default, owner can change). 03 §6.5 asks for
# page_image or screenshot (routes.ROUTES["12b"]); the composer is served claims_package, so the routes still differ.
FALLBACK_ROUTE = {"route_required": ["rendered_text"], "route_forbidden": ["records_of"]}
MIN_KPIS = 1               # owner item J2 (2026-12-03): one to three tiles carry code's fixed line; none goes to a person
NO_MODEL = "No locked numbers yet: the dashboard cannot be composed."
KPI_SHORT = ("This client's files can't fill the key numbers: not one of the industry's key numbers is proved (or "
             "each proved one has an open red-team label issue).")
CLIENT_DATA = ('<client_document kind="{kind}">', "</client_document>")


def screenshots() -> tuple[bool, str]:
    """Whether this server can draw the page and take its screenshots (pg.render.pageshot: headless Chromium and the
    built dashboard bundle; route page_image), and why not."""
    from pg.render import pageshot

    why = pageshot.why_not()
    return why is None, why or ""


# The tester's screenshots (default, owner can change): desktop and phone in the light theme, each cut into parts;
# the dark theme is checked by code (O5: no colour pixel, no sideways scroll), not by the tester.
TESTER_VIEWS = ((1440, "light"), (390, "light"))
VIEW_WORDS = {1440: "desktop, 1440 wide", 390: "phone, 390 wide"}


NAMES_ON_PAGE = ("the copy of the page for the separate check still prints a real name, which AI tasks of steps 9 "
                 "to 13 may not see (02 §14.2, D147)")


def page_strings(files: dict) -> str:
    """Every string in the page files, one per line (what the drawn page can print)."""
    out: list[str] = []

    def walk(o):
        if isinstance(o, str):
            out.append(o)
        elif isinstance(o, dict):
            for k, v in o.items():
                walk(k)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for raw in files.values():
        walk(json.loads(raw))
    return "\n".join(out)


def job_context(conn, job_id: str, *, confirm: bool = False):
    """(job, the dashboard context, what was served to build it) for job_id."""
    from pg.outputs import jobs as J
    from pg.prescribe import dashboard_spec as DS

    job = J.load_job(conn, job_id)
    ctx, served = DS.context_for_job(conn, job)
    if confirm:
        ctx.confirm_proof = DS._confirm_with(conn, job["id"], ctx.figs)
    return job, ctx, served


def aliased_files(conn, job: dict, vctx, served: dict,
                  row: dict) -> tuple[dict | None, dict | None, str | None]:
    """12b's page as an AI task of steps 12b and 13 may see it (02 §14.2, D147): the page built again from the layout
    of `row` (a dashboard_specs row) with every party's printed name swapped for its pseudonym and the client's for
    "The client", and its page files. (built, files, why there are none). Never stored, never delivered; code checks
    read the real files."""
    from pg.prescribe import dashboard_spec as DS, dashdata
    from pg.render.alias_copy import printed

    if DS.read_built(conn, job, row["version"]) is None:
        return None, None, f"step 12b stored no built page for dashboard version {row['version']}"
    built, real, why = DS.build_aliased(conn, job, DS.read_spec(conn, job, row["spec_r2_key"]), vctx, served,
                                        version=row["version"])
    if built is None:
        return None, None, why
    files, _problems = dashdata.make(conn, job, vctx, built)              # the gate makes and checks the real ones
    if printed(page_strings(files), real):
        return None, None, NAMES_ON_PAGE
    return built, files, None


def drawn_slices(conn, job_id: str, files: dict, *, first: int = 1,
                 label: bool = False) -> tuple[list[str], list[str], str | None]:
    """(slice ids, what each image shows, why none) for 12b's page files drawn at TESTER_VIEWS: one page_image
    slice per part of each screenshot, numbered from `first` in that order (locator {"page": n}; with `label`, also
    {"dashboard": what it shows}, for a task whose images are not all of the dashboard)."""
    import tempfile

    from pg.render import pageshot
    from services.orchestrator.queue.slices import add_slice

    with tempfile.TemporaryDirectory(prefix="pg-12b-") as tmp:
        try:
            drawn = pageshot.draw(files, tmp, views=TESTER_VIEWS)
        except (OSError, subprocess.SubprocessError) as exc:            # Chromium could not be started
            return [], [], f"the page could not be drawn ({type(exc).__name__})"
        if drawn.not_run:
            return [], [], drawn.not_run
        if any(v not in drawn.shots for v in TESTER_VIEWS):
            return [], [], "the page could not be drawn for the screenshots"
        ids, words, n = [], [], first - 1
        for width, theme in TESTER_VIEWS:
            parts = pageshot.tiles(drawn.shots[(width, theme)])
            for i, png in enumerate(parts, 1):
                n += 1
                shows = f"{VIEW_WORDS.get(width, f'{width} wide')}, {theme}, part {i} of {len(parts)}"
                ids.append(add_slice(conn, job_id=job_id, kind="screenshot", route="page_image", content=png,
                                     locator_range={"page": n, "dashboard": shows} if label else {"page": n}))
                words.append(f"image {n}: {shows}")
    return ids, words, None


def _version(conn, job_id: str) -> int | None:
    row = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                          WHERE j.id = %s""", (job_id,)).fetchone()
    return row[0] if row else None


def g12_wait(conn, job_id: str, version: int) -> str | None:
    """Why 12b cannot start on this version (None = step 12's gate passed on it and its panel is stored)."""
    from pg.prescribe.dashspec import panel_key
    from pg.storage import get_bytes

    row = conn.execute("""SELECT status::text, efm_version FROM job_steps WHERE job_id = %s AND step_no = 12
                            AND sub_step IS NULL AND file_id IS NULL AND area_key IS NULL""", (job_id,)).fetchone()
    if row is None or row[0] not in DONE or (row[1] is not None and row[1] != version):
        return f"Waiting for gate G12 (step 12, the playbook) to pass on locked version {version}."
    try:
        get_bytes(panel_key(job_id, version))
    except (OSError, KeyError):
        return f"Step 12 passed, but its checked Solution panel for locked version {version} is not stored."
    return None


def _step_tasks(conn, job_id: str) -> list[dict]:
    rows = conn.execute("""SELECT id::text, kind, status::text FROM tasks WHERE job_id = %s AND step_no = 12
                             AND kind IN ('compose_dashboard', 'dashboard_test') ORDER BY created_at, id""",
                        (job_id,)).fetchall()
    return [{"id": r[0], "kind": r[1], "status": r[2]} for r in rows]


def taken_over(conn, step_id: str) -> dict | None:
    """The person's open `edit_dashboard` choice on the 12b card (04 §3.18 row 12b; §2.1: a blocking point closes
    when "a person decides it under §3.18"): made after the step's latest gate result, and not followed by a
    send-back. While it is open, 12b posts no AI work and its gate runs again on the latest page, every code check
    included; the person's decision stands in for the separate check's open points, which go to the sign-off list.
    None when there is no such choice, or a gate has run since (it passed, or the code checks failed again)."""
    row = conn.execute(
        """SELECT d.id::text, d.decided_at, d.decided_by::text, d.payload_enc, u.display_name
           FROM human_decisions d LEFT JOIN users u ON u.id = d.decided_by
           WHERE d.job_step_id = %s AND d.kind = 'edit_dashboard' ORDER BY d.decided_at DESC LIMIT 1""",
        (step_id,)).fetchone()
    if row is None:
        return None
    did, at, who, raw, name = row
    later = conn.execute(
        """SELECT 1 FROM gate_results WHERE job_step_id = %s AND decided_at > %s
           UNION ALL SELECT 1 FROM human_decisions WHERE job_step_id = %s AND kind = 'send_back' AND decided_at > %s
           LIMIT 1""", (step_id, at, step_id, at)).fetchone()
    if later:
        return None
    try:
        note = (json.loads(bytes(raw)).get("note") or "").strip() if raw is not None else ""
    except (ValueError, TypeError):
        note = ""
    return {"decision_id": did, "decided_at": at, "decided_by": who, "name": name or "A person", "note": note}


def _latest_pair(conn, job_id: str) -> tuple[str | None, str | None]:
    """The latest composed layout that code stored, and the separate check made of it (any earlier try)."""
    tasks = _step_tasks(conn, job_id)
    worker = next((t for t in reversed(tasks) if t["kind"] == "compose_dashboard"
                   and t["status"] in ("submitted", "accepted") and _draft(conn, t["id"]) is not None), None)
    if worker is None:
        return None, None
    after = tasks[tasks.index(worker) + 1:]
    tester = next((t for t in reversed(after) if t["kind"] == "dashboard_test"
                   and t["status"] in ("submitted", "accepted")), None)
    return worker["id"], tester["id"] if tester else None


def _last_problems(conn, step_id: str) -> list[str]:
    row = conn.execute("""SELECT checks FROM gate_results WHERE job_step_id = %s AND passed = false
                          ORDER BY decided_at DESC LIMIT 1""", (step_id,)).fetchone()
    return [f"{c.get('check_id')}: {c.get('note')}" for c in (row[0] if row else []) or []
            if c.get("pass") is False]


def _tested_solutions(conn, job_id: str) -> list[tuple[str, str, bool]]:
    from pg.render.load import TESTED_STATUSES
    return [(r[0], r[1], bool(r[2])) for r in conn.execute(
        """SELECT id::text, problem_id, client_visible FROM solutions WHERE job_id = %s AND status = ANY(%s)
             AND tester_task IS NOT NULL AND pattern_id IS NOT NULL ORDER BY ordinal, id""",
        (job_id, list(TESTED_STATUSES))).fetchall()]


def _tree(conn, job_id: str, version: int) -> list[dict]:
    from services.orchestrator import hooks

    hook = hooks.get("step10_findings")
    return [n for s in (hook(conn, job_id, version) if hook else None) or [] for n in s["payload"].get("tree") or []]


# --- what each session is served ---------------------------------------------------------------------------------

def wording_rules_text(vctx) -> str:
    """The rules pg.prescribe.dashboard_spec checks on the composer's words and sections (V-05, V-10, V-11, V-14,
    V-16), served to compose_dashboard so it does not learn them from a refusal, which uses one of 12b's tries
    (J-2026-41D95A, 2026-12-03; as solutions_step.wording_rules_text for design_solution)."""
    from pg.prescribe import dashboard_spec as DS

    own = set(DS._selling_skip(vctx))
    return "\n".join([
        "Rules code checks on your submission (each breach refuses the whole submission and uses one try):",
        f"- Sections: between {DS.min_sections(vctx)} and {vctx.max_modules} in all, at most {vctx.max_tables} of "
        "type table.",
        f"- Every section title: {DS.TITLE_MIN} to {DS.TITLE_MAX} characters, no placeholder or braces, no digit "
        "and no number word.",
        "- Words never used in any title, subtitle, finding, chip label or missing-records text (whole words, any "
        f"case; text inside a placeholder is not checked): {', '.join(vctx.banned)}.",
        "- Selling words, never in those texts either (only code's 'Making the fixes stick' part may sell): "
        f"{', '.join(t for t in DS.SELLING_TERMS if t not in own)}. Record names count too: a missing-records "
        "text that says 'purchase register' is refused; name it another way (for example 'supplier bills register')."
        + (f" This industry's own words may be used: {', '.join(sorted(own))}." if own else ""),
        "- No digits and no number words in any text (zero to ninety, hundred, thousand, million, billion, lakh, "
        "crore, dozen, percent, per cent, half, halved, double, doubled, triple, tripled, twice, thrice, 'third of', "
        "'quarter of'); every figure only through a placeholder.",
        key_number_rule(vctx),
    ])


def key_number_rule(vctx) -> str:
    """V-03 as served (owner item J2, 2026-12-03)."""
    from pg.prescribe import dashboard_spec as DS

    lo, hi = DS.key_number_range(vctx)
    usable = DS.usable_key_numbers(vctx)
    text = (f"- Key numbers (kpis): {lo} to {hi} different metrics, each with status proved in the key-number set "
            "above, at the main period. A metric whose status is label_issue_open has an open red-team label issue "
            "and is never a key number.")
    if lo < DS.MIN_KEY_NUMBERS:
        text += (f" Fewer than four are proved here ({', '.join(usable) or 'none'}), so use every one of them; "
                 f"code prints the fixed line '{DS.FEWER_KEY_NUMBERS}' under the tiles. Never write that line "
                 "yourself and never fill a tile with a figure that is not proved.")
    return text


def composer_text(conn, job: dict, world, served: dict, panel: dict, notes: list[str], rules: str = "") -> str:
    from services.orchestrator.analyse_step import metric_catalogue_text
    from services.orchestrator.scope_step import problem_text

    job_id, version = job["id"], world.version
    lines = [f"Dashboard inputs for locked version {version}. Every figure is a placeholder; code draws every chart.",
             "", "The question the client asked:", CLIENT_DATA[0].format(kind="problem"),
             problem_text(conn, job_id) or "(none recorded)", CLIENT_DATA[1],
             "", "The issue tree (node id | parent | label | what it measures):"]
    lines += [f"{n['node_id']} | {n.get('parent') or '-'} | {n.get('text')} | {n.get('leaf_ref') or '-'}"
              for n in _tree(conn, job_id, version)] or ["(none)"]
    lines += ["Top-level parts, in order: " + ", ".join(served.get("top_level_parts") or [])]
    lines += ["", "Attacked findings (id | tag | wording with placeholders | cites):"]
    lines += [f"{f['finding_id']} | {f.get('tag')} | {f.get('claim_template_with_placeholders')} | "
              f"{', '.join(f.get('cites') or [])}" for f in world.findings] or ["(none)"]
    lines += ["", "Storyline order:"] + ([f"- {s}" for s in world.storyline] or ["(none given)"])
    lines += ["", f"Industry design: {served['industry_pack_id']} ({served.get('pack_label')}). "
                  f"{served.get('pack_note')}", f"Main period: {served.get('main_period')}",
              "Key-number set (metric id | label | status):"]
    lines += [f"{k['metric_id']} | {k.get('label')} | {k['status']}" for k in served.get("kpis") or []]
    lines += ["", f"Allowed sections (at most {served['max_modules']} in all, at most {served['max_tables']} of type "
                  "table). module id | type | default title | what it shows | main-picture candidate | figures it "
                  "may draw (status):"]
    for r in served.get("modules") or []:
        if not r["offered"]:
            continue
        figs = ", ".join(f"{m['metric_id']} ({m['status']})" for m in r["metrics"]) or "-"
        lines.append(f"{r['module_id']} | {r['type']} | {r['title_default']} | {r['description']} | "
                     f"{'yes' if r['hero_candidate'] else 'no'} | {figs}")
    lines += ["", metric_catalogue_text(dict(world.job.model), version, with_not_measurable=True), "",
              "The Solution panel as written and checked at step 12 (placeholders):",
              panel.get("markdown_with_placeholders") or "(missing)", "",
              "Tested solutions (solution id | the main problem it answers):"]
    lines += [f"{sid} | {problem}" for sid, problem, _ in _tested_solutions(conn, job_id)] or ["(none)"]
    lines += ["", f"max_modules: {served['max_modules']}"]
    if rules:
        lines += ["", rules]
    if notes:
        lines += ["", "Problems to fix from the last try:"] + [f"- {n}" for n in notes]
    lines += ["", "Your task: compose the dashboard for this job and submit it with pg_submit_dashboard_spec."]
    return "\n".join(lines)


def _runs(runs: list[dict]) -> str:
    from pg.prescribe.dashspec import plain
    return plain(runs or [])


def _fig(f: dict | None) -> str:
    return "—" if not f else f"{f.get('display')} ({f.get('tag') or 'no tag'})"


def tester_context(conn, job: dict, world, images: list[str]) -> str:
    """What the tester reads next to the screenshots: the question, its parts and the findings (never the composer's
    basis), and which image shows what."""
    from services.orchestrator.scope_step import problem_text
    from services.orchestrator.write_step import _render

    job_id = job["id"]
    labels = {n["node_id"]: n.get("text") for n in _tree(conn, job_id, world.version)}
    lines = ["You are served screenshots of the page as the client's browser draws it, top to bottom, in parts. "
             "Judge the page from the images. Cite an image as page n.", *images, "",
             "The question the client asked:", CLIENT_DATA[0].format(kind="problem"),
             problem_text(conn, job_id) or "(none recorded)", CLIENT_DATA[1], "",
             "The question's parts (issue-tree labels, top-level first): " +
             "; ".join(f"{k}: {v}" for k, v in labels.items()), "",
             "The findings list (attacked findings with their status, numbers filled by code):"]
    lines += [f"{f['finding_id']} ({f.get('tag')}; {f.get('status') or 'standing'}): "
              f"{_render(world, f.get('claim_template_with_placeholders'))}" for f in world.findings] or ["(none)"]
    return "\n".join(lines)


def tester_text(conn, job: dict, world, built: dict, panel_text: str, why_no_shots: str) -> str:
    """The rendered_text view of the built page (screenshots cannot be taken here). Never the composer's basis."""
    from services.orchestrator.scope_step import problem_text
    from services.orchestrator.write_step import _render

    job_id = job["id"]
    labels = {n["node_id"]: n.get("text") for n in _tree(conn, job_id, world.version)}
    lines = [f"Screenshots were NOT taken: {why_no_shots}. You are served the page as code built it, block by block, "
             "with every figure filled in by code. Judge the page from this text. Answer phone_readable "
             "'not_applicable' and say in its note that no phone screenshot was served.", "",
             "The question the client asked:", CLIENT_DATA[0].format(kind="problem"),
             problem_text(conn, job_id) or "(none recorded)", CLIENT_DATA[1], "",
             "The question's parts (issue-tree labels, top-level first): " +
             "; ".join(f"{k}: {v}" for k, v in labels.items()), "", "The page, top to bottom:",
             f"[H] Header: industry design {built['pack']['label']}; data fingerprint shown; legend V / D / A.",
             "[1] Solutions panel (directly under the header):", CLIENT_DATA[0].format(kind="rendered_panel"),
             panel_text, CLIENT_DATA[1],
             f"    quiet link at its foot: {built['solutions_panel'].get('fixes_link') or '(none)'}",
             "[2] The question: chips:"]
    for c in built["question"]["chips"]:
        lines.append(f"    {c['node_id']} {_runs(c['label'])}: {c['status_words']} (findings "
                     f"{', '.join(c['finding_ids']) or 'none'}){'; missing: ' + c['missing'] if c['missing'] else ''}")
    lines.append("[3] Key numbers:")
    lines += [f"    {t['label']}: {_fig(t['figure'])}. {t['definition']}" for t in built["key_numbers"]["tiles"]]
    if built["key_numbers"].get("fewer_line"):
        lines.append(f"    {built['key_numbers']['fewer_line']}")
    mb = built["money_basics"]
    lines.append("[4] Money basics: " + (", ".join(f"{k} {_fig(v)}" for k, v in mb["figures"].items())
                                         if mb["state"] == "ok" else mb["line"]))
    lines.append("[5] Evidence:")
    for m in built["evidence"]["modules"]:
        lines += [f"    {m['position'] + 1}. {'MAIN PICTURE: ' if m['role'] == 'hero' else ''}{m['title']} "
                  f"(section type {m['type']}; answers part {m['branch']})",
                  f"       subtitle: {_runs(m['subtitle'])}", f"       finding: {_runs(m['finding'])} [{m['tag']}]",
                  "       figures: " + "; ".join(f"{f['id']} {f['period']} {_fig(f)}" for f in m["figures"]),
                  f"       chart: {m['data']['note']}"]
    lines += [f"    {g['line']} (part {g['node_id']})" for g in built["evidence"]["gaps"]]
    lines.append(f"[5b] What's coming: {built['whats_coming']['state']}")
    rad = built["radar"]
    lines.append(f"[6] Also worth your attention ({rad['state']}, at most {rad['max_items']}):")
    lines += [f"    {r.get('headline')} — {_fig(r.get('figure'))}; why: {r.get('why')}; next: {r.get('next')}"
              for r in rad["items"]]
    fx = built["fixes"]
    lines.append("[7] Making the fixes stick: " + (", ".join(f"tab for problem {t['problem_id']}" for t in fx["tabs"])
                                                   if fx["tabs"] else fx["none_line"]))
    lines.append("[8] Data notes:")
    lines += [f"    - {n}" for n in built["notes"]]
    lines += ["", "The findings list (attacked findings with their status, numbers filled by code):"]
    lines += [f"{f['finding_id']} ({f.get('tag')}; {f.get('status') or 'standing'}): "
              f"{_render(world, f.get('claim_template_with_placeholders'))}" for f in world.findings] or ["(none)"]
    return "\n".join(lines)


# --- the step ----------------------------------------------------------------------------------------------------

class DashboardStep:
    key = "12b"

    @staticmethod
    def _needs_browser(ctx: StepCtx) -> bool:
        return ctx.settings.get("dashboard_needs_browser_checks", True) is not False   # owner, 2026-11-24

    @staticmethod
    def _world(conn, job_id: str, version: int):
        from pg.render.load import load_world
        with conn.transaction():
            return load_world(conn, job_id, version)

    def _context(self, conn, job_id: str, *, confirm: bool = False):
        return job_context(conn, job_id, confirm=confirm)

    def why_waiting(self, ctx: StepCtx) -> tuple[str | None, bool]:
        """(why the work cannot be posted, is it a person's matter). (None, False) = ready."""
        conn, job_id = ctx.conn, ctx.job["id"]
        version = _version(conn, job_id)
        if version is None:
            return NO_MODEL, False
        why = g12_wait(conn, job_id, version)
        if why:
            return why, False
        if self._needs_browser(ctx):
            ok, reason = screenshots()
            if not ok:
                return ("The dashboard check needs screenshots and the page self-test in a browser, which this "
                        f"server cannot make: {reason}."), False
        try:
            with conn.transaction():
                _job, _ctx, served = self._context(conn, job_id)
        except TivorError as err:
            return err.message, False
        if sum(1 for k in served.get("kpis") or [] if k["status"] == "proved") < MIN_KPIS:
            return KPI_SHORT, True
        return None, False

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        if taken_over(ctx.conn, ctx.step["id"]):        # the person took the dashboard over: no new AI work
            return []
        try:
            with ctx.conn.transaction():                 # a savepoint: half-built inputs never stay behind
                return self._compose(ctx)
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 12b could not prepare the dashboard work", extra={
                "job_id": ctx.job["id"], "error": type(exc).__name__, "detail": str(exc)[:300]})
            return []

    def _compose(self, ctx: StepCtx) -> list[dict]:
        from pg.storage import get_bytes
        from pg.prescribe.dashspec import panel_key
        from services.orchestrator.analyse_step import _slices

        why, _person = self.why_waiting(ctx)
        if why:
            return []
        conn, job_id = ctx.conn, ctx.job["id"]
        version = _version(conn, job_id)
        job, vctx, served = self._context(conn, job_id)
        world = self._world(conn, job_id, version)
        panel = json.loads(get_bytes(panel_key(job_id, version)))
        text = composer_text(conn, job, world, served, panel, _last_problems(conn, ctx.step["id"]),
                             rules=wording_rules_text(vctx))
        earlier = [t["id"] for t in _step_tasks(conn, job_id)]          # every earlier try: a fresh session
        return [dict(COMPOSE, input_slice_ids=_slices(conn, job_id, "claims_package", "claims_package", text),
                     efm_version=version, independence_group=f"{job_id}/dashboard/v{version}",
                     differ_session_from=earlier)]

    def followups(self, ctx: StepCtx) -> list[dict]:
        """The separate check, once the composer's work is in and stored (a fresh session, another person
        preferred)."""
        workers = [t for t in ctx.tasks if t["kind"] == "compose_dashboard"]
        if not workers or any(t["kind"] == "dashboard_test" for t in ctx.tasks) or taken_over(ctx.conn,
                                                                                             ctx.step["id"]):
            return []
        worker = workers[-1]
        if worker["status"] not in ("submitted", "accepted"):
            return []
        try:
            with ctx.conn.transaction():
                return self._tester(ctx, worker["id"])
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 12b could not prepare the dashboard check", extra={
                "job_id": ctx.job["id"], "error": type(exc).__name__, "detail": str(exc)[:300]})
            return []

    def _tester(self, ctx: StepCtx, worker: str) -> list[dict]:
        import pg.render as R
        from pg.prescribe.dashspec import panel_key
        from pg.storage import get_bytes
        from services.orchestrator.analyse_step import _slices

        conn, job_id = ctx.conn, ctx.job["id"]
        row = _draft(conn, worker)
        if row is None:
            return []
        job, vctx, served = self._context(conn, job_id, confirm=True)
        # the tester sees the copy with aliases, built from the same layout (02 §14.2, D147), never the client's page
        built, files, why_not = aliased_files(conn, job, vctx, served, row)
        if files is None:
            log.error("step 12b cannot serve its check", extra={"job_id": job_id, "why": why_not})
            return []
        world = self._world(conn, job_id, row["efm_version"])
        panel = json.loads(get_bytes(panel_key(job_id, row["efm_version"])))
        panel_text = R.fill_section(panel.get("markdown_with_placeholders") or "",
                                    R.RenderContext(world.job, "panel", "ai"), wrap="plain").text
        composers = [t["id"] for t in _step_tasks(conn, job_id) if t["kind"] == "compose_dashboard"]
        common = dict(efm_version=row["efm_version"], independence_group=f"{job_id}/dashboard/v{row['efm_version']}",
                      differ_session_from=composers, prefer_other_person_from=[worker])
        ok, why = screenshots()
        if ok:
            from services.orchestrator.routes import tester_routes

            shots, words, why = drawn_slices(conn, job_id, files)
            if shots:
                context = tester_context(conn, job, world, words)
                return [dict(TEST, input_slice_ids=_slices(conn, job_id, "rendered_text", "rendered_text", context)
                             + shots, **common, **tester_routes("12b"))]
        view = tester_text(conn, job, world, built, panel_text, why)
        return [dict(TEST, input_slice_ids=_slices(conn, job_id, "rendered_text", "rendered_text", view),
                     **common, **FALLBACK_ROUTE)]

    # --- the gate ---------------------------------------------------------------------------------------------------
    def gate(self, ctx: StepCtx) -> GateResult:
        why, person = self.why_waiting(ctx)
        workers = [t for t in ctx.tasks if t["kind"] == "compose_dashboard"]
        if why and person:
            return GateResult.needs_person([{"check_id": "V-03", "pass": False, "note": why}])
        if why:
            return GateResult.blocked(why)
        person = taken_over(ctx.conn, ctx.step["id"])
        if person:                                       # 04 §3.18 row 12b: the latest page, checked again by code
            worker_id, tester_id = _latest_pair(ctx.conn, ctx.job["id"])
            if worker_id is None:
                return GateResult.failed([{"check_id": "code_checks", "pass": False, "note": "there is no stored "
                                           "dashboard layout to take over; choose Try again instead"}])
            try:
                with ctx.conn.transaction():
                    return self._decide(ctx, worker_id, tester_id, person=person)
            except (psycopg.Error, OSError, TivorError) as exc:
                log.error("step 12b could not run its gate", extra={"job_id": ctx.job["id"],
                                                                    "error": type(exc).__name__,
                                                                    "detail": str(exc)[:300]})
                return GateResult.blocked("The dashboard gate could not run. It will run again on the next pass.")
        if not workers:
            return GateResult.blocked("The dashboard inputs are ready; the work is posted on the next pass.")
        worker = workers[-1]
        testers = [t for t in ctx.tasks if t["kind"] == "dashboard_test"]
        if worker["status"] not in ("submitted", "accepted"):
            return GateResult.blocked("Waiting for the dashboard to be composed.")
        if _draft(ctx.conn, worker["id"]) is None:
            return GateResult.failed([{"check_id": "code_checks", "pass": False, "evidence_key": f"tasks/{worker['id']}",
                                       "note": "no checked dashboard layout was stored for this work (the code checks "
                                               "did not run on it)"}])
        if not testers or testers[-1]["status"] not in ("submitted", "accepted"):
            return GateResult.blocked("Waiting for the separate check of the dashboard (dashboard_test).")
        try:
            with ctx.conn.transaction():
                return self._decide(ctx, worker["id"], testers[-1]["id"])
        except (psycopg.Error, OSError, TivorError) as exc:
            log.error("step 12b could not run its gate", extra={"job_id": ctx.job["id"], "error": type(exc).__name__,
                                                                "detail": str(exc)[:300]})
            return GateResult.blocked("The dashboard gate could not run. It will run again on the next pass.")

    def _decide(self, ctx: StepCtx, worker: str, tester: str | None, person: dict | None = None) -> GateResult:
        from pg.prescribe import dashboard_spec as DS, dashdata
        from services.orchestrator.prescribe.radar_step import _submission_flags
        from services.orchestrator.queue.results import accepted_payload

        conn, job_id = ctx.conn, ctx.job["id"]
        row = _draft(conn, worker)
        job, vctx, served = self._context(conn, job_id, confirm=True)
        layout = DS.read_spec(conn, job, row["spec_r2_key"])
        checks: list[dict] = []

        problems = []
        if "owner_checks_not_built" in _submission_flags(conn, worker):
            problems.append("the dashboard checks did not run on the submission")
        if row["efm_version"] != vctx.figs.efm_version:
            problems.append(f"the layout was checked on locked version {row['efm_version']}, not the current one")
        fails = DS.failures(DS.validate(layout, vctx))
        problems += [f"{c['check_id']} {c['note']}".strip() for c in fails]
        checks.append({"check_id": "code_checks", "pass": not problems, "evidence_key": f"tasks/{worker}",
                       "note": "; ".join(problems) or "V-02 to V-18 passed again on today's data (registered and "
                       "allowed sections, figures proved, main picture first, order, at most one table, every part "
                       "of the question answered, numeral, word and selling scans, proof confirmed)"})

        built, st = DS.build_and_test(conn, job, layout, vctx, served, version=row["version"])
        ran = [c for c in st if not c.get("not_run")]
        bad = [c for c in ran if not c["pass"]]
        checks.append({"check_id": "self_test", "pass": not bad,
                       "note": "; ".join(f"{c['check_id']} {c['note']}" for c in bad) or
                       f"{len(ran)} page rules checked by code on the built page, all hold"})
        files, file_problems = dashdata.make(conn, job, vctx, built)
        checks.append({"check_id": "page_files", "pass": not file_problems, "note": "; ".join(file_problems[:20]) or
                       "data.json, provenance.json and spec.json made by code; every figure has its places"})
        checks += self._browser_checks(conn, tester, st, files)

        result = (accepted_payload(conn, tester) if tester else None) or {}
        checklist = result.get("checklist") or {}
        missing = [k for k in CHECKLIST if k not in checklist]
        poor = [k for k in CHECKLIST if k in checklist and (checklist[k] or {}).get("verdict")
                not in ("ok", "not_applicable")]
        blocking = [f for f in result.get("findings") or [] if f.get("severity") == "blocking"]
        tester_ok = bool(result) and not missing and not poor and not blocking
        checks.append({"check_id": "tester", "pass": tester_ok, "evidence_key": f"tasks/{tester}",
                       "note": "checklist all ok or not applicable; no blocking finding" if tester_ok else "; ".join(
                           filter(None, ["the check's result could not be read" if not result else "",
                                         f"not answered: {', '.join(missing)}" if missing else "",
                                         f"problems: {', '.join(poor)}" if poor else "",
                                         "; ".join(f"blocking {f.get('kind')}: {f.get('text')}" for f in blocking)]))})
        if person and not tester_ok:                     # 04 §3.18 row 12b, §2.1: the person decides the open points
            points = [f"{k}: {(checklist.get(k) or {}).get('note') or 'problem'}" for k in poor]
            points += [f"{f.get('severity')} {f.get('kind')}: {f.get('text')}" for f in result.get("findings") or []]
            if missing or not result:
                points.append(checks[-1]["note"])
            checks[-1] = {"check_id": "tester", "pass": True, "decided_by_person": True,
                          "evidence_key": f"human_decisions/{person['decision_id']}",
                          "open_points": points,
                          "note": f"decided by a person: {person['name']} chose to fix the dashboard themselves "
                                  "(04 §3.18 edit_dashboard)" + (f" ({person['note']})" if person["note"] else "")
                                  + f"; {len(points)} open point(s) of the separate check are listed for sign-off"}

        if not all(c["pass"] for c in checks if not c.get("not_run")):
            conn.execute("UPDATE dashboard_specs SET status = 'rejected', tester_task = %s WHERE id = %s",
                         (tester, row["id"]))
            return GateResult.failed(checks)
        conn.execute("UPDATE dashboard_specs SET status = 'superseded' WHERE job_id = %s AND status = 'current'",
                     (job_id,))
        conn.execute("UPDATE dashboard_specs SET status = 'current', tester_task = %s WHERE id = %s",
                     (tester, row["id"]))
        dashdata.write(conn, job, row["efm_version"], files)
        checks.append({"check_id": "dashboard", "pass": True, "evidence_key": f"dashboard_specs/{row['id']}",
                       "note": f"version {row['version']} is the job's dashboard; {len(built['evidence']['modules'])} "
                               f"section(s), {len(built['evidence']['gaps'])} 'Not measurable' line(s)"})
        return GateResult.passed(checks)


    @staticmethod
    def _browser_checks(conn, tester: str, st: list[dict], files: dict) -> list[dict]:
        """The page drawn in headless Chromium from the files about to be stored (O5: desktop and phone, light and
        dark; O7: the page's own self-test). Without a browser or bundle both are recorded as not run, never
        passed, and say which route the separate check was served."""
        import tempfile

        from pg.render import pageshot

        ok, why = screenshots()
        drawn = None
        if ok:
            with tempfile.TemporaryDirectory(prefix="pg-12b-gate-") as tmp:
                try:
                    drawn = pageshot.draw(files, tmp)
                except (OSError, subprocess.SubprocessError) as exc:    # Chromium could not be started
                    drawn = pageshot.Drawn(not_run=f"the page could not be drawn ({type(exc).__name__})")
            why = drawn.not_run or ""
        if drawn is None or drawn.not_run:
            served = {r[0] for r in conn.execute(
                """SELECT DISTINCT s.route::text FROM tasks t JOIN slices s ON s.id = ANY(t.input_slice_ids)
                    WHERE t.id = %s""", (tester,)).fetchall()}
            how = ("the separate check was served screenshots (route page_image)" if "page_image" in served else
                   "the separate check read the built page as text (route rendered_text instead of page_image)")
            return [{"check_id": "self_test_in_browser", "pass": None, "not_run": True,
                     "note": "NOT RUN: " + "; ".join(f"{c['check_id']}: {c['note'][len('NOT RUN: '):]}"
                                                     for c in st if c.get("not_run"))},
                    {"check_id": "screenshots", "pass": None, "not_run": True,
                     "note": f"NOT RUN: the page was not drawn here ({why}); {how}"}]
        o7, o5 = pageshot.o7_problems(drawn), pageshot.o5_problems(drawn)
        return [{"check_id": "self_test_in_browser", "pass": not o7,
                 "note": "; ".join(o7[:20]) or "O7: the page's own self-test passed in the browser at desktop and "
                                                "phone, light and dark"},
                {"check_id": "screenshots", "pass": not o5,
                 "note": "; ".join(o5[:20]) or "O5: drawn at desktop and phone, light and dark: no console error, no "
                                                "failed load, no colour pixel, no sideways scroll, the year switch works"}]


def _draft(conn, worker: str) -> dict | None:
    row = conn.execute("""SELECT id::text, version, efm_version, spec_r2_key, status FROM dashboard_specs
                          WHERE created_by_task = %s AND source = 'composer' ORDER BY version DESC LIMIT 1""",
                       (worker,)).fetchone()
    return None if row is None else dict(zip(("id", "version", "efm_version", "spec_r2_key", "status"), row))
