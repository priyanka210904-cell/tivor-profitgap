"""Step 8a's second round (services/orchestrator/steps8a._second_round) needs step 9's list of payments.

Found on job J-2026-AFD31D (2026-11-12): 8a was re-run with rerun_reason answers_applied after a fact changed step 7,
but step 9 had never run, so step9/answers_applied.json did not exist; reading it raised and stopped the whole engine.
With no list, 8a runs a first round over every unmatched payment.
"""

from types import SimpleNamespace

from pg.core import canonical
from services.orchestrator.steps8a import _second_round


class _Conn:
    def __init__(self, reason):
        self.reason = reason

    def execute(self, sql, params=None):
        return SimpleNamespace(fetchone=lambda: (self.reason,))


def _ctx(reason):
    return SimpleNamespace(conn=_Conn(reason), step={"id": "step-8a"})


def test_answers_applied_without_step9_list_is_a_first_round(tmp_path) -> None:
    assert _second_round(_ctx("answers_applied"), tmp_path) is None


def test_answers_applied_with_step9_list_serves_only_those_payments(tmp_path) -> None:
    canonical.write(tmp_path / "step9" / "answers_applied.json", {"second_round": ["R-1", "R-2"]})
    assert _second_round(_ctx("answers_applied"), tmp_path) == {"R-1", "R-2"}


def test_another_reason_is_a_first_round(tmp_path) -> None:
    canonical.write(tmp_path / "step9" / "answers_applied.json", {"second_round": ["R-1"]})
    assert _second_round(_ctx("late_file"), tmp_path) is None
