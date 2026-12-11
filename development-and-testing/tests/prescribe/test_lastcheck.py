"""Re-check jobs: "How our last forecast did" (15-FORECAST-TEAM §11.4, §8.7; 11-PROACTIVE §7.8, §9.3).

pg.prescribe.lastcheck writes forecast_checks for a re-check job (jobs.recheck_of_job_id) from the earlier, delivered
job's forecasts and shown impacts, against the re-check job's own locked model.

Independent truth: the G10c run of development-and-testing/tests/prescribe/test_forecast_step.py (its stored forecast points and
shown impacts, read back from the database here, never from lastcheck) and the actual figures this file writes into
the re-check job's locked model. Synthetic data only.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from tests.prescribe.test_forecast_step import metrics_registry, step10, storage_dir  # noqa: F401
from tests.prescribe.test_whats_coming_view import close_world, open_world, pass_g10c


def _m(metric_id: str, period: str, value: str, mtype: str = "money", tag: str = "V") -> dict:
    from tests.analysis import model_builder as mb

    if tag == "V":
        return mb.proven(metric_id, period, value, mtype)
    return {"id": metric_id, "period": period, "value": value, "type": mtype, "status": "assumption", "tag": "A",
            "provenance": None, "depends_on": []}


ACTUALS = (
    # sales invoiced: the earlier forecast was 8000 for every month (low = middle = high)
    _m("revenue_invoiced", "M2024-01", "8000.000000"),     # inside
    _m("revenue_invoiced", "M2024-02", "9000.000000"),     # above
    _m("revenue_invoiced", "M2024-03", "7000.000000"),     # below
    _m("revenue_invoiced", "M2024-04", "8000.000000", tag="A"),   # an assumption is not a record: not checked
    # bank balance at month end: forecast -800 a month; actually positive every month
    *(_m("closing_cash", f"M2024-0{i}", "500.000000") for i in range(1, 7)),
    # largest customer's share: forecast 0.45; actually 0.30 then 0.42 (at or above the stored 0.4: it happened)
    _m("top_customer_share", "FY2024Q1", "0.3000000000", "pct"),
    _m("top_customer_share", "FY2024Q2", "0.4200000000", "pct"),
)


def add_recheck(conn, w, metrics=ACTUALS, *, deliver_earlier: bool = True) -> str:
    """A re-check job of the same client, with its own sealed locked model (the way build_world stores one)."""
    from pg import storage
    from tests.analysis import model_builder as mb

    if deliver_earlier:
        conn.execute("UPDATE jobs SET status = 'delivered' WHERE id = %s", (w.job_id,))
    tag = uuid.uuid4().hex[:8].upper()
    code = f"J-R{tag}"
    job_id = str(conn.execute(
        """INSERT INTO jobs (client_id, code, owner_id, reviewer_id, problem_enc, ai_vendor, settings_snapshot,
                             status, registry_sha, recheck_of_job_id)
           VALUES (%s, %s, %s, %s, %s, 'claude', '{}'::jsonb, 'running', %s, %s) RETURNING id""",
        (w.client_id, code, w.owner_id, w.reviewer_id, b"synthetic problem", mb.REGISTRY_SHA,
         w.job_id)).fetchone()[0])
    fs = str(conn.execute(
        """INSERT INTO fact_store_versions (job_id, client_id, version, merkle_root, record_count, totals_enc,
                                            r2_prefix, trace_sample_passed, code_version)
           VALUES (%s, %s, 1, %s, 9, %s, 'facts/fs-1', true, 'test') RETURNING id""",
        (job_id, w.client_id, mb.MERKLE, b"synthetic totals")).fetchone()[0])
    doc, raw, sha = mb.seal(mb.base_doc(job_code=code, extra_metrics=tuple(metrics)))
    key = f"clients/R{tag}/jobs/{code}/efm/efm-v1.json"
    storage.put_bytes(key, raw)
    model = str(conn.execute(
        """INSERT INTO efm_versions (job_id, client_id, version, fact_store_id, sha256, r2_key, engine_py_sha,
                                     engine_sql_sha, engines_equal, xtests_passed, registry_sha)
           VALUES (%s, %s, 1, %s, %s, %s, %s, %s, true, true, %s) RETURNING id""",
        (job_id, w.client_id, fs, bytes.fromhex(sha), key, b"\x01" * 32, b"\x01" * 32,
         mb.REGISTRY_SHA)).fetchone()[0])
    conn.execute("UPDATE jobs SET current_efm_id = %s WHERE id = %s", (model, job_id))
    return job_id


def drop_recheck(conn, job_id: str) -> None:
    conn.execute("DELETE FROM forecast_checks WHERE job_id = %s", (job_id,))
    conn.execute("UPDATE jobs SET current_efm_id = NULL WHERE id = %s", (job_id,))
    conn.execute("DELETE FROM efm_versions WHERE job_id = %s", (job_id,))
    conn.execute("DELETE FROM fact_store_versions WHERE job_id = %s", (job_id,))
    conn.execute("DELETE FROM jobs WHERE id = %s", (job_id,))


@pytest.fixture()
def earlier(storage_dir, metrics_registry, step10):
    w = open_world()
    made: list[str] = []
    try:
        pass_g10c(w.job_id)
        yield w, made
    finally:
        with connect() as conn:
            for job_id in made:
                drop_recheck(conn, job_id)
            conn.execute("DELETE FROM followups WHERE job_id = %s", (w.job_id,))
            conn.execute("UPDATE jobs SET status = 'running' WHERE id = %s", (w.job_id,))
        close_world(w)


def _impact(conn, job_id: str, rule_id: str) -> str:
    return conn.execute("SELECT id::text FROM forecast_impacts WHERE job_id = %s AND rule_id = %s AND status = 'shown'",
                        (job_id, rule_id)).fetchone()[0]


def _forecast(conn, job_id: str, series_id: str) -> tuple[str, list[dict]]:
    fid, pts = conn.execute("SELECT id::text, points_enc FROM forecasts WHERE job_id = %s AND series_id = %s",
                            (job_id, series_id)).fetchone()
    return fid, json.loads(bytes(pts))


def _checks(conn, job_id: str) -> dict[tuple[str, str, str], tuple]:
    return {(r[0], r[1], r[2]): (r[3], r[4], r[5], json.loads(bytes(r[6])), r[7])
            for r in conn.execute("""SELECT kind, previous_ref::text, period, result, actions_done, actions_total,
                                            detail_enc, previous_job_id::text
                                     FROM forecast_checks WHERE job_id = %s""", (job_id,)).fetchall()}


def _audits(conn, job_id: str) -> int:
    return conn.execute("SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'forecast.lastcheck'",
                        (job_id,)).fetchone()[0]


def test_forecast_points_are_inside_above_or_below_their_delivered_range(earlier) -> None:
    from pg.core import format as fmt
    from pg.prescribe import lastcheck

    w, made = earlier
    with connect() as conn:
        made.append(job := add_recheck(conn, w))
        out = lastcheck.compute(conn, job, 1)
        rows = _checks(conn, job)
        rev_id, rev = _forecast(conn, w.job_id, "fc_revenue_m")
        share_id, share = _forecast(conn, w.job_id, "fc_top_customer_share_q")
    assert out["applies"] is True and out["written"] is True
    by_period = {p["period"]: p for p in rev}
    assert {p: rows[("forecast", rev_id, p)][0] for p in ("M2024-01", "M2024-02", "M2024-03")} == {
        "M2024-01": "inside", "M2024-02": "above", "M2024-03": "below"}
    for p in ("M2024-04", "M2024-05", "M2024-06"):          # an assumption (A) and two months with no record
        assert ("forecast", rev_id, p) not in rows
    jan = rows[("forecast", rev_id, "M2024-01")]
    assert jan[4] == w.job_id and jan[1] is None and jan[2] is None
    assert jan[3]["low_value"] == by_period["M2024-01"]["low"] and jan[3]["actual_value"] == "8000.000000"
    assert jan[3]["actual"] == fmt.fmt(Decimal("8000.000000"), "money", currency="USD")
    assert [rows[("forecast", share_id, q)][0] for q in ("FY2024Q1", "FY2024Q2")] == ["below", "below"]
    assert {Decimal(p["low"]) for p in share} == {Decimal("0.45")}       # the stored range the results rest on


def test_impacts_happened_or_did_not_once_their_window_is_in_the_records(earlier) -> None:
    from pg.prescribe import lastcheck

    w, made = earlier
    with connect() as conn:
        made.append(job := add_recheck(conn, w))
        out = lastcheck.compute(conn, job, 1)
        rows = _checks(conn, job)
        zero = _impact(conn, w.job_id, "fi_cash_below_zero")
        share = _impact(conn, w.job_id, "fi_concentration_rising")
        floor = _impact(conn, w.job_id, "fi_cash_below_floor")
    assert rows[("impact", zero, "M2024-01")][:3] == ("did_not_happen", 0, 2)
    assert rows[("impact", share, "FY2024Q1")][:3] == ("happened", 0, 0)
    assert not any(k[1] == floor for k in rows)              # no weekly money-available record yet: still waiting
    held = {r for r in rows if r[0] == "impact"}
    assert len(held) == 2 and out["impacts"] == 2


def test_an_effect_avoided_with_an_action_marked_done_says_so(earlier) -> None:
    from pg.prescribe import lastcheck

    w, made = earlier
    with connect() as conn:
        zero = _impact(conn, w.job_id, "fi_cash_below_zero")
        action = conn.execute("""SELECT id FROM forecast_actions WHERE impact_id = %s AND status = 'shown'
                                 ORDER BY id LIMIT 1""", (zero,)).fetchone()[0]
        conn.execute("UPDATE forecast_actions SET plan_action_id = 'A1' WHERE id = %s", (action,))
        conn.execute("""INSERT INTO followups (job_id, client_id, followup_key, kind, rule_id, source_ref, metric_refs,
                                               title_enc, body_enc, owner_role, due_on, status, note_enc, done_by,
                                               done_via, done_at)
                        VALUES (%s, %s, 'fu-a1', 'action_due', 'fu_action_due', 'action:A1',
                                ARRAY['m:closing_cash@LATESTQ'], %s, %s, 'owner', current_date, 'done', %s, %s,
                                'web', now())""",
                     (w.job_id, w.client_id, b"synthetic", b"synthetic", b"done", w.owner_id))
        made.append(job := add_recheck(conn, w))
        lastcheck.compute(conn, job, 1)
        rows = _checks(conn, job)
    assert rows[("impact", zero, "M2024-01")][:3] == ("avoided_actions_done", 1, 2)


def test_a_repeat_run_writes_nothing_and_a_done_follow_up_meanwhile_is_written(earlier) -> None:
    from pg.prescribe import lastcheck

    w, made = earlier
    with connect() as conn:
        made.append(job := add_recheck(conn, w))
        lastcheck.compute(conn, job, 1)
        before, n = _checks(conn, job), _audits(conn, job)
        again = lastcheck.compute(conn, job, 1)
        assert again["written"] is False and _checks(conn, job) == before and _audits(conn, job) == n == 1
        zero = _impact(conn, w.job_id, "fi_cash_below_zero")
        action = conn.execute("SELECT id FROM forecast_actions WHERE impact_id = %s AND status = 'shown' LIMIT 1",
                              (zero,)).fetchone()[0]
        conn.execute("UPDATE forecast_actions SET plan_action_id = 'A9' WHERE id = %s", (action,))
        conn.execute("""INSERT INTO followups (job_id, client_id, followup_key, kind, rule_id, source_ref, metric_refs,
                                               title_enc, body_enc, owner_role, due_on, status, note_enc, done_by,
                                               done_via, done_at)
                        VALUES (%s, %s, 'fu-a9', 'action_due', 'fu_action_due', 'action:A9',
                                ARRAY['m:closing_cash@LATESTQ'], %s, %s, 'owner', current_date, 'done', %s, %s,
                                'web', now())""",
                     (w.job_id, w.client_id, b"synthetic", b"synthetic", b"done", w.owner_id))
        third = lastcheck.compute(conn, job, 1)
        assert third["written"] is True and _audits(conn, job) == 2
        assert _checks(conn, job)[("impact", zero, "M2024-01")][0] == "avoided_actions_done"


def test_not_a_recheck_or_an_earlier_job_not_delivered(earlier) -> None:
    from pg.prescribe import lastcheck

    w, made = earlier
    with connect() as conn:
        assert lastcheck.compute(conn, w.job_id, 1)["applies"] is False
        made.append(job := add_recheck(conn, w, deliver_earlier=False))
        out = lastcheck.compute(conn, job, 1)
        assert out["applies"] is True and out["forecasts"] == out["impacts"] == 0
        assert _checks(conn, job) == {}


def test_check_recheck_of_needs_a_delivered_job_of_the_same_client(earlier) -> None:
    from pg.prescribe import lastcheck

    w, _made = earlier
    with connect() as conn:
        assert lastcheck.check_recheck_of(conn, w.client_id, None) is None
        assert lastcheck.check_recheck_of(conn, w.client_id, "") is None
        for bad in ("not-a-uuid", 7, str(uuid.uuid4()), w.job_id):         # the job is still running here
            with pytest.raises(TivorError) as err:
                lastcheck.check_recheck_of(conn, w.client_id, bad)
            assert err.value.reason == "SCHEMA"
        conn.execute("UPDATE jobs SET status = 'delivered' WHERE id = %s", (w.job_id,))
        assert lastcheck.check_recheck_of(conn, w.client_id, w.job_id) == w.job_id
        with pytest.raises(TivorError):
            lastcheck.check_recheck_of(conn, str(uuid.uuid4()), w.job_id)    # another client's job


def test_the_10c_step_runs_the_check_on_a_recheck_job(earlier, monkeypatch) -> None:
    from services.orchestrator.prescribe import forecast_step

    w, made = earlier
    with connect() as conn:
        made.append(job := add_recheck(conn, w))
        real = forecast_step.fi.has_forecasts
        monkeypatch.setattr(forecast_step.fi, "has_forecasts",
                            lambda c, j, v: True if j == job else real(c, j, v))   # this job's own 10c run is done
        assert forecast_step.ensure_forecasts(conn, job, 1) == ("ok", None)
        assert _checks(conn, job) != {}


def test_section_2a_part_2_prints_the_check_lines(earlier) -> None:
    """15 §8.7 wording; the figures through pg.core.format, the labels from registry/forecast_rules.yaml, the periods
    as CLAUDE.md §9.3 labels; misses carry the same text weight as hits."""
    from pg.core import format as fmt
    from pg.prescribe import lastcheck, whats_coming_view

    def usd(v: str) -> str:
        return fmt.fmt(Decimal(v), "money", currency="USD")

    w, made = earlier
    with connect() as conn:
        made.append(job := add_recheck(conn, w))
        lastcheck.compute(conn, job, 1)
        view = whats_coming_view.lastcheck_view(conn, job)
    lines = {x["line"] for x in view["forecasts"]}
    assert len(lines) == len(view["forecasts"]) == 11
    eight = usd("8000")
    assert f"Sales invoiced, Jan 2024: forecast {eight}–{eight} · actual {eight} · ✓ inside" in lines
    assert f"Sales invoiced, Feb 2024: forecast {eight}–{eight} · actual {usd('9000')} · ✕ above the range" in lines
    assert f"Sales invoiced, Mar 2024: forecast {eight}–{eight} · actual {usd('7000')} · ✕ below the range" in lines
    minus = usd("-800")
    assert f"Bank balance at month end, Jun 2024: forecast {minus}–{minus} · actual {usd('500')} · ✕ above the range" \
        in lines
    assert ("Largest customer's share of sales, Q1 FY 2024: forecast 45.0%–45.0% · actual 30.0% · ✕ below the range"
            in lines)
    assert {x["line"] for x in view["impacts"]} == {
        "Your largest customer may become too large a share of sales in Q1 FY 2024: it did",
        "The bank balance may run out in Jan 2024: it did not; 0 of 2 actions were marked done"}
    assert view["summary"] == "1 of 11 forecasts from your last review landed inside their range."
