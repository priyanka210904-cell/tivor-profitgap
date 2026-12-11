"""Prescribe P1-a: the shared "recommendation with proof" engine, pg.prescribe.recommend (CLAUDE.md W13, §9.2
item 107; 04 §6.8 rules 1-6 and REC-T01..T05; 04 §16 group 10; 04 §14.3).

- Code confirms every cited figure before a recommendation is shown: a metric must be in the admitted locked
  model of that version and not `not_measurable`; its printed value is the formatter's display string with its
  V / D / A tag (an A figure is valid proof; rule 3 caps the strength). A file locator is re-read by code through the `locator_reread` hook (services/orchestrator/hooks.py);
  without the hook the item is unconfirmed. One unconfirmed item blocks the whole recommendation: it is stored
  as `blocked` and never shown.
- The AI never types a figure: a digit or number word in the reasoning, counter-evidence or "would change if"
  text is refused (the numeral scan of the submit path), and an evidence item that carries its own value is refused.
- Strength caps (rule 3): code lowers an over-strong strength and logs the change; it never refuses for that.
- The person decides: a choice different from the recommendation needs a reason, and then shows on the sign-off
  list (group 10).
- Numbers stay strings or Decimal, never float (N3).

Synthetic data only (CLAUDE.md S6).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

import tests.mcp.conftest  # noqa: F401  (loads .env the same way as the MCP tests)
from pg.core.errors import TivorError
from pg.db.connect import connect
from services.orchestrator import hooks
from tests.analysis import model_builder as mb
from tests.analysis.conftest import build_world, remove_world

RULE = "test_rule@v1"           # recommendations made by a code rule (no AI task row needed)
REASON = "Placeholders only: {{m:revenue_invoiced@FY2023}} is the latest proved sales figure."
COUNTER = "Sales in {{m:revenue_invoiced@FY2022}} were similar, so the change may be smaller than it looks."
FLIP = "A second version of the sales register that disagrees with the locked figures."


# --- fixtures ----------------------------------------------------------------------------------------------

@pytest.fixture()
def storage_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    return tmp_path / "files"


@pytest.fixture()
def metrics_registry(tmp_path: Path, monkeypatch) -> Path:
    from pg.analysis.input_gate import evidence

    from tests.registry_copy import use_real_registry

    path = use_real_registry(tmp_path, monkeypatch)   # the real registry (Task G3)
    return path


EXTRA = (
    # an unproven figure (A tag): may be shown, but is not proof
    {"id": "interest_cost", "period": "FY2023", "value": "50.000000", "type": "money", "status": "unproven",
     "tag": "A", "provenance": None, "depends_on": []},
    # a figure the files cannot support
    {"id": "raw_material_spend", "period": "FY2023", "value": None, "type": "money", "status": "not_measurable",
     "tag": None, "provenance": None, "depends_on": []},
)


@pytest.fixture()
def world(storage_dir, metrics_registry):
    with connect() as conn:
        w = build_world(conn, mb.base_doc(extra_metrics=EXTRA))
    yield w
    with connect() as conn:
        j = (w.job_id,)
        conn.execute("DELETE FROM recommendation_evidence WHERE rec_id IN "
                     "(SELECT id FROM recommendations WHERE job_id = %s)", j)
        conn.execute("DELETE FROM recommendations WHERE job_id = %s", j)
        conn.execute("DELETE FROM findings WHERE job_id = %s", j)
        conn.execute("DELETE FROM question_options WHERE question_id IN (SELECT id FROM questions WHERE job_id = %s)", j)
        remove_world(conn, w)


@pytest.fixture()
def reread(monkeypatch):
    """A synthetic re-read service: the characters 'printed' at each locator of this test's files."""
    printed: dict[tuple[str, str, str], str] = {}

    def fake(conn, job_id, locator):
        return printed.get((str(locator.get("file_id")), locator.get("sheet"), locator.get("cell")))

    monkeypatch.setitem(hooks.OVERRIDES, "locator_reread", fake)
    return printed


@pytest.fixture()
def no_reread(monkeypatch):
    """The re-read service is not built: the hook points at a module that does not exist."""
    monkeypatch.setitem(hooks.HOOKS, "locator_reread",
                        ("pg.checks._not_built_reread", "reread", "the locator re-read"))
    monkeypatch.delitem(hooks.OVERRIDES, "locator_reread", raising=False)


def _file_id(w) -> str:
    with connect() as conn:
        return str(conn.execute("SELECT id FROM files WHERE job_id = %s ORDER BY period_from LIMIT 1",
                                (w.job_id,)).fetchone()[0])


def _loc(file_id: str, cell: str = "B12") -> dict:
    return {"kind": "xlsx", "file_id": file_id, "sheet": "Sales", "cell": cell}


def _options() -> list[dict]:
    return [{"key": "send_back", "label": "Try reading the file once more", "effect_ref": "scn_send_back"},
            {"key": "exclude_file", "label": "Leave the file out", "effect_ref": "scn_exclude"},
            {"key": "mark_unproven", "label": "Mark it couldn't verify", "effect_none_reason": "not_a_number"}]


def _store(conn, w, *, evidence, strength="moderate", subject_type="escalation", subject_id=None, options=None,
           recommended="exclude_file", reasoning=REASON, counter=COUNTER, flip=FLIP):
    from pg.prescribe.recommend import store_recommendation

    return store_recommendation(
        conn, job_id=w.job_id, efm_version=1, subject_type=subject_type, subject_id=subject_id or str(uuid.uuid4()),
        options=_options() if options is None else options, recommended_option_key=recommended, strength=strength,
        reasoning_tpl=reasoning, counter_evidence_tpl=counter, would_change_if_tpl=flip, evidence=evidence,
        created_by_task=None, created_by_rule=RULE)


def _row(rec_id: str) -> dict:
    with connect() as conn:
        cur = conn.execute("SELECT status, strength, option_id, efm_version FROM recommendations WHERE id = %s",
                           (rec_id,))
        status, strength, option_id, efm_version = cur.fetchone()
        ev = conn.execute("""SELECT kind, ref, printed_value_enc, confirmed, confirm_note FROM recommendation_evidence
                             WHERE rec_id = %s ORDER BY ordinal""", (rec_id,)).fetchall()
    return {"status": status, "strength": strength, "option_id": option_id, "efm_version": efm_version,
            "evidence": [{"kind": k, "ref": r, "printed": bytes(p).decode(), "confirmed": c, "note": n}
                         for k, r, p, c, n in ev]}


def _no_float(value) -> None:
    assert not isinstance(value, float), value
    if isinstance(value, dict):
        for v in value.values():
            _no_float(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _no_float(v)


# --- 1. confirm_evidence: code confirms every cited figure (04 §6.8 rule 1) ------------------------------------

def test_metric_evidence_is_confirmed_with_the_display_value_and_tag(world) -> None:
    from pg.prescribe.recommend import confirm_evidence

    with connect() as conn:
        got = confirm_evidence(conn, world.job_id, 1, [
            {"kind": "metric", "ref": "revenue_invoiced@FY2023"},
            {"kind": "metric", "ref": {"metric_id": "contribution_pct", "period_id": "FY2022"}}])
    assert [g["confirmed"] for g in got] == [True, True]
    assert got[0]["printed_value"] == "$1,000 (V)"
    assert got[0]["tag"] == "V"
    assert got[1]["tag"] == "D"
    assert got[1]["printed_value"].endswith("(D)")
    for g in got:
        assert isinstance(g["printed_value"], str)
        _no_float(g)


def test_unknown_metric_is_not_confirmed(world) -> None:
    from pg.prescribe.recommend import confirm_evidence

    with connect() as conn:
        got = confirm_evidence(conn, world.job_id, 1, [{"kind": "metric", "ref": "revenue_invoiced@FY2019"},
                                                       {"kind": "metric", "ref": "no_such_metric@FY2023"}])
    assert [g["confirmed"] for g in got] == [False, False]
    assert all(g["printed_value"] is None and g["reason"] for g in got)


def test_rec_t02_not_measurable_metric_is_not_confirmed(world) -> None:
    from pg.prescribe.recommend import confirm_evidence

    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [{"kind": "metric", "ref": "raw_material_spend@FY2023"}])
    assert got["confirmed"] is False
    assert "not measurable" in got["reason"]


def test_assumption_metric_is_confirmed_with_its_a_tag(world) -> None:
    """04 §6.8 rule 1: only not_measurable is refused; the printed value carries the V / D / A tag."""
    from pg.prescribe.recommend import confirm_evidence

    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [{"kind": "metric", "ref": "interest_cost@FY2023"}])
    assert got["confirmed"] is True
    assert got["tag"] == "A"
    assert got["printed_value"] == "$50 (A)"
    assert got["reason"] is None


def test_metric_of_a_version_that_is_not_admitted_is_not_confirmed(world) -> None:
    from pg.prescribe.recommend import confirm_evidence

    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 2, [{"kind": "metric", "ref": "revenue_invoiced@FY2023"}])
    assert got["confirmed"] is False
    assert got["reason"]


def test_file_locator_shows_what_code_read_there(world, reread) -> None:
    from pg.prescribe.recommend import confirm_evidence

    fid = _file_id(world)
    reread[(fid, "Sales", "B12")] = "1,250.00"
    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [{"kind": "file_locator", "ref": _loc(fid)}])
    assert got["confirmed"] is True
    assert got["printed_value"] == "1,250.00"


def test_rec_t01_locator_outside_this_jobs_files_is_not_confirmed(world, reread) -> None:
    from pg.prescribe.recommend import confirm_evidence

    stranger = str(uuid.uuid4())
    reread[(stranger, "Sales", "B12")] = "1,250.00"          # even if something answers there
    fid = _file_id(world)
    with connect() as conn:
        got = confirm_evidence(conn, world.job_id, 1, [
            {"kind": "file_locator", "ref": _loc(stranger)},
            {"kind": "file_locator", "ref": _loc(fid, "Z99")},      # a file of this job, but no value there
            {"kind": "file_locator", "ref": {"kind": "xlsx", "sheet": "Sales", "cell": "B12"}}])   # no file named
    assert [g["confirmed"] for g in got] == [False, False, False]
    assert all(g["printed_value"] is None and g["reason"] for g in got)


def _file_ids(w) -> list[str]:
    with connect() as conn:
        return [str(r[0]) for r in conn.execute("SELECT id FROM files WHERE job_id = %s ORDER BY period_from",
                                                (w.job_id,))]


AI_PLACE = {"kind": "xlsx", "sheet": "Sales", "cell": "B12"}      # an AI's locator: the locked schema names no file


def test_gap3_a_place_with_no_file_named_is_confirmed_in_the_one_file_that_prints_it(world, reread) -> None:
    """Owner, 2026-10-26 and 2026-11-23 (gap 3, option A): code finds the file from the place."""
    from pg.prescribe.recommend import confirm_evidence

    files = _file_ids(world)
    assert len(files) >= 2                                   # the place really has to be looked for
    reread[(files[1], "Sales", "B12")] = "1,250.00"
    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [{"kind": "file_locator", "ref": dict(AI_PLACE)}])
    assert got["confirmed"] is True and got["printed_value"] == "1,250.00"
    assert got["ref"] == dict(AI_PLACE, file_id=files[1])     # the file code found is kept with the proof


def test_gap3_a_place_printed_in_two_files_is_refused_never_guessed(world, reread) -> None:
    from pg.prescribe.recommend import confirm_evidence

    files = _file_ids(world)
    reread[(files[0], "Sales", "B12")] = "1,250.00"
    reread[(files[1], "Sales", "B12")] = "1,250.00"           # even with the same characters in both
    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [{"kind": "file_locator", "ref": dict(AI_PLACE)}])
    assert got["confirmed"] is False and got["printed_value"] is None
    assert "more than one" in got["reason"]
    assert "file_id" not in got["ref"]


def test_gap3_a_file_that_cannot_be_re_read_leaves_the_place_unproved(world, monkeypatch) -> None:
    """If one file cannot be re-read, code cannot tell the place is in one file only: refused, not guessed."""
    from pg.core.errors import TivorError
    from pg.prescribe.recommend import confirm_evidence

    files = _file_ids(world)

    def fake(conn, job_id, locator):
        if locator.get("file_id") == files[0]:
            raise TivorError("server", "INTERNAL", "the stored original is missing", "Upload it again.")
        return "1,250.00"

    monkeypatch.setitem(hooks.OVERRIDES, "locator_reread", fake)
    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [{"kind": "file_locator", "ref": dict(AI_PLACE)}])
    assert got["confirmed"] is False and "could not be re-read" in got["reason"]


def _both_paths(world, ref) -> tuple:
    """The same proof on the recommendation path and on the dashboard path (step 12b): (verdict, reason) each."""
    from pg.prescribe.dashboard_spec import _confirm_with
    from pg.prescribe.recommend import confirm_evidence

    item = {"kind": "file_locator", "ref": ref}
    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [dict(item)])
        (why,) = _confirm_with(conn, world.job_id, None)([dict(item)])
    return (got["confirmed"], got["reason"]), (why is None, why)


@pytest.mark.parametrize("prints_in, names, confirmed", [
    ([0], None, True),            # one file prints there: that file is found
    ([0, 1], None, False),        # two do: code cannot tell which one
    ([], None, False),            # none does
    ([0, 1], 1, True),            # the file is named: that file only
    ([0], 1, False),
    ([0], "other", False),        # not one of this job's files
])
def test_the_same_proof_gets_the_same_verdict_on_both_paths(world, reread, prints_in, names, confirmed) -> None:
    files = _file_ids(world)
    place = {k: v for k, v in _loc("x").items() if k != "file_id"}
    for i in prints_in:
        reread[(files[i], "Sales", "B12")] = "1,250.00"
    if names is not None:
        place["file_id"] = str(uuid.uuid4()) if names == "other" else files[names]
    rec, dash = _both_paths(world, place)
    assert rec == dash and rec[0] is confirmed


def test_the_same_proof_gets_the_same_verdict_without_a_re_read(world, no_reread) -> None:
    rec, dash = _both_paths(world, dict(AI_PLACE))
    assert rec == dash and rec[0] is False


def test_the_same_proof_gets_the_same_verdict_when_a_file_cannot_be_re_read(world, monkeypatch) -> None:
    from pg.core.errors import TivorError

    def broken(conn, job_id, locator):
        raise TivorError("server", "INTERNAL", "the stored original is missing", "Upload it again.")

    monkeypatch.setitem(hooks.OVERRIDES, "locator_reread", broken)
    rec, dash = _both_paths(world, dict(AI_PLACE))
    assert rec == dash and rec[0] is False


def test_file_locator_without_the_reread_service_is_not_confirmed(world, no_reread) -> None:
    from pg.prescribe.recommend import confirm_evidence

    with connect() as conn:
        (got,) = confirm_evidence(conn, world.job_id, 1, [{"kind": "file_locator", "ref": _loc(_file_id(world))}])
    assert got["confirmed"] is False
    assert got["reason"] == "the re-read service is not available"


def test_reread_hook_is_registered() -> None:
    assert "locator_reread" in hooks.HOOKS


# --- 2. store_recommendation ------------------------------------------------------------------------------------

def test_confirmed_recommendation_is_stored_and_shown(world, reread) -> None:
    fid = _file_id(world)
    reread[(fid, "Sales", "B12")] = "1,250.00"
    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"},
                                            {"kind": "file_locator", "ref": _loc(fid)}])
    assert got.status == "shown"
    row = _row(got.rec_id)
    assert (row["status"], row["option_id"], row["efm_version"]) == ("shown", "exclude_file", 1)
    assert [e["confirmed"] for e in row["evidence"]] == [True, True]
    assert [e["printed"] for e in row["evidence"]] == ["$1,000 (V)", "1,250.00"]
    assert row["evidence"][0]["ref"] == {"metric_id": "revenue_invoiced", "period_id": "FY2023"}
    with connect() as conn:
        n = conn.execute("""SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'recommendation.store'
                            AND outcome = 'ok'""", (world.job_id,)).fetchone()[0]
    assert n == 1


def test_rec_t01_one_unconfirmable_citation_blocks_the_recommendation(world, reread) -> None:
    from pg.prescribe.recommend import view

    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"},
                                            {"kind": "file_locator", "ref": _loc(str(uuid.uuid4()))}])
    assert got.status == "blocked"
    row = _row(got.rec_id)
    assert row["status"] == "blocked"
    assert [e["confirmed"] for e in row["evidence"]] == [True, False]
    with connect() as conn:
        shown = view(conn, got.rec_id, options=_options())
    assert shown["status"] == "blocked"
    assert "recommendation" not in shown and "why" not in shown
    assert shown["reason"]


def test_rec_t02_not_measurable_citation_blocks(world) -> None:
    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "metric", "ref": "raw_material_spend@FY2023"}])
    assert got.status == "blocked"


def test_missing_reread_service_blocks(world, no_reread) -> None:
    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "file_locator", "ref": _loc(_file_id(world))}])
    assert got.status == "blocked"
    assert "the re-read service is not available" in [i["reason"] for i in got.items]


def _lowered(world) -> list[str]:
    with connect() as conn:
        return [r[0] for r in conn.execute(
            """SELECT reason FROM audit_events WHERE job_id = %s AND action = 'recommendation.strength_lowered'""",
            (world.job_id,)).fetchall()]


def test_rec_t03_all_assumption_evidence_submitted_strong_is_stored_weak_and_logged(world) -> None:
    with connect() as conn:
        got = _store(conn, world, strength="strong", evidence=[{"kind": "metric", "ref": "interest_cost@FY2023"}])
    assert got.status == "shown"
    assert (got.strength, got.strength_submitted) == ("weak", "strong")
    assert _row(got.rec_id)["strength"] == "weak"
    assert _row(got.rec_id)["evidence"][0]["printed"] == "$50 (A)"
    reasons = _lowered(world)
    assert len(reasons) == 1 and "strong" in reasons[0] and "weak" in reasons[0]


def test_rec_t03_mixed_evidence_strong_is_lowered_to_moderate_and_logged(world) -> None:
    with connect() as conn:
        got = _store(conn, world, strength="strong", evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"},
                                                               {"kind": "metric", "ref": "interest_cost@FY2023"}])
    assert got.status == "shown"
    assert (got.strength, got.strength_submitted) == ("moderate", "strong")
    assert _row(got.rec_id)["strength"] == "moderate"
    reasons = _lowered(world)
    assert len(reasons) == 1 and "moderate" in reasons[0]


@pytest.mark.parametrize("field", ["reasoning", "counter", "flip"])
@pytest.mark.parametrize("text", ["Sales fell by 12 in a year.", "Costs rose to $4,500 last year."])
def test_typed_number_in_prose_is_refused(world, field, text) -> None:
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"}], **{field: text})
    assert err.value.reason == "NUMERAL_SCAN"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM recommendations WHERE job_id = %s",
                            (world.job_id,)).fetchone()[0] == 0


def test_evidence_that_types_its_own_value_is_refused(world) -> None:
    """Rule 1: the AI cites the place only; code fills the printed value (REC-T01 'never AI-typed text')."""
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023",
                                           "printed_value": "$9,999"}])
    assert err.value.reason == "SCHEMA"


@pytest.mark.parametrize("change", [
    {"strength": "very strong"},
    {"options": _options()[:1]},
    {"options": _options() + [{"key": "d", "effect_ref": "x"}, {"key": "e", "effect_ref": "y"}]},
    {"recommended": "not_an_option"},
    {"options": [{"key": "a", "effect_ref": "x", "effect_none_reason": "no_figure_yet"}, {"key": "b", "effect_ref": "y"}],
     "recommended": "a"},
    {"options": [{"key": "a"}, {"key": "b", "effect_ref": "y"}], "recommended": "a"},
    {"options": [{"key": "a", "effect_ref": "x"}, {"key": "a", "effect_ref": "y"}], "recommended": "a"},
    {"evidence": []},
    {"evidence": [{"kind": "pattern", "ref": "p1"}]},
])
def test_bad_shape_is_refused(world, change) -> None:
    kwargs = {"evidence": [{"kind": "metric", "ref": "revenue_invoiced@FY2023"}]} | change
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            _store(conn, world, **kwargs)
    assert err.value.reason == "SCHEMA"


def test_float_anywhere_is_refused(world) -> None:
    opts = _options()
    opts[0] = {"key": "send_back", "effect_ref": 12.5}
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            _store(conn, world, options=opts, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"}])
    assert err.value.reason == "SCHEMA"


def test_rec_t03_strength_caps_are_code_rules() -> None:
    from pg.prescribe.recommend import cap_strength

    assert cap_strength("strong", ["A", "A"]) == ("weak", "every proof item is an assumption")
    assert cap_strength("moderate", ["A"])[0] == "weak"
    assert cap_strength("strong", ["V", "A"])[0] == "moderate"
    assert cap_strength("strong", ["V", "D"]) == ("strong", None)
    assert cap_strength("strong", ["V"], open_blocking_on_cited_file=True)[0] == "moderate"
    assert cap_strength("weak", ["A"]) == ("weak", None)
    assert cap_strength("moderate", ["V"]) == ("moderate", None)


def test_rec_t03_over_strong_strength_is_lowered_and_logged(world, reread) -> None:
    """Strong needs no open blocking finding on a cited file (rule 3): code lowers it, records the change, and does
    not refuse."""
    fid = _file_id(world)
    reread[(fid, "Sales", "B12")] = "1,250.00"
    with connect() as conn:
        step9 = conn.execute("SELECT id FROM job_steps WHERE job_id = %s AND step_no = 9", (world.job_id,)).fetchone()[0]
        task = conn.execute(
            """INSERT INTO tasks (job_id, client_id, job_step_id, step_no, kind, role_class, vendor_required,
                                  input_slice_ids, prompt_id, prompt_version, schema_id, schema_version, model_tier,
                                  priority) VALUES (%s, %s, %s, 5, 'extraction_test', 'tester', 'claude', '{}',
                                  'extraction_test', 'v1', 'test', 'v1', 'standard', 100) RETURNING id""",
            (world.job_id, world.client_id, step9)).fetchone()[0]
        conn.execute("""INSERT INTO findings (job_id, client_id, file_id, task_id, severity, category, locator)
                        VALUES (%s, %s, %s, %s, 'blocking', 'value_mismatch', '{"cell":"B12"}'::jsonb)""",
                     (world.job_id, world.client_id, fid, task))
    with connect() as conn:
        got = _store(conn, world, strength="strong", evidence=[{"kind": "file_locator", "ref": _loc(fid)}])
    assert got.status == "shown"
    assert (got.strength, got.strength_submitted) == ("moderate", "strong")
    assert got.strength_note
    assert _row(got.rec_id)["strength"] == "moderate"
    with connect() as conn:
        reasons = [r[0] for r in conn.execute(
            """SELECT reason FROM audit_events WHERE job_id = %s AND action = 'recommendation.strength_lowered'""",
            (world.job_id,)).fetchall()]
    assert len(reasons) == 1 and "strong" in reasons[0] and "moderate" in reasons[0]


def test_forecast_action_stores_with_only_act_now(world) -> None:
    """D91: a forecast action has one option, act_now (0017; 04 §6.7a.6); no made-up not_now option is needed."""
    from pg.prescribe.recommend import view

    only = [{"key": "act_now", "label": "Do it now", "effect_ref": "act_1"}]
    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"}],
                     subject_type="forecast_action", options=only, recommended="act_now")
    assert got.status == "shown"
    assert _row(got.rec_id)["option_id"] == "act_now"
    with connect() as conn:
        assert [o["key"] for o in view(conn, got.rec_id, options=only)["options"]] == ["act_now"]


def test_one_option_is_still_refused_for_other_subjects(world) -> None:
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"}],
                   options=[{"key": "act_now", "label": "Do it now", "effect_ref": "act_1"}], recommended="act_now")
    assert err.value.reason == "SCHEMA"


def test_a_new_recommendation_supersedes_the_live_one(world) -> None:
    subject = str(uuid.uuid4())
    with connect() as conn:
        first = _store(conn, world, subject_id=subject, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"}])
    with connect() as conn:
        second = _store(conn, world, subject_id=subject, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2022"}])
    assert _row(first.rec_id)["status"] == "superseded"
    assert _row(second.rec_id)["status"] == "shown"


# --- questions: options live in question_options (02 DDL) ------------------------------------------------------
# These cite a re-read file value: while a question is open the analysis input gate does not admit the model
# (QUESTIONS_OPEN), so a step-9 question's metric proof cannot be confirmed through it (reported conflict).

def _question(w) -> str:
    with connect() as conn:
        qid = str(conn.execute(
            """INSERT INTO questions (job_id, client_id, fork_key, kind, origin_step, ordinal, text_enc,
                                      conservative_option)
               VALUES (%s, %s, 'fork_test', 'fork', 9, 1, 'Which reading is right?', 'B') RETURNING id""",
            (w.job_id, w.client_id)).fetchone()[0])
        for key, ref, none in (("A", "scn_a", None), ("B", None, "no_figure_yet")):
            conn.execute("""INSERT INTO question_options (question_id, client_id, option_key, label_enc, effect_ref,
                                                          effect_none_reason) VALUES (%s, %s, %s, %s, %s, %s)""",
                         (qid, w.client_id, key, f"Option {key} label".encode(), ref, none))
    return qid


Q_OPTIONS = [{"key": "A", "effect_ref": "scn_a"}, {"key": "B", "effect_none_reason": "no_figure_yet"}]


def test_question_recommendation_marks_the_recommended_option(world, reread) -> None:
    from pg.prescribe.recommend import view

    qid = _question(world)
    fid = _file_id(world)
    reread[(fid, "Sales", "B12")] = "1,250.00"
    with connect() as conn:
        got = _store(conn, world, subject_type="question", subject_id=qid, options=Q_OPTIONS, recommended="A",
                     evidence=[{"kind": "file_locator", "ref": _loc(fid)}])
        flags = dict(conn.execute("SELECT option_key, recommended FROM question_options WHERE question_id = %s",
                                  (qid,)).fetchall())
        shown = view(conn, got.rec_id)
    assert got.status == "shown"
    assert flags == {"A": True, "B": False}
    assert [o["key"] for o in shown["options"]] == ["A", "B"]          # fixed order, the recommended one not moved
    assert shown["options"][0]["label"] == "Option A label"


def test_question_options_must_match_the_question(world) -> None:
    qid = _question(world)
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            _store(conn, world, subject_type="question", subject_id=qid, recommended="A",
                   options=[{"key": "A", "effect_ref": "scn_a"}, {"key": "C", "effect_ref": "scn_c"}],
                   evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"}])
    assert err.value.reason == "SCHEMA"


def test_blocked_question_recommendation_marks_no_option(world) -> None:
    qid = _question(world)
    with connect() as conn:
        got = _store(conn, world, subject_type="question", subject_id=qid, options=Q_OPTIONS, recommended="A",
                     evidence=[{"kind": "metric", "ref": "raw_material_spend@FY2023"}])
        flags = [r[0] for r in conn.execute("SELECT recommended FROM question_options WHERE question_id = %s",
                                             (qid,)).fetchall()]
    assert got.status == "blocked"
    assert flags == [False, False]


# --- 3. record_choice: the person decides (rule 6, REC-T04, §16 group 10) ---------------------------------------

def _shown(world) -> str:
    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"}])
    assert got.status == "shown"
    return got.rec_id


def test_rec_t04_different_choice_without_reason_is_refused(world) -> None:
    from pg.prescribe.recommend import record_choice

    rec = _shown(world)
    for reason in (None, "", "   "):
        with connect() as conn:
            with pytest.raises(TivorError) as err:
                record_choice(conn, rec, world.owner_id, "send_back", reason)
        assert err.value.reason == "SCHEMA"
    with connect() as conn:
        assert conn.execute("SELECT decided_option_id FROM recommendations WHERE id = %s", (rec,)).fetchone()[0] is None


def test_rec_t04_different_choice_with_reason_is_stored_and_listed_for_sign_off(world) -> None:
    from pg.prescribe.recommend import record_choice, signoff_group10, view

    rec = _shown(world)
    with connect() as conn:
        got = record_choice(conn, rec, world.owner_id, "send_back", "The client is sending a cleaner copy today.")
    assert got["followed"] is False and got["signoff"] is True
    with connect() as conn:
        row = conn.execute("""SELECT decided_option_id, followed, override_reason_enc, decided_by::text
                              FROM recommendations WHERE id = %s""", (rec,)).fetchone()
        items = signoff_group10(conn, world.job_id)
        shown = view(conn, rec, options=_options())
        audit = conn.execute("""SELECT count(*) FROM audit_events WHERE job_id = %s AND action = 'recommendation.decide'""",
                             (world.job_id,)).fetchone()[0]
    assert (row[0], row[1], bytes(row[2]).decode(), row[3]) == (
        "send_back", False, "The client is sending a cleaner copy today.", world.owner_id)
    assert [(i["rec_id"], i["kind"]) for i in items] == [(rec, "decided_against")]
    assert items[0]["reason"] == "The client is sending a cleaner copy today."
    assert shown["decision"]["chosen_option_key"] == "send_back"
    assert shown["decision"]["reason"] == "The client is sending a cleaner copy today."
    assert audit == 1


def test_following_the_recommendation_needs_no_reason(world) -> None:
    from pg.prescribe.recommend import record_choice, signoff_group10

    rec = _shown(world)
    with connect() as conn:
        got = record_choice(conn, rec, world.owner_id, "exclude_file", None)
        items = signoff_group10(conn, world.job_id)
    assert got["followed"] is True and got["signoff"] is False
    assert items == []


def test_choice_must_be_an_option_and_decided_once(world, reread) -> None:
    from pg.prescribe.recommend import record_choice

    qid = _question(world)
    fid = _file_id(world)
    reread[(fid, "Sales", "B12")] = "1,250.00"
    with connect() as conn:
        got = _store(conn, world, subject_type="question", subject_id=qid, options=Q_OPTIONS, recommended="A",
                     evidence=[{"kind": "file_locator", "ref": _loc(fid)}])
    assert got.status == "shown"
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            record_choice(conn, got.rec_id, world.owner_id, "D", "reason")
    assert err.value.reason == "SCHEMA"
    with connect() as conn:
        record_choice(conn, got.rec_id, world.owner_id, "A", None)
    with connect() as conn:
        with pytest.raises(TivorError) as err:
            record_choice(conn, got.rec_id, world.owner_id, "B", "changed my mind")
    assert err.value.reason == "VERSION_MOVED"


def test_blocked_recommendation_is_listed_for_sign_off_and_takes_no_choice(world) -> None:
    from pg.prescribe.recommend import record_choice, signoff_group10

    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "metric", "ref": "raw_material_spend@FY2023"}])
        items = signoff_group10(conn, world.job_id)
    assert [(i["rec_id"], i["kind"]) for i in items] == [(got.rec_id, "blocked")]
    with connect() as conn:
        with pytest.raises(TivorError):
            record_choice(conn, got.rec_id, world.owner_id, "send_back", "reason")


# --- 4. view: the plain block in the 04 §6.8 order ----------------------------------------------------------------

def test_view_shows_the_block_in_order(world, reread) -> None:
    from pg.prescribe.recommend import view

    fid = _file_id(world)
    reread[(fid, "Sales", "B12")] = "1,250.00"
    with connect() as conn:
        got = _store(conn, world, evidence=[{"kind": "metric", "ref": "revenue_invoiced@FY2023"},
                                            {"kind": "file_locator", "ref": _loc(fid)}])
        shown = view(conn, got.rec_id, options=_options())
    assert list(shown)[:7] == ["status", "options", "recommendation", "why", "proof", "what_would_change_our_mind",
                               "decision"]
    assert [o["key"] for o in shown["options"]] == ["send_back", "exclude_file", "mark_unproven"]
    assert all("recommended" not in o for o in shown["options"])            # neutral first (rule 4)
    assert shown["options"][2]["effect"] is None and shown["options"][2]["effect_none_reason"] == "not_a_number"
    assert shown["recommendation"] == {"title": "Our recommendation", "option_key": "exclude_file",
                                       "strength": "moderate"}
    assert shown["why"] == REASON
    assert [p["printed_value"] for p in shown["proof"]] == ["$1,000 (V)", "1,250.00"]
    assert all(p["source"] for p in shown["proof"])
    assert "revenue_invoiced" in shown["proof"][0]["source"] and "FY2023" in shown["proof"][0]["source"]
    assert "B12" in shown["proof"][1]["source"]
    assert shown["what_would_change_our_mind"] == {"counter_evidence": COUNTER, "would_change_if": FLIP}
    assert shown["decision"] is None
    _no_float(shown)


def test_view_needs_the_options_for_subjects_that_do_not_store_them(world) -> None:
    from pg.prescribe.recommend import view

    rec = _shown(world)
    with connect() as conn:
        with pytest.raises(TivorError):
            view(conn, rec)


# --- REC-T05 (code part): a tester finding of the four kinds blocks the recommendation (rule 5) -------------------

def test_rec_t05_tester_finding_blocks_the_recommendation(world) -> None:
    from pg.prescribe.recommend import record_tester_verdict, view

    rec = _shown(world)
    with connect() as conn:
        out = record_tester_verdict(conn, rec, tester_task=None, finding_kinds=["recommendation_not_strongest"])
        shown = view(conn, rec, options=_options())
    assert out["status"] == "blocked"
    assert shown["status"] == "blocked"
    with connect() as conn:
        row = conn.execute("SELECT status, tester_passed FROM recommendations WHERE id = %s", (rec,)).fetchone()
    assert row == ("blocked", False)


def test_tester_pass_keeps_it_shown(world) -> None:
    from pg.prescribe.recommend import record_tester_verdict

    rec = _shown(world)
    with connect() as conn:
        out = record_tester_verdict(conn, rec, tester_task=None, finding_kinds=[])
    assert out["status"] == "shown"
