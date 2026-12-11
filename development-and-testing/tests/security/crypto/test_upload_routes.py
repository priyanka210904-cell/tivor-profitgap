"""Upload routes (02 §6, §19.5, §19.6; 05 §6.8; CLAUDE.md S2, item 29): files go straight to encrypted storage
through the web drop area or the person's own 30-minute upload link; AT-2.10 types; refusals are plain."""

from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from pg import storage
from pg.crypto.files import SCAN_NOTE, read_file
from pg.db.connect import connect
from services.api import deps
from services.api.main import app
from services.api.routes import uploads
from tests.security.crypto.conftest import new_user
from tests.security.crypto.samples import MARKER, SAMPLES, SCANS

CSV = SAMPLES[".csv"]


def _as(user_id: str | None, roles=("analyst",)):
    if user_id is None:
        app.dependency_overrides.pop(deps.current_user, None)
    else:
        app.dependency_overrides[deps.current_user] = lambda: deps.WebUser(
            user_id=user_id, email="someone@tivor.local", display_name="Synthetic person", roles=tuple(roles))


@pytest.fixture()
def client(world):
    _as(world[2])
    yield TestClient(app)
    app.dependency_overrides.pop(deps.current_user, None)


def _reason(r) -> str:
    return r.json()["error"]["reason"]


def _drop(client, job_id, name, data, **form):
    return client.post(f"/api/jobs/{job_id}/uploads", files={"file": (name, data)}, data=form)


def test_drop_area_upload_is_stored_encrypted(client, world) -> None:
    _, job_id, _ = world
    r = _drop(client, job_id, "bank_apr.csv", CSV)
    assert r.status_code == 201, r.text
    f = r.json()["file"]
    assert (f["status"], f["kind"]) == ("fingerprinted", "CSV")
    with connect() as conn:
        key, via = conn.execute("SELECT r2_key, via FROM files WHERE id = %s", (f["id"],)).fetchone()
        assert read_file(conn, f["id"]) == CSV
    assert via == "web" and MARKER not in storage.get_bytes(key)
    again = _drop(client, job_id, "bank_apr (1).csv", CSV)
    assert (again.status_code, _reason(again)) == (409, "DUPLICATE_FILE")


@pytest.mark.parametrize("name", sorted(SCANS))
def test_scans_are_accepted_with_the_plain_note(client, world, name) -> None:
    r = _drop(client, world[1], name, SCANS[name])
    assert r.status_code == 201, r.text
    f = r.json()["file"]
    assert (f["status"], f["trust"], f["note"]) == ("accepted_not_read", "not_supported", SCAN_NOTE)


def test_every_accepted_extension_through_the_route(client, world) -> None:
    for ext, data in SAMPLES.items():
        r = _drop(client, world[1], f"route-sample{ext}", data)
        assert r.status_code == 201, (ext, r.text)


@pytest.mark.parametrize("name", ["virus.exe", "page.rtf", "files.7z", "book.numbers"])
def test_other_types_are_refused_with_schema(client, world, name) -> None:
    r = _drop(client, world[1], name, CSV)
    assert (r.status_code, _reason(r)) == (422, "SCHEMA")
    assert "can't take this kind of file" in r.json()["error"]["message"]


def test_signed_out_and_wrong_role_and_unknown_job(world) -> None:
    _as(None)
    c = TestClient(app)
    r = _drop(c, world[1], "a.csv", CSV)
    assert (r.status_code, _reason(r)) == (401, "SESSION_EXPIRED")
    with connect() as conn:
        reviewer = new_user(conn, "reviewer")
    _as(reviewer, ("reviewer",))
    assert _reason(_drop(c, world[1], "a.csv", CSV)) == "REFUSED_ROLE"
    _as(world[2])
    assert _drop(c, "00000000-0000-0000-0000-000000000000", "a.csv", CSV).status_code == 404
    assert _drop(c, "not-a-job", "a.csv", CSV).status_code == 404
    app.dependency_overrides.pop(deps.current_user, None)


def test_closed_job_takes_no_files(client, world) -> None:
    with connect() as conn:
        conn.execute("UPDATE jobs SET status = 'delivered' WHERE id = %s", (world[1],))
    r = _drop(client, world[1], "late.csv", CSV)
    assert (r.status_code, _reason(r)) == (403, "REFUSED_STAGE_LOCKED")


def test_upload_in_parts_then_complete(client, world) -> None:
    job_id = world[1]
    data = CSV + b"parts upload\n"
    sha = hashlib.sha256(data).hexdigest()
    r = client.post(f"/api/jobs/{job_id}/uploads", json={"name": "Harbor sales.csv", "size_bytes": str(len(data)),
                                                         "sha256": sha})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["part_size"] == "16777216" and len(body["parts"]) == 1
    put = client.put(body["parts"][0]["url"], content=data)
    assert put.status_code == 200, put.text
    with connect() as conn:                     # the part waits encrypted, never plain
        (cid,) = conn.execute("SELECT client_id::text FROM uploads WHERE id = %s", (body["upload_id"],)).fetchone()
    assert MARKER not in storage.get_bytes(f"c/{cid}/inbox/{body['upload_id']}/1")
    done = client.post(f"/api/uploads/{body['upload_id']}/complete",
                       json={"parts": [{"n": 1, "etag": put.json()["etag"]}], "sha256": sha})
    assert done.status_code == 201, done.text
    with connect() as conn:
        assert read_file(conn, done.json()["file"]["id"]) == data
    again = client.post(f"/api/uploads/{body['upload_id']}/complete",
                        json={"parts": [{"n": 1, "etag": put.json()["etag"]}], "sha256": sha})
    assert again.status_code == 409


def test_parts_that_do_not_match_the_fingerprint_are_refused(client, world) -> None:
    data = CSV + b"changed on the way\n"
    r = client.post(f"/api/jobs/{world[1]}/uploads", json={"name": "x.csv", "size_bytes": str(len(data)),
                                                           "sha256": hashlib.sha256(b"something else").hexdigest()})
    up = r.json()
    put = client.put(up["parts"][0]["url"], content=data)
    done = client.post(f"/api/uploads/{up['upload_id']}/complete",
                       json={"parts": [{"n": 1, "etag": put.json()["etag"]}],
                             "sha256": hashlib.sha256(b"something else").hexdigest()})
    assert (done.status_code, _reason(done)) == (422, "SCHEMA")


def test_unknown_fields_and_bad_types_in_create(client, world) -> None:
    r = client.post(f"/api/jobs/{world[1]}/uploads", json={"name": "a.csv", "size_bytes": "10", "sha256": "0" * 64,
                                                           "extra": 1})
    assert (r.status_code, _reason(r)) == (422, "SCHEMA")
    r = client.post(f"/api/jobs/{world[1]}/uploads", json={"name": "a.exe", "size_bytes": "10", "sha256": "0" * 64})
    assert (r.status_code, _reason(r)) == (422, "SCHEMA")


def test_someone_else_cannot_use_my_upload(client, world) -> None:
    r = client.post(f"/api/jobs/{world[1]}/uploads", json={"name": "a.csv", "size_bytes": "5", "sha256": "1" * 64})
    with connect() as conn:
        other = new_user(conn)
    _as(other)
    assert client.put(r.json()["parts"][0]["url"], content=b"12345").status_code == 404


# --- upload links (item 29) -----------------------------------------------------------------------------------

def test_upload_link_is_30_minutes_bound_to_the_person_and_needs_the_code(client, world, monkeypatch) -> None:
    job_id = world[1]
    codes = []
    monkeypatch.setattr(uploads, "_verify_code", lambda conn, uid, code: codes.append((uid, code)) or code == "123456")
    r = client.post(f"/api/jobs/{job_id}/upload-links")
    assert r.status_code == 201, r.text
    token = r.json()["link"].rsplit("/u/", 1)[1]
    with connect() as conn:
        secs = conn.execute("SELECT extract(epoch FROM expires_at - now()) FROM upload_links WHERE token_hash = %s",
                            (hashlib.sha256(token.encode()).digest(),)).fetchone()[0]
    assert 1700 <= secs <= 1800

    # before the code: no upload through the link
    r = _drop(client, job_id, "via-link.csv", CSV, link_token=token)
    assert (r.status_code, _reason(r)) == (403, "REFUSED_SCOPE")
    # wrong code
    r = client.post(f"/api/upload-links/{token}/open", json={"code": "000000"})
    assert r.status_code == 403 and "code didn't work" in r.json()["error"]["message"]
    # someone else signed in
    with connect() as conn:
        other = new_user(conn)
    _as(other)
    r = client.post(f"/api/upload-links/{token}/open", json={"code": "123456"})
    assert (r.status_code, r.json()["error"]["message"]) == (403, "This link was made for someone else.")
    _as(world[2])
    r = client.post(f"/api/upload-links/{token}/open", json={"code": "123456"})
    assert r.status_code == 200 and r.json()["job_id"] == job_id
    assert codes[-1] == (world[2], "123456")

    r = _drop(client, job_id, "via-link.csv", CSV, link_token=token)
    assert r.status_code == 201, r.text
    with connect() as conn:
        via = conn.execute("SELECT via FROM files WHERE id = %s", (r.json()["file"]["id"],)).fetchone()[0]
        used = conn.execute("SELECT used_files FROM upload_links WHERE token_hash = %s",
                            (hashlib.sha256(token.encode()).digest(),)).fetchone()[0]
        conn.execute("UPDATE upload_links SET expires_at = now() - interval '1 minute' WHERE token_hash = %s",
                     (hashlib.sha256(token.encode()).digest(),))
    assert via == "upload_link" and used == 1
    r = _drop(client, job_id, "too-late.csv", CSV + b"late", link_token=token)
    assert r.status_code == 403 and r.json()["error"]["message"].startswith("This link has expired.")


def test_code_check_refuses_when_sign_in_codes_are_not_available(client, world) -> None:
    r = client.post(f"/api/jobs/{world[1]}/upload-links")
    token = r.json()["link"].rsplit("/u/", 1)[1]
    import importlib.util
    try:
        missing = importlib.util.find_spec("pg.auth.totp") is None
    except ModuleNotFoundError:
        missing = True
    if missing:
        r = client.post(f"/api/upload-links/{token}/open", json={"code": "123456"})
        assert r.status_code == 403
