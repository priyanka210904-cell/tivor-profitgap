"""Step 13's G6-5 on the page's stored files (04 §15; plan 2026-11-27 gap 3.2): for every solution shown, section 12's
static three-scenario table equals block 7's projection in spec.json at Cautious, Expected and Ambitious, compared as
display strings, and the two show the same solutions. Section 12 is printed by the real renderer; block 7 is the
client view of the same made-up projection. Every defect is planted in spec.json and must go back to 12b. Synthetic.
"""

from __future__ import annotations

import copy

import pytest

from pg.prescribe.handoff import client_safe
from pg.render import RenderContext, document, fill_section
from pg.render.crosscheck import checks as C
from pg.render.placeholders import registry_copy
from tests.render import render_world as rw

COPY = registry_copy()
TITLES = document.section_titles(COPY)
TAB = "Customers pay late"
NEXT = "\n\n## Sources\n\ntext\n"


def table() -> str:
    out = fill_section("{{t:projection_sol_cash@FY2025}}", RenderContext(rw.job(), "s12_sol_cash", "client"),
                       wrap="code")
    assert out.problems == []
    return out.text


def section12(*parts: tuple[str, str]) -> str:
    body = "".join(f"\n\n### {tab}\n\nWhy it keeps happening.\n\n{md}" for tab, md in parts)
    return f"## {TITLES['s12']}\n\nIntro.{body}{NEXT}"


def tab(label: str = TAB, results: dict | None = None) -> dict:
    view = {"tab": label, "projection": client_safe(results or rw.projection_results())}
    return {"solution_id": "11111111-2222-3333-4444-555555555555", "label": label, "build": {"status": "confirmed"},
            "view": view}


def g65(md: str, tabs: list[dict] | None, state: str = "tabs") -> list[str]:
    return C.g6_5_data(md, {"page": {"fixes": {"state": state, "tabs": tabs or []}}}, COPY, TITLES)


def test_the_same_projection_passes():
    assert "47 days → 38 days" in table()
    assert g65(section12((TAB, table())), [tab()]) == []


def test_no_solution_on_either_side_passes():
    assert g65(f"## {TITLES['s12']}\n\n{COPY['s12_none']}{NEXT}", None, "none") == []
    assert g65("## 1. Something\n\ntext\n", None, "none") == []


def _set(sc: str, oid: str, **kw):
    def plant(results: dict) -> None:
        next(o for o in results[sc]["outputs"] if o["id"] == oid).update(kw)
    return plant


PLANTS = {
    "a profit figure": _set("expected", "gain", display="$27,950"),
    "the cautious hours": _set("cautious", "hours", display="44 hours"),
    "the ambitious after": _set("ambitious", "problem", display="34 days"),
    "the before": _set("expected", "problem", before_display="48 days"),
    "the people": _set("expected", "people", display="0.4 full-time people"),
    "a figure not worked out": _set("cautious", "revenue", state="cannot_compute", display=None),
    "a row more": lambda r: [r[s]["outputs"].append({"id": "cash_once", "state": "ok", "display": "$5,000",
                                                      "tag": "A"}) for s in r],
    "a row fewer": lambda r: [r[s].update(outputs=[o for o in r[s]["outputs"] if o["id"] != "revenue"]) for s in r],
}


@pytest.mark.parametrize("name", sorted(PLANTS))
def test_a_planted_difference_in_block_7_fails_and_goes_to_12b(name):
    results = rw.projection_results()
    PLANTS[name](results)
    fails = g65(section12((TAB, table())), [tab(results=results)])
    assert fails and all(f.startswith(C.DASHBOARD) for f in fails), fails


def test_a_changed_printed_cell_fails_too():
    printed = table().replace("$27,900", "$27,950")
    assert printed != table()
    fails = g65(section12((TAB, printed)), [tab()])
    assert len(fails) == 1 and "Expected" in fails[0] and "$27,950" in fails[0]


def test_the_two_must_show_the_same_solutions():
    md = section12((TAB, table()))
    assert any("section 12 does not" in f for f in g65(md, [tab(), tab("Stock sits too long")]))
    assert any("block 7 does not" in f for f in g65(section12((TAB, table()), ("Stock sits too long", table())),
                                                     [tab()]))
    assert g65(md, None, "none")                                # section 12 shows one, block 7 none
    assert g65(f"## {TITLES['s12']}\n\n{COPY['s12_none']}{NEXT}", [tab()])        # and the other way
    assert g65("## 1. Something\n\ntext\n", [tab()])                                # no section 12 at all


def test_two_tables_for_one_solution_or_none_fail():
    assert g65(section12((TAB, table() + "\n\n" + table())), [tab()])
    assert g65(section12((TAB, "No table here.")), [tab()])


def test_a_missing_or_strange_block_7_never_passes_by_comparing_nothing():
    md = section12((TAB, table()))
    assert C.g6_5_data(md, {"page": {}}, COPY, TITLES) == [C.DASHBOARD + "spec.json holds no block 7"]
    assert g65(md, [tab()], "?")


def test_one_solution_without_tab_words_is_matched_whole_and_two_are_refused():
    md = f"## {TITLES['s12']}\n\nIntro.\n\n{table()}{NEXT}"
    assert g65(md, [tab("")]) == []
    assert g65(md, [tab(""), tab("")])


def test_payback_never_reaches_the_comparison():
    assert "14.7" not in table()
    view = tab()["view"]
    assert all(o["id"] != "payback" for sc in C.SCENARIOS for o in view["projection"][sc]["outputs"])


def test_the_sign_off_side_checks_say_the_same():
    """pg.final_checks (read by the sign-off list) runs the same G6-5 / G6-6 comparison on the stored spec."""
    from types import SimpleNamespace as NS

    from pg.final_checks import checks as F
    from pg.final_checks.core import NOT_RUN, Dashboard

    md = document.section_2a_markdown(None, rw.job()) + "\n\n" + section12((TAB, table()))
    rm = F.RenderMap(filled_md=md, parts={"s12_sol_cash": "x"})

    def bundle(tabs, spec=True):
        page = {"fixes": {"state": "tabs", "tabs": tabs}, "whats_coming": {"state": "off", "block": None}}
        return NS(filled_md=md, section_2a=None, dashboard_missing="no dashboard",
                  dashboard=Dashboard(data={}, spec=page) if spec else None)
    assert [r["pass"] for r in F.g65(bundle([tab()]), rm)] == [True]
    planted = rw.projection_results()
    PLANTS["a profit figure"](planted)
    bad = F.g65(bundle([tab(results=planted)]), rm)
    assert bad and all(r["pass"] is False and r.get("send_to") == "12b" for r in bad)
    missing = F.g65(bundle([tab()], spec=False), rm)
    assert len(missing) == 1 and missing[0]["pass"] is None and missing[0]["status"] == NOT_RUN
    assert [r["pass"] for r in F.g66(bundle([tab()]), rm)] == [True]       # section 2a and block 5b both off
    on = bundle([tab()])
    on.dashboard.spec["whats_coming"] = {"state": "ok", "block": {"include": True, "series": [], "impacts": [],
                                                                  "cant_forecast": [], "foot": "Forecast note."}}
    assert [r["pass"] for r in F.g66(on, rm)] == [False]                    # block 5b on, section 2a off

