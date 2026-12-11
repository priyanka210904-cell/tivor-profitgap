"""Step 6 Lock the data, as the job engine runs it (04 §3 step 6, gate G6; CLAUDE.md §9.2 items 39, 86). Job-level.

1. Freeze (code, pg.freeze): reader A's reading of every file that passed step 5 (its stored extraction_a and
   inventory_a, through pg.freeze.handoff) is written to a new fact-store version: Parquet, exact decimals, each
   file fingerprinted, one Merkle root. Files step 5 did not pass are never locked; they are listed with the reason.
   The version lives in the job folder steps 7, 8 and 8a read (pg.efm.verify.job_dir_of), with job.json and the
   originals, and is recorded encrypted in the database (pg.freeze.db, fact_store_versions).
2. The trace (R-035): 20 records sampled across every frozen file, seeded by the job id.
   - code re-reads each one in the ORIGINAL file through harshan's re-reader (pg.freeze.locator.OriginalReader:
     CSV at its field; PDF, Word and Excel through the record's own `inventory_ids`, pg.reread): the frozen amount
     must be printed there;
   - code re-checks each file's printed controls from the frozen records (pg.freeze.trace.controls_problems, the
     second half of harshan's gate G6);
   - code compares every locked record, field by field, with the reading step 5 proved (dates, money, direction,
     text, lines, printed characters). That replaced the `freeze_test` AI sample of 20 records on page images (owner,
     2026-12-09): step 5's tester already checked the values on the pages, and code now checks every record.
3. G6 passes on all of that. Steps 6 and 8 have one try (item 47): a failure is a bug for an admin.
"""

from __future__ import annotations

import json
from pathlib import Path

from pg.core import canonical
from pg.core.registry import settings
from pg import inventories
from pg.efm.verify import job_dir_of
from pg.freeze import trace
from pg.freeze.handoff import LINE_FIELDS, TRUST, for_freeze
from pg.freeze.locator import OriginalReader, all_parts_printed
from pg.freeze.store import (FIELDS, FreezeError, _plain, _value, column, freeze, inventory_ids_of, load_manifest,
                             locator_of, printed_of, read_records, verify)
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.reading import load, source



def _job_json(conn, job_id: str) -> dict:
    row = conn.execute(
        """SELECT j.id::text, j.code, c.id::text, c.code, c.country::text, c.currency, c.fy_start_month,
                  c.is_synthetic, c.dashboard_pack, c.fy_week_end      -- the confirmed dashboard style (09 §4.5)
           FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    # fy_week_end only when set (a 52/53-week year): every other client's job.json, and its hash, stay as they were
    return {"job_id": row[0], "job_code": row[1], "client_id": row[2], "client_code": row[3], "country": row[4],
            "currency": row[5], "fy_start_month": int(row[6]), "is_synthetic": bool(row[7]),
            "industry_pack_id": row[8], **({"fy_week_end": row[9]} if row[9] else {})}


def _files(conn, job_id: str) -> tuple[list[dict], list[list[str]]]:
    """(the files to lock: {file_id, extraction, inventory}, [file id, why not locked] for the rest)."""
    from services.orchestrator.engine import left_out_files
    lock, left_out = [], []
    set_aside = left_out_files(conn, job_id)          # a person's exclude_file / mark_unproven at steps 1, 3, 4 or 5
    for fid, status in conn.execute(
            """SELECT f.id::text, f.status::text FROM files f WHERE f.job_id = %s AND f.status NOT IN
                 ('excluded', 'accepted_not_read') ORDER BY f.uploaded_at, f.id""", (job_id,)):
        if fid in set_aside:   # its step-5 report may be from an earlier pass: never locked (item 90; J-2026-844864)
            left_out.append([fid, "excluded", "a person left this file out or marked it couldn't verify"])
            continue
        report = load(job_id, fid, "gate_report")
        level = (report or {}).get("confidence")
        if status in ("excluded_unproven",) or level not in TRUST:
            left_out.append([fid, level or status, "step 5 did not pass this file"])
            continue
        # step 4's stored inventory (pg.inventories); a job read before it was stored has only the plain copy
        inventory = inventories.load(conn, fid, "A") or load(job_id, fid, "inventory_a")
        lock.append({"file_id": fid, "level": level, "extraction": load(job_id, fid, "extraction_a"),
                     "inventory": inventory})
    return lock, left_out


def client_facts(conn, job_id: str) -> list[dict]:
    """The client's fact file as 04 §8 fact objects (table client_facts, the view client_facts_current gives each
    entry's derived status): every entry of this client, the job's own and the client-wide ones. Steps 7, 8 and 8a
    read it from the job folder (facts.json); before this, the engine wrote an empty file and every fact the team
    had recorded (classifications, related parties, lenders) was ignored."""
    rows = conn.execute(
        """SELECT f.fact_code, f.client_id::text, f.job_id::text, f.kind, f.subject, f.value_type, f.body_enc,
                  f.confidence, f.source, f.channel, f.recorded_by::text, f.recorded_at, f.status,
                  (SELECT s.fact_code FROM client_facts s WHERE s.id = f.supersedes_id)
           FROM client_facts_current f JOIN jobs j ON j.client_id = f.client_id
           WHERE j.id = %s AND (f.job_id IS NULL OR f.job_id = j.id) ORDER BY f.recorded_at, f.id""",
        (job_id,)).fetchall()
    out = []
    for code, client, job, kind, subject, vtype, body, conf, source, channel, by, at, status, supersedes in rows:
        b = json.loads(bytes(body)) if body else {}
        value = b.get("value")
        if not (isinstance(value, dict) and "v" in value):
            value = {"type": vtype, "v": value}
        out.append({"fact_id": code, "client_id": client, "job_id": job, "kind": kind, "subject": subject,
                    "statement": b.get("statement"), "value": value, "scope": b.get("scope") or {},
                    "confidence": conf, "source": {"who": source, "channel": channel, "date": at.date().isoformat(),
                                                   "evidence_ref": b.get("evidence_ref")},
                    "recorded_by": by, "recorded_at": at.isoformat(), "status": status, "supersedes": supersedes})
    return out


def _name(conn, file_id: str) -> str:
    """The original's file name in the job folder: <file id>.<format>. Steps 6-8 find a file's original by the
    manifest's `doc` and read its format from the extension (pg.freeze.locator, pg.freeze.trace, pg.reread)."""
    fmt = conn.execute("SELECT format::text FROM files WHERE id = %s", (file_id,)).fetchone()[0]
    return f"{file_id}.{fmt or 'bin'}"


def _prepare(conn, job_id: str, files: list[dict]) -> tuple[Path, dict[str, Path]]:
    """The job folder steps 6-8a work in: job.json, facts.json, and each original under files/<file id>.<format>."""
    jd = job_dir_of(conn, job_id)
    (jd / "files").mkdir(parents=True, exist_ok=True)
    canonical.write(jd / "job.json", _job_json(conn, job_id))
    canonical.write(jd / "facts.json", client_facts(conn, job_id))      # steps 7-8a read the fact file here
    originals = {}
    for f in files:
        f["doc"] = _name(conn, f["file_id"])
        path = jd / "files" / f["doc"]
        if not path.exists():
            path.write_bytes(source(conn, f["file_id"])["data"])
        if f.get("inventory"):           # steps 6-8 look a record's cell ids up in the inventory step 4 used
            inventories.write_sidecar(path, f["inventory"])
        else:                            # never a stale one from an earlier try
            inventories.sidecar_path(path).unlink(missing_ok=True)
        originals[f["file_id"]] = path
    return jd, originals


def _envelope(f: dict) -> dict:
    """Reader A's reading of one file as the freeze takes it (pg.freeze.handoff.for_freeze: job-unique record ids,
    the money cell's locator). Plus the one bridge harshan's golden loader applies (deviation D31): a record printed
    only as money in or money out keeps that printed text as its `amount`'s printed characters (N4)."""
    env = {**for_freeze(f["extraction"], f["inventory"]), "doc": f["doc"]}
    for rec in env["records"]:
        printed = rec.get("printed") or {}
        for side in ("amount_in", "amount_out"):
            if side in printed and "amount" not in printed:
                printed["amount"] = printed[side]
    return env


class Refused(str):
    """The freeze's refusal, as text, plus the files whose readings it refused (`files`): the step-6 card offers to
    send those back to step 5 (engine._escalate)."""

    files: tuple[str, ...] = ()

    def __new__(cls, text: str, files: tuple[str, ...] = ()) -> "Refused":
        out = super().__new__(cls, text)
        out.files = tuple(files)
        return out


def _marker(jd: Path) -> Path:
    return jd / "step6" / "engine_try.json"


def _reusable(rec: dict, step: dict, files: list[dict]) -> bool:
    """A lock made earlier in this same try is reused on later engine ticks, but only when it holds exactly the files
    that have now passed step 5. A late file's re-freeze runs step 6 again on the same row with its try count back at
    1 (CLAUDE.md §9.2 items 35 and 93), so step id and try alone would wrongly reuse the lock made before that file.
    Its run number too: a re-run of the same files after the readings changed (a reader fix, then step 5 re-read) is
    try 1 again with the same files, and reused the old lock with none of the new values (J-2026-844864, 2026-12-10)."""
    return (rec.get("step_id") == step["id"] and rec.get("attempt") == step["attempt"]
            and (rec.get("run") or 0) == (step.get("run") or 0)       # a re-run (rerun.ready: run + 1) locks afresh
            and set(rec.get("originals") or {}) == {f["file_id"] for f in files})


def _store(ctx: StepCtx) -> tuple[Path | None, dict | None, str | None]:
    """(fact-store folder of this try, the try's record, problem). Freezes once per try; later ticks reuse it."""
    conn, job_id = ctx.conn, ctx.job["id"]
    files, left_out = _files(conn, job_id)
    if not files:
        return None, None, "no file passed step 5, so there is nothing to lock"
    jd, originals = _prepare(conn, job_id, files)
    mark = _marker(jd)
    if mark.exists():
        rec = canonical.read(mark)
        if _reusable(rec, ctx.step, files):
            return jd / "step6" / "fact_store" / f"v{rec['version']}", rec, None
    base = jd / "step6" / "fact_store"
    existing = [int(p.name[1:]) for p in base.glob("v*") if p.name[1:].isdigit()] if base.exists() else []
    version = max(existing, default=0) + 1
    store = base / f"v{version}"
    try:
        manifest = freeze(store, [_envelope(f) for f in files], job_id=job_id,
                          trust={f["file_id"]: TRUST[f["level"]] for f in files}, version=version)
    except FreezeError as e:
        return None, None, Refused(f"the freeze refused the readings: {e}", e.files)
    size = int(settings()["freeze"]["trace_sample_size"])
    rec = {"step_id": ctx.step["id"], "attempt": ctx.step["attempt"], "run": ctx.step.get("run") or 0,
           "version": version,
           "merkle_root": manifest["merkle_root"], "sampled": trace.sample_ids(store, job_id, size),
           "left_out": left_out, "originals": {k: str(v) for k, v in originals.items()}}
    canonical.write(mark, rec)
    return store, rec, None


def _frozen_rows(store: Path) -> tuple[dict, dict]:
    files = load_manifest(store)["files"]
    rows = {r["record_id"]: r for f in files for r in read_records(store / "records" / f"{f['file_id']}.parquet")}
    return rows, {f["file_id"]: f["doc_type"] for f in files}


def _code_trace(reader: OriginalReader, store: Path, ids: list[str]) -> list[str]:
    """Each sampled record re-read in its original (harshan's OriginalReader, the same re-read steps 7 and 8 use):
    the frozen amount must be printed in the record's own cells."""
    rows, types = _frozen_rows(store)
    problems = []
    for rid in ids:
        row = rows[rid]
        want = trace.traced_values(row, types[row["file_id"]])
        loc = locator_of(row)
        if want["amount"] is None:
            problems.append(f"{rid}: the frozen record has no printed amount to trace")
            continue
        if parts := trace.line_parts(row, types[row["file_id"]]):   # printed over several lines, or on a later one
            seen = reader.own_cells(row["file_id"], inventory_ids_of(row))
            ok = all_parts_printed(parts, seen)
        elif loc.get("kind") == "csv":
            seen = reader.reread(row["file_id"], loc)
            ok = seen is not None and want["amount"] in seen
        else:
            seen = reader.reread(row["file_id"], loc, printed=want["amount"], inventory_ids=inventory_ids_of(row))
            ok = seen == want["amount"]
        if not ok:
            problems.append(f"{rid}: the original does not print {want['amount']!r} in this record's cells "
                            f"(found {seen!r})")
    return problems


def _lock_matches_proof(store: Path, files: list[dict]) -> list[str]:
    """Every locked record, field by field, equals the reading step 5 proved (reader A's extraction, before the
    hand-off): the record count, every typed field (dates, money, direction, text, lines) and the printed characters.
    Code covers every record of every file, so no AI sample of 20 is needed for the lock (owner, 2026-12-09)."""
    problems: list[str] = []
    for f in files:
        ext, fid = f["extraction"], f["file_id"]
        path = store / "records" / f"{fid}.parquet"
        if not path.exists():
            problems.append(f"{fid}: not in the lock")
            continue
        rows = {r["seq"]: r for r in read_records(path)}
        recs = {r["seq"]: r for r in ext["records"]}
        if set(rows) != set(recs):
            problems.append(f"{fid}: {len(recs)} records proved, {len(rows)} locked")
            continue
        ids = {r["record_id"]: f"{fid}-R{r['seq']:04d}" for r in ext["records"] if r.get("record_id")}
        for seq, rec in sorted(recs.items()):
            row = rows[seq]
            for name, kind in FIELDS.get(ext["doc_type"], []):
                if kind == "C":
                    continue
                want = rec.get(name)
                if name == "parent_record_id" and want:
                    want = ids.get(want, want)
                if kind == "L" and want:                  # the hand-off keeps the line fields the lock has
                    want = [{k: ln.get(k) for k in LINE_FIELDS} for ln in want]
                if _plain(_value(kind, want)) != _plain(row.get(column(name, kind))):
                    problems.append(f"{row['record_id']}: {name} locked as {_plain(row.get(column(name, kind)))!r}, "
                                    f"proved as {_plain(_value(kind, want))!r}")
            printed = {k: v for k, v in (rec.get("printed") or {}).items()}
            locked = printed_of(row)
            if any(locked.get(k) != v for k, v in printed.items()):
                problems.append(f"{row['record_id']}: printed characters differ from the proved reading")
            if len(problems) >= 20:
                return problems
    return problems


class FreezeStep:
    key = "6"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return []          # all code: the lock is compared with the proved reading record by record (2026-12-09)

    def gate(self, ctx: StepCtx) -> GateResult:
        conn, job_id = ctx.conn, ctx.job["id"]
        store, rec, problem = _store(ctx)
        if problem:
            return GateResult.failed([{"check_id": "freeze", "pass": False, "note": str(problem),
                                       "evidence": {"files": list(getattr(problem, "files", ()))}}])
        originals = {k: Path(v) for k, v in rec["originals"].items()}
        problems = verify(store)
        files, _ = _files(conn, job_id)
        problems += _lock_matches_proof(store, files)
        reader = OriginalReader(store, store.parent.parent.parent / "files")
        problems += _code_trace(reader, store, rec["sampled"])
        more, unchecked = trace.controls_problems(store, originals)
        problems += more
        if problems:
            return GateResult.failed([{"check_id": "g6:code", "pass": False, "note": p} for p in problems[:20]])
        from pg.freeze import db as fact_db
        fs_id = fact_db.record(conn, job_id, store, trace_passed=True)
        result = {"gate": "G6", "version": rec["version"], "status": "passed", "passed": True,
                  "merkle_root": rec["merkle_root"], "sampled": rec["sampled"], "problems": [],
                  **({"controls_not_rechecked": unchecked} if unchecked else {})}
        canonical.write(store.parent.parent / "gate.json", result)
        files = load_manifest(store)["files"]
        return GateResult.passed([
            {"check_id": "frozen", "pass": True, "evidence_key": f"fact_store_versions/{fs_id}",
             "note": f"{len(files)} file(s) locked, one fingerprint over all of them; "
                     f"{len(rec['left_out'])} file(s) not locked (step 5 did not pass them)"},
            {"check_id": "traced_by_code", "pass": True,
             "note": f"{len(rec['sampled'])} records found in the original files at their locked place"},
            {"check_id": "controls", "pass": True,
             "note": "printed totals equal the locked totals" + (f"; not re-checked yet for {len(unchecked)} file(s)"
                                                                 if unchecked else "")},
            {"check_id": "lock_equals_proof", "pass": True,
             "note": "every locked record equals the reading step 5 proved, field by field"}])
