"""The comparison across two jobs on the database (change request A3, A-6; H-1 to H-6, H-12; F-11 FT-89, FT-90):
two synthetic locked models (last quarter's approved one and this quarter's), stored and fingerprinted the way step 8
stores them. Synthetic figures only; everything is rolled back."""

from __future__ import annotations

import os
import uuid
from datetime import date

import psycopg
import pytest

from pg import storage
from pg.rediagnosis import run as R
from tests.analysis import model_builder as mb

pytestmark = pytest.mark.usefixtures("database")
IN_LOCALE = '{"decimal":".","grouping":"2-2-3","date_order":"DMY"}'
REG = "reg-draft:" + "a" * 64


@pytest.fixture(autouse=True)
def _files(tmp_path, monkeypatch):
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))


@pytest.fixture
def conn():
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()


def fig(mid, period, value, mtype="money", tag="V"):
    return {"id": mid, "period": period, "type": mtype, "value": value, "status": "verified" if tag == "V" else
            "derived", "tag": tag, "provenance": None, "depends_on": []}


def model(periods, metrics, months=None, registry=REG):
    return {"currency": "INR", "periods": periods, "built_from": {"registry": registry, "labels": "x"},
            "metrics": metrics, "tables": {"month_wise": months or {}}}


def _user(conn, role):
    email = f"rerun-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute(
        """INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
           VALUES (%s, %s, 'Run test', %s::role_t[], '{"tz":"UTC","start":"00:00","end":"23:59"}'::jsonb)
           RETURNING id""", (f"test-{email}", email, [role])).fetchone()[0])


def _job(conn, client, owner, reviewer, doc, recheck_of=None, covered=()):
    tag = uuid.uuid4().hex[:8].upper()
    job = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status,
                             recheck_of_job_id, delivered_at)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running', %s, %s) RETURNING id""",
        (client, f"J-Q{tag}", owner, reviewer, b"Margins fell", recheck_of,
         None if recheck_of else date(2026, 8, 20))).fetchone()[0])
    for a, b in covered:
        conn.execute("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256,
                                           size_bytes, period_from, period_to, original_ext, status, via)
                        VALUES (%s, %s, 'document', 'pdf', %s, %s, 1, %s, %s, '.pdf', 'checked', 'web')""",
                     (job, client, b"f.pdf", uuid.uuid4().bytes * 2, a, b))
    fs = str(conn.execute(
        """INSERT INTO fact_store_versions (job_id, client_id, version, merkle_root, record_count, totals_enc,
                                            r2_prefix, trace_sample_passed, code_version)
           VALUES (%s, %s, 1, %s, 1, %s, 'facts/fs-1', true, 'test') RETURNING id""",
        (job, client, mb.MERKLE, b"t")).fetchone()[0])
    doc, raw, sha = mb.seal(doc)
    key = f"clients/C/jobs/{tag}/efm/efm-v1.json"
    storage.put_bytes(key, raw)
    efm = str(conn.execute(
        """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                     engine_sql_sha, engines_equal, xtests_passed, registry_sha)
           VALUES (%s, %s, 1, %s, %s, %s, %s, %s, true, true, 'r') RETURNING id""",
        (job, client, fs, bytes.fromhex(sha), key, b"\x01" * 32, b"\x01" * 32)).fetchone()[0])
    conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (efm, job))
    return job


BEFORE = model(["FY26-27", "FY26-27Q1"], [
    fig("revenue_invoiced", "FY26-27Q1", "1200000"), fig("operating_spend", "FY26-27Q1", "800000"),
    fig("closing_cash", "FY26-27Q1", "250000.50"), fig("contribution_pct", "FY26-27Q1", "0.3125", "pct")])
FULL = [(date(2026, 4, 1), date(2026, 9, 30))]


def after(q1_revenue="1200000", opening="250000.50", registry=REG):
    return model(["FY26-27", "FY26-27Q1", "FY26-27Q2"], [
        fig("revenue_invoiced", "FY26-27Q1", q1_revenue), fig("revenue_invoiced", "FY26-27Q2", "1380000"),
        fig("operating_spend", "FY26-27Q1", "800000"), fig("operating_spend", "FY26-27Q2", "760000"),
        fig("closing_cash", "FY26-27Q1", "250000.50"), fig("opening_cash", "FY26-27Q2", opening),
        fig("contribution_pct", "FY26-27Q1", "0.3125", "pct"), fig("contribution_pct", "FY26-27Q2", "0.2980", "pct")],
        months={"FY26-27Q2": [{"key": "2026-07", "revenue_invoiced": "400000"},
                              {"key": "2026-08", "revenue_invoiced": "460000"},
                              {"key": "2026-09", "revenue_invoiced": "520000"}],
                "FY26-27Q1": [{"key": "2026-06", "revenue_invoiced": "410000"}]}, registry=registry)


@pytest.fixture
def people(conn):
    owner, reviewer = _user(conn, "analyst"), _user(conn, "reviewer")
    tag = uuid.uuid4().hex[:8].upper()
    client = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by)
           VALUES (%s, 'Quarter Traders (synthetic)', 'IN', 'wholesale', 'INR', 4, %s::jsonb, true, %s) RETURNING id""",
        (f"C-Q{tag}", IN_LOCALE, owner)).fetchone()[0])
    return client, owner, reviewer


def setup(conn, people, after_doc, covered=FULL, before_doc=BEFORE):
    client, owner, reviewer = people
    base = _job(conn, client, owner, reviewer, before_doc)
    job = _job(conn, client, owner, reviewer, after_doc, recheck_of=base, covered=covered)
    return job


def diffs(conn, job):
    return {(r[0], r[1]): r[2:] for r in conn.execute(
        """SELECT metric_id, view, period_before, period_after, comparable, direction, change_dec::text,
                  not_comparable_reason, efm_sha256_before IS NOT NULL AND efm_sha256_after IS NOT NULL
             FROM rediag_diffs WHERE job_id = %s""", (job,)).fetchall()}


def test_golden_quarter_on_quarter(conn, people):
    job = setup(conn, people, after())
    out = R.compare_jobs(conn, job)
    assert out.status == "passed", out.note
    d = diffs(conn, job)
    assert d[("revenue_invoiced", "quarter")][:4] == ("FY26-27Q1", "FY26-27Q2", True, "improved")
    assert d[("revenue_invoiced", "quarter")][4] == "180000.0000000000"
    assert d[("operating_spend", "quarter")][3] == "improved"          # up_bad metric fell
    assert d[("contribution_pct", "quarter")][3] == "worse"
    assert all(v[-1] for v in d.values()), "both fingerprints on every row (H-6)"
    assert ("revenue_invoiced", "month") in d                         # month by month from the month-wise table
    assert {c["check_id"] for c in out.checks} == set(R.GATE_CHECKS)


def test_a_back_dated_correction_waits_for_a_person(conn, people):
    job = setup(conn, people, after(q1_revenue="1200500"))
    out = R.compare_jobs(conn, job)
    assert out.status == "waiting_person"
    assert out.restatements == [{"metric_id": "revenue_invoiced", "period": "FY26-27Q1",
                                 "before": "1200000.0000000000", "after": "1200500.0000000000"}]


def test_a_balance_that_does_not_carry_over_blocks(conn, people):
    job = setup(conn, people, after(opening="250000.49"))
    out = R.compare_jobs(conn, job)
    assert out.status == "failed"
    assert out.broken_balances == [{"account": "all bank accounts (cash)", "closing_before": "250000.50",
                                    "opening_after": "250000.49", "difference": "-0.01"}]


def with_accounts(doc, quarter, bank=(), loan=()):
    """A copy of `doc` holding step 8's per-account balances for one quarter (CONTRACT §7 `account_balances`)."""
    tables = dict(doc["tables"], account_balances={quarter: {
        "bank": [{"account": a, "files": [f"F{i}"], "opening": o, "closing": c} for i, (a, o, c) in enumerate(bank)],
        "loan": [{"facility": f, "source": "statement", "opening": o, "closing": c} for f, o, c in loan]}})
    return dict(doc, tables=tables)


TWO_BANKS_BEFORE = [("main", "100000.00", "150000.25"), ("statement:F2", "20000.00", "100000.25")]
LOANS_BEFORE = [("TL-001", "900000.00", "850000.00")]


def per_account_setup(conn, people, bank_after, loan_after=(("TL-001", "850000.00", "800000.00"),)):
    before = with_accounts(BEFORE, "FY26-27Q1", TWO_BANKS_BEFORE, LOANS_BEFORE)
    return setup(conn, people, with_accounts(after(), "FY26-27Q2", bank_after, loan_after), before_doc=before)


def test_every_account_that_carries_over_passes_per_account(conn, people):
    # the accounts are named by file in each job, so this quarter's keys differ: they chain by exact balance
    job = per_account_setup(conn, people, [("main", "150000.25", "170000.00"),
                                           ("statement:F9", "100000.25", "90000.00")])
    out = R.compare_jobs(conn, job)
    assert out.status == "passed", out.note
    h4 = next(c for c in out.checks if c["check_id"] == "H-4")
    assert h4["pass"] and h4["note"] == "every account carries over exactly (3 account(s))"


def test_one_cent_on_one_account_blocks_and_names_it(conn, people):
    # the change request's acceptance test: blocked with the account, both balances and the difference
    job = per_account_setup(conn, people, [("main", "150000.25", "170000.00"),
                                           ("statement:F9", "100000.24", "90000.00")])
    out = R.compare_jobs(conn, job)
    assert out.status == "failed"
    assert out.broken_balances == [{"account": "bank account statement:F2", "closing_before": "100000.25",
                                    "opening_after": "100000.24", "difference": "-0.01"}]


def test_an_account_missing_this_quarter_blocks(conn, people):
    job = per_account_setup(conn, people, [("main", "150000.25", "170000.00")])
    out = R.compare_jobs(conn, job)
    assert out.status == "failed"
    assert out.broken_balances == [{"account": "bank account statement:F2 (not in this quarter's records)",
                                    "closing_before": "100000.25", "opening_after": None, "difference": None}]
    assert "no opening balance this quarter" in out.note


def test_a_loan_that_does_not_carry_over_blocks(conn, people):
    job = per_account_setup(conn, people, [("main", "150000.25", "170000.00"),
                                           ("statement:F9", "100000.25", "90000.00")],
                            loan_after=[("TL-001", "849000.00", "800000.00")])
    out = R.compare_jobs(conn, job)
    assert out.status == "failed"
    assert out.broken_balances == [{"account": "loan TL-001", "closing_before": "850000.00",
                                    "opening_after": "849000.00", "difference": "-1000"}]


def test_a_new_account_opened_at_zero_and_a_repaid_loan_do_not_block(conn, people):
    job = setup(conn, people,
                with_accounts(after(), "FY26-27Q2", [("main", "150000.25", "1"), ("statement:F9", "0.00", "5")]),
                before_doc=with_accounts(BEFORE, "FY26-27Q1", [("main", "1", "150000.25")],
                                         [("TL-002", "100.00", "0.00")]))
    assert R.compare_jobs(conn, job).status == "passed"


def test_an_older_model_without_account_balances_checks_totals_and_says_so(conn, people):
    job = setup(conn, people, with_accounts(after(), "FY26-27Q2", [("main", "250000.50", "1")]))
    out = R.compare_jobs(conn, job)
    h4 = next(c for c in out.checks if c["check_id"] == "H-4")
    assert out.status == "passed" and h4["pass"]
    assert "totals only" in h4["note"]


def test_a_missing_month_is_not_compared(conn, people):
    job = setup(conn, people, after(), covered=[(date(2026, 4, 1), date(2026, 8, 31))])     # no September
    assert R.compare_jobs(conn, job).status == "passed"
    row = diffs(conn, job)[("revenue_invoiced", "quarter")]
    assert row[2] is False and row[3] is None and row[5] == "Sep missing"


def test_a_changed_registry_with_no_recorded_definitions_is_not_comparable(conn, people):
    job = setup(conn, people, after(registry="reg-draft:" + "b" * 64))
    assert R.compare_jobs(conn, job).status == "passed"
    row = diffs(conn, job)[("revenue_invoiced", "quarter")]
    assert row[2] is False and row[5] == "definition changed"


def test_a_job_that_rechecks_nothing_is_left_alone(conn, people):
    client, owner, reviewer = people
    assert R.compare_jobs(conn, _job(conn, client, owner, reviewer, BEFORE)) is None


# ---- what the client sees: the view, block 1b, section 1a, the before-and-after report (A4, A5, D-14) -------------

def test_the_view_and_the_report(conn, people):
    from pg.prescribe.dashspec import since_block
    from pg.rediagnosis import report as REP
    from pg.rediagnosis.view import since_last_time
    from pg.render.document import section_1a_markdown

    job = setup(conn, people, after())
    R.compare_jobs(conn, job)
    v = since_last_time(conn, job)
    quarter = next(x for x in v["views"] if x["view"] == "quarter")
    sales = next(r for r in quarter["rows"] if r["metric_id"] == "revenue_invoiced")
    assert sales["sentence"].endswith(": improved.") and sales["change_text"] == "+15.0%"
    margin = next(r for r in quarter["rows"] if r["metric_id"] == "contribution_pct")
    assert margin["change_text"].endswith("pts"), "ratios move in percentage points (H-7)"
    assert v["fingerprints"]["before"] and v["fingerprints"]["after"]

    block = since_block(v)
    assert block["title"] == "Since last time" and block["projection_line"].startswith("A projection is not a promise")
    md = section_1a_markdown(v)
    assert md.startswith("## 1a. Since the last diagnosis") and "| Figure | Last time | Now | Change | Result |" in md

    built = REP.build(v, client_name="Quarter Traders (synthetic)", job_code="J-Q", generated_on="2026-11-27")
    assert built.passed, [c for c in built.checks if not c["pass"]]
    assert {c["check_id"] for c in built.checks} == {"D14-1", "D14-2", "D14-3", "D14-4", "D14-5", "D14-6", "H-10"}
    rid = REP.store(conn, job, v, built)
    n = conn.execute("SELECT count(*) FROM before_after_rows WHERE report_id = %s", (rid,)).fetchone()[0]
    assert n == sum(len(x["rows"]) for x in v["views"])


def test_the_writer_is_served_section_1a_on_a_recheck_job_only(conn, people):
    """write_playbook@v5 [3] (owner approved 2026-12-02): the flag, the earlier job's code and section 1a exactly as
    code prints it; a first diagnosis gets the flag alone."""
    from services.orchestrator.write_step import recheck_text
    from pg.rediagnosis.view import since_last_time
    from pg.render.document import section_1a_markdown

    client, owner, reviewer = people
    assert recheck_text(conn, _job(conn, client, owner, reviewer, BEFORE)) == "is_recheck: no"
    job = setup(conn, people, after())
    R.compare_jobs(conn, job)
    text = recheck_text(conn, job)
    baseline = conn.execute("SELECT b.code FROM jobs j JOIN jobs b ON b.id = j.recheck_of_job_id WHERE j.id = %s",
                            (job,)).fetchone()[0]
    assert text.startswith("is_recheck: yes") and f"Earlier job: {baseline}" in text
    assert text.endswith(section_1a_markdown(since_last_time(conn, job)))


def test_the_report_is_held_on_causal_or_payment_wording_and_on_a_lost_figure(conn, people):
    from pg.rediagnosis import report as REP
    from pg.rediagnosis.view import since_last_time

    job = setup(conn, people, after())
    R.compare_jobs(conn, job)
    v = since_last_time(conn, job)
    bad = dict(v, what_not_why="Thanks to the new process, margin rose. Pay now with the payment link.")
    checks = {c["check_id"]: c for c in REP.build(bad, client_name="x", job_code="J", generated_on="d").checks}
    assert not checks["D14-4"]["pass"] and checks["D14-4"]["note"].startswith("CAUSAL_CLAIM_FOUND")
    assert not checks["D14-6"]["pass"]
    built = REP.build(v, client_name="x", job_code="J", generated_on="d")
    shown = next(r for x in v["views"] for r in x["rows"] if r["comparable"])
    lost = built.html.replace(shown["display_after"], "?")
    assert not {c["check_id"]: c for c in REP.checks(lost, v, built.rows)}["H-10"]["pass"]


def test_a_seasonal_dip_is_not_headlined_as_worse(conn, people):
    # H-12: sales fell from the busy first quarter, but rose on the same quarter last year; the headline (and the
    # improved/worse lists, section 1a and block 1b) lead with the year-on-year view for a seasonal metric
    from pg.prescribe.dashspec import since_block
    from pg.rediagnosis.view import since_last_time
    from pg.render.document import section_1a_markdown

    before = model(["FY25-26", "FY25-26Q2", "FY26-27", "FY26-27Q1"], [
        fig("revenue_invoiced", "FY25-26Q2", "1000000"), fig("revenue_invoiced", "FY26-27Q1", "1500000"),
        fig("closing_cash", "FY26-27Q1", "250000.50")])
    after_doc = model(["FY26-27", "FY26-27Q1", "FY26-27Q2"], [
        fig("revenue_invoiced", "FY26-27Q1", "1500000"), fig("revenue_invoiced", "FY26-27Q2", "1200000"),
        fig("closing_cash", "FY26-27Q1", "250000.50"), fig("opening_cash", "FY26-27Q2", "250000.50")])
    job = setup(conn, people, after_doc, before_doc=before)
    assert R.compare_jobs(conn, job).status == "passed"
    v = since_last_time(conn, job)
    quarter = next(r for x in v["views"] if x["view"] == "quarter" for r in x["rows"]
                   if r["metric_id"] == "revenue_invoiced")
    assert quarter["direction"] == "worse"                       # still shown, in its own table
    head = next(r for r in v["headline"] if r["metric_id"] == "revenue_invoiced")
    assert (head["headline_view"], head["direction"]) == ("year_on_year", "improved")
    assert "revenue_invoiced" in {r["metric_id"] for r in v["improved"]}
    assert "revenue_invoiced" not in {r["metric_id"] for r in v["worse"]}
    md = section_1a_markdown(v)
    assert md.index("### The main change for each figure") < md.index("### Quarter on quarter")
    assert head["sentence"] in md and "rises and falls with the seasons" in md
    block = since_block(v)
    assert next(r for r in block["headline"] if r["metric_id"] == "revenue_invoiced")["direction"] == "improved"


def test_a_restatement_is_on_the_signoff_list_and_holds_approval_until_confirmed(conn, people):
    # H-3 / 04 §16 group 17: both values and both sources; approval waits while one is unconfirmed
    from pg.signoff import approval as A
    from pg.signoff import looklist as L

    job = setup(conn, people, after(q1_revenue="1200500"))
    assert R.compare_jobs(conn, job).status == "waiting_person"
    items = L._g17_restatements(conn, job)
    (open_item,) = [i for i in items if i["group"] == "restatements"]
    assert open_item["kind"] == "restatement_unconfirmed" and open_item["needs_judgement"]
    assert "from 1200000 in J-Q" in open_item["text"] and "to 1200500 in J-Q" in open_item["text"]
    assert open_item["text"].count("locked numbers") == 2, "both sources named"
    assert "has not confirmed them yet" in A.build_check_wait(conn, job)

    _, owner, _ = people
    conn.execute("UPDATE rediag_restatements SET confirmed_by = %s, confirmed_at = now() WHERE job_id = %s",
                 (owner, job))
    (done,) = [i for i in L._g17_restatements(conn, job) if i["group"] == "restatements"]
    assert done["kind"] is None and "confirmed by Run test on" in done["text"]
    assert "has not confirmed" not in (A.build_check_wait(conn, job) or "")


def test_figures_not_compared_are_listed_for_signoff(conn, people):
    from pg.signoff import looklist as L

    job = setup(conn, people, after(), covered=[(date(2026, 4, 1), date(2026, 8, 31))])     # no September
    R.compare_jobs(conn, job)
    texts = [i["text"] for i in L._g17_restatements(conn, job) if i["group"] == "not_comparable"]
    assert "revenue_invoiced (quarter, FY26-27Q2): not comparable (Sep missing)." in texts


def test_an_edited_locked_model_is_refused(conn, people):
    # H-6: "before" and "after" are read only from locked models that still match their fingerprint
    from pg import storage

    job = setup(conn, people, after())
    base = conn.execute("SELECT recheck_of_job_id FROM jobs WHERE id = %s", (job,)).fetchone()[0]
    key = conn.execute("SELECT r2_key FROM efm_versions WHERE job_id = %s", (base,)).fetchone()[0]
    storage.put_bytes(key, storage.get_bytes(key).replace(b"1200000", b"1300000"))
    out = R.compare_jobs(conn, job)
    assert out.status == "failed" and out.checks[0]["check_id"] == "H-6"
    assert "fingerprint" in out.note
    assert conn.execute("SELECT count(*) FROM rediag_diffs WHERE job_id = %s", (job,)).fetchone()[0] == 0


def _done_action(conn, base, client, owner, action_id, metric):
    conn.execute(
        """INSERT INTO followups (job_id, client_id, followup_key, kind, rule_id, source_ref, metric_refs, title_enc,
                                  body_enc, owner_role, due_on, status, note_enc, done_by, done_via, done_at)
           VALUES (%s, %s, %s, 'action_due', 'fu_action_due', %s, %s, %s, %s, 'owner', %s, 'done', %s, %s, 'web',
                   now())""",
        (base, client, f"action:{action_id}", f"action:{action_id}", [metric], b"t", b"b", date(2026, 8, 1),
         b"done", owner))


def test_did_the_fix_work_uses_last_quarters_target_and_never_measures_a_mismatch(conn, people, monkeypatch):
    # H-13: the projected value comes only from last quarter's locked set (tag A, labelled an assumption); the
    # measured change uses the same comparison; a figure not compared like with like reads "Not measured yet"
    from types import SimpleNamespace

    from pg.analysis import findings, step10_data, targets
    from pg.diagnose import locked_view
    from pg.rediagnosis.view import NOT_MEASURED, since_last_time

    client, owner, _ = people
    job = setup(conn, people, after())
    base = conn.execute("SELECT recheck_of_job_id::text FROM jobs WHERE id = %s", (job,)).fetchone()[0]
    _done_action(conn, base, client, owner, "A1", "closing_cash")
    _done_action(conn, base, client, owner, "A2", "contribution_pct")
    _done_action(conn, base, client, owner, "A3", "operating_spend")
    plan = [{"action_id": "A1", "owner_role": "Finance lead", "metric": "closing_cash", "status": "projection",
             "from": {"value": "₹2.5 L"}, "to": {"value": "₹3.0 L"}},
            {"action_id": "A2", "owner_role": "Owner", "metric": "contribution_pct", "status": "projection",
             "from": {"value": "31.3%"}, "to": {"value": "33.0%"}},
            {"action_id": "A9", "owner_role": "Owner", "metric": "money_in", "status": "projection",
             "from": {"value": "1"}, "to": {"value": "2"}}]                 # not marked done: never shown
    monkeypatch.setattr(findings, "step10_findings", lambda *a, **k: [{"payload": {}}])
    monkeypatch.setattr(step10_data, "client_info", lambda *a, **k: SimpleNamespace(
        country="IN", fy_start_month=4, industry_group="wholesale"))
    monkeypatch.setattr(locked_view, "LockedView", lambda *a, **k: None)
    monkeypatch.setattr(targets, "build_targets", lambda *a, **k: plan)
    R.compare_jobs(conn, job)
    fixes = {f["action_id"]: f for f in since_last_time(conn, job)["fixes"]}
    assert set(fixes) == {"A1", "A2"}                                    # A3 has no target; A9 was not done
    a1 = fixes["A1"]
    assert a1["projected"] == {"from": "₹2.5 L", "to": "₹3.0 L", "tag": "A", "label": "assumption"}
    assert a1["measured"] is None and a1["measured_text"] == NOT_MEASURED  # no closing cash this quarter
    a2 = fixes["A2"]
    assert a2["measured"] is not None and a2["measured"]["change"].endswith("pts")
    assert a2["measured"]["wording"] == "worse" and a2["measured_text"] is None


def _step10_gate(conn, job, monkeypatch):
    """Gate G10 of the real AnalyseStep on a re-check job, with the analysis half stubbed as accepted (that half has
    its own tests); the quarterly half runs for real through _recheck_gate (change request A-6)."""
    from types import SimpleNamespace

    from services.orchestrator import analyse_step as S
    from services.orchestrator.engine import StepCtx

    monkeypatch.setattr(S.AnalyseStep, "_decide", lambda self, ctx: (1, SimpleNamespace(status="PASS"), None))
    monkeypatch.setattr(S.D, "step10_tasks", lambda *a, **k: [SimpleNamespace(kind="analyse", accepted=True,
                                                                              id="t-1")])
    client = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job,)).fetchone()[0]
    ctx = StepCtx(conn=conn, job={"id": job, "client_id": client}, step={}, tasks=[], settings={})
    return S.AnalyseStep().gate(ctx)


def test_step_10_passes_waits_or_stops_on_the_quarterly_checks(conn, people, monkeypatch):
    passed = _step10_gate(conn, setup(conn, people, after()), monkeypatch)
    assert passed.outcome == "passed"
    assert {"XF-6", "H-2", "H-3", "H-4", "H-5"} <= {c["check_id"] for c in passed.checks}
    waiting = _step10_gate(conn, setup(conn, people, after(q1_revenue="1200500")), monkeypatch)
    assert waiting.outcome == "waiting_person" and "confirms each restatement" in waiting.note
    stopped = _step10_gate(conn, setup(conn, people, after(opening="250000.49")), monkeypatch)
    assert stopped.is_bug and any(c["check_id"] == "H-4" and not c["pass"] for c in stopped.checks)


def _approve(conn, job, people):
    client, _, reviewer = people
    sha = conn.execute("SELECT e.sha256 FROM jobs j JOIN efm_versions e ON e.id = j.current_efm_id WHERE j.id = %s",
                       (job,)).fetchone()[0]
    conn.execute("""INSERT INTO approvals (job_id, client_id, reviewer_id, efm_sha256, look_list_sha256, decision, via,
                                           step_up_at, signature, kms_sign_key_id)
                    VALUES (%s, %s, %s, %s, %s, 'approved', 'web', now(), %s, 'test-key')""",
                 (job, client, reviewer, sha, b"\x02" * 32, b"sig"))


def test_an_approved_recheck_gets_its_report_automatically_once(conn, people, monkeypatch):
    # A-10, Q-D14-1: made by code when the re-check job is approved; once per approved locked version
    from contextlib import nullcontext

    import pg.db.connect as DB
    from pg.rediagnosis import report as REP

    job = setup(conn, people, after())
    R.compare_jobs(conn, job)
    monkeypatch.setattr(DB, "connect", lambda *a, **k: nullcontext(conn))
    assert REP.make_pending() == 0                       # not approved yet: nothing is made
    _approve(conn, job, people)
    assert REP.make_pending() == 1
    assert REP.make_pending() == 0                       # the same approved version is never made twice
    checks, xlsx_key, xlsx_sha = conn.execute("""SELECT checks, xlsx_r2_key, xlsx_sha256 FROM before_after_reports
                                                  WHERE job_id = %s""", (job,)).fetchone()
    assert all(c["pass"] for c in checks if c["check_id"] != "PDF")
    assert any(c["check_id"] == "XLSX" and c["pass"] for c in checks)        # A-10: the Excel twin, read back twice
    from hashlib import sha256

    from pg.storage import get_bytes
    assert xlsx_key.endswith(".xlsx") and sha256(get_bytes(xlsx_key)).digest() == bytes(xlsx_sha)


def test_a_report_without_a_pdf_is_held_on_a_server_and_marked_locally(conn, people, monkeypatch):
    from pg.rediagnosis import report as REP

    job = setup(conn, people, after())
    R.compare_jobs(conn, job)
    monkeypatch.setattr(REP, "render_pdf", lambda page: None)
    monkeypatch.setenv("PG_ENV", "production")
    assert REP.make_for_job(conn, job) is None
    held = conn.execute("SELECT text FROM notifications WHERE job_id = %s", (job,)).fetchall()
    assert any("PDF: the PDF could not be made" in t for (t,) in held)
    monkeypatch.setenv("PG_ENV", "local")
    rid = REP.make_for_job(conn, job)
    checks, pdf_key = conn.execute("SELECT checks, pdf_r2_key FROM before_after_reports WHERE id = %s",
                                   (rid,)).fetchone()
    assert pdf_key is None and {"check_id": "PDF", "pass": False,
                                "note": "not rendered here: needs WeasyPrint (server image)"} in checks


def test_section_1a_and_block_1b_read_back_and_a_changed_figure_is_caught(conn, people):
    # H-10: after the playbook and the dashboard are made, every figure of the comparison is read back exactly
    from types import SimpleNamespace

    from pg.final_checks import checks as FC
    from pg.prescribe.dashspec import since_block
    from pg.rediagnosis.view import since_last_time
    from pg.render.document import section_1a_markdown

    job = setup(conn, people, after())
    R.compare_jobs(conn, job)
    v = since_last_time(conn, job)
    md, block = section_1a_markdown(v), since_block(v)

    def run(filled, spec_block):
        b = SimpleNamespace(job=SimpleNamespace(since_last=v), filled_md=filled, dashboard_missing="none",
                            dashboard=SimpleNamespace(data={}, spec={"since_last_time": spec_block}))
        return {c["check_id"]: c for c in FC._since_last_read_back(b)}

    good = run(md, block)
    assert good["O1.since_last"]["pass"] and good["O1.since_last.dashboard"]["pass"]

    sales = next(r for x in v["views"] if x["view"] == "quarter" for r in x["rows"]
                 if r["metric_id"] == "revenue_invoiced")
    changed = md.replace(sales["display_after"], sales["display_after"].replace("8", "9", 1), 1)
    assert changed != md
    caught = run(changed, block)["O1.since_last"]
    assert caught["pass"] is False and caught["section"] == "s1a" and sales["display_after"] in caught["note"]

    import copy
    edited = copy.deepcopy(block)
    row = next(r for x in edited["views"] if x["view"] == "quarter" for r in x["rows"]
               if r["metric_id"] == "revenue_invoiced")
    row["wording"] = "worse"
    caught = run(md, edited)["O1.since_last.dashboard"]
    assert caught["pass"] is False and caught["send_to"] == "12b" and "revenue_invoiced (quarter" in caught["note"]


def test_no_read_back_on_a_job_that_rechecks_nothing():
    from types import SimpleNamespace

    from pg.final_checks import checks as FC
    assert FC._since_last_read_back(SimpleNamespace(job=SimpleNamespace(since_last=None))) == []


def test_a_first_quarter_recheck_catches_a_change_in_the_quarter_before_but_not_a_part_year(conn, people):
    # H-3 in Q1 (2026-12-02): the records start one quarter earlier, so last year's Q4 overlaps and a back-dated
    # change there is a restatement; last year's total is only partly covered by this job and is never compared
    before = model(["FY25-26", "FY25-26Q4"], [fig("revenue_invoiced", "FY25-26Q4", "900000"),
                                              fig("revenue_invoiced", "FY25-26", "3600000"),
                                              fig("closing_cash", "FY25-26Q4", "250000.50")])
    after_doc = model(["FY25-26", "FY25-26Q4", "FY26-27", "FY26-27Q1"], [
        fig("revenue_invoiced", "FY25-26Q4", "905000"), fig("revenue_invoiced", "FY25-26", "905000"),
        fig("revenue_invoiced", "FY26-27Q1", "1000000"), fig("closing_cash", "FY25-26Q4", "250000.50"),
        fig("opening_cash", "FY26-27Q1", "250000.50")])
    job = setup(conn, people, after_doc, before_doc=before, covered=[(date(2026, 1, 1), date(2026, 6, 30))])
    out = R.compare_jobs(conn, job)
    assert out.status == "waiting_person"
    assert [(r["metric_id"], r["period"]) for r in out.restatements] == [("revenue_invoiced", "FY25-26Q4")]
