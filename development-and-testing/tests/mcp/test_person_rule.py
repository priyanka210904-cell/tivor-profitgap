"""The person rule of 03 §6.3 (D-49): `person_rule` (prefer | require) and `other_person_first_minutes` are
read from the job's settings snapshot (02 §5.6, `snapshot` rows), with the registry default when absent.

AI-14 (03 §12): with `require`, the same person is never accepted, however long the task waits.
"""

from __future__ import annotations

import json

import pytest

from pg.db.connect import connect
from tests.mcp.test_queue import (JOB_ID, _claim, _call, _post, _reason, _session,  # noqa: F401
                                  person)


@pytest.fixture()
def snapshot():
    """Set keys in the mock job's settings snapshot for one test, then put the old snapshot back."""
    with connect() as conn:
        before = conn.execute("SELECT settings_snapshot FROM jobs WHERE id = %s", (JOB_ID,)).fetchone()[0]

    def set_(**values):
        with connect() as conn:
            merged = {**(before or {}), **values}
            conn.execute("UPDATE jobs SET settings_snapshot = %s::jsonb WHERE id = %s", (json.dumps(merged), JOB_ID))

    yield set_
    with connect() as conn:
        conn.execute("UPDATE jobs SET settings_snapshot = %s::jsonb WHERE id = %s",
                     (None if before is None else json.dumps(before), JOB_ID))


def _window_minutes(task_id: str):
    with connect() as conn:
        return conn.execute("""SELECT extract(epoch FROM person_exclusive_until - created_at) / 60,
                                      person_exclusive_until = 'infinity'
                               FROM tasks WHERE id = %s""", (task_id,)).fetchone()


def _reader_then_tester(url: str, email: str) -> tuple[str, str]:
    reader = _post()
    ws1 = _session(url, email)
    _claim(url, email, ws1, task_id=reader)
    _call(url, email, "pg_task_release", {"task_id": reader, "session_id": ws1, "reason": "other"})
    tester = _post(kind="extraction_test", role_class="tester", step_no=5,
                   differ_session_from=[reader], prefer_other_person_from=[reader])
    return reader, tester


def test_window_length_comes_from_the_snapshot(person: str, snapshot) -> None:
    snapshot(other_person_first_minutes=37, person_rule="prefer")
    reader = _post()
    tester = _post(kind="extraction_test", role_class="tester", step_no=5,
                   differ_session_from=[reader], prefer_other_person_from=[reader])
    minutes, forever = _window_minutes(tester)
    assert round(minutes) == 37 and forever is False


def test_registry_default_when_the_snapshot_has_no_value(person: str, snapshot) -> None:
    with connect() as conn:
        conn.execute("UPDATE jobs SET settings_snapshot = settings_snapshot - 'other_person_first_minutes' "
                     "- 'person_rule' WHERE id = %s", (JOB_ID,))
    reader = _post()
    tester = _post(kind="extraction_test", role_class="tester", step_no=5,
                   differ_session_from=[reader], prefer_other_person_from=[reader])
    minutes, _ = _window_minutes(tester)
    assert round(minutes) == 10


def test_ai14_require_never_accepts_the_same_person(mcp_url: str, person: str, snapshot) -> None:
    snapshot(person_rule="require", other_person_first_minutes=10)
    _, tester = _reader_then_tester(mcp_url, person)
    assert _window_minutes(tester)[1] is True              # the window never ends
    ws2 = _session(mcp_url, person)
    assert _reason(_claim(mcp_url, person, ws2, task_id=tester)) == "REFUSED_PREFER_OTHER_PERSON"
    with connect() as conn:                                 # even after the prefer-window would have closed
        conn.execute("UPDATE tasks SET created_at = created_at - interval '1 day' WHERE id = %s", (tester,))
    result = _claim(mcp_url, person, ws2, task_id=tester)
    assert _reason(result) == "REFUSED_PREFER_OTHER_PERSON"
    assert json.loads(result.content[0].text)["error"]["retryable"] is False


def test_prefer_with_zero_minutes_lets_the_same_person_in_at_once(mcp_url: str, person: str, snapshot) -> None:
    snapshot(person_rule="prefer", other_person_first_minutes=0)
    _, tester = _reader_then_tester(mcp_url, person)
    ws2 = _session(mcp_url, person)
    assert not _claim(mcp_url, person, ws2, task_id=tester).is_error
    with connect() as conn:
        assert conn.execute("SELECT same_person FROM tasks WHERE id = %s", (tester,)).fetchone()[0] is True
