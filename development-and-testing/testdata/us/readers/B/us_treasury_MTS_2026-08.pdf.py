"""Recipe: Monthly Treasury Statement (Aug 2026) -> Table 1 and Table 3 cells (government_tables).
Reads span positions with pymupdf; superscript footnote markers (small font) are separated from values.
Usage: python us_treasury_MTS_2026-08.pdf.py [out.json] [--no-checks]
"""
import json, re, sys, os
import pymupdf

SRC = "/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/us_treasury_MTS_2026-08.pdf"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "us_treasury_MTS_2026-08.pdf.json")

NUM_RE = re.compile(r"^-?\(?[\d,]+\)?$")
NOTX_RE = re.compile(r"^\.{3,}$")
FOOT_RE = re.compile(r"^\d+\s+[A-Z]")
SCALE = {"[$ millions]": ("millions", 100_000_000), "[$ thousands]": ("thousands", 100_000),
         "[$ billions]": ("billions", 100_000_000_000)}


def spans_of(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["text"].strip():
                    out.append(dict(text=s["text"], size=s["size"], bbox=s["bbox"], font=s["font"]))
    return out


def to_cents(txt, mult):
    t = txt.strip()
    neg = t.startswith("-") or (t.startswith("(") and t.endswith(")"))
    v = int(t.strip("-()").replace(",", ""))
    return (-v if neg else v) * mult


def find_table(doc, prefix):
    for pno, page in enumerate(doc):
        for s in spans_of(page):
            if s["text"].strip().startswith(prefix) and s["size"] >= 8.5:
                return pno, s
    raise RuntimeError("table not found: " + prefix)


def extract_table(doc, name, next_title_prefix, flags):
    pno, title = find_table(doc, name + ".")
    page = doc[pno]
    sp = spans_of(page)
    y_top = title["bbox"][1]
    # bottom: next table title on same page, else page bottom
    y_bot = page.rect.height
    for s in sp:
        if next_title_prefix and s["text"].strip().startswith(next_title_prefix) and s["size"] >= 8.5 and s["bbox"][1] > y_top:
            y_bot = min(y_bot, s["bbox"][1])
    region = [s for s in sp if s["bbox"][1] >= y_top - 0.5 and s["bbox"][3] <= y_bot + 0.5]
    # scale
    scale_name, mult = None, None
    for s in region:
        if s["text"].strip() in SCALE:
            scale_name, mult = SCALE[s["text"].strip()]
            scale_box = s["bbox"]
            break
    if mult is None:
        raise RuntimeError("no scale on " + name)
    # header region: bold spans between scale line and first data row (first left-margin label)
    labels_x = min(s["bbox"][0] for s in region)
    body_spans = [s for s in region if s["bbox"][1] > scale_box[1] + 0.5 and s is not title]
    # first label row = first span starting at the left margin below the header
    head_candidates = [s for s in body_spans if s["bbox"][0] > labels_x + 30 and "Bold" in s["font"]
                       and not NUM_RE.match(s["text"].strip())]
    left_rows = sorted([s for s in body_spans if abs(s["bbox"][0] - labels_x) < 1], key=lambda s: s["bbox"][1])
    first_data_y = left_rows[0]["bbox"][1]
    header_spans = [s for s in head_candidates if s["bbox"][3] <= first_data_y + 0.5]
    # label header = leftmost header span (Period / Classification)
    header_spans.sort(key=lambda s: s["bbox"][0])
    label_hdr = header_spans[0]
    col_spans = [s for s in header_spans if s is not label_hdr]
    # cluster header spans into columns by horizontal overlap of centers
    cols = []
    for s in sorted(col_spans, key=lambda s: (s["bbox"][0] + s["bbox"][2]) / 2):
        cx = (s["bbox"][0] + s["bbox"][2]) / 2
        if cols and abs(cols[-1]["cx"] - cx) < 25:
            cols[-1]["spans"].append(s)
            xs = [(t["bbox"][0] + t["bbox"][2]) / 2 for t in cols[-1]["spans"]]
            cols[-1]["cx"] = sum(xs) / len(xs)
        else:
            cols.append({"cx": cx, "spans": [s]})
    for c in cols:
        c["name"] = " | ".join(t["text"].strip() for t in sorted(c["spans"], key=lambda t: t["bbox"][1]))
    # body rows
    data = [s for s in body_spans if s["bbox"][1] >= first_data_y - 0.5]
    # stop at first footnote / note line
    stop_y = y_bot
    for s in data:
        t = s["text"].strip()
        if s["size"] >= 6.5 and (t.startswith("Note:") or (FOOT_RE.match(t) and abs(s["bbox"][0] - labels_x) < 40)
                                  or (re.match(r"^\d+$", t) and s["bbox"][0] < labels_x + 15)):
            stop_y = min(stop_y, s["bbox"][1])
    data = [s for s in data if s["bbox"][1] < stop_y - 0.5]
    footnote_marks = [s for s in data if s["size"] < 6.0]
    data = [s for s in data if s["size"] >= 6.0]
    # group by row centre
    rows = []
    for s in sorted(data, key=lambda s: (s["bbox"][1] + s["bbox"][3]) / 2):
        cy = (s["bbox"][1] + s["bbox"][3]) / 2
        if rows and abs(rows[-1]["cy"] - cy) < 3:
            rows[-1]["spans"].append(s)
        else:
            rows.append({"cy": cy, "spans": [s]})
    records, stack, notx = [], [], 0
    col_x = [c["cx"] for c in cols]
    for r in rows:
        label_spans = [s for s in r["spans"] if not (NUM_RE.match(s["text"].strip()) or NOTX_RE.match(s["text"].strip()))]
        val_spans = [s for s in r["spans"] if s not in label_spans]
        raw = "".join(s["text"] for s in sorted(label_spans, key=lambda s: s["bbox"][0]))
        indent = len(raw) - len(raw.lstrip(" "))
        label = raw.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parents = [p[1] for p in stack]
        stack.append((indent, label))
        bold = any("Bold" in s["font"] for s in label_spans)
        for v in val_spans:
            vx = (v["bbox"][0] + v["bbox"][2]) / 2
            ci = min(range(len(cols)), key=lambda i: abs(col_x[i] - vx))
            if abs(col_x[ci] - vx) > 45:
                flags.append({"code": "unassigned_value", "detail": f"{name} row '{label}' value {v['text']} at x={vx:.0f}"})
                continue
            t = v["text"].strip()
            if NOTX_RE.match(t):
                notx += 1
                continue
            # footnote marker attached just left of this value?
            fn = [m["text"].strip() for m in footnote_marks
                  if abs(((m["bbox"][1] + m["bbox"][3]) / 2) - r["cy"]) < 5 and -1.5 <= v["bbox"][0] - m["bbox"][2] < 4]
            rec = {"table": name, "line_label": label, "line_number": None, "column": cols[ci]["name"],
                   "value_cents": to_cents(t, mult), "page": pno + 1,
                   "path": " > ".join(parents + [label]), "printed": t, "bold": bold}
            if fn:
                rec["footnote"] = fn[0]
            records.append(rec)
    for m in footnote_marks:
        flags.append({"code": "footnote_marker", "detail": f"{name}: superscript footnote '{m['text'].strip()}' at y={m['bbox'][1]:.0f} kept separate from the value (not part of the amount)"})
    if notx:
        flags.append({"code": "no_transactions_cells", "detail": f"{name}: {notx} cells printed '......' (No Transactions) - not recorded as numbers"})
    title_txt = title["text"].strip()
    return records, scale_name, [c["name"] for c in cols], title_txt


def main():
    out = OUT
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if args:
        out = args[0]
    doc = pymupdf.open(SRC)
    flags = []
    r1, s1, c1, t1 = extract_table(doc, "Table 1", "Table 2.", flags)
    r3, s3, c3, t3 = extract_table(doc, "Table 3", "Table 4.", flags)
    records = r1 + r3
    scale = s1 if s1 == s3 else "mixed"

    def get(tbl, path, col):
        m = [r["value_cents"] for r in records if r["table"] == tbl and r["path"] == path and r["column"] == col]
        return m[0] if len(m) == 1 else None

    controls = {"Table 1": {}, "Table 3": {}}
    for fy in ("FY 2025", "FY 2026"):
        controls["Table 1"][fy + " Year-to-Date"] = {c: get("Table 1", f"{fy} > Year-to-Date", c) for c in c1}
    for lab in ("Budget Receipts > Total Receipts", "Budget Receipts > Total Receipts > (On-Budget)",
                "Budget Receipts > Total Receipts > (Off-Budget)", "Budget Outlays > Total Outlays",
                "Budget Outlays > Total Outlays > (On-Budget)", "Budget Outlays > Total Outlays > (Off-Budget)",
                "Budget Outlays > Surplus (+) or Deficit (-)", "Budget Outlays > Surplus (+) or Deficit (-) > (On-Budget)",
                "Budget Outlays > Surplus (+) or Deficit (-) > (Off-Budget)"):
        controls["Table 3"][lab] = {c: get("Table 3", lab, c) for c in c3}

    result = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "government_tables",
              "scale_printed": scale, "tables": {"Table 1": {"title": t1, "columns": c1, "scale": s1},
                                                 "Table 3": {"title": t3, "columns": c3, "scale": s3}},
              "records": records, "controls": controls, "flags": flags}
    if "--no-checks" not in sys.argv:
        result["checks"] = run_checks(records, c1, c3, result["flags"])
    with open(out, "w") as f:
        json.dump(result, f, indent=1)
    print(out, len(records), "records")


def run_checks(records, c1, c3, flags):
    TOL = 2 * 100_000_000  # $2 million rounding ("Details may not add to totals due to rounding")
    checks = []

    def chk(name, computed, printed):
        if computed is None or printed is None:
            checks.append({"check": name, "status": "skipped"}); return
        diff = computed - printed
        st = "ties" if diff == 0 else ("rounding" if abs(diff) <= TOL else "FAIL")
        checks.append({"check": name, "computed_cents": computed, "printed_cents": printed, "diff_cents": diff, "status": st})
        if st == "FAIL":
            flags.append({"code": "identity_break", "detail": f"{name}: computed {computed} vs printed {printed} (diff {diff} cents)"})

    t1 = [r for r in records if r["table"] == "Table 1"]
    rec, out_, dfc = c1
    rows = {}
    for r in t1:
        rows.setdefault(r["path"], {})[r["column"]] = r["value_cents"]
    for path, v in rows.items():
        if all(c in v for c in c1):
            chk(f"T1 {path}: Outlays - Receipts = Deficit", v[out_] - v[rec], v[dfc])
    for fy in ("FY 2025", "FY 2026"):
        months = [p for p in rows if p.startswith(fy + " > ") and not p.endswith("Year-to-Date")]
        for c in c1:
            chk(f"T1 {fy} sum of months = Year-to-Date [{c}]",
                sum(rows[p].get(c, 0) for p in months), rows.get(f"{fy} > Year-to-Date", {}).get(c))
    t3 = [r for r in records if r["table"] == "Table 3"]
    by = {}
    for r in t3:
        by.setdefault(r["path"], {})[r["column"]] = r["value_cents"]
    for c in c3:
        rec_items = [p for p in by if p.startswith("Budget Receipts > ") and "Total Receipts" not in p]
        chk(f"T3 sum receipt lines = Total Receipts [{c}]", sum(by[p].get(c, 0) for p in rec_items),
            by.get("Budget Receipts > Total Receipts", {}).get(c))
        out_items = [p for p in by if p.startswith("Budget Outlays > ") and "Total Outlays" not in p and "Surplus" not in p]
        chk(f"T3 sum outlay lines = Total Outlays [{c}]", sum(by[p].get(c, 0) for p in out_items),
            by.get("Budget Outlays > Total Outlays", {}).get(c))
        for tot in ("Budget Receipts > Total Receipts", "Budget Outlays > Total Outlays"):
            chk(f"T3 {tot}: On + Off = Total [{c}]",
                by.get(tot + " > (On-Budget)", {}).get(c, 0) + by.get(tot + " > (Off-Budget)", {}).get(c, 0)
                if (tot + " > (On-Budget)") in by else None, by.get(tot, {}).get(c))
        sp = "Budget Outlays > Surplus (+) or Deficit (-)"
        for suf in ("", " > (On-Budget)", " > (Off-Budget)"):
            R = by.get("Budget Receipts > Total Receipts" + suf, {}).get(c)
            O = by.get("Budget Outlays > Total Outlays" + suf, {}).get(c)
            chk(f"T3 Receipts - Outlays = Surplus{suf} [{c}]", (R - O) if R is not None and O is not None else None,
                by.get(sp + suf, {}).get(c))
        chk(f"T3 Employment Off-Budget line = (Off-Budget) receipts [{c}]",
            by.get("Budget Receipts > Social Insurance and Retirement Receipts: > Employment and General Retirement (Off-Budget)", {}).get(c),
            by.get("Budget Receipts > Total Receipts > (Off-Budget)", {}).get(c))
    # cross-table: T1 FY2026 August / YTD vs T3 This Month / FYTD
    t1a = rows.get("FY 2026 > August", {}); t1y = rows.get("FY 2026 > Year-to-Date", {})
    t3c = c3[0], c3[1]
    chk("X T1 Aug-2026 Receipts = T3 Total Receipts This Month", t1a.get(rec), by["Budget Receipts > Total Receipts"].get(t3c[0]))
    chk("X T1 Aug-2026 Outlays = T3 Total Outlays This Month", t1a.get(out_), by["Budget Outlays > Total Outlays"].get(t3c[0]))
    chk("X T1 Aug-2026 Deficit = -T3 Surplus This Month", t1a.get(dfc), -by["Budget Outlays > Surplus (+) or Deficit (-)"][t3c[0]])
    chk("X T1 FY2026 YTD Receipts = T3 Total Receipts FYTD", t1y.get(rec), by["Budget Receipts > Total Receipts"].get(t3c[1]))
    chk("X T1 FY2026 YTD Outlays = T3 Total Outlays FYTD", t1y.get(out_), by["Budget Outlays > Total Outlays"].get(t3c[1]))
    chk("X T1 FY2026 YTD Deficit = -T3 Surplus FYTD", t1y.get(dfc), -by["Budget Outlays > Surplus (+) or Deficit (-)"][t3c[1]])
    chk("X T1 FY2025 YTD+Aug... (T1 FY2025 Oct-Aug receipts = T3 Comparable Prior Period receipts)",
        sum(rows[p].get(rec, 0) for p in rows if p.startswith("FY 2025 > ") and p.split(" > ")[1] not in ("September", "Year-to-Date")),
        by["Budget Receipts > Total Receipts"].get(c3[2]))
    chk("X T1 FY2025 Oct-Aug outlays = T3 Comparable Prior Period outlays",
        sum(rows[p].get(out_, 0) for p in rows if p.startswith("FY 2025 > ") and p.split(" > ")[1] not in ("September", "Year-to-Date")),
        by["Budget Outlays > Total Outlays"].get(c3[2]))
    return checks


if __name__ == "__main__":
    main()
