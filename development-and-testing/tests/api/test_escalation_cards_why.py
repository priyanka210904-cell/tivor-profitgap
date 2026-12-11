"""The decision card says why the step stopped (04 §3.18; 05 §3.2 plain words).

Found on J-2026-844864 (2026-12-10): step 8's card said only "Step 8 stopped after its tries" with a Try again button.
Both calculations had refused the records (financial statement lines with no period start), so each try gave the same
result, and Try again was pressed 17 times. Now step 8 writes the reason in plain words, the card shows it, and a card
opened for a repeated failure says that Try again alone repeats it. The engines' own messages stay for the developer.
"""

import re
from types import SimpleNamespace

from pg.efm.step8 import REPEATS, stop_reason
from services.api.routes.escalations import card_why, escalation_cards
from services.orchestrator.steps78 import _checks

BANNED = re.compile(r"\b(model|freeze|engine|gate|task|extraction|record_id|period_start|efm)\b", re.I)
OWNER = "u-owner"
REFUSED = ["engine 1 could not compute: ValueError: financial_statements record F-R0001 has no period_start",
           "engine 2 could not compute: EngineError: record F-R0001: financial-statement period_start or period_end "
           "is empty; refusing"]


class _Conn:
    def __init__(self, rows, checks):
        self._rows, self._checks = rows, checks

    def execute(self, sql, params=None):
        return SimpleNamespace(fetchall=lambda: self._rows,
                               fetchone=lambda: (self._checks,) if self._checks is not None else None)


def test_statement_lines_with_no_start_say_so_and_what_to_add():
    why = stop_reason(REFUSED)
    assert "when it starts" in why[0] and "whole years" in why[0]
    assert REPEATS in why and any("bank statements" in w for w in why)
    assert not any(BANNED.search(w) for w in why)


def test_two_calculations_that_differ_are_a_fault_in_tivor():
    why = stop_reason([])
    assert "different results" in why[0] and "fault in Tivor" in why[0]
    assert not any(BANNED.search(w) for w in why)


def test_any_other_refusal_still_says_try_again_repeats_it():
    why = stop_reason(["engine 1 could not compute: ValueError: something else"])
    assert REPEATS in why and not any(BANNED.search(w) for w in why)


def test_the_failed_check_carries_the_plain_reason_and_a_passed_one_does_not():
    checks = _checks({"checks": {"engines_byte_equal": False, "all_blocking_xtests_pass": True},
                      "why": stop_reason(REFUSED)}, "step8/gate.json")
    failed = next(c for c in checks if c["check_id"] == "engines_byte_equal")
    passed = next(c for c in checks if c["check_id"] == "all_blocking_xtests_pass")
    assert failed["plain"] is True and "when it starts" in failed["note"]
    assert passed["note"] == "" and "plain" not in passed


def test_the_card_shows_the_plain_reason_and_says_try_again_repeats():
    checks = _checks({"checks": {"engines_byte_equal": False}, "why": stop_reason(REFUSED)}, "step8/gate.json")
    conn = _Conn([("e-1", 8, None, None, "stop_failure", ["send_back"], OWNER, "s-8")], checks)
    card = escalation_cards(conn, "j-1", SimpleNamespace(user_id=OWNER, roles=["analyst"]))[0]
    assert card["repeats"] is True
    assert len(card["why"]) == 1 and "when it starts" in card["why"][0]


def test_technical_notes_stay_off_the_card():
    conn = _Conn([], [{"check_id": "a:coverage", "pass": False, "note": "A-10 Coverage: unused 36"}])
    assert card_why(conn, "s-5") == []
    assert card_why(_Conn([], None), "s-5") == []
