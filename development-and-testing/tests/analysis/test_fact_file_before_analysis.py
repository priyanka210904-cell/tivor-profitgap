"""06 W-17 (D-35, 04 §8): the client's fact file is checked before analysis.

The analysis task (step 10) is served the client's fact file as read at the moment the task is posted: every active
fact, including one added after the job started, and never a fact a later one superseded. The blind analysis gets
no fact file (its route is blind). Needs DATABASE_URL. Synthetic data only.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest

from pg.db.connect import connect
from tests.analysis import step10_world as sw
from tests.analysis.test_analyse_step_work import (_accept, _settle, _slices, _tasks, job,  # noqa: F401  (fixture)
                                                   step10_registry)
from tests.prescribe.test_whats_coming_view import drop_facts


def _fact(conn, client_id: str, code: str, subject: str, recorded_by: str, supersedes: str | None = None) -> None:
    body = json.dumps({"statement": f"synthetic fact {code}", "value": {"type": "text", "v": subject}, "scope": {}})
    conn.execute(
        """INSERT INTO client_facts (fact_code, client_id, kind, affects_numbers, subject, value_type, body_enc,
                                     confidence, source, channel, recorded_by, supersedes_id)
           VALUES (%s, %s, 'owner_fact', false, %s, 'text', %s, 'owner_stated', 'owner', 'call', %s,
                   (SELECT id FROM client_facts WHERE client_id = %s AND fact_code = %s))""",
        (code, client_id, subject, body.encode(), recorded_by, client_id, supersedes))


def _client(w) -> str:
    with connect() as conn:
        return conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (w.job_id,)).fetchone()[0]


@pytest.fixture()
def world(job) -> Iterator:                               # noqa: F811
    """The step-10 world; its facts are removed before the world is (client_facts is append-only)."""
    yield job
    with connect() as conn:
        drop_facts(conn, _client(job))


def test_w17_the_analysis_is_served_the_current_fact_file(world):
    job, client = world, _client(world)
    with connect() as conn:
        _fact(conn, client, "F-W17-OLD", "w17_routing_old", job.owner_id)
        _fact(conn, client, "F-W17-NEW", "w17_routing_new", job.owner_id, supersedes="F-W17-OLD")
    _settle(job)
    blind = _tasks(job)[0]
    blind_text = "\n".join(c for _, _, c in _slices(blind["slices"]))
    assert "F-W17-NEW" not in blind_text and "Client facts on file" not in blind_text     # blind: no fact file
    with connect() as conn:                               # added after the job started, before the analysis is posted
        _fact(conn, client, "F-W17-LATE", "w17_goal_late", job.owner_id)
    _accept(job, blind["id"], sw.good_breadth())
    _settle(job)
    analyse = next(t for t in _tasks(job) if t["kind"] == "analyse")
    sheet = [c for k, _, c in _slices(analyse["slices"]) if k == "fact_sheet" and "Client facts on file" in c]
    assert len(sheet) == 1
    assert "F-W17-NEW | owner_fact | w17_routing_new" in sheet[0]
    assert "F-W17-LATE | owner_fact | w17_goal_late" in sheet[0]
    assert "F-W17-OLD" not in sheet[0]                    # superseded: never given to the analyst
