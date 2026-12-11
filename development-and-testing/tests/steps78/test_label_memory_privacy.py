"""Label memory privacy as approved by the owner (CLAUDE.md §9.2 item 61; 04 §8; 02 §5.4 `label_memory`).

Approved: label memory is isolated per client; a client's memory is keyed with that client's own key (HMAC); the
cross-client memory stores no raw party names and applies only after confirmation in at least two different clients;
name-independent patterns may use the shared label registry. Synthetic names and keys only.
"""

import json

import pytest

from pg.core.registry import load_yaml
from pg.labels.memory import LabelMemory, party_hash

NAME = "acme tools"
KEY_A, KEY_B, KEY_C, PLATFORM = b"a" * 32, b"b" * 32, b"c" * 32, b"p" * 32


def _mem(tmp_path, client, key):
    return LabelMemory(tmp_path / "clients" / f"{client}.json", tmp_path / "platform.json", client, key, PLATFORM)


def test_one_clients_memory_is_never_used_for_another_client(tmp_path):
    a = _mem(tmp_path, "client-a", KEY_A)
    a.learn(NAME, "raw_material", source="person", job_id="J1", confirmed_by="u1")
    a.save()
    b = _mem(tmp_path, "client-b", KEY_B)
    assert b.lookup(NAME) is None                                    # its own file has nothing
    misrouted = LabelMemory(tmp_path / "clients" / "client-a.json", tmp_path / "platform.json", "client-b",
                            KEY_B, PLATFORM)
    assert misrouted.client_rows and misrouted.lookup(NAME) is None  # even client A's file is unreadable with B's key


def test_the_same_name_gets_a_different_key_in_each_client(tmp_path):
    a, b = _mem(tmp_path, "client-a", KEY_A), _mem(tmp_path, "client-b", KEY_B)
    for m in (a, b):
        m.learn(NAME, "raw_material", source="person", job_id="J1", confirmed_by="u1")
    ha, hb = a.client_rows[0]["party_key_hash"], b.client_rows[0]["party_key_hash"]
    assert ha == party_hash(KEY_A, NAME) and hb == party_hash(KEY_B, NAME) and ha != hb   # rows cannot be linked


def test_the_cross_client_memory_holds_no_names_and_no_client_keys(tmp_path):
    a = _mem(tmp_path, "client-a", KEY_A)
    a.learn(NAME, "raw_material", source="person", job_id="J1", confirmed_by="u1")
    a.save()
    rows = json.loads((tmp_path / "platform.json").read_text(encoding="utf-8"))
    assert [set(r) for r in rows] == [{"party_key_hash", "category", "confirmations", "contributing_clients"}]
    assert rows[0]["party_key_hash"] == party_hash(PLATFORM, NAME) != party_hash(KEY_A, NAME)
    text = (tmp_path / "platform.json").read_text(encoding="utf-8") + \
        (tmp_path / "clients" / "client-a.json").read_text(encoding="utf-8")
    assert "acme" not in text.lower()


def test_cross_client_memory_needs_two_different_clients(tmp_path):
    a = _mem(tmp_path, "client-a", KEY_A)
    for job in ("J1", "J2", "J3"):                                   # the same client confirming again does not count
        a.learn(NAME, "raw_material", source="person", job_id=job, confirmed_by="u1")
    a.save()
    c = _mem(tmp_path, "client-c", KEY_C)
    assert c.lookup(NAME) is None
    b = _mem(tmp_path, "client-b", KEY_B)
    b.learn(NAME, "raw_material", source="unanimous_vote", job_id="J4", confirmed_by=None)
    b.save()
    c = _mem(tmp_path, "client-c", KEY_C)
    hit = c.lookup(NAME)
    assert hit is not None and hit.scope == "cross_client" and hit.category == "raw_material"


def test_two_clients_that_disagree_do_not_make_a_cross_client_label(tmp_path):
    a, b = _mem(tmp_path, "client-a", KEY_A), _mem(tmp_path, "client-b", KEY_B)
    a.learn(NAME, "raw_material", source="person", job_id="J1", confirmed_by="u1")
    a.save()
    b = _mem(tmp_path, "client-b", KEY_B)
    b.learn(NAME, "packing", source="person", job_id="J2", confirmed_by="u2")
    b.save()
    assert _mem(tmp_path, "client-c", KEY_C).lookup(NAME) is None    # one client per category is not two


@pytest.mark.parametrize("source", ["vote", "vote:unanimous", "tester_rule", "question"])
def test_memory_learns_only_from_confirmed_sources(tmp_path, source):
    with pytest.raises(ValueError):
        _mem(tmp_path, "client-a", KEY_A).learn(NAME, "raw_material", source=source, job_id="J1", confirmed_by=None)


def test_the_shared_label_registry_holds_only_name_independent_patterns():
    """Shared rules are patterns or references to the client's own fact lists, never a party's name. An `ask: person`
    rule (owner answers 5c, 5b-us, 2026-11-27) adds only the word `person` and category ids to offer."""
    doc = load_yaml("labels.yaml")
    categories = set(doc["categories"])
    for rule in doc["rules"]:
        assert set(rule) <= {"id", "direction", "description_regex", "fact", "category", "ask", "options"}, rule
        assert rule.get("fact") in (None, "lender", "related_party")   # the client's own fact file, not a name
        assert rule.get("ask") in (None, "person"), rule
        assert set(rule.get("options") or ()) <= categories, rule      # category ids only, never a name
