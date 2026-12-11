"""K-1 pattern 5, "Mislabelled metric" (ledger K-1; R-041; 06 §9.3; 08 Phase 5 "development-and-testing/tests/gates/k1_patterns/"): the SDAE
mistake was "trade receipts" called customer collections. Its blocking tests are 06 X-13 (non-customer receipts are
separated: customer collections exclude a government payment, a tax refund and side sales) and U-CMPT-03 (the metric
definition lint, step 8). This file holds both: step 7's part (S7-5, 2026-10-27), X-13 on the US synthetic sample
(development-and-testing/testdata/sample78), with the generator's answer key as the independent truth, plus a planted mislabel that must not
pass silently; and step 8's part (S8-3, 2026-10-27), U-CMPT-03 on the registry.

The other K-1 patterns belong to other steps (06 §9.3): 1 X-10 (step 5), 2 X-11, 3 U-CHK-17, 4 U-CHK-11 and U-DOCX-01/02
(steps 4-5), 6 U-RND-03 and W-09, 7 W-17, 8 E-07, 9 U-RND-02 and X-12, 10 U-FRZ-01 and X-12, 11 X-08 (step 8), 12 W-18
and W-09.
"""

import json
from decimal import Decimal

import pytest

from helpers import KEY, SAMPLE, job_through_step7
from pg.efm.step8 import run_step8
from test_step7_retries import Scripted

NON_CUSTOMER = ("government_receipts", "tax_refunds", "side_sales", "related_party_in")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def honest(tmp_path_factory):
    """Steps 6 to 8 with the sample's recorded answers (the answers the key assumes)."""
    job_dir, job, r6, r7 = job_through_step7(tmp_path_factory.mktemp("k1_05"))
    assert r7["status"] == "passed", r7["problems"]
    r8 = run_step8(job_dir, replay_dir=SAMPLE / "replay")
    assert r8["status"] == "passed", r8["problems"]
    return job_dir


def test_X13_non_customer_money_is_labelled_as_such_never_customer_receipts(honest):
    labels = _read(honest / "step7" / "labels.json")
    planted = {rid: cat for rid, cat in KEY["categories"].items() if cat in NON_CUSTOMER}
    assert planted, "the sample plants government, tax-refund and side-sales receipts"
    assert {rid: labels[rid]["category"] for rid in planted} == planted


def test_X13_customer_collections_equal_the_answer_key_and_exclude_the_non_customer_money(honest):
    efm = _read(next((honest / "step8" / "efm").glob("v*")) / "efm.json")
    got = {m["period"]: m["value"] for m in efm["metrics"] if m["id"] == "customer_collections"}
    for period, figures in KEY["metrics"].items():
        assert Decimal(got[period]) == Decimal(figures["customer_collections"]), period
    payload = _read(honest / "step8" / "engine_py.json")
    matched = {m["receipt_id"] for m in payload["matching"]["matches"]}
    planted = {rid for rid, cat in KEY["categories"].items() if cat in NON_CUSTOMER}
    assert matched and not (matched & planted)                 # none of that money counts as collections


def test_a_planted_mislabel_cannot_pass_silently(tmp_path):
    """Three voters all call the state grant "customer receipts". Step 7 still does not pass: the grant's receipt
    trips the warning-word scan (X-17, "grant") and is held out of matching, and the name, large and labelled only by
    the vote, waits for a person (04 §9.2 step 5, §9.5)."""
    def vote(task, sub):
        for v in sub["votes"]:
            if "GRANT" in v["reason_quote"].upper():
                v["category"] = "customer_receipts"
        return sub
    job_dir, _, _, r7 = job_through_step7(tmp_path, provider=Scripted(vote=vote), answers=False, timeout_elapsed=False)
    assert r7["status"] == "waiting_person"
    out = job_dir / "step7"
    names = {n["party_key"]: n["name_as_printed"] for n in _read(out / "names.json")}
    grant = next(pk for pk, n in names.items() if "GRANT" in n.upper())
    questions = _read(out / "questions.json")
    name_q = next(q for q in questions if q["subject"] == f"party:{grant}")
    assert name_q["why_queued"] == ["vote_only_above_threshold"] and name_q["blocks_gate"]
    assert set(name_q["votes"].values()) == {"customer_receipts"}
    labels = _read(out / "labels.json")
    grant_lines = {rid for rid, v in labels.items() if v["party_key"] == grant}
    assert any(q.get("check") == "X-17" and q.get("term") == "grant" and q["subject"].split(":", 1)[1] in grant_lines
               for q in questions)
    assert {labels[rid]["hold"] for rid in grant_lines} == {"yes"}   # held out of matching until a person answers


# ---- pattern 5's step-8 part: 06 U-CMPT-03, the metric definition lint (R-038; S8-3, 2026-10-27) ----

def test_UCMPT03_every_metric_has_a_written_definition() -> None:
    from pg.compute.registry import load_metrics
    reg = load_metrics()
    assert reg.metrics and [mid for mid, m in reg.metrics.items() if not (m.raw.get("definition") or "").strip()] == []


@pytest.mark.parametrize("old,new,problem", [
    # the SDAE mistake: "debt" worked out from drawn minus repaid
    ('"balance_owed()"', '"metric(financing_in) - metric(financing_out)"', "debt"),
    # "trade receipts" called customer collections: collections count only receipts matched to invoices
    ('sum(records where doc_type = bank and direction = in and matched = invoice)',
     'sum(records where doc_type = bank and direction = in and category = customer_receipts)', "matched"),
])
def test_UCMPT03_a_metric_whose_formula_sums_something_else_than_its_name_fails_the_lint(tmp_path, old, new,
                                                                                         problem) -> None:
    from pg.compute.registry import RegistryError, load_metrics
    from test_formula_registry import _registry_with
    with pytest.raises(RegistryError) as e:
        load_metrics(_registry_with(tmp_path, old, new))
    assert any(problem in p for p in e.value.problems), e.value.problems
