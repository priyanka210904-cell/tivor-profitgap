"""Step 13: dashboard block 6 against the playbook's radar part (plan 2026-11-27 gap 3.6; 11 §3.11). Section 2's radar
part is printed by the real renderer (content.radar_part); block 6 is compared twice: as spec.json holds it (what the
page draws) and as the browser drew it (the page's body, read back from the drawn page). A planted radar item missing
from the drawn block, an item drawn out of order or with another figure, and a block drawn with the radar off all
fail. Synthetic values only."""

from __future__ import annotations

import copy as _copy

from pg.render import content, document
from pg.render import crosscheck as X
from pg.render import pageshot
from pg.render.crosscheck import checks as C
from pg.render.placeholders import registry_copy

COPY = registry_copy()
TITLES = document.section_titles(COPY)

ITEMS = [
    {"candidate_id": "c1", "order": "1", "status": "shown", "severity_label": "Worth a look",
     "headline": "Customers are paying later than last year", "figure": {"display": "$412.5K", "tag": "D"},
     "why": "Cash is tied up for longer.", "proof": [{"display": "$1,204,000", "where": "receivables report"}],
     "next": "Call the three slowest payers this week.", "who": "Finance lead"},
    {"candidate_id": "c2", "order": "2", "status": "shown", "severity_label": "Worth a look",
     "headline": "One supplier takes a growing share of spending", "figure": {"display": "38%", "tag": "D"},
     "why": "A price rise there hits every month.", "proof": [{"display": "$2,310,000", "where": "ledger"}],
     "next": "Ask a second supplier for a quote."}]


def handoff(items=ITEMS, include=True, reason=None):
    return {"include": include, "reason": reason, "items": _copy.deepcopy(items)}


def playbook(block6) -> str:
    part, problems = content.radar_part(block6, COPY)
    assert problems == []
    body = f"\n\nWhat we found.\n\n{part}" if part else "\n\nWhat we found."
    return f"## {TITLES['s2']}{body}\n\n## {TITLES['s3']}\n\ntext\n"


def page(items=ITEMS, state="ok", reason=None):
    """spec.json's block 6, as dashspec.build makes it from the hand-off."""
    keep = ("candidate_id", "headline", "figure", "why", "proof", "next", "who")
    return {"radar": {"state": state, "reason": reason, "max_items": "3",
                      "items": [{k: i.get(k) for k in keep} for i in items]}}


def badge(tag):
    return f'<span class="tag"><span aria-hidden="true">{tag}</span><span class="sr-only"> Derived</span></span>'


def fig(f):
    return (f'<button class="pgd-fig pgd-figbtn" data-figure="1" data-prov="p"><span class="pgd-fig__v">'
            f'{f["display"]}</span>{badge(f["tag"])}</button>')


def drawn_html(items=ITEMS) -> str:
    """Block 6 as frame/bottom.ts radar() draws it, inside a page body."""
    lis = "".join(
        f'<li class="pgd-radar__i"><span class="pgd-k">{i["severity_label"]}</span>'
        f'<p class="pgd-radar__h">{i["headline"]}</p><p class="pgd-radar__fig">{fig(i["figure"])}</p>'
        f'<div class="pgd-radar__why"><span class="pgd-k">Why</span><p>{i["why"]}</p></div>'
        f'<div class="pgd-proof"><span class="pgd-k">Proof</span><ol class="pgd-proof__list">'
        + "".join(f'<li><span class="pgd-fig">{p["display"]}</span><span class="pgd-proof__where"> {p["where"]}</span>'
                  f'</li>' for p in i["proof"])
        + f'</ol></div><div class="pgd-radar__next"><span class="pgd-k">Next</span><p>{i["next"]}</p>'
        + (f'<p class="pgd-muted">Who: {i["who"]}</p>' if i.get("who") else "") + "</div></li>"
        for i in items)
    radar = f'<ol class="pgd-radar">{lis}</ol>' if items else ""
    return f'<header>Tivor</header><section data-block="radar">{radar}</section><br><img src="x.png">'


def test_the_drawn_block_reads_back_as_the_items_a_person_sees() -> None:
    got = pageshot.radar_drawn(drawn_html())
    assert [i["headline"] for i in got] == [i["headline"] for i in ITEMS]
    assert [i["figure"]["display"] for i in got] == ["$412.5K", "38%"]           # the V/D/A badge is left out
    assert got[0]["proof"] == [{"display": "$1,204,000"}] and got[0]["next"] == ITEMS[0]["next"]
    assert pageshot.radar_drawn(drawn_html([])) is None


def test_block6_as_stored_and_as_drawn_equal_the_playbook() -> None:
    md = playbook(handoff())
    assert C.radar_data(md, {"page": page()}, COPY, TITLES) == []
    assert C.radar_drawn(md, page(), pageshot.radar_drawn(drawn_html()), COPY, TITLES) == []


def test_a_radar_item_missing_from_the_drawn_block_fails() -> None:
    md = playbook(handoff())
    fails = C.radar_drawn(md, page(), pageshot.radar_drawn(drawn_html(ITEMS[:1])), COPY, TITLES)
    assert any("not in section 2" in f or "radar items, block 6 shows" in f for f in fails), fails


def test_a_radar_item_missing_from_the_stored_block_fails() -> None:
    fails = C.radar_data(playbook(handoff()), {"page": page(ITEMS[1:])}, COPY, TITLES)
    assert fails


def test_items_drawn_out_of_order_or_with_another_figure_fail() -> None:
    md = playbook(handoff())
    assert C.radar_drawn(md, page(), pageshot.radar_drawn(drawn_html(ITEMS[::-1])), COPY, TITLES)
    other = _copy.deepcopy(ITEMS)
    other[1]["figure"]["display"] = "83%"
    assert any("\"83%\" is not in its section-2 entry" in f for f in
               C.radar_drawn(md, page(), pageshot.radar_drawn(drawn_html(other)), COPY, TITLES))


def test_a_block_with_items_the_page_did_not_draw_fails() -> None:
    fails = C.radar_drawn(playbook(handoff()), page(), None, COPY, TITLES)
    assert fails == ["the page did not draw block 6, but it holds radar items"]


def test_with_the_radar_off_nothing_is_drawn_and_nothing_printed() -> None:
    off = page([], state="off", reason="radar_off")
    md = playbook(handoff([], include=False, reason="radar_off"))
    assert C.radar_data(md, {"page": off}, COPY, TITLES) == []
    assert C.radar_drawn(md, off, None, COPY, TITLES) == []
    assert C.radar_drawn(md, off, pageshot.radar_drawn(drawn_html()), COPY, TITLES) == [
        "the page draws 2 radar item(s), but block 6 holds none"]
    assert C.radar_data(playbook(handoff()), {"page": off}, COPY, TITLES)  # the playbook prints a part block 6 lacks


def test_an_empty_radar_prints_the_empty_line_and_draws_no_items() -> None:
    empty = page([], state="empty")
    md = playbook(handoff([], include=False, reason="no_items"))
    assert C.radar_data(md, {"page": empty}, COPY, TITLES) == []
    assert C.radar_drawn(md, empty, None, COPY, TITLES) == []


class _Rep:
    def __init__(self):
        self.added = {}

    def add(self, cid, fails, note):
        self.added[cid] = fails


def test_step_13_reads_every_drawn_page_and_goes_back_to_12b() -> None:
    md = playbook(handoff())
    d = pageshot.Drawn()
    d.page_html[(1440, "light")] = d.page_html[(1440, "dark")] = drawn_html()
    d.page_html[(390, "light")] = drawn_html(ITEMS[:1])
    rep = _Rep()
    X._drawn_block6(rep, d, page(), md, COPY, TITLES)
    fails = rep.added["Block 6 (dashboard drawing)"]
    assert fails and all(f.startswith(C.DASHBOARD + "390 wide, light: ") for f in fails), fails
    rep = _Rep()
    X._drawn_block6(rep, pageshot.Drawn(), page(), md, COPY, TITLES)
    assert rep.added["Block 6 (dashboard drawing)"] == [
        C.DASHBOARD + "the drawn page's text was not read, so block 6 cannot be compared with the playbook"]
