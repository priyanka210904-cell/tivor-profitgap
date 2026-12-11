"""A synthetic job ready for step 10 (Analyse), for the step-10 integration tests (synthetic data only, CLAUDE.md S6).

`step10_doc()` is a 04 §10.3 model with sales (V), contribution share (D), a keyed spending family
`category_out[rent|raw_material|other_out]` (V, rows of the registry table category_out, summing to the family total),
loan repayments (V), interest (an assumption, A), a not-measurable figure (days_receivable), a
sources-and-uses table and a part-year quarter after the last full year. `make_world()` writes it through
development-and-testing/tests/analysis/conftest.build_world, adds the quarter's file, marks the files as bank statements, confirms areas M1
and M2, and returns the World. `good_analysis()` / `good_breadth()` pass every step-10 code check on it.
`accept()` records an accepted (or rejected) submission the way the submit pipeline stores one.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import date

from tests.analysis import model_builder as mb

QUARTER = "FY2024Q1"
QUARTER_SHA = hashlib.sha256(b"synthetic source file FY2024Q1").digest()
# Every id is a real registry/metrics.yaml id (Task G3): the gate and step 13 read the real registry
# (tests/registry_copy.py). category_out[<category>] is a row of the registry table category_out (04 §10.2 keyed ids).
RENT, FOOD, OTHER = "category_out[rent]", "category_out[raw_material]", "category_out[other_out]"
EXTRA_IDS = (RENT, FOOD, OTHER, "financing_out", "interest_cost", "days_receivable")
ALL_IDS = tuple(sorted(set(mb.METRIC_IDS) | set(EXTRA_IDS)))


def _nm(metric_id: str, period: str, mtype: str = "count") -> dict:
    return {"id": metric_id, "period": period, "value": None, "type": mtype, "status": "not_measurable", "tag": None,
            "provenance": None, "depends_on": []}


def _assumed(metric_id: str, period: str, value: str) -> dict:
    return {"id": metric_id, "period": period, "value": value, "type": "money", "status": "assumption", "tag": "A",
            "provenance": None, "depends_on": ["revenue_invoiced"]}


def step10_doc(*, other: str = "40.000000", rent: str = "650.000000", version: int = 1) -> dict:
    extra = []
    for y in mb.YEARS:
        extra += [mb.proven(RENT, y, rent), mb.proven(FOOD, y, "310.000000"),
                  mb.proven(OTHER, y, other), mb.proven("financing_out", y, "50.000000"),
                  _assumed("interest_cost", y, "12.000000"), _nm("days_receivable", y, "days")]
    extra.append(mb.proven("revenue_invoiced", QUARTER, "300.000000"))
    doc = mb.base_doc(version=version, revenue={"FY2021": "1000.000000", "FY2022": "1100.000000",
                                                "FY2023": "1200.000000"}, extra_metrics=tuple(extra))
    doc["periods"] = list(mb.YEARS) + [QUARTER]
    doc["tables"] = {"sources_uses": {"FY2023": [
        {"group": "out", "figure": "m:financing_out@FY2023", "label": "Loan principal repaid", "value": "50.000000",
         "tag": "V"}]}}
    return doc


def make_world(conn, doc: dict | None = None):
    from tests.analysis.conftest import build_world

    w = build_world(conn, doc or step10_doc())
    conn.execute("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                       period_from, period_to, original_ext, status, via)
                    VALUES (%s, %s, 'export', 'xlsx', %s, %s, 1, %s, %s, '.xlsx', 'checked', 'web')""",
                 (w.job_id, w.client_id, b"synthetic name", QUARTER_SHA, date(2024, 1, 1), date(2024, 3, 31)))
    conn.execute("UPDATE files SET kind_detected = 'bank_statement' WHERE job_id = %s", (w.job_id,))
    for area in ("M1", "M2"):
        conn.execute("""INSERT INTO job_areas (job_id, area_key, proposed, tester_agreed, confirmed_by, confirmed_at)
                        VALUES (%s, %s, true, true, %s, now())""", (w.job_id, area, w.owner_id))
    return w


def _rec(key: str, strength: str, evidence_ref: str, *, counter: str = "Moving costs money.") -> dict:
    return {"recommended_option_key": key, "strength": strength,
            "reasoning_tpl": "Rent is the largest cost at {{m:category_out[rent]@FY2023}}.",
            "evidence": [{"kind": "metric", "ref": evidence_ref}],
            "counter_evidence_tpl": counter, "would_change_if_tpl": "A cheaper site is not available."}


GOOD_ANALYSIS = {
    "tree": [
        {"node_id": "root", "parent": None, "text": "Why the profit is thin", "leaf_ref": None, "metric_gap": "no"},
        {"node_id": "n1", "parent": "root", "text": "Sales", "leaf_ref": "m:revenue_invoiced", "metric_gap": "no"},
        {"node_id": "n2", "parent": "root", "text": "Spending", "leaf_ref": None, "metric_gap": "no"},
        {"node_id": "n21", "parent": "n2", "text": "Rent", "leaf_ref": "m:category_out[rent]", "metric_gap": "no"},
        {"node_id": "n22", "parent": "n2", "text": "Food", "leaf_ref": "m:category_out[raw_material]", "metric_gap": "no"},
        {"node_id": "n23", "parent": "n2", "text": "Other spending", "leaf_ref": "m:category_out[other_out]", "metric_gap": "no"},
        {"node_id": "n3", "parent": "root", "text": "Where the cash went", "leaf_ref": "aq:aq_cash_to",
         "metric_gap": "no"},
        {"node_id": "n4", "parent": "root", "text": "Staff hours", "leaf_ref": "free", "metric_gap": "yes"},
    ],
    "hypotheses": ["Rent grew faster than sales ({{m:category_out[rent]@FY2023}}).",
                   "Margins narrowed ({{m:contribution_pct@FY2023}}).",
                   "Loan repayments drained the cash ({{m:financing_out@FY2023}})."],
    "findings": [
        {"finding_id": "F1", "claim_template_with_placeholders":
            "Sales rose from {{m:revenue_invoiced@FY2022}} to {{m:revenue_invoiced@FY2023}}.",
         "cites": ["m:revenue_invoiced@FY2022", "m:revenue_invoiced@FY2023"], "tag": "VERIFIED"},
        {"finding_id": "F2", "claim_template_with_placeholders":
            "Where the cash came from and went is in {{t:sources_uses@FY2023}}.",
         "cites": ["t:sources_uses@FY2023", "m:financing_out@FY2023"], "tag": "VERIFIED"},
        {"finding_id": "F3", "claim_template_with_placeholders": "The files cannot show staff hours.",
         "cites": ["nr:payroll_register"], "tag": "VERIFIED"},
        {"finding_id": "F4", "claim_template_with_placeholders": "Contribution was {{m:contribution_pct@FY2023}}.",
         "cites": ["m:contribution_pct@FY2023"], "tag": "DERIVED"},
    ],
    "mandatory_answers": [
        {"aq_id": "aq_cash_from", "outcome": "finding", "ref": "F2"},
        {"aq_id": "aq_cash_to", "outcome": "finding", "ref": "F2"},
        {"aq_id": "aq_debt_funding", "outcome": "finding", "ref": "F2"},
        {"aq_id": "aq_customers_paid", "outcome": "cannot_answer", "ref": "nr:sales_register"},
        {"aq_id": "aq_loan_balance", "outcome": "cannot_answer", "ref": "schema:bank_statement.loan_balance"},
        {"aq_id": "aq_export_proceeds", "outcome": "cannot_answer", "ref": "na:not_exporter"},
        {"aq_id": "aq_cannot_show", "outcome": "finding", "ref": "F3"},
    ],
    "recommendations": [
        {"rec_id": "R1", "subject": "action:A1",
         "options": [{"option_key": "do_it", "label": "Renegotiate the rent", "effect_ref": "m:category_out[rent]@FY2023"},
                     {"option_key": "dont", "label": "Keep the rent as it is", "effect_ref": "m:category_out[rent]@FY2023"}],
         "recommendation": _rec("do_it", "strong", "revenue_invoiced@FY2023"), "finding_ids": ["F1"]},
        {"rec_id": "R2", "subject": "action:A2",
         "options": [{"option_key": "do_it", "label": "Review the interest", "effect_ref": "m:interest_cost@FY2023"},
                     {"option_key": "dont", "label": "Leave it", "effect_ref": "interest_cost@FY2023"}],
         "recommendation": _rec("do_it", "weak", "interest_cost@FY2023"), "finding_ids": ["F2"]},
    ],
    "actions": [
        {"action_id": "A1", "owner_role": "owner", "target_metric": "category_out[rent]", "by": "next_quarter_end"},
        {"action_id": "A2", "owner_role": "accounts person", "target_metric": "set_at_review", "by": "set_at_review"},
    ],
    "levers": [{"lever_id": "L1", "action_id": "A1", "metric_ref": "category_out[rent]@FY2023",
                "target_basis": "past_period", "target_ref": "category_out[rent]@FY2022"}],
    "basis": "The locked model figures and the files list.",
    "model_self_report": "test-model",
    "canaries_seen": [],
}

MANDATORY = ("aq_cash_from", "aq_cash_to", "aq_debt_funding", "aq_customers_paid", "aq_loan_balance",
             "aq_export_proceeds", "aq_cannot_show")

GOOD_BREADTH = {
    "tree": [
        {"node_id": "b0", "parent": None, "text": "Why the profit is thin", "leaf_ref": None},
        {"node_id": "b1", "parent": "b0", "text": "Sales", "leaf_ref": "m:revenue_invoiced"},
        {"node_id": "b2", "parent": "b0", "text": "Margin", "leaf_ref": "m:contribution_pct"},
        {"node_id": "b3", "parent": "b0", "text": "Where the cash came from", "leaf_ref": "aq:aq_cash_from"},
    ],
    "must_answer": [{"leaf_ref": f"aq:{q}", "why": "an owner always asks this"} for q in MANDATORY],
    "basis": "The problem, the area list and the catalogues.",
    "model_self_report": "test-model",
    "canaries_seen": [],
}


def good_analysis() -> dict:
    return copy.deepcopy(GOOD_ANALYSIS)


def good_breadth() -> dict:
    return copy.deepcopy(GOOD_BREADTH)


def accept(conn, task_id: str, payload: dict, user_id: str, verdict: str = "accepted") -> None:
    """Store a submission the way services/mcp/submit.py records one (lease, payload in storage, verdict)."""
    from pg.storage import put_bytes

    conn.execute("""INSERT INTO oauth_clients (client_id, display_name, vendor, registration, org_connector,
                                               redirect_uris, status)
                    VALUES ('step10-test-claude', 'Step 10 test connection', 'claude', 'pre_registered', true,
                            ARRAY[]::text[], 'approved')
                    ON CONFLICT (client_id) DO NOTHING""")
    ws = conn.execute("""INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
                         VALUES (%s, 'step10-test-claude', 'claude', 'claude_code', %s, now() + interval '2 hours')
                         RETURNING id""", (user_id, f"canary-{uuid.uuid4().hex[:8]}")).fetchone()[0]
    lease = conn.execute("""INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id,
                                                work_token_hash, expires_at, ended_at, end_reason)
                            VALUES (%s, %s, 'claude', 'step10-test-claude', %s, %s, now() + interval '15 minutes',
                                    now(), 'submitted') RETURNING id""",
                         (task_id, user_id, ws, b"\x00" * 32)).fetchone()[0]
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sha = hashlib.sha256(body).digest()
    put_bytes(f"submissions/{sha.hex()}", body)
    attempt = conn.execute("SELECT attempt FROM tasks WHERE id = %s", (task_id,)).fetchone()[0]
    conn.execute("""INSERT INTO submissions (task_id, lease_id, attempt, user_id, vendor, payload_r2_key,
                                             payload_sha256, verdict, reasons)
                    VALUES (%s, %s, %s, %s, 'claude', %s, %s, %s, '[]'::jsonb)""",
                 (task_id, lease, attempt, user_id, f"submissions/{sha.hex()}", sha, verdict))
    conn.execute("UPDATE tasks SET status = %s WHERE id = %s",
                 ("submitted" if verdict == "accepted" else "rejected", task_id))


def add_version(conn, w, doc: dict | None = None) -> int:
    """Lock version 2 of the model (same records) and make it the job's current version, released for analysis."""
    from pg import storage
    from tests.analysis.conftest import release

    doc = dict(doc or step10_doc(version=2), job_id=w.job_code)
    doc, raw, sha = mb.seal(doc)
    key = w.model_key.replace("efm-v1.json", "efm-v2.json")
    storage.put_bytes(key, raw)
    for k, data in mb.provenance_files(key, doc=doc).items():
        storage.put_bytes(k, data)
    model_id = str(conn.execute(
        """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                     engine_sql_sha, engines_equal, xtests_passed, registry_sha)
           VALUES (%s, %s, 2, %s, %s, %s, %s, %s, true, true, %s) RETURNING id""",
        (w.job_id, w.client_id, w.fact_store_id, bytes.fromhex(sha), key, b"\x01" * 32, b"\x01" * 32,
         mb.REGISTRY_SHA)).fetchone()[0])
    conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (model_id, w.job_id))
    conn.execute("UPDATE job_steps SET efm_version = 2 WHERE job_id = %s AND step_no = 8", (w.job_id,))
    release(conn, w.job_id, w.client_id, model_id, sha, w.reviewer_id)
    return 2
