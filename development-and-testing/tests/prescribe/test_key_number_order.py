"""U-RND-04 (06; ledger D-62, R-097): the after-interest result shows both bases, cash received first.

Owner answers of 2026-12-02 (U4-1..U4-3, `build/notes/u-rnd-04-after-interest-key-numbers-2026-12-02.md`):
- the agro_exports pack's first key number is "Profit after interest (cash received)", with "(invoiced)" as the same
  tile's second line (od-1203-1, owner 2026-12-03: one tile, so the pack keeps 4 to 6), in the build-pack seed and the
  registry copy, which stay byte-identical;
- step 12b refuses a layout (V-03) that does not open with the cash tile, or shows invoiced as a tile of its own,
  when both are proved; when the cash figure is not measurable the invoiced tile stands alone at tile 1 and block 8
  says why;
- the generic pack's share (`margin_after_interest_pct`) is unchanged.
Made-up figures only."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from pg.prescribe import dashboard_spec as DS
from pg.prescribe import dashspec
from tests.mcp.test_output_tools import SPEC, _ctx
from tests.prescribe.test_dashspec import _inputs

ROOT = Path(__file__).resolve().parents[3]
CASH, INV = "after_interest_cash", "after_interest_invoiced"
COPIED = ["modules.yaml", "followup_rules.yaml"] + [f"industries/{p}.yaml" for p in DS.pack_ids()]


@pytest.mark.parametrize("rel", COPIED)
def test_the_registry_copy_equals_the_build_pack_seed_byte_for_byte(rel):
    """D192 copied these seeds into registry/; any change (U-RND-04 included) is made to both, or this fails."""
    seed = (ROOT / "build" / "registry-drafts" / rel).read_bytes()
    assert (ROOT / "registry" / rel).read_bytes() == seed, f"registry/{rel} differs from build/registry-drafts/{rel}"


def test_agro_exports_lists_profit_after_interest_cash_first_then_invoiced():
    kpis = DS.load_pack("agro_exports")[0]["kpis"]
    assert kpis[0]["metric"] == CASH and kpis[0]["label"] == "Profit after interest (cash received)"
    assert kpis[0]["second"]["metric"] == INV and kpis[0]["second"]["label"] == "Profit after interest (invoiced)"
    assert INV not in {k["metric"] for k in kpis} and "pl_after_interest" not in {k["metric"] for k in kpis}
    assert 4 <= len(kpis) <= 6


def test_the_generic_pack_keeps_its_after_interest_share():
    kpis = [k["metric"] for k in DS.load_pack("generic")[0]["kpis"]]
    assert "margin_after_interest_pct" in kpis and CASH not in kpis and INV not in kpis


def _agro(cash_status="verified"):
    figs = DS.Figures.from_doc({"periods": ["FY2025"], "metrics": [
        {"id": m, "period": "FY2025", "value": "100.00", "status": "verified", "tag": "V"}
        for m in (INV, "revenue_invoiced", "contribution_per_unit", "weight_loss_pct")] + [
        {"id": CASH, "period": "FY2025", "value": "80.00" if cash_status == "verified" else None,
         "status": cash_status, "tag": "V" if cash_status == "verified" else None}],
        "tables": {"margin_ladder": {}, "month_wise": {}}}, 1)
    ctx = _ctx(pack_id="agro_exports", pack=DS.load_pack("agro_exports")[0], figs=figs)
    return ctx


def _spec(*metrics):
    spec = copy.deepcopy(SPEC)
    spec["industry_pack_id"] = "agro_exports"
    spec["kpis"] = [{"metric_ref": f"{m}@FY2025"} for m in metrics]
    return spec


def _v03(spec, ctx):
    return [c for c in DS.validate(spec, ctx) if c["check_id"] == "V-03"][0]


def test_cash_first_with_invoiced_on_the_same_tile_passes():
    ctx = _agro()
    assert _v03(_spec(CASH, "revenue_invoiced", "contribution_per_unit", "weight_loss_pct"), ctx)["pass"]


@pytest.mark.parametrize("order", [
    (CASH, INV, "revenue_invoiced", "contribution_per_unit"),          # invoiced as a tile of its own
    (INV, CASH, "revenue_invoiced", "contribution_per_unit"),          # invoiced first
    ("revenue_invoiced", CASH, "contribution_per_unit", "weight_loss_pct"),   # cash not tile 1
    (INV, "revenue_invoiced", "contribution_per_unit", "weight_loss_pct"),    # invoiced alone, cash proved
])
def test_a_layout_that_breaks_the_cash_first_order_is_refused_with_a_plain_reason(order):
    got = _v03(_spec(*order), _agro())
    assert not got["pass"]
    # invoiced is not a key number of its own any more (it is the cash tile's second line), so a layout naming it is
    # refused as outside the industry's set; otherwise the order rule says why
    assert "cash received" in got["note"] or "not usable: after_interest_invoiced" in got["note"]


def test_when_cash_is_not_measurable_invoiced_stands_alone_and_block_8_says_why():
    ctx = _agro(cash_status="not_measurable")
    spec = _spec(INV, "revenue_invoiced", "contribution_per_unit", "weight_loss_pct")
    assert _v03(spec, ctx)["pass"]
    assert not _v03(_spec("revenue_invoiced", INV, "contribution_per_unit", "weight_loss_pct"), ctx)["pass"]
    built = dashspec.build(spec, ctx, _inputs(), version=1)
    tile = built["key_numbers"]["tiles"][0]
    assert tile["metric_id"] == INV and tile["label"] == "Profit after interest (invoiced)" and "second" not in tile
    assert dashspec.AFTER_INTEREST_INVOICED_ONLY in built["notes"]


def test_both_bases_are_one_tile_with_invoiced_as_its_second_line_and_no_note():
    ctx = _agro()
    built = dashspec.build(_spec(CASH, "revenue_invoiced", "contribution_per_unit", "weight_loss_pct"), ctx, _inputs(),
                           version=1)
    tile = built["key_numbers"]["tiles"][0]
    assert tile["metric_id"] == CASH and tile["second"]["metric_id"] == INV
    assert tile["second"]["figure"]["amount"] is not None
    assert dashspec.AFTER_INTEREST_INVOICED_ONLY not in built["notes"]
