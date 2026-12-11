"""Panel C20's extras (B-5; 15 §13.2; 03 §9.4; owner choice 2026-12-01 "Panel API adds sizing values"):
pg.prescribe.whats_coming_view.panel_extras, served only by GET /api/panel/forecast under the one key `extras`
(never by a chat tool, so the model's context is unchanged):

- plots: per forecast, the exact decimal strings code holds for the history and each period's low / middle / high,
  used only to place chart marks (the panel prints the display strings); the safety floor only where a shown
  "cash below the safety floor" impact sits on that series; markers only for events inside the main forecast;
- impacts: per shown impact its recommendation id and the ordinal of each proof item (for "See proof",
  pg_evidence_open), and per action the levers the what-if (#131) accepts, with their registered range, step,
  presets and source line;
- events: the job's known events, used in the main forecast or kept out.

Independent truth: the stored forecast and impact rows, recommendation_evidence, registry/forecast_rules.yaml, and
the shared formatter pg.core.format (a sizing value must format to the very display string the tool served).
Synthetic data only.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from tests.prescribe.test_forecast_step import forecasts, metrics_registry, step10, storage_dir, world  # noqa: F401
from tests.prescribe.test_whats_coming_view import EVENT, drop_facts, shown  # noqa: F401

EXACT = re.compile(r"^-?\d+(\.\d+)?$")


def _v():
    from pg.prescribe import whats_coming_view as v
    return v


def _extras(job_id: str) -> tuple[dict, dict, dict]:
    v = _v()
    with connect() as conn:
        listed = v.forecast_list(conn, job_id)
        impacts = v.impacts_view(conn, job_id, "shown")
        return v.panel_extras(conn, job_id, listed, impacts), listed, impacts


def _fmt(raw: str, series_id: str, currency: str) -> str:
    from pg.core.format import fmt
    from pg.prescribe.forecast_impacts import _unit

    unit = _unit(series_id)
    if unit == "money":
        return fmt(Decimal(raw), "money", currency=currency)
    if unit == "pct":
        return fmt(Decimal(raw), "pct", precision=1)
    return fmt(Decimal(raw), unit)


def _currency(job_id: str) -> str:
    from pg.prescribe import radar
    with connect() as conn:
        return radar.locked_doc(conn, job_id, radar._current_efm(conn, job_id))["currency"]


# --- plots ------------------------------------------------------------------------------------------------------------

def test_every_forecast_series_gets_a_plot_of_codes_exact_values(shown) -> None:
    v = _v()
    extras, listed, _ = _extras(shown.job_id)
    cur = _currency(shown.job_id)
    made = [s for s in listed["series"] if s["status"] == "forecast"]
    assert made and set(extras["plots"]) == {s["forecast_id"] for s in made}     # none for a can't-forecast series
    for s in made:
        plot = extras["plots"][s["forecast_id"]]
        with connect() as conn:
            f = v.forecast_detail(conn, s["forecast_id"])["forecast"]
        assert len(plot["history"]) == len(f["history"]) and len(plot["middle"]) == len(f["points"])
        for raw, shown_row in zip(plot["history"], f["history"]):
            assert EXACT.match(raw), raw
            assert _fmt(raw, s["series_id"], cur) == shown_row["value"]          # the very string the tool printed
        for k in ("low", "middle", "high"):
            for raw, p in zip(plot[k], f["points"]):
                assert EXACT.match(raw), raw
                assert _fmt(raw, s["series_id"], cur) == p[k]


def test_the_plot_values_are_the_stored_points(shown) -> None:
    extras, listed, _ = _extras(shown.job_id)
    with connect() as conn:
        rows = dict(conn.execute("SELECT id::text, points_enc FROM forecasts WHERE job_id = %s AND status = 'forecast'",
                                 (shown.job_id,)).fetchall())
    for fid, enc in rows.items():
        stored = json.loads(bytes(enc))
        assert [Decimal(x) for x in extras["plots"][fid]["middle"]] == [Decimal(p["middle"]) for p in stored]


def test_the_floor_is_drawn_only_from_a_shown_cash_floor_impact(shown) -> None:
    extras, _, _ = _extras(shown.job_id)
    with connect() as conn:
        rows = conn.execute("""SELECT forecast_id::text, size_enc FROM forecast_impacts WHERE job_id = %s
                                 AND status = 'shown' AND rule_id = 'fi_cash_below_floor'""",
                            (shown.job_id,)).fetchall()
    floors = {fid: json.loads(bytes(enc))["threshold"] for fid, enc in rows}
    for fid, plot in extras["plots"].items():
        if fid in floors:
            assert Decimal(plot["floor"]["value"]) == Decimal(floors[fid])
            assert plot["floor"]["display"] and plot["floor"]["label"] == "Your safety floor"
        else:
            assert plot["floor"] is None


def test_a_plot_needs_exact_decimal_text() -> None:
    v = _v()
    assert v._exact("1250.50") == "1250.50" and v._exact("-3") == "-3"
    assert v._exact("1E+3") == "1000"                                     # never scientific notation
    for bad in (1250.5, 1250, None, "about 1k", True):                     # N3: never a float, never a guess
        assert v._exact(bad) is None


def test_markers_only_for_events_in_the_main_forecast_on_the_charts_months() -> None:
    v = _v()
    events = [{"label": "Grant paid", "date": "2026-02-15", "in_main_forecast": True},
              {"label": "Maybe a new order", "date": "2026-02-20", "in_main_forecast": False},
              {"label": "Old payment", "date": "2019-01-03", "in_main_forecast": True},
              {"label": "No date", "date": None, "in_main_forecast": True}]
    periods = ["M2025-12", "M2026-01", "M2026-02"]
    assert v._markers(events, "month", periods) == [{"period": "M2026-02", "label": "Grant paid"}]
    assert v._markers(events, "week", periods) == []                       # only month charts carry markers in v1


# --- impacts: proof and levers ----------------------------------------------------------------------------------------

def test_each_impact_names_its_recommendation_and_proof_ordinals(shown) -> None:
    extras, _, impacts = _extras(shown.job_id)
    assert impacts["impacts"]
    with connect() as conn:
        for item in impacts["impacts"]:
            mine = extras["impacts"][item["impact_id"]]
            rec = conn.execute("SELECT rec_id::text FROM forecast_impacts WHERE id = %s",
                               (item["impact_id"],)).fetchone()[0]
            assert mine["rec_id"] == rec
            ords = [str(r[0]) for r in conn.execute(
                "SELECT ordinal FROM recommendation_evidence WHERE rec_id = %s ORDER BY ordinal", (rec,))]
            assert mine["proof"] == ords and len(ords) == len(item["proof"])


def _registry() -> dict:
    import yaml

    from pg.core.registry import ROOT
    return yaml.safe_load((ROOT / "registry" / "forecast_rules.yaml").read_text(encoding="utf-8"))


def _changeable(x) -> bool:
    return isinstance(x, dict) and isinstance(x.get("range"), dict) and "fixed" not in x


def test_no_lever_is_offered_without_an_approved_label(shown) -> None:
    """Owner, 2026-12-01: until the owner approves a plain-words name for a lever, the panel offers only Cautious /
    Expected / Ambitious. The approved registry names no lever today, so no action carries a lever."""
    reg = _registry()
    unlabelled = [k for a in reg["actions"] for k, x in (a.get("levers") or {}).items()
                  if _changeable(x) and not (isinstance(x.get("label"), str) and x["label"].strip())]
    extras, _, impacts = _extras(shown.job_id)
    offered = [x for item in impacts["impacts"] for a in item["actions"]
               for x in extras["impacts"][item["impact_id"]]["actions"][a["action_key"]]["levers"]]
    assert impacts["impacts"]
    assert not any(x["id"] in unlabelled and not x.get("label") for x in offered)
    assert all(isinstance(x.get("label"), str) and x["label"].strip() for x in offered)


def test_with_labels_each_action_lists_exactly_the_labelled_levers_the_what_if_accepts(shown) -> None:
    """With a label on one changeable lever per action (a stand-in for the owner's approved names), exactly the
    labelled levers are offered, with the registry's range, step, presets and source, and those bounds are the very
    ones the what-if (tool 131) enforces. A changeable lever left without a label is still not offered."""
    import copy

    v = _v()
    rules = copy.deepcopy(_registry())
    named: dict[str, str] = {}
    for a in rules["actions"]:
        first = next((k for k, x in (a.get("levers") or {}).items() if _changeable(x)), None)
        if first is not None:
            a["levers"][first]["label"] = f"Planted name for {first}"
            named[a["id"]] = first
    reg = {a["id"]: a for a in rules["actions"]}
    _, _, impacts = _extras(shown.job_id)
    with connect() as conn:
        mine = v._impact_extras(conn, impacts["impacts"], rules)
    tried = 0
    for item in impacts["impacts"]:
        for a in item["actions"]:
            levers = mine[item["impact_id"]]["actions"][a["action_key"]]["levers"]
            want = {k: x for k, x in (reg[a["action_id"]].get("levers") or {}).items()
                    if _changeable(x) and x.get("label")}
            assert [x["id"] for x in levers] == list(want)
            for x in levers:
                r = want[x["id"]]
                assert x["label"] == r["label"]
                assert x["unit_label"] == r.get("unit_label")                  # owner B1a: "weeks from now"
                assert (x["unit"], x["min"], x["max"], x["step"]) == (r["unit"], r["range"]["min"], r["range"]["max"],
                                                                     r["range"].get("step"))
                assert x["presets"] == r.get("presets") and x["source"] == (r.get("source") or {}).get("text")
            if levers and tried < 2:                                      # the bounds really are the what-if's
                tried += 1
                x = levers[0]
                with connect() as conn:
                    ok = v.action_preview(conn, item["impact_id"], [{"action_key": a["action_key"],
                                                                     "levers": {x["id"]: x["max"]}}])
                    assert ok["label"] == "Forecast"
                    over = str(Decimal(x["max"]) + Decimal(x["step"] or "1"))
                    with pytest.raises(TivorError):
                        v.action_preview(conn, item["impact_id"], [{"action_key": a["action_key"],
                                                                    "levers": {x["id"]: over}}])
    assert tried


# --- events -----------------------------------------------------------------------------------------------------------

def test_known_events_are_listed_used_or_kept_out(shown) -> None:
    v = _v()
    with connect() as conn:
        v.add_event(conn, shown.job_id, dict(EVENT), user_id=shown.owner_id, roles=("analyst",), via="panel")
        conn.commit()
    try:
        extras, _, _ = _extras(shown.job_id)
    finally:
        with connect() as conn:
            drop_facts(conn, shown.client_id)
    mine = [e for e in extras["events"] if e["label"] == EVENT["label"]]
    assert mine == [{"label": EVENT["label"], "date": EVENT["date"], "in_main_forecast": False, "tag": "A"}]
    for plot in extras["plots"].values():                                   # kept out: never a chart marker
        assert all(m["label"] != EVENT["label"] for m in plot["markers"])
