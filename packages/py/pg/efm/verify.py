"""The `pg_verify` hook (services/orchestrator/hooks.py "verify_query"; 03 tool #44; 04 §13.3).

    run_query(conn, job_id, query, blind, task_id) -> {"query_id", "rows", "truncated", "next_cursor"}

Runs one typed, read-only query on the job's newest locked model with pg.verify.Verify. The server decides `blind`
from the task kind (a compute_test task never sees a locked-model value). Every query and its result is stored in
`verify_queries` (02 §5.5) with the result in storage, so code can re-run any query a tester cites
(`stored_log`, used by pg.compute_sql.submit.handle_recompute).

Stand-in (until step 4 moves the steps' outputs into the database): the locked model, its records and the fact store
are still the files steps 6-8 write under `<data>/jobs/<job code>/`; the job code comes from the `jobs` row. The data
folder is TIVOR_DATA_DIR, default `<repo>/data` (the same folder the console and the samples use).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pg.core import canonical
from pg.core.errors import TivorError
from pg.core.registry import ROOT, load_yaml
from pg.storage import get_bytes, put_bytes
from pg.verify import Verify, VerifyError


def data_dir() -> Path:
    return Path(os.environ.get("TIVOR_DATA_DIR") or ROOT / "data")


def job_dir_of(conn, job_id: str) -> Path:
    row = conn.execute("SELECT code FROM jobs WHERE id = %s", (job_id,)).fetchone()
    if row is None:
        raise TivorError("not_found", "NOT_FOUND", "That job was not found.", "Check the job id.")
    return data_dir() / "jobs" / row[0]


class JobModel:
    """The job's newest locked model, loaded from step 8's files: what Verify needs, plus the headline list and the
    latest fiscal year the compute tester recomputes (04 §3 step 8)."""

    def __init__(self, job_dir: Path, registry_dir: Path | None = None) -> None:
        from pg.compute.inputs import load_inputs
        from pg.efm.step8 import efm_with_provenance, model_records_of, verify_version

        index_path = job_dir / "step8" / "efm_versions.json"
        if not index_path.exists():
            raise TivorError("invalid", "INPUTS_NOT_READY", "This job has no locked numbers yet.",
                             "Wait until step 8 has built the locked model, then ask again.", retryable=True)
        latest = canonical.read(index_path)[-1]
        self.efm_dir = job_dir / "step8" / "efm" / f"v{latest['version']}"
        problems = verify_version(self.efm_dir)
        if problems:
            raise TivorError("changed", "VERSION_MOVED", "The locked numbers changed after they were sealed.",
                             "Tell an admin: the job's locked model must be rebuilt.", details={"problems": problems})
        self.inputs = load_inputs(job_dir, registry_dir)
        efm = canonical.read(self.efm_dir / "efm.json")
        prov_file = canonical.read(self.efm_dir / "provenance.json")
        provenance = {tuple(k.split("@", 1)): v for k, v in prov_file.items()}
        self.efm = efm_with_provenance(efm, provenance)
        self.records = model_records_of(self.efm_dir, self.inputs.manifest, self.inputs.pl_months)
        self.definitions = {m["id"]: m for m in load_yaml("metrics.yaml", registry_dir)["metrics"]}
        st = load_yaml("settings.yaml", registry_dir)
        rows = {r["key"]: r["default"] for r in st} if isinstance(st, list) else st
        self.headline: list[str] = list(rows["compute_test"]["headline_metrics"])
        fys = [p for p in efm["periods"] if p.startswith("FY") and "Q" not in p]
        self.latest_fy = fys[-1]
        self._job_dir, self._registry_dir = job_dir, registry_dir

    def sql_live(self) -> dict:
        """The SQL path, live over the locked records (pg.verify: never the stored engine output)."""
        from pg.compute.inputs import load_inputs
        from pg.compute_sql import engine as engine_sql
        return engine_sql.run(load_inputs(self._job_dir, self._registry_dir))

    def controls(self) -> list[dict]:
        """Every frozen file's printed money controls and whether its locked lines tie to each (04 §13.3 `controls`)."""
        return model_controls(self.inputs)

    def open_locator(self, file_id: str, locator: dict) -> dict:
        """The printed characters of the stored original at a locator (04 §13.3 `open_locator`)."""
        return model_open_locator(self.inputs, self._job_dir, file_id, locator)

    def period_range(self, period_id: str):
        return model_period_range(self.inputs, period_id)

    def verifier(self, task_id: str | None, blind: bool) -> Verify:
        return Verify(sql_live=self.sql_live, efm=self.efm, records=self.records, definitions=self.definitions,
                      task_id=task_id or "", task_kind="compute_test" if blind else "lookup",
                      currency=self.efm.get("currency"), controls=self.controls, open_locator=self.open_locator,
                      period_range=self.period_range)


# The lookups pg_verify offers on a job's locked model (04 §13.3). One place, so the tool the tester uses
# (JobModel.verifier) and the step-8 gate that re-runs the tester's cited queries (pg.efm.step8) offer exactly the
# same queries: a query the tester could ask is one the gate can re-run.

def model_controls(inputs) -> list[dict]:
    """Every frozen file's printed money controls and whether its locked lines tie to each (04 §13.3 `controls`)."""
    from pg.freeze.store import read_records
    from pg.verify import control_rows
    store = inputs.fact_store_dir
    return [row for f in inputs.manifest["files"]
            for row in control_rows(f, read_records(store / "records" / f"{f['file_id']}.parquet"))]


def model_open_locator(inputs, job_dir: Path, file_id: str, locator: dict) -> dict:
    """The printed characters of the stored original at a locator (04 §13.3 `open_locator`): one cell, or a CSV
    line's cells when the locator names a line only. Read by code from the original step 6 locked (its SHA-256 must
    still match); `found` is False when nothing can be read there, never a guess."""
    from pg.freeze.locator import OriginalReader
    from pg.verify import VerifyError
    if file_id not in {f["file_id"] for f in inputs.manifest["files"]}:
        raise VerifyError(f"unknown file {file_id!r}")
    reader = OriginalReader(inputs.fact_store_dir, job_dir / "files")
    if locator.get("kind") == "csv" and "field" not in locator:
        cells = reader.csv_line(file_id, locator.get("line"))
        return {"file_id": file_id, "locator": locator, "found": cells is not None, "printed": None, "cells": cells}
    text = reader.reread(file_id, locator)
    return {"file_id": file_id, "locator": locator, "found": text is not None, "printed": text, "cells": None}


def model_period_range(inputs, period_id: str):
    from pg.core.periods import resolve
    return resolve(inputs.calendar, period_id, inputs.all_range)


def _owner_key(owner: str) -> str:
    """The task (or job) uuid without hyphens: a query id must fit the contracts' ^VQ-[A-Za-z0-9_-]{1,40}$, and
    'VQ-<uuid with hyphens>-NNNN' is 41 characters after 'VQ-', so a red-team claims check could never cite one
    (J-2026-F221E9, 2026-11-20). 32 hex + '-NNNN' fits."""
    return owner.replace("-", "")


def _query_id(owner: str, n: int) -> str:
    return f"VQ-{_owner_key(owner)}-{n:04d}"


def stored_log(conn, task_id: str) -> list[dict[str, Any]]:
    """Every query this task asked, as Verify's log entries (with their stored rows), in the order asked."""
    rows = conn.execute(
        """SELECT id, fn, args, mode, result_r2_key, result_sha256 FROM verify_queries
           WHERE task_id = %s ORDER BY created_at, id""", (task_id,)).fetchall()
    out = []
    for qid, fn, args, mode, key, sha in rows:
        result = json.loads(get_bytes(key).decode("utf-8"))
        out.append({"query_id": qid, "task_id": task_id, "fn": fn, "args": args, "mode": mode,
                    "result_sha256": bytes(sha).hex(), "rows": result})
    return out


def run_query(conn, job_id: str, query: dict, *, blind: bool, task_id: str | None) -> dict[str, Any]:
    if not isinstance(query, dict) or not isinstance(query.get("fn"), str) or not isinstance(query.get("args", {}), dict):
        raise TivorError("invalid", "SCHEMA", "A query is {fn, args}.",
                         "Ask with one of: recompute {metric_id, period_id}, explain {metric_id, period_id}, "
                         "records {filter, order, limit, cursor}, controls {file_id, period_id}, "
                         "open_locator {file_id, locator}, sources_uses {period_id}, change_breakdown {period_id}.")
    model = JobModel(job_dir_of(conn, job_id))
    verify = model.verifier(task_id, blind)
    owner = task_id or job_id
    try:
        rows, next_cursor = verify.page(query["fn"], query.get("args", {}))
    except VerifyError as e:   # a query the tool cannot answer is reported, never guessed
        raise TivorError("invalid", "SCHEMA", f"That query cannot be answered: {e}.",
                         "Check the metric id and period id (pg_modules_list / the brief list them).") from e
    except KeyError as e:
        raise TivorError("invalid", "SCHEMA", f"That query is missing {e}.", "Give every argument the function needs.") from e
    body = canonical.dumps(rows)
    digest = bytes.fromhex(canonical.digest(rows))
    key = f"verify/{digest.hex()}"
    put_bytes(key, body)
    # Number the query under a per-owner lock held until the commit below: two calls for one task at the same time
    # would otherwise count the same rows and pick the same id (a duplicate-key failure for all but the first).
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"verify_queries:{owner}",))
    count = conn.execute("SELECT count(*) FROM verify_queries WHERE id LIKE %s",
                         (f"VQ-{_owner_key(owner)}-%",)).fetchone()[0]
    qid = _query_id(owner, count + 1)
    client_id = conn.execute("SELECT client_id FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    conn.execute(
        """INSERT INTO verify_queries (id, job_id, client_id, task_id, mode, fn, args, result_r2_key, result_sha256,
                                       efm_sha256)
           VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)""",
        (qid, job_id, client_id, task_id, verify.mode, query["fn"], json.dumps(query.get("args", {})), key, digest,
         None if blind else bytes.fromhex(model.efm["efm_sha256"])))
    conn.commit()
    return {"query_id": qid, "rows": rows, "truncated": next_cursor is not None, "next_cursor": next_cursor}
