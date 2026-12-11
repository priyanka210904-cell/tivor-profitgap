"""Step 7 on the queue (services/orchestrator/steps78.find_task): a cancelled task is never this try's work.

A late file's re-freeze cancels the queued work of the steps after it (04 §10.4 rule 4). Step 7 then looks for its
vote by content; before, it found the cancelled vote (same inputs), took it as still pending and never posted a new
one, so the step waited for ever. Now only live tasks are matched, and the try posts its votes again.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pg.db.connect import connect
from services.orchestrator.queue import post_task
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.steps78 import find_task
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)

PARTY_LIST = '[{"party_key": "PK-0001", "name": "BLUEBIRD MARKET"}]'


def _step7(conn, job_id):
    started = datetime.now(timezone.utc) - timedelta(minutes=1)
    sid = conn.execute(
        """INSERT INTO job_steps (job_id, client_id, step_no, status, attempt, max_attempts, started_at)
           SELECT id, client_id, 7, 'working', 1, 3, %s FROM jobs WHERE id = %s RETURNING id::text""",
        (started, job_id)).fetchone()[0]
    return {"id": sid, "started_at": started}


def _vote(conn, job_id):
    sl = add_slice(conn, job_id=job_id, kind="party_list", route="party_list", content=PARTY_LIST)
    return post_task(conn, job_id=job_id, step_no=7, kind="label_vote", role_class="voter", input_slice_ids=[sl],
                     prompt_id="label_vote", prompt_version="v1", schema_id="label_votes", schema_version="v1",
                     model_tier="light", priority=100, route_required=["party_list"])


def test_a_cancelled_vote_is_not_found_so_the_try_posts_it_again(person) -> None:  # noqa: F811
    _, job_id = person
    with connect() as conn:
        step = _step7(conn, job_id)
        old = _vote(conn, job_id)
        conn.execute("UPDATE tasks SET status = 'cancelled' WHERE id = %s", (old,))
        assert find_task(conn, step, "label_vote", PARTY_LIST) is None           # was (old, 'cancelled')
        new = _vote(conn, job_id)
        assert find_task(conn, step, "label_vote", PARTY_LIST) == (new, "queued")


def test_a_live_vote_is_still_found(person) -> None:  # noqa: F811
    _, job_id = person
    with connect() as conn:
        step = _step7(conn, job_id)
        tid = _vote(conn, job_id)
        assert find_task(conn, step, "label_vote", PARTY_LIST) == (tid, "queued")
