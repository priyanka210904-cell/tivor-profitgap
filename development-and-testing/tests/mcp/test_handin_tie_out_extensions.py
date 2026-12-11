"""The hand-in tie-out runs the plan with its recipe_extensions, as the step's end check does (J-2026-844864).

A quarterly P&L plan put its date format ("Mon YYYY"), the statement column and the wide table in
recipe_extensions; the hand-in check ran the bare recipe, so a plan that reads the file was refused twice and the
step escalated.
"""

from types import SimpleNamespace

import pytest

from services.mcp.tools import submit as S


def _ctx(payload):
    return SimpleNamespace(task={"kind": "recipe", "file_id": "6f1d7c3e-0000-4000-8000-000000000001"},
                           payload=payload)


class _Conn:
    def execute(self, sql, params=()):
        return SimpleNamespace(fetchone=lambda: (100,))      # files.size_bytes: small enough for the hand-in run


def test_the_plan_is_run_with_its_extensions(monkeypatch):
    seen = {}

    def tie_out(conn, file_id, recipe):
        seen["recipe"] = recipe
        return {"passed": True, "checks": []}

    monkeypatch.setattr("services.orchestrator.reading.tie_out", tie_out)
    payload = {"recipe": {"columns": {"period_end": {"col": 3}}},
               "recipe_extensions": {"column_keys": {"period_end": {"format": "Mon YYYY"}},
                                     "wide": {"explode": True, "field": "label", "header_regex": "x"}}}
    assert S._recipe_tie_out(_Conn(), _ctx(payload)) == {}
    assert seen["recipe"]["columns"]["period_end"] == {"col": 3, "format": "Mon YYYY"}
    assert seen["recipe"]["wide"]["explode"] is True
    assert "format" not in payload["recipe"]["columns"]["period_end"]     # the submitted payload is not changed


def test_a_plan_without_extensions_is_run_as_it_is(monkeypatch):
    seen = {}
    monkeypatch.setattr("services.orchestrator.reading.tie_out",
                        lambda conn, file_id, recipe: seen.update(recipe=recipe) or {"passed": True, "checks": []})
    recipe = {"columns": {"date": {"col": 1}}}
    S._recipe_tie_out(_Conn(), _ctx({"recipe": recipe}))
    assert seen["recipe"] is recipe


def test_a_plan_that_still_does_not_tie_out_is_refused_with_what_failed(monkeypatch):
    monkeypatch.setattr("services.orchestrator.reading.tie_out", lambda conn, file_id, recipe: {
        "passed": False, "checks": [{"check_id": "A-10", "pass": False, "note": "Coverage"}]})
    with pytest.raises(Exception) as err:
        S._recipe_tie_out(_Conn(), _ctx({"recipe": {"columns": {}}, "recipe_extensions": {"wide": {}}}))
    assert "did not tie out" in str(err.value)


def test_reader_b_is_told_what_failed_not_only_the_checks_name(monkeypatch):
    # J-2026-844864: reader B saw only "Flags and controls" and repeated its mistake until its tries ran out
    import services.orchestrator.reading as R
    from pg.checks import layer_a
    monkeypatch.setattr(R, "source", lambda conn, file_id: {})
    monkeypatch.setattr(R, "reading_b", lambda src, recipe: ({}, {"status": "extracted", "records": [{}], "controls": {},
                                                                   "flags": []}))
    monkeypatch.setattr(layer_a, "run", lambda ext, inv: {"checks": [{
        "check_id": "A-11", "name": "Flags and controls", "passed": False,
        "evidence": {"problems": ["R-0001: statement None is not balance_sheet, income_statement or cash_flow"]}}]})
    monkeypatch.setattr(layer_a, "diagnose", lambda res, ext, inv: [])
    out = S._reader_b_check(None, "f", {})
    assert out["passed"] is False
    assert "statement None is not balance_sheet" in out["checks"][0]["note"]
