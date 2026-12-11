"""Owner item J2 (build/E2E-REQUIRED-CHANGES.md, PD-16; approved 2026-12-03): fewer key-number tiles when fewer than
four are proved, with code's fixed line; never a tile on a metric an open red-team label issue names; schema
dashboard_spec.v2 (kpis 1-6). DB-free, made-up data only (CLAUDE.md S6)."""

from __future__ import annotations

import copy
from pathlib import Path

from pg.prescribe import dashboard_spec as DS
from pg.prescribe import dashspec
from pg.schemas import validate
from tests.mcp.test_output_tools import SPEC, _ctx
from tests.prescribe.test_dashspec import _inputs

REPO = Path(__file__).resolve().parents[3]
KPIS = ("revenue_invoiced", "margin_after_interest_pct", "gross_margin_pct", "cash_buffer_days")


def _short(n: int, **over):
    """The made-up job with only the first n of its key numbers proved (the rest not measurable)."""
    ctx = _ctx(**over)
    for m in ("revenue_invoiced", "gross_margin_pct", "margin_after_interest_pct", "days_sales_outstanding",
              "days_payable", "cash_buffer_days")[n:]:
        ctx.figs.by_ref[(m, "FY2025")] = {"id": m, "period": "FY2025", "value": None, "status": "not_measurable",
                                          "tag": None}
    return ctx


def _spec(*metrics: str) -> dict:
    spec = copy.deepcopy(SPEC)
    spec["kpis"] = [{"metric_ref": f"{m}@FY2025"} for m in metrics]
    return spec


def _v03(spec, ctx) -> dict:
    return next(c for c in DS.validate(spec, ctx) if c["check_id"] == "V-03")


def test_four_or_more_proved_still_need_four_to_six_tiles() -> None:
    ctx = _ctx()
    assert DS.key_number_range(ctx) == (4, 6)
    assert _v03(_spec(*KPIS), ctx)["pass"]
    three = _v03(_spec(*KPIS[:3]), ctx)
    assert not three["pass"] and "4 to 6" in three["note"]


def test_fewer_than_four_proved_allow_fewer_tiles_but_every_proved_one() -> None:
    ctx = _short(2)                                        # revenue_invoiced and gross_margin_pct proved
    assert DS.usable_key_numbers(ctx) == ["revenue_invoiced", "gross_margin_pct"]
    assert DS.key_number_range(ctx) == (2, 6)
    assert _v03(_spec("revenue_invoiced", "gross_margin_pct"), ctx)["pass"]
    one = _v03(_spec("revenue_invoiced"), ctx)
    assert not one["pass"] and "use every one that can" in one["note"]
    unproved = _v03(_spec("revenue_invoiced", "gross_margin_pct", "days_payable"), ctx)
    assert not unproved["pass"] and "days_payable@FY2025" in unproved["note"]


def test_the_same_metric_twice_does_not_make_up_the_count() -> None:
    ctx = _short(1)
    assert DS.key_number_range(ctx) == (1, 6)
    assert _v03(_spec("revenue_invoiced"), ctx)["pass"]
    assert not _v03(_spec("revenue_invoiced", "revenue_invoiced"), ctx)["pass"]


def test_a_metric_with_an_open_label_issue_is_never_a_tile() -> None:
    ctx = _ctx(label_issue_metrics=frozenset({"cash_buffer_days"}))
    got = _v03(_spec(*KPIS), ctx)
    assert not got["pass"] and "label issue" in got["note"] and "cash_buffer_days@FY2025" in got["note"]
    assert "cash_buffer_days" not in DS.usable_key_numbers(ctx)
    assert _v03(_spec(*KPIS[:3], "operating_spend"), ctx)["pass"] is False      # not in the key-number set
    short = _short(2, label_issue_metrics=frozenset({"gross_margin_pct"}))
    assert DS.key_number_range(short) == (1, 6) and _v03(_spec("revenue_invoiced"), short)["pass"]
    none = _short(1, label_issue_metrics=frozenset({"revenue_invoiced"}))
    assert DS.usable_key_numbers(none) == [] and not _v03(_spec("revenue_invoiced"), none)["pass"]


def test_code_prints_the_fixed_line_under_fewer_than_four_tiles() -> None:
    ctx = _short(2)
    spec = _spec("revenue_invoiced", "gross_margin_pct")
    assert DS.passed(DS.validate(spec, ctx))
    built = dashspec.build(spec, ctx, _inputs(), version=1)
    assert built["key_numbers"]["fewer_line"] == DS.FEWER_KEY_NUMBERS
    assert DS.FEWER_KEY_NUMBERS == "Fewer key numbers: the others are not measurable from these files."
    result = dashspec.self_test(built, ctx)
    assert "SELF-10" not in {r["rule_id"] for r in result["ran"] if not r["pass"]}
    broken = copy.deepcopy(built)
    del broken["key_numbers"]["fewer_line"]
    assert "SELF-10" in {r["rule_id"] for r in dashspec.self_test(broken, ctx)["ran"] if not r["pass"]}
    full = dashspec.build(SPEC, _ctx(), _inputs(), version=1)
    assert "fewer_line" not in full["key_numbers"]
    full["key_numbers"]["fewer_line"] = DS.FEWER_KEY_NUMBERS                   # never under four or more tiles
    assert "SELF-10" in {r["rule_id"] for r in dashspec.self_test(full, _ctx())["ran"] if not r["pass"]}


def test_the_page_self_test_and_the_server_print_the_same_line() -> None:
    ts = (REPO / "apps" / "dashboard" / "src" / "selftest.ts").read_text(encoding="utf-8")
    assert f'FEWER_KEY_NUMBERS = "{DS.FEWER_KEY_NUMBERS}"' in ts


def test_schema_v2_takes_one_to_six_key_numbers_and_v1_is_unchanged() -> None:
    one = _spec("revenue_invoiced")
    assert validate("ai/dashboard_spec.v2", one) == []
    assert validate("ai/dashboard_spec.v1", one)                               # v1 stays 4-6 (schemas are additive)
    assert validate("ai/dashboard_spec.v2", _spec())
    assert validate("ai/dashboard_spec.v2", _spec(*(KPIS + KPIS[:3])))
    assert validate("ai/dashboard_spec.v2", SPEC) == []


def test_the_composer_is_served_the_tile_rule_and_the_v2_brief() -> None:
    from services.orchestrator import dashboard_step as step

    assert (step.COMPOSE["prompt_version"], step.COMPOSE["schema_version"]) == ("v2", "v2")
    brief = (REPO / "prompts" / "compose_dashboard@v2.md").read_text(encoding="utf-8")
    assert "`dashboard_spec.v2`" in brief and DS.FEWER_KEY_NUMBERS in brief and "label_issue_open" in brief
    assert (REPO / "schemas" / "ai" / "dashboard_spec.v2.json").is_file()
    short = step.key_number_rule(_short(2))
    assert "2 to 6" in short and DS.FEWER_KEY_NUMBERS in short and "revenue_invoiced, gross_margin_pct" in short
    full = step.key_number_rule(_ctx())
    assert "4 to 6" in full and DS.FEWER_KEY_NUMBERS not in full
    assert step.key_number_rule(_ctx()) in step.wording_rules_text(_ctx())
