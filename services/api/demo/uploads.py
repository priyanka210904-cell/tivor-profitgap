"""Uploads: the file is really saved to FILES_DIR under its SHA-256 name; the returned record is mock.
Encryption comes later (Dev 2)."""

import hashlib
import uuid
from pathlib import Path

from fastapi import APIRouter, UploadFile

from pg.core.env import setting
from services.api import mock
from services.api.demo.jobs import _job

router = APIRouter(prefix="/api/demo/jobs", tags=["demo console (mock)"])


def files_dir() -> Path:
    path = Path(setting("FILES_DIR", "data/files"))
    path.mkdir(parents=True, exist_ok=True)
    return path


@router.post("/{job_id}/uploads", status_code=201)
async def upload_file(job_id: str, file: UploadFile) -> dict:
    _job(job_id)
    content = await file.read()
    sha256 = hashlib.sha256(content).hexdigest()
    target = files_dir() / sha256
    if not target.exists():
        target.write_bytes(content)
    name = file.filename or "unnamed"
    record = {
        "id": str(uuid.uuid4()), "job_id": job_id, "name": name,
        "format": Path(name).suffix.lstrip(".").lower() or None,
        "kind_detected": None, "trust": "not_started",
        "sha256": sha256, "size_bytes": len(content),
    }
    mock.FILES[record["id"]] = record
    return {"mock": True, **record}
