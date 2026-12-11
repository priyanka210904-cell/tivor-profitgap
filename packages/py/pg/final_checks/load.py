"""Step 13's database and storage side: one Bundle for the code checks, from what step 12 (and 12b) stored.

    b = load_bundle(conn, job_id, version)      # raises TivorError when step 12's outputs are not there

Where things are read from (step 12 writes them; services/orchestrator/write_step.py `_deliver`):
- jobs/<job>/write/v<n>/out/: playbook.md, playbook.filled.md, playbook.html, playbook.docx / playbook.pdf (when
  pandoc / WeasyPrint exist), solution_panel.json, render.json ({"sections": {section id: task id}, "not_rendered"}).
- each accepted section record: pg.render.submit.section_key(job, version, task id); what its writer was served:
  the task's input slices (the numeral scan's allow-list, as at step 12).
- the dashboard (step 12b): jobs/<job>/dashboard/v<n>/out/ data.json, provenance.json, spec.json and
  dashboard.html (the client-mode render). This is the place this step reads; step 12b's builder must write there
  (default, owner can change). Until it does, every dashboard check is "not run" with the reason.
It writes nothing.
"""

from __future__ import annotations

import json

import psycopg

from pg.core.errors import TivorError
from pg.core.log import get_logger
from pg.final_checks.core import PREVIEW_ONLY_MINIMUM, Bundle, Dashboard

log = get_logger(__name__)


def write_prefix(job_id: str, version: int) -> str:
    return f"jobs/{job_id}/write/v{version}/out"


def dashboard_prefix(job_id: str, version: int) -> str:
    return f"jobs/{job_id}/dashboard/v{version}/out"


def final_prefix(job_id: str, version: int) -> str:
    return f"jobs/{job_id}/final/v{version}"


def _get(key: str) -> bytes | None:
    from pg.storage import get_bytes
    try:
        return get_bytes(key)
    except (OSError, KeyError, FileNotFoundError):
        return None


def _json(key: str):
    raw = _get(key)
    try:
        return None if raw is None else json.loads(raw)
    except ValueError:
        return None


def _text(key: str) -> str | None:
    raw = _get(key)
    return None if raw is None else raw.decode("utf-8").replace("\r\n", "\n")   # files written on Windows


def preview_strings() -> tuple[tuple[str, ...], str]:
    from pg.render.placeholders import registry_copy
    listed = registry_copy().get("preview_only")
    if isinstance(listed, list) and listed:
        return tuple(str(s) for s in listed), "registry/copy.yaml preview_only"
    return PREVIEW_ONLY_MINIMUM, "04 §15 O10 minimum list (registry/copy.yaml has no preview_only key yet)"


def dashboard(job_id: str, version: int) -> tuple[Dashboard | None, str]:
    prefix = dashboard_prefix(job_id, version)
    dash = Dashboard(data=_json(f"{prefix}/data.json"), provenance=_json(f"{prefix}/provenance.json"),
                     spec=_json(f"{prefix}/spec.json"), html=_text(f"{prefix}/dashboard.html"))
    if dash.data is None and dash.spec is None and dash.html is None:
        return None, ("no dashboard was built for this locked version (step 12b's dashboard build, data.json and "
                      "the client-mode page, is not there)")
    missing = [n for n, v in (("data.json", dash.data), ("spec.json", dash.spec), ("dashboard.html", dash.html))
               if v is None]
    return dash, (f"the dashboard is missing {', '.join(missing)}" if missing else "")


def _rows(conn, sql: str, params) -> list:
    try:
        with conn.transaction():
            return conn.execute(sql, params).fetchall()
    except psycopg.Error as exc:
        log.error("step 13 could not read a table", extra={"error": type(exc).__name__, "detail": str(exc)[:200]})
        raise TivorError("invalid", "INPUTS_NOT_READY", "Step 13 could not read the job's records.",
                         "It will try again on the next pass.") from exc


def load_bundle(conn, job_id: str, version: int, world=None) -> Bundle:
    from pg.analysis.input_gate.evidence import _metric_registry_ids
    from pg.render.load import load_world
    from pg.render.submit import inputs_text, read_section

    prefix = write_prefix(job_id, version)
    render = _json(f"{prefix}/render.json")
    if not render or not render.get("sections"):
        raise TivorError("invalid", "INPUTS_NOT_READY", "Step 12 has not stored the playbook for this locked version.",
                         "Wait for step 12 to pass on the current locked numbers.")
    world = world or load_world(conn, job_id, version)
    sections, served = {}, {}
    for sid, task_id in render["sections"].items():
        rec = read_section(conn, job_id, version, task_id)
        if rec is None:
            raise TivorError("invalid", "INPUTS_NOT_READY", f"The accepted text of section {sid} is missing.",
                             "Step 12 must write it again.")
        sections[sid] = rec
        slices = _rows(conn, "SELECT input_slice_ids::text[] FROM tasks WHERE id = %s", (task_id,))
        served[sid] = inputs_text(conn, slices[0][0] if slices else [])
    efm = _rows(conn, """SELECT encode(e.sha256, 'hex'), j.registry_sha FROM jobs j
                         JOIN efm_versions e ON e.job_id = j.id AND e.version = %s WHERE j.id = %s""",
                (version, job_id))
    open_q = _rows(conn, """SELECT ordinal::text FROM questions WHERE job_id = %s AND status = 'open'
                            ORDER BY ordinal""", (job_id,))
    unconfirmed = _rows(conn, """SELECT DISTINCT r.id::text FROM recommendations r
                                 JOIN recommendation_evidence e ON e.rec_id = r.id
                                 WHERE r.job_id = %s AND r.status = 'shown' AND NOT e.confirmed""", (job_id,))
    try:
        from services.orchestrator.attack_step import g11
        with conn.transaction():
            g = g11(conn, job_id)
        g11_problems = [] if g.get("passed") else list(g.get("problems") or ["gate G11 has not passed"])
    except (psycopg.Error, OSError, TivorError) as exc:
        g11_problems = [f"gate G11 could not be read ({type(exc).__name__})"]
    dash, missing = dashboard(job_id, version)
    preview, source = preview_strings()
    return Bundle(
        job=world.job, version=version, efm_sha256=efm[0][0] if efm else "", sections=sections,
        inputs_text=served, carried=world.carried, open_reading_cites=world.open_reading_cites,
        section_2a=world.section_2a, playbook_md=_text(f"{prefix}/playbook.md"),
        filled_md=_text(f"{prefix}/playbook.filled.md"), html=_text(f"{prefix}/playbook.html"),
        panel=_json(f"{prefix}/solution_panel.json"), not_rendered=render.get("not_rendered") or {},
        docx=_get(f"{prefix}/playbook.docx"), pdf=_get(f"{prefix}/playbook.pdf"), dashboard=dash,
        dashboard_missing=missing or "the dashboard is not complete", registry_ids=_metric_registry_ids(),
        job_registry_sha=efm[0][1] if efm else None, g11_problems=g11_problems,
        open_questions=[r[0] for r in open_q], unconfirmed_recs=[r[0] for r in unconfirmed],
        preview_strings=preview, preview_source=source)
