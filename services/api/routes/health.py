"""GET /healthz: is the server up, and can it reach the database? (Real, not mock.)"""

from fastapi import APIRouter

from pg.db.connect import ping

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "database": "ok" if ping() else "unreachable"}
