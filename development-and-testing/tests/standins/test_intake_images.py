"""Format detection by content (04 P1-3) and the grid page images of non-paged formats (04 §5.2a)."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from pg.intake.fingerprint import detect_format
from pg.standins.images import ROWS_PER_IMAGE, engine_b_grid, page_images

REPO = Path(__file__).resolve().parents[3]
XLSX = REPO / "development-and-testing" / "testdata" / "synthetic" / "corpus" / "trial_balance_2023.xlsx"
CSV = b"Date,Narration,Withdrawal,Deposit,Balance\n2024-04-02,Rent,500.00,,500.00\n2024-04-05,Receipt,,900.00,1400.00\n"


def test_format_is_detected_by_content_not_by_name() -> None:
    assert detect_format(XLSX.read_bytes(), "renamed.pdf") == "xlsx"           # P1-3
    assert detect_format(CSV, "x.txt") == "csv"
    assert detect_format(b"a\tb\tc\n1\t2\t3\n", "x.csv") == "tsv"
    assert detect_format(b"%PDF-1.7\n...", "x.xlsx") == "pdf"
    assert detect_format(b"OFXHEADER:100\nDATA:OFXSGML\n", "bank.qbo") == "ofx"


def test_csv_page_image_shows_the_second_engines_cells() -> None:
    grid = engine_b_grid(CSV, "csv")
    assert grid[0][1][1] == ["2024-04-02", "Rent", "500.00", "", "500.00"]
    images = page_images(CSV, "csv")
    assert len(images) == 1 and images[0][0] == {"lines": [1, 3]}
    png = Image.open(io.BytesIO(images[0][1]))
    assert png.format == "PNG" and png.width > 500


def test_excel_page_images_one_per_60_rows_per_sheet() -> None:
    grid = engine_b_grid(XLSX.read_bytes(), "xlsx")
    images = page_images(XLSX.read_bytes(), "xlsx")
    expected = sum(-(-len(rows) // ROWS_PER_IMAGE) for _, rows in grid)
    assert 1 <= len(images) <= expected
    assert all("sheet" in loc and "range" in loc for loc, _ in images)


def test_a_title_line_in_one_cell_is_shown_whole_and_a_cell_with_a_full_neighbour_is_cut() -> None:
    """The step-1 tester must see "Currency INR" printed in a long title cell (it ran on over empty cells)."""
    from pg.parsers_b.images import shown_cells

    title = "Account No. XXXXXX4417 | Currency INR | Statement period 2023-04-01 to 2026-03-31"
    shown = shown_cells([title, "", "", ""], [10, 12, 8, 8])     # runs on over the empty cells (J-2026-C3A915 rule)
    assert "Currency INR" in shown[0] and shown[1:] == ["", "", ""]
    long = "A description much longer than its column"
    cut = shown_cells([long, "100.00"], [12, 8])[0]
    assert cut.endswith("…") and len(cut) == 12
    assert shown_cells([long, "", "100.00"], [12, 8, 8])[0] == long[:21] + "…"     # runs over one empty cell


def test_the_rupee_sign_and_a_full_company_name_reach_the_page_image() -> None:
    """The step-1 tester read an empty box for "₹" and a company name cut at 28 characters (2026-11-06)."""
    from PIL import ImageFont

    from pg.parsers_b import images

    face = images.font(14)
    if isinstance(face, ImageFont.ImageFont) or not isinstance(face, ImageFont.FreeTypeFont):
        pytest.skip("no TrueType face with the rupee sign on this machine")
    missing = bytes(face.getmask("￿"))                       # what an absent glyph draws
    assert bytes(face.getmask("₹")) != missing and bytes(face.getmask("–")) != missing
    name = "Aarav Industries Ltd. (Fictional)"
    assert images.shown_cells([name, "INR"], [images.CELL_CHARS, 3])[0] == name
    with_rupee = images.render_block(None, [(1, ["₹ crore"])])
    with_box = images.render_block(None, [(1, ["￿ crore"])])
    assert with_rupee != with_box
