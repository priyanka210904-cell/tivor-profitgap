"""`docexact` (legacy Word 97-2003 `.doc`, read directly; CLAUDE.md §9.2 item 112, 04 §5.6, 02 §6.1).

Reads the original binary file itself; nothing is ever converted. A `.doc` is an OLE2 compound file
(pg.core.cfb); the text and its layout live in the `WordDocument` stream and the table stream (`0Table`/`1Table`):

- FIB: which table stream, the story lengths (ccpText, ccpFtn, ccpHdd, ccpMcr, ccpAtn, ccpEdn, ccpTxbx, ccpHdrTxbx),
  where the piece table, the property pages, the fields and the lists are;
- piece table (CLX -> PlcPcd): every stored character exactly, from 16-bit Unicode or 8-bit "compressed" pieces;
- character properties (PlcBteChpx -> CHPX FKP pages): deleted / inserted revision marks, hidden, strike,
  superscript / subscript, special characters;
- paragraph properties (PlcBtePapx -> PAPX FKP pages): in a table, row end (TTP), table depth, list (ilfo, ilvl),
  and the row's cell layout (sprmTDefTable: cell boundaries and merge marks);
- fields: 0x13 begin, 0x14 separator, 0x15 end: the code is not printed, the displayed result is (flagged);
- lists (PlfLst / PlfLfo): the number Word prints for a numbered paragraph (it is not in the text).

Every story is read: main text, footnotes, headers/footers, comments (not printed: counted and flagged), endnotes,
text boxes. The inventory has the same shape as the `.docx` reader's (pg.parsers.docx_a), locator kind `doc`:
rows `{"part", "line"}`, cells with a `path` such as `body/tbl0/r2/c1`.

Every character in the piece table is counted exactly once as printed, not printed (with its reason) or a
structure mark (paragraph, cell and row ends, field marks); the piece table must cover exactly the characters the
FIB declares (`char_accounting_failed` otherwise). `stats` reports the counts for `doc_engine_runs`.

Spec engine roles (02 §6.1): Apache POI HWPF is engine A, `docexact` engine B (Phase 4 may swap them on measurement).
The spec names `olefile` for the container; it is not installable in this build environment, so pg.core.cfb reads
the container (deviation recorded in build/PROGRESS.md).
"""

from __future__ import annotations

import bisect
import re
import struct

from pg.core import inventory
from pg.core.flags import flag
from pg.core.inventory import kind_of
from pg.core.cfb import CFBError, CompoundFile

ENGINE = "B:docexact@1.0"
SPILL = re.compile(r"^\d{1,3}(,\d{1,3})*,?$")
AMOUNT = re.compile(r"\d[\d,]*\.\d\d\b")

# FibRgFcLcb97 indexes ([MS-DOC] 2.5.6)
FC_PLCF_BTE_CHPX, FC_PLCF_BTE_PAPX, FC_PLCF_FLD_MOM, FC_CLX, FC_PLF_LST, FC_PLF_LFO = 12, 13, 16, 33, 73, 74
STORIES = ("body", "footnotes", "header", "macro", "comments", "endnotes", "textbox", "header_textbox")
NOT_PRINTED_STORIES = {"macro": "macro_text", "comments": "comment"}

# sprms ([MS-DOC] 2.6)
S_C_RMARK_DEL, S_C_RMARK_INS, S_C_VANISH, S_C_STRIKE, S_C_DSTRIKE, S_C_ISS, S_C_SPEC = (
    0x0800, 0x0801, 0x083C, 0x0837, 0x2A53, 0x2A48, 0x0855)
S_P_IN_TABLE, S_P_TTP, S_P_ITAP, S_P_INNER_CELL, S_P_INNER_TTP, S_P_ILVL, S_P_ILFO = (
    0x2416, 0x2417, 0x6649, 0x244B, 0x244C, 0x260A, 0x460B)
S_T_DEF_TABLE = 0xD608

CR, CELL, LINE_BREAK, TAB, PAGE_BREAK = "\r", "\x07", "\x0b", "\t", "\x0c"
FLD_BEGIN, FLD_SEP, FLD_END = "\x13", "\x14", "\x15"
SPECIAL = {"\x01": "picture", "\x08": "drawn_object", "\x02": "note_reference", "\x05": "comment_reference",
           "\x28": "symbol"}


class DocError(ValueError):
    pass


def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from("<H", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


def sprms(grpprl: bytes) -> list[tuple[int, bytes]]:
    """A property list -> [(sprm, operand)] ([MS-DOC] 2.2.5.1: the operand size comes from the sprm's spra bits)."""
    out, pos = [], 0
    while pos + 2 <= len(grpprl):
        sprm = _u16(grpprl, pos)
        pos += 2
        spra = sprm >> 13
        if spra in (0, 1):
            size = 1
        elif spra in (2, 4, 5):
            size = 2
        elif spra == 3:
            size = 4
        elif spra == 7:
            size = 3
        else:                                             # 6: variable length
            if sprm == S_T_DEF_TABLE and pos + 2 <= len(grpprl):
                size = _u16(grpprl, pos) + 1               # cb counts itself minus one ([MS-DOC] 2.6.4)
            elif pos < len(grpprl):
                size = grpprl[pos] + 1
                if sprm == 0xC615 and grpprl[pos] == 255:    # sprmPChgTabs with the long form: stop, never guess
                    break
            else:
                break
        out.append((sprm, grpprl[pos:pos + size]))
        pos += size
    return out


def _on(op: bytes) -> bool:
    """A toggle operand: 1 = on, 0x81 = the opposite of the style (styles default off here), 0 / 0x80 = off."""
    return bool(op) and op[0] in (1, 0x81)


class _Runs:
    """Property runs from FKP pages: sorted [(fc_start, fc_end, props)] looked up by the byte offset of a character."""

    def __init__(self, starts: list[int], ends: list[int], props: list[dict]):
        self.starts, self.ends, self.props = starts, ends, props

    def at(self, fc: int) -> dict:
        i = bisect.bisect_right(self.starts, fc) - 1
        if 0 <= i < len(self.starts) and fc < self.ends[i]:
            return self.props[i]
        return {}


class Doc:
    def __init__(self, data: bytes):
        try:
            cf = CompoundFile(data)
        except CFBError as e:
            raise DocError(str(e)) from e
        if not cf.has("WordDocument"):
            raise DocError("no WordDocument stream: not a Word 97-2003 file")
        try:
            self.wd = wd = cf.stream("WordDocument")
        except CFBError as e:
            raise DocError(str(e)) from e
        if len(wd) < 0x22 or _u16(wd, 0) != 0xA5EC:
            raise DocError("the Word file header is not valid")
        nfib, flags = _u16(wd, 2), _u16(wd, 0x0A)
        if flags & 0x0100:
            raise DocError("the document is password-protected: please send it without a password")
        if nfib < 0x00C1:
            raise DocError("a Word 6 / Word 95 file: please send it as .docx or PDF")
        name = "1Table" if flags & 0x0200 else "0Table"
        if not cf.has(name):
            raise DocError(f"the {name} stream named by the file header is missing")
        try:
            self.table = cf.stream(name)
        except CFBError as e:
            raise DocError(str(e)) from e
        self.complex_saved = bool(flags & 0x0004)
        pos = 32
        csw = _u16(wd, pos)
        pos += 2 + csw * 2
        cslw = _u16(wd, pos)
        pos += 2
        rglw = [struct.unpack_from("<i", wd, pos + 4 * i)[0] for i in range(cslw)]
        pos += cslw * 4
        self.n_fclcb = _u16(wd, pos)
        self.fclcb_pos = pos + 2
        self.ccp = dict(zip(STORIES, (rglw[3:11] + [0] * 8)[:8]))
        if any(v < 0 for v in self.ccp.values()):
            raise DocError("the file header declares a negative text length")
        self.text, self.fcs = self._piece_text()
        self.chp = self._fkp_runs(FC_PLCF_BTE_CHPX, chpx=True)
        self.pap = self._fkp_runs(FC_PLCF_BTE_PAPX, chpx=False)
        self.lists = self._lists()
        self.dirty_fields = self._dirty_fields()

    def fclcb(self, i: int) -> tuple[int, int]:
        if i >= self.n_fclcb:
            return 0, 0
        return _u32(self.wd, self.fclcb_pos + 8 * i), _u32(self.wd, self.fclcb_pos + 8 * i + 4)

    # ---- the piece table: every stored character and its byte offset ----
    def _piece_text(self) -> tuple[str, list[int]]:
        fc, lcb = self.fclcb(FC_CLX)
        clx = self.table[fc:fc + lcb]
        if not lcb or len(clx) != lcb:
            raise DocError("the piece table (CLX) is missing")
        pos = 0
        while pos < len(clx) and clx[pos] == 0x01:            # Prc entries (property modifiers) come first
            pos += 3 + _u16(clx, pos + 1)
        if pos >= len(clx) or clx[pos] != 0x02:
            raise DocError("the piece table (Pcdt) is not where the file says")
        size = _u32(clx, pos + 1)
        plc = clx[pos + 5:pos + 5 + size]
        n = (size - 4) // 12
        if n <= 0 or 4 * (n + 1) + 8 * n != size:
            raise DocError("the piece table has an impossible size")
        cps = [_u32(plc, 4 * i) for i in range(n + 1)]
        chars, fcs = [], []
        for i in range(n):
            if cps[i + 1] < cps[i]:
                raise DocError("the piece table runs backwards")
            count = cps[i + 1] - cps[i]
            raw = _u32(plc, 4 * (n + 1) + 8 * i + 2)
            compressed, fc_piece = bool(raw & 0x40000000), raw & 0x3FFFFFFF
            if compressed:
                start = fc_piece // 2
                b = self.wd[start:start + count]
                if len(b) != count:
                    raise DocError("a text piece points outside the file")
                chars.append(b.decode("cp1252", errors="replace"))
                fcs += range(start, start + count)
            else:
                b = self.wd[fc_piece:fc_piece + 2 * count]
                if len(b) != 2 * count:
                    raise DocError("a text piece points outside the file")
                chars.append(b.decode("utf-16-le", errors="surrogatepass"))
                fcs += range(fc_piece, fc_piece + 2 * count, 2)
        return "".join(chars), fcs

    # ---- property pages ----
    def _fkp_runs(self, index: int, chpx: bool) -> _Runs:
        fc, lcb = self.fclcb(index)
        plc = self.table[fc:fc + lcb]
        n = (len(plc) - 4) // 8 if len(plc) >= 12 else 0
        starts, ends, props = [], [], []
        for i in range(n):
            pn = _u32(plc, 4 * (n + 1) + 4 * i) & 0x3FFFFF
            page = self.wd[pn * 512:(pn + 1) * 512]
            if len(page) != 512:
                continue
            crun = page[511]
            rgfc = [_u32(page, 4 * k) for k in range(crun + 1)]
            for k in range(crun):
                if chpx:
                    off = page[4 * (crun + 1) + k] * 2
                    grpprl = page[off + 1:off + 1 + page[off]] if off else b""
                    p = self._chp(sprms(grpprl))
                else:
                    off = page[4 * (crun + 1) + 13 * k] * 2
                    if not off:
                        grpprl = b""
                    elif page[off] == 0:
                        grpprl = page[off + 2:off + 2 + 2 * page[off + 1]]
                    else:
                        grpprl = page[off + 1:off + 1 + 2 * page[off] - 1]
                    p = self._pap(sprms(grpprl[2:]))
                starts.append(rgfc[k])
                ends.append(rgfc[k + 1])
                props.append(p)
        order = sorted(range(len(starts)), key=lambda j: starts[j])
        return _Runs([starts[j] for j in order], [ends[j] for j in order], [props[j] for j in order])

    @staticmethod
    def _chp(items) -> dict:
        p = {}
        for sprm, op in items:
            if sprm == S_C_RMARK_DEL and _on(op):
                p["deleted"] = True
            elif sprm == S_C_RMARK_INS and _on(op):
                p["inserted"] = True
            elif sprm == S_C_VANISH and _on(op):
                p["hidden"] = True
            elif sprm in (S_C_STRIKE, S_C_DSTRIKE) and _on(op):
                p["strike"] = True
            elif sprm == S_C_ISS and op:
                p["raise"] = {1: "superscript", 2: "subscript"}.get(op[0])
            elif sprm == S_C_SPEC and _on(op):
                p["special"] = True
        return p

    @staticmethod
    def _pap(items) -> dict:
        p = {"itap": 0}
        for sprm, op in items:
            if sprm == S_P_IN_TABLE and _on(op):
                p["itap"] = max(p["itap"], 1)
            elif sprm == S_P_ITAP and len(op) >= 4:
                p["itap"] = struct.unpack_from("<i", op, 0)[0]
            elif sprm == S_P_TTP and _on(op):
                p["ttp"] = True
            elif sprm == S_P_INNER_CELL and _on(op):
                p["inner_cell"] = True
            elif sprm == S_P_INNER_TTP and _on(op):
                p["inner_ttp"] = True
            elif sprm == S_P_ILVL and op:
                p["ilvl"] = op[0]
            elif sprm == S_P_ILFO and len(op) >= 2:
                p["ilfo"] = struct.unpack_from("<h", op, 0)[0]
            elif sprm == S_T_DEF_TABLE and len(op) >= 3:
                p["cells"] = _tdef(op[2:])
        return p

    # ---- lists: what number Word prints ----
    def _lists(self) -> dict:
        fc, lcb = self.fclcb(FC_PLF_LST)
        if not lcb:
            return {}
        buf = self.table[fc:fc + lcb]
        if len(buf) < 2:
            return {}
        count = struct.unpack_from("<h", buf, 0)[0]
        lstf, pos = [], 2
        for _ in range(max(count, 0)):
            if pos + 28 > len(buf):
                return {}
            lstf.append((_u32(buf, pos), bool(buf[pos + 26] & 0x01)))
            pos += 28
        levels = {}
        data = self.table
        lpos = fc + lcb                                     # the LVL records follow the PlfLst in the table stream
        for lsid, simple in lstf:
            for ilvl in range(1 if simple else 9):
                if lpos + 28 > len(data):
                    return {}
                start, nfc = struct.unpack_from("<iB", data, lpos)
                rgbxch = list(data[lpos + 6:lpos + 15])
                cb_chpx, cb_papx = data[lpos + 24], data[lpos + 25]
                lpos += 28 + cb_papx + cb_chpx
                cch = _u16(data, lpos)
                xst = data[lpos + 2:lpos + 2 + 2 * cch].decode("utf-16-le", errors="replace")
                lpos += 2 + 2 * cch
                levels[(lsid, ilvl)] = {"start": start, "nfc": nfc, "xst": xst,
                                        "places": [x - 1 for x in rgbxch if x]}
        fc2, lcb2 = self.fclcb(FC_PLF_LFO)
        lfo = []
        if lcb2 >= 4:
            n = _u32(data, fc2)
            for i in range(n):
                p = fc2 + 4 + 16 * i
                if p + 16 > len(data):
                    break
                lfo.append(_u32(data, p))
        return {"levels": levels, "lfo": lfo}

    def list_label(self, pap: dict, counters: dict) -> tuple[str | None, bool]:
        """(label, unsupported) for a numbered paragraph; decimal numbering only, anything else is flagged."""
        ilfo = pap.get("ilfo")
        if not ilfo or ilfo < 0 or not self.lists or ilfo > len(self.lists["lfo"]):
            return None, False
        lsid, ilvl = self.lists["lfo"][ilfo - 1], pap.get("ilvl", 0)
        lvl = self.lists["levels"].get((lsid, ilvl))
        if lvl is None:
            return None, True
        key = (lsid, ilvl)
        counters[key] = counters.get(key, lvl["start"] - 1) + 1
        for k in list(counters):
            if k[0] == lsid and k[1] > ilvl:
                del counters[k]
        if lvl["nfc"] == 23:                                 # a bullet: no number printed
            return None, False
        if lvl["nfc"] != 0:
            return None, True
        text = list(lvl["xst"])
        for place in lvl["places"]:
            if place < len(text):
                level = ord(text[place])
                n = counters.get((lsid, level))
                if n is None:
                    lv = self.lists["levels"].get((lsid, level), {"start": 1})
                    n = lv["start"]
                text[place] = str(n)
        return "".join(text), False

    # ---- fields: is a result marked stale ("dirty")? ----
    def _dirty_fields(self) -> set[int]:
        fc, lcb = self.fclcb(FC_PLCF_FLD_MOM)
        if lcb < 6:
            return set()
        plc = self.table[fc:fc + lcb]
        n = (lcb - 4) // 6
        out = set()
        for i in range(n):
            cp = _u32(plc, 4 * i)
            fldch, grffld = plc[4 * (n + 1) + 2 * i], plc[4 * (n + 1) + 2 * i + 1]
            if fldch & 0x1F == 0x15 and grffld & 0x0C:          # fResultDirty or fResultEdited
                out.add(cp)
        return out


def _tdef(op: bytes) -> list[dict]:
    """sprmTDefTable operand (after cb): itcMac, the cell boundaries, then one TC80 per cell."""
    if not op:
        return []
    n = op[0]
    bounds = [struct.unpack_from("<h", op, 1 + 2 * i)[0] for i in range(n + 1) if 1 + 2 * i + 2 <= len(op)]
    cells, base = [], 1 + 2 * (n + 1)
    for i in range(n):
        tc = _u16(op, base + 20 * i) if base + 20 * i + 2 <= len(op) else 0
        merged = bool(tc & 0x0002) or (bool(tc & 0x0020) and not tc & 0x0040)
        cells.append({"left": bounds[i] if i < len(bounds) else None,
                      "right": bounds[i + 1] if i + 1 < len(bounds) else None, "merged": merged})
    return cells


def inventory_doc(data: bytes, file_sha256: str) -> dict:
    inv, _ = read_doc(data, file_sha256)
    return inv


def read_doc(data: bytes, file_sha256: str) -> tuple[dict, dict]:
    """(inventory, stats); stats feed `doc_engine_runs` (stories found, characters total and accounted for)."""
    reason = None
    try:
        doc = Doc(data)
    except DocError as e:
        reason = str(e)
    except (struct.error, IndexError, UnicodeDecodeError) as e:   # damaged structures: refused, never half-read
        reason = f"the .doc is damaged ({type(e).__name__})"
    if reason is not None:
        return inventory.build(ENGINE, file_sha256, "doc", "", [], [flag("excluded_row", reason)]), \
            {"stories_found": [], "chars_total": 0, "chars_accounted": 0, "char_check_passed": False, "error": reason}
    r = _Reader(doc)
    r.read()
    return inventory.build(ENGINE, file_sha256, "doc", "", r.rows, r.flags), r.stats()


class _Reader:
    def __init__(self, doc: Doc):
        self.doc, self.rows, self.flags, self.line = doc, [], [], 0
        self.printed = self.skipped = self.marks = 0
        self.counters: dict = {}
        self.found: list[str] = []
        self.not_printed_stories: dict[str, int] = {}
        self.missing = 0
        self.flag_set: set[tuple[str, str]] = set()

    def note(self, code: str, detail: str) -> None:
        if (code, detail) not in self.flag_set:
            self.flag_set.add((code, detail))
            self.flags.append(flag(code, detail))

    def read(self) -> None:
        doc, cp = self.doc, 0
        declared = sum(doc.ccp.values())
        declared += 1 if declared > doc.ccp["body"] else 0     # one closing paragraph mark after the other stories
        self.total = len(doc.text)
        if self.total != declared:
            self.note("char_accounting_failed", f"the piece table holds {self.total} characters, the file header "
                                                f"declares {declared}")
        for story in STORIES:
            n = doc.ccp[story]
            if n:
                self.found.append(story)
                self.story(story, min(cp, self.total), min(cp + n, self.total))   # never past the stored text
            cp += n
        self.marks += max(0, self.total - cp)                  # the closing mark(s) after the last story
        if cp > self.total:                                    # the header claims characters the file does not hold
            self.missing = cp - self.total

    def stats(self) -> dict:
        accounted = self.printed + self.skipped + self.marks
        return {"stories_found": self.found, "chars_total": self.total, "chars_accounted": accounted,
                "char_check_passed": accounted == self.total and not any(
                    f["code"] == "char_accounting_failed" for f in self.flags),
                "printed": self.printed, "not_printed": self.skipped, "structure_marks": self.marks,
                "not_printed_stories": self.not_printed_stories}

    # ---- one story ----
    def story(self, story: str, start: int, end: int) -> None:
        doc = self.doc
        part = {"header_textbox": "header", "textbox": "body"}.get(story, story)
        self.part, self.story_name = part, story
        if story in NOT_PRINTED_STORIES:
            reason = NOT_PRINTED_STORIES[story]
            n = sum(1 for ch in doc.text[start:end] if ch not in (CR, CELL, FLD_BEGIN, FLD_SEP, FLD_END))
            self.marks += (end - start) - n
            self.skipped += n
            self.not_printed_stories[reason] = self.not_printed_stories.get(reason, 0) + n
            return                                           # comments are not printed (the .docx reader skips them too)
        self.tables_seen = False
        self.table_rows: list[list] = []
        self.cell_lines, self.cell_flags, self.row_cells = [], set(), []
        self.para_no = self.table_no = 0
        segments: list[tuple[str, list]] = []
        fields: list[str] = []                                # stack of "code" / "result"
        field_dirty: list[bool] = []
        for cp in range(start, end):
            ch = doc.text[cp]
            fc = doc.fcs[cp]
            chp = doc.chp.at(fc)
            if ch == FLD_BEGIN:
                fields.append("code")
                field_dirty.append(False)
                self.marks += 1
                continue
            if ch == FLD_SEP and fields:
                fields[-1] = "result"
                self.marks += 1
                continue
            if ch == FLD_END and fields:
                fields.pop()
                field_dirty.pop()
                if cp in doc.dirty_fields:
                    self.note("field_result_stale", f"{story}: a field's displayed result is marked out of date")
                self.marks += 1
                continue
            if ch in (CR, CELL):
                self.marks += 1
                if chp.get("deleted"):                         # a deleted paragraph mark joins two paragraphs
                    continue
                self.end_paragraph(segments, doc.pap.at(fc), ch)
                segments = []
                continue
            if "code" in fields:
                self.skipped += 1
                continue
            if chp.get("deleted"):
                self.skipped += 1
                self.note("tracked_change", f"{story}: deleted text in a tracked change is not printed")
                continue
            if chp.get("hidden"):
                self.skipped += 1
                self.note("hidden_text", f"{story}: hidden text is not printed")
                continue
            if chp.get("special") and ch in SPECIAL:
                self.marks += 1
                if ch in ("\x01", "\x08"):
                    self.note("embedded_object", f"{story}: an embedded picture or object is not read")
                continue
            if ch in (PAGE_BREAK, "\x1f", "\x0e"):                # page/section/column break, optional hyphen
                self.marks += 1
                continue
            if ch in (TAB, LINE_BREAK):
                self.marks += 1
                segments.append(("\t" if ch == TAB else "\n", []))
                continue
            if ord(ch) < 0x20 and ch not in (TAB, LINE_BREAK):
                self.marks += 1
                continue
            text = "-" if ch == "\x1e" else ch                   # a non-breaking hyphen prints as a hyphen
            self.printed += 1
            fl = set()
            if chp.get("inserted"):
                fl.add("tracked_change")
            if chp.get("strike"):
                fl.add("cancelled_voucher")
            if "result" in fields:
                fl.add("field_code")
            raised = chp.get("raise")
            if raised:
                segments += [("\t", []), (text, sorted(fl | {"digit_spill_suspect"} if text.isdigit() else fl)),
                             ("\t", [])]
            else:
                segments.append((text, sorted(fl)))
        if segments:
            self.end_paragraph(segments, {}, CR)
        self.flush_table()

    # ---- paragraphs, cells and rows ----
    def end_paragraph(self, segments: list, pap: dict, mark: str) -> None:
        segments = _merge(segments)
        if pap.get("ilfo"):
            label, unsupported = self.doc.list_label(pap, self.counters)
            if label:
                segments = [(label, []), ("\t", [])] + segments
            if unsupported:
                self.note("unsupported_formula", f"{self.story_name}: a list number in a style other than 1, 2, 3 "
                                                  f"is not read")
        itap = pap.get("itap", 0)
        if itap >= 1 or mark == CELL:
            text = "".join(s for s, _ in segments).replace("\t", " ")
            flags = {f for _, fl in segments for f in fl}
            if itap >= 2 and not (pap.get("inner_cell") or pap.get("inner_ttp")):
                self.cell_lines += text.split("\n")
                self.cell_flags |= flags
                return
            if itap >= 2:                                    # an inner table's cell or row end: joined into the cell
                self.cell_lines += text.split("\n")
                self.cell_flags |= flags | {"merged_cell"}
                return
            if mark == CR:                                   # a paragraph inside a cell
                self.cell_lines += text.split("\n")
                self.cell_flags |= flags
                return
            if pap.get("ttp"):                               # the row end mark
                self.table_rows.append((self.row_cells, pap.get("cells", [])))
                self.row_cells = []
                return
            self.cell_lines += text.split("\n")
            self.cell_flags |= flags
            self.row_cells.append(([x.strip() for x in self.cell_lines if x.strip()], self.cell_flags))
            self.cell_lines, self.cell_flags = [], set()
            return
        self.flush_table()
        cells = _split(segments)
        path = f"{self.part}/p{self.para_no}" if self.story_name not in ("textbox", "header_textbox") \
            else f"{self.part}/txbx/p{self.para_no}"
        self.para_no += 1
        outside = self.part == "body" and self.tables_seen and self.story_name == "body"
        if any(text.strip() for text, _ in cells):
            self.add_row([(text, {"path": path, "flags": sorted(set(fl) | self.part_flags() | (
                {"number_outside_table"} if outside and AMOUNT.search(text) else set()))}) for text, fl in cells])

    def flush_table(self) -> None:
        if self.row_cells:                                    # cells with no row-end mark: still printed
            self.table_rows.append((self.row_cells, []))
            self.row_cells = []
        if not self.table_rows:
            return
        self.tables_seen = True
        widest = max(len(cells) for cells, _ in self.table_rows)
        bounds = set()
        for _, layout in self.table_rows:
            bounds |= {c["left"] for c in layout if c.get("left") is not None}
        path = f"{self.part}/tbl{self.table_no}"
        self.table_no += 1
        for r, (cells, layout) in enumerate(self.table_rows):
            columns = []
            for c, (lines, flags) in enumerate(cells):
                flags = set(flags) | self.part_flags()
                tc = layout[c] if c < len(layout) else {}
                spans = tc.get("left") is not None and tc.get("right") is not None and any(
                    tc["left"] < b < tc["right"] for b in bounds)
                if tc.get("merged") or spans or (len(cells) < widest and not layout):
                    flags.add("merged_cell")
                columns.append((lines, f"{path}/r{r}/c{c}", flags))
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
        self.table_rows = []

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


def _merge(segments: list) -> list:
    """Join neighbouring characters with the same flags into one segment."""
    out: list = []
    for s, fl in segments:
        if out and s not in ("\t", "\n") and out[-1][0] not in ("\t", "\n") and out[-1][1] == fl:
            out[-1] = (out[-1][0] + s, fl)
        else:
            out.append((s, fl))
    return out


def _split(segments: list) -> list[tuple[str, list]]:
    """A paragraph's runs -> cells, cut at tabs (and line breaks)."""
    cells, text, flags = [], "", set()
    for s, fl in segments:
        if s in ("\t", "\n"):
            cells.append((text, sorted(flags)))
            text, flags = "", set()
        else:
            text += s
            flags |= set(fl)
    cells.append((text, sorted(flags)))
    return [c for c in cells if c[0].strip()] or [("", [])]
