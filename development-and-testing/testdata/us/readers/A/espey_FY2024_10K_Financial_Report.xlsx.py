import openpyxl, json, re, sys, datetime
from decimal import Decimal, ROUND_HALF_UP
SRC='/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/espey_FY2024_10K_Financial_Report.xlsx'
OUT=sys.argv[1] if len(sys.argv)>1 else __file__[:-3]+'.json'
wb=openpyxl.load_workbook(SRC,data_only=True)
SHEETS={'balance_sheet':'Balance Sheets','income_statement':'Statements of Comprehensive Inc','cash_flow':'Statements of Cash Flows'}
MON={m:i+1 for i,m in enumerate(['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'])}
def pdate(s):
    m=re.match(r'(\w{3})\.? (\d{1,2}), (\d{4})',s.strip()); return datetime.date(int(m[3]),MON[m[1]],int(m[2]))
def cents(v): return int((Decimal(str(v))*100).quantize(Decimal(1),ROUND_HALF_UP))
flags=[]; records=[]; scale=set()
for st,name in SHEETS.items():
    ws=wb[name]; rows=[list(r) for r in ws.iter_rows(values_only=True)]
    title=rows[0][0]
    scale.add('thousands' if 'thousand' in title.lower() else 'millions' if 'million' in title.lower() else 'units')
    # find header row with dates
    hdr_i=next(i for i,r in enumerate(rows) if any(isinstance(c,str) and re.match(r'\w{3}\. \d{1,2}, \d{4}',c) for c in r[1:]))
    months=None
    if hdr_i>0:
        mm=[c for c in rows[0][1:] if isinstance(c,str) and 'Months Ended' in c]
        if mm: months=int(re.match(r'(\d+) Months',mm[0])[1])
    cols=[]
    for j,c in enumerate(rows[hdr_i]):
        if j==0 or not isinstance(c,str): continue
        pe=pdate(c); ps=None
        if st!='balance_sheet':
            y,m=pe.year,pe.month-months+1
            while m<=0: m+=12; y-=1
            ps=datetime.date(y,m,1) if pe.day>=28 else None
        cols.append((j,pe,ps))
    for r in rows[hdr_i+1:]:
        label=r[0]
        if not isinstance(label,str): continue
        label=label.strip()
        if '(in Shares)' in label:
            flags.append({'code':'excluded_share_count','detail':f'{st}: "{label}" is a share count, not money; excluded from records'}); continue
        for j,pe,ps in cols:
            v=r[j] if j<len(r) else None
            if isinstance(v,(int,float)) and not isinstance(v,bool):
                records.append({'statement':st,'label':label,'period_end':pe.isoformat(),
                    'period_start':ps.isoformat() if ps else None,'value_cents':cents(v)})
def get(st,pred):
    out={}
    for rec in records:
        if rec['statement']==st and pred(rec['label'].lower()): out.setdefault(rec['period_end'],rec['value_cents'])
    return out
ctrl={}
B={'total_assets':lambda l:l=='total assets','total_liabilities':lambda l:l=='total liabilities',
   'total_equity':lambda l:l=="total stockholders' equity",'total_liabilities_and_equity':lambda l:l.startswith('total liabilities and')}
I={'revenue':lambda l:l=='net sales','net_income':lambda l:l=='net income','eps_basic':lambda l:l.startswith('basic (in dollars'),'eps_diluted':lambda l:l.startswith('diluted (in dollars')}
C={'net_cash_operating':lambda l:l.startswith('net cash provided by operating'),'net_cash_investing':lambda l:l.startswith('net cash used in investing'),
   'net_cash_financing':lambda l:l.startswith('net cash used in financing'),'net_change_in_cash':lambda l:l.startswith('increase (decrease) in cash'),
   'cash_beginning':lambda l:'beginning of the year' in l,'cash_ending':lambda l:'end of the year' in l}
for st,d in (('balance_sheet',B),('income_statement',I),('cash_flow',C)):
    pes=sorted({r['period_end'] for r in records if r['statement']==st})
    for k,f in d.items():
        g=get(st,f)
        for pe in pes: ctrl.setdefault(pe,{})[k]=g.get(pe)
flags.append({'code':'income_statement_source','detail':'Income statement taken from "Statements of Comprehensive Income"; OCI lines and total comprehensive income included as printed.'})
flags.append({'code':'eps_units','detail':'EPS records/controls stored as cents per share (e.g. $2.34 -> 234).'})
flags.append({'code':'blank_cells','detail':'Cells printed blank (no amount) are not emitted as records, e.g. Income tax receivable 2024, Deferred tax asset 2023, Deferred tax liabilities 2024, Income taxes payable 2023, Proceeds from grant award 2023, Proceeds from exercise of stock options 2023.'})
flags.append({'code':'period_start_derived','detail':'period_start derived from "12 Months Ended" header (Jul 1 of prior year).'})
flags.append({'code':'supplemental_included','detail':'Cash flow "Income taxes paid" (supplemental schedule printed on the statement) included.'})
out={'doc':'espey_FY2024_10K_Financial_Report.xlsx','status':'extracted','doc_type':'financial_statements',
     'scale_printed':scale.pop() if len(scale)==1 else 'mixed','records':records,'controls':ctrl,'flags':flags}
json.dump(out,open(OUT,'w'),indent=1)
print(len(records))
