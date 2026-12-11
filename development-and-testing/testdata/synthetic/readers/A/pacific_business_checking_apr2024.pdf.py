import pdfplumber, re, json, sys, os
SRC = '/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/stress/corpus/pacific_business_checking_apr2024.pdf'
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pacific_business_checking_apr2024.pdf.json')
if len(sys.argv) > 1: OUT = sys.argv[1]
AMT = re.compile(r'^\$?([\d,]+\.\d\d)$')
def cents(s): return int(round(float(s.replace('$','').replace(',',''))*100))
pdf = pdfplumber.open(SRC)
flags = []
full = '\n'.join(pg.extract_text() or '' for pg in pdf.pages)
year = int(re.search(r'(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, (\d{4})', full).group(1))
m = re.search(r'Beginning balance on (\d+/\d+) \$?([\d,]+\.\d\d)', full); opening = cents(m.group(2))
m = re.search(r'Deposits/Credits ([\d,]+\.\d\d)', full); summ_cr = cents(m.group(1))
m = re.search(r'Withdrawals/Debits - ?([\d,]+\.\d\d)', full); summ_dr = cents(m.group(1))
ends = re.findall(r'Ending balance on (\d+/\d+) \$?([\d,]+\.\d\d)', full)
closing = cents(ends[0][1])
for d, v in ends[1:]:
    if cents(v) != closing: flags.append({'code':'ending_balance_mismatch','detail':f'Ending balance printed {ends[0][1]} vs {v}'})
m = re.search(r'Totals \$?([\d,]+\.\d\d) \$?([\d,]+\.\d\d)', full); tot_cr, tot_dr = cents(m.group(1)), cents(m.group(2))
if tot_cr != summ_cr or tot_dr != summ_dr:
    flags.append({'code':'summary_vs_totals_mismatch','detail':f'p1 summary credits {summ_cr} debits {summ_dr} vs p5 Totals {tot_cr} {tot_dr}'})

def iso(md, page):
    mo, dy = map(int, md.split('/'))
    import datetime
    try: return datetime.date(year, mo, dy).isoformat()
    except ValueError:
        flags.append({'code':'invalid_date','detail':f'page {page}: {md}'}); return None

recs = []
for pg in pdf.pages:
    ws = pg.extract_words(keep_blank_chars=False)
    hdr = [w for w in ws if w['text']=='Debits' and w['x1']>480]
    if not hdr: continue
    h = hdr[0]; top0 = h['bottom']
    cr_x1 = [w for w in ws if w['text']=='Credits' and abs(w['top']-h['top'])<2][0]['x1']
    dr_x1 = h['x1']
    bal_x1 = [w for w in ws if w['text']=='balance' and abs(w['top']-h['top'])<2][0]['x1']
    foot = min([w['top'] for w in ws if w['text'].startswith('©')] + [pg.height])
    body = [w for w in ws if top0 < w['top'] < foot - 1]
    # group into lines
    lines = []
    for w in sorted(body, key=lambda w:(round(w['top']), w['x0'])):
        if lines and abs(lines[-1][0]['top']-w['top'])<2: lines[-1].append(w)
        else: lines.append([w])
    for ln in lines:
        ln.sort(key=lambda w:w['x0'])
        first = ln[0]
        is_new = first['x0'] < 60 and re.fullmatch(r'\d{1,2}/\d{1,2}', first['text'])
        if not is_new and first['x0'] < 60:
            # stop at non-transaction content (e.g. summary lines)
            break
        cr = dr = bal = None; desc=[]; chk=None
        for w in ln[1:] if is_new else ln:
            t = w['text']; mm = AMT.match(t)
            if mm and abs(w['x1']-cr_x1)<3: cr = cents(t)
            elif mm and abs(w['x1']-dr_x1)<3: dr = cents(t)
            elif mm and abs(w['x1']-bal_x1)<3: bal = cents(t)
            elif is_new and chk is None and not desc and w['x0']<110 and re.fullmatch(r'\d+', t): chk = t
            else: desc.append(t)
        if is_new:
            if (cr is None) == (dr is None):
                flags.append({'code':'row_amount_ambiguous','detail':f'page {pg.page_number} y={first["top"]:.0f}: {" ".join(desc)}'})
            amt = cr if cr is not None else -dr if dr is not None else None
            recs.append({'date':iso(first['text'],pg.page_number),'description':' '.join(desc),'amount_cents':amt,
                         'group':'deposits_credits' if cr is not None else 'withdrawals_debits','check_number':chk,'balance_cents':bal,
                         '_page':pg.page_number})
        else:
            if cr is not None or dr is not None or bal is not None:
                flags.append({'code':'amount_on_continuation_line','detail':f'page {pg.page_number}: {" ".join(w["text"] for w in ln)}'})
            recs[-1]['description'] += ' ' + ' '.join(desc)

nums = sorted(int(r['check_number']) for r in recs if r['check_number'])
if nums:
    miss = [n for n in range(nums[0], nums[-1]+1) if n not in nums]
    if miss: flags.append({'code':'check_sequence_gaps','detail':f'Informational: checks {nums[0]}-{nums[-1]} paid; numbers not in this statement: {miss} (not an error by itself; may be outstanding/void)'})
daily = [{'date':r['date'],'balance_cents':r['balance_cents']} for r in recs if r['balance_cents'] is not None]
for r in recs: r.pop('_page')
out = {'doc':os.path.basename(SRC),'status':'extracted','doc_type':'bank_statement','records':recs,
       'controls':{'opening_balance_cents':opening,'closing_balance_cents':closing,
                   'group_totals':{'deposits_credits':tot_cr,'withdrawals_debits':-tot_dr},'daily_balances':daily},
       'flags':flags}
json.dump(out, open(OUT,'w'), indent=1)
print(len(recs), 'records')
