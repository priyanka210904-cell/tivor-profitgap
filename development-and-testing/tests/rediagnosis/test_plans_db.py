"""Quarterly re-check plans on the database (change request A1, A-3, A-4; F-11 FT-91, FT-93, FT-94): due date in the
owner's time zone, one follow-up and one heads-up, the prepared drafts (records year to date, the two-versions
sentence, an email draft a person sends), nudges on days 7 and 14, lapsed at 45 with the admins told, waiting_files
and running once a person starts the re-check job. Synthetic client; everything is rolled back."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone

import psycopg
import pytest

from pg.rediagnosis import plans as P
from pg.rediagnosis import schedule as S

pytestmark = pytest.mark.usefixtures("database")
IN_LOCALE = '{"decimal":".","grouping":"2-2-3","date_order":"DMY"}'


@pytest.fixture(autouse=True)
def _kms(tmp_path, monkeypatch):
    from pg.crypto.fake_kms import create_key_file
    key = tmp_path / "fake-kms.key"
    create_key_file(key)
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(key))
    monkeypatch.delenv("PG_ENV", raising=False)


@pytest.fixture
def conn():
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        yield c
        c.rollback()


def _user(conn, role: str, tz: str) -> str:
    email = f"rediag-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute(
        """INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
           VALUES (%s, %s, 'Re-check test person', %s::role_t[], %s::jsonb) RETURNING id""",
        (f"test-{email}", email, [role], f'{{"tz":"{tz}","start":"00:00","end":"23:59"}}')).fetchone()[0])


@pytest.fixture
def world(conn):
    owner = _user(conn, "analyst", "Asia/Kolkata")
    admin = _user(conn, "admin", "Asia/Kolkata")
    tag = uuid.uuid4().hex[:8].upper()
    client = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                created_by)
           VALUES (%s, 'Re-check Traders (synthetic)', 'IN', 'wholesale', 'INR', 4, %s::jsonb, true, %s)
           RETURNING id""", (f"C-R{tag}", IN_LOCALE, owner)).fetchone()[0])
    delivered = datetime(2026, 8, 19, 20, 0, tzinfo=timezone.utc)        # 20 Aug 01:30 in India
    job = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot,
                             status, delivered_at)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'delivered', %s) RETURNING id""",
        (client, f"J-R{tag}", owner, admin, b"Margins fell", delivered)).fetchone()[0])
    for kind in ("bank_statement", "sales_register"):
        conn.execute(
            """INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                  kind_detected, original_ext, via)
               VALUES (%s, %s, 'document', 'pdf', %s, %s, 10, %s, '.pdf', 'web')""",
            (job, client, b"x.pdf", uuid.uuid4().bytes * 2, kind))
    d = {"job_id": job, "client_id": client, "owner_id": owner, "delivered_at": delivered,
         "client_name": "Re-check Traders (synthetic)", "fy_start_month": 4}
    return d, admin


def at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 6, 0, tzinfo=timezone.utc)     # 11:30 in India


def notes(conn, job_id: str) -> list[tuple[str, str]]:
    return conn.execute("SELECT kind, text FROM notifications WHERE job_id = %s ORDER BY created_at, kind",
                        (job_id,)).fetchall()


def plan(conn, job_id: str) -> dict:
    row = conn.execute("""SELECT id::text, state, next_due, nudges_sent, followup_id IS NOT NULL, lapsed_at
                            FROM rediag_plans WHERE baseline_job_id = %s""", (job_id,)).fetchone()
    return dict(zip(("id", "state", "due", "nudges", "followup", "lapsed_at"), row))


def test_the_plan_runs_from_scheduled_to_lapsed(conn, world):
    d, admin = world
    st = S.Settings()
    assert P.step_plan(conn, d, st, at(date(2026, 10, 14))) == "scheduled"
    p = plan(conn, d["job_id"])
    assert p["due"] == date(2026, 10, 15) and not p["followup"]          # Q2 (Apr-Mar) ends 30 Sep, + 15 days

    assert P.step_plan(conn, d, st, at(date(2026, 10, 15))) == "due"
    assert plan(conn, d["job_id"])["followup"]
    assert notes(conn, d["job_id"]) == [("heads_up", "Quarterly re-check due: Re-check Traders (synthetic)")]
    fu = conn.execute("SELECT kind, rule_id, due_on, status FROM followups WHERE job_id = %s",
                      (d["job_id"],)).fetchall()
    assert fu == [("recheck_data", "fu_rediagnosis_quarter", date(2026, 10, 15), "open")]

    prepared = P.prepared(conn, plan(conn, d["job_id"])["id"])
    assert prepared["records_window"] == {"quarter": "FY26-27Q2", "from": "2026-04-01", "to": "2026-09-30"}
    assert prepared["records"] == ["Bank statements, 1 Apr 2026 to 30 Sep 2026: PDF and Excel",
                                   "Sales register, 1 Apr 2026 to 30 Sep 2026: PDF and Excel"]
    assert prepared["email_draft"]["body"].startswith(P.TWO_VERSIONS)
    assert prepared["job_draft"]["recheck_of_job_id"] == d["job_id"]

    P.step_plan(conn, d, st, at(date(2026, 10, 15)))                       # again the same day: nothing new
    assert len(notes(conn, d["job_id"])) == 1
    assert conn.execute("SELECT count(*) FROM followups WHERE job_id = %s", (d["job_id"],)).fetchone()[0] == 1

    P.step_plan(conn, d, st, at(date(2026, 10, 22)))
    P.step_plan(conn, d, st, at(date(2026, 10, 29)))
    assert [k for k, _ in notes(conn, d["job_id"])].count("followup_due") == 2
    assert plan(conn, d["job_id"])["nudges"] == 2

    assert P.step_plan(conn, d, st, at(date(2026, 11, 29))) == "lapsed"
    told = conn.execute("SELECT user_id::text FROM notifications WHERE job_id = %s AND text LIKE 'Quarterly re-check "
                        "lapsed%%'", (d["job_id"],)).fetchall()
    assert (admin,) in told
    assert plan(conn, d["job_id"])["lapsed_at"] is not None


def test_a_started_recheck_waits_for_files_then_runs(conn, world):
    d, admin = world
    st = S.Settings()
    P.step_plan(conn, d, st, at(date(2026, 11, 21)))
    recheck = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status,
                             recheck_of_job_id)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'waiting_files', %s) RETURNING id""",
        (d["client_id"], f"J-R{uuid.uuid4().hex[:8].upper()}", d["owner_id"], admin, b"Margins fell",
         d["job_id"])).fetchone()[0])
    assert P.step_plan(conn, d, st, at(date(2026, 11, 22))) == "waiting_files"
    conn.execute("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                       original_ext, via)
                    VALUES (%s, %s, 'document', 'pdf', %s, %s, 10, '.pdf', 'web')""",
                 (recheck, d["client_id"], b"q.pdf", uuid.uuid4().bytes * 2))
    assert P.step_plan(conn, d, st, at(date(2026, 11, 23))) == "running"
    assert P.step_plan(conn, d, st, at(date(2027, 3, 1))) == "running"   # files in: never lapses


def test_a_newer_delivery_pauses_the_older_plan(conn, world):
    d, admin = world
    st = S.Settings()
    P.step_plan(conn, d, st, at(date(2026, 9, 1)))
    later = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)
    newer = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status,
                             delivered_at, recheck_of_job_id)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'delivered', %s, %s) RETURNING id""",
        (d["client_id"], f"J-R{uuid.uuid4().hex[:8].upper()}", d["owner_id"], admin, b"Margins fell", later,
         d["job_id"])).fetchone()[0])
    P.step_plan(conn, dict(d, job_id=newer, delivered_at=later), st, at(date(2026, 11, 3)))
    assert plan(conn, d["job_id"])["state"] == "paused"
    assert plan(conn, newer)["due"] == date(2027, 1, 15)                 # Q3 ends 31 Dec, + 15 days


def test_no_email_leaves_tivor():
    src = open(P.__file__, encoding="utf-8").read()
    assert "smtplib" not in src and "send_mail" not in src and "sendgrid" not in src.lower()


def test_a_lapsed_plan_asks_a_person_once_and_restarts_only_when_told(conn, world):
    """Owner decision 2026-12-02 ("ask a person"): no new records, no question; records after the lapse, one question
    to the job owner and the admins; the plan stays lapsed until the job owner or an admin restarts it; the new
    dates count from the restart."""
    from pg.core.errors import TivorError
    from pg.rediagnosis import actions as A

    d, admin = world
    st = S.Settings()
    conn.execute("UPDATE files SET uploaded_at = %s WHERE job_id = %s",
                 (datetime(2026, 8, 1, tzinfo=timezone.utc), d["job_id"]))
    assert P.step_plan(conn, d, st, at(date(2026, 11, 29))) == "lapsed"
    assert P.step_plan(conn, d, st, at(date(2026, 12, 1))) == "lapsed"
    ask = P.RESTART_ASK.format(client=d["client_name"])
    asked = lambda: conn.execute("SELECT user_id::text FROM notifications WHERE job_id = %s AND text = %s",   # noqa: E731
                                 (d["job_id"], ask)).fetchall()
    assert asked() == []

    later = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'waiting_files') RETURNING id""",
        (d["client_id"], f"J-R{uuid.uuid4().hex[:8].upper()}", d["owner_id"], admin, b"Margins fell")).fetchone()[0])
    conn.execute("""INSERT INTO files (job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                                       original_ext, via, uploaded_at)
                    VALUES (%s, %s, 'document', 'pdf', %s, %s, 10, '.pdf', 'web', %s)""",
                 (later, d["client_id"], b"q.pdf", uuid.uuid4().bytes * 2, datetime(2026, 12, 2, tzinfo=timezone.utc)))
    assert P.step_plan(conn, d, st, at(date(2026, 12, 3))) == "lapsed"        # never restarts by itself
    assert P.step_plan(conn, d, st, at(date(2026, 12, 4))) == "lapsed"
    told = [u for (u,) in asked()]
    assert {d["owner_id"], admin} <= set(told) and len(told) == len(set(told))   # asked once, each person once

    stranger = _user(conn, "analyst", "Asia/Kolkata")
    with pytest.raises(TivorError) as refused:
        A.restart_apply(conn, stranger, ["analyst"], d["client_id"])
    assert refused.value.reason == "REFUSED_ROLE"
    assert A.restart_check(conn, admin, ["admin"], d["client_id"])["summary"].startswith("Restart quarterly tracking")
    assert A.restart_apply(conn, d["owner_id"], ["analyst"], d["client_id"])["state"] == "scheduled"
    row = conn.execute("""SELECT state, lapsed_at, restarted_by::text, restart_offered_at FROM rediag_plans
                           WHERE baseline_job_id = %s""", (d["job_id"],)).fetchone()
    assert row == ("scheduled", None, d["owner_id"], None)
    with pytest.raises(TivorError) as again:
        A.restart_apply(conn, admin, ["admin"], d["client_id"])
    assert again.value.reason == "VERSION_MOVED"

    conn.execute("UPDATE rediag_plans SET restarted_at = %s WHERE baseline_job_id = %s",
                 (datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc), d["job_id"]))
    assert P.step_plan(conn, d, st, at(date(2026, 12, 5))) == "scheduled"
    assert plan(conn, d["job_id"])["due"] == date(2027, 1, 15)               # Q3 ends 31 Dec, + 15 days
    assert A.plan_view(conn, d["client_id"])["plan"]["can_restart"] is False
