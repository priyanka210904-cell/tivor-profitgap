"""Step 10's entry and the Prepare phase: the checks before analysis, then the financial metrics and the three-year
comparison (04 §3 step 10; code in pg.analysis.input_gate and pg.analysis.prepare).

Prepare works on the database, as in production: this step records the run's job there (a synthetic client, its
files, the fact store of step 6 and the sealed model of step 8, encrypted with the client's key) and then asks the
analysis input gate about that exact model version. PASS runs Prepare (Tasks 2 and 3). REVIEW waits for a person:
a Reviewer who is not the job owner releases the version and confirms the figure ids (`review()` below; the console's
"Review as the reviewer" button). Needs DATABASE_URL and a migrated database.
"""

from __future__ import annotations

import json
import uuid

from pg.analysis.input_gate import GateRequest, confirm_metric_ids, current_decision, release_for_analysis
from pg.analysis.prepare import COMPLETED, STOPPED_AT_GATE, run_prepare
from pg.db.connect import connect
from pg.efm import db as efm_db
from pg.freeze import db as fact_db
from pg.pipeline.result import BLOCKED, ERROR, FAILED, PASSED, WAITING_PERSON, StepResult
from pg.pipeline.runs import Run
from pg.pipeline.steps.common import count, read_json, rel

KEY, NUMBER, NAME = "prepare", "10", "Checks before analysis + Prepare"
STEP9_STANDIN = ("Step 9 (questions for the client) is not built: it is recorded as passed with no questions, so the "
                 "checks before analysis can run.")
PEOPLE_STANDIN = "The job owner and the reviewer are synthetic people created for this run."
WORKING_HOURS = '{"tz":"UTC","start":"00:00","end":"23:59"}'
LOCALES = {"US": '{"decimal":".","grouping":"3-3","date_order":"MDY"}',
           "IN": '{"decimal":".","grouping":"2-2-3","date_order":"DMY"}'}


def _model(run: Run) -> tuple[dict, int] | None:
    gate = run.job_dir / "step8" / "gate.json"
    if not gate.exists() or read_json(gate).get("status") != "passed":
        return None
    version = int(read_json(gate)["efm_version"])
    return read_json(run.job_dir / "step8" / "efm" / f"v{version}" / "efm.json"), version


def _person(conn, role: str, tag: str) -> str:
    email = f"pipeline-{role}-{tag}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, %s, %s::role_t[], %s::jsonb) RETURNING id""",
                            (f"pipeline-{email}", email, f"Pipeline {role} (synthetic)", [role], WORKING_HOURS)
                            ).fetchone()[0])


def record_in_db(run: Run, efm: dict, version: int) -> dict:
    """The run's job in the database, once (db.json keeps the ids, so a second run of this step reuses them)."""
    saved = run.dir / "db.json"
    if saved.exists():
        return read_json(saved)
    store = sorted((run.job_dir / "step6" / "fact_store").glob("v*"), key=lambda p: int(p.name[1:]))[-1]
    manifest = read_json(store / "manifest.json")
    tag = uuid.uuid4().hex[:8]
    registry_sha = efm["built_from"]["registry"].rsplit(":", 1)[1]
    gate8 = read_json(run.job_dir / "step8" / "gate.json")
    with connect() as conn:
        owner, reviewer = _person(conn, "analyst", tag), _person(conn, "reviewer", tag)
        client_id = str(conn.execute(
            """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                    created_by)
               VALUES (%s, %s, %s, 'generic', %s, %s, %s::jsonb, true, %s) RETURNING id""",
            (f"C-P{tag.upper()}", run.client["name"], run.client["country"], run.client["currency"],
             run.client["fy_start_month"], LOCALES[run.client["country"]], owner)).fetchone()[0])
        job_id = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot,
                                 status, registry_sha)
               VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running', %s) RETURNING id""",
            (client_id, run.job["job_code"], owner, reviewer, b"pipeline run (synthetic)", registry_sha)).fetchone()[0])
        by_id = {f["file_id"]: f for f in manifest["files"]}
        for f in run.files:
            m = by_id.get(f["id"], {})
            conn.execute(
                """INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                      period_from, period_to, original_ext, status, via)
                   VALUES (%s, %s, 'export', %s, %s, %s, %s, %s, %s, %s, %s, 'web')""",
                (job_id, client_id, f["format"], f["name"].encode(), bytes.fromhex(f["sha256"]), int(f["size"]),
                 m.get("period_start"), m.get("period_end"), "." + f["name"].rsplit(".", 1)[-1],
                 "checked" if m else "excluded"))
        fact_db.record(conn, job_id, store, trace_passed=True)
        steps = {}
        for step_no, version_of in ((6, None), (7, None), (8, version), (9, None)):
            steps[step_no] = str(conn.execute(
                """INSERT INTO job_steps (job_id, client_id, step_no, status, attempt, efm_version, max_attempts)
                   VALUES (%s, %s, %s, 'passed', 1, %s, %s) RETURNING id""",
                (job_id, client_id, step_no, version_of, 1 if step_no in (6, 8) else 3)).fetchone()[0])
        conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
                        VALUES (%s, 1, true, %s::jsonb, 'pipeline')""",
                     (steps[8], json.dumps([{"check_id": k, "pass": bool(v)} for k, v in gate8["checks"].items()])))
        ev = read_json(run.job_dir / "step8" / "evidence.json")
        efm_id = efm_db.record(conn, job_id, run.job_dir / "step8" / "efm" / f"v{version}",
                               engine_py_sha=ev["engine_py_sha256"], engine_sql_sha=ev["engine_sql_sha256"],
                               engines_equal=bool(ev["engines_equal"]),
                               xtests_passed=bool(gate8["checks"].get("all_blocking_xtests_pass")))
        conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (efm_id, job_id))
    world = {"job_id": job_id, "client_id": client_id, "owner_id": owner, "reviewer_id": reviewer,
             "efm_version_id": efm_id, "efm_version": version}
    saved.write_text(json.dumps(world, indent=1), encoding="utf-8")
    return world


def run(run: Run) -> StepResult:
    res = StepResult(KEY, NUMBER, NAME)
    model = _model(run)
    if model is None:
        res.status, res.summary = BLOCKED, "Step 8 has not sealed a model yet."
        res.problems.append(res.summary)
        return res
    efm, version = model
    try:
        world = record_in_db(run, efm, version)
    except Exception as exc:  # no database, or it refused the run's data: said plainly, never skipped
        res.status, res.summary = ERROR, f"Could not record the job in the database: {exc}"
        res.problems.append(str(exc))
        return res
    res.stand_ins += [STEP9_STANDIN, PEOPLE_STANDIN]
    res.fact("Database job", world["job_id"])
    res.fact("Model version", version)
    res.file("Database rows for this run", rel(run, run.dir / "db.json"))
    with connect() as conn:
        decision = current_decision(conn, GateRequest(world["job_id"], version))
    res.fact("Checks before analysis", decision.status)
    res.table("Checks before analysis (input gate)", ["Check", "Result", "Why"],
              [[c.check_id, c.status, c.explanation] for c in decision.checks])
    for c in decision.checks:
        res.check(c.check_id, True if c.status == "pass" else None if c.status == "not_applicable" else False,
                  c.explanation)
    if not decision.admitted:
        res.status = WAITING_PERSON if decision.status == "REVIEW" else FAILED
        res.summary = decision.next_step
        res.problems.append(f"the gate said {decision.status}")
        return res
    result = run_prepare(world["job_id"], version)
    body = result.to_dict()
    (run.dir / "prepare.json").write_text(json.dumps(body, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    res.file("Prepare result (prepare_phase.v1)", rel(run, run.dir / "prepare.json"))
    res.fact("Prepare", result.outcome)
    _show(res, body)
    if result.outcome == COMPLETED:
        res.status, res.summary = PASSED, "The checks before analysis passed; the metrics and the comparison are ready."
    else:
        res.status = WAITING_PERSON if result.outcome == STOPPED_AT_GATE else FAILED
        err = body.get("error") or {}
        res.summary = err.get("message") or f"Prepare ended: {result.outcome}"
        res.problems.append(res.summary)
    return res


def _show(res: StepResult, body: dict) -> None:
    metrics = body.get("task2_metrics")
    if metrics:
        res.table("Metrics by result", ["Result", "Figures"],
                  [[k, count(v)] for k, v in sorted(metrics["counts"].items())])
        res.table("Metrics (first 40)", ["Figure", "Period", "Value", "Result", "Tag", "Why"],
                  [[r["display_name"], r["period"], r.get("display_text") or r.get("value"), r["calculation_status"],
                    r.get("tag"), r.get("explanation") or ""] for r in metrics["results"][:40]])
    comparison = body.get("task3_comparison")
    if comparison:
        rows = comparison.get("rows", [])
        res.table("Year-on-year changes (first 40)", ["Figure", "From", "To", "Change", "Result"],
                  [[r["display_name"], r["previous_period"], r["current_period"],
                    (r.get("display") or {}).get("change") or r.get("absolute_change") or "", r["status"]]
                   for r in rows[:40]])


def review(run: Run, accept_gaps: bool = False) -> list[str]:
    """Act as the run's reviewer (not the job owner): release the model version and confirm its figure ids, through
    the same actions the web app calls. With accept_gaps, first the job owner says "Go ahead without them" for
    missing records (check P05), as the web's files-complete with accept_gaps does. Returns what was done."""
    world = read_json(run.dir / "db.json")
    done = []
    if accept_gaps:
        with connect() as conn:
            conn.execute("UPDATE jobs SET gaps_accepted_at = now() WHERE id = %s", (world["job_id"],))
        done.append("The job owner accepted the missing records ('Go ahead without them')")
    for action, label in ((release_for_analysis, "Released the model version for analysis"),
                          (confirm_metric_ids, "Confirmed the model's figure ids")):
        try:
            with connect() as conn:
                action(conn, world["job_id"], world["efm_version"], world["reviewer_id"], via="web")
            done.append(label)
        except Exception as exc:
            done.append(f"{label}: not done ({exc})")
    return done
