# Extraction output schema: US documents (binding)

## General
- **Money:** integer **cents** of US dollars **after applying the printed scale**. If a statement says "(in thousands)" and prints `12,345`, store `1234500000` (12,345,000 dollars). Never floats.
- **Dates:** ISO `YYYY-MM-DD`.
- **Text:** labels as printed. Joining wrapped lines is allowed.
- **Signs:** negatives shown as `(1,234)` or `-1,234` are negative. Otherwise store the value as presented.
- **Numbers come from code only**: a script reads the file. Never type or hard-code amounts.
- **Flag anything you excluded, corrected or doubt.** Use `status: "cannot_extract"` if the file cannot be read reliably.

```json
{"doc": "<file name>", "status": "extracted" | "cannot_extract", "doc_type": "<see below>",
 "scale_printed": "units" | "thousands" | "millions" | "mixed",
 "records": [...], "controls": {...}, "flags": [{"code": "...", "detail": "..."}]}
```

## doc_type `financial_statements`
Covers the primary statements only: balance sheet, income statement (statement of operations or income) and cash flow statement. Every period column presented. No notes, no equity statement.

**records:** one per line item and period column.
- `statement`: `"balance_sheet" | "income_statement" | "cash_flow"`.
- `label`: as printed.
- `period_end`
- `period_start`: for income and cash flow columns; null for balance sheet.
- `value_cents`

**controls** (all keyed by period_end):
- balance sheet:
  - `total_assets`
  - `total_liabilities`, or null if not printed
  - `total_equity`, or null if not printed
  - `total_liabilities_and_equity`
- income statement:
  - `revenue`, the top line
  - `net_income`
  - `eps_basic` and `eps_diluted`, in cents per share as printed
- cash flow:
  - `net_cash_operating`
  - `net_cash_investing`
  - `net_cash_financing`
  - `net_change_in_cash`
  - `cash_beginning`
  - `cash_ending`

## doc_type `payment_register`
**records:** one per payment line.
- `payee`
- `date`
- `amount_cents`
- `reference`: check or warrant number, or null.
- `other`: object holding any other printed fields.

**controls:** any printed totals, e.g. `{"total_cents": ..., "per_payee_totals": {...}}`. Use `{}` if none.

## doc_type `government_tables`
**records:** one per table cell that holds a number.
- `table`: e.g. `"Table 1"`.
- `line_label`: as printed.
- `line_number`: if printed, else null.
- `column`: column header as printed, joining multi-line headers with " | ".
- `value_cents`: after the printed scale.

**controls:** printed totals you can identify, per table.

## doc_type `sefa` (Schedule of Expenditures of Federal Awards in a single audit)
**records:** one per award line.
- `aln`: Assistance Listing / CFDA number as printed.
- `program`
- `federal_agency`
- `pass_through`: entity name or null.
- `amount_cents`: federal expenditures.

**controls:** `total_federal_expenditures_cents`, plus any subtotals.
