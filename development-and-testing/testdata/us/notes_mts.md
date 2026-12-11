# MTS August 2026: download and answer key notes

## What was downloaded (2026-10-01; User-Agent "TivorResearch/1.0 research@example.com")
| File | URL | Bytes | sha256 |
|---|---|---|---|
| ustest/corpus/us_treasury_MTS_2026-08.pdf | https://fiscaldata.treasury.gov/static-data/published-reports/mts/MonthlyTreasuryStatement_202608.pdf | 3,241,289 | 99c1aeb069f1338101fb0b775b438937bc0cc1dac5f2739517d01efa508c849b |
| ustest_private/raw/mts_table_1.json | https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/mts/mts_table_1?filter=record_date:eq:2026-08-31&page[size]=500 | 18,734 | e42634a76bcca8cb80b056b05fa95b6a04bcc8435534e42b8947042578d2d8e4 |
| ustest_private/raw/mts_table_3.json | same, mts_table_3 | 39,998 | bd92f9b3e949c809bc75be4a293ce25ff1f9754d30e77737c6178855befb8d4e |

Nothing else was downloaded. HTTP 200 for all three. API returned 27 rows (Table 1) and 57 rows (Table 3), total-pages = 1, so the data is complete.

## Checks on the PDF
- Starts with the bytes `%PDF-1.6`. 39 pages. Opens in pymupdf and pdfplumber. Has a text layer (about 145k characters). Producer OpenPDF, created 2026-09-10.
- Table 1 is on page 5. Table 3 is on page 8.

## How the key was built
Script: ustest_private/scripts/build_mts_key.py. Output: ustest_private/key/us_treasury_MTS_2026-08.pdf.json (doc_type `government_tables`, scale_printed `millions`).
- **Table 1:** 25 month and YTD rows (FY 2025: Oct to Sep plus YTD; FY 2026: Oct to Aug plus YTD) x 3 columns (Receipts, Outlays, Deficit/Surplus (-)) = **75 records**. Amounts are exact API dollars, converted to cents.
- **Table 3:** **202 records** across 4 columns:
  - This Month
  - Current Fiscal Year to Date
  - Comparable Prior Period Year to Date
  - Budget Estimates Full Fiscal Year

  The API stores the budget-estimate column in **$ millions** (for example 2629899.00), so the script multiplies it by 1e6. That column is therefore exact only to the million.
- Matching uses `section`, plus `parent_label` for Table 3, to tell apart repeated labels: "Other" appears twice, and "(On-Budget)"/"(Off-Budget)" appear three times. Each record also carries `printed_millions` and `src_line_nbr`.
- Cross-check: each key value was rounded to $ millions and checked against the number tokens in the PDF text on pages 5 and 8, as a multiset. **274 of 277 matched.** The 3 that did not are explained below.
- Total: 277 records.

## Doubts and traps (document vs key)
1. **Footnote markers are glued to numbers in the text layer.** The key holds the true values; a naive reader will read the inflated ones.
   - Table 1, FY 2026 July Outlays: the text layer reads `1766,296`. The true value is 766,296, with footnote 1 ("Outlays decreased by $22 million...").
   - Table 3, HUD, Current FYTD: the text layer reads `161,687`. The true value is 61,687, with footnote 1.
   - Table 3, Department of State, Current FYTD: the text layer reads `224,892`. The true value is 24,892, with footnote 2.
2. **Table 1 sign convention.** In the "Deficit/Surplus (-)" column, deficits are printed positive. The key keeps that sign, which is the same as the API's dfct_sur_amt. In Table 3, by contrast, "Surplus (+) or Deficit (-)" prints deficits negative.
3. **Cells printed "......" (No Transactions) are not keyed:**
   - Allowances, first three columns. Only the budget estimate of -26 is keyed.
   - Surplus/Deficit rows, Budget Estimates column. The API returns 0.00 there, but the PDF prints "......".
4. **Rounding.** Every key value is an exact dollars-and-cents API figure. The PDF prints $ millions. Score as a match when |reader - key| < 50,000,000 cents (half of $1 million). Because the budget-estimate column is already in millions, it should match exactly.
5. **Scope.** Only Tables 1 and 3 are keyed. Tables 2 and 4 to 9 are not, so readers' records from those tables should be ignored, not counted as false positives.
6. **Text-layer row order.** In pymupdf's text order on page 5, some deficit values are displaced (for example the April -258,400 appears after the May row). Readers that use positional extraction should be fine; readers that use naive line order may misassign values.
