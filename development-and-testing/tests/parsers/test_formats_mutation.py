"""Planted-error (mutation) suites for the readers added in task 12-13 (06-TESTING §8; CLAUDE.md §4.4).

Each case plants one known error in a clean synthetic fixture and asks: does CODE catch it (the file is refused, a
blocking flag from the closed list is raised, a control goes missing, or the character accounting fails)? Cases
that code cannot catch by itself are listed with `code_catches=False`, measured as such, and named for the check
that does catch them (a second version of the records, the step-5 tester on the page image, or a printed total).
Nothing is weakened to pass: an expectation that turns out wrong fails the test.

The measured counts go to development-and-testing/test-results/formats_mutation.json for the Phase 4 accuracy report.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from pg.core.flags import BLOCKING
from pg.docread.docexact import read_doc
from pg.parsers import PROBE_CTX, read_structured_a
from pg.parsers.xls_a import inventory_xls
from pg.parsers_b import read_structured_b
from pg.parsers_b.xlsx_b import inventory_xlsx as calamine_inventory

ROOT = Path(__file__).resolve().parents[3]
XML = ROOT / "development-and-testing/prototypes/exact/csv-xml/fixtures"
TALLY = ROOT / "development-and-testing/testdata/synthetic/tally/tally_daybook_fy2024.xml"
XLS = ROOT / "development-and-testing/testdata/synthetic/xls/f18_clean_ledger.xls"
DOC = ROOT / "development-and-testing/prototypes/exact/word/fixtures/doc/f04_merged_cells.doc"
RESULTS = ROOT / "development-and-testing/test-results/formats_mutation.json"
ENTITY = b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'


def replace_once(old: bytes, new: bytes):
    def mutate(data: bytes) -> bytes:
        assert data.count(old) >= 1, f"{old!r} not in the fixture"
        return data.replace(old, new, 1)
    return mutate


def after_xml_decl(extra: bytes):
    def mutate(data: bytes) -> bytes:
        end = data.index(b"?>") + 2 if data.startswith(b"<?xml") else 0
        return data[:end] + extra + data[end:]
    return mutate


# (case id, path, format, client currency, mutation, code_catches, what catches it otherwise)
STRUCTURED_CASES = [
    ("ofx-duplicate-fitid", XML / "23_bank_qfx2_xml.qfx", "ofx", "EUR",
     replace_once(b"<FITID>X3", b"<FITID>X1"), True, None),
    ("ofx-debit-printed-positive", XML / "22_bank_ofx1_sgml.ofx", "ofx", "USD",
     replace_once(b"<TRNAMT>-557.89", b"<TRNAMT>557.89"), True, None),
    ("ofx-currency-not-the-clients", XML / "22_bank_ofx1_sgml.ofx", "ofx", "USD",
     replace_once(b"<CURDEF>USD", b"<CURDEF>EUR"), True, None),
    ("ofx-entity-injection", XML / "23_bank_qfx2_xml.qfx", "ofx", "EUR", after_xml_decl(ENTITY), True, None),
    ("ofx-one-amount-digit-changed", XML / "22_bank_ofx1_sgml.ofx", "ofx", "USD",
     replace_once(b"<TRNAMT>2665.22", b"<TRNAMT>2665.25"), False,
     "an OFX prints no opening balance: a second version (PDF statement) or the step-5 tester catches it"),
    ("tally-voucher-does-not-balance", TALLY, "xml_tally", "INR",
     replace_once(b"<AMOUNT>15188.37</AMOUNT>", b"<AMOUNT>15188.73</AMOUNT>"), True, None),
    ("tally-deemed-positive-flipped", TALLY, "xml_tally", "INR",
     replace_once(b"<ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE><AMOUNT>-22233.36",
                  b"<ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE><AMOUNT>-22233.36"), True, None),
    ("tally-duplicate-voucher-number", TALLY, "xml_tally", "INR",
     replace_once(b"<VOUCHERNUMBER>CON/0002</VOUCHERNUMBER>", b"<VOUCHERNUMBER>CON/0001</VOUCHERNUMBER>"), True, None),
    ("tally-bill-allocation-off", TALLY, "xml_tally", "INR",
     replace_once(b"<AMOUNT>5780.67</AMOUNT>", b"<AMOUNT>5780.76</AMOUNT>"), True, None),
    ("tally-entity-injection", TALLY, "xml_tally", "INR", after_xml_decl(ENTITY), True, None),
    ("tally-both-sides-changed-equally", TALLY, "xml_tally", "INR",
     lambda d: d.replace(b"<AMOUNT>-15188.37</AMOUNT>", b"<AMOUNT>-15188.73</AMOUNT>", 1)
                .replace(b"<AMOUNT>15188.37</AMOUNT>", b"<AMOUNT>15188.73</AMOUNT>", 1), False,
     "a voucher still balances: the trial balance or bank closing balance (layer c, a second version) catches it"),
    ("xbrl-inconsistent-duplicate", XML / "24_xbrl_instance.xml", "xbrl", "USD",
     replace_once(b'decimals="-6">88000000', b'decimals="-6">91000000'), True, None),
    ("xbrl-fact-without-context", XML / "24_xbrl_instance.xml", "xbrl", "USD",
     replace_once(b'<us-gaap:EPS contextRef="d2024"', b'<us-gaap:EPS contextRef="d2099"'), True, None),
    ("xbrl-entity-injection", XML / "24_xbrl_instance.xml", "xbrl", "USD", after_xml_decl(ENTITY), True, None),
    ("ixbrl-bracket-without-sign", XML / "25_ixbrl.htm", "ixbrl", "USD",
     replace_once(b'format="ixt:num-dot-decimal" sign="-">4,894', b'format="ixt:num-dot-decimal">4,894'), True, None),
    ("ixbrl-grouping-broken", XML / "25_ixbrl.htm", "ixbrl", "USD",
     replace_once(b">87,632<", b">8,7632<"), True, None),
]


def caught(inv, ext) -> list[str]:
    """Why code caught the planted error (empty = not caught): a refusal, or each blocking flag with where it sits
    (record path, or the file-level flag's detail), so a flag the clean file already carries is not counted again."""
    if inv is None or ext["status"] != "extracted":
        return ["refused: " + (ext["flags"][0]["detail"] if ext["flags"] else ext["status"])]
    on_records = {f"{f} at {r['locator'].get('xpath')}" for r in ext["records"] for f in r["flags"] if f in BLOCKING}
    on_file = {f"{f['code']}: {f.get('detail')}" for f in ext["flags"] if f["code"] in BLOCKING}
    return sorted(on_records | on_file)


_measured: dict = {}


def _save() -> None:
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(_measured, indent=1, sort_keys=True))


@pytest.mark.parametrize("case", STRUCTURED_CASES, ids=[c[0] for c in STRUCTURED_CASES])
def test_structured_planted_error(case):
    cid, path, fmt, currency, mutate, code_catches, otherwise = case
    clean = path.read_bytes()
    data = mutate(clean)
    assert data != clean
    sha = hashlib.sha256(data).hexdigest()
    ctx = {**PROBE_CTX, "format": fmt, "currency": currency, "file_sha256": sha}
    clean_ctx = {**ctx, "file_sha256": hashlib.sha256(clean).hexdigest()}
    base = {r for engine in (read_structured_a, read_structured_b)
            for r in caught(*engine(clean, fmt, clean_ctx["file_sha256"], clean_ctx))}
    reasons = {}
    for role, engine in (("A", read_structured_a), ("B", read_structured_b)):
        why = caught(*engine(data, fmt, sha, ctx))
        new = [w for w in why if w not in base or w.startswith("refused")]
        reasons[role] = new
    hit = bool(reasons["A"]) and bool(reasons["B"])
    _measured[cid] = {"format": fmt, "code_catches": hit, "why": reasons, "otherwise": otherwise}
    _save()
    assert hit == code_catches, reasons


# ---- legacy .xls ----------------------------------------------------------------------------------------------------

def _records(data: bytes):
    pos, out = 0, []
    while pos + 4 <= len(data):
        rtype, size = struct.unpack_from("<HH", data, pos)
        out.append((pos, rtype, size))
        pos += 4 + size
        if rtype == 0x000A and not out[:-1]:
            break
    return out


def _workbook_offset(data: bytes) -> int:
    """Byte offset of the Workbook stream in our synthetic file (it starts at sector 0, right after the header)."""
    return 512


def xls_retype(old: int, new: int):
    def mutate(data: bytes) -> bytes:
        off = _workbook_offset(data)
        buf = bytearray(data)
        pos = off
        while True:
            rtype, size = struct.unpack_from("<HH", buf, pos)
            if rtype == old:
                struct.pack_into("<H", buf, pos, new)
                return bytes(buf)
            pos += 4 + size
    return mutate


def xls_biff5(data: bytes) -> bytes:
    buf = bytearray(data)
    struct.pack_into("<H", buf, 512 + 4, 0x0500)
    return bytes(buf)


def xls_fat_loop(data: bytes) -> bytes:
    buf = bytearray(data)
    fat_sid = struct.unpack_from("<I", buf, 0x4C)[0]
    struct.pack_into("<I", buf, (fat_sid + 1) * 512, 0)        # sector 0 now points to itself
    return bytes(buf)


def xls_number_changed(data: bytes) -> bytes:
    off = 512
    buf = bytearray(data)
    pos = off
    seen_eof = 0
    while pos + 4 <= len(buf):
        rtype, size = struct.unpack_from("<HH", buf, pos)
        if rtype == 0x0203:                                    # NUMBER: change the stored double
            value = struct.unpack_from("<d", buf, pos + 10)[0]  # float-ok: planting a test error in a double
            struct.pack_into("<d", buf, pos + 10, value + 9)    # float-ok
            return bytes(buf)
        if rtype == 0x027E:                                     # RK integer: change it
            rk = struct.unpack_from("<I", buf, pos + 10)[0]
            struct.pack_into("<I", buf, pos + 10, rk + (9 << 2))
            return bytes(buf)
        seen_eof += rtype == 0x000A
        pos += 4 + size
    raise AssertionError("no number in the fixture")


XLS_CASES = [
    ("xls-password-protected", xls_retype(0x0042, 0x002F), True, None),
    ("xls-excel95-file", xls_biff5, True, None),
    ("xls-container-chain-loops", xls_fat_loop, True, None),
    ("xls-one-stored-number-changed", xls_number_changed, False,
     "both engines read the same changed number: the printed total (footing, layer a) or a second version catches it"),
]


@pytest.mark.parametrize("case", XLS_CASES, ids=[c[0] for c in XLS_CASES])
def test_xls_planted_error(case):
    cid, mutate, code_catches, otherwise = case
    clean = XLS.read_bytes()
    data = mutate(clean)
    assert data != clean
    inv_a = inventory_xls(data, "x")
    refused_a = [f["detail"] for f in inv_a["flags"] if f["code"] == "excluded_row"] if not inv_a["rows"] else []
    try:
        inv_b = calamine_inventory(data, "x")
        refused_b = [] if inv_b["rows"] else ["no rows"]
    except Exception as e:                                       # noqa: BLE001 - a refusal is the measured outcome
        refused_b = [f"refused: {type(e).__name__}"]
    a_vals = None if refused_a else sorted((c["locator"]["cell"], c.get("value")) for c in inv_a["cells"].values()
                                           if c["kind"] == "money")
    b_vals = None if refused_b else sorted((c["locator"]["cell"], c.get("value")) for c in inv_b["cells"].values()
                                           if c["kind"] == "money")
    disagree = a_vals is not None and b_vals is not None and a_vals != b_vals
    hit = bool(refused_a) or disagree
    _measured[cid] = {"format": "xls", "code_catches": hit, "why": {"A": refused_a, "B": refused_b,
                                                                     "engines_disagree": disagree},
                      "otherwise": otherwise}
    _save()
    assert hit == code_catches, _measured[cid]


# ---- legacy .doc (docexact; POI HWPF when built) ------------------------------------------------------------------

def doc_encrypted(data: bytes) -> bytes:
    from pg.core.cfb import CompoundFile
    cf = CompoundFile(data)
    wd = cf.stream("WordDocument")
    i = data.index(wd[:64])
    buf = bytearray(data)
    flags = struct.unpack_from("<H", buf, i + 0x0A)[0]
    struct.pack_into("<H", buf, i + 0x0A, flags | 0x0100)
    return bytes(buf)


def doc_ccp_text_off(data: bytes) -> bytes:
    from pg.core.cfb import CompoundFile
    wd = CompoundFile(data).stream("WordDocument")
    i = data.index(wd[:64])
    buf = bytearray(data)
    pos = i + 32
    csw = struct.unpack_from("<H", buf, pos)[0]
    pos += 2 + csw * 2 + 2                                      # rgLw starts after cslw
    ccp = struct.unpack_from("<i", buf, pos + 12)[0]
    struct.pack_into("<i", buf, pos + 12, ccp + 5)
    return bytes(buf)


def doc_digit_changed(data: bytes) -> bytes:
    for old in ("12,500.00".encode("utf-16-le"), b"12,500.00"):
        if old in data:
            return data.replace(old, old.replace(b"5", b"6", 1) if b"5" in old
                                else old.replace("5".encode("utf-16-le"), "6".encode("utf-16-le"), 1), 1)
    raise AssertionError("value not in the fixture")


DOC_CASES = [
    ("doc-password-protected", doc_encrypted, True, None),
    ("doc-header-length-wrong", doc_ccp_text_off, True, None),
    ("doc-one-digit-changed", doc_digit_changed, False,
     "both engines read the same bytes: the twin (PDF or Excel of the same records) or the step-5 tester catches it"),
]


@pytest.mark.parametrize("case", DOC_CASES, ids=[c[0] for c in DOC_CASES])
def test_doc_planted_error(case):
    cid, mutate, code_catches, otherwise = case
    clean = DOC.read_bytes()
    data = mutate(clean)
    assert data != clean
    inv, stats = read_doc(data, "x")
    why = [f["code"] + ": " + f["detail"] for f in inv["flags"] if f["code"] in ("excluded_row", "char_accounting_failed")]
    hit = bool(why) or not stats["char_check_passed"]
    _measured[cid] = {"format": "doc", "code_catches": hit, "why": {"B": why}, "otherwise": otherwise}
    _save()
    assert hit == code_catches, _measured[cid]
