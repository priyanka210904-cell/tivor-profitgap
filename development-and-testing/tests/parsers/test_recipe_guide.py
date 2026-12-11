"""What a reading-plan writer is told (04 §6.5.1, §6.3): the rules a plan needs, and on a new try what failed.
Found 2026-11-04: both were missing, so a sales register failed twice with every retry written blind."""

from pg.recipes.grammar import recipe_guide
from services.orchestrator.recipe_step import last_try_note


def test_the_guide_says_how_to_mark_totals_and_multi_line_records():
    text = recipe_guide("csv")
    assert "control_rows" in text and "continuation" in text and '"line": true' in text
    assert "`amount` is the invoice total" in text


def test_a_new_try_hears_what_failed_and_only_that():
    note = last_try_note([{"check_id": "tie_out:A-11", "pass": False, "note": "printed_grand_total missing"}])
    assert "tie_out:A-11" in note and "printed_grand_total missing" in note


def test_a_first_try_gets_no_note():
    assert last_try_note([]) is None


def test_a_plan_the_reader_cannot_run_fails_its_try_and_never_stops_the_engine(monkeypatch):
    from services.orchestrator import reading

    def broken(src, recipe):
        raise KeyError("when")
    monkeypatch.setattr(reading, "source", lambda conn, file_id: {})
    monkeypatch.setattr(reading, "reading_a", broken)
    tie = reading.tie_out(None, "F1", {})
    assert tie["passed"] is False and tie["checks"][0]["check_id"] == "plan_runs"
