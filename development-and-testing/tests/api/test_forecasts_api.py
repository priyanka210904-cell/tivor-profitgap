"""Prescribe P4-c: the What's coming web API (02 §19.5 forecasts.* rows; 15-FORECAST-TEAM §13.3, §13.4; U2, U7, N3, S3,
S4).

    forecasts.list          GET  /api/jobs/{job_id}/forecasts                    forecast.list_view       #127
    forecasts.get           GET  /api/forecasts/{forecast_id}                     forecast.view            #128
    forecasts.backtest      GET  /api/forecasts/{forecast_id}/backtest?page=      forecast.backtest_view   #129
    forecasts.impacts       GET  /api/jobs/{job_id}/forecast-impacts?include=     forecast.impacts_view    #130
    forecasts.actionPreview POST /api/forecast-impacts/{impact_id}/preview        forecast.preview         #131
    forecasts.eventAdd      POST /api/jobs/{job_id}/forecast-events               forecast.event_add       #133
    forecasts.lastcheck     GET  /api/jobs/{job_id}/forecast-lastcheck            forecast.lastcheck_view  #134
    forecasts.trackRecord   GET  /api/admin/forecast-track-record                 forecast.track_record_view #135

camelCase keys, every number a string, plain words, members of the client only, audited. Synthetic data only.
"""

from __future__ import annotations

import json

import pytest

from tests.api.conftest import Person, assert_numbers_are_strings, audit_rows, sql
from tests.prescribe.test_forecast_step import metrics_registry, step10, storage_dir  # noqa: F401
from tests.prescribe.test_whats_coming_view import (close_world, held_back_ids, open_world, pass_g10c, shown_ids,
                                                    texts)
from tests.ui.test_ui_static import banned_words, find_banned

PATHS = {"/api/jobs/{job_id}/forecasts", "/api/forecasts/{forecast_id}", "/api/forecasts/{forecast_id}/backtest",
         "/api/jobs/{job_id}/forecast-impacts", "/api/forecast-impacts/{impact_id}/preview",
         "/api/jobs/{job_id}/forecast-events", "/api/jobs/{job_id}/forecast-lastcheck",
         "/api/admin/forecast-track-record"}
EVENT = {"kind": "stated_event", "direction": "in", "amount": "25000", "date": "2024-03-15",
         "label": "Advance from the new distributor", "one_off": "yes", "source": "stated"}


@pytest.fixture()
def fc(storage_dir, metrics_registry, step10):
    w = open_world()
    pass_g10c(w.job_id)
    email = sql("SELECT email FROM users WHERE id = %s", (w.owner_id,))[0][0]
    remail = sql("SELECT email FROM users WHERE id = %s", (w.reviewer_id,))[0][0]
    w.owner = Person(w.owner_id, email, "Test owner", ("analyst",))
    w.reviewer = Person(w.reviewer_id, remail, "Test reviewer", ("reviewer",))
    yield w
    close_world(w)


def test_every_forecasts_route_is_registered(api) -> None:
    from services.api.main import app

    found = set()

    def walk(items):
        for r in items:
            if hasattr(r, "original_router"):
                walk(r.original_router.routes)
            elif getattr(r, "methods", None):
                found.add(r.path)

    walk(app.routes)
    assert PATHS <= found


def test_the_series_list_in_plain_words(api, fc) -> None:
    r = api.as_(fc.owner).get(f"/api/jobs/{fc.job_id}/forecasts")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["jobId"] == fc.job_id and body["impactsShown"] == "3" and body["impactsHeldBack"] == "2"
    assert {s["status"] for s in body["series"]} == {"forecast", "cant_forecast"}
    assert_numbers_are_strings(body)
    assert find_banned("\n".join(texts(body)), banned_words()) == []
    assert audit_rows(fc.owner_id, "forecast.list_view")


def test_impacts_shown_and_all(api, fc) -> None:
    shown = api.as_(fc.owner).get(f"/api/jobs/{fc.job_id}/forecast-impacts?include=shown").json()
    assert {i["impactId"] for i in shown["impacts"]} == shown_ids(fc.job_id)
    assert not any(h in json.dumps(shown) for h in held_back_ids(fc.job_id))
    every = api.as_(fc.owner).get(f"/api/jobs/{fc.job_id}/forecast-impacts?include=all").json()
    assert {i["impactId"] for i in every["heldBack"]} == held_back_ids(fc.job_id)
    assert_numbers_are_strings(every)


def test_one_forecast_and_how_it_was_tested(api, fc) -> None:
    fid = sql("""SELECT id::text FROM forecasts WHERE job_id = %s AND status = 'forecast'
                 ORDER BY series_id LIMIT 1""", (fc.job_id,))[0][0]
    one = api.as_(fc.owner).get(f"/api/forecasts/{fid}")
    assert one.status_code == 200, one.text
    assert one.json()["forecast"]["points"] and one.json()["forecast"]["label"]
    tested = api.as_(fc.owner).get(f"/api/forecasts/{fid}/backtest?page=1")
    assert tested.status_code == 200, tested.text
    assert tested.json()["methods"][0]["chosen"] is True
    assert_numbers_are_strings(one.json())
    assert_numbers_are_strings(tested.json())


def test_the_what_if_refuses_a_value_outside_its_range(api, fc) -> None:
    iid, aid, levers = sql("""SELECT i.id::text, a.action_id, a.levers_enc FROM forecast_actions a
                              JOIN forecast_impacts i ON i.id = a.impact_id WHERE i.job_id = %s AND i.status = 'shown'
                              ORDER BY i.display_order, a.code_rank LIMIT 1""", (fc.job_id,))[0]
    path = f"/api/forecast-impacts/{iid}/preview"
    ok = api.as_(fc.owner).post(path, {"actions": [{"action_key": f"{iid}:{aid}", "scenario": "expected"}]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["label"] == "Forecast" and ok.json()["saved"] is False
    lever_id, lever = next((k, x) for k, x in json.loads(bytes(levers)).items() if isinstance(x, dict) and x.get("range"))
    bad = api.as_(fc.owner).post(path, {"actions": [{"action_key": f"{iid}:{aid}",
                                                     "levers": {lever_id: "999999"}}]})
    assert bad.status_code == 422 and bad.json()["error"]["reason"] == "SCHEMA"
    assert bad.json()["error"]["details"]["allowed_range"]["max"] == lever["range"]["max"]


def test_the_job_owner_adds_a_known_event_and_a_reviewer_cannot(api, fc) -> None:
    path = f"/api/jobs/{fc.job_id}/forecast-events"
    r = api.as_(fc.owner).post(path, EVENT)
    assert r.status_code == 200, r.text
    assert r.json()["factCode"] and r.json()["tag"] == "A"
    assert sql("SELECT kind FROM client_facts WHERE client_id = %s", (fc.client_id,)) == [("known_event",)]
    no = api.as_(fc.reviewer).post(path, EVENT)
    assert no.status_code == 403 and no.json()["error"]["reason"] == "REFUSED_ROLE"
    recurring = api.as_(fc.owner).post(path, EVENT | {"one_off": "no"})
    assert recurring.status_code == 422 and recurring.json()["error"]["reason"] == "SCHEMA"


def test_last_check_and_the_admin_track_record(api, world, fc) -> None:
    last = api.as_(fc.owner).get(f"/api/jobs/{fc.job_id}/forecast-lastcheck")
    assert last.status_code == 200 and last.json()["forecasts"] == []
    no = api.as_(fc.owner).get("/api/admin/forecast-track-record")
    assert no.status_code == 403 and no.json()["error"]["reason"] == "REFUSED_ROLE"
    yes = api.as_(world.admin).get("/api/admin/forecast-track-record?page=1")
    assert yes.status_code == 200, yes.text
    assert {"bySeries", "byRule", "byWord", "flags"} <= set(yes.json())
    assert_numbers_are_strings(yes.json())
