"""Step 7 applies a person's stored answer by its name, not by its party key (pg.labels.step7.rekey_answers).

Party keys are numbered from the names in each try, so an `alias` fact (NWIND GROCERS = NORTHWIND GROCERS, job
J-2026-AFD31D) merges two names and moves every key after them. Answers were applied by key alone, so an answer for
OAKRIDGE PROPERTIES (rent) would land on the name now holding its old key. Now each answer carries the name it was
given for, and is pointed at that name's key in the current try. Keys themselves are unchanged (no fixture moves).
"""

from pg.labels.names import apply_aliases, assign_party_keys, normalise
from pg.labels.registry import load_labels
from pg.labels.step7 import rekey_answers

REG = load_labels()
PRINTED = ["BLUEBIRD MARKET", "NORTHWIND GROCERS", "NWIND GROCERS", "OAKRIDGE PROPERTIES", "PAYSTREAM PAYROLL"]
ALIAS = {normalise("NWIND GROCERS", REG): normalise("NORTHWIND GROCERS", REG)}


def _keys(aliases):
    norms = {apply_aliases(normalise(n, REG), aliases) for n in PRINTED}
    return assign_party_keys(norms)


def _answers_as_asked():
    """Answers saved before the alias, by the keys and names of that try."""
    before = _keys({})
    cats = {"OAKRIDGE PROPERTIES": "rent", "PAYSTREAM PAYROLL": "salaries", "NWIND GROCERS": "customer_receipts"}
    return [{"party_key": before[normalise(n, REG)], "party_name": n, "category": c} for n, c in cats.items()]


def test_after_an_alias_each_answer_lands_on_its_own_name() -> None:
    after = _keys(ALIAS)
    answers = _answers_as_asked()
    assert answers[0]["party_key"] != after[normalise("OAKRIDGE PROPERTIES", REG)]      # the key really moved
    rekey_answers(answers, after, ALIAS, REG)
    got = {a["party_name"]: (a["party_key"], a["category"]) for a in answers}
    assert got["OAKRIDGE PROPERTIES"] == (after[normalise("OAKRIDGE PROPERTIES", REG)], "rent")
    assert got["PAYSTREAM PAYROLL"] == (after[normalise("PAYSTREAM PAYROLL", REG)], "salaries")
    assert got["NWIND GROCERS"] == (after[normalise("NORTHWIND GROCERS", REG)], "customer_receipts")  # merged name


def test_an_answer_whose_name_is_gone_points_at_no_party() -> None:
    answers = [{"party_key": "PK-0009", "party_name": "SOMEONE ELSE LLC", "category": "rent"}]
    rekey_answers(answers, _keys({}), {}, REG)
    assert answers[0]["party_key"] == "PK-GONE:SOMEONE ELSE LLC"


def test_an_answer_saved_without_a_name_keeps_its_key() -> None:
    answers = [{"party_key": "PK-0004", "category": "rent"}]
    rekey_answers(answers, _keys(ALIAS), ALIAS, REG)
    assert answers[0]["party_key"] == "PK-0004"


def test_without_an_alias_nothing_moves() -> None:
    answers = _answers_as_asked()
    keys = [a["party_key"] for a in answers]
    rekey_answers(answers, _keys({}), {}, REG)
    assert [a["party_key"] for a in answers] == keys


def test_a_party_question_saves_the_name_behind_its_key() -> None:
    from pg.labels.db import _subject_name
    names = {"PK-0004": "OAKRIDGE PROPERTIES"}
    assert _subject_name({"subject": "party:PK-0004"}, names) == {"subject_name": "OAKRIDGE PROPERTIES"}
    assert _subject_name({"subject": "record:F1-R0001"}, names) == {}          # not a party question
    assert _subject_name({"subject": "party:PK-0099"}, names) == {}            # unknown key: nothing guessed
