# Tivor test data: corpora, answer keys and graders

Everything here was produced during the 2026-10-01 extraction tests and copied out of the session scratchpad so the build pack can reference it. The write-ups are in `docs/61` (synthetic), `docs/62` (SDAE), `docs/63` (US), `docs/64 §3.5` (tester trial) and `docs/72` (exact extraction per format).

**Private folder.** The answer keys are the answers; the SDAE keys and some submissions contain family-company figures. Do not ship this folder to clients or put it in a public repo.

## Layout

| Folder | What it is |
|---|---|
| `schemas/` | The output schemas readers had to fill: `SCHEMA_synthetic.md` (stress test), `SCHEMA_sdae.md` (SDAE), `SCHEMA_US.md` (US public). |
| `synthetic/` | Synthetic stress corpus, its answer key, recipe-reuse variants, generators, planted-error answers, reader outputs and results. |
| `harness/` | The general grading and checking harness (used for the synthetic set, and the base of the SDAE harness). |
| `us/` | US public-document corpus, official answer keys, reader outputs, grader and results. |
| `sdae/` | SDAE keys, key notes, harness, results. **Source files are not here**; see `sdae/SOURCES.md`. |
| `tester-trial/` | The blind tester trial: the 17 submissions, the testers' findings, the manifest of known errors, spot-check scripts and RESULTS.md. |

---

## 1. Synthetic stress set (`synthetic/`) — docs/61

**Corpus** (`synthetic/corpus/`, 11 files, 540 KB): 5 PDFs (two bank statements in different layouts, a credit-card statement, a balance sheet, an image-only scan), 4 Excel files (QuickBooks-style GL with 684 lines, trial balance, monthly P&L, sales register), 2 Word files (an AP ledger damaged like a Tally conversion, a bank statement pasted into Word). Traps are listed in docs/61: years crossing, implied signs, numbers stored as text, bracket negatives, stray values in totals, impossible dates, merged rows, repeated headers and more.

**Answer key** (`synthetic/truth/`): one `<file>.json` per document, exact to the cent, written by the same generator that made the file (so the key is true by construction). `synthetic/generators/` holds those generators (`g1_books.py` … `g5_*.py`, plus `g1_verify.py`).

**Variants** (`synthetic/variants/corpus` + `truth`): a second file of each type with the same layout but different data and counts, used to re-run saved recipes unchanged. `checks_A/B.json` and `score_A/B.json` are the variant results.

**Planted errors** (`synthetic/planted/`): `s01.json`…`s10.json` are the submissions given to the 10 tester agents; `*.answers.json` and `_manifest.json` list the 31 hidden errors (2 files had none, to measure false alarms).

**Reader outputs** (`synthetic/readers/A`, `B`): each blind reader's recipe (`.py`), first attempt (`.v1.json`) and final output (`.json`).

**How it was graded** (`harness/`):
- `checks.py <extraction_dir>` — proof checks that need no answer key (totals, balance chains, debits = credits, A = L + E, P&L identities).
- `crosscheck.py <extraction_dir>` — cross-document web (GL ↔ TB ↔ BS ↔ P&L ↔ sales).
- `agree.py <dir_a> <dir_b>` — reader A vs reader B.
- `score.py <extraction_dir> <truth_dir>` — exact comparison against the key.
- `mutate.py` / `mutations.py` — the 4,400 planted mutations (11 types × 10 docs × 40); `plant.py` builds tester submissions; `score_findings.py` grades tester findings; `test_harness.py` + `fixtures/` self-test the harness.

Example, from `development-and-testing/testdata/`: `python3 harness/score.py synthetic/readers/A synthetic/truth --out /tmp/x.json` (re-run on 2026-10-01 from this location: works).

**Measured results** (`synthetic/results/`):
- Final outputs 22/22 correct (2,256 records, every control to the cent). The scan was refused by both readers, with no guessing.
- First attempts 3/22 wrong; code checks caught all 3. False "PROVED": 0.
- Recipes reused unchanged on the variants: 22/22 correct.
- Mutation test: totals catch any error that changes a total; swaps, wrong dates and wrong text need a second reader (100% with a perfect second reader).
- Testers: 31/31 planted errors found (scorer said 30 because of a labelling mismatch; checked by hand), 17/17 code-invisible errors, 0 false alarms.

## 2. SDAE real files (`sdae/`) — docs/62

**Corpus:** 12 real files (4 Tally bank books as Word, the same 4 as PDF, 4 Excel sales registers). Not copied; paths in `sdae/SOURCES.md`.

**Answer keys** (`sdae/keys/`): bank books from the earlier dual-path prototype (its DOCX and PDF extractors agree voucher-for-voucher and tie to every printed checkpoint); sales rebuilt independently and matching every earlier verified figure (₹1,91,64,012 / ₹5,06,19,973.72 / ₹4,62,30,660.32 / ₹84,52,367). How they were built: `key_bank_notes.md`, `key_sales_notes.md`.

**How it was graded:** `sdae/harness/realscore.py` (plus the shared checks) compares each reader's v1 and final output with the key and writes `results/realscore.json`; `report.py` writes the tables. Full report: `sdae/results/REPORT.md`.

**Measured results:**
- Amounts: all correct in all 24 final outputs. Dates: 23/24 fully correct; one output kept 2 wrong dates of 616 (caught by A ≠ B and by Word ≠ PDF).
- First attempts: 4 errors (2 + 45 wrong dates, 8 fake zero-amount "(as per details)" rows, one impossible date taken literally). Totals caught 1 of 4; A ≠ B caught 4 of 4.
- False accepts: 0. Same-method testers missed the 2 wrong dates.

**Not persisted:** the SDAE reader outputs (`realtest/readers/`, 7 MB of family-company data). `realscore.py` now looks for them in `sdae/readers/`; put a fresh run there to re-grade.

## 3. US public documents (`us/`) — docs/63

**Corpus** (`us/corpus/`, 10 files, 16 MB): Taylor Devices and Crown Crafts annual reports (PDF) plus their 10-K Excel; Espey 10-K converted to Word plus its Excel; two Texas Education Agency check registers (PDF, 308 payments); US Treasury Monthly Statement Aug 2026; a town single audit (Lowell VT, SEFA schedule).

**Answer keys** (`us/keys/`): official sources — SEC XBRL, TEA's own CSV, the Treasury Fiscal Data API, the Federal Audit Clearinghouse API. Notes per source: `us/notes_*.md`.

**How it was graded:** `us/grade/grade.py` compares every reader output in `us/readers/` with the keys, runs footing, statement-link and twin-format checks, and writes `grade_results.json`; `tables.py` writes the `table_*.md` tables. Re-run from this location on 2026-10-01: output identical to the original. Summary: `us/results/`.

**Measured results:**
- Final outputs 20/20 correct (1,526 records, every control, all scales).
- First attempts: 7 errors, all caught before the final. Line footing caught the Crown Crafts common-stock 1,000× scale error that A = B, PDF = Excel and A = L + E all missed.
- False accepts: 0.

## 4. Blind tester trial (`tester-trial/`) — docs/64 §3.5

**What it is:** 17 real reader outputs from the SDAE and US tests (11 with first-attempt errors, 6 clean) given to blind testers with the source, the schema and, for 13 of 17, the twin format.

**Answer key:** `manifest.json` lists each submission's source, twin, schema, key file and the known errors. Submissions are in `submissions/`, tester findings in `out/`.

**How it was graded:** each known error was matched to findings by record, field or control; every finding was then checked against the key and source. Spot-check scripts: `grade/check_s10.py`, `grade/check_dates.py` (run from inside `tester-trial/`). Full table: `RESULTS.md`.

**Measured results:** 20/20 known errors found (14 value, 6 flag/control), 0 false alarms, 17/17 verdicts right. Only weakness: listing every member of a large group (18 of 63 glued descriptions in s10).

---

## Combined picture

66 final outputs (22 synthetic + 24 SDAE + 20 US): 65 fully correct, 0 false accepts. No single check caught everything, so the extraction gate combines code checks (including line footing), two independent readers, twin formats and a different-route tester (docs/64 §3).

## Path notes

- Rewritten to this folder: `synthetic/generators/*.py` (BASE, corpus and truth paths — running them regenerates `synthetic/corpus` and `synthetic/truth`), `us/grade/grade.py`, `sdae/harness/realscore.py`, `tester-trial/grade/*.py`, and `tester-trial/manifest.json` (SDAE source paths point to the originals in `sdae finance/_audit` and `~/Downloads`).
- Left as-is: the reader recipe scripts in `synthetic/readers/*/*.py` and `us/readers/*/*.py` still name the old scratchpad paths. They are a record of what each reader ran; change the input path before re-running one.
- The generators' docstring mentions a `.venv` in the old scratchpad that no longer exists; they need `openpyxl`, `reportlab`, `python-docx` and `pdfplumber` in whatever Python runs them.
