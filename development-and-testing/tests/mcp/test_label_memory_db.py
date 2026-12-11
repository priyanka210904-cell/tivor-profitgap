"""Step 4d: label memory in the database (02 §5.4 label_memory; CLAUDE.md §9.2 item 61; 06 W-16).

Per-client rows are keyed by HMAC with the client's data key; cross-client rows by HMAC under the platform label key,
which never leaves KMS (Kms.generate_mac, owner decision 2026-10-21), store no name, and apply only once two different
clients confirmed them. Each test uses its own synthetic clients and removes every row it wrote, so no other test
(and no engine job) ever reads them.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid

import pytest

from pg.crypto import get_kms
from pg.crypto.keys import client_dek
from pg.db.connect import connect
from pg.labels.memory_db import DbLabelMemory, client_hash, platform_hash
from pg.labels.names import normalise
from pg.labels.registry import load_labels
from services.api import mock
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture: an analyst and a job of theirs)
from tests.mcp.test_steps78_engine import KEY, TRUTH, _folder, _run_job, _step, job  # noqa: F401

NAME = "kaveri foods"                                       # a normalised synthetic name


def _cleanup(conn, clients: list[str], hashes: list[bytes]) -> None:
    conn.execute("DELETE FROM label_memory WHERE client_id = ANY(%s::uuid[])", (clients,))
    conn.execute("DELETE FROM label_memory WHERE client_id IS NULL AND party_key_hash = ANY(%s)", (hashes,))


@pytest.fixture()
def clients():
    """Three new synthetic clients; every label_memory row they or NAME's cross-client hash wrote is removed after."""
    made = []
    with connect() as conn:
        for _ in range(3):
            made.append(str(conn.execute(
                """INSERT INTO clients (code, name, country, industry_group, currency, fy_start_month, locale,
                                        is_synthetic, created_by)
                   VALUES (%s, 'Memory test client (synthetic)', 'US', 'wholesale', 'USD', 1, %s::jsonb, true, %s)
                   RETURNING id""", (f"C-M{uuid.uuid4().hex[:6]}", json.dumps({"decimal": ".", "grouping": "3-3",
                                                                               "date_order": "MDY"}),
                                     mock.ADMIN_ID)).fetchone()[0]))
    yield made
    with connect() as conn:
        _cleanup(conn, made, [platform_hash(NAME), platform_hash("other name")])


def test_the_platform_label_key_is_an_hmac_that_never_leaves_kms() -> None:
    kms = get_kms()
    a, b = kms.generate_mac(kms.key_id, b"x"), kms.generate_mac(kms.key_id, b"x")
    assert a == b and len(a) == 32 and a != kms.generate_mac(kms.key_id, b"y")
    assert not hasattr(kms, "mac_key") and "generate_mac" in dir(kms)
    with pytest.raises(Exception):
        kms.generate_mac("another-key", b"x")


def test_a_confirmed_label_is_two_rows_with_no_name_in_either(clients) -> None:
    a = clients[0]
    with connect() as conn:
        DbLabelMemory(conn, a).learn(NAME, "customer_receipts", source="person", job_id=None, confirmed_by=mock.ADMIN_ID)
        dek, _ = client_dek(conn, a)
        rows = conn.execute("""SELECT client_id::text, party_key_hash, pattern_enc, category, confirmations,
                                      contributing_clients::text[] FROM label_memory
                               WHERE client_id = %s OR (client_id IS NULL AND %s::uuid = ANY(contributing_clients))
                               ORDER BY client_id NULLS LAST""", (a, a)).fetchall()
        hit = DbLabelMemory(conn, a).lookup(NAME)
    own, cross = rows
    assert (own[0], bytes(own[1]), own[2], own[3], own[4]) == \
        (a, hmac.new(dek, NAME.encode(), hashlib.sha256).digest(), None, "customer_receipts", 1)
    assert (cross[0], bytes(cross[1]), cross[2], cross[3], cross[5]) == \
        (None, platform_hash(NAME), None, "customer_receipts", [a])
    assert all(NAME.encode() not in bytes(r[1]) for r in rows)
    assert (hit.category, hit.scope, hit.confirmations) == ("customer_receipts", "client", 1)


def test_a_cross_client_label_applies_only_after_two_different_clients_confirm_it(clients) -> None:
    a, b, c = clients
    with connect() as conn:
        DbLabelMemory(conn, a).learn(NAME, "customer_receipts", source="person", job_id=None, confirmed_by=None)
        DbLabelMemory(conn, a).learn(NAME, "customer_receipts", source="person", job_id=None, confirmed_by=None)
        assert DbLabelMemory(conn, c).lookup(NAME) is None              # the same client twice is still one
        DbLabelMemory(conn, b).learn(NAME, "customer_receipts", source="unanimous_vote", job_id=None, confirmed_by=None)
        hit = DbLabelMemory(conn, c).lookup(NAME)
    assert (hit.category, hit.scope, hit.confirmations) == ("customer_receipts", "cross_client", 3)


def test_a_different_confirmed_label_retires_the_old_one(clients) -> None:
    a = clients[0]
    with connect() as conn:
        mem = DbLabelMemory(conn, a)
        mem.learn(NAME, "customer_receipts", source="person", job_id=None, confirmed_by=None)
        mem.learn(NAME, "financing_in", source="person", job_id=None, confirmed_by=None)
        live = conn.execute("""SELECT category FROM label_memory WHERE client_id = %s AND retired_at IS NULL""",
                            (a,)).fetchall()
        retired = conn.execute("""SELECT category FROM label_memory WHERE client_id = %s AND retired_at IS NOT NULL""",
                               (a,)).fetchall()
        assert mem.lookup(NAME).category == "financing_in"
    assert live == [("financing_in",)] and retired == [("customer_receipts",)]


def test_memory_never_learns_from_an_untested_vote(clients) -> None:
    with connect() as conn, pytest.raises(ValueError):
        DbLabelMemory(conn, clients[0]).learn(NAME, "customer_receipts", source="vote", job_id=None, confirmed_by=None)


def test_a_deleted_client_leaves_every_cross_client_row(clients) -> None:
    a, b, _ = clients
    with connect() as conn:
        DbLabelMemory(conn, a).learn(NAME, "customer_receipts", source="person", job_id=None, confirmed_by=None)
        DbLabelMemory(conn, b).learn(NAME, "customer_receipts", source="person", job_id=None, confirmed_by=None)
        DbLabelMemory(conn, a).learn("other name", "packing", source="person", job_id=None, confirmed_by=None)
        mem = DbLabelMemory(conn, a)
        mem.forget_client(a)
        rows = dict(conn.execute("""SELECT party_key_hash, contributing_clients::text[] FROM label_memory
                                    WHERE client_id IS NULL AND party_key_hash = ANY(%s)""",
                                 ([platform_hash(NAME), platform_hash("other name")],)).fetchall())
    assert {bytes(k): v for k, v in rows.items()} == {platform_hash(NAME): [b]}   # "other name" had only a: deleted


def test_a_client_hash_is_the_same_key_as_the_vote_rows(clients) -> None:
    from pg.labels.db import party_key_hash
    with connect() as conn:
        dek, _ = client_dek(conn, clients[0])
    assert client_hash(dek, NAME) == party_key_hash(dek, NAME)


# ---------------------------------------------------------------- the engine reads it

@pytest.fixture()
def remembered(job):                                          # noqa: F811
    """Every bank-book name of the Indian sample is in the Indian demo client's memory, confirmed by a person with
    the generator's category; removed again after the test."""
    email, job_id = job
    reg = load_labels()
    norms = {normalise(name, reg): cat for name, cat in TRUTH.items()}
    with connect() as conn:
        mem = DbLabelMemory(conn, mock.CLIENT_IN_ID)
        for norm, cat in norms.items():
            mem.learn(norm, cat, source="person", job_id=None, confirmed_by=mock.ADMIN_ID)
    yield email, job_id, norms
    with connect() as conn:
        _cleanup(conn, [mock.CLIENT_IN_ID], [platform_hash(n) for n in norms])


def test_step_7_labels_remembered_names_from_memory_without_asking(mcp_url, remembered) -> None:
    """Memory labels every remembered name without asking, except a name whose wording a rule says a person must
    decide: the packing-credit lender's "PC repayment" lines (owner answer 5c, 2026-11-27). Memory never answers
    that; the person does, and then step 7 passes."""
    from tests.mcp.test_steps78_engine import _answer_label_questions
    email, job_id, norms = remembered
    _run_job(mcp_url, email, job_id, until=7)
    step7 = _folder() / "step7"
    names = {n["party_key"]: n["normalised"] for n in json.loads((step7 / "names.json").read_text(encoding="utf-8"))}
    asked = [q for q in json.loads((step7 / "questions.json").read_text(encoding="utf-8"))
             if q["subject"].startswith("party:")]
    assert [(names[q["subject"].split(":", 1)[1]], "unclear_wording" in q["why_queued"]) for q in asked] ==         [(normalise("Packing Credit A/c", load_labels()), True)]
    assert _step(job_id, 7)[0] == "waiting_person"
    assert _answer_label_questions(mcp_url, email, job_id) == 1
    _run_job(mcp_url, email, job_id, until=7)
    assert _step(job_id, 7)[0] == "passed"                    # nobody had to answer any other label question
    labels = json.loads((step7 / "labels.json").read_text(encoding="utf-8"))
    lender = asked[0]["subject"].split(":", 1)[1]
    from_memory = {pk for pk, n in names.items() if n in norms and pk != lender}
    assert len(from_memory) == len(norms) - 1
    assert all(v["label_source"] == "memory:client" for v in labels.values()
               if v["party_key"] in from_memory and v["category"] != "n/a" and v["label_source"].startswith(("vote",
                                                                                                             "memory")))
    wrong = {rid: (labels[rid]["category"], cat) for rid, cat in KEY["categories"].items() if labels[rid]["category"] != cat}
    assert wrong == {}
