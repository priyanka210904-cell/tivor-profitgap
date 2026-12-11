#!/usr/bin/env python3
"""crosscheck.py -- cross-document checks across the "books" family (GL, TB, BS, P&L, sales register).

Usage:
    crosscheck.py <extraction_dir> [--out results.json] [--quiet]

Accounts are mapped by their leading number code ("6120 Wages" / TB code 6120). GL amounts are
debit-positive. Checks (each skipped when a needed document is absent):
    tb_vs_gl_ending        TB leaf (debit - credit) = GL ending balance; every non-zero GL account is on the TB
    bs_vs_gl_ending        BS leaf = GL ending in natural sign (assets +, liabilities/equity -GL);
                           every non-zero balance-sheet GL account (code < 4000) is on the BS
    bs_net_income_vs_pl    BS "Net Income" = P&L net income total
    bs_net_income_vs_gl    BS "Net Income" = -(sum of GL endings of codes >= 4000)
    pl_vs_gl_by_month      every P&L leaf: each monthly cell and total = GL activity of that code by month
                           (income/other_income = -GL, others = +GL); every GL P&L account with activity is on the P&L
    sales_vs_gl_total      sum(sales register) = -(GL 4000 Sales activity)
    sales_vs_gl_invoices   each invoice amount = -(GL 4000 lines with the same num); every GL 4000 num is in the register
    sales_vs_gl_dates      each invoice date = GL date of the same num (null register dates skipped)
"""
import argparse
import sys
from collections import OrderedDict, defaultdict

from common import (load_dir, dump_json, acct_code, norm_num, norm_label, month_of, period_header_to_month,
                    fmt_cents, is_int)

SALES_CODE = "4000"


def _first(docs, dt):
    for name, d in docs.items():
        if d.get("doc_type") == dt and d.get("status") == "extracted":
            return name, d
    return None, None


def _lim(items, n=8):
    return "; ".join(items[:n]) + ("; ... (+%d more)" % (len(items) - n) if len(items) > n else "")


def _is_pl_code(code):
    return code is not None and code[:1].isdigit() and int(code[0]) >= 4


def crosscheck(docs):
    out = OrderedDict()

    def add(name, ok, detail, involved):
        out[name] = {"pass": bool(ok), "detail": detail or ("ok" if ok else "failed"), "docs": involved,
                     "layer": "L3"}

    gl_n, gl = _first(docs, "general_ledger")
    tb_n, tb = _first(docs, "trial_balance")
    bs_n, bs = _first(docs, "balance_sheet")
    pl_n, pl = _first(docs, "profit_and_loss")
    sr_n, sr = _first(docs, "sales_register")

    gl_end, gl_act = {}, defaultdict(int)
    gl_month = defaultdict(lambda: defaultdict(int))
    gl_inv = defaultdict(int)
    gl_inv_date = {}
    if gl:
        for a in (gl.get("controls") or {}).get("accounts") or []:
            gl_end[acct_code(a.get("account"))] = a.get("ending_balance_cents")
        for x in gl.get("records") or []:
            c = acct_code(x.get("account"))
            amt = x.get("amount_cents") or 0
            gl_act[c] += amt
            gl_month[c][month_of(x.get("date"))] += amt
            if c == SALES_CODE:
                n = norm_num(x.get("num"))
                gl_inv[n] += amt
                gl_inv_date.setdefault(n, x.get("date"))

    # ---- TB vs GL
    if gl and tb:
        bad, seen = [], set()
        for x in tb.get("records") or []:
            c = acct_code(x.get("account"), x.get("code"))
            seen.add(c)
            net = (x.get("debit_cents") or 0) - (x.get("credit_cents") or 0)
            if c not in gl_end:
                bad.append("TB %s (%s) has no GL account" % (c, x.get("account")))
            elif gl_end[c] != net:
                bad.append("TB %s %s: TB net %s vs GL ending %s" % (c, x.get("account"), fmt_cents(net), fmt_cents(gl_end[c])))
        bad += ["GL %s ending %s missing from TB" % (c, fmt_cents(v)) for c, v in gl_end.items() if v and c not in seen]
        add("tb_vs_gl_ending", not bad, _lim(bad) if bad else "all TB leaves = GL endings", [tb_n, gl_n])

    # ---- BS vs GL
    bs_ni = None
    if bs:
        for x in bs.get("records") or []:
            if acct_code(x.get("label")) is None and "net income" in (x.get("label") or "").casefold():
                bs_ni = x.get("amount_cents")
    if gl and bs:
        bad, seen = [], set()
        for x in bs.get("records") or []:
            c = acct_code(x.get("label"))
            if c is None:
                continue
            seen.add(c)
            sign = 1 if x.get("section") == "assets" else -1
            if c not in gl_end:
                bad.append("BS %s has no GL account" % x.get("label"))
            elif sign * gl_end[c] != x.get("amount_cents"):
                bad.append("BS %s [%s]: %s vs GL natural %s" % (x.get("label"), x.get("section"),
                                                                fmt_cents(x.get("amount_cents")), fmt_cents(sign * gl_end[c])))
        bad += ["GL %s ending %s missing from BS" % (c, fmt_cents(v)) for c, v in gl_end.items()
                if v and not _is_pl_code(c) and c not in seen]
        add("bs_vs_gl_ending", not bad, _lim(bad) if bad else "all BS leaves = GL endings", [bs_n, gl_n])
        ni_gl = -sum(v or 0 for c, v in gl_end.items() if _is_pl_code(c))
        add("bs_net_income_vs_gl", bs_ni == ni_gl, "BS net income %s vs GL-derived %s" % (fmt_cents(bs_ni), fmt_cents(ni_gl)),
            [bs_n, gl_n])
    if bs and pl:
        ni = (pl.get("controls") or {}).get("net_income_total_cents")
        add("bs_net_income_vs_pl", bs_ni is not None and bs_ni == ni,
            "BS net income %s vs P&L %s" % (fmt_cents(bs_ni), fmt_cents(ni)), [bs_n, pl_n])

    # ---- P&L vs GL by month
    if gl and pl:
        periods = (pl.get("controls") or {}).get("periods") or []
        months = [period_header_to_month(p) for p in periods]
        bad, seen = [], set()
        for x in pl.get("records") or []:
            c = acct_code(x.get("label"))
            if c is None:
                bad.append("P&L leaf %r has no account code" % x.get("label"))
                continue
            seen.add(c)
            sign = -1 if x.get("section") in ("income", "other_income") else 1
            pc = x.get("period_cents") or []
            for i, m in enumerate(months):
                want = sign * gl_month[c].get(m, 0)
                got = pc[i] if i < len(pc) else None
                if got != want:
                    bad.append("P&L %s %s: %s vs GL %s" % (x.get("label"), periods[i], fmt_cents(got), fmt_cents(want)))
            if x.get("total_cents") != sign * gl_act.get(c, 0):
                bad.append("P&L %s total: %s vs GL %s" % (x.get("label"), fmt_cents(x.get("total_cents")),
                                                          fmt_cents(sign * gl_act.get(c, 0))))
        if None in months:
            bad.append("unparseable period headers %s" % periods)
        bad += ["GL %s activity %s missing from P&L" % (c, fmt_cents(v)) for c, v in gl_act.items()
                if _is_pl_code(c) and v and c not in seen]
        add("pl_vs_gl_by_month", not bad, _lim(bad) if bad else "all P&L cells = GL monthly activity", [pl_n, gl_n])

    # ---- Sales vs GL
    if gl and sr:
        recs = sr.get("records") or []
        s = sum(x.get("amount_cents") or 0 for x in recs)
        want = -gl_act.get(SALES_CODE, 0)
        add("sales_vs_gl_total", s == want, "Σ register %s vs -(GL 4000 activity) %s" % (fmt_cents(s), fmt_cents(want)),
            [sr_n, gl_n])
        reg = defaultdict(int)
        for x in recs:
            reg[norm_num(x.get("invoice_no"))] += x.get("amount_cents") or 0
        bad = []
        for n, v in reg.items():
            if n not in gl_inv:
                bad.append("invoice %s not in GL 4000" % n)
            elif -gl_inv[n] != v:
                bad.append("invoice %s: register %s vs GL %s" % (n, fmt_cents(v), fmt_cents(-gl_inv[n])))
        bad += ["GL 4000 num %s (%s) missing from register" % (n, fmt_cents(-v)) for n, v in gl_inv.items() if n not in reg]
        add("sales_vs_gl_invoices", not bad, _lim(bad) if bad else "%d invoices match GL" % len(reg), [sr_n, gl_n])
        bad = ["invoice %s: register %s vs GL %s" % (x.get("invoice_no"), x.get("date"), gl_inv_date.get(norm_num(x.get("invoice_no"))))
               for x in recs if x.get("date") is not None and norm_num(x.get("invoice_no")) in gl_inv_date
               and x.get("date") != gl_inv_date[norm_num(x.get("invoice_no"))]]
        add("sales_vs_gl_dates", not bad, _lim(bad) if bad else "dates match GL", [sr_n, gl_n])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("extraction_dir")
    ap.add_argument("--out")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    res = crosscheck(load_dir(a.extraction_dir))
    if a.out:
        dump_json(res, a.out)
    if not a.quiet:
        if not res:
            print("no books-family documents found")
        for k, v in res.items():
            print("%-24s %s  %s" % (k, "PASS" if v["pass"] else "FAIL", v["detail"]))
    sys.exit(0 if all(v["pass"] for v in res.values()) else 1)


if __name__ == "__main__":
    main()
