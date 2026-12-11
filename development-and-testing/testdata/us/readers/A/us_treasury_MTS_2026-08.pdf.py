"""Recipe: extract Table 1 and Table 3 of the Monthly Treasury Statement (government_tables)."""
import json, re, sys, os
import pymupdf

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "..", "corpus", "us_treasury_MTS_2026-08.pdf")
OUT = os.path.join(HERE, "us_treasury_MTS_2026-08.pdf.json")
if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
    OUT = sys.argv[1]

NUM_RE = re.compile(r"^\(?-?[\d,]+\)?$")
SCALES = {"[$ millions]": ("millions", 1_000_000), "[$ thousands]": ("thousands", 1_000), "[$ billions]": ("billions", 1_000_000_000)}
WANT = ["Table 1.", "Table 3."]


def spans_of(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["text"].strip():
                    x0, y0, x1, y1 = s["bbox"]
                    out.append(dict(t=s["text"], x0=x0, y0=y0, x1=x1, y1=y1, size=s["size"],
                                    yc=(y0 + y1) / 2, xc=(x0 + x1) / 2))
    return out


def to_int(t):
    t = t.strip()
    neg = t.startswith("-") or (t.startswith("(") and t.endswith(")"))
    v = int(re.sub(r"[^\d]", "", t))
    return -v if neg else v


def extract_table(page, prefix, flags):
    sp = spans_of(page)
    title = [s for s in sp if s["t"].startswith(prefix)][0]
    # scale line right under title
    scale_sp = [s for s in sp if s["t"].strip() in SCALES and abs(s["y0"] - title["y1"]) < 6][0]
    scale_name, mult = SCALES[scale_sp["t"].strip()]
    # body text size = size of scale line font
    body = scale_sp["size"]
    # label-column spans (x0 near left margin) below header
    left = min(s["x0"] for s in sp if s is not title)
    # end of table: first 'Note:' or footnote line below title
    enders = [s for s in sp if s["y0"] > title["y1"] and (s["t"].startswith("Note:") or
              (s["x0"] < left + 15 and re.match(r"^\d(\s+[A-Za-z].*)?$", s["t"].strip()) and s["size"] >= body - 0.5))]
    y_end = min(s["y0"] for s in enders) if enders else page.rect.y1
    labels = [s for s in sp if s["x0"] < left + 2 and title["y1"] < s["y0"] < y_end and s["size"] >= body - 0.5]
    labels.sort(key=lambda s: s["y0"])
    first_label_y = labels[0]["y0"]
    stub_header = None
    # header spans: between title and first label, excluding scale line
    hdr = [s for s in sp if title["y1"] - 2 < s["y0"] < first_label_y - 1 and s is not scale_sp and s is not title
           and s["y0"] > title["y0"] + 1]
    # stub column header = header span leftmost (Period / Classification)
    data_nums = [s for s in sp if first_label_y - 1 <= s["y0"] < y_end and s["x0"] > 150]
    minx_num = min(s["x0"] for s in data_nums)
    stub = [s for s in hdr if s["x1"] < minx_num - 5]
    colhdr = [s for s in hdr if s["x1"] >= minx_num - 5]
    # cluster header spans by x-center
    colhdr.sort(key=lambda s: s["xc"])
    clusters = []
    for s in colhdr:
        if clusters and abs(s["xc"] - clusters[-1][-1]["xc"]) < 25:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    cols = []
    for c in clusters:
        c.sort(key=lambda s: s["y0"])
        cols.append(dict(name=" | ".join(s["t"].strip() for s in c),
                         xc=sum(s["xc"] for s in c) / len(c)))
    # rows: labels, with hierarchy from indentation
    rows = []
    stack = []
    for s in labels:
        raw = s["t"]
        indent = len(raw) - len(raw.lstrip(" "))
        text = raw.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = [p[1] for p in stack]
        rows.append(dict(label=text, path=path, yc=s["yc"], indent=indent))
        stack.append((indent, text))
    recs = []
    used = set()
    for s in data_nums:
        t = s["t"].strip()
        if s["size"] < body - 1.5:
            # superscript footnote marker
            flags.append({"code": "footnote_marker_skipped",
                          "detail": f"{prefix.strip('.')}: superscript '{t}' at x={s['x0']:.1f},y={s['y0']:.1f} treated as footnote reference, not a value"})
            continue
        if not NUM_RE.match(t):
            if set(t) <= set(".") or t in ("(**)", "(*)"):
                continue
            flags.append({"code": "unparsed_cell", "detail": f"{prefix} text '{t}' at y={s['y0']:.1f} not numeric"})
            continue
        row = min(rows, key=lambda r: abs(r["yc"] - s["yc"]))
        if abs(row["yc"] - s["yc"]) > 4:
            flags.append({"code": "unaligned_cell", "detail": f"{prefix} '{t}' at y={s['y0']:.1f} matches no row"})
            continue
        col = min(cols, key=lambda c: abs(c["xc"] - s["xc"]))
        key = (id(row), col["name"])
        if key in used:
            flags.append({"code": "duplicate_cell", "detail": f"{prefix} {row['label']} / {col['name']} has two values"})
        used.add(key)
        v = to_int(t)
        recs.append({"table": prefix.rstrip("."), "line_label": row["label"], "line_number": None,
                     "column": col["name"], "value_cents": v * mult * 100,
                     "row_path": row["path"], "page": page.number + 1, "printed": t, "_y": s["yc"]})
    recs.sort(key=lambda r: (r["_y"], [c["name"] for c in cols].index(r["column"])))
    for r in recs:
        del r["_y"]
    meta = dict(title=title["t"], scale=scale_name, columns=[c["name"] for c in cols],
                stub_header=" ".join(s["t"].strip() for s in stub), rows=rows)
    return recs, meta


def main():
    doc = pymupdf.open(SRC)
    flags, records, metas = [], [], {}
    for prefix in WANT:
        hits = [p for p in doc if any(s["t"].startswith(prefix) for s in spans_of(p))]
        if len(hits) != 1:
            flags.append({"code": "table_location", "detail": f"{prefix} found on {len(hits)} pages"})
        page = hits[0]
        recs, meta = extract_table(page, prefix, flags)
        records += recs
        metas[prefix.rstrip(".")] = meta
    scales = {m["scale"] for m in metas.values()}
    out = {"doc": os.path.basename(SRC), "status": "extracted", "doc_type": "government_tables",
           "scale_printed": scales.pop() if len(scales) == 1 else "mixed",
           "records": records, "controls": {}, "flags": flags,
           "tables": {k: {"title": v["title"], "columns": v["columns"], "stub_header": v["stub_header"]}
                      for k, v in metas.items()}}
    if "--no-checks" not in sys.argv:
        controls_and_checks(out)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)
    print(len(records), "records ->", OUT)


def controls_and_checks(out):
    recs = out["records"]
    def get(table, label, col, path_has=None, path_exact=None):
        m = [r for r in recs if r["table"] == table and r["line_label"] == label and r["column"] == col
             and (path_has is None or path_has in r["row_path"])
             and (path_exact is None or r["row_path"] == path_exact)]
        assert len(m) <= 1, (table, label, col, m)
        return m[0]["value_cents"] if m else None
    checks = []
    def chk(name, lhs, rhs, tol_m=0):
        diff = None if lhs is None or rhs is None else lhs - rhs
        ok = diff is not None and abs(diff) <= tol_m * 100_000_000
        checks.append({"check": name, "lhs_cents": lhs, "rhs_cents": rhs, "diff_cents": diff,
                       "ties": ok, "rounding_tolerance_millions": tol_m})
    ctrl = {"Table 1": {}, "Table 3": {}}
    # ---- Table 1
    T1 = "Table 1"; c1 = out["tables"][T1]["columns"]
    for fy in ("FY 2025", "FY 2026"):
        ctrl[T1][fy + " Year-to-Date"] = {c: get(T1, "Year-to-Date", c, path_exact=[fy]) for c in c1}
        months = [r for r in recs if r["table"] == T1 and r["row_path"] == [fy] and r["line_label"] != "Year-to-Date"]
        for c in c1:
            tot = sum(r["value_cents"] for r in months if r["column"] == c)
            chk(f"T1 {fy} sum of months = Year-to-Date [{c}]", tot, ctrl[T1][fy + " Year-to-Date"][c], tol_m=6)
        for lab in [r["line_label"] for r in months if r["column"] == c1[0]] + ["Year-to-Date"]:
            rc, oc, dc = (get(T1, lab, c, path_exact=[fy]) for c in c1)
            chk(f"T1 {fy} {lab}: Outlays - Receipts = Deficit", None if None in (rc, oc) else oc - rc, dc, tol_m=1)
    # ---- Table 3
    T3 = "Table 3"; c3 = out["tables"][T3]["columns"]
    def kids(parent_path):
        labs = []
        for r in recs:
            if r["table"] == T3 and r["row_path"] == parent_path and r["line_label"] not in labs:
                labs.append(r["line_label"])
        return labs
    for c in c3:
        tr = get(T3, "Total Receipts", c); to = get(T3, "Total Outlays", c)
        sd = get(T3, "Surplus (+) or Deficit (-)", c)
        ctrl[T3][c] = {"total_receipts": tr, "total_outlays": to, "surplus_deficit": sd,
                       "receipts_on_budget": get(T3, "(On-Budget)", c, path_has="Total Receipts"),
                       "receipts_off_budget": get(T3, "(Off-Budget)", c, path_has="Total Receipts"),
                       "outlays_on_budget": get(T3, "(On-Budget)", c, path_has="Total Outlays"),
                       "outlays_off_budget": get(T3, "(Off-Budget)", c, path_has="Total Outlays"),
                       "surplus_on_budget": get(T3, "(On-Budget)", c, path_has="Surplus (+) or Deficit (-)"),
                       "surplus_off_budget": get(T3, "(Off-Budget)", c, path_has="Surplus (+) or Deficit (-)")}
        for sec, tot in (("Budget Receipts", "Total Receipts"), ("Budget Outlays", "Total Outlays")):
            items = [r["value_cents"] for r in recs if r["table"] == T3 and r["column"] == c
                     and r["row_path"][:1] == [sec] and len(r["row_path"]) >= 1
                     and not any(x.startswith(("Total", "Surplus")) for x in r["row_path"])
                     and r["line_label"] not in (tot, "Surplus (+) or Deficit (-)")]
            chk(f"T3 sum of {sec} lines = {tot} [{c}]", sum(items), get(T3, tot, c), tol_m=3)
        k = ctrl[T3][c]
        for a, b, t in (("receipts_on_budget", "receipts_off_budget", "total_receipts"),
                        ("outlays_on_budget", "outlays_off_budget", "total_outlays"),
                        ("surplus_on_budget", "surplus_off_budget", "surplus_deficit")):
            if k[t] is not None:
                chk(f"T3 {a} + {b} = {t} [{c}]", k[a] + k[b], k[t], tol_m=1)
        if sd is not None:
            chk(f"T3 Total Receipts - Total Outlays = Surplus/Deficit [{c}]", tr - to, sd, tol_m=1)
            chk(f"T3 on-budget receipts - outlays = on-budget surplus [{c}]", k["receipts_on_budget"] - k["outlays_on_budget"], k["surplus_on_budget"], tol_m=1)
            chk(f"T3 off-budget receipts - outlays = off-budget surplus [{c}]", k["receipts_off_budget"] - k["outlays_off_budget"], k["surplus_off_budget"], tol_m=1)
    # ---- cross-table
    m, ytd = c3[0], c3[1]
    for c1n, key in (("Receipts", "total_receipts"), ("Outlays", "total_outlays")):
        chk(f"T1 FY 2026 August {c1n} = T3 This Month", get(T1, "August", c1n, path_exact=["FY 2026"]), ctrl[T3][m][key])
        chk(f"T1 FY 2026 Year-to-Date {c1n} = T3 Current FYTD", ctrl[T1]["FY 2026 Year-to-Date"][c1n], ctrl[T3][ytd][key])
    chk("T1 FY 2026 August Deficit = -(T3 This Month Surplus)", get(T1, "August", c1[2], path_exact=["FY 2026"]), -ctrl[T3][m]["surplus_deficit"])
    chk("T1 FY 2026 YTD Deficit = -(T3 Current FYTD Surplus)", ctrl[T1]["FY 2026 Year-to-Date"][c1[2]], -ctrl[T3][ytd]["surplus_deficit"])
    # informational: FY2025 Oct-Aug vs Table 3 comparable prior period
    prior = c3[2]
    for c1n, key in (("Receipts", "total_receipts"), ("Outlays", "total_outlays")):
        s = sum(r["value_cents"] for r in recs if r["table"] == T1 and r["row_path"] == ["FY 2025"]
                and r["column"] == c1n and r["line_label"] not in ("September", "Year-to-Date"))
        chk(f"T1 FY 2025 Oct-Aug {c1n} = T3 Comparable Prior Period YTD", s, ctrl[T3][prior][key], tol_m=6)
    out["controls"] = ctrl
    out["checks"] = checks
    for c in checks:
        if not c["ties"]:
            out["flags"].append({"code": "identity_not_tied", "detail": f"{c['check']}: diff {c['diff_cents']} cents"})


if __name__ == "__main__":
    main()
