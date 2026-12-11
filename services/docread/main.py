"""The `docread` service (02 §6.1): a private service that reads legacy Word `.doc` files directly with two engines,
each in a fresh sandboxed process (pg.docread). It holds no secrets, no database or storage credentials and no keys;
it gets the original bytes and returns each engine's cell inventory plus the `doc_engine_runs` facts.

    POST /read/{engine}      body: the original .doc bytes; engine = poi_hwpf | docexact
    GET  /health

Run: uvicorn services.docread.main:app (in the docread image, infra/docker/docread.Dockerfile).
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request

from pg.docread import ROLES, EngineUnavailable, run

MAX_BYTES = 50 << 20

app = FastAPI(title="docread", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/read/{engine}")
async def read(engine: str, request: Request) -> dict:
    if engine not in ROLES:
        raise HTTPException(404, "unknown engine")
    data = await request.body()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "the file is empty or over the size limit")
    try:
        return run(engine, data)
    except EngineUnavailable as e:
        return {"unavailable": str(e)}
