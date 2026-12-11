"""The reviewer's command-line release (development-and-testing/scripts/release_model.py).

It shows what would be released, needs an exact "yes", and then calls release_for_analysis unchanged: a reviewer who
is not the job owner releases (a decision and a model.release audit row); the job owner, someone without the role,
or anything but "yes" records nothing. The gate world comes from tests/analysis/conftest.py (build_world),
which already holds one release, so each test counts what the run adds.
"""

from __future__ import annotations

import pytest

from pg.db.connect import connect
from scripts.release_model import run
from tests.analysis.conftest import _user, build_world


def _email(user_id: str) -> str:
    with connect() as conn:
        return conn.execute("SELECT email::text FROM users WHERE id = %s", (user_id,)).fetchone()[0]


def _releases(job_id: str) -> int:
    with connect() as conn:
        return conn.execute("""SELECT count(*) FROM human_decisions WHERE job_id = %s AND kind = 'release_for_analysis'""",
                            (job_id,)).fetchone()[0]


def _audits(job_id: str) -> int:
    with connect() as conn:
        return conn.execute("SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'model.release'",
                            (job_id,)).fetchone()[0]


@pytest.fixture()
def world():
    with connect() as conn:
        return build_world(conn)


def _run(world, email, answer):
    """Run the script; returns (exit code, what it printed, (new releases, new model.release audit rows))."""
    before = (_releases(world.job_id), _audits(world.job_id))
    said = []
    code = run(["--job", world.job_id, "--version", "1", "--email", email], ask=lambda _: answer, out=said.append)
    after = (_releases(world.job_id), _audits(world.job_id))
    return code, "\n".join(said), (after[0] - before[0], after[1] - before[1])


def test_a_reviewer_who_says_yes_releases_and_it_is_audited(world) -> None:
    code, said, new = _run(world, _email(world.reviewer_id), "yes")
    assert code == 0 and "Released." in said, said
    assert world.sha in said and world.job_code in said and "What releasing means" in said
    assert new == (1, 1)


def test_anything_but_yes_releases_nothing(world) -> None:
    code, said, new = _run(world, _email(world.reviewer_id), "y")
    assert code == 1 and "Nothing was released." in said
    assert new == (0, 0)


def test_the_job_owner_is_refused_and_nothing_is_recorded(world) -> None:
    code, said, new = _run(world, _email(world.owner_id), "yes")
    assert code == 1 and "REFUSED_MAKER_CHECKER" in said and "Nothing was recorded." in said
    assert new == (0, 0)


def test_a_person_without_the_reviewer_role_is_refused(world) -> None:
    with connect() as conn:
        analyst = _user(conn, "analyst")
    code, said, new = _run(world, _email(analyst), "yes")
    assert code == 1 and "REFUSED_ROLE" in said
    assert new == (0, 0)
