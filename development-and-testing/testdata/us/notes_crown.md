# Crown Crafts FY2024 (FYE 2024-03-31): download and answer-key notes

## Downloaded (2026-10-01, curl -L --compressed, UA "TivorResearch/1.0 research@example.com", 3 requests, 1 s apart)
| File | URL | Bytes | sha256 |
|---|---|---|---|
| ustest/corpus/crown_crafts_FY2024_annual_report.pdf | https://www.sec.gov/Archives/edgar/data/25895/000143774924022222/crowncrafts_ars.pdf | 7,206,254 | 842d071bb6da778e157f1ffddee7875a3fd40037348e7dfc14491660bbaa7933 |
| ustest/corpus/crown_crafts_FY2024_10K_Financial_Report.xlsx | https://www.sec.gov/Archives/edgar/data/25895/000143774924021478/Financial_Report.xlsx | 83,891 | 254733372364db35fc371e5bebfa91ee257d21d3a0a7d14e963d88a669cb2a78 |
| ustest_private/raw/crown_companyfacts.json | https://data.sec.gov/api/xbrl/companyfacts/CIK0000025895.json | 2,505,301 | ef9f81aae1e9932affd7c064685dc4f10d515ba1a0043d9d3f13fdb5d61506c0 |

## Verification
- PDF: magic "PDF document, version 1.4", 56 pages, InDesign/Distiller "Form ARS 07032024.pdf". Text layer present on 54/56 pages (pages 4 and 54 are image/blank). Opens with pymupdf and pdfplumber. Face statements: balance sheet p.33 (F-3), income p.34 (F-4), cash flow p.36 (F-6), "(amounts in thousands)".
- XLSX: Microsoft Excel 2007+, opens with openpyxl; sheets "Consolidated Balance Sheets", "Consolidated Statements of Inco", "Consolidated Statements of Cash" (plus parenthetical, equity, notes sheets). Header "$ in Thousands".
- companyfacts JSON parses; 348 facts carry accn 0001437749-24-021478 (10-K, fy 2024, FY), periods 2023-04-03..2024-03-31 and 2022-04-04..2023-04-02.
- ARS vs 10-K: every face-statement value on PDF pages 33/34/36 equals the 10-K Financial_Report.xlsx value, line by line (0 differences, 89 lines x 2 periods incl. share/EPS lines). Only label difference: PDF "Inventories" vs xlsx "Inventory, Net" (balance sheet); xlsx share lines carry "(in shares)" / "(in dollars per share)" suffixes.

## How the key was built (script: ustest_private/build/build_crown_key.py)
1. Line structure and labels read by code from each document (PDF text layer; xlsx rows with numeric cells).
2. Each money line/period matched to companyfacts USD facts with accn 0001437749-24-021478, same end (and start for durations), |XBRL value| == |printed| x 1000. Cash at beginning matched to instant facts at 2023-04-02 / 2022-04-03.
3. value_cents = XBRL magnitude x 100, with the sign as printed (parentheses negative). 23 line-periods where XBRL stores the opposite sign (treasury stock, cash-flow outflows, working-capital changes, gains, noncash items) are marked xbrl_sign_note.
4. Shares and EPS lines go to non_money_records (optional for scoring); EPS 48/56 cents also fill eps_basic and eps_diluted (printed once as "basic and diluted").
5. Controls per schema; total_liabilities = null (not printed). Checks pass: TA = TL&E, op+inv+fin = net change, beginning + change = ending, current-asset sum, operating-CF sum, investing-CF sum (both years).
- Keys: ustest_private/key/crown_crafts_FY2024_annual_report.pdf.json and ustest_private/key/crown_crafts_FY2024_10K_Financial_Report.xlsx.json; each has 178 money records (BS 82, IS 24, CF 72), 8 non-money records. Same values; labels follow each document.

## Doubts
- 7 line-periods have no us-gaap fact with that value in companyfacts (companyfacts omits company-extension elements): Due from factor (both years), CF "Reserve for unrecognized tax liabilities" (both), "Aggregate adjustment from the Manhattan and MTE acquisition" (FY2024), "Dividends declared but unpaid" (both). Their values come from the document; PDF and xlsx agree and the subtotals they feed tie exactly, so confidence is high but not XBRL-confirmed. value_source on each record says so.
- 10 line-periods are printed "-" in the PDF / 0 in xlsx (e.g. Vehicles FY2024, Deferred income taxes). Key has them as 0; XBRL concept lists for zero lines were cleared (value matching on 0 is meaningless). Score as optional.
- 8 records are supplemental items printed beneath the cash reconciliation (income taxes paid, interest paid, two noncash lines); tagged section=supplemental_on_face, score as optional. The noncash lines print in parentheses (negative) though they are disclosures, not flows.
- Matching ambiguity: several values repeat (cash 829/1,742 on BS and CF; net income on IS and CF; 815 dividends payable vs deferred taxes). Match on statement + period_end + value, using the label only to break ties.
- Period dates are 52/53-week year ends (2024-03-31, 2023-04-02); FY2024 starts 2023-04-03 and FY2023 starts 2022-04-04 per XBRL. The documents print only the end dates.
- The ARS PDF wraps the full 10-K text; readers may also see segment/note tables in thousands. Only the three face statements are in the key.

## crown_crafts_FY2022-FY2024_statements.csv (added 2026-11-26)
| File | Source | Bytes | SHA-256 |
|---|---|---|---|
| development-and-testing/testdata/us/corpus/crown_crafts_FY2022-FY2024_statements.csv | Supplied in the session of 2026-11-26 as an export of Crown Crafts' public SEC statements; not downloaded by us, so its source link is not recorded | 25,761 | d108dfe22109cfe4aaa33fad0346a5175f39171467781e8a9c7d7a4a8b62b7ab |

- Long format: one row per line and period (statement, label, period_start, period_end, fiscal_year, value, unit), each label's periods on consecutive rows; 279 data rows over FY2024, FY2023 and FY2022 (year ends 2024-03-31, 2023-04-02, 2022-04-03). Values in thousands except EPS (dollars) and share counts (thousands of shares).
- The unit column calls the three common-stock rows "USD per share"; total shareholders' equity ties only when they are read in thousands (FY2024: 132 + 57,888 − 15,821 + 9,402 = 51,601). Test: development-and-testing/tests/recipes/test_crown_long_csv.py (a plan that reads them per share fails A-03).
- No "Total liabilities" line is printed, so fs_total_liabilities is not measurable from this file (as for the 10-K).
- Every printed total foots against its own period's lines with plan development-and-testing/tests/fixtures/recipes/crown_fs_csv.json (60 totals, zero tolerance), using the control_rows options `within`, `subtracts_label_regex` and `also_a_line` added for long-format exports on 2026-11-26.
