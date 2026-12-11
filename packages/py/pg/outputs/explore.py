"""Explore a job's locked numbers (03 §8.8 #72, #73, #74; actions `explore.search`, `explore.record`,
`explore.figure`, `explore.matches`, 02 §19.5). Read-only; available after the numbers are locked (G6).

    ledger(conn, job, filter, page)              #72  locked rows of the step-6 fact store, a page at a time
    provenance(conn, job, figure_id, record_id)  #73  file, place, readings, checks, two-version match
    recon(conn, job, name)                       #74  matched and unmatched items, from the locked model's checks

Summary path (03 §9.4): a page here is short; the panel loads more straight from `api./api/panel/*`. Every value is
the printed text or an exact decimal string (N3, N4); nothing is computed here.

Comparisons (#74) come from the cross-checks code ran when it put the numbers together (step 8, `pg.xtests`, kept
in the locked model): `ledger_vs_bank` = TB-BANK, BANK-TWIN, X-12, X-13 and the cash roll-forward X-04. The
comparisons with sales-tax returns (`sales_vs_gst`, `sales_vs_sales_tax`) and with payroll are not built yet; asking
for them says so, never a made-up "matches".
"""

from __future__ import annotations

import json
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

from pg.core.errors import TivorError
from pg.outputs import jobs as J

PAGE_SIZE = 25
FILTER_KEYS = ("file_id", "doc_type", "text")
RECON = {
    "ledger_vs_bank": ("TB-BANK", "BANK-TWIN", "X-12", "X-13", "X-04"),
    "sales_vs_gst": None,              # tax-return comparison: not built (pg.xtests note)
    "sales_vs_sales_tax": None,
    "payroll": None,
}
RECON_WORDS = {"ledger_vs_bank": "the books against the bank statements",
               "sales_vs_gst": "sales against the GST returns", "sales_vs_sales_tax": "sales against the sales-tax "
               "returns", "payroll": "payroll against the bank"}
RESULT_WORDS = {"pass": "matches", "fail": "does not match", "not_measurable": "can't be compared from these files",
                "question": "needs a person's answer"}
STEP_WORDS = {"1": "file received and recognised", "3": "reading plan written", "4": "read twice",
              "5": "checked against the original"}
TRUST_WORDS = {"full": "two versions of the same records agree", "single": "one version only (not compared)"}


def _locked(conn, job: dict) -> dict:
    from pg.freeze import db as fdb

    if not J.step_done(conn, job["id"], "6"):
        raise J.stage_locked("The numbers of this job are not locked yet.",
                             "Explore opens once the checked records are locked.")
    row = fdb.latest(conn, job["id"])
    if row is None:
        raise J.stage_locked("The numbers of this job are not locked yet.",
                             "Explore opens once the checked records are locked.")
    return row


def _store(conn, job: dict) -> Path:
    from pg.freeze import db as fdb

    _locked(conn, job)
    cache = Path(tempfile.gettempdir()) / "tivor-explore" / job["id"]
    cache.mkdir(parents=True, exist_ok=True)
    return fdb.load(conn, job["id"], cache)          # refused unless every hash and the Merkle root match


def _text(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, float):
        raise TivorError("server", "INTERNAL", "A locked value was not exact.", "Tell an admin.")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, list):
        return [_text(v) for v in value]
    if isinstance(value, dict):
        return {k: _text(v) for k, v in value.items()}
    return value


def _row(r: dict, doc_type: str) -> dict:
    printed = json.loads(r["printed_json"])
    return {"record_id": r["record_id"], "file_id": r["file_id"], "doc_type": doc_type, "line": str(r["seq"]),
            "printed": printed, "place": json.loads(r["locator_json"]), "flags": json.loads(r["flags_json"])}


def _check_filter(flt: dict | None) -> dict:
    flt = dict(flt or {})
    bad = sorted(k for k in flt if k not in FILTER_KEYS)
    if bad or not all(isinstance(v, str) for v in flt.values()):
        raise TivorError("invalid", "SCHEMA", "That filter is not offered.",
                         f"Filter by {', '.join(FILTER_KEYS)}, each as text.")
    return flt


def ledger(conn, job: dict, flt: dict | None, page: int) -> dict:
    from pg.freeze.store import load_manifest, read_records

    flt = _check_filter(flt)
    if not isinstance(page, int) or page < 1:
        raise TivorError("invalid", "SCHEMA", "Pages start at 1.", "Ask for page 1 or later.")
    store = _store(conn, job)
    manifest = load_manifest(store)
    needle = (flt.get("text") or "").lower()
    rows: list[dict] = []
    for f in manifest["files"]:
        if flt.get("file_id") and f["file_id"] != flt["file_id"]:
            continue
        if flt.get("doc_type") and f["doc_type"] != flt["doc_type"]:
            continue
        for r in read_records(store / "records" / f"{f['file_id']}.parquet"):
            if needle and needle not in r["printed_json"].lower():
                continue
            rows.append(_row(r, f["doc_type"]))
    start = (page - 1) * PAGE_SIZE
    return {"job_id": job["id"], "locked_version": str(manifest["version"]),
            "fingerprint": manifest["merkle_root"], "total": str(len(rows)), "page": str(page),
            "has_more": start + PAGE_SIZE < len(rows), "rows": rows[start:start + PAGE_SIZE],
            "note": "These are the locked records, as printed in the originals. The panel loads more pages directly."}


def _file_checks(conn, job_id: str, file_id: str) -> list[dict]:
    out = []
    for step_no, status in conn.execute(
            """SELECT step_no::text, status::text FROM job_steps WHERE job_id = %s AND file_id = %s::uuid
               ORDER BY step_no""", (job_id, file_id)).fetchall() if J.is_uuid(file_id) else []:
        out.append({"step": step_no, "what": STEP_WORDS.get(step_no, f"step {step_no}"),
                    "state": J.step_text(status)})
    return out


def _record(conn, job: dict, record_id: str) -> dict:
    from pg.freeze.store import load_manifest, read_records

    store = _store(conn, job)
    for f in load_manifest(store)["files"]:
        for r in read_records(store / "records" / f"{f['file_id']}.parquet"):
            if r["record_id"] == record_id:
                row = _row(r, f["doc_type"])
                return {"job_id": job["id"], "kind": "record", "record": row,
                        "file": {"file_id": f["file_id"], "doc_type": f["doc_type"],
                                 "fingerprint": f["source_sha256"]},
                        "readings": "read twice, separately: by Tivor's code with the confirmed reading plan, and "
                                    "by a separate check done a different way",
                        "checks": _file_checks(conn, job["id"], f["file_id"]),
                        "two_versions": TRUST_WORDS.get(f.get("trust"), "not recorded"),
                        "note": "Offer pg_file_view_link to open the original at this place."}
    raise TivorError("not_found", "NOT_FOUND", "That record is not in this job's locked records.",
                     "Look it up with pg_explore_ledger first.")


def _model(conn, job: dict) -> dict:
    from pg.efm import db as edb

    _locked(conn, job)
    row = edb.latest(conn, job["id"])
    if row is None:
        raise J.stage_locked("The figures of this job are not worked out yet.",
                             "Figures and comparisons exist once the numbers are put together.")
    doc = json.loads(edb.read_model(conn, row))       # refused unless it matches its recorded fingerprint
    return doc | {"_efm_version": str(row["version"])}


def _figure(conn, job: dict, figure_id: str) -> dict:
    metric_id, _, period = (figure_id or "").partition("@")
    if not metric_id or not period:
        raise TivorError("invalid", "SCHEMA", "A figure is named as <metric>@<period>, for example "
                         "revenue_invoiced@FY2025.", "Name the figure that way.")
    doc = _model(conn, job)
    m = next((x for x in doc.get("metrics", []) if x.get("id") == metric_id and x.get("period") == period), None)
    if m is None:
        raise TivorError("not_found", "NOT_FOUND", "That figure is not in this job's locked figures.",
                         "Check the figure name and period.")
    return {"job_id": job["id"], "kind": "figure", "figure_id": figure_id, "locked_version": doc["_efm_version"],
            "status": m.get("status"), "tag": m.get("tag"), "value": _text(m.get("value")),
            "worked_out_from": _text(m.get("depends_on") or []), "source": _text(m.get("provenance")),
            "note": ("Not measurable from these files." if m.get("value") is None else
                     "Worked out by code from the locked records; quote it exactly as given.")}


def provenance(conn, job: dict, figure_id: str | None, record_id: str | None) -> dict:
    if bool(figure_id) == bool(record_id):
        raise TivorError("invalid", "SCHEMA", "Ask about one figure or one record.",
                         "Pass figure_id or record_id, not both.")
    return _record(conn, job, record_id) if record_id else _figure(conn, job, figure_id)


def recon(conn, job: dict, name: str) -> dict:
    if name not in RECON:
        raise TivorError("invalid", "SCHEMA", "That comparison is not offered.", f"Use one of: {', '.join(RECON)}.")
    checks = RECON[name]
    if checks is None:
        _locked(conn, job)
        return {"job_id": job["id"], "name": name, "built": False, "matched": [], "unmatched": [],
                "note": f"Comparing {RECON_WORDS[name]} is not built yet, so Tivor cannot say whether they match."}
    doc = _model(conn, job)
    rows = [x for x in doc.get("xtests") or [] if x.get("id") in checks]
    items = [{"check": x["id"], "period": x.get("period"), "result": RESULT_WORDS.get(x.get("result"), x.get("result")),
              "detail": _text(x.get("detail") or {})} for x in rows]
    matched = [i for i, x in zip(items, rows) if x.get("result") == "pass"]
    unmatched = [i for i, x in zip(items, rows) if x.get("result") != "pass"]
    return {"job_id": job["id"], "name": name, "built": True, "locked_version": doc["_efm_version"],
            "matched": matched, "unmatched": unmatched,
            "note": (f"Comparing {RECON_WORDS[name]}: say 'matches the bank statement', in plain words." if rows else
                     f"No comparison of {RECON_WORDS[name]} was possible from these files.")}
