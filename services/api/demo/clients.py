"""The demo console's clients: the one synthetic client of services/api/mock.py (mock data)."""

from fastapi import APIRouter

from services.api import mock

router = APIRouter(prefix="/api/demo/clients", tags=["demo console (mock)"])


@router.get("")
def list_clients() -> dict:
    return {"mock": True, "items": list(mock.CLIENTS.values()), "next_cursor": None}
