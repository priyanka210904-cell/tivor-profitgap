"""RC-6 / RC-7 read a finding's tag in the word form the analysis contracts use (analyst_tree.v2 and
analyst_respond.v2: VERIFIED | DERIVED | ASSUMPTION) as well as the letter. J-2026-F221E9 step 11, 2026-11-20: a
finding correctly tagged ASSUMPTION was refused by RC-6 on every try ('tagged ASSUMPTION but cites assumption
figures'), and RC-7 could never see an assumption headline."""

import pytest

from pg.attack import code_checks

FID = "m:possible_duplicate_payments_amount@FY23-24"


class _Model:
    periods = {"FY23-24": {}}

    def resolve(self, fid):
        return "metric", {"value": "1", "tag": "A"}

    def get(self, mid, pid):
        return {"value": "1", "tag": "A"}

    def value(self, mid, pid):
        return 1


def _check(tag, headline=False):
    finding = {"finding_id": "FD-dup", "tag": tag, "cites": [FID], "claim_template_with_placeholders": ""}
    probs = code_checks.check_claim(None, _Model(), {FID[2:]: "1"}, finding, headline=headline)
    return {p["check"] for p in probs}


@pytest.mark.parametrize("tag", ["ASSUMPTION", "A"])
def test_an_assumption_finding_citing_assumption_figures_passes_rc6_in_either_form(tag):
    assert "RC-6" not in _check(tag)


@pytest.mark.parametrize("tag", ["VERIFIED", "DERIVED", "V", "D"])
def test_a_finding_shown_as_fact_while_citing_assumption_figures_is_refused(tag):
    assert "RC-6" in _check(tag)


@pytest.mark.parametrize("tag", ["ASSUMPTION", "A"])
def test_an_assumption_headline_is_caught_in_either_form(tag):
    assert "RC-7" in _check(tag, headline=True)
