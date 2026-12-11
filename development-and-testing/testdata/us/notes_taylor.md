# Taylor Devices, Inc. (CIK 96536) FY2024 (FYE 2024-05-31): test files and answer key

## Downloads (2026-10-01, curl -L --compressed, UA "TivorResearch/1.0 research@example.com", all HTTP 200)
| file | URL | bytes | sha256 |
|---|---|---|---|
| ustest/corpus/taylor_devices_FY2024_annual_report.pdf | https://www.sec.gov/Archives/edgar/data/96536/000137647424000508/td_ars.pdf | 4,712,845 | da7b62d176dfa55c500d2849a78049cc63a1b48fc65be3f62476a37340314915 |
| ustest/corpus/taylor_devices_FY2024_10K_Financial_Report.xlsx | https://www.sec.gov/Archives/edgar/data/96536/000137647424000456/Financial_Report.xlsx | 90,060 | a5c4e3b1661ee11cab1d45530275168b7af5e54e01558f393c44cfe5033993f6 |
| ustest_private/raw/taylor_companyfacts.json | https://data.sec.gov/api/xbrl/companyfacts/CIK0000096536.json | 1,406,547 | c1baf1ed8dde36c9e8c9022889e537d6f128c9d82c6c17094c0c3c3b7742c83c |

Nothing else was downloaded.

## File checks
- PDF: magic `%PDF-1.5`, 44 pages, not encrypted, opens in pdfplumber and pymupdf. Producer is "ScanSoft OmniPage 16", so the text layer is OCR or a conversion. The financial statements (p25 balance sheet, p26 income statement, p27 equity statement, p28 cash flow) have a clean text layer, and every key value was found on its page. The glossy front section (p2-11, p22, p40-43) has a text layer with broken font encoding, for example "TayOoU 'eYices". Page 1 (the cover) has no text. None of this affects the statements.
- XLSX: magic `PK`, opens in openpyxl (data_only). Sheets include "Consolidated Balance Sheets", "...Parenthetical", "Consolidated Statements of Inco", "...Stoc" (equity), "Consolidated Statements of Cash", and notes. Values are whole dollars.

## How the key was built
Script: ustest_private/build/build_taylor_key.py
1. The companyfacts JSON was filtered to `accn == 0001376474-24-000456` and `form == 10-K`.
2. Each printed statement line was mapped by hand to one us-gaap concept plus a presentation sign. Amounts come only from the API. The balance sheet uses instants 2024-05-31 and 2023-05-31. The income and cash flow statements use durations 2023-06-01..2024-05-31 and 2022-06-01..2023-05-31. Cash at the beginning of each year is the CashCashEquivalentsRestrictedCash... instant on the day before the period start.
3. Every record was cross-checked against Financial_Report.xlsx: 140/140 exact. It was also checked against the PDF statement page text, sign-formatted: 132/132 non-zero values found. The other 10 are zeros that the PDF prints blank. No mismatches.
4. The keys are in ustest_private/key/:
   - taylor_devices_FY2024_annual_report.pdf.json has 142 records (BS 27 lines x2, IS 14 x2, CF 30 x2). Labels are as printed in the PDF.
   - taylor_devices_FY2024_10K_Financial_Report.xlsx.json has 140 records. Labels are as in the xlsx. It has no PDF-only subtotal line.
   - Controls are the same in both, for 2024-05-31 and 2023-05-31. EPS is 268/258 (2024) and 179/177 (2023) cents.

## ARS PDF vs 10-K
The ARS statements match the 10-K/XBRL values on every line for both years. There are no differences in values. There are presentation differences that a scorer should know about:
- **Blank zeros:** the PDF prints zeros as blanks (once as a lone "-" on the next line, under Patent expenditures 2023). The 10 records affected are marked `printed_blank`/`optional` in the PDF key. Most of them are in the 2023 column (Prepaid income taxes 2024, Patents 2023, Other assets 2023, Accrued income taxes 2023, Amortization 2023, Bad debt 2024, Loss on disposal 2024, Patent expenditures 2023, CF Accrued income taxes 2023, CF Other assets 2023). The xlsx shows them as 0, so they are required in the xlsx key.
- **Untagged subtotal:** the PDF has an unlabeled equity subtotal, 64,190,605 / 53,177,472 (common stock + paid-in capital + retained earnings), printed before treasury stock. It is not in XBRL or the xlsx. The key value was computed by code from the tagged components and is marked `untagged` and `optional`.
- **Unlabeled totals:** the PDF prints Total assets and Total liabilities & equity without labels (`label_printed=false`).
- **No total liabilities line:** neither source prints one. The control is null. Total current liabilities is the only liabilities total.
- **Treasury stock dash:** the PDF uses "—" in the treasury stock label, while the xlsx uses "-".

## Doubts and quirks
- **Odd XBRL tags.** The company tagged some lines with concepts that do not fit. The values still tie to the documents:
  - Bad debt expense is tagged GainsLossesOnExtinguishmentOfDebt (negated).
  - Provision for inventory obsolescence is tagged GainLossOnCondemnation (negated).
  - Amortization is tagged AcquisitionCosts.
  - Prepaid income taxes on the balance sheet is tagged OtherAssetsCurrent.
  - The CF line "Costs and estimated earnings in excess of billings" is tagged IncreaseDecreaseInOtherOperatingLiabilities, with no sign flip.
  - Anyone rebuilding this from concept names alone would mislabel these lines. Signs were set so that every value matches the xlsx exactly.
- **Repeated labels:** several labels appear in two statements (Net income, Inventory, Accounts payable, Prepaid income taxes, Other assets, Accrued income taxes). Match on statement + period + value, not on label.
- **Period starts not printed:** the documents only say "For the years ended May 31". The period_start values 2023-06-01 and 2022-06-01 come from XBRL.
- **Equity statement in the xlsx is out of scope.** Its row and period layout is jumbled: the FY2024 rows appear after the "Ending Balance at May 31, 2024" row.
