"""Step 6's once-per-try lock (services/orchestrator/freeze_step._reusable): a late file is never left out.

A late file that passes step 5 makes step 6 run again on the same row with its try count back at 1 (CLAUDE.md §9.2
items 35 and 93). Before, step 6 matched its earlier lock by step id and try alone, reused the lock made before the
late file, and every later step worked without it (found on job J-2026-AFD31D: the sales register passed step 5
but was never locked). A lock is reused only when it holds exactly the files that have now passed step 5.
"""

from services.orchestrator.freeze_step import _reusable

STEP = {"id": "step-6", "attempt": 1}
BANK = {"file_id": "bank"}
SALES = {"file_id": "sales"}
LOCK_BANK = {"step_id": "step-6", "attempt": 1, "version": 1, "originals": {"bank": "files/bank.csv"}}


def test_the_same_try_with_the_same_files_reuses_its_lock() -> None:
    assert _reusable(LOCK_BANK, STEP, [BANK]) is True


def test_a_late_file_makes_a_new_lock_even_with_the_same_step_and_try() -> None:
    assert _reusable(LOCK_BANK, STEP, [BANK, SALES]) is False


def test_a_file_left_out_since_makes_a_new_lock() -> None:
    lock = dict(LOCK_BANK, originals={"bank": "a", "sales": "b"})
    assert _reusable(lock, STEP, [BANK]) is False


def test_another_try_or_row_makes_a_new_lock() -> None:
    assert _reusable(LOCK_BANK, dict(STEP, attempt=2), [BANK]) is False
    assert _reusable(LOCK_BANK, dict(STEP, id="step-6-other"), [BANK]) is False


def test_a_re_run_of_the_same_files_makes_a_new_lock() -> None:
    """A re-run (rerun.ready: run + 1) of the same files after their readings changed is try 1 again with the same
    file list; it reused the old lock, which held none of the new values (J-2026-844864, 2026-12-10)."""
    assert _reusable(LOCK_BANK, dict(STEP, run=1), [BANK]) is False                  # a lock from before run numbers
    assert _reusable(dict(LOCK_BANK, run=1), dict(STEP, run=2), [BANK]) is False
    assert _reusable(dict(LOCK_BANK, run=2), dict(STEP, run=2), [BANK]) is True       # the same run reuses its lock
