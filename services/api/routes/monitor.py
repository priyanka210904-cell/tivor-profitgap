"""Admin lane view (08 Phase 3 "Lane monitor"; 07 §6.2 admin home, §6.3 M4/M5; runbook RB-04).

    monitor.lanes   GET /api/monitor/lanes   AI sessions online per AI, queued AI work and the oldest wait per job,
                                             jobs waiting for an AI helper and for how long. Admins only.

Read only: alerts are sent by the orchestrator's monitor pass, never by this view. Every number is a string.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from services.api.deps import WebUser, current_user, require_roles
from services.api.idempotency import Ctx, Done, run_action
from services.orchestrator import monitor

router = APIRouter(tags=["monitor"])


@router.get("/api/monitor/lanes")
def monitor_lanes(user: WebUser = Depends(current_user)):
    def work(conn, ctx: Ctx) -> Done:
        require_roles(user, "admin")
        return Done(monitor.snapshot(conn))

    return run_action(user, "monitor.lanes", work)
