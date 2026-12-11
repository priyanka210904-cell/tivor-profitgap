"""Shared helpers for the extraction-checking harness (stdlib only, deterministic).

An "extraction dir" holds one <doc>.json per source file, in the public SCHEMA.md shape.
Files whose name starts with "_" (e.g. _ledger.json, _expect.json) are ignored.
"""
import json
import os
import re
import datetime as _dt
from collections import OrderedDict

DOC_TYPES = (
    "bank_statement", "credit_card_statement", "general_ledger", "trial_balance",
    "balance_sheet", "profit_and_loss", "sales_register", "account_ledger",
)
BOOKS_TYPES = ("general_ledger", "trial_balance", "balance_sheet", "profit_and_loss", "sales_register")
TRUTH_ONLY_RECORD_FIELDS = ("date_issue",)
TRUTH_ONLY_TOP_FIELDS = ("expected_flags",)


# ----------------------------------------------------------------------------- IO
def load_dir(path):
    """Return OrderedDict doc_name -> doc dict, sorted by doc name."""
    docs = {}
    for fn in sorted(os.listdir(path)):
        if not fn.endswith(".json") or fn.startswith("_") or fn.startswith("."):
            continue
        full = os.path.join(path, fn)
        if not os.path.isfile(full):
            continue
        with open(full) as f:
            d = json.load(f)
        if not isinstance(d, dict) or "doc_type" not in d:
            continue
        name = d.get("doc") or fn[:-5]
        docs[name] = d
    return OrderedDict(sorted(docs.items()))


def dump_json(obj, path):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=False)
        f.write("\n")


# ----------------------------------------------------------------------------- dates
def parse_date(s):
    if not isinstance(s, str):
        return None
    try:
        return _dt.date.fromisoformat(s)
    except ValueError:
        return None


def month_of(s):
    d = parse_date(s)
    return None if d is None else "%04d-%02d" % (d.year, d.month)


MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def period_header_to_month(h):
    """'Jan 2023' / 'January 2023' / '2023-01' -> '2023-01'; None if not parseable."""
    if not isinstance(h, str):
        return None
    m = re.match(r"^\s*(\d{4})-(\d{2})\s*$", h)
    if m:
        return "%s-%s" % (m.group(1), m.group(2))
    m = re.match(r"^\s*([A-Za-z]{3})[A-Za-z]*\.?\s+(\d{4})\s*$", h)
    if m and m.group(1).lower() in MONTHS:
        return "%s-%02d" % (m.group(2), MONTHS[m.group(1).lower()])
    return None


# ----------------------------------------------------------------------------- text / codes
def norm_text(s):
    if s is None:
        return None
    return re.sub(r"\s+", " ", str(s)).strip().casefold()


def acct_code(name, code=None):
    """Leading account number: '6120 Wages' -> '6120'. Explicit code wins."""
    if code is not None and str(code).strip() != "":
        c = str(code).strip()
        if re.fullmatch(r"\d+\.0+", c):
            c = c.split(".")[0]
        return c
    if not isinstance(name, str):
        return None
    m = re.match(r"^\s*(\d{3,6})\b", name)
    return m.group(1) if m else None


def norm_label(label):
    """BS/P&L label key: leading code if present, else lowercase alnum words."""
    c = acct_code(label)
    if c:
        return c
    if label is None:
        return ""
    return " ".join(re.findall(r"[a-z0-9]+", str(label).casefold()))


def norm_num(n):
    """Normalize GL num / invoice no / check no to a comparable string."""
    if n is None:
        return None
    s = str(n).strip()
    if re.fullmatch(r"-?\d+\.0+", s):
        s = s.split(".")[0]
    return s if s != "" else None


def norm_check(n):
    s = norm_num(n)
    if s is None:
        return None
    s = re.sub(r"[^0-9A-Za-z]", "", s)
    return s.lstrip("0") or "0"


# ----------------------------------------------------------------------------- money in text
_AMT_RE = re.compile(
    r"\(?-?\$?\s?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}\)?"   # 1,234.56  1234.56  $1,234.56 (1,234.56)
    r"|\(?-?\$\s?\d{1,3}(?:,\d{3})+\)?"                     # $1,234 (no cents)
    r"|\(?-?\$\s?\d+\)?"                                    # $450
)
_CENTS_RE1 = re.compile(r"(-?\d[\d,]*)\s*cents", re.I)
_CENTS_RE2 = re.compile(r"cents\W{0,4}(-?\d[\d,]*)", re.I)
_DATE_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_NUM = re.compile(r"\b\d{3,}\b")
YEAR_NOISE = {"2022", "2023", "2024", "2025"}


def amounts_in_text(text):
    """Absolute cent values mentioned in free text ($1,234.56, 1234.56, 123456 cents)."""
    out = set()
    if not text:
        return out
    t = str(text)
    for m in _AMT_RE.finditer(t):
        s = re.sub(r"[^\d.]", "", m.group(0))
        if not s or s == ".":
            continue
        if "." in s:
            whole, frac = s.split(".", 1)
            out.add(int(whole or "0") * 100 + int((frac + "00")[:2]))
        else:
            out.add(int(s) * 100)
    for rx in (_CENTS_RE1, _CENTS_RE2):
        for m in rx.finditer(t):
            s = m.group(1).replace(",", "").lstrip("-")
            if s.isdigit():
                out.add(int(s))
    return out


def tokens_in_text(text):
    """Distinctive tokens for loose flag matching: amounts, dates, numbers >= 3 digits."""
    toks = set()
    if not text:
        return toks
    t = str(text)
    for c in amounts_in_text(t):
        if c != 0:
            toks.add("c:%d" % c)
    rest = _AMT_RE.sub(" ", t)
    for m in _DATE_US.finditer(t):
        mo, da, yr = int(m.group(1)), int(m.group(2)), m.group(3)
        y = int(yr) + (2000 if len(yr) == 2 else 0)
        toks.add("d:%04d-%02d-%02d" % (y, mo, da))
    for m in _DATE_ISO.finditer(t):
        toks.add("d:%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3))))
    rest = _DATE_ISO.sub(" ", _DATE_US.sub(" ", rest))
    for m in _NUM.finditer(rest):
        s = m.group(0).lstrip("0")
        if s and s not in YEAR_NOISE:
            toks.add("n:" + s)
    return toks


STOP = set("""the and for with that this from into onto than then there their they were was are
is be been being not but any all each per only also should must would could row rows line lines
value values amount amounts total totals flag flags reader record records page cell cells column
columns file document doc printed print shows shown show which where what when have has had its
it's above below after before between same other one two three none null true false""".split())


def keywords(text):
    return {w for w in re.findall(r"[a-z][a-z/&\-]{3,}", (text or "").casefold()) if w not in STOP}


MISMATCH_WORDS = ("mismatch", "differ", "discrep", "not match", "doesn't match", "does not match",
                  "don't match", "do not match", "stray", "duplicat", "invalid", "impossible", "error",
                  "missing", "typo", "unbalanc", "out of period", "outside", "inconsist",
                  "wrong", "incorrect", "suspicious", "corrected", "double", "merged", "both debit")
# Removed before matching: negated phrases ("not an error") and normal statement features that are
# informational, not data defects (a gap in a check-number sequence; excluding non-transaction rows is
# expected behaviour, so "exclud" alone is not a mismatch word -- real defects such as a stray value
# still match "stray"/"duplicat"/"mismatch").
_BENIGN_RE = re.compile(r"\b(not an? error|no errors?|not errors?)\b|missing (check|cheque)s?( numbers?)?"
                        r"|(check|cheque)( numbers?)? (sequence )?gaps?[^.]*")


def is_mismatch_flag(flag):
    txt = ((flag.get("code") or "") + " " + (flag.get("detail") or "")).casefold().replace("_", " ")
    txt = _BENIGN_RE.sub(" ", txt)
    return any(w in txt for w in MISMATCH_WORDS)


# ----------------------------------------------------------------------------- controls flattening
def _list_item_key(item, i, seen):
    if isinstance(item, dict):
        if "date" in item:
            k = str(item.get("date"))
        elif "account" in item:
            k = acct_code(item.get("account")) or norm_text(item.get("account"))
        else:
            k = str(i)
        n = seen.get(k, 0)
        seen[k] = n + 1
        return k if n == 0 else "%s#%d" % (k, n)
    return str(i)


def iter_control_leaves(obj, path=""):
    """Yield (path, parent, key, value) for every scalar leaf of a controls structure.
    Lists of dicts are keyed by date (daily_balances) or account code (GL accounts)."""
    if isinstance(obj, dict):
        for k in obj:
            v = obj[k]
            p = "%s.%s" % (path, k) if path else str(k)
            if isinstance(v, (dict, list)):
                yield from iter_control_leaves(v, p)
            else:
                yield p, obj, k, v
    elif isinstance(obj, list):
        seen = {}
        for i, item in enumerate(obj):
            k = _list_item_key(item, i, seen)
            p = "%s[%s]" % (path, k)
            if isinstance(item, dict):
                for kk in item:
                    vv = item[kk]
                    if kk in ("date", "account"):
                        continue  # identity fields, part of the path
                    pp = "%s.%s" % (p, kk)
                    if isinstance(vv, (dict, list)):
                        yield from iter_control_leaves(vv, pp)
                    else:
                        yield pp, item, kk, vv
            elif isinstance(item, list):
                yield from iter_control_leaves(item, p)
            else:
                yield p, obj, i, item


def flatten_controls(controls):
    return OrderedDict((p, v) for p, _, _, v in iter_control_leaves(controls or {}))


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


# ----------------------------------------------------------------------------- record keys (score + agree)
def rec_code(rec):
    return acct_code(rec.get("account"), rec.get("code"))


def score_key(doc_type, r):
    """Exact key used by score.py (as specified in GEN_SPEC C1.4)."""
    if doc_type in ("bank_statement", "credit_card_statement"):
        return (r.get("date"), r.get("amount_cents"))
    if doc_type == "general_ledger":
        return (rec_code(r), r.get("date"), r.get("amount_cents"), norm_num(r.get("num")))
    if doc_type == "trial_balance":
        return (rec_code(r), r.get("debit_cents") or 0, r.get("credit_cents") or 0)
    if doc_type == "balance_sheet":
        return (norm_label(r.get("label")), r.get("amount_cents"))
    if doc_type == "profit_and_loss":
        return (norm_label(r.get("label")), tuple(r.get("period_cents") or []), r.get("total_cents"))
    if doc_type == "sales_register":
        return (norm_num(r.get("invoice_no")), r.get("amount_cents"))
    if doc_type == "account_ledger":
        return (r.get("date"), norm_num(r.get("ref")), r.get("debit_cents") or 0, r.get("credit_cents") or 0)
    return (json.dumps(r, sort_keys=True),)


def agree_key(doc_type, r):
    """Key used by agree.py: score key plus date / check number where meaningful."""
    if doc_type == "bank_statement":
        return (r.get("date"), r.get("amount_cents"), norm_check(r.get("check_number")))
    if doc_type == "credit_card_statement":
        return (r.get("date"), r.get("amount_cents"), norm_num(r.get("reference")))
    if doc_type == "sales_register":
        return (norm_num(r.get("invoice_no")), r.get("date"), r.get("amount_cents"))
    return score_key(doc_type, r)


# non-key fields compared between matched records in agree.py
AGREE_FIELDS = {
    "bank_statement": ("description", "group", "balance_cents"),
    "credit_card_statement": ("transaction_date", "description", "group", "card_last4"),
    "general_ledger": ("account", "type", "name", "memo", "balance_cents"),
    "trial_balance": ("account",),
    "balance_sheet": ("section", "label"),
    "profit_and_loss": ("section", "label"),
    "sales_register": ("customer",),
    "account_ledger": ("description",),
}


def strip_truth_fields(doc):
    out = OrderedDict()
    for k in ("doc", "status", "doc_type", "records", "controls", "flags"):
        if k in doc:
            out[k] = doc[k]
    out["records"] = [{k: v for k, v in r.items() if k not in TRUTH_ONLY_RECORD_FIELDS}
                      for r in doc.get("records", [])]
    return out


def fmt_cents(c):
    if not is_int(c):
        return str(c)
    s = "-" if c < 0 else ""
    c = abs(c)
    return "%s%s.%02d" % (s, "{:,}".format(c // 100), c % 100)
