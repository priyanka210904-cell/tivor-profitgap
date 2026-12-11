"""06 W-20 (R-008): the industry is asked once per client. A client's second job does not ask for it again.

The industry is set when the client is added (clients.create). Starting a job (jobs.create, jobs.createDraft, and
chat's pg_job_create_prepare) has no industry field at all: the job request schemas name none, the API refuses one
(extra fields are refused), and a second job for the same client starts with the industry the client already has.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path

from tests.api.conftest import new_job, sql

REPO = Path(__file__).resolve().parents[3]


def _industry(client_id: str) -> str:
    return sql("SELECT industry_group FROM clients WHERE id = %s", (client_id,))[0][0]


def test_w20_a_clients_second_job_starts_without_asking_for_the_industry(api, world):
    before = _industry(world.synthetic_client)
    assert before                                          # set once, when the client was added
    first, second = new_job(api, world), new_job(api, world)
    assert first["id"] != second["id"]
    assert _industry(world.synthetic_client) == before     # unchanged; never asked again


def test_w20_a_job_request_cannot_carry_an_industry(api, world):
    r = api.as_(world.owner).post("/api/jobs", {"client_id": world.synthetic_client, "reviewer_id": world.reviewer.id,
                                                 "problem": "Sales went up but there is less money in the bank.",
                                                 "industry_group": "textiles"})
    assert r.status_code == 422, r.text                    # refused: the job never takes an industry
    assert _industry(world.synthetic_client) != "textiles"


def test_w20_no_job_start_door_names_an_industry():
    for name in ("jobs.create.request.json", "jobs.createDraft.request.json"):
        text = json.dumps(json.loads((REPO / "schemas/api" / name).read_text(encoding="utf-8")))
        assert "industry" not in text, name
    from services.mcp.tools import jobwork
    assert not [p for p in inspect.signature(jobwork.pg_job_create_prepare).parameters if "industry" in p]
