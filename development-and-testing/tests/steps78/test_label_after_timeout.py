"""A label question that timed out (the conservative option, tagged A) can still be sorted by a person afterwards:
their category counts on step 7's next try (decision 9: answers change until sign-off; J-2026-C5111D, 2026-11-12)."""

from datetime import datetime, timezone
from types import SimpleNamespace

from pg.labels import db

AT = datetime(2026, 11, 12, 7, 34, tzinfo=timezone.utc)
Q = {"origin": "label", "subject": "party:PK-0004", "direction": "out", "conservative_option": "A",
     "options": [{"id": "A", "category": "unsorted_assumed"}, {"id": "B", "category": "other_out"}]}


class Conn:
    def execute(self, sql, params=()):
        if "FROM jobs" in sql:
            return SimpleNamespace(fetchone=lambda: ("client",))
        return SimpleNamespace(fetchall=lambda: [("q1", "assumption", None, AT, "timeout")])


def _patch(monkeypatch, decisions):
    monkeypatch.setattr(db, "client_dek", lambda *a, **k: (b"k", None))
    monkeypatch.setattr(db, "_decisions", lambda conn, dek, job_id: decisions)
    monkeypatch.setattr(db, "_sidecar", lambda dek, client_id, job_id, qid: {"asked_at": "2026-11-12T07:04:00+00:00",
                                                                         "question": Q})
    monkeypatch.setattr(db, "_override_reason", lambda conn, dek, qid: None)


def test_a_timed_out_question_alone_is_left_to_the_runner(monkeypatch):
    _patch(monkeypatch, {})
    answers, _ = db.read_answers(Conn(), "job")
    assert answers == []


def test_a_persons_category_after_the_timeout_counts(monkeypatch):
    _patch(monkeypatch, {"q1": {"q_id": "q1", "category": "related_party_out", "by": "u", "at": "2026-11-12T08:00:00+00:00"}})
    answers, _ = db.read_answers(Conn(), "job")
    assert answers == [{"party_key": "PK-0004", "category": "related_party_out", "direction": "out", "by": "u",
                        "at": "2026-11-12T08:00:00+00:00"}]
