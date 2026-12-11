"""Analysis input gate (Task 1): the checks and decision rules, with no database.

Every case starts from evidence where all 44 checks pass, changes one thing, and asserts which check reacts,
how, and the final PASS / REVIEW / FAIL. Synthetic data only.
"""

from __future__ import annotations

import itertools
import json
from dataclasses import fields, replace
from datetime import date, timedelta
from typing import Any, Callable

import pytest

from pg.analysis.input_gate import contract
from pg.analysis.input_gate.checks import CHECK_IDS, CheckResult, decide, evaluate
from pg.analysis.input_gate.evidence import Evidence, FileRow, GateRequest
from pg.core.errors import TivorError
from tests.analysis.model_builder import (BUILT, FILE_SHAS, MODEL_KEY, OWNER_ID, base_doc, good_evidence,
                                          locator_file, seal, with_doc)


def results(ev: Evidence) -> dict[str, CheckResult]:
    return {c.check_id: c for c in evaluate(ev).checks}


def metric(doc: dict, metric_id: str, period: str = "FY2021") -> dict:
    return next(m for m in doc["metrics"] if m["id"] == metric_id and m["period"] == period)


# --- the baseline --------------------------------------------------------------------------------------------

def test_valid_locked_released_model_passes():
    decision = evaluate(good_evidence())
    assert decision.status == "PASS" and decision.admitted
    assert [c.check_id for c in decision.checks] == list(CHECK_IDS)
    assert all(c.status == "pass" for c in decision.checks), [c for c in decision.checks if c.status != "pass"]
    assert decision.reason_codes == ()
    assert decision.efm_version == 1 and decision.efm_version_id and decision.efm_sha256
    assert decision.evaluated_at is not None and decision.gate_version == "2"


def test_result_carries_ids_status_reasons_explanations_and_evidence():
    out = evaluate(replace(good_evidence(), open_escalations=1)).to_dict()
    assert out["schema"] == "analysis_input_gate.v1" and out["status"] == "REVIEW" and out["admitted"] is False
    v08 = next(c for c in out["checks"] if c["check_id"] == "V08")
    assert v08 == {**v08, "status": "review", "severity": "review", "reason_code": "ESCALATION_OPEN", "pass": False}
    assert v08["explanation"] and "ESCALATION_OPEN" in out["reason_codes"]
    assert any(ref.startswith("efm_versions:") for c in out["checks"] for ref in c["evidence_refs"])
    json.dumps(out)                                      # serialisable as is


# --- one change -> one reaction (check id, its status, reason code, final status) ----------------------------

def _model(ev, **changes):
    return replace(ev, models=(replace(ev.models[0], **changes),))


def _job(ev, **changes):
    return replace(ev, job=replace(ev.job, **changes))


def _release(ev, **changes):
    return replace(ev, releases=(replace(ev.releases[0], **changes),))


def _step(ev, n, **changes):
    return replace(ev, steps={**ev.steps, n: replace(ev.steps[n], **changes)})


def _no_year(ev, year="FY2022"):
    ev = with_doc(ev, lambda d: (d["periods"].remove(year), d.__setitem__(
        "metrics", [m for m in d["metrics"] if m["period"] != year])))
    return replace(ev, provenance_files={k: v for k, v in ev.provenance_files.items() if year not in k})


def _prov(ev, year, data):
    key = contract.provenance_key(MODEL_KEY, f"prov/revenue_invoiced/{year}.json")
    return replace(ev, provenance_files={**ev.provenance_files, key: data})


CASES: list[tuple[str, Callable[[Evidence], Evidence], str, str, str, str]] = [
    # name, change, check, check status, reason code, final status
    ("no job", lambda e: replace(e, job=None), "E01", "fail", "JOB_NOT_FOUND", "FAIL"),
    ("job cancelled", lambda e: _job(e, status="cancelled"), "E01", "fail", "JOB_NOT_ACTIVE", "FAIL"),
    ("no model at all", lambda e: replace(e, model_count=0, latest_version=None, models=()), "E02", "fail",
     "MODEL_NOT_FOUND", "FAIL"),
    ("no such version", lambda e: replace(e, request=GateRequest(e.request.job_id, 2), models=()), "E02", "fail",
     "VERSION_NOT_FOUND", "FAIL"),
    ("ambiguous version", lambda e: replace(e, models=e.models * 2), "E02", "fail", "VERSION_AMBIGUOUS", "FAIL"),
    ("other client's model", lambda e: _model(e, client_id="00000000-0000-4000-8000-00000000c999"), "E03", "fail",
     "MODEL_CLIENT_MISMATCH", "FAIL"),
    ("expected fingerprint differs", lambda e: replace(e, request=GateRequest(e.request.job_id, 1, "0" * 64)), "E04",
     "fail", "FINGERPRINT_MISMATCH", "FAIL"),
    ("current version unset", lambda e: _job(e, current_efm_id=None), "E05", "fail", "CURRENT_VERSION_UNSET", "FAIL"),
    ("newer version exists", lambda e: replace(e, latest_version=2), "E05", "fail", "VERSION_SUPERSEDED", "FAIL"),
    ("model not locked by the database", lambda e: replace(e, locked_tables=frozenset({"fact_store_versions"})),
     "L01", "fail", "NOT_LOCKED", "FAIL"),
    ("lock unknown", lambda e: replace(e, locked_tables=None), "L01", "fail", "LOCK_UNKNOWN", "FAIL"),
    ("model file missing", lambda e: replace(e, model_raw=None, model_read_error="missing"), "L02", "fail",
     "MODEL_FILE_MISSING", "FAIL"),
    ("float in model file", lambda e: replace(e, model_raw=e.model_raw.replace(b'"1000.000000"', b"1000.5", 1)),
     "S01", "fail", "FLOAT_IN_FILE", "FAIL"),
    ("model file not canonical", lambda e: replace(e, model_raw=json.dumps(json.loads(e.model_raw), indent=1).encode()),
     "S01", "fail", "NOT_CANONICAL", "FAIL"),
    ("model file changed after locking",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced").__setitem__("value", "9000.000000"), reseal=False),
     "L03", "fail", "MODEL_CHANGED", "FAIL"),
    ("required field missing", lambda e: with_doc(e, lambda d: d.pop("xtests")), "S02", "fail",
     "REQUIRED_FIELD_MISSING", "FAIL"),
    ("required field wrong type", lambda e: with_doc(e, lambda d: d.__setitem__("periods", "FY2021")), "S02", "fail",
     "FIELD_WRONG_TYPE", "FAIL"),
    ("fact store link wrong", lambda e: replace(e, fact_store=replace(e.fact_store, merkle_root=b"\x02" * 32)),
     "L04", "fail", "FACT_STORE_LINK_MISMATCH", "FAIL"),
    ("undefined field in model", lambda e: with_doc(e, lambda d: d.__setitem__("notes", [])), "S03", "review",
     "UNKNOWN_FIELD", "REVIEW"),
    ("model names another currency", lambda e: with_doc(e, lambda d: d.__setitem__("currency", "INR")), "S04", "fail",
     "MODEL_IDENTITY_MISMATCH", "FAIL"),
    ("tag does not match status",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced").__setitem__("tag", "A")), "S05", "fail",
     "METRIC_INVALID", "FAIL"),
    ("unknown figure status",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced").__setitem__("status", "probably_fine")), "S05",
     "fail", "METRIC_INVALID", "FAIL"),
    ("money at the wrong scale",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced").__setitem__("value", "1000.5")), "S06", "fail",
     "VALUE_FORMAT", "FAIL"),
    ("figure listed twice",
     lambda e: with_doc(e, lambda d: d["metrics"].append(dict(metric(d, "contribution_pct")))), "S07", "fail",
     "DUPLICATE_METRIC", "FAIL"),
    ("metric registry unavailable", lambda e: replace(e, known_metric_ids=None), "S08", "review",
     "METRIC_REGISTRY_UNAVAILABLE", "REVIEW"),
    ("figure not in the registry", lambda e: replace(e, known_metric_ids=frozenset({"revenue_invoiced"})), "S08",
     "fail", "METRIC_UNKNOWN", "FAIL"),
    ("declared required figure missing",
     lambda e: with_doc(e, lambda d: d.__setitem__("required_metrics", ["cogs"])), "S09", "fail",
     "REQUIRED_FIGURE_MISSING", "FAIL"),
    ("compute step failed", lambda e: _step(e, 8, status="failed"), "V01", "fail", "COMPUTE_STEP_NOT_PASSED", "FAIL"),
    ("compute step for another version", lambda e: _step(e, 8, efm_version=2), "V01", "fail",
     "COMPUTE_STEP_OTHER_VERSION", "FAIL"),
    ("compute step missing", lambda e: replace(e, steps={6: e.steps[6], 9: e.steps[9]}), "V01", "fail",
     "COMPUTE_STEP_MISSING", "FAIL"),
    ("compute check failed", lambda e: replace(e, step8_gate=replace(e.step8_gate, passed=False)), "V02", "fail",
     "COMPUTE_GATE_FAILED", "FAIL"),
    ("compute check missing", lambda e: replace(e, step8_gate=None), "V02", "fail", "COMPUTE_GATE_MISSING", "FAIL"),
    ("compute check for an older attempt", lambda e: _step(e, 8, attempt=2), "V02", "fail", "COMPUTE_GATE_STALE",
     "FAIL"),
    ("engines differ", lambda e: _model(e, engines_equal=False), "V03", "fail", "ENGINES_DIFFER", "FAIL"),
    ("x-tests failed", lambda e: _model(e, xtests_passed=False), "V04", "fail", "XTESTS_FAILED", "FAIL"),
    ("x-tests unknown", lambda e: _model(e, xtests_passed=None), "V04", "fail", "XTESTS_FAILED", "FAIL"),
    ("trace sample unknown", lambda e: replace(e, fact_store=replace(e.fact_store, trace_sample_passed=None)), "V05",
     "fail", "TRACE_SAMPLE_UNKNOWN", "FAIL"),
    ("freeze not passed", lambda e: _step(e, 6, status="escalated"), "V05", "fail", "FREEZE_NOT_PASSED", "FAIL"),
    ("questions open", lambda e: replace(e, open_questions=2), "V06", "review", "QUESTIONS_OPEN", "REVIEW"),
    ("questions unknown", lambda e: replace(e, open_questions=None), "V06", "review", "QUESTIONS_UNKNOWN", "REVIEW"),
    ("answer after build", lambda e: replace(e, last_answer_at=BUILT + timedelta(minutes=1)), "V07", "fail",
     "ANSWERS_NOT_APPLIED", "FAIL"),
    ("escalation open", lambda e: replace(e, open_escalations=1), "V08", "review", "ESCALATION_OPEN", "REVIEW"),
    ("blocking finding open", lambda e: replace(e, open_blocking_findings=1), "V09", "review",
     "BLOCKING_FINDING_OPEN", "REVIEW"),
    ("other metric registry", lambda e: _job(e, registry_sha="other"), "V10", "fail", "REGISTRY_MISMATCH", "FAIL"),
    ("no release", lambda e: replace(e, releases=()), "A01", "fail", "RELEASE_MISSING", "FAIL"),
    ("release lookup missing", lambda e: replace(e, releases=None), "A01", "fail", "RELEASE_MISSING", "FAIL"),
    ("release through elicitation", lambda e: _release(e, via="elicitation"), "A01", "fail",
     "RELEASE_CHANNEL_INVALID", "FAIL"),
    ("released by the job owner", lambda e: _release(e, decided_by=OWNER_ID), "A02", "fail", "RELEASE_BY_OWNER",
     "FAIL"),
    ("released by an analyst", lambda e: _release(e, roles=("analyst",)), "A03", "fail", "RELEASE_NOT_AUTHORISED",
     "FAIL"),
    ("released by a suspended user", lambda e: _release(e, user_status="suspended"), "A03", "fail",
     "RELEASE_NOT_AUTHORISED", "FAIL"),
    ("released before the build", lambda e: _release(e, decided_at=BUILT - timedelta(minutes=1)), "A04", "fail",
     "RELEASE_BEFORE_BUILD", "FAIL"),
    ("release not audited", lambda e: _release(e, audit_seq=None), "A05", "fail", "RELEASE_NOT_AUDITED", "FAIL"),
    ("period id in the other client form", lambda e: with_doc(e, lambda d: d["periods"].append("FY24-25")), "P01",
     "fail", "PERIOD_ID_INVALID", "FAIL"),
    ("Tivor Live week id", lambda e: with_doc(e, lambda d: d["periods"].append("W2026-01")), "P01", "fail",
     "PERIOD_ID_INVALID", "FAIL"),
    ("unresolved latest quarter", lambda e: with_doc(e, lambda d: d["periods"].append("LATESTQ")), "P01", "fail",
     "PERIOD_ID_INVALID", "FAIL"),
    ("period listed twice", lambda e: with_doc(e, lambda d: d["periods"].append("FY2021")), "P02", "fail",
     "PERIOD_DUPLICATE", "FAIL"),
    ("figure in an undeclared period",
     lambda e: with_doc(e, lambda d: metric(d, "contribution_pct", "FY2023").__setitem__("period", "FY2020")), "P03",
     "fail", "PERIOD_UNDECLARED", "FAIL"),
    ("model drops a year the files cover", _no_year, "P04", "fail", "PERIOD_MISSING", "FAIL"),
    ("no checked files", lambda e: replace(e, files=()), "P04", "fail", "NO_IN_SCOPE_FILES", "FAIL"),
    ("checked file without a period",
     lambda e: replace(e, files=(replace(e.files[0], period_to=None),) + e.files[1:]), "P04", "fail",
     "FILE_PERIOD_UNKNOWN", "FAIL"),
    # a quarter inside a declared full year is that year's month-wise figures, not a part-year (dbb5e37)
    ("part-year period outside the records", lambda e: with_doc(e, lambda d: d["periods"].append("FY2024Q1")), "P06",
     "review", "PARTIAL_PERIOD_INCONSISTENT", "REVIEW"),
    ("checked figure without locators",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced")["provenance"].pop("locators_ref")), "R01", "fail",
     "PROVENANCE_MISSING", "FAIL"),
    ("checked figure without provenance",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced").__setitem__("provenance", None)), "R01", "fail",
     "PROVENANCE_MISSING", "FAIL"),
    ("locator file missing", lambda e: _prov(e, "FY2021", None), "R02", "fail", "PROVENANCE_REF_MISSING", "FAIL"),
    ("locator path leaves the model folder",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced")["provenance"].__setitem__(
         "locators_ref", "../../../other-client/x.json")), "R02", "fail", "PROVENANCE_REF_OUTSIDE", "FAIL"),
    ("locator count differs", lambda e: _prov(e, "FY2021", locator_file(FILE_SHAS["FY2021"], 2)), "R03", "fail",
     "PROVENANCE_COUNT_MISMATCH", "FAIL"),
    ("traces to a file not in this job", lambda e: _prov(e, "FY2021", locator_file(b"\x09" * 32)), "R03", "fail",
     "PROVENANCE_SOURCE_UNKNOWN", "FAIL"),
    ("locators without file fingerprints", lambda e: _prov(e, "FY2021", b'[{"x":1},{"x":2},{"x":3}]'), "R03",
     "review", "PROVENANCE_FORMAT_UNDEFINED", "REVIEW"),
    ("derived figure names no source",
     lambda e: with_doc(e, lambda d: metric(d, "contribution_pct").__setitem__("depends_on", [])), "R04", "fail",
     "DERIVATION_UNTRACEABLE", "FAIL"),
    ("dependency on a missing client fact",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced").__setitem__("depends_on", ["fact:F-0999"])),
     "R05", "fail", "FACT_NOT_FOUND", "FAIL"),
    ("dependency on a file label",
     lambda e: with_doc(e, lambda d: metric(d, "revenue_invoiced").__setitem__("depends_on", ["file:F3"])), "R05",
     "review", "FILE_LABEL_UNRESOLVED", "REVIEW"),
    ("assumption resting on nothing",
     lambda e: with_doc(e, lambda d: metric(d, "contribution_pct").update(status="assumption", tag="A",
                                                                           depends_on=[])), "R06", "review",
     "ASSUMPTION_UNSOURCED", "REVIEW"),
]


@pytest.mark.parametrize("name,change,check_id,check_status,reason,final", CASES, ids=[c[0] for c in CASES])
def test_one_change_one_reaction(name, change, check_id, check_status, reason, final):
    ev = change(good_evidence())
    decision = evaluate(ev)
    got = {c.check_id: c for c in decision.checks}[check_id]
    assert (got.status, got.reason_code) == (check_status, reason), got.explanation
    assert got.explanation
    assert decision.status == final and decision.admitted is (final == "PASS")
    assert reason in decision.reason_codes


def test_every_check_has_a_case():
    covered = {c[2] for c in CASES} | {"P05"}                         # P05 has its own tests below
    assert covered == set(CHECK_IDS), set(CHECK_IDS) - covered


# --- task spec cases not covered above by name ---------------------------------------------------------------

def test_validation_review_is_not_admitted_and_validation_fail_is_fail():
    assert evaluate(replace(good_evidence(), open_questions=1)).status == "REVIEW"
    assert evaluate(_step(good_evidence(), 8, status="failed")).status == "FAIL"


def test_missing_mandatory_approval_is_not_admitted():
    decision = evaluate(replace(good_evidence(), releases=()))
    assert not decision.admitted and decision.status == "FAIL"


def test_release_not_required_by_setting_is_recorded_not_applicable():
    decision = evaluate(replace(good_evidence(), release_required=False, releases=()))
    a = [c for c in decision.checks if c.group == "approval"]
    assert {c.status for c in a} == {"not_applicable"} and decision.status == "PASS"
    assert all(c.reason_code == "RELEASE_NOT_REQUIRED" for c in a)


def test_unknown_setting_means_release_required():
    assert evaluate(replace(good_evidence(), release_required=None, releases=())).status == "FAIL"


def test_coverage_gap_is_review_until_a_person_accepts_it():
    def two_years(e):
        e = _no_year(e, "FY2021")
        return replace(e, files=tuple(f for f in e.files if f.id != "file-FY2021"))

    ev = two_years(good_evidence())
    p05 = results(ev)["P05"]
    assert (p05.status, p05.reason_code) == ("review", "COVERAGE_GAP") and evaluate(ev).status == "REVIEW"
    accepted = _job(ev, gaps_accepted_at=BUILT)
    assert results(accepted)["P05"].status == "pass" and evaluate(accepted).status == "PASS"
    unknown_gap_questions = replace(accepted, open_gap_questions=None)
    assert evaluate(unknown_gap_questions).status == "REVIEW"


def test_hole_between_covered_years_is_review():
    ev = good_evidence()
    ev = replace(ev, files=tuple(f for f in ev.files if f.id != "file-FY2022"))
    ev = _no_year(ev, "FY2022")
    assert results(ev)["P05"].reason_code == "COVERAGE_GAP"


def test_part_year_after_the_full_years_and_inside_the_records_passes():
    ev = with_doc(good_evidence(), lambda d: d["periods"].append("FY2024Q1"))
    ev = replace(ev, files=ev.files + (FileRow("file-q1", FILE_SHAS["FY2023"], date(2024, 1, 1), date(2024, 3, 31)),))
    assert results(ev)["P06"].status == "pass" and evaluate(ev).status == "PASS"


def test_l04_catches_a_wrong_fingerprint_written_inside_the_file():
    ev = good_evidence()
    doc = contract.parse_strict(ev.model_raw)
    doc["efm_sha256"] = "f" * 64                           # the fingerprint excludes this field, so L03 still matches
    ev = replace(ev, model_raw=contract.canonical_bytes(doc))
    r = results(ev)
    assert r["L03"].status == "pass" and r["L04"].reason_code == "FINGERPRINT_FIELD_MISMATCH"


# --- decision rules ------------------------------------------------------------------------------------------

def _result(check_id: str, status: str, severity: str = "critical") -> CheckResult:
    return CheckResult(check_id, "g", severity, status, "X", "x")


def _all(status_by_id: dict[str, str] | None = None, **severity_by_id: str) -> tuple[CheckResult, ...]:
    status_by_id = status_by_id or {}
    return tuple(_result(i, status_by_id.get(i, "pass"), severity_by_id.get(i, "critical")) for i in CHECK_IDS)


def test_critical_failure_with_review_is_fail():
    assert decide(_all({"V06": "review", "V03": "fail"})) == "FAIL"
    assert evaluate(_model(replace(good_evidence(), open_questions=3), engines_equal=False)).status == "FAIL"


@pytest.mark.parametrize("status", ["maybe", "", "PASS", "skipped", None])
def test_unknown_check_status_is_never_pass(status):
    assert decide(_all({"E03": status})) == "FAIL"


def test_not_run_without_a_failure_is_fail():
    assert decide(_all({"R06": "not_run"})) == "FAIL"


def test_not_applicable_outside_the_approval_checks_is_fail():
    assert decide(_all({"V03": "not_applicable"})) == "FAIL"
    assert decide(_all({"A01": "not_applicable"})) == "PASS"


def test_fail_from_a_review_severity_check_is_never_downgraded():
    assert decide(_all({"V06": "fail"}, V06="review")) == "FAIL"


def test_missing_or_repeated_checks_are_fail():
    full = _all()
    assert decide(full) == "PASS"
    assert decide(full[:-1]) == "FAIL"
    assert decide(full + full[-1:]) == "FAIL"
    assert decide(tuple(reversed(full))) == "FAIL"


def test_outcome_is_always_the_worst_result():
    """Property: across combinations of changes, the outcome is the worst single outcome; adding a change
    never improves it."""
    rank = {"PASS": 0, "REVIEW": 1, "FAIL": 2}
    sample = [c for c in CASES if c[0] in {"questions open", "escalation open", "engines differ", "no release",
                                            "undefined field in model", "metric registry unavailable",
                                            "answer after build", "blocking finding open"}]
    for size in (2, 3):
        for combo in itertools.combinations(sample, size):
            ev = good_evidence()
            for case in combo:
                ev = case[1](ev)
            assert evaluate(ev).status == max((c[5] for c in combo), key=rank.get), [c[0] for c in combo]


# Fields where None is a legitimate value, each covered by its own test: observed_at is a timestamp, not
# evidence; model_read_error None = read fine; last_answer_at None = nothing answered; fact_codes is read only
# when a figure names a fact (R05 case); release_required None = required (test_unknown_setting...);
# open_gap_questions is read only when a coverage gap exists (test_coverage_gap...: unknown -> REVIEW);
# id_confirmations is read only when the metric registry is missing (S08; test_prepare_live_fixture.py: no valid
# confirmation -> REVIEW).
EVIDENCE_NOT_OPTIONAL = [f.name for f in fields(Evidence)
                         if f.name not in {"request", "observed_at", "model_read_error", "last_answer_at",
                                           "fact_codes", "release_required", "open_gap_questions",
                                           "id_confirmations", "accepted_missing"}]


@pytest.mark.parametrize("field_name", EVIDENCE_NOT_OPTIONAL)
def test_missing_evidence_is_never_pass(field_name):
    empty: Any = {"models": (), "steps": {}, "provenance_files": {}}.get(field_name)
    decision = evaluate(replace(good_evidence(), **{field_name: empty}))
    assert decision.status != "PASS" and not decision.admitted


def test_evaluate_is_deterministic_and_pure(monkeypatch):
    import pg.db.connect
    import pg.storage

    def boom(*a, **k):
        raise AssertionError("evaluate must not read the database or storage")

    monkeypatch.setattr(pg.storage, "get_bytes", boom)
    monkeypatch.setattr(pg.db.connect, "connect", boom)
    first, second = evaluate(good_evidence()), evaluate(good_evidence())
    assert first == second and first.to_dict() == second.to_dict()


def test_a_check_that_crashes_raises_rather_than_passing(monkeypatch):
    from pg.analysis.input_gate import checks

    def crash(_):
        raise RuntimeError("bug")

    monkeypatch.setattr(checks, "CHECKS", tuple(replace(c, run=crash) if c.check_id == "V03" else c
                                                for c in checks.CHECKS))
    with pytest.raises(RuntimeError):
        checks.evaluate(good_evidence())


# --- the request carries identifiers only -------------------------------------------------------------------

@pytest.mark.parametrize("payload", [
    {"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": 1, "locked": True},
    {"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": 1, "status": "PASS"},
    {"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": 1, "approved": True, "validated": True},
    {"job_id": "00000000-0000-4000-8000-00000000a101"},
    {"job_id": "not-a-uuid", "efm_version": 1},
    {"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": 0},
    {"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": True},
    {"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": "1"},
    {"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": 1, "expected_efm_sha256": "ABC"},
])
def test_request_cannot_claim_status_and_must_be_well_formed(payload):
    with pytest.raises(TivorError) as err:
        GateRequest.from_payload(payload)
    assert (err.value.code, err.value.reason) == ("invalid", "SCHEMA")


def test_request_accepts_identifiers():
    r = GateRequest.from_payload({"job_id": "00000000-0000-4000-8000-00000000a101", "efm_version": 3,
                                  "expected_efm_sha256": "a" * 64})
    assert (r.efm_version, r.expected_efm_sha256) == (3, "a" * 64)


# --- the contract: periods, values, provenance paths, strict JSON -------------------------------------------

@pytest.mark.parametrize("pid,country,start_month,expected", [
    ("FY2025", "US", 1, ("year", date(2025, 1, 1), date(2025, 12, 31), "FY2025")),
    ("FY2025", "US", 7, ("year", date(2024, 7, 1), date(2025, 6, 30), "FY2025")),
    ("FY24-25", "IN", 4, ("year", date(2024, 4, 1), date(2025, 3, 31), "FY24-25")),
    ("FY24-25Q1", "IN", 4, ("quarter", date(2024, 4, 1), date(2024, 6, 30), "FY24-25")),
    ("FY2025Q3", "US", 1, ("quarter", date(2025, 7, 1), date(2025, 9, 30), "FY2025")),
    ("M2026-02", "IN", 4, ("month", date(2026, 2, 1), date(2026, 2, 28), "FY25-26")),
    ("FY2025", "IN", 1, ("year", date(2025, 1, 1), date(2025, 12, 31), "FY2025")),   # Indian, calendar year
])
def test_period_ids(pid, country, start_month, expected):
    p = contract.parse_period(pid, country=country, fy_start_month=start_month)
    assert (p.kind, p.start, p.end, p.year_id) == expected


@pytest.mark.parametrize("pid,country,start_month", [
    ("FY24-25", "US", 1), ("FY2025", "IN", 4), ("FY24-26", "IN", 4), ("W2026-46", "US", 1),
    ("LATESTQ", "US", 1), ("FY2025Q5", "US", 1), ("M2026-13", "US", 1), ("fy2025", "US", 1), (2025, "US", 1),
])
def test_invalid_period_ids(pid, country, start_month):
    assert contract.parse_period(pid, country=country, fy_start_month=start_month) is None


def test_fiscal_years_between():
    assert contract.fiscal_years_between(date(2021, 4, 1), date(2024, 3, 31), country="IN", fy_start_month=4) == \
        ["FY21-22", "FY22-23", "FY23-24"]
    assert contract.fiscal_years_between(date(2022, 3, 1), date(2022, 8, 1), country="US", fy_start_month=7) == \
        ["FY2022", "FY2023"]


@pytest.mark.parametrize("mtype,status,value,ok", [
    ("money", "verified", "11060860.000000", True), ("money", "verified", "-5.000000", True),
    ("money", "verified", "11060860.5", False), ("money", "verified", "1e6", False), ("money", "verified", 5, False),
    ("ratio", "derived", "0.2500000000", True), ("ratio", "derived", "0.25", False),
    ("count", "verified", "118", True), ("count", "verified", "118.0", False),
    ("money", "verified", None, False), ("money", "not_measurable", None, True),
    ("money", "not_measurable", "0.000000", False), ("per_unit", "derived", "12.5", True),
    ("table", "derived", {"rows": []}, True), ("money", "verified", "01.000000", False),
])
def test_value_formats(mtype, status, value, ok):
    assert (contract.value_problem(mtype, status, value) is None) is ok


@pytest.mark.parametrize("ref,ok", [("prov/a/FY2021.json", True), ("../efm/x.json", False),
                                    ("/abs/x.json", False), ("prov/../../x.json", False), ("", False),
                                    ("prov\\a.json", False)])
def test_provenance_paths_stay_in_the_model_folder(ref, ok):
    key = contract.provenance_key(MODEL_KEY, ref)
    assert (key is not None) is ok
    if ok:
        assert key.startswith("clients/C-TEST/jobs/J-TEST-0001/efm/")


@pytest.mark.parametrize("raw,code", [(b'{"a":1.5}', "FLOAT_IN_FILE"), (b'{"a":NaN}', "FLOAT_IN_FILE"),
                                      (b'{"a":1,"a":2}', "DUPLICATE_KEY"), (b"{", "INVALID_JSON"),
                                      (b"\xff", "NOT_UTF8")])
def test_strict_json(raw, code):
    with pytest.raises(contract.ModelFileError) as err:
        contract.parse_strict(raw)
    assert err.value.reason_code == code


def test_fingerprint_excludes_its_own_field_and_is_stable():
    doc, raw, sha = seal(base_doc())
    assert contract.model_sha256(doc) == sha == contract.model_sha256({**doc, "efm_sha256": "x"})
    assert raw == contract.canonical_bytes(contract.parse_strict(raw))


# --- S09: required figures present for every year --------------------------------------------------------------

def test_s09_sales_is_the_minimum_required_figure_for_every_year():
    assert results(good_evidence())["S09"].status == "pass"
    ev = with_doc(good_evidence(), lambda d: d.__setitem__(
        "metrics", [m for m in d["metrics"] if not (m["id"] == "revenue_invoiced" and m["period"] == "FY2022")]))
    r = results(ev)["S09"]
    assert (r.status, r.reason_code) == ("fail", "REQUIRED_FIGURE_MISSING") and "revenue_invoiced@FY2022" in r.explanation
    assert evaluate(ev).status == "FAIL"


def test_s09_the_models_declared_required_figures_are_enforced():
    ev = with_doc(good_evidence(), lambda d: d.__setitem__("required_metrics", ["revenue_invoiced", "contribution_pct"]))
    assert results(ev)["S09"].status == "pass"
    missing = with_doc(good_evidence(), lambda d: d.__setitem__("required_metrics", ["revenue_invoiced", "cogs"]))
    r = results(missing)["S09"]
    assert (r.status, r.reason_code) == ("fail", "REQUIRED_FIGURE_MISSING") and "cogs@FY2021" in r.explanation


def test_s09_a_required_figure_without_a_value_is_missing():
    def no_value(d):
        m = metric(d, "revenue_invoiced", "FY2023")
        m.update(status="not_measurable", tag=None, value=None, provenance=None)
    r = results(with_doc(good_evidence(), no_value))["S09"]
    assert (r.status, r.reason_code) == ("fail", "REQUIRED_FIGURE_MISSING")


def test_s09_a_persons_go_ahead_without_a_years_sales_waives_only_sales_for_that_year():
    """Owner rule 2026-11-19 (J-2026-F221E9: FY23-24 has a bank book but no sales register): a named person's
    go-ahead waives the sales minimum for that year only, and S09 names the year for sign-off."""
    def no_sales(d):
        d["metrics"] = [m for m in d["metrics"] if not (m["id"] == "revenue_invoiced" and m["period"] == "FY2022")]
    ev = with_doc(good_evidence(), no_sales)
    assert results(ev)["S09"].status == "fail"
    waived = replace(ev, sales_go_ahead_years=frozenset({"FY2022"}))
    r = results(waived)["S09"]
    assert r.status == "pass" and "FY2022" in r.explanation and "sign-off" in r.explanation
    other_year = replace(ev, sales_go_ahead_years=frozenset({"FY2021"}))          # another year's go-ahead: no waiver
    assert results(other_year)["S09"].status == "fail"
    declared = with_doc(waived, lambda d: d.__setitem__("required_metrics", ["revenue_invoiced", "cogs"]))
    assert "cogs@" in results(declared)["S09"].explanation                         # other required figures still count


def test_s09_a_malformed_required_list_is_refused():
    ev = with_doc(good_evidence(), lambda d: d.__setitem__("required_metrics", "revenue_invoiced"))
    assert results(ev)["S02"].status == "fail"                   # wrong type: a list of metric ids
    ev = with_doc(good_evidence(), lambda d: d.__setitem__("required_metrics", ["revenue_invoiced", 7]))
    assert results(ev)["S09"].reason_code == "REQUIRED_LIST_INVALID"


def _sales_missing(doc: dict) -> None:
    m = metric(doc, "revenue_invoiced")
    m.update(value=None, status="not_measurable", reason="no_printed_rate", tag=None)


def test_s09_a_missing_sales_figure_fails_unless_a_person_went_ahead_without_it():
    # Phase B (2026-11-19): step 8 asks; only a named person's "go ahead" lets S09 accept the gap (C7 #28)
    ev = with_doc(good_evidence(), _sales_missing)
    got = results(ev)["S09"]
    assert (got.status, got.reason_code) == ("fail", "REQUIRED_FIGURE_MISSING") and "revenue_invoiced@FY2021" in got.explanation
    ok = results(replace(ev, accepted_missing={"revenue_invoiced@FY2021": "answer-1"}))["S09"]
    assert ok.status == "pass" and "question_answers:answer-1" in ok.evidence_refs
    other = results(replace(ev, accepted_missing={"revenue_invoiced@FY2020": "answer-1"}))["S09"]
    assert other.status == "fail"                       # an answer about another year never covers this one


def test_p06_a_quarter_inside_a_full_year_and_the_records_passes():
    # 2026-11-20: step 8 builds every year's quarters; a quarter inside a declared full year is its breakdown
    ev = with_doc(good_evidence(), lambda d: d["periods"].extend(["FY2022Q1", "FY2023Q4"]))
    assert results(ev)["P06"].status == "pass"


def test_r05_a_dependency_on_a_file_of_this_job_resolves_and_any_other_file_label_still_asks():
    file_id = good_evidence().files[0].id
    ev = with_doc(good_evidence(), lambda d: metric(d, "revenue_invoiced").__setitem__("depends_on", [f"file:{file_id}"]))
    assert results(ev)["R05"].status == "pass"
    ev = with_doc(good_evidence(), lambda d: metric(d, "revenue_invoiced").__setitem__(
        "depends_on", [f"file:{file_id}", "file:not-a-file-of-this-job"]))
    got = results(ev)["R05"]
    assert (got.status, got.reason_code) == ("review", "FILE_LABEL_UNRESOLVED") and file_id not in got.explanation


def test_p06_a_full_years_last_quarter_passes_when_its_last_record_is_before_the_quarter_end():
    from datetime import timedelta
    ev = with_doc(good_evidence(), lambda d: d["periods"].append("FY2023Q4"))
    last = max(ev.files, key=lambda f: f.period_to)
    ev = replace(ev, files=tuple(replace(f, period_to=f.period_to - timedelta(days=11)) if f is last else f
                                 for f in ev.files))
    assert results(ev)["P06"].status == "pass"
