"""OLE2 / Compound File Binary reader ([MS-CFB]): the container of legacy Excel `.xls` and Word `.doc` files.

Read only, from the original bytes; nothing is converted. Used by engine A of `.xls` (pg.parsers.xls_a) and by
`docexact` (pg.parsers.doc_a), so they never depend on a library's guess about the container.

    cf = CompoundFile(data)          # CFBError when the bytes are not a valid compound file
    cf.names()                       # ["Root Entry", "Workbook", "\\x05SummaryInformation", ...]
    cf.stream("WordDocument")        # the stream's bytes, exactly its declared size

The spec's library for this is olefile; it is not installable in this build environment, so this reader follows the
published format directly (deviation recorded in build/PROGRESS.md). It checks every sector number it follows and
refuses a chain that loops or leaves the file, instead of reading garbage.
"""

from __future__ import annotations

import struct

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
FREE, END, FAT_SECTOR, DIFAT_SECTOR = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFC
NOSTREAM = 0xFFFFFFFF


class CFBError(ValueError):
    pass


class CompoundFile:
    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != MAGIC:
            raise CFBError("not an OLE2 compound file")
        self.data = data
        (minor, major, order, shift, mini_shift) = struct.unpack_from("<HHHHH", data, 0x18)
        if order != 0xFFFE or shift not in (9, 12) or mini_shift != 6:
            raise CFBError("compound file header is not valid")
        self.sector_size = 1 << shift
        self.mini_size = 1 << mini_shift
        (self.n_fat, self.first_dir, _, self.cutoff, self.first_minifat, self.n_minifat, self.first_difat,
         self.n_difat) = struct.unpack_from("<IIIIIIII", data, 0x2C)
        self.fat = self._read_fat()
        self.entries = self._read_dir()
        root = self.entries[0]
        self.ministream = self._chain_bytes(root["start"], root["size"]) if root["start"] != END else b""
        self.minifat = self._read_ints(self._chain_bytes(self.first_minifat, None)) if self.n_minifat else []

    # ---- sectors ----
    def _sector(self, sid: int) -> bytes:
        off = (sid + 1) * self.sector_size
        if sid >= 0xFFFFFFFA or off >= len(self.data):
            raise CFBError(f"sector {sid} is outside the file")
        return self.data[off:off + self.sector_size]

    @staticmethod
    def _read_ints(buf: bytes) -> list[int]:
        return list(struct.unpack_from(f"<{len(buf) // 4}I", buf))

    def _read_fat(self) -> list[int]:
        sids = [s for s in struct.unpack_from("<109I", self.data, 0x4C) if s != FREE][: self.n_fat]
        nxt, seen = self.first_difat, set()
        while nxt not in (END, FREE) and len(sids) < self.n_fat:
            if nxt in seen:
                raise CFBError("the DIFAT chain loops")
            seen.add(nxt)
            ints = self._read_ints(self._sector(nxt))
            sids += [s for s in ints[:-1] if s != FREE]
            nxt = ints[-1]
        fat = []
        for sid in sids[: self.n_fat]:
            fat += self._read_ints(self._sector(sid))
        return fat

    def _chain(self, start: int, table: list[int]) -> list[int]:
        out, seen, sid = [], set(), start
        while sid not in (END, FREE):
            if sid in seen or sid >= len(table):
                raise CFBError("a sector chain loops or leaves the file")
            seen.add(sid)
            out.append(sid)
            sid = table[sid]
        return out

    def _chain_bytes(self, start: int, size: int | None) -> bytes:
        buf = b"".join(self._sector(s) for s in self._chain(start, self.fat))
        return buf if size is None else buf[:size]

    # ---- directory ----
    def _read_dir(self) -> list[dict]:
        raw = self._chain_bytes(self.first_dir, None)
        out = []
        for i in range(len(raw) // 128):
            e = raw[i * 128:(i + 1) * 128]
            name_len = struct.unpack_from("<H", e, 64)[0]
            kind = e[66]
            name = e[:max(0, name_len - 2)].decode("utf-16-le", "replace")
            left, right, child = struct.unpack_from("<III", e, 68)
            start = struct.unpack_from("<I", e, 0x74)[0]
            size = struct.unpack_from("<Q", e, 0x78)[0]
            if self.sector_size == 512:
                size &= 0xFFFFFFFF
            out.append({"name": name, "type": kind, "left": left, "right": right, "child": child, "start": start,
                        "size": size})
        if not out or out[0]["type"] != 5:
            raise CFBError("the compound file has no root entry")
        return out

    def names(self) -> list[str]:
        return [e["name"] for e in self.entries if e["type"] in (1, 2, 5)]

    def stream(self, name: str) -> bytes:
        entry = next((e for e in self.entries if e["type"] == 2 and e["name"] == name), None)
        if entry is None:
            raise CFBError(f"no stream named {name!r}")
        if entry["size"] < self.cutoff:
            sids = self._chain(entry["start"], self.minifat)
            buf = b"".join(self.ministream[s * self.mini_size:(s + 1) * self.mini_size] for s in sids)
            return buf[: entry["size"]]
        return self._chain_bytes(entry["start"], entry["size"])

    def has(self, name: str) -> bool:
        return any(e["type"] == 2 and e["name"] == name for e in self.entries)
