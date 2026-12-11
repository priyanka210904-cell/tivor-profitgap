import openpyxl, json, re, sys, datetime
from decimal import Decimal, ROUND_HALF_UP
D = '/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/'
SRC = D + 'corpus/espey_FY2024_10K_Financial_Report.xlsx'
OUT = D + 'readers/B/espey_FY2024_10K_Financial_Report.xlsx.json'
if len(sys.argv) > 1: OUT = sys.argv[1]
wb = openpyxl.load_workbook(SRC, data_only=True)
flags = []

def find_sheet(prefix):
    for ws in wb.worksheets:
        t = str(ws['A1'].value or '')
        if t.startswith(prefix) and 'Parenthetical' not in t:
            return ws
    raise SystemExit('missing ' + prefix)

SCALES = {'USD ($)': ('units', 1), "USD ($) $ in Thousands": ('thousands', 1000), "USD ($) $ in Millions": ('millions', 10**6)}
def scale_of(title):
    t = title.split(' - ', 1)[1] if ' - ' in title else ''
    if 'Thousand' in t: return 'thousands', 1000
    if 'Million' in t: return 'millions', 10**6
    if t.startswith('USD'): return 'units', 1
    raise SystemExit('unknown scale ' + title)

def pdate(s):
    return datetime.datetime.strptime(s.replace('.', ''), '%b %d, %Y').date()

def months_back(d, m):
    # period start = day after the same date m months earlier
    y, mo = d.year, d.month - m
    while mo <= 0: mo += 12; y -= 1
    import calendar
    day = min(d.day, calendar.monthrange(y, mo)[1])
    # month-end convention
    if d.day == calendar.monthrange(d.year, d.month)[1]: day = calendar.monthrange(y, mo)[1]
    return datetime.date(y, mo, day) + datetime.timedelta(days=1)

def num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool): return Decimal(str(v))
    if isinstance(v, str):
        s = v.strip().replace('$', '').replace(',', '')
        if not s: return None
        neg = s.startswith('(') and s.endswith(')')
        s = s.strip('()')
        try: x = Decimal(s)
        except Exception: return None
        return -x if neg else x
    return None

def cents(x, mult):
    return int((x * mult * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))

records = []; scales = set(); controls = {}
def extract(prefix, stmt):
    ws = find_sheet(prefix)
    rows = list(ws.iter_rows(values_only=True))
    title = rows[0][0]; sname, mult = scale_of(title); scales.add(sname)
    ncol = len(rows[0])
    if stmt == 'balance_sheet':
        ends = [pdate(rows[0][c]) for c in range(1, ncol)]; starts = [None]*len(ends); body = rows[1:]
    else:
        hdr = rows[0][1]; m = re.match(r'(\d+) Months Ended', hdr)
        months = int(m.group(1))
        ends = [pdate(rows[1][c]) for c in range(1, ncol)]
        starts = [months_back(e, months) for e in ends]
        body = rows[2:]
    out = []
    for r in body:
        label = (r[0] or '').strip()
        if not label: continue
        for c, (e, s) in enumerate(zip(ends, starts), start=1):
            x = num(r[c])
            if x is None: continue
            if stmt == 'income_statement' and '(in Shares)' in label:
                out.append(('shares', label, e, x)); continue
            if stmt == 'income_statement' and 'per share' in label.lower():
                v = int((x * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))  # $/share -> cents/share, no scale
            else:
                v = cents(x, mult)
            rec = {'statement': stmt, 'label': label, 'period_end': e.isoformat(),
                   'period_start': s.isoformat() if s else None, 'value_cents': v}
            records.append(rec); out.append(('rec', label, e, v))
    return ends, out

def get(out, e, pred):
    m = [v for k, l, d, v in out if k == 'rec' and d == e and pred(l.lower())]
    return m[0] if len(m) == 1 else (None if not m else m)

be, bo = extract('Balance Sheets', 'balance_sheet')
ie, io = extract('Statements of Comprehensive Income', 'income_statement')
ce, co = extract('Statements of Cash Flows', 'cash_flow')

for e in be:
    controls[e.isoformat()] = {
        'total_assets': get(bo, e, lambda l: l == 'total assets'),
        'total_liabilities': get(bo, e, lambda l: l == 'total liabilities'),
        'total_equity': get(bo, e, lambda l: l == "total stockholders' equity"),
        'total_liabilities_and_equity': get(bo, e, lambda l: l == "total liabilities and stockholders' equity")}
for e in ie:
    first = [v for k, l, d, v in io if k == 'rec' and d == e][0]
    controls.setdefault(e.isoformat(), {}).update({
        'revenue': first,
        'net_income': get(io, e, lambda l: l == 'net income'),
        'eps_basic': get(io, e, lambda l: l.startswith('basic') and 'per share' in l),
        'eps_diluted': get(io, e, lambda l: l.startswith('diluted') and 'per share' in l)})
for e in ce:
    controls.setdefault(e.isoformat(), {}).update({
        'net_cash_operating': get(co, e, lambda l: l.startswith('net cash') and 'operating' in l),
        'net_cash_investing': get(co, e, lambda l: l.startswith('net cash') and 'investing' in l),
        'net_cash_financing': get(co, e, lambda l: l.startswith('net cash') and 'financing' in l),
        'net_change_in_cash': get(co, e, lambda l: 'in cash and cash equivalents' in l and ('increase' in l or 'decrease' in l)),
        'cash_beginning': get(co, e, lambda l: l.startswith('cash and cash equivalents, beginning')),
        'cash_ending': get(co, e, lambda l: l.startswith('cash and cash equivalents, end'))})

flags.append({'code': 'excluded_share_counts', 'detail': 'Weighted average shares outstanding (Basic/Diluted, in Shares) are share counts, not money; excluded from records.'})
flags.append({'code': 'eps_unit', 'detail': 'EPS lines stored as cents per share (printed in dollars per share; dollar scale not applied).'})
flags.append({'code': 'comprehensive_income_included', 'detail': 'Statement is titled Statements of Comprehensive Income; OCI lines (unrealized gain/loss, total comprehensive income) kept under income_statement.'})
flags.append({'code': 'supplemental_cash_flow_included', 'detail': 'Supplemental Schedule of Cash Flow Information (Income taxes paid) printed at foot of cash flow statement; included as cash_flow records.'})
flags.append({'code': 'period_start_derived', 'detail': 'period_start derived from "12 Months Ended" header and period_end (day after same date 12 months earlier).'})
flags.append({'code': 'blank_cells', 'detail': 'Blank cells (e.g. Income tax receivable 2024, Deferred tax asset 2023, Proceeds from grant award 2023) produce no record; not converted to zero.'})
flags.append({'code': 'excluded_sheets', 'detail': 'Parenthetical sheets, equity statement, cover, notes and detail sheets ignored per instruction.'})

doc = {'doc': 'espey_FY2024_10K_Financial_Report.xlsx', 'status': 'extracted', 'doc_type': 'financial_statements',
       'scale_printed': scales.pop() if len(scales) == 1 else 'mixed', 'records': records, 'controls': controls, 'flags': flags}
json.dump(doc, open(OUT, 'w'), indent=1)
print(len(records), 'records ->', OUT)
