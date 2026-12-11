"""Phase 3 lane monitor (08 Phase 3 "Lane monitor"; 07 §6.3 M4, M5; 02 §9.3 job clock, §10.5; 05 §5 job page).

Checks: the snapshot counts AI sessions online per AI (a work session used in the presence window, by a person who is
present and inside working hours), queued AI work and the oldest waiting age per job, and the jobs waiting for an AI
helper with how long; M4 fires at 30 minutes (job members + admins) and at 2 hours (admins), never below, never twice;
M5 fires when an AI has queued work and nobody online during working hours, never otherwise; AI-wait minutes
accumulate across two waits and stop counting at the moment work is claimed; the job view and the technical view
show the number as a string.

Every test makes its own synthetic jobs (code T-…) and people, and scopes the monitor to them, so jobs left running
by other suites never change the result. Time is injected by moving timestamps back.
"""

from __future__ import annotations

import json
import uuid

import pytest

from pg.db.connect import connect
from services.api import mock
from services.orchestrator import engine, monitor
from services.orchestrator.engine import GateResult, StepCtx

ALL_KEYS = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "10a", "10b", "10c", "11", "12", "12b", "13", "14", "15"]
ALL_DAY = json.dumps({"tz": "UTC", "start": "00:00", "end": "23:59:59"})


# --- fixtures and helpers -------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _cancel_test_jobs():
    yield
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'T-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'T-%' AND status <> 'cancelled'")


def _person(roles: tuple[str, ...] = ("analyst",), present: bool = True) -> str:
    tag = uuid.uuid4().hex[:8]
    with connect() as conn:
        pid = str(conn.execute(
            """INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
               VALUES (%s, %s, %s, %s::role_t[], %s::jsonb) RETURNING id""",
            (f"test-mon-{tag}", f"mon-{tag}@test.tivor.local", f"Test Monitor {tag}", list(roles), ALL_DAY)).fetchone()[0])
        if present:
            conn.execute("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
                            VALUES (%s, now(), 'web_heartbeat')""", (pid,))
    return pid


def _session(user_id: str, vendor: str = "chatgpt", idle_minutes: int = 0) -> str:
    client = "codex-dev" if vendor == "chatgpt" else "claude-code-dev"
    surface = "codex" if vendor == "chatgpt" else "claude_code"
    with connect() as conn:
        return str(conn.execute(
            """INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, last_used_at, expires_at)
               VALUES (%s, %s, %s, %s, 'test-canary', now() - make_interval(mins => %s), now() + interval '2 hours')
               RETURNING id""", (user_id, client, vendor, surface, idle_minutes)).fetchone()[0])


def _new_job(owner: str = mock.ANALYST_ID, reviewer: str = mock.REVIEWER_ID, vendor: str = "claude") -> str:
    with connect() as conn:
        return str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot, files_complete_at, clock_started_at)
               VALUES (%s, %s, %s, %s, %s, %s, 'running', %s::jsonb, now(), now()) RETURNING id""",
            (mock.CLIENT_ID, f"T-{uuid.uuid4().hex[:8]}", owner, reviewer, b"synthetic test problem", vendor,
             json.dumps({"retry_limit": {"default": 3, "write": 2}})),
        ).fetchone()[0])


class FakeStep:
    """Posts `tasks` pieces of AI work, then passes once none is open."""

    def __init__(self, tasks: int = 0):
        self.tasks = tasks

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        return [dict(kind="scope", role_class="worker", input_slice_ids=[], prompt_id="scope", prompt_version="v1",
                     schema_id="scoping", schema_version="v1", model_tier="judgment", priority=100)
                for _ in range(self.tasks)]

    def gate(self, ctx: StepCtx) -> GateResult:
        return GateResult.passed([{"check_id": "fake", "pass": True, "note": "fake step"}])


def _defs(**tasks: int) -> dict:
    return {k: FakeStep(tasks.get(f"s{k}", 0)) for k in ALL_KEYS}


def _run(job_id: str, defs: dict, ticks: int = 60) -> None:
    for _ in range(ticks):
        with connect() as conn:
            if not engine.tick(conn, job_id, defs):
                return


def _job_waiting_for_ai(n_tasks: int = 1, **kw) -> tuple[str, dict]:
    job = _new_job(**kw)
    defs = _defs(s2=n_tasks)
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, defs)
    return job, defs


def _tasks(job_id: str, status: str = "queued") -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute(
            "SELECT id::text FROM tasks WHERE job_id = %s AND status = %s ORDER BY created_at, id",
            (job_id, status)).fetchall()]


def _age_tasks(job_id: str, minutes: int, seconds: int = 0) -> None:
    with connect() as conn:
        conn.execute("""UPDATE tasks SET created_at = now() - make_interval(mins => %s, secs => %s)
                        WHERE job_id = %s AND status = 'queued'""", (minutes, seconds, job_id))


def _claim(task_id: str, user_id: str, claimed_minutes_ago: int) -> None:
    """What pg_task_claim leaves behind: a live lease and a claimed task (the claim code is another builder's)."""
    ws = _session(user_id, vendor="claude")
    with connect() as conn:
        conn.execute("""INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id, work_token_hash,
                                            claimed_at, heartbeat_at, expires_at)
                        VALUES (%s, %s, 'claude', 'claude-code-dev', %s, %s,
                                now() - make_interval(mins => %s), now(), now() + interval '15 minutes')""",
                     (task_id, user_id, ws, uuid.uuid4().bytes, claimed_minutes_ago))
        conn.execute("UPDATE tasks SET status = 'claimed' WHERE id = %s", (task_id,))


def _finish(task_id: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE leases SET ended_at = now(), end_reason = 'submitted' WHERE task_id = %s AND ended_at IS NULL",
                     (task_id,))
        conn.execute("UPDATE tasks SET status = 'accepted' WHERE id = %s", (task_id,))


def _move_wait_start(job_id: str, minutes: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE jobs SET waiting_ai_since = now() - make_interval(mins => %s) WHERE id = %s",
                     (minutes, job_id))


def _notes(user_id: str, job_id: str | None) -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute(
            """SELECT text FROM notifications WHERE user_id = %s AND kind = 'waiting_ai'
                 AND job_id IS NOT DISTINCT FROM %s::uuid ORDER BY created_at""", (user_id, job_id)).fetchall()]


def _lane(snap: dict, vendor: str) -> dict:
    return next(v for v in snap["ais"] if v["ai"] == vendor)


# --- the snapshot ---------------------------------------------------------------------------------------

def test_snapshot_counts_queued_work_and_oldest_age_per_job():
    job, _ = _job_waiting_for_ai(n_tasks=3)
    first = _tasks(job)[0]
    with connect() as conn:
        conn.execute("UPDATE tasks SET created_at = now() - interval '40 minutes' WHERE id = %s", (first,))
        snap = monitor.snapshot(conn, job_ids=[job])
    assert [j["jobId"] for j in snap["jobs"]] == [job]
    row = snap["jobs"][0]
    assert row["queued"] == "3"
    assert row["oldestWaitMin"] == "40"
    assert row["ai"] == "claude"
    assert row["waitingForAi"] is True


def test_snapshot_lists_jobs_waiting_for_an_ai_helper_and_for_how_long():
    job, _ = _job_waiting_for_ai()
    _move_wait_start(job, 25)
    with connect() as conn:
        snap = monitor.snapshot(conn, job_ids=[job])
    waiting = [w for w in snap["waitingForAi"] if w["jobId"] == job]
    assert len(waiting) == 1
    assert waiting[0]["waitingMin"] == "25"
    assert waiting[0]["aiWaitMin"] == "25"            # the job clock's AI-wait total includes the open wait


def test_snapshot_counts_sessions_online_per_ai(monkeypatch):
    monkeypatch.setenv("PRESENCE_RULE", "human_signal")          # CLAUDE.md §9.2 item 11 as written
    with connect() as conn:
        before = int(_lane(monitor.snapshot(conn, job_ids=[]), "chatgpt")["sessionsOnline"])
    a, b, absent = _person(), _person(), _person(present=False)
    _session(a)                                        # counted
    _session(b)                                        # counted
    _session(a, idle_minutes=20)                       # last used outside the 15-minute window: not counted
    _session(absent)                                   # the person shows no presence: not counted
    with connect() as conn:
        after = int(_lane(monitor.snapshot(conn, job_ids=[]), "chatgpt")["sessionsOnline"])
    assert after - before == 2


def test_with_the_session_rule_a_live_session_is_online_without_a_human_signal(monkeypatch):
    """Owner decision 2026-11-05 (PRESENCE_RULE=session, the default): the monitor counts what a claim accepts."""
    monkeypatch.setenv("PRESENCE_RULE", "session")
    with connect() as conn:
        before = int(_lane(monitor.snapshot(conn, job_ids=[]), "chatgpt")["sessionsOnline"])
    a, absent = _person(), _person(present=False)
    _session(a)
    _session(absent)                                   # no presence signal: still online under the session rule
    _session(a, idle_minutes=20)                       # last used outside the window: never online
    with connect() as conn:
        after = int(_lane(monitor.snapshot(conn, job_ids=[]), "chatgpt")["sessionsOnline"])
    assert after - before == 2


# --- M4: AI work waiting ------------------------------------------------------------------------------

def test_m4_does_not_fire_below_thirty_minutes():
    owner, admin = _person(), _person(("admin",))
    job, _ = _job_waiting_for_ai(owner=owner)
    _age_tasks(job, 29, 59)
    with connect() as conn:
        fired = monitor.check_alerts(conn, monitor.snapshot(conn, job_ids=[job]))
    assert [a for a in fired if a["rule"] == "M4"] == []
    assert _notes(owner, job) == [] and _notes(admin, job) == []


def test_m4_fires_at_thirty_minutes_to_job_members_and_admins_once():
    owner, admin = _person(), _person(("admin",))
    job, _ = _job_waiting_for_ai(owner=owner)
    _age_tasks(job, 30)
    with connect() as conn:
        fired = monitor.check_alerts(conn, monitor.snapshot(conn, job_ids=[job]))
    assert [(a["rule"], a["level"]) for a in fired if a.get("jobId") == job] == [("M4", "30")]
    assert len(_notes(owner, job)) == 1
    assert len(_notes(mock.REVIEWER_ID, job)) == 1     # the job's reviewer is a job member
    assert len(_notes(admin, job)) == 1
    assert "pick up my next Tivor work" in _notes(owner, job)[0]
    with connect() as conn:                            # the next pass sends nothing new
        again = monitor.check_alerts(conn, monitor.snapshot(conn, job_ids=[job]))
    assert [a for a in again if a.get("jobId") == job] == []
    assert len(_notes(owner, job)) == 1 and len(_notes(admin, job)) == 1


def test_m4_second_level_goes_to_admins_only_at_two_hours():
    owner, admin = _person(), _person(("admin",))
    job, _ = _job_waiting_for_ai(owner=owner)
    _age_tasks(job, 119)
    with connect() as conn:
        fired = monitor.check_alerts(conn, monitor.snapshot(conn, job_ids=[job]))
    assert [a["level"] for a in fired if a.get("jobId") == job] == ["30"]
    _age_tasks(job, 120)
    with connect() as conn:
        fired = monitor.check_alerts(conn, monitor.snapshot(conn, job_ids=[job]))
    assert [a["level"] for a in fired if a.get("jobId") == job] == ["120"]
    assert len(_notes(owner, job)) == 1                # members were told once, at 30 minutes
    assert len(_notes(admin, job)) == 2


# --- M5: nobody online on an AI while its work is queued --------------------------------------------------

def _lanes(queued: int, online: int) -> dict:
    return {"ais": [{"ai": "claude", "sessionsOnline": str(online), "queued": str(queued), "oldestTaskId": "x"}],
            "jobs": [], "waitingForAi": []}


@pytest.mark.parametrize("queued, online, in_hours, fires", [
    (1, 0, True, True),          # the threshold: nobody online, work queued, working hours
    (1, 1, True, False),         # one session online
    (0, 0, True, False),         # nothing queued
    (1, 0, False, False),        # outside working hours
])
def test_m5_rule(queued, online, in_hours, fires):
    assert bool(monitor.m5_due(_lanes(queued, online), in_hours=in_hours)) is fires


def test_m5_tells_admins_once_per_wait():
    admin = _person(("admin",))
    job, _ = _job_waiting_for_ai()
    with connect() as conn:
        snap = monitor.snapshot(conn, job_ids=[job])
    for lane in snap["ais"]:                           # sessions are global; pin this vendor's count to nobody online
        if lane["ai"] == "claude":
            lane["sessionsOnline"] = "0"
    with connect() as conn:
        fired = monitor.check_alerts(conn, snap, in_hours=True)
        again = monitor.check_alerts(conn, snap, in_hours=True)
    assert [a["ai"] for a in fired if a["rule"] == "M5"] == ["claude"]
    assert [a for a in again if a["rule"] == "M5"] == []
    notes = _notes(admin, None)
    assert len(notes) == 1 and "Claude" in notes[0]


def test_alert_text_uses_plain_words():
    owner, admin = _person(), _person(("admin",))
    job, _ = _job_waiting_for_ai(owner=owner)
    _age_tasks(job, 125)
    with connect() as conn:
        snap = monitor.snapshot(conn, job_ids=[job])
        for lane in snap["ais"]:
            lane["sessionsOnline"] = "0"
        monitor.check_alerts(conn, snap, in_hours=True)
    texts = _notes(owner, job) + _notes(admin, job) + _notes(admin, None)
    assert texts
    banned = ("lane", "task", "vendor", "queue", "lease", "session", "model", "orchestrator", "agent")
    for text in texts:
        assert not any(word in text.lower() for word in banned), text


# --- AI-wait minutes on the job clock --------------------------------------------------------------------

def test_ai_wait_minutes_accumulate_across_two_waits_and_stop_at_the_claim():
    helper = _person()
    job = _new_job()
    defs = _defs(s2=1, s3=1)
    with connect() as conn:
        engine.start_job(conn, job)
    _run(job, defs)
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM jobs WHERE id = %s", (job,)).fetchone()[0] == "waiting_ai"

    _move_wait_start(job, 10)                          # first wait began 10 minutes ago ...
    (t1,) = _tasks(job)
    _claim(t1, helper, claimed_minutes_ago=3)          # ... and work was claimed 3 minutes ago: 7 minutes count
    _run(job, defs)
    with connect() as conn:
        status, secs, mins, since = conn.execute(
            "SELECT status::text, ai_wait_seconds, ai_wait_minutes, waiting_ai_since FROM jobs WHERE id = %s",
            (job,)).fetchone()
    assert status == "running" and since is None
    assert 7 * 60 <= secs <= 7 * 60 + 5 and mins == 7

    _finish(t1)
    _run(job, defs)                                    # step 2 passes, step 3 posts its work: the second wait
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM jobs WHERE id = %s", (job,)).fetchone()[0] == "waiting_ai"
    _move_wait_start(job, 5)
    with connect() as conn:                            # an open wait counts on the clock while it lasts
        assert monitor.ai_wait_minutes(conn, job) == 12
    (t2,) = _tasks(job)
    _claim(t2, helper, claimed_minutes_ago=0)
    _run(job, defs)
    with connect() as conn:
        secs, mins = conn.execute("SELECT ai_wait_seconds, ai_wait_minutes FROM jobs WHERE id = %s", (job,)).fetchone()
        assert 12 * 60 <= secs <= 12 * 60 + 10 and mins == 12
        assert monitor.ai_wait_minutes(conn, job) == 12


# --- the job page and Technical details ------------------------------------------------------------------

@pytest.fixture
def web():
    from fastapi.testclient import TestClient

    from services.api.auth import require_csrf
    from services.api.deps import WebUser, current_user
    from services.api.main import app

    with connect() as conn:
        email, name = conn.execute("SELECT email, display_name FROM users WHERE id = %s", (mock.ANALYST_ID,)).fetchone()
    app.dependency_overrides[current_user] = lambda: WebUser(user_id=mock.ANALYST_ID, email=email, display_name=name,
                                                             roles=("analyst",))
    app.dependency_overrides[require_csrf] = lambda: None
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    app.dependency_overrides.pop(current_user, None)
    app.dependency_overrides.pop(require_csrf, None)


def test_job_view_and_technical_view_show_ai_wait_minutes_as_a_string(web):
    job, _ = _job_waiting_for_ai()
    _move_wait_start(job, 12)
    r = web.get(f"/api/jobs/{job}")
    assert r.status_code == 200, r.text
    assert r.json()["aiWaitMin"] == "12"
    assert r.json()["aiWaiting"] is True
    r = web.get(f"/api/jobs/{job}/technical")
    assert r.status_code == 200, r.text
    assert r.json()["aiWaitMin"] == "12"


def test_lane_view_is_for_admins_only(web):
    r = web.get("/api/monitor/lanes")
    assert r.status_code == 403
    assert r.json()["error"]["reason"] == "REFUSED_ROLE"


def test_lane_view_for_an_admin(web):
    from services.api.deps import WebUser, current_user
    from services.api.main import app

    admin = _person(("admin",))
    app.dependency_overrides[current_user] = lambda: WebUser(user_id=admin, email="a@test.tivor.local",
                                                             display_name="Test Admin", roles=("admin",))
    job, _ = _job_waiting_for_ai()
    r = web.get("/api/monitor/lanes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert {a["ai"] for a in body["ais"]} == {"claude", "chatgpt"}
    mine = [j for j in body["jobs"] if j["jobId"] == job]
    assert mine and mine[0]["queued"] == "1"
    for lane in body["ais"]:
        assert isinstance(lane["sessionsOnline"], str) and isinstance(lane["queued"], str)
