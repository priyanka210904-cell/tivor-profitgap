"""Reader A's view of a file for the recipe worker (04 §3 step 3; route `cells`): the primary engine's cells, row by
row, with row numbers and column letters, exactly as printed. A sample: the first rows (headers, the first records)
and the last rows (totals, closing lines), within the 20k-token slice limit.

    sample_slices(conn, job_id, file_id)   # the hook step 3 uses: [slice_id]
"""

from __future__ import annotations

from pg.standins.inventory import Inventory

HEAD_ROWS = 80
TAIL_ROWS = 25
MAX_CHARS = 60_000                         # about 15k tokens, under the 20k slice limit


def col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def cells_view(inv: Inventory) -> list[tuple[dict, str]]:
    """One text block per sheet: '<row> | A: … | B: …', the first and last rows, gap marked."""
    out = []
    rows = inv.rows()
    for sheet in inv.sheets or [None]:
        keys = [k for k in rows if k[0] == sheet]
        if not keys:
            continue
        chosen = keys if len(keys) <= HEAD_ROWS + TAIL_ROWS else keys[:HEAD_ROWS] + [None] + keys[-TAIL_ROWS:]
        lines = [f"Sheet: {sheet}" if sheet else f"File: {inv.format.upper()} (lines numbered as in the file)",
                 "Each line: row number | column: cell text exactly as printed."]
        for key in chosen:
            if key is None:
                lines.append(f"… {len(keys) - HEAD_ROWS - TAIL_ROWS} rows not shown in this sample …")
                continue
            lines.append(f"{key[1]} | " + " | ".join(f"{col_letter(c.col)}: {c.printed}" for c in rows[key]))
        text = "\n".join(lines)
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS] + "\n… sample cut at the size limit …"
        first, last = keys[0][1], keys[-1][1]
        locator = {"sheet": sheet, "range": f"A{first}:{col_letter(max(c.col for k in keys for c in rows[k]))}{last}"} \
            if sheet else {"lines": [first, last]}
        out.append((locator, text))
    return out


def sample_slices(conn, job_id: str, file_id: str) -> list[str] | None:
    from pg.standins.interpret import load_inventory
    from services.orchestrator.queue.slices import add_slice

    try:
        inv = load_inventory(conn, file_id)
    except NotImplementedError:
        return None
    return [add_slice(conn, job_id=job_id, kind="file", route="cells", file_id=file_id, content=text,
                      locator_range=locator) for locator, text in cells_view(inv)]
