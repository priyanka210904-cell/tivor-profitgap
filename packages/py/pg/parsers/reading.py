"""Step 4: two independent readers for every file of the job, in parallel (04 §3 step 4).

For each file: reader A and reader B each build their own inventory and extraction. Both outputs are checked
against schemas/extraction.v1.json and saved to <readings root>/<job>/<file>/ (READINGS_DIR by default, or the job's
own `readings_root`). Step 4 ends there; step 5 (pg.checks.extraction_gate) checks them.
The step passes when every file has two readings (or "cannot extract" with a reason). A crash is retried 3 times.
"""

from __future__ import annotations

import hashlib
import json
import threading
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import jsonschema

from pg.core.env import setting
from pg.parsers import inventory_a, read_a
from pg.parsers_b import inventory_b, read_b
from pg.recipes import find_template
from pg.recipes.reader_interpret import row_text

SCHEMA = json.loads((Path(__file__).resolve().parents[4] / "schemas" / "extraction.v1.json").read_text("utf-8"))
TRIES = 3
# pdfium (pypdfium2, used by both PDF readers) must never run in two threads at once: it is not thread-safe, and the
# parallel A/B reading crashed the process (Windows 0xc0000374, heap corruption, 2026-11-19). PDF inventories take
# this lock; other formats still read in parallel.
PDFIUM_LOCK = threading.Lock()


def readings_dir(job_id: str, file_id: str, root: str | Path | None = None) -> Path:
    """Where one file's readings, gate report and decisions live. `root` defaults to READINGS_DIR."""
    path = Path(root or setting("READINGS_DIR", "data/readings")) / job_id / file_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _retry(reader):
    """A crash is retried; output that breaks the contract is not (the same bytes give the same output again)."""
    error = None
    for _ in range(TRIES):
        try:
            inv, extraction = reader()
        except Exception as exc:
            error = exc
            continue
        try:
            jsonschema.validate(extraction, SCHEMA)
        except jsonschema.ValidationError as exc:
            where = "/".join(str(p) for p in exc.absolute_path) or "(top)"
            raise RuntimeError(f"reader output breaks schemas/extraction.v1.json at {where}: {exc.message}") from exc
        return inv, extraction
    raise RuntimeError(f"reader failed {TRIES} times: {error}")


def read_file(job: dict, f: dict, recipe_a: dict | None = None, recipe_b: dict | None = None) -> dict:
    """Both readings of one file. Recipes default to the saved pair that matches the file's header."""
    data = Path(f["path"]).read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    ctx = {"job_id": job["id"], "file_id": f["id"], "file_sha256": sha256, "doc": f["name"], "format": f["format"],
           "currency": job["client"]["currency"], "locale": job["client"]["locale"]}
    if recipe_a is None and recipe_b is None:
        with (PDFIUM_LOCK if f["format"] == "pdf" else nullcontext()):
            first = inventory_a(data, f["format"], sha256)
    else:
        first = None
    if recipe_a is None and recipe_b is None and first:
        recipe_a, recipe_b = find_template([row_text(first, r) for r in first["rows"]], f["format"]) or (None, None)

    def reader_a():
        with (PDFIUM_LOCK if f["format"] == "pdf" else nullcontext()):
            inv = inventory_a(data, f["format"], sha256, recipe_a)
        return inv, read_a(inv, recipe_a, ctx)

    def reader_b():  # gets only recipe B
        with (PDFIUM_LOCK if f["format"] == "pdf" else nullcontext()):
            inv = inventory_b(data, f["format"], sha256)
        return inv, read_b(inv, recipe_b, ctx)

    with ThreadPoolExecutor(max_workers=2) as pool:
        (inv_a, ext_a), (inv_b, ext_b) = pool.map(_retry, [reader_a, reader_b])
    out = {"inventory_a": inv_a, "inventory_b": inv_b, "extraction_a": ext_a, "extraction_b": ext_b}
    folder = readings_dir(job["id"], f["id"], job.get("readings_root"))
    for stale in ("task.json", "tester.json"):  # a new reading needs a new tester pass
        (folder / stale).unlink(missing_ok=True)
    for name, obj in out.items():
        if obj is not None:
            (folder / f"{name}.json").write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
    return out


def summary(f: dict, out: dict) -> dict:
    a, b = out["extraction_a"], out["extraction_b"]
    return {"file_id": f["id"], "name": f["name"],
            "a": {"status": a["status"], "records": len(a["records"])},
            "b": {"status": b["status"], "records": len(b["records"])},
            "reason": a["flags"][0]["detail"] if a["status"] == "cannot_extract" else None}


def run(job: dict) -> str:
    report = job.setdefault("reports", {})[4] = {"files": [], "errors": []}
    files = job.get("files", [])
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(files)))) as pool:
        futures = [(f, pool.submit(read_file, job, f)) for f in files]
        for f, future in futures:
            try:
                report["files"].append(summary(f, future.result()))
            except Exception as exc:
                report["errors"].append({"file_id": f["id"], "name": f["name"], "error": str(exc)})
    return "failed" if report["errors"] else "passed"
