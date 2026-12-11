"""Layer (b) of the extraction gate: reader A must equal reader B (04 §4.3).

1. Pair the records: by voucher number where printed, else by (date, amount, position). Records left over are
   paired by date and order, so a changed amount shows as "amount differs" rather than as two missing records.
2. Every amount, date, sign and control value must match exactly (as Decimals after scale, never as text).
3. Text may differ only in formatting (case, spaces, punctuation); a real wording difference is still a difference.
4. Independence: B must not use A's engine or A's recipe (`possibly_copied`).
5. A difference is never settled by picking a side. Each one carries what the file prints at A's cell and B's cell,
   so a third method or a person can decide from the source.

Also here: layer (c), the same comparison between reader A's readings of two formats of the same records (04 §4.4),
and the third method (04 §4.7), which reads the disputed spot of the file a third way.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter
from decimal import Decimal
from xml.etree import ElementTree

from pg.core import date_reading as dates, money, textdecode
from pg.recipes.reader_interpret import MONEY_FIELDS

TEXT_FIELDS = {"description", "label", "reference", "party"}
SKIP = {"record_id", "seq", "locator", "printed", "cells", "flags", "inventory_ids", "spans"}


def run(ext_a: dict, ext_b: dict, inv_a: dict | None, inv_b: dict | None) -> dict:
    """{"result": "pass" | "fail" | "not_run", "differences": [...], ...} for one file."""
    if ext_a["status"] != "extracted" or ext_b["status"] != "extracted":
        return {"result": "not_run", "reason": "both readers must extract the file", "differences": []}
    diffs = _independence(ext_a, ext_b)
    pairs, only_a, only_b = _pair(ext_a["records"], ext_b["records"])
    for a, b in pairs:
        diffs += _compare_records(a, b, inv_a, inv_b)
    diffs += [{"kind": "missing_in_b", "record_a": r["record_id"], "a": _show(r)} for r in only_a]
    diffs += [{"kind": "missing_in_a", "record_b": r["record_id"], "b": _show(r)} for r in only_b]
    diffs += _compare_controls(ext_a["controls"], ext_b["controls"])
    return {"result": "fail" if diffs else "pass", "records_a": len(ext_a["records"]),
            "records_b": len(ext_b["records"]), "pairs": len(pairs), "differences": diffs}


def _independence(ext_a, ext_b) -> list[dict]:
    engine = lambda x: x["reader"]["engine"].split(":", 1)[-1]  # "A:pdfplumber" -> "pdfplumber"
    out = []
    if engine(ext_a) == engine(ext_b):
        out.append({"kind": "possibly_copied", "detail": f"reader B uses reader A's engine: {engine(ext_a)}"})
    if ext_a["reader"]["recipe"] == ext_b["reader"]["recipe"]:
        out.append({"kind": "possibly_copied", "detail": f"reader B uses reader A's recipe: {ext_a['reader']['recipe']}"})
    return out


def _key(r: dict) -> tuple:
    if r.get("voucher_no"):
        return ("voucher", r.get("voucher_type"), r["voucher_no"])
    return ("line", r.get("date"), _money(r.get("amount")))


def _pair(recs_a: list[dict], recs_b: list[dict]) -> tuple[list, list, list]:
    """Exact key first (the n-th record with a key pairs with the n-th one in B), then leftovers by date and order."""
    def keyed(recs):
        seen, out = Counter(), {}
        for r in recs:
            k = _key(r)
            seen[k] += 1
            out[(*k, seen[k])] = r
        return out

    ka, kb = keyed(recs_a), keyed(recs_b)
    pairs = [(ka[k], kb[k]) for k in ka if k in kb]
    left_a = [r for k, r in ka.items() if k not in kb]
    left_b = [r for k, r in kb.items() if k not in ka]
    for a in list(left_a):
        b = next((b for b in left_b if b.get("date") == a.get("date")), None)
        if b is not None:
            pairs.append((a, b))
            left_a.remove(a)
            left_b.remove(b)
    pairs.sort(key=lambda p: p[0]["seq"])
    return pairs, left_a, left_b


def _compare_records(a, b, inv_a, inv_b) -> list[dict]:
    out = []
    for field in sorted((set(a) | set(b)) - SKIP):
        va, vb = a.get(field), b.get(field)
        if field in MONEY_FIELDS:
            same, kind = _same(va, vb), "value"
        elif field in TEXT_FIELDS:
            same, kind = _norm(va) == _norm(vb), "text"
        else:
            same, kind = va == vb, "value"
        if not same:
            out.append({"kind": kind, "record_a": a["record_id"], "record_b": b["record_id"], "field": field,
                        "a": va, "b": vb, "source": {"a": _source(a, field, inv_a), "b": _source(b, field, inv_b)}})
    return out


def _compare_controls(ca: dict, cb: dict) -> list[dict]:
    """Every control both readers keep (balances, group/account/section totals, daily balances, printed totals).
    Names starting with "_" are where-it-was notes (cells, period), not values."""
    out = []
    for k in sorted(set(ca) | set(cb)):
        if k.startswith("_") or k == "printed_totals":
            continue
        va, vb = ca.get(k), cb.get(k)
        if isinstance(va, dict) and isinstance(vb, dict) and "printed" in va and "printed" in vb:
            # a printed text control ({printed, locator}: a ledger's name) is compared by what it says; each engine
            # writes its own locator for the same cell (a paragraph id vs a table path), which is not a reading
            va, vb = va["printed"], vb["printed"]
        if not _same(va, vb):
            out.append({"kind": "control", "field": k, "a": ca.get(k), "b": cb.get(k)})
    ta, tb = ca.get("printed_totals", []), cb.get("printed_totals", [])
    if len(ta) != len(tb):
        out.append({"kind": "control", "field": "printed_totals", "a": len(ta), "b": len(tb)})
    for i, (x, y) in enumerate(zip(ta, tb)):
        for f in sorted(set(x["fields"]) | set(y["fields"])):
            if not _same(x["fields"].get(f), y["fields"].get(f)):
                out.append({"kind": "control", "field": f"total {i + 1} ({x['label']}) {f}",
                            "a": x["fields"].get(f), "b": y["fields"].get(f)})
    return out


def _same(a, b) -> bool:
    """Equal as values: numbers as exact Decimals (1.5 = 1.50), lists and dicts item by item, text as text."""
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, str) and isinstance(b, str):
        try:
            return Decimal(a) == Decimal(b)
        except ArithmeticError:
            return a == b
    return a == b


def _source(rec: dict, field: str, inv: dict | None) -> dict | None:
    """What the file prints at the cell this reader used (in/out columns feed the one signed amount)."""
    cells = rec.get("cells", {})
    cid = cells.get(field) or (cells.get("amount_in") or cells.get("amount_out") if field == "amount" else None)
    if not cid or inv is None or cid not in inv["cells"]:
        return None
    cell = inv["cells"][cid]
    column = next(f for f, c in cells.items() if c == cid)
    return {"cell": cid, "column": column, "locator": cell["locator"], "printed": cell["printed_text"]}


def _money(v) -> Decimal | None:
    return None if v is None else Decimal(v)


def _norm(v) -> str:
    return re.sub(r"[\W_]+", " ", (v or "").lower()).strip()


def _show(r: dict) -> dict:
    return {f: r.get(f) for f in ("date", "description", "amount", "balance") if f in r}


# ---- layer (c): twin formats must agree (04 §4.4) ----

def twins(ext_1: dict | None, ext_2: dict | None, inv_1: dict | None, inv_2: dict | None) -> dict:
    if ext_2 is None:
        return {"result": "n/a_single_format", "reason": "only one version of these records was sent", "differences": []}
    if ext_1["status"] != "extracted" or ext_2["status"] != "extracted":
        return {"result": "not_run", "reason": "both versions must be read", "differences": []}
    one, two = _overlap(ext_1["records"], ext_2["records"])
    pairs, only_1, only_2 = _pair(one, two)
    diffs = []
    for a, b in pairs:
        common = {k: v for k, v in a.items() if k in b or k in SKIP}
        diffs += _compare_records(common, {k: v for k, v in b.items() if k in a or k in SKIP}, inv_1, inv_2)
    diffs += [{"kind": "missing_in_twin", "record_a": r["record_id"], "a": _show(r)} for r in only_1]
    diffs += [{"kind": "missing_in_this_file", "record_b": r["record_id"], "b": _show(r)} for r in only_2]
    shared = {k: v for k, v in ext_1["controls"].items() if k in ext_2["controls"] and k != "printed_totals"}
    diffs += _compare_controls(shared, {k: ext_2["controls"][k] for k in shared})
    return {"result": "fail" if diffs else "pass", "records_compared": len(pairs),
            "period": _span(one), "differences": diffs}


def _overlap(recs_1: list[dict], recs_2: list[dict]) -> tuple[list, list]:
    """The records of both files inside the dates both cover (all of them when the records have no dates)."""
    d1 = [r["date"] for r in recs_1 if r.get("date")]
    d2 = [r["date"] for r in recs_2 if r.get("date")]
    if not d1 or not d2:
        return recs_1, recs_2
    lo, hi = max(min(d1), min(d2)), min(max(d1), max(d2))
    inside = lambda r: not r.get("date") or lo <= r["date"] <= hi
    return [r for r in recs_1 if inside(r)], [r for r in recs_2 if inside(r)]


def _span(recs: list[dict]) -> list[str] | None:
    d = sorted(r["date"] for r in recs if r.get("date"))
    return [d[0], d[-1]] if d else None


# ---- third method: read the disputed spot a third way (04 §4.7) ----

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def third_method(diff: dict, data: bytes, fmt: str) -> dict:
    """{"method", "read", "agrees_with": reading_1 | reading_2 | both | neither | different_spots | unreadable,
    "recommendation"}. When both readings took the same spot it is read once; when they took different spots,
    each spot is read, and a reading whose value is not at its own spot is the one that misread."""
    src = diff.get("source") or {}
    reads = {side: _read(src[side]["locator"], data, fmt) for side in ("a", "b") if src.get(side)}
    if not reads:
        return _result("none", {}, diff, "no cell behind this value: a person compares the page with both readings")
    if len(reads) == 2 and _same_spot(src["a"]["locator"], src["b"]["locator"]):
        reads = {"a": reads["a"], "b": reads["a"]}
    return _result(next(m for m, _ in reads.values()), {k: t for k, (_, t) in reads.items()}, diff)


def _read(loc: dict, data: bytes, fmt: str):
    try:
        return {"xlsx": _excel, "xlsm": _excel, "csv": _csv, "tsv": _csv, "txt": _csv, "docx": _word,
                "pdf": _pdf, "xml_tally": _xml, "xbrl": _xml, "ixbrl": _xml, "ofx": _xml}[fmt](data, loc)
    except (KeyError, IndexError, ValueError, OSError, ImportError, RuntimeError, AttributeError):
        return fmt, None


def _same_spot(l1: dict, l2: dict) -> bool:
    if "cell" in l1 or "cell" in l2:
        return (l1.get("sheet"), l1.get("cell")) == (l2.get("sheet"), l2.get("cell"))
    if "bbox" in l1 and "bbox" in l2:
        b1, b2 = [float(v) for v in l1["bbox"]], [float(v) for v in l2["bbox"]]  # float-ok: page geometry, not money
        return l1.get("page") == l2.get("page") and b1[0] < b2[2] and b2[0] < b1[2] and b1[1] < b2[3] and b2[1] < b1[3]
    return (l1.get("line"), l1.get("field")) == (l2.get("line"), l2.get("field")) and "path" not in l1


def _result(method: str, texts: dict, diff: dict, why: str | None = None) -> dict:
    field = diff.get("field", "")
    readable = {k: t for k, t in texts.items() if t is not None}
    if not readable:
        return {"method": method, "read": None, "agrees_with": "unreadable",
                "recommendation": {"choice": None, "strength": None, "why": why or "the third way could not read this spot"}}
    one = "a" in readable and _means(readable["a"], diff.get("a"), field)
    two = "b" in readable and _means(readable["b"], diff.get("b"), field)
    if len(readable) == 1 and len(texts) == 2:  # both took a spot, one could not be read: compare both with the other
        text = next(iter(readable.values()))
        one, two = _means(text, diff.get("a"), field), _means(text, diff.get("b"), field)
    elif len(texts) == 1 and (one or two):  # only one reading took a cell; the other found nothing at its own place
        return {"method": method, "read": {("reading_1" if k == "a" else "reading_2"): str(t) for k, t in readable.items()},
                "agrees_with": "different_spots", "recommendation": {"choice": None, "strength": None,
                "why": "only one reading took a cell here; a person decides which place is the field"}}
    shared = len(set(map(str, readable.values()))) == 1 and len(readable) == 2 or len(readable) == 1
    agrees = ("both" if shared else "different_spots") if one and two else \
        "reading_1" if one else "reading_2" if two else "neither"
    choice = {"reading_1": "reading_1", "reading_2": "reading_2"}.get(agrees)
    why = {"both": "the file's text fits both readings: a person decides",
           "different_spots": "each reading's value is at the place it took: a person decides which place is the field",
           "neither": "the file holds something else: both readings need a look"}.get(
        agrees, f"the file holds {next(iter(readable.values()))!r} at this spot")
    return {"method": method, "read": {("reading_1" if k == "a" else "reading_2"): str(t) for k, t in readable.items()},
            "agrees_with": agrees, "recommendation": {"choice": choice, "strength": "strong" if choice else None, "why": why}}


def _means(text: str, value, field: str) -> bool:
    """Could what the third way read be this reading's value? Money by size (the sign comes from the column),
    dates by any reading of the printed date, text after tidying."""
    if value is None:
        return not str(text).strip()
    if isinstance(value, (dict, list)):
        return False
    raw = str(text)
    if field in ("amount", "balance", "debit", "credit", "total", "value") or field.startswith("total "):
        found = []
        for token in re.findall(r"[(\-−]?[$€£₹]?\s?\d[\d,.]*\)?-?", raw):
            parsed = money.parse(token, None)
            if parsed is not None and parsed.value is not None:
                found.append(abs(parsed.value))
        if isinstance(text, (int, float, Decimal)):
            found.append(abs(Decimal(str(text))))
        return abs(Decimal(str(value))) in found
    if field in ("date", "transaction_date"):
        tokens = re.findall(r"[\w/.\-]+", raw)
        no_year = [tuple(int(x) for x in t.split("/")) for t in tokens if re.fullmatch(r"\d{1,2}/\d{1,2}", t)]
        month_day = (int(str(value)[5:7]), int(str(value)[8:10]))
        return any(str(value) == d.isoformat() for tok in tokens for d in dates.possible(tok)) or \
            any(month_day in (md, md[::-1]) for md in no_year)  # printed without a year (the year is the recipe's)
    norm = lambda v: re.sub(r"[\W_]+", " ", str(v).lower()).strip()
    return norm(value) in norm(raw) if norm(value) else False


def _excel(data: bytes, loc: dict):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    value = wb[loc["sheet"]][loc["cell"]].value
    return "openpyxl", "" if value is None else value.isoformat()[:10] if hasattr(value, "isoformat") else value


def _csv(data: bytes, loc: dict):
    text = textdecode.decode(data)[0]
    rows = list(csv.reader(io.StringIO(text), csv.Sniffer().sniff(text[:4096])))
    return "python csv", rows[loc["line"] - 1][loc["field"] - 1]


def _word(data: bytes, loc: dict):
    """The text of a body table cell ("tbl0/r4/c2") or body paragraph ("p7"), straight from document.xml."""
    if loc.get("part") != "body":
        raise ValueError("only the body is read the third way")
    root = ElementTree.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml"))
    el = root.find(W + "body")
    for step in loc["path"].split("/"):
        m = re.fullmatch(r"(tbl|p|r|c)(\d+)", step)
        tag = {"tbl": "tbl", "p": "p", "r": "tr", "c": "tc"}[m.group(1)]
        el = el.findall(W + tag)[int(m.group(2))]
    deleted = {id(t) for d in el.iter(W + "del") for t in d.iter(W + "t")}
    return "document xml", "".join(t.text or "" for t in el.iter(W + "t") if id(t) not in deleted)


def _xml(data: bytes, loc: dict):
    """The element (or attribute) at the locator's path, found by plain XPath on the hardened parse: neither reading
    engine's mapping code is used. Each step "name[n]" is matched by its name as written in the file."""
    from pg.parsers.xmlsafe import parse
    root, _ = parse(data)                 # OFX 1.x (SGML) is not XML: ValueError / XMLSyntaxError -> unreadable
    path, tail = loc["xpath"], None
    if path.endswith("/name()") or path.rsplit("/", 1)[-1].startswith("@"):
        path, tail = path.rsplit("/", 1)
    steps = []
    for step in path.strip("/").split("/"):
        m = re.fullmatch(r"([^\[\]]+)\[(\d+)\]", step)
        steps.append(f"*[name()='{m.group(1)}'][{m.group(2)}]")
    found = root.getroottree().xpath("/" + "/".join(steps))
    if len(found) != 1:
        raise ValueError("the path does not name exactly one element")
    el = found[0]
    if tail == "name()":
        return "xpath", el.xpath("name()")
    if tail:
        return "xpath", el.get(tail[1:]) or ""
    return "xpath", "".join(el.itertext()).strip()


def _pdf(data: bytes, loc: dict):
    """OCR of the spot: the cell's box on a 300 dpi picture of its page, with a little margin."""
    import pypdfium2 as pdfium
    import pytesseract
    if "bbox" not in loc:
        raise ValueError("no box for this spot")
    pdf = pdfium.PdfDocument(data)
    try:
        image = pdf[loc["page"] - 1].render(scale=300 / 72).to_pil()
    finally:
        pdf.close()
    k = 300 / 72
    x0, y0, x1, y1 = (float(v) for v in loc["bbox"])  # float-ok: page geometry, not money
    crop = image.crop((max(0, (x0 - 3) * k), max(0, (y0 - 3) * k), (x1 + 3) * k, (y1 + 3) * k))
    return "page picture + OCR", pytesseract.image_to_string(crop, config="--psm 7").strip()
