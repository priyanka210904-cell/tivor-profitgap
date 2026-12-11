"""A tiny text-layer PDF writer for the synthetic 3-year sets (06 §3.5). No third-party library, nothing to install.

Pages are US Letter (612 x 792 points). Text uses three of the standard 14 PDF fonts (never embedded):
F1 Helvetica, F2 Helvetica-Bold, F3 Courier (fixed width, used for every amount so it can be right-aligned exactly).
The output has no creation date, no document id and uncompressed content streams, so the same calls always give the
same bytes (06 §3.5: "Re-running with the same seed gives byte-identical files").
"""

from __future__ import annotations

from pathlib import Path

FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Courier"}
COURIER_EM = 600   # every Courier glyph is 600/1000 em wide


def _esc(text: str) -> str:
    text.encode("latin-1")   # the standard fonts here use WinAnsi; refuse anything else rather than garble it
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class Page:
    def __init__(self) -> None:
        self.ops: list[str] = []

    def text(self, x: int | str, y: int | str, s: str, font: str = "F1", size: int = 9) -> None:
        if s:
            self.ops.append(f"BT /{font} {size} Tf {x} {y} Td ({_esc(s)}) Tj ET")

    def right(self, x_right: int, y: int, s: str, size: int = 9, font: str = "F3") -> None:
        """Right-aligned at `x_right` (Courier only: its width is exact)."""
        assert font == "F3"
        width_milli = len(s) * COURIER_EM * size          # thousandths of a point
        x = f"{(x_right * 1000 - width_milli) // 1000}.{(x_right * 1000 - width_milli) % 1000:03d}"
        self.text(x, y, s, font, size)

    def line(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.ops.append(f"0.5 w {x1} {y1} m {x2} {y2} l S")


class Document:
    def __init__(self, title: str) -> None:
        self.title = title
        self.pages: list[Page] = []

    def page(self) -> Page:
        p = Page()
        self.pages.append(p)
        return p

    def save(self, path: Path) -> None:
        objs: list[bytes] = []          # object n is objs[n - 1]
        font_ids = {}
        for i, (key, base) in enumerate(FONTS.items()):
            font_ids[key] = 3 + i
        first_page = 3 + len(FONTS)
        kids = []
        page_objs: list[bytes] = []
        for n, p in enumerate(self.pages):
            page_id = first_page + 2 * n
            content_id = page_id + 1
            kids.append(f"{page_id} 0 R")
            stream = ("\n".join(p.ops) + "\n").encode("latin-1")
            fonts = " ".join(f"/{k} {font_ids[k]} 0 R" for k in FONTS)
            page_objs.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << {fonts} >> >> "
                f"/Contents {content_id} 0 R >>".encode("latin-1"))
            page_objs.append(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"endstream")
        objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        objs.append(f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode("latin-1"))
        for key, base in FONTS.items():
            objs.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>".encode())
        objs.extend(page_objs)
        info_id = len(objs) + 1
        objs.append(f"<< /Title ({_esc(self.title)}) /Producer (synthetic test data) >>".encode("latin-1"))

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
        for off in offsets:
            out += f"{off:010d} 00000 n \n".encode()
        out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {info_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        path.write_bytes(bytes(out))
