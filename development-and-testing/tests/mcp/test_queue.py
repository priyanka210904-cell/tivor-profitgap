"""KM-06: the task queue (03 §5, 02 §10). Tests AI-09, AI-10, AI-13, AI-15, AI-16, AI-17, AI-18, AI-22,
plus lease cap, maker-checker, heartbeat and release.

Every test gets its own fresh analyst (so presence, budgets and rate limits never leak between tests) and a
clean queue on the demo job. Tasks are posted with the orchestrator's real API, never by hand-written SQL.
"""

from __future__ import annotations

import json
import threading
import uuid

import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator.queue import post_task
from tests.mcp.conftest import session_call

JOB_ID = mock.JOB_ID
ALL_DAY = json.dumps({"tz": "UTC", "start": "00:00", "end": "23:59"})


# --- fixtures and helpers -------------------------------------------------------------------------------

def _clean_queue(job_id: str = JOB_ID) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM slice_serves WHERE lease_id IN (SELECT l.id FROM leases l JOIN tasks t ON t.id = l.task_id WHERE t.job_id = %s)", (job_id,))
        conn.execute("DELETE FROM submissions WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", (job_id,))
        conn.execute("DELETE FROM leases WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", (job_id,))
        conn.execute("DELETE FROM tasks WHERE job_id = %s", (job_id,))
        conn.execute("DELETE FROM job_steps WHERE job_id = %s", (job_id,))


def _new_analyst(conn, roles=("analyst",), member_of=mock.CLIENT_ID) -> str:
    email = f"t-{uuid.uuid4().hex[:10]}@tivor.local"
    uid = conn.execute(
        """INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
           VALUES (%s, %s, 'Test person', %s::role_t[], %s::jsonb) RETURNING id""",
        (f"test-{email}", email, list(roles), ALL_DAY),
    ).fetchone()[0]
    if member_of:
        conn.execute("INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)",
                     (member_of, uid, mock.ADMIN_ID))
    conn.execute("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
                    VALUES (%s, now(), 'web_heartbeat')""", (uid,))
    return email


@pytest.fixture()
def person() -> str:
    """A fresh analyst who sees only the clients they are a member of (client_visibility = members_only for the
    test): queued work that other tests leave on other synthetic clients can never reach this queue."""
    _clean_queue()
    with connect() as conn:
        before = conn.execute("SELECT value FROM settings WHERE key = 'client_visibility'").fetchone()
        conn.execute("""INSERT INTO settings (key, value) VALUES ('client_visibility', '"members_only"')
                        ON CONFLICT (key) DO UPDATE SET value = '"members_only"'""")
        email = _new_analyst(conn)
    yield email
    _clean_queue()
    with connect() as conn:
        if before is None:
            conn.execute("DELETE FROM settings WHERE key = 'client_visibility'")
        else:
            conn.execute("UPDATE settings SET value = %s::jsonb WHERE key = 'client_visibility'",
                         (json.dumps(before[0]),))


def _user_id(email: str) -> str:
    with connect() as conn:
        return str(conn.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()[0])


def _post(**overrides) -> str:
    args = dict(job_id=JOB_ID, step_no=4, kind="read_b", role_class="worker", vendor_required="claude",
                input_slice_ids=[], prompt_id="read_b", prompt_version="v1", schema_id="reading",
                schema_version="v1", model_tier="standard", priority=100)
    args.update(overrides)
    with connect() as conn:
        return post_task(conn, **args)


def _call(url: str, email: str, name: str, args: dict | None = None, client: str = "claude-code-dev"):
    return session_call(url, lambda s: s.call_tool(name, args or {}), mint_dev_token(email, client))


def _session(url: str, email: str) -> str:
    r = _call(url, email, "pg_session_start", {"surface": "claude_code", "model_self_report": "test-model"})
    assert not r.is_error, r
    return r.structured_content["session_id"]


def _reason(result) -> str | None:
    if not result.is_error:
        return None
    return json.loads(result.content[0].text)["error"]["reason"]


def _claim(url, email, session, **args):
    return _call(url, email, "pg_task_claim", {"session_id": session, **args})


# --- happy path -----------------------------------------------------------------------------------------

def test_list_then_claim_gives_a_15_minute_hold(mcp_url: str, person: str) -> None:
    task = _post()
    ws = _session(mcp_url, person)
    listed = _call(mcp_url, person, "pg_tasks_list", {"session_id": ws}).structured_content
    assert [t["task_id"] for t in listed["tasks"]] == [task]

    r = _claim(mcp_url, person, ws, task_id=task)
    assert not r.is_error, r
    out = r.structured_content
    assert out["task_id"] == task and out["kind"] == "read_b"
    with connect() as conn:
        status = conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0]
        lease = conn.execute(
            """SELECT round(extract(epoch FROM expires_at - claimed_at)), user_id::text FROM leases
               WHERE task_id = %s AND ended_at IS NULL""", (task,)).fetchone()
    assert status == "claimed"
    assert lease == (900, _user_id(person))


def test_empty_queue_says_stop(mcp_url: str, person: str) -> None:
    ws = _session(mcp_url, person)
    out = _call(mcp_url, person, "pg_tasks_list", {"session_id": ws}).structured_content
    assert out["tasks"] == [] and out["advice"] == "Nothing to do. Stop now; do not wait or retry."
    assert _reason(_claim(mcp_url, person, ws)) == "QUEUE_EMPTY"


def test_unknown_session_is_refused(mcp_url: str, person: str) -> None:
    _post()
    assert _reason(_claim(mcp_url, person, "ws_" + "a" * 26)) == "SESSION_EXPIRED"


# --- AI-17: two sessions race for one task -> exactly one lease ------------------------------------------

def test_race_gives_exactly_one_lease(mcp_url: str, person: str) -> None:
    task = _post()
    with connect() as conn:
        other = _new_analyst(conn)
    sessions = [(person, _session(mcp_url, person)), (other, _session(mcp_url, other))]
    results: list = []
    threads = [threading.Thread(target=lambda e=e, s=s: results.append(_claim(mcp_url, e, s, task_id=task)))
               for e, s in sessions]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(not r.is_error for r in results) == 1
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM leases WHERE task_id = %s", (task,)).fetchone()[0] == 1


def test_a_named_task_someone_already_took_points_to_the_next_one(mcp_url: str, person: str) -> None:
    """Found 2026-11-05 at step 7: two fresh sessions listed the same three votes and both named the first one. The
    second was told QUEUE_EMPTY ("stop, do not retry") although two votes were still waiting for it."""
    task = _post()
    with connect() as conn:
        other = _new_analyst(conn)
    assert not _claim(mcp_url, other, _session(mcp_url, other), task_id=task).is_error
    r = _claim(mcp_url, person, _session(mcp_url, person), task_id=task)
    err = json.loads(r.content[0].text)["error"]
    assert err["reason"] == "NOT_FOUND" and err["retryable"] is True and "without a task" in err["fix"]
    with connect() as conn:                       # not counted towards the empty-queue limit
        assert conn.execute("""SELECT count(*) FROM audit_events WHERE user_id = %s AND reason = 'QUEUE_EMPTY'
                                 AND at > now() - interval '1 minute'""", (_user_id(person),)).fetchone()[0] == 0


# --- AI-09: wrong AI -------------------------------------------------------------------------------------

def test_wrong_ai_is_refused(mcp_url: str, person: str) -> None:
    task = _post(vendor_required="chatgpt")
    ws = _session(mcp_url, person)
    assert _reason(_claim(mcp_url, person, ws, task_id=task)) == "REFUSED_WRONG_AI"


# --- AI-10: the same session cannot check its own work ---------------------------------------------------

def test_same_session_is_refused_fresh_session_is_accepted(mcp_url: str, person: str) -> None:
    reader = _post()
    ws1 = _session(mcp_url, person)
    assert not _claim(mcp_url, person, ws1, task_id=reader).is_error
    tester = _post(kind="extraction_test", role_class="tester", step_no=5, differ_session_from=[reader])
    ws2 = _session(mcp_url, person)
    # 02 §10.2 rule 7: while the person still holds the reader's lease, no session of theirs may test it
    assert _reason(_claim(mcp_url, person, ws2, task_id=tester)) == "REFUSED_SAME_SESSION"
    _call(mcp_url, person, "pg_task_release", {"task_id": reader, "session_id": ws1, "reason": "other"})
    # the session that saw the reader's inputs stays refused, even after its lease ended
    assert _reason(_claim(mcp_url, person, ws1, task_id=tester)) == "REFUSED_SAME_SESSION"
    assert not _claim(mcp_url, person, ws2, task_id=tester).is_error


# --- AI-13: other person first, then the same person in a fresh session ----------------------------------

def test_other_person_first_then_same_person_marked(mcp_url: str, person: str) -> None:
    with connect() as conn:                                   # a colleague is online, so the window applies
        colleague = _new_analyst(conn)
    _session(mcp_url, colleague)
    reader = _post()
    ws1 = _session(mcp_url, person)
    _claim(mcp_url, person, ws1, task_id=reader)
    _call(mcp_url, person, "pg_task_release", {"task_id": reader, "session_id": ws1, "reason": "other"})
    tester = _post(kind="extraction_test", role_class="tester", step_no=5,
                   differ_session_from=[reader], prefer_other_person_from=[reader])
    ws2 = _session(mcp_url, person)
    assert _reason(_claim(mcp_url, person, ws2, task_id=tester)) == "REFUSED_PREFER_OTHER_PERSON"
    with connect() as conn:
        conn.execute("UPDATE tasks SET person_exclusive_until = now() - interval '1 minute' WHERE id = %s", (tester,))
    assert not _claim(mcp_url, person, ws2, task_id=tester).is_error
    with connect() as conn:
        assert conn.execute("SELECT same_person FROM tasks WHERE id = %s", (tester,)).fetchone()[0] is True


def test_with_no_colleague_online_the_same_person_checks_at_once(mcp_url: str, person: str) -> None:
    """W3: a different person is preferred, not required. Waiting for a colleague nobody can be only stops the job
    (a team of one), so the same person takes the check now, in a fresh session, marked as the same person."""
    with connect() as conn:                                   # nobody else on the team has a live session
        conn.execute("""UPDATE work_sessions SET last_used_at = now() - interval '1 hour'
                        WHERE user_id <> (SELECT id FROM users WHERE email = %s)""", (person,))
    reader = _post()
    ws1 = _session(mcp_url, person)
    _claim(mcp_url, person, ws1, task_id=reader)
    _call(mcp_url, person, "pg_task_release", {"task_id": reader, "session_id": ws1, "reason": "other"})
    tester = _post(kind="extraction_test", role_class="tester", step_no=5,
                   differ_session_from=[reader], prefer_other_person_from=[reader])
    ws2 = _session(mcp_url, person)
    assert not _claim(mcp_url, person, ws2, task_id=tester).is_error
    with connect() as conn:
        assert conn.execute("SELECT same_person FROM tasks WHERE id = %s", (tester,)).fetchone()[0] is True


# --- AI-15: presence -------------------------------------------------------------------------------------

def test_stale_presence_is_refused(mcp_url: str, person: str, monkeypatch) -> None:
    monkeypatch.setenv("PRESENCE_RULE", "human_signal")              # item 11 as written
    task = _post()
    ws = _session(mcp_url, person)
    with connect() as conn:
        conn.execute("UPDATE presence SET last_human_signal_at = now() - interval '16 minutes' WHERE user_id = %s",
                     (_user_id(person),))
    assert _reason(_claim(mcp_url, person, ws, task_id=task)) == "REFUSED_PRESENCE"


def test_outside_working_hours_is_refused(mcp_url: str, person: str, monkeypatch) -> None:
    monkeypatch.setenv("WORKING_HOURS", "on")
    task = _post()
    ws = _session(mcp_url, person)
    with connect() as conn:
        now_utc = conn.execute("SELECT (now() AT TIME ZONE 'UTC')::time").fetchone()[0]
        start = (now_utc.hour + 2) % 24
        window = json.dumps({"tz": "UTC", "start": f"{start:02d}:00", "end": f"{(start + 1) % 24:02d}:00"})
        conn.execute("UPDATE users SET working_hours = %s::jsonb WHERE email = %s", (window, person))
    assert _reason(_claim(mcp_url, person, ws, task_id=task)) == "REFUSED_PRESENCE"


def test_a_persons_own_session_is_enough_by_default(mcp_url: str, person: str, monkeypatch) -> None:
    """Owner decision 2026-11-05: with PRESENCE_RULE=session (default) a person's connected session works the
    queue without a fresh "I'm here" signal; with WORKING_HOURS off (local default) at any hour."""
    monkeypatch.delenv("PRESENCE_RULE", raising=False)
    monkeypatch.delenv("WORKING_HOURS", raising=False)
    task = _post()
    ws = _session(mcp_url, person)
    with connect() as conn:
        conn.execute("UPDATE presence SET last_human_signal_at = now() - interval '3 days' WHERE user_id = %s",
                     (_user_id(person),))
        now_utc = conn.execute("SELECT (now() AT TIME ZONE 'UTC')::time").fetchone()[0]
        start = (now_utc.hour + 2) % 24
        window = json.dumps({"tz": "UTC", "start": f"{start:02d}:00", "end": f"{(start + 1) % 24:02d}:00"})
        conn.execute("UPDATE users SET working_hours = %s::jsonb WHERE email = %s", (window, person))
    assert _reason(_claim(mcp_url, person, ws, task_id=task)) is None


# --- AI-22: personal plan on a real client ---------------------------------------------------------------

def test_unverified_plan_cannot_claim_real_client_work(mcp_url: str, person: str) -> None:
    with connect() as conn:
        client = conn.execute(
            """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                    is_synthetic, created_by)
               VALUES (%s, 'Real Co (test row)', 'US', 'generic', 'USD', 1, '{}'::jsonb, false, %s) RETURNING id""",
            (f"C-T{uuid.uuid4().hex[:6]}", mock.ADMIN_ID)).fetchone()[0]
        job = conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id) VALUES (%s, %s, %s) RETURNING id""",
            (client, f"J-T{uuid.uuid4().hex[:6]}", mock.ADMIN_ID)).fetchone()[0]
        conn.execute("INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)",
                     (client, _user_id(person), mock.ADMIN_ID))
    try:
        task = _post(job_id=str(job))
        ws = _session(mcp_url, person)
        assert _reason(_claim(mcp_url, person, ws, task_id=task)) == "REFUSED_PLAN"
    finally:
        _clean_queue(str(job))


# --- Maker-checker: the job's reviewer may not do worker tasks on it -------------------------------------

def test_assigned_reviewer_cannot_claim_worker_task(mcp_url: str, person: str) -> None:
    task = _post()
    ws = _session(mcp_url, person)
    with connect() as conn:
        conn.execute("UPDATE jobs SET reviewer_id = %s WHERE id = %s", (_user_id(person), JOB_ID))
    try:
        assert _reason(_claim(mcp_url, person, ws, task_id=task)) == "REFUSED_MAKER_CHECKER"
    finally:
        with connect() as conn:
            conn.execute("UPDATE jobs SET reviewer_id = %s WHERE id = %s", (mock.REVIEWER_ID, JOB_ID))


# --- Lease cap -------------------------------------------------------------------------------------------

def test_lease_cap(mcp_url: str, person: str) -> None:
    first, second = _post(), _post()
    with connect() as conn:
        conn.execute("UPDATE users SET max_leases = 1 WHERE email = %s", (person,))
    ws = _session(mcp_url, person)
    assert not _claim(mcp_url, person, ws, task_id=first).is_error
    assert _reason(_claim(mcp_url, person, ws, task_id=second)) == "REFUSED_LEASE_CAP"


# --- AI-18: lease expiry, heartbeat, release ------------------------------------------------------------

def test_expired_lease_requeues_and_heartbeat_says_expired(mcp_url: str, person: str) -> None:
    task = _post()
    ws = _session(mcp_url, person)
    _claim(mcp_url, person, ws, task_id=task)
    with connect() as conn:
        conn.execute("UPDATE leases SET expires_at = now() - interval '1 second' WHERE task_id = %s", (task,))
    hb = _call(mcp_url, person, "pg_task_heartbeat", {"task_id": task, "session_id": ws})
    assert _reason(hb) == "LEASE_EXPIRED"
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0] == "queued"
        assert conn.execute("SELECT end_reason FROM leases WHERE task_id = %s", (task,)).fetchone()[0] == "expired"


def test_heartbeat_extends_and_release_requeues(mcp_url: str, person: str) -> None:
    task = _post()
    ws = _session(mcp_url, person)
    _claim(mcp_url, person, ws, task_id=task)
    with connect() as conn:
        conn.execute("UPDATE leases SET expires_at = now() + interval '1 minute' WHERE task_id = %s", (task,))
    assert not _call(mcp_url, person, "pg_task_heartbeat", {"task_id": task, "session_id": ws}).is_error
    with connect() as conn:
        left = conn.execute("SELECT extract(epoch FROM expires_at - now()) FROM leases WHERE task_id = %s AND ended_at IS NULL",
                            (task,)).fetchone()[0]
    assert left > 800
    r = _call(mcp_url, person, "pg_task_release", {"task_id": task, "session_id": ws, "reason": "stuck"})
    assert not r.is_error, r
    with connect() as conn:
        assert conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0] == "queued"
        assert conn.execute("SELECT end_reason FROM leases WHERE task_id = %s", (task,)).fetchone()[0] == "released_stuck"


def test_heartbeat_from_another_session_is_refused(mcp_url: str, person: str) -> None:
    task = _post()
    ws1, ws2 = _session(mcp_url, person), _session(mcp_url, person)
    _claim(mcp_url, person, ws1, task_id=task)
    assert _reason(_call(mcp_url, person, "pg_task_heartbeat", {"task_id": task, "session_id": ws2})) == "LEASE_EXPIRED"


# --- AI-16: empty-queue polling is rate-limited ----------------------------------------------------------

def test_more_than_ten_empty_claims_are_rate_limited(mcp_url: str, person: str) -> None:
    ws = _session(mcp_url, person)
    reasons = [_reason(_claim(mcp_url, person, ws)) for _ in range(11)]
    assert reasons[:10] == ["QUEUE_EMPTY"] * 10
    assert reasons[10] == "RATE_LIMITED"


def test_work_of_a_cancelled_job_is_never_handed_out(mcp_url: str, person: str) -> None:
    import uuid as _uuid
    with connect() as conn:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status, settings_snapshot)
               VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}') RETURNING id""",
            (mock.CLIENT_ID, f"X-{_uuid.uuid4().hex[:8]}", mock.ANALYST_ID, mock.REVIEWER_ID)).fetchone()[0])
    task = _post(job_id=job)
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))
    ws = _session(mcp_url, person)
    listed = _call(mcp_url, person, "pg_tasks_list", {"session_id": ws}).structured_content
    assert task not in [t["task_id"] for t in listed["tasks"]]
    assert _reason(_claim(mcp_url, person, ws, task_id=task)) is not None
