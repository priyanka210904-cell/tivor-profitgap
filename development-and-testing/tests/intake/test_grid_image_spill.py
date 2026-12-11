"""The cell-grid page image (04 §5.2a, item 88) shows a long cell's text across the empty cells to its right, as a
spreadsheet does. Each cell was cut at 28 characters, so the tester saw "Period: March 29, 2021 - M…" and an SEC title
"Consolidated Balance Sheets - USD ($) $ in Thousands" lost its units (J-2026-C3A915, 2026-11-13)."""

from pg.parsers_b.images import CELL_CHARS, shown_cells

PERIOD = "Period: March 29, 2021 - March 31, 2024"
TITLE = "Consolidated Balance Sheets - USD ($) $ in Thousands"


def test_a_long_cell_runs_on_into_empty_cells():
    widths = [CELL_CHARS, 12, 12, 12]
    assert shown_cells([PERIOD, "", "", ""], widths)[0] == PERIOD
    assert shown_cells([TITLE, "", "", ""], widths)[0] == TITLE


def test_a_full_neighbour_stops_it_and_the_cut_is_marked():
    widths = [CELL_CHARS, 12]
    out = shown_cells([PERIOD, "829"], widths)
    assert out == [PERIOD[:CELL_CHARS - 1] + "…", "829"]


def test_text_longer_than_all_the_room_is_cut_and_marked():
    out = shown_cells(["x" * 200, "", ""], [CELL_CHARS, 10, 10])
    room = CELL_CHARS + 10 + 10 + 2 * 2      # each empty cell also lends its padding (16 px = 2 characters)
    assert out[0] == "x" * (room - 1) + "…" and out[1:] == ["", ""]
