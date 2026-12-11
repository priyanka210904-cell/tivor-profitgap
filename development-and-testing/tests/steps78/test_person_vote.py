"""Part 4.6b (2026-10-24): step 7's person vote (D-63; brief person_vote@v1, schema person.v1, owner-approved) with the
owner's answers: every payee with money out is asked, whatever labelled its money; three fresh sessions, only a
unanimous yes or no counts; anything else is a person question that never holds step 7 (the payee stays grouped);
the client's own memory answers a payee it remembers and is never cross-client.

On the committed US sample (synthetic) with its recorded person votes (development-and-testing/testdata/sample78/replay/person_vote_*.json).
"""

from __future__ import annotations

import json
from pathlib import Path

from helpers import SAMPLE
from pg.labels import db as labels_db
from pg.labels import tasks as T
from pg.labels.memory import LabelMemory
from pg.labels.names import normalise
from pg.labels.registry import load_labels
from scripts import sample_steps as S


class Votes:
    """The recorded replay, with the person votes of one variant changed for the named payees."""

    def __init__(self, change: dict[str, str] | None = None, variant: int = 2, bad_quote: bool = False) -> None:
        self.base = T.ReplayProvider(SAMPLE / "replay")
        self.change, self.variant, self.bad_quote = change or {}, variant, bad_quote
        self.person_tasks: list[dict] = []

    def submit(self, task):
        session, sub = self.base.submit(task)
        if task["kind"].startswith("person_vote_"):
            self.person_tasks.append(task)
            names = {i["party_key"]: i["name"] for i in json.loads(
                task["inputs"].split("\n", 1)[1].rsplit("\n</client_document>", 1)[0])}
            persons = []
            for p in sub["persons"]:
                if task["kind"].endswith(str(self.variant)) and names[p["party_key"]] in self.change:
                    p = dict(p, is_person=self.change[names[p["party_key"]]])
                if self.bad_quote and task["kind"].endswith("1"):
                    p = dict(p, reason_quote="not in the inputs")
                persons.append(p)
            sub = dict(sub, persons=persons)
        return session, sub


def _run(tmp_path: Path, provider=None, answer_rows=None, seed_persons=(), monkeypatch=None):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    if seed_persons:   # the sample runner re-seeds memory on every run: add the remembered answers after its seed
        real = S.memory_for

        def memory_for(*a, **kw):
            mem = real(*a, **kw)
            reg = load_labels()
            for name, answer in seed_persons:
                mem.learn_person(normalise(name, reg), answer, source="person", job_id="earlier", confirmed_by="u")
            return mem
        monkeypatch.setattr(S, "memory_for", memory_for)
    rows = None
    if answer_rows is not None:
        rows = json.loads((SAMPLE / "replay" / "label_answers.json").read_text(encoding="utf-8"))["answers"] + answer_rows
    r = S.step7(job_dir, job, data_dir=tmp_path, provider=provider, answer_rows=rows)
    names = {n["name_as_printed"]: n for n in json.loads((job_dir / "step7" / "names.json").read_text(encoding="utf-8"))}
    return r, names, job_dir


def test_every_payee_with_money_out_is_asked_and_a_unanimous_answer_counts(tmp_path) -> None:
    r, names, job_dir = _run(tmp_path)
    assert r["status"] == "passed" and r["checks"]["person_vote_submissions_accepted"]
    assert (names["JORDAN RIVERS"]["is_person"], names["JORDAN RIVERS"]["person_source"]) == ("yes", "vote")
    assert (names["SERVICE CHARGE"]["is_person"], names["SERVICE CHARGE"]["person_source"]) == ("no", "vote")
    # customers whose money only comes in are never asked (names.json's money_out leaves out own transfers, so
    # "TO SAVINGS" shows 0.00 there yet has money-out lines and is asked)
    customers = [n for n in names.values() if n["has_invoices"] and n["money_out"] == "0.00"]
    assert customers and all(n["is_person"] == "not_asked" for n in customers)
    votes = json.loads((job_dir / "step7" / "person_votes.json").read_text(encoding="utf-8"))
    assert len(votes) == 3 * sum(1 for n in names.values() if n["person_source"] == "vote")


def test_a_payee_labelled_by_a_rule_is_still_asked(tmp_path) -> None:
    provider = Votes()
    _run(tmp_path, provider)
    served = {pk for t in provider.person_tasks for pk in t["party_keys"]}
    labels = json.loads(next((tmp_path / "jobs").glob("*/step7/labels.json")).read_text(encoding="utf-8"))
    by_rule = {v["party_key"] for v in labels.values() if v["label_source"].startswith("rule:")}
    assert by_rule & served                     # names a hard rule labelled still get the person question


def test_a_split_answer_becomes_a_person_question_that_never_holds_the_step(tmp_path) -> None:
    r, names, job_dir = _run(tmp_path, Votes({"JORDAN RIVERS": "no"}))
    assert r["status"] == "passed"                                               # never holds step 7
    assert (names["JORDAN RIVERS"]["is_person"], names["JORDAN RIVERS"]["person_source"]) == ("unconfirmed",
                                                                                               "question_open")
    q = next(q for q in json.loads((job_dir / "step7" / "questions.json").read_text(encoding="utf-8"))
             if q.get("origin") == "person")
    assert (q["blocks_gate"], q["conservative_option"], q["answer"]) == (False, "A", None)
    assert [o["is_person"] for o in q["options"]] == ["yes", "no"] and "{{p:" in q["text_tpl"]
    signoff = json.loads((job_dir / "step7" / "signoff_items.json").read_text(encoding="utf-8"))
    assert any(s["kind"] == "person_question_pending" and s["subject"] == q["subject"] for s in signoff)


def test_a_persons_answer_settles_the_question(tmp_path) -> None:
    _, names0, _ = _run(tmp_path / "a", Votes({"JORDAN RIVERS": "CANNOT_DETERMINE"}))
    pk = names0["JORDAN RIVERS"]["party_key"]
    _, names, _ = _run(tmp_path / "b", Votes({"JORDAN RIVERS": "CANNOT_DETERMINE"}),
                       answer_rows=[{"party_key": pk, "is_person": "yes", "by": "u-1"}])
    assert (names["JORDAN RIVERS"]["is_person"], names["JORDAN RIVERS"]["person_source"]) == ("yes", "person")


def test_the_clients_memory_answers_a_payee_it_remembers(tmp_path, monkeypatch) -> None:
    provider = Votes()
    _, names, _ = _run(tmp_path, provider, seed_persons=[("JORDAN RIVERS", "yes")], monkeypatch=monkeypatch)
    assert (names["JORDAN RIVERS"]["is_person"], names["JORDAN RIVERS"]["person_source"]) == ("yes", "memory")
    served = {pk for t in provider.person_tasks for pk in t["party_keys"]}
    assert names["JORDAN RIVERS"]["party_key"] not in served


def test_a_rejected_person_vote_fails_the_retryable_check(tmp_path) -> None:
    r, _, _ = _run(tmp_path, Votes(bad_quote=True))
    assert r["checks"]["person_vote_submissions_accepted"] is False
    assert r["status"] in ("retrying", "escalated")


def test_check_person_refuses_missing_extra_double_and_inexact_answers() -> None:
    task = {"party_keys": ["PK-1", "PK-2"], "inputs": '[{"name": "ALPHA"}, {"name": "BETA"}]',
            "differ_session_from": []}
    base = {"basis": "b", "model_self_report": "m", "canaries_seen": []}
    ok = dict(base, persons=[{"party_key": "PK-1", "is_person": "yes", "reason_quote": "ALPHA"},
                             {"party_key": "PK-2", "is_person": "no", "reason_quote": "BETA"}])
    assert T.check_person(task, ok, {}, "ws") == []
    bad = dict(base, persons=[{"party_key": "PK-1", "is_person": "yes", "reason_quote": "ALPHA"},
                              {"party_key": "PK-1", "is_person": "no", "reason_quote": "GAMMA"},
                              {"party_key": "PK-9", "is_person": "no", "reason_quote": "ALPHA"}])
    problems = T.check_person(task, bad, {}, "ws")
    assert {"no answer for PK-2", "more than one answer for PK-1", "PK-9 is not in this task's inputs",
            "PK-1: the quote is not exact text from the inputs"} <= set(problems)
    wrong = dict(base, persons=[{"party_key": "PK-1", "is_person": "maybe", "reason_quote": "ALPHA"}])
    assert any(p.startswith("SCHEMA") for p in T.check_person(task, wrong, {}, "ws"))


def test_a_stored_person_answer_reads_back_in_step7s_format() -> None:
    q = {"origin": "person", "subject": "person:PK-0012", "conservative_option": "A",
         "options": [{"id": "A", "is_person": "yes"}, {"id": "B", "is_person": "no"}]}
    assert labels_db._one(q, "B", None, "u-1", "t", None) == {"party_key": "PK-0012", "is_person": "no", "by": "u-1",
                                                              "at": "t"}
    assert labels_db._one(q, "assumption", None, "u-1", "t", None)["is_person"] == "yes"   # "Not sure": grouped


def test_person_answers_live_in_the_clients_memory_only(tmp_path) -> None:
    mem = LabelMemory(tmp_path / "c.json", tmp_path / "x.json", "C1", b"k" * 32, b"p" * 32)
    mem.learn_person("jordan rivers", "yes", source="person", job_id="J1", confirmed_by="u")
    mem.save()
    assert mem.lookup_person("jordan rivers") == "yes" and mem.lookup("jordan rivers") is None
    assert json.loads((tmp_path / "x.json").read_text(encoding="utf-8")) == []          # nothing cross-client
    mem.learn_person("jordan rivers", "no", source="person", job_id="J2", confirmed_by="u")
    assert mem.lookup_person("jordan rivers") == "no"
