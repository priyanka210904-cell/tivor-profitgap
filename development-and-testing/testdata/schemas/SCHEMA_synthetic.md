# Extraction output schema v1 (binding)

Every extraction of one source file produces exactly one JSON file with this shape.

## General conventions
- **Money:** integer **cents** (USD), e.g. `$1,234.56` → `123456`. Never floats.
- **Dates:** ISO `YYYY-MM-DD`. If a date in the document is invalid or impossible, set `null` (or your best correction) **and** add a flag. Never fix anything silently.
- **Text:** as printed. Joining wrapped lines is allowed; use a single space between them.
- **Numbers come from code.** Every value in `records` and `controls` must be produced by a script that reads the file. Typing a number by hand is not allowed.

```json
{
  "doc": "<source file name>",
  "status": "extracted" | "cannot_extract",
  "doc_type": "bank_statement" | "credit_card_statement" | "general_ledger" | "trial_balance" | "balance_sheet" | "profit_and_loss" | "sales_register" | "account_ledger",
  "records": [ ... ],
  "controls": { ... },
  "flags": [ { "code": "short_snake_case", "detail": "what and where (page/row/cell)" } ]
}
```
If the file cannot be read reliably (for example, it has no text layer), use `status: "cannot_extract"` with empty `records`/`controls` and a flag explaining why. **Do not guess.**

## Per document type

### bank_statement
**records:** one per transaction, in the order printed.
- `date`
- `description`: full text.
- `amount_cents`: **signed effect on the account balance**; money in is +, money out is −.
- `group`: key of the printed section or column this transaction is listed under, or null.
- `check_number`: string or null.
- `balance_cents`: balance printed on this row, or null.

**controls:**
- `opening_balance_cents`
- `closing_balance_cents`
- `group_totals`: `{group key: signed cents total printed for that group}`. Money-out groups are negative. Use the same keys as `record.group`.
- `daily_balances`: `[{date, balance_cents}]`, the end-of-day balances printed by the statement; `[]` if none.

### credit_card_statement
**records:**
- `date`: **posting** date.
- `transaction_date`
- `description`
- `amount_cents`: **signed effect on the balance owed**. Purchases, fees and interest are +; payments and credits are −.
- `group`
- `reference`: string or null.
- `card_last4`: string or null.

**controls:**
- `previous_balance_cents`
- `new_balance_cents`
- `group_totals`: same convention as `amount_cents`.

### general_ledger
**records:** one per transaction line.
- `account`: the leaf account exactly as printed, including its number, e.g. `"6120 Wages"`.
- `date`
- `type`
- `num`: string or null.
- `name`: string or null.
- `memo`: string or null.
- `amount_cents`: signed as printed.
- `balance_cents`: running balance as printed, or null.

**controls:**
- `accounts`: `[{account, beginning_balance_cents, total_cents, ending_balance_cents}]`, one per leaf account. `total_cents` is the printed "Total for" amount. `ending_balance_cents` is the printed ending balance.
- `grand_total_cents`: the printed overall TOTAL, or null.

### trial_balance
**records:**
- `account`: as printed.
- `code`: string or null.
- `debit_cents`: 0 if blank.
- `credit_cents`: 0 if blank.

**controls:**
- `total_debit_cents`
- `total_credit_cents`

### balance_sheet
**records:** leaf lines only, no headings and no totals.
- `section`: `"assets" | "liabilities" | "equity"`.
- `label`: as printed.
- `amount_cents`: signed as printed; parentheses mean negative.

**controls:**
- `total_assets_cents`
- `total_liabilities_cents`
- `total_equity_cents`
- `total_liabilities_and_equity_cents`

### profit_and_loss
**records:** leaf lines only.
- `section`: `"income" | "cogs" | "expenses" | "other_income" | "other_expenses"`.
- `label`
- `period_cents`: one value per period column, in order; a blank cell is 0.
- `total_cents`

**controls:**
- `periods`: list of column headers.
- `net_income_period_cents`: list.
- `net_income_total_cents`
- `section_totals`: `{section: printed total for that section, Total column}`.

### sales_register
**records:** one per invoice or credit note.
- `invoice_no`: string.
- `date`
- `customer`
- `amount_cents`: invoice total, the sum of its lines. Credit notes are negative.

**controls:**
- `printed_grand_total_cents`
- `period_totals`: `{"YYYY-MM": printed monthly total}`.

### account_ledger
**records:** one per transaction.
- `date`
- `ref`
- `description`
- `debit_cents`
- `credit_cents`

**controls:**
- `balance_side_positive`: `"Cr"` or `"Dr"`, whichever side the ledger normally carries.
- `opening_balance_cents`
- `closing_balance_cents`: both expressed so that the positive side above is +.
- `total_debit_cents`
- `total_credit_cents`

## Flags
Flag anything suspicious, for example:
- totals that don't match;
- cells or rows that look erroneous or duplicated;
- values outside tables;
- invalid dates;
- rows you excluded and why;
- anything you corrected.

A flag never changes the numbers silently.
