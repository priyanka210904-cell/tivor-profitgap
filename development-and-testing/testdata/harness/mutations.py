"""Mutation operators M1..M11 shared by mutate.py and plant.py.

Each operator: op(doc, rng) -> info dict (describing what changed) or None if not applicable.
The doc is mutated in place (callers pass a deep copy). Operators never produce a no-op:
they retry internally and return None when no changing mutation is possible.
"""
import copy
import datetime as _dt
from collections import defaultdict

from common import parse_date, month_of, acct_code, iter_control_leaves, is_int

MUTATIONS = ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M11"]
DESCR = {
    "M1": "drop a record", "M2": "duplicate a record", "M3": "transpose two digits of an amount",
    "M4": "flip a sign", "M5": "swap amounts of two records (sum-preserving)",
    "M6": "shift a date 1-5 days within the period", "M7": "move a record to another group/account",
    "M8": "change a control value", "M9": "move x cents between two records (sum-preserving)",
    "M10": "decimal slip x10 or /10", "M11": "change a text field only",
}
TRIES = 60


# ----------------------------------------------------------------------------- amount slots
def slots(dt, rec):
    """Amount cells of a record that a reader could misread: list of (field, index|None)."""
    if dt == "profit_and_loss":
        s = [("period_cents", i) for i, v in enumerate(rec.get("period_cents") or []) if v]
        if rec.get("total_cents"):
            s.append(("total_cents", None))
        return s
    if dt in ("trial_balance", "account_ledger"):
        return [(f, None) for f in ("debit_cents", "credit_cents") if rec.get(f)]
    return [("amount_cents", None)] if rec.get("amount_cents") else []


def get(rec, slot):
    f, i = slot
    return rec[f][i] if i is not None else rec.get(f)


def put(rec, slot, v):
    f, i = slot
    if i is not None:
        rec[f][i] = v
    else:
        rec[f] = v


def bucket(dt, rec, slot):
    """Records in the same bucket share a printed subtotal: swaps/moves inside keep sums."""
    if dt in ("bank_statement", "credit_card_statement"):
        return rec.get("group")
    if dt == "general_ledger":
        return acct_code(rec.get("account"))
    if dt in ("trial_balance", "account_ledger"):
        return slot[0]
    if dt == "balance_sheet":
        return rec.get("section")
    if dt == "profit_and_loss":
        return (rec.get("section"), slot)
    if dt == "sales_register":
        return month_of(rec.get("date"))
    return None


def _pick_rec_slot(doc, rng, avoid=()):
    dt = doc["doc_type"]
    cand = [(i, s) for i, r in enumerate(doc["records"]) if i not in avoid for s in slots(dt, r)]
    return rng.choice(cand) if cand else None


TEXT_FIELDS = {
    "bank_statement": ("description",), "credit_card_statement": ("description",),
    "general_ledger": ("name", "memo"), "sales_register": ("customer",),
    "account_ledger": ("description",), "trial_balance": ("account",),
    "balance_sheet": ("label",), "profit_and_loss": ("label",),
}


# ----------------------------------------------------------------------------- operators
def m1_drop(doc, rng, avoid=()):
    idx = [i for i in range(len(doc["records"])) if i not in avoid]
    if not idx:
        return None
    i = rng.choice(idx)
    rec = doc["records"].pop(i)
    return {"indices": [i], "removed": rec}


def m2_dup(doc, rng, avoid=()):
    idx = [i for i in range(len(doc["records"])) if i not in avoid]
    if not idx:
        return None
    i = rng.choice(idx)
    doc["records"].insert(i + 1, copy.deepcopy(doc["records"][i]))
    return {"indices": [i, i + 1]}


def _transpose(v, rng):
    s = str(abs(v))
    pos = [k for k in range(len(s) - 1) if s[k] != s[k + 1]]
    if not pos:
        return None
    k = rng.choice(pos)
    t = s[:k] + s[k + 1] + s[k] + s[k + 2:]
    return int(t) * (-1 if v < 0 else 1)


def m3_transpose(doc, rng, avoid=()):
    for _ in range(TRIES):
        p = _pick_rec_slot(doc, rng, avoid)
        if not p:
            return None
        i, s = p
        old = get(doc["records"][i], s)
        new = _transpose(old, rng)
        if new is not None and new != old:
            put(doc["records"][i], s, new)
            return {"indices": [i], "field": s, "before": old, "after": new}
    return None


def m4_flip(doc, rng, avoid=()):
    p = _pick_rec_slot(doc, rng, avoid)
    if not p:
        return None
    i, s = p
    r = doc["records"][i]
    old = get(r, s)
    if doc["doc_type"] in ("trial_balance", "account_ledger"):
        other = "credit_cents" if s[0] == "debit_cents" else "debit_cents"
        r[s[0]] = 0
        r[other] = (r.get(other) or 0) + old
        return {"indices": [i], "field": s, "before": old, "after": "moved to %s" % other}
    put(r, s, -old)
    return {"indices": [i], "field": s, "before": old, "after": -old}


def _pairs(doc, avoid):
    dt = doc["doc_type"]
    b = defaultdict(list)
    for i, r in enumerate(doc["records"]):
        if i in avoid:
            continue
        for s in slots(dt, r):
            b[bucket(dt, r, s)].append((i, s))
    return {k: v for k, v in b.items() if len(v) >= 2}


def m5_swap(doc, rng, avoid=()):
    b = _pairs(doc, avoid)
    keys = sorted(b, key=str)
    for _ in range(TRIES):
        if not keys:
            return None
        lst = b[rng.choice(keys)]
        (i, s), (j, t) = rng.sample(lst, 2)
        if i == j:
            continue
        vi, vj = get(doc["records"][i], s), get(doc["records"][j], t)
        if vi == vj:
            continue
        put(doc["records"][i], s, vj)
        put(doc["records"][j], t, vi)
        return {"indices": [i, j], "field": s, "before": [vi, vj], "after": [vj, vi]}
    return None


def m6_shift_date(doc, rng, avoid=()):
    ds = [parse_date(r.get("date")) for r in doc["records"]]
    ok = [d for d in ds if d]
    if not ok:
        return None
    lo, hi = min(ok), max(ok)
    idx = [i for i, d in enumerate(ds) if d and i not in avoid]
    for _ in range(TRIES):
        if not idx:
            return None
        i = rng.choice(idx)
        delta = rng.choice([-1, 1]) * rng.randint(1, 5)
        nd = ds[i] + _dt.timedelta(days=delta)
        if lo <= nd <= hi and nd != ds[i]:
            old = doc["records"][i]["date"]
            doc["records"][i]["date"] = nd.isoformat()
            return {"indices": [i], "field": ["date", None], "before": old, "after": nd.isoformat()}
    return None


def m7_move(doc, rng, avoid=()):
    dt = doc["doc_type"]
    recs = doc["records"]
    idx = [i for i in range(len(recs)) if i not in avoid]
    if not idx:
        return None
    for _ in range(TRIES):
        i = rng.choice(idx)
        r = recs[i]
        if dt in ("bank_statement", "credit_card_statement"):
            opts = sorted({x.get("group") for x in recs if x.get("group") != r.get("group")}, key=str)
            if not opts:
                return None
            old, new = r.get("group"), rng.choice(opts)
            r["group"] = new
            return {"indices": [i], "field": ["group", None], "before": old, "after": new}
        if dt == "general_ledger":
            accts = [a["account"] for a in (doc["controls"].get("accounts") or [])]
            opts = [a for a in accts if acct_code(a) != acct_code(r.get("account"))]
            if not opts:
                return None
            old, new = r.get("account"), rng.choice(opts)
            r["account"] = new
            return {"indices": [i], "field": ["account", None], "before": old, "after": new}
        if dt == "trial_balance":
            opts = [x for x in recs if acct_code(x.get("account"), x.get("code")) != acct_code(r.get("account"), r.get("code"))]
            if not opts:
                return None
            o = rng.choice(opts)
            old = [r.get("account"), r.get("code")]
            r["account"], r["code"] = o.get("account"), o.get("code")
            return {"indices": [i], "field": ["account", None], "before": old, "after": [r["account"], r["code"]]}
        if dt == "balance_sheet":
            opts = [s for s in ("assets", "liabilities", "equity") if s != r.get("section")]
            old, new = r.get("section"), rng.choice(opts)
            r["section"] = new
            return {"indices": [i], "field": ["section", None], "before": old, "after": new}
        if dt == "profit_and_loss":
            secs = sorted({x.get("section") for x in recs} | {"expenses", "other_expenses"})
            opts = [s for s in secs if s != r.get("section")]
            old, new = r.get("section"), rng.choice(opts)
            r["section"] = new
            return {"indices": [i], "field": ["section", None], "before": old, "after": new}
        return None  # sales_register, account_ledger: no groups
    return None


def m8_control(doc, rng, avoid=()):
    leaves = [(p, parent, k, v) for p, parent, k, v in iter_control_leaves(doc.get("controls") or {}) if is_int(v)]
    if not leaves:
        return None
    p, parent, k, v = rng.choice(leaves)
    kind = rng.choice(["transpose", "delta", "slip"])
    new = None
    if kind == "transpose":
        new = _transpose(v, rng)
    elif kind == "slip":
        new = v * 10 if rng.random() < 0.5 else int(round(v / 10))
    if new is None or new == v:
        new = v + rng.choice([-1, 1]) * rng.randint(1, 100000)
    parent[k] = new
    return {"indices": [], "control": p, "before": v, "after": new}


def m9_move_cents(doc, rng, avoid=()):
    b = _pairs(doc, avoid)
    keys = sorted(b, key=str)
    dt = doc["doc_type"]
    for _ in range(TRIES):
        if not keys:
            return None
        lst = b[rng.choice(keys)]
        (i, s), (j, t) = rng.sample(lst, 2)
        if i == j:
            continue
        x = rng.randint(1, 5000)
        vi, vj = get(doc["records"][i], s), get(doc["records"][j], t)
        ni, nj = vi + x, vj - x
        if dt in ("trial_balance", "account_ledger") and (ni <= 0 or nj <= 0):
            continue
        if (vi > 0) != (ni > 0) or (vj > 0) != (nj > 0) or ni == 0 or nj == 0:
            continue  # keep signs so the error stays "hidden" in sign-sensitive groups
        put(doc["records"][i], s, ni)
        put(doc["records"][j], t, nj)
        return {"indices": [i, j], "field": s, "before": [vi, vj], "after": [ni, nj], "x_cents": x}
    return None


def m10_slip(doc, rng, avoid=()):
    for _ in range(TRIES):
        p = _pick_rec_slot(doc, rng, avoid)
        if not p:
            return None
        i, s = p
        old = get(doc["records"][i], s)
        new = old * 10 if rng.random() < 0.5 else int(round(old / 10))
        if new != old and new != 0:
            put(doc["records"][i], s, new)
            return {"indices": [i], "field": s, "before": old, "after": new}
    return None


def m11_text(doc, rng, avoid=()):
    dt = doc["doc_type"]
    recs = doc["records"]
    fields = TEXT_FIELDS.get(dt, ())
    for _ in range(TRIES):
        idx = [i for i in range(len(recs)) if i not in avoid]
        if not idx or not fields:
            return None
        i = rng.choice(idx)
        f = rng.choice(fields)
        r = recs[i]
        old = r.get(f)
        if dt in ("trial_balance", "balance_sheet", "profit_and_loss"):
            code = acct_code(old, r.get("code") if dt == "trial_balance" else None)
            if not code or not isinstance(old, str):
                continue
            # keep the account code, change the name part only
            if old.strip().startswith(code):
                new = "%s Misc %s" % (code, old.strip()[len(code):].strip())
            else:
                new = "Misc " + old
        else:
            others = sorted({x.get(f) for x in recs if isinstance(x.get(f), str) and x.get(f) != old})
            if others:
                new = rng.choice(others)
            elif isinstance(old, str) and old:
                new = old + " X"
            else:
                continue
        if new == old:
            continue
        r[f] = new
        return {"indices": [i], "field": [f, None], "before": old, "after": new}
    return None


OPS = {"M1": m1_drop, "M2": m2_dup, "M3": m3_transpose, "M4": m4_flip, "M5": m5_swap, "M6": m6_shift_date,
       "M7": m7_move, "M8": m8_control, "M9": m9_move_cents, "M10": m10_slip, "M11": m11_text}
