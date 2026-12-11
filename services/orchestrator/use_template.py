"""Use a saved recipe pair (pg/recipes/templates/*.json) for a file's format, so steps 3 and 4 skip the AI work.

    python app.py use-template --file <file id> --template <name>      check, then save it as the format's template
    python app.py use-template --file <file id> --template <name> --check   only check (changes nothing)
    python app.py use-template --file <file id>                          check every saved pair; list the ones that pass
    python app.py use-template --job <code or id> [--check]              every file of a job: the first saved pair that
                                                                         passes is saved as its format's template

Development / MVP testing aid (2026-11-19). The pair is first run on the file with both real readers and the
layer-(a) checks, exactly as step 3 ties out recipe A; a pair that fails any check is never saved. A saved template
is the same row a full step-5 pass writes (recipe_step.save_template_after_full_pass, proof single_source), so the
engine's existing rule applies: step 3 is skipped ("saved template … for this format"), step 4 reads with the pair,
and step 5 still proves both readings in full. Every later file of the same layout reuses it.
"""

from __future__ import annotations

import json
import sys

from pg.checks import layer_a
from pg.recipes import templates
from services.orchestrator import reading


def _check(conn, file_id: str, recipe_a: dict, recipe_b: dict) -> list[str]:
    """Problems found running the pair on the file (empty = both readings pass every layer-(a) check)."""
    src = reading.source(conn, file_id)
    problems = []
    for role, read, recipe in (("A", reading.reading_a, recipe_a), ("B", reading.reading_b, recipe_b)):
        try:
            inv, ext = read(src, recipe)
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            problems.append(f"reader {role}: the plan could not be run ({err!r})")
            continue
        if ext["status"] != "extracted":
            detail = ext["flags"][0]["detail"] if ext["flags"] else "not read"
            problems.append(f"reader {role}: {detail}")
            continue
        result = layer_a.run(ext, inv)
        problems += [f"reader {role}: {c['check_id']} {c['name']}" for c in result["checks"] if c["passed"] is False]
    return problems


def _save(conn, file_id: str, fingerprint: str, recipe_a: dict, recipe_b: dict) -> str:
    client_id = conn.execute("SELECT client_id::text FROM files WHERE id = %s", (file_id,)).fetchone()[0]
    ids = []
    for recipe in (recipe_a, recipe_b):
        version = conn.execute("SELECT coalesce(max(version), 0) + 1 FROM recipes WHERE format_fingerprint = %s",
                               (fingerprint,)).fetchone()[0]
        ids.append(conn.execute(
            """INSERT INTO recipes (client_id, format_fingerprint, version, body, status, proven_on_file_id)
               VALUES (%s, %s, %s, %s::jsonb, 'template', %s) RETURNING id::text""",
            (client_id, fingerprint, version, json.dumps(recipe), file_id)).fetchone()[0])
    tid = conn.execute(
        """INSERT INTO recipe_templates (format_fingerprint, recipe_a_id, recipe_b_id, proof, proven_on_file_id,
                                         client_id, status)
           VALUES (%s, %s, %s, 'single_source', %s, %s, 'active') RETURNING id::text""",
        (fingerprint, ids[0], ids[1], file_id, client_id)).fetchone()[0]
    return tid


def _release(conn, file_id: str) -> str:
    """The file's step 3 no longer needs its queued AI work (the template covers the format): cancel it, as the
    engine does for a file left out (engine.py), so the next tick gates the step and skips it. A step escalated by
    an earlier failed try keeps its decision card: the person sends it back (the template is used on that try)."""
    row = conn.execute("SELECT id::text, job_id::text, status::text FROM job_steps WHERE step_no = 3 AND file_id = %s",
                       (file_id,)).fetchone()
    if row is None:
        return ""
    step_id, job_id, status = row
    n = conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_step_id = %s AND status = 'queued'",
                     (step_id,)).rowcount
    conn.execute("SELECT pg_notify('job_changed', %s)", (job_id,))
    note = f" Cancelled {n} queued step-3 AI task(s) for this file." if n else ""
    if status == "escalated":
        note += " Step 3 is on a decision card: choose Send back on the job page and it is read with the template."
    return note


def _whole_job(job: str, pairs: dict, check_only: bool) -> int:
    """Every file of a job: a format that already has a template only has its queued step-3 work released; any
    other file gets the first saved pair (pg/recipes/templates, alphabetical) of its format that passes every
    layer-(a) check with both readers. A file no saved pair reads is left to step 3 as usual."""
    from pg.db.connect import connect
    from pg.intake.fingerprint import format_fingerprint
    from services.orchestrator.recipe_step import template_for

    family_of = {"tsv": "csv", "txt": "csv", "xlsm": "xlsx", "xls": "xlsx"}
    with connect() as conn:
        row = conn.execute("SELECT id::text, code FROM jobs WHERE code = %s OR id::text = %s", (job, job)).fetchone()
        if row is None:
            print(f"No job {job!r}.")
            return 2
        job_id, code = row
        files = conn.execute("""SELECT id::text, format::text FROM files WHERE job_id = %s AND status <> 'excluded'
                                ORDER BY uploaded_at""", (job_id,)).fetchall()
        missing = 0
        print(f"Job {code}: {len(files)} file(s)")
        for fid, fmt in files:
            fp = format_fingerprint(conn, fid)
            if fp is None:
                print(f"  {fid[:8]} ({fmt}): cannot be read yet, left to step 3")
                missing += 1
                continue
            existing = template_for(conn, fp)
            if existing:
                print(f"  {fid[:8]} ({fmt}): saved template {existing} already covers this format."
                      + ("" if check_only else _release(conn, fid)))
                continue
            family = family_of.get(fmt, fmt)
            chosen = next((n for n, (a, b) in sorted(pairs.items())
                           if a["format"] == family and not _check(conn, fid, a, b)), None)
            if chosen is None:
                print(f"  {fid[:8]} ({fmt}): no saved pair passes on this file, left to step 3 (AI writes a plan)")
                missing += 1
                continue
            if check_only:
                print(f"  {fid[:8]} ({fmt}): {chosen} passes (nothing saved: --check)")
                continue
            tid = _save(conn, fid, fp, *pairs[chosen])
            print(f"  {fid[:8]} ({fmt}): {chosen} passes; saved as template {tid}." + _release(conn, fid))
    return 1 if missing else 0


def main(argv: list[str]) -> int:
    from pg.db.connect import connect
    from pg.intake.fingerprint import format_fingerprint
    from services.orchestrator.recipe_step import template_for

    def arg(name: str) -> str | None:
        return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None

    file_id, name, check_only, job = arg("--file"), arg("--template"), "--check" in argv, arg("--job")
    if not file_id and not job:
        print(__doc__)
        return 2
    pairs = templates()
    if name and name not in pairs:
        print(f"No saved pair named {name!r}. Saved pairs: {', '.join(sorted(pairs))}")
        return 2
    if job:
        return _whole_job(job, pairs, check_only)
    with connect() as conn:
        fingerprint = format_fingerprint(conn, file_id)
        if fingerprint is None:
            print("This file cannot be read yet (no format fingerprint).")
            return 1
        existing = template_for(conn, fingerprint)
        if existing:
            print(f"This format already has saved template {existing}: steps 3 and 4 already skip the AI work."
                  + ("" if check_only else _release(conn, file_id)))
            return 0
        if not name:
            fmt = reading.file_format(conn, file_id)
            family = {"tsv": "csv", "txt": "csv", "xlsm": "xlsx", "xls": "xlsx"}.get(fmt, fmt)
            passing = [n for n, (a, b) in sorted(pairs.items()) if a["format"] == family and not _check(conn, file_id, a, b)]
            print("Saved pairs that read this file and pass every layer-(a) check:" if passing
                  else "No saved pair reads this file and passes every layer-(a) check.")
            for n in passing:
                print(f"  {n}")
            return 0 if passing else 1
        recipe_a, recipe_b = pairs[name]
        problems = _check(conn, file_id, recipe_a, recipe_b)
        if problems:
            print(f"{name} does not pass on this file, so it is not saved:")
            for p in problems:
                print(f"  {p}")
            return 1
        if check_only:
            print(f"{name} passes every layer-(a) check with both readers (nothing saved: --check).")
            return 0
        tid = _save(conn, file_id, fingerprint, recipe_a, recipe_b)
        print(f"{name} passes every layer-(a) check with both readers; saved as template {tid} for format "
              f"{fingerprint}. Steps 3 and 4 skip the AI work for this format from now on." + _release(conn, file_id))
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
