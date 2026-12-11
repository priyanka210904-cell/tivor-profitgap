"""K-1 pattern 11, "No cross-metric checks" (ledger K-1; R-041, R-037; 06 §9.3 and X-08; 08 Phase 5
"development-and-testing/tests/gates/k1_patterns/"): the SDAE mistake was interest falling while "debt" rose by about ₹2 Cr a year, with no
check comparing them. Its blocking test is 06 X-08 (04 §10.5 X-06): interest ÷ rate ≈ the loan balance, flagged when
the implied balance differs from the stated debt by more than the cross-metric tolerance (20%, `cross_metric_tolerance`,
default, owner can change; CLAUDE.md §9.2 item 52: a question, never a block). Step 8's part (S8-3, 2026-10-27).

The US synthetic sample through step 7, then step 8 with ONE planted debt figure in what both engines computed
(development-and-testing/tests/steps78/test_xtests_planted.py). The implied balances and the tolerance are read from the unplanted run and
the settings; the planted values are worked out here at the edges of the band.
"""

from decimal import Decimal

from pg.core.decimal_ctx import D
from pg.core.registry import settings
from test_xtests_planted import CENT, _debt, _implied, _run, after7, baseline  # noqa: F401  (fixtures)

TOL = D(settings()["cross_metric_tolerance"])


def _band(baseline) -> tuple[Decimal, Decimal]:
    implied = _implied(baseline[("X-06", "FY2023")])
    return min(implied) * (1 - TOL), max(implied) * (1 + TOL)


def test_X08_without_a_lender_statement_the_check_asks_and_shows_what_the_interest_implies(baseline) -> None:
    x = baseline[("X-06", "FY2023")]
    assert (x["type"], x["result"]) == ("question", "question")         # never a silent pass
    assert x["detail"]["debt_outstanding"] is None and _implied(x)       # the implied balance is shown


def test_X08_debt_at_the_edges_of_the_20_percent_band_passes(after7, tmp_path, monkeypatch, baseline) -> None:
    lo, hi = _band(baseline)
    for n, value in enumerate((lo.quantize(CENT, rounding="ROUND_CEILING"), hi.quantize(CENT, rounding="ROUND_FLOOR"))):
        _, x = _run(after7, tmp_path / str(n), monkeypatch, lambda p, v=value: _debt(p, v))
        assert x[("X-06", "FY2023")]["result"] == "pass", value


def test_X08_debt_one_cent_outside_the_band_is_flagged_and_never_blocks(after7, tmp_path, monkeypatch, baseline) -> None:
    lo, hi = _band(baseline)
    for n, value in enumerate((lo.quantize(CENT, rounding="ROUND_CEILING") - CENT,
                               hi.quantize(CENT, rounding="ROUND_FLOOR") + CENT)):
        r, x = _run(after7, tmp_path / str(n), monkeypatch, lambda p, v=value: _debt(p, v))
        assert x[("X-06", "FY2023")]["result"] == "question", value
        assert x[("X-06", "FY2023")]["type"] == "question"
        assert "blocking X-test failed: X-06@FY2023" not in r["problems"]   # a question, never a block (item 52)
