"""One quarterly re-check from the reminder to the before-and-after report, in order, on one synthetic client
(change request 2026-11-22 A-3 to A-13; H-3, H-10, H-13). The pieces have their own tests; this one proves they hand
over to each other: the plan falls due after the quarter closes, a person starts the re-check, its records arrive,
step 10 waits for a restatement until a person confirms it, the sign-off list and the writer see the comparison, and
the approved job gets its report once. AI work is not run here (no AI in tests); the analysis half of step 10 is
stubbed as accepted, as in test_run_db. Everything is rolled back."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from pg.rediagnosis import actions as A
from pg.rediagnosis import plans as P
from pg.rediagnosis import run as R
from pg.rediagnosis import schedule as S
from tests.rediagnosis.test_run_db import (FULL, _approve, _files, _job, _step10_gate, after, conn,  # noqa: F401
                                           people, BEFORE)

pytestmark = pytest.mark.usefixtures("database")


@pytest.fixture(autouse=True)
def _kms(tmp_path, monkeypatch):
    from pg.crypto.fake_kms import create_key_file
    key = tmp_path / "fake-kms.key"
    create_key_file(key)
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", str(key))
    monkeypatch.delenv("PG_ENV", raising=False)


def test_a_quarterly_recheck_runs_from_the_reminder_to_the_report(conn, people, monkeypatch):
    from contextlib import nullcontext

    import pg.db.connect as DB
    from pg.prescribe.dashspec import since_block
    from pg.rediagnosis import report as REP
    from pg.rediagnosis.view import read_back, since_last_time
    from pg.render.document import section_1a_markdown
    from pg.signoff import looklist as L
    from services.orchestrator.write_step import recheck_text

    client, owner, reviewer = people
    base = _job(conn, client, owner, reviewer, BEFORE)
    conn.execute("UPDATE jobs SET status = 'delivered' WHERE id = %s", (base,))
    d = {"job_id": base, "client_id": client, "owner_id": owner, "client_name": "Quarter Traders (synthetic)",
         "delivered_at": datetime(2026, 8, 20, 6, 0, tzinfo=timezone.utc), "fy_start_month": 4}
    st = S.Settings()

    # 1. The reminder falls due 15 days after the quarter that ends on or after the delivery (Q2: 30 Sep).
    assert P.step_plan(conn, d, st, datetime(2026, 10, 14, 6, 0, tzinfo=timezone.utc)) == "scheduled"
    assert P.step_plan(conn, d, st, datetime(2026, 10, 15, 6, 0, tzinfo=timezone.utc)) == "due"
    plan = A.plan_view(conn, client)
    assert plan["plan"]["next_due"] == "2026-10-15" and plan["drafts"]["job_draft"]["recheck_of_job_id"] == base
    assert plan["drafts"]["records_window"]["from"] == "2026-04-01"          # year to date: overlap with Q1

    # 2. A person starts the re-check job (New job pre-filled) and the client's records arrive.
    assert A.recheck_target(conn, client, base) == base
    job = _job(conn, client, owner, reviewer, after(q1_revenue="1200500"), recheck_of=base, covered=FULL)
    assert P.step_plan(conn, d, st, datetime(2026, 10, 20, 6, 0, tzinfo=timezone.utc)) == "running"

    # 3. Step 10 compares both locked numbers and waits: last quarter's sales changed in the new records (H-3).
    waiting = _step10_gate(conn, job, monkeypatch)
    assert waiting.outcome == "waiting_person"
    assert [i for i in L._g17_restatements(conn, job) if i["kind"] == "restatement_unconfirmed"]

    # 4. A person confirms the restatement; both values stay; step 10 passes.
    done = A.restatement_apply(conn, owner, ["analyst"], job, "revenue_invoiced", "FY26-27Q1")
    assert done["before"].startswith("1200000") and done["after"].startswith("1200500")
    passed = _step10_gate(conn, job, monkeypatch)
    assert passed.outcome == "passed" and {"XF-6", "H-2", "H-3", "H-4", "H-5"} <= {c["check_id"] for c in passed.checks}
    assert not [i for i in L._g17_restatements(conn, job) if i["kind"] == "restatement_unconfirmed"]

    # 5. What the client and the writer see comes from one view; section 1a and block 1b read back exactly (H-10).
    view = since_last_time(conn, job)
    md = section_1a_markdown(view)
    assert read_back(md, view) == []
    assert since_block(view)["title"] == "Since last time"
    assert recheck_text(conn, job).endswith(md)

    # 6. The approved re-check gets its before-and-after report once, with the Excel twin read back.
    monkeypatch.setattr(DB, "connect", lambda *a, **k: nullcontext(conn))
    _approve(conn, job, people)
    assert REP.make_pending() == 1 and REP.make_pending() == 0
    report = A.report_view(conn, job)["report"]
    assert report["excel"] == "ready"
    assert all(c["pass"] for c in report["checks"] if c["check_id"] != "PDF")   # PDF needs WeasyPrint's image
