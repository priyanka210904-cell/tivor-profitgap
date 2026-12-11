"""The Prepare phase end to end (Tasks 1-3) on the user's synthetic fixture, against a real Postgres:

    locked model -> Task 1 gate -> (PASS only) Task 2 metrics -> Task 3 three-year comparison   (pg.analysis.prepare)

The fixture (development-and-testing/tests/fixtures/tivor_locked_financial_model_test_fixture.json) is read as exact decimals (never floats,
rule N3); its INR lakh figures become rupees (x 100,000, exact). Its own "status: LOCKED / approved / PASS" fields
are not used: the gate only trusts Tivor's records, which this test writes the way steps 6-9 would (synthetic). The
fixture's FY2023-FY2025 are read as Indian years ending in March (FY22-23 ... FY24-25).

Every expected value below is worked out by hand with exact fractions, independently of the code under test.
Synthetic data only: this proves the workflow and the arithmetic, not any real company's figures.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from pg import storage
from pg.analysis import financial_metrics as fm
from pg.analysis.input_gate import contract, evidence
from pg.analysis.prepare import COMPLETED, COULD_NOT_RUN, STOPPED_AT_GATE, run_prepare
from pg.db.connect import connect
from tests.analysis import model_builder as mb
from tests.analysis.conftest import ALL_DAY, World, release, remove_world

FIXTURE = json.loads((Path(__file__).resolve().parents[1] / "fixtures" /
                      "tivor_locked_financial_model_test_fixture.json").read_text(encoding="utf-8"),
                     parse_float=Decimal)
YEARS = {"FY2023": "FY22-23", "FY2024": "FY23-24", "FY2025": "FY24-25"}
DATES = {"FY22-23": (date(2022, 4, 1), date(2023, 3, 31)), "FY23-24": (date(2023, 4, 1), date(2024, 3, 31)),
         "FY24-25": (date(2024, 4, 1), date(2025, 3, 31))}
FILE_SHAS = {p: hashlib.sha256(f"fixture source {p}".encode()).digest() for p in DATES}
FIELDS = {"revenue": "revenue_invoiced", "cogs": "cogs", "gross_profit": "gross_profit",
          "operating_expenses": "operating_expenses", "ebitda": "ebitda", "ebit": "ebit",
          "interest_expense": "interest_expense", "profit_after_tax": "pat"}     # operating_cash_flow: no metric
# The P&L's own totals the formulas of 2026-11-24 read; this fixture has no other income.
PL_TOTALS = {"pl_income": "revenue", "pl_net_result": "profit_after_tax"}
IN_LOCALE = '{"decimal":".","grouping":"3-2","date_order":"DMY"}'
REGISTRY_SHA = mb.REGISTRY_SHA


# --- the fixture's figures, by hand ---------------------------------------------------------------------------------

def lakhs() -> dict[str, dict[str, Fraction]]:
    """{period: {metric_id: exact value in lakhs}} straight from the fixture file."""
    out: dict[str, dict[str, Fraction]] = {}
    for row in FIXTURE["financial_data"]:
        out[YEARS[row["fiscal_year"]]] = {mid: Fraction(row[f]) for f, mid in FIELDS.items()}
        out[YEARS[row["fiscal_year"]]] |= {mid: Fraction(row[f]) for mid, f in PL_TOTALS.items()}
    return out


L = lakhs()
P1, P2, P3 = "FY22-23", "FY23-24", "FY24-25"


def rupees(x: Fraction) -> str:
    v = x * 100000
    assert v.denominator == 1
    return f"{v.numerator}.000000"


def frac10(x: Fraction) -> str:
    """Round half to even at 10 places with integer arithmetic only."""
    scaled = x * 10 ** 10
    q, r = divmod(scaled.numerator, scaled.denominator)
    if 2 * r > scaled.denominator or (2 * r == scaled.denominator and q % 2):
        q += 1
    sign, q = ("-", -q) if q < 0 else ("", q)
    return f"{sign}{q // 10 ** 10}.{q % 10 ** 10:010d}"


MARGINS = {"gross_margin_pct": "gross_profit", "cogs_pct_of_revenue": "cogs", "ebitda_margin_pct": "ebitda",
           "ebit_margin_pct": "ebit", "pat_margin_pct": "pat"}


def margin(metric_id: str, p: str) -> Fraction:
    return L[p][MARGINS[metric_id]] / L[p]["pl_income"]


def growth(p: str, prev: str) -> Fraction:
    return (L[p]["revenue_invoiced"] - L[prev]["revenue_invoiced"]) / L[prev]["revenue_invoiced"]


# --- the locked model and Tivor's records (what steps 6-9 would leave) ---------------------------------------------

def model_doc(job_code: str) -> dict:
    metrics = []
    for p in DATES:
        for mid, v in L[p].items():                       # reported figures, read from the summary: verified (V)
            metrics.append(mb.proven(mid, p, rupees(v)))
        for mid in MARGINS:                               # step 8's derived figures (D), from the same figures
            metrics.append(mb.derived(mid, p, frac10(margin(mid, p)), [MARGINS[mid], "pl_income"]))
    for p, prev in ((P2, P1), (P3, P2)):
        metrics.append(mb.derived("revenue_growth_pct", p, frac10(growth(p, prev)), ["revenue_invoiced"]))
    return {"efm_version": 1, "efm_sha256": "", "job_id": job_code,
            "built_from": {"fact_store": contract.fact_store_ref(1, mb.MERKLE), "fact_file": "ff-1:synthetic",
                           "registry": f"reg-1:{REGISTRY_SHA}", "industry_config": "manufacturing@1:synthetic",
                           "code_sha": "synthetic"},
            "currency": FIXTURE["scope"]["currency"], "periods": list(DATES), "metrics": metrics, "xtests": [],
            "tables": {}, "findings": [], "levers": [], "scenarios": [], "targets": [], "caveats": [],
            "facts_cited": [], "gate_deltas": []}


def _user(conn, role: str) -> str:
    email = f"prepare-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, 'Prepare test person', %s::role_t[], %s::jsonb) RETURNING id""",
                            (f"test-{email}", email, [role], ALL_DAY)).fetchone()[0])


def build_job(conn, change=None) -> World:
    tag = uuid.uuid4().hex[:8].upper()
    job_code = f"J-P{tag}"
    owner, reviewer = _user(conn, "analyst"), _user(conn, "reviewer")
    client_id = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by)
           VALUES (%s, %s, 'IN', 'manufacturing', 'INR', 4, %s::jsonb, true, %s) RETURNING id""",
        (f"C-P{tag}", FIXTURE["scope"]["entity_name"], IN_LOCALE, owner)).fetchone()[0])
    job_id = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status,
                             registry_sha)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running', %s) RETURNING id""",
        (client_id, job_code, owner, reviewer, b"synthetic problem", REGISTRY_SHA)).fetchone()[0])
    for p, (first, last) in DATES.items():
        conn.execute("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                           period_from, period_to, original_ext, status, via)
                        VALUES (%s, %s, 'export', 'xlsx', %s, %s, 1, %s, %s, '.xlsx', 'checked', 'web')""",
                     (job_id, client_id, b"synthetic name", FILE_SHAS[p], first, last))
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
    conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
                    VALUES (%s, 1, true, '[{"check_id":"G8-engines","pass":true}]'::jsonb, 'test')""", (steps[8],))
    doc = model_doc(job_code)
    if change:
        change(doc)
    doc, raw, sha = mb.seal(doc)
    model_key = f"clients/C-P{tag}/jobs/{job_code}/efm/efm-v1.json"
    storage.put_bytes(model_key, raw)
    for m in doc["metrics"]:
        if m.get("status") == "verified" and m.get("provenance"):   # a removed trace stays removed
            key = contract.provenance_key(model_key, m["provenance"]["locators_ref"])
            storage.put_bytes(key, mb.locator_file(FILE_SHAS.get(m["period"], FILE_SHAS[P1]),
                                                   m["provenance"]["record_count"]))
    model_id = str(conn.execute(
        """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                     engine_sql_sha, engines_equal, xtests_passed, registry_sha)
           VALUES (%s, %s, 1, %s, %s, %s, %s, %s, true, true, %s) RETURNING id""",
        (job_id, client_id, fact_store_id, bytes.fromhex(sha), model_key, b"\x01" * 32, b"\x01" * 32,
         REGISTRY_SHA)).fetchone()[0])
    conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (model_id, job_id))
    release(conn, job_id, client_id, model_id, sha, reviewer)
    return World(job_id, client_id, owner, reviewer, model_id, fact_store_id, steps[8], model_key, job_code, sha)


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    """The real registry (Task G3): an approved copy of registry/metrics.yaml with a drift check. Without an
    approved registry every model gets REVIEW (asserted separately below)."""
    from tests.registry_copy import use_real_registry

    return use_real_registry(tmp_path, monkeypatch)


@pytest.fixture()
def make_job(database, storage_dir, registry):
    # This model is P&L-shaped: every id it holds must be registered, or the gate refuses it.
    from tests.registry_copy import require_registered

    require_registered(*{m["id"] for m in model_doc("J-PCHECK")["metrics"]})
    made = []

    def make(change=None) -> World:
        with connect() as conn:
            w = build_job(conn, change)
        made.append(w)
        return w
    yield make
    with connect() as conn:
        for w in made:
            remove_world(conn, w)


def _sql(statement, params=()):
    with connect() as conn:
        cur = conn.execute(statement, params)
        return cur.fetchall() if cur.description else None


def _t2(result, metric_id, period):
    return next(r for r in result.metrics.results if r.metric_id == metric_id and r.period == period)


def _t3(result, metric_id, period):
    return next(r for r in result.comparison.rows if r.metric_id == metric_id and r.current_period == period)


# --- the whole phase ------------------------------------------------------------------------------------------------

def test_the_fixture_is_the_one_the_user_supplied():
    assert FIXTURE["model_metadata"]["model_id"] == "TIVOR-FIN-TEST-001"
    assert L[P1]["revenue_invoiced"] == 1000 and L[P3]["pat"] == 42 and FIXTURE["scope"]["currency"] == "INR"


def test_a_passing_model_runs_all_three_tasks(make_job):
    w = make_job()
    result = run_prepare(w.job_id, 1)
    assert result.outcome == COMPLETED and result.error is None
    gate = result.gate
    assert (gate["status"], gate["checks_passed"], gate["checks_total"]) == ("PASS", 45, 45)
    assert result.metrics.gate_result_id == gate["gate_result_id"]          # Task 2 ran on that exact pass
    assert result.comparison.run_id == result.metrics.run_id                 # Task 3 read that exact run


@pytest.mark.parametrize("period", list(DATES))
def test_task2_money_metrics_match_the_hand_calculation(make_job, period):
    result = run_prepare(make_job().job_id, 1)
    gp = _t2(result, "gross_profit", period)
    assert (gp.calculation_status, gp.value) == ("calculated", rupees(L[period]["pl_income"] - L[period]["cogs"]))
    assert [i.metric_id for i in gp.inputs] == ["pl_income", "cogs"]
    pat = _t2(result, "pat", period)                        # the P&L's net result, all lines
    assert (pat.calculation_status, pat.value) == ("calculated", rupees(L[period]["pl_net_result"]))
    assert [i.metric_id for i in pat.inputs] == ["pl_net_result"]
    assert gp.currency == "INR" and gp.unit == "money" and gp.formula_version == "gross_profit@2"


@pytest.mark.parametrize("period", list(DATES))
@pytest.mark.parametrize("metric_id", sorted(MARGINS))
def test_task2_margins_match_the_hand_calculation(make_job, metric_id, period):
    r = _t2(run_prepare(make_job().job_id, 1), metric_id, period)
    assert (r.calculation_status, r.value, r.unit) == ("calculated", frac10(margin(metric_id, period)), "pct")
    assert [i.metric_id for i in r.inputs] == [MARGINS[metric_id], "pl_income"]
    assert all(i.provenance["locators_ref"] for i in r.inputs)              # each input traces to its source file


def test_task2_growth_uses_the_previous_fiscal_year(make_job):
    result = run_prepare(make_job().job_id, 1)
    assert _t2(result, "revenue_growth_pct", P2).value == frac10(growth(P2, P1)) == "0.2000000000"
    assert _t2(result, "revenue_growth_pct", P3).value == frac10(growth(P3, P2)) == "-0.0833333333"
    first = _t2(result, "revenue_growth_pct", P1)
    assert (first.calculation_status, first.reason_code) == ("missing", "PREVIOUS_YEAR_MISSING")


@pytest.mark.parametrize("metric_id,absent", [("ebit", "profit_before_tax"), ("ebitda", "depreciation_amortisation")])
def test_task2_never_invents_an_input_the_fixture_lacks(make_job, metric_id, absent):
    """EBIT = profit before tax + interest; EBITDA = EBIT + depreciation (owner 2026-11-24). The fixture gives neither
    profit before tax nor depreciation, so its EBIT and EBITDA cannot be confirmed: missing, never back-filled."""
    r = _t2(run_prepare(make_job().job_id, 1), metric_id, P1)
    assert (r.calculation_status, r.reason_code, r.value) == ("missing", "INPUT_MISSING", None)
    assert absent in r.explanation


def test_task2_reports_a_profit_that_is_not_the_pls_net_result(make_job):
    def change(doc):
        next(m for m in doc["metrics"] if m["id"] == "pl_net_result" and m["period"] == P1)["value"] = "1.000000"
    r = _t2(run_prepare(make_job(change).job_id, 1), "pat", P1)
    assert (r.calculation_status, r.reason_code, r.value) == ("mismatch", "MODEL_VALUE_DIFFERS", None)


def test_task3_compares_task2s_output_year_by_year(make_job):
    result = run_prepare(make_job().job_id, 1)
    c = result.comparison
    assert [p.period for p in c.periods] == [P1, P2, P3] and c.three_year_complete
    rev = _t3(result, "revenue_invoiced", P2)
    assert (rev.previous_period, rev.absolute_change, rev.pct_change) == (
        P1, rupees(L[P2]["revenue_invoiced"] - L[P1]["revenue_invoiced"]), frac10(growth(P2, P1)))
    down = _t3(result, "revenue_invoiced", P3)
    assert (down.absolute_change, down.pct_change) == (rupees(L[P3]["revenue_invoiced"] - L[P2]["revenue_invoiced"]),
                                                       frac10(growth(P3, P2)))
    cogs = _t3(result, "cogs", P3)
    assert cogs.pct_change == frac10((L[P3]["cogs"] - L[P2]["cogs"]) / L[P2]["cogs"]) == "-0.0537634409"


@pytest.mark.parametrize("metric_id", ["gross_margin_pct", "ebitda_margin_pct", "pat_margin_pct"])
def test_task3_moves_margins_in_percentage_points(make_job, metric_id):
    result = run_prepare(make_job().job_id, 1)
    for prev, cur in ((P1, P2), (P2, P3)):
        r = _t3(result, metric_id, cur)
        expected = Fraction(frac10(margin(metric_id, cur))) - Fraction(frac10(margin(metric_id, prev)))
        assert (r.comparison_type, r.pct_change) == ("points", None)            # never a relative % of a margin
        assert Fraction(r.points_change) == expected


def test_task3_keeps_units_labels_sources_and_says_what_is_missing(make_job):
    result = run_prepare(make_job().job_id, 1)
    rev = _t3(result, "revenue_invoiced", P2)
    assert rev.currency == "INR" and rev.unit == "money" and rev.display["pct_change"] == "+20.0%"
    assert rev.current_lineage["locators_ref"] and rev.current_source.startswith("efm_versions:")
    ebit = _t3(result, "ebit", P2)                          # Task 2 could not confirm it: shown, never compared
    assert ebit.status == "missing" and ebit.absolute_change is None
    d = result.to_dict()
    assert d["schema"] == "prepare_phase.v1" and d["task3_comparison"]["schema"] == "period_comparison.v1"
    assert all(r["formula_version"] for r in d["task2_metrics"]["results"] if r["calculation_status"] == "calculated")


def test_repeating_the_phase_gives_the_same_results(make_job):
    w = make_job()
    a, b = run_prepare(w.job_id, 1), run_prepare(w.job_id, 1)
    assert b.metrics.reused and a.metrics.result_sha256 == b.metrics.result_sha256
    assert a.comparison.result_sha256() == b.comparison.result_sha256()


# --- the gate stops the phase ---------------------------------------------------------------------------------------

def _no_downstream(w, result):
    assert result.metrics is None and result.comparison is None
    assert _sql("SELECT count(*) FROM metric_runs WHERE job_id = %s", (w.job_id,))[0][0] == 0


def test_an_open_question_stops_the_phase_before_task2(make_job):
    w = make_job()
    _sql("""INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                   conservative_option, status)
            VALUES (%s, %s, 'fork-prep', 'fork', 9, 1, %s, 'A', 'open')""", (w.job_id, w.client_id, b"q"))
    result = run_prepare(w.job_id, 1)
    assert (result.outcome, result.gate["status"], result.error["reason"]) == (STOPPED_AT_GATE, "REVIEW",
                                                                              "REFUSED_STAGE_LOCKED")
    assert "QUESTIONS_OPEN" in result.error["details"]["reason_codes"]
    _no_downstream(w, result)


def test_no_human_release_stops_the_phase(make_job):
    w = make_job()
    _sql("DELETE FROM human_decisions WHERE job_id = %s", (w.job_id,))
    result = run_prepare(w.job_id, 1)
    assert result.outcome == STOPPED_AT_GATE and "RELEASE_MISSING" in result.error["details"]["reason_codes"]
    _no_downstream(w, result)


def test_a_model_changed_after_locking_stops_the_phase(make_job):
    w = make_job()
    doc = json.loads(storage.get_bytes(w.model_key))
    next(m for m in doc["metrics"] if m["id"] == "revenue_invoiced" and m["period"] == P3)["value"] = "120000000.000000"
    storage.put_bytes(w.model_key, mb.seal(doc)[1])                        # re-sealed so the file looks valid
    result = run_prepare(w.job_id, 1)
    assert result.outcome == STOPPED_AT_GATE and "MODEL_CHANGED" in result.error["details"]["reason_codes"]
    _no_downstream(w, result)


@pytest.mark.parametrize("change,reason", [
    (lambda d: d.pop("currency"), "REQUIRED_FIELD_MISSING"),                                  # no currency
    (lambda d: d["metrics"][0].__setitem__("value", "100000000.5"), "VALUE_FORMAT"),          # not at money scale
    (lambda d: d["metrics"][0].__setitem__("provenance", None), "PROVENANCE_MISSING"),       # no source trace
    (lambda d: d.update(periods=[P1, P2], metrics=[m for m in d["metrics"] if m["period"] != P3]),
     "PERIOD_MISSING"),                                                                       # a covered year missing
])
def test_an_invalid_model_stops_the_phase(make_job, change, reason):
    w = make_job(change)
    result = run_prepare(w.job_id, 1)
    assert result.outcome == STOPPED_AT_GATE and result.gate["status"] == "FAIL"
    assert reason in result.error["details"]["reason_codes"]
    _no_downstream(w, result)


def test_a_bad_request_could_not_run_and_nothing_downstream_ran(make_job):
    w = make_job()
    result = run_prepare(w.job_id, 0)
    assert (result.outcome, result.error["reason"]) == (COULD_NOT_RUN, "SCHEMA")
    _no_downstream(w, result)


def test_without_an_approved_metric_registry_the_phase_stops_for_a_person(make_job, monkeypatch, tmp_path):
    """The repository today: registry/metrics.yaml does not exist, so the gate says REVIEW (S08)."""
    w = make_job()
    monkeypatch.setattr(evidence, "METRICS_REGISTRY", tmp_path / "absent.yaml")
    result = run_prepare(w.job_id, 1)
    assert (result.outcome, result.gate["status"]) == (STOPPED_AT_GATE, "REVIEW")
    assert "METRIC_REGISTRY_UNAVAILABLE" in result.error["details"]["reason_codes"]
    _no_downstream(w, result)


def test_a_draft_metric_registry_is_not_the_registry(make_job, monkeypatch, tmp_path):
    """The repository today: registry/metrics.yaml is the steps 7-8 draft (status: draft). Its ids confirm nothing."""
    w = make_job()
    draft = tmp_path / "metrics.yaml"
    draft.write_text("status: draft\nmetrics:\n" + "".join(f"  - id: {m}\n" for m in sorted(mb.METRIC_IDS)),
                     encoding="utf-8")
    monkeypatch.setattr(evidence, "METRICS_REGISTRY", draft)
    result = run_prepare(w.job_id, 1)
    assert (result.outcome, result.gate["status"]) == (STOPPED_AT_GATE, "REVIEW")
    assert "METRIC_REGISTRY_UNAVAILABLE" in result.error["details"]["reason_codes"]
    _no_downstream(w, result)
