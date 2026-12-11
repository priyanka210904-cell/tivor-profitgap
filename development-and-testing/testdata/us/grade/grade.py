"""Grader for the blind US extraction test. Writes grade_results.json next to this file."""
import json, os, re, glob, difflib, collections
from decimal import Decimal

S = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # development-and-testing/testdata/, from here
KEY = f'{S}/us/keys'
RD = f'{S}/us/readers'
OUT = f'{S}/us/grade/grade_results.json'

FILES = sorted(os.path.basename(p)[:-5] for p in glob.glob(f'{KEY}/*.json'))
CTRL_FIELDS = ['total_assets', 'total_liabilities', 'total_equity', 'total_liabilities_and_equity',
               'revenue', 'net_income', 'eps_basic', 'eps_diluted', 'net_cash_operating', 'net_cash_investing',
               'net_cash_financing', 'net_change_in_cash', 'cash_beginning', 'cash_ending']
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def load(p):
    if not os.path.exists(p):
        return None
    j = json.load(open(p))
    if 'records' in j and '/readers/' in p:
        keep = [r for r in j['records'] if isinstance(r.get('value_cents', r.get('amount_cents')), int)]
        j['_ignored_non_money'] = len(j['records']) - len(keep)
        j['records'] = keep
    return j


def norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', (s or '').lower()).strip()


def sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def scale_tol(scale):
    return {'thousands': 50_000, 'millions': 50_000_000}.get(scale, 50)


# ---------------------------------------------------------------- financial statements
def fs_key_records(key):
    recs = []
    for r in key['records']:
        opt = bool(r.get('optional')) or r.get('section') == 'supplemental_on_face'
        if key['doc'].startswith('crown') and r['value_cents'] == 0:
            opt = True  # crown notes: printed '-' / 0 lines optional
        eps = r.get('unit') == 'cents_per_share'
        recs.append(dict(statement=r['statement'], period_end=r['period_end'], period_start=r.get('period_start'),
                         label=r['label'], value=r['value_cents'], optional=opt, eps=eps))
    for r in key.get('non_money_records', []):
        if r.get('kind') == 'eps' or r.get('value_cents_per_share') is not None:
            recs.append(dict(statement=r['statement'], period_end=r['period_end'], period_start=r.get('period_start'),
                             label=r['label'], value=r['value_cents_per_share'], optional=True, eps=True))
    return recs


def is_eps_reader(r):
    return r.get('unit') in ('cents_per_share', 'cents per share') or 'per share' in (r.get('label') or '').lower() \
        or 'per common share' in (r.get('label') or '').lower()


def fs_align(key, rd):
    tol = scale_tol(key['scale_printed'])
    K = fs_key_records(key)
    R = rd['records']
    cands = []
    for i, r in enumerate(R):
        for j, k in enumerate(K):
            if r.get('statement') != k['statement'] or r.get('period_end') != k['period_end']:
                continue
            t = 0.5 if (k['eps'] or is_eps_reader(r)) else tol
            if abs(r['value_cents'] - k['value']) < t:
                ls = sim(r.get('label'), k['label'])
                if k['eps'] != is_eps_reader(r) and ls < 0.5:
                    continue
                cands.append((-ls, abs(r['value_cents'] - k['value']), i, j))
    cands.sort()
    ur, uk, pairs = set(), set(), []
    for _, _, i, j in cands:
        if i in ur or j in uk:
            continue
        ur.add(i); uk.add(j); pairs.append((i, j, 'match'))
    # second pass: label alignment of leftovers -> value differences
    c2 = []
    for i, r in enumerate(R):
        if i in ur:
            continue
        for j, k in enumerate(K):
            if j in uk or r.get('statement') != k['statement'] or r.get('period_end') != k['period_end']:
                continue
            ls = sim(r.get('label'), k['label'])
            if ls >= 0.8:
                c2.append((-ls, i, j))
    c2.sort()
    for _, i, j in c2:
        if i in ur or j in uk:
            continue
        ur.add(i); uk.add(j); pairs.append((i, j, 'value_diff'))
    extras = [i for i in range(len(R)) if i not in ur]
    missed = [j for j in range(len(K)) if j not in uk]
    ps_err = []
    for i, j, st in pairs:
        if st == 'match' and K[j]['period_start'] and R[i].get('period_start') and R[i]['period_start'] != K[j]['period_start']:
            ps_err.append((R[i]['statement'], R[i]['period_end'], R[i]['period_start'], K[j]['period_start']))
    return K, R, pairs, extras, missed, sorted(set(ps_err))


def flat_controls(c, date=None, out=None):
    out = {} if out is None else out
    if isinstance(c, dict):
        for k, v in c.items():
            if DATE.match(str(k)):
                flat_controls(v, k, out)
            elif k in CTRL_FIELDS and date and (v is None or isinstance(v, (int, float))):
                out[(date, k)] = v
            else:
                flat_controls(v, date, out)
    return out


def fs_controls(key, rd):
    kc, rc = flat_controls(key['controls']), flat_controls(rd['controls'])
    tol = scale_tol(key['scale_printed'])
    ok, bad = 0, []
    for (d, f), kv in kc.items():
        rv = rc.get((d, f), 'MISSING')
        t = 0.5 if f.startswith('eps') else tol
        if kv is None:
            good = rv is None or rv == 'MISSING'
            if not good and key['doc'].startswith('taylor') and f == 'total_liabilities':
                good = True  # key note: total current liabilities accepted
        else:
            good = isinstance(rv, (int, float)) and abs(rv - kv) < t
        if good:
            ok += 1
        else:
            bad.append((d, f, rv, kv))
    return ok, len(kc), bad


def fs_identities(rd, scale):
    """Key-free checks on the reader's own output."""
    rc = flat_controls(rd['controls'])
    unit = {'thousands': 100_000, 'millions': 100_000_000}.get(scale, 100)
    dates = sorted({d for d, _ in rc})
    recs = rd['records']
    res = []

    def g(d, f):
        return rc.get((d, f))

    def chk(name, d, lhs, rhs, tol=0):
        if lhs is None or rhs is None:
            return
        res.append((name, d, abs(lhs - rhs) <= tol, lhs, rhs))

    for d in dates:
        chk('TA=TLE', d, g(d, 'total_assets'), g(d, 'total_liabilities_and_equity'))
        if g(d, 'total_liabilities') is not None and g(d, 'total_equity') is not None and g(d, 'total_liabilities_and_equity') is not None:
            chk('TL+TE=TLE', d, g(d, 'total_liabilities') + g(d, 'total_equity'), g(d, 'total_liabilities_and_equity'))
        parts = [g(d, x) for x in ('net_cash_operating', 'net_cash_investing', 'net_cash_financing')]
        if None not in parts:
            chk('CFO+CFI+CFF=chg', d, sum(parts), g(d, 'net_change_in_cash'))
        if g(d, 'cash_beginning') is not None and g(d, 'net_change_in_cash') is not None:
            chk('beg+chg=end', d, g(d, 'cash_beginning') + g(d, 'net_change_in_cash'), g(d, 'cash_ending'))
        bs_vals = [r['value_cents'] for r in recs if r['statement'] == 'balance_sheet' and r['period_end'] == d
                   and 'cash' in (r.get('label') or '').lower()]
        if g(d, 'cash_ending') is not None and bs_vals:
            res.append(('CF end cash = BS cash', d, g(d, 'cash_ending') in bs_vals, g(d, 'cash_ending'), bs_vals))
        ni_cf = [r['value_cents'] for r in recs if r['statement'] == 'cash_flow' and r['period_end'] == d
                 and 'net income' in (r.get('label') or '').lower()]
        if g(d, 'net_income') is not None and ni_cf:
            res.append(('IS NI = CF NI', d, g(d, 'net_income') in ni_cf, g(d, 'net_income'), ni_cf))
        # each control value present among that period's records
        for f in CTRL_FIELDS:
            v = g(d, f)
            if v is None:
                continue
            vals = [r['value_cents'] for r in recs if r['period_end'] == d]
            res.append((f'ctrl {f} in records', d, v in vals, v, None))
    if len(dates) == 2 and g(dates[1], 'cash_beginning') is not None and g(dates[0], 'cash_ending') is not None:
        chk('beg(cur)=end(prior)', dates[1], g(dates[1], 'cash_beginning'), g(dates[0], 'cash_ending'))
    # footing (key-free): every 'Total ...' / 'Net cash ...' row must equal the sum of a run of rows directly above it
    # (already-footed subtotals replace their components). 'net' lines after a 'less/accumulated' line collapse gross-less.
    for d in dates:
        for st in ('balance_sheet', 'cash_flow'):
            rows = [r for r in recs if r['statement'] == st and r['period_end'] == d]
            stack = []
            for r in rows:
                lb, v = norm(r.get('label')), r['value_cents']
                raw = (r.get('label') or '').strip()
                is_tot = lb.startswith('total') or lb.startswith('net cash') or (lb.startswith('net ') and 'activities' in lb) \
                    or re.match(r'^net (increase|decrease|change)', lb) is not None \
                    or (('increase' in lb or 'decrease' in lb) and 'in cash and cash equivalents' in lb) \
                    or 'gross' in lb or raw.startswith('[') or 'subtotal' in lb or 'unlabeled' in lb
                sec = norm(r.get('section'))
                if st == 'cash_flow' and ('beginning' in lb or 'end of' in lb or 'ending' in lb or lb.endswith(' end')
                                          or 'supplemental' in sec or 'noncash' in sec or 'unpaid' in lb
                                          or lb in ('income taxes paid', 'interest paid')):
                    continue
                if is_tot:
                    hit = None
                    for k in range(2, len(stack) + 1):
                        if sum(stack[-k:]) == v:
                            hit = k; break
                    if hit is None and len(stack) >= 1 and stack[-1] == v:
                        hit = 1
                    res.append((f'foot {st}: {r.get("label")[:50]}', d, hit is not None, sum(stack), v))
                    if hit:
                        del stack[-hit:]
                    stack.append(v)
                else:
                    if len(stack) >= 2 and 'net' in lb and (stack[-2] - stack[-1] == v or stack[-2] + stack[-1] == v):
                        stack[-2:] = [v]
                    else:
                        stack.append(v)
    # period consistency: balance-sheet dates == income/cash-flow period ends
    ends = {st: sorted({r['period_end'] for r in recs if r['statement'] == st}) for st in ('balance_sheet', 'income_statement', 'cash_flow')}
    res.append(('BS dates = IS/CF period ends', None, ends['balance_sheet'] == ends['income_statement'] == ends['cash_flow'], ends, None))
    # controls completeness (null allowed only for total_liabilities/total_equity, which may be unprinted)
    for d in dates:
        miss = [f for f in CTRL_FIELDS if f not in ('total_liabilities', 'total_equity') and g(d, f) is None]
        res.append(('controls complete', d, not miss, miss, None))
    return res


# ---------------------------------------------------------------- payment register
def pnorm(s):
    return re.sub(r'\s+', ' ', (s or '').upper()).strip()


def pay_align(key, rd):
    K = [dict(payee=pnorm(r['payee']), date=r['date'], value=r['amount_cents']) for r in key['records']]
    R = rd['records']
    pool = collections.defaultdict(list)
    for j, k in enumerate(K):
        pool[(k['payee'], k['date'], k['value'])].append(j)
    pairs, extras = [], []
    used = set()
    for i, r in enumerate(R):
        t = (pnorm(r['payee']), r['date'], r['amount_cents'])
        if pool[t]:
            j = pool[t].pop(0); used.add(j); pairs.append((i, j, 'match'))
        else:
            extras.append(i)
    missed = [j for j in range(len(K)) if j not in used]
    return K, R, pairs, extras, missed, []


def pay_controls(key, rd):
    kc = {pnorm(k): v for k, v in key['controls'].get('per_payee_totals', {}).items()}
    rc = {pnorm(k): v for k, v in (rd['controls'].get('per_payee_totals') or {}).items()}
    bad = [(p, rc.get(p), v) for p, v in kc.items() if rc.get(p) != v]
    extra = [p for p in rc if p not in kc]
    return len(kc) - len(bad), len(kc), bad + [(p, rc[p], None) for p in extra]


def pay_identities(rd, scale):
    sums = collections.Counter()
    for r in rd['records']:
        sums[pnorm(r['payee'])] += r['amount_cents']
    rc = {pnorm(k): v for k, v in (rd['controls'].get('per_payee_totals') or {}).items()}
    res = [(f'sum lines = printed total [{p}]', None, sums.get(p) == v, sums.get(p), v) for p, v in rc.items()]
    res.append(('every payee has printed total', None, set(sums) == set(rc), sorted(set(sums) ^ set(rc)), None))
    return res


# ---------------------------------------------------------------- SEFA
def sefa_align(key, rd):
    K = [dict(aln=r['aln'].strip(), value=r['amount_cents'], label=r['program']) for r in key['records']]
    R = rd['records']
    pairs, used, extras = [], set(), []
    for i, r in enumerate(R):
        js = [j for j, k in enumerate(K) if k['aln'] == str(r['aln']).strip() and j not in used]
        if not js:
            extras.append(i); continue
        j = js[0]; used.add(j)
        pairs.append((i, j, 'match' if abs(r['amount_cents'] - K[j]['value']) < 100 else 'value_diff'))
    return K, R, pairs, extras, [j for j in range(len(K)) if j not in used], []


def sefa_controls(key, rd):
    kv = key['controls']['total_federal_expenditures_cents']
    rv = rd['controls'].get('total_federal_expenditures_cents')
    ksub = key['controls'].get('subtotals_by_agency_cents', {})
    rsub = {}
    for k, v in (rd['controls'].get('subtotals_cents') or rd['controls'].get('agency_subtotals') or {}).items():
        rsub[norm(k.replace('Total ', ''))] = v['total_federal_expenditures_cents'] if isinstance(v, dict) else v
    ok, n, bad = int(rv == kv), 1, ([] if rv == kv else [('total', rv, kv)])
    for a, v in ksub.items():
        n += 1
        if rsub.get(norm(a)) == v:
            ok += 1
        else:
            bad.append((a, rsub.get(norm(a)), v))
    return ok, n, bad


def sefa_identities(rd, scale):
    tot = rd['controls'].get('total_federal_expenditures_cents')
    s = sum(r['amount_cents'] for r in rd['records'])
    res = [('sum awards = total', None, s == tot, s, tot)]
    rsub = rd['controls'].get('subtotals_cents') or rd['controls'].get('agency_subtotals') or {}
    by = collections.Counter()
    for r in rd['records']:
        by[norm(r['federal_agency'])] += r['amount_cents']
    for k, v in rsub.items():
        v = v['total_federal_expenditures_cents'] if isinstance(v, dict) else v
        res.append((f'agency lines = subtotal [{k}]', None, by.get(norm(k.replace('Total ', ''))) == v, by.get(norm(k.replace('Total ', ''))), v))
    res.append(('sum subtotals = total', None, sum((v['total_federal_expenditures_cents'] if isinstance(v, dict) else v) for v in rsub.values()) == tot, None, tot))
    return res


# ---------------------------------------------------------------- MTS (government tables)
def colnorm(c):
    return norm((c or '').replace('|', ' '))


def mts_ctx(r):
    if 'row_path' in r:
        return [x for x in r['row_path']]
    if 'path' in r:
        parts = [p.strip() for p in r['path'].split('>')]
        return parts[:-1]
    return []


def mts_key_ctx(k):
    return [x for x in (k.get('section'), k.get('parent_label')) if x]


def mts_align(key, rd):
    tol = 50_000_000
    K = [dict(table=k['table'], column=colnorm(k['column']), label=k['line_label'], ctx=mts_key_ctx(k),
              value=k['value_cents'], printed=k.get('printed_millions')) for k in key['records']]
    R = rd['records']

    def ctx_ok(r, k):
        rc = ' / '.join(norm(x) for x in mts_ctx(r))
        return all(norm(x) in rc for x in k['ctx'])

    cands = []
    for i, r in enumerate(R):
        for j, k in enumerate(K):
            if r['table'] != k['table'] or colnorm(r['column']) != k['column']:
                continue
            ls = sim(r['line_label'], k['label'])
            if ls < 0.85 or not ctx_ok(r, k):
                continue
            cands.append((-ls, i, j))
    cands.sort()
    ur, uk, pairs = set(), set(), []
    for _, i, j in cands:
        if i in ur or j in uk:
            continue
        ur.add(i); uk.add(j)
        pairs.append((i, j, 'match' if abs(R[i]['value_cents'] - K[j]['value']) < tol else 'value_diff'))
    extras = [i for i in range(len(R)) if i not in ur]
    missed = [j for j in range(len(K)) if j not in uk]
    return K, R, pairs, extras, missed, []


def mts_controls(key, rd):
    """Reader controls use free-form keys; check every numeric leaf equals a key value of the same table."""
    kvals = collections.defaultdict(list)
    for k in key['records']:
        kvals[k['table']].append(k['value_cents'])
    for t, d in key['controls'].items():
        if isinstance(d, dict):
            kvals[t] += [v for v in d.values() if isinstance(v, (int, float))]
    ok, n, bad = 0, 0, []

    def walk(t, path, v):
        nonlocal ok, n
        if isinstance(v, dict):
            for a, b in v.items():
                walk(t, path + [a], b)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            n += 1
            if any(abs(v - x) < 50_000_000 for x in kvals[t]):
                ok += 1
            else:
                bad.append(('/'.join(map(str, path)), v, None))
    for t, d in (rd['controls'] or {}).items():
        if t in ('Table 1', 'Table 3'):
            walk(t, [t], d)
    return ok, n, bad


def mts_identities(rd, scale):
    R = rd['records']
    M = 100_000_000  # $1m in cents
    res = []

    def ctxs(r):
        return ' / '.join(norm(x) for x in mts_ctx(r))
    # Table 1
    t1 = [r for r in R if r['table'] == 'Table 1']
    for fy in ('FY 2025', 'FY 2026'):
        rows = [r for r in t1 if norm(fy) in ctxs(r) or norm(fy) in norm(r['line_label'])]
        for col in ('receipts', 'outlays', 'deficit surplus'):
            months = [r['value_cents'] for r in rows if colnorm(r['column']) == col and 'year to date' not in norm(r['line_label'])]
            ytd = [r['value_cents'] for r in rows if colnorm(r['column']) == col and 'year to date' in norm(r['line_label'])]
            if ytd:
                res.append((f'T1 {fy} sum months = YTD [{col}]', None, abs(sum(months) - ytd[0]) <= M * (len(months) // 2 + 1), sum(months), ytd[0]))
        labels = sorted({(r['line_label'], ctxs(r)) for r in rows})
        for lbl, cx in labels:
            v = {colnorm(r['column']): r['value_cents'] for r in rows if r['line_label'] == lbl and ctxs(r) == cx}
            if len(v) == 3:
                res.append((f'T1 {fy} {lbl}: outlays-receipts=deficit', None, abs(v['outlays'] - v['receipts'] - v['deficit surplus']) <= M, v['outlays'] - v['receipts'], v['deficit surplus']))
    # Table 3
    t3 = [r for r in R if r['table'] == 'Table 3']
    cols = sorted({colnorm(r['column']) for r in t3})
    for col in cols:
        rows = [r for r in t3 if colnorm(r['column']) == col]

        def find(lbl, parent=None):
            for r in rows:
                if norm(r['line_label']) == norm(lbl) and (parent is None or norm(parent) in ctxs(r)):
                    return r['value_cents']
        tr, to, sd = find('Total Receipts'), find('Total Outlays'), find('Surplus (+) or Deficit (-)')
        for tot, par in ((tr, 'Total Receipts'), (to, 'Total Outlays'), (sd, 'Surplus')):
            on, off = find('(On-Budget)', par), find('(Off-Budget)', par)
            if tot is not None and on is not None and off is not None:
                res.append((f'T3 {par} = on+off [{col}]', None, abs(on + off - tot) <= M, on + off, tot))
        if None not in (tr, to, sd):
            res.append((f'T3 receipts-outlays=surplus [{col}]', None, abs(tr - to - sd) <= M, tr - to, sd))
        rec = [r['value_cents'] for r in rows if 'budget receipts' in ctxs(r) and norm(r['line_label']) not in ('total receipts', 'on budget', 'off budget')]
        if tr is not None:
            res.append((f'T3 receipt lines sum = total [{col}]', None, abs(sum(rec) - tr) <= M * (len(rec) // 2 + 1), sum(rec), tr))
        out = [r['value_cents'] for r in rows if 'budget outlays' in ctxs(r) and norm(r['line_label']) not in ('total outlays', 'on budget', 'off budget', 'surplus or deficit')
               and 'surplus' not in ctxs(r) and 'total outlays' not in ctxs(r)]
        if to is not None:
            res.append((f'T3 outlay lines sum = total [{col}]', None, abs(sum(out) - to) <= M * (len(out) // 2 + 1), sum(out), to))
    return res


# ---------------------------------------------------------------- tuples for key-free comparisons
def tuples(doc_type, rd, keep_zero=False):
    out = collections.Counter()
    for r in rd['records']:
        if doc_type == 'financial_statements':
            if r['value_cents'] == 0 and not keep_zero:
                continue
            out[(r['statement'], r['period_end'], r['value_cents'])] += 1
        elif doc_type == 'payment_register':
            out[(pnorm(r['payee']), r['date'], r['amount_cents'])] += 1
        elif doc_type == 'sefa':
            out[(str(r['aln']).strip(), r['amount_cents'])] += 1
        else:
            out[(r['table'], colnorm(r['column']), r['value_cents'])] += 1
    return out


ALIGN = {'financial_statements': (fs_align, fs_controls, fs_identities),
         'payment_register': (pay_align, pay_controls, pay_identities),
         'sefa': (sefa_align, sefa_controls, sefa_identities),
         'government_tables': (mts_align, mts_controls, mts_identities)}


def rec_desc(doc_type, r):
    if doc_type == 'financial_statements':
        return f"{r.get('statement')} {r.get('period_end')} '{r.get('label')}' {r.get('value_cents', r.get('value'))}"
    if doc_type == 'payment_register':
        return f"{r.get('payee')} {r.get('date')} {r.get('amount_cents', r.get('value'))}"
    if doc_type == 'sefa':
        return f"{r.get('aln')} {r.get('amount_cents', r.get('value'))}"
    return f"{r.get('table')} [{r.get('column')}] {'/'.join(mts_ctx(r)) if 'line_label' in r and ('row_path' in r or 'path' in r) else '/'.join(r.get('ctx', []))} '{r.get('line_label', r.get('label'))}' {r.get('value_cents', r.get('value'))}"


def grade_one(key, rd):
    dt = key['doc_type']
    al, ct, idf = ALIGN[dt]
    K, R, pairs, extras, missed, ps_err = al(key, rd)
    req = [j for j, k in enumerate(K) if not k.get('optional')]
    matched_k = {j for i, j, s in pairs if s == 'match'}
    rec_ok = sum(1 for j in req if j in matched_k)
    prec_ok = sum(1 for i, j, s in pairs if s == 'match')
    ok, n, bad = ct(key, rd)
    ids = idf(rd, key['scale_printed'])
    return dict(
        doc_type=dt, n_reader=len(R), n_key=len(K), n_required=len(req),
        recall=rec_ok, precision_matched=prec_ok,
        value_diffs=[dict(reader=rec_desc(dt, R[i]), key=rec_desc(dt, K[j])) for i, j, s in pairs if s == 'value_diff'],
        extras=[rec_desc(dt, R[i]) for i in extras],
        extras_raw=[R[i] for i in extras],
        missed_required=[rec_desc(dt, K[j]) for j in missed if not K[j].get('optional')],
        missed_optional=len([j for j in missed if K[j].get('optional')]),
        period_start_errors=ps_err,
        controls_ok=ok, controls_n=n, controls_bad=bad,
        scale_reader=rd.get('scale_printed'), scale_key=key['scale_printed'], status=rd.get('status'), ignored_non_money=rd.get('_ignored_non_money', 0),
        identities=[dict(name=a, period=b, ok=c, lhs=d, rhs=e) for a, b, c, d, e in ids],
    )


def main():
    out = {}
    for f in FILES:
        key = load(f'{KEY}/{f}.json')
        for rdr in 'AB':
            for ver, suf in (('v1', '.v1.json'), ('final', '.json')):
                rd = load(f'{RD}/{rdr}/{f}{suf}')
                if rd is None:
                    continue
                out[f'{f}|{rdr}|{ver}'] = grade_one(key, rd)
    # A vs B, v1 and final
    ab = {}
    for f in FILES:
        dt = load(f'{KEY}/{f}.json')['doc_type']
        for ver, suf in (('v1', '.v1.json'), ('final', '.json')):
            a, b = load(f'{RD}/A/{f}{suf}'), load(f'{RD}/B/{f}{suf}')
            ta, tb = tuples(dt, a, True), tuples(dt, b, True)
            ab[f'{f}|{ver}'] = dict(common=sum((ta & tb).values()), a_only=[list(t) for t in (ta - tb).elements()],
                                    b_only=[list(t) for t in (tb - ta).elements()], na=sum(ta.values()), nb=sum(tb.values()))
    # twins
    twins = [('taylor_devices_FY2024_annual_report.pdf', 'taylor_devices_FY2024_10K_Financial_Report.xlsx'),
             ('crown_crafts_FY2024_annual_report.pdf', 'crown_crafts_FY2024_10K_Financial_Report.xlsx'),
             ('espey_FY2024_10K_converted.docx', 'espey_FY2024_10K_Financial_Report.xlsx')]
    tw = {}
    for p, x in twins:
        for rdr in 'AB':
            for ver, suf in (('v1', '.v1.json'), ('final', '.json')):
                a, b = load(f'{RD}/{rdr}/{p}{suf}'), load(f'{RD}/{rdr}/{x}{suf}')
                ta, tb = tuples('financial_statements', a), tuples('financial_statements', b)
                tw[f'{p}~{x}|{rdr}|{ver}'] = dict(common=sum((ta & tb).values()), first_only=[list(t) for t in (ta - tb).elements()],
                                                   second_only=[list(t) for t in (tb - ta).elements()], n1=sum(ta.values()), n2=sum(tb.values()))
    json.dump(dict(grades=out, ab=ab, twins=tw), open(OUT, 'w'), indent=1, default=str)
    print('wrote', OUT)


if __name__ == '__main__':
    main()
