# FAC single audit: Town of Lowell, VT FY2024 (report_id 2024-12-GSAFAC-0000381814)

## Downloaded (2026-10-01, UA "TivorResearch/1.0 research@example.com")
| File | URL | Size | sha256 |
|---|---|---|---|
| ustest/corpus/town_of_lowell_VT_single_audit_FY2024.pdf | https://app.fac.gov/dissemination/report/pdf/2024-12-GSAFAC-0000381814 (302 to signed S3 us-gov-west-1 URL) | 625,993 B | 42ed5e41f505e6e869e057131642152cf9ff984c3295008e220aed75b3c248f2 |
| ustest_private/raw/fac_federal_awards.json | https://api.fac.gov/federal_awards?report_id=eq.2024-12-GSAFAC-0000381814 (X-Api-Key: DEMO_KEY) | 977 B | 7a88b19ca88101ab61594fdc567b733117a93c3c974ec3e768a802e26c02a8f7 |
| ustest_private/raw/fac_general.json | https://api.fac.gov/general?report_id=eq.2024-12-GSAFAC-0000381814 | 582 B | 835011a82d1c1d0e6a35e87e17e8b68647e44eb881a451815f1bf86686128170 |

PDF: v1.6, 44 pages, full text layer on every page (pymupdf + pdfplumber). SEFA = Schedule 2 on PDF page 37 (printed page 34). Basis: cash basis (modified cash basis statements).

## Key
ustest_private/key/town_of_lowell_VT_single_audit_FY2024.pdf.json, doc_type sefa, 3 records, total 77,293,100 cents ($772,931). Built by ustest_private/build_key_fac.py.
- Amounts: API federal_awards.amount_expended x100; total from general.total_amount_expended. Sum of lines = total.
- Cross-check: script regex-matched each ALN line and "Total Federal Awards" in the PDF text; all equal, no flags.
- Lines: 97.036 Disaster Grants-PA $10,824 (via VT Dept of Public Safety); 20.205 Highway Planning & Construction $695,136 (via VT Agency of Transportation, major program); 21.019 COVID-19 Coronavirus Relief Fund $66,971 (direct).

## Doubts
- Agency names, pass-through entity names and pass-through IDs come from the printed PDF, not the API (federal_awards has no such fields; /passthrough endpoint not in approved download list). The API's is_passthrough_award="N" means no subawards made, not "no pass-through entity" — is_direct="N" for 97.036 and 20.205 agrees with the PDF.
- Program name text differs between API (upper case, "CORONAVIRUS RELIEF FUND") and PDF ("COVID 19-Coronavirus Relief Fund"); scorer must match on ALN.
- Small doc: only 3 records, so it tests table parsing/hierarchy (agency > pass-through > program) more than volume.
