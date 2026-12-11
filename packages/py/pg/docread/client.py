"""How the worker reaches the docread sandbox (02 §6.1).

Deployed: `DOCREAD_URL` names the private `docread` service; the worker sends the original bytes and gets each engine's
inventory back (mTLS is set up by the platform's private network, never by a key in this code). Local development and
tests: the same sandbox runs on this machine (pg.docread.run).

Every run's `doc_engine_runs` row is kept in `LAST_RUNS[(sha256, engine)]` for the step that stores it.
"""

from __future__ import annotations

import json
import os
import urllib.request

from pg.docread import EngineUnavailable, run

LAST_RUNS: dict[tuple[str, str], dict] = {}


def _remote() -> str | None:
    return os.environ.get("DOCREAD_URL") or None


def read(engine: str, data: bytes, file_sha256: str | None = None) -> dict:
    url = _remote()
    if url:
        req = urllib.request.Request(f"{url.rstrip('/')}/read/{engine}", data=data, method="POST",
                                     headers={"Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=90) as resp:  # noqa: S310 - private service URL from configuration
            result = json.loads(resp.read().decode("utf-8"))
        if result.get("unavailable"):
            raise EngineUnavailable(result["unavailable"])
    else:
        result = run(engine, data, file_sha256)
    LAST_RUNS[(result["run"]["input_sha256"], engine)] = result["run"]
    return result


read.remote = _remote  # type: ignore[attr-defined]
