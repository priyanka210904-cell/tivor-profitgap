"""Golden suites for the readers added in task 12-13 (06-TESTING §5.4, §7.3; 04 §5.4-§5.6; X-XML-1, X-OFX-2, X-XLS-1,
X-DOC-1): every value both engines read is compared with an answer key written independently of the readers.

Pass bar (CLAUDE.md §9.2 item 112 and 04 §5): 0 wrong values, every money value used or skipped with a reason, both
engines agree, hostile files refused. Known differences are listed by name with the reason; anything else fails.
Results are written to development-and-testing/test-results/formats_golden.json for the Phase 4 accuracy report.
"""

from __future__ import annotations

import hashlib
import os
import json
import os
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from pg.checks.layer_b import _read as third_look
from pg.docread import poi_jar, run as docread_run
from pg.docread.docexact import Doc, read_doc
from pg.intake.fingerprint import detect_format
from pg.parsers import PROBE_CTX, read_structured_a
from pg.parsers.xls_a import inventory_xls
from pg.parsers_b import read_structured_b
from pg.parsers_b.xlsx_b import inventory_xlsx as calamine_inventory

ROOT = Path(__file__).resolve().parents[3]
XML = ROOT / "development-and-testing/prototypes/exact/csv-xml"
TALLY = ROOT / "development-and-testing/testdata/synthetic/tally"
XLS = ROOT / "development-and-testing/testdata/synthetic/xls"
EXCEL = ROOT / "development-and-testing/prototypes/exact/excel/fixtures"
WORD = ROOT / "development-and-testing/prototypes/exact/word/fixtures"
RESULTS = ROOT / "development-and-testing/test-results/formats_golden.json"
_results: dict = {}


def _save(name: str, value) -> None:
    _results[name] = value
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
    RESULTS.write_text(json.dumps({**old, **_results}, indent=1, sort_keys=True))


def both(path: Path, fmt: str, currency: str = "USD"):
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    country = "IN" if currency == "INR" else "US"
    ctx = {**PROBE_CTX, "format": fmt, "currency": currency, "file_sha256": sha, "job_id": "job", "file_id": "file",
           "doc": "file", "locale": {"country": country, "decimal": ".", "grouping": "2-2-3" if country == "IN" else "3-3",
                                     "date_order": "DMY" if country == "IN" else "MDY",
                                     "fy_start": "04-01" if country == "IN" else "01-01"}}
    return data, read_structured_a(data, fmt, sha, ctx), read_structured_b(data, fmt, sha, ctx)


def same(a, b) -> bool:
    return a is not None and b is not None and Decimal(str(a)) == Decimal(str(b))


# ---- OFX / QFX (X-OFX-2) ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,currency", [("22_bank_ofx1_sgml.ofx", "USD"), ("23_bank_qfx2_xml.qfx", "EUR")])
def test_ofx_every_transaction_matches_the_key(name, currency):
    key = json.loads((XML / "fixtures_key" / f"{name}.json").read_text(encoding="utf-8"))
    _, (_, ext_a), (_, ext_b) = both(XML / "fixtures" / name, "ofx", currency)
    out = {}
    for role, ext in (("A", ext_a), ("B", ext_b)):
        assert ext["status"] == "extracted", ext["flags"][:2]
        recs = ext["records"]
        assert len(recs) == len(key["transactions"])
        wrong = [i for i, (r, k) in enumerate(zip(recs, key["transactions"]))
                 if not same(r["amount"], k["amount"]) or r["date"] != k["date_printed"]
                 or r["reference"] != k["fitid"] or r["description"] != k["name"] or r["type"] != k["trntype"]]
        if "ledger_balance" in key:
            assert same(ext["controls"]["closing_balance"], key["ledger_balance"])
        assert ext["coverage"]["money_tokens"] == ext["coverage"]["money_tokens_assigned"]
        assert wrong == []
        out[role] = {"values": 5 * len(recs), "wrong": 0}
    assert [(r["amount"], r["date"], r["reference"]) for r in ext_a["records"]] == \
        [(r["amount"], r["date"], r["reference"]) for r in ext_b["records"]]
    if "duplicate_fitid" in key.get("expect_flags", []):
        assert any("voucher_duplicate" in r["flags"] for r in ext_a["records"])
        assert any("voucher_duplicate" in r["flags"] for r in ext_b["records"])
    _save(f"ofx/{name}", out)


# ---- Tally XML (X-XML-1) ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["tally_daybook_fy2024.xml", "tally_utf16_small.xml"])
def test_tally_every_ledger_entry_matches_the_key(name):
    key = json.loads((TALLY / f"{name}.key.json").read_text(encoding="utf-8"))
    _, (_, ext_a), (_, ext_b) = both(TALLY / name, "xml_tally", "INR")
    want = Counter((e["voucher_number"], e["ledger"], Decimal(e["amount"]), e["date"]) for e in key["entries"])
    out = {}
    for role, ext in (("A", ext_a), ("B", ext_b)):
        assert ext["status"] == "extracted", ext["flags"][:2]
        got = Counter((r["num"], r["account"], Decimal(r["amount"]), r["date"]) for r in ext["records"])
        assert got == want, f"{role}: missing {list((want - got).items())[:3]}, extra {list((got - want).items())[:3]}"
        out[role] = {"entries": sum(want.values()), "wrong": 0}
    if isinstance(key.get("cancelled"), int) and key["cancelled"]:
        assert any(f["code"] == "cancelled_voucher" for f in ext_a["flags"])
    _save(f"tally/{name}", out)


# ---- XBRL and inline XBRL (X-XML-1) -------------------------------------------------------------------------------

@pytest.mark.parametrize("name,fmt", [("24_xbrl_instance.xml", "xbrl"), ("25_ixbrl.htm", "ixbrl")])
def test_xbrl_every_key_fact_matches(name, fmt):
    key = json.loads((XML / "fixtures_key" / f"{name}.json").read_text(encoding="utf-8"))
    _, (_, ext_a), (_, ext_b) = both(XML / "fixtures" / name, fmt)
    out = {}
    for role, ext in (("A", ext_a), ("B", ext_b)):
        assert ext["status"] == "extracted"
        facts = [(r["label"], r["context"], r["value"]) for r in ext["records"]]
        wrong = [k for k in key["facts"] if not any(c == k["concept"] and ctx == k["context"] and same(v, k["value"])
                                                    for c, ctx, v in facts)]
        assert wrong == [], f"{role}: {wrong}"
        out[role] = {"facts": len(key["facts"]), "wrong": 0}
    assert sorted(str((r["label"], r["context"], r["value"])) for r in ext_a["records"]) == \
        sorted(str((r["label"], r["context"], r["value"])) for r in ext_b["records"])
    if "inconsistent_duplicate" in key.get("expect_flags", []):
        for ext in (ext_a, ext_b):
            assert any("voucher_duplicate" in r["flags"] for r in ext["records"])
    if "nil_fact" in key.get("expect_flags", []):
        for ext in (ext_a, ext_b):
            assert any(s.get("reason") == "nil_fact" for s in ext["coverage"]["skipped"])
    _save(f"xbrl/{name}", out)


@pytest.mark.parametrize("name", ["26_xml_entity_bomb.xml", "27_xml_xxe.xml"])
@pytest.mark.parametrize("fmt", ["xbrl", "xml_tally", "ofx"])
def test_hostile_xml_is_refused_by_both_engines(name, fmt):
    _, (inv_a, ext_a), (inv_b, ext_b) = both(XML / "fixtures" / name, fmt)
    for inv, ext in ((inv_a, ext_a), (inv_b, ext_b)):
        assert inv is None and ext["status"] == "cannot_extract" and not ext["records"]


def test_third_look_reads_every_structured_value_at_its_path():
    """The third method (pg.checks.layer_b._xml) re-reads every cell of engine A by plain XPath."""
    out = {}
    for path, fmt in ((XML / "fixtures/23_bank_qfx2_xml.qfx", "ofx"), (XML / "fixtures/24_xbrl_instance.xml", "xbrl"),
                      (XML / "fixtures/25_ixbrl.htm", "ixbrl"), (TALLY / "tally_daybook_fy2024.xml", "xml_tally")):
        data, (inv, _), _ = both(path, fmt)
        bad = [c["id"] for c in inv["cells"].values() if third_look(c["locator"], data, fmt)[1] != c["printed_text"]]
        assert bad == [], f"{path.name}: {bad[:5]}"
        out[path.name] = len(inv["cells"])
    _save("third_look/xml_cells", out)


# ---- Legacy .xls (X-XLS-1) ----------------------------------------------------------------------------------------

B_KNOWN: dict = {}  # engine B (calamine) differences, each listed with its reason. The three it had (a 1904 day 0
# shown as a time, the phantom 29 Feb 1900 shown as 28 Feb, an error cell dropped) are read from the stored BIFF
# records by engine B itself since 2026-11-30 (pg.parsers_b.xlsx_b._biff_facts)


def _xls_wrong(path: Path, inv: dict) -> list:
    key = json.loads(Path(str(path) + ".key.json").read_text(encoding="utf-8"))["cells"]
    got = {f"{c['locator']['sheet']}!{c['locator']['cell']}": c for c in inv["cells"].values()}
    wrong = []
    for where, k in key.items():
        c = got.get(where)
        if "absent" in k:
            if c is not None:
                wrong.append(where)
        elif c is None:
            wrong.append(where)
        elif "value15" in k and not same(c.get("value"), k["value15"]):
            wrong.append(where)
        elif "date" in k and k["date"] not in ((c.get("value") or "") + " " + c["printed_text"]):
            wrong.append(where)
        elif "text" in k and c["printed_text"] != k["text"]:
            wrong.append(where)
        elif "error" in k and k["error"] not in c["printed_text"]:
            wrong.append(where)
    return wrong


def test_xls_engine_a_reads_every_cell_exactly():
    files = sorted(XLS.glob("f*.xls"))
    assert len(files) == 20
    total = 0
    for path in files:
        data = path.read_bytes()
        inv = inventory_xls(data, hashlib.sha256(data).hexdigest())
        assert _xls_wrong(path, inv) == [], path.name
        key = json.loads(Path(str(path) + ".key.json").read_text(encoding="utf-8"))["cells"]
        total += len(key)
        printed = {w: k["printed"] for w, k in key.items() if k.get("printed")}
        got = {f"{c['locator']['sheet']}!{c['locator']['cell']}": c["printed_text"] for c in inv["cells"].values()}
        assert {w: got.get(w) for w in printed} == printed, path.name   # printed exactly as the number format shows
    _save("xls/engine_a", {"files": len(files), "cells": total, "wrong": 0})


def test_xls_engine_b_differs_only_where_listed():
    out = []
    for path in sorted(XLS.glob("f*.xls")):
        data = path.read_bytes()
        wrong = _xls_wrong(path, calamine_inventory(data, hashlib.sha256(data).hexdigest()))
        assert set((path.name, w) for w in wrong) <= set(B_KNOWN), (path.name, wrong)
        out += [f"{path.name} {w}" for w in wrong]
    _save("xls/engine_b_known_differences", out)


def test_xls_real_legacy_file_matches_expected():
    data = (EXCEL / "f21_legacy.xls").read_bytes()
    inv = inventory_xls(data, "x")
    cells = {c["locator"]["cell"]: c for c in inv["cells"].values()}
    assert cells["C2"]["printed_text"] == "22,982.40" and cells["C2"]["value"] == "22982.4"
    assert "stored_vs_printed_mismatch" in cells["C3"]["flags"]
    assert "number_as_text" in cells["C4"]["flags"]
    assert any(f["code"] == "stale_formula" for f in inv["flags"])


# ---- Legacy .doc read directly (X-DOC-1; CLAUDE.md §9.2 item 112) --------------------------------------------------

PRODUCER_LOSS = {  # the fixture maker lost these values when it WROTE the .doc; the bytes do not hold them
    ("doc", "f03_fields"): ["9,999.00"],          # LibreOffice recalculated the stale field result to 0
    ("doc_textutil", "f08_headers_footnotes"): ["1,00,000.00", "2,34,567.89", "3,456.00"],  # textutil drops them
    ("doc_textutil", "f09_numbering"): ["7", "9"],                     # textutil writes bullets, not numbers
}


@pytest.mark.parametrize("producer", ["doc", "doc_textutil"])
def test_doc_docexact_reads_every_printed_value(producer):
    out = {"files": 0, "values": 0, "wrong": 0, "producer_losses": 0}
    for path in sorted((WORD / producer).glob("f*.doc")):
        key = json.loads((WORD / f"{path.stem}.truth.json").read_text(encoding="utf-8"))
        data = path.read_bytes()
        inv, stats = read_doc(data, "x")
        assert stats["char_check_passed"], (path.name, stats)          # every character accounted for exactly once
        texts = [c["printed_text"] for c in inv["cells"].values()]
        joined = "\n".join(texts)
        lost = PRODUCER_LOSS.get((producer, path.stem), [])
        stored = Doc(data).text
        for value in lost:
            assert value not in stored, f"{path.name}: {value} IS in the file, so it is not a producer loss"
        missing = [p for p in key["printed"] if not (p in texts or p in joined) and p not in lost]
        assert missing == [], (path.name, missing)
        assert [p for p in key.get("not_printed", []) if p in texts] == [], path.name
        assert all(d in joined for d in key.get("dates", [])), path.name
        out["files"] += 1
        out["values"] += len(key["printed"]) - len(lost)
        out["producer_losses"] += len(lost)
    _save(f"doc/{producer}", out)


def test_off_a_posix_host_the_doc_sandbox_refuses_and_never_reads_without_its_limits(monkeypatch):
    """The sandbox's limits (setsid, rlimits) exist only on POSIX; on any other host the file is not read (an honest
    "cannot extract" with the reason), never read in-process or without limits (CLAUDE.md §9.2 item 112)."""
    import pg.docread as docread
    monkeypatch.setattr(docread, "_posix", lambda: False)
    data = sorted((WORD / "doc").glob("f*.doc"))[0].read_bytes()
    r = docread_run("docexact", data)
    assert r["inventory"]["cells"] == {} and "Linux server" in r["error"]
    assert r["run"]["sandbox_level"] == "none" and r["run"]["char_check_passed"] is False


@pytest.mark.skipif(os.name != "posix", reason="the .doc sandbox runs only on Linux: runs in CI or Codespaces")
def test_doc_sandboxed_run_equals_in_process_read_and_records_the_run():
    out = []
    for path in sorted((WORD / "doc").glob("f*.doc"))[:5]:
        data = path.read_bytes()
        r = docread_run("docexact", data)
        direct, stats = read_doc(data, r["run"]["input_sha256"])
        assert [(c["printed_text"], c["flags"]) for c in r["inventory"]["cells"].values()] == \
            [(c["printed_text"], c["flags"]) for c in direct["cells"].values()]
        assert r["run"]["char_check_passed"] and r["run"]["chars_total"] == stats["chars_total"]
        assert r["run"]["role"] == "second" and r["run"]["input_sha256"] == hashlib.sha256(data).hexdigest()
        out.append(r["run"]["sandbox_level"])
    _save("doc/sandbox_levels", sorted(set(out)))


def test_doc_engine_a_poi_hwpf():
    if poi_jar() is None:
        pytest.skip("BLOCKED: Apache POI HWPF jar not built in this environment (no package index); the docread "
                    "image builds it from services/docread/poi")
    for path in sorted((WORD / "doc").glob("f*.doc")):
        data = path.read_bytes()
        a = docread_run("poi_hwpf", data)["inventory"]
        b, _ = read_doc(data, "x")
        assert sorted(c["printed_text"] for c in a["cells"].values()) == \
            sorted(c["printed_text"] for c in b["cells"].values()), path.name


# ---- detection by content ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path,fmt", [
    (XML / "fixtures/22_bank_ofx1_sgml.ofx", "ofx"), (XML / "fixtures/23_bank_qfx2_xml.qfx", "ofx"),
    (XML / "fixtures/24_xbrl_instance.xml", "xbrl"), (XML / "fixtures/25_ixbrl.htm", "ixbrl"),
    (TALLY / "tally_daybook_fy2024.xml", "xml_tally"), (TALLY / "tally_utf16_small.xml", "xml_tally"),
    (XLS / "f01_stale_cache.xls", "xls"), (EXCEL / "f21_legacy.xls", "xls"),
    (WORD / "doc/f01_tracked_changes.doc", "doc"),
])
def test_format_is_detected_by_content_not_name(path, fmt):
    assert detect_format(path.read_bytes(), "renamed.bin") == fmt


# ---- the step-5 code layers on the structured readings ------------------------------------------------------------

@pytest.mark.parametrize("path,fmt,currency", [
    (XML / "fixtures/22_bank_ofx1_sgml.ofx", "ofx", "USD"), (XML / "fixtures/23_bank_qfx2_xml.qfx", "ofx", "EUR"),
    (XML / "fixtures/24_xbrl_instance.xml", "xbrl", "USD"), (XML / "fixtures/25_ixbrl.htm", "ixbrl", "USD"),
    (TALLY / "tally_daybook_fy2024.xml", "xml_tally", "INR"), (TALLY / "tally_utf16_small.xml", "xml_tally", "INR"),
])
def test_layers_a_and_b_run_on_structured_readings(path, fmt, currency):
    """Every value is at its cell (A-12 / pg.core.locator), the two readings are independent and agree (layer b);
    layer (a) runs. What layer (a) cannot prove from one file is recorded, not hidden."""
    from pg.checks import layer_a, layer_b
    from pg.core.locator import check_records
    _, (inv_a, ext_a), (inv_b, ext_b) = both(path, fmt, currency)
    assert check_records(ext_a, inv_a) == [] and check_records(ext_b, inv_b) == []
    b = layer_b.run(ext_a, ext_b, inv_a, inv_b)
    assert b["result"] == "pass", b["differences"][:3]
    a = layer_a.run(ext_a, inv_a)
    assert a["result"] in ("pass", "fail")
    failed = sorted(c["check_id"] for c in a["checks"] if c["passed"] is False)
    _save(f"layer_a/{path.name}", {"result": a["result"], "failed_checks": failed})
