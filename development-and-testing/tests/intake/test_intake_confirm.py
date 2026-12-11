"""`intake.confirm` (04 step 1, §3.18; 02 §19; 03 #25): when code and the check cannot settle a file, the job owner picks
the label from a list. Only the values the person picked pass; every other check must still pass by itself. Synthetic."""

from __future__ import annotations

import pytest

from pg.core.errors import TivorError
from pg.crypto.files import store_file
from pg.db.connect import connect
from pg.intake.compare import compare
from pg.storage import put_bytes
from services.orchestrator import engine, intake_confirm
from tests.api.conftest import api, audit_rows, new_job, sql, world  # noqa: F401  (fixtures)

LABEL = {"kind": "bank_statement", "period": {"from": "2023-04-01", "to": "2026-03-31"}, "currency": "INR", "units": "crores"}


def test_only_the_values_the_person_confirmed_pass():
    facts = {"kind": None, "period_from": "2023-04-01", "period_to": "2026-03-01", "currency": "INR", "units": "units"}
    seen = {"kind_seen": "CANNOT_DETERMINE", "period_seen": {"start_printed": "2023-04-01", "end_printed": "2026-03"},
            "currency_seen": "INR", "units_seen": "crores"}
    plain = compare(facts, seen, "YMD")
    assert {c["check_id"] for c in plain if not c["pass"]} == {"kind", "period", "units"}
    assert intake_confirm.honour(plain, {}) == plain                       # no label: nothing changes (N5, W1)
    some = {c["check_id"]: c for c in intake_confirm.honour(plain, {"kind": "bank_statement", "units": "crores"})}
    assert some["kind"]["pass"] and "a person confirmed" in some["kind"]["note"] and some["units"]["pass"]
    assert not some["period"]["pass"]                                      # never picked, so it still fails


def test_a_label_replaces_only_what_the_person_picked_and_says_so():
    facts = {"kind": None, "currency": "INR", "currency_basis": "printed", "units": "units", "units_basis": "no_scale_note"}
    out = intake_confirm.with_label(facts, {"kind": "bank_statement", "units": "crores"})
    assert out["kind"] == "bank_statement" and out["units"] == "crores" and out["units_basis"] == "person"
    assert out["currency_basis"] == "printed"


@pytest.mark.parametrize("label", [
    {},                                                                    # no kind
    {"kind": "made_up_kind"},                                              # not from the list
    {"kind": "bank_statement", "units": "dozens"},
    {"kind": "bank_statement", "currency": "XXX"},
    {"kind": "bank_statement", "period": {"from": "2026-03-31", "to": "2023-04-01"}},   # ends before it starts
    {"kind": "bank_statement", "period": {"from": "soon", "to": "later"}},
])
def test_only_choices_from_the_lists_are_accepted(label):
    with pytest.raises(TivorError):
        intake_confirm._clean(label)


def _failed_file(api, world):                                              # noqa: F811
    """A job with one file whose first try of step 1 failed."""
    job = new_job(api, world, files_complete=False)
    with connect() as conn:
        fid = store_file(conn, job["id"], "unknown.csv", b"a,b\n1,2\n", "web", world.owner.id)
        step = conn.execute("""INSERT INTO job_steps (job_id, client_id, file_id, step_no, status, attempt, max_attempts)
                               SELECT id, client_id, %s, 1, 'waiting_ai', 1, 3 FROM jobs WHERE id = %s RETURNING id::text""",
                            (fid, job["id"])).fetchone()[0]
        conn.execute("""INSERT INTO gate_results (job_step_id, attempt, passed, checks, code_version)
                        VALUES (%s, 1, false, '[{"check_id": "kind", "pass": false, "note": "code could not tell"}]'::jsonb,
                                'test')""", (step,))
    return job["id"], fid, step


def test_the_owner_labels_a_failed_file_and_it_is_recorded(api, world):    # noqa: F811
    job_id, fid, step = _failed_file(api, world)
    with connect() as conn:
        card = intake_confirm.card(conn, fid, world.owner.id)
    assert card["canConfirm"] and card["fileName"] == "unknown.csv" and card["problems"] == ["code could not tell"]
    r = api.as_(world.owner).post(f"/api/files/{fid}/intake-confirm", {"label": LABEL})
    assert r.status_code == 200, r.text
    assert sql("SELECT kind_detected, currency, scale_note, status::text FROM files WHERE id = %s", (fid,)) \
        == [("bank_statement", "INR", "crores", "fingerprinted")]
    assert sql("SELECT count(*) FROM human_decisions WHERE job_id = %s AND kind = 'confirm_intake'", (job_id,)) == [(1,)]
    assert intake_confirm.confirmed(job_id, fid)["units"] == "crores"
    assert any(o == "ok" for o, *_ in audit_rows(world.owner.id, "intake.confirm"))


def test_only_the_job_owner_can_label_a_file(api, world):                  # noqa: F811
    _, fid, _ = _failed_file(api, world)
    r = api.as_(world.analyst2).post(f"/api/files/{fid}/intake-confirm", {"label": LABEL})
    assert r.status_code in (403, 404), r.text
    assert sql("SELECT kind_detected FROM files WHERE id = %s", (fid,)) == [(None,)]


def test_a_file_cannot_be_labelled_before_its_check_has_failed(api, world):   # noqa: F811
    job_id, fid, step = _failed_file(api, world)
    sql("DELETE FROM gate_results WHERE job_step_id = %s", (step,))
    r = api.as_(world.owner).post(f"/api/files/{fid}/intake-confirm", {"label": LABEL})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_STAGE_LOCKED"


def test_step_1_offers_the_choices_of_the_spec_and_the_label_gives_one_more_try(api, world):   # noqa: F811
    job_id, fid, step = _failed_file(api, world)
    with connect() as conn:
        job, row = engine._job(conn, job_id), engine._row(conn.execute(engine._ROW + " WHERE id = %s", (step,)).fetchone())
        engine._escalate(conn, job, row, "retry_limit")
    assert sql("SELECT choices FROM escalations WHERE job_step_id = %s", (step,)) == [(["send_back", "label_by_hand", "exclude_file"],)]
    assert api.as_(world.owner).post(f"/api/files/{fid}/intake-confirm", {"label": LABEL}).status_code == 200
    assert sql("SELECT closed_at IS NOT NULL FROM escalations WHERE job_step_id = %s", (step,)) == [(True,)]
    assert sql("SELECT status::text, max_attempts FROM job_steps WHERE id = %s", (step,)) == [("retrying", 4)]


def test_a_person_paired_twin_wins_over_codes_pairing(api, world):         # noqa: F811
    from services.orchestrator.intake_step import keep_confirmed_twins
    job_id, fid, _ = _failed_file(api, world)
    with connect() as conn:
        other = store_file(conn, job_id, "second.pdf", b"%PDF-1.4 synthetic", "web", world.owner.id)
        put_bytes(f"jobs/{job_id}/files/{fid}/intake_confirmed.json", b'{"twin_of": "%s"}' % other.encode())
        out = keep_confirmed_twins(conn, job_id, {"pairs": [], "one_version": [fid, other], "unsure": []})
    assert out["pairs"] == [(fid, other)] and out["one_version"] == []


def test_a_saved_card_stops_asking_and_can_still_be_changed(api, world):   # noqa: F811
    """Found 2026-11-06: the card came back after every save until the next check ran, so saving looked like it failed."""
    from services.api.routes.jobs import _needs_label
    job_id, fid, step = _failed_file(api, world)
    with connect() as conn:
        assert _needs_label(conn, fid) is True
    assert api.as_(world.owner).post(f"/api/files/{fid}/intake-confirm", {"label": LABEL}).status_code == 200
    with connect() as conn:
        card = intake_confirm.card(conn, fid, world.owner.id)
        assert card["saved"] is True and card["suggested"]["currency"] == "INR"   # still shown, so a wrong pick can be changed
        assert _needs_label(conn, fid) is False


def test_the_card_offers_every_record_type_step_3_can_read():
    """Found 2026-11-13: a workbook of a company's statements could not be labelled, because the card offered only the
    kinds intake's own title rules know, not `financial_statements` (04 §6.3), which step 3 reads."""
    from pg.recipes.grammar import DOC_TYPE_FIELDS
    assert set(DOC_TYPE_FIELDS) <= set(intake_confirm.KIND_IDS) and "financial_statements" in intake_confirm.KIND_IDS


def test_a_value_the_check_disputed_is_not_filled_in_for_the_person(api, world):   # noqa: F811
    """Found 2026-11-13: the card filled in code's own kind, the very value the check disputed, and the person saved it
    as shown. A disputed value starts empty until the person picks it; values both sides agreed on are filled in."""
    job_id, fid, step = _failed_file(api, world)
    put_bytes(f"jobs/{job_id}/files/{fid}/intake.json",
              b'{"readable": true, "kind": "general_ledger", "currency": "INR", "units": "lakhs"}')
    with connect() as conn:
        card = intake_confirm.card(conn, fid, world.owner.id)
    assert card["suggested"]["kind"] is None and card["suggested"]["currency"] == "INR"
    assert api.as_(world.owner).post(f"/api/files/{fid}/intake-confirm", {"label": LABEL}).status_code == 200
    with connect() as conn:                       # once picked, the person's own choice is shown
        assert intake_confirm.card(conn, fid, world.owner.id)["suggested"]["kind"] == LABEL["kind"]
