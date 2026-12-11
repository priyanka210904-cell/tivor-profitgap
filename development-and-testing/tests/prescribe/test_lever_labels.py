"""The What's coming lever names the owner approved (2026-12-02, answers B1a and B2a; sheet
build/notes/registry-review-lever-labels-2026-12-01.md). Panel C20 offers a slider only for a lever with a `label`
(owner rule of 2026-12-01), so these names are what turn the sliders on.

B1a: the three `by_week` levers say when, not "by week": "Week the money comes in" (the customer payment plan:
"Week the plan is agreed"), shown with the unit "weeks from now" (`unit_label`). The registry's own `unit: week`, the
ranges and the presets stay as they were."""

from __future__ import annotations

import yaml

from pg.core.registry import ROOT

APPROVED = {
    ("fa_claim_pending_money", "share"): "Share of the claims you get paid",
    ("fa_claim_pending_money", "by_week"): "Week the money comes in",
    ("fa_split_purchase_order", "share"): "Share of the order that arrives later",
    ("fa_split_purchase_order", "delay_weeks"): "How many weeks later it arrives",
    ("fa_customer_payment_plan", "days_sooner"): "How many days sooner they pay",
    ("fa_customer_payment_plan", "by_week"): "Week the plan is agreed",
    ("fa_chase_largest_debtors", "share"): "Share of what they owe that comes in",
    ("fa_chase_largest_debtors", "by_week"): "Week the money comes in",
    ("fa_agree_supplier_dates", "share"): "Share of the bills moved",
    ("fa_agree_supplier_dates", "delay_weeks"): "How many weeks later they are paid",
    ("fa_move_one_off_payment", "share"): "Share of the payment moved",
    ("fa_move_one_off_payment", "delay_weeks"): "How many weeks later it is paid",
    ("fa_stop_extra_discount", "share"): "Share of the extra discount stopped",
    ("fa_pass_price_rise", "share"): "Share of the price rise passed on",
    ("fa_cut_cost_line", "share"): "Share of that cost saved",
    ("fa_credit_hold", "days"): "How many days sooner this customer pays",
}


def _levers() -> dict[tuple[str, str], dict]:
    doc = yaml.safe_load((ROOT / "registry" / "forecast_rules.yaml").read_text(encoding="utf-8"))
    return {(a["id"], lid): x for a in doc["actions"] for lid, x in (a.get("levers") or {}).items()}


def test_every_changeable_lever_has_exactly_its_approved_name():
    levers = _levers()
    changeable = {k for k, x in levers.items() if "fixed" not in x and isinstance(x.get("range"), dict)}
    assert changeable == set(APPROVED)                       # the sheet listed every changeable lever
    assert {k: levers[k].get("label") for k in APPROVED} == APPROVED
    assert not [k for k, x in levers.items() if k not in APPROVED and x.get("label")]   # fixed levers stay unnamed


def test_only_the_by_week_levers_show_weeks_from_now_and_the_registry_unit_is_unchanged():
    levers = _levers()
    for k, x in levers.items():
        if k[1] == "by_week":
            assert x["unit"] == "week" and x["unit_label"] == "weeks from now", k
        else:
            assert "unit_label" not in x, k


def test_the_names_are_plain_words_with_no_figure():
    from pg.prescribe.solutions import _banned, _digits

    for k, name in APPROVED.items():
        assert not _digits(name), k
        assert not [w for w in _banned() if w.lower() in name.lower().split()], k
