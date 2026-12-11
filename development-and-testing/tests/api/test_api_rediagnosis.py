"""The quarterly re-check on the web (change request 2026-11-22 A-11, A-12): "Since last time" for a re-check job,
the client's plan, the before-and-after report, and a person confirming a restatement (H-3). Synthetic client."""

from __future__ import annotations

import json

from tests.api.conftest import audit_rows, new_job, sql


def _recheck(api, world) -> tuple[str, str]:
    first = new_job(api, world)
    sql("UPDATE jobs SET delivered_at = now() WHERE id = %s", (first["id"],), fetch=False)
    second = new_job(api, world, recheck_of_job_id=first["id"])
    return first["id"], second["id"]


def _diff(base: str, job: str, client: str) -> None:
    sql("""INSERT INTO rediag_diffs (client_id, job_id, baseline_job_id, efm_sha256_before, efm_sha256_after,
               metric_id, view, period_before, period_after, value_before, value_after, display_before, display_after,
               tag_before, tag_after, basis_before, basis_after, comparable, change_kind, change_dec, pct_change,
               direction, wording, engines_equal, rule_version)
           VALUES (%s, %s, %s, '\\x01', '\\x02', 'revenue_invoiced', 'quarter', 'FY2026Q1', 'FY2026Q2', 100, 115,
                   '$100', '$115', 'V', 'V', %s::jsonb, %s::jsonb, true, 'change', 15, 0.15, 'improved', 'improved',
                   true, 'rediagnosis@1')""", (client, job, base, json.dumps({"x": 1}), json.dumps({"x": 1})),
        fetch=False)
    sql("""INSERT INTO rediag_restatements (client_id, job_id, baseline_job_id, metric_id, period, value_before,
               value_after, source_before, source_after)
           VALUES (%s, %s, %s, 'revenue_invoiced', 'FY2026Q1', 100, 101, '{}', '{}')""", (client, job, base),
        fetch=False)


def test_since_last_time_for_a_recheck_job(api, world):
    base, job = _recheck(api, world)
    _diff(base, job, world.synthetic_client)
    r = api.as_(world.owner).get(f"/api/jobs/{job}/since-last-time")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["isRecheck"] is True and body["title"] == "Since last time"
    row = body["views"][0]["rows"][0]
    assert row["sentence"] == "Sales invoiced: $100 in FY2026Q1, $115 in FY2026Q2 (+15.0%): improved." \
        or row["sentence"].endswith(": improved.")
    assert body["restatements"] == [{"metricId": "revenue_invoiced", "period": "FY2026Q1", "before": "100.0000000000",
                                     "after": "101.0000000000", "confirmed": False}]
    r = api.as_(world.owner).get(f"/api/jobs/{base}/since-last-time")
    assert r.json()["isRecheck"] is False


def test_a_person_confirms_a_restatement_once(api, world):
    base, job = _recheck(api, world)
    _diff(base, job, world.synthetic_client)
    body = {"metric_id": "revenue_invoiced", "period": "FY2026Q1"}
    r = api.as_(world.analyst2).post(f"/api/jobs/{job}/restatements/confirm", body)
    assert r.status_code in (403, 404), r.text                          # not on this job
    r = api.as_(world.owner).post(f"/api/jobs/{job}/restatements/confirm", body)
    assert r.status_code == 200, r.text
    assert r.json()["confirmed"] is True
    left = sql("SELECT value_before::text, confirmed_by::text FROM rediag_restatements WHERE job_id = %s", (job,))
    assert left == [("100.0000000000", world.owner.id)], "both values stay; the earlier one is never replaced"
    assert any(o == "ok" for o, *_ in audit_rows(world.owner.id, "rediagnosis.restatement_confirm"))
    r = api.as_(world.owner).post(f"/api/jobs/{job}/restatements/confirm", body)
    assert r.status_code == 404


def test_plan_and_report_say_plainly_when_there_is_nothing_yet(api, world):
    r = api.as_(world.owner).get(f"/api/clients/{world.synthetic_client}/rediagnosis")
    assert r.status_code == 200, r.text
    assert "plan" in r.json()
    job = new_job(api, world)
    r = api.as_(world.owner).get(f"/api/jobs/{job['id']}/before-after")
    assert r.json()["report"] is None and "approved" in r.json()["note"]


def test_home_lists_a_due_recheck_for_the_person_who_ran_the_job(api, world):
    from tests.api.conftest import check_schema
    base, _job = _recheck(api, world)
    sql("""INSERT INTO rediag_plans (client_id, baseline_job_id, next_due, state, assignee_tz)
           VALUES (%s, %s, current_date, 'due', 'UTC')""", (world.synthetic_client, base), fetch=False)
    body = api.as_(world.owner).get("/api/home").json()
    check_schema("home.get", "response", body)
    due = [n for n in body["needs"] if n["type"] == "recheck"]
    assert due and due[0]["text"].startswith("Quarterly re-check due: ")
    assert due[0]["href"] == f"/new?client={world.synthetic_client}&recheck_of={base}"
    assert not [n for n in api.as_(world.reviewer).get("/api/home").json()["needs"] if n["type"] == "recheck"]


def test_since_last_time_carries_how_the_last_forecast_did(api, world):
    """A-13: the forecast strip inside "Since last time" comes from forecast_checks; a miss is listed like a hit."""
    import uuid
    base, job = _recheck(api, world)
    _diff(base, job, world.synthetic_client)
    for result, period in (("inside", "FY2026Q1"), ("below", "FY2026Q2")):
        sql("""INSERT INTO forecast_checks (job_id, client_id, previous_job_id, kind, previous_ref, period, result,
                                            detail_enc) VALUES (%s, %s, %s, 'forecast', %s, %s, %s, '{}')""",
            (job, world.synthetic_client, base, str(uuid.uuid4()), period, result), fetch=False)
    fc = api.as_(world.owner).get(f"/api/jobs/{job}/since-last-time").json()["forecastCheck"]
    assert fc["title"] == "How our last forecast did"
    assert fc["summary"] == "1 of 2 forecasts from your last review landed inside their range."
    assert sorted(x["resultText"] for x in fc["forecasts"]) == ["Came in below the range", "Landed inside the range"]
    assert fc["note"] == "Misses are shown with the same weight as hits."


def test_a_lapsed_plan_is_restarted_by_the_job_owner_and_shows_on_home(api, world):
    """Owner decision 2026-12-02 ("ask a person"): Home asks the job owner; analyst2 (not the owner) is refused; the
    owner restarts it once; a second restart is refused because nothing is lapsed any more."""
    base, _job = _recheck(api, world)
    sql("""INSERT INTO rediag_plans (client_id, baseline_job_id, next_due, state, assignee_tz, lapsed_at,
                                     restart_offered_at)
           VALUES (%s, %s, '2026-10-15', 'lapsed', 'UTC', now(), now())""", (world.synthetic_client, base), fetch=False)
    needs = api.as_(world.owner).get("/api/home").json()["needs"]
    ask = [n for n in needs if n["type"] == "recheck_restart"]
    assert ask and ask[0]["action"] == "restart_recheck" and ask[0]["clientId"] == world.synthetic_client
    assert ask[0]["text"].endswith("Restart quarterly tracking?")

    path = f"/api/clients/{world.synthetic_client}/rediagnosis/restart"
    r = api.as_(world.analyst2).post(path, {})
    assert r.status_code in (403, 404), r.text
    r = api.as_(world.owner).post(path, {})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "scheduled" and r.json()["restarted"] is True
    assert sql("SELECT state, restarted_by::text FROM rediag_plans WHERE baseline_job_id = %s", (base,)) == [
        ("scheduled", world.owner.id)]
    assert api.as_(world.owner).post(path, {}).status_code == 409
    assert any(o == "ok" for o, *_ in audit_rows(world.owner.id, "rediagnosis.restart"))
