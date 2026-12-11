import json, re, sys, pdfplumber
SRC='/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/meridian_card_statement_may2024.pdf'
OUT=sys.argv[1] if len(sys.argv)>1 else '/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/readers/A/meridian_card_statement_may2024.pdf.json'
def cents(s):
    s=s.replace('$','').replace(',','').replace('+','').replace('=','').strip()
    neg=s.startswith('-'); s=s.lstrip('-')
    a,b=s.split('.'); v=int(a)*100+int(b)
    return -v if neg else v
pdf=pdfplumber.open(SRC)
pages=[p.extract_text() for p in pdf.pages]
alltext='\n'.join(pages)
flags=[]
m=re.search(r'(\w+) (\d+) - (\w+) (\d+), (\d{4})',alltext)
months={m_:i+1 for i,m_ in enumerate(['January','February','March','April','May','June','July','August','September','October','November','December'])}
start_m,end_m,year=months[m.group(1)],months[m.group(3)],int(m.group(5))
def iso(md):
    mm,dd=map(int,md.split('/'))
    y=year if mm<=end_m else year-1  # statement within one year here
    import datetime
    try: return datetime.date(y,mm,dd).isoformat()
    except ValueError:
        flags.append({'code':'invalid_date','detail':f'{md} invalid'}); return None
GROUPS={'Payments and Other Credits':'payments_and_other_credits','Purchases and Adjustments':'purchases_and_adjustments','Fees Charged':'fees_charged','Interest Charged':'interest_charged'}
TOTALS={'TOTAL PAYMENTS AND OTHER CREDITS':'payments_and_other_credits','TOTAL PURCHASES AND ADJUSTMENTS':'purchases_and_adjustments','TOTAL FEES CHARGED':'fees_charged','TOTAL INTEREST CHARGED':'interest_charged'}
row=re.compile(r'^(\d\d/\d\d) (\d\d/\d\d) (.+?) (?:(\d{4}) )?(\d{4}) (-?[\d,]+\.\d\d)$')
records=[]; group_totals={}; group=None
for pi,t in enumerate(pages[1:],start=2):
    in_tx=False
    for line in t.split('\n'):
        line=line.strip()
        if line=='Transactions': in_tx=True
        g=line.replace(' (continued)','')
        if g in GROUPS: group=GROUPS[g]; in_tx=True; continue
        if line.startswith('2024 Totals') or line.startswith('Interest Charge Calculation'): group=None
        for k,v in TOTALS.items():
            if line.startswith(k):
                group_totals[v]=cents(line.split()[-1])
        mm=row.match(line)
        if mm and group:
            td,pd,desc,ref,acct,amt=mm.groups()
            records.append({'date':iso(pd),'transaction_date':iso(td),'description':desc,'amount_cents':cents(amt),
                            'group':group,'reference':ref,'card_last4':acct})
        elif re.match(r'^\d\d/\d\d \d\d/\d\d ',line):
            flags.append({'code':'unparsed_row','detail':f'page {pi}: {line}'})
def summ(label):
    mm=re.search(re.escape(label)+r'\s+([=+\-]?\$[\d,]+\.\d\d)',alltext); return cents(mm.group(1)) if mm else None
controls={'previous_balance_cents':summ('Previous Balance'),'new_balance_cents':summ('New Balance Total'),'group_totals':group_totals,
  'summary_lines_cents':{'payments_and_other_credits':summ('Payments and Other Credits'),'balance_transfer_activity':summ('Balance Transfer Activity'),
   'cash_advance_activity':summ('Cash Advance Activity'),'purchases_and_adjustments':summ('Purchases and Adjustments'),
   'fees_charged':summ('Fees Charged'),'interest_charged':summ('Interest Charged')}}
FINAL='--v1' not in sys.argv
if FINAL:
    for g,tot in group_totals.items():
        s=sum(r['amount_cents'] for r in records if r['group']==g)
        if s!=tot: flags.append({'code':'group_total_mismatch','detail':f'{g}: records sum {s} vs printed {tot}, diff {s-tot}'})
    for g,v in controls['summary_lines_cents'].items():
        if g in group_totals and v!=group_totals[g]:
            flags.append({'code':'summary_vs_section_total_mismatch','detail':f'{g}: page-1 summary {v} vs section total {group_totals[g]}'})
    s=sum(r['amount_cents'] for r in records)
    if controls['previous_balance_cents']+s!=controls['new_balance_cents']:
        flags.append({'code':'balance_mismatch','detail':f"previous+sum={controls['previous_balance_cents']+s} vs new {controls['new_balance_cents']}"})
    for r in records:
        if r['transaction_date'] and r['transaction_date']<f'{year}-{start_m:02d}-{int(m.group(2)):02d}':
            flags.append({'code':'transaction_before_cycle','detail':f"{r['transaction_date']} {r['description']} ref {r['reference']} posted {r['date']} (transaction date precedes cycle start; posting date inside cycle)"})
        if r['group']=='purchases_and_adjustments' and r['amount_cents']<0:
            flags.append({'code':'credit_in_purchases_section','detail':f"{r['description']} {r['amount_cents']} listed under Purchases and Adjustments (netted into section total)"})
        if r['card_last4']!='4417':
            pass
    n2291=sum(1 for r in records if r['card_last4']=='2291')
    if n2291: flags.append({'code':'employee_card_transactions','detail':f'{n2291} transactions on card 2291 (statement: employee card issued on this account)'})
    nr=sum(1 for r in records if r['reference'] is None)
    if nr: flags.append({'code':'missing_reference','detail':f'{nr} rows (fee/interest) have no printed reference number'})
out={'doc':'meridian_card_statement_may2024.pdf','status':'extracted','doc_type':'credit_card_statement','records':records,'controls':controls,'flags':flags}
json.dump(out,open(OUT,'w'),indent=1)
print(len(records),json.dumps(controls),json.dumps(flags,indent=0))
