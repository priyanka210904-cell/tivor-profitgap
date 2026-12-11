"""Phase 3 part B: queue priority and server limits (03 §4.8, §5.4 rules 7 and 9, §5.6; 02 §10.6, §19.4).

- priority: the job whose clock has run longest goes first, then the critical path, then the stored priority,
  then fewer attempts, then creation time (02 §10.6);
- 600 MCP requests per minute per person; the 601st is RATE_LIMITED with retry_after_s and an audit row;
- a tool answer over ~20k tokens never leaves the server;
- 64 active tasks per job (JOB_BUSY) and 25 active leases per person (REFUSED_LEASE_CAP).

Every queue test works on its own synthetic client and jobs and claims with a Claimer that sees only that
client, so other queued work in the shared database (stale jobs included) never changes the outcome.
"""

from __future__ import annotations

import json
import uuid

import pytest
from mcp.types import CallToolResult, TextContent

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api import mock
from services.mcp import limits, ratelimit
from services.mcp.dev_tokens import mint_dev_token
from services.orchestrator.queue import MAX_ACTIVE_TASKS_PER_JOB, post_task
from services.orchestrator.queue.claim import Claimer, claim
from tests.mcp.conftest import session_call

ALL_DAY = json.dumps({"tz": "UTC", "start": "00:00", "end": "23:59"})


# --- fixtures: one synthetic client, its jobs, one person ------------------------------------------------

class World:
    def __init__(self, conn) -> None:
        # one shared synthetic client for these tests (reused across runs, so the client list does not grow)
        self.client = str(conn.execute(
            """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                    is_synthetic, created_by)
               VALUES ('C-LIMITS', 'Limits test client (synthetic)', 'US', 'generic', 'USD', 1, '{}'::jsonb, true, %s)
               ON CONFLICT (code) DO UPDATE SET is_synthetic = true RETURNING id""", (mock.ADMIN_ID,)).fetchone()[0])
        self.jobs: list[str] = []
        self.users: list[str] = []

    def job(self, conn, clock_minutes_ago: int | None) -> str:
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                settings_snapshot, clock_started_at)
               VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}',
                       CASE WHEN %s::int IS NULL THEN NULL ELSE now() - make_interval(mins => %s::int) END)
               RETURNING id""",
            (self.client, f"J-L{uuid.uuid4().hex[:8]}", mock.ADMIN_ID, mock.REVIEWER_ID,
             clock_minutes_ago, clock_minutes_ago)).fetchone()[0])
        self.jobs.append(job)
        return job

    def person(self, conn, max_leases: int = 25) -> tuple[Claimer, str]:
        email = f"lim-{uuid.uuid4().hex[:10]}@tivor.local"
        uid = str(conn.execute(
            """INSERT INTO users (workos_user_id, email, display_name, roles, working_hours, max_leases)
               VALUES (%s, %s, 'Limits test person', '{analyst}'::role_t[], %s::jsonb, %s) RETURNING id""",
            (f"test-{email}", email, ALL_DAY, max_leases)).fetchone()[0])
        conn.execute("INSERT INTO client_members (client_id, user_id, added_by) VALUES (%s, %s, %s)",
                     (self.client, uid, mock.ADMIN_ID))
        conn.execute("""INSERT INTO presence (user_id, last_human_signal_at, last_signal_kind)
                        VALUES (%s, now(), 'web_heartbeat')""", (uid,))
        session = str(conn.execute(
            """INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
               VALUES (%s, 'claude-code-dev', 'claude', 'claude_code', 'test-canary', now() + interval '2 hours')
               RETURNING id""", (uid,)).fetchone()[0])
        self.users.append(uid)
        who = Claimer(user_id=uid, roles=("analyst",), vendor="claude", oauth_client_id="claude-code-dev",
                      plan_tag="unverified", client_ids=(self.client,))
        return who, session

    def cleanup(self, conn) -> None:
        jobs = self.jobs
        conn.execute("DELETE FROM slice_serves WHERE lease_id IN (SELECT l.id FROM leases l JOIN tasks t "
                     "ON t.id = l.task_id WHERE t.job_id = ANY(%s::uuid[]))", (jobs,))
        conn.execute("DELETE FROM leases WHERE task_id IN (SELECT id FROM tasks WHERE job_id = ANY(%s::uuid[]))",
                     (jobs,))
        conn.execute("DELETE FROM tasks WHERE job_id = ANY(%s::uuid[])", (jobs,))
        conn.execute("DELETE FROM job_steps WHERE job_id = ANY(%s::uuid[])", (jobs,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = ANY(%s::uuid[])", (jobs,))


@pytest.fixture()
def world():
    with connect() as conn:
        w = World(conn)
    yield w
    with connect() as conn:
        w.cleanup(conn)


def _post(conn, job: str, **overrides) -> str:
    args = dict(job_id=job, step_no=4, kind="read_b", role_class="worker", vendor_required="claude",
                input_slice_ids=[], prompt_id="read_b", prompt_version="v1", schema_id="reading",
                schema_version="v1", model_tier="standard", priority=100)
    args.update(overrides)
    return post_task(conn, **args)


def _reason(fn) -> str:
    try:
        fn()
    except TivorError as err:
        return err.reason
    raise AssertionError("expected a refusal")


# --- priority (02 §10.6, 03 §5.6) ------------------------------------------------------------------------

def test_older_job_clock_goes_first_even_with_lower_stored_priority(world: World) -> None:
    with connect() as conn:
        young, old = world.job(conn, clock_minutes_ago=5), world.job(conn, clock_minutes_ago=120)
        not_started = world.job(conn, clock_minutes_ago=None)
        t_young = _post(conn, young, priority=900)
        t_none = _post(conn, not_started, priority=999)
        t_old = _post(conn, old, priority=1)
        who, ws = world.person(conn)
        order = [claim(conn, who, ws)["task_id"] for _ in range(3)]
    assert order == [t_old, t_young, t_none]


def test_within_a_job_critical_path_then_stored_priority_then_fewer_attempts(world: World) -> None:
    with connect() as conn:
        job = world.job(conn, clock_minutes_ago=30)
        other = _post(conn, job, step_no=7, kind="label_vote", role_class="voter", priority=500)  # bonus 100
        tester = _post(conn, job, step_no=5, kind="extraction_test", role_class="tester", priority=1)
        reader_low = _post(conn, job, step_no=4, priority=10)
        reader_high = _post(conn, job, step_no=4, priority=50)
        reader_retry = _post(conn, job, step_no=4, priority=50)
        conn.execute("UPDATE tasks SET attempt = 2 WHERE id = %s", (reader_retry,))
        who, ws = world.person(conn)
        order = [claim(conn, who, ws)["task_id"] for _ in range(5)]
    assert order == [reader_high, reader_retry, reader_low, tester, other]


def test_ties_go_to_the_task_created_first(world: World) -> None:
    with connect() as conn:
        job = world.job(conn, clock_minutes_ago=10)
    with connect() as conn:                      # created_at = transaction start, so post in two transactions
        first = _post(conn, job)
    with connect() as conn:
        second = _post(conn, job)
    with connect() as conn:
        who, ws = world.person(conn)
        assert claim(conn, who, ws)["task_id"] == first
        assert claim(conn, who, ws)["task_id"] == second


# --- 64 active tasks per job (03 §5.4 rule 9) and 25 leases per person (rule 7) ---------------------------

def test_job_with_64_active_tasks_is_busy_and_work_moves_to_another_job(world: World) -> None:
    assert MAX_ACTIVE_TASKS_PER_JOB == 64
    with connect() as conn:
        busy = world.job(conn, clock_minutes_ago=300)
        calm = world.job(conn, clock_minutes_ago=1)
        tasks = [_post(conn, busy) for _ in range(MAX_ACTIVE_TASKS_PER_JOB + 1)]
        calm_task = _post(conn, calm)
        people = [world.person(conn, max_leases=25) for _ in range(3)]
        claimed = 0
        for who, ws in people:                     # 25 + 25 + 14 = 64 live leases on the busy job
            for _ in range(min(25, MAX_ACTIVE_TASKS_PER_JOB - claimed)):
                assert claim(conn, who, ws)["job_id"] == busy
                claimed += 1
        who, ws = people[2]
        left = [t for t in tasks if conn.execute("SELECT status::text FROM tasks WHERE id = %s",
                                                 (t,)).fetchone()[0] == "queued"]
        assert len(left) == 1
        assert _reason(lambda: claim(conn, who, ws, task_id=left[0])) == "JOB_BUSY"
        # asked for any work, the claim skips the busy job (it is older) and takes the other job's task
        assert claim(conn, who, ws)["task_id"] == calm_task


def test_25_live_leases_per_person(world: World) -> None:
    with connect() as conn:
        job = world.job(conn, clock_minutes_ago=10)
        tasks = [_post(conn, job) for _ in range(26)]
        who, ws = world.person(conn)                # default max_leases = 25
        for task in tasks[:25]:
            claim(conn, who, ws, task_id=task)
        assert _reason(lambda: claim(conn, who, ws, task_id=tasks[25])) == "REFUSED_LEASE_CAP"


# --- 600 requests per minute per person (03 §4.8, 02 §19.4) ----------------------------------------------

def test_sliding_window_allows_600_then_refuses_with_retry_after() -> None:
    now = [1_000_000]
    limiter = ratelimit.SlidingWindowLimiter(limit=600, window_ms=60_000, clock=lambda: now[0])
    for i in range(600):
        now[0] = 1_000_000 + i * 50                 # 600 calls in 30 seconds (milliseconds)
        assert limiter.hit("u1") is None
    retry = limiter.hit("u1")
    assert retry is not None and 29_000 < retry <= 31_000
    assert limiter.hit("u2") is None                # per person
    now[0] = 1_060_010                               # the first call left the window
    assert limiter.hit("u1") is None


def test_refused_calls_do_not_extend_the_wait() -> None:
    now = [0]
    limiter = ratelimit.SlidingWindowLimiter(limit=2, window_ms=60_000, clock=lambda: now[0])
    assert limiter.hit("u") is None and limiter.hit("u") is None
    for _ in range(50):
        assert limiter.hit("u") is not None
    now[0] = 60_010
    assert limiter.hit("u") is None


def _new_person() -> tuple[str, str]:
    email = f"rl-{uuid.uuid4().hex[:10]}@tivor.local"
    with connect() as conn:
        uid = str(conn.execute(
            """INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
               VALUES (%s, %s, 'Rate test person', '{analyst}'::role_t[], %s::jsonb) RETURNING id""",
            (f"test-{email}", email, ALL_DAY)).fetchone()[0])
    return email, uid


def test_the_601st_request_in_a_minute_is_rate_limited_and_audited(mcp_url: str, monkeypatch) -> None:
    email, uid = _new_person()
    assert ratelimit.REQUESTS_PER_MINUTE == 600
    # the server's own limiter, on a clock that stands still, so the whole minute fits however slow the calls are;
    # 599 calls are counted directly, then the 600th and 601st go through the real MCP server
    limiter = ratelimit.SlidingWindowLimiter(limit=600, window_ms=60_000, clock=lambda: 5_000_000)
    monkeypatch.setattr(ratelimit, "LIMITER", limiter)
    for _ in range(599):
        assert limiter.hit(uid) is None

    async def burst(session):
        return [await session.call_tool("pg_whoami", {}), await session.call_tool("pg_whoami", {})]

    results = session_call(mcp_url, burst, mint_dev_token(email, "claude-code-dev"))
    assert not results[0].is_error, results[0]
    last = results[1]
    assert last.is_error
    err = json.loads(last.content[0].text)["error"]
    assert (err["code"], err["reason"]) == ("rate_limited", "RATE_LIMITED")
    assert err["retryable"] is True and 0 < err["details"]["retry_after_s"] <= 60
    with connect() as conn:
        audited = conn.execute(
            """SELECT count(*) FROM audit_events WHERE user_id = %s AND action = 'tool.pg_whoami'
                 AND outcome = 'refused' AND reason = 'RATE_LIMITED'""", (uid,)).fetchone()[0]
    assert audited == 1


# --- output cap: ~20k tokens per answer (03 §4.8) --------------------------------------------------------

def test_token_estimate_counts_text_and_structured_content() -> None:
    small = CallToolResult(content=[TextContent(type="text", text="x" * 400)], structured_content={"a": "b"})
    assert limits.result_tokens(small) == 100
    big = CallToolResult(content=[TextContent(type="text", text="y" * 40)], structured_content={"k": "z" * 90_000})
    assert limits.result_tokens(big) > limits.MAX_OUTPUT_TOKENS
    assert limits.check_output(small) is None
    err = limits.check_output(big)
    assert err is not None and err.reason in {"INTERNAL"} and err.details["limit_tokens"] == 20_000


def test_a_page_image_counts_by_its_pixels_not_its_encoded_size() -> None:
    """A page image costs width x height / 750 tokens (slices.image_tokens), however many bytes its PNG takes."""
    import base64
    import io
    import random

    from mcp.types import ImageContent
    from PIL import Image

    noise = random.Random(7).randbytes(918 * 1188 * 3)          # a scale-1.5 page that compresses badly
    buf = io.BytesIO()
    Image.frombytes("RGB", (918, 1188), noise).save(buf, "PNG")
    png = buf.getvalue()
    assert len(base64.b64encode(png)) // 4 > limits.MAX_OUTPUT_TOKENS        # the old, wrong measure
    page = CallToolResult(content=[TextContent(type="text", text="page 1"),
                                   ImageContent(type="image", data=base64.b64encode(png).decode(),
                                                mime_type="image/png")])
    assert limits.result_tokens(page) == -(-(918 * 1188) // 750) + 2
    assert limits.check_output(page) is None


def test_oversize_tool_answer_is_refused_and_audited(mcp_url: str, monkeypatch) -> None:
    email, uid = _new_person()
    monkeypatch.setattr(limits, "MAX_OUTPUT_TOKENS", 10)        # pg_whoami answers far more than 10 tokens
    r = session_call(mcp_url, lambda s: s.call_tool("pg_whoami", {}), mint_dev_token(email, "claude-code-dev"))
    assert r.is_error
    err = json.loads(r.content[0].text)["error"]
    assert err["reason"] == "INTERNAL" and err["details"]["output_tokens_estimate"] > 10
    assert "smaller" in err["fix"]
    with connect() as conn:
        row = conn.execute(
            """SELECT outcome::text, reason FROM audit_events WHERE user_id = %s AND action = 'tool.pg_whoami'
               ORDER BY seq DESC LIMIT 1""", (uid,)).fetchone()
    assert row[0] == "error" and "too large" in row[1]


def test_a_page_image_counts_what_it_costs_the_model_not_its_encoded_length():
    # A page image is measured as width x height / 750 (queue/slices.image_tokens, the AT-3.7 measure), never by the
    # length of its base64 text: an intake check's page image was refused as "too long" (found 2026-11-03).
    import base64
    import zlib
    from mcp.types import ImageContent
    from services.orchestrator.queue.slices import image_tokens

    def png(width: int, height: int, noise: bytes) -> bytes:       # a valid PNG whose bytes do not compress
        def chunk(kind: bytes, data: bytes) -> bytes:
            return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
        rows = b"".join(b"\x00" + noise[(r * width * 3) % len(noise):][:width * 3].ljust(width * 3, b"\x01")
                        for r in range(height))
        ihdr = width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes([8, 2, 0, 0, 0])
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows, 0))
                + chunk(b"IEND", b""))

    data = png(1200, 1500, bytes(range(256)) * 64)
    assert image_tokens(data) < limits.MAX_OUTPUT_TOKENS < len(base64.b64encode(data)) // 4   # small cost, long text
    page = CallToolResult(content=[ImageContent(type="image", data=base64.b64encode(data).decode(), mimeType="image/png"),
                                   TextContent(type="text", text="page 1 of 1")])
    assert limits.check_output(page) is None
    assert limits.result_tokens(page) == image_tokens(data) + 3
