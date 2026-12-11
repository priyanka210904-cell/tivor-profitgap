"""A re-run of step 7 votes only on names whose lines changed or that a tester sent back (Phase C, owner 2026-11-19).

J-2026-A7D807 re-ran step 7 five times; every round asked three fresh sessions to vote again on all 32 names and
every payee again whether it is a person (about 25 fresh chats a round) for the same lines. Now an unchanged name
keeps the previous round's three accepted votes (pg.labels.carry); everything after the vote runs as before. A name
the tester found wrong always goes back to a fresh vote, and so does any name whose lines differ.
"""

import json

import pytest

from pg.labels import carry
from scripts import sample_steps as S
from test_step7_retries import Scripted, _attempt, _category_of, _fill_missing_votes, _finding, _records_of


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _vote_keys(try_dir, kind="VOTE"):
    """Party keys served in this try's vote (or person) tasks."""
    keys = set()
    for f in (try_dir / "tasks").glob(f"T7-{kind}-*.json"):
        keys |= set(_read(f).get("party_keys", []))
    return keys


@pytest.fixture(scope="module")
def pk1_category(tmp_path_factory):
    base = tmp_path_factory.mktemp("carry_plain")
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    S.step6(job_dir, job)
    S.step7(job_dir, job, data_dir=base)
    return _category_of(_read(job_dir / "step7" / "labels.json"), "PK-0001")


def _retried(tmp_path, pk1_category, **kw):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)

    def test(task, sub):
        if _attempt(task) == 1:
            sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1])]
            sub["verdict"] = "fail"
        return sub
    r7 = S.step7(job_dir, job, data_dir=tmp_path,
                 provider=Scripted(vote=_fill_missing_votes({"PK-0001": pk1_category}), test=test), **kw)
    return r7, job_dir / "step7" / "runs" / "R01"


def test_a_retry_votes_only_on_the_name_the_tester_sent_back(tmp_path, pk1_category):
    r7, run = _retried(tmp_path, pk1_category)
    assert r7["status"] == "passed" and r7["attempt"] == 2
    first, second = _vote_keys(run / "A1"), _vote_keys(run / "A2")
    assert len(first) > 1                     # PK-0001 was labelled from memory in try 1, then the tester sent it back
    assert second == {"PK-0001"}                                   # only the sent-back name is voted on
    carried = _read(run / "A2" / "carried_votes.json")
    kept = {c["party_key"] for c in carried if c["kind"] == "votes"}
    assert kept == first - {"PK-0001"} and all(c["from_run"] == "A1" for c in carried)
    assert _vote_keys(run / "A2", "PERSON") == set()               # every payee's person votes were carried too


def test_carried_votes_give_the_same_labels_as_the_round_they_came_from(tmp_path, pk1_category):
    _, run = _retried(tmp_path, pk1_category)
    a1, a2 = _read(run / "A1" / "labels.json"), _read(run / "A2" / "labels.json")
    kept = {c["party_key"] for c in _read(run / "A2" / "carried_votes.json") if c["kind"] == "votes"}
    for rid, lab in a2.items():
        if lab["party_key"] in kept:
            assert (lab["category"], lab["label_source"]) == (a1[rid]["category"], a1[rid]["label_source"]), rid


def test_a_name_whose_lines_changed_is_voted_on_again(tmp_path, pk1_category, monkeypatch):
    real = carry.previous_votes

    def changed(job_dir):
        out = real(job_dir)
        if not out:                                                # try 1: no earlier round
            return out
        target = sorted(n for n, c in out.items() if c.get("votes"))[0]
        out[target] = dict(out[target], fp="changed")              # as if one of its lines differed
        changed.norm = target
        return out
    monkeypatch.setattr(carry, "previous_votes", changed)
    _, run = _retried(tmp_path, pk1_category)
    names = {n["normalised"]: n["party_key"] for n in _read(run / "A2" / "names.json")}
    assert names[changed.norm] in _vote_keys(run / "A2")
    assert names[changed.norm] not in {c["party_key"] for c in _read(run / "A2" / "carried_votes.json")}


def test_the_fingerprint_changes_with_any_printed_content():
    row = {"date": "2024-04-01", "amount": "-100.00", "description": "NEFT ACME", "record_id": "R1", "seq": 1}
    base = carry.fingerprint([row], False)
    assert carry.fingerprint([dict(row, record_id="R9", seq=7)], False) == base     # ids and order are not content
    assert carry.fingerprint([dict(row, amount="-100.01")], False) != base
    assert carry.fingerprint([dict(row, description="NEFT ACME LTD")], False) != base
    assert carry.fingerprint([row, row], False) != base                              # an added line
    assert carry.fingerprint([row], True) != base                                    # now has invoices


def test_no_earlier_round_means_every_name_is_voted_on(tmp_path):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    assert carry.previous_votes(job_dir) == {}
    S.step7(job_dir, job, data_dir=tmp_path)
    assert not (job_dir / "step7" / "runs" / "R01" / "A1" / "carried_votes.json").exists()
