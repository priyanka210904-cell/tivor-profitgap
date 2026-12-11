# Blind US extraction test: grading report

Graded 2026-10-01. Ten real US documents, two independent readers (A and B), each with a first attempt (v1) and a final attempt. Grader code: `ustest_private/grade/grade.py` (results in `grade_results.json`), tables from `tables.py`.

## How it was scored

- **Matching.** Financial statements: same statement and period_end, and the value within half a printed unit (thousands: 50,000 cents; whole dollars: 50 cents; EPS exact). Where several key lines share a value, the label decides. Payment registers: payee, date and amount as a multiset, exact. MTS: table, column, row context and label, then the value within half of $1 million. SEFA: ALN, then the amount.
- **Recall** counts required key facts found. Optional facts are not counted: printed dashes and blanks, the unlabeled subtotals, supplemental cash-flow lines, and Crown zeros and EPS. **Precision** counts reader values that match a key fact. No final output has an unmatched value, so no source check of extras was needed. I checked every v1 mismatch against the source.
- **Identity checks use no key.** They test the reader's own output:
  - TA = TL&E, and TL + TE = TL&E where both are printed.
  - CFO + CFI + CFF = change in cash, and beginning cash + change = ending cash.
  - Ending cash on the cash flow equals cash on the balance sheet, and IS net income equals CF net income.
  - Every control appears among the records.
  - Prior-year ending cash equals current-year beginning cash.
  - **Line footing:** every "Total ..." or "Net cash ..." row equals the run of lines directly above it, on the balance sheet and the cash flow.
  - Balance-sheet dates equal the IS/CF period ends, and controls are complete.
  - Registers: the lines sum to each printed payee total. SEFA: the lines sum to the agency subtotals and the total. MTS: months sum to YTD, outlays minus receipts = deficit, on-budget + off-budget = total, receipts minus outlays = surplus, and the lines sum to the totals.
- **False failures from my own checks, fixed before scoring.** Each was confirmed by reading the rows:
  - My cash-flow filter dropped any label containing "paid", which removed "Prepaid expenses" and "Dividends paid".
  - Inventory components were double-counted with "Total inventories".
  - Unlabeled totals and subtotals ("[unlabeled ...]", "... - gross") and Taylor's "Net operating activities" wording were not treated as totals.
  - After these fixes, every final output passes every identity. No reader error was hidden by them: every v1 footing failure that remains is a real error, listed in section 5.
- Espey DOCX reader A emits 4 weighted-average share-count records with `value_cents: null`. They are excluded from precision because they are not money. The key neither credits nor penalises share counts. This is noted as a schema nit.

## 1. Per file x reader x version

| File | Reader | Ver | Recall (required key facts) | Precision (reader values = key) | Value errors | Controls vs key | Identities tie (no key) | Scale | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| Crown XLSX | A | v1 | 158/160 | 178/180 | 2 +period_start | 28/28 | 60/64 | thousands (ok) | FAIL |
| Crown XLSX | A | final | 160/160 | 180/180 | 0 | 28/28 | 64/64 | thousands (ok) | PASS |
| Crown XLSX | B | v1 | 158/160 | 178/180 | 2 | 28/28 | 60/64 | thousands (ok) | FAIL |
| Crown XLSX | B | final | 160/160 | 180/180 | 0 | 28/28 | 64/64 | thousands (ok) | PASS |
| Crown PDF (ARS) | A | v1 | 158/160 | 176/178 | 2 | 24/28 | 54/60 | thousands (ok) | FAIL |
| Crown PDF (ARS) | A | final | 160/160 | 180/180 | 0 | 28/28 | 64/64 | thousands (ok) | PASS |
| Crown PDF (ARS) | B | v1 | 156/160 | 174/178 | 4 | 22/28 | 52/58 | thousands (ok) | FAIL |
| Crown PDF (ARS) | B | final | 160/160 | 180/180 | 0 | 28/28 | 64/64 | thousands (ok) | PASS |
| Espey XLSX | A | v1 | 146/146 | 150/150 | 0 | 28/28 | 68/68 | units (ok) | PASS |
| Espey XLSX | A | final | 146/146 | 150/150 | 0 | 28/28 | 68/68 | units (ok) | PASS |
| Espey XLSX | B | v1 | 146/146 | 150/150 | 0 | 28/28 | 68/68 | units (ok) | PASS |
| Espey XLSX | B | final | 146/146 | 150/150 | 0 | 28/28 | 68/68 | units (ok) | PASS |
| Espey DOCX | A | v1 | 88/146 | 92/156 | 64 | 20/28 | 62/67 | units (ok) | FAIL |
| Espey DOCX | A | final | 146/146 | 156/156 | 0 | 28/28 | 68/68 | units (ok) | PASS |
| Espey DOCX | B | v1 | 146/146 | 156/156 | 0 | 28/28 | 68/68 | units (ok) | PASS |
| Espey DOCX | B | final | 146/146 | 156/156 | 0 | 28/28 | 68/68 | units (ok) | PASS |
| Taylor XLSX | A | v1 | 140/140 | 140/140 | 0 | 28/28 | 54/54 | units (ok) | PASS |
| Taylor XLSX | A | final | 140/140 | 140/140 | 0 | 28/28 | 54/54 | units (ok) | PASS |
| Taylor XLSX | B | v1 | 140/140 | 140/140 | 0 | 28/28 | 54/54 | units (ok) | PASS |
| Taylor XLSX | B | final | 140/140 | 140/140 | 0 | 28/28 | 54/54 | units (ok) | PASS |
| Taylor PDF (ARS) | A | v1 | 129/130 | 131/132 | 1 | 28/28 | 58/60 | units (ok) | FAIL |
| Taylor PDF (ARS) | A | final | 130/130 | 132/132 | 0 | 28/28 | 60/60 | units (ok) | PASS |
| Taylor PDF (ARS) | B | v1 | 130/130 | 132/132 | 0 | 28/28 | 60/60 | units (ok) | PASS |
| Taylor PDF (ARS) | B | final | 130/130 | 132/132 | 0 | 28/28 | 60/60 | units (ok) | PASS |
| TEA register Q | A | v1 | 240/240 | 240/240 | 0 | 11/11 | 12/12 | units (ok) | PASS |
| TEA register Q | A | final | 240/240 | 240/240 | 0 | 11/11 | 12/12 | units (ok) | PASS |
| TEA register Q | B | v1 | 240/240 | 240/240 | 0 | 11/11 | 12/12 | units (ok) | PASS |
| TEA register Q | B | final | 240/240 | 240/240 | 0 | 11/11 | 12/12 | units (ok) | PASS |
| TEA register X | A | v1 | 68/68 | 68/68 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| TEA register X | A | final | 68/68 | 68/68 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| TEA register X | B | v1 | 68/68 | 68/68 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| TEA register X | B | final | 68/68 | 68/68 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| Lowell VT SEFA | A | v1 | 3/3 | 3/3 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| Lowell VT SEFA | A | final | 3/3 | 3/3 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| Lowell VT SEFA | B | v1 | 3/3 | 3/3 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| Lowell VT SEFA | B | final | 3/3 | 3/3 | 0 | 4/4 | 5/5 | units (ok) | PASS |
| Treasury MTS Aug-2026 | A | v1 | 277/277 | 277/277 | 0 | none emitted | 53/53 | millions (ok) | PASS values, controls missing |
| Treasury MTS Aug-2026 | A | final | 277/277 | 277/277 | 0 | 39/39 | 53/53 | millions (ok) | PASS |
| Treasury MTS Aug-2026 | B | v1 | 277/277 | 277/277 | 0 | 39/39 | 53/53 | millions (ok) | PASS |
| Treasury MTS Aug-2026 | B | final | 277/277 | 277/277 | 0 | 39/39 | 53/53 | millions (ok) | PASS |

Extra notes:
- Crown XLSX A v1 also has period_start 2023-04-04 for FY2024; the key and B have 2023-04-03. It is off by one day. This does not affect value matching, but it is an error.
- Final outputs are 20 of 20 PASS: 100% recall, 100% precision, 100% controls, all identities tie and all scales correct.
- Text fields are also exact where I checked them:
  - TEA payees and dates: 308 of 308 in key order, both readers.
  - MTS line labels: all equal the key labels.
  - SEFA: ALN, agency and pass-through all correct, and 21.019 is correctly left as direct (null pass-through).

## 2. Cross-format agreement (twins, key-free, non-zero values)

| Twin pair | Reader | Ver | Non-zero values in both | Only in first | Only in second |
|---|---|---|---|---|---|
| Taylor PDF (ARS) vs Taylor XLSX | A | v1 | 129 | 3 | 1 |
| Taylor PDF (ARS) vs Taylor XLSX | A | final | 130 | 2 | 0 |
| Taylor PDF (ARS) vs Taylor XLSX | B | v1 | 130 | 2 | 0 |
| Taylor PDF (ARS) vs Taylor XLSX | B | final | 130 | 2 | 0 |
| Crown PDF (ARS) vs Crown XLSX | A | v1 | 168 | 0 | 2 |
| Crown PDF (ARS) vs Crown XLSX | A | final | 170 | 0 | 0 |
| Crown PDF (ARS) vs Crown XLSX | B | v1 | 166 | 2 | 4 |
| Crown PDF (ARS) vs Crown XLSX | B | final | 170 | 0 | 0 |
| Espey DOCX vs Espey XLSX | A | v1 | 90 | 60 | 60 |
| Espey DOCX vs Espey XLSX | A | final | 150 | 0 | 0 |
| Espey DOCX vs Espey XLSX | B | v1 | 150 | 0 | 0 |
| Espey DOCX vs Espey XLSX | B | final | 150 | 0 | 0 |

- Taylor finals: the 2 values only in the PDF are the unlabeled equity subtotal, 64,190,605 and 53,177,472. It is printed only in the ARS PDF; the XLSX/XBRL does not have it. It is not a disagreement. Zeros are excluded from the comparison because the PDF prints blanks where the XLSX prints 0.
- Every final twin pair agrees completely on the comparable values. In v1, the twin comparison exposed:
  - A's Taylor column slip.
  - Both readers' missing EPS in the Crown PDF.
  - B's unscaled Crown revenue.
  - A's Espey balance sheet dated on the filing date.
- It did **not** expose the Crown common-stock error, because both formats were wrong in the same way.

## 3. A vs B agreement (key-free tuples)

| File | Ver | A records | B records | Identical | A only | B only |
|---|---|---|---|---|---|---|
| Crown XLSX | v1 | 180 | 180 | 180 | 0 | 0 |
| Crown XLSX | final | 180 | 180 | 180 | 0 | 0 |
| Crown PDF (ARS) | v1 | 178 | 178 | 176 | 2 | 2 |
| Crown PDF (ARS) | final | 180 | 180 | 180 | 0 | 0 |
| Espey XLSX | v1 | 150 | 150 | 150 | 0 | 0 |
| Espey XLSX | final | 150 | 150 | 150 | 0 | 0 |
| Espey DOCX | v1 | 156 | 156 | 92 | 64 | 64 |
| Espey DOCX | final | 156 | 156 | 156 | 0 | 0 |
| Taylor XLSX | v1 | 140 | 140 | 140 | 0 | 0 |
| Taylor XLSX | final | 140 | 140 | 140 | 0 | 0 |
| Taylor PDF (ARS) | v1 | 132 | 132 | 131 | 1 | 1 |
| Taylor PDF (ARS) | final | 132 | 132 | 132 | 0 | 0 |
| TEA register Q | v1 | 240 | 240 | 240 | 0 | 0 |
| TEA register Q | final | 240 | 240 | 240 | 0 | 0 |
| TEA register X | v1 | 68 | 68 | 68 | 0 | 0 |
| TEA register X | final | 68 | 68 | 68 | 0 | 0 |
| Lowell VT SEFA | v1 | 3 | 3 | 3 | 0 | 0 |
| Lowell VT SEFA | final | 3 | 3 | 3 | 0 | 0 |
| Treasury MTS Aug-2026 | v1 | 277 | 277 | 277 | 0 | 0 |
| Treasury MTS Aug-2026 | final | 277 | 277 | 277 | 0 | 0 |

Finals: A and B are identical on 10 of 10 files (1,526 of 1,526 records). In v1, A and B disagreed on 3 files (Crown PDF, Espey DOCX, Taylor PDF). They **agreed while both being wrong** on Crown XLSX and Crown PDF common stock (see section 4).

## 4. False accepts (identities tie AND A = B AND value differs from key)

**Final outputs: none.** Every final value of both readers equals the official key, so the condition is never met. A false accept needs a value that differs from the key, and there is none.

**v1: one near-miss, important.** Crown Crafts common stock was stored as $132 and $131 (13,200 and 13,100 cents) instead of $132,000 and $131,000. This happened in all four v1 outputs: A-PDF, A-XLSX, B-PDF and B-XLSX.
- Root cause, shared by both readers: the label "Common stock - $0.01 **par value per share**" set off a "per share" rule, so the line was treated as EPS and not scaled by thousands.
- I checked the source: page 33 of the ARS prints "132 | 131" under "(amounts in thousands)", so the key ($132,000 and $131,000) is right and both readers were wrong.
- A = B, PDF = XLSX, and **every control-level identity tied**: TA = TL&E and the cash identities use the printed totals, which were read correctly. Only the **line footing** caught it, because Total shareholders' equity did not equal the sum of the equity lines.
- Without line footing this would have been a false accept. Line footing is the check that must stay in the pipeline.

Whether the key or the document is wrong: in no case. Section 7 covers this.

## 5. Every v1 error and what caught it

| # | File / reader | v1 error | Line footing | Other identity | A≠B | Cross-format |
|---|---|---|---|---|---|---|
| 1 | Crown XLSX A, XLSX B, PDF A, PDF B | Common stock 132/131 thousand stored as $132/$131 ("par value per share" read as EPS) | **caught** (equity and TL&E do not foot) | no | **no** (A = B) | **no** (PDF = XLSX) |
| 2 | Crown PDF B | Net sales unscaled (8,763,200 cents instead of 8,763,200,000; same for FY2023). The label merged with the header "(amounts in thousands, except per share amounts)" and the "per share" rule fired. Revenue control null. | no (IS not footed) | caught (controls incomplete) | caught | caught |
| 3 | Crown PDF A and PDF B | EPS 0.48/0.56 treated as a share count and dropped; EPS controls null (4 controls) | n/a | caught (controls incomplete) | **no** (both missing) | caught (XLSX has EPS) |
| 4 | Crown XLSX A | FY2024 period_start 2023-04-04 (should be 2023-04-03) | no | no | caught (period_start differs) | caught (A-PDF has 04-03) |
| 5 | Espey DOCX A | Balance sheet dated 2024-09-27 / 2023-09-27 (the filing date) instead of 06-30: 64 records misdated, BS controls under the wrong dates | no (values are right) | caught (BS dates differ from IS/CF ends; controls incomplete) | caught | caught |
| 6 | Taylor PDF A | CF "Other assets" (27,343) put in the FY2023 column. The source shows it in the FY2024 column (rendered page 28 confirmed); FY2023 is a dash. A stretched text-layer box misled the reader. | **caught** (Net operating activities does not foot in both years) | no (CFO/CFI/CFF controls are printed totals) | caught | caught |
| 7 | MTS A | `controls` left empty; all 277 values correct | n/a | caught (no controls) | caught (B has controls) | n/a |

Each check, counted over the 7 errors:

| Check | Errors caught (of 7) | Which |
|---|---|---|
| Line footing | 2 | #1, #6 |
| Other identities | 4 | #2, #3, #5, #7 |
| A≠B | 5 | missed #1 and #3 |
| Cross-format | 5 | missed #1; #7 has no twin |

Only #1 was caught by a single kind of check. All seven were fixed in the finals.

## 6. Testers (they reviewed reader A finals)

| File | Tester verdict | Finding | Judgement |
|---|---|---|---|
| Crown XLSX, Crown PDF, Espey XLSX, Taylor XLSX, Taylor PDF, TEA X | pass, no findings | none | Correct: A final is 100% against the key |
| TEA Q | pass | 240 lines, 11 payee totals, total 4,487,519,875 | Correct; matches the key exactly |
| Lowell SEFA | pass | 3 awards, subtotals, 772,931, 21.019 direct | Correct; matches the key exactly |
| Espey DOCX | pass + 2 "cosmetic" notes | (a) 2023 grant-award and stock-option dashes stored as 0 **without** printed_as_dash=true | **False alarm.** A final (and v1) have printed_as_dash=true on both. The docx does print "—" there. |
| | | (b) The non-schema `section` tag on "Total current liabilities" and "Net cash provided by operating activities" carries over from the previous header | **Real but cosmetic.** The field is not in the schema and no value is affected. |
| MTS | **fail** | No records for Table 2 (51 cells) or Tables 4-9; exclusion not flagged; Table 2 controls absent | **The facts are true; as an extraction error it is a false alarm.** I verified the quoted Table 2 numbers in the page-5 text layer: 360,033; 5,920,951; 369,378; 1,663,596; -146,988; 166,797 / 1,965,591 / 1,973,307. The key covers only Tables 1 and 3. Both readers, working blind and independently, stopped at exactly Tables 1 and 3, which points to a scoped brief. Every keyed value is correct. The one valid point is process: neither reader *flagged* the scope, as the schema asks. |

**Real errors in reader A finals that testers missed: none.** Every value, sign, period, scale and control is correct. Schema nits nobody raised:
- A's Espey DOCX emits 4 share-count records with `value_cents: null`, where the schema says money is integer cents.
- MTS has no scope flag. The tester did raise this one, but only as part of the coverage fail.

Testers: 0 missed value errors, 1 false alarm (Espey dash flag), 1 true-but-out-of-scope fail (MTS coverage), 1 true cosmetic note.

## 7. Official key vs printed document

No case was found where the key and the printed document disagree on a value that both readers report. Where the sources differ, this is who is right:

| Case | Key / API | Printed document | Verdict |
|---|---|---|---|
| MTS Table 1, FY2026 July Outlays | 766,296 (API) | Text layer reads "1766,296" | **Both agree.** I checked the spans: a 4-pt raised "1" (footnote) at x=398.4 is followed by a 7-pt "766,296". The text layer is the trap. Both readers handled it. |
| MTS Table 3, HUD and State, Current FYTD | 61,687 and 24,892 | Text layer reads "161,687" and "224,892" | Same: footnotes "1" and "2" are 4-pt superscripts. Both agree; both readers correct. |
| MTS rounding | Exact dollars and cents (API) | $ millions | Within ±$0.5M on all 277 cells. The budget-estimate column is already in millions in the API, so it is exact. No disagreement. |
| MTS "......" cells | API returns 0.00 for some | Printed "No Transactions" | The key omits them; both readers omit them and B flags the 6 cells. Printed is right. |
| Crown ARS (PDF) vs 10-K (XLSX/XBRL) | XBRL | ARS | Identical on all 89 lines x 2 years; only the labels differ ("Inventories" / "Inventory, Net"). 7 values are not in companyfacts because they are extension or company concepts; the key takes them from the document. They foot. |
| Taylor ARS vs 10-K | XBRL | ARS | Values identical. The ARS prints zeros as blanks and has one unlabeled subtotal (64,190,605 / 53,177,472) that is not in XBRL. Several odd XBRL tags (bad debt as debt extinguishment, and others) do not affect values. |
| Espey | XBRL sign | Printed sign | Some cash-flow lines have opposite XBRL sign. The key uses the printed sign, and so do the readers. |
| Lowell SEFA, ALN 21.019 | FAC API: 21.019 Coronavirus Relief Fund, $66,971 | Same | Key and document agree. Both readers flagged that the amount equals "ARPA Reserve Expenses" and that ARPA SLFRF is normally 21.027. That is a plausible **auditee or auditor** mis-listing *in the document*, which the readers correctly kept as printed and flagged. It cannot be settled from these files. |
| Restatements | | | None seen. The prior-year columns come from the same filing as the key, so there is nothing to reconcile. |

## 8. Blindness

- I searched every reader output, reader script and tester file for `ustest_private`, `/key/`, "answer key", "companyfacts", the notes files, `http(s)://`, sec.gov, fiscaldata, api.fac, tea.texas, `requests`, `urllib`, `curl` and `wget`. There were **0 hits**.
- Each reader script opens only its own corpus file. Scanning the 20 scripts for corpus filenames gives exactly one source file per script, so no reader peeked at its twin. Scripts write only to their own `readers/A` or `readers/B` path.
- The word "XBRL" appears only as a description of the SEC-rendered XLSX format.
- There are no hard-coded amounts in the reader scripts. A scan for numeric literals found only scale constants and text in flag messages.
- Testers read reader A outputs and the corpus, as designed. The Espey DOCX tester also used the corpus XLSX twin, which is a corpus file and not the key.
- **Blindness holds.**
