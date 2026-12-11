#!/usr/bin/env python3
"""mutate.py -- mutation test of the CHECKS (no agents involved).

Usage:
    mutate.py <truth_dir> [--out mutate.json] [--n 40] [--seed 20240101] [--docs a.pdf,b.xlsx] [--quiet]

The truth files act as a perfect extraction A. For each extractable doc and each mutation type
M1..M11 (see mutations.py) it applies --n random single mutations (deterministic seed per
doc/type/trial), then asks which check layers notice. Layers are CUMULATIVE:
    L1  internal totals / identities / sanity          (checks.py layer L1)
    L2  + running-balance and daily-balance chains      (checks.py layer L2)
    L3  + cross-document checks (books family only)     (crosscheck.py)
    L4  + agreement with an independent reader B        (agree.py; B = the unmutated truth)
A mutation counts as detected by a layer when a check that PASSED on the unmutated truth FAILS.
Soft (warning) checks never count. The report states explicitly which mutation types are invisible
to every code layer (L1-L3) and which are invisible even with A-vs-B agreement.
"""
import argparse
import copy
import random
import sys
from collections import OrderedDict, Counter

from common import load_dir, dump_json, BOOKS_TYPES
from checks import check_doc
from crosscheck import crosscheck
from agree import agree_doc
from mutations import MUTATIONS, OPS, DESCR

LAYERS = ("L1", "L2", "L3", "L4")


def failing_checks(res):
    return {k for k, v in res["checks"].items() if not v["pass"] and not v.get("soft")}


def baseline(truth):
    base = OrderedDict()
    for name, d in truth.items():
        if d.get("status") != "extracted":
            continue
        base[name] = failing_checks(check_doc(d))
    xc = crosscheck(truth)
    base_x = {k for k, v in xc.items() if not v["pass"]}
    return base, base_x, xc


def detect(truth, name, mutated, base, base_x):
    """Return (layers_hit dict, fired list) for a single mutated doc."""
    res = check_doc(mutated)
    new = failing_checks(res) - base[name]
    l1 = sorted(k for k in new if res["checks"][k]["layer"] == "L1")
    l2 = sorted(k for k in new if res["checks"][k]["layer"] == "L2")
    l3 = []
    if mutated.get("doc_type") in BOOKS_TYPES:
        docs = OrderedDict(truth)
        docs[name] = mutated
        xc = crosscheck(docs)
        l3 = sorted(k for k, v in xc.items() if not v["pass"] and k not in base_x)
    ag = agree_doc(mutated, truth[name])
    l4 = [] if ag["agree"] else ["agree:" + ",".join(k for k in ("only_a", "only_b", "field_diffs", "control_diffs")
                                                       if ag.get(k))]
    hit = OrderedDict()
    hit["L1"] = bool(l1)
    hit["L2"] = hit["L1"] or bool(l2)
    hit["L3"] = hit["L2"] or bool(l3)
    hit["L4"] = hit["L3"] or bool(l4)
    return hit, l1 + l2 + l3 + l4


def run(truth, n, seed, only=None):
    base, base_x, xc = baseline(truth)
    out = OrderedDict(baseline_failures={k: sorted(v) for k, v in base.items() if v},
                      baseline_crosscheck_failures={k: xc[k]["detail"] for k in sorted(base_x)},
                      docs=OrderedDict())
    for name, d in truth.items():
        if d.get("status") != "extracted" or (only and name not in only):
            continue
        per = OrderedDict()
        for m in MUTATIONS:
            cnt = Counter()
            fired = Counter()
            applied = 0
            undetected = []
            for t in range(3 * n):  # keep drawing until n mutations applied (ops may be n/a)
                if applied >= n:
                    break
                rng = random.Random("%s|%s|%s|%d" % (seed, name, m, t))
                mut = copy.deepcopy(d)
                info = OPS[m](mut, rng)
                if info is None:
                    continue
                applied += 1
                hit, f = detect(truth, name, mut, base, base_x)
                for L in LAYERS:
                    cnt[L] += hit[L]
                fired.update(f)
                if not hit["L4"] and len(undetected) < 3:
                    undetected.append(_brief(info))
                elif not hit["L3"] and len(undetected) < 3:
                    undetected.append(dict(_brief(info), only_caught_by="L4"))
            per[m] = OrderedDict(applied=applied, applicable=applied > 0,
                                 **{L: (cnt[L] / applied if applied else None) for L in LAYERS},
                                 fired=dict(fired.most_common(6)), examples_missed_by_code=undetected)
        out["docs"][name] = OrderedDict(doc_type=d.get("doc_type"), mutations=per)
    # aggregate per mutation type
    agg = OrderedDict()
    for m in MUTATIONS:
        tot = Counter()
        app = 0
        for name, dd in out["docs"].items():
            r = dd["mutations"][m]
            if r["applied"]:
                app += r["applied"]
                for L in LAYERS:
                    tot[L] += round(r[L] * r["applied"])
        agg[m] = OrderedDict(description=DESCR[m], applied=app,
                             **{L: (tot[L] / app if app else None) for L in LAYERS})
    out["aggregate"] = agg
    out["invisible_to_all_code_layers"] = [m for m, a in agg.items() if a["applied"] and a["L3"] == 0]
    out["invisible_even_with_agreement"] = [m for m, a in agg.items() if a["applied"] and a["L4"] == 0]
    out["per_doc_invisible_to_code"] = OrderedDict(
        (name, [m for m, r in dd["mutations"].items() if r["applied"] and r["L3"] == 0])
        for name, dd in out["docs"].items())
    out["per_doc_partially_invisible_to_code"] = OrderedDict(
        (name, {m: round(1 - r["L3"], 3) for m, r in dd["mutations"].items() if r["applied"] and 0 < r["L3"] < 1})
        for name, dd in out["docs"].items())
    return out


def _brief(info):
    b = {k: v for k, v in info.items() if k != "removed"}
    if "removed" in info:
        b["removed"] = {k: info["removed"].get(k) for k in ("date", "amount_cents", "invoice_no", "label", "account")
                        if k in info["removed"]}
    return b


def _pct(v):
    return "  n/a" if v is None else "%4.0f%%" % (100 * v)


def print_report(out, file=sys.stdout):
    if out["baseline_failures"] or out["baseline_crosscheck_failures"]:
        print("!! TRUTH DOES NOT PASS ALL CHECKS (generator inconsistency):", file=file)
        for k, v in out["baseline_failures"].items():
            print("   %s: %s" % (k, v), file=file)
        for k, v in out["baseline_crosscheck_failures"].items():
            print("   crosscheck %s: %s" % (k, v), file=file)
    else:
        print("baseline: truth passes every hard check and every cross-check", file=file)
    print("\nAGGREGATE detection rate (cumulative layers)", file=file)
    print("%-4s %-46s %7s %6s %6s %6s %6s" % ("M", "mutation", "applied", "L1", "L2", "L3", "L4"), file=file)
    for m, a in out["aggregate"].items():
        print("%-4s %-46s %7d %6s %6s %6s %6s" % (m, a["description"], a["applied"], _pct(a["L1"]), _pct(a["L2"]),
                                                  _pct(a["L3"]), _pct(a["L4"])), file=file)
    print("\nPER DOC (cumulative L1/L2/L3/L4 %)", file=file)
    for name, dd in out["docs"].items():
        cells = []
        for m, r in dd["mutations"].items():
            if not r["applied"]:
                cells.append("%s n/a" % m)
            else:
                cells.append("%s %s" % (m, "/".join("%d" % round(100 * r[L]) for L in LAYERS)))
        print("%s [%s]" % (name, dd["doc_type"]), file=file)
        print("   " + " | ".join(cells), file=file)
    print("\nINVISIBLE to every code layer (L1-L3), all docs:", out["invisible_to_all_code_layers"] or "none", file=file)
    print("INVISIBLE even with A-vs-B agreement (L4):", out["invisible_even_with_agreement"] or "none", file=file)
    print("Per doc, mutation types never caught by code (L3 = 0%):", file=file)
    for k, v in out["per_doc_invisible_to_code"].items():
        print("   %s: %s" % (k, v or "-"), file=file)
    print("Per doc, partially missed by code (miss rate):", file=file)
    for k, v in out["per_doc_partially_invisible_to_code"].items():
        if v:
            print("   %s: %s" % (k, v), file=file)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("truth_dir")
    ap.add_argument("--out")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", default="20240101")
    ap.add_argument("--docs", help="comma-separated doc names to restrict to")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    truth = load_dir(a.truth_dir)
    out = run(truth, a.n, a.seed, set(a.docs.split(",")) if a.docs else None)
    if a.out:
        dump_json(out, a.out)
    if not a.quiet:
        print_report(out)


if __name__ == "__main__":
    main()
