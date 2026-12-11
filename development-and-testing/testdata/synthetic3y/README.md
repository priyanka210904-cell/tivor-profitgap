# Synthetic 3-year sets (06 §3.5)

Made-up companies only (CLAUDE.md S6). Each set is written by a generator in this folder with seed `20261001`;
re-running it gives byte-identical files. Each output folder holds the source files, `key.json` (the answer key),
`traps.json` (what was planted and what should catch it) and `SHA256SUMS`.

| Set | Generator | Folder | What |
|---|---|---|---|
| G-US | `generate_g_us.py` | `g_us/` (every trap on), `g_us_e2e/` (missing month off, for whole-job runs) | Harbor & Pine Provisions LLC (synthetic), USD, calendar years FY2023 to FY2025 plus FY2026Q1 |

```
python development-and-testing/testdata/synthetic3y/generate_g_us.py
```

G-US files: a QuickBooks-style general ledger, trial balance (as of 31 Dec 2025), monthly P&L, sales register and
balance sheets (XLSX); the operating and payroll bank accounts as one CSV download each and one PDF statement per
month (two versions of the same records); one
card statement and the lender's loan statement (PDF); the 2023 balance sheet as the outside accountant's PDF, in
thousands. Balance sheets are an addition to 06 §3.5's list: the generic pack's key numbers need one dated on each
period's last day.

The key holds the figures the registry formulas give without a person's choice. Figures that depend on step-7 labels
(money out, cash buffer, result after interest) are not keyed; `key.json` gives every bank line's true nature instead.

PDFs are written by `pdfmini.py` (standard PDF fonts, no library to install). Tests:
`development-and-testing/tests/golden/test_g_us_set.py`.
