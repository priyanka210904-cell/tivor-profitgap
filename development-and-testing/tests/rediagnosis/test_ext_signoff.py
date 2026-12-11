"""H-11 at sign-off (change request 2026-11-22; 04 §19 "At sign-off"; add-on C-10 §10): before approval the engine
asks each source of a waiting job's industry lines again; a revision is a new fetch, the line is rebuilt and marked,
and the look list (group 17) says so; an outage keeps the line with its date; after approval only checksums are
checked, and a mismatch holds the report. Recorded responses only; synthetic clients."""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import date

import psycopg
import pytest

from pg.ext import compare as X
from pg.ext import registry as REG
from pg.ext import store
from tests.rediagnosis.test_ext import QUARTERS, SOURCE, Opener, bls_json


@pytest.fixture
def conn(database, tmp_path, monkeypatch):
    from pg.crypto.fake_kms import create_key_file
    key = tmp_path / "kms.key"
    create_key_file(key)
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(key))
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("BLS_API_KEY", "test-key")
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()


def _user(conn) -> str:
    e = f"h11-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, 'P', '{admin}', '{"tz":"UTC","start":"00:00","end":"23:59"}')
                               RETURNING id""", (f"t-{e}", e)).fetchone()[0])


@pytest.fixture
def waiting(conn, monkeypatch):
    """A re-check job waiting for its reviewer, with one industry line built on a stored BLS fetch."""
    owner, reviewer = _user(conn), _user(conn)
    reg = REG.load()
    p = dict(reg.pairings["retail_payroll_vs_payroll_cost"], status="approved", confirmed_by="owner",
             client_metric="revenue_invoiced", source_id=SOURCE)
    usable = replace(reg, pairings={p["pairing_id"]: p},
                     sources={k: dict(v, status="approved") for k, v in reg.sources.items()})
    monkeypatch.setattr(REG, "load", lambda *a, **k: usable)          # compare_job rebuilds with the same registry
    store.sync_sources(conn)
    store.approve(conn, SOURCE, owner)
    store.fetch(conn, SOURCE, 2025, 2026, opener=Opener(bls_json(QUARTERS)), today=date(2026, 11, 27))
    tag = uuid.uuid4().hex[:8].upper()
    client = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by) VALUES (%s, 'Shop (synthetic)', 'US', 'retail_ecom', 'USD', 1,
                   '{"decimal":".","grouping":"3","date_order":"MDY"}', true, %s) RETURNING id""",
        (f"C-H{tag}", owner)).fetchone()[0])
    conn.execute("""INSERT INTO ext_naics_map (client_id, naics_code, basis, confirmed_by, confirmed_at)
                    VALUES (%s, '452210', 'confirmed with the client', %s, now())""", (client, owner))
    job = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'in_review') RETURNING id""",
        (client, f"J-H{tag}", owner, reviewer, b"synthetic")).fetchone()[0])
    base = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'delivered') RETURNING id""",
        (client, f"J-H{tag}B", owner, reviewer, b"synthetic")).fetchone()[0])
    conn.execute(
        """INSERT INTO rediag_diffs (client_id, job_id, baseline_job_id, efm_sha256_before, efm_sha256_after,
               metric_id, view, period_before, period_after, value_before, value_after, display_before, display_after,
               tag_before, tag_after, basis_before, basis_after, comparable, change_kind, change_dec, pct_change,
               direction, wording, engines_equal, rule_version)
           VALUES (%s, %s, %s, '\\x01', '\\x02', 'revenue_invoiced', 'year_on_year', 'FY2025Q3', 'FY2026Q3', 100, 104,
                   '$100', '$104', 'V', 'V', '{}'::jsonb, '{}'::jsonb, true, 'change', 4, 0.04, 'improved', 'improved',
                   true, 'rediagnosis@1')""", (client, job, base))
    (line,) = X.compare_job(conn, job, usable)
    assert line.fetch_id is not None
    return job


def test_a_revision_before_approval_is_a_new_fetch_and_shows_on_the_look_list(conn, waiting):
    from pg.signoff.looklist import _g17_restatements
    revised = bls_json({**QUARTERS, "2026-09": "23.80"})
    done = X.recheck_for_review(conn, opener=Opener(revised))
    assert done["jobs"] >= 1 and done["revised"] >= 1
    flagged, rechecked = conn.execute("""SELECT bool_and(revised_at_signoff), bool_and(rechecked_at IS NOT NULL)
                                         FROM ext_comparison WHERE job_id = %s""", (waiting,)).fetchone()
    assert flagged and rechecked
    assert conn.execute("SELECT count(*) FROM ext_fetch WHERE source_id = %s", (SOURCE,)).fetchone()[0] >= 2
    assert any(i.get("kind") == "industry_revised" or "revised" in str(i) for i in _g17_restatements(conn, waiting))
    op = Opener(revised)
    X.recheck_for_review(conn, opener=op)                                # inside the interval: not asked again
    assert op.urls == []


def test_an_outage_keeps_the_line_and_waits_before_asking_again(conn, waiting):
    class Down:
        calls = 0

        def __call__(self, req, timeout=None):
            Down.calls += 1
            raise OSError("publisher down")

    before = conn.execute("SELECT fetch_id, vintage FROM ext_comparison WHERE job_id = %s", (waiting,)).fetchall()
    done = X.recheck_for_review(conn, opener=Down())
    assert done["failed"] >= 1
    after = conn.execute("SELECT fetch_id, vintage, revised_at_signoff FROM ext_comparison WHERE job_id = %s",
                         (waiting,)).fetchall()
    assert [r[:2] for r in after] == before and not any(r[2] for r in after)    # the line stays, with its date
    calls = Down.calls
    X.recheck_for_review(conn, opener=Down())
    assert Down.calls == calls


def test_after_approval_only_checksums_are_checked_and_a_mismatch_is_found(conn, waiting):
    from pg.storage import put_bytes
    assert X.verify_lines(conn, waiting) == []
    fid, key = conn.execute("""SELECT f.fetch_id, f.raw_r2_key FROM ext_comparison x JOIN ext_fetch f USING (fetch_id)
                               WHERE x.job_id = %s""", (waiting,)).fetchone()
    put_bytes(key, b"changed on disk")
    assert X.verify_lines(conn, waiting) == [int(fid)]


def test_the_report_no_longer_asks_the_source_after_approval():
    src = open("packages/py/pg/rediagnosis/report.py", encoding="utf-8").read()
    assert "recheck_at_signoff" not in src and "verify_lines" in src
