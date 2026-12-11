import json, re, sys, pdfplumber
SRC='/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/tea_check_register_FY2023_X.pdf'
OUT=sys.argv[1] if len(sys.argv)>1 else '/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/readers/B/tea_check_register_FY2023_X.pdf.json'
def cents(s):
    neg = s.startswith('(') or s.startswith('-')
    v = int(s.strip('()-').replace(',','').replace('.',''))
    assert re.fullmatch(r'\(?-?[\d,]+\.\d\d\)?', s), s
    return -v if neg else v
AMT=r'(\(?-?[\d,]+\.\d\d\)?)'
recs=[]; totals={}; flags=[]; cur=None; unparsed=[]
with pdfplumber.open(SRC) as pdf:
    for pi,pg in enumerate(pdf.pages,1):
        for ln in (pg.extract_text() or '').splitlines():
            ln=ln.strip()
            if not ln or ln.startswith('TEA FY2023 Payments'): continue
            m=re.fullmatch(r'(.+?) - Total '+AMT, ln)
            if m: totals[m.group(1)]=cents(m.group(2)); continue
            m=re.fullmatch(r'(?:(.+?) )?(\d\d)/(\d\d)/(\d\d) '+AMT, ln)
            if m:
                if m.group(1): cur=m.group(1)
                recs.append({'payee':cur,'date':f'20{m.group(4)}-{m.group(2)}-{m.group(3)}',
                             'amount_cents':cents(m.group(5)),'reference':None,'other':{'page':pi}})
                continue
            m=re.fullmatch(r'(?:Grand )?Total '+AMT, ln)
            if m: totals['__grand__']=cents(m.group(1)); continue
            unparsed.append((pi,ln))
for p,l in unparsed: flags.append({'code':'unparsed_line','detail':f'p{p}: {l}'})
controls={'per_payee_totals':{k:v for k,v in totals.items() if k!='__grand__'}}
if '__grand__' in totals: controls['total_cents']=totals['__grand__']
else: flags.append({'code':'no_grand_total','detail':'No grand total printed; only per-payee totals.'})
flags.append({'code':'no_reference','detail':'Register prints no check/warrant numbers; reference=null for all lines.'})
# checks
for payee,t in controls['per_payee_totals'].items():
    s=sum(r['amount_cents'] for r in recs if r['payee']==payee)
    if s!=t: flags.append({'code':'payee_total_mismatch','detail':f'{payee}: lines {s} vs printed {t} diff {s-t}'})
missing=set(r['payee'] for r in recs)-set(controls['per_payee_totals'])
for p in missing: flags.append({'code':'payee_without_total','detail':p})
json.dump({'doc':'tea_check_register_FY2023_X.pdf','status':'extracted','doc_type':'payment_register',
 'scale_printed':'units','records':recs,'controls':controls,'flags':flags},open(OUT,'w'),indent=1)
print(len(recs), controls, flags)
