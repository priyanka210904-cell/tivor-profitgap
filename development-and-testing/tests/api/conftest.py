"""Fixtures for the web API tests (Phase 2 part G).

Sign-in is not exercised here (part B owns it): each request runs as a synthetic `WebUser` through
`app.dependency_overrides[services.api.deps.current_user]`. All people, clients and AI connections are made up and
get a random tag, so the tests never collide with other suites' rows.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from fastapi.testclient import TestClient

from pg.db.connect import connect

REPO = Path(__file__).resolve().parents[3]
WORKING_HOURS = json.dumps({"tz": "UTC", "start": "00:00", "end": "23:59"})
US_LOCALE = json.dumps({"decimal": ".", "grouping": "3-3", "date_order": "MDY"})
TWO_VERSIONS = ("Best results: send two versions of the same records, for example the bank statement as PDF and "
                "Excel, or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the errors "
                "that survived every other check.")
ONE_VERSION_ITEM = "Send the same records as Excel too (or PDF): it lets us double-check every line"
SCAN_TEXT = "Can't read scans yet: please also send a digital version"


def sql(query: str, args: Any = None, fetch: bool = True):
    """Run SQL as the test database owner (set-up and checks only; the API runs through user_conn)."""
    with connect() as conn:
        cur = conn.execute(query, args)
        return cur.fetchall() if fetch and cur.description else None


@dataclass
class Person:
    id: str
    email: str
    name: str
    roles: tuple[str, ...]

    def web_user(self):
        from services.api.deps import WebUser

        return WebUser(user_id=self.id, email=self.email, display_name=self.name, roles=self.roles)


@dataclass
class World:
    tag: str
    admin: Person
    owner: Person            # analyst, Claude business seat (verified)
    analyst2: Person         # analyst, Claude and ChatGPT both connected and verified
    no_ai: Person            # analyst with no AI connected
    personal: Person         # analyst whose Claude is a personal plan
    reviewer: Person
    reviewer2: Person
    builder: Person
    synthetic_client: str
    real_client: str


def _person(conn, tag: str, label: str, roles: tuple[str, ...]) -> Person:
    pid = str(uuid.uuid4())
    email = f"api-{label}-{tag}@test.tivor.local"
    name = f"Test {label.title()} {tag}"
    conn.execute("""INSERT INTO users (id, workos_user_id, email, display_name, roles, working_hours)
                    VALUES (%s, %s, %s, %s, %s::role_t[], %s::jsonb)""",
                 (pid, f"test-api-{label}-{tag}", email, name, list(roles), WORKING_HOURS))
    return Person(pid, email, name, roles)


def _connect_ai(conn, person: Person, vendor: str, plan: str, verified_by: str | None) -> None:
    conn.execute("""INSERT INTO ai_connections (user_id, vendor, oauth_client_id, plan_declared, plan_verified_by,
                                                plan_verified_at, status)
                    VALUES (%s, %s, %s, %s, %s, CASE WHEN %s::uuid IS NULL THEN NULL ELSE now() END, 'connected')""",
                 (person.id, vendor, f"test-api-{vendor}", plan, verified_by, verified_by))


def make_client(conn, created_by: str, *, synthetic: bool, tag: str) -> str:
    cid = str(uuid.uuid4())
    conn.execute("""INSERT INTO clients (id, code, name, country, industry_group, currency, fy_start_month, locale,
                                         is_synthetic, created_by)
                    VALUES (%s, %s, %s, 'US', 'wholesale', 'USD', 1, %s::jsonb, %s, %s)""",
                 (cid, f"C-T{uuid.uuid4().hex[:6].upper()}",
                  f"{'Sample' if synthetic else 'Pretend Real'} Traders {tag} (synthetic test)", US_LOCALE,
                  synthetic, created_by))
    return cid


@pytest.fixture(scope="session")
def world(database) -> World:
    from services.api.routes.settings import seed_settings

    tag = uuid.uuid4().hex[:8]
    with connect() as conn:
        seed_settings(conn)
        for vendor in ("claude", "chatgpt"):
            conn.execute("""INSERT INTO oauth_clients (client_id, display_name, vendor, registration, redirect_uris, status)
                            VALUES (%s, %s, %s, 'pre_registered', '{}', 'approved') ON CONFLICT DO NOTHING""",
                         (f"test-api-{vendor}", f"API test {vendor}", vendor))
        admin = _person(conn, tag, "admin", ("admin",))
        owner = _person(conn, tag, "owner", ("analyst",))
        analyst2 = _person(conn, tag, "analyst2", ("analyst",))
        no_ai = _person(conn, tag, "noai", ("analyst",))
        personal = _person(conn, tag, "personal", ("analyst",))
        reviewer = _person(conn, tag, "reviewer", ("reviewer",))
        reviewer2 = _person(conn, tag, "reviewer2", ("reviewer",))
        builder = _person(conn, tag, "builder", ("builder",))
        _connect_ai(conn, owner, "claude", "claude_team", admin.id)
        _connect_ai(conn, analyst2, "claude", "claude_team", admin.id)
        _connect_ai(conn, analyst2, "chatgpt", "chatgpt_business", admin.id)
        _connect_ai(conn, personal, "claude", "personal_test_only", None)
        _connect_ai(conn, reviewer, "claude", "claude_enterprise", admin.id)
        _connect_ai(conn, admin, "claude", "claude_enterprise", admin.id)
        synthetic_client = make_client(conn, admin.id, synthetic=True, tag=tag)
        real_client = make_client(conn, admin.id, synthetic=False, tag=tag)
    return World(tag, admin, owner, analyst2, no_ai, personal, reviewer, reviewer2, builder, synthetic_client,
                 real_client)


class Api:
    """A TestClient that signs in as one synthetic person and sends an Idempotency-Key with every write."""

    def __init__(self, client: TestClient):
        self.client = client
        self.user = None

    def as_(self, person: Person) -> "Api":
        from services.api.deps import current_user
        from services.api.main import app

        from services.api.auth import require_csrf

        user = person.web_user()
        app.dependency_overrides[current_user] = lambda: user
        app.dependency_overrides[require_csrf] = lambda: None     # sign-in and CSRF are part B's tests
        self.user = person
        return self

    def get(self, path: str, **kw):
        return self.client.get(path, **kw)

    def _write(self, method: str, path: str, body: Any, key: str | None, headers: dict | None):
        h = dict(headers or {})
        if key is not False:
            h["Idempotency-Key"] = key or str(uuid.uuid4())
        return self.client.request(method, path, json=body, headers=h)

    def post(self, path: str, body: Any = None, key: Any = None, headers: dict | None = None):
        return self._write("POST", path, body if body is not None else {}, key, headers)

    def patch(self, path: str, body: Any = None, key: Any = None, headers: dict | None = None):
        return self._write("PATCH", path, body if body is not None else {}, key, headers)

    def put(self, path: str, body: Any = None, key: Any = None, headers: dict | None = None):
        return self._write("PUT", path, body if body is not None else {}, key, headers)


@pytest.fixture
def api(world) -> Api:
    from services.api.deps import current_user
    from services.api.main import app

    with TestClient(app, raise_server_exceptions=False) as client:
        yield Api(client)
    from services.api.auth import require_csrf

    app.dependency_overrides.pop(current_user, None)
    app.dependency_overrides.pop(require_csrf, None)


@pytest.fixture
def keep_settings():
    """Restore the settings table after a test that changes rules."""
    before = sql("SELECT key, value::text FROM settings")
    yield
    with connect() as conn:
        conn.execute("DELETE FROM settings")
        for key, value in before:
            conn.execute("INSERT INTO settings (key, value) VALUES (%s, %s::jsonb)", (key, value))


@pytest.fixture
def prod_env(monkeypatch):
    monkeypatch.setenv("PG_ENV", "production")


def set_setting(key: str, value: Any) -> None:
    sql("""INSERT INTO settings (key, value) VALUES (%s, %s::jsonb)
           ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""", (key, json.dumps(value)), fetch=False)


def audit_rows(user_id: str, action: str) -> list[tuple]:
    return sql("""SELECT outcome::text, reason, job_id::text, client_id::text, seq FROM audit_events
                  WHERE user_id = %s AND action = %s ORDER BY seq""", (user_id, action))


def add_file(job_id: str, client_id: str, name: str, fmt: str, *, status: str = "uploaded", twin: str | None = None,
             source: str = "export") -> str:
    fid = str(uuid.uuid4())
    sql("""INSERT INTO files (id, job_id, client_id, source_type, format, original_name_enc, sha256, size_bytes,
                              original_ext, status, via, twin_group_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 10, %s, %s, 'web', %s)""",
        (fid, job_id, client_id, source, fmt, name.encode(), hashlib.sha256(fid.encode()).digest(),
         "." + name.rsplit(".", 1)[-1], status, twin), fetch=False)
    return fid


def new_job(api: Api, world: World, as_: Person | None = None, **over) -> dict:
    body = {"client_id": world.synthetic_client, "problem": "Sales went up but there is less money in the bank.",
            "reviewer_id": world.reviewer.id} | over
    r = api.as_(as_ or world.owner).post("/api/jobs", body)
    assert r.status_code == 201, r.text
    return r.json()["job"]


_SCHEMAS: dict[str, dict] = {}


def check_schema(action_id: str, which: str, payload: Any) -> None:
    """Validate a request or response against the action's JSON Schema in schemas/api/."""
    actions = {a["id"]: a for a in yaml.safe_load((REPO / "registry/actions.yaml").read_text(encoding="utf-8"))}
    path = actions[action_id][which]
    assert path, f"{action_id} has no {which} schema"
    if path not in _SCHEMAS:
        _SCHEMAS[path] = json.loads((REPO / path).read_text(encoding="utf-8"))
    jsonschema.validate(payload, _SCHEMAS[path])


STRUCTURAL_INT_KEYS = {"stage", "index"}


def assert_numbers_are_strings(payload: Any, where: str = "$") -> None:
    """02 §19.2 / CLAUDE.md N3: every number is a string; only structural integers (the stage index) are allowed."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)):
                assert k in STRUCTURAL_INT_KEYS and isinstance(v, int), f"{where}.{k} is a JSON number: {v!r}"
            else:
                assert_numbers_are_strings(v, f"{where}.{k}")
    elif isinstance(payload, list):
        for i, v in enumerate(payload):
            assert not isinstance(v, float) and (isinstance(v, bool) or not isinstance(v, int)), f"{where}[{i}]"
            assert_numbers_are_strings(v, f"{where}[{i}]")
