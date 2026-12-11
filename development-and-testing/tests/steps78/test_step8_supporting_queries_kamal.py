"""Step 8's tester recomputes each headline figure "your own way with pg_verify queries" (compute_test@v1) and may cite
its supporting queries (explain, records, sources_uses) next to the recompute. Code still needs one recompute of that
exact figure, re-run identically, and compares its value; a supporting query is not a refusal (J-2026-C5111D,
2026-11-12: every figure was refused because the tester also cited its explain query)."""

from pg.efm.step8 import check_recomputations
from pg.verify import VerifyError

EFM = {"metrics": [{"id": "money_in", "period": "FY2023", "value": "100.00"},
                   {"id": "money_out", "period": "FY2023", "value": "80.00"}]}
NEEDED = [{"metric_id": "money_in", "period_id": "FY2023"}]
LOG = {"Q1": {"fn": "explain", "args": {"metric_id": "money_in", "period_id": "FY2023"}},
       "Q2": {"fn": "recompute", "args": {"metric_id": "money_in", "period_id": "FY2023"},
              "rows": [{"sql_value": "100.00"}]},
       "Q3": {"fn": "records", "args": {"filter": {"direction": "in"}}},
       "Q4": {"fn": "recompute", "args": {"metric_id": "money_out", "period_id": "FY2023"},
              "rows": [{"sql_value": "80.00"}]}}


class Verify:
    # the metric registry as pg_verify holds it: in this test the headline figure is built from money_out (a
    # component, as the after-interest figures of J-2026-C5111D are built from the figures before interest)
    defs = {"money_in": {"formula": "metric(money_out) + metric(other_in)"}}

    def rerun(self, qid):
        if qid not in LOG:
            raise VerifyError(f"{qid} was not asked by this task")
        return LOG[qid]


def _sub(qids):
    return {"recomputations": [{"metric_id": "money_in", "period_id": "FY2023", "query_ids": qids,
                                "matches_definition": "yes", "note": ""}]}


def test_supporting_queries_next_to_the_recompute_are_accepted():
    problems, mismatches, _ = check_recomputations(_sub(["Q1", "Q2", "Q3"]), Verify(), EFM, NEEDED)
    assert problems == [] and mismatches == []


def test_without_a_recompute_of_that_figure_it_is_refused():
    problems, _, _ = check_recomputations(_sub(["Q1", "Q3"]), Verify(), EFM, NEEDED)
    assert problems == ["money_in@FY2023: no cited query recomputes it"]


def test_a_recompute_of_a_component_figure_is_supporting_evidence():
    # J-2026-C5111D retry: the after-interest figures cited the recomputes of the figures they are built from
    problems, mismatches, _ = check_recomputations(_sub(["Q2", "Q4"]), Verify(), EFM, NEEDED)
    assert problems == [] and mismatches == []


def test_only_component_recomputes_without_the_figures_own_is_refused():
    problems, _, _ = check_recomputations(_sub(["Q4"]), Verify(), EFM, NEEDED)
    assert problems == ["money_in@FY2023: no cited query recomputes it"]


def test_a_query_not_asked_by_this_task_is_refused():
    problems, _, _ = check_recomputations(_sub(["Q2", "Q9"]), Verify(), EFM, NEEDED)
    assert problems == ["Q9 was not asked by this task"]
