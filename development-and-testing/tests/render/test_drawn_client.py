"""Step 13's O3 and O10 on the dashboard as drawn (04 §15 O3 "DOM check of the rendered dashboard", O10 "the rendered
client dashboard"; 09 §7.9). The drawn body is written the way apps/dashboard/src/fig.ts draws a figure and the way
the design engine (development-and-testing/design/dashboards/assets/engine.js) draws its edit and layout controls.
Independent truth: data.json's figures and provenance.json's entries, and the preview_only list of registry/copy.yaml.
Every fault is planted. No browser here (the real browser run is tests/orchestrator/test_rehearsal_10_to_13.py).
Synthetic values only."""

from __future__ import annotations

import pytest

from pg.render.crosscheck import drawn_client as D
from pg.render.placeholders import registry_copy

COPY = registry_copy()
WORDS, ORDINARY = list(COPY["preview_only"]), list(COPY["preview_only_exceptions"])
FIGURES = {"revenue_invoiced@FY2025": {"display": "$1,843,300", "tag": "V", "prov": "p1"},
           "gross_margin@FY2025": {"display": "41%", "tag": "D", "prov": "p2"}}
PROV = {"entries": {"p1": {}, "p2": {}, "f9": {}}}


def fig(text, tag="V", prov="p1", ref="revenue_invoiced@FY2025", badge=None) -> str:
    b = badge if badge is not None else tag
    badge_html = (f'<span class="tag tag--{b.lower()}" title="x"><span aria-hidden="true">{b}</span>'
                  f'<span class="sr-only"> Verified</span></span>') if b else ""
    return (f'<button class="pgd-fig pgd-figbtn" type="button" data-figure="1" data-tag="{tag}" data-prov="{prov}"'
            f' data-ref="{ref}" aria-label="{text}, Verified. Open figure"><span class="pgd-fig__v">{text}</span>'
            f'{badge_html}</button>')


PLACE = ('<button class="pgd-fig pgd-figbtn" type="button" data-figure="place" data-prov="f9" aria-label="45,049.00">'
         '<span class="pgd-fig__v">45,049.00</span></button>')
NM = '<span class="pgd-fig pgd-fig--nm" data-figure="not_measurable" data-ref="x@FY2025">—<span> not measurable</span></span>'


def page(*parts) -> str:
    return ('<header>Tivor</header><section data-block="key_numbers"><p>Sales were '
            + fig("$1,843,300") + ' and the margin ' + fig("41%", "D", "p2", "gross_margin@FY2025")
            + '.</p><ul class="pgd-proof__list"><li>' + PLACE + ' Bank statement</li></ul>' + NM + "".join(parts)
            + '</section><footer>Data fingerprint ab12</footer>')


def test_a_page_drawn_as_designed_passes_both() -> None:
    assert D.o3_problems(page(), FIGURES, PROV) == []
    assert D.o10_problems(page(), WORDS, ORDINARY) == []
    assert D.o10_problems(page("<p>Costs made up of rent and wages.</p>"), WORDS, ORDINARY) == []  # an ordinary phrase


O3_PLANTS = {
    "no tag": (fig("$9", ref="other@FY2025", tag="", badge=""), "drawn without a V, D or A tag"),
    "badge differs": (fig("$9", ref="other@FY2025", tag="V", badge="A"), "tagged V but its badge shows A"),
    "no badge": (fig("$9", ref="other@FY2025", tag="V", badge=""), "tagged V but its badge shows nothing"),
    "no link": (fig("$9", ref="other@FY2025", prov=""), "drawn without a link to where it came from"),
    "unknown link": (fig("$9", ref="other@FY2025", prov="p404"), "which provenance.json does not hold"),
    "tag not data.json's": (fig("$1,843,300", tag="A", badge="A"), "drawn tagged A, data.json tags it V"),
    "link not data.json's": (fig("$1,843,300", prov="p2"), "data.json gives 'p1'"),
    "place with no link": (PLACE.replace('data-prov="f9"', 'data-prov=""'), "drawn without a link"),
    "loose figure": ('<span class="pgd-fig">$12,000</span>', "printed as a figure with no tag and no link"),
}


@pytest.mark.parametrize("name", sorted(O3_PLANTS))
def test_o3_a_planted_figure_fault_fails(name) -> None:
    html, want = O3_PLANTS[name]
    fails = D.o3_problems(page(html), FIGURES, PROV)
    assert len(fails) == 1 and want in fails[0], fails


def test_o3_a_page_with_no_figure_or_no_provenance_fails() -> None:
    assert D.o3_problems("<header>Tivor</header><p>Nothing here.</p>", FIGURES, PROV) == \
        ["no figure was found on the drawn page, so O3 cannot be checked on it"]
    assert len(D.o3_problems(page(), FIGURES, {})) == 3          # each drawn link points nowhere


O10_PLANTS = {
    "banner text": '<div class="pgd-banner">DESIGN PREVIEW</div>',
    "sample notice": "<p>SAMPLE DATA: these are not your numbers.</p>",
    "made-up footer": "<p>Every figure here is made up.</p>",
    "read out only": '<span class="sr-only">sample client</span>',
    "in a label": '<button aria-label="Open the sample client">Open</button>',
    "edit toolbar": '<div class="pgd-editbar" role="region"><h3>Edit</h3></div>',
    "section edit group": '<div class="pgd-edit" role="group"></div>',
    "edit button": '<button type="button" data-act="hero" data-sec="m1">Main</button>',
    "layout picker": '<label class="pgd-qlink pgd-layoutsel"><span>View</span> <select data-layout></select></label>',
    "editable text": '<h2 contenteditable="true">Title</h2>',
}


@pytest.mark.parametrize("name", sorted(O10_PLANTS))
def test_o10_a_planted_preview_text_or_control_fails(name) -> None:
    fails = D.o10_problems(page(O10_PLANTS[name]), WORDS, ORDINARY)
    assert fails and all(f.startswith("the drawn page") for f in fails), fails


def test_o10_reads_nothing_inside_scripts_and_fails_on_an_empty_page() -> None:
    assert D.o10_problems(page("<script>var a = 'SAMPLE DATA';</script>"), WORDS, ORDINARY) == []
    assert D.o10_problems("", WORDS, ORDINARY) == ["the drawn page's text was not read, so O10 cannot be checked on it"]
    assert D.o10_problems(page(), [], ORDINARY) == ["registry/copy.yaml has no preview_only list: nothing can be checked"]


def test_a_figure_is_named_by_its_drawn_value_without_the_badge_words() -> None:
    fails = D.o3_problems(page(fig("$9", ref="other@FY2025", prov="p404")), FIGURES, PROV)
    assert fails == ["'$9' (other@FY2025) links to 'p404', which provenance.json does not hold"], fails


# --- UI-D02 on the drawn page: every figure equals the locked model's value for its id and period (06 UI-D02) ------

MODEL = {"currency": "USD", "metrics": [
    {"id": "revenue_invoiced", "period": "FY2025", "value": "1843300.000000", "status": "verified", "tag": "V",
     "type": "money"},
    {"id": "opening_cash", "period": "FY2025", "value": None, "status": "not_measurable", "tag": None,
     "type": "money"}]}


def test_ui_d02_a_page_drawn_from_the_model_passes() -> None:
    """revenue_invoiced is a model row (compared with the model); gross_margin is a table cell (with data.json)."""
    assert D.ui_d02_problems(page(), MODEL, FIGURES) == []
    assert D.ui_d02_problems(page(fig("$1.84M")), MODEL, FIGURES) == []          # the short form of the same value


UI_D02_PLANTS = {
    "a cent off the model": (fig("$1,843,301"), "the locked model gives '$1,843,300'"),
    "a table cell not data.json's": (fig("42%", "D", "p2", "gross_margin@FY2025"), "data.json gives '41%'"),
    "held nowhere": (fig("$9", ref="other@FY2025"), "neither the locked model nor data.json holds it"),
    "not measurable in the model": (fig("$0", ref="opening_cash@FY2025"), "the locked model has it as not measurable"),
}


@pytest.mark.parametrize("name", sorted(UI_D02_PLANTS))
def test_ui_d02_a_planted_wrong_figure_fails(name) -> None:
    part, expect = UI_D02_PLANTS[name]
    fails = D.ui_d02_problems(page(part), MODEL, FIGURES)
    assert len(fails) == 1 and expect in fails[0], fails


def test_ui_d02_a_page_with_no_figure_fails() -> None:
    assert D.ui_d02_problems("<p>nothing</p>", MODEL, FIGURES) == [
        "no figure was found on the drawn page, so UI-D02 cannot be checked on it"]
