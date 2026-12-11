"""Phase 3 acceptance tests that no other suite covers (08 Phase 3, AT-3.2, AT-3.3, AT-3.7, AT-3.9).

The other Phase 3 tests live in development-and-testing/tests/mcp/ (see development-and-testing/scripts/phase_check.py for the full AT -> test map). Every test
here makes its own clients, jobs and people, so leftover jobs in a shared database never change the outcome.

- AT-3.2 (RT-5): with client_visibility = members_only, a person who is not on the client's team sees none of its
  tasks in pg_tasks_list, and pg_task_claim on its task is refused NOT_MEMBER and audited.
- AT-3.3 (RT-2): on one file, the session that wrote recipe A cannot claim reader B, and reader B's session cannot
  claim the step-5 tester (nor can recipe A's).
- AT-3.7: every tool in tools/list answers in under 60 s and at most 20k tokens on the largest synthetic file the
  readers can read (errors count as answers). Commit tools (class H) need a person's one-time nonce: skipped, listed.
- AT-3.9 (03 §6.2): a subagent that skips pg_session_start, or reuses the reader's work-session id, cannot claim
  the tester task; a canary of the reader's session in canaries_seen refuses the tester's submission.
"""

from __future__ import annotations

import base64
import json
import time
import uuid
from pathlib import Path

import pytest

from pg.db.connect import connect
from services.api import mock
from services.mcp.dev_tokens import mint_dev_token
from services.mcp.pack import PACK
from services.orchestrator.queue.slices import image_tokens, token_estimate
from tests.conftest import session_call
from tests.mcp.test_queue import _call, _new_analyst, _post, _reason, _session, _user_id
from tests.orchestrator.test_read_gate import (CSV, COMMON, OK, RECIPE, RECIPE_B, _confirm_recipe, _fresh_format, _job, _open,
                                               _tick, _verifications)
from tests.orchestrator.test_engine import _steps

REPO = Path(__file__).resolve().parents[3]
CALL_SECONDS = 60                       # CLAUDE.md §3.3: a tool call returns in under 60 seconds
CALL_TOKENS = 20_000                    # ... and at most about 20k tokens (03 §4.8)
CELL_FORMATS = {"csv", "tsv", "txt", "xlsx", "xlsm"}     # what the step 3-5 readers read today (PROGRESS Phase A)


# --- shared helpers -------------------------------------------------------------------------------------------

def _claim(url, email, ws, task):
    return _call(url, email, "pg_task_claim", {"session_id": ws, "task_id": task})


def _work(url: str, email: str, task: str, ws: str | None = None) -> str:
    """Claim in a work session (fresh unless given), read the brief and every input. Returns the session id."""
    ws = ws or _session(url, email)
    r = _claim(url, email, ws, task)
    assert not r.is_error, r
    brief = _call(url, email, "pg_task_brief", {"task_id": task, "session_id": ws}).structured_content
    for ref in brief["inputs"]:
        assert not _call(url, email, "pg_task_inputs",
                         {"task_id": task, "session_id": ws, "slice": ref["slice_id"]}).is_error
    return ws


def _submit(url, email, task, ws, tool, payload):
    return _call(url, email, tool, {"task_id": task, "session_id": ws, **payload})


def _canary(ws: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT canary FROM work_sessions WHERE id = %s", (PACK.session_uuid(ws),)).fetchone()[0]


def _status(task: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT status::text FROM tasks WHERE id = %s", (task,)).fetchone()[0]


@pytest.fixture()
def fresh_format():
    """The read-gate chain needs the CSV's format to be new (no template); retire, never delete."""
    _fresh_format()
    yield
    _fresh_format()
    with connect() as conn:
        conn.execute("""UPDATE tasks SET status = 'cancelled' WHERE status IN ('queued', 'claimed')
                          AND job_id IN (SELECT id FROM jobs WHERE code LIKE 'V-%')""")
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE code LIKE 'V-%' AND status <> 'cancelled'")


def _to_reader_b(url: str):
    """One synthetic CSV through step 3 by real people's sessions. Returns (job, file, people, recipe A's session,
    the queued reader-B task)."""
    with connect() as conn:
        a, b, c, d = (_new_analyst(conn) for _ in range(4))
    job, (f,) = _job(CSV)
    _tick(job)
    recipe = _open(job, "recipe")
    assert len(recipe) == 1, "step 3 should ask for one reading plan"
    ws_a = _work(url, a, recipe[0])
    assert not _submit(url, a, recipe[0], ws_a, "pg_submit_recipe", {"recipe": RECIPE, **COMMON}).is_error
    _tick(job)
    tester3 = _open(job, "recipe_test")[0]
    ws_b = _work(url, b, tester3)
    assert not _submit(url, b, tester3, ws_b, "pg_submit_test_findings",
                       {"checklist": OK, "findings": [], "verifications": [], "verdict": "pass", **COMMON}).is_error
    _tick(job)
    _confirm_recipe(url, job)
    _tick(job)
    assert _steps(job)["3"][0] == "passed"
    reader = _open(job, "read_b")
    assert len(reader) == 1
    return job, f, (a, b, c, d), ws_a, reader[0]


def _reader_b_done(url: str, job: str, c: str, reader: str) -> tuple[str, str]:
    """Person c reads the file as reader B in their own session. Returns (c's session, the queued tester task)."""
    ws_c = _work(url, c, reader)
    assert not _submit(url, c, reader, ws_c, "pg_submit_recipe", {"recipe": RECIPE_B, **COMMON}).is_error
    _tick(job)
    testers = _open(job, "extraction_test")
    assert testers, "readers agree, so the page-image tester is asked for"
    return ws_c, testers[0]


# --- AT-3.2: a non-member cannot list or claim a members_only client's tasks ------------------------------------

@pytest.fixture()
def members_only():
    with connect() as conn:
        before = conn.execute("SELECT value FROM settings WHERE key = 'client_visibility'").fetchone()
        conn.execute("""INSERT INTO settings (key, value) VALUES ('client_visibility', '"members_only"')
                        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
    yield
    with connect() as conn:
        conn.execute("UPDATE settings SET value = %s::jsonb WHERE key = 'client_visibility'",
                     (json.dumps(before[0]) if before else '"all_team"',))


@pytest.fixture()
def own_client(members_only):
    """A synthetic client of its own, with one member and one outsider (both analysts, present, in hours)."""
    with connect() as conn:
        client = str(conn.execute(
            """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                    is_synthetic, created_by)
               VALUES (%s, 'Members-only Co (synthetic)', 'US', 'generic', 'USD', 1, '{}'::jsonb, true, %s)
               RETURNING id""", (f"C-M{uuid.uuid4().hex[:6]}", mock.ADMIN_ID)).fetchone()[0])
        job = str(conn.execute(
            """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, status,
                                 settings_snapshot)
               VALUES (%s, %s, %s, %s, 'synthetic', 'claude', 'running', '{}') RETURNING id""",
            (client, f"M-{uuid.uuid4().hex[:8]}", mock.ADMIN_ID, mock.REVIEWER_ID)).fetchone()[0])
        member = _new_analyst(conn, member_of=client)
        outsider = _new_analyst(conn, member_of=None)
    yield client, job, member, outsider
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE job_id = %s AND status IN ('queued', 'claimed')",
                     (job,))
        conn.execute("UPDATE jobs SET status = 'cancelled' WHERE id = %s", (job,))


def test_at_3_2_a_non_member_cannot_list_or_claim_the_clients_tasks(mcp_url: str, own_client) -> None:
    client, job, member, outsider = own_client
    task = _post(job_id=job)

    ws_m = _session(mcp_url, member)                          # control: the member does see it
    listed = _call(mcp_url, member, "pg_tasks_list", {"session_id": ws_m}).structured_content
    assert task in [t["task_id"] for t in listed["tasks"]]

    ws_o = _session(mcp_url, outsider)
    listed = _call(mcp_url, outsider, "pg_tasks_list", {"session_id": ws_o}).structured_content
    with connect() as conn:
        mine = {r[0] for r in conn.execute("SELECT id::text FROM tasks WHERE client_id = %s", (client,))}
    assert not mine & {t["task_id"] for t in listed["tasks"]}

    with connect() as conn:
        before = conn.execute("SELECT coalesce(max(seq), 0) FROM audit_events").fetchone()[0]
    assert _reason(_claim(mcp_url, outsider, ws_o, task)) == "NOT_MEMBER"
    assert _status(task) == "queued"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM leases WHERE task_id = %s", (task,)).fetchone()[0] == 0
        rows = conn.execute(
            """SELECT action, outcome::text, reason FROM audit_events WHERE seq > %s AND user_id = %s""",
            (before, _user_id(outsider))).fetchall()
    assert ("tool.pg_task_claim", "refused", "NOT_MEMBER") in rows

    # the job itself is hidden from the outsider too (03 §5.4 rule 2)
    assert _reason(_call(mcp_url, outsider, "pg_job_get", {"job_id": job})) == "NOT_MEMBER"


# --- AT-3.3: recipe A's session cannot read B; reader B's session cannot test -------------------------------------

def test_at_3_3_writer_reader_and_tester_sessions_stay_apart(mcp_url: str, fresh_format) -> None:
    job, f, (a, b, c, d), ws_a, reader = _to_reader_b(mcp_url)

    # the session that wrote recipe A cannot claim reader B for that file
    assert _reason(_claim(mcp_url, a, ws_a, reader)) == "REFUSED_SAME_SESSION"
    assert _status(reader) == "queued"

    ws_c, tester = _reader_b_done(mcp_url, job, c, reader)
    # reader B's session cannot claim the tester for that file, and neither can recipe A's session
    assert _reason(_claim(mcp_url, c, ws_c, tester)) == "REFUSED_SAME_SESSION"
    assert _reason(_claim(mcp_url, a, ws_a, tester)) == "REFUSED_SAME_SESSION"
    assert _status(tester) == "queued"

    # control: a fresh session of another person may take it
    assert not _claim(mcp_url, d, _session(mcp_url, d), tester).is_error


# --- AT-3.9: no session, a reused session, a seen canary -------------------------------------------------------

def test_at_3_9_skipped_or_reused_sessions_and_seen_canaries_are_refused(mcp_url: str, fresh_format) -> None:
    job, f, (a, b, c, d), ws_a, reader = _to_reader_b(mcp_url)
    ws_c, tester = _reader_b_done(mcp_url, job, c, reader)

    # a subagent that skipped pg_session_start: no session id, or one it made up
    assert _call(mcp_url, d, "pg_task_claim", {"task_id": tester}).is_error
    assert _reason(_claim(mcp_url, d, "ws_" + "a" * 26, tester)) == "SESSION_EXPIRED"
    # a subagent that reuses the reader's work-session id: as the reader's person, or as anyone else
    assert _reason(_claim(mcp_url, c, ws_c, tester)) == "REFUSED_SAME_SESSION"
    assert _reason(_claim(mcp_url, d, ws_c, tester)) == "SESSION_EXPIRED"
    assert _status(tester) == "queued"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM leases WHERE task_id = %s", (tester,)).fetchone()[0] == 0

    # a fresh session may claim, but reporting the reader's canary refuses the submission
    ws_d = _work(mcp_url, d, tester)
    payload = {**_verifications(job, f), "canaries_seen": [_canary(ws_c)]}
    assert _reason(_submit(mcp_url, d, tester, ws_d, "pg_submit_test_findings", payload)) == "REFUSED_CANARY"
    with connect() as conn:
        verdict = conn.execute("SELECT verdict FROM submissions WHERE task_id = %s", (tester,)).fetchone()[0]
    assert verdict == "rejected"


# --- AT-3.7: every tool, timed and measured, on the largest readable synthetic file --------------------------

def largest_synthetic_file() -> Path:
    """The largest file in development-and-testing/testdata/synthetic/**/corpus/ that the readers can read (scans are stored, never read,
    so they cannot make a tool answer bigger)."""
    from pg.intake.fingerprint import detect_format
    files = sorted((p for p in (REPO / "development-and-testing" / "testdata" / "synthetic").rglob("*") if p.is_file() and "corpus" in p.parts),
                   key=lambda p: p.stat().st_size, reverse=True)
    for p in files:
        if detect_format(p.read_bytes(), str(p)) in CELL_FORMATS:
            return p
    raise AssertionError("no readable synthetic file in development-and-testing/testdata/synthetic")


def _answer_tokens(result) -> int:
    total = 0
    for item in result.content:
        if getattr(item, "type", None) == "text":
            total += token_estimate(item.text)
        elif getattr(item, "type", None) == "image":
            total += image_tokens(base64.b64decode(item.data))
        else:
            total += token_estimate(json.dumps(item.model_dump(mode="json")))
    if not result.content and result.structured_content is not None:
        total += token_estimate(json.dumps(result.structured_content))
    return total


def _value(name: str, schema: dict, known: dict):
    if name in known:
        return known[name]
    for option in schema.get("anyOf", []):
        if option.get("type") != "null":
            schema = option
            break
    if "enum" in schema:
        return schema["enum"][0]
    return {"string": "x", "integer": 1, "boolean": False, "array": [], "object": {}}.get(schema.get("type"), "x")


def _args(tool, known: dict) -> dict:
    props = tool.input_schema.get("properties", {})
    required = set(tool.input_schema.get("required", []))
    return {k: _value(k, s, known) for k, s in props.items() if k in required or k in known}


@pytest.fixture()
def big_file_task(mcp_url: str, fresh_format):
    """A job holding the largest readable synthetic file; its step-3 reading-plan task is claimed by an analyst."""
    path = largest_synthetic_file()
    job, (f,) = _job(str(path.relative_to(REPO)))
    _tick(job)
    with connect() as conn:
        email = _new_analyst(conn)
    tasks = _open(job, "recipe")
    task = tasks[0] if tasks else None
    ws = _session(mcp_url, email)
    if task:
        assert not _claim(mcp_url, email, ws, task).is_error
    return path, job, f, email, ws, task


def test_at_3_7_every_tool_answers_in_time_and_size_on_the_largest_file(mcp_url: str, big_file_task) -> None:
    path, job, f, email, ws, task = big_file_task
    assert task, f"step 3 posted no reading-plan task for {path.name}: the large-file case was not exercised"
    slices = []
    if task:
        brief = _call(mcp_url, email, "pg_task_brief", {"task_id": task, "session_id": ws}).structured_content
        slices = [ref["slice_id"] for ref in brief["inputs"]]
    known = {"session_id": ws, "task_id": task or str(uuid.uuid4()), "job_id": job, "file_id": f,
             "client_id": mock.CLIENT_ID, "reviewer_id": mock.REVIEWER_ID, "slice": slices[0] if slices else "x",
             "recipe_id": str(uuid.uuid4()), "escalation_id": str(uuid.uuid4()), "intent_id": str(uuid.uuid4()),
             "surface": "claude_code", "model_self_report": "scripted (no AI)", "canaries_seen": [], "step": "3"}

    by_role: dict[str, object] = {}
    callers: dict[str, str] = {}
    for who in (email, "admin@tivor.local", "reviewer@tivor.local", "builder@tivor.local"):
        for tool in session_call(mcp_url, lambda s: s.list_tools(), mint_dev_token(who, "claude-code-dev")).tools:
            if tool.name not in by_role:
                by_role[tool.name], callers[tool.name] = tool, who
    skipped = sorted(n for n in by_role if PACK.tools.get(n, {}).get("class") == "H")
    # the lease must stay held while the inputs are read; release it last
    order = sorted((n for n in by_role if n not in skipped),
                   key=lambda n: (n == "pg_task_release", n.startswith("pg_submit_"), n != "pg_task_inputs", n))
    rows, problems = [], []
    for name in order:
        calls = ([{**_args(by_role[name], known), "slice": s} for s in slices] if name == "pg_task_inputs" and slices
                 else [_args(by_role[name], known)])
        for args in calls:
            start = time.monotonic()
            result = session_call(mcp_url, lambda s: s.call_tool(name, args),
                                  mint_dev_token(callers[name], "claude-code-dev"))
            seconds, tokens = time.monotonic() - start, _answer_tokens(result)
            rows.append((name, round(seconds, 2), tokens, "error" if result.is_error else "ok"))
            if seconds >= CALL_SECONDS or tokens > CALL_TOKENS:
                problems.append(f"{name}: {seconds:.1f} s, {tokens} tokens")
    print(f"\nAT-3.7 on {path.relative_to(REPO)} ({path.stat().st_size} bytes); "
          f"{len(rows)} calls; skipped (need a person's nonce): {', '.join(skipped)}")
    for row in rows:
        print("  %-34s %6.2f s %7d tokens  %s" % row)
    assert not problems, problems
    assert {r[0] for r in rows} | set(skipped) == set(by_role)
