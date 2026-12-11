"""`pg_verify` recompute runs the SQL path live over the locked records (04 §13.3; audit fix A6, owner decision
2026-10-13: "Live SQL recompute").

Before the fix, recompute returned engine 2's stored output, the same output the model was built from, so the step-8
tester's recomputations could never disagree with the model.
"""

import copy
import json
from decimal import Decimal

import pytest

from helpers import job_through_step7
from pg.compute_sql import engine as engine_sql
from pg.core.decimal_ctx import fixed
from pg.efm.step8 import run_step8
from pg.verify import Verify, VerifyError
from scripts import sample_steps as S

REPLAY = S.SAMPLE / "replay"
FIRST = json.loads((REPLAY / "compute_test.json").read_text(encoding="utf-8"))["submission"]["recomputations"][0]
KEY = (FIRST["metric_id"], FIRST["period_id"])


class CountingSql:
    """Engine 2 as step 8 sees it; `later` changes what every call after the first (the live recompute) returns."""

    def __init__(self, later=None):
        self.calls = 0
        self.later = later

    def __call__(self, inputs):
        self.calls += 1
        payload = engine_sql.run(inputs)
        return payload if self.calls == 1 or self.later is None else self.later(payload)


def _one_cent_more(payload):
    p = copy.deepcopy(payload)
    m = next(m for m in p["metrics"] if (m["id"], m["period"]) == KEY)
    m["value"] = fixed(Decimal(m["value"]) + Decimal("0.01"), 6)
    return p


def _boom(payload):
    raise RuntimeError("duckdb went away")


@pytest.fixture(scope="module")
def job(tmp_path_factory):
    job_dir, _, _, r7 = job_through_step7(tmp_path_factory.mktemp("live"))
    assert r7["status"] == "passed"
    return job_dir


def test_the_tester_recomputes_live_and_matches_on_the_sample(job):
    sql = CountingSql()
    r8 = run_step8(job, replay_dir=REPLAY, engine_sql_run=sql)
    assert r8["status"] == "passed"
    assert sql.calls == 2                                  # once for the comparison, once live for the tester


def test_a_live_value_that_differs_from_the_model_fails_the_gate(job):
    """The check can now fail: the stored output agreed, but the SQL path recomputed live does not."""
    r8 = run_step8(job, replay_dir=REPLAY, engine_sql_run=CountingSql(later=_one_cent_more))
    assert r8["status"] == "escalated"
    assert r8["checks"]["engines_byte_equal"] is True      # the two engines agreed on the stored output
    assert r8["checks"]["tester_recomputations_match"] is False and r8["checks"]["tester_submission_accepted"] is True
    ev = json.loads((job / "step8" / "evidence.json").read_text(encoding="utf-8"))
    assert {"metric": KEY[0], "period": KEY[1], "query_id": FIRST["query_ids"][0]} in ev["tester"]["mismatches"]


def test_a_failed_live_recompute_is_reported_not_guessed(job):
    r8 = run_step8(job, replay_dir=REPLAY, engine_sql_run=CountingSql(later=_boom))
    assert r8["status"] == "escalated" and r8["checks"]["tester_submission_accepted"] is False
    ev = json.loads((job / "step8" / "evidence.json").read_text(encoding="utf-8"))
    assert any("the SQL path could not recompute: RuntimeError: duckdb went away" in p for p in ev["tester"]["problems"])


def _verify(sql_live, kind="compute_test", efm_value="1.000000"):
    efm = {"metrics": [{"id": "m", "period": "FY2023", "value": efm_value}], "efm_sha256": "e" * 64,
           "built_from": {"fact_store": "fs-1:x"}}
    return Verify(sql_live=sql_live, efm=efm, records=[], definitions={}, task_id="T8-TEST-A1", task_kind=kind)


def test_the_live_run_happens_once_per_task_and_only_when_asked():
    calls = []

    def live():
        calls.append(1)
        return {"metrics": [{"id": "m", "period": "FY2023", "value": "2.000000", "status": "verified"}]}
    v = _verify(live)
    assert calls == []                                     # nothing computed until a recompute is asked
    for _ in range(3):
        assert v.query("recompute", {"metric_id": "m", "period_id": "FY2023"})["rows"] == [
            {"sql_value": "2.000000", "status": "verified"}]
    v.rerun("VQ-0002")
    assert calls == [1]


def test_normal_mode_shows_both_values_and_whether_they_are_equal():
    v = _verify(lambda: {"metrics": [{"id": "m", "period": "FY2023", "value": "2.000000", "status": "verified"}]},
                kind="attack", efm_value="1.000000")
    row = v.query("recompute", {"metric_id": "m", "period_id": "FY2023"})["rows"][0]
    assert row == {"sql_value": "2.000000", "status": "verified", "efm_value": "1.000000", "equal": False}


def test_a_failing_live_run_raises_a_verify_error():
    def live():
        raise OSError("parquet missing")
    v = _verify(live)
    with pytest.raises(VerifyError, match="the SQL path could not recompute: OSError: parquet missing"):
        v.query("recompute", {"metric_id": "m", "period_id": "FY2023"})
