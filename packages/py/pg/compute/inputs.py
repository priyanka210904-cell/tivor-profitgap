"""Everything a compute engine is given (CONTRACT.md §2). Both engines receive the same EngineInputs.

    from pg.compute.inputs import load_inputs
    inputs = load_inputs(job_dir)          # job_dir holds job.json, step6/fact_store/v<n>/, step7/labels.parquet
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from pg.compute.registry import MetricRegistry, load_metrics
from pg.core import canonical
from pg.core.decimal_ctx import D
from pg.core.periods import Calendar, calendar_of, fiscal_years, job_periods, resolve
from pg.core.registry import settings
from pg.labels.registry import load_labels


@dataclass(frozen=True)
class MatchingSettings:
    exact_days_before_invoice: int
    exact_days_after_invoice: int
    tolerance_share: Any            # Decimal
    tolerance_days_before_invoice: int
    tolerance_days_after_invoice: int
    max_invoices_per_receipt: int
    max_candidates: int


@dataclass
class EngineInputs:
    job_id: str
    calendar: Calendar
    currency: str
    periods: list[str]                     # scalar metric periods: each FY, its quarters, ALL
    table_periods: list[str]               # each FY, then ALL
    all_range: tuple[date, date]           # first FY start .. last FY end
    fact_store_dir: Path                   # records/<file_id>.parquet + manifest.json
    manifest: dict[str, Any]
    labels_path: Path                      # step-7 output, one row per frozen record
    labels_sha256: str
    registry: MetricRegistry
    label_flags: dict[str, dict[str, str]]  # category -> {"operating": "yes"|"no", "variable": ..., "sensitive": ...}
    matching: MatchingSettings
    # contract v8 (§2, §4.1): sub-step 8a's code-checked list and a person's choices for ambiguous payments
    accepted_matches: list[dict[str, Any]] = field(default_factory=list)
    pinned_matches: list[dict[str, Any]] = field(default_factory=list)
    # contract v12 (§2): fiscal years proven complete by step 1's coverage evidence, per metric a sum_full_years names
    full_years: dict[str, list[str]] = field(default_factory=dict)
    # contract v14 (§2): the client's own P/L formula, read once from the facts by shared code
    owner_formula: dict[str, Any] = field(default_factory=lambda: {"state": "none"})
    # contract v17 (§2): unit ids of printed units and the read units_from_text, from shared code
    units: dict[str, Any] = field(default_factory=lambda: {"unit_names": {}, "units_text": {}})
    # contract v20 (§2): the packing-credit lenders' party keys, from shared code
    facilities: dict[str, Any] = field(default_factory=lambda: {"packing_credit": []})
    # contract v21 (§2): the checked facility facts and the bank lines split off to a facility, from shared code
    facility_facts: list[dict[str, Any]] = field(default_factory=list)
    facility_lines: dict[str, Any] = field(default_factory=lambda: {"by_record": {}, "two_matches": []})
    # contract v22 (§2): the checked repayment schedules, from shared code
    schedules: list[dict[str, Any]] = field(default_factory=list)
    # contract v23 (§2): each customer's segment, and the receivable age bands
    segments: dict[str, str] = field(default_factory=dict)
    receivable_age_bands: list[int] = field(default_factory=lambda: [30, 60, 90])
    # contract v24 (§2): each supplier's payment terms in days, from shared code
    payment_terms: dict[str, int] = field(default_factory=dict)
    # contract v25 (§2): the main raw material (unit as a unit id), or None
    main_material: dict[str, Any] | None = None
    # contract v26 (§2): the loan ledgers a person linked to a facility, from shared code
    loan_links: dict[str, Any] = field(default_factory=lambda: {"by_facility": {}, "problems": []})
    # contract v27 (§2): the parties whose equal payments are agreed instalments, with their date spans
    instalments: dict[str, Any] = field(default_factory=lambda: {"by_party": {}, "problems": []})
    # contract v30 (§2): each P&L file's month-end per printed period column (ISO), or None when it is not by month
    pl_months: dict[str, list[str] | None] = field(default_factory=dict)
    # v34 (choice A4b): {ageing file id: {printed bucket: band name or ""}}, from shared code (pg.compute.age_bands)
    age_bands: dict[str, dict[str, str]] = field(default_factory=dict)
    # v35 (§2.2 point 4): {ageing record id: "yes" | "no" | ""}, band wholly past the party's terms (pg.compute.past_terms)
    ageing_past_terms: dict[str, str] = field(default_factory=dict)
    # v36 (§2.3): {total name: {period's last day: {file_id: exact value}}}, audited statements (pg.compute.fs_totals)
    fs_totals: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    # v39 (§2): every calendar month of the files' dates, and the metrics also computed for each of them (shared code
    # pg.compute.month_metrics: those a forecast series or a radar rule reads by month)
    month_periods: list[str] = field(default_factory=list)
    month_metrics: list[str] = field(default_factory=list)

    def period_range(self, period_id: str) -> tuple[date, date]:
        return resolve(self.calendar, period_id, self.all_range)


def latest_fact_store(job_dir: Path) -> Path:
    versions = sorted((job_dir / "step6" / "fact_store").glob("v*"), key=lambda p: int(p.name[1:]))
    if not versions:
        raise FileNotFoundError(f"no frozen data under {job_dir / 'step6' / 'fact_store'} (run step 6 first)")
    return versions[-1]


def labels_digest(path: Path) -> str:
    rows = sorted(pq.read_table(path).to_pylist(), key=lambda r: r["record_id"])
    return canonical.digest(rows)


RATE_PREFIX = "sales_rate:"   # client_facts subject: sales_rate:<file_id>:<currency>


def with_person_rates(manifest: dict, job_dir: Path, job: dict) -> dict:
    """A sales register that prints its converted totals but not its rates (the rate is only inside a formula, e.g.
    =E51*90) gets the rates a named person recorded for this job and file (client_facts kind `rate`, subject
    `sales_rate:<file_id>:<currency>`; pg.facts.record_rate). Both engines read rates only from the manifest, so they
    get the same ones. A file whose reading has a printed conversion keeps it. The frozen store is never changed:
    this is the in-memory manifest only (2026-11-18, MVP demo; contract v32 extension, owner to confirm)."""
    path = job_dir / "facts.json"
    if not path.exists():
        return manifest
    rates: dict[str, dict[str, str]] = {}
    for f in canonical.read(path):
        if (f.get("kind") == "rate" and f.get("status") == "active" and f.get("recorded_by")
                and f.get("job_id") == job["job_id"] and str(f.get("subject", "")).startswith(RATE_PREFIX)):
            _, file_id, cur = f["subject"].split(":", 2)
            rates.setdefault(file_id, {})[cur] = str((f.get("value") or {}).get("v"))
    if not rates:
        return manifest
    files = []
    for f in manifest["files"]:
        conv = (f.get("controls") or {}).get("conversion") or {}
        if f["doc_type"] == "sales_register" and f["file_id"] in rates and conv.get("to") != job["currency"]:
            controls = dict(f.get("controls") or {})
            controls["conversion"] = {"to": job["currency"], "rates": dict(sorted(rates[f["file_id"]].items())),
                                      "source": "person_recorded_rate"}
            f = {**f, "controls": controls}
        files.append(f)
    return {**manifest, "files": files}


def load_inputs(job_dir: Path, registry_dir: Path | None = None) -> EngineInputs:
    job = canonical.read(job_dir / "job.json")
    cal = calendar_of(job)   # with the client's 52/53-week rule when job.json has one
    store = latest_fact_store(job_dir)
    manifest = with_person_rates(canonical.read(store / "manifest.json"), job_dir, job)
    dated = [f for f in manifest["files"] if f["period_start"]]   # a trial balance has no dates (04 §6.3)
    first = min(date.fromisoformat(f["period_start"]) for f in dated)
    last = max(date.fromisoformat(f["period_end"]) for f in dated)
    fys = fiscal_years(cal, first, last)
    all_range = (resolve(cal, fys[0])[0], resolve(cal, fys[-1])[1])
    s = settings(registry_dir)["matching"]
    labels_path = job_dir / "step7" / "labels.parquet"
    step8a = job_dir / "step8a"
    accepted = canonical.read(step8a / "accepted_matches.json")["matches"] if (step8a / "accepted_matches.json").exists() else []
    pinned = canonical.read(step8a / "pinned_matches.json")["pins"] if (step8a / "pinned_matches.json").exists() else []
    inputs = EngineInputs(
        job_id=job["job_id"], calendar=cal, currency=job["currency"],
        periods=job_periods(cal, first, last), table_periods=fys + ["ALL"], all_range=all_range,
        fact_store_dir=store, manifest=manifest, labels_path=labels_path, labels_sha256=labels_digest(labels_path),
        registry=load_metrics(registry_dir), label_flags=load_labels(registry_dir).flags(),
        matching=MatchingSettings(
            exact_days_before_invoice=int(s["exact_days_before_invoice"]),
            exact_days_after_invoice=int(s["exact_days_after_invoice"]),
            tolerance_share=D(s["tolerance_share"]),
            tolerance_days_before_invoice=int(s["tolerance_days_before_invoice"]),
            tolerance_days_after_invoice=int(s["tolerance_days_after_invoice"]),
            max_invoices_per_receipt=int(s["max_invoices_per_receipt"]),
            max_candidates=int(s["max_candidates"])),
        accepted_matches=accepted, pinned_matches=pinned,
    )
    from pg.compute.month_metrics import month_metrics, month_periods
    inputs.month_periods = month_periods(first, last)
    inputs.month_metrics = month_metrics(inputs.registry, registry_dir)
    from dataclasses import replace
    from pg.compute import coverage
    from pg.compute.formula import walk
    named = sorted({n["args"][0]["id"] for md in inputs.registry.metrics.values() for n in walk(md.ast)
                    if n.get("op") == "func" and n.get("fn") == "sum_full_years"})
    evidence = coverage.read_evidence(job_dir)
    from pg.compute import age_bands, fact_kinds, facilities, fs_totals, owner_formula, past_terms, pl_months, units
    from pg.freeze.store import read_records
    group_a = fact_kinds.read(job_dir)
    edges = [int(d) for d in settings()["receivable_age_bands"]]
    ageing = {f["file_id"]: read_records(store / "records" / f"{f['file_id']}.parquet")
              for f in manifest["files"] if f["doc_type"] == "ageing"}
    bands = age_bands.read({fid: [r["bucket"] for r in recs] for fid, recs in ageing.items()}, edges)
    label_rows = pq.read_table(labels_path).to_pylist()
    party_of = {r["record_id"]: r["party_key"] or "" for r in label_rows} if ageing else {}
    feeding = {r["file_id"] for r in label_rows if r.get("feeds", "yes") != "no"}   # v6: a file all `no` is not used
    terms = {pk: int(v["days"]) for pk, v in group_a["payment_terms"].items()}
    return replace(inputs, full_years={m: coverage.full_years(inputs, evidence, m) for m in named},
                   owner_formula=owner_formula.read(job_dir, inputs.registry), units=units.read(inputs),
                   facilities=facilities.read(job_dir, inputs),
                   facility_facts=group_a["facilities"],
                   facility_lines=fact_kinds.facility_lines(inputs, group_a["facilities"]),
                   schedules=group_a["schedules"],
                   segments={pk: v["segment"] for pk, v in group_a["segments"].items()},
                   receivable_age_bands=[int(d) for d in settings()["receivable_age_bands"]],
                   payment_terms={pk: int(v["days"]) for pk, v in group_a["payment_terms"].items()},
                   main_material=None if group_a["main_material"] is None else dict(
                       group_a["main_material"], unit=units.unit_id(group_a["main_material"]["unit"])),
                   loan_links=fact_kinds.loan_links(inputs, group_a["facilities"]),
                   instalments=fact_kinds.instalments(job_dir, inputs),
                   pl_months=pl_months.read(manifest),
                   age_bands=bands,
                   ageing_past_terms=past_terms.read(
                       ((r["record_id"], party_of.get(r["record_id"], ""), bands[fid].get(r["bucket"], ""))
                        for fid, recs in ageing.items() for r in recs), terms),
                   fs_totals=fs_totals.read(manifest, feeding))
