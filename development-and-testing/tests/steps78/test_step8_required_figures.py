"""Step 8 asks about the figures step 10 needs, before it locks the model (Phase B, owner-approved 2026-11-19).

J-2026-A7D807: step 8 passed with sales not measurable in every year, and the job then stopped at step 10's input
check (S09, REQUIRED_FIGURE_MISSING) with nothing a person could do there. Now a passed step-8 try with a required
figure missing in a full fiscal year waits for a person, with one question per figure and the model's own reason:
A hold (the conservative option), B send the files back (the step fails and escalates), C go ahead (the figure stays
not measurable with its reason, goes on the sign-off list, and S09 accepts it). Nothing goes ahead by itself.
The model file here is written by hand in the shape step 8 writes it.
"""

from __future__ import annotations

from pathlib import Path

from pg.analysis.input_gate.checks import missing_required
from pg.analysis.input_gate.evidence import accepted_missing
from pg.core import canonical
from pg.db.connect import connect
from services.orchestrator.steps78 import REQUIRED_FORK, required_hold
from services.api import mock
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)


def _years(country: str) -> tuple[str, str]:
    return ("FY23-24", "FY24-25") if country == "IN" else ("FY2024", "FY2025")


def _metric(mid: str, period: str, value: str | None, reason: str | None = None) -> dict:
    return {"id": mid, "period": period, "display_name": "Sales invoiced", "value": value, "reason": reason,
            "status": "not_measurable" if value is None else "verified", "type": "money",
            "if_missing": "No sales register covers this period."}


def _job(job_id: str) -> tuple[dict, str]:
    with connect() as conn:
        client_id, country = conn.execute(
            "SELECT j.client_id::text, c.country::text FROM jobs j JOIN clients c ON c.id = j.client_id "
            "WHERE j.id = %s", (job_id,)).fetchone()
    return {"id": job_id, "client_id": client_id}, country


def _model(tmp_path: Path, country: str, second: tuple[str | None, str | None]) -> Path:
    y1, y2 = _years(country)
    doc = {"periods": [y1, f"{y1}Q1", y2, "ALL"],
           "metrics": [_metric("revenue_invoiced", y1, None, "source_missing"),
                       _metric("revenue_invoiced", f"{y1}Q1", None, "source_missing"),   # part-year: not asked
                       _metric("revenue_invoiced", y2, *second),
                       _metric("revenue_invoiced", "ALL", None, "no_printed_rate")]}  # not a full year: not asked
    canonical.write(tmp_path / "step8" / "efm" / "v3" / "efm.json", doc)
    return tmp_path


def _hold(job_id: str, jd: Path):
    job, _ = _job(job_id)
    with connect() as conn:
        return required_hold(conn, job, jd, {"status": "passed", "efm_version": 3})


def _questions(job_id: str) -> dict[str, str]:
    with connect() as conn:
        return dict(conn.execute("SELECT fork_key, status FROM questions WHERE job_id = %s AND origin_step = 8",
                                 (job_id,)).fetchall())


def _answer(job_id: str, key: str, choice: str, by: str | None = mock.ANALYST_ID) -> None:
    with connect() as conn:
        qid, client = conn.execute("SELECT id, client_id FROM questions WHERE job_id = %s AND fork_key = %s",
                                   (job_id, REQUIRED_FORK + key)).fetchone()
        conn.execute("""INSERT INTO question_answers (question_id, client_id, answer, answered_by, via)
                        VALUES (%s, %s, %s, %s, 'web')""", (qid, client, choice, by))
        conn.execute("UPDATE questions SET answer = %s, status = 'answered' WHERE id = %s", (choice, qid))


def test_missing_required_lists_full_years_only_with_the_models_reason() -> None:
    doc = {"periods": ["FY23-24", "FY23-24Q1", "FY24-25", "ALL"],
           "metrics": [_metric("revenue_invoiced", "FY23-24", None, "source_missing"),
                       _metric("revenue_invoiced", "FY24-25", "100.00")]}
    assert missing_required(doc, country="IN", fy_start_month=4) == [
        {"metric": "revenue_invoiced", "period": "FY23-24", "reason": "source_missing"}]
    doc["metrics"].pop()                                        # a figure the model does not hold at all
    assert {m["period"]: m["reason"] for m in missing_required(doc, country="IN", fy_start_month=4)} == {
        "FY23-24": "source_missing", "FY24-25": "absent"}


def test_every_required_figure_present_passes_without_a_question(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    _, country = _job(job_id)
    jd = _model(tmp_path, country, ("100.00", None))
    canonical.write(jd / "step8" / "efm" / "v3" / "efm.json",
                    {**canonical.read(jd / "step8" / "efm" / "v3" / "efm.json"),
                     "metrics": [_metric("revenue_invoiced", y, "100.00") for y in _years(country)]})
    assert _hold(job_id, jd)[0] == "pass" and _questions(job_id) == {}


def test_a_missing_figure_holds_the_step_and_asks_once_per_figure(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    _, country = _job(job_id)
    y1, y2 = _years(country)
    jd = _model(tmp_path, country, (None, "no_printed_rate"))
    state, note, _ = _hold(job_id, jd)
    assert state == "waiting" and f"revenue_invoiced@{y1}" in note and f"revenue_invoiced@{y2}" in note
    assert _questions(job_id) == {REQUIRED_FORK + f"revenue_invoiced@{y}": "open" for y in (y1, y2)}
    assert _hold(job_id, jd)[0] == "waiting" and len(_questions(job_id)) == 2     # the next tick asks nothing twice


def test_only_a_named_persons_go_ahead_passes_and_goes_on_the_signoff_list(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    _, country = _job(job_id)
    y1, y2 = _years(country)
    jd = _model(tmp_path, country, (None, "no_printed_rate"))
    _hold(job_id, jd)
    _answer(job_id, f"revenue_invoiced@{y1}", "A")                        # hold: nothing goes ahead
    _answer(job_id, f"revenue_invoiced@{y2}", "C", by=None)               # no person: never a go-ahead
    assert _hold(job_id, jd)[0] == "waiting"
    with connect() as conn:
        assert accepted_missing(conn, job_id) == {}
    _answer(job_id, f"revenue_invoiced@{y1}", "C")
    _answer(job_id, f"revenue_invoiced@{y2}", "C")
    state, _, keys = _hold(job_id, jd)
    assert state == "pass" and keys == [f"revenue_invoiced@{y1}", f"revenue_invoiced@{y2}"]
    items = canonical.read(jd / "step8" / "signoff_items.json")
    assert {(i["kind"], i["period"], i["reason"]) for i in items} == {
        ("required_figure_go_ahead", y1, "source_missing"), ("required_figure_go_ahead", y2, "no_printed_rate")}
    with connect() as conn:                                               # step 10's S09 reads the same answers
        assert set(accepted_missing(conn, job_id)) == {f"revenue_invoiced@{y1}", f"revenue_invoiced@{y2}"}


def test_send_back_fails_the_step_so_it_escalates(person, tmp_path) -> None:  # noqa: F811
    _, job_id = person
    _, country = _job(job_id)
    y1, _ = _years(country)
    jd = _model(tmp_path, country, (None, "no_printed_rate"))
    _hold(job_id, jd)
    _answer(job_id, f"revenue_invoiced@{y1}", "B")
    state, note, _ = _hold(job_id, jd)
    assert state == "send_back" and f"revenue_invoiced@{y1}" in note
