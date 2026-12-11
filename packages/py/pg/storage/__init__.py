"""Object storage. Local development: plain files under FILES_DIR. Production: Cloudflare R2 behind the
same two functions (02 §5.1); keys look like `slices/<sha256>`.

Encryption per client (02 §5.2) is not built yet (PROGRESS.md D4); this module is where it goes.
"""

from __future__ import annotations

from pathlib import Path

from pg.core.env import setting


def _root() -> Path:
    root = Path(setting("FILES_DIR", "data/files"))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _path(key: str) -> Path:
    if ".." in key.split("/") or key.startswith("/"):
        raise ValueError(f"bad storage key {key!r}")
    return _root() / key


def put_bytes(key: str, data: bytes) -> None:
    path = _path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def get_bytes(key: str) -> bytes:
    return _path(key).read_bytes()
