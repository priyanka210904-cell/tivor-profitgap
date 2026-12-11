"""Owner checks of #68 pg_submit_analysis (pg.analysis.submit.handle_analysis) on a real admitted locked model:
a good analyst_tree.v2 and breadth.v1 pass; each failure kind of the step-10 acceptance tests (04 §12.3 AN-T01 to
AN-T07) and the other rules are refused with a plain reason. Needs DATABASE_URL. Synthetic data only.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from pg.analysis import step10_data
from pg.analysis.submit import check_breadth, build_context, handle_analysis
from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.schemas import validate
from services.orchestrator.queue import post_task
from tests.analysis import step10_world as sw
from tests.analysis.conftest import remove_world


@pytest.fixture()
def step10_registry(tmp_path, monkeypatch):
    """The real registry (Task G3): an approved copy of registry/metrics.yaml with a drift check."""
    from tests.registry_copy import use_real_registry

    return use_real_registry(tmp_path, monkeypatch)


def _world(doc=None):
    with connect() as conn:
        return sw.make_world(conn, doc)


@pytest.fixture()
def w(database, storage_dir, step10_registry) -> Iterator:
    world = _world()
    yield world
    with connect() as conn:
        remove_world(conn, world)


@pytest.fixture()
def blind_is(monkeypatch):
    """The accepted blind analysis the handler compares with (the real lookup is tested in test_analyse_step_work)."""
    state = {"payload": sw.good_breadth()}
    monkeypatch.setattr(step10_data, "accepted_blind",
                        lambda conn, job_id, v: None if state["payload"] is None else ("blind-task", state["payload"]))
    return state


def _task(world, kind: str = "analyse", schema=("analyst_tree", "v2")) -> str:
    with connect() as conn:
        return post_task(conn, job_id=world.job_id, step_no=10, kind=kind, role_class="worker",
                         input_slice_ids=[], prompt_id=kind, prompt_version="v2", schema_id=schema[0],
                         schema_version=schema[1], model_tier="judgment", priority=100, efm_version=1)


def _run(world, payload, kind="analyse"):
    schema = ("breadth", "v1") if kind == "analyse_blind" else ("analyst_tree", "v2")
    assert validate(f"ai/{schema[0]}.{schema[1]}", payload) == [], "the test payload must be schema-valid"
    task = _task(world, kind, schema)
    with connect() as conn:
        return handle_analysis(conn, {"id": task}, payload)


def _refused(world, payload, kind="analyse") -> tuple[str, set[str], list[str]]:
    with pytest.raises(TivorError) as err:
        _run(world, payload, kind)
    problems = err.value.details["problems"]
    return err.value.reason, {p["code"] for p in problems}, [p["text"] for p in problems]


# --- good submissions ---------------------------------------------------------------------------------------------

def test_a_good_analysis_is_accepted(w, blind_is):
    assert _run(w, sw.good_analysis()) is None


def test_a_good_blind_analysis_is_accepted(w):
    assert _run(w, sw.good_breadth(), "analyse_blind") is None


def test_a_v1_analysis_is_checked_too(w, blind_is):
    payload = sw.good_analysis()
    for k in ("actions", "levers"):
        payload.pop(k)
    payload["recommendations"] = []
    for n in payload["tree"]:
        n.pop("metric_gap")
    payload["tree"] = [n for n in payload["tree"] if n["leaf_ref"] != "free"]
    payload["findings"][2]["cites"] = ["m:revenue_invoiced@FY2023"]          # v1 cites carry no nr:/schema:
    payload["findings"][2]["claim_template_with_placeholders"] = "Sales were {{m:revenue_invoiced@FY2023}}."
    assert validate("ai/analyst_tree.v1", payload) == []
    task = _task(w, schema=("analyst_tree", "v1"))
    with connect() as conn:
        assert handle_analysis(conn, {"id": task}, payload) is None


# --- 04 §12.3 acceptance tests -------------------------------------------------------------------------------------

def test_an_t01_cash_job_with_debt_movement_needs_sources_and_uses(w, blind_is):
    payload = sw.good_analysis()
    f2 = payload["findings"][1]
    f2["claim_template_with_placeholders"] = "Loan repayments were {{m:financing_out@FY2023}}."
    f2["cites"] = ["m:financing_out@FY2023"]
    reason, codes, _ = _refused(w, payload)
    assert reason == "ANALYSIS_REFUSED" and codes == {"SOURCES_USES_MISSING"}


def test_an_t02_a_finding_that_cites_no_figure_is_refused(w, blind_is):
    payload = sw.good_analysis()
    payload["findings"][0] = {"finding_id": "F1", "claim_template_with_placeholders": "Sales matter.",
                              "cites": ["F2"], "tag": "VERIFIED"}
    _, codes, _ = _refused(w, payload)
    assert codes == {"NO_FIGURE_CITED"}


def test_an_t03_a_blind_branch_must_be_answered_or_rejected_with_a_reason(w, blind_is):
    blind_is["payload"]["must_answer"].append({"leaf_ref": "m:interest_cost", "why": "what the loans cost"})
    _, codes, texts = _refused(w, sw.good_analysis())
    assert codes == {"MUST_ANSWER_OPEN"} and "m:interest_cost" in texts[0]
    answered = sw.good_analysis()
    answered["notes"] = {"injection_suspect": "no",
                         "text": "rejected: m:interest_cost: the interest is an assumption the files cannot test"}
    assert _run(w, answered) is None
    leaf = sw.good_analysis()
    leaf["tree"].append({"node_id": "n5", "parent": "root", "text": "Interest", "leaf_ref": "m:interest_cost",
                         "metric_gap": "no"})
    assert _run(w, leaf) is None


def test_an_t03_without_an_accepted_blind_analysis_nothing_is_accepted(w, blind_is):
    blind_is["payload"] = None
    _, codes, _ = _refused(w, sw.good_analysis())
    assert codes == {"BLIND_MISSING"}


def test_an_t04_other_above_the_registry_share_needs_a_re_split(database, storage_dir, step10_registry, blind_is):
    world = _world(sw.step10_doc(rent="600.000000", other="90.000000"))       # Other = 9% of its parent
    try:
        _, codes, texts = _refused(world, sw.good_analysis())
        assert codes == {"MECE_OTHER"} and "n23" in texts[0]
    finally:
        with connect() as conn:
            remove_world(conn, world)


def test_mece_children_must_add_up_to_the_parent(w, blind_is):
    payload = sw.good_analysis()
    payload["tree"] = [n for n in payload["tree"] if n["node_id"] != "n22"]     # food left out
    _, codes, _ = _refused(w, payload)
    assert codes == {"MECE_SUM"}


def test_an_t05_vague_time_and_a_bad_past_period_lever_are_refused(w, blind_is):
    payload = sw.good_analysis()
    payload["recommendations"][0]["recommendation"]["counter_evidence_tpl"] = "The landlord may say no this week."
    payload["levers"][0]["target_ref"] = "category_out[rent]@FY2023"                   # the same period, not a past one
    _, codes, _ = _refused(w, payload)
    assert codes == {"VAGUE_TIME", "LEVER"}


def test_an_t06_a_set_at_review_action_needs_no_lever_and_takes_none(w, blind_is):
    payload = sw.good_analysis()
    assert payload["actions"][1]["target_metric"] == "set_at_review"            # accepted as is (good payload)
    payload["levers"].append({"lever_id": "L2", "action_id": "A2", "metric_ref": "interest_cost@FY2023",
                              "target_basis": "set_at_review", "target_ref": None})
    _, codes, _ = _refused(w, payload)
    assert codes == {"LEVER"}


@pytest.mark.parametrize("cite", ["nr:bank_statement", "schema:bank_statement.balance"])
def test_an_t07_an_absence_claim_on_something_received_is_refused(w, blind_is, cite):
    payload = sw.good_analysis()
    payload["findings"][2]["cites"] = [cite]
    reason, codes, _ = _refused(w, payload)
    assert reason == "ABSENCE_CLAIM_FALSE" and codes == {"ABSENCE_CLAIM_FALSE"}


def test_an_absence_sentence_without_an_absence_cite_is_refused(w, blind_is):
    payload = sw.good_analysis()
    payload["findings"][0]["claim_template_with_placeholders"] += " The files cannot show refunds."
    _, codes, _ = _refused(w, payload)
    assert codes == {"ABSENCE_CLAIM_UNCITED"}


def test_cannot_answer_must_name_what_is_missing(w, blind_is):
    payload = sw.good_analysis()
    payload["mandatory_answers"][3]["ref"] = "nr:bank_statement"                # it was received
    reason, codes, _ = _refused(w, payload)
    assert reason == "ABSENCE_CLAIM_FALSE" and codes == {"ABSENCE_CLAIM_FALSE"}


# --- figures, numbers, tags, periods -----------------------------------------------------------------------------

def test_every_placeholder_and_cite_resolves_in_that_version(w, blind_is):
    payload = sw.good_analysis()
    payload["findings"][0]["claim_template_with_placeholders"] = "Sales were {{m:revenue_invoiced@FY2019}}."
    payload["findings"][0]["cites"] = ["m:revenue_invoiced@FY2019", "m:unknown_metric@FY2023"]
    _, codes, texts = _refused(w, payload)
    assert codes == {"CITE_UNRESOLVED"} and len(texts) == 3


def test_typed_numbers_and_broken_placeholders_are_refused(w, blind_is):
    payload = sw.good_analysis()
    payload["hypotheses"][0] = "Rent rose by half."
    payload["findings"][3]["claim_template_with_placeholders"] = "Contribution was {m:contribution_pct@FY2023}."
    _, codes, texts = _refused(w, payload)
    assert codes == {"TYPED_NUMBER"} and len(texts) == 2
    assert any("half" in t for t in texts) and any("broken placeholder" in t for t in texts)


@pytest.mark.parametrize("finding, tag, ok", [
    (0, "DERIVED", False),            # every cited figure is V: VERIFIED
    (3, "VERIFIED", False),           # a D figure: DERIVED
    (2, "ASSUMPTION", False),         # an absence-only claim: VERIFIED
])
def test_the_tag_follows_the_cited_figures(w, blind_is, finding, tag, ok):
    payload = sw.good_analysis()
    payload["findings"][finding]["tag"] = tag
    _, codes, _ = _refused(w, payload)
    assert codes == {"TAG_MISMATCH"}


def test_an_assumption_makes_the_finding_an_assumption(w, blind_is):
    payload = sw.good_analysis()
    payload["findings"][0]["cites"].append("m:interest_cost@FY2023")
    _, codes, _ = _refused(w, payload)                                          # still VERIFIED: must be ASSUMPTION
    assert codes == {"TAG_MISMATCH"}
    payload["findings"][0]["tag"] = "ASSUMPTION"
    assert _run(w, payload) is None


def test_a_finding_resting_only_on_not_measurable_figures_is_refused(w, blind_is):
    payload = sw.good_analysis()
    payload["findings"][3]["cites"].append("m:days_receivable@FY2023")
    assert _run(w, payload) is None                                             # with a measurable figure: fine
    payload["findings"][0] = {"finding_id": "F1", "claim_template_with_placeholders": "Cash cover is unknown.",
                              "cites": ["m:days_receivable@FY2023"], "tag": "VERIFIED"}
    _, codes, _ = _refused(w, payload)
    assert codes == {"TAG_MISMATCH"}


def test_no_trend_between_a_part_year_and_a_full_year(w, blind_is):
    payload = sw.good_analysis()
    f1 = payload["findings"][0]
    f1["claim_template_with_placeholders"] = ("Sales went from {{m:revenue_invoiced@FY2023}} to "
                                              f"{{{{m:revenue_invoiced@{sw.QUARTER}}}}}.")
    f1["cites"] = ["m:revenue_invoiced@FY2023", f"m:revenue_invoiced@{sw.QUARTER}"]
    _, codes, _ = _refused(w, payload)
    assert codes == {"PERIOD_MISMATCH"}


# --- tree, mandatory questions -----------------------------------------------------------------------------------

def test_tree_shape_and_leaf_refs(w, blind_is):
    payload = sw.good_analysis()
    payload["tree"][1]["leaf_ref"] = "m:not_in_this_model"
    payload["tree"][2]["leaf_ref"] = "aq:aq_cash_from"                          # a branch, not a leaf
    payload["tree"].append({"node_id": "n9", "parent": "nowhere", "text": "Lost", "leaf_ref": "aq:aq_m1_01",
                            "metric_gap": "no"})
    _, codes, texts = _refused(w, payload)
    assert codes == {"LEAF_UNKNOWN", "TREE"}
    assert any("nowhere" in t for t in texts) and any("branches under it" in t for t in texts)


def test_mandatory_answers_must_point_at_real_findings_and_questions(w, blind_is):
    payload = sw.good_analysis()
    payload["mandatory_answers"][0]["ref"] = "F9"
    payload["mandatory_answers"][1] = {"aq_id": "aq_cash_to", "outcome": "question", "ref": "Q-404"}
    _, codes, _ = _refused(w, payload)
    assert codes == {"MANDATORY_MISSING"}


# --- recommendations, actions, levers -----------------------------------------------------------------------------

def test_evidence_must_be_confirmed_by_code(w, blind_is):
    payload = sw.good_analysis()
    payload["recommendations"][0]["recommendation"]["evidence"] = [{"kind": "metric", "ref": "revenue_invoiced@FY2019"}]
    reason, codes, _ = _refused(w, payload)
    assert reason == "EVIDENCE_UNCONFIRMED" and codes == {"EVIDENCE_UNCONFIRMED"}


def test_strength_above_the_proof_and_weakest_first_are_refused(w, blind_is):
    payload = sw.good_analysis()
    payload["recommendations"][1]["recommendation"]["strength"] = "strong"      # proof is only an assumption
    _, codes, _ = _refused(w, payload)
    assert codes == {"STRENGTH_ABOVE_PROOF"}
    payload = sw.good_analysis()
    payload["recommendations"].reverse()                                        # R2 (weak) before R1 (strong)
    _, codes, _ = _refused(w, payload)
    assert codes == {"NOT_STRONGEST_FIRST"}


def test_actions_and_levers_must_match(w, blind_is):
    payload = sw.good_analysis()
    payload["actions"][0]["target_metric"] = "not_a_metric"
    payload["recommendations"][0]["options"][0]["effect_ref"] = "scenario:none_such"
    payload["recommendations"][0]["finding_ids"] = ["F9"]
    payload["levers"][0]["action_id"] = "A9"
    _, codes, texts = _refused(w, payload)
    assert codes == {"ACTION", "RECOMMENDATION", "LEVER"} and len(texts) == 5
    payload = sw.good_analysis()
    payload["levers"] = []                                                       # A1's target metric exists
    _, codes, _ = _refused(w, payload)
    assert codes == {"LEVER"}


def test_a_benchmark_lever_must_be_registered(w, blind_is):
    payload = sw.good_analysis()
    payload["levers"][0].update(target_basis="benchmark", target_ref="bm_nowhere_spend")
    _, codes, _ = _refused(w, payload)
    assert codes == {"LEVER"}


# --- breadth.v1 ------------------------------------------------------------------------------------------------------

def test_the_blind_tree_must_carry_every_mandatory_question_and_known_refs(w):
    payload = sw.good_breadth()
    payload["must_answer"] = payload["must_answer"][:5]                         # aq_export_proceeds, aq_cannot_show
    payload["tree"][1]["leaf_ref"] = "m:not_in_this_model"
    _, codes, texts = _refused(w, payload, "analyse_blind")
    assert codes == {"MANDATORY_MISSING", "LEAF_UNKNOWN"}
    assert sum("mandatory" in t for t in texts) == 2


def test_a_free_text_blind_leaf_is_refused(w):
    payload = sw.good_breadth()
    payload["tree"][1]["leaf_ref"] = "free"                                     # the schema refuses it too
    with connect() as conn:
        doc = _model_doc(conn, w)
        ctx = build_context(conn, w.job_id, 1, doc, with_blind=False)
    assert {p.code for p in check_breadth(payload, ctx)} == {"FREE_LEAF"}


def test_the_wrong_task_kind_or_schema_is_refused(w):
    task = _task(w, "analyse", ("breadth", "v1"))
    with connect() as conn, pytest.raises(TivorError) as err:
        handle_analysis(conn, {"id": task}, sw.good_breadth())
    assert err.value.reason == "SCHEMA"


def _model_doc(conn, world) -> dict:
    from pg import storage
    from pg.analysis.input_gate import contract

    return contract.parse_strict(storage.get_bytes(world.model_key))
