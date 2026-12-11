"""Engine A (Word .docx): gets the file's bytes and reads what Word prints straight from the XML (docxexact, rebuilt
from 04 §5.6). Every table row and every paragraph becomes an inventory row; a tab or a table cell starts a new cell.

What is printed and what is not:
- deleted and moved-away text (tracked changes), hidden text, field codes and comments are not printed;
- inserted and moved-to text, field results, list numbers, text boxes (first copy only) and headers/footers are;
- a superscript glued to a number ("1,234.00²") is its own cell, never part of the number;
- a cell whose lines hold several dates or amounts is several printed rows: the row is split, one row per line
  (row_line_mismatch on a cell that has only one line, since it cannot be told which row it belongs to);
  other wrapped text in a cell is joined with a space.
Every character of the file is counted as printed or not printed with a reason (char_accounting_failed otherwise).
"""

from __future__ import annotations

import io
import re
import zipfile

from lxml import etree

from pg.reread import inventory
from pg.reread.flags import flag
from pg.reread.inventory import kind_of

ENGINE = "A:docxexact@1.0"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
TEXT_BOX = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}txbxContent"
NOT_PRINTED = {W + "del": "tracked_change", W + "moveFrom": "tracked_change", MC + "Fallback": "text_box_duplicate"}
PRINTED_REVISION = {W + "ins", W + "moveTo"}
SPILL = re.compile(r"^\d{1,3}(,\d{1,3})*,?$")
AMOUNT = re.compile(r"\d[\d,]*\.\d\d\b")


def inventory_docx(data: bytes, file_sha256: str) -> dict:
    z = zipfile.ZipFile(io.BytesIO(data))
    reader = _Reader(z)
    parts = ["word/document.xml"] + sorted(n for n in z.namelist() if re.fullmatch(r"word/(header|footer)\d*\.xml", n)) \
        + [n for n in ("word/footnotes.xml", "word/endnotes.xml") if n in z.namelist()]
    for part in parts:
        reader.read_part(part)
    return inventory.build(ENGINE, file_sha256, "docx", "", reader.rows, reader.flags)


class _Reader:
    def __init__(self, z: zipfile.ZipFile):
        self.z, self.rows, self.flags, self.line = z, [], [], 0
        self.numbering = _numbering(z)
        self.tables_seen = False
        self.counters: dict = {}

    def read_part(self, name: str) -> None:
        self.part = name.split("/")[-1].removesuffix(".xml").replace("document", "body")
        root = etree.fromstring(self.z.read(name))
        self.printed_chars = self.skipped_chars = 0
        self.boxes = 0
        body = root.find(W + "body") if self.part == "body" else root
        self.block(body, "")
        total = sum(len(t.text or "") for t in root.iter(W + "t", W + "delText", W + "instrText"))
        if total != self.printed_chars + self.skipped_chars:
            self.flags.append(flag("char_accounting_failed", f"{self.part}: {total} characters in the file, "
                                   f"{self.printed_chars + self.skipped_chars} accounted for"))

    # ---- blocks: paragraphs and tables, in reading order ----
    def block(self, el, path: str) -> None:
        p = t = 0
        for child in el:
            if child.tag == W + "p":
                self.paragraph(child, f"{path}p{p}")
                p += 1
            elif child.tag == W + "tbl":
                self.table(child, f"{path}tbl{t}")
                t += 1
            elif child.tag == W + "sdt":
                self.block(child.find(W + "sdtContent"), path)
            elif child.tag in (W + "customXml", W + "footnote", W + "endnote"):
                self.block(child, path)
            elif child.tag in NOT_PRINTED:
                self.skip(child, NOT_PRINTED[child.tag])

    def paragraph(self, p, path: str) -> None:
        segments, boxes, _ = self.runs(p)
        label = self.list_label(p)
        if label:
            segments = [(label, [])] + [("\t", [])] + segments
        cells = _split(segments)
        outside = self.part == "body" and self.tables_seen and not path.startswith("txbx")
        if any(text.strip() for text, _ in cells):  # money in a paragraph after a table: a number outside the table
            self.add_row([(text, {"path": path, "flags": sorted(set(fl) | self.part_flags() | (
                {"number_outside_table"} if outside and AMOUNT.search(text) else set()))}) for text, fl in cells])
        for box in boxes:
            self.block(box, f"txbx{self.boxes}/")
            self.boxes += 1

    def table(self, tbl, path: str) -> None:
        self.tables_seen = True
        for r, tr in enumerate(tbl.findall(W + "tr")):
            columns, nested, boxes = [], [], []
            for c, tc in enumerate(tr.findall(W + "tc")):
                cell_path, lines, flags = f"{path}/r{r}/c{c}", [], set(self.part_flags())
                merge = tc.find(f"{W}tcPr/{W}vMerge")
                if (merge is not None and merge.get(W + "val") != "restart") or tc.find(f"{W}tcPr/{W}gridSpan") is not None:
                    flags.add("merged_cell")
                for k, child in enumerate(tc):
                    if child.tag == W + "p":
                        segments, found, _ = self.runs(child)
                        lines += "".join(s for s, _ in segments).replace("\t", " ").split("\n")
                        flags |= {f for _, fl in segments for f in fl}
                        boxes += found
                    elif child.tag == W + "tbl":
                        nested.append((child, f"{cell_path}/tbl{k}"))
                columns.append(([line.strip() for line in lines if line.strip()], cell_path, flags))
            stacked = any(len(lines) > 1 and sum(kind_of(x) in ("money", "date") for x in lines) > 1
                          for lines, _, _ in columns)
            depth = max((len(lines) for lines, _, _ in columns), default=1) if stacked else 1
            for i in range(depth):
                row = []
                for lines, cell_path, flags in columns:
                    if not stacked:
                        text, extra = " ".join(lines), set()
                    else:
                        text = lines[i] if i < len(lines) else ""
                        extra = {"row_line_mismatch"} if text and len(lines) != depth else set()
                    row.append((text, {"path": cell_path, "flags": sorted(flags | extra)}))
                if any(text.strip() for text, _ in row):
                    self.add_row(row)
            for child, nested_path in nested:
                self.table(child, nested_path)
            for box in boxes:
                self.block(box, f"txbx{self.boxes}/")
                self.boxes += 1

    # ---- runs: what one paragraph prints ----
    def runs(self, p):
        segments, boxes, notes = [], [], set()
        state = {"field": None}

        def walk(el, flags: frozenset):
            for child in el:
                tag = child.tag
                if tag in NOT_PRINTED:
                    self.skip(child, NOT_PRINTED[tag])
                elif tag in PRINTED_REVISION:
                    walk(child, flags | {"tracked_change"})
                elif tag == W + "r":
                    run(child, flags)
                elif tag in (W + "hyperlink", W + "smartTag", W + "customXml", W + "fldSimple") or tag == MC + "AlternateContent":
                    walk(child, flags | ({"field_code"} if tag == W + "fldSimple" else set()))
                elif tag == W + "sdt":
                    walk(child.find(W + "sdtContent"), flags)
                elif tag == MC + "Choice":
                    walk(child, flags)
                elif tag == TEXT_BOX:
                    boxes.append(child)
                elif len(child):
                    walk(child, flags)

        def run(r, flags: frozenset):
            props = r.find(W + "rPr")
            hidden = props is not None and props.find(W + "vanish") is not None
            vert = props.find(W + "vertAlign").get(W + "val") if props is not None and props.find(W + "vertAlign") is not None else None
            strike = props is not None and (props.find(W + "strike") is not None or props.find(W + "dstrike") is not None)
            run_flags = set(flags) | ({"cancelled_voucher"} if strike else set())
            for child in r:
                tag = child.tag
                if tag == W + "fldChar":
                    kind = child.get(W + "fldCharType")
                    state["field"] = "code" if kind == "begin" else "result" if kind == "separate" else None
                    if kind == "begin" and child.get(W + "dirty") in ("1", "true"):
                        notes.add("field_result_stale")
                elif tag == W + "instrText" or (tag == W + "t" and state["field"] == "code"):
                    self.skipped_chars += len(child.text or "")
                elif tag == W + "t":
                    text = child.text or ""
                    if hidden:
                        self.skipped_chars += len(text)
                        self.flags.append(flag("hidden_text", f"{self.part}: hidden text {text!r} is not printed"))
                        continue
                    self.printed_chars += len(text)
                    fl = run_flags | ({"field_code"} | ({"field_result_stale"} & notes) if state["field"] == "result" else set())
                    if vert in ("superscript", "subscript"):
                        segments.append(("\t", []))  # a raised or lowered marker is its own cell
                        segments.append((text, sorted(fl | {"digit_spill_suspect"} if text.isdigit() else fl)))
                        segments.append(("\t", []))
                    else:
                        segments.append((text, sorted(fl)))
                elif tag == W + "tab":
                    segments.append(("\t", []))
                elif tag in (W + "br", W + "cr"):
                    segments.append(("\n", []))
                elif tag == W + "delText":
                    self.skipped_chars += len(child.text or "")
                elif tag in (W + "drawing", W + "pict", W + "object") or tag == MC + "AlternateContent":
                    walk(child, frozenset(run_flags))
                    if tag == W + "object" or (tag == W + "drawing" and not list(child.iter(TEXT_BOX))):
                        self.flags.append(flag("embedded_object", f"{self.part}: an embedded picture or object is not read"))

        walk(p, frozenset())
        return segments, boxes, notes

    def skip(self, el, reason: str) -> None:
        n = sum(len(t.text or "") for t in el.iter(W + "t", W + "delText", W + "instrText"))
        self.skipped_chars += n
        if n:
            self.flags.append(flag(reason, f"{self.part}: {n} characters not printed ({reason})"))

    def list_label(self, p) -> str | None:
        """The number Word prints for a numbered paragraph (it is not in the text)."""
        num = p.find(f"{W}pPr/{W}numPr")
        if num is None or num.find(W + "numId") is None:
            return None
        num_id, level = num.find(W + "numId").get(W + "val"), int((num.find(W + "ilvl").get(W + "val") if num.find(W + "ilvl") is not None else "0"))
        fmt, start, text = self.numbering.get((num_id, level), ("decimal", 1, "%1."))
        if fmt != "decimal":
            return None
        key = (num_id, level)
        self.counters[key] = self.counters.get(key, start - 1) + 1
        return text.replace(f"%{level + 1}", str(self.counters[key]))

    def part_flags(self) -> set:
        return set() if self.part == "body" else {"content_outside_table"}

    def add_row(self, cells: list) -> None:
        self.line += 1
        for j in range(len(cells) - 1):  # digits split across two cells ("11,2" | "3,45,678.00")
            a, b = cells[j][0].strip(), cells[j + 1][0].strip()
            if SPILL.match(a) and not re.fullmatch(r"\d{1,3}(,\d{3})*", a) and b[:1].isdigit():
                for k in (j, j + 1):
                    cells[k][1]["flags"] = sorted(set(cells[k][1]["flags"]) | {"digit_spill_suspect"})
        self.rows.append(({"part": self.part, "line": self.line}, cells))


def _split(segments: list) -> list[tuple[str, list]]:
    """A paragraph's runs -> cells, cut at tabs (and line breaks)."""
    cells, text, flags = [], "", set()
    pieces = [(x, fl) for s, fl in segments for x in re.split(r"([\t\n])", s) if x]  # a typed tab character counts too
    for s, fl in pieces:
        if s in ("\t", "\n"):
            cells.append((text, sorted(flags)))
            text, flags = "", set()
        else:
            text += s
            flags |= set(fl)
    cells.append((text, sorted(flags)))
    return [c for c in cells if c[0].strip()] or [("", [])]


def _numbering(z: zipfile.ZipFile) -> dict:
    """(numId, level) -> (format, start, label text) from numbering.xml."""
    if "word/numbering.xml" not in z.namelist():
        return {}
    root = etree.fromstring(z.read("word/numbering.xml"))
    abstract = {}
    for a in root.findall(W + "abstractNum"):
        for lvl in a.findall(W + "lvl"):
            get = lambda tag, d: lvl.find(W + tag).get(W + "val") if lvl.find(W + tag) is not None else d
            abstract[(a.get(W + "abstractNumId"), int(lvl.get(W + "ilvl")))] = (get("numFmt", "decimal"), int(get("start", "1")), get("lvlText", "%1."))
    out = {}
    for n in root.findall(W + "num"):
        aid = n.find(W + "abstractNumId").get(W + "val")
        for (a, level), v in abstract.items():
            if a == aid:
                out[(n.get(W + "numId"), level)] = v
    return out
