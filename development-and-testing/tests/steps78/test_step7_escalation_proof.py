"""The step-7 escalation card carries the proof 04 §3.18a names, confirmed by code before a recommendation is shown.

Split votes above the threshold: the names, their money and the three votes. Tester pattern: the rule and the
records it hits. A cited figure that cannot be re-read in the original blocks the recommendation; the card keeps the
choices and the proof, and the block is logged (ESC-T02).
"""

import csv
import io
import json

import pytest

from pg import audit
from pg.core.registry import settings
from pg.labels.step7 import _escalation
from scripts import sample_steps as S
from test_step7_retries import (RULE, Scripted, _ConfirmingReader, _category_of, _ctx, _ev, _fill_missing_votes,
                                _finding, _records_of, _run, plain)  # noqa: F401  (plain is a fixture)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---- the card, from stored evidence ----

def test_a_split_vote_card_shows_each_name_its_money_and_the_three_votes():
    card = _escalation(_ev(split=["PK-0022"]), ["queue_settled"], None, _ctx())
    [item] = card["proof"]
    assert item["kind"] == "split_vote_name" and item["party_key"] == "PK-0022" and item["name_as_printed"] == "NAME 3"
    assert (item["money_in"], item["money_out"], item["money_tag"], item["record_count"]) == ("300.00", "0.00", "D", 1)
    assert item["votes"] == {"variant_1": "government_receipts", "variant_2": "government_receipts",
                             "variant_3": "customer_receipts"}
    assert item["evidence"] == [{"kind": "file_locator", "ref": {"kind": "csv", "line": 4, "field": 3, "file_id": "F1"},
                                 "record_id": "F1-R0003", "printed_value": "300.00", "confirmed": True}]
    assert card["recommendation"]["option"] == "label_by_hand" and card["recommendation_blocked"] is None


def test_a_pattern_card_shows_the_rule_and_every_line_it_hits():
    ev = _ev(wrong=["PK-0001", "PK-0003"], findings=[{"finding_id": "F1", "rule": RULE, "party_keys": ["PK-0001"]},
                                                     {"finding_id": "F2", "rule": RULE, "party_keys": ["PK-0003"]}])
    card = _escalation(ev, ["tester_found_no_wrong_label"], None, _ctx())
    [item] = card["proof"]
    assert (item["kind"], item["rule"], item["finding_ids"], item["records_hit"]) == ("tester_rule", RULE, ["F1", "F2"], 3)
    assert [e["record_id"] for e in item["evidence"]] == ["F1-R0003", "F1-R0002", "F1-R0001"]   # largest first
    assert all(e["confirmed"] for e in item["evidence"])
    assert card["recommendation"]["option"] == "send_back"


def test_an_unconfirmed_figure_blocks_the_recommendation_but_keeps_the_proof():
    """ESC-T02."""
    ctx = _ctx()
    ctx.reader = _ConfirmingReader([dict(r, printed={"amount": "999.99"}) if r["record_id"] == "F1-R0003" else r
                                    for r in ctx.recs])
    card = _escalation(_ev(split=["PK-0022"]), ["queue_settled"], None, ctx)
    assert card["recommendation"] is None
    assert card["recommendation_blocked"] == {"rule_id": "esc7_split_votes_above_threshold",
                                              "reason": "a cited figure could not be read in the original file",
                                              "unconfirmed": ["F1-R0003"]}
    assert card["proof"][0]["evidence"][0]["printed_value"] == "999.99" and not card["proof"][0]["evidence"][0]["confirmed"]
    assert card["choices"] == ["label_by_hand", "send_back"]
    assert card["no_recommendation_text"] == "We don't have a recommendation for this one."


def test_nothing_to_cite_blocks_the_recommendation():
    rule = "description contains 'NOWHERE' => own_transfer_in"
    ev = _ev(wrong=["PK-0001"], findings=[{"finding_id": "F1", "rule": rule, "party_keys": ["PK-0001"]}])
    card = _escalation(ev, ["tester_found_no_wrong_label"], None, _ctx())
    assert card["proof"][0]["records_hit"] == 0 and card["recommendation"] is None
    assert card["recommendation_blocked"]["reason"] == "there is no figure to cite"


def test_a_card_with_no_matching_rule_has_no_proof_and_no_block():
    card = _escalation(_ev(rejected=["T7-VOTE-A3-B01-V1"]), ["vote_submissions_accepted"], None, _ctx())
    assert card["proof"] == [] and card["recommendation"] is None and card["recommendation_blocked"] is None


# ---- on the sample: a real split-vote escalation ----

def _provider(plain):
    """PK-0022's split vote times out above the threshold while the tester keeps finding PK-0001 wrong."""
    def test(task, sub):
        sub["findings"] = [_finding("F1", _records_of(task, "PK-0001")[:1])]
        return sub
    return Scripted(vote=_fill_missing_votes({"PK-0001": _category_of(plain, "PK-0001")}), test=test)


def _split_vote_escalation(tmp_path, plain):
    return _run(tmp_path, _provider(plain), answers=False, timeout_elapsed=True)


def _cell(job_dir, ref):
    path = next((job_dir / "files").glob("bank_*.csv"))
    rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))
    return path, rows, rows[ref["line"] - 1][ref["field"] - 1]


def test_the_sample_card_cites_figures_read_in_the_original(tmp_path, plain):
    r7, out, _ = _split_vote_escalation(tmp_path, plain)
    card = r7["escalation"]
    assert card["situation"] == "split_votes_above_threshold" and card["recommendation"]["option"] == "label_by_hand"
    [item] = card["proof"]
    names = {n["party_key"]: n for n in _read(out / "names.json")}
    q = next(q for q in _read(out / "questions.json") if q["subject"] == "party:PK-0022")
    assert item["party_key"] == "PK-0022" and item["votes"] == q["votes"]
    assert (item["money_in"], item["money_out"]) == (names["PK-0022"]["money_in"], names["PK-0022"]["money_out"])
    for e in item["evidence"]:
        assert e["confirmed"] and e["printed_value"] == _cell(out.parent, e["ref"])[2]   # read here, independently


def test_a_changed_original_blocks_the_sample_card_and_the_block_is_logged(tmp_path, plain):
    """ESC-T02 end to end: the card keeps its choices and proof, shows no recommendation, and the block is logged."""
    r7, out, _ = _split_vote_escalation(tmp_path, plain)
    ref = r7["escalation"]["proof"][0]["evidence"][0]["ref"]
    path, rows, _ = _cell(out.parent, ref)
    rows[ref["line"] - 1][ref["field"] - 1] = "9,999.99"
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")

    job = json.loads((out.parent / "job.json").read_text(encoding="utf-8"))
    r7 = S.step7(out.parent, job, data_dir=tmp_path, provider=_provider(plain), answers=False, timeout_elapsed=True)
    card = r7["escalation"]
    assert card["recommendation"] is None and card["proof"] and card["choices"] == ["label_by_hand", "send_back"]
    assert card["recommendation_blocked"]["reason"] == "a cited figure could not be read in the original file"
    rows = [r for r in audit.read(out.parent) if r["action"] == "escalation.recommendation_blocked"]
    assert rows and rows[-1]["outcome"] == "refused" and "esc7_split_votes_above_threshold" in rows[-1]["reason"]
    assert audit.verify(out.parent) == []
    signoff = _read(out / "signoff_items.json")
    assert any(s["kind"] == "recommendation_blocked" and s["subject"] == "escalation:step7" for s in signoff)


# ---- each choice's effect, worked out by code (04 §3.18a "Effects shown per choice"; §6.8 rule 4) ----

def _options(card):
    return [(o["choice"], o["recommended"]) for o in card["options"]]


def test_options_keep_the_fixed_order_and_only_mark_the_recommended_one():
    split = _escalation(_ev(split=["PK-0022"]), ["queue_settled"], None, _ctx())
    assert _options(split) == [("label_by_hand", True), ("send_back", False)]
    ev = _ev(wrong=["PK-0001"], findings=[{"finding_id": "F1", "rule": RULE, "party_keys": ["PK-0001"]}])
    pattern = _escalation(ev, ["tester_found_no_wrong_label"], None, _ctx())
    assert _options(pattern) == [("label_by_hand", False), ("send_back", True)]   # recommended, but not moved first


def test_label_by_hand_shows_the_names_and_money_in_the_queue():
    ev = _ev(split=["PK-0022"], wrong=["PK-0001"], findings=[{"finding_id": "F1", "rule": None, "party_keys": ["PK-0001"]}])
    effect = _escalation(ev, ["queue_settled"], None, _ctx())["options"][0]["effect"]
    assert [n["party_key"] for n in effect["names"]] == ["PK-0001", "PK-0022"]
    assert [n["money_in"] for n in effect["names"]] == ["100.00", "300.00"]
    assert (effect["name_count"], effect["money_in"], effect["money_out"], effect["money_tag"]) == (2, "400.00", "0.00", "D")


@pytest.mark.parametrize("attempt,left", [(1, 2), (2, 1), (3, 0)])
def test_send_back_shows_tries_left_failing_checks_and_added_minutes(attempt, left):
    ctx = _ctx()
    ctx.attempt, ctx.max_attempts, ctx.added_minutes = attempt, 3, ("10", "20")
    effect = _escalation(_ev(split=["PK-0022"]), ["queue_settled", "tester_accepted"], None, ctx)["options"][1]["effect"]
    assert effect["tries_left"] == left and effect["failing_checks"] == ["queue_settled", "tester_accepted"]
    assert (effect["added_minutes"]["low"], effect["added_minutes"]["high"]) == ("10", "20")
    assert effect["extra_try_granted_by"] == "the job owner or an admin" and effect["listed_on_signoff"] is True


def test_a_blocked_or_unmatched_card_still_shows_every_effect_and_marks_none():
    ctx = _ctx()
    ctx.reader = _ConfirmingReader([dict(r, printed={"amount": "999.99"}) for r in ctx.recs])
    blocked = _escalation(_ev(split=["PK-0022"]), ["queue_settled"], None, ctx)
    unmatched = _escalation(_ev(rejected=["T7-VOTE-A3-B01-V1"]), ["vote_submissions_accepted"], None, _ctx())
    for card in (blocked, unmatched):
        assert _options(card) == [("label_by_hand", False), ("send_back", False)]
        assert all(o["effect"] for o in card["options"])


def test_the_sample_card_effects_come_from_the_job(tmp_path, plain):
    r7, out, attempts = _split_vote_escalation(tmp_path, plain)
    card = r7["escalation"]
    by_choice = {o["choice"]: o["effect"] for o in card["options"]}
    names = {n["party_key"]: n for n in _read(out / "names.json")}
    queue = by_choice["label_by_hand"]["names"]
    assert {n["party_key"] for n in queue} == {"PK-0001", "PK-0022"}
    assert all((n["money_in"], n["money_out"]) == (names[n["party_key"]]["money_in"], names[n["party_key"]]["money_out"])
               for n in queue)
    settings_minutes = settings()["step_minutes"]["7"]["machine"]
    assert by_choice["send_back"]["tries_left"] == 3 - r7["attempt"]          # escalated on try 2 (same failure twice)
    assert by_choice["send_back"]["failing_checks"] == r7["problems"]
    assert [by_choice["send_back"]["added_minutes"][k] for k in ("low", "high")] == settings_minutes
