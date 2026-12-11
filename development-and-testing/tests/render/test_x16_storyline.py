"""Step 13 X-16 (storyline): every net loan repayment step 8 tied is explained in the playbook (04 §10.5)."""
from pg.render.crosscheck.checks import x16_storyline

MODEL = {"xtests": [{"id": "X-16", "period": "FY25", "result": "pass", "detail": {"finding": True}},
                    {"id": "X-16", "period": "FY24", "result": "pass", "detail": {"finding": False}}]}


def test_cited_in_playbook_or_render_map_passes() -> None:
    assert x16_storyline("paid by {{t:sources_uses@FY25}}", MODEL) == []
    assert x16_storyline("", MODEL, {"s": "{{t:sources_uses@FY25}}"}) == []


def test_uncited_repayment_is_flagged() -> None:
    out = x16_storyline("no table here", MODEL)
    assert len(out) == 1 and out[0].startswith("FY25:")
