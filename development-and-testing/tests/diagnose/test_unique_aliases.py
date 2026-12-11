"""D155, owner decision 2026-11-21 option (a): a party's alias is unique in its job where it is made.

`pg.diagnose.placeholders.pseudonym` gave "Payee" + two letters from a hash (676 names) with no check against the
job, so two parties of one job could share an alias. Now an alias another party of the job already holds is stepped
past, deterministically and letters only (CLAUDE.md §9.2 item 77); the first choice is unchanged, so aliases already
stored keep their meaning. AI-mode rendering prints the stored alias where one is given. Synthetic keys only.
"""

from __future__ import annotations

import hashlib
import re

from pg.diagnose import placeholders as P

ALIAS = re.compile(r"^Payee [A-Z]{2,3}$")


def _old(party_key: str) -> str:
    h = int(hashlib.sha256(party_key.encode()).hexdigest(), 16)
    return "Payee " + chr(65 + h % 26) + chr(65 + (h // 26) % 26)


def _colliding() -> tuple[str, str]:
    seen: dict[str, str] = {}
    for i in range(1, 5000):
        k = f"PK-{i:04d}"
        if _old(k) in seen:
            return seen[_old(k)], k
        seen[_old(k)] = k
    raise AssertionError("no collision found")


def test_the_first_choice_is_the_alias_it_always_was():
    for i in range(1, 200):
        k = f"PK-{i:04d}"
        assert P.pseudonym(k) == _old(k)


def test_an_alias_already_held_in_the_job_is_stepped_past_letters_only_and_the_same_every_time():
    a, b = _colliding()
    first = P.pseudonym(a)
    second = P.pseudonym(b, taken={first})
    assert second != first and ALIAS.match(second)
    assert P.pseudonym(b, taken={first}) == second                       # deterministic


def test_every_party_of_a_big_job_gets_its_own_alias():
    keys = [f"PK-{i:04d}" for i in range(1, 801)]                        # more parties than two letters can name
    aliases = P.unique_aliases(keys)
    assert set(aliases) == set(keys)
    assert len(set(aliases.values())) == len(keys)
    assert all(ALIAS.match(v) and not re.search(r"\d", v) for v in aliases.values())
    assert P.unique_aliases(list(reversed(keys))) == aliases            # order of the input does not matter


def test_unique_aliases_never_reuses_an_alias_already_stored():
    a, b = _colliding()
    stored = {P.pseudonym(a)}
    out = P.unique_aliases([b], taken=stored)
    assert out[b] not in stored


def test_ai_mode_prints_the_stored_alias_when_one_is_given():
    a, b = _colliding()

    class Model:
        efm = {"currency": "USD"}
        periods: dict = {}

    aliases = {a: P.pseudonym(a), b: P.pseudonym(b, taken={P.pseudonym(a)})}
    text = f"Paid to {{{{p:{a}}}}} and {{{{p:{b}}}}}."
    out = P.render(text, Model(), mode="ai", aliases=aliases)
    assert out == f"Paid to {aliases[a]} and {aliases[b]}."
    assert aliases[a] != aliases[b]
