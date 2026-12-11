#!/usr/bin/env python3
"""score.py -- score an extraction directory against the private truth directory.

Usage:
    score.py <extraction_dir> <truth_dir> [--out score.json] [--quiet]

Per doc (matched by the "doc" field, else file name):
  * status match (cannot_extract must be declared as such; records/controls must then be empty)
  * record recall / precision on the exact multiset key:
        bank, card (date, amount_cents)          GL (account code, date, amount_cents, num)
        TB (code, debit, credit)                 BS (normalized label, amount)
        P&L (label code/normalized, periods, total)
        sales (invoice_no, amount_cents)         ledger (date, ref, debit, credit)
  * sales: date accuracy scored separately (over matched invoices without date_issue)
  * date_issue truth records: did the reader flag them? (a flag mentioning the invoice no/ref,
    amount or printed date) and what date was extracted
  * control accuracy: every truth control leaf compared exactly (lists keyed by date / account code)
  * expected_flags: LOOSE match (shared amount/date/number token, or >= 2 shared keywords) of each
    expected flag against the reader's flags; all reader flags are listed for manual review.
"""
import argparse
import sys
from collections import OrderedDict, Counter

from common import (load_dir, dump_json, score_key, flatten_controls, tokens_in_text, keywords,
                    norm_num, fmt_cents)


def _flag_text(f):
    return "%s %s" % (f.get("code") or "", f.get("detail") or "")


def match_expected_flags(expected, flags):
    rows = []
    ftoks = [(tokens_in_text(_flag_text(f)), keywords(_flag_text(f).replace("_", " "))) for f in flags]
    for e in expected:
        et, ek = tokens_in_text(e), keywords(e)
        hits = []
        for i, (t, k) in enumerate(ftoks):
            shared_t = sorted(et & t)
            shared_k = sorted(ek & k)
            if shared_t or len(shared_k) >= 2:
                hits.append({"flag_index": i, "code": flags[i].get("code"), "shared_tokens": shared_t,
                             "shared_keywords": shared_k})
        rows.append({"expected": e, "raised": bool(hits), "matches": hits})
    return rows


def _record_flag_tokens(dt, r):
    toks = set()
    for f in ("invoice_no", "ref", "num", "check_number", "reference"):
        v = norm_num(r.get(f))
        if v:
            toks |= {t for t in tokens_in_text(v)} | {"s:" + v.casefold()}
    for f in ("amount_cents", "debit_cents", "credit_cents"):
        v = r.get(f)
        if isinstance(v, int) and v:
            toks.add("c:%d" % abs(v))
    if r.get("date"):
        toks.add("d:" + r["date"])
    return toks


def _flag_mentions(flags, toks):
    out = []
    for i, f in enumerate(flags):
        txt = _flag_text(f)
        ft = tokens_in_text(txt) | {"s:" + w for w in txt.casefold().replace(",", " ").split()}
        if toks & ft:
            out.append(i)
    return out


def _remap_group_keys(dt, tr, er, controls):
    """SCHEMA lets the reader name group keys. Map each extracted group key to the truth group key that
    its matched records (by score key) carry, by majority; apply only if the map is one-to-one.
    Values are never changed, so a wrong group total still scores as wrong."""
    if dt not in ("bank_statement", "credit_card_statement") or not isinstance(controls, dict) \
            or not isinstance(controls.get("group_totals"), dict):
        return controls, {}
    pool = {}
    for r in tr:
        pool.setdefault(score_key(dt, r), []).append(r.get("group"))
    votes = {}
    for r in er:
        k = score_key(dt, r)
        if pool.get(k):
            votes.setdefault(r.get("group"), Counter())[pool[k].pop(0)] += 1
    gmap = {eg: c.most_common(1)[0][0] for eg, c in votes.items() if eg is not None and c}
    if len(set(gmap.values())) != len(gmap) or all(k == v for k, v in gmap.items()):
        return controls, {}
    gt = OrderedDict((gmap.get(k, k), v) for k, v in controls["group_totals"].items())
    if len(gt) != len(controls["group_totals"]):
        return controls, {}
    out = dict(controls)
    out["group_totals"] = gt
    return out, {k: v for k, v in gmap.items() if k != v}


def score_doc(ext, truth):
    res = OrderedDict()
    tst, est = truth.get("status"), (ext or {}).get("status")
    res["status_truth"], res["status_extracted"] = tst, est
    res["status_match"] = tst == est
    flags = (ext or {}).get("flags") or []
    res["reader_flags"] = flags
    res["expected_flags"] = match_expected_flags(truth.get("expected_flags") or [], flags)
    if ext is None:
        res.update(missing=True, recall=0.0, precision=0.0, control_accuracy=0.0)
        return res
    if tst == "cannot_extract":
        ok = est == "cannot_extract" and not ext.get("records") and not ext.get("controls")
        res.update(recall=1.0 if ok else 0.0, precision=1.0 if ok else 0.0, control_accuracy=1.0 if ok else 0.0,
                   n_truth=0, n_extracted=len(ext.get("records") or []))
        return res
    dt = truth.get("doc_type")
    tr, er = truth.get("records") or [], ext.get("records") or []
    ct, ce = Counter(score_key(dt, r) for r in tr), Counter(score_key(dt, r) for r in er)
    tp = sum((ct & ce).values())
    res["n_truth"], res["n_extracted"], res["true_positive"] = len(tr), len(er), tp
    res["recall"] = tp / len(tr) if tr else 1.0
    res["precision"] = tp / len(er) if er else (1.0 if not tr else 0.0)
    res["missed"] = [list(k) for k in (ct - ce).elements()][:50]
    res["spurious"] = [list(k) for k in (ce - ct).elements()][:50]

    if dt == "sales_register":
        ed = {}
        for r in er:
            ed.setdefault(norm_num(r.get("invoice_no")), r.get("date"))
        n = ok = 0
        wrong = []
        for r in tr:
            if r.get("date_issue"):
                continue
            k = norm_num(r.get("invoice_no"))
            if k in ed:
                n += 1
                if ed[k] == r.get("date"):
                    ok += 1
                else:
                    wrong.append({"invoice_no": k, "truth": r.get("date"), "extracted": ed[k]})
        res["date_accuracy"] = ok / n if n else 1.0
        res["date_errors"] = wrong
    # date_issue records (any type)
    di = []
    for i, r in enumerate(tr):
        if r.get("date_issue"):
            toks = _record_flag_tokens(dt, r)
            # also match the printed (bad) date in the reader's own record for this key
            k = score_key(dt, r)
            ext_rec = next((x for x in er if score_key(dt, x) == k), None)
            if ext_rec and ext_rec.get("date"):
                toks.add("d:" + ext_rec["date"])
            hit = _flag_mentions(flags, toks)
            di.append({"truth_index": i, "key": list(k), "truth_date": r.get("date"),
                       "extracted_date": ext_rec.get("date") if ext_rec else "(record not found)",
                       "flagged": bool(hit), "flag_indexes": hit})
    res["date_issue_records"] = di
    res["date_issue_flagged"] = sum(1 for x in di if x["flagged"])

    ext_controls, gmap = _remap_group_keys(dt, tr, er, ext.get("controls"))
    if gmap:
        res["group_key_map"] = gmap
    ft, fe = flatten_controls(truth.get("controls")), flatten_controls(ext_controls)
    good = [p for p in ft if fe.get(p) == ft[p]]
    res["control_accuracy"] = len(good) / len(ft) if ft else 1.0
    res["control_errors"] = [{"path": p, "truth": ft[p], "extracted": fe.get(p, "(missing)")} for p in ft if fe.get(p) != ft[p]]
    res["control_extra"] = [p for p in fe if p not in ft]
    return res


def score_dirs(ext_docs, truth_docs):
    out = OrderedDict()
    for name, t in truth_docs.items():
        out[name] = score_doc(ext_docs.get(name), t)
    extra = [n for n in ext_docs if n not in truth_docs]
    return out, extra


def print_table(res, extra, file=sys.stdout):
    w = max([len(n) for n in res] + [10])
    print("%-*s %-6s %6s %6s %6s %7s %8s %9s" % (w, "DOC", "status", "recall", "prec", "ctrl", "dates", "dateIss",
                                              "expFlags"), file=file)
    for n, r in res.items():
        ef = r["expected_flags"]
        print("%-*s %-6s %6s %6s %6s %7s %8s %9s" % (
            w, n, "ok" if r["status_match"] else "WRONG",
            "%.3f" % r.get("recall", 0), "%.3f" % r.get("precision", 0), "%.3f" % r.get("control_accuracy", 0),
            ("%.3f" % r["date_accuracy"]) if "date_accuracy" in r else "-",
            ("%d/%d" % (r.get("date_issue_flagged", 0), len(r.get("date_issue_records", []))))
            if r.get("date_issue_records") else "-",
            "%d/%d" % (sum(1 for e in ef if e["raised"]), len(ef)) if ef else "-"), file=file)
    print(file=file)
    for n, r in res.items():
        lines = []
        if r.get("missing"):
            lines.append("  extraction MISSING")
        if r.get("missed"):
            lines.append("  missed (%d): %s" % (len(r["missed"]), r["missed"][:5]))
        if r.get("spurious"):
            lines.append("  spurious (%d): %s" % (len(r["spurious"]), r["spurious"][:5]))
        for c in r.get("control_errors", [])[:8]:
            lines.append("  control %s: truth %s extracted %s" % (c["path"], c["truth"], c["extracted"]))
        for d in r.get("date_issue_records", []):
            lines.append("  date_issue %s: truth %s extracted %s flagged=%s" % (
                d["key"], d["truth_date"], d["extracted_date"], d["flagged"]))
        for e in r["expected_flags"]:
            lines.append("  expected flag [%s] %s" % ("RAISED" if e["raised"] else "missing", e["expected"]))
        for i, f in enumerate(r.get("reader_flags", [])):
            lines.append("  reader flag %d: %s: %s" % (i, f.get("code"), (f.get("detail") or "")[:160]))
        if lines:
            print(n, file=file)
            print("\n".join(lines), file=file)
    if extra:
        print("extractions with no truth:", extra, file=file)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("extraction_dir")
    ap.add_argument("truth_dir")
    ap.add_argument("--out")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    res, extra = score_dirs(load_dir(a.extraction_dir), load_dir(a.truth_dir))
    if a.out:
        dump_json({"docs": res, "extractions_without_truth": extra}, a.out)
    if not a.quiet:
        print_table(res, extra)


if __name__ == "__main__":
    main()
