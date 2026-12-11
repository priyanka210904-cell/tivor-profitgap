# TEA FY2023 check register: download and key notes (2026-10-01)

## Downloaded (curl -L --compressed, UA "TivorResearch/1.0 research@example.com", HTTP 200 for all three)
| URL | Saved to | Bytes | sha256 |
|---|---|---|---|
| https://tea.texas.gov/about-tea/agency-finances/check-register/23-x-1.pdf | ustest/corpus/tea_check_register_FY2023_X.pdf | 115,235 | 0982effc1f990639826e1c1d98907788a3c7968a0ce6a2470c5a114600416f69 |
| https://tea.texas.gov/about-tea/agency-finances/check-register/23-q-1.pdf | ustest/corpus/tea_check_register_FY2023_Q.pdf | 184,886 | 6d18468ff23ca98c67013a2068814454dd0fc8991cad1f45fb2dbfbe5f0803d6 |
| https://tea.texas.gov/about-tea/agency-finances/check-register/23-cr-report-1.csv | ustest_private/raw/tea_23_cr_report.csv | 2,355,248 | a05c70f6e6745c6acde9e70f90c8bc91e1131fab2d578f806a32764c2e1b8d9f |

## Verification
- Both PDFs: magic `%PDF-1.7`, Microsoft Word for Microsoft 365, created 2023-09-08; X = 3 pages, Q = 8 pages. They open in pdfplumber and pymupdf, and every page has a text layer (no OCR needed).
- CSV: 65,800 lines, all with 3 columns (vendor, payment date M/D/YYYY, amount in dollars with no thousands separators). Row 1 is junk (`,,Funded by`) and was dropped. The CSV has no header row.
- PDF layout: the title line repeats on every page ("TEA FY2023 Payments - Vendors Beginning with "X"" | Payment Date | Amount). Each vendor name is printed on the first row of its group only. Each group ends with a `<VENDOR> - Total` line. There is no grand total and no check number.

## Key construction (ustest_private/raw/tea_build_key.py)
- Records = the CSV rows whose vendor starts with the letter, in CSV order: payee, ISO date and amount_cents (Decimal x 100). reference = null.
- controls.per_payee_totals = the per-vendor sums. These equal the printed "- Total" lines exactly.
- Cross-check script: ustest_private/raw/tea_compare.py. It parses the PDF text independently.

| Doc | Key records | Payees | Sum of records (cents) | PDF rows | PDF sum | Per-payee totals match |
|---|---|---|---|---|---|---|
| X | 68 | 4 | 12,240,535 ($122,405.35) | 68 | identical | 4/4 |
| Q | 240 | 11 | 4,487,519,875 ($44,875,198.75) | 240 | identical | 11/11 |

- The two sets match exactly: same multiset and same order of (payee, date, amount). No line could not be parsed, there are no negative or zero amounts, and there are no duplicate (payee, date, amount) tuples.

## Doubts and caveats
- None material: the CSV and the PDFs agree row for row.
- The PDF has no grand total. A reader's grand total is computed, not printed, so it is scored only for information (key_stats.computed_total_cents).
- The PDF prints two-digit years (MM/DD/YY). The FY2023 range is Sept 2022 to Aug 2023, so the century is unambiguous.
- The CSV is a live file and could be revised later. It matched the PDFs (dated 2023-09-08) exactly at download time.
