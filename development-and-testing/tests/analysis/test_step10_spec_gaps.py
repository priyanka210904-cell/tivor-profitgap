"""Step-10 spec items closed on 2026-10-26 (PROGRESS.md D104-D108):

- queued analysis work of an older locked version is cancelled, so a new version starts again from the blind
  analysis instead of waiting for ever (04 §3 step 9 "steps 10 onward read only that version");
- the blind analyst runs on the other AI on a cross-vendor job (03 §6.6);
- MECE: children sum to the parent exactly, up to the rounding of the stored figures (04 §12.2 item 4, was D98),
  and no record in two branches (same leaf twice, or a whole figure next to one of its parts);
- targets from actions and levers worked out by code (04 §12.2, AN-T05 / AN-T06): a D-tagged target with a calendar
  date for a past-period lever, an A-tagged benchmark target, the fixed line and a sign-off item for set_at_review.

Needs DATABASE_URL for the engine and gate tests. Synthetic data only.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest

from pg.analysis.input_gate import release_for_analysis, require_admitted
from pg.analysis.submit import Step10Context, check_mece, check_overlap
from pg.analysis.targets import build_targets, step10_targets, target_signoff_items
from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.diagnose.locked_view import LockedView
from services.orchestrator import engine
from services.orchestrator.analyse_step import AnalyseStep
from tests.analysis import model_builder as mb
from tests.analysis import step10_world as sw
from tests.analysis.conftest import remove_world
from tests.registry_copy import registry_gap

DEFS = {"10": AnalyseStep()}


@pytest.fixture()
def step10_registry(tmp_path, monkeypatch):
    """The real registry (Task G3): an approved copy of registry/metrics.yaml with a drift check."""
    from tests.registry_copy import use_real_registry

    return use_real_registry(tmp_path, monkeypatch)


@pytest.fixture()
def job(database, storage_dir, step10_registry) -> Iterator:
    with connect() as conn:
        w = sw.make_world(conn)
        conn.execute("UPDATE jobs SET clock_started_at = now() WHERE id = %s", (w.job_id,))
        engine.start_job(conn, w.job_id)
    yield w
    with connect() as conn:
        remove_world(conn, w)


def _settle(w) -> None:
    for _ in range(10):
        with connect() as conn:
            if not engine.tick(conn, w.job_id, DEFS):
                return
    raise AssertionError("the engine kept changing the job")


def _tasks(w) -> list[tuple]:
    with connect() as conn:
        return conn.execute("""SELECT id::text, kind, efm_version, status::text, vendor_required::text FROM tasks
                               WHERE job_id = %s ORDER BY created_at, id""", (w.job_id,)).fetchall()


# --- stale work of an older version ------------------------------------------------------------------------------

def test_a_new_version_cancels_queued_work_of_the_old_one_when_the_gate_next_decides(job):
    _settle(job)
    assert [(k, v, s) for _, k, v, s, _ in _tasks(job)] == [("analyse_blind", 1, "queued")]
    with connect() as conn:
        sw.add_version(conn, job)
    _settle(job)
    assert [(k, v, s) for _, k, v, s, _ in _tasks(job)] == [("analyse_blind", 1, "queued")]   # the engine alone waits
    with connect() as conn:                                     # any decision of the gate for this job (a claim of
        with pytest.raises(TivorError) as err:                  # the old task here) cancels the old queued work
            require_admitted(conn, job.job_id, 1, purpose="task.claim")
    assert err.value.reason == "REFUSED_STAGE_LOCKED"
    _settle(job)
    assert [(k, v, s) for _, k, v, s, _ in _tasks(job)] == [("analyse_blind", 1, "cancelled"),
                                                           ("analyse_blind", 2, "queued")]
    with connect() as conn:
        reasons = [r[0] for r in conn.execute("""SELECT reason FROM audit_events WHERE job_id = %s
                                                 AND action = 'task.cancel'""", (job.job_id,)).fetchall()]
    assert reasons == ["1 queued analysis task(s) of an older model version cancelled: version 2 is current"]


def test_a_claim_holding_the_old_task_cancels_it_in_its_own_transaction(job):
    _settle(job)
    old = _tasks(job)[0][0]
    with connect() as conn:
        sw.add_version(conn, job)
    with connect() as conn:                                     # what claim() does: the row is locked, then the gate
        conn.execute("SELECT 1 FROM tasks WHERE id = %s FOR UPDATE", (old,))
        with pytest.raises(TivorError):
            require_admitted(conn, job.job_id, 1, purpose="task.claim")
        conn.commit()                                           # the claim goes on with another task and commits
    assert [(k, v, s) for _, k, v, s, _ in _tasks(job)] == [("analyse_blind", 1, "cancelled")]
    _settle(job)
    assert [(k, v, s) for _, k, v, s, _ in _tasks(job)][-1] == ("analyse_blind", 2, "queued")


def test_releasing_the_new_version_cancels_queued_work_of_the_old_one(job):
    _settle(job)
    with connect() as conn:
        sw.add_version(conn, job)
        release_for_analysis(conn, job.job_id, 2, job.reviewer_id, via="web")
    assert [(k, v, s) for _, k, v, s, _ in _tasks(job)] == [("analyse_blind", 1, "cancelled")]


def test_work_of_the_current_version_and_held_work_are_never_cancelled(job):
    _settle(job)
    with connect() as conn:
        require_admitted(conn, job.job_id, 1, purpose="task.claim")       # a pass: nothing is superseded
    assert [s for *_, s, _ in _tasks(job)] == ["queued"]
    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'claimed' WHERE job_id = %s", (job.job_id,))
        sw.add_version(conn, job)
        release_for_analysis(conn, job.job_id, 2, job.reviewer_id, via="web")
    assert [s for *_, s, _ in _tasks(job)] == ["claimed"]                  # someone holds it: the queue's to end


# --- cross-vendor blind analyst ----------------------------------------------------------------------------------

def test_on_a_cross_vendor_job_the_blind_analyst_runs_on_the_other_ai(job):
    with connect() as conn:
        conn.execute("UPDATE jobs SET ai_mode = 'cross_vendor' WHERE id = %s", (job.job_id,))
    _settle(job)
    blind = _tasks(job)[0]
    assert (blind[1], blind[4]) == ("analyse_blind", "chatgpt")
    with connect() as conn:
        sw.accept(conn, blind[0], sw.good_breadth(), job.owner_id)
    _settle(job)
    assert [(k, vendor) for _, k, _, _, vendor in _tasks(job)] == [("analyse_blind", "chatgpt"), ("analyse", "claude")]


def test_on_a_single_ai_job_the_blind_analyst_uses_the_job_ai(job):
    _settle(job)
    assert _tasks(job)[0][4] == "claude"


# --- MECE ------------------------------------------------------------------------------------------------------------

class _View:
    """A locked model seen through the calls check_mece makes: `category_out` = 1000.000000 with three parts."""

    def __init__(self, parts: dict[str, str], total: str | None = "1000.000000") -> None:
        self.parts = {k: Decimal(v) for k, v in parts.items()}
        self.total = None if total is None else Decimal(total)

    def main_period(self):
        return "FY2023"

    def keyed_family(self, base, pid):
        return dict(self.parts)

    def has_metric(self, mid):
        return mid == "category_out" and self.total is not None

    def value(self, mid, pid):
        return self.total


def _ctx(view) -> Step10Context:
    return Step10Context(view=view, efm_version=1, catalogue={}, mandatory=[], not_received=frozenset(),
                         record_schema={})


def _tree(*keys: str) -> list[dict]:
    return [{"node_id": "root", "parent": None, "text": "Spending", "leaf_ref": None}] + [
        {"node_id": f"n{i}", "parent": "root", "text": k.title(), "leaf_ref": f"m:category_out[{k}]"}
        for i, k in enumerate(keys)]


def test_mece_children_must_add_up_exactly_not_within_materiality():
    view = _View({"rent": "650.000000", "food": "310.000000", "other": "39.990000"})
    assert [p.code for p in check_mece(_tree("rent", "food", "other"), _ctx(view))] == ["MECE_SUM"]   # 0.001% off
    exact = _View({"rent": "650.000000", "food": "310.000000", "other": "40.000000"})
    assert check_mece(_tree("rent", "food", "other"), _ctx(exact)) == []


def test_mece_allows_only_the_rounding_of_the_stored_figures():
    view = _View({"rent": "650.000001", "food": "310.000000", "other": "40.000000"})
    assert check_mece(_tree("rent", "food", "other"), _ctx(view)) == []
    view = _View({"rent": "650.000010", "food": "310.000000", "other": "40.000000"})
    assert [p.code for p in check_mece(_tree("rent", "food", "other"), _ctx(view))] == ["MECE_SUM"]


def test_no_record_in_two_branches():
    tree = _tree("rent", "food", "other") + [
        {"node_id": "x", "parent": "root", "text": "Rent again", "leaf_ref": "m:category_out[rent]"}]
    problems = check_overlap(tree)
    assert [p.code for p in problems] == ["MECE_OVERLAP"] and "n0" in problems[0].text and "x" in problems[0].text
    whole = [{"node_id": "r", "parent": None, "text": "Profit", "leaf_ref": None},
             {"node_id": "a", "parent": "r", "text": "All spending", "leaf_ref": "m:category_out"},
             {"node_id": "b", "parent": "r", "text": "Rent", "leaf_ref": "m:category_out[rent]"},
             {"node_id": "c", "parent": "r", "text": "Staff", "leaf_ref": "free"},
             {"node_id": "d", "parent": "r", "text": "Team", "leaf_ref": "free"}]
    assert [p.code for p in check_overlap(whole)] == ["MECE_OVERLAP"]          # free text is never compared
    assert check_overlap(_tree("rent", "food")) == []


# --- targets (AN-T05, AN-T06) ----------------------------------------------------------------------------------------

def _view(doc=None) -> LockedView:
    return LockedView(doc or sw.step10_doc(), country="US", fy_start_month=1)


def test_an_t05_a_past_period_lever_gives_a_d_tagged_target_with_a_calendar_date():
    targets = build_targets(sw.good_analysis(), _view(), date(2024, 5, 10))
    a1 = targets[0]
    assert a1["status"] == "projection" and a1["by"] == "2024-06-30"
    assert a1["from"] == {"figure": "m:category_out[rent]@FY2023", "value": "650.000000", "tag": "V"}
    assert a1["to"] == {"figure": "m:category_out[rent]@FY2022", "value": "650.000000", "tag": "D"}
    assert all(not isinstance(v, float) for t in targets for v in (t.get("from") or {}).values())


def test_an_t06_set_at_review_prints_the_fixed_line_and_adds_a_signoff_item():
    targets = build_targets(sw.good_analysis(), _view(), date(2024, 5, 10))
    a2 = targets[1]
    assert (a2["status"], a2["from"], a2["to"], a2["by"]) == ("set_at_review", None, None, None)
    assert a2["line"] == "Target and date set by accounts person at review"
    assert target_signoff_items(targets) == [{"kind": "target_and_date", "action_id": "A2", "open": True,
                                              "text": "Target and date set by accounts person at review"}]


# The generic pack's one benchmark (build/registry-drafts/industries/generic.yaml) is for cash_buffer_days, which
# registry/metrics.yaml does not define: a registry gap for the owner (D137), never a stand-in metric.
@registry_gap("cash_buffer_days")
def test_a_benchmark_lever_gives_an_a_tagged_target_and_horizons_follow_the_fiscal_year():
    doc = sw.step10_doc()
    doc["metrics"] = [m for m in doc["metrics"] if m["id"] != "days_receivable"] + [
        mb.proven("cash_buffer_days", y, "12", "count") for y in mb.YEARS]
    payload = sw.good_analysis()
    payload["actions"] = [{"action_id": "A9", "owner_role": "owner", "target_metric": "cash_buffer_days",
                           "by": "next_year_end"}]
    payload["levers"] = [{"lever_id": "L9", "action_id": "A9", "metric_ref": "cash_buffer_days@FY2023",
                          "target_basis": "benchmark", "target_ref": "bm_generic_cash_buffer_days"}]
    (t,) = build_targets(payload, _view(doc), date(2024, 5, 10), fy_start_month=4)
    assert t["to"] == {"benchmark": "bm_generic_cash_buffer_days", "value": "27", "tag": "A"}
    assert t["by"] == "2025-03-31"
    payload["actions"][0]["by"] = "set_at_review"                              # no horizon: left to the reviewer
    assert build_targets(payload, _view(doc), date(2024, 5, 10))[0]["status"] == "set_at_review"


def test_step10_targets_reads_the_accepted_analysis_of_that_version(job):
    with connect() as conn:
        assert step10_targets(conn, job.job_id, 1, date(2024, 5, 10)) is None
    _settle(job)
    with connect() as conn:
        sw.accept(conn, _tasks(job)[0][0], sw.good_breadth(), job.owner_id)
    _settle(job)
    with connect() as conn:
        sw.accept(conn, _tasks(job)[1][0], sw.good_analysis(), job.owner_id)
    with connect() as conn:
        targets = step10_targets(conn, job.job_id, 1, date(2024, 5, 10))
    assert [(t["action_id"], t["status"]) for t in targets] == [("A1", "projection"), ("A2", "set_at_review")]


# --- main period: the latest FULL fiscal year (J-2026-41D95A, 2026-12-02) ---------------------------------------------

def _india_view(periods: list[str]) -> LockedView:
    return LockedView({"periods": periods, "metrics": []}, country="IN", fy_start_month=4)


def test_main_period_skips_a_part_year_when_the_model_lists_its_months():
    months = [f"M{y}-{m:02d}" for y, m in [(2024, mm) for mm in range(8, 13)] + [(2025, mm) for mm in range(1, 13)]
              + [(2026, mm) for mm in range(1, 8)]]                  # Aug 2024 .. Jul 2026
    view = _india_view(["FY24-25", "FY25-26", "FY26-27", *months])
    assert view.main_period() == "FY25-26"                            # FY26-27 holds only Apr-Jul 2026


def test_main_period_is_the_latest_year_when_no_months_are_listed():
    assert _india_view(["FY24-25", "FY25-26", "FY26-27"]).main_period() == "FY26-27"


def test_d185_a_target_from_a_part_covered_year_is_left_to_the_reviewer():
    """J-2026-41D95A 2026-12-08: an earlier year the records cover only in part is not a fair goal for a full main
    year, so the target is set at review. A fully covered earlier year still gives the target."""
    doc = sw.step10_doc()
    full = [f"M2022-{m:02d}" for m in range(1, 13)] + [f"M2023-{m:02d}" for m in range(1, 13)]
    doc_full = {**doc, "periods": list(doc.get("periods") or []) + full}
    assert build_targets(sw.good_analysis(), _view(doc_full), date(2024, 5, 10))[0]["status"] == "projection"
    part = [f"M2022-{m:02d}" for m in range(7, 13)] + [f"M2023-{m:02d}" for m in range(1, 13)]
    doc_part = {**doc, "periods": list(doc.get("periods") or []) + part}
    t = build_targets(sw.good_analysis(), _view(doc_part), date(2024, 5, 10))[0]
    assert (t["status"], t["to"], t["by"]) == ("set_at_review", None, None)
