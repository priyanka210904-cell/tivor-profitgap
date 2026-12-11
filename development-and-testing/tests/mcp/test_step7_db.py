"""Step 4b: step 7's questions, recommendations, votes, answers and outputs in the database and storage
(02 §5.4 questions, question_options, question_answers, label_votes, recommendations; §5.1; CLAUDE.md S3, W13).

The job is the Indian synthetic sample (06 §3.5 G-IN) run through the engine with scripted AI work through the real
MCP server (tests.mcp.test_steps78_engine). Expected values come from the try's own files, the generator's key and
the registry, never from the code under test; the person answers through pg_answer.
"""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from pg import storage
from pg.crypto.envelope import is_encrypted_object
from pg.crypto.keys import client_dek
from pg.db.connect import connect
from pg.labels import db as labels_db
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_steps78_engine import (KEY, TRUTH, _answer_label_questions, _call, _decide_by_hand, _folder,
                                           _label_questions, _run_job, _step, job)  # noqa: F401  (fixture)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture()
def waiting(mcp_url, job):                                    # noqa: F811
    """Step 7 has voted and waits for a person (no label memory: big names voted on wait, 04 §9.4)."""
    email, job_id = job
    _run_job(mcp_url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "waiting_person"
    return email, job_id


def test_every_question_of_the_try_is_a_row_open_and_encrypted(mcp_url, waiting) -> None:
    email, job_id = waiting
    out = _folder() / "step7"
    questions = _read(out / "questions.json")
    names = {n["party_key"]: n["name_as_printed"] for n in _read(out / "names.json")}
    with connect() as conn:
        rows = conn.execute("""SELECT fork_key, kind, status, origin_step, conservative_option, text_enc
                               FROM questions WHERE job_id = %s ORDER BY ordinal""", (job_id,)).fetchall()
    want = [f"7:{q.get('check') or q['origin']}:{q['subject']}" for q in questions]
    assert [r[0] for r in rows] == want and want
    assert all((r[1], r[2], r[3], r[4]) == (q["kind"], "open", 7, "A") for r, q in zip(rows, questions))
    for r in rows:                                            # S3: no name in the stored question text
        assert bytes(r[5])[:1] == b"\x01"
        assert not any(name.encode() in bytes(r[5]) for name in names.values())
    # the person sees plain words with the real name rendered by code (item 40), and every option
    shown = {q["q_id"]: q for q in _call(mcp_url, email, "pg_questions", {"job_id": job_id}).structured_content["questions"]}
    for q in _label_questions(mcp_url, email, job_id):
        assert names[q["party_key"]] in q["text"] and "{{" not in q["text"]
        src = next(x for x in questions if x["subject"] == f"party:{q['party_key']}" and not x.get("check"))
        assert [(o["option_key"], o["label"]) for o in shown[q["q_id"]]["options"]] == \
            [(o["id"], o["label"]) for o in src["options"]]


def test_a_recommendation_is_shown_only_with_proof_code_confirmed(mcp_url, waiting) -> None:
    email, job_id = waiting
    questions = {f"party:{q['party_key']}": q for q in _label_questions(mcp_url, email, job_id)}
    tried = {q["subject"]: q for q in _read(_folder() / "step7" / "questions.json")}
    seen = 0
    for subject, q in questions.items():
        rec = tried[subject]["recommendation"]
        if rec is None:
            assert q["recommendation"] is None
            continue
        seen += 1
        shown = q["recommendation"]
        assert (shown["option_key"], shown["strength"]) == (rec["option"], rec["strength"])
        assert [p["printed_value"] for p in shown["proof"]] == [e["printed_value"] for e in rec["evidence"]]
        assert all(p["confirmed"] for p in shown["proof"]) and shown["why"] and "{{" not in shown["would_change_if"]
    with connect() as conn:
        flagged = conn.execute("""SELECT count(*) FROM question_options o JOIN questions q ON q.id = o.question_id
                                  WHERE q.job_id = %s AND o.recommended""", (job_id,)).fetchone()[0]
    assert flagged == seen


def test_every_vote_is_a_row_keyed_to_the_voting_task(waiting) -> None:
    _, job_id = waiting
    out = _folder() / "step7"
    votes = _read(out / "label_votes.json")
    norm = {n["party_key"]: n["normalised"] for n in _read(out / "names.json")}
    with connect() as conn:
        client = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        dek, _ = client_dek(conn, client, create=False)
        rows = conn.execute("""SELECT v.party_key_hash, v.category, t.kind FROM label_votes v
                               JOIN tasks t ON t.id = v.task_id WHERE v.job_id = %s""", (job_id,)).fetchall()
    assert len(rows) == len(votes) and {r[2] for r in rows} == {"label_vote"}
    hash_of = {pk: hmac.new(dek, n.encode(), hashlib.sha256).digest() for pk, n in norm.items()}
    assert sorted((bytes(h), c) for h, c, _ in rows) == sorted((hash_of[v["party_key"]], v["category"]) for v in votes)


def test_the_tries_files_are_stored_encrypted_and_read_back_the_same(waiting) -> None:
    _, job_id = waiting
    [run] = sorted((_folder() / "step7" / "runs").glob("E*-R*"))[-1:]
    names = [n["name_as_printed"] for n in _read(run / "names.json")]
    with connect() as conn:
        client = conn.execute("SELECT client_id::text FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
        for rel in ("labels.parquet", "questions.json", "label_votes.json", "gate.json"):
            blob = storage.get_bytes(f"{labels_db.outputs_prefix(client, job_id, run.name)}/{rel}")
            assert is_encrypted_object(blob) and not any(n.encode() in blob for n in names), rel
            assert labels_db.read_output(conn, job_id, run.name, rel) == (run / rel).read_bytes(), rel


def test_answers_through_pg_answer_finish_step_7_as_the_records_say(mcp_url, waiting) -> None:
    email, job_id = waiting
    assert _answer_label_questions(mcp_url, email, job_id) > 0
    _run_job(mcp_url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "passed"
    labels = _read(_folder() / "step7" / "labels.json")
    wrong = {rid: (labels[rid]["category"], cat) for rid, cat in KEY["categories"].items() if labels[rid]["category"] != cat}
    assert wrong == {}
    with connect() as conn:
        user = conn.execute("SELECT id::text FROM users WHERE email = %s", (email,)).fetchone()[0]
        rows = conn.execute("""SELECT q.status, a.via, a.answered_by::text FROM questions q
                               JOIN question_answers a ON a.question_id = q.id
                               WHERE q.job_id = %s AND q.fork_key LIKE '7:label:party:%%'""", (job_id,)).fetchall()
    assert rows and all(r == ("answered", "elicitation", user) for r in rows)
    qs = [q for q in _read(_folder() / "step7" / "questions.json")
          if not q.get("check") and q["origin"] == "label" and (q.get("answer") or {}).get("via") == "web"]
    answered = {q["subject"].split(":", 1)[1] for q in qs}
    unclear = {q["subject"].split(":", 1)[1] for q in qs if "unclear_wording" in q["why_queued"]}
    # every money line of an answered name is labelled by the person (its invoices are not labelled at step 7: n/a);
    # a name asked for its unclear wording (owner answer 5c, 2026-11-27) keeps the rule's label on the lines a rule
    # sorts (the lender's drawdowns), and the person labels every other line of it
    assert answered and all(v["label_source"] == "person" for v in labels.values()
                            if v["party_key"] in answered - unclear and v["category"] != "n/a")
    assert unclear and all(v["label_source"] == "person" or v["label_source"].startswith("rule:")
                           for v in labels.values() if v["party_key"] in unclear and v["category"] != "n/a")
    assert {pk for pk in unclear if any(v["label_source"] == "person" for v in labels.values()
                                        if v["party_key"] == pk)} == unclear


def test_a_category_typed_by_hand_is_a_decision_that_step_7_applies(mcp_url, waiting) -> None:
    email, job_id = waiting
    names = {n["party_key"]: n["name_as_printed"] for n in _read(_folder() / "step7" / "names.json")}
    questions = _label_questions(mcp_url, email, job_id)
    first, rest = questions[0], questions[1:]
    _decide_by_hand(email, job_id, first["q_id"], TRUTH[names[first["party_key"]]])
    with connect() as conn:
        answers, asked = labels_db.read_answers(conn, job_id)
    assert asked is not None
    assert [(a["party_key"], a["category"]) for a in answers] == \
        [(first["party_key"], TRUTH[names[first["party_key"]]])]
    for q in rest:
        _decide_by_hand(email, job_id, q["q_id"], TRUTH[names[q["party_key"]]])
    _run_job(mcp_url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "passed"
    labels = _read(_folder() / "step7" / "labels.json")
    assert {v["category"] for v in labels.values() if v["party_key"] == first["party_key"]} == \
        {TRUTH[names[first["party_key"]]]}


def test_no_answer_after_the_timeout_is_an_assumption_by_no_one(mcp_url, waiting, monkeypatch) -> None:
    email, job_id = waiting
    from services.orchestrator import steps78
    real = steps78.settings
    monkeypatch.setattr(steps78, "settings", lambda *a, **k: dict(real(*a, **k), questions_timeout_minutes=0))
    _run_job(mcp_url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "passed"                    # item 92: the conservative option, tagged A
    with connect() as conn:
        rows = conn.execute("""SELECT q.status, q.answer, a.via, a.answered_by FROM questions q
                               JOIN question_answers a ON a.question_id = q.id WHERE q.job_id = %s""",
                            (job_id,)).fetchall()
        still_open = conn.execute("SELECT count(*) FROM questions WHERE job_id = %s AND status = 'open'",
                                  (job_id,)).fetchone()[0]
    assert rows and all(r == ("assumed", "assumption", "timeout", None) for r in rows)
    assert still_open == 0
    labels = _read(_folder() / "step7" / "labels.json")
    assumed = [v for v in labels.values() if v["label_source"].startswith("question:")]
    assert assumed and all((v["category"], v["tag"]) == ("unsorted_assumed", "A") for v in assumed)
