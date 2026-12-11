#!/usr/bin/env python3
"""agree.py -- compare extraction A vs extraction B record by record (two independent readers).

Usage:
    agree.py <dirA> <dirB> [--out results.json] [--quiet]

Records are matched as a multiset on a normalized key per type:
    bank   (date, amount_cents, check_number digits)      card   (date, amount_cents, reference)
    GL     (account code, date, amount_cents, num)        TB     (code, debit, credit)
    BS     (label code or normalized label, amount)       P&L    (label code/normalized, periods, total)
    sales  (invoice_no, date, amount_cents)               ledger (date, ref, debit, credit)
Matched pairs (paired in printed order within a key) then have their non-key fields compared
(description/customer/name/memo/group/section/balance; whitespace and case normalized).
Controls are compared leaf by leaf. Doc status and doc_type are compared too.
A doc "agrees" when only_a, only_b, field_diffs and control_diffs are all empty.
"""
import argparse
import sys
from collections import OrderedDict, defaultdict

from common import load_dir, dump_json, agree_key, AGREE_FIELDS, flatten_controls, norm_text, acct_code


def _norm_field(f, v):
    if f == "account":
        return acct_code(v) or norm_text(v)
    if isinstance(v, str):
        return norm_text(v)
    return v


def agree_doc(a, b):
    res = OrderedDict()
    if a is None or b is None:
        return OrderedDict(agree=False, detail="doc missing in %s" % ("A" if a is None else "B"))
    if a.get("status") != b.get("status") or a.get("doc_type") != b.get("doc_type"):
        return OrderedDict(agree=False, detail="status/doc_type differ: A=%s/%s B=%s/%s" % (
            a.get("status"), a.get("doc_type"), b.get("status"), b.get("doc_type")),
            matched=0, only_a=[], only_b=[], field_diffs=[], control_diffs=[])
    dt = a.get("doc_type")
    ka, kb = defaultdict(list), defaultdict(list)
    for i, r in enumerate(a.get("records") or []):
        ka[agree_key(dt, r)].append(i)
    for i, r in enumerate(b.get("records") or []):
        kb[agree_key(dt, r)].append(i)
    matched, only_a, only_b, fdiff = 0, [], [], []
    ra, rb = a.get("records") or [], b.get("records") or []
    # SCHEMA lets each reader name its own group keys: map B's names onto A's by majority over
    # key-matched records (one-to-one only). A record placed in a different group still differs.
    gmap = {}
    if dt in ("bank_statement", "credit_card_statement"):
        votes = defaultdict(lambda: defaultdict(int))
        for k in ka:
            for x, y in zip(ka[k], kb.get(k, [])):
                votes[rb[y].get("group")][ra[x].get("group")] += 1
        gmap = {gb: max(c, key=c.get) for gb, c in votes.items() if gb is not None}
        if len(set(gmap.values())) != len(gmap) or all(k == v for k, v in gmap.items()):
            gmap = {}
    if gmap:
        rb = [dict(r, group=gmap.get(r.get("group"), r.get("group"))) for r in rb]
        bc = b.get("controls")
        if isinstance(bc, dict) and isinstance(bc.get("group_totals"), dict):
            gt = OrderedDict((gmap.get(k, k), v) for k, v in bc["group_totals"].items())
            if len(gt) == len(bc["group_totals"]):
                b = dict(b, controls=dict(bc, group_totals=gt))
        res["group_key_map_b_to_a"] = {k: v for k, v in gmap.items() if k != v}
    for k in list(ka) + [k for k in kb if k not in ka]:
        ia, ib = ka.get(k, []), kb.get(k, [])
        n = min(len(ia), len(ib))
        matched += n
        for x, y in zip(ia[:n], ib[:n]):
            for f in AGREE_FIELDS.get(dt, ()):
                va, vb = _norm_field(f, ra[x].get(f)), _norm_field(f, rb[y].get(f))
                if va != vb:
                    fdiff.append({"key": list(k), "a_index": x, "b_index": y, "field": f,
                                  "a": ra[x].get(f), "b": rb[y].get(f)})
        only_a += [{"index": i, "key": list(k)} for i in ia[n:]]
        only_b += [{"index": i, "key": list(k)} for i in ib[n:]]
    fa, fb = flatten_controls(a.get("controls")), flatten_controls(b.get("controls"))
    cdiff = [{"path": p, "a": fa.get(p), "b": fb.get(p)} for p in list(fa) + [p for p in fb if p not in fa]
             if fa.get(p) != fb.get(p)]
    res.update(agree=not (only_a or only_b or fdiff or cdiff), matched=matched, only_a=only_a, only_b=only_b,
               field_diffs=fdiff, control_diffs=cdiff)
    return res


def agree_dirs(da, db):
    out = OrderedDict()
    for name in sorted(set(da) | set(db)):
        out[name] = agree_doc(da.get(name), db.get(name))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir_a")
    ap.add_argument("dir_b")
    ap.add_argument("--out")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    res = agree_dirs(load_dir(a.dir_a), load_dir(a.dir_b))
    if a.out:
        dump_json(res, a.out)
    if not a.quiet:
        w = max([len(n) for n in res] + [10])
        print("%-*s  %-6s %7s %7s %7s %7s %7s" % (w, "DOC", "AGREE", "matched", "only_A", "only_B", "fields", "ctrls"))
        for n, r in res.items():
            print("%-*s  %-6s %7s %7s %7s %7s %7s" % (w, n, "yes" if r["agree"] else "NO", r.get("matched", "-"),
                                                     len(r.get("only_a", [])), len(r.get("only_b", [])),
                                                     len(r.get("field_diffs", [])), len(r.get("control_diffs", []))))
            if r.get("detail"):
                print("    ", r["detail"])
            for k in ("only_a", "only_b", "field_diffs", "control_diffs"):
                for item in r.get(k, [])[:5]:
                    print("     %s: %s" % (k, item))
    sys.exit(0 if all(r["agree"] for r in res.values()) else 1)


if __name__ == "__main__":
    main()
