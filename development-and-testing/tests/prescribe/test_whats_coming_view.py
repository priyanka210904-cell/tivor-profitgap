"""Prescribe P4-c: the What's coming display hand-off (15-FORECAST-TEAM §3, §8, §9, §10.6, §13.1, §13.3; 04 block 5b
rules and the data-notes line; 04 §16 group 16; CLAUDE.md §9.2 items 107, 132; U2, N3).

pg.prescribe.whats_coming_view gives:
- block 5b (dashboard) and section 2a (playbook) data built from SHOWN items only: held-back, proposed and candidate
  impacts never reach a client view (FC-30); every item is a forecast (label "Forecast", tag A, the fixed note);
- the Job page and sign-off group 16 views, which also list held-back impacts with their reasons;
- the data-notes line when What's coming was not prepared (forecast_off, skip_forecast) or shows the forecasts only
  (show_forecasts_only);
- the team reads behind tools #127-#135 (series, one forecast, how it was tested, the what-if, last check, track
  record) and the known-event add of #133.

Independent truth: the G10c run of development-and-testing/tests/prescribe/test_forecast_step.py (3 shown, 2 held back, one series that
could not be forecast), the stored forecast_actions effects, and the spec's fixed texts. Synthetic data only.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from tests.prescribe.test_forecast_step import (TESTER_OK, _accept, _ctx_for, _run_to_tester,  # noqa: F401
                                                forecasts, metrics_registry, step10, storage_dir, world)
from tests.ui.test_ui_static import banned_words, find_banned

NOT_PREPARED = "What's coming was not prepared for this job."


# --- shared helpers (also used by development-and-testing/tests/mcp/test_forecast_tools.py and development-and-testing/tests/api/test_forecasts_api.py) ----------

def pass_g10c(job_id: str) -> None:
    """Runs the worker and tester to G10c and records the passed step as the engine would."""
    from services.orchestrator.prescribe.forecast_step import ForecastStep

    class _W:                                    # _run_to_tester only reads job_id
        pass
    w = _W()
    w.job_id = job_id
    _worker, tester, _block = _run_to_tester(w)
    with connect() as conn:
        _accept(conn, tester, TESTER_OK)
        ctx = _ctx_for(conn, job_id)
        result = ForecastStep().gate(ctx)
        assert result.outcome == "passed", result.checks
        conn.execute("UPDATE job_steps SET status = 'passed', finished_at = now() WHERE id = %s", (ctx.step["id"],))


def open_world():
    """The G10c world of test_forecast_step without its fixture name (development-and-testing/tests/api has its own `world`)."""
    from tests.analysis import model_builder as mb
    from tests.analysis.conftest import build_world
    from tests.prescribe.test_forecast_step import _write_forecasts

    with connect() as conn:
        w = build_world(conn, mb.base_doc())
        files = [r[0] for r in conn.execute("SELECT id FROM files WHERE job_id = %s ORDER BY period_from",
                                            (w.job_id,)).fetchall()]
        for fid, kind in zip(files, ("bank_statement", "sales_register", "bank_statement")):
            conn.execute("UPDATE files SET kind_detected = %s WHERE id = %s", (kind, fid))
        conn.execute("UPDATE jobs SET clock_started_at = now(), files_complete_at = now() WHERE id = %s",
                     (w.job_id,))
        _write_forecasts(conn, w)
    return w


def drop_facts(conn, client_id: str) -> None:
    """client_facts is append-only (only the retention role may delete); test clean-up lifts the trigger locally."""
    conn.execute("SET LOCAL session_replication_role = replica")
    conn.execute("DELETE FROM client_facts WHERE client_id = %s", (client_id,))
    conn.execute("SET LOCAL session_replication_role = origin")


def close_world(w) -> None:
    """The same clean-up as test_forecast_step's world fixture, plus the rows these tests add."""
    from tests.analysis.conftest import remove_world

    with connect() as conn:
        j = (w.job_id,)
        drop_facts(conn, w.client_id)
        conn.execute("DELETE FROM intents WHERE user_id = ANY(%s::uuid[])", ([w.owner_id, w.reviewer_id],))
        conn.execute("DELETE FROM idempotency_keys WHERE user_id = ANY(%s::uuid[])", ([w.owner_id, w.reviewer_id],))
        conn.execute("DELETE FROM presence WHERE user_id = ANY(%s::uuid[])", ([w.owner_id, w.reviewer_id],))
        conn.execute("DELETE FROM ai_connections WHERE user_id = ANY(%s::uuid[])", ([w.owner_id, w.reviewer_id],))
        conn.execute("DELETE FROM forecast_actions WHERE impact_id IN (SELECT id FROM forecast_impacts WHERE job_id = %s)",
                     j)
        conn.execute("DELETE FROM forecast_impacts WHERE job_id = %s", j)
        conn.execute("DELETE FROM recommendation_evidence WHERE rec_id IN (SELECT id FROM recommendations WHERE job_id = %s)",
                     j)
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


def held_back_ids(job_id: str) -> set[str]:
    with connect() as conn:
        return {r[0] for r in conn.execute("""SELECT id::text FROM forecast_impacts WHERE job_id = %s
                                              AND status <> 'shown'""", (job_id,)).fetchall()}


def shown_ids(job_id: str) -> set[str]:
    with connect() as conn:
        return {r[0] for r in conn.execute("""SELECT id::text FROM forecast_impacts WHERE job_id = %s
                                              AND status = 'shown'""", (job_id,)).fetchall()}


def texts(node, *, skip=("how_we_tested", "howWeTested")):
    """Every display string (strings with a space; ids and codes have none), outside the technical region."""
    if isinstance(node, str):
        if " " in node.strip():
            yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            if k not in skip:
                yield from texts(v, skip=skip)
    elif isinstance(node, list):
        for v in node:
            yield from texts(v, skip=skip)


def no_raw_numbers(node, where="$") -> None:
    """N3: every number is a string (booleans and None allowed)."""
    if isinstance(node, bool) or node is None or isinstance(node, str):
        return
    assert not isinstance(node, (int, float, Decimal)), f"{where} is a raw number: {node!r}"
    if isinstance(node, dict):
        for k, v in node.items():
            no_raw_numbers(v, f"{where}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            no_raw_numbers(v, f"{where}[{i}]")


@pytest.fixture()
def shown(world, step10, forecasts):
    pass_g10c(world.job_id)
    return world


def _view():
    from pg.prescribe import whats_coming_view as v
    return v


# --- block 5b and section 2a: shown items only ----------------------------------------------------------------------

def test_block_5b_carries_only_the_shown_items(shown) -> None:
    v = _view()
    with connect() as conn:
        block = v.block_5b(conn, shown.job_id)
    assert block["include"] is True and block["ready"] is True and block["data_note"] is None
    ids = [i["impact_id"] for i in block["impacts"]]
    assert set(ids) == shown_ids(shown.job_id) and len(ids) == 3
    dump = json.dumps(block)
    for hid in held_back_ids(shown.job_id):
        assert hid not in dump                                         # FC-30: never on the client dashboard
    for item in block["impacts"]:
        assert item["label"] == "Forecast" and item["tag"] == "A" and item["forecast"] is True
        assert "created_by_task" not in item and "tester_task" not in item and "status" not in item
    assert block["title"] == "What's coming" and block["chip"] == "Forecast" and "not a promise" in block["foot"]


def test_block_5b_series_and_cant_forecast_notes(shown) -> None:
    v = _view()
    with connect() as conn:
        block = v.block_5b(conn, shown.job_id)
    assert 1 <= len(block["series"]) <= 6
    assert all(s["status"] == "forecast" for s in block["series"])
    line = block["series"][0]["track_record"]
    assert "the range held the real figure 38 times out of 46" in line and "{{" not in line
    assert len(block["cant_forecast"]) == 1 and block["cant_forecast"][0]["title"] == \
        "Can't forecast this reliably from these records"
    assert block["cant_forecast"][0]["fix"].startswith("What would let us forecast it:")


def test_the_fix_line_prints_the_stored_text_not_its_json(shown) -> None:
    """forecast.compute stores fix_needed as {"text", "params"} JSON; the client line prints the text only (copy
    cant.fix_line), never the JSON (whole-job run 2026-11-30: section 2a printed {"params": ...})."""
    text = "the missing months of records"
    with connect() as conn:
        conn.execute("UPDATE forecasts SET fix_needed_enc = %s WHERE job_id = %s AND status = 'cant_forecast'",
                     (json.dumps({"text": text, "params": {"missing": "FY26-27Q2"}}, sort_keys=True).encode(),
                      shown.job_id))
        block = _view().block_5b(conn, shown.job_id)
    assert block["cant_forecast"][0]["fix"] == f"What would let us forecast it: {text}."


def test_client_views_use_plain_words_and_strings_for_numbers(shown) -> None:
    v = _view()
    with connect() as conn:
        block, section = v.block_5b(conn, shown.job_id), v.section_2a(conn, shown.job_id)
    for view in (block, section):
        no_raw_numbers(view)
        assert find_banned("\n".join(texts(view)), banned_words()) == []
        assert not re.search(r"\{\{[^}]*\}\}", "\n".join(texts(view)))  # code filled every placeholder


def test_section_2a_follows_the_fixed_outline(shown) -> None:
    v = _view()
    with connect() as conn:
        section, block = v.section_2a(conn, shown.job_id), v.block_5b(conn, shown.job_id)
    assert section["title"] == "2a. What's coming: the next months"
    assert section["intro"].startswith("This section looks ahead.")
    assert [i["impact_id"] for i in section["impacts"]] == [i["impact_id"] for i in block["impacts"]]
    assert all(i["when"] and i["how_likely"] for i in section["impacts"]), section["impacts"]
    assert any(i["actions"] for i in section["impacts"])
    assert set(json.dumps(section).split('"')) & held_back_ids(shown.job_id) == set()


def test_before_g10c_passes_nothing_reaches_a_client_view(world, step10, forecasts) -> None:
    v = _view()
    with connect() as conn:
        block = v.block_5b(conn, world.job_id)
    assert block["ready"] is False and block["impacts"] == []


# --- the team views: Job page and sign-off group 16 ------------------------------------------------------------------

def test_the_job_page_and_sign_off_list_name_held_back_impacts_with_reasons(shown) -> None:
    v = _view()
    with connect() as conn:
        team, group = v.team_view(conn, shown.job_id), v.signoff_group16(conn, shown.job_id)
    held = {i["impact_id"]: i for i in team["held_back"]}
    assert set(held) == held_back_ids(shown.job_id) and len(held) == 2
    assert all(i["reason_text"] and "not shown to the client" in i["status_text"] for i in held.values())
    assert {i["impact_id"] for i in team["shown"]} == shown_ids(shown.job_id)
    assert group["group"] == "16" and group["title"] == "What's coming"
    assert {i["impact_id"] for i in group["held_back"]} == held_back_ids(shown.job_id)
    assert group["cant_forecast"] and group["decisions"] == []
    no_raw_numbers(team)
    no_raw_numbers(group)


# --- the data-notes line -------------------------------------------------------------------------------------------

def test_switched_off_leaves_the_block_out_with_the_data_notes_line(world, step10, forecasts) -> None:
    v = _view()
    with connect() as conn:
        conn.execute("""UPDATE jobs SET settings_snapshot = coalesce(settings_snapshot, '{}'::jsonb)
                        || '{"forecast_on": false}'::jsonb WHERE id = %s""", (world.job_id,))
        block, section = v.block_5b(conn, world.job_id), v.section_2a(conn, world.job_id)
        note = v.data_note(conn, world.job_id)
    assert block["include"] is False and section["include"] is False
    assert block["data_note"] == NOT_PREPARED == note
    assert block["impacts"] == [] and block["series"] == []


def test_skip_forecast_leaves_the_block_out_with_the_data_notes_line(world, step10, forecasts) -> None:
    v = _view()
    with connect() as conn:
        ctx = _ctx_for(conn, world.job_id)
        conn.execute("""INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
                        VALUES (%s, %s, 'skip_forecast', %s, %s, 'web')""",
                     (world.job_id, ctx.step["id"], b"{}", world.owner_id))
        block = v.block_5b(conn, world.job_id)
        group = v.signoff_group16(conn, world.job_id)
    assert block["include"] is False and block["data_note"] == NOT_PREPARED
    assert [d["kind"] for d in group["decisions"]] == ["skip_forecast"]


def test_show_forecasts_only_keeps_the_series_and_drops_every_impact(shown) -> None:
    v = _view()
    with connect() as conn:
        ctx = _ctx_for(conn, shown.job_id)
        conn.execute("""INSERT INTO human_decisions (job_id, job_step_id, kind, payload_enc, decided_by, via)
                        VALUES (%s, %s, 'show_forecasts_only', %s, %s, 'web')""",
                     (shown.job_id, ctx.step["id"], b"{}", shown.owner_id))
        block = v.block_5b(conn, shown.job_id)
    assert block["include"] is True and block["impacts"] == [] and block["series"]
    assert block["data_note"] == v.DATA_NOTE_FORECASTS_ONLY and "forecasts only" in block["data_note"]


# --- #131 the what-if, worked out by code ---------------------------------------------------------------------------

def _first_action(job_id: str) -> tuple[str, str, dict]:
    with connect() as conn:
        iid, aid, eff = conn.execute(
            """SELECT i.id::text, a.action_id, a.effects_enc FROM forecast_actions a
               JOIN forecast_impacts i ON i.id = a.impact_id WHERE i.job_id = %s AND i.status = 'shown'
               ORDER BY i.display_order, a.code_rank LIMIT 1""", (job_id,)).fetchone()
    return iid, f"{iid}:{aid}", json.loads(bytes(eff))


def test_the_what_if_at_a_preset_matches_codes_stored_effect(shown) -> None:
    v = _view()
    iid, key, eff = _first_action(shown.job_id)
    with connect() as conn:
        out = v.action_preview(conn, iid, [{"action_key": key, "scenario": "cautious"}])
    assert out["label"] == "Forecast" and out["saved"] is False
    assert out["hits"] == str(eff["effects"]["cautious"]["hits"])
    assert out["how_likely"].endswith(f"in {out['hits']} of {out['replays']} tests on your past records")
    no_raw_numbers(out)


def test_a_lever_outside_its_range_or_off_its_step_is_refused(shown) -> None:
    v = _view()
    iid, key, _eff = _first_action(shown.job_id)
    with connect() as conn:
        row = conn.execute("SELECT levers_enc FROM forecast_actions WHERE impact_id = %s AND action_id = %s",
                           (iid, key.split(":", 1)[1])).fetchone()
        levers = json.loads(bytes(row[0]))
        lever_id, lever = next((k, x) for k, x in levers.items() if isinstance(x, dict) and x.get("range"))
        too_big = str(Decimal(lever["range"]["max"]) + Decimal(lever["range"]["step"]))
        for value in (too_big, str(Decimal(lever["range"]["min"]) + Decimal("0.5"))):
            with pytest.raises(TivorError) as err:
                v.action_preview(conn, iid, [{"action_key": key, "levers": {lever_id: value}}])
            assert err.value.reason == "SCHEMA"
            assert err.value.details["allowed_range"]["min"] == lever["range"]["min"]
        with pytest.raises(TivorError) as err:                         # an action code did not serve
            v.action_preview(conn, iid, [{"action_key": f"{iid}:fa_made_up", "scenario": "expected"}])
        assert err.value.reason == "SCHEMA"


# --- #133 a known event: checks and the client fact -----------------------------------------------------------------

EVENT = {"kind": "stated_event", "direction": "in", "amount": "25000", "date": "2024-03-15",
         "label": "Advance from the new distributor", "one_off": "yes", "source": "stated"}


def test_a_stated_event_becomes_a_known_event_fact_kept_out_of_the_main_forecast(world) -> None:
    v = _view()
    with connect() as conn:
        summary = v.check_event(conn, world.job_id, dict(EVENT), user_id=world.owner_id, roles=("analyst",))
        assert "Advance from the new distributor" in summary["summary"]
        out = v.add_event(conn, world.job_id, dict(EVENT), user_id=world.owner_id, roles=("analyst",), via="panel")
        row = conn.execute("""SELECT kind, confidence, value_type, body_enc, recorded_by::text, job_id::text
                              FROM client_facts WHERE fact_code = %s AND client_id = %s""",
                           (out["fact_code"], world.client_id)).fetchone()
        drop_facts(conn, world.client_id)
    assert row[:3] == ("known_event", "owner_stated", "money") and row[4:] == (world.owner_id, world.job_id)
    body = json.loads(bytes(row[3]))
    assert body["value"]["amount"] == "25000" and body["value"]["in_main_forecast"] is False
    assert out["tag"] == "A"


@pytest.mark.parametrize("change, reason", [
    ({"one_off": "no"}, "SCHEMA"),                    # recurring items are already in the records
    ({"amount": 25000.0}, "SCHEMA"),                  # N3: never a float
    ({"kind": "loan_payment"}, "SCHEMA"),
    ({"kind": "dated_contract_payment"}, "SCHEMA"),   # a dated contract payment needs its document
])
def test_bad_events_are_refused(world, change, reason) -> None:
    v = _view()
    with connect() as conn, pytest.raises(TivorError) as err:
        v.check_event(conn, world.job_id, dict(EVENT, **change), user_id=world.owner_id, roles=("analyst",))
    assert err.value.reason == reason


def test_an_event_is_refused_once_sign_off_has_started(world) -> None:
    v = _view()
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'in_review' WHERE id = %s", (world.job_id,))
        with pytest.raises(TivorError) as err:
            v.check_event(conn, world.job_id, dict(EVENT), user_id=world.owner_id, roles=("analyst",))
        conn.execute("UPDATE jobs SET status = 'running' WHERE id = %s", (world.job_id,))
    assert err.value.reason == "REFUSED_STAGE_LOCKED"


def test_a_reviewer_who_does_not_run_the_job_cannot_add_an_event(world) -> None:
    v = _view()
    with connect() as conn, pytest.raises(TivorError) as err:
        v.check_event(conn, world.job_id, dict(EVENT), user_id=world.reviewer_id, roles=("reviewer",))
    assert err.value.reason == "REFUSED_ROLE"
