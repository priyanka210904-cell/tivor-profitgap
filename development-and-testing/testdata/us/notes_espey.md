# Espey Mfg. & Electronics Corp. (CIK 33533) FY2024 10-K (FYE 2024-06-30): test notes

## Downloads (2026-10-01, UA "TivorResearch/1.0 research@example.com", 3 requests total, all HTTP 200)
| URL | Saved to | Bytes | sha256 |
|---|---|---|---|
| https://www.sec.gov/Archives/edgar/data/33533/000117494724001099/esp-20240630.htm | ustest_private/raw/esp-20240630.htm | 752,672 | 47f7c84882b335f96ad0c5f0c3714406ac81881ee9766720f70fb25dd5e41da0 |
| https://www.sec.gov/Archives/edgar/data/33533/000117494724001099/Financial_Report.xlsx | ustest/corpus/espey_FY2024_10K_Financial_Report.xlsx | 92,966 | 671d033ba93f158a0fa07d49c388bde6c382d6ecccdaa9835aa0878617d8544d |
| https://data.sec.gov/api/xbrl/companyfacts/CIK0000033533.json | ustest_private/raw/espey_companyfacts.json | 2,360,251 | 6aafe2771f8015f2f9e42a63b315fcc2c291bd1a7864abcdd404ba467090fedd |

Derived: ustest/corpus/espey_FY2024_10K_converted.docx (71,479 bytes, sha256 baa334c96150121c3abb6300b54423e53e2b89f757ef4c5ad946a44694715771)
made with `pandoc -f html -t docx esp-20240630.htm -o espey_FY2024_10K_converted.docx` (pandoc 3.9.0.2), full document, no cleaning.
Only warning: image_001.jpg (logo) not fetched, replaced by its alt text. No cleaned-HTML fallback was needed.

## Verification
- htm: XHTML/inline-XBRL (XML 1.0), parses with ElementTree.
- xlsx: zip magic PK, testzip OK, opens in openpyxl, 64 sheets incl. "Balance Sheets", "Statements of Comprehensive Inc", "Statements of Cash Flows".
- docx: zip magic PK, opens in python-docx, 711 paragraphs, 54 tables. Face statements are docx tables 26 (balance sheet), 27 (comprehensive income), 30 (cash flows); all rows and both year columns survived. Layout quirks a reader will see: "$" and ")" sit in their own cells (e.g. "(880,208" | ")"), header cells are horizontally merged ("2024"/"2023" only; "June 30" dates are in surrounding text). Table 17 (MD&A cash summary) and 46 (quarterly data) repeat some numbers; they are not face statements.
- companyfacts: JSON, entityName ESPEY MFG. & ELECTRONICS CORP.; accn 0001174947-24-001099 = 10-K, FY2024, filed 2024-09-27.
- No PDFs in this task.

## How the key was built (script: ustest_private/work_espey/build_key.py)
1. Parsed the three face-statement tables in the iXBRL htm; for each ix:nonFraction took concept, context (period), printed text, sign attr, and the row label. Printed sign = parentheses in the cell.
2. Looked up each us-gaap fact in companyfacts with accn == 0001174947-24-001099 and same start/end: 139/139 matched exactly.
   11 facts use company extension concepts (esp:DeferredTaxAssetsCurrent, esp:DeferredTaxLiability, esp:TotalStockholdersEquityBeforyEsopAndTreasuryStock, esp:UnearnedEsopSharesCost, esp:IncreaseDecreaseInVacationAccrual, esp:IncreasedecreaseInPayrollAndOtherTaxesWithheld, esp:ProceedsFromGrantAward). The companyfacts API does not carry extension concepts, so those values come from the iXBRL in the same filing.
3. value_cents = printed value x 100 with printed sign (not XBRL sign). Scale printed = units (whole dollars).
4. Independent cross-checks: every non-zero key value found with same sign in the docx tables; every key absolute value found in the xlsx, and xlsx signs equal printed signs. Controls asserted: A = L + E = total L&E (both years); CFO+CFI+CFF = net change = ending - beginning cash; ending cash = balance-sheet cash.
5. Keys: ustest_private/key/espey_FY2024_10K_converted.docx.json and ustest_private/key/espey_FY2024_10K_Financial_Report.xlsx.json, 156 records each (BS 64, IS 30, CF 62), 10 optional.

## Doubts / judgement calls
- Income statement is a Statement of Comprehensive Income; OCI lines (unrealized gain/loss, total comprehensive income) keyed under income_statement.
- Printed dashes (6 cells: 4 balance sheet, 2 cash flow) keyed as optional value 0; in the xlsx they are blank cells.
- Unlabeled balance-sheet subtotal 50,985,053 / 46,191,827 (equity before ESOP and treasury) keyed optional; the xlsx labels it "Total stockholders equity before ESOP".
- Supplemental "Income taxes paid" (foot of cash flow) keyed optional.
- Share counts (weighted average shares; share numbers inside the common stock and treasury labels; $3,000 allowance in a label) not keyed; neither penalize nor credit.
- "Cash ... beginning of the year" is XBRL-tagged as an instant at the prior year-end; keyed in the column of the year it opens (period_end = FY end).
- Sign: several cash-flow working-capital lines have opposite XBRL vs printed sign (negated labels); the key uses the printed sign. A reader of either file should produce the printed sign.
- Net income appears on both IS and CF; both keyed.
