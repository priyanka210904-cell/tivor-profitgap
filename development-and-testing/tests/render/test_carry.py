"""pg.render.carry (Task H; 04 §10.4 rule 4; CLAUDE.md §9.2 items 93 and 95): a section carries to a new locked
version only when every value it cites is unchanged, compared on the model row, not only on the printed text.
Synthetic data only (render_world)."""

from __future__ import annotations

from pg.render.carry import changed_cites, cited_values
from tests.render import render_world as rw


def _rec(md: str, cites: list[str] | None = None) -> dict:
    return {"section_id": "s4", "markdown_with_placeholders": md,
            "claims": [{"claim_id": "c1", "cites": cites or []}]}


def _with(mid: str, period: str, **change) -> dict:
    model = rw.us_model()
    for row in model["metrics"]:
        if row["id"] == mid and row["period"] == period:
            row.update(change)
    return model


REC = _rec("Sales invoiced were {{m:revenue_invoiced@FY2025}}.", ["m:revenue_invoiced@FY2025"])


def test_an_unchanged_section_carries():
    assert changed_cites(REC, rw.job(), rw.job()) == []


def test_a_change_hidden_by_display_rounding_still_counts():
    new = rw.job(_with("revenue_invoiced", "FY2025", value="1843251.000000"))      # still prints $1.84M
    assert cited_values(REC["markdown_with_placeholders"], [], new, "s4") != \
        cited_values(REC["markdown_with_placeholders"], [], rw.job(), "s4")
    assert changed_cites(REC, rw.job(), new) == ["{{m:revenue_invoiced@FY2025}}"]


def test_a_change_of_status_or_tag_counts_and_other_figures_do_not():
    assert changed_cites(REC, rw.job(), rw.job(_with("revenue_invoiced", "FY2025", status="single_source")))
    assert changed_cites(REC, rw.job(), rw.job(_with("pl_net_result", "FY2025", value="1.000000"))) == []


def test_a_figure_cited_only_by_a_claim_counts():
    rec = _rec("Costs rose.", ["m:raw_material_spend@FY2025"])
    new = rw.job(_with("raw_material_spend", "FY2025", value="97000.000000"))
    assert changed_cites(rec, rw.job(), new) == ["{{m:raw_material_spend@FY2025}}"]


def test_a_figure_that_no_longer_resolves_counts():
    model = rw.us_model()
    model["metrics"] = [m for m in model["metrics"] if m["id"] != "revenue_invoiced"]
    assert changed_cites(REC, rw.job(), rw.job(model)) == ["{{m:revenue_invoiced@FY2025}}"]
