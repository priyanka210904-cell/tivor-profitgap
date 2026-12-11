"""Step 15 learn (04 §18.2): what Tivor keeps from a delivered job. Code only; runs once per approval.

    template_verdict(report, step_status)      may this file's recipe pair be a template? (pure; SH-T03)
    learn(conn, job, approval_id)              every row of the §18.2 table, each in its own savepoint

| 18.2 row               | rule                                                         | code here                     |
|------------------------|--------------------------------------------------------------|-------------------------------|
| recipe -> template     | only when the file passed every applicable step-5 layer;     | `templates`: retires a        |
|                        | single_source when there was no twin, upgraded to full the  | template whose file did not   |
|                        | first time a twin of the format passes                       | pass; upgrades single_source  |
| label decisions        | a person confirmed it, or a unanimous vote passed the        | `labels`: DbLabelMemory.learn |
|                        | step-7 tester                                                | (client + cross-client rows)  |
| client facts, answers  | always, append-only                                          | `facts`: step 7's new facts   |
| cosmetic findings      | always                                                       | `improvements` (storage log)  |
| timings                | always                                                       | `timings` (storage metrics)   |
| build-check answers    | always (already in build_checks)                             | `build_checks`: counted       |
| confirmed solutions    | builder answered yes                                         | `build_checks`: card ensured  |
| follow-ups             | the plan passed its code checks                              | pg.prescribe.followups (#123) |

Step 5's gate saves a template when a file passes (recipe_step.save_template_after_full_pass); this step re-checks
that rule against the file's stored gate report before the job closes, so a template from a file that did not pass
every applicable layer is never left active.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pg.audit import append

DONE = ("passed", "passed_marked", "skipped")
APPLICABLE_C = ("pass", "n/a_single_format")      # layer (c) needs a twin; with none it is not applicable
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
VOTE_SOURCES = {"person": "person", "vote:unanimous": "unanimous_vote"}


def template_verdict(report: dict | None, step_status: str | None) -> tuple[bool, str | None, str]:
    """(allowed, proof, why). Allowed only when step 5 passed the file and its gate report says layers (a), (b) and
    (d) passed and (c) passed or was not applicable. proof = full with a twin that agreed, else single_source."""
    if step_status not in ("passed",):
        return False, None, f"step 5 did not pass this file ({step_status or 'no row'})"
    if not report or report.get("result") != "PASSED":
        return False, None, "no passed step-5 gate report for this file"
    layers = report.get("layers") or {}
    failed = [k for k in ("a", "b", "d") if layers.get(k) != "pass"]
    if layers.get("c") not in APPLICABLE_C:
        failed.append("c")
    if failed:
        return False, None, "layer " + ", ".join(f"({k})" for k in failed) + " did not pass"
    return True, ("full" if layers.get("c") == "pass" else "single_source"), "every applicable layer passed"


def _report(job_id: str, file_id: str) -> dict | None:
    from pg import readings_store       # encrypted with the client's key; plain reports of older jobs still load

    try:
        return readings_store.load(job_id, file_id, "gate_report")
    except (FileNotFoundError, OSError, ValueError):
        return None


def _fingerprint(conn, file_id: str) -> str | None:
    try:
        from pg.intake.fingerprint import format_fingerprint
        return format_fingerprint(conn, file_id)
    except Exception:                                   # an unreadable file has no fingerprint to upgrade
        return None


def templates(conn, job: dict) -> dict:
    files = conn.execute("""SELECT f.id::text, s.status::text FROM files f LEFT JOIN job_steps s
                              ON s.file_id = f.id AND s.step_no = 5
                            WHERE f.job_id = %s AND f.status NOT IN ('excluded', 'accepted_not_read')
                            ORDER BY f.uploaded_at, f.id""", (job["id"],)).fetchall()
    kept, retired, upgraded, notes = 0, 0, 0, []
    for file_id, status in files:
        ok, proof, why = template_verdict(_report(job["id"], file_id), status)
        own = conn.execute("""SELECT id::text, format_fingerprint, proof FROM recipe_templates
                              WHERE proven_on_file_id = %s AND status = 'active'""", (file_id,)).fetchall()
        if not ok:
            for tid, _, _ in own:
                conn.execute("UPDATE recipe_templates SET status = 'retired' WHERE id = %s", (tid,))
                retired += 1
                notes.append(f"template {tid[:8]} retired: {why}")
            continue
        kept += len(own)
        if proof == "full":
            prints = {fp for _, fp, _ in own} or ({_fingerprint(conn, file_id)} - {None})
            for fp in prints:
                upgraded += conn.execute("""UPDATE recipe_templates SET proof = 'full' WHERE format_fingerprint = %s
                                              AND status = 'active' AND proof = 'single_source'""", (fp,)).rowcount
    return {"what": "templates", "done": True, "kept": kept, "retired": retired, "upgraded": upgraded,
            "notes": notes}


def _step7_dir(conn, job_id: str):
    from pg.efm.verify import job_dir_of
    return job_dir_of(conn, job_id) / "step7"


def _read(path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None


def labels(conn, job: dict) -> dict:
    """Label decisions a person confirmed or a unanimous vote decided in a passed step 7 go to label memory."""
    if conn.execute("SELECT 1 FROM label_memory WHERE job_id = %s LIMIT 1", (job["id"],)).fetchone():
        return {"what": "labels", "done": True, "learned": 0, "note": "already kept for this job"}
    d = _step7_dir(conn, job["id"])
    gate, rows, names = _read(d / "gate.json"), _read(d / "labels.json"), _read(d / "names.json")
    if not gate or gate.get("status") != "passed" or not isinstance(rows, dict) or not isinstance(names, list):
        return {"what": "labels", "done": True, "learned": 0, "note": "no passed step-7 labels for this job"}
    norm = {n.get("party_key"): n.get("normalised") for n in names}
    picked: dict[str, tuple[str, str]] = {}
    clash: set[str] = set()
    for r in rows.values():
        src = VOTE_SOURCES.get(r.get("label_source"))
        pk = r.get("party_key")
        if src is None or not pk or not norm.get(pk) or r.get("category") in (None, "n/a", "unknown",
                                                                              "unsorted_assumed"):
            continue
        if pk in picked and picked[pk][0] != r["category"]:
            clash.add(pk)
        picked.setdefault(pk, (r["category"], src))
    if not picked:
        return {"what": "labels", "done": True, "learned": 0, "note": "no confirmed label decisions"}
    from pg.labels.memory_db import DbLabelMemory

    memory = DbLabelMemory(conn, job["client_id"])
    n = 0
    for pk, (category, src) in sorted(picked.items()):
        if pk in clash:
            continue
        memory.learn(norm[pk], category, source=src, job_id=job["id"], confirmed_by=None)
        n += 1
    return {"what": "labels", "done": True, "learned": n, "skipped_conflicting": len(clash)}


def facts(conn, job: dict) -> dict:
    """The facts a person confirmed during step 7 (new_facts.json) go to the client's fact file, append-only; a fact
    already there is not added twice. Facts added during the job (pg_fact_add, answers) are already in the file."""
    from pg.facts import _record

    new = _read(_step7_dir(conn, job["id"]) / "new_facts.json") or []
    added = 0
    for f in new if isinstance(new, list) else []:
        by = str(f.get("recorded_by") or "")
        value = f.get("value") or {}
        if not UUID.match(by) or f.get("kind") not in ("classification", "question_answer") or "v" not in value:
            continue
        if _record(conn, job["client_id"], job["id"], kind=f["kind"], subject=str(f.get("subject", "")),
                   value={"type": value.get("type", "enum"), "v": value["v"]}, statement=str(f.get("statement", "")),
                   scope=f.get("scope") or {"periods": []}, user_id=by):
            added += 1
    total = conn.execute("SELECT count(*) FROM client_facts WHERE job_id = %s", (job["id"],)).fetchone()[0]
    return {"what": "facts", "done": True, "added": added, "on_file_for_job": total}


def improvements(conn, job: dict) -> dict:
    """Cosmetic tester findings -> the recipe-improvement log (counts and kinds, no client text)."""
    from pg.storage import put_bytes

    rows = conn.execute("""SELECT f.category, t.kind, f.file_id::text FROM findings f JOIN tasks t ON t.id = f.task_id
                           WHERE f.job_id = %s AND f.severity = 'cosmetic' ORDER BY f.created_at""",
                        (job["id"],)).fetchall()
    log = [{"kind": c, "task_kind": k, "file_id": fid} for c, k, fid in rows]
    put_bytes(f"recipe_improvements/{job['id']}.json", json.dumps(log, sort_keys=True, indent=1).encode())
    return {"what": "improvements", "done": True, "logged": len(log)}


def timings(conn, job: dict) -> dict:
    """Per step: machine time (started -> finished), plus the job's AI-wait and person-wait totals and the builders'
    wait for build checks -> job metrics (`jobs/<job>/metrics.json`). No client data."""
    from pg.storage import put_bytes

    steps = [{"step": f"{n}{s or ''}", "status": st, "tries": a,
              "seconds": None if (b is None or e is None) else str(int((e - b).total_seconds()))}
             for n, s, st, a, b, e in conn.execute(
                 """SELECT step_no, sub_step, status::text, attempt, started_at, finished_at FROM job_steps
                    WHERE job_id = %s AND file_id IS NULL AND area_key IS NULL ORDER BY step_no, sub_step NULLS FIRST""",
                 (job["id"],)).fetchall()]
    ai, person, start = conn.execute("""SELECT ai_wait_seconds, human_wait_minutes, clock_started_at FROM jobs
                                        WHERE id = %s""", (job["id"],)).fetchone()
    builder = conn.execute("""SELECT coalesce(sum(extract(epoch FROM answered_at - opened_at)), 0)::bigint
                              FROM build_checks WHERE job_id = %s AND answered_at IS NOT NULL""",
                           (job["id"],)).fetchone()[0]
    doc = {"job_id": job["id"], "steps": steps, "ai_wait_seconds": str(ai), "person_wait_minutes": str(person),
           "builder_wait_seconds": str(builder), "clock_started_at": start.isoformat() if start else None}
    put_bytes(f"jobs/{job['id']}/metrics.json", json.dumps(doc, sort_keys=True, indent=1).encode())
    return {"what": "timings", "done": True, "steps": len(steps)}


def build_checks(conn, job: dict) -> dict:
    """Build-check answers are kept in build_checks when given; a "yes" has its Opportunities card (created once)."""
    rows = conn.execute("SELECT id::text, status, answer FROM build_checks WHERE job_id = %s", (job["id"],)).fetchall()
    made = 0
    for bid, status, answer in rows:
        if answer == "yes" and not conn.execute("SELECT 1 FROM opportunities WHERE build_check_id = %s",
                                                (bid,)).fetchone():
            from pg.prescribe.build_check import _keep_card, load_check
            _keep_card(conn, load_check(conn, bid), None)
            made += 1
    return {"what": "build_checks", "done": True, "answered": sum(1 for r in rows if r[1] == "answered"),
            "yes": sum(1 for r in rows if r[2] == "yes"), "cards_made": made}


ITEMS = (templates, labels, facts, improvements, timings, build_checks)


def already(conn, job_id: str, approval_id: str) -> bool:
    return conn.execute("""SELECT 1 FROM audit_events WHERE job_id = %s AND action = 'ship.learned'
                             AND reason LIKE %s LIMIT 1""", (job_id, f"approval {approval_id}%")).fetchone() is not None


def learn(conn, job: dict, approval_id: str) -> list[dict]:
    """Every §18.2 row once per approval. Each row runs in its own savepoint: one that fails is reported with its
    reason (done: false) and does not undo the others."""
    if already(conn, job["id"], approval_id):
        return [{"what": "all", "done": True, "note": "already learned from this approval"}]
    out = []
    for item in ITEMS:
        try:
            with conn.transaction():
                out.append(item(conn, job))
        except Exception as exc:                        # reported, never hidden
            out.append({"what": item.__name__, "done": False, "note": f"{type(exc).__name__}: {str(exc)[:200]}"})
    if all(o["done"] for o in out):
        append(conn, actor_kind="code", channel="code", action="ship.learned", outcome="ok", job_id=job["id"],
               client_id=job["client_id"], reason=f"approval {approval_id}: " + "; ".join(
                   f"{o['what']} " + ",".join(f"{k}={v}" for k, v in o.items()
                                              if k not in ("what", "done", "notes", "note")) for o in out)[:900])
    return out
