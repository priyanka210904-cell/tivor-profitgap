"""Owner decision 2026-12-01 on `build/notes/registry-review-solution-patterns-2026-12-01.md` (with the two
corrections of `registry-review-remaining-drafts-2026-12-01.md` §1), and ST-30's metric-id rule (10 §4.5, §13).

- ST-30: every id in `problem_types[].metrics_any` is a metric or alias of `registry/metrics.yaml` or a key number of an
  industry pack; an unknown id fails.
- Decision 1: six ids removed, `ar_over_90_pct` -> `receivables_over_90_share`, `export_receivables_aged` ->
  `export_receivables_overdue` for solution matching only (the radar rule keeps the blocked id, owner 2026-11-16),
  `credit_note_amount` and `credit_note_rate` kept under their own ids.
- Decisions 2-4: the file is approved; the 15 patterns that can match today are approved; the other 13 stay draft.
"""

from __future__ import annotations

import yaml

from pg.compute.registry import load_metrics
from pg.core.registry import ROOT
from pg.prescribe import dashboard_spec as DS

PATTERNS = ROOT / "registry" / "solution_patterns.yaml"
APPROVED = {"collections_assistant", "job_billing_tracker", "pod_same_day_billing", "shipment_to_cash_tracker",
            "price_cost_watch", "job_cost_checker", "kitchen_cost_tracker", "fabric_tracker",
            "barcode_stock_tracker", "stock_buying_planner", "rfid_stock_count", "marketplace_profit_checker",
            "claim_checker", "sales_led_rota", "site_time_tracker"}
REMOVED = {"dso_days", "days_to_collect", "receivable_days", "stock_aged_share", "failed_payment_revenue",
           "power_cost_per_occupied_room", "ar_over_90_pct", "export_receivables_aged"}


def _doc() -> dict:
    return yaml.safe_load(PATTERNS.read_text(encoding="utf-8"))


def _types() -> dict[str, list[str]]:
    return {t["id"]: list(t.get("metrics_any") or []) for t in _doc()["problem_types"]}


def _known() -> set[str]:
    reg = load_metrics()
    kpis = set()
    for pid in DS.pack_ids():
        pack, _w, _s = DS.load_pack(pid)
        kpis |= {k["metric"] for k in pack.get("kpis") or []}
    return set(reg.metrics) | set(reg.aliases) | kpis


def test_st30_every_metric_id_a_problem_type_names_is_known():
    known = _known()
    unknown = sorted({(t, m) for t, ms in _types().items() for m in ms if m not in known})
    assert unknown == []


def test_decision_1_removed_and_mapped_ids():
    types = _types()
    every = {m for ms in types.values() for m in ms}
    assert not (every & REMOVED)
    assert "receivables_over_90_share" in types["claim_denials"]
    assert "export_receivables_overdue" in types["export_cash_delay"]
    assert {"credit_note_amount", "credit_note_rate"} <= set(types["credit_notes_and_bad_debts"])


def test_the_export_radar_rule_still_waits_for_the_blocked_measure():
    rules = yaml.safe_load((ROOT / "registry" / "radar_rules.yaml").read_text(encoding="utf-8"))
    text = yaml.safe_dump(rules)
    assert "m:export_receivables_aged@$latest" in text
    assert "export_receivables_aged" not in load_metrics().metrics


def test_the_file_and_the_15_matchable_patterns_are_approved_the_rest_stay_draft():
    doc = _doc()
    assert (doc["status"], doc["approved_by"], doc["approved_at"]) == ("approved", "owner", "2026-12-01")
    status = {p["id"]: p["status"] for p in doc["patterns"]}
    assert len(status) == 28
    assert {p for p, s in status.items() if s == "approved"} == APPROVED
    assert {s for p, s in status.items() if p not in APPROVED} == {"draft"}
