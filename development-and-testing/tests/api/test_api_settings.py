"""Settings → Rules (rules.get / rules.update; 02 §5.6, 05 §6.7.4): everyone reads, only admins change; locked rows
never change; values are range-checked; every change is an audit row; snapshot vs live is said in the reply."""

from __future__ import annotations

from tests.api.conftest import audit_rows, check_schema, sql


def test_rules_get_lists_every_row(api, world):
    r = api.as_(world.owner).get("/api/rules")
    assert r.status_code == 200, r.text
    body = r.json()
    check_schema("rules.get", "response", body)
    rows = {x["key"]: x for x in body["rules"]}
    assert rows["single_source_policy"]["value"] == "continue_marked"
    assert rows["single_source_policy"]["default"] == "continue_marked"
    assert rows["retry_limit"]["value"] == {"default": "3", "write": "2"}, "numbers are strings in JSON"
    assert rows["verification_coverage"]["value"]["sample_size"] == "919"
    assert rows["approver_rule"]["applies"] == "live" and rows["retry_limit"]["applies"] == "snapshot"
    assert rows["stage_lock"]["locked"] is True
    assert body["canEdit"] is False
    assert api.as_(world.admin).get("/api/rules").json()["canEdit"] is True


def test_only_admins_change_rules(api, world, keep_settings):
    r = api.as_(world.owner).patch("/api/rules", {"changes": {"single_source_policy": "wait_for_twin"}})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    assert audit_rows(world.owner.id, "rules.update")[-1][:2] == ("refused", "REFUSED_ROLE")


def test_admin_changes_snapshot_and_live_rows(api, world, keep_settings):
    body = {"changes": {"single_source_policy": "wait_for_twin", "retry_limit": {"default": "4", "write": "2"}}}
    r = api.as_(world.admin).patch("/api/rules", body)
    assert r.status_code == 200, r.text
    check_schema("rules.update", "request", body)
    check_schema("rules.update", "response", r.json())
    assert r.json()["message"] == "Rules saved. They apply to new jobs from now on."
    stored = dict(sql("SELECT key, value FROM settings WHERE key IN ('single_source_policy', 'retry_limit')"))
    assert stored == {"single_source_policy": "wait_for_twin", "retry_limit": {"default": 4, "write": 2}}
    assert sql("SELECT updated_by::text FROM settings WHERE key = 'retry_limit'")[0][0] == world.admin.id
    r = api.as_(world.admin).patch("/api/rules", {"changes": {"approver_rule": "assigned_only"}})
    assert r.json()["message"].startswith("Rules saved. Who can approve and who can see clients changed now")
    rows = audit_rows(world.admin.id, "rules.update")
    assert [x[0] for x in rows[-3:]] == ["ok", "ok", "ok"]


def test_locked_unknown_and_out_of_range_values_are_refused(api, world, keep_settings):
    r = api.as_(world.admin).patch("/api/rules", {"changes": {"strict_reviewer_independence": False}})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    for changes in ({"no_such_rule": True}, {"retry_limit": {"default": "9", "write": "2"}},
                    {"approver_rule": "anyone"}, {"radar_max_items": "7"}, {"quote_request_to": "not-an-email"},
                    {"followup_cadence_days": ["90", "30"]}, {"verification_coverage": {"money_share": "0.2"}}):
        r = api.as_(world.admin).patch("/api/rules", {"changes": changes})
        assert r.status_code == 422, (changes, r.text)
        assert r.json()["error"]["reason"] == "SCHEMA"
    assert sql("SELECT value FROM settings WHERE key = 'approver_rule'")[0][0] == "any_eligible"


def test_partial_object_change_keeps_the_other_fields(api, world, keep_settings):
    r = api.as_(world.admin).patch("/api/rules", {"changes": {"verification_coverage": {"money_share": "0.90"}}})
    assert r.status_code == 200, r.text
    v = sql("SELECT value FROM settings WHERE key = 'verification_coverage'")[0][0]
    assert v["money_share"] == "0.90" and v["sample_size"] == 919
