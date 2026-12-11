import json, re, sys, pdfplumber, os
SRC='/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/ustest/corpus/tea_check_register_FY2023_Q.pdf'
OUT=sys.argv[1] if len(sys.argv)>1 else os.path.join(os.path.dirname(os.path.abspath(__file__)),'tea_check_register_FY2023_Q.pdf.json')
AMT=r'(-?\(?-?[\d,]+\.\d{2}\)?)'
def cents(s):
    neg=s.startswith('(') or s.startswith('-')
    v=int(s.strip('()-').replace(',','').replace('.',''))
    return -v if neg else v
pay=re.compile(r'^(?:(.*?)\s+)?(\d{2})/(\d{2})/(\d{2})\s+'+AMT+r'$')
tot=re.compile(r'^(.*?)\s+-\s+Total\s+'+AMT+r'$')
gtot=re.compile(r'^(Grand Total|Total)\s+'+AMT+r'$',re.I)
recs=[];per={};flags=[];grand=None;cur=None;unparsed=[]
with pdfplumber.open(SRC) as pdf:
    for pi,pg in enumerate(pdf.pages,1):
        for ln in (pg.extract_text() or '').split('\n'):
            ln=ln.strip()
            if not ln or ln.startswith('TEA FY2023 Payments'): continue
            m=tot.match(ln)
            if m:
                name=m.group(1).strip()
                if name!=cur: flags.append({'code':'total_name_mismatch','detail':f'p{pi}: total for {name!r} while current payee {cur!r}'})
                per[name]=per.get(name,0)+cents(m.group(2)); cur=None; continue
            m=gtot.match(ln)
            if m: grand=cents(m.group(2)); continue
            m=pay.match(ln)
            if m:
                if m.group(1): cur=m.group(1).strip()
                if cur is None:
                    flags.append({'code':'orphan_line','detail':f'p{pi}: {ln}'}); continue
                mm,dd,yy=m.group(2),m.group(3),m.group(4)
                recs.append({'payee':cur,'date':f'20{yy}-{mm}-{dd}','amount_cents':cents(m.group(5)),'reference':None,'other':{'page':pi}})
                continue
            unparsed.append(f'p{pi}: {ln}')
for u in unparsed: flags.append({'code':'unparsed_line','detail':u})
controls={'per_payee_totals':per}
if grand is not None: controls['total_cents']=grand
flags.append({'code':'no_reference_printed','detail':'Register prints only payee, payment date and amount; no check/warrant numbers, so reference is null.'})
flags.append({'code':'no_grand_total_printed' if grand is None else 'grand_total_printed','detail':'Only per-vendor totals printed.' if grand is None else ''})
# identity checks
sums={}
for r in recs: sums[r['payee']]=sums.get(r['payee'],0)+r['amount_cents']
for p in sorted(set(sums)|set(per)):
    if sums.get(p)!=per.get(p):
        flags.append({'code':'payee_total_mismatch','detail':f'{p}: lines {sums.get(p)} vs printed {per.get(p)} diff {(sums.get(p) or 0)-(per.get(p) or 0)}'})
if grand is not None and grand!=sum(sums.values()):
    flags.append({'code':'grand_total_mismatch','detail':f'lines {sum(sums.values())} vs printed {grand}'})
doc={'doc':os.path.basename(SRC),'status':'extracted','doc_type':'payment_register','scale_printed':'units','records':recs,'controls':controls,'flags':flags}
json.dump(doc,open(OUT,'w'),indent=1)
print(len(recs),'records',len(per),'payees; computed sum',sum(sums.values()));print(json.dumps(flags,indent=1))
