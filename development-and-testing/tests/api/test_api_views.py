"""The screens' data: Home, Job page (5-stage bar, file labels, "What we need from you"), Questions and Sign-off
shells, the New job source list (AT-2.10: the two-versions sentence verbatim, every data type in order), and clients.
Every number in JSON is a string (02 §19.2)."""

from __future__ import annotations

from tests.api.conftest import (ONE_VERSION_ITEM, SCAN_TEXT, TWO_VERSIONS, add_file, assert_numbers_are_strings,
                                audit_rows, check_schema, new_job, sql)

STAGES = ["Files", "Checking", "Analysing", "Your review", "Delivered"]


def test_sources_catalog_has_every_type_and_the_sentence_verbatim(api, world):
    r = api.as_(world.owner).get("/api/sources")
    assert r.status_code == 200, r.text
    body = r.json()
    check_schema("sources.catalog", "response", body)
    assert body["twoVersions"] == TWO_VERSIONS
    assert [t["key"] for t in body["types"]] == ["direct", "bankfeed", "export", "document", "scan"]
    scan = body["types"][4]
    assert scan["readable"] is False and "can't read" in scan["short"].lower()
    exts = {e for t in body["types"] for e in t["extensions"]}
    for ext in (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls", ".xml", ".ofx", ".qfx", ".qbo", ".pdf", ".docx",
                ".doc", ".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff"):
        assert ext in exts, ext


def test_job_page_view(api, world):
    job = new_job(api, world)
    jid = job["id"]
    add_file(jid, world.synthetic_client, "bank_statement_2024.pdf", "pdf", source="document")
    add_file(jid, world.synthetic_client, "receipt_photo.jpg", "image", status="accepted_not_read", source="scan")
    twin = str(__import__("uuid").uuid4())
    add_file(jid, world.synthetic_client, "sales_2024.xlsx", "xlsx", twin=twin)
    add_file(jid, world.synthetic_client, "sales_2024.pdf", "pdf", twin=twin, source="document")
    r = api.as_(world.owner).get(f"/api/jobs/{jid}")
    assert r.status_code == 200, r.text
    view = r.json()
    check_schema("jobs.get", "response", view)
    assert_numbers_are_strings(view)
    assert [s["name"] for s in view["stages"]] == STAGES
    assert [s["state"] for s in view["stages"]] == ["current", "not_started", "not_started", "not_started", "not_started"]
    assert view["stage"] == 0 and view["stageName"] == "Files"
    assert view["owner"]["id"] == world.owner.id and view["reviewer"]["id"] == world.reviewer.id
    assert view["problem"] == "Sales went up but there is less money in the bank."
    assert view["filesComplete"] is False and view["canSayFilesComplete"] is True
    files = {f["name"]: f for f in view["files"]}
    assert files["bank_statement_2024.pdf"]["versions"] == "1"
    assert files["sales_2024.xlsx"]["versions"] == "2"
    assert files["receipt_photo.jpg"]["note"] == SCAN_TEXT
    assert files["receipt_photo.jpg"]["kind"] == "Photo" and files["receipt_photo.jpg"]["dataType"] == "5"
    assert files["bank_statement_2024.pdf"]["checks"][2]["value"] is None
    assert files["bank_statement_2024.pdf"]["checks"][2]["why"].startswith("Only one version sent")
    needs = view["needs"]
    one_version = [n for n in needs if n["type"] == "files" and n.get("fileName") == "bank_statement_2024.pdf"]
    assert one_version and one_version[0]["text"].startswith(ONE_VERSION_ITEM), needs
    assert not [n for n in needs if n.get("fileName", "").startswith("sales_2024")], "twinned files need nothing"
    digital = [n for n in needs if n["type"] == "digital"]
    assert digital and digital[0]["text"].startswith(SCAN_TEXT) and "receipt_photo.jpg" in digital[0]["text"]
    assert view["trust"] is None and view["trustLabel"] == "Not checked yet"
    assert view["version"]
    assert any(o == "ok" for o, *_ in audit_rows(world.owner.id, "jobs.get"))


def test_job_page_for_the_reviewer_has_no_owner_needs(api, world):
    job = new_job(api, world)
    add_file(job["id"], world.synthetic_client, "bank.pdf", "pdf", source="document")
    view = api.as_(world.reviewer).get(f"/api/jobs/{job['id']}").json()
    assert view["needs"] == [] and view["canSayFilesComplete"] is False


def test_unknown_job_is_404(api, world):
    r = api.as_(world.owner).get("/api/jobs/00000000-0000-4000-8000-00000000dead")
    assert r.status_code == 404 and r.json()["error"]["reason"] == "NOT_FOUND"
    assert api.as_(world.owner).get("/api/jobs/not-a-uuid").status_code == 404


def test_home_lists_my_jobs_with_needs_and_cursor(api, world):
    for _ in range(3):
        job = new_job(api, world)
        add_file(job["id"], world.synthetic_client, "only_one.pdf", "pdf", source="document")
    r = api.as_(world.owner).get("/api/home?filter=mine&limit=2")
    assert r.status_code == 200, r.text
    home = r.json()
    check_schema("home.get", "response", home)
    assert_numbers_are_strings(home)
    assert home["me"]["id"] == world.owner.id and home["canStartJob"] is True
    assert len(home["jobs"]["items"]) == 2 and home["jobs"]["next_cursor"]
    nxt = api.as_(world.owner).get(f"/api/home?filter=mine&limit=2&cursor={home['jobs']['next_cursor']}").json()
    first_ids = {j["id"] for j in home["jobs"]["items"]}
    assert first_ids.isdisjoint({j["id"] for j in nxt["jobs"]["items"]})
    card = home["jobs"]["items"][0]
    assert len(card["stages"]) == 5 and card["statusLine"]
    assert any(n["type"] == "files" for n in home["needs"])
    # The reviewer never sees the owner's "send files" needs; a reviewer cannot start jobs by default
    rv = api.as_(world.reviewer).get("/api/home?filter=mine").json()
    owners_jobs = {j for (j,) in sql("SELECT id::text FROM jobs WHERE owner_id = %s", (world.owner.id,))}
    assert not [n for n in rv["needs"] if n["type"] in ("files", "digital") and n["jobId"] in owners_jobs]
    assert rv["canStartJob"] is False
    assert api.as_(world.owner).get("/api/home?filter=everything").status_code == 422


def test_home_all_filter_shows_who_runs_each_job(api, world):
    new_job(api, world)
    items = api.as_(world.admin).get("/api/home?filter=all&limit=50").json()["jobs"]["items"]
    assert items and all("runBy" in j for j in items)


def test_questions_and_signoff_shells(api, world):
    job = new_job(api, world)
    r = api.as_(world.owner).get(f"/api/jobs/{job['id']}/questions")
    assert r.status_code == 200, r.text
    check_schema("questions.list", "response", r.json())
    assert r.json()["questions"] == []
    s = api.as_(world.owner).get(f"/api/jobs/{job['id']}/signoff")
    assert s.status_code == 200, s.text
    check_schema("signoff.view", "response", s.json())
    assert s.json()["canSignOff"] is False
    assert "Someone else must approve" in s.json()["blockedReason"]
    v = api.as_(world.reviewer).get(f"/api/jobs/{job['id']}/signoff").json()
    assert v["canSignOff"] is False and v["blockedReason"]          # not ready for review yet
    r = api.as_(world.analyst2).get(f"/api/jobs/{job['id']}/signoff")
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"


def test_technical_details_list_the_steps(api, world):
    job = new_job(api, world)
    from pg.db.connect import connect
    from services.orchestrator import engine
    with connect() as conn:                     # the orchestrator writes the step rows (not the API role)
        engine.start_job(conn, job["id"])
    r = api.as_(world.owner).get(f"/api/jobs/{job['id']}/technical")
    assert r.status_code == 200, r.text
    check_schema("jobs.technical", "response", r.json())
    assert_numbers_are_strings(r.json())
    assert any(s["step"] == "0" for s in r.json()["steps"])


# ---- clients -----------------------------------------------------------------------------------------------------

def test_clients_list_and_get(api, world):
    r = api.as_(world.owner).get("/api/clients?limit=50")
    assert r.status_code == 200, r.text
    check_schema("clients.list", "response", r.json())
    assert_numbers_are_strings(r.json())
    r = api.as_(world.owner).get(f"/api/clients/{world.synthetic_client}")
    assert r.status_code == 200
    check_schema("clients.get", "response", r.json())
    c = r.json()["client"]
    assert c["isSynthetic"] is True and c["yearStartsMonth"] == "1" and c["currency"] == "USD"


def test_create_client_and_the_test_flag(api, world, monkeypatch):
    body = {"name": "Sample Spice Exports (synthetic)", "country": "IN", "industry_group": "agro_exports",
            "what_they_do": "spice exports"}
    monkeypatch.setenv("PG_ENV", "local")
    r = api.as_(world.owner).post("/api/clients", body)
    assert r.status_code == 201, r.text
    check_schema("clients.create", "response", r.json())
    c = r.json()["client"]
    assert c["isSynthetic"] is True, "outside production every new client is a test client"
    assert c["currency"] == "INR" and c["yearStartsMonth"] == "4" and c["locale"]["grouping"] == "2-2-3"
    assert audit_rows(world.owner.id, "clients.create")[-1][0] == "ok"
    monkeypatch.setenv("PG_ENV", "production")
    r = api.as_(world.owner).post("/api/clients", body | {"is_synthetic": True})
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    r = api.as_(world.owner).post("/api/clients", body)
    assert r.status_code == 201 and r.json()["client"]["isSynthetic"] is False
    r = api.as_(world.admin).post("/api/clients", body | {"is_synthetic": True})
    assert r.status_code == 201 and r.json()["client"]["isSynthetic"] is True
    r = api.as_(world.reviewer).post("/api/clients", body)
    assert r.status_code == 403 and r.json()["error"]["reason"] == "REFUSED_ROLE"
    cid = c["id"]
    assert sql("SELECT industry_group, industry_note FROM clients WHERE id = %s", (cid,))[0] == ("agro_exports",
                                                                                               "spice exports")


def test_members_only_analyst_can_create_and_then_see_a_client(api, world, keep_settings):
    from tests.api.conftest import set_setting

    set_setting("client_visibility", "members_only")
    r = api.as_(world.owner).post("/api/clients", {"name": "Sample Members Co (synthetic)", "country": "US",
                                                   "industry_group": "wholesale"})
    assert r.status_code == 201, r.text
    cid = r.json()["client"]["id"]
    assert api.as_(world.owner).get(f"/api/clients/{cid}").status_code == 200
    assert api.as_(world.analyst2).get(f"/api/clients/{cid}").status_code == 404


def test_job_page_shows_an_uploaded_files_real_name(api, world):
    """An uploaded file's name is stored encrypted (part C); the Job page shows it decrypted, never the raw bytes."""
    from pg.crypto.files import store_file
    from pg.db.connect import connect
    jid = new_job(api, world)["id"]
    with connect() as conn:
        store_file(conn, jid, "bank_statement_2024.csv", b"Date,Amount\n2024-01-02,10.00\n", "web", world.owner.id)
    view = api.as_(world.owner).get(f"/api/jobs/{jid}").json()
    assert [f["name"] for f in view["files"]] == ["bank_statement_2024.csv"]
