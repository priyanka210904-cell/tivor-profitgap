"""Reader B's view of a file (04 §3 step 4; route `cells_engine_b`): the SECOND engine's cells, row by row, with row
numbers and column letters, exactly as that engine stores them. Never reader A's view, never recipe A.

    cells_b_slices(conn, job_id, file_id)   # [slice_id] or None when the second engine cannot read the format
"""

from __future__ import annotations

from pg.standins.slices import cells_view


def cells_b_slices(conn, job_id: str, file_id: str) -> list[str] | None:
    from pg.standins.inventory_b import load_inventory_b
    from services.orchestrator.queue.slices import add_slice

    try:
        inv = load_inventory_b(conn, file_id)
    except NotImplementedError:
        return None
    return [add_slice(conn, job_id=job_id, kind="file", route="cells_engine_b", file_id=file_id,
                      content="Second reading engine's view of the file.\n" + text, locator_range=locator)
            for locator, text in cells_view(inv)]
