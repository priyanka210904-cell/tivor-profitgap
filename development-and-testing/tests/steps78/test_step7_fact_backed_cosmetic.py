"""Owner decision 2026-11-11 (step 7, gate G7): a cosmetic finding of the label check on a name sorted from a fact a
person recorded does not fail the gate; it goes to the sign-off list. Blocking findings still fail it, a label with no
such fact gets no exemption, and every other check is unchanged.

The US synthetic sample (development-and-testing/testdata/sample78) with its recorded answers; the label check's
finding is scripted per test. Expected labels come from an untouched run of the sample, never from the code under test.
"""

import pytest

from pg.labels.step7 import run_step7_with_retries
from scripts import sample_steps as S
from test_step7_retries import Scripted, _category_of, _read, _records_of
from test_step7_retries import plain  # noqa: F401  (fixture)

PERSON = "00000000-0000-4000-8000-000000000002"
PK = "PK-0001"


@pytest.fixture(scope="module")
def printed(tmp_path_factory):
    """Party key -> the name as printed, from an untouched run (the fact names the party as the records print it)."""
    base = tmp_path_factory.mktemp("names")
    job_dir, job = S.prepare(regenerate=False, data_dir=base)
    S.step6(job_dir, job)
    S.step7(job_dir, job, data_dir=base)
    return {n["party_key"]: n["name_as_printed"] for n in _read(job_dir / "step7" / "names.json")}


def _fact(name, category, *, recorded_by=PERSON, fid="F-9001"):
    return {"fact_id": fid, "client_id": "C-TEST", "kind": "classification", "subject": name,
            "statement": f"{name}: {category}.", "value": {"type": "enum", "v": category}, "scope": {"periods": []},
            "confidence": "owner_stated", "status": "active", "recorded_by": recorded_by}


def _check(severity, pks=(PK,)):
    """The label check flags every line of `pks` it was served, with this severity, and fails its verdict."""
    def test(task, sub):
        rids = [r for pk in pks for r in _records_of(task, pk)]
        assert rids, "the label check was not served these names"
        sub["findings"] = [{"finding_id": "LT-01", "severity": severity, "kind": "label", "locator": None,
                            "printed_value": None, "extracted_value": None, "record_ids": rids, "rule": None,
                            "text": "plausible but not proven from the bank lines"}]
        sub["verdict"] = "fail"
        return sub
    return test


def _run(tmp_path, facts, test):
    job_dir, job = S.prepare(regenerate=False, data_dir=tmp_path)
    S.step6(job_dir, job)
    replay = _read(S.SAMPLE / "replay" / "label_answers.json")
    answers = [dict(a, by=replay["decided_by"]) for a in replay["answers"]]
    facts = _read(job_dir / "facts.json") + list(facts)         # the sample's own fact file, plus this test's fact
    r7 = run_step7_with_retries(job_dir, job=job, facts=facts, memory=S.memory_for(job, tmp_path),
                                provider=Scripted(test=test), answers=answers, timeout_elapsed=True)
    out = job_dir / "step7"
    return r7, out


def _bank_labels(out, pk):
    return {(v["category"], v["label_source"].split(":")[0]) for v in _read(out / "labels.json").values()
            if v["party_key"] == pk and v["category"] != "n/a"}


def test_a_cosmetic_finding_on_a_fact_sorted_name_passes_and_is_listed_for_sign_off(tmp_path, plain, printed):
    cat = _category_of(plain, PK)
    r7, out = _run(tmp_path, [_fact(printed[PK], cat)], _check("cosmetic"))
    assert r7["status"] == "passed", r7.get("problems")
    assert _bank_labels(out, PK) == {(cat, "fact")}                          # the label is the fact's, unchanged
    items = [s for s in _read(out / "signoff_items.json") if s["kind"] == "label_check_not_proven_fact_backed"]
    assert [(s["finding_id"], s["party_keys"], s["fact_ids"]) for s in items] == [("LT-01", [PK], ["F-9001"])]


def test_a_blocking_finding_on_a_fact_sorted_name_still_fails(tmp_path, plain, printed):
    r7, out = _run(tmp_path, [_fact(printed[PK], _category_of(plain, PK))], _check("blocking"))
    assert r7["status"] != "passed"
    attempts = _read(out / "attempts.json")
    assert PK in attempts[0]["failing_set"]["wrong_label_names"]


def test_a_cosmetic_finding_on_a_name_with_no_fact_gets_no_exemption(tmp_path):
    r7, out = _run(tmp_path, [], _check("cosmetic"))
    assert r7["status"] != "passed"
    assert PK in _read(out / "attempts.json")[0]["failing_set"]["wrong_label_names"]
    assert not [s for s in _read(out / "signoff_items.json") if s["kind"] == "label_check_not_proven_fact_backed"]


def test_a_fact_no_person_recorded_is_not_backing(tmp_path, plain, printed):
    r7, out = _run(tmp_path, [_fact(printed[PK], _category_of(plain, PK), recorded_by=None)], _check("cosmetic"))
    assert r7["status"] != "passed"
    assert PK in _read(out / "attempts.json")[0]["failing_set"]["wrong_label_names"]


def test_a_finding_that_also_cites_a_name_with_no_fact_still_fails(tmp_path, plain, printed):
    other = next(pk for pk in sorted(printed) if pk != PK and _category_of(plain, pk) not in (None, "n/a"))
    r7, out = _run(tmp_path, [_fact(printed[PK], _category_of(plain, PK))], _check("cosmetic", pks=(PK, other)))
    assert r7["status"] != "passed"
    assert {PK, other} <= set(_read(out / "attempts.json")[0]["failing_set"]["wrong_label_names"])
