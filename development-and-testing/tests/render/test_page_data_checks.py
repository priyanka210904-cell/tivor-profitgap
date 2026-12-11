"""Step 13's O10 and G6-6 parts that need no drawn page (D150; owner, 2026-11-25): they read 12b's stored files and the
playbook's printed section 2a. Every defect is planted. Synthetic texts."""

from __future__ import annotations

import copy

import pytest

from pg.render import document
from pg.render.crosscheck import checks as C
from pg.render.placeholders import registry_copy
from tests.render import render_world as rw

COPY = registry_copy()
TITLES = document.section_titles(COPY)
WORDS = list(COPY["preview_only"])
NEXT = "\n\n## 3. Next\n\ntext\n"
ACTION = {"text": "Chase the claims.", "who": "Owner", "by": "18 May 2026", "effect": "Possible → Unlikely",
          "strength": "moderate", "proof": []}
LAST = {"title": "How our last forecast did", "summary": "1 of 1 forecasts from your last review landed inside their range.",
        "forecasts": [{"period": "Oct 2025", "result_text": "Landed inside the range",
                       "line": "Oct 2025: Landed inside the range"}],
        "impacts": [{"period": "Dec 2025", "result_text": "It did not happen",
                     "line": "Dec 2025: It did not happen; 2 of 3 actions were marked done"}],
        "note": "Misses are shown with the same weight as hits."}
BLOCK = {"include": True, "lastcheck": LAST,
         "series": [{"forecast_id": "f", "label": "Money in | out", "range_summary": "$180,000 to $240,000",
                     "track_record": "held in most tests", "method_line": "repeat the past"}],
         "impacts": [{"impact_id": "i", "label": "Cash runs low", "severity_label": "Act soon",
                      "headline": "Money may fall below your floor.", "why": "Two payments land together.",
                      "facts": {"when": "around June", "how_likely": "Possible", "how_big": "up to $40,000"},
                      "proof": [{"text": "May balance"}], "assumptions": ["Sales stay level"],
                      "actions": [ACTION], "all_done": None}],
         "cant_forecast": [{"label": "Stock", "reason": "too_few_months",
                            "reason_text": "There are too few months of stock records.",
                            "fix": "What would let us forecast it: two more years of stock counts."}],
         "foot": "Forecast, not a promise."}


def section(block) -> str:
    """Section 2a as the renderer prints it for these items."""
    data = {"include": True, "intro": "This section looks ahead.", "lastcheck": block["lastcheck"],
            "forecasts": [{"what": s["label"], "range": s["range_summary"], "track_record": s["track_record"],
                           "method": s["method_line"]} for s in block["series"]],
            "impacts": [{**i, **i["facts"]} for i in block["impacts"]],
            "cant_forecast": block["cant_forecast"], "note": block["foot"]}
    return document.section_2a_markdown(data, rw.job()) + NEXT


def g66(md, block, state="ok"):
    return C.g6_6_data(md, {"page": {"whats_coming": {"state": state, "block": block}}}, COPY, TITLES)


@pytest.mark.parametrize("drop", [(), ("cant_forecast",), ("impacts",), ("series",), ("lastcheck",),
                                  ("impacts", "cant_forecast"), ("series", "impacts", "cant_forecast")])
def test_the_same_forecasts_pass(drop):
    b = copy.deepcopy(BLOCK)
    for k in drop:
        b[k] = None if k == "lastcheck" else []
    if not b["series"] and not b["impacts"]:      # the view drops the note when nothing is shown (as section 2a does)
        b["foot"] = None
    assert g66(section(b), b) == []


def test_two_effects_and_no_cant_list_pass():
    b = copy.deepcopy(BLOCK)
    b["cant_forecast"] = []
    b["impacts"].append(dict(b["impacts"][0], label="Loan due", actions=[], all_done={"text": "All done."}))
    assert g66(section(b), b) == []


PLANTS = {
    "range": lambda b: b["series"][0].update(range_summary="$180,000 to $260,000"),
    "track record": lambda b: b["series"][0].update(track_record="held in every test"),
    "method": lambda b: b["series"][0].update(method_line="trend"),
    "series more": lambda b: b["series"].append(dict(b["series"][0], label="Sales")),
    "series fewer": lambda b: b["series"].clear(),
    "effect size": lambda b: b["impacts"][0]["facts"].update(how_big="up to $90,000"),
    "effect date": lambda b: b["impacts"][0]["facts"].update(when="around July"),
    "likelihood": lambda b: b["impacts"][0]["facts"].update(how_likely="Likely"),
    "headline": lambda b: b["impacts"][0].update(headline="Money will fall below your floor."),
    "severity": lambda b: b["impacts"][0].update(severity_label="Act now"),
    "effect name": lambda b: b["impacts"][0].update(label="Cash runs out"),
    "effects fewer": lambda b: b["impacts"].clear(),
    "proof": lambda b: b["impacts"][0].update(proof=[{"text": "June balance"}]),
    "assumption": lambda b: b["impacts"][0]["assumptions"].append("Costs fall"),
    "action effect": lambda b: b["impacts"][0]["actions"][0].update(effect="Possible → Likely"),
    "action fewer": lambda b: b["impacts"][0].update(actions=[]),
    "last check": lambda b: b["lastcheck"].update(summary="0 of 1 forecasts landed inside their range."),
    "last check result": lambda b: b["lastcheck"]["forecasts"][0].update(line="Oct 2025: Came in below the range"),
    "last check fewer": lambda b: b["lastcheck"].update(impacts=[]),
    "last check note": lambda b: b["lastcheck"].update(note=None),
    "last check gone": lambda b: b.update(lastcheck=None),
    "cant forecast": lambda b: b.update(cant_forecast=[]),
    "cant reason": lambda b: b["cant_forecast"][0].update(reason_text="Planted reason."),
    "cant fix gone": lambda b: b["cant_forecast"][0].update(fix=None),
    "note": lambda b: b.update(foot="Another note."),
    "note gone": lambda b: b.update(foot=None),
}


@pytest.mark.parametrize("name", sorted(PLANTS))
def test_a_planted_difference_fails_and_goes_to_12b(name):
    b = copy.deepcopy(BLOCK)
    PLANTS[name](b)
    fails = g66(section(BLOCK), b)
    assert fails and all(f.startswith(C.DASHBOARD) for f in fails)


def test_section_2a_prints_each_reason_fix_and_the_last_check_in_full():
    """15 §9 parts 2 and 5 (§8.6, §8.7): the reason and the fix of a series with no forecast, and the last check's
    summary, result lines and note, word for word from the served items; the title is the heading, not a line."""
    md = section(BLOCK)
    assert "- Stock: There are too few months of stock records. What would let us forecast it: two more years of " \
           "stock counts." in md
    part = md.split(f"### {COPY['section_2a_lastcheck_heading']}", 1)[1].split("\n### ", 1)[0]
    lines = [ln for ln in part.splitlines() if ln.strip()]
    assert lines == [LAST["summary"], "- Oct 2025: Landed inside the range",
                     "- Dec 2025: It did not happen; 2 of 3 actions were marked done", LAST["note"]]


def test_section_2a_that_drops_a_reason_or_the_summary_fails():
    """The fault the owner found (2026-11-28): section 2a printed only the series name and the last check's title."""
    for drop in (lambda d: d["cant_forecast"][0].pop("reason_text"), lambda d: d["lastcheck"].pop("summary")):
        printed = copy.deepcopy(BLOCK)
        drop(printed)
        assert g66(section(printed), BLOCK)


def test_both_off_passes_and_one_side_only_fails():
    none = document.section_2a_markdown(None, rw.job()) + NEXT
    assert g66(none, None, "off") == []
    assert g66(section(BLOCK), None, "off")
    assert g66(none, BLOCK)
    assert g66(none, None, "ok") and g66(none, None, "?")
    assert C.g6_6_data(none, {"page": {}}, COPY, TITLES)
    assert g66(NEXT, None, "off") == ["the playbook has no section 2a"]


def test_o10_the_approved_words():
    assert WORDS == ["DESIGN PREVIEW", "SAMPLE DATA", "made up", "sample client"]        # owner, 2026-11-25


@pytest.mark.parametrize("word", WORDS)
@pytest.mark.parametrize("name", ["page", "data", "provenance"])
def test_o10_a_preview_text_anywhere_fails(name, word):
    dash = {"page": {"a": "fine"}, "data": {"metrics": [{"display": "$1"}]}, "provenance": {"entries": {}}}
    assert C.o10_data(dash, WORDS) == []
    planted = dict(dash, **{name: {"rows": [{"t": "note: " + word.replace(" ", "\n ") + "."}]}})
    fails = C.o10_data(planted, WORDS)
    assert len(fails) == 1 and fails[0].startswith(C.DASHBOARD) and word in fails[0]


def test_o10_lets_made_up_of_through_and_refuses_made_up_figures():
    allowed = list(COPY["preview_only_exceptions"])
    assert allowed == ["made up of", "made up nearly all", "made up almost all", "made up most", "made up all",
                       "made up the bulk"]                                       # D168 (2026-12-05)
    assert C.o10_data({"page": {"t": "The total is made up of\n two parts."}}, WORDS, allowed) == []
    assert C.o10_data({"page": {"t": "Settlements made up nearly all of money in."}}, WORDS, allowed) == []
    for text in ("made up figures", "It is made up of made up figures", "made up official figures", "made up. Of"):
        assert len(C.o10_data({"page": {"t": text}}, WORDS, allowed)) == 1, text


def test_o10_with_no_word_list_never_passes():
    assert C.o10_data({"page": {}}, [])
