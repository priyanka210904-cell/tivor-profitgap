"""The client's fact file (04 §8; 02 §5.4 client_facts; facts.add / facts.list, 02 §19; 05 §6.7.3).

What a person adds is kept append-only and encrypted, a fact already saved is refused, and the job folder's facts.json
holds the facts in the shape step 7 reads: checked with step 7's own readers (pg.labels.step7), so a related company,
a lender and another spelling reach the label rules (04 §9.2: hard rules from the fact file, then the fact file).
"""

from __future__ import annotations

import json
import uuid

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from pg.facts import FORMS, add, current, write_job_facts
from pg.labels.names import normalise
from pg.labels.registry import load_labels
from pg.labels.step7 import _fact_names
from services.api import mock
from services.api.routes.clients import FactIn


@pytest.fixture()
def client():
    """A fresh synthetic client: facts can never be deleted, so no shared client gets them."""
    with connect() as conn:
        cid = str(conn.execute(
            """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale, is_synthetic,
                                    created_by)
               VALUES (%s, 'Fact Test Co (synthetic)', 'US', 'wholesale', 'USD', 1,
                       '{"decimal":".","grouping":"3-3","date_order":"MDY"}', true, %s) RETURNING id""",
            (f"C-T{uuid.uuid4().hex[:6].upper()}", mock.ANALYST_ID)).fetchone()[0])
    return cid


def _add(cid, **form):
    with connect() as conn:
        return add(conn, cid, form, user_id=mock.ANALYST_ID, via="web")


def test_each_kind_is_kept_in_the_04_shape_newest_first(client) -> None:
    _add(client, kind="related_party", name="DEMO HOLDINGS LLC")
    _add(client, kind="lender", name="FIRST HARBOR BANK")
    _add(client, kind="alias", name="NORTHWIND GROCERS", other_name="NWIND GROCERS")
    _add(client, kind="owner_fact", text="Sales fell in 2024.")
    with connect() as conn:
        facts = current(conn, client)
    assert [(f["kind"], f["subject"], f["value"]["v"]) for f in facts] == [
        ("owner_fact", "owner_fact", "Sales fell in 2024."),
        ("alias", "NWIND GROCERS", "NORTHWIND GROCERS"),
        ("routing", "lender", "FIRST HARBOR BANK"),
        ("related_party", "related_party", "DEMO HOLDINGS LLC"),
    ]
    assert {f["status"] for f in facts} == {"active"}
    assert sorted(f["fact_id"] for f in facts) == ["F-0001", "F-0002", "F-0003", "F-0004"]


def test_the_body_is_encrypted_with_the_clients_key(client) -> None:
    _add(client, kind="related_party", name="DEMO HOLDINGS LLC")
    with connect() as conn:
        body = bytes(conn.execute("SELECT body_enc FROM client_facts WHERE client_id = %s", (client,)).fetchone()[0])
    assert b"DEMO HOLDINGS" not in body                                       # S3: no plain text in the column


def test_a_fact_already_saved_is_refused_not_doubled(client) -> None:
    _add(client, kind="lender", name="FIRST HARBOR BANK")
    with pytest.raises(TivorError) as e:
        _add(client, kind="lender", name="first harbor bank")
    assert e.value.reason == "ALREADY_SAVED"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM client_facts WHERE client_id = %s", (client,)).fetchone()[0] == 1


@pytest.mark.parametrize("form", [
    {"kind": "rate", "name": "x"},                                  # no typed form yet: refused, never guessed
    {"kind": "related_party", "name": "   "},
    {"kind": "alias", "name": "NORTHWIND GROCERS", "other_name": "northwind grocers"},
    {"kind": "goal"},
])
def test_an_incomplete_or_unknown_form_is_refused(client, form) -> None:
    with pytest.raises(TivorError) as e:
        _add(client, **form)
    assert e.value.reason == "SCHEMA"


def test_facts_json_reaches_step_7s_label_rules(client, tmp_path) -> None:
    _add(client, kind="related_party", name="DEMO HOLDINGS LLC")
    _add(client, kind="lender", name="FIRST HARBOR BANK")
    _add(client, kind="alias", name="NORTHWIND GROCERS", other_name="NWIND GROCERS")
    with connect() as conn:
        write_job_facts(conn, client, tmp_path / "facts.json")
    facts = json.loads((tmp_path / "facts.json").read_text(encoding="utf-8"))
    reg = load_labels()
    assert _fact_names(facts, "related_party", reg) == {normalise("DEMO HOLDINGS LLC", reg)}
    assert _fact_names(facts, "routing", reg, subject="lender") == {normalise("FIRST HARBOR BANK", reg)}
    aliases = {normalise(f["subject"], reg): normalise(f["value"]["v"], reg)          # as step 7 builds its alias map
               for f in facts if f["kind"] == "alias" and f["status"] == "active"}
    assert aliases == {normalise("NWIND GROCERS", reg): normalise("NORTHWIND GROCERS", reg)}


def test_a_classification_reaches_step_7_as_the_names_category(client, tmp_path) -> None:
    _add(client, kind="classification", name="JORDAN RIVERS", category="owner_drawings")
    with connect() as conn:
        write_job_facts(conn, client, tmp_path / "facts.json")
    facts = json.loads((tmp_path / "facts.json").read_text(encoding="utf-8"))
    reg = load_labels()
    classified = {normalise(f["subject"], reg): f["value"]["v"]                   # as step 7 builds its map
                  for f in facts if f["kind"] == "classification" and f["status"] == "active"}
    assert classified == {normalise("JORDAN RIVERS", reg): "owner_drawings"}


@pytest.mark.parametrize("category", ["unknown", "unsorted_assumed", "not_a_category", None])
def test_a_classification_needs_a_real_category(client, category) -> None:
    with pytest.raises(TivorError) as e:
        _add(client, kind="classification", name="JORDAN RIVERS", category=category)
    assert e.value.reason == "SCHEMA"


def test_the_form_lists_every_sortable_category_once() -> None:
    from pg.facts import categories
    keys = [c["key"] for c in categories()]
    assert set(keys) == set(load_labels().categories) - {"unknown", "unsorted_assumed"} and len(keys) == len(set(keys))


def test_the_web_form_offers_exactly_the_kinds_the_store_takes() -> None:
    assert set(FactIn.model_fields["kind"].annotation.__args__) == set(FORMS)
