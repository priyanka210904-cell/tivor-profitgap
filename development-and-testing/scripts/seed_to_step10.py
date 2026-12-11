"""Seed a TEST job up to step 10 from a public company's statement summary (local development only).

    python development-and-testing/scripts/seed_to_step10.py --company TCS
    python development-and-testing/scripts/seed_to_step10.py --company Reliance

What it does, with the product's own code (nothing typed into the model by hand):
  stage 0  client (test client), job, the Excel file stored encrypted, the engine's step rows
  step 0   skipped (files are already in)
  step 1   intake facts written by code: financial statements, FY2023-24 to FY2025-26
  step 2   scope: area M1 (Profitability) confirmed by the job owner (Demo Analyst)
  step 3-5 the reading plan in pg/recipes/templates/public_statement_summary_xlsx.json, read by engine A and
           engine B, every layer-(a) check and the A = B comparison run by code
  step 6   the real freeze (Parquet, Merkle root), the real code trace and controls check
  step 7   the real step-7 code (statement lines name no parties)
  step 8   the real step 8: Python and DuckDB engines, X-tests, the model sealed and stored encrypted;
           the step-8 recompute check is done by code through pg_verify
  8a, 9    the real steps (nothing to match; questions only if code finds any)
  release  Demo Reviewer releases the locked model for analysis (the real release action)

What is NOT real: the AI checks of steps 1-6 and 8 are not run. Every such gate says so in its checks
("seeded for testing: ..."), and the job's client is a test client (is_synthetic = true). Never use this on a real
client job. Public data only (CLAUDE.md S6).

It stops and says why whenever a step waits for AI work or a person; run it again after acting (safe to repeat).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "packages" / "py", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))



def _load_env() -> None:
    """The settings in .env, as `python app.py` loads them (a value already set in the shell wins)."""
    import os
    path = ROOT / ".env"
    if not path.exists():
        sys.exit("No .env file. Run:  python app.py init-env")
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip().removeprefix("export ").strip(), value)


_load_env()
from pg.db.connect import connect  # noqa: E402

ADMIN = "00000000-0000-4000-8000-000000000001"
ANALYST = "00000000-0000-4000-8000-000000000002"
REVIEWER = "00000000-0000-4000-8000-000000000003"
DATA = ROOT / "development-and-testing" / "testdata" / "public" / "companies"
TEMPLATE = ROOT / "packages" / "py" / "pg" / "recipes" / "templates" / "public_statement_summary_xlsx.json"
SEEDED = "seeded for testing: the AI check of this step was not run (seed_to_step10.py)"

COMPANIES = {
    "TCS": {"name": "Tata Consultancy Services Limited", "code": "C-TCS", "job": "J-2026-TCS001",
            "industry": "services", "file": "TCS_financial_statements_FY2024-FY2026.xlsx",
            "problem": "Revenue has grown each year for three years, but profit has grown more slowly. We want to "
                       "understand how profitability and the balance sheet have changed."},
    "Reliance": {"name": "Reliance Industries Limited", "code": "C-RIL", "job": "J-2026-RIL001",
                 "industry": "generic", "file": "Reliance_financial_statements_FY2024-FY2026.xlsx",
                 "problem": "Revenue and profit have grown over three years while total assets grew faster. We want "
                            "to understand how efficiently the business turns its assets into profit."},
}
PERIOD = ("2023-04-01", "2026-03-31")


def _ok(note: str) -> dict:
    return {"check_id": "seeded", "pass": True, "note": note}


# ---------------------------------------------------------------- stage 0: client, job, file

def create(conn, co: dict) -> str:
    from services.orchestrator import engine
    from pg.crypto.files import store_file

    row = conn.execute("SELECT id FROM clients WHERE code = %s", (co["code"],)).fetchone()
    client_id = str(row[0]) if row else str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by)
           VALUES (%s, %s, 'IN', %s, 'INR', 4, %s::jsonb, true, %s) RETURNING id""",
        (co["code"], co["name"], co["industry"],
         json.dumps({"decimal": ".", "grouping": "2-2-3", "date_order": "DMY"}), ADMIN)).fetchone()[0])
    row = conn.execute("SELECT id FROM jobs WHERE code = %s", (co["job"],)).fetchone()
    if row:
        return str(row[0])
    job_id = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot,
                             files_complete_at, clock_started_at)
           VALUES (%s, %s, %s, %s, %s, 'claude', 'running', '{}'::jsonb, now(), now()) RETURNING id""",
        (client_id, co["job"], ANALYST, REVIEWER, co["problem"].encode())).fetchone()[0])
    path = DATA / co["file"]
    store_file(conn, job_id, path.name, path.read_bytes(), "web", ANALYST)
    engine.start_job(conn, job_id)
    conn.execute("""UPDATE job_steps SET status = 'skipped', skip_reason = 'test job: files already received'
                    WHERE job_id = %s AND step_no = 0 AND sub_step IS NULL""", (job_id,))
    print(f"created {co['job']} ({job_id}) for {co['name']}")
    return job_id


# ---------------------------------------------------------------- steps 1-5: code only, AI checks not run

def _plans() -> dict:
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


class SeedIntake:
    key, per_file = "1", True

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        ctx.conn.execute("""UPDATE files SET kind_detected = 'financial_statements', period_from = %s,
                                   period_to = %s WHERE id = %s""", (*PERIOD, ctx.step["file_id"]))
        from services.orchestrator.engine import GateResult
        return GateResult.passed([_ok("financial statements, FY2023-24 to FY2025-26, INR, crore; " + SEEDED)])


class SeedScope:
    key = "2"

    def __init__(self, problem: str) -> None:
        self.problem = problem

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        from services.orchestrator.engine import GateResult
        from services.orchestrator.scope_step import write_scope_json

        conn, job_id = ctx.conn, ctx.job["id"]
        worker = {"problem_sentence": self.problem, "documents_that_would_help": [
                      "The full statement of profit and loss (cost lines)", "The full balance sheet",
                      "The cash flow statement"],
                  "areas": [{"area_id": "M1", "fit": "strong",
                             "can_answer": "Revenue and net profit by year, and how profit moved against revenue.",
                             "cannot_answer": "CANNOT_DETERMINE: which costs grew, because no cost lines were sent."}]}
        conn.execute("""INSERT INTO job_areas (job_id, area_key, proposed, tester_agreed, confirmed_by, confirmed_at)
                        VALUES (%s, 'M1', true, true, %s, now())
                        ON CONFLICT (job_id, area_key) DO UPDATE SET confirmed_by = EXCLUDED.confirmed_by,
                                                                     confirmed_at = now()""", (job_id, ANALYST))
        key = write_scope_json(conn, job_id, worker, ["M1"], ANALYST)
        return GateResult.passed([_ok("area M1 Profitability, confirmed by the job owner; " + SEEDED),
                                  {"check_id": "scope_file", "pass": True, "evidence_key": key, "note": key}])


class SeedPlan:
    key, per_file = "3", True

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        from services.orchestrator.engine import GateResult
        from services.orchestrator.reading import save_readings
        p = _plans()
        save_readings(ctx.job["id"], ctx.step["file_id"], recipe_a=p["recipe_a"], recipe_b=p["recipe_b"])
        return GateResult.passed([_ok(f"reading plan {TEMPLATE.name}; " + SEEDED)])


class SeedRead:
    key, per_file = "4", True

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        from services.orchestrator.engine import GateResult
        from services.orchestrator.reading import reading_a, reading_b, save_readings, source
        p, fid = _plans(), ctx.step["file_id"]
        src = source(ctx.conn, fid)
        inv_a, ext_a = reading_a(src, p["recipe_a"])
        inv_b, ext_b = reading_b(src, p["recipe_b"])
        bad = [f"reader {n}: {e['flags'][:1]}" for n, e in (("A", ext_a), ("B", ext_b)) if e["status"] != "extracted"]
        if bad:
            return GateResult.failed([{"check_id": "read", "pass": False, "note": "; ".join(bad)}])
        save_readings(ctx.job["id"], fid, inventory_a=inv_a, inventory_b=inv_b, extraction_a=ext_a,
                      extraction_b=ext_b)
        return GateResult.passed([{"check_id": "two_readings", "pass": True,
                                   "note": "engine A and engine B each read the file with their own plan (code)"}])


class SeedProve:
    key, per_file = "5", True

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        from pg.checks import layer_a, layer_b
        from services.orchestrator.engine import GateResult
        from services.orchestrator.reading import load, save_readings
        job_id, fid = ctx.job["id"], ctx.step["file_id"]
        r = {n: load(job_id, fid, n) for n in ("inventory_a", "inventory_b", "extraction_a", "extraction_b")}
        a = layer_a.run(r["extraction_a"], r["inventory_a"])
        b = layer_b.run(r["extraction_a"], r["extraction_b"], r["inventory_a"], r["inventory_b"])
        checks = [{"check_id": f"a:{c['check_id']}", "pass": c["passed"] is not False, "note": c["name"]}
                  for c in a["checks"]]
        checks.append({"check_id": "b:compare", "pass": b["result"] == "pass", "note": "reading A = reading B"})
        if not all(c["pass"] for c in checks):
            return GateResult.failed([c for c in checks if not c["pass"]])
        report = {"file_id": fid, "attempt": ctx.step["attempt"], "result": "PASSED",
                  "layers": {"a": "pass", "b": "pass", "c": "not_applicable", "d": "seeded"},
                  "details": {"a": a, "b": b}, "checks": checks,
                  "findings": {"blocking_confirmed_open": 0, "unconfirmed": 0, "listed_for_sign_off": []},
                  "ai_verification": {"values_checked": 0, "values_total": 0, "every_number": False,
                                      "note": SEEDED},
                  "confidence": "CHECKED_ONE_SOURCE"}
        save_readings(job_id, fid, gate_report=report)
        ctx.conn.execute("UPDATE files SET trust = 'single', status = 'checked' WHERE id = %s", (fid,))
        return GateResult.passed(checks + [_ok("one version of the file only: Checked, one source; " + SEEDED)])


# ---------------------------------------------------------------- step 6: the real freeze, no AI trace

class SeedFreeze:
    key = "6"

    def make_tasks(self, ctx):
        return []

    def gate(self, ctx):
        from pathlib import Path as _P
        from pg.core import canonical
        from pg.freeze import db as fact_db, trace
        from pg.freeze.locator import OriginalReader
        from pg.freeze.store import load_manifest, verify
        from services.orchestrator import freeze_step as fs
        from services.orchestrator.engine import GateResult

        store, rec, problem = fs._store(ctx)
        if problem:
            return GateResult.failed([{"check_id": "freeze", "pass": False, "note": str(problem)}])
        originals = {k: _P(v) for k, v in rec["originals"].items()}
        problems = verify(store)
        problems += fs._code_trace(OriginalReader(store, store.parent.parent.parent / "files"), store, rec["sampled"])
        more, unchecked = trace.controls_problems(store, originals)
        problems += more
        if problems:
            return GateResult.failed([{"check_id": "g6:code", "pass": False, "note": p} for p in problems[:20]])
        fs_id = fact_db.record(ctx.conn, ctx.job["id"], store, trace_passed=True)
        canonical.write(store.parent.parent / "gate.json",
                        {"gate": "G6", "version": rec["version"], "status": "passed", "passed": True,
                         "merkle_root": rec["merkle_root"], "sampled": rec["sampled"], "problems": [],
                         "seeded": SEEDED})
        files = load_manifest(store)["files"]
        return GateResult.passed([
            {"check_id": "frozen", "pass": True, "evidence_key": f"fact_store_versions/{fs_id}",
             "note": f"{len(files)} file(s) locked, one fingerprint over all of them"},
            {"check_id": "traced_by_code", "pass": True, "note": f"{len(rec['sampled'])} records traced by code"},
            {"check_id": "controls", "pass": True, "note": "printed totals equal the locked totals"
             + (f"; not re-checked for {len(unchecked)} file(s)" if unchecked else "")},
            _ok(SEEDED)])


# ---------------------------------------------------------------- step 8: the real step 8, code does the recompute

def _code_tester(verify, task: dict) -> dict:
    subs, served, failed = [], [], []
    for m in task["metrics_to_recompute"]:
        try:
            qid = verify.query("recompute", {"metric_id": m["metric_id"], "period_id": m["period_id"]})["query_id"]
        except Exception as e:      # reported, never guessed
            failed.append(f"recompute {m['metric_id']} {m['period_id']} failed: {e}")
            continue
        served.append(qid)
        subs.append({"metric_id": m["metric_id"], "period_id": m["period_id"], "query_ids": [qid],
                     "matches_definition": "yes", "note": ""})
    return {"submission": {"recomputations": subs or [{"metric_id": "fs_revenue", "period_id": "FY25-26",
                                                       "query_ids": ["none"], "matches_definition": "yes",
                                                       "note": ""}],
                           "basis": "Recomputed by code through pg_verify (seed script, no AI).",
                           "model_self_report": "seed_to_step10.py (code)", "canaries_seen": []},
            "served": served, "failed": failed}


def seed_compute():
    from services.orchestrator.steps78 import ComputeStep

    class SeedCompute(ComputeStep):
        def _source(self, ctx, specs):
            return _code_tester
    return SeedCompute()


# ---------------------------------------------------------------- drive the engine

def defs(problem: str) -> dict:
    from services.orchestrator.engine import default_defs
    d = dict(default_defs())
    d.update({"1": SeedIntake(), "2": SeedScope(problem), "3": SeedPlan(), "4": SeedRead(), "5": SeedProve(),
              "6": SeedFreeze(), "8": seed_compute()})
    return d


def status(conn, job_id: str) -> list[tuple]:
    return conn.execute(
        """SELECT step_no, coalesce(sub_step, ''), status::text, attempt, coalesce(escalation_note, '')
           FROM job_steps WHERE job_id = %s AND file_id IS NULL AND area_key IS NULL
           ORDER BY step_no, sub_step NULLS FIRST""", (job_id,)).fetchall()


def run(company: str) -> int:
    from services.orchestrator import engine
    co = COMPANIES[company]
    with connect() as conn:
        job_id = create(conn, co)
    d = defs(co["problem"])
    for _ in range(60):
        with connect() as conn:
            if not engine.tick(conn, job_id, d):
                break
    with connect() as conn:
        rows = {f"{s}{sub}": (st, att, note) for s, sub, st, att, note in status(conn, job_id)}
        if "An answer was given after this version was built" in rows.get("10", ("", 0, ""))[2]:
            # an answer came after the locked model was built (gate V07): step 8 builds a new version that includes
            # it, the way step 9's answers do (CLAUDE.md §9.2 item 93, rerun_reason answers_applied)
            from services.orchestrator.rerun import mark_stale
            marked = mark_stale(conn, job_id, from_step="8", reason="answers_applied")
            print(f"answers came after the model was built: steps 8 onward run again ({len(marked)} rows)")
    for _ in range(60):                         # steps 8, 8a and 9 again when they were marked to run again
        with connect() as conn:
            if not engine.tick(conn, job_id, d):
                break
    with connect() as conn:
        rows = {f"{s}{sub}": (st, att, note) for s, sub, st, att, note in status(conn, job_id)}
        if rows.get("8", ("",))[0] == "passed" and rows.get("10", ("",))[0] in ("locked", "ready", "working", "waiting_person"):
            from pg.analysis.input_gate import release_for_analysis
            version = conn.execute("""SELECT e.version FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id
                                      WHERE j.id = %s""", (job_id,)).fetchone()[0]
            from pg.core.errors import TivorError
            try:
                release_for_analysis(conn, job_id, version, REVIEWER, via="web")
                print(f"model v{version} released for analysis by Demo Reviewer")
            except TivorError as e:          # already released, or the reviewer rule refused it: shown, not hidden
                print(f"release: {e}")
    for _ in range(20):
        with connect() as conn:
            if not engine.tick(conn, job_id, d):
                break
    with connect() as conn:
        print(f"\n{co['job']}  step | status | try | note")
        for s, sub, st, att, note in status(conn, job_id):
            print(f"  {s}{sub:<2} | {st:<15} | {att} | {note[:110]}")
        ten = next((st for s, sub, st, _, _ in status(conn, job_id) if s == 10 and not sub), None)
    print("\nStep 10 is open: start the AI workers (python app.py drive --job "
          f"{co['job']} --until 11)." if ten in ("working", "waiting_ai") else
          f"\nNot at step 10 yet: python app.py stuck --job {co['job']}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--company", choices=sorted(COMPANIES), default="TCS")
    sys.exit(run(ap.parse_args().company))
