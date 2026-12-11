"""Step 7's label tools (03 §8 #39 pg_label_queue, #40 pg_label_decide_prepare -> pg_label_decide; 02 §19
labels.queue / labels.decide; U7 parity, deviation D16).

The person's database job for the Indian synthetic sample (tests.mcp.test_steps78_engine `job`), run through the real
engine and MCP server: three scripted voters, one of whom disagrees on one name, so step 7 waits for a person. The
person then sorts that name through the new tools. The expected category is the generator's answer key, never an
output of the code under test.
"""

from __future__ import annotations

import json

import pyarrow.parquet as pq

from pg.db.connect import connect
from tests.mcp.test_questions_tools import _accept, _call
from tests.mcp.test_queue import _reason
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture used by `job`)
from tests.mcp.test_steps78_engine import TRUTH, _folder, _open_tasks, _step, _ticks, _work, job  # noqa: F401

NAME = "Swift Logistics"


def _split(url, email, job_id) -> None:
    """Steps 6-7 with the second voter disagreeing on NAME: step 7 waits for a person."""
    n = {"votes": 0}
    for _ in range(8):
        _ticks(job_id)
        if _step(job_id, 7)[0] in ("passed", "escalated", "waiting_person"):
            break
        for tid, kind in _open_tasks(job_id):
            vote = None
            if kind == "label_vote":
                n["votes"] += 1
                vote = {NAME: "packing"} if n["votes"] == 2 else None
            assert not _work(url, email, tid, kind, job_id, vote).is_error
    assert _step(job_id, 7)[0] == "waiting_person"


def _party_label(name: str) -> dict:
    folder = _folder()
    key = next(n["party_key"] for n in json.loads((folder / "step7" / "names.json").read_text(encoding="utf-8"))
               if n["name_as_printed"] == name)
    labels = pq.read_table(folder / "step7" / "labels.parquet").to_pylist()
    return next(r for r in labels if r["party_key"] == key)


def test_the_queue_lists_the_payments_to_sort_with_their_options(mcp_url, job) -> None:   # noqa: F811
    email, job_id = job
    _split(mcp_url, email, job_id)
    r = _call(mcp_url, email, "pg_label_queue", {"job_id": job_id})
    assert not r.is_error, r
    items = r.structured_content["items"]
    assert NAME in [i["name"] for i in items]
    item = next(i for i in items if i["name"] == NAME)
    assert item["money"].startswith("₹") and all(ch not in item["money"] for ch in "eE")    # code's display string
    assert {o["category"] for o in item["options"]} >= {"packing"}                       # the disputed choice is offered
    assert all(o["label"] for o in item["options"])


def test_a_persons_categories_are_recorded_and_step_7_passes_with_them(mcp_url, job) -> None:   # noqa: F811
    """The person sorts every waiting name in one confirmed request (the generator's answer key as their choice); each
    is a decide_label decision, encrypted and audited; step 7 runs again with them and passes; every money line ends
    labelled as the answer key says."""
    from tests.mcp.test_steps78_engine import KEY
    email, job_id = job
    _split(mcp_url, email, job_id)
    assert _reason(_call(mcp_url, email, "pg_label_decide",
                         {"intent_id": "00000000-0000-4000-8000-000000000999"})) == "NONCE_MISSING"   # model cannot
    assert _reason(_call(mcp_url, email, "pg_label_decide_prepare",
                         {"job_id": job_id, "items": [{"name": "Nobody Ltd", "category": TRUTH[NAME]}]},
                         elicit=_accept())) == "NOT_FOUND"
    assert _reason(_call(mcp_url, email, "pg_label_decide_prepare",
                         {"job_id": job_id, "items": [{"name": NAME, "category": "not_a_category"}]},
                         elicit=_accept())) == "SCHEMA"
    waiting = [i["name"] for i in _call(mcp_url, email, "pg_label_queue", {"job_id": job_id})
               .structured_content["items"]]
    assert NAME in waiting
    ok = _call(mcp_url, email, "pg_label_decide_prepare",
               {"job_id": job_id, "items": [{"name": n, "category": TRUTH[n]} for n in waiting]}, elicit=_accept())
    assert not ok.is_error, ok
    with connect() as conn:
        rows = conn.execute("SELECT kind, payload_enc, via FROM human_decisions WHERE job_id = %s", (job_id,)).fetchall()
        audits = [a for (a,) in conn.execute("SELECT action FROM audit_events WHERE job_id = %s AND action = "
                                            "'labels.decide'", (job_id,))]
    assert len(rows) == len(waiting) and all(k == "decide_label" and v == "elicitation" for k, _, v in rows)
    assert all(TRUTH[NAME].encode() not in bytes(b) for _, b, _ in rows)                       # encrypted (S3)
    assert audits == ["labels.decide"]
    assert _call(mcp_url, email, "pg_label_queue", {"job_id": job_id}).structured_content["items"] == []
    for _ in range(6):                                          # step 7 runs again with the answers: its AI work
        _ticks(job_id)
        if _step(job_id, 7)[0] in ("passed", "escalated", "waiting_person"):
            break
        for tid, kind in _open_tasks(job_id):
            assert not _work(mcp_url, email, tid, kind, job_id).is_error
    assert _step(job_id, 7)[0] == "passed"
    assert (_party_label(NAME)["category"], _party_label(NAME)["label_source"]) == (TRUTH[NAME], "person")
    labels = json.loads((_folder() / "step7" / "labels.json").read_text(encoding="utf-8"))
    assert {rid: labels[rid]["category"] for rid in KEY["categories"]} == KEY["categories"]


def test_after_sign_off_no_category_is_recorded(mcp_url, job) -> None:   # noqa: F811
    email, job_id = job
    _split(mcp_url, email, job_id)
    with connect() as conn:
        reviewer = conn.execute("SELECT reviewer_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        conn.execute("""INSERT INTO approvals (job_id, client_id, reviewer_id, efm_sha256, look_list_sha256, decision,
                                               via, step_up_at, signature, kms_sign_key_id)
                        SELECT id, client_id, %s, '\\x00', '\\x00', 'approved', 'web', now(), '\\x00', 'test-key'
                        FROM jobs WHERE id = %s""", (reviewer, job_id))
    assert _reason(_call(mcp_url, email, "pg_label_decide_prepare",
                         {"job_id": job_id, "items": [{"name": NAME, "category": TRUTH[NAME]}]},
                         elicit=_accept())) == "REFUSED_STAGE_LOCKED"
