"""clients.get returns the client's sources (G8, 2026-12-02): the response schema names them, so the route's real
answer validates (tests/api/test_api_views.py::test_clients_list_and_get) and a wrong source shape is still refused.
The shape is the route's `active_sources` (services/api/routes/clients.py) over table client_sources (02 §5.4): kind
from its CHECK list, system NOT NULL, the client's own label decrypted (or null when none was given)."""

from __future__ import annotations

import json

import jsonschema
import pytest

from pg.core.registry import ROOT

SCHEMA = json.loads((ROOT / "schemas/api/clients.get.response.json").read_text(encoding="utf-8"))
CLIENT = {"id": "c1", "code": "C-1", "name": "Synthetic Co", "country": "US", "industryGroup": "generic",
          "whatTheyDo": "x", "currency": "USD", "yearStartsMonth": "1",
          "locale": {"decimal": None, "grouping": None, "dateOrder": None}, "isSynthetic": True, "legalHold": False, "dashboardStyle": "generic"}
SOURCE = {"id": "s1", "kind": "bank", "system": "bank", "label": "Operating account"}


def _body(**over) -> dict:
    return {"client": CLIENT, "jobs": [], **over}


def test_a_response_with_its_sources_validates():
    jsonschema.validate(_body(sources=[SOURCE, {**SOURCE, "id": "s2", "kind": "accounting", "label": None}]), SCHEMA)


def test_sources_stay_optional_so_the_change_is_add_only():
    jsonschema.validate(_body(), SCHEMA)


@pytest.mark.parametrize("bad", [{**SOURCE, "kind": "crypto"}, {**SOURCE, "extra": "x"},
                                 {k: v for k, v in SOURCE.items() if k != "system"}, {**SOURCE, "system": None}])
def test_a_wrong_source_is_refused(bad):
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(_body(sources=[bad]), SCHEMA)
