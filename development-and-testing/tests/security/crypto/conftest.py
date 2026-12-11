"""Fixtures for the file-encryption tests (AT-2.3, AT-2.10): a fake KMS key file of their own and synthetic
clients, jobs and people (never the shared seed client, because these tests crypto-shred)."""

from __future__ import annotations

import uuid

import pytest

from pg.db.connect import connect

US_LOCALE = '{"decimal":".","grouping":"3-3","date_order":"MDY"}'
ALL_DAY = '{"tz":"UTC","start":"00:00","end":"23:59"}'


@pytest.fixture(scope="session")
def kms_key_file(tmp_path_factory) -> str:
    from pg.crypto.fake_kms import create_key_file

    path = tmp_path_factory.mktemp("kms") / "fake-kms.key"
    create_key_file(path)
    return str(path)


@pytest.fixture(autouse=True)
def _kms(kms_key_file, monkeypatch):
    monkeypatch.setenv("FAKE_KMS_KEY_FILE", kms_key_file)
    monkeypatch.delenv("PG_ENV", raising=False)


def new_user(conn, role: str = "analyst") -> str:
    email = f"crypto-{uuid.uuid4().hex[:10]}@tivor.local"
    return str(conn.execute("""INSERT INTO users (workos_user_id, email, display_name, roles, working_hours)
                               VALUES (%s, %s, 'Crypto test person', %s::role_t[], %s::jsonb) RETURNING id""",
                            (f"test-{email}", email, [role], ALL_DAY)).fetchone()[0])


def new_client_job(conn, owner: str | None = None, status: str = "running") -> tuple[str, str]:
    owner = owner or new_user(conn)
    tag = uuid.uuid4().hex[:8].upper()
    client_id = str(conn.execute(
        """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                is_synthetic, created_by)
           VALUES (%s, 'Crypto test client (synthetic)', 'US', 'wholesale', 'USD', 1, %s::jsonb, true, %s)
           RETURNING id""", (f"C-K{tag}", US_LOCALE, owner)).fetchone()[0])
    job_id = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot, status)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, %s::job_status_t) RETURNING id""",
        (client_id, f"J-K{tag}", owner, new_user(conn, "reviewer"), b"synthetic problem", status)).fetchone()[0])
    return client_id, job_id


@pytest.fixture()
def world():
    """(client_id, job_id, owner_id) committed, so routes on other connections can see them."""
    with connect() as conn:
        owner = new_user(conn)
        client_id, job_id = new_client_job(conn, owner)
    return client_id, job_id, owner
