"""06 W-17 (D-35; 09 §5 block 8; 04 §8, R-103): a conflict between an owner fact and the data is shown, not hidden.

The locked model lists its caveats (pg.efm.build), among them the owner's own P/L formula differing from the standard
margin before interest. The dashboard's Data notes block (block 8) prints every caveat the model holds (09 §5: its
sources are the model's caveats, the forecasts' and the projections' assumptions), each once, before the fixed "not an
audit" line. The note names the period in words and carries no figure (figures come only with their placeholders).
Made-up data only (CLAUDE.md S6).
"""

from __future__ import annotations

import re

from pg.prescribe import dashboard_spec as DS
from pg.prescribe import dashspec
from tests.mcp.test_output_tools import SPEC, _ctx
from tests.prescribe.test_dashspec import _inputs

DIFFERS = {"kind": "owner_formula_differs", "period": "FY2025", "owner_formula_result": "48300.000000",
           "operating_margin": "61200.000000",
           "text": "The owner's own P/L differs from the standard margin before interest for this period; both are "
                   "shown."}
LOAN = {"kind": "loan_ledger_link", "fact_id": "F-0001", "text": "A loan ledger link was not used: no lender."}


def _built(caveats: list[dict]) -> dict:
    ctx = _ctx()
    f = ctx.figs
    ctx.figs = DS.Figures(f.by_ref, f.periods, f.tables, f.efm_version, f.rows, caveats=tuple(caveats))
    return dashspec.build(SPEC, ctx, _inputs(), version=1)


def test_the_figures_keep_the_models_caveats() -> None:
    figs = DS.Figures.from_doc({"periods": ["FY2025"], "metrics": [], "tables": {}, "caveats": [DIFFERS, LOAN]}, 1)
    assert figs.caveats == (DIFFERS, LOAN)
    assert DS.Figures.from_doc({"periods": ["FY2025"]}, 1).caveats == ()


def test_w17_the_owners_formula_differing_from_the_data_is_in_the_data_notes() -> None:
    notes = _built([DIFFERS])["notes"]
    line = next(n for n in notes if "owner's own" in n)
    assert line.startswith("FY 2025: ")
    assert "different" in line and "standard margin before interest" in line
    assert not re.search(r"\d", line.removeprefix("FY 2025: "))              # no figure in a note (N2, R-096)
    assert notes[-1] == dashspec.NOT_AN_AUDIT                                 # the fixed line stays last


def test_every_other_caveat_prints_its_code_written_text_once() -> None:
    notes = _built([LOAN, LOAN, DIFFERS])["notes"]
    assert notes.count(LOAN["text"]) == 1
    assert notes.index(LOAN["text"]) < notes.index(dashspec.NOT_AN_AUDIT)


def test_no_caveat_no_extra_note() -> None:
    assert _built([])["notes"] == dashspec.build(SPEC, _ctx(), _inputs(), version=1)["notes"]
