"""AT-2.9 (registry part): every action of 02 §19.5 is in registry/actions.yaml with the fields 02 §19.1 asks for;
every row of 02 §5.6 is in registry/settings.yaml with the same snapshot/live mark; every action this phase's API
serves is a real route, and every /api route is a registry action.

The independent truth is the spec text itself (build/02-ARCHITECTURE.md), parsed here, not the registry."""

from __future__ import annotations

import json
import re

import pytest
import yaml

from tests.api.conftest import REPO

SPEC = (REPO / "build/02-ARCHITECTURE.md").read_text(encoding="utf-8")
ACTIONS = yaml.safe_load((REPO / "registry/actions.yaml").read_text(encoding="utf-8"))
BY_ID = {a["id"]: a for a in ACTIONS}
SETTINGS = yaml.safe_load((REPO / "registry/settings.yaml").read_text(encoding="utf-8"))
EXCEPTIONS = {
    "web_only": {"signoff.approve", "auth.password", "auth.totp", "auth.enrol", "auth.csrf", "auth.callback",
                 "auth.logout", "jobs.createDraft", "uploads.complete", "uploadLinks.open", "sites.standalone",
                 "xtest.go_ahead", "facts.sales_rate",    # web only for now (owner OK 2026-11-19)
                 "analysis.sales_go_ahead",
                 "signoffLinks.open"},                     # the chat hand-off link: owner OK 2026-11-26
    "client_facing": {"connectLinks.open", "dashboards.get", "viewers.login"},
}
# Approved after 02 was written, and not in its tables yet. CLAUDE.md §9.1: where 02 does not yet list a name, the
# later chapters and approvals apply. Each one names its approval in the registry file; listed here by name only, so
# anything else missing from 02 still fails.
LATER_ACTIONS = {"matching.get", "matching.reject"}            # sub-step 8a: spec C7 #29 §8.3, Q11 / D11 (2026-10-22)
LATER_ACTIONS |= {"analysis.release"}   # step 10 release before analysis: PROGRESS D27, owner OK 2026-11-20
LATER_ACTIONS |= {"playbook.sections", "playbook.editText"}   # Task H item 1: PROGRESS D141, owner OK 2026-11-22
LATER_ACTIONS |= {"signoffLinks.open"}   # opens pg_signoff_start's hand-off link (06 S-10 f): owner OK 2026-11-26
LATER_ACTIONS |= {"xtest.go_ahead", "facts.sales_rate",       # decisions the engine reads (decision E; record_rate)
                  "analysis.sales_go_ahead"}                  # owner rule 2026-11-19: S09 sales go-ahead
# the three of testing-mvp: owner OK 2026-11-19 (job J-2026-F221E9), named in registry/actions.yaml
LATER_SETTINGS = {
    "compute_test", "cross_metric_tolerance", "freeze", "labels", "xtests",   # steps 6-8: 04 §3, §9.4; R-035-R-037
    "matching", "match_batch_receipts",                       # 04 §10.2b, item 102; spec C7 #29 §2.2 (2026-10-22)
    "segments", "receivable_age_bands",                       # 04 §10.2 segment metrics; owner 2026-10-24 (part A4)
    "step_minutes",                                           # 04 §3 "Time" per step; decision 15
}
# Mock routes kept for apps/dashboard and the dev console until their real actions are built (not registry actions).
LEGACY_MOCK_ROUTES = {("GET", "/api/jobs"), ("POST", "/api/jobs/{job_id}/run"), ("GET", "/api/jobs/{job_id}/figures"),
                      ("GET", "/api/jobs/{job_id}/extraction/{file_id}")}


def _cells(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def spec_actions() -> dict[str, list[str]]:
    section = SPEC[SPEC.index("### 19.5 The action list"):SPEC.index("### 19.6 Request and response bodies")]
    return {_cells(line)[0].strip("`"): _cells(line) for line in section.splitlines() if line.startswith("| `")}


def spec_settings() -> dict[str, str]:
    section = SPEC[SPEC.index("### 5.6 Settings"):SPEC.index("## 6. File storage")]
    out = {}
    for line in section.splitlines():
        if line.startswith("| `"):
            cells = _cells(line)
            out[re.match(r"`([a-z_]+)`", cells[0]).group(1)] = cells[-1]
    return out


def test_every_spec_action_is_in_the_registry_once():
    ids = [a["id"] for a in ACTIONS]
    assert len(ids) == len(set(ids)), "duplicate action ids"
    missing = set(spec_actions()) - set(ids)
    extra = set(ids) - set(spec_actions()) - LATER_ACTIONS
    assert not missing, f"02 §19.5 actions missing from registry/actions.yaml: {sorted(missing)}"
    assert not extra, f"registry actions not in 02 §19.5: {sorted(extra)}"
    assert len(ids) >= 120


@pytest.mark.parametrize("action", ACTIONS, ids=lambda a: a["id"])
def test_registry_entry_has_the_fields_of_02_19_1(action):
    for key in ("id", "class", "exception", "method", "path", "request", "response", "permission", "audit",
                "idempotent", "mcp", "panel", "web", "api", "api_excluded", "doors_switch"):
        assert key in action, f"{action['id']}: no {key}"
    assert action["class"] in ("normal", "web_only", "ai_only", "client_facing")
    assert action["exception"] == (None if action["class"] == "normal" else action["class"])
    if action["class"] in EXCEPTIONS:
        assert action["id"] in EXCEPTIONS[action["class"]], "exceptions are allowed by name only (02 §19.1)"
    for cls, names in EXCEPTIONS.items():
        if action["id"] in names:
            assert action["class"] == cls
    assert action["audit"], "every action has an audit event"
    perm = action["permission"]
    assert perm["roles"] or perm["rules"], "every action has a permission rule"
    assert set(perm["roles"]) <= {"admin", "analyst", "reviewer", "builder"}
    if action["rw"] == "W" and action["method"] in ("POST", "PATCH", "PUT", "DELETE"):
        assert action["idempotent"] is True, "every write needs an Idempotency-Key (02 §19.3)"
    if action["id"] in LATER_ACTIONS:
        return                                                # no 02 row to compare its path with yet
    spec_path = re.search(r"`(/[^`?]+)", spec_actions()[action["id"]][1])
    if spec_path:
        assert action["path"] == spec_path.group(1)


def test_phase_two_api_actions_have_schemas_permission_and_audit():
    """AT-2.9: every action this part serves has a JSON Schema (request for writes, response always)."""
    built = [a for a in ACTIONS if a.get("phase2") == "G"]
    assert {a["id"] for a in built} >= {
        "home.get", "clients.list", "clients.create", "clients.get", "reviewers.candidates", "sources.catalog",
        "jobs.createDraft", "jobs.create", "jobs.get", "jobs.technical", "jobs.filesComplete",
        "jobs.checkEveryNumber", "questions.list", "signoff.view", "rules.get", "rules.update"}
    for a in built:
        paths = [a["response"]] + ([a["request"]] if a["method"] != "GET" else [])
        for p in paths:
            assert p, f"{a['id']}: schema missing"
            schema = json.loads((REPO / p).read_text(encoding="utf-8"))
            assert schema.get("$schema"), p
            if p.endswith(".request.json"):
                assert schema.get("additionalProperties") is False, f"{p}: unknown fields must be refused"
            assert '"number"' not in json.dumps(schema), f"{p}: no number type (CLAUDE.md §9.2 item 97)"


def test_every_schema_file_in_schemas_api_is_named_by_an_action():
    named = {a[k] for a in ACTIONS for k in ("request", "response") if a[k]}
    files = {f"schemas/api/{p.name}" for p in (REPO / "schemas/api").glob("*.json")}
    assert files - named <= {"schemas/api/error.json"}, f"orphan schemas: {sorted(files - named)}"


def test_routes_and_registry_agree():
    from services.api.main import app

    routes = set()

    def walk(items, prefix=""):
        for r in items:
            if hasattr(r, "original_router"):            # newer FastAPI wraps included routers
                walk(r.original_router.routes, prefix + (r.original_router.prefix or ""))
                continue
            path = prefix + getattr(r, "path", "")
            for m in getattr(r, "methods", ()) or ():
                if m in ("GET", "POST", "PATCH", "PUT", "DELETE") and path.startswith("/api/"):
                    routes.add((m, path))

    walk(app.routes)
    mine = {(a["method"], a["path"]) for a in ACTIONS if a.get("phase2") == "G"}
    assert mine <= routes, f"registry actions with no route: {sorted(mine - routes)}"
    registered = {(a["method"], a["path"]) for a in ACTIONS if a["method"]}
    stray = {r for r in routes - registered - LEGACY_MOCK_ROUTES if not r[1].startswith(("/api/auth", "/api/activity"))}
    # Parts B, C and D add their own routes in parallel; only flag routes in this part's files.
    from services.api.routes import clients, home, jobs, settings
    ours = set()
    for mod in (clients, home, jobs, settings):
        for r in mod.router.routes:
            for m in r.methods:
                ours.add((m, r.path))
    assert not (stray & ours), f"routes in part G's files that are not registry actions: {sorted(stray & ours)}"


def test_every_settings_row_of_02_5_6_is_in_the_registry():
    spec = spec_settings()
    rows = {s["key"]: s for s in SETTINGS}
    extra = set(rows) - set(spec) - LATER_SETTINGS
    assert set(spec) <= set(rows) and not extra, f"missing {sorted(set(spec) - set(rows))}, extra {sorted(extra)}"
    for key, applies_text in spec.items():
        expected = "snapshot" if applies_text.startswith("snapshot") else "live"
        assert rows[key]["applies"] == expected, f"{key}: 02 §5.6 says {expected}"
    for s in SETTINGS:
        assert s["who"] in ("admin", "owner")
        assert (s["allowed"] is None) == s["locked"], f"{s['key']}: locked rows accept no values"
        assert s["who"] == ("owner" if s["locked"] else "admin")
    # The defaults the chapters name (spot checks against the spec text)
    assert rows["single_source_policy"]["default"] == "continue_marked"
    assert rows["reviewers_can_start_jobs"]["default"] is False
    assert rows["check_every_number_default"]["default"] is False
    assert rows["approver_rule"]["default"] == "any_eligible"
    assert rows["verification_coverage"]["default"]["sample_size"] == 919
    assert rows["approver_rule"]["applies"] == "live" and rows["client_visibility"]["applies"] == "live"


def test_settings_table_is_seeded_from_the_registry(world):
    from tests.api.conftest import sql

    stored = {k for (k,) in sql("SELECT key FROM settings")}
    assert {s["key"] for s in SETTINGS} <= stored
