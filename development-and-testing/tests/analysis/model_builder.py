"""Synthetic locked models for the analysis input gate tests (synthetic data only, CLAUDE.md S6).

`model_files()` builds a model file that follows 04 §10.3 for a US calendar-year client with three fiscal
years, plus its provenance files. `good_evidence()` wraps it in Evidence where every check passes, so a test
can change exactly one thing and see exactly one check react.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from pg.analysis.input_gate import contract
from pg.analysis.input_gate.evidence import (ClientRow, Evidence, FactStoreRow, FileRow, GateRequest, JobRow,
                                            ModelRow, ReleaseRow, StepGateRow, StepRow)

JOB_ID = "00000000-0000-4000-8000-00000000a101"
CLIENT_ID = "00000000-0000-4000-8000-00000000c101"
OWNER_ID = "00000000-0000-4000-8000-000000000a01"
REVIEWER_ID = "00000000-0000-4000-8000-000000000a02"
MODEL_ID = "00000000-0000-4000-8000-00000000e101"
FACT_STORE_ID = "00000000-0000-4000-8000-00000000f501"
JOB_CODE = "J-TEST-0001"
REGISTRY_SHA = "registry-test-sha-1"
MODEL_KEY = "clients/C-TEST/jobs/J-TEST-0001/efm/efm-v1.json"
YEARS = ("FY2021", "FY2022", "FY2023")
YEAR_DATES = {"FY2021": (date(2021, 1, 1), date(2021, 12, 31)), "FY2022": (date(2022, 1, 1), date(2022, 12, 31)),
              "FY2023": (date(2023, 1, 1), date(2023, 12, 31))}
FILE_SHAS = {y: hashlib.sha256(f"synthetic source file {y}".encode()).digest() for y in YEARS}
MERKLE = hashlib.sha256(b"synthetic fact store").digest()
RECORDS = 3
# Real ids of registry/metrics.yaml only (Task G3; tests/registry_copy.py checks it). contribution_pct stands where the
# made-up gross_margin_pct stood; revenue_growth_pct is not a registry metric (registry gap, PROGRESS.md D137).
METRIC_IDS = frozenset({"revenue_invoiced", "contribution_pct", "operating_margin",
                        "interest_cost", "raw_material_spend", "margin_before_interest_pct", "interest_cover"})

NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
BUILT = NOW - timedelta(hours=2)


def locator_file(file_sha: bytes, records: int = RECORDS) -> bytes:
    """A provenance file (S-3): one entry per record, naming the source file by fingerprint and the place in it."""
    entries = [{"file_sha256": file_sha.hex(), "locator": {"file_id": "F1", "sheet": "Sales", "cell": f"B{i + 2}"}}
               for i in range(records)]
    return json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")


def proven(metric_id: str, period: str, value: str, mtype: str = "money") -> dict[str, Any]:
    """A V-tag figure read from the frozen records, with its provenance file reference."""
    return {"id": metric_id, "period": period, "value": value, "type": mtype, "status": "verified", "tag": "V",
            "provenance": {"query_id": f"q_{metric_id}", "record_count": RECORDS,
                           "locators_ref": f"prov/{metric_id}/{period}.json"},
            "depends_on": []}


def derived(metric_id: str, period: str, value: str, depends_on: list[str], mtype: str = "pct") -> dict[str, Any]:
    return {"id": metric_id, "period": period, "value": value, "type": mtype, "status": "derived", "tag": "D",
            "provenance": None, "depends_on": depends_on}


def base_doc(*, job_code: str = JOB_CODE, version: int = 1, fact_store_version: int = 1,
             merkle: bytes = MERKLE, registry_sha: str = REGISTRY_SHA, years: tuple[str, ...] = YEARS,
             revenue: dict[str, str] | None = None, extra_metrics: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    metrics: list[dict[str, Any]] = []
    for y in years:
        metrics.append({"id": "revenue_invoiced", "period": y, "value": (revenue or {}).get(y, "1000.000000"),
                        "type": "money",
                        "status": "verified", "tag": "V",
                        "provenance": {"query_id": "q_revenue_invoiced", "record_count": RECORDS,
                                       "locators_ref": f"prov/revenue_invoiced/{y}.json"},
                        "depends_on": []})
        metrics.append({"id": "contribution_pct", "period": y, "value": "0.2500000000", "type": "pct",
                        "status": "derived", "tag": "D", "provenance": None, "depends_on": ["revenue_invoiced"]})
    metrics.extend(copy.deepcopy(list(extra_metrics)))
    return {"efm_version": version, "efm_sha256": "", "job_id": job_code,
            "built_from": {"fact_store": contract.fact_store_ref(fact_store_version, merkle),
                           "fact_file": "ff-1:synthetic", "registry": f"reg-1:{registry_sha}",
                           "industry_config": "wholesale@1:synthetic", "code_sha": "synthetic"},
            "currency": "USD", "periods": list(years), "metrics": metrics, "xtests": [],
            "tables": {}, "findings": [], "levers": [], "scenarios": [], "targets": [], "caveats": [],
            "facts_cited": [], "gate_deltas": []}


def seal(doc: dict[str, Any]) -> tuple[dict[str, Any], bytes, str]:
    """Write the fingerprint into the file (S-1) and return (doc, canonical bytes, fingerprint hex)."""
    doc = copy.deepcopy(doc)
    doc["efm_sha256"] = contract.model_sha256(doc)
    return doc, contract.canonical_bytes(doc), doc["efm_sha256"]


def provenance_files(model_key: str = MODEL_KEY, years: tuple[str, ...] = YEARS,
                     doc: dict[str, Any] | None = None) -> dict[str, bytes]:
    """Locator files for every V-tag figure (of `doc`, or the revenue figures of `years`)."""
    if doc is None:
        return {contract.provenance_key(model_key, f"prov/revenue_invoiced/{y}.json"): locator_file(FILE_SHAS[y])
                for y in years}
    return {contract.provenance_key(model_key, m["provenance"]["locators_ref"]):
            locator_file(FILE_SHAS.get(m["period"], FILE_SHAS[YEARS[0]]), m["provenance"]["record_count"])
            for m in doc["metrics"] if m["status"] in contract.PROVEN_STATUSES}


def good_evidence() -> Evidence:
    doc, raw, sha = seal(base_doc())
    model = ModelRow(id=MODEL_ID, job_id=JOB_ID, client_id=CLIENT_ID, version=1, fact_store_id=FACT_STORE_ID,
                     sha256=bytes.fromhex(sha), r2_key=MODEL_KEY, engine_py_sha=b"\x01" * 32,
                     engine_sql_sha=b"\x01" * 32, engines_equal=True, xtests_passed=True,
                     registry_sha=REGISTRY_SHA, built_at=BUILT)
    return Evidence(
        request=GateRequest(JOB_ID, 1),
        observed_at=NOW,
        job=JobRow(id=JOB_ID, client_id=CLIENT_ID, code=JOB_CODE, owner_id=OWNER_ID, status="running",
                   current_efm_id=MODEL_ID, registry_sha=REGISTRY_SHA, gaps_accepted_at=None),
        client=ClientRow(country="US", currency="USD", fy_start_month=1),
        model_count=1, latest_version=1, models=(model,),
        fact_store=FactStoreRow(id=FACT_STORE_ID, job_id=JOB_ID, version=1, merkle_root=MERKLE, trace_sample_passed=True),
        steps={6: StepRow("s6", "passed", 1, None), 8: StepRow("s8", "passed", 1, 1), 9: StepRow("s9", "passed", 1, None)},
        step8_gate=StepGateRow(id="g8", attempt=1, passed=True, check_count=6, decided_at=BUILT + timedelta(minutes=5)),
        open_questions=0, open_gap_questions=0, last_answer_at=BUILT - timedelta(hours=1),
        open_escalations=0, open_blocking_findings=0,
        files=tuple(FileRow(f"file-{y}", FILE_SHAS[y], *YEAR_DATES[y]) for y in YEARS),
        release_required=True,
        releases=(ReleaseRow(id="rel1", decided_by=REVIEWER_ID, via="web", decided_at=BUILT + timedelta(minutes=30),
                             user_status="active", roles=("reviewer",), audit_seq=7),),
        locked_tables=frozenset({"efm_versions", "fact_store_versions"}),
        model_raw=raw, model_read_error=None, provenance_files=provenance_files(),
        fact_codes=frozenset(), known_metric_ids=METRIC_IDS, sales_go_ahead_years=frozenset(),
    )


def with_doc(ev: Evidence, change: Callable[[dict[str, Any]], None], *, reseal: bool = True) -> Evidence:
    """Change the model file. reseal=True records the new fingerprint as the locked one (a different but
    self-consistent model); reseal=False leaves the recorded fingerprint, i.e. the stored file changed."""
    doc = contract.parse_strict(ev.model_raw)
    doc.pop("efm_sha256")
    change(doc)
    doc["efm_sha256"] = ""
    sealed, raw, sha = seal(doc)
    if not reseal:
        return replace(ev, model_raw=raw)
    return replace(ev, model_raw=raw, models=(replace(ev.models[0], sha256=bytes.fromhex(sha)),))
