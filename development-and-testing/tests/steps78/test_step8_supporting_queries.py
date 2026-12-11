"""Step 8's check of the compute tester's citations (04 §3 step 8; recompute.v1; pg.efm.step8.check_recomputations).

The tester recomputes each headline figure "its own way", so it may cite the other queries it used (explain, records,
controls) next to its recompute. Those are accepted as supporting evidence when they are its own and re-run the
same; every figure still needs a recompute of exactly that figure, and only recomputes are compared with the
locked model. Everything else the check refused before, it still refuses.
"""

from __future__ import annotations

from pg.efm.step8 import check_recomputations
from pg.verify import VerifyError

EFM = {"metrics": [{"id": "money_in", "period": "FY2024", "value": "708221.29"},
                   {"id": "money_out", "period": "FY2024", "value": "755955.26"}]}
NEEDED = [{"metric_id": "money_in", "period_id": "FY2024"}, {"metric_id": "money_out", "period_id": "FY2024"}]


class Log:
    """Stands in for pg_verify's log: rerun() gives a query this task asked, as Verify.rerun does."""

    def __init__(self, entries: dict):
        self.entries = entries

    def rerun(self, qid):
        if qid not in self.entries:
            raise VerifyError(f"{qid} was not asked by this task")
        fn, args, value = self.entries[qid]
        return {"query_id": qid, "fn": fn, "args": args, "rows": [{"sql_value": value}] if value else []}


def _q(metric, fn="recompute", value=None):
    return (fn, {"metric_id": metric, "period_id": "FY2024"}, value)


LOG = Log({
    "VQ-1": _q("money_in", value="708221.29"), "VQ-2": _q("money_out", value="755955.26"),
    "VQ-3": _q("money_in", fn="explain"), "VQ-4": _q("money_out", fn="explain"),
    "VQ-5": ("records", {"limit": 20, "filter": {"direction": "in", "period_id": "FY2024"}}, None),
    "VQ-6": _q("money_out", value="755000.00"),
})


def _sub(*rows):
    return {"recomputations": [{"metric_id": m, "period_id": "FY2024", "query_ids": list(q),
                                "matches_definition": "yes", "note": ""} for m, q in rows]}


def test_a_recompute_with_supporting_queries_is_accepted_and_compared() -> None:
    problems, mismatches, _ = check_recomputations(
        _sub(("money_in", ["VQ-1", "VQ-3", "VQ-5"]), ("money_out", ["VQ-2", "VQ-4"])), LOG, EFM, NEEDED)
    assert (problems, mismatches) == ([], [])


def test_a_figure_cited_with_no_recompute_is_refused() -> None:
    problems, _, _ = check_recomputations(
        _sub(("money_in", ["VQ-3", "VQ-5"]), ("money_out", ["VQ-2"])), LOG, EFM, NEEDED)
    assert problems == ["money_in@FY2024: no cited query recomputes it"]


def test_a_recompute_of_another_figure_is_still_refused() -> None:
    problems, _, _ = check_recomputations(
        _sub(("money_in", ["VQ-1", "VQ-2"]), ("money_out", ["VQ-2"])), LOG, EFM, NEEDED)
    assert problems == ["VQ-2 does not recompute money_in@FY2024"]


def test_a_query_this_task_never_asked_is_still_refused() -> None:
    problems, _, _ = check_recomputations(
        _sub(("money_in", ["VQ-1", "VQ-99"]), ("money_out", ["VQ-2"])), LOG, EFM, NEEDED)
    assert problems == ["VQ-99 was not asked by this task"]


def test_a_recompute_that_differs_from_the_locked_model_is_still_a_mismatch() -> None:
    problems, mismatches, _ = check_recomputations(
        _sub(("money_in", ["VQ-1"]), ("money_out", ["VQ-6", "VQ-4"])), LOG, EFM, NEEDED)
    assert problems == [] and mismatches == [{"metric": "money_out", "period": "FY2024", "query_id": "VQ-6"}]


def test_a_headline_figure_left_out_is_still_refused() -> None:
    problems, _, _ = check_recomputations(_sub(("money_in", ["VQ-1"])), LOG, EFM, NEEDED)
    assert problems == ["no recomputation for money_out@FY2024"]
