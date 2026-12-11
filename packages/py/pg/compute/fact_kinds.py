"""The five owner-approved fact kinds of group A (04 §8; owner 2026-10-24, `build/reports/groupA-fact-kinds-draft.md`):
`facility`, `repayment_schedule`, `segment`, `payment_terms`, `main_material`. Read once by shared code, checked, and
handed to the engines as plain values; the engines never read the fact file themselves.

A fact counts when it is active and recorded by a person (`recorded_by` set), as for every number-changing kind. Its
party (lender, customer or supplier) is stored by name, because facts belong to the client and outlive a job while
party keys are given per job: the name is normalised as step 7 normalises names and matched to this job's party key
(`step7/names.json`). A fact that fails a check is never used and is listed in `problems` with the reason; two facts
that say different things about the same thing are both left unused (nothing is picked), as for the owner's formula.
Every amount and day count is an exact decimal string, never a float.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pg.labels.names import normalise
from pg.labels.registry import load_labels

KINDS = ("facility", "repayment_schedule", "segment", "payment_terms", "main_material")
ALL_CUSTOMERS = "all_customers"   # payment_terms subject: the owner's terms for customers as a whole (owner 2026-11-24)
FACILITY_TYPES = ("term_loan", "line_of_credit", "packing_credit")
_AMOUNT = re.compile(r"^-?\d+(\.\d+)?$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _amount(v: Any) -> str | None:
    """An exact decimal string as written (no grouping, no float), or None."""
    if not isinstance(v, str) or not _AMOUNT.match(v):
        return None
    try:
        return str(Decimal(v))
    except InvalidOperation:
        return None


def _date(v: Any) -> str | None:
    if not isinstance(v, str):
        return None
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        return None


def read(job_dir: Path) -> dict[str, Any]:
    """{"facilities", "schedules", "segments", "payment_terms", "customer_terms", "main_material", "problems"} for this
    job. `customer_terms` is {"fact_id", "days", "tag": "A"} (the owner's stated terms for all customers) or None."""
    facts_path, names_path = job_dir / "facts.json", job_dir / "step7" / "names.json"
    facts = json.loads(facts_path.read_text(encoding="utf-8")) if facts_path.exists() else []
    names = json.loads(names_path.read_text(encoding="utf-8")) if names_path.exists() else []
    reg = load_labels()
    key_of = {n["normalised"]: n["party_key"] for n in names}
    out: dict[str, Any] = {"facilities": [], "schedules": [], "segments": {}, "payment_terms": {},
                           "customer_terms": None, "main_material": None, "problems": []}

    def bad(f: dict, why: str) -> None:
        out["problems"].append({"fact_id": f.get("fact_id"), "kind": f.get("kind"), "problem": why})

    def party(f: dict, name: Any) -> str | None:
        if not isinstance(name, str) or not name.strip():
            bad(f, "no party named")
            return None
        pk = key_of.get(normalise(name, reg))
        if pk is None:
            bad(f, f"no party named {name!r} in this job")
        return pk

    materials: list[dict] = []
    from pg.core.registry import settings
    allowed_segments = set(settings()["segments"]["names"])
    live = [f for f in facts if f.get("kind") in KINDS and f.get("status") == "active" and f.get("recorded_by")]
    for f in sorted(live, key=lambda f: f.get("fact_id") or ""):
        v = (f.get("value") or {}).get("v")
        kind = f["kind"]
        if kind == "facility":
            if not isinstance(v, dict):
                bad(f, "the value is not a facility")
                continue
            pk = party(f, f.get("subject"))
            limit = _amount((v.get("sanctioned_limit") or {}).get("amount"))
            cur = (v.get("sanctioned_limit") or {}).get("currency")
            checks = [(isinstance(v.get("facility_id"), str) and v["facility_id"].strip(), "no facility name"),
                      (v.get("facility_type") in FACILITY_TYPES, "the facility type is not one of the list"),
                      (limit is not None, "the sanctioned limit is not an exact amount"),
                      (isinstance(cur, str) and _CURRENCY.match(cur), "the currency is not a three-letter code"),
                      (_date(v.get("as_at")), "the as-at date is not a date")]
            why = next((w for ok, w in checks if not ok), None)
            if why:
                bad(f, why)
            if why or pk is None:
                continue
            out["facilities"].append({"fact_id": f["fact_id"], "party_key": pk, "facility_id": v["facility_id"].strip(),
                                      "facility_type": v["facility_type"], "limit": limit, "currency": cur,
                                      "as_at": _date(v["as_at"]), "narration_ref": (v.get("narration_ref") or "").strip(),
                                      # part B2 (owner 2026-10-26): the printed name of a loan ledger a person linked
                                      "loan_ledger": (v.get("loan_ledger") or "").strip()
                                      if isinstance(v.get("loan_ledger"), str) else ""})
        elif kind == "repayment_schedule":
            lender, _, fid = (f.get("subject") or "").partition("/")
            pk = party(f, lender)
            rows, why = [], None
            if not isinstance(v, list) or not v:
                why = "the schedule has no rows"
            else:
                for n, r in enumerate(v, start=1):
                    due, pri = _date((r or {}).get("due_date")), _amount((r or {}).get("principal"))
                    intr = (r or {}).get("interest")
                    intr = "" if intr in (None, "") else _amount(intr)
                    cur = (r or {}).get("currency")
                    if not due or pri is None or intr is None or not (isinstance(cur, str) and _CURRENCY.match(cur)):
                        why = f"row {n} needs a due date, an exact principal, an exact or empty interest and a currency"
                        break
                    rows.append({"due_date": due, "principal": pri, "interest": intr, "currency": cur})
            if why:
                bad(f, why)
            if why or pk is None:
                continue
            out["schedules"].append({"fact_id": f["fact_id"], "party_key": pk, "facility_id": fid.strip() or None,
                                     "rows": sorted(rows, key=lambda r: r["due_date"])})
        elif kind == "segment":
            pk = party(f, f.get("subject"))
            if not isinstance(v, str) or not v.strip():
                bad(f, "no segment named")
                continue
            if v.strip() not in allowed_segments:   # owner 2026-10-24: names from the registry list (part A4)
                bad(f, f"{v.strip()!r} is not on the segment list")
                continue
            if pk is not None:
                out["segments"].setdefault(pk, []).append({"fact_id": f["fact_id"], "segment": v.strip()})
        elif kind == "payment_terms":
            everyone = f.get("subject") == ALL_CUSTOMERS
            pk = ALL_CUSTOMERS if everyone else party(f, f.get("subject"))
            days = _amount(v)
            if days is None or "." in days or Decimal(days) < 0:
                bad(f, "the terms are not a whole number of days")
                continue
            if pk is not None:
                out["payment_terms"].setdefault(pk, []).append({"fact_id": f["fact_id"], "days": days})
        elif kind == "main_material":
            if not isinstance(v, dict) or not isinstance(v.get("unit"), str) or not v["unit"].strip():
                bad(f, "no unit named")
                continue
            sups = v.get("suppliers") or []
            if not sups:
                bad(f, "no supplier named")
                continue
            pks = [party(f, s) for s in sups]
            if None in pks:
                continue
            materials.append({"fact_id": f["fact_id"], "unit": v["unit"].strip(), "suppliers": sorted(set(pks)),
                              "line_text": (v.get("line_text") or "").strip()})
    if len(materials) == 1:
        out["main_material"] = materials[0]
    for m in materials if len(materials) > 1 else []:
        out["problems"].append({"fact_id": m["fact_id"], "kind": "main_material",
                                "problem": "two active main-material facts: neither is used"})

    # two facts that say different things about the same thing: neither is used (nothing is picked)
    for key in ("segments", "payment_terms"):
        field = "segment" if key == "segments" else "days"
        settled = {}
        for pk, items in sorted(out[key].items()):
            if len({i[field] for i in items}) > 1:
                for i in items:
                    out["problems"].append({"fact_id": i["fact_id"], "kind": key,
                                            "problem": f"two active facts give {pk} different values: neither is used"})
                continue
            settled[pk] = {"fact_id": items[0]["fact_id"], field: items[0][field]}
        out[key] = settled
    terms = out["payment_terms"].pop(ALL_CUSTOMERS, None)     # never one of the suppliers' terms
    out["customer_terms"] = None if terms is None else dict(terms, tag="A")
    seen: dict[tuple, list[dict]] = {}
    for fac in out["facilities"]:
        seen.setdefault((fac["party_key"], fac["facility_id"]), []).append(fac)
    out["facilities"] = []
    for (pk, fid), items in sorted(seen.items()):
        if len(items) > 1:
            for i in items:
                out["problems"].append({"fact_id": i["fact_id"], "kind": "facility",
                                        "problem": f"two active facts describe facility {fid} of {pk}: neither is used"})
            continue
        out["facilities"].append(items[0])
    sched: dict[tuple, list[dict]] = {}
    for s in out["schedules"]:
        sched.setdefault((s["party_key"], s["facility_id"]), []).append(s)
    out["schedules"] = []
    for (pk, fid), items in sorted(sched.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        if len(items) > 1:
            for i in items:
                out["problems"].append({"fact_id": i["fact_id"], "kind": "repayment_schedule",
                                        "problem": f"two active schedules for {pk}{' ' + fid if fid else ''}: neither is used"})
            continue
        out["schedules"].append(items[0])
    out["problems"].sort(key=lambda p: (p["fact_id"] or "", p["problem"]))
    return out


def facility_lines(inputs, facilities: list[dict[str, Any]]) -> dict[str, Any]:
    """Which bank lines belong to a split-off facility (part A2; owner 2026-10-24). A lender with facility facts keeps
    every line on its main facility (its party key) unless the line's narration contains exactly one of its facts'
    narration texts (case ignored); a line containing two is left on the main facility and listed (`two_matches`).
    Returns {"by_record": {record id: "<party key>/<facility name>"}, "two_matches": [record ids]}."""
    from pg.freeze.store import read_records
    refs: dict[str, list[tuple[str, str]]] = {}
    for fac in facilities:
        if fac["narration_ref"]:
            refs.setdefault(fac["party_key"], []).append((fac["narration_ref"].lower(), fac["facility_id"]))
    out: dict[str, Any] = {"by_record": {}, "two_matches": []}
    if not refs:
        return out
    import pyarrow.parquet as pq
    party_of = {r["record_id"]: r["party_key"] for r in pq.read_table(
        inputs.labels_path, columns=["record_id", "party_key"]).to_pylist()}
    for f in inputs.manifest["files"]:
        if f["doc_type"] not in ("bank_statement", "account_ledger"):
            continue
        for r in read_records(inputs.fact_store_dir / "records" / f"{f['file_id']}.parquet"):
            pk = party_of.get(r["record_id"])
            if pk not in refs:
                continue
            text = " ".join(x for x in (r.get("description"), r.get("party")) if x).lower()
            hits = sorted({fid for ref, fid in refs[pk] if ref in text})
            if len(hits) == 1:
                out["by_record"][r["record_id"]] = f"{pk}/{hits[0]}"
            elif len(hits) > 1:
                out["two_matches"].append(r["record_id"])
    out["two_matches"].sort()
    return dict(out, by_record=dict(sorted(out["by_record"].items())))


LOAN_CLASSES = ("loans", "packing_credit_loan")


def loan_links(inputs, facilities: list[dict[str, Any]]) -> dict[str, Any]:
    """Part B2 (owner 2026-10-26/27; contract v26 §2): which account ledgers a person linked to which facility (the
    facility fact's `loan_ledger`, a printed ledger name; its `facility_id` is the lender statements' `facility_ref`).
    A link is used only when the name matches at least one account ledger (by its printed name, normalised as step 7
    does), every such ledger is classed as a loan (`loans` or `packing_credit_loan`), the ledger is linked to one
    facility only and the facility to one ledger name only; otherwise it is listed in `problems` with the reason and
    nothing is linked (nothing is matched automatically). Returns {"by_facility": {facility_ref: [file ids]},
    "problems": [...]}."""
    import pyarrow.parquet as pq
    reg = load_labels()
    out: dict[str, Any] = {"by_facility": {}, "problems": []}
    linked = [f for f in facilities if f["loan_ledger"]]
    if not linked:
        return out
    ledgers: dict[str, list[str]] = {}
    for f in inputs.manifest["files"]:
        name = ((f.get("controls") or {}).get("ledger_name") or {}).get("printed")
        if f["doc_type"] == "account_ledger" and isinstance(name, str):
            ledgers.setdefault(normalise(name, reg), []).append(f["file_id"])
    table = pq.read_table(inputs.labels_path)
    cls = {}
    if "account_class" in table.column_names:
        for r in table.select(["file_id", "account_class"]).to_pylist():
            cls.setdefault(r["file_id"], set()).add(r["account_class"])
    candidates = []
    for fac in linked:
        files = sorted(ledgers.get(normalise(fac["loan_ledger"], reg), []))
        if not files:
            out["problems"].append({"fact_id": fac["fact_id"], "kind": "facility",
                                    "problem": f"no account ledger named {fac['loan_ledger']!r} in this job"})
            continue
        if any(not cls.get(fid) or not cls[fid] <= set(LOAN_CLASSES) for fid in files):
            out["problems"].append({"fact_id": fac["fact_id"], "kind": "facility",
                                    "problem": f"the ledger {fac['loan_ledger']!r} is not classed as a loan"})
            continue
        candidates.append((fac, files))
    by_ref: dict[str, set] = {}
    by_file: dict[str, set] = {}
    for fac, files in candidates:
        by_ref.setdefault(fac["facility_id"], set()).add(tuple(files))
        for fid in files:
            by_file.setdefault(fid, set()).add(fac["facility_id"])
    for fac, files in candidates:
        if len(by_ref[fac["facility_id"]]) > 1:
            why = f"facility {fac['facility_id']} is linked to two ledgers: neither is used"
        elif any(len(by_file[fid]) > 1 for fid in files):
            why = f"the ledger {fac['loan_ledger']!r} is linked to two facilities: neither is used"
        else:
            out["by_facility"][fac["facility_id"]] = files
            continue
        out["problems"].append({"fact_id": fac["fact_id"], "kind": "facility", "problem": why})
    out["problems"].sort(key=lambda p: (p["fact_id"] or "", p["problem"]))
    out["by_facility"] = dict(sorted(out["by_facility"].items()))
    return out


INSTALMENTS = "instalments"
ALL_DATES = ("0001-01-01", "9999-12-31")


def instalments(job_dir: Path, inputs) -> dict[str, Any]:
    """Part B3 (owner 2026-10-27; 11 §3.6 D-1, PR-03; contract v27 §2): the parties whose equal payments are agreed
    instalments: active, person-recorded `classification` facts whose value is `instalments`, the subject the party's
    name (matched to this job's party key as for the other kinds), for the periods in `scope.periods` (every period
    when empty). A fact naming no party of this job, or a period id that is not one of this client's, is never used
    and is listed with the reason. Returns {"by_party": {party key: [[start, end] ISO]}, "problems": [...]}."""
    facts_path, names_path = job_dir / "facts.json", job_dir / "step7" / "names.json"
    facts = json.loads(facts_path.read_text(encoding="utf-8")) if facts_path.exists() else []
    names = json.loads(names_path.read_text(encoding="utf-8")) if names_path.exists() else []
    reg = load_labels()
    key_of = {n["normalised"]: n["party_key"] for n in names}
    out: dict[str, Any] = {"by_party": {}, "problems": []}
    for f in sorted(facts, key=lambda f: f.get("fact_id") or ""):
        if not (f.get("kind") == "classification" and f.get("status") == "active" and f.get("recorded_by")
                and (f.get("value") or {}).get("v") == INSTALMENTS):
            continue
        name = f.get("subject")
        pk = key_of.get(normalise(name, reg)) if isinstance(name, str) and name.strip() else None
        if pk is None:
            out["problems"].append({"fact_id": f["fact_id"], "kind": "classification",
                                    "problem": f"no party named {name!r} in this job"})
            continue
        periods = (f.get("scope") or {}).get("periods") or []
        spans = []
        try:
            for pid in periods:
                a, b = inputs.period_range(pid)
                spans.append([a.isoformat(), b.isoformat()])
        except (ValueError, KeyError):
            out["problems"].append({"fact_id": f["fact_id"], "kind": "classification",
                                    "problem": f"a period in {periods!r} is not one of this client's periods"})
            continue
        out["by_party"].setdefault(pk, []).extend(spans or [list(ALL_DATES)])
    out["by_party"] = {pk: sorted({tuple(s) for s in v}) for pk, v in sorted(out["by_party"].items())}
    out["by_party"] = {pk: [list(s) for s in v] for pk, v in out["by_party"].items()}
    return out
