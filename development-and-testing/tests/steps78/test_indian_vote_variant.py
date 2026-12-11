"""Part B5 (2026-10-27): the step-7 vote of three fresh sessions, its person queue and the person vote (D-63) on the
Indian set, with the owner's answers of 2026-10-27: a separate variant (`development-and-testing/testdata/sample_in/vote_variant/`) whose
label-memory seed leaves out three payees, with recorded votes and person answers; the sample's files, facts and
answer key are unchanged and every final category must equal the key's.

Expected categories come from the sample's own key (`development-and-testing/testdata/sample_in/key.json`, worked out by its generator),
never from step 7.
"""

import json

import pytest

from pg.core.registry import ROOT
from pg.efm.step8 import run_step8
from scripts import sample_steps as S

SAMPLE_IN = ROOT / "development-and-testing" / "testdata" / "sample_in"
VARIANT = SAMPLE_IN / "vote_variant"
KEY = json.loads((SAMPLE_IN / "key.json").read_text(encoding="utf-8"))


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _steps(base, answers):
    job_dir, job = S.prepare(regenerate=False, data_dir=base, sample=SAMPLE_IN)
    assert S.step6(job_dir, job, sample=SAMPLE_IN)["status"] == "passed"
    r7 = S.step7(job_dir, job, data_dir=base, sample=VARIANT, answers=answers, timeout_elapsed=False)
    return job_dir, r7


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    job_dir, r7 = _steps(tmp_path_factory.mktemp("india_vote"), answers=True)
    r8 = run_step8(job_dir, replay_dir=VARIANT / "replay") if r7["status"] == "passed" else None
    return {"job_dir": job_dir, "r7": r7, "r8": r8}


def _questions(run):
    return {q["subject"]: q for q in _read(run["job_dir"] / "step7" / "questions.json")}


def test_the_three_left_out_payees_go_to_the_vote_and_the_split_one_to_a_person(run):
    q = _questions(run)
    assert q["party:PK-0012"]["why_queued"] == ["split_vote"]
    assert sorted(q["party:PK-0012"]["votes"].values()) == ["professional_fees", "rent", "rent"]
    for pk, cat in (("PK-0001", "customer_receipts"), ("PK-0013", "freight_out")):   # unanimous, above the threshold
        assert q[f"party:{pk}"]["why_queued"] == ["vote_only_above_threshold"]
        assert set(q[f"party:{pk}"]["votes"].values()) == {cat}
    assert q["party:PK-0012"]["answer"]["category"] == "rent"
    # owner answer 5c (2026-11-27): the lender's "PC repayment" lines don't say PRINCIPAL, so it is asked as well
    assert "unclear_wording" in q["party:PK-0006"]["why_queued"]
    assert q["party:PK-0006"]["answer"]["category"] == "loan_principal_repaid"


def test_the_split_person_vote_becomes_a_person_question_and_its_answer_counts(run):
    q = _questions(run)["person:PK-0012"]
    assert q["why_queued"] == ["split_vote"] and sorted(q["votes"].values()) == ["no", "no", "yes"]
    assert q["answer"]["is_person"] == "no"


def test_every_final_category_equals_the_samples_key_and_steps_7_and_8_pass(run):
    assert run["r7"]["status"] == "passed", run["r7"]["problems"]
    labels = _read(run["job_dir"] / "step7" / "labels.json")
    wrong = {rid: (labels[rid]["category"], cat) for rid, cat in KEY["categories"].items() if labels[rid]["category"] != cat}
    assert wrong == {}, list(wrong.items())[:5]
    assert run["r8"]["status"] == "passed", run["r8"]["problems"]


def test_without_a_persons_answers_step_7_waits_for_a_person(tmp_path):
    _, r7 = _steps(tmp_path, answers=False)
    assert r7["status"] == "waiting_person"
    assert "queue_settled" in r7["problems"]
