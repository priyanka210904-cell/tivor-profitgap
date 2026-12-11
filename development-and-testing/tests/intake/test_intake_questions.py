"""Step 1's questions (pg.intake.questions; services/orchestrator/intake_step.settle_unsure / ask_about_gaps):
an unsure pair and each run of missing months become a question a person answers; nothing is guessed."""

from __future__ import annotations

import uuid

from pg.db.connect import connect
from pg.intake import questions as iq
from services.orchestrator.intake_step import ask_about_gaps, settle_unsure
from tests.api.conftest import api, new_job, world  # noqa: F401  (fixtures from the API tests)

GAPS = [{"kind": "bank_statement", "account_last4": "5528", "month": m} for m in ("2024-03", "2024-04", "2024-07")]


def _file(fid, fmt, start="2024-01-01", end="2024-12-31"):
    return {"file_id": fid, "format": fmt, "kind": "bank_statement", "account_last4": "5528",
            "period_from": start, "period_to": end}


def test_consecutive_missing_months_are_one_question():
    runs = iq.runs(GAPS)
    assert [(r["first"], r["last"]) for r in runs] == [("2024-03", "2024-04"), ("2024-07", "2024-07")]
    q = iq.gap_question(runs[0])
    assert "Mar 2024 to Apr 2024" in q["text"] and "ending 5528" in q["text"]
    assert [k for k, _ in q["options"]] == ["A", "B"] and q["kind"] == "gap"


def test_a_twin_question_names_files_by_kind_format_and_period_never_by_name():
    q = iq.twin_question(_file("a", "pdf"), [_file("b", "xlsx"), _file("c", "csv")])
    assert [k for k, _ in q["options"]] == ["A", "B", "C"] and q["pair_with"] == {"B": "b", "C": "c"}
    assert "PDF" in q["text"] and "Jan 2024 to Dec 2024" in q["text"]


def _answer(job: str, fork: str, answer: str, person: str) -> None:
    with connect() as conn:
        qid, client = conn.execute("SELECT id::text, client_id::text FROM questions WHERE job_id = %s AND fork_key = %s",
                                   (job, fork)).fetchone()
        conn.execute("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                        VALUES (%s, %s, %s, %s, 'web')""", (qid, client, answer, person))


def test_an_unsure_pair_waits_then_follows_the_persons_answer(api, world):
    job = new_job(api, world)["id"]
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    ident = [_file(a, "pdf"), _file(b, "xlsx", "2024-03-01")]
    pairing = {"pairs": [], "unsure": [(a, [b])], "one_version": []}
    with connect() as conn:
        out, still = settle_unsure(conn, job, pairing, ident, minutes=30)
    assert still == [iq.TWIN + a] and out["pairs"] == []                   # asked, not guessed
    _answer(job, iq.TWIN + a, "B", world.owner.id)
    with connect() as conn:
        out, still = settle_unsure(conn, job, pairing, ident, minutes=30)
    assert still == [] and out["pairs"] == [(a, b)] and out["one_version"] == []


def test_an_unanswered_pair_is_kept_apart_after_the_timeout_as_an_assumption(api, world):
    job = new_job(api, world)["id"]
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    ident = [_file(a, "pdf"), _file(b, "xlsx", "2024-03-01")]
    pairing = {"pairs": [], "unsure": [(a, [b])], "one_version": []}
    with connect() as conn:
        settle_unsure(conn, job, pairing, ident, minutes=30)
        out, still = settle_unsure(conn, job, pairing, ident, minutes=0)     # the timeout has passed
        status = conn.execute("SELECT status FROM questions WHERE job_id = %s AND fork_key = %s",
                              (job, iq.TWIN + a)).fetchone()[0]
    assert still == [] and out["pairs"] == [] and sorted(out["one_version"]) == sorted([a, b])
    assert status == "assumed"                                              # listed for sign-off


def test_missing_months_hold_until_a_person_says_go_ahead(api, world):
    job = new_job(api, world)["id"]
    with connect() as conn:
        still = ask_about_gaps(conn, job, GAPS)
    assert len(still) == 2
    _answer(job, still[0], "A", world.owner.id)                              # wait: still held
    _answer(job, still[1], "B", world.owner.id)                              # go ahead
    with connect() as conn:
        assert ask_about_gaps(conn, job, GAPS) == [still[0]]
        assert conn.execute("SELECT count(*) FROM questions WHERE job_id = %s AND origin_step = 1",
                            (job,)).fetchone()[0] == 2                      # each asked once


# --- the 3-year scope -------------------------------------------------------------------------------------------------

def _f(kind, start, end):
    return {"file_id": f"{kind}-{start}", "kind": kind, "format": "csv", "period_from": start, "period_to": end}


def test_the_scope_is_the_three_fiscal_years_ending_with_the_latest_one_covered():
    files = [_f("bank_statement", "2023-04-01", "2026-03-31")]
    assert iq.scope_years(files, 4) == [2024, 2025, 2026]            # FY 2023-24 to FY 2025-26 (April start)
    assert iq.scope_years(files, 1) == [2024, 2025, 2026]
    assert iq.fy_label(2026, 4) == "FY 2025-26" and iq.fy_label(2026, 1) == "FY 2026"


def test_a_year_a_record_group_misses_is_a_hole_and_the_bank_is_always_checked():
    files = [_f("sales_register", "2023-04-01", "2026-03-31"), _f("bank_statement", "2024-04-01", "2026-03-31")]
    assert iq.scope_holes(files, 4) == [{"group": "bank", "year": 2024}]
    q = iq.scope_question({"group": "bank", "year": 2024}, 4, [2024, 2025, 2026])
    assert "FY 2023-24" in q["text"] and "FY 2023-24 to FY 2025-26" in q["text"] and q["kind"] == "scope"
    only_sales = [_f("sales_register", "2023-04-01", "2026-03-31")]
    assert [h["group"] for h in iq.scope_holes(only_sales, 4)] == ["bank", "bank", "bank"]   # no bank at all
    assert iq.scope_holes([], 4) == []                                # no period stated: no scope
