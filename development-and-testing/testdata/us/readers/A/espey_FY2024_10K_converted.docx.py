#!/usr/bin/env python
"""Recipe: Espey Mfg FY2024 10-K (docx) -> primary financial statements JSON (SCHEMA_US financial_statements)."""
import json, re, sys, os, datetime
from decimal import Decimal
import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, '..', '..', 'corpus', 'espey_FY2024_10K_converted.docx')
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'espey_FY2024_10K_converted.docx.json')
MONTHS = {m: i for i, m in enumerate(['january','february','march','april','may','june','july','august',
          'september','october','november','december'], 1)}
TITLES = [('balance_sheet', re.compile(r'^balance sheets?$', re.I)),
          ('income_statement', re.compile(r'^statements? of (comprehensive )?(income|operations)', re.I)),
          ('cash_flow', re.compile(r'^statements? of cash flows?$', re.I))]

d = docx.Document(SRC)
flags = []

def clean(s): return s.replace('\xa0', ' ').strip()

# walk body, remember preceding paragraphs for each table
blocks = []; prev = []
for el in d.element.body.iterchildren():
    tag = el.tag.split('}')[1]
    if tag == 'p':
        t = clean(Paragraph(el, d).text)
        if t: prev.append(t)
    elif tag == 'tbl':
        blocks.append((prev[-6:], Table(el, d))); prev = []

# scale detection over whole document paragraphs near statements
scale = 'units'
def row_cells(row):
    out = []; seen = set()
    for c in row.cells:
        if id(c._tc) in seen: continue
        seen.add(id(c._tc)); out.append(clean(c.text))
    return out

NUM = re.compile(r'^\(?-?[\d,]*\.?\d+$')
def parse_tokens(tokens):
    vals = []; i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in ('', '$'): i += 1; continue
        if t in ('—', '–', '-'): vals.append(Decimal(0)); vals[-1] = ('dash', 0); i += 1; continue
        if t == ')': i += 1; continue
        m = re.match(r'^\$?\s*(\()?\s*(-?[\d,]*\.?\d+)\s*(\))?%?$', t)
        if m:
            neg = bool(m.group(1)) or m.group(2).startswith('-')
            v = Decimal(m.group(2).replace(',', '').lstrip('-'))
            vals.append(('num', -v if neg else v))
        else:
            return None
        i += 1
    return vals

records = []; controls = {}; found = {}
for prevp, tbl in blocks:
    stmt = None; tidx = None
    for k, p in enumerate(prevp):
        for name, rx in TITLES:
            if rx.match(p): stmt = name; tidx = k
    if not stmt or stmt in found: continue
    # period-end date text, e.g. "June 30, 2024 and 2023" or "Years Ended June 30, 2024 and 2023"
    dtxt = next((p for p in prevp[tidx:] if re.search(r'(january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}', p, re.I)), None)
    md = re.search(r'(\w+)\s+(\d{1,2}),', dtxt)
    month, day = MONTHS[md.group(1).lower()], int(md.group(2))
    years_ended = bool(re.search(r'years? ended', dtxt, re.I))
    rows = [row_cells(r) for r in tbl.rows]
    years = [int(x) for x in rows[0] if re.fullmatch(r'(19|20)\d\d', x)]
    for txt in ' '.join(prevp).split():
        pass
    if any(re.search(r'in (thousands|millions)', p, re.I) for p in prevp):
        flags.append({'code': 'scale_check', 'detail': f'{stmt}: scale text found near title'})
    found[stmt] = {'years': years, 'date_text': dtxt}
    ends = [datetime.date(y, month, day) for y in years]
    def start_of(e):
        if stmt == 'balance_sheet': return None
        s = datetime.date(e.year - 1, e.month, e.day) + datetime.timedelta(days=1)
        return s.isoformat()
    section = None; unl = 0
    for r in rows[1:]:
        label = r[0]
        vals = parse_tokens(r[1:])
        if vals is None:
            flags.append({'code': 'unparsed_row', 'detail': f'{stmt}: {r}'}); continue
        if not vals:
            section = label or None  # blank spacer row ends a section
            continue
        if len(vals) != len(years):
            flags.append({'code': 'column_mismatch', 'detail': f'{stmt}: {label!r} has {len(vals)} values for {len(years)} columns'}); continue
        if not label:
            unl += 1
            label = '[unlabeled subtotal]'
            flags.append({'code': 'unlabeled_line', 'detail': f'{stmt}: a subtotal row prints no label (section {section!r}); stored with label "[unlabeled subtotal]"'})
        is_eps = stmt == 'income_statement' and section and 'per share' in section.lower()
        is_shares = stmt == 'income_statement' and section and 'number of shares' in section.lower()
        for (kind, v), e in zip(vals, ends):
            rec = {'statement': stmt, 'label': label, 'section': section,
                   'period_end': e.isoformat(), 'period_start': start_of(e)}
            if is_shares:
                rec['value_cents'] = None; rec['unit'] = 'shares'; rec['value'] = int(v)
            else:
                rec['value_cents'] = int(v * 100)  # whole dollars printed; EPS dollars -> cents
                if is_eps: rec['unit'] = 'cents_per_share'
            if kind == 'dash': rec['printed_as_dash'] = True
            records.append(rec)
        if label.lower().startswith('supplemental') or (section and section.lower().startswith('supplemental')):
            pass

for s in ('balance_sheet', 'income_statement', 'cash_flow'):
    if s not in found: flags.append({'code': 'statement_missing', 'detail': s})

def get(stmt, pred, pe, section_pred=None):
    hits = [r for r in records if r['statement'] == stmt and r['period_end'] == pe and pred(r['label'].lower())
            and (section_pred is None or section_pred((r['section'] or '').lower()))]
    if len(hits) > 1: flags.append({'code': 'ambiguous_control', 'detail': f'{stmt} {pe}: {[h["label"] for h in hits]}'})
    return hits[0]['value_cents'] if hits else None

for pe in sorted({r['period_end'] for r in records}):
    c = {}
    c['total_assets'] = get('balance_sheet', lambda l: l == 'total assets', pe)
    c['total_liabilities'] = get('balance_sheet', lambda l: l == 'total liabilities', pe)
    c['total_equity'] = get('balance_sheet', lambda l: l.startswith("total stockholders") or l.startswith("total shareholders"), pe)
    c['total_liabilities_and_equity'] = get('balance_sheet', lambda l: l.startswith('total liabilities and'), pe)
    inc = [r for r in records if r['statement'] == 'income_statement' and r['period_end'] == pe and r['value_cents'] is not None]
    c['revenue'] = inc[0]['value_cents'] if inc else None
    c['revenue_label'] = inc[0]['label'] if inc else None
    c['net_income'] = get('income_statement', lambda l: l == 'net income', pe)
    c['eps_basic'] = get('income_statement', lambda l: l == 'basic', pe, lambda s: 'per share' in s)
    c['eps_diluted'] = get('income_statement', lambda l: l == 'diluted', pe, lambda s: 'per share' in s)
    c['net_cash_operating'] = get('cash_flow', lambda l: l.startswith('net cash') and 'operating' in l, pe)
    c['net_cash_investing'] = get('cash_flow', lambda l: l.startswith('net cash') and 'investing' in l, pe)
    c['net_cash_financing'] = get('cash_flow', lambda l: l.startswith('net cash') and 'financing' in l, pe)
    c['net_change_in_cash'] = get('cash_flow', lambda l: 'in cash and cash equivalents' in l and ('increase' in l or 'decrease' in l), pe)
    c['cash_beginning'] = get('cash_flow', lambda l: l.startswith('cash and cash equivalents') and 'beginning' in l, pe)
    c['cash_ending'] = get('cash_flow', lambda l: l.startswith('cash and cash equivalents') and 'end of' in l, pe)
    controls[pe] = c

flags.append({'code': 'scale', 'detail': 'No "in thousands/millions" caption on any statement; amounts printed in whole dollars (e.g. 4,351,970) -> scale units.'})
flags.append({'code': 'period_start_derived', 'detail': 'period_start derived from "Years Ended June 30" (start = prior June 30 + 1 day); not printed as a date.'})
flags.append({'code': 'dash_as_zero', 'detail': 'Cells printed as an em dash stored as 0 with printed_as_dash=true.'})
flags.append({'code': 'comprehensive_income', 'detail': 'Income statement is a combined "Statements of Comprehensive Income"; OCI lines and total comprehensive income included as printed.'})
flags.append({'code': 'share_counts', 'detail': 'Weighted average share counts kept as records with unit="shares", value_cents=null (not money).'})
flags.append({'code': 'supplemental_cash_flow', 'detail': 'Cash flow table includes "Supplemental Schedule of Cash Flow Information: Income taxes paid"; kept as a record with that section.'})
flags.append({'code': 'excluded', 'detail': 'Statement of changes in stockholders\' equity, notes, MD&A cash-flow summary table and quarterly data excluded per instruction.'})

out = {'doc': 'espey_FY2024_10K_converted.docx', 'status': 'extracted', 'doc_type': 'financial_statements',
       'scale_printed': scale, 'records': records, 'controls': controls, 'flags': flags}
json.dump(out, open(OUT, 'w'), indent=1)
print(len(records), 'records ->', OUT)
