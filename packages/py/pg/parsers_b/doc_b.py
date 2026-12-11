"""Engine B (legacy Word `.doc`): `docexact`, run in the docread sandbox (pg.docread). The reader itself is
pg.docread.docexact (kept there so the sandbox image needs none of the other readers' libraries)."""

from __future__ import annotations

from pg.docread.client import read
from pg.docread.docexact import ENGINE, read_doc  # noqa: F401  (in-process use: tests and the third look)


def inventory_doc(data: bytes, file_sha256: str) -> dict:
    return read("docexact", data, file_sha256)["inventory"]
