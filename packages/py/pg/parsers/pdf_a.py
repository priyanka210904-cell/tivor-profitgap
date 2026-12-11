"""Engine A (PDF with a text layer): gets the file's bytes and reads every character with pdfminer, with its box,
size, colour, render mode and drawing order. It keeps only what is printed on paper, groups characters into lines
and cells, gives each cell an id and its address (page, line, box), and builds the inventory. Ported from the
exactpdf prototype onto pdfminer + pypdfium2 + Tesseract.

Not printed, so dropped and flagged hidden_text: invisible render modes (e.g. an OCR layer), white text, text
under an opaque box drawn after it, text smaller than 1pt, text off the page. Drawn twice at the same place (fake
bold): kept once. A raised small footnote marker next to a number is its own cell, never part of the number.
Render check (needs Tesseract; RENDER_CHECK=off skips it): each page is rendered and read by Tesseract; an amount whose printed digits differ from its text
layer is flagged text_layer_lie, and an amount visible on paper but missing from the text layer ocr_only_value.
A page with nothing printed in its text layer (a scan) is never guessed.
"""

from __future__ import annotations

import io
import re
import shutil
import statistics

import pypdfium2 as pdfium
from pdfminer import __version__ as MINER_VERSION
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LTChar, LTCurve, LTFigure, LTImage
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage

from pg.core import inventory
from pg.core.env import setting
from pg.core.flags import flag

ENGINE = f"A:pdfminer@{MINER_VERSION}"
CELL_GAP = 0.6       # x font size: a wider gap starts a new cell  float-ok: page geometry, not money
WORD_GAP = 0.25      # x font size: a wider gap is a space inside the cell  float-ok: page geometry, not money
AMOUNT = re.compile(r"\d[\d,]*\.\d\d")
NUMERIC = set("0123456789,.")
UNMAPPED = ("(cid:", "\ufffd", "\x00")  # glyphs the text layer cannot name


class _Device(PDFPageAggregator):
    """pdfminer's page aggregator, also noting each character's render mode and drawing order."""

    def render_string(self, textstate, seq, ncs, graphicstate):
        self.render_mode = textstate.render
        super().render_string(textstate, seq, ncs, graphicstate)

    def render_char(self, *args, **kwargs):
        adv = super().render_char(*args, **kwargs)
        self.cur_item._objs[-1].render_mode = self.render_mode
        return adv


def inventory_pdf(data: bytes, file_sha256: str, render_check: bool = True) -> dict:
    """render_check=False: the text layer only, for code that needs the words and layout but no value (intake's
    kind and period, the layout fingerprint). The render check costs a Tesseract pass per page (minutes on a long
    statement) and must run where values are read (steps 4-5), not every time a file is looked at."""
    ran = render_check and bool(shutil.which("tesseract")) and setting("RENDER_CHECK", "on") != "off"
    rows, flags, checks = [], [], {"pages": 0, "verified": 0, "unverified": 0, "mismatch": 0, "ran": ran}
    manager = PDFResourceManager()
    device = _Device(manager, laparams=None)
    interpreter = PDFPageInterpreter(manager, device)
    render = pdfium.PdfDocument(data)
    try:
        for page_no, page in enumerate(PDFPage.get_pages(io.BytesIO(data)), 1):
            interpreter.process_page(page)
            chars, boxes, images, size = _page_objects(device.get_result(), page)
            printed = _printed(chars, boxes, size, page_no, flags)
            checks["pages"] += 1
            if not printed:
                code = "ocr_layer_only" if chars and images else "cannot_extract_no_text_layer"
                flags.append(flag(code, f"page {page_no}: no printed text layer (a scan{' with an OCR layer' if chars else ''})"))
                continue
            page_rows = [({"page": page_no, "line": n}, cells) for n, cells in enumerate(_lines(printed), 1)]
            _wrapped_values(page_rows)
            if checks["ran"]:
                _render_check(render[page_no - 1], page_rows, page_no, flags, checks)
            rows += page_rows
    finally:
        render.close()
    _headers_footers(rows)
    inv = inventory.build(ENGINE, file_sha256, "pdf", "", rows, flags)
    inv["render_check"] = checks
    return inv


def _dark(color) -> bool:  # float-ok: page colour, not money
    """A fill white text can be read on. Grey or RGB by its mean; CMYK by what it leaves after the black ink."""
    v = list(color) if isinstance(color, (list, tuple)) else [color]
    if not v or any(not isinstance(x, (int, float)) for x in v):
        return False                                       # a pattern fill: not known to be dark, so nothing is assumed
    if len(v) == 4:
        return (1 - sum(v[:3]) / 3) * (1 - v[3]) < 0.5     # float-ok: page colour, not money
    return sum(v) / len(v) < 0.5                           # float-ok: page colour, not money


def _page_objects(layout, page):
    """Characters, filled boxes and images in drawing order, in the frame of the page as displayed (top-left).
    pdfminer has already applied the page's /Rotate, so its coordinates are the displayed page (bottom-left)."""
    bx0, by0, bx1, by1 = layout.bbox
    size_page = (bx1 - bx0, by1 - by0)

    def frame(x0, y0, x1, y1):
        return x0 - bx0, by1 - y1, x1 - bx0, by1 - y0

    chars, boxes, images, order = [], [], [], 0

    def walk(container):
        nonlocal order
        for obj in container:
            order += 1
            if isinstance(obj, LTChar):
                chars.append({"c": obj.get_text(), "box": frame(obj.x0, obj.y0, obj.x1, obj.y1), "size": obj.size,
                              "order": order, "mode": getattr(obj, "render_mode", 0), "color": obj.graphicstate.ncolor,
                              "turn": _turns(obj.matrix[0], -obj.matrix[1]), "page": size_page})
            elif isinstance(obj, LTImage):
                images.append(frame(obj.x0, obj.y0, obj.x1, obj.y1))
            elif isinstance(obj, LTCurve) and obj.fill:
                boxes.append({"box": frame(obj.x0, obj.y0, obj.x1, obj.y1), "order": order,
                              "dark": _dark(obj.non_stroking_color)})
            elif isinstance(obj, LTFigure):
                walk(obj)

    walk(layout)
    after_space = False
    for c in chars:  # a space printed in the file between two digits is kept (two numbers, not one tracked number)
        c["sp"], after_space = after_space, c["c"] == " "
    sizes = [c["size"] for c in chars if c["c"].strip()]
    return chars, boxes, images, statistics.median(sizes) if sizes else 0


def _turns(dx: float, dy: float) -> int:  # float-ok: page geometry, not money
    """Quarter turns (clockwise) that make text with this direction (y down) read left to right; 0 = normal."""
    if abs(dx) >= abs(dy):
        return 0 if dx > 0 else 2
    return 1 if dy < 0 else 3


def _printed(chars: list, boxes: list, size: float, page_no: int, flags: list) -> list:  # float-ok: page geometry, not money
    """Only characters that appear on paper, each once."""
    out, hidden, kept = [], [], {}
    for c in chars:
        if not c["c"].strip():
            out.append(c)
            continue
        cx, cy = (c["box"][0] + c["box"][2]) / 2, (c["box"][1] + c["box"][3]) / 2
        white = c["color"] is not None and all(v >= 0.99 for v in (c["color"] if isinstance(c["color"], (list, tuple)) else [c["color"]]))  # float-ok: page geometry, not money
        over = [b for b in boxes if b["box"][0] <= cx <= b["box"][2] and b["box"][1] <= cy <= b["box"][3]]
        covered = any(b["order"] > c["order"] for b in over)
        under = [b for b in over if b["order"] < c["order"]]
        if white and under and max(under, key=lambda b: b["order"])["dark"]:
            white = False                                  # white on a dark band is printed (a table's header row)
        offpage = not (0 <= cx <= c["page"][0] and 0 <= cy <= c["page"][1])
        if c["mode"] in (3, 7) or white or covered or c["size"] < 1 or offpage:
            hidden.append(c["c"])
            continue
        x, y = int(c["box"][0]), int(c["box"][1])
        near = [k for dx in (-1, 0, 1) for dy in (-1, 0, 1) for k in kept.get((c["c"], x + dx, y + dy), [])]
        if any(abs(k["box"][0] - c["box"][0]) <= 1 and abs(k["box"][1] - c["box"][1]) <= 1 for k in near):
            continue  # drawn again at the same place (fake bold, or a second text layer)
        kept.setdefault((c["c"], x, y), []).append(c)
        out.append(c)
    if hidden:
        flags.append(flag("hidden_text", f"page {page_no}: {len(hidden)} characters in the text layer are not printed "
                                         f"(invisible, white, covered, tiny or off the page): {''.join(hidden)[:60]!r}"))
    return out if any(c["c"].strip() for c in out) else []


def _lines(chars: list) -> list[list]:
    """Characters -> lines (by baseline, normal-size characters first) -> cells."""
    rows = []
    for turn in sorted({c["turn"] for c in chars}):
        group = [_turned(c, turn) for c in chars if c["turn"] == turn and c["c"].strip()]
        if not group:
            continue
        median = statistics.median(c["size"] for c in group)
        lines: list[dict] = []
        for c in sorted((c for c in group if c["size"] >= 0.8 * median), key=lambda c: (c["y1"], c["x0"])):  # float-ok: page geometry, not money
            line = next((ln for ln in lines if abs(ln["bottom"] - c["y1"]) <= max(2.0, 0.3 * c["size"])), None)  # float-ok: page geometry, not money
            if line is None:
                line = {"bottom": c["y1"], "top": c["y0"], "chars": []}
                lines.append(line)
            line["chars"].append(c)
            line["top"] = min(line["top"], c["y0"])
        for c in (c for c in group if c["size"] < 0.8 * median):  # small text: a marker on a line, or a line of its own  float-ok: page geometry, not money
            cy = (c["y0"] + c["y1"]) / 2
            line = next((ln for ln in lines if ln["top"] - 1 <= cy <= ln["bottom"] + 1), None)
            if line is None:
                line = {"bottom": c["y1"], "top": c["y0"], "chars": []}
                lines.append(line)
            c["marker"] = line["chars"] != [] and c["y1"] < line["bottom"] - 0.15 * median  # float-ok: page geometry, not money
            line["chars"].append(c)
        for line in sorted(lines, key=lambda ln: ln["bottom"]):
            rows.append(_cells(sorted(line["chars"], key=lambda c: c["x0"])))
    return rows


def _turned(c: dict, turn: int) -> dict:
    """The character's box turned so its text reads left to right (the page-frame box is kept for the locator)."""
    (x0, y0, x1, y1), (w, h) = c["box"], c["page"]
    if turn == 1:
        x0, y0, x1, y1 = h - y1, x0, h - y0, x1
    elif turn == 2:
        x0, y0, x1, y1 = w - x1, h - y1, w - x0, h - y0
    elif turn == 3:
        x0, y0, x1, y1 = y0, w - x1, y1, w - x0
    return {**c, "x0": x0, "y0": y0, "x1": x1, "y1": y1}


def _cells(chars: list) -> list[tuple[str, dict]]:
    cells, cur = [], []
    for c in chars:
        if c.get("marker") or (cur and cur[-1].get("marker")) or (cur and c["x0"] - cur[-1]["x1"] > CELL_GAP * c["size"]):
            cells.append(cur)
            cur = []
        cur.append(c)
    cells.append(cur)
    out = []
    for cell in (c for c in cells if c):
        text, glyphs = "", []
        for i, c in enumerate(cell):
            tracked = c["c"] in NUMERIC and cell[i - 1]["c"] in NUMERIC and not c["sp"]  # letter-spaced digits stay one number
            if i and not tracked and c["x0"] - cell[i - 1]["x1"] > WORD_GAP * c["size"]:
                text += " "
                glyphs.append([cell[i - 1]["box"][2], c["box"][0]])
            text += c["c"]
            glyphs += [[c["box"][0], c["box"][2]]] * len(c["c"])
        box = [min(c["box"][0] for c in cell), min(c["box"][1] for c in cell),
               max(c["box"][2] for c in cell), max(c["box"][3] for c in cell)]
        # where each character of the text sits across the page (page frame, as the bbox): a reading plan may
        # place one printed run that spans several of its columns ("1-Apr-23 By", "127.04.2024") by character
        extra = {"bbox": [f"{v:.1f}" for v in box], "glyphs": [[f"{a:.1f}", f"{b:.1f}"] for a, b in glyphs]}
        if cell[0].get("marker"):
            extra["kind"] = "marker"
        if any(u in text for u in UNMAPPED):
            extra["flags"] = ["text_layer_lie"]
        out.append((text, extra))
    return out


def _render_check(page, rows: list, page_no: int, flags: list, checks: dict) -> None:
    """Read the rendered page with Tesseract and compare every amount's printed digits with its text layer."""
    import pytesseract

    scale = 300 / 72
    image = page.render(scale=scale).to_pil()
    words = pytesseract.image_to_data(image, config="--psm 11", output_type=pytesseract.Output.DICT)
    seen = [(words["text"][i], [words["left"][i] / scale, words["top"][i] / scale,
                                (words["left"][i] + words["width"][i]) / scale, (words["top"][i] + words["height"][i]) / scale])
            for i in range(len(words["text"])) if words["text"][i].strip()]
    boxes = []
    for _, cells in rows:
        for text, extra in cells:
            box = [float(v) for v in extra["bbox"]]  # float-ok: page geometry, not money
            boxes.append(box)
            if not AMOUNT.search(text):
                continue
            inside = [t for t, b in seen if box[0] - 2 <= (b[0] + b[2]) / 2 <= box[2] + 2 and box[1] - 2 <= (b[1] + b[3]) / 2 <= box[3] + 2]
            digits, read = re.sub(r"\D", "", text), re.sub(r"\D", "", "".join(inside))
            if not read:
                checks["unverified"] += 1
            elif read == digits:
                checks["verified"] += 1
            else:
                checks["mismatch"] += 1
                extra["flags"] = sorted(set(extra.get("flags", [])) | {"text_layer_lie"})
                flags.append(flag("text_layer_lie", f"page {page_no}: the text layer says {text!r} but the page shows "
                                                    f"{''.join(inside)!r}", {"kind": "pdf", "page": page_no, "line": 0, "bbox": extra["bbox"]}))
    for t, b in seen:  # amounts on paper with nothing in the text layer at that place
        if AMOUNT.fullmatch(re.sub(r"[^\d.,]", "", t)) and not any(
                x0 - 3 <= (b[0] + b[2]) / 2 <= x1 + 3 and y0 - 3 <= (b[1] + b[3]) / 2 <= y1 + 3 for x0, y0, x1, y1 in boxes):
            flags.append(flag("ocr_only_value", f"page {page_no}: {t!r} is printed on the page but is not in the text layer"))


def _wrapped_values(rows: list) -> None:
    """An amount cut by a line wrap ("12,345,678." over "90") is two broken pieces: flag both, never join or guess."""
    for i, (_, cells) in enumerate(rows):
        for text, extra in cells:
            if re.fullmatch(r"[\d,]*\d[.,]", text.strip()):
                extra["flags"] = sorted(set(extra.get("flags", [])) | {"digit_spill_suspect"})
                x0, x1 = float(extra["bbox"][0]), float(extra["bbox"][2])  # float-ok: page geometry, not money
                for _, below in rows[i + 1:i + 3]:
                    for t, e in below:
                        if re.fullmatch(r"\d{1,2}", t.strip()) and float(e["bbox"][0]) <= x1 and float(e["bbox"][2]) >= x0:  # float-ok: page geometry, not money
                            e["flags"] = sorted(set(e.get("flags", [])) | {"digit_spill_suspect"})


def _headers_footers(rows: list) -> None:
    """A line printed at the same height at the top or bottom of (nearly) every page, with no amount in it, is a
    page header or footer, not table content."""
    def shape(cells):
        return re.sub(r"\d", "#", " ".join(t for t, _ in cells)).strip()

    pages = {w["page"] for w, _ in rows}
    if len(pages) < 2:
        return
    last = {}
    for where, _ in rows:
        last[where["page"]] = max(last.get(where["page"], 0), where["line"])
    edge = lambda w: w["line"] <= 6 or w["line"] > last[w["page"]] - 6
    key = lambda cells: (shape(cells), round(min(float(e["bbox"][1]) for _, e in cells) / 3))  # float-ok: page geometry, not money
    places: dict = {}
    for where, cells in rows:
        if edge(where):
            places.setdefault(key(cells), set()).add(where["page"])
    for where, cells in rows:
        text = " ".join(t for t, _ in cells)
        if edge(where) and len(places[key(cells)]) >= max(2, len(pages) - 1) and not re.search(r"\d\.\d\d(?!\d)", text):
            for _, extra in cells:
                extra["kind"] = "text"
                extra["flags"] = sorted(set(extra.get("flags", [])) | {"content_outside_table"})