"""The highlighted proof view through the existing single-use link (02 §13 "Proof links"; pg.db.view_links.open_marked,
GET /api/view/{token}?show=place; pg.proof_view). The same token as the plain link: single use, 5 minutes, only for
the person who asked, refused for a client the person cannot see, every opening and every refusal in the audit log
with the file's hash. A box only where exactly one cell is there; zero or several cells mark nothing.

Needs the database (Postgres) like test_locator_reread.py.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from urllib.parse import unquote

from pg import inventories
from pg.crypto.files import store_file
from pg.db import view_links as V
from pg.db.connect import connect
from pg.parsers import inventory_a
from tests.api.conftest import audit_rows, new_job, set_setting

REPO = Path(__file__).resolve().parents[3]
CSV = b"Date,Narration,Amount\n01/04/2024,Opening,100.00\n02/04/2024,Sale to buyer,4210.50\n"
PDF = REPO / "development-and-testing" / "testdata" / "synthetic" / "corpus" / "balance_sheet_2023.pdf"


def _csv_file(api, world, *, store_inventory: bool = True) -> tuple[str, str, bytes]:
    job = new_job(api, world)["id"]
    data = CSV + f"# {uuid.uuid4().hex}\n".encode()
    with connect() as conn:
        fid = store_file(conn, job, "bank.csv", data, "web", world.owner.id)
        if store_inventory:
            inventories.save(conn, fid, inventory_a(data, "csv", hashlib.sha256(data).hexdigest()))
    return job, fid, data


def _link(world, job: str, fid: str, place: dict | None, person=None) -> dict:
    who = (person or world.owner).web_user()
    with connect() as conn:
        return V._make(conn, who, job_id=job, client_id=world.synthetic_client, file_ref=fid, place=place)


def _token(link: str) -> str:
    return link.split("/api/view/", 1)[1].split("?", 1)[0]


def _open(api, world, link: str, person=None):
    return api.as_(person or world.owner).get(link[link.index("/api/view/"):])      # the path on the api. host


def test_a_named_place_opens_marked_once_and_is_logged_with_the_files_hash(api, world):
    job, fid, data = _csv_file(api, world)
    out = _link(world, job, fid, {"kind": "csv", "line": 3, "field": 3})
    assert out["marked_link"] == out["link"] + "?show=place" and out["place"] == "line 3, field 3"
    r = _open(api, world, out["marked_link"])
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/html") and r.headers["x-tivor-marked"] == "yes"
    assert r.headers["cache-control"] == "no-store" and "default-src 'none'" in r.headers["content-security-policy"]
    assert unquote(r.headers["x-tivor-place"]) == "line 3, field 3"
    assert "data:image/png;base64," in r.text and "<script" not in r.text.lower() and "Marked" in r.text
    again = _open(api, world, out["marked_link"])                   # single use, whichever way it is opened
    assert again.status_code >= 400 and again.json()["error"]["reason"] == "SESSION_EXPIRED"
    plain = _open(api, world, out["link"])
    assert plain.status_code >= 400 and plain.json()["error"]["reason"] == "SESSION_EXPIRED"
    with connect() as conn:
        row = conn.execute("""SELECT input_sha256, reason FROM audit_events WHERE action = 'files.view' AND job_id = %s
                              AND outcome = 'ok' ORDER BY seq DESC LIMIT 1""", (job,)).fetchone()
    assert bytes(row[0]) == hashlib.sha256(data).digest() and row[1] == "line 3, field 3; marked"
    assert [o for o, *_ in audit_rows(world.owner.id, "files.view")][-2:] == ["refused", "refused"]


def test_without_a_stored_reading_the_file_is_read_again_and_still_marked(api, world):
    job, fid, _ = _csv_file(api, world, store_inventory=False)
    r = _open(api, world, _link(world, job, fid, {"kind": "csv", "line": 2, "field": 2})["marked_link"])
    assert r.status_code == 200 and r.headers["x-tivor-marked"] == "yes"


def test_a_place_with_several_cells_or_none_marks_nothing(api, world):
    job, fid, _ = _csv_file(api, world)
    several = _open(api, world, _link(world, job, fid, {"kind": "csv", "line": 3})["marked_link"])
    assert several.status_code == 200 and several.headers["x-tivor-marked"] == "no"
    assert "more than one" in several.text and "Not marked" in several.text
    none = _open(api, world, _link(world, job, fid, {"kind": "csv", "line": 3, "field": 9})["marked_link"])
    assert none.status_code == 200 and none.headers["x-tivor-marked"] == "no" and "could not find" in none.text
    with connect() as conn:
        reasons = [r[0] for r in conn.execute("""SELECT reason FROM audit_events WHERE action = 'files.view'
                                                 AND job_id = %s AND outcome = 'ok' ORDER BY seq""", (job,))]
    assert reasons[-2:] == ["line 3; not marked", "line 3, field 9; not marked"]


def test_a_link_without_a_place_has_no_marked_view(api, world):
    job, fid, _ = _csv_file(api, world)
    out = _link(world, job, fid, None)
    assert "marked_link" not in out and out["place"] == "the whole file"


def test_a_pdf_page_link_shows_the_page_and_a_pdf_cell_is_marked(api, world):
    job = new_job(api, world)["id"]
    data = PDF.read_bytes()
    with connect() as conn:
        fid = store_file(conn, job, f"balance_{uuid.uuid4().hex[:6]}.pdf", data, "web", world.owner.id)
        inv = inventory_a(data, "pdf", hashlib.sha256(data).hexdigest(), render_check=False)
        inventories.save(conn, fid, inv)
        page_link = V.for_file(conn, world.owner.web_user(), fid, "1")
    r = _open(api, world, page_link["marked_link"])
    assert r.status_code == 200 and r.headers["x-tivor-marked"] == "no" and "No single place" in r.text
    cell = next(c for c in inv["cells"].values() if c["kind"] == "money")
    loc = cell["locator"]
    out = _link(world, job, fid, {"kind": "pdf", "page": loc["page"], "line": loc["line"], "field": loc["field"]})
    r = _open(api, world, out["marked_link"])
    assert r.status_code == 200 and r.headers["x-tivor-marked"] == "yes", r.text[:400]


def test_someone_elses_link_and_an_expired_link_are_refused_and_logged(api, world):
    job, fid, _ = _csv_file(api, world)
    mine = _link(world, job, fid, {"kind": "csv", "line": 3, "field": 3})
    r = _open(api, world, mine["marked_link"], person=world.analyst2)
    assert r.status_code >= 400 and r.json()["error"]["reason"] == "NOT_FOUND"
    assert audit_rows(world.analyst2.id, "files.view")[-1][0] == "refused"
    late = _link(world, job, fid, {"kind": "csv", "line": 3, "field": 3})
    with connect() as conn:
        conn.execute("""UPDATE view_links SET created_at = now() - interval '10 minutes',
                        expires_at = now() - interval '5 minutes' WHERE token_hash = %s""",
                     (hashlib.sha256(_token(late["link"]).encode()).digest(),))
    r = _open(api, world, late["marked_link"])
    assert r.status_code >= 400 and r.json()["error"]["reason"] == "SESSION_EXPIRED"
    assert _open(api, world, mine["marked_link"]).status_code == 200      # the refusals did not use the owner's link


def test_a_client_the_person_can_no_longer_see_is_refused_and_logged(api, world, keep_settings):
    job, fid, _ = _csv_file(api, world)
    out = _link(world, job, fid, {"kind": "csv", "line": 3, "field": 3})
    set_setting("client_visibility", "members_only")                    # the owner is not a member of this client
    r = _open(api, world, out["marked_link"])
    assert r.status_code >= 400 and r.json()["error"]["reason"] == "NOT_FOUND"
    assert audit_rows(world.owner.id, "files.view")[-1][0] == "refused"
    with connect() as conn:                                              # the link was not used up by the refusal
        used = conn.execute("SELECT used_at FROM view_links WHERE token_hash = %s",
                            (hashlib.sha256(_token(out["link"]).encode()).digest(),)).fetchone()[0]
    assert used is None
