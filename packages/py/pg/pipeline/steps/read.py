"""Step 4: two independent readers for every file (04 §3 step 4; code in pg.parsers.reading).

Reader A and reader B each read the original bytes with their own engine and their own recipe, and each writes an
extraction (schemas/extraction.v1.json). The recipes come from the saved recipe pairs (pg/recipes/templates/), found
by the file's header; a file with no saved pair is "cannot extract: no recipe yet" (step 3 writes one).
"""

from __future__ import annotations

from pg.parsers.reading import read_file
from pg.pipeline.result import FAILED, PASSED, StepResult
from pg.pipeline.runs import Run
from pg.pipeline.steps.common import count, money, rel, spc_job

KEY, NUMBER, NAME = "read", "4", "Two independent readers"
PREVIEW = 8   # records shown per file on the screen; every record is in the files


def run(run: Run) -> StepResult:
    res = StepResult(KEY, NUMBER, NAME)
    job, currency = spc_job(run), run.client["currency"]
    rows, readable = [], 0
    for f in job["files"]:
        try:
            out = read_file(job, f)
        except Exception as exc:  # a reader that crashed three times: recorded, never hidden
            rows.append([f["name"], f["format"], "", "error", "", "error", "", str(exc)])
            res.problems.append(f"{f['name']}: the readers failed: {exc}")
            continue
        a, b = out["extraction_a"], out["extraction_b"]
        readable += a["status"] == "extracted" and b["status"] == "extracted"
        reason = next((fl["detail"] for fl in a["flags"] if a["status"] != "extracted"), "")
        rows.append([f["name"], f["format"], a["doc_type"] or "", a["status"], count(len(a["records"])),
                     b["status"], count(len(b["records"])), reason])
        folder = run.readings_root / run.id / f["id"]
        for name in ("extraction_a", "extraction_b", "inventory_a", "inventory_b"):
            if (folder / f"{name}.json").exists():
                res.file(f"{f['name']}: {name.replace('_', ' ')}", rel(run, folder / f"{name}.json"))
        if a["status"] == "extracted":
            res.table(f"{f['name']}: reader A, first {PREVIEW} of {count(len(a['records']))} records",
                      *_preview(a, currency), note=_controls(a, currency))
    res.table("Both readings of each file",
              ["File", "Format", "Document", "Reader A", "Records A", "Reader B", "Records B", "Why not read"], rows)
    res.fact("Files", count(len(job["files"])))
    res.fact("Read by both readers", count(readable))
    unread = len(job["files"]) - readable - len(res.problems)
    res.check("two_readings", not res.problems, "Every file was read twice, by two separate engines and recipes."
              if not res.problems and not unread else
              "Each reader gave an answer for every file." if not res.problems else "A reader failed on a file.")
    if unread and not res.problems:   # an honest "cannot extract" (04 §6.1): step 5 holds the file for a person
        res.check("all_files_read", False, f"{count(unread)} of {count(len(job['files']))} files could not be read "
                                           "yet (see \"Why not read\"); step 5 holds them for a person.")
    res.status = PASSED if not res.problems else FAILED
    res.summary = (f"{readable} of {len(job['files'])} files were read twice, separately."
                   if not res.problems else "A reader failed on at least one file.")
    return res


def _preview(ext: dict, currency: str) -> tuple[list[str], list[list[str]]]:
    """The first records of a reading, with the fields its document type has."""
    skip = {"record_id", "seq", "locator", "printed", "cells", "flags", "inventory_ids", "spans", "lines"}
    fields = [k for k in ext["records"][0] if k not in skip] if ext["records"] else []
    rows = []
    for r in ext["records"][:PREVIEW]:
        row = [r["record_id"]]
        for k in fields:
            v = r.get(k)
            if k in ("amount", "balance", "debit", "credit", "total") and v and r.get("currency", currency) != currency:
                row.append(f"{r['currency']} {r['printed'].get(k, v)}")   # D115: its own currency, as printed
                continue
            row.append(money(v, currency) if k in ("amount", "balance", "debit", "credit", "total") and v else v)
        if "lines" in r:
            row.append(count(len(r["lines"])))
        row.append(", ".join(r["flags"]))
        rows.append(row)
    columns = ["Record"] + fields + (["Lines"] if ext["records"] and "lines" in ext["records"][0] else []) + ["Flags"]
    return columns, rows


def _controls(ext: dict, currency: str) -> str | None:
    """The printed balances and totals the reading found (step 5 checks them)."""
    c = ext["controls"]
    parts = [f"{k.replace('_', ' ')} {money(c[k], currency)}" for k in
             ("opening_balance", "closing_balance", "printed_grand_total") if c.get(k) and not isinstance(c[k], dict)]
    if isinstance(c.get("printed_grand_total"), dict):   # D115: one printed total per currency column
        parts += [f"printed total {cur} " + (money(v, currency) if cur == currency else f"{cur} {v}")
                  for cur, v in c["printed_grand_total"].items()]
    if isinstance(c.get("conversion"), dict) and c["conversion"].get("rates"):
        parts.append("printed rates " + ", ".join(f"{cur} @ {r}" for cur, r in c["conversion"]["rates_printed"].items()))
    if c.get("printed_totals"):
        parts.append(f"{len(c['printed_totals'])} printed total(s)")
    return ("Printed: " + "; ".join(parts)) if parts else None
