"""Engine A (legacy Word `.doc`, read directly; CLAUDE.md §9.2 item 112, 02 §6.1): Apache POI HWPF, run in the
`docread` sandbox (pg.docread; the Java engine is services/docread/poi). Nothing is converted.

The inventory has the same shape as the `.docx` reader's, format `doc` (recipes for `.doc` use the Word grammar).
When POI is not installed in this build, engine A is unavailable and says so (`unavailable()`); it is never replaced
by `docexact`, which is engine B: the two must be different code reading the same bytes.
"""

from __future__ import annotations

from pg.docread import EngineUnavailable, poi_jar
from pg.docread.client import read

ENGINE = "A:poi_hwpf"


def unavailable() -> str | None:
    if poi_jar() is None and not read.remote():
        return ("engine A for old Word files (Apache POI HWPF) is not installed in this build; the docread service "
                "image builds it")
    return None


def inventory_doc(data: bytes, file_sha256: str) -> dict | None:
    try:
        return read("poi_hwpf", data, file_sha256)["inventory"]
    except EngineUnavailable:
        return None
