"""The two readings of a file on the real readers (04 §3 steps 3-5), shared by steps 3, 4 and 5.

    source(conn, file_id)               # {"data", "format", "sha256", "ctx"}: the stored original + reading context
    plans(conn, job_id, file_id)        # {"fingerprint", "recipe_a", "recipe_a_id", "recipe_b" (template only),
                                        #  "template_id", "recipe_task_ids"} or None when no confirmed plan exists
    reading_a(src, recipe)              # (inventory, extraction): engine A (pg.parsers) + recipe A + interpreter
    reading_b(src, recipe)              # (inventory, extraction): engine B (pg.parsers_b) + recipe B + interpreter
                                        # (a structured file, Tally XML / OFX / XBRL / iXBRL: each engine reads it
                                        #  into records itself, no recipe; plans() returns template_id "code:<fmt>")
    tie_out(conn, file_id, recipe)      # the step-3 hook: reader A on the file, then the layer-(a) checks
    save_readings / load                # every reading object of a file, encrypted with the client's data key at
                                        # c/<client>/j/<job>/readings/<file>/<name>.json (pg.readings_store);
                                        # plain objects of older jobs at jobs/<job>/files/<file>/ still load
    store_inventories(conn, file_id, inv_a, inv_b)   # both engines' cell inventories, encrypted, in the
                                        # `inventories` table (pg.inventories): what later steps look cell ids up in

Reader A never sees recipe B and reader B never sees recipe A (04 §4.3 independence).
"""

from __future__ import annotations

import json
import re

from pg import readings_store
from pg.storage import get_bytes
from pg.checks import layer_a
from pg.intake.fingerprint import format_fingerprint
from pg.parsers import inventory_a, read_a, read_structured_a
from pg.parsers.structured import STRUCTURED
from pg.parsers_b import inventory_b, read_b, read_structured_b


def source(conn, file_id: str) -> dict:
    from pg.crypto.files import read_file
    from pg.db.questions import is_uuid

    if not is_uuid(file_id):             # not a stored file (a test fact store's "F1"): never a failed uuid cast
        raise FileNotFoundError(f"no stored file {file_id!r}")
    row = conn.execute(
        """SELECT f.job_id::text, f.format::text, encode(f.sha256, 'hex'), c.country::text, c.currency,
                  c.fy_start_month, c.locale
           FROM files f JOIN jobs j ON j.id = f.job_id JOIN clients c ON c.id = j.client_id WHERE f.id = %s""",
        (file_id,)).fetchone()
    if row is None:
        raise FileNotFoundError(f"no stored file {file_id!r}")
    job_id, fmt, sha, country, currency, fy_month, locale = row
    locale = locale or {}
    ctx = {"job_id": job_id, "file_id": file_id, "file_sha256": sha, "doc": file_id, "format": fmt,
           "currency": currency,
           "locale": {"country": country, "decimal": locale.get("decimal", "."),
                      "grouping": locale.get("grouping", "2-2-3" if country == "IN" else "3-3"),
                      "date_order": locale.get("date_order", "DMY" if country == "IN" else "MDY"),
                      "fy_start": f"{int(fy_month):02d}-01"}}
    if fmt == "doc":                     # live setting (02 §5.6): read old Word files directly, or ask for DOCX / PDF
        row = conn.execute("SELECT value FROM settings WHERE key = 'legacy_doc_reading'").fetchone()
        ctx["legacy_doc_reading"] = (row[0] if row else None) or "direct"
    return {"data": read_file(conn, file_id), "format": fmt, "sha256": sha, "ctx": ctx}


def _doc_refused(src: dict, role: str) -> tuple[None, dict] | None:
    if src["format"] == "doc" and src["ctx"].get("legacy_doc_reading") == "refuse_ask_for_docx":
        from pg.recipes.reader_interpret import cannot_extract
        return None, cannot_extract(src["ctx"], role, "old Word (.doc) files are set to be asked for again as DOCX "
                                                      "or PDF (Settings: legacy_doc_reading)")
    return None


def template(conn, fingerprint: str) -> dict | None:
    row = conn.execute(
        """SELECT t.id::text, a.body, b.body, a.id::text, b.id::text FROM recipe_templates t
           JOIN recipes a ON a.id = t.recipe_a_id JOIN recipes b ON b.id = t.recipe_b_id
           WHERE t.format_fingerprint = %s AND t.status = 'active' ORDER BY t.created_at DESC LIMIT 1""",
        (fingerprint,)).fetchone()
    return None if row is None else {"template_id": row[0], "recipe_a": row[1], "recipe_b": row[2],
                                     "recipe_a_id": row[3], "recipe_b_id": row[4]}


def recipe_tasks(conn, job_id: str, file_id: str) -> list[str]:
    return [r[0] for r in conn.execute(
        """SELECT t.id::text FROM tasks t JOIN job_steps s ON s.id = t.job_step_id
           WHERE t.job_id = %s AND s.file_id = %s AND ((s.step_no = 3 AND t.kind IN ('recipe', 'recipe_test'))
                 OR (s.step_no = 5 AND t.kind = 'diagnose'))""",   # a step-5 diagnosis may correct the plan
        (job_id, file_id))]


def reader_b_tasks(conn, job_id: str, file_id: str) -> list[str]:
    """Reader B's tasks (part 2) of this file: reader A's plan writer must be a different session and person-first."""
    return [r[0] for r in conn.execute(
        """SELECT t.id::text FROM tasks t JOIN job_steps s ON s.id = t.job_step_id
           WHERE t.job_id = %s AND s.file_id = %s AND s.step_no = 4 AND t.kind = 'read_b'""", (job_id, file_id))]


def mark_independent(conn, earlier: list[str], later: list[str]) -> None:
    """Tasks posted before `later` that are still open also refuse `later`'s sessions and prefer other people: the
    fresh-session rule then holds both ways for two tasks posted side by side."""
    if earlier and later:
        conn.execute(
            """UPDATE tasks SET differ_session_from = (SELECT array_agg(DISTINCT x) FROM unnest(
                                      differ_session_from || %s::uuid[]) x),
                              prefer_other_person_from = (SELECT array_agg(DISTINCT x) FROM unnest(
                                      prefer_other_person_from || %s::uuid[]) x)
               WHERE id = ANY(%s::uuid[]) AND status IN ('queued', 'claimed')""", (later, later, earlier))


def part_done(conn, job_id: str, file_id: str, step_no: int) -> bool:
    """One part of "Read the file" (steps 3, 4, 5 open together) is done for THIS file: the next part waits on it."""
    from services.orchestrator.engine import FILE_DONE

    row = conn.execute("""SELECT status::text FROM job_steps WHERE job_id = %s AND file_id = %s AND step_no = %s
                            AND sub_step IS NULL""", (job_id, file_id, step_no)).fetchone()
    return row is not None and row[0] in FILE_DONE


def tested_plan(conn, job_id: str, file_id: str, fingerprint: str) -> tuple | None:
    """Reader A's plan written in THIS job's step 3 for this file that tied out there (status 'tested'): used by
    parts 2 and 3 before the owner confirms it, which now happens once at the end of part 3 (owner, 2026-12-08)."""
    return conn.execute(
        """SELECT r.id::text, r.body FROM recipes r
           WHERE r.format_fingerprint = %s AND r.status = 'tested' AND r.id IN (
                 SELECT r2.id FROM recipes r2 JOIN tasks t ON t.id = r2.proposed_task_id
                   JOIN job_steps s ON s.id = t.job_step_id
                  WHERE t.kind = 'recipe' AND s.step_no = 3 AND s.job_id = %s AND s.file_id = %s
                 UNION                                     -- the person's column map (part 1, after 3 tries)
                 SELECT (convert_from(d.payload_enc, 'UTF8')::jsonb ->> 'recipe_id')::uuid FROM human_decisions d
                   JOIN job_steps s ON s.id = d.job_step_id
                  WHERE d.kind = 'map_columns' AND s.step_no = 3 AND s.job_id = %s AND s.file_id = %s)
           ORDER BY r.version DESC LIMIT 1""", (fingerprint, job_id, file_id, job_id, file_id)).fetchone()


def sendbacks_key(job_id: str, file_id: str) -> str:
    return f"jobs/{job_id}/files/{file_id}/read_sendbacks.json"


def sendbacks(job_id: str, file_id: str) -> list[dict]:
    try:
        return json.loads(get_bytes(sendbacks_key(job_id, file_id)))
    except (FileNotFoundError, OSError):
        return []


def send_back_feedback(job_id: str, file_id: str, reader: str) -> str | None:
    """For the plan writer of a sent-back plan ("a" or "b"): what part 3 found, in plain lines."""
    past = sendbacks(job_id, file_id)
    last = past[-1] if past else None
    if not last or not last.get(f"redo_{reader}"):
        return None
    mine = {"a": {"plan_a", "both_plans"}, "b": {"plan_b", "both_plans"}}[reader]
    lines = [c for c in last["failed"] if c.get("cause") in mine]
    return "\n".join(["Your earlier plan for this file read it, but the checks after both readings failed, and the "
                      "cause points at the plan. What failed:",
                      *[f"- {c['check_id']}: {c['note']}" for c in lines],
                      "Write the whole plan again. Check these against the file; do not assume they are right."])


CODE_PLAN = "code:"   # template_id of a structured file: both readers are code, there is no recipe


def file_format(conn, file_id: str) -> str | None:
    row = conn.execute("SELECT format::text FROM files WHERE id = %s", (file_id,)).fetchone()
    return row[0] if row else None


def plans(conn, job_id: str, file_id: str) -> dict | None:
    fingerprint = format_fingerprint(conn, file_id)
    if fingerprint is None:
        return None
    fmt = file_format(conn, file_id)
    if fmt in STRUCTURED:          # Tally XML, OFX, XBRL, iXBRL name their own fields: no reading plan (step 3 skipped)
        return {"fingerprint": fingerprint, "template_id": f"{CODE_PLAN}{fmt}", "recipe_a_id": None,
                "recipe_a": None, "recipe_b": None, "recipe_task_ids": []}
    found = template(conn, fingerprint)
    tasks = recipe_tasks(conn, job_id, file_id)
    if found:
        return {"fingerprint": fingerprint, **found, "recipe_task_ids": tasks}
    row = None
    if any(b.get("redo_a") for b in sendbacks(job_id, file_id)):   # part 3 sent plan A back: the rewritten plan is
        row = tested_plan(conn, job_id, file_id, fingerprint)       # read, not the earlier confirmed one at fault
    row = row or conn.execute(
        """SELECT r.id::text, r.body FROM recipes r WHERE r.format_fingerprint = %s
             AND r.status IN ('confirmed', 'template')
           ORDER BY (r.proposed_task_id = ANY(%s::uuid[])) IS TRUE DESC, r.version DESC LIMIT 1""",   # the newest
        # confirmed plan of this job: a step-5 correction, once its owner confirmed it, wins over the step-3 plan
        (fingerprint, tasks or [None])).fetchone()
    if row is None:
        row = tested_plan(conn, job_id, file_id, fingerprint)
    if row is None:
        return None
    return {"fingerprint": fingerprint, "template_id": None, "recipe_a_id": row[0], "recipe_a": row[1],
            "recipe_b": None, "recipe_task_ids": tasks}


def reading_a(src: dict, recipe: dict | None) -> tuple[dict | None, dict]:
    if src["format"] in STRUCTURED:
        return read_structured_a(src["data"], src["format"], src["sha256"], src["ctx"])
    if (refused := _doc_refused(src, "A")) is not None:
        return refused
    inv = inventory_a(src["data"], src["format"], src["sha256"], recipe)
    return inv, read_a(inv, recipe, src["ctx"])


def reading_b(src: dict, recipe: dict | None) -> tuple[dict | None, dict]:
    if src["format"] in STRUCTURED:
        return read_structured_b(src["data"], src["format"], src["sha256"], src["ctx"])
    if (refused := _doc_refused(src, "B")) is not None:
        return refused
    inv = inventory_b(src["data"], src["format"], src["sha256"])
    return inv, read_b(inv, recipe, src["ctx"])


def record_doc_runs(conn, file_id: str, client_id: str, sha256: str) -> int:
    """The `doc_engine_runs` rows of a legacy .doc (02 §6.1): one per engine that read the original bytes in the
    docread sandbox, with its character accounting. Returns how many were written."""
    from pg.docread.client import LAST_RUNS

    n = 0
    for engine in ("poi_hwpf", "docexact"):
        run = LAST_RUNS.get((sha256, engine))
        if run is None or not run.get("output_sha256"):
            continue
        conn.execute(
            """INSERT INTO doc_engine_runs (file_id, client_id, engine, engine_version, role, sandbox_run_id,
                   input_sha256, output_sha256, stories_found, chars_total, chars_accounted, char_check_passed)
               VALUES (%s, %s, %s, %s, %s, %s, decode(%s, 'hex'), decode(%s, 'hex'), %s, %s, %s, %s)
               ON CONFLICT (file_id, engine) DO UPDATE SET engine_version = EXCLUDED.engine_version,
                   sandbox_run_id = EXCLUDED.sandbox_run_id, output_sha256 = EXCLUDED.output_sha256,
                   stories_found = EXCLUDED.stories_found, chars_total = EXCLUDED.chars_total,
                   chars_accounted = EXCLUDED.chars_accounted, char_check_passed = EXCLUDED.char_check_passed,
                   created_at = now()""",
            (file_id, client_id, engine, run["engine_version"], run["role"], run["sandbox_run_id"],
             run["input_sha256"], run["output_sha256"], run["stories_found"], run["chars_total"],
             run["chars_accounted"], run["chars_accounted"] == run["chars_total"] and run["char_check_passed"]))
        n += 1
    return n


def tie_out(conn, file_id: str, recipe: dict) -> dict:
    """Step 3: recipe A run at once on the whole file by reader A, then the layer-(a) code checks (R-029: a bad
    recipe must fail here, before any tester is spent on it)."""
    src = source(conn, file_id)
    try:
        inv, ext = reading_a(src, recipe)
    except (KeyError, TypeError, ValueError, AttributeError) as err:   # a plan the reader cannot run fails its own
        return {"passed": False, "records": 0,                          # try; it never stops the engine for every job
                "checks": [{"check_id": "plan_runs", "pass": False, "note": f"the plan could not be run: {err!r}"}]}
    if ext["status"] != "extracted":
        reason = ext["flags"][0]["detail"] if ext["flags"] else "the file could not be read with this recipe"
        out = {"passed": False, "checks": [{"check_id": "extracted", "pass": False, "note": reason}], "records": 0}
        if inv and inv.get("rows"):     # what row patterns are matched against, for the next try's writer
            from pg.recipes.reader_interpret import row_text
            out["first_rows"] = [row_text(inv, r) for r in inv["rows"][:FIRST_ROWS]]
        return out
    result = layer_a.run(ext, inv)
    checks = [{"check_id": c["check_id"], "pass": c["passed"] is not False,
               "note": f"{c['name']}" + ("" if c["passed"] is not False else f": {_short(c['evidence'])}")}
              for c in result["checks"]]
    out = {"passed": result["result"] == "pass", "checks": checks, "records": len(ext["records"]),
           "controls": sorted(k for k in ext["controls"] if not k.startswith("_")),
           "preview": preview_of(ext, result)}          # what the person confirms: what the plan reads
    if not out["passed"]:          # kept for the next try's writer (recipe_step.retry_feedback)
        out["problem_rows"], out["diagnosis"] = explain_failures(result, ext, inv)
    twin = twin_of(conn, file_id)
    if twin is not None:           # 04 §3 step 3: "on the file and on its twin if any"
        _read_twin(conn, twin, src, recipe, out)
    return out


def twin_of(conn, file_id: str) -> dict | None:
    """The other file of this file's twin group (the same records in a second version), if any."""
    if conn is None:
        return None
    row = conn.execute(
        """SELECT t.id::text, t.format::text FROM files f JOIN files t
             ON t.twin_group_id = f.twin_group_id AND t.id <> f.id AND t.status::text <> 'excluded'
           WHERE f.id = %s AND f.twin_group_id IS NOT NULL ORDER BY t.id LIMIT 1""", (file_id,)).fetchone()
    return {"file_id": row[0], "format": row[1]} if row else None


def _read_twin(conn, twin: dict, src: dict, recipe: dict, out: dict) -> None:
    """A twin of the same format family is read with the same plan and must pass the same checks; a twin in another
    format cannot use this plan (the two versions are compared at step 5, layer c)."""
    from pg.recipes.reader_interpret import _family
    if _family(twin["format"]) != _family(src["format"]):
        out["twin"] = {"file_id": twin["file_id"], "read": False, "why": "another format: compared at step 5"}
        return
    tinv, text = reading_a(source(conn, twin["file_id"]), recipe)
    if text["status"] != "extracted":
        ok, why = False, (text["flags"][0]["detail"] if text["flags"] else "it could not be read with this plan")
    else:
        tres = layer_a.run(text, tinv)
        ok = tres["result"] == "pass"
        why = "failed " + ", ".join(c["check_id"] for c in tres["checks"] if c["passed"] is False)
    out["checks"].append({"check_id": "twin", "pass": ok,
                          "note": "the twin file, read with the same plan" + ("" if ok else f": {why}")})
    out["twin"] = {"file_id": twin["file_id"], "read": True, "passed": ok}
    out["passed"] = out["passed"] and ok


PREVIEW_ROWS = 6
FIRST_ROWS = 15              # rows shown to the next try when its header pattern matched none
_NOT_SHOWN = {"record_id", "seq", "locator", "printed", "cells", "flags", "spans", "inventory_ids", "lines"}


def _show(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(_show(v) for v in value)
    if isinstance(value, dict):
        return "; ".join(f"{k} {_show(v)}" for k, v in value.items())
    return str(value)


def preview_of(ext: dict, result: dict) -> dict:
    """What a plan reads, for the person who confirms it (04 §3 step 3, "Looks right"): the fields, the first
    records as read, how many records, how many rows were left out, each printed total with whether it adds up
    (A-03), and the printed balances. Values as code read them; nothing is worked out here."""
    recs = ext["records"]
    fields: list[str] = []
    for r in recs[:50]:
        fields += [k for k in r if k not in _NOT_SHOWN and not k.startswith("_") and k not in fields]
    a03 = next((c for c in result.get("checks", []) if c["check_id"] == "A-03"), None)
    unfooted = {p.get("total") for p in ((a03 or {}).get("evidence") or {}).get("problems", []) if isinstance(p, dict)}
    totals = [{"label": t.get("label"), "amounts": {k: _show(v) for k, v in (t.get("fields") or {}).items()},
               "adds_up": (a03 is None or a03["passed"] is not False) or t.get("label") not in unfooted}
              for t in ext["controls"].get("printed_totals", [])[:8]]
    balances = {k: v for k, v in ext["controls"].items()
                if not k.startswith("_") and k != "printed_totals" and isinstance(v, str)}
    return {"fields": fields, "records": [[_show(r.get(f)) for f in fields] for r in recs[:PREVIEW_ROWS]],
            "record_count": len(recs), "rows_skipped": len(ext.get("skipped", [])), "totals": totals,
            "balances": balances}


RECORD_ID = re.compile(r"\bR-\d{3,}\b")


def explain_failures(result: dict, ext: dict, inv: dict, limit: int = 12) -> tuple[dict, list]:
    """The rows behind the failed checks, as printed (record id -> 'where | cell: text'), and code's likely causes
    (layer_a.diagnose), so the next try's writer sees what the plan got wrong (recipe rework batch 1)."""
    from services.orchestrator.views import _line
    named: list[str] = []
    for c in result["checks"]:
        if c["passed"] is False:
            for rid in RECORD_ID.findall(json.dumps(c.get("evidence"), default=str)):
                if rid not in named:
                    named.append(rid)
    by_id = {r["record_id"]: r for r in ext.get("records", [])}
    row_of = {cid: row for row in inv.get("rows", []) for cid in row["cells"] if cid}
    rows = {}
    for rid in named[:limit]:
        cells = (by_id.get(rid) or {}).get("inventory_ids") or []
        row = next((row_of[c] for c in cells if c in row_of), None)
        if row is not None:
            rows[rid] = _line(inv, row)
    diagnosis = [{"check_id": d["check_id"], "where": d["where"],
                  "causes": [f"{s['cause']}: {s.get('detail') or s.get('record_id', '')}".rstrip(": ")
                             for s in d["signatures"]]}
                 for d in layer_a.diagnose(result, ext, inv)[:limit]]
    return rows, diagnosis


def _short(evidence) -> str:
    text = json.dumps(evidence, default=str, ensure_ascii=False)
    return text if len(text) <= 300 else text[:297] + "..."


def key(job_id: str, file_id: str, name: str) -> str:
    """The legacy (plain) place of a reading object: still read for older jobs, never written (pg.readings_store)."""
    return readings_store.legacy_key(job_id, file_id, name)


dump = readings_store.dump


def store_inventories(conn, file_id: str, *invs: dict | None) -> None:
    """Each engine's cell inventory of the reading just made (04 §6.6), stored encrypted with its row."""
    from pg import inventories
    for inv in invs:
        inventories.save(conn, file_id, inv)


def save_readings(job_id: str, file_id: str, **objs) -> None:
    """Store each named reading object of a file, encrypted with the client's data key (CLAUDE.md S3)."""
    readings_store.save(job_id, file_id, **objs)


def load(job_id: str, file_id: str, name: str):
    """A stored reading object, or None when none is stored. Raises (DecryptError, KeyShreddedError) rather than
    hand back an object that was changed, copied from elsewhere, stored in clear under the client's prefix, or
    belongs to a crypto-shredded client."""
    return readings_store.load(job_id, file_id, name)
