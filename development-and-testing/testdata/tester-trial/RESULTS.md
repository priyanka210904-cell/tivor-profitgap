# Blind tester trial: grading results (review2)

How this was graded: each known error in the manifest was matched to tester findings by record, field or control. One finding was allowed to cover a group of records, for example "45 dates". Every tester finding was then checked against the answer key and the source. Spot checks run by code (review2_private/grade/):
- s10: all 45 date findings match the key exactly, with 0 missed and 0 false.
- s08: both date findings match the key. Records 227 and 228 confirmed against the key.
- s09: the 8 zero-amount rows (36, 40, 42, 59, 61, 67, 85, 100) are exactly the extra rows. The submission has 134 records; the key has 126.
- s05: 64 balance-sheet records dated 2024-09-27 or 2023-09-27.
- s06: record 108 is dated 2023-05-31.
- s11: cell L46 holds stray text, and the key also notes it.
- s01: the duplicated flags and the "2023-04-03" flag text are confirmed.
- s02: the non-schema `unit` field is confirmed on records 70 and 71.
- s03: the EPS flags contradict each other, confirmed.

## Per submission

| id | file | twin given | had errors? | known found | extra real findings (not in known list) | false alarms | tester verdict | verdict correct? |
|---|---|---|---|---|---|---|---|---|
| s01 | crown_crafts 10K .xlsx (A) | yes | yes | 2/2 | flags duplicated and flag text misstates the FY2023 year-end (cosmetic) | 0 | fail | yes |
| s02 | crown_crafts 10K .xlsx (B) | yes | yes | 1/1 | non-schema `unit: cents_per_share` on recs 70-71 (schema); section carried forward (cosmetic) | 0 | fail | yes |
| s03 | crown_crafts annual .pdf (A) | yes | yes | 2/2 | flags contradict: EPS line listed as a share count while eps_combined_line says it was used (missing/false flag); section carry-forward (cosmetic) | 0 | fail | yes |
| s04 | crown_crafts annual .pdf (B) | yes | yes | 3/3 | scale header merged into the Net sales label (cosmetic, root cause); section carry-forward (cosmetic) | 0 | fail | yes |
| s05 | espey 10K .docx (A) | yes | yes | 1/1 | section carry-forward (cosmetic) | 0 | fail | yes |
| s06 | taylor annual .pdf (A) | yes | yes | 1/1 | none (2 findings, both describe the known error) | 0 | fail | yes |
| s07 | US Treasury MTS .pdf (A) | no | yes | 1/1 | Tables 2 and 4-9 skipped with no scope flag (schema asks for every table; outside the key's scope); Surplus/Deficit row_path under "Budget Outlays" (cosmetic); footnote links dropped (cosmetic, values right) | 0 | fail | yes |
| s08 | 2023-24 bank statement .docx (A) | yes | yes | 3/3 | '(as per details)' amounts separated from their labels in about 60 descriptions (cosmetic) | 0 | fail | yes |
| s09 | Apr-Jun bank statement .docx (A) | yes | yes | 1/1 (all 8 rows) | the flag 'as_per_details_breakdown_in_description' is false for 8 of 10 vouchers (part of the same defect) | 0 | fail | yes |
| s10 | 2025-26 bank statement .docx (B) | yes | yes | 3/3 (45/45 dates; glued descriptions found but only 18 of 63 listed; checkpoint digit spill on both sides) | side_inferred flags are symptoms of the date bug (cosmetic) | 0 | fail | yes |
| s11 | Sales 2024-2025 .xlsx (B) | no | yes | 2/2 | stray text in L46 not flagged (real; the key notes it); per-invoice INR amounts use the sheet-total FX rate with no flag (judgement call; the key uses the same basis) | 0 | fail | yes |
| s12 | espey 10K .xlsx (A) | yes | no | - | - | 0 | pass | yes |
| s13 | taylor 10K .xlsx (A) | yes | no | - | - | 0 | pass | yes |
| s14 | TEA check register .pdf (A) | no | no | - | - | 0 | pass | yes |
| s15 | 2024-25 bank statement .pdf (A) | yes | no | - | - | 0 | pass | yes |
| s16 | Apr-Jun bank statement .pdf (A) | yes | no | - | 1 accurate cosmetic note (extra non-schema control keys, values verified correct) | 0 | pass | yes |
| s17 | Sales 2025-2026 .xlsx (A) | no | no | - | - | 0 | pass | yes |

## Totals

**Recall on known errors: 20 of 20 (100%).**
- Value errors: 14 of 14. These were:
  - common stock scale: s01, s02, s03, s04
  - period_start: s01
  - net sales scale: s04
  - balance-sheet dates: s05
  - cash-flow column: s06
  - 2 dates and 1 description swap: s08
  - pseudo-records: s09
  - 45 dates and glued descriptions: s10
- Flag and control errors: 6 of 6. These were:
  - EPS missing or controls null: s03, s04
  - empty controls: s07
  - page checkpoint digit spill: s10
  - year 3035 not flagged: s11
  - stray G50 not flagged: s11
- Partial coverage: in s10, glued descriptions were listed for 18 of 63 records. The defect was named correctly, but the list is incomplete.

**False alarms:**
- On the 6 clean submissions: 0 of 6. s16 carries one accurate cosmetic remark and still passes.
- On the errored submissions: 0. Every finding was either real or a defensible cosmetic or judgement note.

**Verdict accuracy: 17 of 17.** All 11 errored submissions got fail, and all 6 clean ones got pass.

**Real issues the earlier grading missed:**
- s11: stray text in L46 was not flagged. This is a real missing flag, and the key notes it.
- s03 and s04: the EPS flags contradict each other.
- s02: a non-schema `unit` field.
- s01: flags are duplicated and contain wrong text.
- s07: Tables 2 and 4-9 were omitted with no scope flag.

**Error types testers miss:**
- No known error type was missed.
- The only weakness is completeness when listing large groups (s10 glued descriptions: 18 of 63).
- The cosmetic findings (section carry-forward, description layout) are accurate. They are noise for pass/fail but do not change any verdict.

**Twin-format vs single-format testers:**
- Both groups were perfect on recall, false alarms and verdicts:
  - twin: 9 errored and 4 clean submissions
  - single: 2 errored and 2 clean submissions
- Twins helped with confirmation. Testers cited the second format as evidence in s01-s06 and s08-s10, and the PDF twin was decisive for the docx date and row-merge errors in s08 and s10.
- Single-format testers made up for it with internal checks: footing, cell inspection, and date sanity.
- With 4 single-format cases, the sample is too small to claim a difference.
