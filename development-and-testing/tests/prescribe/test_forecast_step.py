"""Prescribe P4-b: sub-step 10c "What's coming", the AI part (04 step 10c, 10c-2, 10c-3, P10c-2..6; 15-FORECAST-TEAM
§6, §7, §10; CLAUDE.md §9.2 items 107, 128, 132; W1-W3, W13, N2, N11).

The compute part (10c-1, pg.prescribe.forecast.compute, built in P4-a) is not called here: each test writes synthetic
`forecasts` and `forecast_backtests` rows directly (exact decimal strings, the interface between the two parts), and
code finds the impacts (registry/forecast_rules.yaml impact_rules, on the error replays) and the actions now (with
their registered effects). One integration test runs the real compute when it exists.

Tests: P10c-2 (C-F1), P10c-3 (cap), P10c-4 (must show), P10c-5 (selling scan), P10c-6 (setting off); FC-22, FC-24,
FC-25 (effects at Expected and Cautious), FC-26 (code's order), FC-27 (proof), FC-28, FC-29 (strength cap), FC-30
(caps, held back never shown); plus no typed numbers, at most three actions per impact, forecast items always
labelled as forecasts with tag A, the tester on a different route in a fresh session, and gate G10c.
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

PROOF = [{"kind": "metric", "ref": "revenue_invoiced@FY2023"}]


# --- pure parts: likelihood words, severity, order statistics (FC-24) ------------------------------------------------

@pytest.mark.parametrize("share, windows, word", [
    ("0.6", 8, "likely"), ("0.59", 8, "possible"), ("0.25", 8, "possible"), ("0.24", 8, "unlikely"),
    ("0.08", 8, "unlikely"), ("0.07", 8, "hidden"), ("0.9", 1, "not_given"), ("0.07", 1, "hidden"),
])
def test_fc24_likelihood_words_and_windows(share: str, windows: int, word: str) -> None:
    from pg.prescribe.forecast_impacts import likelihood

    assert likelihood(Decimal(share), windows) == word


@pytest.mark.parametrize("word, windows, size, earliest, expected", [
    ("unlikely", 8, "1000", 1, "low"),             # an Unlikely impact with a large size is "Good to know"
    ("likely", 8, "15", 1, "medium"),              # below twice materiality: Keep an eye on it
    ("likely", 8, "9", 1, None),                   # below materiality: not raised (listed for the team)
    ("likely", 8, "30", 1, "high"),                # at least twice materiality, soon: Act soon
    ("likely", 8, "30", 5, "medium"),              # Act soon whose earliest period is too far ahead
    ("likely", 3, "30", 1, "medium"),              # fewer than four independent windows caps it
    ("not_given", 1, "30", 1, "medium"),           # no word: at most Keep an eye on it
    ("hidden", 8, "30", 1, None),
])
def test_fc24_severity_steps_in_order(word: str, windows: int, size: str, earliest: int, expected) -> None:
    from pg.prescribe.forecast_impacts import severity

    got = severity(word, windows, Decimal(size), Decimal("10"), earliest, "month")
    assert got == expected


@pytest.mark.parametrize("source,reason", [
    ({"kind": "benchmark", "ref": "docs/81 item", "text": "a cited range"}, None),
    ({"kind": "tivor_default", "text": "our default", "planned_kind": "own_history"}, None),
    ({"kind": "own_history", "text": "this client's past"}, "own history"),
    ({"kind": "playbook_target", "text": "the date in the action"}, "playbook"),
    ({"kind": "tivor_default"}, "text"),
    ({"kind": "a_guess", "text": "x"}, "kind"),
    (None, "no source"),
])
def test_owner_4b_a_lever_says_only_what_code_really_uses(source, reason) -> None:
    """Owner answer 4b (2026-11-27): code uses the file's fixed presets, so a lever may not claim to come from the
    client's own history or the playbook's target until code works that value out (N11). Such a lever is not served,
    with the reason; a Tivor default says so (tag A)."""
    from pg.prescribe.forecast_impacts import lever_source_problem

    got = lever_source_problem("share", {"source": source} if source is not None else {})
    assert (got is None) if reason is None else (got is not None and reason in got), got


def test_owner_4b_every_action_lever_in_the_registry_is_a_benchmark_or_a_tivor_default() -> None:
    from pg.prescribe.forecast_impacts import lever_source_problem, load_rules

    rules = load_rules()
    bad = [(a["id"], lid, lever_source_problem(lid, lv)) for a in rules["actions"]
           for lid, lv in (a.get("levers") or {}).items() if lever_source_problem(lid, lv)]
    assert bad == []
    planned = {lv["source"].get("planned_kind") for a in rules["actions"] for lv in (a.get("levers") or {}).values()}
    assert planned <= {None, "own_history", "playbook_target"}


def test_fc10_order_statistics_of_a_range() -> None:
    from pg.prescribe.forecast_impacts import order_stats

    twelve = [Decimal(x) for x in range(12, 0, -1)]
    assert order_stats(twelve) == (Decimal(1), Decimal(6), Decimal(12))
    nineteen = [Decimal(x) for x in range(1, 20)]
    assert order_stats(nineteen) == (Decimal(2), Decimal(10), Decimal(18))


# --- the world: a synthetic job with forecasts written by "compute" -------------------------------------------------

FC_METRICS = mb.METRIC_IDS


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


def _analysis() -> list[dict]:
    tree = [{"node_id": "root", "parent": None, "text": "Why is cash short?", "leaf_ref": None, "metric_gap": "no"},
            {"node_id": "n1", "parent": "root", "text": "Customers pay late", "leaf_ref": "m:revenue_invoiced",
             "metric_gap": "no"}]
    return [{"task_id": str(uuid.uuid4()), "area_key": "M1", "payload": {
        "tree": tree,
        "findings": [{"finding_id": "f1", "tag": "VERIFIED", "cites": ["m:revenue_invoiced@FY2023"],
                      "claim_template_with_placeholders": "Sales were {{m:revenue_invoiced@FY2023}}."}],
        "actions": [{"action_id": "a1", "owner_role": "the owner", "target_metric": "revenue_invoiced",
                     "by": "next_month_end"}],
        "levers": []}}]


@pytest.fixture()
def step10(monkeypatch):
    monkeypatch.setitem(hooks.OVERRIDES, "step10_findings", lambda conn, job_id, v: _analysis())


@pytest.fixture()
def world(storage_dir, metrics_registry):
    with connect() as conn:
        w = build_world(conn, mb.base_doc())
        files = [r[0] for r in conn.execute("SELECT id FROM files WHERE job_id = %s ORDER BY period_from",
                                            (w.job_id,)).fetchall()]
        for fid, kind in zip(files, ("bank_statement", "sales_register", "bank_statement")):
            conn.execute("UPDATE files SET kind_detected = %s WHERE id = %s", (kind, fid))
        conn.execute("UPDATE jobs SET clock_started_at = now(), files_complete_at = now() WHERE id = %s",
                     (w.job_id,))
    yield w
    with connect() as conn:
        j = (w.job_id,)
        conn.execute("DELETE FROM forecast_actions WHERE impact_id IN (SELECT id FROM forecast_impacts WHERE job_id = %s)",
                     j)
        conn.execute("DELETE FROM forecast_impacts WHERE job_id = %s", j)
        conn.execute("""DELETE FROM recommendation_evidence WHERE rec_id IN
                        (SELECT id FROM recommendations WHERE job_id = %s)""", j)
        conn.execute("DELETE FROM recommendations WHERE job_id = %s", j)
        conn.execute("DELETE FROM forecast_backtests WHERE forecast_id IN (SELECT id FROM forecasts WHERE job_id = %s)",
                     j)
        conn.execute("DELETE FROM forecasts WHERE job_id = %s", j)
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


def _periods(grain: str, n: int) -> list[str]:
    if grain == "week":
        return [f"W2024-{i:02d}" for i in range(1, n + 1)]
    if grain == "quarter":
        return [f"FY2024Q{i}" for i in range(1, n + 1)]
    return [f"M2024-{i:02d}" for i in range(1, n + 1)]


def _flat(n: int, value: str) -> list[str]:
    return [value] * n


def _dip(n: int, at: int, low: str, base: str) -> list[str]:
    """A path that sits at `base` and dips to `low` from period `at` (1-based) onward."""
    return [base if i + 1 < at else low for i in range(n)]


def _insert(conn, w, series_id: str, grain: str, replays: list[list[str]], *, middle: list[str] | None = None,
            bindings: dict | None = None, windows: int = 8, status: str = "forecast", subject_key: str = "") -> str:
    n = len(replays[0]) if replays else 6
    periods = _periods(grain, n)
    middle = middle or (replays[0] if replays else [])
    points = [{"period": p, "low": m, "middle": m, "high": m, "rough": False} for p, m in zip(periods, middle)]
    sha = hashlib.sha256(f"{series_id}{subject_key}".encode()).hexdigest()
    forecast = status == "forecast"
    fid = str(conn.execute(
        """INSERT INTO forecasts (job_id, client_id, efm_version, registry_sha, series_id, subject_key, grain, status,
                                  method, params, basis_from, basis_to, horizon, points_enc, track_h1_held,
                                  track_h1_tested, track_far_held, track_far_tested, track_by_h, typical_miss,
                                  cant_reason, fix_needed_enc, engine_a_sha, engine_b_sha)
           VALUES (%s, %s, 1, 'reg-test', %s, %s, %s, %s, %s, %s::jsonb, 'M2021-01', 'M2023-12', %s, %s, %s, %s,
                   %s, %s, %s::jsonb, %s, %s, %s, %s, %s) RETURNING id""",
        (w.job_id, w.client_id, series_id, subject_key, grain, status, "naive" if forecast else None,
         json.dumps({"bindings": bindings or {}}), n if forecast else None,
         json.dumps(points).encode() if forecast else None, 38 if forecast else None, 46 if forecast else None,
         23 if forecast else None, 34 if forecast else None,
         json.dumps({str(h): ["9", "12"] for h in range(1, n + 1)}) if forecast else None,
         "1.5" if forecast else None, None if forecast else "patchy",
         None if forecast else b"twelve more months of bank statements", sha, sha)).fetchone()[0])
    if forecast:
        conn.execute(
            """INSERT INTO forecast_backtests (forecast_id, client_id, method, eligible, chosen, origins, detail_enc,
                                               replays_enc)
               VALUES (%s, %s, 'naive', true, true, 24, %s, %s)""",
            (fid, w.client_id, b"{}", json.dumps({          # the replays block as P4-a's compute writes it
                "window": str(n), "count": str(len(replays)), "windows": str(windows),
                "origins": [str(i) for i in range(len(replays))], "paths": replays}).encode()))
    return fid


CASH_BINDINGS = {"fixed_monthly": "1000", "loan_monthly": "200", "pending": "5000", "extra_purchase": "3000",
                 "push_week": "3", "overdue_top": "4000", "bills_in_window": "2000", "event_amount": "1000",
                 "event_week": "4"}


def _write_forecasts(conn, w) -> dict[str, str]:
    """Five series that fire five impacts (two must show), and one series code could not forecast."""
    ids = {}
    # weekly money available: floor = 1200*12/365*14; six of ten replays dip far below it from week two
    ids["cash_w"] = _insert(conn, w, "fc_cash_available_w", "week",
                            [_dip(13, 2, "-400", "5000")] * 6 + [_flat(13, "5000")] * 4, bindings=CASH_BINDINGS)
    # month-end balance: seven of ten replays go below zero in the first month
    ids["cash_m"] = _insert(conn, w, "fc_cash_m", "month",
                            [_dip(6, 1, "-800", "4000")] * 7 + [_flat(6, "4000")] * 3, bindings=CASH_BINDINGS)
    # the largest customer's share: half the replays reach the limit in the first quarter
    ids["share_q"] = _insert(conn, w, "fc_top_customer_share_q", "quarter",
                             [_flat(2, "0.4500000000")] * 5 + [_flat(2, "0.3000000000")] * 5)
    # sales: three of ten replays come in below last year's same months
    ids["revenue_m"] = _insert(conn, w, "fc_revenue_m", "month",
                               [_flat(6, "8000")] * 3 + [_flat(6, "11000")] * 7,
                               bindings={"same_months_last_year": "60000", "fixed_monthly": "1000",
                                         "loan_monthly": "200"})
    # days to collect: one of ten replays goes past the latest + margin
    ids["days_m"] = _insert(conn, w, "fc_days_receivable_m", "month",
                            [_dip(6, 2, "80", "40")] + [_flat(6, "40")] * 9,
                            bindings={"days_receivable_latest": "45", "fixed_monthly": "1000", "loan_monthly": "200",
                                      "daily_sales": "100", "overdue_top": "4000"})
    ids["margin_cant"] = _insert(conn, w, "fc_margin_pct_m", "month", [], status="cant_forecast")
    return ids


@pytest.fixture()
def forecasts(world) -> dict[str, str]:
    with connect() as conn:
        return _write_forecasts(conn, world)


def _ctx_for(conn, job_id: str) -> StepCtx:
    with connect() as setup:
        engine.start_job(setup, job_id)
        step = engine._steps(setup, job_id)["10c"]
        if step["started_at"] is None:
            setup.execute("UPDATE job_steps SET started_at = now() - interval '1 second', attempt = 1 WHERE id = %s",
                          (step["id"],))
    job = engine._job(conn, job_id)
    step = engine._steps(conn, job_id)["10c"]
    return StepCtx(conn, job, step, engine._attempt_tasks(conn, step), job["settings"])


def _post(job_id: str) -> tuple[str, dict]:
    from services.orchestrator.prescribe.forecast_step import ForecastStep, served_block

    with connect() as conn:
        ctx = _ctx_for(conn, job_id)
        specs = ForecastStep().make_tasks(ctx)
        assert [s["kind"] for s in specs] == ["forecast_write"]
        (task_id,) = engine._post(conn, ctx.job, ctx.step, specs)
        return task_id, served_block(conn, task_id)


def _accept(conn, task_id: str, payload: dict, flags: tuple[str, ...] = ()) -> None:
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
    from pg.prescribe.forecast_impacts import handle_forecast_write

    with connect() as conn:
        return handle_forecast_write(conn, {"id": task_id}, payload)


def _rec(strength: str = "moderate") -> dict:
    return {"recommended_option_key": "act_now", "strength": strength,
            "reasoning_tpl": "This brings money in before the low weeks of the forecast.",
            "evidence": copy.deepcopy(PROOF), "counter_evidence_tpl": "A large customer may still pay late.",
            "would_change_if_tpl": "Customers pay inside their terms."}


def _impact_item(c: dict, n_actions: int = 2) -> dict:
    iid = c["impact_id"]
    return {"impact_id": iid, "rule_id": c["rule_id"],
            "headline_tpl": f"Money may run short around {{{{fi:{iid}.when}}}} (forecast).",
            "why_tpl": "This forecast comes from your own records and the payments already scheduled.",
            "tag": "ASSUMPTION", "proof": copy.deepcopy(PROOF),
            "actions": [{"action_key": a["action_key"], "text_tpl": "Chase the customers who owe you the most.",
                         "owner_role_tpl": "the owner", "recommendation": _rec()}
                        for a in c["actions"][:n_actions]],
            "also_helps": []}


def _payload(block: dict, chosen: int = 3, n_actions: int = 2) -> dict:
    cands = block["candidates"]
    items = [_impact_item(c, n_actions) for c in cands[:chosen]]
    nca = [{"action_key": a["action_key"], "reason": "weaker", "note_tpl": "Helps less than the ones above."}
           for c in cands[:chosen] for a in c["actions"][n_actions:]]
    nci = [{"impact_id": c["impact_id"], "reason": "weaker", "note_tpl": "Smaller and less likely than the others."}
           for c in cands[chosen:]]
    return {"impacts": items, "not_chosen_impacts": nci, "not_chosen_actions": nca, "claims": [],
            "basis": "Chose by severity and how likely.", "model_self_report": "synthetic-test-model",
            "canaries_seen": []}


def _checks(err: TivorError) -> set[str]:
    return {e["check"] for e in (err.details or {}).get("field_errors") or []}


# --- candidates (code) -------------------------------------------------------------------------------------------

def test_fc22_impacts_come_only_from_the_rules_on_the_replays(world, step10, forecasts) -> None:
    from pg.prescribe.forecast_impacts import prepare_job

    with connect() as conn:
        block = prepare_job(conn, world.job_id, 1)
    by_rule = {c["rule_id"]: c for c in block["candidates"]}
    assert set(by_rule) == {"fi_cash_below_floor", "fi_cash_below_zero", "fi_concentration_rising",
                            "fi_revenue_drop", "fi_collections_slowdown"}
    cash = by_rule["fi_cash_below_zero"]
    assert (cash["hits"], cash["replays"], cash["windows"]) == (7, 10, 8)
    assert cash["likelihood_word"] == "likely" and cash["severity"] == "high" and cash["must_show"] is True
    assert cash["when"] == "M2024-01" and cash["forecast_id"] == forecasts["cash_m"]
    assert by_rule["fi_concentration_rising"]["must_show"] is False
    assert by_rule["fi_collections_slowdown"]["likelihood_word"] == "unlikely"
    assert by_rule["fi_collections_slowdown"]["severity"] == "low"
    assert [c["code_rank"] for c in block["candidates"]] == list(range(1, 6))
    assert block["candidates"][0]["rule_id"] == "fi_cash_below_zero"          # Act soon, most likely first
    assert all(c["tag"] == "A" and c["is_forecast"] is True for c in block["candidates"])
    assert forecasts["margin_cant"] not in {c["forecast_id"] for c in block["candidates"]}
    with connect() as conn:
        rows = conn.execute("SELECT status, count(*) FROM forecast_impacts WHERE job_id = %s GROUP BY status",
                            (world.job_id,)).fetchall()
    assert rows == [("candidate", 5)]


def test_fc25_actions_have_registered_effects_at_expected_and_cautious(world, step10, forecasts) -> None:
    from pg.prescribe.forecast_impacts import prepare_job

    with connect() as conn:
        block = prepare_job(conn, world.job_id, 1)
    floor = next(c for c in block["candidates"] if c["rule_id"] == "fi_cash_below_floor")
    ids = [a["action_id"] for a in floor["actions"]]
    assert set(ids) == {"fa_claim_pending_money", "fa_split_purchase_order", "fa_chase_largest_debtors",
                        "fa_agree_supplier_dates"}       # payment plan needs a party, one-off move an event label
    skipped = {(x["action_id"], x["reason"]) for x in block["stats"]["actions_not_served"]
               if x["impact_id"] == floor["impact_id"]}
    assert ("fa_customer_payment_plan", "needs a customer as the subject") in skipped
    assert ("fa_move_one_off_payment", "needs a dated known event with its label") in skipped
    assert [a["code_rank"] for a in floor["actions"]] == list(range(1, len(ids) + 1))
    for a in floor["actions"]:
        assert a["action_key"] == f"{floor['impact_id']}:{a['action_id']}"
        for preset in ("expected", "cautious"):
            eff = a["effects"][preset]
            assert set(eff) >= {"hits", "word", "gain"} and isinstance(eff["hits"], int)
            assert isinstance(eff["gain"], str)
        assert a["effects"]["cautious"]["hits"] >= a["effects"]["expected"]["hits"]
    hits = [a["effects"]["expected"]["hits"] for a in floor["actions"]]
    assert hits == sorted(hits)                                                # fewer hits first (15 §7.4)
    assert "software" not in json.dumps(block).lower()


def test_make_tasks_waits_blocked_until_compute_wrote_forecasts(world, step10) -> None:
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        assert ForecastStep().make_tasks(ctx) == []
        result = ForecastStep().gate(ctx)
    assert result.outcome == "blocked" and "forecast" in result.note and "compute" in result.note


def test_make_tasks_posts_forecast_write_once_forecasts_exist(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    with connect() as conn:
        row = conn.execute(
            """SELECT kind, role_class, model_tier::text, schema_id, schema_version, prompt_id, sub_step, t.efm_version
               FROM tasks t JOIN job_steps s ON s.id = t.job_step_id WHERE t.id = %s""", (task_id,)).fetchone()
        routes = {r[0] for r in conn.execute(
            "SELECT s.route::text FROM slices s JOIN tasks t ON s.id = ANY(t.input_slice_ids) WHERE t.id = %s",
            (task_id,)).fetchall()}
    assert row == ("forecast_write", "worker", "judgment", "forecast_write", "v1", "forecast_write", "c", 1)
    assert {"fact_sheet", "rendered_text"} <= routes
    assert block["max_impacts"] == 3 and block["max_actions_per_impact"] == 3 and len(block["candidates"]) == 5


# --- the submit checks C-F1..C-F10 -----------------------------------------------------------------------------------

def test_a_good_submission_is_stored_as_proposed(world, step10, forecasts) -> None:
    from pg.prescribe.forecast_impacts import list_whats_coming

    task_id, block = _post(world.job_id)
    got = _handle(task_id, _payload(block))
    assert got["forecast"]["status"] == "proposed" and got["forecast"]["impacts_stored"] == 3
    with connect() as conn:
        rows = conn.execute("""SELECT rule_id, status, display_order, not_chosen_reason FROM forecast_impacts
                               WHERE job_id = %s ORDER BY code_rank""", (world.job_id,)).fetchall()
        assert [r[1] for r in rows] == ["proposed"] * 3 + ["held_back"] * 2
        assert [r[2] for r in rows[:3]] == [1, 2, 3] and rows[3][3] == "weaker"
        assert list_whats_coming(conn, world.job_id) == []                     # nothing shown before G10c
        proposed = list_whats_coming(conn, world.job_id, include_proposed=True)
    assert len(proposed) == 3
    for item in proposed:
        assert item["forecast"] is True and item["tag"] == "A" and item["label"] == "Forecast"
        assert "{{fi:" not in item["headline"] and "forecast" in item["headline"].lower()
        assert len(item["actions"]) <= 3


def test_p10c_2_an_impact_code_did_not_serve_is_refused(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    payload["impacts"][0]["impact_id"] = str(uuid.uuid4())
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F1" in _checks(err.value)
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM forecast_impacts WHERE job_id = %s AND status <> 'candidate'",
                            (world.job_id,)).fetchone()[0] == 0


def test_p10c_3_a_fourth_impact_is_refused(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block, chosen=4)
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F2" in _checks(err.value)


def test_at_most_three_actions_per_impact(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    floor_rank = next(c["code_rank"] for c in block["candidates"] if c["rule_id"] == "fi_cash_below_floor")
    payload = _payload(block, n_actions=4)
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F2" in _checks(err.value) and floor_rank <= 3


def test_p10c_4_a_must_show_impact_left_out_as_weaker_is_refused(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    cands = block["candidates"]
    must = next(c for c in cands if c["must_show"])
    keep = [c for c in cands if c is not must][:2]
    payload = _payload(block)
    payload["impacts"] = [_impact_item(c) for c in keep]
    payload["not_chosen_impacts"] = [{"impact_id": c["impact_id"], "reason": "weaker", "note_tpl": "Less likely."}
                                     for c in cands if c not in keep]
    payload["not_chosen_actions"] = [{"action_key": a["action_key"], "reason": "weaker", "note_tpl": "Helps less."}
                                     for c in keep for a in c["actions"][2:]]
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F3" in _checks(err.value)
    payload["not_chosen_impacts"] = [dict(x, reason="cannot_follow_proof") if x["impact_id"] == must["impact_id"]
                                     else x for x in payload["not_chosen_impacts"]]
    _handle(task_id, payload)                                                   # accepted
    with connect() as conn:
        row = conn.execute("SELECT status, not_chosen_reason FROM forecast_impacts WHERE id = %s",
                           (must["impact_id"],)).fetchone()
    assert row == ("held_back", "cannot_follow_proof")                          # listed for sign-off group 16


@pytest.mark.parametrize("text", ["Ask Tivor to set this up for you.", "Buy software that chases customers.",
                                  "Chase customers with a reminder app."])
def test_p10c_5_selling_words_in_an_action_fail_the_selling_scan(world, step10, forecasts, text: str) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    payload["impacts"][0]["actions"][0]["text_tpl"] = text
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    kinds = {e["kind"] for e in err.value.details["field_errors"]}
    assert "C-F5" in _checks(err.value) and "selling_out_of_place" in kinds


@pytest.mark.parametrize("field, text", [
    ("why_tpl", "This forecast shows a gap of 12 lakh."),
    ("why_tpl", "This forecast came true twice before."),
    ("headline_tpl", "Money may run short in week 7 (forecast) {{fi:X.when}}."),
])
def test_typed_numbers_are_refused(world, step10, forecasts, field: str, text: str) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    payload["impacts"][0][field] = text.replace("X", payload["impacts"][0]["impact_id"])
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert err.value.reason == "NUMERAL_SCAN"


def test_fc26_actions_must_keep_codes_order(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    item = next(x for x in payload["impacts"] if len(x["actions"]) == 2)
    item["actions"].reverse()
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F4" in _checks(err.value)


def test_c_f6_placeholders_only_of_the_items_own_ids(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    other = payload["impacts"][1]["impact_id"]
    payload["impacts"][0]["why_tpl"] = f"This forecast reaches {{{{fi:{other}.when}}}} too."
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F6" in _checks(err.value)
    payload = _payload(block)
    payload["impacts"][0]["why_tpl"] = "This forecast uses {{fi:$impact.when}}."
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F6" in _checks(err.value)


def test_c_f9_every_item_is_called_a_forecast(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    iid = payload["impacts"][0]["impact_id"]
    payload["impacts"][0]["headline_tpl"] = f"Money may run short around {{{{fi:{iid}.when}}}}."
    payload["impacts"][0]["why_tpl"] = "This comes from your own records."
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert "C-F9" in _checks(err.value)


def test_c_f10_a_cant_forecast_series_is_never_cited(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    payload["impacts"][0]["why_tpl"] = f"This forecast is like {{{{fc:{forecasts['margin_cant']}.basis_to}}}}."
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert {"C-F10", "C-F6"} & _checks(err.value)


def test_fc27_proof_code_cannot_confirm_is_refused(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    payload["impacts"][0]["actions"][0]["recommendation"]["evidence"] = [
        {"kind": "metric", "ref": "revenue_invoiced@FY2019"}]
    with pytest.raises(TivorError) as err:
        _handle(task_id, payload)
    assert err.value.reason == "EVIDENCE_UNCONFIRMED"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM recommendations WHERE job_id = %s",
                            (world.job_id,)).fetchone()[0] == 0


def test_fc29_a_strong_action_is_lowered_to_moderate(world, step10, forecasts) -> None:
    task_id, block = _post(world.job_id)
    payload = _payload(block)
    payload["impacts"][0]["actions"][0]["recommendation"]["strength"] = "strong"
    _handle(task_id, payload)
    with connect() as conn:
        strengths = {r[0] for r in conn.execute(
            "SELECT strength FROM recommendations WHERE job_id = %s AND subject_type = 'forecast_action'",
            (world.job_id,)).fetchall()}
    assert strengths == {"moderate"}


def test_d91_a_forecast_action_is_stored_with_only_act_now(world, step10, forecasts, monkeypatch) -> None:
    from pg.prescribe import recommend

    seen, real = [], recommend.store_recommendation
    monkeypatch.setattr(recommend, "store_recommendation",
                        lambda conn, **kw: seen.append(kw) or real(conn, **kw))
    task_id, block = _post(world.job_id)
    _handle(task_id, _payload(block))
    actions = [kw for kw in seen if kw["subject_type"] == "forecast_action"]
    assert actions and all([o["key"] for o in kw["options"]] == ["act_now"] for kw in actions)
    assert all(kw["recommended_option_key"] == "act_now" for kw in actions)


def test_gf9_engines_differ_is_a_bug_that_escalates_at_once(world, step10, monkeypatch) -> None:
    """P10c-1 / 04 §2.4 / D92: a G-F9 difference is a bug: the gate fails as a bug and the engine escalates at once
    (stop_failure, as steps 6 and 8), with the step's try limit left as it was."""
    from services.orchestrator.prescribe import forecast_step
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    monkeypatch.setattr(forecast_step, "ensure_forecasts", lambda conn, job_id, efm: ("bug", "the engines differ"))
    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        result = ForecastStep().gate(ctx)
        assert (result.outcome, result.is_bug) == ("failed", True)
        engine._evaluate(conn, ctx.job, engine._steps(conn, world.job_id), ctx.step, ForecastStep())
    with connect() as conn:
        status, max_attempts = conn.execute(
            "SELECT status::text, max_attempts FROM job_steps WHERE id = %s", (ctx.step["id"],)).fetchone()
        reasons = [r[0] for r in conn.execute("SELECT reason FROM escalations WHERE job_step_id = %s",
                                              (ctx.step["id"],))]
    assert status == "escalated" and reasons == ["stop_failure"] and max_attempts == 3


def test_the_handler_takes_the_submit_pipelines_context(world, step10, forecasts) -> None:
    from types import SimpleNamespace

    from pg.prescribe.forecast_impacts import handle_forecast_write

    task_id, block = _post(world.job_id)
    with connect() as conn:
        got = handle_forecast_write(conn, SimpleNamespace(task={"id": task_id}, payload=_payload(block)))
    assert got["forecast"]["impacts_stored"] == 3


# --- the tester and gate G10c ---------------------------------------------------------------------------------------

TESTER_KEYS = ("labelled_forecast", "range_not_point", "track_record_shown", "when_likely_big", "proof_supports",
               "strongest_impacts", "actions_doable_now", "actions_order", "consistent_with_plan",
               "effects_from_code", "no_headline_leak", "no_selling", "plain_words", "rec_follows_evidence",
               "rec_strongest", "rec_counter_evidence", "rec_options_neutral")
TESTER_OK = {"checklist": {k: {"verdict": "ok", "note": "Looked at every item."} for k in TESTER_KEYS},
             "findings": [], "verifications": [], "verdict": "pass", "basis": "Every item checked.",
             "model_self_report": "synthetic-test-model", "canaries_seen": []}


def _run_to_tester(world) -> tuple[str, str, dict]:
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    task_id, block = _post(world.job_id)
    payload = _payload(block)
    _handle(task_id, payload)
    with connect() as conn:
        _accept(conn, task_id, payload)
        ctx = _ctx_for(conn, world.job_id)
        specs = ForecastStep().followups(ctx)
        assert [s["kind"] for s in specs] == ["forecast_test"]
        (tester,) = engine._post(conn, ctx.job, ctx.step, specs)
    return task_id, tester, block


def test_the_tester_is_on_a_different_route_in_a_fresh_session(world, step10, forecasts) -> None:
    from services.orchestrator.queue.slices import read_slice

    worker, tester, block = _run_to_tester(world)
    with connect() as conn:
        row = conn.execute(
            """SELECT role_class, model_tier::text, schema_id, route_required::text[], route_forbidden::text[],
                      differ_session_from::text[], input_slice_ids::text[] FROM tasks WHERE id = %s""",
            (tester,)).fetchone()
        texts = [read_slice(conn, s) for s in row[6]]
    assert row[:6] == ("tester", "standard", "test_findings", ["rendered_text"], ["records_of"], [worker])
    assert {meta["route"] for meta, _ in texts} == {"rendered_text"}
    body = " ".join(text for _, text in texts)
    assert "Chose by severity and how likely." not in body                    # the worker's basis
    assert "Smaller and less likely than the others." not in body             # its reasons for leaving out
    assert "{{fi:" not in body and "{{fa:" not in body                         # code filled the figures
    assert "Forecast" in body
    for c in block["candidates"]:
        assert c["impact_id"] in body


def test_g10c_passes_and_shows_the_items_labelled_as_forecasts(world, step10, forecasts) -> None:
    from pg.prescribe.forecast_impacts import list_whats_coming
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    worker, tester, block = _run_to_tester(world)
    with connect() as conn:
        _accept(conn, tester, TESTER_OK)
        ctx = _ctx_for(conn, world.job_id)
        assert ForecastStep().followups(ctx) == []
        result = ForecastStep().gate(ctx)
        assert result.outcome == "passed", result.checks
        assert {"code_checks", "tester", "evidence"} <= {c["check_id"] for c in result.checks}
        statuses = conn.execute("""SELECT status, count(*) FROM forecast_impacts WHERE job_id = %s
                                   GROUP BY status ORDER BY status""", (world.job_id,)).fetchall()
        assert statuses == [("held_back", 2), ("shown", 3)]
        shown = list_whats_coming(conn, world.job_id)
    assert [i["order"] for i in shown] == [1, 2, 3]
    for item in shown:
        assert item["status"] == "shown" and item["forecast"] is True and item["tag"] == "A"
        assert item["label"] == "Forecast" and item["note"]
        assert all(a["strength"] in ("moderate", "weak") for a in item["actions"])
        assert all("{{" not in a["text"] for a in item["actions"])


def test_g10c_fails_on_a_blocking_tester_finding(world, step10, forecasts) -> None:
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    worker, tester, block = _run_to_tester(world)
    found = copy.deepcopy(TESTER_OK)
    found["checklist"]["no_selling"] = {"verdict": "problem", "note": "An action sells."}
    found["findings"] = [{"finding_id": "t1", "severity": "blocking", "kind": "selling_out_of_place",
                          "text": "The first action sells."}]
    with connect() as conn:
        _accept(conn, tester, found)
        result = ForecastStep().gate(_ctx_for(conn, world.job_id))
        assert result.outcome == "failed"
        assert conn.execute("SELECT count(*) FROM forecast_impacts WHERE job_id = %s AND status = 'shown'",
                            (world.job_id,)).fetchone()[0] == 0


def test_g10c_fails_when_the_owner_checks_did_not_run(world, step10, forecasts) -> None:
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    worker, tester, block = _run_to_tester(world)
    with connect() as conn:
        conn.execute("""UPDATE submissions SET reasons = '[{"flag": "owner_checks_not_built"}]'::jsonb
                        WHERE task_id = %s""", (worker,))
        _accept(conn, tester, TESTER_OK)
        result = ForecastStep().gate(_ctx_for(conn, world.job_id))
    assert result.outcome == "failed"


def test_p10c_6_switched_off_is_skipped(world, step10, forecasts) -> None:
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        ctx.settings = {"forecast_on": False}
        assert ForecastStep().make_tasks(ctx) == []
        result = ForecastStep().gate(ctx)
    assert (result.outcome, result.note) == ("skipped", "forecast_off")


def test_skip_forecast_escalation_choice_skips_the_step(world, step10, forecasts) -> None:
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        conn.execute("""INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
                        VALUES (%s, %s, 'skip_forecast', %s, %s, 'web')""",
                     (world.job_id, ctx.step["id"], b"{}", world.owner_id))
        result = ForecastStep().gate(ctx)
    assert (result.outcome, result.note) == ("skipped", "skip_forecast")


def test_a_real_client_with_draft_rules_waits_blocked_and_says_why(world, step10, forecasts, monkeypatch,
                                                                    tmp_path) -> None:
    from pg.prescribe import forecast_impacts
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    _plant_draft(monkeypatch, tmp_path, forecast_impacts, "RULES_FILE")

    with connect() as conn:
        conn.execute("UPDATE clients SET is_synthetic = false WHERE id = %s", (world.client_id,))
    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        assert ForecastStep().make_tasks(ctx) == []
        result = ForecastStep().gate(ctx)
    assert result.outcome == "blocked" and "draft" in result.note and "forecast_rules" in result.note


def test_without_the_step10_part_the_step_waits_and_names_it(monkeypatch) -> None:
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    monkeypatch.setitem(hooks.HOOKS, "step10_findings",
                        ("pg.analysis._not_built_step10", "step10_findings", hooks.HOOKS["step10_findings"][2]))
    monkeypatch.delitem(hooks.OVERRIDES, "step10_findings", raising=False)
    ctx = StepCtx(conn=None, job={"id": "job", "settings": {}}, step={"key": "10c"}, tasks=[], settings={})
    assert ForecastStep().make_tasks(ctx) == []
    result = ForecastStep().gate(ctx)
    assert result.outcome == "blocked" and hooks.missing("step10_findings") in result.note


def test_with_the_real_compute_when_it_exists(world, step10) -> None:
    """Integration with P4-a: the real 10c-1 compute writes forecasts for this job; candidates read them."""
    try:
        from pg.prescribe.forecast.compute import compute
    except ImportError:
        pytest.skip("pg.prescribe.forecast.compute is not built yet (P4-a)")
    from pg.prescribe.forecast_impacts import prepare_job

    try:
        with connect() as conn:
            compute(conn, world.job_id, 1)
    except TivorError as err:                    # e.g. the input gate refusing this synthetic model: stated, not faked
        pytest.skip(f"compute refused this synthetic model: {err.reason}")
    with connect() as conn:
        block = prepare_job(conn, world.job_id, 1)
    assert isinstance(block["candidates"], list) and isinstance(block["stats"]["could_not_run"], list)
    assert all(c["tag"] == "A" for c in block["candidates"])


def _plant_draft(monkeypatch, tmp_path, module, attr: str) -> None:
    """The real registry file is approved (owner, 2026-11-27); this copy says draft, so the refusal can be shown."""
    src = getattr(module, attr)
    text = src.read_text(encoding="utf-8")
    assert re.search(r"(?m)^status: approved", text)
    draft = tmp_path / src.name
    draft.write_text(re.sub(r"(?m)^status: approved", "status: draft", text, count=1), encoding="utf-8")
    monkeypatch.setattr(module, attr, draft)
