"""The web's "Send answers" button posts to /api/jobs/{job_id}/questions/finish (02 §19, action questions.finish); the
route was missing, so the button showed "This part isn't available yet" (J-2026-C5111D, 2026-11-11)."""

from types import SimpleNamespace

from pg.db import questions as Q
from services.api.routes import questions as routes


def test_the_finish_route_exists():
    assert any(r.path == "/api/jobs/{job_id}/questions/finish" and "POST" in r.methods for r in routes.router.routes)


def test_finish_checks_the_person_marks_the_answered_questions_and_wakes_the_engine(monkeypatch):
    checked = []
    monkeypatch.setattr(Q, "answer_check", lambda conn, user, job_id, answers, finish=False:
                        checked.append((job_id, answers, finish)) or {"client_id": "c", "summary": ""})

    class Conn:
        def __init__(self):
            self.sql = []

        def execute(self, sql, params=()):
            self.sql.append((" ".join(sql.split()), params))
            return SimpleNamespace(rowcount=3)

    conn = Conn()
    out = Q.finish(conn, SimpleNamespace(user_id="u"), "job")
    assert checked == [("job", [], True)]
    assert any(s.startswith("UPDATE questions SET finished_at = now()") and p == ("job",) for s, p in conn.sql)
    assert any("pg_notify('job_changed'" in s for s, _ in conn.sql)
    assert out == {"finished": 3}
