"""The playbook section editor's web routes as the console calls them (B7; `playbook.sections`, `playbook.editText`):
over HTTP, as one signed-in person with the API's own database role, on a job whose step 12 ran out of tries."""

from __future__ import annotations

import re

import pytest

from tests.analysis.conftest import storage_dir  # noqa: F401  (fixture)
from tests.api.conftest import Person, api, sql, world  # noqa: F401  (fixtures)
from tests.orchestrator.test_attack_step import step10_registry  # noqa: F401  (fixture)
from tests.orchestrator.test_write_step import _exhaust, _person, _settle, _tasks, job, pre  # noqa: F401  (fixtures)



@pytest.fixture
def api(api, job):  # noqa: F811
    """The API keeps each click's answer for a day, so those rows go before its people do."""
    yield api
    sql("DELETE FROM idempotency_keys WHERE user_id = ANY(%s::uuid[])", ([job.owner_id, *job.extra_users],), fetch=False)


GOOD = "## Rent\n\nRent came to {{m:category_out[rent]@FY2023}} last year.\n"


def _who(uid: str) -> Person:
    [(email, name, roles)] = sql("SELECT email, display_name, roles::text[] FROM users WHERE id = %s", (uid,))
    return Person(uid, email, name, tuple(roles))


def test_the_editor_reads_edits_and_is_refused_over_http(job, api):  # noqa: F811
    esc_id = _exhaust(job)
    owner, other, admin = _who(job.owner_id), _who(_person(job)), _who(_person(job, "admin"))
    base = f"/api/jobs/{job.job_id}/playbook/sections"

    closed = api.as_(owner).get(base)                                     # nothing to edit before the card's choice
    assert closed.status_code == 200, closed.text
    assert closed.json()["editing"] is False
    early = api.post(f"{base}/s6", {"markdown_with_placeholders": GOOD})
    assert (early.status_code, early.json()["error"]["reason"]) == (403, "REFUSED_STAGE_LOCKED")

    cards = api.get(f"/api/jobs/{job.job_id}/questions").json()["escalationCards"]
    assert {"id": "edit_text", "label": "Edit the text"} in cards[0]["choices"]
    chosen = api.post(f"/api/escalations/{esc_id}/decide", {"choice": "edit_text"})
    assert chosen.status_code == 200, chosen.text
    _settle(job)

    needs = api.get(f"/api/jobs/{job.job_id}").json()["needs"]             # the way in, on the job page
    assert [n["href"] for n in needs if n["type"] == "playbook_edit"] == [f"/jobs/{job.job_id}/playbook"]

    v = api.get(base).json()
    assert v["editing"] is True and v["can_edit"] is True and v["edit_by"] == owner.name
    [s6] = [s for s in v["sections"] if s["needs_edit"]]
    assert s6["section_id"] == "s6" and s6["problems"]
    codes = {f["code"]: f for f in v["figures"]}
    rent = codes["{{m:category_out[rent]@FY2023}}"]
    assert rent["text"].startswith("$650") and rent["label"].endswith("FY 2023")
    assert all(f["text"] and f["label"] for f in v["figures"])
    # every code a section already uses has its printed text (the numbers come from code, never the browser)
    for s in v["sections"]:
        assert set(re.findall(r"\{\{[^{}]*\}\}", s["markdown_with_placeholders"])) == set(s["prints"])
    assert api.as_(other).get(base).json()["can_edit"] is False
    assert api.as_(admin).get(base).json()["can_edit"] is True

    api.as_(other)
    no = api.post(f"{base}/s6", {"markdown_with_placeholders": GOOD})
    assert (no.status_code, no.json()["error"]["reason"]) == (403, "REFUSED_ROLE")
    api.as_(owner)
    before = len([t for t in _tasks(job) if t["parent"]])
    typed = api.post(f"{base}/s6", {"markdown_with_placeholders": "## Rent\n\nRent rose by 12 percent last year.\n"})
    err = typed.json()["error"]
    assert (typed.status_code, err["reason"]) == (422, "NUMERAL_SCAN")
    assert [p["excerpt"] for p in err["details"]["problems"] if p["reason"] == "NUMERAL_SCAN"]
    unknown = api.post(f"{base}/s6", {"markdown_with_placeholders": "## Rent\n\nRent came to {{m:made_up@FY2023}}.\n"})
    assert unknown.status_code == 422
    assert "{{m:made_up@FY2023}}" in [p["excerpt"] for p in unknown.json()["error"]["details"]["problems"]]
    assert len([t for t in _tasks(job) if t["parent"]]) == before          # nothing stored for a refused edit

    key = "00000000-0000-4000-8000-0000000000b7"
    ok = api.post(f"{base}/s6", {"markdown_with_placeholders": GOOD}, key=key)
    assert ok.status_code == 200, ok.text
    assert ok.json()["still_to_edit"] == []
    again = api.post(f"{base}/s6", {"markdown_with_placeholders": GOOD}, key=key)   # a repeated click is one edit
    assert again.status_code == 200 and again.json() == ok.json()
    assert len([t for t in _tasks(job) if t["parent"]]) == before + 1
    v = api.get(base).json()
    s6 = next(s for s in v["sections"] if s["section_id"] == "s6")
    assert (s6["needs_edit"], s6["edited_by_person"], s6["markdown_with_placeholders"]) == (False, True, GOOD)
    assert s6["prints"]["{{m:category_out[rent]@FY2023}}"].startswith("$650")
    _settle(job)                                                           # the separate check starts: no longer a to-do
    needs = api.get(f"/api/jobs/{job.job_id}").json()["needs"]
    assert not [n for n in needs if n["type"] == "playbook_edit"]


def test_a_person_who_cannot_see_the_client_gets_not_found(job, api):  # noqa: F811
    stranger = _who(_person(job, "builder"))                              # builders see no client's jobs
    path = f"/api/jobs/{job.job_id}/playbook/sections"
    assert api.as_(stranger).get(path).status_code == 404
    assert api.post(f"{path}/s6", {"markdown_with_placeholders": GOOD}).status_code == 404
    assert api.get("/api/jobs/not-an-id/playbook/sections").status_code == 404


def test_period_labels_are_the_ones_of_9_3():
    from pg.core import periods as P

    us, june, india = P.Calendar("US", 1), P.Calendar("US", 7), P.Calendar("IN", 4)
    assert [P.label(us, p) for p in ("FY2025", "FY2025Q3", "M2026-04", "ALL")] == \
        ["FY 2025", "Q3 FY 2025", "Apr 2026", "All years"]
    assert P.label(june, "FY2025") == "FY 2025 (ends Jun 2025)"
    assert [P.label(india, p) for p in ("FY24-25", "FY26-27Q1")] == ["FY 2024-25", "Q1 FY 2026-27"]
    with pytest.raises(ValueError):
        P.label(india, "FY2025")
