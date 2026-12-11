"""Prescribe P2-a: sub-step 10a Opportunity radar (04 step 10a, P10a-1..6, gate G10a; 11-PROACTIVE §3, §2.3 noise
budget, §11 PR-xx; CLAUDE.md §9.2 items 107, 122, 128, 129).

Three parts:
1. the rules engine (`pg.prescribe.radar.scan`): code runs registry/radar_rules.yaml over the locked figures and
   finds candidates; asked-about, overlap, repeat and subject-cap suppression; minimum evidence;
2. the submit checks (`check_submission`, `handle_radar`): C-R1..C-R12 of 11 §3.8; every proof item confirmed by
   pg.prescribe.recommend; items stored in `radar_items` as proposed ('draft');
3. the StepDef 10a: `radar` (worker, judgment) then `radar_test` (tester, rendered_text route, fresh session), gate
   G10a; skipped when radar_enabled is false or nothing fired; real clients refused while the rules are a draft.

Synthetic data only (CLAUDE.md S6): made-up figures, made-up party keys.
"""

from __future__ import annotations

import re

import copy
import hashlib
import json
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator import engine, hooks
from services.orchestrator.engine import StepCtx
from tests.analysis import model_builder as mb
from tests.analysis.conftest import build_world, remove_world

# --- synthetic figures ------------------------------------------------------------------------------------

def _m(mid: str, period: str, value: str, mtype: str = "ratio", tag: str = "D") -> dict:
    status = {"V": "verified", "D": "derived", "A": "assumption"}[tag]
    prov = ({"query_id": f"q_{mid}", "record_count": 3, "locators_ref": f"prov/{mid}/{period}.json"}
            if tag == "V" else None)
    return {"id": mid, "period": period, "value": value, "type": mtype, "status": status, "tag": tag,
            "provenance": prov, "depends_on": [] if tag == "V" else ["revenue_invoiced"]}


CUSTOMERS = {"rows": [{"party_key": f"PK-00{n}", "display_name": f"Customer {c} (synthetic)"}
                      for n, c in zip(range(31, 37), "ABCDEF")]}
XTESTS = [{"id": "X-05", "passed": True}, {"id": "X-09", "passed": True}]


def _ctx(metrics: list[dict], **kw):
    from pg.prescribe.radar import ScanContext

    base = dict(country="US", industry="wholesale", currency="USD", fy_start_month=1, metrics=metrics,
                tables={"top_customers": copy.deepcopy(CUSTOMERS)}, xtests=copy.deepcopy(XTESTS), forecasts=[],
                fact_kinds=frozenset(), doc_types=frozenset({"bank_statement", "sales_register"}),
                asked_about=frozenset())
    base.update(kw)
    return ScanContext(**base)


def _concentration(share: str, top3: str = "0.5000000000") -> list[dict]:
    return [_m("top_customer_share", "FY2023", share), _m("top3_customer_share", "FY2023", top3),
            _m("revenue_invoiced", "FY2023", "1000.000000", "money", "V")]


def _by_rule(result, rule_id: str) -> list[dict]:
    return [c for c in result.served if c["rule_id"] == rule_id]


def _suppressed(result, rule_id: str) -> list[str]:
    return [s["reason"] for s in result.suppressed if s["rule_id"] == rule_id]


DSO = ("FY2023Q1", "FY2023Q2", "FY2023Q3", "FY2023Q4")


def _dso(values: tuple[str, ...]) -> list[dict]:
    return [_m("days_receivable", p, v, "count") for p, v in zip(DSO, values)]


MONTHS = tuple(f"M2025-{m:02d}" for m in range(7, 13))
RUNWAY = {"id": "fc_cash_runway", "subject": "", "format": "months",
          "fields": {"middle@M2025-12": "5.2073170732", "low@M2025-12": "4.6751824818",
                     "high@M2025-12": "5.8761467890", "basis_from": "M2025-07", "basis_to": "M2025-12"}}


def _runway_metrics() -> list[dict]:
    out = [_m("closing_cash", p, "106750.000000", "money", "V") for p in MONTHS]
    out += [_m("net_cash_flow_ex_borrowing", p, "-20500.000000", "money") for p in MONTHS]
    out += [_m("net_cash_flow_ex_borrowing", q, v, "money") for q, v in (("FY2025Q3", "-54500.000000"),
                                                                         ("FY2025Q4", "-68500.000000"))]
    return out


# --- 1. the rules engine (pure) ----------------------------------------------------------------------------

def test_the_rule_catalogue_loads_and_every_band_names_a_param() -> None:
    """PR-38 (part): the draft catalogue parses, has no float, and every band clause names a declared param."""
    from pg.prescribe.radar import band_params, load_rules, rules_status

    rules = load_rules()
    assert rules_status() == "approved"                     # owner, 2026-11-27 (answers 1a, 1b)
    assert len(rules["rules"]) >= 26

    def floats(v):
        if isinstance(v, float):
            return True
        if isinstance(v, dict):
            return any(floats(x) for x in v.values())
        if isinstance(v, list):
            return any(floats(x) for x in v)
        return False

    assert not floats(rules)
    for rule in rules["rules"]:
        assert set(band_params(rule)) <= set(rule.get("params") or {}), rule["id"]


@pytest.mark.parametrize("share, top3, severity", [
    ("0.4000000000", "0.5000000000", "high"),          # ge is inclusive
    ("0.3999999999", "0.5000000000", "medium"),
    ("0.2499999999", "0.6000000000", "medium"),        # top 3 at the medium edge
    ("0.2499999999", "0.5999999999", None),            # nothing fires
])
def test_pr01_threshold_band_edges(share: str, top3: str, severity: str | None) -> None:
    from pg.prescribe.radar import scan

    got = _by_rule(scan(_ctx(_concentration(share, top3))), "rr_customer_concentration")
    assert [c["severity"] for c in got] == ([severity] if severity else [])


def test_a_candidate_carries_its_number_proof_and_next_step() -> None:
    """11 §3.7.1: rule, figure placeholder + tag, the number as code shows it, proof refs, next steps."""
    from pg.prescribe.radar import scan

    (c,) = _by_rule(scan(_ctx(_concentration("0.4500000000"))), "rr_customer_concentration")
    assert c["candidate_id"] == "rr_customer_concentration:party:PK-0031"
    assert c["figure_ref"] == "top_customer_share@FY2023"
    assert c["figure_placeholder"] == "{{m:top_customer_share@FY2023}}"
    assert (c["tag"], c["tag_word"], c["is_forecast"]) == ("D", "DERIVED", "no")
    assert c["number"] == {"ref": "top_customer_share@FY2023", "display": "45.0%", "tag": "D"}
    assert {"kind": "metric", "ref": "top_customer_share@FY2023"} in c["proof_refs"]
    assert c["next_step_ids"] == ["agree_terms", "plan_if_lost"]
    assert "{{p:PK-0031}}" in c["suggested_headline_tpl"] and "$party" not in c["suggested_headline_tpl"]
    assert c["subject"] == {"kind": "party", "key": "PK-0031"}
    assert not any(isinstance(v, float) for v in json.loads(json.dumps(c)).values())


@pytest.mark.parametrize("values, fires", [
    (("40", "43", "46", "50"), True),                  # three rises, ten days in all
    (("40", "43", "46", "49"), False),                 # three rises, nine days
    (("40", "45", "45", "52"), False),                 # two rises and a flat quarter
])
def test_pr02_trend_rule(values: tuple[str, ...], fires: bool) -> None:
    from pg.prescribe.radar import scan

    got = _by_rule(scan(_ctx(_dso(values))), "rr_dso_drift")
    assert [c["severity"] for c in got] == (["medium"] if fires else [])
    if fires:
        assert got[0]["figure_ref"] == "days_receivable@FY2023Q4"
        assert {"kind": "metric", "ref": "days_receivable@FY2023Q1"} in got[0]["proof_refs"]   # $first


def test_minimum_evidence_missing_xtest_means_could_not_run() -> None:
    from pg.prescribe.radar import scan

    got = scan(_ctx(_dso(("40", "43", "46", "50")), xtests=[]))
    assert not _by_rule(got, "rr_dso_drift")
    assert any(r["rule_id"] == "rr_dso_drift" and "X-09" in r["reason"] for r in got.could_not_run)


def test_minimum_evidence_too_few_parties_means_could_not_run() -> None:
    from pg.prescribe.radar import scan

    got = scan(_ctx(_concentration("0.9000000000"), tables={"top_customers": {"rows": CUSTOMERS["rows"][:3]}}))
    assert not _by_rule(got, "rr_customer_concentration")
    assert any(r["rule_id"] == "rr_customer_concentration" for r in got.could_not_run)


def test_a_rule_whose_documents_are_missing_does_not_apply() -> None:
    from pg.prescribe.radar import scan

    got = scan(_ctx(_concentration("0.9000000000"), doc_types=frozenset({"bank_statement"})))
    assert not _by_rule(got, "rr_customer_concentration")
    assert not any(r["rule_id"] == "rr_customer_concentration" for r in got.could_not_run)


def test_p10a_1_asked_about_candidate_is_suppressed_never_served() -> None:
    """P10a-1 / PR-14: a rule whose asked_about_keys hit an issue-tree leaf or a finding cite is suppressed;
    a rule whose only overlap is a base figure (revenue_invoiced) is still served."""
    from pg.prescribe.radar import scan

    hit = scan(_ctx(_concentration("0.4500000000"), asked_about=frozenset({"top_customer_share"})))
    assert not _by_rule(hit, "rr_customer_concentration")
    assert _suppressed(hit, "rr_customer_concentration") == ["asked_about"]
    base = scan(_ctx(_concentration("0.4500000000"), asked_about=frozenset({"revenue_invoiced"})))
    assert len(_by_rule(base, "rr_customer_concentration")) == 1


def test_overlapping_rules_keep_the_higher_severity() -> None:
    from pg.prescribe.radar import scan

    rising = [_m("top_customer_share", q, v) for q, v in zip(DSO, ("0.2000000000", "0.2500000000",
                                                                    "0.3000000000", "0.3500000000"))]
    metrics = rising + [_m("top_customer_share", "FY2023", "0.4500000000"),
                        _m("top3_customer_share", "FY2023", "0.5000000000"),
                        _m("revenue_invoiced", "FY2023", "1000.000000", "money", "V")]
    got = scan(_ctx(metrics))
    assert [c["severity"] for c in _by_rule(got, "rr_customer_concentration")] == ["high"]
    assert _suppressed(got, "rr_customer_concentration_rising") == ["overlaps_other_item"]


def test_pr15_repeat_not_worse_is_suppressed_worse_is_served() -> None:
    from pg.prescribe.radar import scan

    cid = "rr_customer_concentration:party:PK-0031"
    same = scan(_ctx(_concentration("0.4500000000"), previous={cid: "0.4200000000"}))
    assert _suppressed(same, "rr_customer_concentration") == ["repeat_not_worse"]
    worse = scan(_ctx(_concentration("0.4800000000"), previous={cid: "0.4200000000"}))
    assert len(_by_rule(worse, "rr_customer_concentration")) == 1


def test_per_subject_rule_keeps_at_most_two_subjects() -> None:
    from pg.prescribe.radar import scan

    quarters = ("FY2022Q4",) + DSO
    metrics = []
    for cat, latest in (("repairs", "9000"), ("rent", "8000"), ("travel", "7000"), ("taxes_paid", "9900")):
        metrics += [_m(f"category_out[{cat}]", q, "1000.000000", "money") for q in quarters[:-1]]
        metrics.append(_m(f"category_out[{cat}]", quarters[-1], f"{latest}.000000", "money"))
    metrics += [_m("money_out", q, "100000.000000", "money", "V") for q in quarters]
    got = scan(_ctx(metrics))
    served = _by_rule(got, "rr_expense_spike")
    assert [c["subject"]["key"] for c in served] == ["repairs", "rent"]
    assert _suppressed(got, "rr_expense_spike") == ["subject_cap"]
    assert "taxes_paid" not in json.dumps(got.served)                      # an excluded subject never counts
    assert "$category_label" not in served[0]["suggested_headline_tpl"]


def test_a_forecast_candidate_is_tagged_a_and_called_a_forecast() -> None:
    from pg.prescribe.radar import scan

    got = scan(_ctx(_runway_metrics(), forecasts=[copy.deepcopy(RUNWAY)]))
    (c,) = _by_rule(got, "rr_cash_runway")
    assert (c["severity"], c["tag"], c["is_forecast"]) == ("medium", "A", "yes")
    assert c["figure_ref"] == "fc:fc_cash_runway.middle@M2025-12"
    assert c["number"]["display"] == "5.2 months"
    assert c["forecast"]["assumptions_tpl"] and "forecast" in " ".join(c["forecast"]["assumptions_tpl"]).lower()
    assert {"kind": "metric", "ref": "net_cash_flow_ex_borrowing@FY2025Q4"} in c["proof_refs"]


def test_no_forecast_in_the_model_means_the_runway_rule_could_not_run() -> None:
    from pg.prescribe.radar import scan

    got = scan(_ctx(_runway_metrics()))
    assert not _by_rule(got, "rr_cash_runway")
    assert any(r["rule_id"] == "rr_cash_runway" and "fc_cash_runway" in r["reason"] for r in got.could_not_run)


def test_scan_stats_count_rules_checked() -> None:
    from pg.prescribe.radar import scan

    stats = scan(_ctx(_concentration("0.4500000000"))).stats()
    assert set(stats) >= {"rules_total", "rules_disabled", "rules_applicable", "rules_evaluated",
                          "could_not_run", "fired", "served", "suppressed"}
    assert stats["served"] == 1 and stats["rules_disabled"] >= 2      # rr-1202 (2026-12-02) enabled rr_industry_benchmark


# --- 2. the submission checks (pure) -------------------------------------------------------------------------

def _served(**kw) -> list[dict]:
    from pg.prescribe.radar import scan

    metrics = _concentration("0.4500000000") + _dso(("40", "43", "46", "50"))
    return scan(_ctx(metrics, **kw)).served


def _item(c: dict, **over) -> dict:
    item = {"candidate_id": c["candidate_id"], "rule_id": c["rule_id"],
            "headline_tpl": f"The latest figure here is {c['figure_placeholder']}.",
            "figure_ref": c["figure_ref"], "tag": c["tag_word"],
            "why_tpl": "If this changes, a large part of the money coming in changes with it.",
            "proof": [copy.deepcopy(c["proof_refs"][0])],
            "next_step_tpl": "Agree written payment terms with this customer this month.",
            "owner_role_tpl": "the owner", "is_forecast": c["is_forecast"]}
    item.update(over)
    return item


def _payload(items: list[dict], not_chosen: list[dict]) -> dict:
    return {"items": items, "not_chosen": not_chosen, "basis": "Chose by the size of the effect on cash.",
            "model_self_report": "synthetic-test-model", "canaries_seen": []}


def _nc(c: dict, reason: str = "weaker") -> dict:
    return {"candidate_id": c["candidate_id"], "reason": reason, "note_tpl": "The other item matters more now."}


def _kinds(errors: list[dict]) -> set[str]:
    return {e["kind"] for e in errors}


def _checks(errors: list[dict]) -> set[str]:
    return {e["check"] for e in errors}


def test_a_good_submission_passes_every_check() -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    assert check_submission(_payload([_item(a)], [_nc(b)]), [a, b], max_items=3) == []


def test_p10a_3_a_fourth_item_fails_the_cap() -> None:
    """P10a-3 / PR-07: more items than max_items is refused (C-R2); the cap comes from the setting."""
    from pg.prescribe.radar import check_submission

    a, b = _served()
    errors = check_submission(_payload([_item(a)] * 4, []), [a, b], max_items=3)
    assert "C-R2" in _checks(errors) and "proactive_rule" in _kinds(errors)
    errors = check_submission(_payload([_item(a), _item(b)], []), [a, b], max_items=1)
    assert "C-R2" in _checks(errors)


def test_p10a_4_a_forecast_item_without_the_word_forecast_fails() -> None:
    from pg.prescribe.radar import check_submission, scan

    (c,) = _by_rule(scan(_ctx(_runway_metrics(), forecasts=[copy.deepcopy(RUNWAY)])), "rr_cash_runway")
    bad = _item(c, headline_tpl=f"At the recent rate the bank balance lasts about {c['figure_placeholder']}.",
                why_tpl="Money out has been larger than money in.",
                next_step_tpl="List the payments due and the money expected in, week by week.")
    errors = check_submission(_payload([bad], []), [c], max_items=3)
    assert "C-R8" in _checks(errors) and "proactive_rule" in _kinds(errors)
    good = dict(bad, why_tpl="This is a forecast: money out has been larger than money in.")
    assert check_submission(_payload([good], []), [c], max_items=3) == []


@pytest.mark.parametrize("field, text", [
    ("next_step_tpl", "Ask Tivor to build a tracker for these customers."),
    ("why_tpl", "Good software would stop this from happening."),
    ("next_step_tpl", "Automate the reminders to these customers."),
])
def test_p10a_5_selling_words_fail_the_selling_scan(field: str, text: str) -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    errors = check_submission(_payload([_item(a, **{field: text})], [_nc(b)]), [a, b], max_items=3)
    assert "selling_out_of_place" in _kinds(errors) and "C-R7" in _checks(errors)


def test_banned_and_alarm_words_fail_the_wording_scan() -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    for why in ("This is urgent and needs action.", "Our model shows this."):
        errors = check_submission(_payload([_item(a, why_tpl=why)], [_nc(b)]), [a, b], max_items=3)
        assert "wording" in _kinds(errors), why


@pytest.mark.parametrize("why", ["Sales to them rose by 12 points.", "They bought twice as much as anyone else.",
                                 "Half of the money owed is theirs."])
def test_pr11_typed_numbers_and_number_words_fail_the_numeral_scan(why: str) -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    errors = check_submission(_payload([_item(a, why_tpl=why)], [_nc(b)]), [a, b], max_items=3)
    assert "C-R6" in _checks(errors) and "numeral" in _kinds(errors)


def test_pr12_a_placeholder_outside_the_candidates_refs_is_refused() -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    why = "Sales were {{m:revenue_invoiced@FY2021}} back then."
    errors = check_submission(_payload([_item(a, why_tpl=why)], [_nc(b)]), [a, b], max_items=3)
    assert "C-R5" in _checks(errors)
    no_fig = _item(a, headline_tpl="Your largest customer buys a lot from you.")
    assert "C-R5" in _checks(check_submission(_payload([no_fig], [_nc(b)]), [a, b], max_items=3))


def test_every_candidate_is_accounted_for_exactly_once() -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    assert "C-R4" in _checks(check_submission(_payload([_item(a)], []), [a, b], max_items=3))
    assert "C-R4" in _checks(check_submission(_payload([_item(a)], [_nc(a), _nc(b)]), [a, b], max_items=3))


def test_an_unserved_candidate_or_a_changed_figure_is_refused() -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    ghost = _item(a, candidate_id="rr_made_up")
    assert "C-R1" in _checks(check_submission(_payload([ghost], [_nc(a), _nc(b)]), [a, b], max_items=3))
    moved = _item(a, figure_ref="top_customer_share@FY2022",
                  headline_tpl="The share was {{m:top_customer_share@FY2022}}.")
    assert "C-R1" in _checks(check_submission(_payload([moved], [_nc(b)]), [a, b], max_items=3))
    retag = _item(a, tag="VERIFIED")
    assert "C-R1" in _checks(check_submission(_payload([retag], [_nc(b)]), [a, b], max_items=3))


def test_pr08_a_must_show_candidate_left_out_as_not_material_is_refused() -> None:
    from pg.prescribe.radar import check_submission, scan

    (c,) = _by_rule(scan(_ctx(_runway_metrics(), forecasts=[dict(copy.deepcopy(RUNWAY), fields=dict(
        RUNWAY["fields"], **{"middle@M2025-12": "2.5000000000"}))])), "rr_cash_runway")
    assert c["must_show"] is True and c["severity"] == "high"
    assert "C-R3" in _checks(check_submission(_payload([], [_nc(c, "not_material")]), [c], max_items=3))
    assert check_submission(_payload([], [_nc(c, "cannot_follow_proof")]), [c], max_items=3) == []


def test_next_step_starts_with_a_verb_and_proof_includes_a_served_ref() -> None:
    from pg.prescribe.radar import check_submission

    a, b = _served()
    errors = check_submission(_payload([_item(a, next_step_tpl="Payment terms should be agreed.")], [_nc(b)]),
                              [a, b], max_items=3)
    assert "C-R11" in _checks(errors)
    errors = check_submission(_payload([_item(a, owner_role_tpl=" ")], [_nc(b)]), [a, b], max_items=3)
    assert "C-R11" in _checks(errors)
    other = _item(a, proof=[{"kind": "metric", "ref": "contribution_pct@FY2023"}])   # not one of its proof refs
    assert "C-R9" in _checks(check_submission(_payload([other], [_nc(b)]), [a, b], max_items=3))


# --- 3. against the database: candidates, the handler, the listing, the step ----------------------------------

RADAR_METRICS = mb.METRIC_IDS | {"top_customer_share", "top3_customer_share"}


@pytest.fixture()
def storage_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    return tmp_path / "files"


@pytest.fixture()
def metrics_registry(tmp_path: Path, monkeypatch) -> Path:
    from pg.analysis.input_gate import evidence

    from tests.registry_copy import use_real_registry

    path = use_real_registry(tmp_path, monkeypatch)   # the real registry (Task G3)
    return path


def _radar_doc() -> dict:
    extra = (mb.proven("interest_cost", "FY2023", "300.000000"),
             mb.derived("interest_cover", "FY2023", "1.2000000000", ["interest_cost"], "ratio"),
             mb.derived("operating_margin", "FY2023", "0.0400000000", ["revenue_invoiced"], "ratio"),
             mb.derived("top_customer_share", "FY2023", "0.4500000000", ["revenue_invoiced"], "ratio"),
             mb.derived("top3_customer_share", "FY2023", "0.5500000000", ["revenue_invoiced"], "ratio"))
    doc = mb.base_doc(extra_metrics=extra)
    doc["tables"] = {"top_customers": copy.deepcopy(CUSTOMERS)}
    return doc


def _tree(leaves: list[str]) -> dict:
    nodes = [{"node_id": "root", "parent": None, "text": "Why is profit low?", "leaf_ref": None, "metric_gap": "no"}]
    nodes += [{"node_id": f"n{i}", "parent": "root", "text": f"Branch {chr(65 + i)}", "leaf_ref": leaf,
               "metric_gap": "no"} for i, leaf in enumerate(leaves)]
    return nodes


def _analysis(leaves: list[str], cites: list[str]) -> list[dict]:
    return [{"task_id": str(uuid.uuid4()), "area_key": "M1", "payload": {
        "tree": _tree(leaves),
        "findings": [{"finding_id": "f1", "tag": "VERIFIED", "cites": cites,
                      "claim_template_with_placeholders": "Sales were {{m:revenue_invoiced@FY2023}}."}],
        "actions": [], "levers": []}}]


@pytest.fixture()
def step10(monkeypatch):
    """The step-10 hand-over (recorded synthetic analyst_tree.v2 submissions) through its hook."""
    state = {"leaves": ["m:revenue_invoiced"], "cites": ["m:revenue_invoiced@FY2023"]}
    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings",
                        lambda conn, job_id, v: _analysis(state["leaves"], state["cites"]))
    return state


@pytest.fixture()
def world(storage_dir, metrics_registry):
    with connect() as conn:
        w = build_world(conn, _radar_doc())
        files = [r[0] for r in conn.execute("SELECT id FROM files WHERE job_id = %s ORDER BY period_from",
                                            (w.job_id,)).fetchall()]
        for fid, kind in zip(files, ("bank_statement", "sales_register", "bank_statement")):
            conn.execute("UPDATE files SET kind_detected = %s WHERE id = %s", (kind, fid))
        conn.execute("UPDATE jobs SET clock_started_at = now(), files_complete_at = now() WHERE id = %s",
                     (w.job_id,))
    yield w
    with connect() as conn:
        j = (w.job_id,)
        conn.execute("DELETE FROM radar_items WHERE job_id = %s", j)
        conn.execute("DELETE FROM submissions WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", j)
        conn.execute("""DELETE FROM slice_serves WHERE lease_id IN
                        (SELECT l.id FROM leases l JOIN tasks t ON t.id = l.task_id WHERE t.job_id = %s)""", j)
        sessions = [r[0] for r in conn.execute(
            "SELECT DISTINCT l.work_session_id FROM leases l JOIN tasks t ON t.id = l.task_id WHERE t.job_id = %s",
            j).fetchall()]
        conn.execute("DELETE FROM leases WHERE task_id IN (SELECT id FROM tasks WHERE job_id = %s)", j)
        if sessions:
            conn.execute("DELETE FROM work_sessions WHERE id = ANY(%s)", (sessions,))
        conn.execute("DELETE FROM tasks WHERE job_id = %s", j)
        conn.execute("DELETE FROM slices WHERE job_id = %s", j)
        remove_world(conn, w)


def _job_dict(conn, job_id: str) -> dict:
    return engine._job(conn, job_id)


def _step(conn, job_id: str) -> dict:
    engine.start_job(conn, job_id)
    return engine._steps(conn, job_id)["10a"]


def _ctx_for(conn, job_id: str) -> StepCtx:
    """The step row as the engine holds it during a try. The row is set up and committed on its own connection
    first: the analysis input gate decides on a connection of its own and must not wait on this one's writes."""
    with connect() as setup:
        step = _step(setup, job_id)
        if step["started_at"] is None:
            setup.execute("UPDATE job_steps SET started_at = now() - interval '1 second', attempt = 1 WHERE id = %s",
                          (step["id"],))
    job = _job_dict(conn, job_id)
    step = engine._steps(conn, job_id)["10a"]
    return StepCtx(conn, job, step, engine._attempt_tasks(conn, step), job["settings"])


def _post_radar(job_id: str) -> tuple[str, list[dict]]:
    """What the engine does at the start of a try: make_tasks, then post. Returns the radar task and the served
    candidates (as the task's candidates slice holds them)."""
    from services.orchestrator.prescribe.radar_step import RadarStep, served_candidates

    with connect() as conn:
        ctx = _ctx_for(conn, job_id)
        specs = RadarStep().make_tasks(ctx)
        assert [s["kind"] for s in specs] == ["radar"]
        (task_id,) = engine._post(conn, ctx.job, ctx.step, specs)
        return task_id, served_candidates(conn, task_id)


def _accept(conn, task_id: str, payload: dict, flags: tuple[str, ...] = ()) -> None:
    """Record an accepted submission the way the submit pipeline leaves it (lease, served slices, payload)."""
    from pg.storage import put_bytes

    uid = conn.execute("SELECT owner_id FROM jobs j JOIN tasks t ON t.job_id = j.id WHERE t.id = %s",
                       (task_id,)).fetchone()[0]
    ws = conn.execute(
        """INSERT INTO work_sessions (user_id, oauth_client_id, vendor, surface, canary, expires_at)
           VALUES (%s, (SELECT client_id FROM oauth_clients LIMIT 1), 'claude', 'claude_code', %s,
                   now() + interval '1 hour') RETURNING id""", (uid, f"canary-{uuid.uuid4().hex[:6]}")).fetchone()[0]
    lease = conn.execute(
        """INSERT INTO leases (task_id, user_id, vendor, oauth_client_id, work_session_id, work_token_hash, expires_at,
                               ended_at, end_reason)
           VALUES (%s, %s, 'claude', (SELECT client_id FROM oauth_clients LIMIT 1), %s, %s, now() + interval '15 min',
                   now(), 'submitted') RETURNING id""", (task_id, uid, ws, b"x")).fetchone()[0]
    for n, sid in enumerate(conn.execute("SELECT unnest(input_slice_ids) FROM tasks WHERE id = %s",
                                         (task_id,)).fetchall()):
        conn.execute("INSERT INTO slice_serves (lease_id, slice_id, page) VALUES (%s, %s, %s)", (lease, sid[0], n))
    body = json.dumps(payload, sort_keys=True).encode()
    key = f"submissions/{hashlib.sha256(body).hexdigest()}"
    put_bytes(key, body)
    conn.execute(
        """INSERT INTO submissions (task_id, lease_id, attempt, user_id, vendor, payload_r2_key, payload_sha256,
                                    verdict, reasons)
           VALUES (%s, %s, 1, %s, 'claude', %s, %s, 'accepted', %s::jsonb)""",
        (task_id, lease, uid, key, hashlib.sha256(body).digest(), json.dumps([{"flag": f} for f in flags])))
    conn.execute("UPDATE tasks SET status = 'submitted' WHERE id = %s", (task_id,))


def _handle(task_id: str, payload: dict) -> dict:
    from pg.prescribe.radar import handle_radar

    with connect() as conn:
        task = {"id": task_id}
        return handle_radar(conn, task, payload)


def _good_payload(served: list[dict]) -> dict:
    first, *rest = served
    return _payload([_item(first)], [_nc(c) for c in rest])


TESTER_OK = {"checklist": {k: {"verdict": "ok", "note": "Looked at every item."} for k in (
    "not_already_asked", "has_number", "proof_supports", "why_it_matters", "next_step_clear", "forecast_labelled",
    "cap_and_strongest", "plain_words", "no_selling")},
    "findings": [], "verifications": [], "verdict": "pass", "basis": "Every item checked.",
    "model_self_report": "synthetic-test-model", "canaries_seen": []}


def test_candidates_run_the_rules_over_the_locked_model(world, step10) -> None:
    from pg.prescribe.radar import candidates

    with connect() as conn:
        got = candidates(conn, world.job_id, 1)
    assert [c["rule_id"] for c in got] == ["rr_interest_burden", "rr_customer_concentration"] or \
        sorted(c["rule_id"] for c in got) == ["rr_customer_concentration", "rr_interest_burden"]
    burden = next(c for c in got if c["rule_id"] == "rr_interest_burden")
    assert burden["figure_ref"] == "interest_cover@FY2023" and burden["severity"] == "high"
    assert burden["number"]["display"] and burden["number"]["tag"] == "D"
    assert [c["code_rank"] for c in got] == list(range(1, len(got) + 1))


def test_p10a_1_candidates_exclude_what_the_issue_tree_covers(world, step10) -> None:
    from pg.prescribe.radar import candidates

    step10["leaves"] = ["m:revenue_invoiced", "m:interest_cover"]
    with connect() as conn:
        got = candidates(conn, world.job_id, 1)
    assert [c["rule_id"] for c in got] == ["rr_customer_concentration"]
    step10["leaves"], step10["cites"] = ["m:revenue_invoiced"], ["m:top_customer_share@FY2023"]   # a finding cite
    with connect() as conn:
        assert [c["rule_id"] for c in candidates(conn, world.job_id, 1)] == ["rr_interest_burden"]


def test_candidates_need_the_step10_hand_over(world, monkeypatch) -> None:
    from pg.prescribe.radar import candidates

    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", lambda conn, job_id, v: None)
    with connect() as conn, pytest.raises(TivorError) as err:
        candidates(conn, world.job_id, 1)
    assert err.value.reason == "INPUTS_NOT_READY"


def test_real_clients_are_refused_while_the_rules_are_a_draft(world, step10, monkeypatch, tmp_path) -> None:
    from pg.prescribe import radar
    from pg.prescribe.radar import candidates

    _plant_draft(monkeypatch, tmp_path, radar, "RULES_FILE")

    with connect() as conn:
        conn.execute("UPDATE clients SET is_synthetic = false WHERE id = %s", (world.client_id,))
    with connect() as conn, pytest.raises(TivorError) as err:
        candidates(conn, world.job_id, 1)
    assert err.value.reason == "REFUSED_PREFLIGHT" and "radar_rules" in err.value.message


def test_make_tasks_posts_the_radar_task_with_the_candidates_slice(world, step10) -> None:
    task_id, served = _post_radar(world.job_id)
    with connect() as conn:
        row = conn.execute(
            """SELECT kind, role_class, model_tier::text, schema_id, schema_version, prompt_id, sub_step, t.efm_version,
                      cardinality(input_slice_ids)
               FROM tasks t JOIN job_steps s ON s.id = t.job_step_id WHERE t.id = %s""", (task_id,)).fetchone()
        routes = {r[0] for r in conn.execute(
            "SELECT s.route::text FROM slices s JOIN tasks t ON s.id = ANY(t.input_slice_ids) WHERE t.id = %s",
            (task_id,)).fetchall()}
    assert row == ("radar", "worker", "judgment", "radar", "v1", "radar", "a", 1, 3)
    assert routes == {"fact_sheet", "blind"}
    assert {c["rule_id"] for c in served} == {"rr_interest_burden", "rr_customer_concentration"}


def test_the_handler_stores_items_as_proposed(world, step10) -> None:
    from pg.prescribe.radar import list_items

    task_id, served = _post_radar(world.job_id)
    got = _handle(task_id, _good_payload(served))
    assert got["radar"]["items_stored"] == 1 and got["radar"]["status"] == "proposed"
    with connect() as conn:
        rows = conn.execute("""SELECT candidate_id, rank, status, proof_confirmed, tag, is_forecast, created_by_task
                               FROM radar_items WHERE job_id = %s""", (world.job_id,)).fetchall()
        assert [(r[1], r[2], r[3], r[5], str(r[6])) for r in rows] == [(1, "draft", True, False, task_id)]
        assert list_items(conn, world.job_id, include_proposed=False) == []
        (item,) = list_items(conn, world.job_id, include_proposed=True)
    assert item["status"] == "proposed" and item["candidate_id"] == served[0]["candidate_id"]
    assert item["figure"]["display"] and item["figure"]["tag"] in ("V", "D")
    assert "{{" not in item["headline"] and item["figure"]["display"] in item["headline"]
    assert item["proof"] and all(p["display"] for p in item["proof"])
    assert item["next"] and item["who"] == "the owner"


def test_p10a_2_an_item_whose_proof_code_cannot_confirm_is_refused(world, step10) -> None:
    task_id, served = _post_radar(world.job_id)
    payload = _good_payload(served)
    payload["items"][0]["proof"].append({"kind": "metric", "ref": "interest_cover@FY2019"})
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert err.value.reason == "EVIDENCE_UNCONFIRMED"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM radar_items WHERE job_id = %s", (world.job_id,)).fetchone()[0] == 0


def test_the_handler_refuses_a_failed_check_and_stores_nothing(world, step10) -> None:
    task_id, served = _post_radar(world.job_id)
    payload = _good_payload(served)
    payload["items"][0]["next_step_tpl"] = "Ask Tivor to build software for this."
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert err.value.reason == "SCHEMA"
    assert "selling_out_of_place" in {e["kind"] for e in err.value.details["field_errors"]}
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM radar_items WHERE job_id = %s", (world.job_id,)).fetchone()[0] == 0


def test_the_cap_comes_from_the_jobs_setting(world, step10) -> None:
    with connect() as conn:
        conn.execute("""UPDATE jobs SET settings_snapshot = '{"radar_max_items": 1}'::jsonb WHERE id = %s""",
                     (world.job_id,))
    task_id, served = _post_radar(world.job_id)
    payload = _payload([_item(c) for c in served], [])
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-R2" in {e["check"] for e in err.value.details["field_errors"]}


def test_the_handler_also_takes_the_submit_pipelines_context(world, step10) -> None:
    """The generic pipeline calls handler(conn, ctx) with ctx.task and ctx.payload (services/mcp/submit.py)."""
    from types import SimpleNamespace

    from pg.prescribe.radar import handle_radar

    task_id, served = _post_radar(world.job_id)
    with connect() as conn:
        got = handle_radar(conn, SimpleNamespace(task={"id": task_id}, payload=_good_payload(served)))
    assert got["radar"]["items_stored"] == 1


def _run_to_tester(world) -> tuple[str, str, list[dict]]:
    from services.orchestrator.prescribe.radar_step import RadarStep

    task_id, served = _post_radar(world.job_id)
    payload = _good_payload(served)
    _handle(task_id, payload)
    with connect() as conn:
        _accept(conn, task_id, payload)
        ctx = _ctx_for(conn, world.job_id)
        specs = RadarStep().followups(ctx)
        assert [s["kind"] for s in specs] == ["radar_test"]
        (tester,) = engine._post(conn, ctx.job, ctx.step, specs)
    return task_id, tester, served


def test_the_tester_is_posted_on_a_different_route_in_a_fresh_session(world, step10) -> None:
    """PR-19: radar_test is a tester on the rendered_text route, never records_of, in a session that is not the
    radar worker's; it is never given the worker's basis or reasons for leaving candidates out."""
    from services.orchestrator.queue.slices import read_slice

    worker, tester, served = _run_to_tester(world)
    with connect() as conn:
        row = conn.execute(
            """SELECT role_class, model_tier::text, schema_id, route_required::text[], route_forbidden::text[],
                      differ_session_from::text[], input_slice_ids::text[] FROM tasks WHERE id = %s""",
            (tester,)).fetchone()
        texts = [read_slice(conn, s) for s in row[6]]
    assert row[:6] == ("tester", "standard", "test_findings", ["rendered_text"], ["records_of"], [worker])
    assert {meta["route"] for meta, _ in texts} == {"rendered_text"}
    body = " ".join(text for _, text in texts)
    assert "Chose by the size of the effect on cash." not in body          # the worker's basis
    assert "The other item matters more now." not in body                  # its reasons for leaving out
    assert "{{m:" not in body                                              # numbers filled in by code
    for c in served:
        assert c["candidate_id"] in body


def test_g10a_passes_and_shows_the_items(world, step10) -> None:
    from pg.prescribe.radar import list_items
    from services.orchestrator.prescribe.radar_step import RadarStep

    worker, tester, served = _run_to_tester(world)
    with connect() as conn:
        _accept(conn, tester, TESTER_OK)
        ctx = _ctx_for(conn, world.job_id)
        assert RadarStep().followups(ctx) == []
        result = RadarStep().gate(ctx)
        assert result.outcome == "passed", result.checks
        ids = {c["check_id"] for c in result.checks}
        assert {"code_checks", "tester", "evidence"} <= ids
        evidence = next(c for c in result.checks if c["check_id"] == "evidence")["note"]
        assert "candidates" in evidence and "chosen" in evidence
        status = conn.execute("SELECT status, tester_task::text FROM radar_items WHERE job_id = %s",
                              (world.job_id,)).fetchall()
        assert status == [("shown", tester)]
        (item,) = list_items(conn, world.job_id, include_proposed=False)
    assert item["status"] == "shown"


def test_g10a_fails_on_a_blocking_tester_finding(world, step10) -> None:
    from services.orchestrator.prescribe.radar_step import RadarStep

    worker, tester, served = _run_to_tester(world)
    found = copy.deepcopy(TESTER_OK)
    found["checklist"]["cap_and_strongest"] = {"verdict": "problem", "note": "A stronger candidate was left out."}
    found["findings"] = [{"finding_id": "t1", "severity": "blocking", "kind": "proactive_rule",
                          "text": f"Candidate {served[-1]['candidate_id']} is stronger than the chosen item."}]
    with connect() as conn:
        _accept(conn, tester, found)
        result = RadarStep().gate(_ctx_for(conn, world.job_id))
        assert result.outcome == "failed"
        assert any(not c["pass"] for c in result.checks)
        assert conn.execute("SELECT status FROM radar_items WHERE job_id = %s", (world.job_id,)).fetchone()[0] == "draft"


def test_g10a_fails_when_the_owner_checks_did_not_run(world, step10) -> None:
    from services.orchestrator.prescribe.radar_step import RadarStep

    worker, tester, served = _run_to_tester(world)
    with connect() as conn:
        conn.execute("""UPDATE submissions SET reasons = '[{"flag": "owner_checks_not_built"}]'::jsonb
                        WHERE task_id = %s""", (worker,))
        _accept(conn, tester, TESTER_OK)
        result = RadarStep().gate(_ctx_for(conn, world.job_id))
    assert result.outcome == "failed"


def test_the_radar_gate_scans_inside_the_engine_tick_after_its_audit_write(world, step10) -> None:
    """Regression (job ee51a62d, 2026-11-30): the engine's tick writes the audit log before it runs a gate, and the
    radar's scan then refused (TRANSACTION_ORDER), so step 10a stood blocked. It now decides inside the tick's
    transaction, as solutions.prepare does."""
    from pg.audit import append, holds_chain_lock
    from services.orchestrator.prescribe.radar_step import RadarStep

    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        append(conn, actor_kind="code", channel="code", action="step.working", outcome="ok", job_id=world.job_id,
               client_id=world.client_id, reason="step 10a")
        assert holds_chain_lock(conn)
        result = RadarStep().gate(ctx)
    assert result.outcome == "blocked" and result.note.startswith("the radar candidates are ready"), result.note


def test_a_blocked_note_is_cleared_once_the_step_is_skipped(world, step10) -> None:
    """A step that was blocked and is then skipped (or passes) no longer reports as blocked in the job status."""
    from services.orchestrator.prescribe.radar_step import RadarStep

    with connect() as conn:
        _step(conn, world.job_id)
        conn.execute("""UPDATE job_steps SET status = 'working', escalation_note = 'blocked: an earlier reason'
                        WHERE job_id = %s AND step_no = 10 AND sub_step = 'a'""", (world.job_id,))
    with connect() as conn:
        job = _job_dict(conn, world.job_id)
        job["settings"] = {**job["settings"], "radar_enabled": False}
        steps = engine._steps(conn, world.job_id)
        assert engine._evaluate(conn, job, steps, steps["10a"], RadarStep())
        row = conn.execute("""SELECT status::text, skip_reason, escalation_note FROM job_steps
                              WHERE job_id = %s AND step_no = 10 AND sub_step = 'a'""", (world.job_id,)).fetchone()
        assert row == ("skipped", "radar_off", None)
        assert not [b for b in engine.status(conn, world.job_id)["blocked"] if b["step"] == "10a"]


def test_p10a_6_radar_switched_off_is_skipped(world, step10) -> None:
    from services.orchestrator.prescribe.radar_step import RadarStep

    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        ctx.settings = {"radar_enabled": False}
        assert RadarStep().make_tasks(ctx) == []
        result = RadarStep().gate(ctx)
    assert (result.outcome, result.note) == ("skipped", "radar_off")


def test_pr37_nothing_fired_skips_the_step_with_no_candidates(world, step10) -> None:
    from services.orchestrator.prescribe.radar_step import RadarStep

    step10["leaves"] = ["m:interest_cover", "m:top_customer_share"]
    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        assert RadarStep().make_tasks(ctx) == []
        result = RadarStep().gate(ctx)
    assert (result.outcome, result.note) == ("skipped", "no_candidates")


def test_a_real_client_with_draft_rules_waits_blocked_and_says_why(world, step10, monkeypatch, tmp_path) -> None:
    from pg.prescribe import radar
    from services.orchestrator.prescribe.radar_step import RadarStep

    _plant_draft(monkeypatch, tmp_path, radar, "RULES_FILE")

    with connect() as conn:
        conn.execute("UPDATE clients SET is_synthetic = false WHERE id = %s", (world.client_id,))
    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        assert RadarStep().make_tasks(ctx) == []
        result = RadarStep().gate(ctx)
    assert result.outcome == "blocked" and "draft" in result.note


def test_without_the_step10_part_the_step_waits_and_names_it(monkeypatch) -> None:
    from services.orchestrator.prescribe.radar_step import RadarStep

    monkeypatch.setitem(hooks.HOOKS, "step10_findings",
                        ("pg.analysis._not_built_step10", "step10_findings", hooks.HOOKS["step10_findings"][2]))
    monkeypatch.delitem(hooks.OVERRIDES, "step10_findings", raising=False)
    ctx = StepCtx(conn=None, job={"id": "job", "settings": {}}, step={"key": "10a"}, tasks=[], settings={})
    assert RadarStep().make_tasks(ctx) == []
    result = RadarStep().gate(ctx)
    assert result.outcome == "blocked" and hooks.missing("step10_findings") in result.note


def test_money_and_ratios_stay_decimal_in_the_stored_proof(world, step10) -> None:
    task_id, served = _post_radar(world.job_id)
    _handle(task_id, _good_payload(served))
    with connect() as conn:
        proof = json.loads(bytes(conn.execute("SELECT proof_enc FROM radar_items WHERE job_id = %s",
                                              (world.job_id,)).fetchone()[0]))
    assert proof["items"] and all(p["confirmed"] for p in proof["items"])
    assert isinstance(proof["figure_value"], str) and Decimal(proof["figure_value"])
    assert proof["strength"] in ("strong", "moderate", "weak")


def _plant_draft(monkeypatch, tmp_path, module, attr: str) -> None:
    """The real registry file is approved (owner, 2026-11-27); this copy says draft, so the refusal can be shown."""
    src = getattr(module, attr)
    text = src.read_text(encoding="utf-8")
    assert re.search(r"(?m)^status: approved", text)
    draft = tmp_path / src.name
    draft.write_text(re.sub(r"(?m)^status: approved", "status: draft", text, count=1), encoding="utf-8")
    monkeypatch.setattr(module, attr, draft)


# --- found in the 0-10 job run (2026-11-30): the locked model's own layouts ---------------------------------------

def test_a_party_table_in_the_models_own_layout_is_read() -> None:
    """The locked model keeps top_customers per period ({"FY2023": [{"key": ..., "share": ...}], "ALL": [...]})
    with the party in `key`; the radar read only {"rows": [...]} with `party_key`, so the rule never ran. The
    latest fiscal year's rows are read and its first row is the top party."""
    from pg.prescribe.radar import scan

    rows = [{"key": f"PK-00{n}", "revenue_invoiced": "100.000000", "share": "0.1000000000"} for n in range(31, 37)]
    table = {"FY2022": [dict(r, key="PK-0099") for r in rows], "FY2023": rows, "ALL": rows[:1]}
    got = _by_rule(scan(_ctx(_concentration("0.4500000000"), tables={"top_customers": table})),
                   "rr_customer_concentration")
    assert [c["subject"] for c in got] == [{"kind": "party", "key": "PK-0031"}]


def test_quarters_declared_after_the_files_end_do_not_stop_a_run() -> None:
    """The model declares the quarters after the files end with no figure (not measurable); counting back from
    those, the radar found no quarters in a row. A run now ends at the last quarter with a figure."""
    from pg.prescribe.radar import scan

    empty = [dict(_m("days_receivable", p, "0", "count"), value=None, status="not_measurable", tag=None)
             for p in ("FY2024Q1", "FY2024Q2")]
    got = _by_rule(scan(_ctx(_dso(("40", "43", "46", "50")) + empty)), "rr_dso_drift")
    assert [c["figure_ref"] for c in got] == ["days_receivable@FY2023Q4"]
