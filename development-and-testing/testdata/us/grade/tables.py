import json
d=json.load(open('grade_results.json'))
short={'crown_crafts_FY2024_10K_Financial_Report.xlsx':'Crown XLSX','crown_crafts_FY2024_annual_report.pdf':'Crown PDF (ARS)',
 'espey_FY2024_10K_Financial_Report.xlsx':'Espey XLSX','espey_FY2024_10K_converted.docx':'Espey DOCX',
 'taylor_devices_FY2024_10K_Financial_Report.xlsx':'Taylor XLSX','taylor_devices_FY2024_annual_report.pdf':'Taylor PDF (ARS)',
 'tea_check_register_FY2023_Q.pdf':'TEA register Q','tea_check_register_FY2023_X.pdf':'TEA register X',
 'town_of_lowell_VT_single_audit_FY2024.pdf':'Lowell VT SEFA','us_treasury_MTS_2026-08.pdf':'Treasury MTS Aug-2026'}
out=['| File | Reader | Ver | Recall (required key facts) | Precision (reader values = key) | Value errors | Controls vs key | Identities tie (no key) | Scale | Verdict |','|---|---|---|---|---|---|---|---|---|---|']
for k,g in d['grades'].items():
  f,r,v=k.split('|')
  idok=sum(i['ok'] for i in g['identities']); idn=len(g['identities'])
  err=len(g['value_diffs'])+len(g['extras'])
  perfect = g['recall']==g['n_required'] and g['precision_matched']==g['n_reader'] and g['controls_ok']==g['controls_n'] and idok==idn and not g['period_start_errors']
  verdict='PASS' if perfect else ('PASS (control gap)' if g['recall']==g['n_required'] and g['precision_matched']==g['n_reader'] and idok==idn else 'FAIL')
  verdict = 'PASS values, controls missing' if g['controls_n']==0 else verdict
  ctrl=f"{g['controls_ok']}/{g['controls_n']}" if g['controls_n'] else 'none emitted'
  ps=' +period_start' if g['period_start_errors'] else ''
  out.append(f"| {short[f]} | {r} | {v} | {g['recall']}/{g['n_required']} | {g['precision_matched']}/{g['n_reader']} | {err}{ps} | {ctrl} | {idok}/{idn} | {g['scale_reader']} ({'ok' if g['scale_reader']==g['scale_key'] else 'WRONG'}) | {verdict} |")
open('table_main.md','w').write('\n'.join(out)+'\n')
t=['| Twin pair | Reader | Ver | Non-zero values in both | Only in first | Only in second |','|---|---|---|---|---|---|']
for k,v in d['twins'].items():
  pair,r,ver=k.split('|'); a,b=pair.split('~')
  t.append(f"| {short[a]} vs {short[b]} | {r} | {ver} | {v['common']} | {len(v['first_only'])} | {len(v['second_only'])} |")
open('table_twins.md','w').write('\n'.join(t)+'\n')
t=['| File | Ver | A records | B records | Identical | A only | B only |','|---|---|---|---|---|---|---|']
for k,v in d['ab'].items():
  f,ver=k.split('|')
  t.append(f"| {short[f]} | {ver} | {v['na']} | {v['nb']} | {v['common']} | {len(v['a_only'])} | {len(v['b_only'])} |")
open('table_ab.md','w').write('\n'.join(t)+'\n')
