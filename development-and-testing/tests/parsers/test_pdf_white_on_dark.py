"""White text on a dark band is printed; white text on the bare page is not (N4, 04 §5). Found 2026-11-05: a table's
header row, white on a dark band, was dropped as hidden text, so the reader lost the column names of a visible table."""

import pytest

from pg.parsers import pdf_a
from pg.parsers_b import pdf_b


def _pdf(content: bytes) -> bytes:
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start


BAND = b"0.1 0.2 0.3 rg 50 700 300 24 re f "
WHITE = b"1 1 1 rg BT /F1 12 Tf 60 706 Td (total_credit) Tj ET "
BLACK = b"0 0 0 rg BT /F1 12 Tf 60 660 Td (126.71) Tj ET"


def _texts(inv: dict) -> list[str]:
    return [c["printed_text"] for c in inv["cells"].values()]


READERS = [pdf_a.inventory_pdf, pdf_b.inventory_pdf]


@pytest.mark.parametrize("read", READERS)
def test_white_text_on_a_dark_band_is_read(read):
    inv = read(_pdf(BAND + WHITE + BLACK), "x")
    assert "total_credit" in _texts(inv) and not [f for f in inv["flags"] if f["code"] == "hidden_text"]


@pytest.mark.parametrize("read", READERS)
def test_white_text_on_the_bare_page_stays_hidden(read):
    inv = read(_pdf(WHITE + BLACK), "x")
    assert "total_credit" not in _texts(inv) and [f for f in inv["flags"] if f["code"] == "hidden_text"]


@pytest.mark.parametrize("read", READERS)
def test_white_text_on_a_white_box_stays_hidden(read):
    inv = read(_pdf(b"1 1 1 rg 50 700 300 24 re f " + WHITE + BLACK), "x")
    assert "total_credit" not in _texts(inv)
