"""Build the locked financial model (EFM) from the output both engines agreed on (04-PIPELINE.md §10.3, §10.4, §7.3).

- `compare(p1, p2)`: canonical bytes must be equal (R-036); otherwise a list of the first differences.
- `build_efm(...)`: every figure with its status, V/D/A tag, provenance and dependencies; hashed (D-34).
- `write_record_tables(...)`: every field of every frozen record reaches the model, plus its label and match
  (04 §10.4 rule 7, E2E C1); `record_schema.json` is generated from the same column list.
"""

from __future__ import annotations

import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from pg.compute import change_breakdown, margin_ladder, named_people, related_party_verdict, sources_uses
from pg.compute.formula import metric_refs, walk
from pg.compute.registry import MetricRegistry
from pg.core import canonical
from pg.core.registry import ROOT

STATUS_ORDER = ["verified", "single_source", "repaired", "derived", "unproven", "assumption", "projection", "not_measurable"]
LABEL_COLUMNS = ["party_key", "category", "label_source", "tag", "hold", "account_class", "as_at", "feeds", "bank_account",
                 "matched"]


def compare(p1: dict, p2: dict, limit: int = 50) -> dict[str, Any]:
    b1, b2 = canonical.dumps(p1), canonical.dumps(p2)
    result = {"engines_equal": b1 == b2, "engine_py_sha256": canonical.sha256_hex(b1),
              "engine_sql_sha256": canonical.sha256_hex(b2), "differences": []}
    if b1 == b2:
        return result
    diffs = result["differences"]
    for key in sorted(set(p1) | set(p2)):
        if key in ("metrics", "tables", "matching"):
            continue
        if p1.get(key) != p2.get(key):
            diffs.append({"where": key, "engine_py": p1.get(key), "engine_sql": p2.get(key)})
    m1 = {(m["id"], m["period"]): m for m in p1.get("metrics", [])}
    m2 = {(m["id"], m["period"]): m for m in p2.get("metrics", [])}
    for k in sorted(set(m1) | set(m2)):
        if m1.get(k) != m2.get(k):
            diffs.append({"where": f"metric {k[0]}@{k[1]}", "engine_py": m1.get(k), "engine_sql": m2.get(k)})
    for tid in sorted(set(p1.get("tables", {})) | set(p2.get("tables", {}))):
        t1, t2 = p1.get("tables", {}).get(tid), p2.get("tables", {}).get(tid)
        if t1 != t2:
            for per in sorted(set(t1 or {}) | set(t2 or {})):
                if (t1 or {}).get(per) != (t2 or {}).get(per):
                    diffs.append({"where": f"table {tid}@{per}", "engine_py": (t1 or {}).get(per),
                                  "engine_sql": (t2 or {}).get(per)})
    if p1.get("matching") != p2.get("matching"):
        a, b = p1.get("matching", {}), p2.get("matching", {})
        for part in ("matches", "unmatched_receipts", "open_invoices"):
            if a.get(part) != b.get(part):
                diffs.append({"where": f"matching.{part}", "engine_py_count": len(a.get(part, [])),
                              "engine_sql_count": len(b.get(part, [])),
                              "first_difference": next(((x, y) for x, y in zip(a.get(part, []), b.get(part, [])) if x != y), None)})
    result["differences"] = diffs[:limit]
    result["difference_count"] = len(diffs)
    return result


CODE_DIR = "packages/py"   # the code that builds the model (both engines, the EFM builder, steps 6-8)


def _code_content_sha(code_dir: Path) -> str:
    """SHA-256 over every Python file under `code_dir` (path + content; line endings normalised so the same code
    gives the same value on Windows and Linux checkouts)."""
    parts = []
    for path in sorted(code_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        body = path.read_bytes().replace(b"\r\n", b"\n")
        parts.append([path.relative_to(code_dir).as_posix(), canonical.sha256_hex(body)])
    return canonical.digest(parts)


def code_fingerprint(root: Path = ROOT) -> str:
    """`built_from.code_sha` (04 §10.3): the git commit the model was built with.

    When the code under `packages/py` differs from that commit (edited, deleted or new files), the value becomes
    `<commit>+dirty.<content sha>`, so a model built from uncommitted code never claims a commit it was not built
    from, and two different uncommitted versions never share a value. Without git it is `nogit.<content sha>`."""
    content = _code_content_sha(root / CODE_DIR)
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=10)
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "--", CODE_DIR],
                                cwd=root, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return f"nogit.{content}"
    sha = head.stdout.strip()
    if head.returncode != 0 or status.returncode != 0 or not sha:
        return f"nogit.{content}"
    return sha if not status.stdout.strip() else f"{sha}+dirty.{content}"


def _is_derived(ast: dict) -> bool:
    return any(n["op"] in ("metric", "div") or (n["op"] == "func" and n["fn"] == "ratio") for n in walk(ast))


def _weakest(statuses: list[str]) -> str:
    return max(statuses, key=STATUS_ORDER.index)


def build_efm(*, version: int, job: dict, payload: dict, provenance: dict, registry: MetricRegistry,
              labels: dict[str, dict], manifest: dict, facts_sha: str, registry_sha: str, xtests: list[dict],
              engine_payload_sha: str, period_range, deferred_receipts: dict | None = None,
              proposed_links: dict | None = None, coverage_notes: dict | None = None,
              owner_formula: dict | None = None, label_questions: dict[str, str] | None = None,
              facility_two_matches: list[str] | None = None, industry_config: str = "none",
              loan_link_problems: list[dict] | None = None, show_names: bool = False,
              people_paid: dict[str, dict[str, list[str]]] | None = None) -> dict[str, Any]:
    """`deferred_receipts`: record id -> date of every receipt whose warning-word question timed out (step 7).
    Owner decision 2026-10-15, X4 (b): only the figures that would change with the answer are assumptions, i.e. the
    figures whose formula counts matched receipts (`matched`), in the periods containing the receipt, and every figure
    derived from them (through `depends_on`, below).
    `proposed_links`: record id -> date of every receipt matched from an AI proposal no person confirmed (sub-step 8a,
    match `source = "proposal"`). Owner decision D10 (b), 2026-10-16: the amounts stay V; a figure that counts matched
    receipts (`matched`) in a period containing such a receipt is D ("worked out"), and the links are listed for
    sign-off (group 17) in the model's matching table.
    `owner_formula`: the client's own P/L formula as the engines read it (pg.compute.owner_formula; item 7.4): the
    figure that evaluates it depends on the fact and on the metrics its formula names, so it is tagged as worked out
    from them (D, owner's answer of 2026-10-23), or A when one of them is an assumption.
    `facility_two_matches`: bank lines whose narration matched two facilities of one lender (part A2): left on the
    lender's main facility and listed in the caveats for sign-off (owner, 2026-10-24).
    `label_questions`: party key -> step 7's label question id (part 4.6c: a payment to a person whose purpose is
    unknown links to its question in `payments_to_individuals`).
    `coverage_notes`: (metric id, period) -> the coverage note of the owner's decision on partial years (2026-10-23):
    every figure with a value that is not proven to be a full-year total carries it as `coverage_note`, and each
    distinct note is listed once in the model's `caveats` (the Data notes block shows them)."""
    trust = {f["file_id"]: f["trust"] for f in manifest["files"]}
    deferred_receipts = deferred_receipts or {}
    proposed_links = proposed_links or {}
    uses_matching = {mid for mid, md in registry.metrics.items() if any(n.get("field") == "matched" for n in walk(md.ast))}
    # contract v26 (part B2, owner 2026-10-27): a balance owed read from a linked loan ledger is worked out (D)
    uses_balance_owed = {mid for mid, md in registry.metrics.items()
                         if any(n.get("op") == "func" and n.get("fn") == "balance_owed" for n in walk(md.ast))}
    # contract v28: a bank balance worked out from a statement's printed opening plus its lines (no running balance)
    uses_bank_balance = {mid for mid, md in registry.metrics.items()
                         if any(n.get("op") == "func" and n.get("fn") in ("opening_balance", "closing_balance")
                                for n in walk(md.ast))}
    derived_balances = list(payload.get("derived_balance_files", []))

    def covering_files(kinds: list[str], period: str) -> set[str]:
        """Files of the required kinds that cover the period: a figure with no lines still rests on them."""
        start, end = period_range(period)
        return {f["file_id"] for f in manifest["files"] if f["doc_type"] in kinds and f["period_start"]
                and f["period_start"] <= end.isoformat() and f["period_end"] >= start.isoformat()}
    figures: dict[tuple[str, str], dict] = {}
    by_key = {(m["id"], m["period"]): m for m in payload["metrics"]}
    months = list(payload.get("month_periods", []))   # contract v39 §2: only the month metrics carry them
    for mid in registry.order:                       # dependencies first
        md = registry.metrics[mid]
        for period in payload["periods"] + [p for p in months if (mid, p) in by_key]:
            m = by_key[(mid, period)]
            recs = provenance.get((mid, period), [])
            refs = set(metric_refs(md.ast))
            facts_used: set[str] = set()
            if any(n["op"] == "func" and n["fn"] == "owner_formula" for n in walk(md.ast)) and owner_formula \
                    and owner_formula.get("state") == "ok":
                refs |= metric_refs(owner_formula["ast"])
                facts_used.add(f"fact:{owner_formula['fact_id']}")
            fig = {"id": mid, "period": period, "type": md.type, "value": m["value"], "display_name": md.raw["display_name"],
                   # 04 §10.3: files and facts are prefixed, a figure it rests on is its bare metric id (owner, 2026-10-21)
                   "depends_on": sorted({f"file:{labels[r]['file_id']}" for r in recs} | refs | facts_used),
                   # 04 §10.3: one source-reference file per figure, next to the model (prov_files writes it)
                   "provenance": {"query_id": f"q_{mid}", "record_count": m["record_count"],
                                  "locators_ref": prov_ref(version, mid, period)}}
            if m["status"] == "not_measurable":
                text = md.raw.get("if_negative") if m["reason"] == "numerator_negative" else None
                fig.update(status="not_measurable", tag=None, reason=m["reason"],
                           if_missing=text or md.raw["if_missing"])
            else:
                assumed = any(labels[r]["tag"] == "A" for r in recs)
                files = {labels[r]["file_id"] for r in recs} | covering_files(md.sources_required, period)
                if _is_derived(md.ast) or facts_used:
                    deps = [figures[(x, period)]["status"] for x in refs if (x, period) in figures]
                    status = "assumption" if assumed or "assumption" in deps else "derived"
                    tag = "A" if status == "assumption" else "D"
                else:
                    start, end = period_range(period)
                    held = sorted(rid for rid, d in deferred_receipts.items() if start <= d <= end) \
                        if mid in uses_matching else []
                    linked = sorted(rid for rid, d in proposed_links.items() if start <= d <= end)                         if mid in uses_matching else []
                    base = "single_source" if any(trust[f] == "single" for f in files) else "verified"
                    status, tag = ("assumption", "A") if assumed or held else                         (("derived", "D") if linked else (base, "V"))
                    if held:
                        fig["assumption_records"] = held
                    if linked:
                        fig["proposed_link_records"] = linked
                fig.update(status=status, tag=tag, reason=None)
                ledgers = sorted(fid for s in payload.get("debt_sources", {}).get(period, [])
                                 if s["source"] == "ledger" for fid in s["file_ids"]) if mid in uses_balance_owed else []
                if ledgers:
                    fig["loan_ledger_files"] = ledgers
                    if status != "assumption":
                        fig.update(status="derived", tag="D")
                if derived_balances and mid in uses_bank_balance:   # contract v28 §9 item 32
                    fig["derived_balance_files"] = derived_balances
                    if status != "assumption":
                        fig.update(status="derived", tag="D")
                if status == "single_source":
                    fig["note"] = "one source: send a second version to make it fully checked"
            note = (coverage_notes or {}).get((mid, period))
            if note and fig["status"] != "not_measurable":
                fig["coverage_note"] = note
            # 04 §10.2 (part 4.4b, owner 2026-10-24): units_sold carries "n of N invoices carry a quantity" (contract v18
            # quantity_coverage); revenue_per_unit is an assumption (A) when units are partial
            qc = payload.get("quantity_coverage", {}).get(period)
            if qc and fig["status"] != "not_measurable":
                if mid == "units_sold":
                    fig["quantity_note"] = f"{qc['with_quantity']} of {qc['invoices']} invoices carry a quantity"
                if mid == "revenue_per_unit" and qc["with_quantity"] < qc["invoices"]:
                    fig.update(status="assumption", tag="A",
                               assumption_reason="units are partial: not every invoice carries a quantity")
            figures[(mid, period)] = fig
    caveats = [{"kind": "coverage", "text": t}
               for t in sorted({f["coverage_note"] for f in figures.values() if "coverage_note" in f})]
    # R-103 (part B4, owner 2026-10-26): where the owner's own P/L differs from the standard margin before interest
    # for the same period, both figures are shown with a note; a note, never a block
    for period in payload["periods"]:
        own, std = figures.get(("owner_formula_result", period)), figures.get(("operating_margin", period))
        if own is None or std is None or "not_measurable" in (own["status"], std["status"]) \
                or Decimal(own["value"]) == Decimal(std["value"]):
            continue
        text = "The owner's own P/L differs from the standard margin before interest for this period; both are shown."
        own["conflict_note"] = {"kind": "differs_from_operating_margin", "operating_margin": std["value"], "text": text}
        caveats.append({"kind": "owner_formula_differs", "period": period, "owner_formula_result": own["value"],
                        "operating_margin": std["value"], "text": text})
    # X-21 (od-1203-6): an extra or missing pay run puts a required caveat on every payroll figure of that year
    from pg.xtests import PAY_RUN_CAVEAT
    for row in xtests:
        if row["id"] != "X-21" or row["result"] != "question":
            continue
        text = PAY_RUN_CAVEAT[row["detail"]["extra"]]
        hit = sorted(mid for (mid, per) in figures if per == row["period"]
                     and "payroll_register" in (registry.metrics[mid].sources_required if mid in registry.metrics else []))
        for mid in hit:
            figures[(mid, row["period"])]["pay_run_note"] = {"kind": "pay_run_count", "text": text}
        caveats.append({"kind": "pay_run_count", "period": row["period"], "metrics": hit, "text": text})
    for prob in loan_link_problems or []:   # part B2: a loan-ledger link that was refused, with the reason
        caveats.append({"kind": "loan_ledger_link", "fact_id": prob["fact_id"],
                        "text": f"A loan ledger link was not used: {prob['problem']}."})
    for t in payload.get("loan_ledger_ties", []):
        if not t["tied"]:
            caveats.append({"kind": "loan_ledger_tie", "facility_ref": t["facility_ref"],
                            "text": f"The loan ledger linked to {t['facility_ref']} does not match its lender statement, "
                                    "so it is not used."})
    if facility_two_matches:
        caveats.append({"kind": "facility_two_matches", "record_ids": sorted(facility_two_matches),
                        "text": "These loan lines name two facilities of one lender, so they stay on its main facility."})
    # daily_sales_party divides by every day of the period (owner, 2026-10-24), so each row carries the partial-year
    # note of the sales it divides (decision 7.2); the note is already in the caveats, from revenue_invoiced's figure
    tables = dict(payload["tables"])
    from pg.labels.registry import load_labels
    category_label = {k: c.label for k, c in load_labels().categories.items()}
    if "daily_sales_party" in tables:
        tables["daily_sales_party"] = {
            p: [dict(r, coverage_note=(coverage_notes or {}).get(("revenue_invoiced", p))) for r in rows]
            for p, rows in tables["daily_sales_party"].items()}
    body = {
        # 04 §10.3: the model names its job by the job code
        "efm_version": version, "job_id": job["job_code"],
        # industry_config "none" when the client's industry has no config file (owner, 2026-10-21); else
        # "<group>@<version>:<sha>" (04 §10.7; owner 2026-10-26: keyed by the industry pack id)
        "built_from": {"fact_store": f"fs-{manifest['version']}:{manifest['merkle_root']}", "fact_file": f"ff:{facts_sha}",
                       "registry": f"reg-{registry.status}:{registry_sha}", "industry_config": industry_config,
                       "labels": payload["labels"], "engines_agreed_payload": engine_payload_sha,
                       "code_sha": code_fingerprint(),
                       # sub-step 8a (spec C7 #29 §7.1): the accepted list this version was built with, when there is one
                       **({"accepted_matches": f"am:{payload['matching']['accepted_list_sha256']}"}
                          if payload["matching"].get("accepted_list_sha256") and proposed_links else {})},
        # 04 §10.3: the periods list names real periods; "ALL" (all years together) is implied, never listed
        "currency": job["currency"], "periods": [p for p in payload["periods"] if p != "ALL"] + months,
        "metrics": [figures[k] for k in sorted(figures)],
        # the matching summary is one of the model's tables (04 §10.3 defines no top-level key for it; owner, 2026-10-21)
        # 04 §10.2 `sources_uses`: built by shared code from the agreed tables and balances (item 7.6)
        "tables": dict(tables, sources_uses=sources_uses.build(payload),
                       margin_ladder=margin_ladder.build(payload),   # 04 §10.2 (audit fix 2)
                       change_breakdown=change_breakdown.build(payload),   # what moved each figure (2026-12-09)
                       related_party_verdict=related_party_verdict.build(payload),   # 04 §10.2 (part 4.3)
                       # 04 §10.2 / §19.2a, D-63 (part 4.6c): named only when confirmed not a person
                       payments_to_individuals=named_people.payments_to_individuals(
                           payload, labels, label_questions or {}, category_label, show_names=show_names,
                           people_paid=people_paid),
                       biggest_payments=named_people.biggest_payments(payload, category_label, show_names=show_names),
                       # 04 §10.2, computed by both engines (contract v17 §7; registry engine_tables, part 4.4)
                       **{t["id"]: payload[t["section"]] for t in registry.engine_tables.values()},
                       matching={"matches": len(payload["matching"]["matches"]),
                     "by_pass": {p: sum(1 for m in payload["matching"]["matches"] if m["pass"] == p)
                                 for p in ("exact", "tolerance", "partial")},
                     "unmatched_receipts": payload["matching"]["unmatched_receipts"],
                     "open_invoices": len(payload["matching"]["open_invoices"]),
                     # owner decision 7 (2026-10-15): payments the 12-invoice limit cut off; each is a question
                     "capped_receipts": payload["matching"].get("capped_receipts", []),
                     # sub-step 8a: matches from AI proposals no person confirmed, for sign-off group 17 (D10 (b))
                     **({"proposed_links": sorted(proposed_links)} if proposed_links else {}),
                     "ref": "engine_payload.json#matching"}),
        "xtests": xtests,
        "findings": [], "levers": [], "scenarios": [], "targets": [], "caveats": caveats, "facts_cited": [],
        "gate_deltas": [],
    }
    return dict(body, efm_sha256=canonical.digest(body))


def prov_ref(version: int, metric_id: str, period: str) -> str:
    """A figure's source-reference file, relative to the model's folder (04 §10.3 `locators_ref`). The version is in
    the path: every version's model sits in the one folder `…/efm/` (02 §5.1), so its files never overwrite another's."""
    return f"prov/v{version}/{metric_id}/{period}.json"


def prov_files(efm: dict, provenance: dict, labels: dict[str, dict], manifest: dict) -> dict[str, list[dict]]:
    """Every figure's source-reference file: one entry per record it sums, naming the record, its file and the
    fingerprint of the original file it was read from (the fact store's manifest), in record order. A figure with no
    records has an empty list."""
    sha = {f["file_id"]: f["source_sha256"] for f in manifest["files"]}
    out = {}
    for m in efm["metrics"]:
        recs = sorted(provenance.get((m["id"], m["period"]), []))
        out[m["provenance"]["locators_ref"]] = [{"record_id": r, "file_id": labels[r]["file_id"],
                                                 "file_sha256": sha[labels[r]["file_id"]]} for r in recs]
    return out


def efm_hash_ok(efm: dict) -> bool:
    body = {k: v for k, v in efm.items() if k != "efm_sha256"}
    return canonical.digest(body) == efm["efm_sha256"]


def write_record_tables(out_dir: Path, store_dir: Path, manifest: dict, labels: dict[str, dict],
                        matched: set[str]) -> dict[str, list[str]]:
    """The model's record tables: every frozen column, unchanged, plus the label and match columns."""
    schema_out: dict[str, list[str]] = {}
    for f in manifest["files"]:
        table = pq.read_table(store_dir / "records" / f"{f['file_id']}.parquet")
        ids = table.column("record_id").to_pylist()
        for col in LABEL_COLUMNS:
            if col == "matched":
                values = ["invoice" if r in matched else "none" for r in ids]
            elif col == "bank_account":   # CONTRACT v7: a labels file without it is valid (read as no value here)
                values = [labels[r].get(col, "") for r in ids]
            else:
                values = [labels[r][col] for r in ids]
            table = table.append_column(col, pa.array(values, pa.string()))
        path = out_dir / "records" / f"{f['file_id']}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, path)
        schema_out.setdefault(f["doc_type"], table.schema.names)
    canonical.write(out_dir / "record_schema.json", schema_out)
    return schema_out
