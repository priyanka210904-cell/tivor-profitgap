"""Settings → Activity log: GET /api/activity (05 §6.7.5; 02 §19.2 pagination, §19.5 `audit.query`).

Admins see every row; everyone else sees only their own. Rows are plain words: who, what, when, outcome, and for a
refusal "Not allowed:" plus the reason's plain message. No banned word (05 §3.2) appears anywhere in the response.
All people, jobs and rows are synthetic.
"""

from __future__ import annotations

import json
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from pg.audit import append
from pg.db.connect import connect
from services.api import deps
from services.api.deps import WebUser
from services.api.main import app

# 05-UI.md §3.2, every table (the only list). Whole words, case-insensitive.
BANNED = [
    "gate", "layer", "check layer", "tester", "test agent", "route", "vendor", "model", "LLM", "lane", "recipe",
    "template", "parser", "locator", "schema", "extraction", "extract", "reconciliation", "reconcile", "MCP",
    "connector", "task queue", "task", "lease", "worker", "provenance", "pipeline", "step 5", "G5", "G14",
    "UNPROVEN", "PROVED", "NEEDS REVIEW", "confidence score", "accuracy", "agent", "orchestrator", "hash", "EFM",
    "freeze", "override", "accept anyway", "radar", "module", "dashboard spec", "registry", "lever", "guarantee",
    "guaranteed", "back-test", "backtest", "champion", "challenger", "drift", "structural break",
    "confidence interval", "prediction interval", "quantile", "probability",
]
BANNED_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in BANNED) + r")\b", re.IGNORECASE)


def _make_user(name: str, roles: list[str]) -> WebUser:
    user_id = str(uuid.uuid4())
    with connect() as conn:
        conn.execute(
            """INSERT INTO users (id, workos_user_id, email, display_name, roles, working_hours)
               VALUES (%s, %s, %s, %s, %s::role_t[], '{"tz":"UTC","start":"07:00","end":"21:00"}')""",
            (user_id, f"test-activity-{user_id}", f"{user_id}@example.test", name, roles))
    return WebUser(user_id=user_id, email=f"{user_id}@example.test", display_name=name, roles=tuple(roles))


@pytest.fixture(scope="module")
def world():
    admin = _make_user("Ada Admin", ["admin"])
    priya = _make_user("Priya Sample", ["analyst"])
    ravi = _make_user("Ravi Sample", ["analyst", "reviewer"])
    job_id = str(uuid.uuid4())
    rows = [   # oldest first
        dict(actor_kind="person", channel="web", action="jobs.create", outcome="ok", user_id=priya.user_id),
        dict(actor_kind="person", channel="web", action="signoff.approve", outcome="refused", user_id=priya.user_id,
             reason="REFUSED_MAKER_CHECKER"),
        dict(actor_kind="ai_session", channel="mcp", action="tool.pg_task_claim", outcome="refused",
             user_id=ravi.user_id, vendor="claude", reason="REFUSED_SAME_ROUTE"),
        dict(actor_kind="ai_session", channel="mcp", action="tool.pg_submit_reading", outcome="refused",
             user_id=ravi.user_id, vendor="chatgpt", reason="lease expired before the gate ran"),
        dict(actor_kind="system", channel="system", action="gate.decide", outcome="ok"),
    ]
    with connect() as conn:
        seqs = [append(conn, job_id=job_id, **row) for row in rows]
    return dict(admin=admin, priya=priya, ravi=ravi, job_id=job_id, seqs=seqs)


@pytest.fixture
def as_user():
    client = TestClient(app)

    def use(user: WebUser) -> TestClient:
        app.dependency_overrides[deps.current_user] = lambda: user
        return client

    yield use
    app.dependency_overrides.pop(deps.current_user, None)


def _all_pages(client: TestClient, **params) -> tuple[list[dict], list[str]]:
    items, bodies, cursor = [], [], None
    for _ in range(20):
        query = dict(params, **({"cursor": cursor} if cursor else {}))
        resp = client.get("/api/activity", params=query)
        assert resp.status_code == 200, resp.text
        bodies.append(resp.text)
        body = resp.json()
        items += body["items"]
        cursor = body["next_cursor"]
        if cursor is None:
            return items, bodies
    raise AssertionError("pagination did not end")


def _assert_plain(text: str) -> None:
    hit = BANNED_RE.search(text)
    assert hit is None, f"banned word {hit.group(0)!r} in: {text[max(0, hit.start() - 80):hit.end() + 80]}"


def test_admin_sees_every_row_newest_first_with_cursor(world, as_user):
    client = as_user(world["admin"])
    items, bodies = _all_pages(client, job=world["job_id"], limit=2)
    assert len(bodies) == 3                                  # 2 + 2 + 1
    assert [i["id"] for i in items] == [f"ae_{s}" for s in reversed(world["seqs"])]
    for body in bodies:
        _assert_plain(body)
    newest = items[0]
    assert newest["who"] == "Tivor" and newest["outcome"] == "ok"
    assert set(newest) >= {"id", "at", "who", "what", "outcome", "text"}


def test_refusals_are_explained_in_plain_words(world, as_user):
    client = as_user(world["admin"])
    items, bodies = _all_pages(client, job=world["job_id"], outcome="refused")
    assert len(items) == 3
    assert all(i["outcome"] == "refused" and i["text"].startswith(i["who"]) for i in items)
    assert all("Not allowed: " in i["text"] and i["reason"] for i in items)
    by_seq = {i["id"]: i for i in items}
    maker = by_seq[f"ae_{world['seqs'][1]}"]
    assert maker["who"] == "Priya Sample"
    assert "someone else must approve" in maker["reason"].lower()
    claude = by_seq[f"ae_{world['seqs'][2]}"]
    assert claude["text"].endswith("(in Claude)")
    chatgpt = by_seq[f"ae_{world['seqs'][3]}"]
    assert chatgpt["text"].endswith("(in ChatGPT)")
    for body in bodies:
        _assert_plain(body)                                  # the free-text reason with technical words is not shown


def test_admin_filters_by_person(world, as_user):
    client = as_user(world["admin"])
    items, _ = _all_pages(client, job=world["job_id"], person=world["ravi"].user_id)
    assert [i["id"] for i in items] == [f"ae_{s}" for s in reversed(world["seqs"][2:4])]


def test_others_see_only_their_own_rows(world, as_user):
    client = as_user(world["priya"])
    items, bodies = _all_pages(client, job=world["job_id"])
    assert [i["id"] for i in items] == [f"ae_{s}" for s in reversed(world["seqs"][:2])]
    for body in bodies:
        _assert_plain(body)


def test_others_cannot_read_someone_elses_rows_and_the_refusal_is_logged(world, as_user):
    client = as_user(world["priya"])
    resp = client.get("/api/activity", params={"person": world["ravi"].user_id})
    assert resp.status_code == 403
    err = resp.json()["error"]
    assert err["code"] == "refused" and err["reason"] == "REFUSED_ROLE"
    _assert_plain(err["message"] + " " + err["fix"])
    with connect() as conn:
        row = conn.execute("""SELECT outcome::text, reason FROM audit_events
                               WHERE user_id = %s AND action = 'audit.query' ORDER BY seq DESC LIMIT 1""",
                           (world["priya"].user_id,)).fetchone()
    assert row == ("refused", "REFUSED_ROLE")
    # ...and that refusal shows up in her own log, in plain words
    items, bodies = _all_pages(client, outcome="refused", limit=1)
    assert "Not allowed: " in items[0]["text"]
    _assert_plain(bodies[0])


def test_spec_path_is_the_same_endpoint(world, as_user):
    client = as_user(world["admin"])
    a = client.get("/api/activity", params={"job": world["job_id"]}).json()
    b = client.get("/api/audit", params={"job": world["job_id"]}).json()
    assert a == b


@pytest.mark.parametrize("params", [
    {"limit": "0"}, {"limit": "51"}, {"outcome": "maybe"}, {"cursor": "not-a-cursor"}, {"person": "nobody"},
    {"job": "x"}, {"colour": "red"},
])
def test_bad_queries_are_refused_plainly(world, as_user, params):
    client = as_user(world["admin"])
    resp = client.get("/api/activity", params=params)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "invalid"


def test_numbers_are_strings_or_structural(world, as_user):
    client = as_user(world["admin"])
    body = client.get("/api/activity", params={"job": world["job_id"]}).json()
    for item in body["items"]:
        for value in item.values():
            assert not isinstance(value, (int,)) or isinstance(value, bool), json.dumps(item)
