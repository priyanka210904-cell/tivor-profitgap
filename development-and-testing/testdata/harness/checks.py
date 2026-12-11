#!/usr/bin/env python3
"""checks.py -- proof checks on extractions. NEVER sees truth.

Usage:
    checks.py <extraction_dir> [--out results.json] [--quiet]

For every <doc>.json in the dir it runs the per-type internal checks and prints a verdict:
    PROVED          every applicable hard check passed and no mismatch-kind flag is open
    FLAGGED         hard checks pass but the reader raised mismatch-kind flags
    FAILED          at least one hard check failed
    CANNOT_EXTRACT  status == "cannot_extract"

Each check result: {"pass": bool, "detail": str, "layer": "L1"|"L2", "soft": bool}
    L1 = internal totals / identities / sanity (dates in period, uniqueness, schema)
    L2 = running-balance and daily-balance chains
    soft checks are warnings only; they never change the verdict.
"""
import argparse
import sys
from collections import OrderedDict, defaultdict, Counter

from common import (load_dir, dump_json, parse_date, month_of, acct_code, norm_check, norm_num,
                    amounts_in_text, is_mismatch_flag, is_int, fmt_cents, DOC_TYPES)

STATEMENT_WINDOW_DAYS = 35


class R:
    """Collects check results for one doc."""

    def __init__(self):
        self.res = OrderedDict()

    def add(self, name, ok, detail="", layer="L1", soft=False):
        self.res[name] = {"pass": bool(ok), "detail": detail or ("ok" if ok else "failed"),
                          "layer": layer, "soft": bool(soft)}


def _sum(vals):
    return sum(v for v in vals if is_int(v))


def _diff_detail(label, expected, got):
    return "%s: expected %s, got %s (diff %s)" % (label, fmt_cents(expected), fmt_cents(got),
                                                   fmt_cents(got - expected if is_int(got) and is_int(expected) else 0))


def _list_fail(items, limit=8):
    s = "; ".join(items[:limit])
    if len(items) > limit:
        s += "; ... (+%d more)" % (len(items) - limit)
    return s


# ----------------------------------------------------------------------------- schema
REQ_REC = {
    "bank_statement": ("date", "description", "amount_cents"),
    "credit_card_statement": ("date", "description", "amount_cents"),
    "general_ledger": ("account", "date", "amount_cents"),
    "trial_balance": ("account", "debit_cents", "credit_cents"),
    "balance_sheet": ("section", "label", "amount_cents"),
    "profit_and_loss": ("section", "label", "period_cents", "total_cents"),
    "sales_register": ("invoice_no", "date", "customer", "amount_cents"),
    "account_ledger": ("date", "ref", "description", "debit_cents", "credit_cents"),
}
MONEY_FIELDS = ("amount_cents", "debit_cents", "credit_cents", "total_cents")


def check_schema(doc, r):
    dt = doc.get("doc_type")
    problems = []
    for i, rec in enumerate(doc.get("records") or []):
        for f in REQ_REC.get(dt, ()):
            if f not in rec:
                problems.append("rec %d missing %s" % (i, f))
        for f in MONEY_FIELDS:
            if f in rec and not is_int(rec[f]):
                problems.append("rec %d %s not int cents (%r)" % (i, f, rec[f]))
        if "balance_cents" in rec and rec["balance_cents"] is not None and not is_int(rec["balance_cents"]):
            problems.append("rec %d balance_cents not int" % i)
        if "period_cents" in rec and not all(is_int(v) for v in rec.get("period_cents") or []):
            problems.append("rec %d period_cents not all int" % i)
        for f in ("date", "transaction_date"):
            if f in rec and rec[f] is not None and parse_date(rec[f]) is None:
                problems.append("rec %d %s not ISO (%r)" % (i, f, rec[f]))
    if not isinstance(doc.get("controls"), dict):
        problems.append("controls missing")
    r.add("schema_valid", not problems, _list_fail(problems) if problems else "ok")


# ----------------------------------------------------------------------------- shared pieces
def _group_totals_check(doc, r, name="group_totals"):
    ctl = (doc.get("controls") or {}).get("group_totals")
    if not ctl:
        r.add(name, True, "no group_totals printed (n/a)")
        return
    sums = defaultdict(int)
    for rec in doc["records"]:
        sums[rec.get("group")] += rec.get("amount_cents") or 0
    bad = []
    for g, tot in ctl.items():
        if sums.get(g, 0) != tot:
            bad.append(_diff_detail("group %s" % g, tot, sums.get(g, 0)))
    for g in sums:
        if g not in ctl:
            bad.append("records in group %r (sum %s) have no printed total" % (g, fmt_cents(sums[g])))
    r.add(name, not bad, _list_fail(bad) if bad else "%d groups match" % len(ctl))


def _modal_year_check(doc, r, fields=("date",), name="dates_in_year"):
    dates = [parse_date(rec.get(f)) for rec in doc["records"] for f in fields if rec.get(f)]
    dates = [d for d in dates if d]
    if not dates:
        r.add(name, True, "no dates (n/a)")
        return
    year = Counter(d.year for d in dates).most_common(1)[0][0]
    bad = ["rec %d %s=%s" % (i, f, rec.get(f)) for i, rec in enumerate(doc["records"]) for f in fields
           if rec.get(f) and parse_date(rec.get(f)) and parse_date(rec.get(f)).year != year]
    nulls = sum(1 for rec in doc["records"] for f in fields if rec.get(f) is None)
    r.add(name, not bad, (_list_fail(bad) if bad else "all dates in %d" % year) +
          ("; %d null dates" % nulls if nulls else ""))


def _chronological_soft(doc, r):
    ds = [parse_date(rec.get("date")) for rec in doc["records"]]
    inv = [i for i in range(1, len(ds)) if ds[i] and ds[i - 1] and ds[i] < ds[i - 1]]
    r.add("chronological_order", not inv,
          "out of order at rec %s" % inv[:8] if inv else "ok", soft=True)


# ----------------------------------------------------------------------------- bank
def check_bank(doc, r):
    c = doc.get("controls") or {}
    recs = doc["records"]
    op, cl = c.get("opening_balance_cents"), c.get("closing_balance_cents")
    s = _sum(rec.get("amount_cents") for rec in recs)
    r.add("opening_plus_sum_eq_closing", is_int(op) and is_int(cl) and op + s == cl,
          _diff_detail("closing", cl, (op or 0) + s) if is_int(op) and is_int(cl) else "opening/closing missing")
    _group_totals_check(doc, r)

    # check numbers unique
    chk = [norm_check(rec.get("check_number")) for rec in recs if rec.get("check_number")]
    dup = [k for k, n in Counter(chk).items() if n > 1]
    r.add("check_numbers_unique", not dup, "duplicate check numbers %s" % dup if dup else "%d checks" % len(chk))

    daily = c.get("daily_balances") or []
    dates = [parse_date(rec.get("date")) for rec in recs]
    nulls = [i for i, d in enumerate(dates) if d is None]
    ok_dates = [d for d in dates if d]
    bad = []
    if daily:
        dd = [parse_date(x.get("date")) for x in daily if parse_date(x.get("date"))]
        lo, hi = min(dd), max(dd)
        bad += ["rec %d date %s outside daily-balance period %s..%s" % (i, d, lo, hi)
                for i, d in enumerate(dates) if d and not (lo <= d <= hi)]
    if ok_dates and (max(ok_dates) - min(ok_dates)).days > STATEMENT_WINDOW_DAYS:
        bad.append("record dates span %s..%s (> %d days)" % (min(ok_dates), max(ok_dates), STATEMENT_WINDOW_DAYS))
    if nulls:
        bad.append("null dates at rec %s" % nulls[:8])
    r.add("dates_within_period", not bad, _list_fail(bad) if bad else "ok")

    # L2: daily balance chain
    if daily:
        bad = []
        for x in daily:
            d = parse_date(x.get("date"))
            want = x.get("balance_cents")
            got = (op or 0) + _sum(rec.get("amount_cents") for rec, rd in zip(recs, dates) if rd and d and rd <= d)
            if got != want:
                bad.append(_diff_detail("daily %s" % x.get("date"), want, got))
        r.add("daily_balances_chain", not bad, _list_fail(bad) if bad else "%d daily balances chain" % len(daily),
              layer="L2")
        dset = {parse_date(x.get("date")) for x in daily}
        miss = sorted({str(d) for d in ok_dates if d not in dset})
        last = parse_date(daily[-1].get("date"))
        r.add("daily_balance_dates_cover_records", not miss,
              "record dates with no daily balance: %s" % miss[:8] if miss else "ok", layer="L2")
        r.add("last_daily_balance_eq_closing", daily[-1].get("balance_cents") == cl,
              _diff_detail("last daily (%s)" % last, cl, daily[-1].get("balance_cents")), layer="L2")
    else:
        r.add("daily_balances_chain", True, "no daily balances printed (n/a)", layer="L2")

    # L2: row balance chain
    if any(rec.get("balance_cents") is not None for rec in recs):
        run = op or 0
        bad = []
        for i, rec in enumerate(recs):
            run += rec.get("amount_cents") or 0
            b = rec.get("balance_cents")
            if b is not None and b != run:
                bad.append("rec %d: running %s vs printed %s" % (i, fmt_cents(run), fmt_cents(b)))
                run = b  # resync so one error is reported once
        r.add("row_balance_chain", not bad, _list_fail(bad) if bad else "row balances chain", layer="L2")
    else:
        r.add("row_balance_chain", True, "no row balances (n/a)", layer="L2")
    _chronological_soft(doc, r)


# ----------------------------------------------------------------------------- card
def check_card(doc, r):
    c = doc.get("controls") or {}
    recs = doc["records"]
    pv, nw = c.get("previous_balance_cents"), c.get("new_balance_cents")
    s = _sum(rec.get("amount_cents") for rec in recs)
    r.add("previous_plus_sum_eq_new", is_int(pv) and is_int(nw) and pv + s == nw,
          _diff_detail("new balance", nw, (pv or 0) + s) if is_int(pv) and is_int(nw) else "balances missing")
    _group_totals_check(doc, r)
    ds = [parse_date(rec.get("date")) for rec in recs]
    ok = [d for d in ds if d]
    bad = []
    if ok and (max(ok) - min(ok)).days > STATEMENT_WINDOW_DAYS:
        bad.append("posting dates span %s..%s" % (min(ok), max(ok)))
    nulls = [i for i, d in enumerate(ds) if d is None]
    if nulls:
        bad.append("null posting dates at rec %s" % nulls[:8])
    r.add("dates_within_period", not bad, _list_fail(bad) if bad else "ok")
    late = [i for i, rec in enumerate(recs)
            if parse_date(rec.get("transaction_date")) and parse_date(rec.get("date"))
            and parse_date(rec.get("transaction_date")) > parse_date(rec.get("date"))]
    r.add("transaction_date_le_posting", not late, "rec %s" % late[:8] if late else "ok", soft=True)
    refs = [norm_num(rec.get("reference")) for rec in recs if rec.get("reference")]
    dup = [k for k, n in Counter(refs).items() if n > 1]
    r.add("references_unique", not dup, "dup refs %s" % dup[:8] if dup else "ok", soft=True)


# ----------------------------------------------------------------------------- GL
def check_gl(doc, r):
    c = doc.get("controls") or {}
    recs = doc["records"]
    accts = c.get("accounts") or []
    by_code = OrderedDict()
    for rec in recs:
        by_code.setdefault(acct_code(rec.get("account")), []).append(rec)
    ctl_codes = [acct_code(a.get("account")) for a in accts]
    bad_tot, bad_end, bad_chain = [], [], []
    for a in accts:
        code = acct_code(a.get("account"))
        rows = by_code.get(code, [])
        s = _sum(x.get("amount_cents") for x in rows)
        beg, tot, end = a.get("beginning_balance_cents"), a.get("total_cents"), a.get("ending_balance_cents")
        if tot != s:
            bad_tot.append(_diff_detail("Total for %s" % a.get("account"), tot, s))
        if not (is_int(beg) and is_int(end) and beg + s == end):
            bad_end.append(_diff_detail("ending %s" % a.get("account"), end, (beg or 0) + s))
        run = beg or 0
        for x in rows:
            run += x.get("amount_cents") or 0
            b = x.get("balance_cents")
            if b is not None and b != run:
                bad_chain.append("%s %s %s: running %s vs printed %s" % (
                    a.get("account"), x.get("date"), x.get("num"), fmt_cents(run), fmt_cents(b)))
                run = b
    missing = [k for k in by_code if k not in ctl_codes]
    dupc = [k for k, n in Counter(ctl_codes).items() if n > 1]
    r.add("accounts_complete", not missing and not dupc,
          ("records for accounts without totals: %s " % missing if missing else "") +
          ("duplicate account controls: %s" % dupc if dupc else "") or "%d accounts" % len(accts))
    r.add("account_totals", not bad_tot, _list_fail(bad_tot) if bad_tot else "Σ = Total for, all accounts")
    r.add("account_beginning_plus_sum_eq_ending", not bad_end,
          _list_fail(bad_end) if bad_end else "beginning + Σ = ending, all accounts")
    gt = c.get("grand_total_cents")
    s = _sum(x.get("amount_cents") for x in recs)
    if gt is None:
        r.add("grand_total", s == 0, "no printed grand total; Σ amounts = %s" % fmt_cents(s))
    else:
        r.add("grand_total", gt == s and s == 0,
              "printed %s, Σ amounts %s (must both be 0.00)" % (fmt_cents(gt), fmt_cents(s)))
    _modal_year_check(doc, r)
    r.add("running_balance_chain", not bad_chain, _list_fail(bad_chain) if bad_chain else "ok", layer="L2")


# ----------------------------------------------------------------------------- TB
def check_tb(doc, r):
    c = doc.get("controls") or {}
    d = _sum(x.get("debit_cents") for x in doc["records"])
    k = _sum(x.get("credit_cents") for x in doc["records"])
    td, tc = c.get("total_debit_cents"), c.get("total_credit_cents")
    r.add("sum_debit_eq_printed", d == td, _diff_detail("total debit", td, d))
    r.add("sum_credit_eq_printed", k == tc, _diff_detail("total credit", tc, k))
    r.add("debits_eq_credits", d == k and td == tc,
          "Σdr %s Σcr %s printed %s / %s" % (fmt_cents(d), fmt_cents(k), fmt_cents(td), fmt_cents(tc)))
    both = [i for i, x in enumerate(doc["records"]) if (x.get("debit_cents") or 0) and (x.get("credit_cents") or 0)]
    r.add("single_sided_rows", not both, "rows with both debit and credit: %s" % both if both else "ok")
    codes = [acct_code(x.get("account"), x.get("code")) for x in doc["records"]]
    dup = [k for k, n in Counter(c for c in codes if c).items() if n > 1]
    r.add("codes_unique", not dup, "duplicate codes %s" % dup if dup else "ok")


# ----------------------------------------------------------------------------- BS
def check_bs(doc, r):
    c = doc.get("controls") or {}
    sums = defaultdict(int)
    for x in doc["records"]:
        sums[x.get("section")] += x.get("amount_cents") or 0
    for sec, key in (("assets", "total_assets_cents"), ("liabilities", "total_liabilities_cents"),
                     ("equity", "total_equity_cents")):
        r.add("section_%s" % sec, sums.get(sec, 0) == c.get(key), _diff_detail(key, c.get(key), sums.get(sec, 0)))
    other = [s for s in sums if s not in ("assets", "liabilities", "equity")]
    r.add("sections_known", not other, "unknown sections %s" % other if other else "ok")
    ta, tle = c.get("total_assets_cents"), c.get("total_liabilities_and_equity_cents")
    tl, te = c.get("total_liabilities_cents"), c.get("total_equity_cents")
    r.add("assets_eq_liabilities_and_equity", is_int(ta) and ta == tle, _diff_detail("TOTAL L&E vs assets", ta, tle))
    r.add("liabilities_plus_equity_eq_total", is_int(tl) and is_int(te) and tl + te == tle,
          _diff_detail("L + E", tle, (tl or 0) + (te or 0)))


# ----------------------------------------------------------------------------- P&L
PL_SECTIONS = ("income", "cogs", "expenses", "other_income", "other_expenses")
PL_SIGN = {"income": 1, "cogs": -1, "expenses": -1, "other_income": 1, "other_expenses": -1}


def check_pl(doc, r):
    c = doc.get("controls") or {}
    recs = doc["records"]
    n = len(c.get("periods") or [])
    badlen = [i for i, x in enumerate(recs) if len(x.get("period_cents") or []) != n]
    r.add("period_count_matches", not badlen and len(c.get("net_income_period_cents") or []) == n,
          "records with wrong number of periods: %s" % badlen[:8] if badlen else "%d periods" % n)
    bad = ["%s: Σ periods %s vs total %s" % (x.get("label"), fmt_cents(_sum(x.get("period_cents") or [])),
                                              fmt_cents(x.get("total_cents")))
           for x in recs if _sum(x.get("period_cents") or []) != x.get("total_cents")]
    r.add("leaf_periods_sum_to_total", not bad, _list_fail(bad) if bad else "all leaves")
    sums = defaultdict(int)
    for x in recs:
        sums[x.get("section")] += x.get("total_cents") or 0
    st = c.get("section_totals") or {}
    bad = [_diff_detail("section %s" % s, t, sums.get(s, 0)) for s, t in st.items() if sums.get(s, 0) != t]
    bad += ["section %s has leaves (%s) but no printed total" % (s, fmt_cents(v)) for s, v in sums.items()
            if s not in st and v != 0]
    unknown = [s for s in sums if s not in PL_SECTIONS]
    bad += ["unknown section %r" % s for s in unknown]
    r.add("section_totals", not bad, _list_fail(bad) if bad else "ok")
    nip = c.get("net_income_period_cents") or []
    bad = []
    def cell(x, i):
        pc = x.get("period_cents") or []
        return pc[i] if i < len(pc) and is_int(pc[i]) else 0

    for i in range(n):
        got = sum(PL_SIGN.get(x.get("section"), 0) * cell(x, i) for x in recs)
        want = nip[i] if i < len(nip) else None
        if got != want:
            bad.append(_diff_detail("net income %s" % (c.get("periods") or [])[i], want, got))
    r.add("net_income_per_period", not bad, _list_fail(bad) if bad else "ok")
    got = sum(PL_SIGN.get(x.get("section"), 0) * (x.get("total_cents") or 0) for x in recs)
    r.add("net_income_total", got == c.get("net_income_total_cents"),
          _diff_detail("net income total", c.get("net_income_total_cents"), got))


# ----------------------------------------------------------------------------- sales
def _flag_explains(flags, diff):
    for f in flags or []:
        if abs(diff) in amounts_in_text((f.get("detail") or "") + " " + (f.get("code") or "")):
            return f
    return None


def check_sales(doc, r):
    c = doc.get("controls") or {}
    recs = doc["records"]
    # month of each record; null dates inherit the month of the neighbouring printed rows
    pt = c.get("period_totals") or {}
    months = [month_of(x.get("date")) for x in recs]
    # A null-date record (invalid printed date) belongs to the month block it is printed in:
    # the previous or next dated row's month. When those differ, take the candidate whose printed
    # month total is short by exactly this record's amount; otherwise the previous row's month.
    known = defaultdict(int)
    for x, m in zip(recs, months):
        if m:
            known[m] += x.get("amount_cents") or 0
    inferred = []
    for i, m in enumerate(list(months)):
        if m is None:
            prev = next((months[j] for j in range(i - 1, -1, -1) if months[j]), None)
            nxt = next((months[j] for j in range(i + 1, len(months)) if month_of(recs[j].get("date"))), None)
            cands = [c_ for c_ in (prev, nxt) if c_]
            amt = recs[i].get("amount_cents") or 0
            pick = next((c_ for c_ in cands if pt.get(c_, 0) - known.get(c_, 0) == amt), cands[0] if cands else None)
            months[i] = pick
            known[pick] += amt
            inferred.append("rec %d (%s) -> %s" % (i, recs[i].get("invoice_no"), pick))
    sums = defaultdict(int)
    for x, m in zip(recs, months):
        sums[m] += x.get("amount_cents") or 0
    bad = [_diff_detail("month %s" % m, t, sums.get(m, 0)) for m, t in pt.items() if sums.get(m, 0) != t]
    bad += ["records in %s (%s) but no printed month total" % (m, fmt_cents(v)) for m, v in sums.items() if m not in pt]
    r.add("period_totals", not bad, (_list_fail(bad) if bad else "%d months match" % len(pt)) +
          ("; null-date months inferred from position: %s" % "; ".join(inferred) if inferred else ""))
    s = _sum(x.get("amount_cents") for x in recs)
    r.add("months_sum_to_records", _sum(pt.values()) == s, _diff_detail("Σ month totals vs Σ records", _sum(pt.values()), s))
    gt = c.get("printed_grand_total_cents")
    if not is_int(gt):
        r.add("grand_total_vs_records", False, "printed_grand_total_cents missing")
    else:
        diff = gt - s
        if diff == 0:
            r.add("grand_total_vs_records", True, "printed grand total = Σ records")
        else:
            f = _flag_explains(doc.get("flags"), diff)
            r.add("grand_total_vs_records", f is not None,
                  "printed %s - Σ records %s = %s; %s" % (
                      fmt_cents(gt), fmt_cents(s), fmt_cents(diff),
                      ("explained by flag %r" % f.get("code")) if f else "NO flag states this exact difference"))
    inv = [norm_num(x.get("invoice_no")) for x in recs]
    dup = [k for k, n in Counter(inv).items() if n > 1]
    r.add("invoice_numbers_unique", not dup, "duplicates %s" % dup[:8] if dup else "%d invoices" % len(inv))
    _modal_year_check(doc, r)


# ----------------------------------------------------------------------------- account ledger
def check_ledger(doc, r):
    c = doc.get("controls") or {}
    recs = doc["records"]
    side = (c.get("balance_side_positive") or "").strip().capitalize()
    d = _sum(x.get("debit_cents") for x in recs)
    k = _sum(x.get("credit_cents") for x in recs)
    op, cl = c.get("opening_balance_cents"), c.get("closing_balance_cents")
    if side not in ("Cr", "Dr"):
        r.add("opening_movements_eq_closing", False, "balance_side_positive must be Cr or Dr, got %r" % side)
    else:
        got = (op or 0) + (k - d if side == "Cr" else d - k)
        r.add("opening_movements_eq_closing", is_int(op) and got == cl, _diff_detail("closing (%s +)" % side, cl, got))
    r.add("sum_debit_eq_printed", d == c.get("total_debit_cents"), _diff_detail("total debit", c.get("total_debit_cents"), d))
    r.add("sum_credit_eq_printed", k == c.get("total_credit_cents"), _diff_detail("total credit", c.get("total_credit_cents"), k))
    both = [i for i, x in enumerate(recs) if (x.get("debit_cents") or 0) and (x.get("credit_cents") or 0)]
    neg = [i for i, x in enumerate(recs) if (x.get("debit_cents") or 0) < 0 or (x.get("credit_cents") or 0) < 0]
    r.add("single_sided_rows", not both and not neg,
          ("both sides filled: %s " % both if both else "") + ("negative amounts: %s" % neg if neg else "") or "ok")
    _modal_year_check(doc, r)
    refs = [norm_num(x.get("ref")) for x in recs if x.get("ref")]
    dup = [k for k, n in Counter(refs).items() if n > 1]
    r.add("refs_unique", not dup, "dup refs %s" % dup[:8] if dup else "ok", soft=True)
    _chronological_soft(doc, r)


DISPATCH = {
    "bank_statement": check_bank, "credit_card_statement": check_card, "general_ledger": check_gl,
    "trial_balance": check_tb, "balance_sheet": check_bs, "profit_and_loss": check_pl,
    "sales_register": check_sales, "account_ledger": check_ledger,
}


def check_doc(doc, layers=("L1", "L2")):
    """Return {"doc_type","status","verdict","checks":{...},"mismatch_flags":[...],"info_flags":[...]}"""
    flags = doc.get("flags") or []
    mism = [f for f in flags if is_mismatch_flag(f)]
    info = [f for f in flags if not is_mismatch_flag(f)]
    out = OrderedDict(doc_type=doc.get("doc_type"), status=doc.get("status"))
    if doc.get("status") == "cannot_extract":
        ok_empty = not doc.get("records") and not doc.get("controls")
        out.update(verdict="CANNOT_EXTRACT",
                   checks={"cannot_extract_is_empty": {"pass": ok_empty, "layer": "L1", "soft": False,
                                                       "detail": "records/controls empty" if ok_empty else
                                                       "cannot_extract but records/controls present"}},
                   mismatch_flags=mism, info_flags=info)
        if not ok_empty:
            out["verdict"] = "FAILED"
        return out
    r = R()
    dt = doc.get("doc_type")
    if dt not in DOC_TYPES or doc.get("status") != "extracted":
        r.add("schema_valid", False, "unknown doc_type %r or status %r" % (dt, doc.get("status")))
    else:
        doc = dict(doc)
        doc["records"] = doc.get("records") or []
        check_schema(doc, r)
        try:
            DISPATCH[dt](doc, r)
        except Exception as e:  # malformed extraction: report, do not crash the batch
            r.add("check_crashed", False, "%s: %s" % (type(e).__name__, e))
    checks = OrderedDict((k, v) for k, v in r.res.items() if v["layer"] in layers or k == "schema_valid")
    hard_fail = [k for k, v in checks.items() if not v["pass"] and not v["soft"]]
    verdict = "FAILED" if hard_fail else ("FLAGGED" if mism else "PROVED")
    out.update(verdict=verdict, checks=checks, failed=hard_fail,
               warnings=[k for k, v in checks.items() if not v["pass"] and v["soft"]],
               mismatch_flags=mism, info_flags=info)
    return out


def run_dir(path):
    return OrderedDict((name, check_doc(doc)) for name, doc in load_dir(path).items())


def print_table(results, file=sys.stdout):
    w = max([len(n) for n in results] + [10])
    print("%-*s  %-22s  %-14s  %s" % (w, "DOC", "TYPE", "VERDICT", "FAILED CHECKS / FLAGS"), file=file)
    for n, res in results.items():
        extra = ", ".join(res.get("failed") or [])
        if not extra:
            extra = "%d mismatch flag(s), %d info flag(s)" % (len(res["mismatch_flags"]), len(res["info_flags"]))
        if res.get("warnings"):
            extra += "  [warn: %s]" % ", ".join(res["warnings"])
        print("%-*s  %-22s  %-14s  %s" % (w, n, res["doc_type"], res["verdict"], extra), file=file)
        for k in res.get("failed") or []:
            print("%-*s      - %s: %s" % (w, "", k, res["checks"][k]["detail"]), file=file)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("extraction_dir")
    ap.add_argument("--out")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    res = run_dir(a.extraction_dir)
    if a.out:
        dump_json(res, a.out)
    if not a.quiet:
        print_table(res)
    sys.exit(1 if any(v["verdict"] == "FAILED" for v in res.values()) else 0)


if __name__ == "__main__":
    main()
