"""P0-1 of the 2026-10-28 audit: the developer routes (/api/pipeline, /api/demo) need no sign-in, so they exist only
when PG_ENV is local or test. Staging and production must never serve them."""

from __future__ import annotations

import pytest


def _paths(app) -> set[str]:
    out: set[str] = set()

    def walk(items, prefix=""):
        for r in items:
            if hasattr(r, "original_router"):            # newer FastAPI wraps included routers
                walk(r.original_router.routes, prefix + (r.original_router.prefix or ""))
                continue
            out.add(prefix + getattr(r, "path", ""))

    walk(app.routes)
    return out


def _developer(paths: set[str]) -> set[str]:
    return {p for p in paths if p.startswith(("/api/pipeline", "/api/demo"))}


@pytest.mark.parametrize("env", [None, "local", "test"])
def test_developer_routes_are_served_locally(monkeypatch, env):
    from services.api.main import create_app
    if env is None:
        monkeypatch.delenv("PG_ENV", raising=False)
    else:
        monkeypatch.setenv("PG_ENV", env)
    paths = _paths(create_app())
    assert any(p.startswith("/api/pipeline") for p in paths)
    assert any(p.startswith("/api/demo") for p in paths)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_developer_routes_never_exist_outside_local(monkeypatch, env):
    from services.api.main import create_app
    monkeypatch.setenv("PG_ENV", env)
    paths = _paths(create_app())
    assert _developer(paths) == set()
    assert "/api/jobs" in paths and "/healthz" in paths      # the product API is still there
