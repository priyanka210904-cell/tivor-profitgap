"""Step 13: G6-6 on the drawn page (plan 2026-11-27 gap 3.3; 04 §15; 15 §18). Block 5b as the browser drew it (the page's
body, read back from the values frame/bottom.ts marks with `data-fc`) must show the very strings spec.json holds, in
order, none more and none less, and each must be printed in the playbook's section 2a (printed by the real renderer).
Every fault is planted. No browser here: the drawn body is written the way the page draws it (the real browser run is
in tests/orchestrator/test_rehearsal_10_to_13.py). Synthetic values only."""

from __future__ import annotations

import copy
import html as _html

from pg.render import document
from pg.render import pageshot
from pg.render.crosscheck import checks as C
from pg.render.placeholders import registry_copy
from tests.render import render_world as rw

COPY = registry_copy()
TITLES = document.section_titles(COPY)
NEXT = "\n\n## 3. Next\n\ntext\n"
ACTION = {"text": "Chase the two largest claims.", "who": "Finance lead", "by": "May 2026",
          "effect": "Possible → Unlikely", "strength": "moderate", "proof": []}
BLOCK = {"include": True, "chip": "Forecast", "sub": "From your records, Jan 2023 to Dec 2025.",
         "lastcheck": {"title": "How our last forecast did", "summary": "1 of 1 forecasts landed inside their range.",
                       "forecasts": [{"period": "Oct 2025", "line": "Oct 2025: Landed inside the range"}],
                       "impacts": [], "note": "Misses are shown with the same weight as hits."},
         "series": [{"forecast_id": "f", "label": "Money in", "range_summary": "$180,000 to $240,000 for Jan 2026",
                     "track_record": "Held in 7 of 8 tests", "method_line": "Repeats last year's pattern."}],
         "impacts": [{"impact_id": "i", "label": "Forecast", "severity_label": "Act soon",
                      "headline": "Money at the bank may fall below your floor.",
                      "why": "Two loan payments land in the same month.",
                      "facts": {"when": "Jun 2026", "how_likely": "Possible: in 3 of 10 tests on your past records",
                                "how_big": "Up to $40,000 below the floor"},
                      "proof": [{"kind": "metric", "display": "$212,400", "link": "m:cash_close@FY2025",
                                 "where": "Bank statements"}],
                      "assumptions": ["Sales stay at last year's level."], "actions": [ACTION], "all_done": None}],
         "cant_forecast": [{"label": "Stock on hand", "reason": "too_few_months",
                            "reason_text": "There are too few months of stock records.",
                            "fix": "What would let us forecast it: two more years of stock counts."}],
         "foot": "Forecast, not a promise."}


def section(block) -> str:
    """The playbook with section 2a as the renderer prints it for these items (whats_coming_view.section_2a)."""
    data = {"include": True, "intro": "This section looks ahead.", "lastcheck": block["lastcheck"],
            "forecasts": [{"what": s["label"], "range": s["range_summary"], "track_record": s["track_record"],
                           "method": s["method_line"]} for s in block["series"]],
            "impacts": [{**i, **i["facts"]} for i in block["impacts"]],
            "cant_forecast": block["cant_forecast"], "note": block["foot"]}
    return f"## {TITLES['s2']}\n\nWhat we found.\n\n" + document.section_2a_markdown(data, rw.job()) + NEXT


def page(block, state="ok"):
    return {"whats_coming": {"state": state, "block": block if state == "ok" else None}}


def e(s) -> str:
    return _html.escape(str(s))


def fc(key, v, tag="span", cls="") -> str:
    c = f' class="{cls}"' if cls else ""
    return f'<{tag}{c} data-fc="{key}">{e(v)}</{tag}>' if v else ""


def badge(tag):
    return f'<span class="tag"><span aria-hidden="true">{tag}</span><span class="sr-only"> Derived</span></span>'


def drawn_html(block) -> str:
    """Block 5b as frame/bottom.ts whatsComing() draws it, inside a page body."""
    if block is None:
        return '<header>Tivor</header><section data-block="radar"></section><br>'
    out = [f'<div class="pgd-fc"><span class="pgd-chipok" data-forecast="1">{e(block["chip"])}</span>'
           f'<p class="pgd-muted">{e(block["sub"])}</p>']
    last = block.get("lastcheck")
    if last:
        out.append(f'<div class="pgd-fc__last">{fc("lastcheck", last["title"], "h4", "pgd-h3")}'
                   f'<p>{fc("lastcheck.summary", last["summary"])}</p><ul class="pgd-fc__chips">'
                   + "".join(f'<li>{fc("lastcheck.result", x["line"])}</li>' for x in last["forecasts"])
                   + f'</ul><p class="pgd-muted">{fc("lastcheck.note", last["note"])}</p></div>')
    if block["series"]:
        out.append('<div class="pgd-fc__series">' + "".join(
            f'<div class="pgd-fc__h">{fc("series.label", s["label"], "h4", "pgd-h3")}'
            f'<p>{fc("series.range_summary", s["range_summary"])}</p>'
            f'<p class="pgd-fc__track">{fc("series.track_record", s["track_record"])}</p>'
            f'<p class="pgd-muted">{fc("series.method_line", s["method_line"])}</p></div>'
            for s in block["series"]) + "</div>")
    if block["impacts"]:
        lis = []
        for im in block["impacts"]:
            f = im["facts"]
            proof = "".join(f'<li><button class="pgd-fig pgd-figbtn" data-figure="place"><span class="pgd-fig__v">'
                            f'{e(p["display"])}</span>{badge("V")}</button><span class="pgd-proof__where"> '
                            f'{e(p["where"])}</span></li>' for p in im["proof"])
            acts = "".join(f'<li>{fc("action.text", a["text"])}<span> Who: {fc("action.who", a["who"])}</span>'
                           f'<span> By: {fc("action.by", a["by"])}</span><span> {fc("action.effect", a["effect"])}'
                           f'</span><span> Our recommendation: {fc("action.strength", a["strength"])}</span></li>'
                           for a in im["actions"])
            lis.append(f'<li class="pgd-fc__impact">{fc("impact.label", im["label"], "span", "pgd-chipok")}'
                       f'<p>{fc("impact.severity_label", im["severity_label"])}</p>'
                       f'{fc("impact.headline", im["headline"], "p", "pgd-h3")}'
                       f'<p><span class="pgd-k">When: </span>{fc("impact.when", f["when"])}</p>'
                       f'<p><span class="pgd-k">How likely: </span>{fc("impact.how_likely", f["how_likely"])}</p>'
                       f'<p><span class="pgd-k">How big: </span>{fc("impact.how_big", f["how_big"])}</p>'
                       f'<p><span class="pgd-k">Why: </span>{fc("impact.why", im["why"])}</p>'
                       + (f'<div class="pgd-proof" data-fc-list="impact.proof"><span class="pgd-k">Proof</span>'
                          f'<ol class="pgd-proof__list">{proof}</ol></div>' if proof else "")
                       + '<div><span class="pgd-k">Assumptions</span><ul class="pgd-assume">'
                       + "".join(f'<li>{fc("impact.assumption", a)}</li>' for a in im["assumptions"]) + "</ul></div>"
                       + (f'<div class="pgd-actions"><span class="pgd-k">Actions now</span><ol>{acts}</ol></div>'
                          if acts else "") + "</li>")
        out.append(f'<ol class="pgd-fc__impacts">{"".join(lis)}</ol>')
    if block["cant_forecast"]:
        out.append('<div class="pgd-fc__cant"><span class="pgd-k">Can\'t forecast from these files</span><ul>'
                   + "".join(f'<li>{fc("cant", c["label"])}: {fc("cant.reason", c["reason_text"])}'
                             f' {fc("cant.fix", c.get("fix"), "span", "pgd-muted")}</li>'
                             for c in block["cant_forecast"]) + "</ul></div>")
    out.append(f'<p class="pgd-muted">{fc("foot", block["foot"])}</p></div>')
    return f'<header>Tivor</header><section data-block="whats_coming">{"".join(out)}</section><br><img src="x.png">'


def check(md, spec_block, drawn_block, state="ok"):
    return C.g6_6_drawn(md, page(spec_block, state), pageshot.whats_coming_drawn(drawn_html(drawn_block)), TITLES)


def test_the_drawn_block_reads_back_as_the_values_a_person_sees() -> None:
    got = pageshot.whats_coming_drawn(drawn_html(BLOCK))
    assert got == C.block5b_strings(BLOCK)
    assert ("impact.proof", "$212,400") in got                          # the V/D/A badge and the place are left out
    assert ("impact.when", "Jun 2026") in got and got[-1] == ("foot", "Forecast, not a promise.")
    assert pageshot.whats_coming_drawn(drawn_html(None)) is None


def test_the_drawn_block_that_matches_spec_and_section_2a_passes() -> None:
    assert check(section(BLOCK), BLOCK, BLOCK) == []
    b = copy.deepcopy(BLOCK)
    b.update(lastcheck=None, cant_forecast=[], impacts=[])
    assert check(section(b), b, b) == []


def test_a_value_drawn_differently_from_spec_json_fails() -> None:
    drawn = copy.deepcopy(BLOCK)
    drawn["impacts"][0]["facts"]["how_big"] = "Up to $41,000 below the floor"
    fails = check(section(BLOCK), BLOCK, drawn)
    assert len(fails) == 2, fails
    assert "impact.how_big 'Up to $41,000 below the floor'" in fails[0] and "spec.json holds" in fails[0]
    assert "not printed in section 2a" in fails[1]


def test_a_value_the_page_leaves_out_or_adds_fails() -> None:
    missing = copy.deepcopy(BLOCK)
    missing["series"][0]["method_line"] = ""
    fails = check(section(BLOCK), BLOCK, missing)
    assert fails and "differs from spec.json (25 texts drawn, 26 held)" in fails[0], fails
    extra = copy.deepcopy(BLOCK)
    extra["cant_forecast"].append({"label": "Staff costs", "reason_text": "Planted."})
    fails = check(section(BLOCK), BLOCK, extra)
    assert any("28 texts drawn, 26 held" in f for f in fails), fails


def test_values_drawn_in_another_order_fail() -> None:
    two = copy.deepcopy(BLOCK)
    two["series"].append(dict(two["series"][0], forecast_id="g", label="Money out"))
    swapped = copy.deepcopy(two)
    swapped["series"].reverse()
    fails = check(section(two), two, swapped)
    assert fails and "the page shows series.label 'Money out' where spec.json holds series.label 'Money in'" in fails[0]


def test_a_spec_value_section_2a_does_not_print_fails() -> None:
    other = copy.deepcopy(BLOCK)
    other["impacts"][0]["why"] = "A planted reason the playbook does not print."
    fails = check(section(BLOCK), other, other)
    assert fails == [f for f in fails if "not printed in section 2a" in f] and len(fails) == 1, fails
    assert "impact.why 'A planted reason the playbook does not print.'" in fails[0]


def test_block_5b_drawn_while_off_or_not_drawn_while_on_fails() -> None:
    assert check(section(BLOCK), None, BLOCK, state="off") == \
        ["the page draws block 5b (26 forecast texts), but it is off"]
    assert check(section(BLOCK), BLOCK, None) == ["the page did not draw block 5b, but it holds forecasts"]
    assert check(section(BLOCK), None, None, state="off") == []


def test_a_reason_fix_or_summary_the_page_leaves_unmarked_or_section_2a_leaves_out_fails() -> None:
    got = pageshot.whats_coming_drawn(drawn_html(BLOCK))
    for item in [("lastcheck.summary", BLOCK["lastcheck"]["summary"]), ("lastcheck.result", "Oct 2025: Landed inside the range"),
                 ("cant.reason", "There are too few months of stock records."),
                 ("cant.fix", "What would let us forecast it: two more years of stock counts.")]:
        assert item in got
    printed = copy.deepcopy(BLOCK)
    printed["cant_forecast"][0].pop("reason_text")
    printed["lastcheck"].pop("summary")
    fails = check(section(printed), BLOCK, BLOCK)
    assert len(fails) == 1 and "2 text(s) drawn in block 5b are not printed in section 2a" in fails[0], fails
