"""S7-3 (2026-10-27): opening the original on Tivor's site, never through the AI (02 §13 "Raw downloads", "Proof
links"; actions files.viewLink and evidence.open; tools #26 pg_file_view_link and #103 pg_evidence_open; owner's
answers of 2026-10-27: a `view_links` table, opened at GET /api/view/{token}, the original plus the place in words).

A real database job (steps 6 and 7 through the engine on the Indian sample, as development-and-testing/tests/mcp/test_questions_web.py), so
step 7's recommendations carry proof items that point at the locked bank book. The web routes are called directly
as a signed-in person under row-level security; the tools through the MCP server.
"""

from __future__ import annotations

import hashlib
import json
from urllib.parse import unquote

import pytest

from pg.core.errors import TivorError
from pg.db.connect import connect
from services.api import mock
from services.api.deps import WebUser
from services.api.routes import questions as qroutes
from services.api.routes import view_links as routes
from tests.mcp.test_partner_submit import person  # noqa: F401  (fixture)
from tests.mcp.test_questions_tools import _call
from tests.mcp.test_questions_web import _me, waiting  # noqa: F401  (waiting is a fixture)
from tests.mcp.test_steps78_engine import _folder, job  # noqa: F401  (job is a fixture)


def _token(link: str) -> str:
    return link.rsplit("/", 1)[1]


def _proof(email, job_id):
    q = next(q for q in json.loads(qroutes.questions_list(job_id, user=_me(email)).body)["questions"]
             if q["recommendation"])
    rec = q["recommendation"]
    return rec, rec["proof"][0]


def test_a_proof_item_opens_the_locked_original_once_and_names_the_place(waiting):
    url, email, job_id = waiting
    me = _me(email)
    rec, proof = _proof(email, job_id)
    ordinal = int(proof["open"].split("/")[-2])
    out = json.loads(routes.evidence_open(rec["id"], ordinal, user=me).body)
    assert out["single_use"] is True and out["link"].endswith(_token(out["link"])) and "/api/view/" in out["link"]
    assert out["place"].startswith("line ")
    original = (_folder() / "files" / "bank_book_FY23-24_to_FY26-27Q1.csv").read_bytes()
    resp = routes.view_open(_token(out["link"]), user=me)
    assert resp.body == original                                      # the original bytes, decrypted on the fly
    assert unquote(resp.headers["x-tivor-place"]) == out["place"] and resp.headers["cache-control"] == "no-store"
    with pytest.raises(TivorError) as e:                              # single use
        routes.view_open(_token(out["link"]), user=me)
    assert e.value.reason == "SESSION_EXPIRED"
    with connect() as conn:                                           # logged with the file's hash (02 §13)
        row = conn.execute("""SELECT input_sha256 FROM audit_events WHERE action = 'files.view' AND job_id = %s
                              ORDER BY seq DESC LIMIT 1""", (job_id,)).fetchone()
    assert bytes(row[0]) == hashlib.sha256(original).digest()


def test_a_proof_item_opens_marked_at_the_one_cell_code_confirmed(waiting):
    """The highlighted proof view (02 §13 "Proof links"): the proof keeps its whole address (line AND field), so
    exactly one cell of the locked bank book is found, and it prints exactly what code confirmed for the proof."""
    url, email, job_id = waiting
    me = _me(email)
    rec, proof = _proof(email, job_id)
    out = json.loads(routes.evidence_open(rec["id"], int(proof["open"].split("/")[-2]), user=me).body)
    assert ", field " in out["place"] and out["marked_link"] == out["link"] + "?show=place"
    resp = routes.view_open(_token(out["link"]), show="place", user=me)
    assert resp.headers["x-tivor-marked"] == "yes", resp.body[:600]
    assert b"data:image/png;base64," in resp.body and resp.headers["cache-control"] == "no-store"
    with pytest.raises(TivorError) as e:                              # the same single-use token
        routes.view_open(_token(out["link"]), user=me)
    assert e.value.reason == "SESSION_EXPIRED"
    r = _call(url, email, "pg_evidence_open", {"rec_id": rec["id"], "evidence_ordinal": int(proof["open"].split("/")[-2])})
    assert not r.is_error and r.structured_content["marked_link"].endswith("?show=place")   # chat gets the same


def test_a_link_works_only_for_the_person_who_asked_and_only_for_5_minutes(waiting):
    url, email, job_id = waiting
    me = _me(email)
    rec, proof = _proof(email, job_id)
    ordinal = int(proof["open"].split("/")[-2])
    other = WebUser(user_id=mock.ADMIN_ID, email="admin@example.test", display_name="a", roles=("admin",))
    link = json.loads(routes.evidence_open(rec["id"], ordinal, user=me).body)["link"]
    with pytest.raises(TivorError) as e:
        routes.view_open(_token(link), user=other)
    assert e.value.reason == "NOT_FOUND"
    late = json.loads(routes.evidence_open(rec["id"], ordinal, user=me).body)["link"]
    with connect() as conn:
        conn.execute("""UPDATE view_links SET created_at = now() - interval '10 minutes',
                        expires_at = now() - interval '5 minutes' WHERE token_hash = %s""",
                     (hashlib.sha256(_token(late).encode()).digest(),))
    with pytest.raises(TivorError) as e:
        routes.view_open(_token(late), user=me)
    assert e.value.reason == "SESSION_EXPIRED"
    with connect() as conn:                                           # only the token's hash is stored
        stored = conn.execute("SELECT token_hash FROM view_links WHERE job_id = %s", (job_id,)).fetchall()
    assert stored and all(len(bytes(r[0])) == 32 for r in stored)


def test_a_locked_file_that_changed_is_not_served(waiting):
    url, email, job_id = waiting
    me = _me(email)
    rec, proof = _proof(email, job_id)
    link = json.loads(routes.evidence_open(rec["id"], int(proof["open"].split("/")[-2]), user=me).body)["link"]
    path = _folder() / "files" / "bank_book_FY23-24_to_FY26-27Q1.csv"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(TivorError) as e:
        routes.view_open(_token(link), user=me)
    assert e.value.reason == "VERSION_MOVED"


def test_an_uploaded_file_opens_through_the_web_and_the_chat_tool(waiting):
    from pg.crypto.files import store_file
    url, email, job_id = waiting
    me = _me(email)
    data = b"date,description,amount\n2024-04-01,Opening,100.00\n"
    with connect() as conn:
        fid = store_file(conn, job_id, "extra_bank.csv", data, "web", me.user_id)
    web = json.loads(routes.file_view_link(fid, routes.ViewLinkIn(page="2"), user=me).body)
    assert web["place"] == "page 2"
    assert routes.view_open(_token(web["link"]), user=me).body == data
    r = _call(url, email, "pg_file_view_link", {"file_id": fid})
    assert not r.is_error, r
    chat = r.structured_content
    assert chat["place"] == "the whole file" and routes.view_open(_token(chat["link"]), user=me).body == data


def test_the_chat_tool_opens_a_proof_item_and_refuses_what_does_not_exist(waiting):
    url, email, job_id = waiting
    rec, proof = _proof(email, job_id)
    r = _call(url, email, "pg_evidence_open", {"rec_id": rec["id"], "evidence_ordinal": int(proof["open"].split("/")[-2])})
    assert not r.is_error, r
    assert routes.view_open(_token(r.structured_content["link"]), user=_me(email)).body
    bad = _call(url, email, "pg_evidence_open", {"rec_id": rec["id"], "evidence_ordinal": 99})
    assert bad.is_error
