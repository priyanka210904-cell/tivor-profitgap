"""Entry point of the `docexact` engine inside the docread sandbox: the original bytes on stdin, JSON on stdout
(the same contract as the POI HWPF engine, services/docread/poi)."""

from __future__ import annotations

import json
import sys


def main() -> None:
    from pg.docread.docexact import ENGINE, read_doc
    data = sys.stdin.buffer.read()
    inv, stats = read_doc(data, "")
    rows = []
    for row in inv["rows"]:
        cells = []
        for cid in row["cells"]:
            if not cid:
                cells.append(["", {}])
                continue
            c = inv["cells"][cid]
            cells.append([c["printed_text"], {"path": c["locator"].get("path"), "flags": c["flags"]}])
        where = {k: v for k, v in row.items() if k in ("part", "line")}
        rows.append({**where, "cells": cells})
    out = {"engine_version": ENGINE.split(":", 1)[1], "rows": rows, "flags": inv["flags"],
           "stats": {k: stats.get(k, 0) for k in ("chars_total",)} | {
               "stories_found": stats.get("stories_found", []), "printed": stats.get("printed", 0),
               "not_printed": stats.get("not_printed", 0), "structure_marks": stats.get("structure_marks", 0)}}
    if stats.get("error"):
        out["error"] = stats["error"]
    sys.stdout.write(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
