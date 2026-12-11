"""Load the supplied locked-model fixture (development-and-testing/tests/fixtures/Tivor_Locked_Financial_Model_Test.json) into Tivor's records
for one synthetic job, the way steps 6-9 would leave them, so the real Prepare phase (pg.analysis.prepare) can run
on it. Used by development-and-testing/tests/analysis/test_prepare_live_fixture.py and development-and-testing/scripts/prepare_live_run.py. Synthetic data only.

What is trusted and what is not:
  - Integrity: the JSON bytes must match the external .sha256 manifest, else nothing is loaded (IntegrityError).
    Inside Tivor, the locked model file then gets its own fingerprint, which the gate re-checks (L03/L04).
  - The fixture's "LOCKED / APPROVED / validation PASS" claims are NOT trusted. They are believed only when they
    say "no": an unlocked model is never registered as a locked version; a failed validation is recorded as a
    failed step-8 check; a missing approval records no release. A "yes" only means the loader writes the
    synthetic records a real reviewer and step 8 would write; the gate then checks those records.
  - Every financial row must carry the fixture's own required_fields (SourceError otherwise).
  - Step 8 (compute twice) is not built: the loader stands in for it and writes the derived figures (margins,
    growth, coverage) as exact fractions of the fixture's base figures. Task 2 re-evaluates each one.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

from pg import storage
from pg.analysis.input_gate import contract
from tests.analysis import model_builder as mb
from pg.analysis.input_gate import release_for_analysis
from tests.analysis.conftest import ALL_DAY, World

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FIXTURE = FIXTURES / "Tivor_Locked_Financial_Model_Test.json"
MANIFEST = FIXTURES / "Tivor_Locked_Financial_Model_Test.sha256"
REGISTRY_SHA = mb.REGISTRY_SHA
IN_LOCALE = '{"decimal":".","grouping":"3-2","date_order":"DMY"}'

# fixture field -> Tivor metric id: the reported figures, read as verified (V) model inputs
REPORTED = {"revenue": "revenue_invoiced", "cogs": "cogs", "operating_expenses": "operating_expenses",
            "depreciation_amortization": "depreciation_amortisation", "interest_expense": "interest_expense",
            "tax_expense": "income_tax", "gross_profit": "gross_profit", "ebitda": "ebitda", "ebit": "ebit",
            "profit_before_tax": "profit_before_tax", "profit_after_tax": "pat"}
# the P&L's own totals the approved definitions read (owner 2026-11-24); the fixture has no other income, so its sales
# are the income section and its profit after tax is the net result
PL_TOTALS = {"pl_income": "revenue", "pl_net_result": "profit_after_tax"}
# the fixture's declared required_fields -> the figures the gate's S09 must find in every year
REQUIRED = {"revenue": "revenue_invoiced", "cogs": "cogs", "employee_cost": "operating_expenses",
            "other_operating_expenses": "operating_expenses", "depreciation_amortization": "depreciation_amortisation",
            "interest_expense": "interest_expense", "tax_expense": "income_tax"}   # fiscal_year, source_reference: not figures
NOT_MAPPED = ("employee_cost", "other_operating_expenses", "operating_cash_flow", "receivables", "payables",
              "inventory")  # components of operating_expenses, and items no Prepare metric uses
RATIOS = {"gross_margin_pct": ("gross_profit", "pl_income"), "cogs_pct_of_revenue": ("cogs", "pl_income"),
          "ebitda_margin_pct": ("ebitda", "pl_income"), "ebit_margin_pct": ("ebit", "pl_income"),
          "pat_margin_pct": ("pat", "pl_income"), "interest_coverage_ebit": ("ebit", "interest_expense")}


class IntegrityError(ValueError):
    """The fixture's bytes do not match its external SHA-256 manifest (or the manifest is missing)."""


class SourceError(ValueError):
    """The fixture itself is incomplete: a financial row lacks one of its declared required fields."""


@dataclass
class Fixture:
    raw: bytes
    sha256: str
    data: dict[str, Any]

    @property
    def meta(self) -> dict[str, Any]:
        return self.data["model_metadata"]


def read_fixture(path: Path = FIXTURE, manifest: Path = MANIFEST, raw: bytes | None = None) -> Fixture:
    """Verify the bytes against the manifest, then parse with exact decimals (never floats, rule N3)."""
    raw = path.read_bytes() if raw is None else raw
    if not manifest.exists():
        raise IntegrityError(f"No SHA-256 manifest at {manifest.name}; the fixture's integrity cannot be checked.")
    expected = manifest.read_text(encoding="utf-8").split()[0].lower()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise IntegrityError(f"The fixture's SHA-256 is {actual}, the manifest says {expected}: it was changed.")
    return Fixture(raw, actual, json.loads(raw, parse_float=Decimal))


def tivor_period(fiscal_year: str) -> tuple[str, date, date]:
    """'FY2023-24' (April-March) -> Tivor's 'FY23-24' (CLAUDE.md §9.3) and its dates."""
    start = int(fiscal_year[2:6])
    if fiscal_year != f"FY{start}-{(start + 1) % 100:02d}":
        raise SourceError(f"'{fiscal_year}' is not an April-March fiscal year id like FY2023-24.")
    pid = f"FY{start % 100:02d}-{(start + 1) % 100:02d}"
    return pid, date(start, 4, 1), date(start + 1, 3, 31)


def check_source(fx: Fixture) -> list[str]:
    """The fixture's own declared required fields, per financial row. Returns problems (empty = complete)."""
    problems = []
    required = fx.meta.get("required_fields") or []
    for row in fx.data.get("financial_data", []):
        for f in required:
            if row.get(f) in (None, ""):
                problems.append(f"{row.get('fiscal_year', '?')}: {f} is missing")
    return problems


def figures(fx: Fixture) -> dict[str, dict[str, Fraction]]:
    """{period: {metric_id: exact rupees}} for the reported figures."""
    out: dict[str, dict[str, Fraction]] = {}
    for row in fx.data["financial_data"]:
        pid = tivor_period(row["fiscal_year"])[0]
        out[pid] = {mid: Fraction(row[f]) for f, mid in REPORTED.items() if row.get(f) is not None}
        out[pid] |= {mid: Fraction(row[f]) for mid, f in PL_TOTALS.items() if row.get(f) is not None}
    return out


def money(x: Fraction) -> str:
    assert x.denominator == 1 or (x * 10 ** 6).denominator == 1, x
    q = x * 10 ** 6
    sign, q = ("-", -q) if q < 0 else ("", q)
    q = int(q)
    return f"{sign}{q // 10 ** 6}.{q % 10 ** 6:06d}"


def frac10(x: Fraction) -> str:
    """Round half to even at 10 places with integer arithmetic only (the stored scale of pct and ratio)."""
    scaled = x * 10 ** 10
    q, r = divmod(scaled.numerator, scaled.denominator)
    if 2 * r > scaled.denominator or (2 * r == scaled.denominator and q % 2):
        q += 1
    sign, q = ("-", -q) if q < 0 else ("", q)
    return f"{sign}{q // 10 ** 10}.{q % 10 ** 10:010d}"


def derived_values(fig: dict[str, dict[str, Fraction]]) -> dict[str, dict[str, Fraction]]:
    """Step 8's stand-in: margins, coverage and growth as exact fractions of the reported figures."""
    out: dict[str, dict[str, Fraction]] = {}
    periods = list(fig)
    for p in periods:
        out[p] = {}
        for mid, (num, den) in RATIOS.items():
            if num in fig[p] and den in fig[p] and fig[p][den] > 0 and not (mid == "interest_coverage_ebit"
                                                                            and fig[p][num] < 0):
                out[p][mid] = fig[p][num] / fig[p][den]
    for prev, cur in zip(periods, periods[1:]):
        r0, r1 = fig[prev].get("revenue_invoiced"), fig[cur].get("revenue_invoiced")
        if r0 and r1 is not None and r0 > 0:
            out[cur]["revenue_growth_pct"] = (r1 - r0) / r0
    return out


def model_doc(fx: Fixture, job_code: str) -> dict[str, Any]:
    fig = figures(fx)
    der = derived_values(fig)
    refs = {tivor_period(r["fiscal_year"])[0]: r.get("source_reference") for r in fx.data["financial_data"]}
    metrics = []
    for p, values in fig.items():
        for mid, v in values.items():
            m = mb.proven(mid, p, money(v))
            if not refs.get(p):
                m["provenance"] = None                 # no source reference in the fixture: no trace
            metrics.append(m)
        for mid, v in der[p].items():
            deps = list(RATIOS.get(mid, ("revenue_invoiced",)))
            metrics.append(mb.derived(mid, p, frac10(v), deps, "ratio" if mid == "interest_coverage_ebit" else "pct"))
    doc = {"efm_version": 1, "efm_sha256": "", "job_id": job_code,
           "built_from": {"fact_store": contract.fact_store_ref(1, mb.MERKLE), "fact_file": "ff-1:synthetic",
                          "registry": f"reg-1:{REGISTRY_SHA}", "industry_config": "manufacturing@1:synthetic",
                          "code_sha": "synthetic"},
           "periods": list(fig), "metrics": metrics,
           "required_metrics": list(dict.fromkeys(REQUIRED[f] for f in fx.meta.get("required_fields", []) if f in REQUIRED)), "xtests": [], "tables": {}, "findings": [], "levers": [],
           "scenarios": [], "targets": [], "caveats": [], "facts_cited": [], "gate_deltas": []}
    if fx.meta.get("currency"):
        doc["currency"] = fx.meta["currency"]
    return doc


@dataclass
class Loaded:
    world: World | None                     # None when no locked model version could be registered
    notes: list[str] = field(default_factory=list)


def _user(conn, role: str) -> str:
    email = f"prepare-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, 'Prepare synthetic person', %s::role_t[], %s::jsonb) RETURNING id""",
                            (f"test-{email}", email, [role], ALL_DAY)).fetchone()[0])


def load(conn, fx: Fixture, change: Callable[[dict], None] | None = None) -> Loaded:
    """Write one synthetic job for the fixture. Raises SourceError for an incomplete fixture."""
    problems = check_source(fx)
    if problems:
        raise SourceError("The fixture is incomplete: " + "; ".join(problems))
    meta, notes = fx.meta, []
    tag = uuid.uuid4().hex[:8].upper()
    job_code = f"J-L{tag}"
    owner, reviewer = _user(conn, "analyst"), _user(conn, "reviewer")
    client_id = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by)
           VALUES (%s, 'Synthetic test client', 'IN', 'manufacturing', 'INR', 4, %s::jsonb, true, %s) RETURNING id""",
        (f"C-L{tag}", IN_LOCALE, owner)).fetchone()[0])
    job_id = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status,
                             registry_sha)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running', %s) RETURNING id""",
        (client_id, job_code, owner, reviewer, b"synthetic problem", REGISTRY_SHA)).fetchone()[0])
    file_shas = {}
    for fy in meta["fiscal_years"]:
        pid, first, last = tivor_period(fy)
        file_shas[pid] = hashlib.sha256(f"{fx.sha256}:{pid}".encode()).digest()
        conn.execute("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                           period_from, period_to, original_ext, status, via)
                        VALUES (%s, %s, 'export', 'xlsx', %s, %s, 1, %s, %s, '.xlsx', 'checked', 'web')""",
                     (job_id, client_id, b"synthetic name", file_shas[pid], first, last))
    fact_store_id = str(conn.execute(
        """INSERT INTO fact_store_versions (job_id, client_id, version, merkle_root, record_count, totals_enc, r2_prefix,
                                            trace_sample_passed, code_version)
           VALUES (%s, %s, 1, %s, 9, %s, 'facts/fs-1', true, 'test') RETURNING id""",
        (job_id, client_id, mb.MERKLE, b"synthetic totals")).fetchone()[0])
    steps = {}
    for step_no, max_attempts, version in ((6, 1, None), (8, 1, 1), (9, 3, None)):
        steps[step_no] = str(conn.execute(
            """INSERT INTO job_steps (job_id, client_id, step_no, status, attempt, efm_version, max_attempts)
               VALUES (%s, %s, %s, 'passed', 1, %s, %s) RETURNING id""",
            (job_id, client_id, step_no, version, max_attempts)).fetchone()[0])
    validated = meta.get("validation_status") == "PASS"
    conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
                    VALUES (%s, 1, %s, %s::jsonb, 'loader')""",
                 (steps[8], validated, json.dumps([{"check_id": "G8-engines", "pass": validated}])))
    if not validated:
        notes.append(f"validation_status is {meta.get('validation_status')!r}: step 8's check recorded as failed")
    world = World(job_id, client_id, owner, reviewer, "", fact_store_id, steps[8], "", job_code, "")
    locked = meta.get("status") == "LOCKED" and meta.get("is_locked") is True and meta.get("read_only") is True
    if not locked:
        notes.append("the fixture says the model is not locked: no locked model version is registered")
        return Loaded(world, notes)

    doc = model_doc(fx, job_code)
    if change:
        change(doc)
    doc, raw, sha = mb.seal(doc)
    model_key = f"clients/C-L{tag}/jobs/{job_code}/efm/efm-v1.json"
    storage.put_bytes(model_key, raw)
    for m in doc["metrics"]:
        if m.get("status") == "verified" and m.get("provenance"):
            key = contract.provenance_key(model_key, m["provenance"]["locators_ref"])
            storage.put_bytes(key, mb.locator_file(file_shas.get(m["period"], b"\0" * 32),
                                                   m["provenance"]["record_count"]))
    model_id = str(conn.execute(
        """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                     engine_sql_sha, engines_equal, xtests_passed, registry_sha)
           VALUES (%s, %s, 1, %s, %s, %s, %s, %s, true, true, %s) RETURNING id""",
        (job_id, client_id, fact_store_id, bytes.fromhex(sha), model_key, b"\x01" * 32, b"\x01" * 32,
         REGISTRY_SHA)).fetchone()[0])
    conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (model_id, job_id))
    world = World(job_id, client_id, owner, reviewer, model_id, fact_store_id, steps[8], model_key, job_code, sha)
    if meta.get("approval_status") == "APPROVED" and meta.get("approver_id"):
        release_for_analysis(conn, job_id, 1, reviewer, via="web")
        notes.append(f"released for analysis through the release action by a synthetic Tivor Reviewer (the "
                     f"fixture's approver {meta['approver_id']} is not a Tivor user)")
    else:
        notes.append("the fixture carries no approval: no release recorded")
    return Loaded(world, notes)


def variant(fx: Fixture, edit: Callable[[dict], None]) -> Fixture:
    """A changed copy for negative tests (the manifest no longer applies: integrity is checked separately)."""
    data = copy.deepcopy(fx.data)
    edit(data)
    return Fixture(fx.raw, fx.sha256, data)
