"""R-096 on the drawn dashboard page (ledger R-096; 04 §15 "R-096 checks"; AT-7.4; plan 2026-11-27 gap 3.4): the same
planted defects as the playbook half, read from the client-mode page the browser drew: rising debt called good, owner
transfers called profit, an operating net shown with loan repayments, the label "Op. Net", and a zero drawn where data
exists. Every failure is the dashboard's and goes back to 12b. The page markup is the dashboard's own figure markup
(apps/dashboard/src/fig.ts). Synthetic figures only.
"""

from __future__ import annotations

import pytest

from pg.render import pageshot as P
from pg.render.crosscheck import r096
from tests.render.test_crosscheck import R096_DEFS, _r096_model


def fig(ref: str, shown: str, tag: str = "V") -> str:
    """One printed figure as the dashboard draws it: the value, then the V/D/A badge (hidden word + screen-reader
    word)."""
    return (f'<button class="pgd-fig pgd-figbtn" type="button" data-figure="1" data-tag="{tag}" data-prov="p1" '
            f'data-ref="{ref}" aria-label="{shown}, Verified. Open"><span class="pgd-fig__v">{shown}</span>'
            f'<span class="tag tag--v" title="Verified"><span aria-hidden="true">{tag}</span>'
            f'<span class="sr-only"> Verified</span></span></button>')


def page(*paragraphs: str) -> str:
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    return (f'<main id="app"><header><h1>Harbor Supply</h1></header><section class="pgd-block">{body}</section>'
            '</main><script id="tivor-self-test" type="application/json">{"passed": true}</script>'
            '<script>var good = "a healthy profit";</script>')


CLEAN = page(f"Borrowing rose to {fig('net_borrowing_flow@FY2025', '$90,000')}, which adds to the debt.",
             f"Operating net was {fig('operating_net@FY2025', '$210,000')} before any loan payment.",
             f"Money paid to the owners: {fig('related_party_out@FY2025', '$120,000')}.")


def test_the_page_is_read_as_text_with_each_figure_put_back_as_its_placeholder():
    text, entries = r096.page_text(CLEAN)
    assert "Borrowing rose to {{m:net_borrowing_flow@FY2025}} , which adds to the debt." in text
    assert "$90,000" not in text and "Verified" not in text and "healthy" not in text      # badge and scripts left out
    assert [(e["raw"], e["text"]) for e in entries] == [
        ("{{m:net_borrowing_flow@FY2025}}", "$90,000"), ("{{m:operating_net@FY2025}}", "$210,000"),
        ("{{m:related_party_out@FY2025}}", "$120,000")]
    assert r096.page_problems(CLEAN, _r096_model(), R096_DEFS) == []


PLANTS = {
    "debt_good": f"Borrowing rose to {fig('net_borrowing_flow@FY2025', '$90,000')}, a healthy sign.",
    "debt_good ": (f"Debt went from {fig('debt_outstanding@FY2024', '$400,000')} to "
                   f"{fig('debt_outstanding@FY2025', '$520,000')}: an improvement."),
    "owner_profit": f"The owners took {fig('related_party_out@FY2025', '$120,000')} of profit.",
    "op_net_loans": f"Operating net after loans was {fig('financing_out@FY2025', '$60,000')} lower.",
    "op_net_label": "Op. Net for the year",
    "zero_with_data": f"Bills counted: {fig('invoice_count@FY2025', '0')}",
    "zero_with_data ": f"Sales this year: {fig('revenue_invoiced@FY2025', '$0')}",
}


@pytest.mark.parametrize("kind", sorted(PLANTS))
def test_each_planted_defect_on_the_page_is_caught(kind):
    fails = r096.page_problems(page(PLANTS[kind]), _r096_model(), R096_DEFS)
    assert any(f.startswith(kind.strip()) for f in fails), (kind, fails)


def test_a_sentence_split_across_blocks_is_read_per_block():
    """A figure in one card and praise in the next are two sentences, never one."""
    split = page(f"Borrowing: {fig('net_borrowing_flow@FY2025', '$90,000')}", "Your margins look healthy.")
    assert r096.page_problems(split, _r096_model(), R096_DEFS) == []


def test_an_empty_or_unread_page_never_passes():
    assert r096.page_problems("", _r096_model(), R096_DEFS) == ["the drawn page holds no text to read"]
    assert r096.page_problems("<script>x</script>", _r096_model(), R096_DEFS)


def _drawn(html: dict) -> P.Drawn:
    d = P.Drawn()
    for k in [(w, t) for w in P.WIDTHS for t in P.THEMES]:
        d.probe[k] = {"done": True, "errors": [], "failed": [], "scroll_width": k[0], "inner_width": k[0],
                      "charts": 1, "empty_charts": 0, "periods": []}
        d.self_test[k] = {"passed": True, "failures": []}
        if k in html:
            d.page_html[k] = html[k]
    return d


def test_step_13_runs_it_on_the_drawn_page_and_sends_a_failure_to_12b():
    from pg.render import crosscheck as X

    checks = {}

    class Rep:
        def add(self, cid, fails, note):
            checks[cid] = fails

        def wait(self, cid, why):
            checks.setdefault(cid, None)
    keys = [(w, t) for w in P.WIDTHS for t in P.THEMES]
    bad = page(PLANTS["owner_profit"])
    for html, want in (({k: CLEAN for k in keys}, []), ({k: bad for k in keys}, "owner_profit"), ({}, "not read")):
        checks.clear()
        X._drawn_r096(Rep(), _drawn(html), _r096_model(), R096_DEFS)
        got = checks["R-096 (dashboard drawing)"]
        if want == []:
            assert got == []
        else:
            assert got and all(f.startswith("dashboard: ") for f in got) and any(want in f for f in got), got


def test_the_probe_sends_the_drawn_page_and_the_frame_keeps_it_safely():
    assert "tivorPage:document.body?document.body.innerHTML:''" in P.PROBE
    assert "put('tivor-page',JSON.stringify(e.data.tivorPage).replace(/</g,String.fromCharCode(92)+'u003c'))" in P.FRAME
    dom = '<script type="application/json" id="tivor-page">"<p>a \\u003c/script> b</p>"</script>'
    assert P._node(dom, "tivor-page") == "<p>a </script> b</p>"
