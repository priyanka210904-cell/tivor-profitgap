"""The job's progress, step by step, for the console's Progress page (action jobs.technical, web technical#view;
05 §6.4.7 "Technical details"). Read only; everything here is what the engine and the steps already wrote.

    progress(conn, job_id, files) -> {"current": "<step key>" | "done", "progress": [step, ...]}

Each step, in the engine's order (0-15 with the sub-steps 8a, 10a, 10b, 10c and 12b):
    key, name, stage, what (one plain line), built (the engine has code for it), status, tries / maxTries, startedAt,
    finishedAt, skipReason, waitingFor, checks (its latest gate result: check id, passed, note), ai (the AI work of
    the step by status), facts (the data the step has produced, as label/value strings) and files (the per-file rows
    of steps 1, 3, 4 and 5, each with its own status, tries, waiting note and checks).
"""

from __future__ import annotations

import json

NAMES = {"0": "Start the job: 1 checklist", "1": "Start the job: 2 files", "2": "Start the job: 3 scope", "3": "Read the file: 1 reading plan",
         "4": "Read the file: 2 second reading", "5": "Read the file: 3 proof", "6": "Lock the data", "7": "Label transactions",
         "8": "Compute: 1 both engines", "8a": "Compute: 2 matches and check", "9": "Your questions", "10": "Analyse",
         "10a": "Opportunity radar", "10b": "Solutions", "10c": "What's coming", "11": "Attack (red team)",
         "12": "Write", "12b": "Dashboard", "13": "Deliver: 1 final checks", "14": "Deliver: 2 sign-off",
         "15": "Deliver: 3 publish"}
STAGES = {**{k: "Intake and scope" for k in ("0", "1", "2")},
          **{k: "Read, verify and lock" for k in ("3", "4", "5", "6")},
          **{k: "Build financial model" for k in ("7", "8", "8a")},
          **{k: "Diagnose and produce" for k in ("9", "10", "10a", "10b", "10c", "11", "12", "12b")},
          **{k: "Review and publish" for k in ("13", "14", "15")}}
WHAT = {
    "0": "Drafts the email asking the client for two versions of each record. Skipped when files came with the job.",
    "1": "Works out what each file is (kind, period, currency, units), pairs the two versions of the same records, "
         "lists scans and missing months.",
    "2": "Proposes the areas to look at as soon as the files received are identified; one click confirms them and "
         "says all the files are in.",
    "3": "Read the file, part 1: writes the reading plan for each new kind of file and ties it out on the whole file.",
    "4": "Read the file, part 2 (runs beside part 1): a separate AI session reads the file again with a second engine.",
    "5": "Read the file, part 3: code checks, reading A = reading B, the two versions agree, one separate check of "
         "the numbers against the page pictures, then the owner confirms a new file layout once.",
    "6": "Locks the proved numbers so they can't change, and traces 20 of them back to the original files.",
    "7": "Labels every transaction (three separate votes and a check); people answer the unclear ones.",
    "8": "Compute, part 1: works out every figure twice, by two separate engines that must agree exactly.",
    "8a": "Compute, part 2: matches unclear payments to invoices (code checks every match ties exactly), works the "
          "figures out again with them, then one separate check of the headline figures; the model is locked.",
    "9": "Asks you the open questions, each with options, effects and a recommendation.",
    "10": "Analyses the locked figures against the question asked.",
    "10a": "Looks for issues the client did not ask about.",
    "10b": "Designs software, AI or hardware fixes and asks engineering whether they can be built.",
    "10c": "Forecasts what is coming, tested on the client's own past.",
    "11": "Attacks the findings to find weak spots.",
    "12": "Writes the playbook.",
    "12b": "Composes the dashboard for the question asked.",
    "13": "Final checks on the playbook and the dashboard.",
    "14": "A different person approves.",
    "15": "Publishes once approved (the client email is drafted during sign-off), checks the live copy, then plans the "
          "follow-ups.",
}
DONE = {"passed", "passed_marked", "skipped"}


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _built() -> set[str]:
    try:
        from services.orchestrator.steps_registry import STEP_DEFS
        return set(STEP_DEFS)
    except Exception:                                    # the registry could not load: say nothing is known
        return set()


def _checks(gate: tuple | None) -> list[dict]:
    if gate is None:
        return []
    checks = gate[2] if isinstance(gate[2], list) else json.loads(gate[2] or "[]")
    return [{"id": str(c.get("check_id", "")), "passed": bool(c.get("pass")), "note": str(c.get("note") or "")[:400]}
            for c in checks[:40]]


def _waiting(note: str | None) -> str | None:
    if not note:
        return None
    return note[len("blocked: "):] if note.startswith("blocked: ") else note


def _facts(conn, job_id: str, key: str, files: list[dict]) -> list[dict]:
    out: list[dict] = []
    if key == "0":
        n = conn.execute("""SELECT count(*) FROM client_sources s JOIN jobs j ON j.client_id = s.client_id
                            WHERE j.id = %s AND s.retired_at IS NULL""", (job_id,)).fetchone()[0]
        out.append({"label": "Client's systems and accounts on record", "value": str(n)})
    if key == "1":
        readable = [f for f in files if f["status"] not in ("accepted_not_read", "excluded")]
        out.append({"label": "Files", "value": f"{len(files)} ({len(files) - len(readable)} scan or photo, stored "
                                                f"not read)"})
        pairs = len({f["twinGroup"] for f in files if f.get("twinGroup")})
        out.append({"label": "Pairs of two versions found", "value": str(pairs)})
        done = conn.execute("SELECT files_complete_at FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        out.append({"label": "All files in", "value": "yes" if done else "not yet"})
    if key == "3":
        n = conn.execute("""SELECT count(DISTINCT r.id) FROM recipes r JOIN tasks t ON t.id = r.proposed_task_id
                            WHERE t.job_id = %s""", (job_id,)).fetchone()[0]
        out.append({"label": "Reading plans written for this job", "value": str(n)})
    if key == "5":
        for label, trust in (("Fully checked (two versions agree)", "full"), ("Checked: one source", "single")):
            out.append({"label": label, "value": str(sum(f["trust"] == trust for f in files))})
    if key == "6":
        row = conn.execute("""SELECT version, encode(merkle_root, 'hex') FROM fact_store_versions WHERE job_id = %s
                              ORDER BY version DESC LIMIT 1""", (job_id,)).fetchone()
        out.append({"label": "Locked data", "value": f"version {row[0]}, fingerprint {row[1][:12]}…" if row
                    else "not locked yet"})
    if key in ("8", "8a"):
        row = conn.execute("SELECT max(version) FROM efm_versions WHERE job_id = %s", (job_id,)).fetchone()
        out.append({"label": "Locked model", "value": f"version {row[0]}" if row and row[0] else "not built yet"})
    return out


def progress(conn, job_id: str, files: list[dict]) -> dict:
    from services.orchestrator.engine import ORDER

    meta = {r[0]: {"kind": r[1], "periodFrom": _iso(r[2]), "periodTo": _iso(r[3]), "currency": r[4],
                   "twinGroup": r[5]}
            for r in conn.execute("""SELECT id::text, kind_detected, period_from, period_to, currency,
                                            twin_group_id::text FROM files WHERE job_id = %s""", (job_id,))}
    names = {f["id"]: f["name"] for f in files}
    files_view = [{**f, **meta.get(f["id"], {})} for f in files]
    rows = conn.execute(
        """SELECT id::text, step_no, sub_step, file_id::text, area_key, status::text, attempt, max_attempts,
                  started_at, finished_at, skip_reason, escalation_note
           FROM job_steps WHERE job_id = %s ORDER BY step_no, sub_step NULLS FIRST, file_id NULLS FIRST""",
        (job_id,)).fetchall()
    ids = [r[0] for r in rows]
    gates = {r[0]: r for r in conn.execute(
        """SELECT DISTINCT ON (job_step_id) job_step_id::text, passed, checks FROM gate_results
           WHERE job_step_id = ANY(%s::uuid[]) ORDER BY job_step_id, decided_at DESC""", (ids,))} if ids else {}
    ai: dict[str, dict[str, int]] = {}
    for step_id, status, n in conn.execute(
            """SELECT job_step_id::text, status::text, count(*) FROM tasks WHERE job_id = %s AND job_step_id IS NOT NULL
               GROUP BY 1, 2""", (job_id,)):
        ai.setdefault(step_id, {})[status] = n
    built = _built()
    by_key: dict[str, dict] = {}
    for (sid, no, sub, fid, area, status, attempt, max_attempts, started, finished, skip, note) in rows:
        key = f"{no}{sub or ''}"
        entry = by_key.setdefault(key, {"row": None, "files": [], "areas": [], "ai": {}})
        for k, v in ai.get(sid, {}).items():
            entry["ai"][k] = entry["ai"].get(k, 0) + v
        view = {"status": status, "tries": str(attempt), "maxTries": str(max_attempts), "startedAt": _iso(started),
                "finishedAt": _iso(finished), "skipReason": skip, "waitingFor": _waiting(note),
                "checks": _checks(gates.get(sid))}
        if fid is None and area is None:
            entry["row"] = view
        elif fid is not None:
            entry["files"].append({"fileId": fid, "file": names.get(fid, fid[:8]), **view})
        else:
            entry["areas"].append({"area": area, **view})
    steps, current = [], None
    for key in ORDER:
        entry = by_key.get(key, {"row": None, "files": [], "areas": [], "ai": {}})
        row = entry["row"] or {"status": "locked", "tries": "0", "maxTries": "0", "startedAt": None,
                               "finishedAt": None, "skipReason": None, "waitingFor": None, "checks": []}
        if current is None and row["status"] not in DONE:
            current = key
        steps.append({"key": key, "name": NAMES.get(key, key), "stage": STAGES.get(key, "Diagnose and produce"),
                      "what": WHAT.get(key, ""), "built": key in built, **row,
                      "ai": {k: str(v) for k, v in sorted(entry["ai"].items())},
                      "facts": _facts(conn, job_id, key, files_view),
                      "files": entry["files"], "areas": entry["areas"]})
    file_info = [{"fileId": f["id"], "file": f["name"], "format": f.get("format"), "kind": f.get("kind"),
                  "periodFrom": f.get("periodFrom"), "periodTo": f.get("periodTo"), "currency": f.get("currency"),
                  "status": f["status"], "trust": f["trust"], "twin": bool(f["twin"])} for f in files_view]
    return {"current": current or "done", "progress": steps, "files": file_info}
