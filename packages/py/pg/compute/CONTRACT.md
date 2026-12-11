# Compute engine contract (step 8, "compute everything twice")

Version 40 (2026-12-01; numbered 38 on dev, renumbered at the harshan-1 merge 2026-12-02, owner: "start the first batch"): two pairs of words for the fraud checks of
`registry/radar_rules.yaml`. The payload's `contract_version` is `"40"`.

- `new_party_sum(w)(records where …)` / `new_party_count(w)(records where …)`: C = every row with the condition true, of
  any date, government tables and SEFA left out, ordered by (`date`, `seq`, `record_id`). A row r is a **new-party
  row** when `party_key` ≠ `""`, no earlier row of C has the same `party_key` at most `w` days before r, and C's
  earliest row is dated at least `w` days before r (the records reach back far enough to tell). Sum = Σ `amount` of
  the new-party rows dated in [`start`, `end`]; count = their number; none → 0. Not allowed under a group filter. Its
  §3.1 base set is those rows.
- `round_sum(s)(records where …)` / `round_count(s)(records where …)`, `s` a whole positive number of major units: the
  rows of the base set (as `sum`) whose `amount` is at least `s` and an exact multiple of `s`. Sum = Σ `amount`;
  count = their number; none → 0. Allowed under a group filter. Its §3.1 base set is those rows.
  `s` may be the word `currency`: the step of the client's currency, `ROUND_STEP` in `pg.compute.formula` (USD 1000,
  INR 10000); another currency is not measurable `no_round_step`.

Nothing else changes.

Version 39 (2026-11-30, asked for on 2026-11-30 ("Build it now"); found in the whole-job run: the locked model held no
month figures, so 9 of the 12 forecast series of `registry/forecast_rules.yaml` (15 §4) and the radar rule
`rr_revenue_drop` (11 §3, `revenue_invoiced` by month) could never run): **month figures for the metrics read by
month.** Two new inputs (§2), both from shared code `pg.compute.month_metrics`:

- `inputs.month_periods`: every calendar month, `M<yyyy>-<mm>` (CLAUDE.md §9.3), from the month of the files' first
  dated day to the month of their last (the same dates that bound `inputs.periods`), in order.
- `inputs.month_metrics`: the sorted ids of the registry metrics a `grain: month` series of
  `registry/forecast_rules.yaml` names as its `metric` (`$pack.margin_metric` stands for `contribution_pct` and
  `gross_margin_pct`), or a `grain: month` rule of `registry/radar_rules.yaml` lists in its `inputs`. Ids the metric
  registry does not define are left out.

Each engine computes every metric of `month_metrics` for every period of `month_periods` too, by the same formula
semantics (§3; a month's range is its first to its last calendar day; `metric(id@PREV)` of a month is the month
before, and none before `inputs.all_range[0]`). Every other metric keeps `inputs.periods` only. The payload (§7) gains
`month_periods` (the input, as given) and `metrics` gains one entry per month metric and month, sorted with the others
by (`id`, `period`). Tables are unchanged. Coverage notes make no claim for a month (as for a quarter). The model
builder writes each metric's month figures and lists the months after the other periods in the model's `periods`.
The payload's `contract_version` is `"39"`.

Version 38 (2026-11-27, owner answers 5b, 5d and 5bd-excl in `build/notes/registry-review-labels-2026-11-27.md`):
the three new tax categories of `registry/labels.yaml` (`sales_tax_paid`, `income_tax_paid`, `payroll_tax`) are left
out of the duplicate-payment rule, as `taxes_paid` is: the v15 payload table `possible_duplicate_payments` and the
`repeat_sum` / `repeat_count` metrics of `registry/metrics.yaml`. The supplier matching list of §4.2 is unchanged. The
payload's `contract_version` is `"38"`. Nothing else changes.

Version 37 (2026-11-24, owner: "use 37 for the three formula words"): three words for the key numbers, used so far only
by `build/registry-drafts/key_numbers.yaml`. The payload's `contract_version` is `"37"`.

- `net_sum_present(records where …)`: the sum of the signed amounts of the period's matching records; no matching
  record is not measurable `no_records` (never zero).
- `net_sum_at_end(records where …)`: the same, over the matching records dated on the period's last day only; no such
  record is `no_records`. If any balance-sheet row of that day has an account class of `unclassified` or `n/a`, it is
  not measurable `unclassified_lines`, whatever the condition.
- `whole_period_days(<kind>)`, kind one of `bank_statement`, `sales_register`, `profit_and_loss`: the days of the period
  when every calendar month of it is covered by that kind (a P&L: the month is listed; else a used file's dates reach
  into the month), otherwise not measurable `part_period`. It has no records of its own.

Nothing else changes.

Version 36 (2026-11-14, owner-approved: B1 of `build/reports/contract-v34-proposal-2026-11-14.md` and the owner's
answer "a new printed-total function"): one function, `printed_total(<total>)`, reading an audited statement's printed
total for a fiscal year from a new input `inputs.fs_totals` (shared code). Nothing else changes. The payload's
`contract_version` is `"36"`. Detail: §2.3 below.

Version 35 (2026-11-14, owner-approved: B2 and B3 of `build/reports/contract-v34-proposal-2026-11-14.md` and the
owner's answers of the same day, recorded there under "Contract v35"): four additions for the payroll and ageing
metrics, nothing else changes. (1) `sum_of(overtime)`; (2) `count_distinct(date)`; (3) an `ageing` row counts in a
period only when it is dated on that period's last day ("as at the period's last day"), and a metric never adds
ageing rows of two files (`more_than_one_ageing`); (4) a record-table field `past_terms` on ageing rows, from a new
input `inputs.ageing_past_terms` (shared code), and the reason `terms_unclear`. The payload's `contract_version` is
`"35"`. Detail: §2.2 below.

Version 34 (2026-11-14, owner-approved: `build/reports/contract-v34-proposal-2026-11-14.md`, Part A and choices A1, A2,
A4a, A4b): the engines accept the six remaining record types of 04 §6.3, so all 16 are read: `financial_statements`
(rows `fs`, whole fiscal years only), `payment_register` (`payment`, money out), `payroll_register` (`payroll`, once the
Q2 fields `pay_date` and `overtime` exist), `ageing` (`ageing`, a dated snapshot marked receivable or payable), and
`government_tables` (`gov`) and `sefa` (`sefa`), records only. Rows of §2.1 below. Overlap between two files covering the
same figures (text corrected 2026-11-16, owner-approved; no engine rule changes, so `contract_version` stays as set by the
latest version above): a payment register next to a bank statement is settled at step 7 (a person may choose the register
only for dates no bank statement covers; otherwise its records get `feeds = no`); audited statements next to a P&L or
balance sheet are kept apart by the registry, which refuses any formula reading `fs` rows together with `pl` or `bs` rows,
directly or through a metric it refers to (owner decision 2026-11-14). The engines are unchanged in both. New record-table
columns `span_start`, `net`, `overtime`, `employee_ref`, `age_band` (`""`/`0` on every other row). Two clarifications
of the same approval (lead, 2026-11-14): `gov` and `sefa` rows are in the record table but in **no formula's row set**
(they never enter a business metric, even a formula with no `doc_type` condition); and the payload gains
`record_tables` (§7), one entry per frozen file, so the processing of every type is visible and comparable. Nothing
else changes.

Version 33 (2026-11-03, closes v32's open point §9 item 35 (3); lead's recommended default, owner can change): in
§7 `price_per_unit_by_customer`, a line of an invoice whose row was converted (v32) counts with its `value` converted
at the same printed rate (exact; more than 6 decimal places is an error, as v32), so every price is in the job's
currency, as the sales figures are; each row also lists the printed `currencies` its lines came from. Nothing else
changes (`units_by_type` and quantities are never converted).

Version 32 (2026-11-03, PROGRESS D115: a sales register printing invoices in several currencies; "printed rates only"):
a `sales_register` record may carry its own `currency` (Parquet column; absent or null = the job's currency). A sales
row of another currency is converted to the job's currency at the rate the same file prints, and only that rate: the
file's manifest `controls.conversion` (§2.1). The row keeps its printed amount and currency in two new record-table
columns `original_amount` and `currency` (every row has them). A sales record whose currency has no printed rate builds
no row, and a metric needing `sales_register` over a period holding such a record is not measurable
`no_printed_rate` (§3). The payload lists the conversions (§7 `currency_conversions`). Clarified: a `sales_register` record whose Parquet
`lines` is null has `units` 0 (v18's sum over no lines); nothing else changes.)

Version 31 (2026-10-29, part c of the owner's answers of 2026-10-28 (`build/DECISIONS.md`,
`build/reports/stage3-cards-proposal.md` §2): a `balance_sheet` file builds rows with `doc_type = bs`, dated by its
"as at" date exactly as a trial balance (v5) (§2.1); a balance sheet covers a period by that date, and a period holding
more than one balance sheet is not measurable `more_than_one_balance_sheet` (§3); nothing else changes.)

Version 30 (2026-10-29, part b of the same answers (proposal §1): a `profit_and_loss` file builds rows with
`doc_type = pl`, one per leaf line per printed month, from a new input `inputs.pl_months` (§2) worked out once by shared
code; a new record-table column `section` (§2.1, also usable in conditions, §3); a P&L covers a period by its months,
a P&L whose columns are not single months gives not_measurable `pl_not_by_month`, and two P&Ls holding the same month
of a period give `more_than_one_pl` (§3); nothing else changes.)

Version 29 (2026-10-28, part a: card statements and separate bank statements; owner's answers of 2026-10-28
(`build/DECISIONS.md`, `build/reports/stage3-cards-proposal.md`): a `credit_card_statement` file builds rows with
`doc_type = card` (§2.1), card spend counted when it is spent; the money-flow formulas of `registry/metrics.yaml`
read `doc_type in [bank, card]`, the cash ones stay on `bank`; step 7 now writes `bank_account` = `statement:<file>`
for a bank statement that is a different account from the first one (§2.1 labels); nothing else changes. Parts b
(P&L) and c (balance sheet) follow as v30 and v31.)

Version 28 (2026-10-28: a bank statement that prints no running balance on its lines, found by the golden run on the
synthetic corpus; owner's answer of 2026-10-28 (`build/DECISIONS.md`): such a file's rows get the balance worked out
from its printed opening balance, as an account ledger's do since v6 (§2.1), and the payload lists those files
(§7 `derived_balance_files`); nothing else changes.)

Version 27 (2026-10-27: part B3, agreed instalments in rule D-1 (11 §3.6: "no `exclusion` or `classification` fact
marking that party's payments as instalments"; PR-03) with the owner's answers of 2026-10-27 (`build/DECISIONS.md`):
an input `instalments` (§2) and the possible-repeat rule (§3, and so §7 `possible_duplicate_payments`); nothing else
changes.)
Version 26 (2026-10-27: part B2, a loan ledger that stands in for a lender statement (04 §10.2 `debt_outstanding`: "only
from a lender statement or a loan ledger that ties to one") with the owner's answers of 2026-10-26/27
(`build/DECISIONS.md`): an input `loan_links` (§2), the `lender_statement` source rule (§3), a function
`balance_owed()` (§3) and payload sections `debt_sources` and `loan_ledger_ties` (§7); nothing else changes.)
Version 25 (2026-10-26: part A6, the main raw material (04 §10.2 `material_rate_per_unit`, `material_in_per_unit_out`;
fact kind `main_material`, owner-approved) and the owner's answer of 2026-10-26 (`build/DECISIONS.md`): an input
`main_material` (§2), purchase-line units in `inputs.units` (§2), functions `material_value()`,
`material_quantity()` and `shipped_units()` (§3) and a metric type `quantity` (§6); nothing else changes.)
Version 24 (2026-10-24: part A5, bills due (04 §10.2 `payables_due`; fact kind `payment_terms`, owner-approved) and the
owner's answers of 2026-10-24 (`build/DECISIONS.md`): an input `payment_terms` (§2), supplier matching (§4.2, the mirror
of §4) and payload sections `supplier_matching` and `payables_due` (§7); nothing else changes.)
Version 23 (2026-10-24: part A4, segments (04 §10.2 `days_to_get_paid_by_segment`, `receivables_aged_by_segment`; X-19;
fact kind `segment`, owner-approved) and the owner's answers of 2026-10-24 (`build/DECISIONS.md`): inputs `segments` and
`receivable_age_bands` (§2), a record-table field `segment` (§2.1) and a payload section `receivables_aged` (§7);
nothing else changes.)
Version 22 (2026-10-24: part A3, repayment schedules (04 §10.2 `fixed_monthly`, `loan_monthly`,
`credit_tranches_overdue`; fact kind `repayment_schedule`, owner-approved) and the owner's answers of 2026-10-24
(`build/DECISIONS.md`): an input `schedules` (§2), a function `fixed_monthly()` (§3) and payload sections
`loan_monthly` and `credit_tranches_overdue` (§7); nothing else changes.)
Version 21 (2026-10-24: part A2, facilities (04 §10.2 `facility_drawn[*]`, `facility_repaid[*]`, `interest_by_facility[*]`,
`facilities`, `cash_available`; fact kind `facility`, owner-approved) and the owner's answers of 2026-10-24
(`build/DECISIONS.md`): inputs `facility_facts` and `facility_lines` (§2), a record-table field `facility_id` (§2.1), a
function `unused_limits()` (§3) and a payload section `facility_limits` (§7); nothing else changes.)
Version 20 (2026-10-24: 04 §10.2 `pc_interest` and the owner's answer of 2026-10-24 (`build/DECISIONS.md`): a new
input `facilities` (§2) and `facility_type` = `packing_credit` on that lender's bank rows (§2.1); nothing else
changes.)
Version 19 (2026-10-24: part 4.6c, D-63 named people (owner-approved person vote) and the owner's answers of
2026-10-24 (`build/DECISIONS.md`): a label column and record-table field `payee_kind` (§2, §2.1) and a payload section
`biggest_payments_rows` (§7); nothing else changes.)
Version 18 (2026-10-24: part 4.4b, the owner's answers of 2026-10-24 (`build/DECISIONS.md`): `units` adds only lines
whose `qty` is printed (§2.1), and a new payload section `quantity_coverage` (§7) for 04's note on `units_sold`;
nothing else changes.)
Version 17 (2026-10-24: part 4.4, 04 §10.2 `units_sold_by_type[*]` and `price_per_unit_by_customer`, and the owner's
answers of 2026-10-24 (`build/DECISIONS.md`): a new input `units` (§2) and two payload sections `units_by_type` and
`price_per_unit_by_customer` (§7); nothing else changes.)
Version 16 (2026-10-24: audit fix 2, 04 §10.2 `party_days_to_pay[*]` and `daily_sales_party[*]`, and the owner's answers of
2026-10-24 (`build/DECISIONS.md`): `days_to_pay` is allowed under a group filter, and a new function `days_in_period()`
(§3); nothing else changes.)
Version 15 (2026-10-23: item 7.5, duplicate payments (11 §3.6 spec D-1, "written once here, implemented in both
engines"; 04 §12 `duplicate_payment_amount`; X-18) and the owner's answers of 2026-10-23 (`build/DECISIONS.md`): new
aggregates `repeat_sum(w)` and `repeat_count(w)` (§3) and a payload section `possible_duplicate_payments` (§7);
nothing else changes.)
Version 14 (2026-10-23: item 7.4, `owner_formula_result` (04 §8, §12; R-103) and the owner's answers of 2026-10-23
(`build/DECISIONS.md`): a new input `owner_formula` (§2) and a new function `owner_formula()` (§3); nothing else
changes.)
Version 13 (2026-10-23: item 7.3, `days_receivable` (04 §12 "average days from invoice date to matched receipt"; the
pack's related definitions: value-weighted, receipts in the period) and the owner's answers of 2026-10-23
(`build/DECISIONS.md`): a new aggregate `days_to_pay` (§3) and a new metric type `days` (scale 10, §6); nothing else
changes.)
Version 12 (2026-10-23: item 7.2, `three_year_result` (04 §12: "Σ of each year's `pl_after_interest`; partial year
excluded and said so") and the owner's decision on partial years (`build/DECISIONS.md`, 2026-10-23): a new input
`full_years` (§2) and a new function `sum_full_years` (§3); nothing else changes.)
Version 11 (2026-10-23: item 7.1, interest cover (04 §10.2 "No negative cover ratios: interest cover is
not_measurable when the result before interest is negative"; U-RND-05): a new function `cover_ratio(a, b)` (§3); a
new not_measurable reason `numerator_negative`; nothing else changes.)
Version 10 (2026-10-23: decision 17 stage 2, the purchase register (owner decision 17: "then purchase register"; 04
§6.3: "as sales_register with `vendor`"): `purchase_register` rows enter the record table as `doc_type = purchase`,
built exactly as sales rows (§2.1); they are never matched (§4) and no metric reads them yet, so every existing
figure stays the same; nothing else changes.)
Version 9 (2026-10-23: the lender statement (owner decision C2 (b) and the owner's approval of 2026-10-23 of the
`lender_statement` definition, `build/DECISIONS.md`): `lender_statement` rows enter the record table as `doc_type =
lender`, each facility its own balance group (§2.1); a lender statement covers a period only when it runs through
the period's last day, and `debt_outstanding`'s source rule needs every facility covered (§3); nothing else changes.)
Version 8 (2026-10-22: sub-step 8a, AI-proposed matches (owner decision 18; D1-D16, Q3b of 2026-10-16; Q15, Q16
and the approval of every proposed item of `build/reports/spec-c7-29-ai-proposed-matches.md`, 2026-10-22): two new
inputs, `accepted_matches` and `pinned_matches` (§2); a payment that more than one invoice set fits in pass 1 or 2 is
**ambiguous**: it is not matched, uses no invoice, and is listed for a person (owner decision Q16: "leave it
unmatched"); a person's choice is applied as a pinned match; pass 4 applies the accepted list after pass 3; every
match gains `deduction_ids` and `source`, `matching` gains `ambiguous_receipts`, `accepted_list_sha256` and
`pinned_list_sha256` (§4.1, §7).)
Version 7 (2026-10-20: owner decisions C and D of 2026-10-20 (`build/DECISIONS.md`): a label column `bank_account`
keeps two bank accounts a person said are different ("Different accounts: use both") apart, and the bank balance is
each account's own balance added together (§3); a new payload section `bank_files` gives every bank file's yearly
money in, money out and closing balance, whether it feeds or not, for the bank-book check (§7). The matching change of
decision 18 (D13), earlier called v7, is now v8.)
Version 6 (2026-10-17: decision 17 stage 1 and the owner decisions of 2026-10-16/17: `general_ledger` and
`account_ledger` rows enter the record table (§2.1); a label column `feeds` leaves out every row of a file a person
chose not to use for a bank account; new `doc_type` values `ledger` and `gl`).
Version 5 (2026-10-16: owner decisions A1 (a), A2 (c) and A3 (c): `trial_balance` rows enter the record table as
`doc_type = tb`, dated by their confirmed "as at" date, with the account class a person confirmed (§2.1); a trial
balance covers a period by that date (§3 sources_required); new field `account_class`).
Version 4 (2026-10-15: owner decisions 1, 7 and 8: the tolerance pass reaches `tolerance_days_before_invoice` days
before the invoice (§4); `capped_receipts` lists every receipt the `max_candidates` limit cut off (§4, §7);
`top_net_sum` sums signed amounts (§3)).
Version 3 (2026-10-15: owner decisions X3 (b) and "matching within the job's periods": a sales row with
`hold = yes` is left out of the record table (§2.1); matching runs only over rows dated inside the job's periods (§4)).
Version 2 (2026-10-12: zero-amount rule made consistent, zero receipts never matched). Source rules: `build/04-PIPELINE.md` §10 (10.2, 10.2a, 10.2b, 10.3, 10.4), `build/CLAUDE.md` N3, N12,
§9.2 items 1, 2, 102. Where this file is more precise than the pack, this file is the shared reading both
engines follow; every such point is listed in §9 for the lead and owner to confirm.

## 1. Independence (binding: 04 §10.4 rule 2)

- Engine 1 = `packages/py/pg/compute_py/` (Python `Decimal` over Parquet via pyarrow).
- Engine 2 = `packages/py/pg/compute_sql/` (DuckDB SQL over the same Parquet).
- They are written in **separate sessions**. The author of one engine never opens the other engine's folder.
- They may share ONLY: `pg.compute.formula` (the parsed AST), `pg.compute.registry`, `pg.compute.inputs`,
  `pg.core.*` (decimal context, canonical JSON, periods), `pg.labels.registry`, `pg.freeze.store.read_records`
  (the engine 1 author may use it; the engine 2 author should read Parquet through DuckDB).
- Each engine exposes exactly one entry point: `run(inputs: EngineInputs) -> dict` in `engine.py`, returning the
  payload of §7. The step-8 code serialises both payloads with `pg.core.canonical.dumps` and compares the bytes.
  **Any byte difference stops the job** (no retry; escalation `report_bug`).

## 2. Inputs (`pg.compute.inputs.EngineInputs`)

`inputs.fact_store_dir/records/<file_id>.parquet` per frozen file, and `inputs.manifest["files"]` with
`file_id`, `doc_type` (`bank_statement` | `sales_register` | `trial_balance` (v5) | `general_ledger` |
`account_ledger` (v6) | `lender_statement` (v9) | `purchase_register` (v10) | `credit_card_statement` (v29) |
`profit_and_loss` (v30) | `balance_sheet` (v31) | `financial_statements` | `payment_register` | `payroll_register` |
`ageing` | `government_tables` | `sefa` (v34)), `controls`, `period_start`, `period_end` (ISO dates; both null for a
trial balance, a P&L and a balance sheet, which print no dates on their lines).
`inputs.pl_months` (v30): `{file_id: [ISO date, ...] or null}`, one entry for **every** `profit_and_loss` file of the
manifest (an engine refuses a P&L file with no entry: an error), worked out once by shared code
(`pg.compute.pl_months`) from the file's `controls.periods` (04 §6.3: the labels of the record's `period[]` columns,
in column order). The list holds, for column i, the last day of the month that column's label names ("Jan 2023" →
`2023-01-31`); it is null when the file is **not by month** (any label that names no single month, such as a quarter,
a year or "Total", or the same month twice, or no labels at all: proposal 2026-10-28, "never split or guessed"). The
label rule (shared code only; the engines never read a label): spaces around the label are ignored; the label is an
English month name or its three-letter abbreviation (any case; a "." allowed only after the abbreviation), then one
space or one "-", then a four-digit year. The engines use the lists as given.
`inputs.full_years` (v12): `{metric_id: [fiscal-year ids]}` for every metric a `sum_full_years` node names: the
fiscal years whose files are proven to cover the whole year, worked out once by shared code (`pg.compute.coverage`)
from step 1's recorded covered period of each file (the owner's decision of 2026-10-23: never from the records' own
dates). The engines use the list as given; an engine never works out coverage itself.
`inputs.units` (v17): read once by shared code (`pg.compute.units`) from every sales-register record:
`{"unit_names": {printed line unit: unit id or null}, "units_text": {printed units_from_text: {"qty": "<decimal>",
"unit": "<unit id>"} or null}}`. The engines use both maps as given and never normalise a unit themselves.
`inputs.facilities` (v20): read once by shared code (`pg.compute.facilities`): `{"packing_credit": [party keys]}`, the
parties of the account ledgers a person classed `packing_credit_loan`. The engines use it as given.
`inputs.facility_facts` (v21): the checked `facility` facts, read once by shared code (`pg.compute.fact_kinds`): a list
of `{"fact_id", "party_key", "facility_id", "facility_type", "limit", "currency", "as_at", "narration_ref"}` (`limit`
an exact decimal string, `as_at` ISO). `inputs.facility_lines` (v21): `{"by_record": {record id: "<party key>/<facility
name>"}, "two_matches": [record ids]}` from the same shared code. The engines use both as given.
`inputs.schedules` (v22): the checked `repayment_schedule` facts from shared code (`pg.compute.fact_kinds`): a list of
`{"fact_id", "party_key", "facility_id" (a facility name or null), "rows": [{"due_date" (ISO), "principal", "interest"
(an exact decimal string, or "" for none), "currency"}]}`. A schedule's **facility key** is `party_key` when
`facility_id` is null, else `party_key/facility_id` (the same keys as the record field `facility_id`, v21).
`inputs.segments` (v23): `{party key: segment name}` from the checked `segment` facts (shared code). `inputs.receivable_age_bands`
(v23): a rising list of whole days (setting `receivable_age_bands`, default `[30, 60, 90]`): bands 0–30, 31–60, 61–90 and
"over 90" named `0-30`, `31-60`, `61-90`, `over-90`.
`inputs.payment_terms` (v24): `{party key: whole days}` from the checked `payment_terms` facts (shared code).
`inputs.instalments` (v27): from shared code, `{"by_party": {party_key: [[start, end], ...]}, "problems": [...]}`: per
party a person marked as paid in agreed instalments (a `classification` fact with value `instalments`), the ISO date
spans it covers (inclusive; `["0001-01-01", "9999-12-31"]` for every period), sorted. The engines use `by_party` as
given and never read the facts.
`inputs.loan_links` (v26): from shared code, `{"by_facility": {facility_ref: [file ids]}, "problems": [...]}`: the
`account_ledger` files a person linked to a facility (the `facility` fact's `loan_ledger`, its printed ledger name;
the fact's `facility_id` is the lender statements' `facility_ref`), already checked (a loan-class ledger, one facility
per ledger and one ledger name per facility). The engines use `by_facility` as given and never read the facts.
`inputs.main_material` (v25): the checked `main_material` fact from shared code, or null: `{"fact_id", "unit" (a unit
id, as `inputs.units.unit_names` gives them), "suppliers": [party keys], "line_text"}`. From v25 `inputs.units.unit_names`
also holds the units printed on purchase-register lines.
`inputs.owner_formula` (v14): the client's own P/L formula as read once by shared code (`pg.compute.owner_formula`)
from the job's facts: `{"state": "ok", "ast": <metric(id) nodes joined by add/sub>, "periods": [...], "fact_id"}`, or
`{"state": "none" | "two" | "invalid", ...}`. The engines use it as given and never read the facts themselves.
`inputs.labels_path` (Parquet): one row per frozen record: `record_id, file_id, party_key, category,
label_source, tag, hold, account_class, as_at, feeds, bank_account, payee_kind` (v19: `payee_kind` is `person`,
`not_person` or `unconfirmed` on bank-statement rows and bank-book rows, from step 7's person vote, and `n/a` on every
other row; a labels file without the column reads as `unconfirmed` on those bank rows and `n/a` elsewhere. v7: `bank_account` is `main` on every bank
statement row and every bank-book row, except the rows of a bank book a person said is a different account from the
statement ("use both"), which carry `book:<file_id>`; v29: a bank statement step 7 found to be a different account from
the first one (it does not chain, owner 2026-10-28) carries `statement:<file_id of that account's first statement>`,
and a card line carries `card:<card_last4>`; `""` on every other row. A labels file without the column reads
as `main` on bank rows and `""` elsewhere. v6: `feeds` is `yes` or `no`; every row whose label says
`feeds = no` is left out of the record table, whatever its doc type. v5: `account_class` is a class of labels.yaml `account_classes`,
`unclassified`, or `n/a` on bank and sales rows; `as_at` is an ISO date on trial-balance rows (v31: and balance-sheet rows) a person or the
printed date dated, `""` on every other row). Any other doc type: the engine refuses it (an error, never a skip). `inputs.label_flags[category]` gives `operating`, `variable`, `sensitive` as `yes`/`no`
(the category `n/a` is not in it: every flag of `n/a` is `no`).

**v8 matching inputs** (both `[]` when absent; §4.1): `inputs.accepted_matches`, a list of entries
`{"receipt_id", "invoice_ids": [...], "allocation": "all_full" | "last_partial", "deduction_ids": [...],
"party_link_fact_id": <string or null>, "source": "proposal" | "answer", "proposal_id", "question_id"}` (sub-step 8a's
code-checked list, `step8a/accepted_matches.json` key `matches`); `inputs.pinned_matches`, a list of
`{"receipt_id", "invoice_ids": [...], "pass": "exact" | "tolerance"}` (a person's choice for an ambiguous payment,
`step8a/pinned_matches.json` key `pins`). No amounts appear in either; every amount comes from the record table.

### 2.1 The record table every formula runs on ("txn")

Build one row per frozen record (v30: a P&L record builds one row per printed month, below). Every field used in a condition is a non-null string. (v19: every row that is not a bank-statement or bank-book row has `payee_kind` = `n/a`; v21: and `facility_id` = `""`; v30: every row that is not a `pl` or `bs` row has `section` = `""`.)

| column | bank_statement rows | sales_register rows |
|---|---|---|
| `record_id`, `file_id`, `seq` | from Parquet | from Parquet |
| `doc_type` | `bank` | `sales` |
| `date` | Parquet `date` | Parquet `date` |
| `month` | `M<yyyy>-<mm>` of `date` | same |
| `direction` | `in` if Parquet `amount` ≥ 0, else `out` | `in` if `amount` ≥ 0, else `out` (credit notes) |
| `amount` | abs(Parquet `amount`) (always ≥ 0) | abs(`amount`) |
| `signed_amount` | Parquet `amount` | Parquet `amount` |
| `balance` | Parquet `balance`; v28: see the paragraph below the table | null (never used) |
| `invoice_no` | `""` | Parquet `invoice_no` |
| `units` | 0 | abs(Σ `lines[].qty` over lines whose `qty` is not null) (v18) |
| `party_key`, `category`, `hold` | from labels (join on `record_id`) | from labels (`category` is `n/a`) |
| `label_flag:operating` / `:variable` / `:sensitive` | `inputs.label_flags[category]` | `no` |
| `matched` | `invoice` if matched by §4, else `none` | `none` |
| `facility_type` | `packing_credit` when `party_key` is in `inputs.facilities.packing_credit` (v20; bank-book rows too), else `none` | `none` |
| `account_class` | `n/a` | `n/a` |
| `segment` (v23) | `inputs.segments[party_key]`, else `no_segment` | the same rule on sales rows; `""` on every other row |
| `facility_id` (v21) | `inputs.facility_lines.by_record[record_id]` when present, else the row's `party_key` (bank-book rows too) | `""` |
| `payee_kind` (v19) | from labels (`unconfirmed` when the labels file has no such column) | `n/a` |

**Currency (v32).** Every row has `currency` (the job's currency, `inputs.currency`, unless stated here) and
`original_amount` (= `amount`, unless stated here). A `sales_register` record's currency is its Parquet `currency`
when that column exists and is not null, else the job's currency. When it differs from the job's currency, the file's
manifest `controls.conversion` must have `to` equal to the job's currency and a rate `rates[<currency>]` (an exact
decimal string as printed); then the row has `currency` = the record's currency, `original_amount` = abs(Parquet
`amount`), `signed_amount` = Parquet `amount` × rate and `amount` = abs(`signed_amount`), exact (no rounding; the
product of two exact decimals; a product with more than 6 decimal places is an error, never rounded to fit), and
`direction` from the sign of Parquet `amount` as usual. Without such a rate the
record builds **no row** (never converted at any other rate) and is listed in §7 `currency_conversions` with
`rate` null. Held invoices (v3) and `feeds = no` records (v6) build no row before this rule. Only `sales_register`
records carry a currency. `currency` and `original_amount` are not condition fields (§3). Unchanged by v32 and still
open in v32 and settled by v33 (§7): `price_per_unit_by_customer` converts line values at the invoice's rate.

A bank line with amount exactly 0 is `in` with amount 0 (same rule as the table above; contract v2 removed the
v1 contradiction between the two).

**Card-statement rows (v29).** One row per frozen `credit_card_statement` record whose label says `feeds = yes`:
`doc_type` = `card`; `date`, `month` from Parquet `date` (the posting date); `signed_amount` = **minus** Parquet
`amount` (04 §6.3: the amount is the effect on the balance owed, so a purchase, fee or interest charge is money out and a
payment or credit is money in); `amount` = abs; `direction` = `in` when `signed_amount` ≥ 0, else `out`; `balance` = the
file's printed `controls.previous_balance` (refused, an error naming the file, when it is not printed) plus the Parquet
`amount` of every row of that file up to and including this one in `seq` order (the balance owed; step 6 proves
previous + lines = the printed new balance); `invoice_no` = `""`; `units` = 0; `party_key`, `category`, `hold`,
`payee_kind`, `bank_account` from labels as on a bank row; `label_flag:*` = `inputs.label_flags[category]`; `matched` =
`none` (§4 matches only `bank` and `sales` rows); `facility_type` = `none`; `facility_id` = `""`; `account_class` =
`n/a`; `segment` = `inputs.segments[party_key]`, else `no_segment`. `opening_balance` / `closing_balance` read only the
rows their `where` selects; the registry's cash formulas select `doc_type = bank`, so a card's balance owed never enters
cash. A card statement is not a bank file for `bank_files` (§7) and not a bank statement for v28.

**P&L rows (v30; decision 17 stage 3, proposal §1 approved 2026-10-28).** For each frozen `profit_and_loss`
record whose label says `feeds = yes` (records whose label says `feeds = no` are skipped before any check): its
Parquet `section` must be one of `income`, `cogs`, `expenses`, `other_income`, `other_expenses` (04 §6.3), else the
engine refuses (an error naming the record). When `inputs.pl_months[file_id]` is null the record builds no rows.
Otherwise its Parquet `period` (a list of money values, one per printed column) must have exactly as many entries as
`inputs.pl_months[file_id]`, else the engine refuses (an error naming the record); then for each column i, in column
order, whose value v is not null (a blank cell builds no row): one row with `record_id`, `file_id`, `seq` from the
record (the same `record_id` on each of the record's rows); `doc_type` = `pl`; `date` = `inputs.pl_months[file_id][i]`;
`month` = `M<yyyy>-<mm>` of that date; `signed_amount` = v when `section` is `income` or `other_income`, else −v (cost
of sales, expenses and other expenses reduce the result); `amount` = abs(`signed_amount`); `direction` = `in` when
`signed_amount` ≥ 0, else `out`; `balance` = null; `invoice_no` = `""`; `units` = 0; `party_key` = `""`; `category`
= `n/a`; `hold` = `no`; every label flag `no`; `matched` = `none`; `facility_type` = `none`; `account_class` = `n/a`
(whatever the label holds); `bank_account` = `""`; `payee_kind` = `n/a`; `facility_id` = `""`; `segment` = `""`;
`section` = the record's `section`. The record's printed `total` is not read (step 6 has already proved it equals its
months). P&L rows are never receipts or invoices (§4 selects only `bank` and `sales`).

**Balance-sheet rows (v31; proposal §2 approved 2026-10-28; dated as owner decision A2 (c)).** For each frozen
`balance_sheet` record whose label says `feeds = yes` (others skipped before any check): its Parquet `section` must be
one of `assets`, `liabilities`, `equity` (04 §6.3) and its Parquet `amount` must not be null, else the engine refuses
(an error naming the record). A record whose label `as_at` is empty builds no row (a balance sheet no one dated is not
used, exactly as a trial balance, v5). Otherwise one row: `doc_type` = `bs`; `date` = the label's `as_at`; `month` =
`M<yyyy>-<mm>` of that date; `signed_amount` = Parquet `amount` when `section` is `assets`, else −`amount`; `amount` =
abs(`signed_amount`); `direction` = `in` when `signed_amount` ≥ 0, else `out`; `balance` = null; `invoice_no` = `""`;
`units` = 0; `party_key` = `""`; `category` = `n/a`; `hold` = `no`; every label flag `no`; `matched` = `none`;
`facility_type` = `none`; `account_class` = the label's `account_class` (as a trial-balance row); `bank_account` =
`""`; `payee_kind` = `n/a`; `facility_id` = `""`; `segment` = `""`; `section` = the record's `section`. Balance-sheet
rows are never receipts or invoices.

**A bank statement with no running balance on its lines (v28).** When any frozen record of a `bank_statement` file
has a null `balance`, every row built from that file gets `balance` = the file's printed `controls.opening_balance`
(Decimal of the string) plus the `signed_amount` of every row of that file up to and including this one, in (`date`,
`seq`, `record_id`) order, the order the balance aggregates of §3 read (v29 correction: a statement that prints its
lines grouped by section, deposits then checks then withdrawals, is not in date order by `seq`; found by the golden
run, 2026-10-28); the Parquet `balance` of that file's records is not read. A file whose label rows say `feeds = no` builds no
rows and is not affected. Such a file with no `controls.opening_balance` is refused (an error naming the file), never
worked out another way. Step 6 has already proved that the printed opening plus the lines equals the printed closing
balance (G6), so the last row's balance is the printed closing. A file whose every record prints a balance is
unchanged.

**Trial-balance rows (v5; owner decisions A1 (a), A2 (c), A3 (c), 2026-10-16).** One row per frozen
`trial_balance` record **whose label `as_at` is not empty** (a trial balance no one dated is not used: its rows are
left out of the record table, like a held invoice). Columns: `doc_type` = `tb`; `date` = the label's `as_at`;
`month` = `M<yyyy>-<mm>` of that date; `signed_amount` = `credit − debit` (Parquet; a null side counts as 0);
`amount` = abs(`signed_amount`); `direction` = `in` when `signed_amount` ≥ 0 (a credit balance; 0 is `in`), else
`out` (a debit balance); `balance` = null; `invoice_no` = `""`; `units` = 0; `party_key` = `""`; `category` =
`n/a`; `hold` = `no`; every `label_flag` = `no`; `matched` = `none`; `facility_type` = `none`; `account_class` = the
label's `account_class`. Trial-balance rows are never receipts or invoices (§4 selects only `bank` and `sales`).
**General-ledger and account-ledger rows (v6; decision 17 stage 1).** A row is built for every frozen record of
these types whose label says `feeds = yes`, except a composite "(as per details)" voucher (`is_composite =
true`): only its parts (`parent_record_id` set) carry money (04 A-14). A null debit or credit counts as 0.

- `general_ledger` → `doc_type` = `gl`; `date`, `month` from Parquet `date`; `signed_amount` = Parquet `amount` (the
  sign as printed); `amount` = abs; `direction` = `in` when `signed_amount` ≥ 0, else `out`; `balance` = Parquet
  `balance`; `invoice_no` = `""`; `units` = 0; `party_key` = `""`; `category` = `n/a`; `hold` = `no`; every
  label flag `no`; `matched` = `none`; `facility_type` = `none`; `account_class` = the label's.
- `account_ledger` whose label `account_class` is `bank` (a bank book) → `doc_type` = `bank`, a bank record like a
  bank statement row: `signed_amount` = `debit − credit` (a debit to a bank account is money in, whatever side the
  ledger prints); `amount` = abs; `direction` = `in` when `signed_amount` ≥ 0, else `out`; `invoice_no` = `""`;
  `units` = 0; `party_key`, `category`, `hold` and the label flags from the labels, exactly as for bank statement
  rows; `account_class` = `bank`; `balance` = the running money balance: start from the file's printed
  `controls.opening_balance`, taken as it is when `controls.balance_side_positive` is `Dr` and negated when it is
  `Cr`, then add each row's `signed_amount` in `seq` order (composite vouchers skipped, their parts included).
- every other `account_ledger` (a loan, a sister company, unclassified) → `doc_type` = `ledger`: `s` = +1 when
  `balance_side_positive` is `Dr`, −1 when `Cr`; `signed_amount` = `s × (debit − credit)` (the change in the
  ledger's printed balance); `amount` = abs; `direction` = `in` when `signed_amount` ≥ 0, else `out`; `balance` =
  the printed `opening_balance` plus each row's `signed_amount` in `seq` order (composites skipped); `invoice_no` =
  `""`; `units` = 0; `party_key` = `""`; `category` = `n/a`; `hold` = `no`; every label flag `no`; `matched` =
  `none`; `facility_type` = `none`; `account_class` = the label's.
- A missing `opening_balance`, or a `balance_side_positive` that is not `Dr` or `Cr`, on an account ledger that has
  rows in the record table → the engine refuses (an error, never a guess; step 6 already refuses such a file).
- Ledger and general-ledger rows are never receipts or invoices for matching (§4 selects `bank` rows by category
  and `sales` rows); a bank-book row is a bank row and takes part in matching like any bank row.

**Purchase-register rows (v10; decision 17 stage 2).** One row per frozen `purchase_register` record, built exactly
as a `sales_register` row (the table above, 04 §6.3 "as sales_register with `vendor`"), with: `doc_type` =
`purchase`; `direction` = `in` when Parquet `amount` ≥ 0 (a bill), else `out` (a debit note or a supplier's credit
note); `amount` = abs; `signed_amount` = Parquet `amount`; `balance` = null; `invoice_no` = Parquet `invoice_no` (the
bill's number as printed); `units` = abs(Σ `lines[].qty` over lines whose `qty` is not null) (v18); `party_key` = the label's `party_key`, or `""` when the
label has none; `category`, `hold` = the label's; every label flag `no`; `matched` = `none`; `facility_type` =
`none`; `account_class` = `n/a`; `bank_account` = `""`. As for sales (v3), a row whose label has `hold = yes` is left
out, and (v6) a row whose label says `feeds = no` is left out. A purchase record with no label row, or a label with
no `category` or no `hold` (only `party_key` may be empty), → refuse; that refusal comes before any row is left out.
Purchase rows are never receipts or invoices for matching (§4 selects only `bank` and `sales`). A file covers a
period by its `[period_start, period_end]`, like other files (§3).

**Lender-statement rows (v9; owner decision C2 (b), definition approved 2026-10-23).** One row per frozen
`lender_statement` record: `doc_type` = `lender`; `date`, `month` from Parquet `date`; `signed_amount` = Parquet
`amount` (its effect on the balance owed: drawn, interest and charges +, repayments −); `amount` = abs;
`direction` = `in` when `signed_amount` ≥ 0, else `out`; `balance` = Parquet `balance` (the balance owed after the
line); `invoice_no` = `""`; `units` = 0; `party_key` = `""`; `category` = `n/a`; `hold` = `no`; every label flag
`no`; `matched` = `none`; `facility_type` = `none`; `account_class` = the label's; `bank_account` = `facility:` + the
file's `controls.facility_ref` exactly as printed, so `opening_balance` / `closing_balance` keep each facility
apart and add the facilities together (§3, v7 grouping). A lender-statement file with no `controls.facility_ref`
(missing, not a string, or `""`; a value of spaces is kept as printed), or no `controls.statement_date` (an ISO
date), → the engine refuses (an error, never a guess). As for every other file (v6), a row whose label says `feeds =
no` is left out, and a file whose rows all say so covers nothing; a lender record with no label row → refuse.
Lender rows are never receipts or invoices (§4 selects only `bank` and `sales`).

**The six types of v34 (owner-approved 2026-11-14).** Common rules, as for every type: a record whose label says
`feeds = no` builds no row; a record with no label row is refused (an error naming it); a malformed record is refused
with an error naming it, never skipped; `matched` = `none`; `currency` = the job's and `original_amount` = `amount`;
`balance` = null; `units` = 0; `invoice_no` = `""` unless stated. New columns, `""` (or `0` for money) on every row not
named: `span_start` (ISO date), `net`, `overtime` (exact money strings), `employee_ref`, `age_band`.

- `financial_statements` → `doc_type` = `fs`. `statement` must be `balance_sheet`, `income_statement` or `cash_flow`,
  else refused. `date` = Parquet `period_end`; `month` from it; `span_start` = Parquet `period_start`; `signed_amount`
  = Parquet `value` as printed; `amount` = abs; `direction` = `in` when ≥ 0, else `out`; `section` = `statement`;
  `party_key` = `""`; `category` = `n/a`; `hold` = `no`; label flags `no`. **Whole years only:** a `fs` row counts in
  a fiscal-year period only when [`span_start`, `date`] is exactly that fiscal year (a `balance_sheet` row, a point in
  time, counts in the fiscal year whose last day is `date`); in every other period it counts in nothing, and a metric
  that needs `financial_statements` there is `not_measurable` with reason `annual_figure_only`. Cash flow is
  `statement = cash_flow` here (A1); there is no separate type.
- `payment_register` → `doc_type` = `payment`. `date`, `month` from Parquet `date`; a negative Parquet `amount` is
  refused (A2, an error naming the record); `signed_amount` = −`amount`; `amount` = Parquet `amount`; `direction` =
  `out`; `invoice_no` = Parquet `reference` (`""` when null); `party_key`, `category`, `hold`, `payee_kind` and label
  flags from the label, as on a bank row. It feeds money-out metrics only where a person chose it for a period no
  bank statement covers (B4 as refined by the owner, 2026-11-14); a record dated in a period a bank statement covers,
  or not chosen, gets `feeds = no` from step 7. Engines need no rule for this: they skip `feeds = no` records.
- `payroll_register` → `doc_type` = `payroll`. Needs the Parquet fields `pay_date` and `overtime` (04 §6.3 change Q2,
  2026-11-14). A record with no `pay_date` builds no row, and a metric needing `payroll_register` over a period of that
  file is `not_measurable` with reason `no_pay_date`. Otherwise: `date` = `pay_date`; `month` from it; `signed_amount`
  = −`gross`; `amount` = `gross`; `direction` = `out`; `net` = Parquet `net`; `overtime` = Parquet `overtime` (`0`
  when null); `employee_ref` as locked; `party_key` = `""`; `category` = `n/a`; `hold` = `no`; label flags `no`.
  `deductions{}` is not summed. **Owner decision 2026-11-14 (payroll validation; no engine-specific reading):** a
  record whose `net` is null is refused (an error naming the record); a `net` of zero is valid and kept as `0`, never
  confused with a missing one; a record whose `gross` is negative is refused (an error naming the record) until a
  separately approved rule defines reversals or adjustments. Neither engine substitutes zero for a missing `net` nor
  turns a negative `gross` into a positive amount. Both checks apply to records whose label says `feeds = yes`.
- `ageing` → `doc_type` = `ageing`, a dated snapshot like a trial balance (v5): a record whose label `as_at` is empty
  builds no row. The label's `account_class` must be `receivables` or `payables` (a person marks the file at step 7,
  A4a); otherwise no row. `date` = the label's `as_at`; `month` from it; `signed_amount` = Parquet `amount`; `amount` =
  abs; `direction` = `in` when ≥ 0, else `out`; `party_key`, `category`, `hold` from the label; `segment` =
  `inputs.segments[party_key]`, else `no_segment`; `account_class` = the label's; `age_band` =
  `inputs.age_bands[file_id][printed bucket]`, from shared code (A4b: a printed bucket maps to one band of
  `receivable_age_bands` only when its day range is printed exactly; otherwise `""`, and a metric that needs bands
  over that file is `not_measurable` with reason `bucket_unmapped`).
- `government_tables` → `doc_type` = `gov`; `sefa` → `doc_type` = `sefa`. Records only: one row per record with
  `signed_amount` = Parquet `value` (`gov`) or `amount` (`sefa`), `amount` = abs, `direction` from the sign,
  `party_key` = `""`, `category` = `n/a`, `hold` = `no`, label flags `no`. No registry formula may select them (the
  registry lint refuses `doc_type = gov` or `sefa`).

**v34 points settled by the owner after the engines' review (2026-11-14; both engines alike, no engine-specific
reading; `build/reports/contract-v34-proposal-2026-11-14.md`).**

1. A `payroll_register` record whose `gross` is null is refused (an error naming the record), whether or not it has a
   `pay_date`; never read as zero and never skipped. (With the payroll bullet above: null `net` refused, zero `net`
   valid, negative `gross` refused.)
2. The payload's `contract_version` is `"34"`.
3. **Ageing coverage (like a balance sheet, v31):** an `ageing` file covers a period when one of its rows (dated by the
   label's `as_at`) lies in that period; a metric needing `ageing` over a period no such row lies in is `not_measurable`
   with reason `source_missing`.
4. **`bucket_unmapped`:** a metric is not measurable for this reason only through `ageing` rows of the period (and of
   its group, for a table) whose `age_band` is `""` and for which the formula's condition would hold if that band were
   one of the bands; other unmapped rows never block it. **`no_pay_date`:** a payroll file with a record that has no
   `pay_date` makes a metric needing `payroll_register` not measurable with this reason in the periods its dated span
   overlaps, or in every period when none of its records has a `pay_date`; it is decided before coverage.
5. **Empty money values are refused** (an error naming the record), never read as zero: a null `value` of a
   `financial_statements` or `government_tables` record, a null `amount` of a `payment_register`, `ageing` or `sefa`
   record, and a null `period_start` or `period_end` of a `financial_statements` record. These checks, like every check
   of these six types, apply to records whose label says `feeds = yes`.
6. **Defaults:** `ageing` rows carry every label flag `no`; `payment` rows have `segment` `""` and `bank_account` `""`;
   `account_class` is `n/a` on `fs`, `payment`, `payroll`, `gov` and `sefa` rows; `gov` and `sefa` rows have `date`
   and `month` null (they are in no formula's row set); in `record_tables`, an `account_ledger` file that builds no rows
   is named `bank` when the label of its first record that is not a composite voucher has `account_class` `bank`, else
   `ledger`.

**Excluded invoices (v3; owner decision 2026-10-15, X3 (b)).** A `sales_register` row whose label has `hold = yes`
is **left out of the record table**: it is an invoice (or credit note) a person excluded from sales with a confirmed
`exclusion` fact (04 §8); step 7 sets `hold = yes` on it and names the fact in `label_source`. Being out of the record
table, it is in no metric, no table, no `record_count` and no matching. Bank rows are unchanged: `hold = yes` on a bank
row still only keeps that receipt out of matching (§4).

### 2.2 Version 35: payroll and ageing metrics (owner-approved 2026-11-14)

Both engines alike; no engine-specific reading.

1. **`sum_of(overtime)`** → Σ `overtime` of the base set (exact; every row that is not `payroll` has `overtime` = 0,
   §2.1 v34). `sum_of` accepts `units` and `overtime`; any other field is refused by the registry.
2. **`count_distinct(date)`** → the number of distinct `date` values of the base set. `count_distinct` accepts
   `invoice_no`, `party_key`, `record_id` and `date`.
3. **Ageing: as at the period's last day** (replaces v34 settled point 3). An `ageing` row is in the base set of a
   period P (`start`, `end`) only when its `date` equals `end`; an ageing row dated on any other day of P is in no
   base set of P. Coverage: an `ageing` file covers P when one of its record-table rows is dated on `end`; none →
   not_measurable `source_missing`. **`more_than_one_ageing`:** when the base set of any aggregate of a metric for P
   (after its condition and group filter) holds `ageing` rows of two or more files, the metric is not_measurable with
   this reason (two lists are never added together, as for balance sheets, v31). Decided after `bucket_unmapped` and
   `terms_unclear` (point 4), before evaluation.
4. **`past_terms`** (new record-table column; values `yes`, `no`, `""`). On an `ageing` row: `inputs.ageing_past_terms
   [record_id]`; on every other row `""`. `inputs.ageing_past_terms` (`{record_id: "yes" | "no" | ""}`, one entry per
   ageing record) is worked out once by shared code (`pg.compute.past_terms`), never by an engine: with the row's
   `age_band` (§2.1 v34) and t = `inputs.payment_terms[party_key]` (v24, whole days): a band's first day a is 0 for
   the first band and the previous edge + 1 after it; its last day b is its edge (none for `over-N`). `yes` when
   a > t (every day of the band is past the terms); `no` when b is not none and b ≤ t (no day is); `""` otherwise
   (the band straddles the terms), and `""` when the party has no terms or the row's `age_band` is `""`. Never split
   or guessed. `past_terms` is usable in conditions (values `yes`, `no`). **`terms_unclear`:** only an aggregate
   whose condition reads `past_terms` can be blocked, and only by `ageing` rows of the period (and of its group, for a
   table) whose `past_terms` is `""` and for which that condition would hold if `past_terms` were `yes`, or would hold
   if it were `no`; then the metric is not_measurable with this reason. A condition that does not read `past_terms`
   is never blocked by it. Decided after `bucket_unmapped` (v34 point 4).
5. **Whose reason it is.** `bucket_unmapped`, `terms_unclear` and `more_than_one_ageing` belong to the metric: when
   any aggregate of the metric's own formula meets one of them in P, the metric is not_measurable in P with that
   reason (first in the order `bucket_unmapped`, `terms_unclear`, `more_than_one_ageing`), never
   `depends_not_measurable`, whatever arithmetic surrounds the aggregate. A metric that meets one only through
   `metric(id)` gets `depends_not_measurable`, as for every not-measurable operand.

### 2.3 Version 36: printed totals of audited statements (owner-approved 2026-11-14)

Both engines alike; no engine-specific reading.

1. **Input.** `inputs.fs_totals` = `{<total>: {<ISO date>: {<file_id>: <exact decimal string as printed>}}}`, worked
   out once by shared code (`pg.compute.fs_totals`) from the frozen controls of every `financial_statements` file
   that has at least one label row with `feeds = yes` (v6). 04 §6.3 keeps a statement's totals per period; the date is
   that period's last day. Shared code leaves out a total printed with no period, a key that is not an ISO date, an
   empty value and a value with more than 6 decimal places, so every value an engine sees is exact at scale 6.
   Engines never read a control themselves.
2. **AST.** `{"op": "func", "fn": "printed_total", "args": [], "control": <total>}`, where `<total>` is one of
   `total_assets`, `total_liabilities`, `total_equity`, `revenue`, `net_income`, `cash_beginning`, `cash_ending`,
   `net_cash_operating`, `net_cash_investing`, `net_cash_financing` (the registry refuses any other, and refuses the
   function in a table cell).
3. **Value for a period P (`start`, `end`).** When P's id is not a fiscal year (quarters, months, `ALL`) →
   not_measurable `annual_figure_only` (as v34's whole-years rule). Otherwise let E = `inputs.fs_totals[<total>][end]`
   (empty when absent): no file → not_measurable `source_missing`; two or more files → not_measurable
   `more_than_one_statement` (two statements are never added together); one file → its value, exact (Decimal /
   DECIMAL(38,6)), signed as printed. **Whose reason it is** (as §2.2 point 5): when a `printed_total` in the
   metric's own formula is not_measurable in P, the metric is not_measurable in P with that reason, never
   `depends_not_measurable`; with several, the first in the formula's left-to-right order gives it. Through
   `metric(id)` the usual `depends_not_measurable` applies.
   When the same formula also meets a reason of §2.2 point 5, that one wins (`bucket_unmapped`, `terms_unclear`,
   `more_than_one_ageing`, then the `printed_total` reasons). All are decided after `sources_required`, before
   evaluation.
4. **`record_count`.** `printed_total` reads no record-table rows and adds none (§3.1).

## 3. Formula semantics (the AST of `pg.compute.formula`)

A metric is evaluated for one period P = (start, end) inclusive, and optionally one **group filter** G
(table cells, §5). Values are exact Decimals; nothing is rounded except where stated.

- **Base set of an aggregate**: txn rows with `start ≤ date ≤ end`, the `where` condition true, and G (if any) true.
- Fields usable in conditions (v5 adds `account_class`): `doc_type`, `category`, `direction`, `party_key`,
  `facility_type`, `matched`, `month`, `account_class`, `label_flag:*` (and `payee_kind` v19, `facility_id` v21,
  `segment` v23; v30 adds `section`, whose values are `income`, `cogs`, `expenses`, `other_income`,
  `other_expenses`, `assets`, `liabilities`, `equity` or `""`; `doc_type` gains `pl` (v30) and `bs` (v31)).
- Conditions: `eq` = field value equals the string; `ne` = not equal; `in` = in the list; `and`/`or`/`not` as usual.
- `sum` → Σ `amount` of the base set (0 if empty). `count` → number of rows. `count_distinct(f)` → number of distinct
  values of `f`. `sum_of(units)` (EXT) → Σ `units`.
- `top_sum(n, f)` (EXT) → group the base set by `f`, Σ `amount` per group, add the `n` largest sums
  (ties: smaller group value first). Fewer than `n` groups → all of them. Empty → 0.
- `top_net_sum(n, f)` (EXT, v4) → exactly as `top_sum`, but each group sums `signed_amount` (so a credit note,
  `direction = out`, reduces its customer's sum). Groups are ranked by that signed sum (largest first; ties: smaller
  group value first) and the `n` largest are added, even when negative. Empty → 0. (Owner decision 8, 2026-10-15.)
- `opening_balance(where)` (EXT; not allowed under a group filter): S = rows with the `where` true, **any date**.
  S empty → not_measurable `no_records`. v7: S is split by the rows' `bank_account` (a row with no bank account counts
  as `main`); the result is the sum over the groups of each group's own opening, each group ordered by (`date`,
  `seq`, `record_id`): if the group has a row dated in [`start`, `end`], the first such row's `balance −
  signed_amount` (the balance just before the period's first line); otherwise, if it has a row dated before `start`,
  the `balance` of the last such row; otherwise its first row's `balance − signed_amount`. (v7 amendment 2026-10-20,
  found with owner decision E: a year with no bank records must not hand the next year a balance from before the gap.
  For one continuous file this equals the v6 rule.)
- `closing_balance(where)` (EXT): S as above. If no row of S has `date ≤ end` → not_measurable `no_records`. v7:
  otherwise the sum over the groups: a group with a row dated `≤ end` gives the `balance` of its last such row; a
  group whose first row is after `end` gives its first row's `balance − signed_amount` (its balance before its first
  line). (One group: exactly the v6 rule.)
- `num` → Decimal of the string. `add`/`sub`/`mul` exact.
- `div` → exact quotient rounded half-even to **10 decimal places**; divisor 0 → not_measurable `division_by_zero`.
- `ratio(a, b)` → same rounding; `b ≤ 0` → not_measurable `base_not_positive` (E2E C3: invalid base).
- `days_to_pay(records where c)` (EXT, v13; allowed under a group filter from v16): S = the base set as for every
  aggregate (rows with `c` true, dated in [`start`, `end`], and under a group filter G only the rows whose G field
  equals G's key, as for `sum`). Every receipt of S that a match (§4, §4.1: passes 1-4,
  a person's pinned choices and accepted entries alike) settled invoices with gives one item per invoice it settled:
  days = the receipt's `date` − the invoice's `date` in whole days (negative when the receipt is dated before the
  invoice; counted as it is), weight w = the amount the match settled on that invoice = the invoice's `open` just
  before that match minus just after it (a full payment: its whole `open`; a part payment, pass 3: the receipt's
  `amount`; an accepted `last_partial` entry: `rest` on its last invoice). Value = Σ(days × w) ÷ Σ w, exact quotient
  rounded half-even to 10 decimal places. No item → not_measurable `no_records`. Its §3.1 base set is the receipts
  that gave at least one item.
- `repeat_sum(w)(records where c)` / `repeat_count(w)(records where c)` (EXT, v15; `w` a whole number of days; not
  allowed under a group filter): C = every row with `c` true, **of any date**. Order C by (`date`, `seq`,
  `record_id`). A row r of C is a **possible repeat** when C holds an earlier row e (earlier in that order) with
  e.`party_key` = r.`party_key` ≠ `""`, e.`signed_amount` = r.`signed_amount` exactly, and r.`date` − e.`date` ≤ `w`
  days. Each repeat counts once, so three in a row count as two. v27: then every repeat r whose `date` lies inside
  a span of `inputs.instalments.by_party[r.party_key]` is left out (the later payment decides; the earlier rows still
  serve as earlier rows for the search above). `repeat_sum` = Σ `amount` of the repeats dated in [`start`, `end`];
  `repeat_count` = their number (none → 0). Its §3.1 base set is those repeats.
- `owner_formula()` (EXT, v14; no arguments): by `inputs.owner_formula`: state `none` → not_measurable
  `no_owner_formula`; `two` → not_measurable `two_owner_formulas`; `invalid` → not_measurable `owner_formula_invalid`;
  `ok` with a non-empty `periods` list that does not contain the period → not_measurable `out_of_scope`; otherwise the
  value of its `ast` at the period, evaluated exactly as a registry formula (each `metric(id)` the referenced metric's
  output value; a not_measurable operand spreads as `depends_not_measurable`). Under a group filter the `ast` is
  evaluated under the same filter, as `metric()` is. Its §3.1 base set is that of the `metric()` references it
  evaluated.
- `sum_full_years(metric(m))` (EXT, v12; not allowed under a group filter): at period `ALL`, the exact sum of
  `metric(m)` at each fiscal year in `inputs.full_years[m]`, in that list's order (each the referenced metric's output
  value, §6, as `metric(id)` gives it); an empty list → not_measurable `no_full_year`; any of those years
  not_measurable → `depends_not_measurable`. At any period other than `ALL` → not_measurable `combined_period_only`
  (checked first). Its argument is a plain `metric(id)` (no `[key]`, no `@period`; otherwise the engine refuses); a
  metric missing from `inputs.full_years` counts as an empty list; the list is used as given. Its `record_count` is
  the records behind the summed years' values (§3.1, through `metric()` references).
- `days_in_period()` (EXT, v16; no arguments): the number of days from `start` to `end`, both included (a whole
  number), the same under a group filter. Its §3.1 base set is empty. 04 §10.2 `daily_sales_party`: "÷ days in that
  year".
- `balance_owed()` (EXT, v26; no arguments; not allowed under a group filter; `debt_outstanding`'s formula, with
  `sources_required: [lender_statement]` checked first, §3 sources_required): over every facility (each distinct
  `controls.facility_ref` among the lender-statement files), the sum of: when a lender-statement file of that facility
  covers P (v9), the statement rows' balance at the end of P's last day (the rule above, over S); else its linked
  ledger's balance at the end of P's last day (over L, v26). Its §3.1 base set is the rows whose `balance` was used.
- `material_value()`, `material_quantity()` and `shipped_units()` (EXT, v25; no arguments; not allowed under a group
  filter). The **material lines** of P: the Parquet `lines` of record-table rows with `doc_type = purchase`,
  `direction = in` (debit notes left out), `date` in P and `party_key` in `inputs.main_material.suppliers`, each line
  with a `qty` and a `value` that are not null, whose `unit` maps (`inputs.units.unit_names`) to the material's `unit`,
  and, when `line_text` is not `""`, whose `description` contains it (case ignored). `material_value()` = Σ `value`,
  `material_quantity()` = Σ `qty` of those lines; with `inputs.main_material` null → not_measurable `no_main_material`;
  no material line → not_measurable `no_records`. `shipped_units()`: the **sales lines** of P = the Parquet `lines`
  with a `qty` not null of record-table rows with `doc_type = sales`, `direction = in`, `date` in P; none →
  not_measurable `no_records`; unless every such line has a `unit` that maps to one and the same unit id →
  not_measurable `sales_units_mixed` (owner 2026-10-26: nothing converted); else Σ their `qty`. Their §3.1 base set
  is the rows whose lines were used. The registry divides them with `ratio()` (E2E C3).
- `fixed_monthly()` (EXT, v22; no arguments; not allowed under a group filter): the six calendar months M1..M6 that end
  with the month of `end`. When `start` is after the first day of M1 → not_measurable `period_too_short`. The rows: bank
  rows (`doc_type = bank`) with `direction = out`, `party_key` ≠ `""`, `category` not in [`own_transfer_out`,
  `loan_principal_repaid`, `interest_paid`, `financing_in`], `party_key` not the party of any schedule
  (`inputs.schedules`), dated in M1..M6. Per payee and month, T = Σ `amount`. A payee is **recurring** when its median
  m = (the 3rd + 4th smallest of its six month totals, months with no row giving 0) ÷ 2 is > 0 and at least 5 of its
  six months have T > 0 and |T − m| × 20 ≤ m (within 5%, owner-confirmed). Value = Σ over recurring payees of their six
  totals, ÷ 6, rounded half-even to 6 decimal places (no recurring payee → 0). Its §3.1 base set is the rows of the
  recurring payees.
- `unused_limits()` (EXT, v21; no arguments; not allowed under a group filter): over the facility facts
  (`inputs.facility_facts`) whose `as_at` is in [`start`, `end`] and whose `currency` is the job's currency: for each,
  the **drawn** amount = the balance owed on `as_at` read from the lender-statement rows (`doc_type = lender`) of the
  files whose `controls.facility_ref` equals the fact's `facility_id` exactly and that cover `as_at` (`period_start` ≤
  `as_at` ≤ `controls.statement_date`): the `balance` of the last such row dated ≤ `as_at` in (`date`, `seq`,
  `record_id`) order, or, when none is, the first row's `balance` − its `signed_amount`. Value = Σ (`limit` −
  drawn) over the facts that have such a file (none → 0). Its §3.1 base set is the lender rows read.
- `cover_ratio(a, b)` (EXT, v11): as `ratio(a, b)` (same rounding; `b ≤ 0` → not_measurable `base_not_positive`,
  checked first), and when `b > 0` and `a < 0` → not_measurable `numerator_negative` (a cover ratio is never
  negative: 04 §10.2, U-RND-05). `a = 0` gives 0. A not_measurable operand spreads as for every function.
- `abs`, `min`, `max` exact.
- `metric(id)` → the referenced metric's **output value** for the same period (already rounded to its own scale,
  §6). `metric(id@PREV)` → the previous period of the same kind: FY → previous FY; quarter → previous quarter
  (Q1 → previous FY's Q4); `ALL` or a period starting before `all_range` start → not_measurable `no_previous_period`.
  Inside a table cell, `metric(id)` is **re-evaluated under the same group filter**, not read from the scalar output.
- not_measurable spreads: any operand not_measurable → the result is not_measurable with reason
  `depends_not_measurable`, except `if_present(m, e)` which returns `e` when `m` is not_measurable.
- **sources_required**: before evaluating metric M for period P: if any kind in M's `sources_required` has no
  manifest file of that `doc_type` whose `[period_start, period_end]` overlaps P → not_measurable `source_missing`.
  v5: a `trial_balance` file covers P when the `as_at` of its label rows lies in P (start ≤ as_at ≤ end); one with
  an empty `as_at` (not used) covers nothing. v6: a file whose rows all say `feeds = no` covers nothing; a
  bank-class account ledger counts as a `bank_statement` source (it is a bank record), and every other account
  ledger and every general ledger covers by its `[period_start, period_end]` like other files.
  v9: a `lender_statement` file covers P only when it runs through P's last day: `period_start` ≤ `end` ≤ its
  `controls.statement_date` (a balance owed is read at the period's end, never from a statement that stopped
  earlier). For `lender_statement` in `sources_required`, **every facility** (each distinct `controls.facility_ref`
  among the job's lender-statement files) must have a file that covers P; one that has none → not_measurable
  `source_missing` (never the sum of the facilities that happen to be covered).
  v26: a facility with no lender-statement file covering P is still covered when its **linked ledger** stands in at
  P: the facility has files in `inputs.loan_links.by_facility[facility_ref]`, it **ties** (below), and one of those
  files covers P's last day (`period_start` ≤ `end` ≤ `period_end`, and not a file whose rows all say `feeds = no`).
  **Ties**: let L = the record-table rows (`doc_type = ledger`) of the linked files and S = the record-table rows
  (`doc_type = lender`) of every lender-statement file of that `facility_ref`; D = the distinct `date`s of S that lie
  inside `[period_start, period_end]` of at least one linked file. The ledger ties when D is not empty and, for every
  d in D, the ledger's balance at the end of d equals the statement's balance at the end of d, exactly. The balance
  at the end of d of a row set: its last row with `date` ≤ d in (`date`, `seq`, `record_id`) order gives its
  `balance`; with none, its first row gives `balance − signed_amount` (its opening). A ledger is compared on its
  printed side as it is (§2.1, never negated). No linked file, or no tie → the facility is not covered by a ledger.
  (Applies to referenced metrics too, through their own evaluation.)
  **v30, v31: the reason.** The kinds of M's `sources_required` are checked in their listed order; the first that
  fails gives the reason, `source_missing` unless stated below. A file whose rows all say `feeds = no` (v6) is
  "unused" below.
  v30 `profit_and_loss`: a used P&L file whose `inputs.pl_months` list is not null covers P when the first day of its
  earliest month ≤ `end` and its latest month-end ≥ `start`; a null list covers nothing. When no used P&L file covers
  P → not_measurable `pl_not_by_month` if any used P&L file's list is null, else `source_missing`. When one does, but
  two used P&L files both list a month-end that lies in P (start ≤ month-end ≤ end) → not_measurable
  `more_than_one_pl` (their figures would add up; never summed).
  v31 `balance_sheet`: a balance-sheet file covers P when one of its record-table rows (`doc_type = bs`) is dated in P
  (as a trial balance, v5: an undated or unused one covers nothing). None → `source_missing`; more than one such file
  → not_measurable `more_than_one_balance_sheet` (two balance sheets are never added together, whether their dates
  are the same or not).
  v32 `sales_register`: when a `sales_register` record that built no row only because its currency has no printed
  rate (§2.1 v32; not held, not `feeds = no`) is dated in P (start ≤ date ≤ end) → not_measurable `no_printed_rate`, checked before coverage (the
  period's sales would be short; never filled from another rate).
- §3.1 note (v30): a P&L record's rows share its `record_id`, so a P&L line counts once in `record_count` however many
  of its months fall in the period.
- Rounding half-even of a negative quotient is symmetric (round the magnitude, keep the sign).

### 3.1 `record_count`

The number of distinct `record_id`s in the union of the base sets of every aggregate evaluated for this
metric-period, including through `metric()` references (recursively, with the referenced period). A balance
aggregate contributes the one row whose balance it used (for the "first row" case: that first row).
not_measurable → `null`.

## 4. Invoice ↔ receipt matching (04 §10.2b; settings `inputs.matching`)

Run once, before any metric; it sets `matched`. **Only rows dated inside the job's periods take part** (v3; owner
decision 2026-10-15; 04 §10.2b item 1 "in the job's periods"): `inputs.all_range[0] ≤ date ≤ inputs.all_range[1]`,
for receipts and invoices alike. A row dated outside is never a candidate, never matched, and is listed neither in
`unmatched_receipts` nor in `open_invoices`; its `matched` stays `none`.

- Receipts R: txn rows with `doc_type = bank`, `direction = in`, `amount > 0` (a zero line carries no money and is never
  matched; contract v2), `hold = no`, and either `category = customer_receipts`,
  or `category ∈ {unknown, unsorted_assumed}` while the `party_key` has at least one sales row with `direction = in`.
  Processed in order (`date`, `seq`, `record_id`). (`hold = yes` = an X-17 question not answered "it pays invoices": an open one, or one a person answered "an advance"; step 7 sets it.)
- Invoices I: sales rows with `direction = in`; `open = amount`. Candidate order: (`date`, `invoice_no`, `record_id`).
- **Pass 1, exact** (each receipt r in order): candidates = invoices with the same `party_key`, `open > 0`,
  `r.date − exact_days_after_invoice ≤ inv.date ≤ r.date + exact_days_before_invoice`, in candidate order, keep the
  first `max_candidates`. For k = 1 … `max_invoices_per_receipt`, for each k-combination in
  `itertools.combinations` order: if Σ `open` = `r.amount` → match (`exact`, difference 0), those invoices' `open = 0`.
- **Pass 2, tolerance** (each still-unmatched receipt, in order): candidates as above but
  `r.date − tolerance_days_after_invoice ≤ inv.date ≤ r.date + tolerance_days_before_invoice` (v4: the payment may
  come up to `tolerance_days_before_invoice` = 7 days before the invoice; owner decision 1, 2026-10-15); first k-combination with
  `|r.amount − s| ≤ s × tolerance_share` (s = Σ `open`) → match (`tolerance`, difference = `r.amount − s`), `open = 0`.
- **Pass 3, part payment** (each still-unmatched receipt, in order): candidates with the pass-1 window and
  `open ≥ r.amount`, in candidate order (no truncation); the first one → match (`partial`, difference 0),
  `open = open − r.amount`.
- Everything else stays unmatched. Nothing is netted.
- v8 changes passes 1 and 2 (ambiguity, pinned choices) and adds pass 4: see §4.1, which wins over this list.
- **Capped receipts (v4; owner decision 7, 2026-10-15).** A receipt is *capped* when, in pass 1 or in pass 2, its
  candidate list (before truncation) had **more than** `max_candidates` invoices **and that pass did not match it**.
  (A receipt the pass matched despite the cut is not capped.) `capped_receipts` = the sorted ids of every capped
  receipt, whatever happened to it later (pass 2 or pass 3 may still match it): an exact combination may have been
  among the invoices the limit left out. Step 8 turns each one into a question.

### 4.2 Version 24: supplier bills ↔ payments (the mirror of §4; owner 2026-10-24)

Run once, after §4, with the same settings (`inputs.matching`) and only rows dated inside the job's periods (as §4).
It changes no record-table field and no metric. **Bills** B: rows with `doc_type = purchase`, `direction = in`,
`amount > 0`; `open = amount`; candidate order (`date`, `invoice_no`, `record_id`). **Payments** P: rows with
`doc_type = bank`, `direction = out`, `amount > 0`, `hold = no`, `party_key` ≠ `""`, `category` not in
[`own_transfer_out`, `loan_principal_repaid`, `interest_paid`, `taxes_paid`, `salaries`]; order (`date`, `seq`,
`record_id`). Then passes 1, 2 and 3 of §4 exactly, a bill in the place of an invoice and a payment in the place of a
receipt (same party key, the same windows around the bill's date, the same tolerance, combination and part-payment
rules), with §4.1 item 1 (two or more qualifying sets: the payment is ambiguous and matched by no pass). There are no
pinned choices, no accepted entries (no pass 4) and no capped questions. A bill's **settled amount** from a match is the
change in its `open` (as `days_to_pay` reads §4). Nothing is netted.

### 4.1 Version 8: ambiguity, a person's choice, and pass 4 "accepted"

Amounts are the record table's `amount` (§2.1); `open` is each invoice's open amount as the passes leave it. Receipt
order is (`date`, `seq`, `record_id`); candidate order as in §4.

1. **Every qualifying set.** In pass 1 and in pass 2, for a receipt `r`, build the candidate list exactly as in §4
   (window, `open > 0`, candidate order, then keep the first `max_candidates`). Go through k = 1 …
   `max_invoices_per_receipt` and, for each k, every k-combination in `itertools.combinations` order, and collect
   **every** combination that qualifies (pass 1: Σ `open` = `r.amount`; pass 2: |`r.amount` − s| ≤ s ×
   `tolerance_share`, s = Σ `open`). Call the collected list Q, in that order.
   - Q empty: the pass does not match `r` (the capped rule of §4 applies as in v4).
   - Q has exactly one combination: match it as §4 says (same `pass`, same `difference`, those invoices' `open = 0`).
   - Q has two or more: **`r` is ambiguous**. It is not matched by this pass or by any later pass (2, 3 or 4), no
     invoice's `open` changes, and it is added to `ambiguous_receipts` as
     `{"receipt_id": r, "pass": "exact" | "tolerance", "combinations": [the first three combinations of Q, each a list
     of invoice ids in candidate order]}`. The capped rule applies to it as to any receipt the pass did not match. It
     stays in `unmatched_receipts`.
2. **A person's choice (pinned).** A receipt with an entry in `inputs.pinned_matches` takes no part in the normal
   search of any pass. At its own position in the receipt order **of the pass its entry names** (`exact` → pass 1,
   `tolerance` → pass 2), check: it is a receipt (§4 set R); there are 1 … `max_invoices_per_receipt` invoice ids, no
   id twice; each is a sales row with `direction = in`, the same `party_key` as `r`, `open > 0`, dated inside that
   pass's window (§4; no `max_candidates` cut); and the set qualifies under that pass's rule (s = Σ `open`). Then match
   it: `pass` = the entry's pass, `difference` as §4 says for that pass, the invoices' `open = 0`, `source` =
   `"answer"`. If any check fails, the engine **stops with an error** naming the receipt (a person's choice that no
   longer ties is refused before the engines run; reaching the engine is a bug). A receipt that is pinned is never
   ambiguous. A pin for an id that is not a receipt is an error.
3. **Pass 4, accepted** (after pass 3). Take the entries of `inputs.accepted_matches` in the receipt order of their
   `receipt_id`. For each entry `e` and its receipt `r`, check, in this order, and **stop with an error** naming the
   receipt and the failed check if one fails:
   1. `r` is a receipt (§4 set R), was not matched by passes 1–3 (pinned included), is not ambiguous, and has no
      earlier entry in this list;
   2. there are 1 … `max_invoices_per_receipt` invoice ids, no id twice; each is a sales row with `direction = in`,
      dated inside the job's periods (§4), with `open > 0`; an invoice whose `party_key` differs from `r`'s is allowed
      only when `e.party_link_fact_id` is a non-empty string (the fact itself is checked before the engines run);
   3. every deduction id is a record-table row (any `doc_type`), not `r`, not one of `e`'s invoices, not a receipt or
      invoice of any match (passes 1–4), and not a deduction of an earlier entry; let D = Σ of their `amount` (always
      added: every approved deduction kind reduces what the customer pays);
   4. with O(i) = `open` of invoice i now and I₁ … Iₙ in the entry's order: `all_full` ties when `r.amount` + D =
      O(I₁) + … + O(Iₙ), exactly; `last_partial` ties when, with `rest` = `r.amount` + D − (O(I₁) + … + O(Iₙ₋₁)),
      0 < `rest` < O(Iₙ) (n ≥ 1; for n = 1, `rest` = `r.amount` + D).
   Then apply it: `all_full` sets every listed invoice's `open = 0`; `last_partial` sets I₁ … Iₙ₋₁ to 0 and Iₙ to
   O(Iₙ) − `rest`. Match entry: `{"receipt_id", "pass": "accepted", "invoice_ids": e's order, "difference":
   "0.000000", "deduction_ids": e's order, "source": e.source}`; `r.matched = "invoice"`. Deduction rows keep their
   own category, amount and `matched`; nothing else changes (no new rows, nothing netted).
4. **Every match entry** (passes 1–3 and pinned) also carries `"deduction_ids": []` and `"source"`: `"code"` for
   passes 1–3, `"answer"` for a pinned match, the entry's `source` for pass 4.
5. **Fingerprints of the inputs.** `accepted_list_sha256` = the SHA-256 (hex) of `pg.core.canonical.dumps` of
   `inputs.accepted_matches` as given (the list); `pinned_list_sha256` = the same of `inputs.pinned_matches`. With
   empty lists they are the digest of `[]`.
6. **Readings both engines follow** (written down 2026-10-22 after both were built separately; outputs unchanged):
   a pinned receipt builds no candidate list, so it is never capped, and pass 3 skips it; a receipt pinned twice, a
   pin whose `pass` is not `exact` or `tolerance`, or a pin or accepted entry for an id that is not a receipt, is an
   error, checked before any pass runs (accepted entries in list order); every invoice a pin or an entry names must be
   inside the job's periods (§4 set I); `deduction_ids` missing means `[]`, any other non-list value is an error;
   "a receipt or invoice of any match (passes 1–4)" counts every entry of the accepted list, earlier or later; an
   entry's `source` is copied as given; `last_partial` with one invoice whose open amount equals `rest` is an error
   (send it as `all_full`). Only whether there are one or several qualifying combinations, and the first three, are
   ever used (an engine may stop collecting after the third).
7. With both lists empty, the v8 payload equals the v7 payload except: `contract_version`, the additive fields of
   items 4–5 and §7, and the receipts that are now ambiguous (item 1), which v7 matched with its first combination.

## 5. Tables

For each table and each period in `inputs.table_periods`:
- keys = distinct values of `group_by` among txn rows with date in P and the table's `rows` condition true;
- each column = its formula evaluated for P under group filter (`group_by` = key), rounded to the column type's
  scale; not_measurable → `null`;
- `share_of` (if set): `share` = cell ÷ (Σ of that column's non-null cells), half-even 10 places;
  total ≤ 0 or cell null → `null`;
- sort by the `sort` list (`column` may be `key`); nulls last; ties by key ascending; then `limit`.
- row = `{"key": <key>, "<column id>": <string|null>, …, "share": <string|null> (only when share_of is set)}`.

## 6. Output scale and strings

Type scale: money 6, ratio/pct/per_unit 10, count 0, days 10 (v13), quantity 6 (v25: a quantity that may have
decimals, e.g. kilograms) (`pg.compute.registry.TYPES_SCALE`). The final value is
rounded half-even to the scale and written with exactly that many decimals (`"1234.500000"`, `"0.0480123456"`,
`"215"`); never `"-0.000000"` (write `"0.000000"`). `pg.core.decimal_ctx.fixed(value, scale)` does exactly this.

**DuckDB warning:** `DECIMAL / DECIMAL` returns `DOUBLE` in DuckDB. Division must never go through a float:
use exact integer (HUGEINT) arithmetic with explicit half-even rounding, or exact rational code of the engine's own.
Sums of `DECIMAL(38,6)` stay `DECIMAL(38,6)`.

## 7. The payload (`run()` returns exactly this; canonical JSON is made by the caller)

```json
{
  "contract_version": "8",
  "job_id": "<inputs.job_id>",
  "fact_store": "<inputs.manifest['merkle_root']>",
  "labels": "<inputs.labels_sha256>",
  "periods": ["FY2022", "FY2022Q1", "…", "ALL"],
  "metrics": [
    {"id": "money_in", "period": "FY2022", "value": "705484.610000", "status": "ok", "reason": null, "record_count": 233},
    {"id": "debt_outstanding", "period": "FY2022", "value": null, "status": "not_measurable", "reason": "source_missing", "record_count": null}
  ],
  "tables": {"category_out": {"FY2022": [{"key": "raw_material", "amount": "…", "share": "…"}], "FY2023": [], "ALL": []}},
  "matching": {
    "matches": [{"receipt_id": "F1-R0012", "pass": "exact", "invoice_ids": ["F2-R0001"], "difference": "0.000000",
                 "deduction_ids": [], "source": "code"}],
    "unmatched_receipts": ["F1-R0400"],
    "open_invoices": [{"invoice_id": "F2-R0210", "open_amount": "5310.000000"}],
    "capped_receipts": [],
    "ambiguous_receipts": [{"receipt_id": "F1-R0410", "pass": "tolerance",
                            "combinations": [["F2-R0161"], ["F2-R0171"]]}],
    "accepted_list_sha256": "<sha256 of canonical [] or the list>",
    "pinned_list_sha256": "<sha256 of canonical [] or the list>"
  },
  "ledgers": [{"file_id": "F6", "side": "Cr", "account_class": "loans",
               "periods": {"FY24-25": {"opening": "2500000.000000", "closing": "2312500.000000",
                                       "debits": "200000.000000", "credits": "12500.000000"}}}],
  "bank_files": [{"file_id": "F1", "feeds": "yes", "bank_account": "main",
                  "periods": {"FY24-25": {"money_in": "835050.000000", "money_out": "166200.000000",
                                          "closing": "1918850.000000"}}}]
}
```

- v34 `record_tables`: one entry per file of `inputs.manifest["files"]`, sorted by `file_id`:
  `{"file_id", "doc_type": <the row doc_type of §2.1, e.g. "bank", "fs", "gov">, "rows": <integer, rows built>,
  "signed_total": <Σ signed_amount of those rows, money string at scale 6>}`; a file that builds no rows has `rows` 0
  and `signed_total` "0.000000". Every file of all 16 types appears.
- v34 metrics over the new types: a metric whose `sources_required` holds `financial_statements` is `not_measurable`
  with reason `annual_figure_only` in every period that is not a fiscal year (quarters, months, `ALL`); a metric whose
  formula has a condition on `age_band` is `not_measurable` with reason `bucket_unmapped` in a period where any
  `ageing` row it would read has `age_band` `""`.
- `metrics`: every registry metric × every period in `inputs.periods`, sorted by (`id`, `period`) as plain strings.
- `tables`: every registry table, each with every period in `inputs.table_periods`.
- `matches` sorted by `receipt_id`; `invoice_ids` in candidate order (pass 4: the entry's order); `unmatched_receipts`,
  `open_invoices` and `capped_receipts` sorted by id (`capped_receipts` is always present, `[]` when empty).
- v8: `ambiguous_receipts` is always present (`[]` when empty), sorted by `receipt_id`; `accepted_list_sha256` and
  `pinned_list_sha256` are always present (§4.1 item 5). `open_invoices` reflects every pass, pass 4 included.
- Money strings in `matching` use scale 6.
- `ledgers` (v6; decision 17 stage 1, owner decisions 2026-10-17 on X-05 and X-12): one entry per `account_ledger`
  file that has at least one row in the record table (§2.1), sorted by `file_id`; `[]` when none. `side` = the
  printed `balance_side_positive`; `account_class` = its rows' label class. Let the rows be that file's record-table
  rows (composites skipped, parts included), with their Parquet `debit` and `credit` (null = 0), `s` = +1 for `Dr`
  and −1 for `Cr`, and `O` = the printed `opening_balance`. `periods` holds every fiscal year of
  `inputs.table_periods` (not `ALL`) whose dates overlap [first row date, last row date], in that order. For a year
  (start, end): `opening` = O + s × Σ(debit − credit) of rows dated before `start`; `closing` = O + s × Σ(debit −
  credit) of rows dated on or before `end`; `debits` = Σ debit and `credits` = Σ credit of rows dated in the year. All
  four are money strings at scale 6, on the printed side (not the money balance of §2.1's bank rows).
- `account_balances` (proposed addition, 2026-12-02, change request 2026-11-22 H-4; the owner gives it a contract
  number): an object keyed by every quarter id of `inputs.periods` (ids containing `Q`), each `{"bank": [...],
  "loan": [...]}`. **bank**: the rows of the record table with `doc_type = bank`, split by `bank_account` as §3 splits
  them (`""` counts as `main`), each account ordered by (date, seq, record_id); an account is listed for a quarter
  (start, end) when it has a row dated on or before `end`, sorted by account. `{"account", "files" (its file ids,
  sorted), "opening", "closing"}`: opening = the account's first row dated in [start, end] gives balance − signed
  amount; else its last row dated before start gives balance; else its first row gives balance − signed amount.
  closing = the balance of its last row dated on or before `end`. **loan**: per facility of §7 `debt_sources` for
  the quarter, sorted: `{"facility", "source", "opening", "closing"}`, from the rows `balance_owed` reads for that
  source (statement rows of the facility, or its tied ledger's rows); closing = the end-of-day balance (§3
  `balance_owed`) on `end`, opening = the end-of-day balance on the day before `start`; source `none` or no rows
  gives nulls. Every balance a money string at scale 6; a picked row with no printed balance gives null. Copied into
  the model as the table `account_balances` (registry `engine_tables`).
- `bank_files` (v7; owner decision D, 2026-10-20: the bank book and the bank statement of one account are compared
  exactly per fiscal year): one entry per **bank file**, whether it feeds or not, sorted by `file_id`; `[]` when
  none. A bank file is a `bank_statement` file, or an `account_ledger` file whose label rows have `account_class =
  bank`. Rows are read from the file's frozen records (not the record table, so a file that does not feed is
  included), composites skipped. Each row's money amount: a statement row's `amount`; a book row's `debit − credit`
  (null = 0). Each row's balance: a statement row's printed `balance` (null stays null); a book row's money balance as
  in §2.1 (the printed opening, negated when the printed side is `Cr`, plus each row's amount in `seq` order). `feeds`
  = `no` when every label row of the file says `feeds = no`, else `yes`; `bank_account` = its label rows' value
  (`main` when absent). `periods` holds every fiscal year of `inputs.table_periods` (not `ALL`) whose dates overlap
  [first row date, last row date], in that order. For a year: `money_in` = Σ amounts > 0 dated in the year;
  `money_out` = Σ |amounts < 0| dated in the year (own-account transfers included: this compares files, not
  categories); `closing` = the balance of the last row dated on or before the year's end, ordered by (`date`, `seq`,
  `record_id`) (null when that row's balance is null). Money strings at scale 6.
- v15: `possible_duplicate_payments` is always present (`[]` when none): the table of 11 §3.6 spec D-1, one row per
  possible repeat (§3 `repeat_sum`) among the rows with `doc_type = bank`, `direction = out` and `category` not in
  [`own_transfer_out`, `taxes_paid`, `salaries`, `loan_principal_repaid`; v38: `sales_tax_paid`, `income_tax_paid`,
  `payroll_tax`], window 7 days, of any date:
  `{"later_id", "later_date", "earlier_id", "earlier_date", "amount", "party_key"}`, where earlier is the nearest
  earlier qualifying row (the last one before the repeat in the (`date`, `seq`, `record_id`) order), dates ISO,
  `amount` the repeat's `amount` at scale 6; sorted by the repeat's (`date`, `seq`, `record_id`). v27: a repeat left
  out by `inputs.instalments` (§3) has no row.
- v17: `units_by_type` and `price_per_unit_by_customer` are always present, each with every period in
  `inputs.table_periods`. The **invoices** of a period are the record-table rows (§2.1) with `doc_type = sales`,
  `direction = in` (credit notes are left out) and `date` in the period; their lines are read from the Parquet
  `lines` of the same record. A line **counts** when its `qty` is not null and `inputs.units.unit_names[unit]` is a
  unit id (not null, unit not null).
  - `units_by_type[P]` = `{"rows": [{"unit", "units", "invoices"}], "lines_without_unit": n, "texts_not_read": n}`.
    For each invoice: when at least one of its lines counts, each counting line adds its `qty` to its unit; otherwise,
    when its `units_from_text` is not null or empty, `inputs.units.units_text[text]` (when not null) adds its `qty` to
    its unit, and a text that maps to null adds 1 to `texts_not_read`. Every line with a `qty` not null and no unit id
    adds 1 to `lines_without_unit`. `units` = Σ qty at scale 6; `invoices` = the number of invoices that added to the
    unit (an integer). Rows sorted by `unit`; a unit with no invoice has no row.
  - `price_per_unit_by_customer[P]` = `{"rows": [{"party_key", "unit", "quantity", "value", "price"}],
    "lines_left_out": n}`. Only counting lines whose `value` is not null; `units_from_text` is never used. Per
    (`party_key` of the invoice, unit): `quantity` = Σ qty, `value` = Σ value, both at scale 6; `price` = value ÷
    quantity rounded half-even to 10 decimal places, null when quantity ≤ 0. Every other line of the period's
    invoices (no qty, no unit id, or no value) adds 1 to `lines_left_out`. Rows sorted by (`party_key`, `unit`).
    v33: a counting line of an invoice whose row has `currency` ≠ the job's currency adds `value` × that file's
    printed rate for that currency (§2.1 v32; exact, more than 6 decimal places is an error) instead of `value`;
    each row has `currencies`: the sorted distinct `currency` of the invoices whose lines it sums.
- v18: `quantity_coverage` is always present, with every period in `inputs.periods`: `{"<period>": {"invoices": N,
  "with_quantity": n}}` (integers), where N = the record-table rows with `doc_type = sales`, `direction = in` and `date`
  in the period (credit notes left out, as for `units_sold`), and n = those whose Parquet `lines` hold at least one
  line with a `qty` that is not null. `units_from_text` does not count (it never feeds `units`).
- v19: `biggest_payments_rows` is always present, with every period in `inputs.table_periods`: per period, at most 20
  record-table rows with `doc_type = bank`, `direction = out`, `category` ≠ `own_transfer_out` and `date` in the period
  (04 §10.2 "top 20 by amount"; own-account transfers are not payments, owner 2026-10-24), ordered by `amount`
  descending, then (`date`, `seq`, `record_id`); each `{"record_id", "date", "party_key", "category", "payee_kind",
  "amount", "voucher"}`: `date` ISO, `amount` at scale 6, `voucher` the frozen bank-statement record's `check_number`
  when it is not null or `""`, else `""` (owner 2026-10-24; bank-book rows have none).
- v21: `facility_limits` is always present, with every period in `inputs.table_periods`: per period, one row per facility
  fact whose `as_at` is in the period, sorted by (`party_key`, `facility_id`, `fact_id`): `{"fact_id", "party_key",
  "facility_id", "limit", "drawn", "unused", "status"}`; `status` = `used` (drawn read as `unused_limits()` says;
  `unused` = `limit` − `drawn`), `no_statement` (no covering file: `drawn` and `unused` null) or `other_currency` (the
  fact's currency is not the job's: `drawn` and `unused` null). Money at scale 6.
- v22: `loan_monthly` is always present, with every period in `inputs.table_periods`: per period, the three calendar
  months after the month of its last day, in order: `[{"month": "M<yyyy>-<mm>", "amount"}]`, `amount` = Σ (`principal`
  + `interest`, an empty interest counting 0) of the schedule rows in the job's currency due in that month (scale 6;
  none → "0.000000"); plus `"other_currency_rows"`: how many schedule rows due in those months are in another currency
  (an integer). Shape: `{"months": [...], "other_currency_rows": n}`.
- v22: `credit_tranches_overdue` is always present, with every period in `inputs.table_periods`: `{"count", "amount",
  "tranches": [{"fact_id", "facility", "due_date", "principal"}]}`. The tranches: every schedule row in the job's
  currency. For each facility key, its tranches in (`due_date`, `fact_id`, row order) order each take the first unused
  record-table row with `doc_type = bank`, `direction = out`, `category = loan_principal_repaid`, `facility_id` = the
  key, `amount` = the tranche's `principal` exactly and `date` ≤ its `due_date`, in (`date`, `seq`, `record_id`) order;
  a tranche that takes one is settled. Overdue = `due_date` ≤ the period's last day and not settled; listed in
  (`due_date`, `facility`, `fact_id`) order; `count` an integer, `amount` = Σ `principal` (scale 6).
- v23: `receivables_aged` is always present, with every period in `inputs.table_periods`: per period, the money customers
  still owe on its last day `end`, by segment and age band: for each sales invoice (record-table rows with `doc_type =
  sales`, `direction = in`) dated ≤ `end`, its open amount on `end` = its `amount` − Σ the amounts matches (§4, §4.1, as
  `days_to_pay` weighs them) settled on it with receipts dated ≤ `end`; an invoice with an open amount > 0 adds it to
  its `segment` and the band of `end` − its `date` in whole days (a band holds the days up to its number; the last,
  over the last number). Rows `{"segment", "band", "amount"}` with amount > 0 only, sorted by (`segment`, band order);
  money at scale 6.
- v24: `supplier_matching` is always present: `{"matches": [{"payment_id", "pass", "bill_ids", "difference"}],
  "ambiguous_payments": [payment ids]}`, matches sorted by `payment_id`, `bill_ids` in candidate order, money at scale 6.
- v24: `payables_due` is always present, with every period in `inputs.table_periods`: on the period's last day `end`,
  every bill dated ≤ `end` with an open amount > 0 = its `amount` − what §4.2 matches with payments dated ≤ `end`
  settled on it. Its due date = `date` + `inputs.payment_terms[party_key]` days when present; else `date` + the
  supplier's **median days to pay**: over that supplier's bills fully settled by §4.2 (final `open` = 0), each one's
  days = the date of the latest payment that settled it − its `date`; the median of those whole numbers is the lower
  middle one for an even count (a whole number of days); a supplier with no such bill has **no due date**. Bands by
  due date `d`: `overdue` (d < `end`), `due-0-30` (`end` ≤ d ≤ `end` + 30), `due-31-60`, `due-61-90`, `later`
  (d > `end` + 90), `no-due-date`. Rows `{"band", "amount", "bills", "by_median"}` (amount > 0 only; `bills` and
  `by_median` integers: how many bills, and how many of them got their due date from the median), in that band order;
  money at scale 6.

- v26: `debt_sources` is always present, with every period in `inputs.table_periods`: per period, one row per facility
  (each distinct `controls.facility_ref` among the lender-statement files), sorted by `facility_ref`:
  `{"facility_ref", "source", "file_ids"}`, `source` = `statement` (a lender-statement file covers P; `file_ids` = the
  covering statement files), `ledger` (its linked ledger stands in, §3 v26; `file_ids` = the linked files covering
  P's last day) or `none` (`file_ids` = []); `file_ids` sorted. No lender-statement file → every period `[]`.
- v32: `currency_conversions` is always present: one item per (`file_id`, `currency`) of the `sales_register`
  records whose currency is not the job's, sorted by both: `{"file_id", "currency", "rate", "records",
  "original_total", "converted_total"}`; `rate` the printed rate string, or null when the file prints none (those
  records built no row); `records` an integer (all such records of the file, held ones included); `original_total` =
  Σ abs(Parquet `amount`) of those records not held; `converted_total` = Σ of their rows' `amount` (so not held and
  not `feeds = no`), or null when `rate` is null (money at scale 6). `[]` when every record is in the job's currency.
- v28: `derived_balance_files` is always present: the sorted `file_id`s of the `bank_statement` files whose rows got
  the v28 balance (§2.1); `[]` when none.
- v26: `loan_ledger_ties` is always present: one row per facility in `inputs.loan_links.by_facility` that is a
  lender-statement `facility_ref`, sorted by it: `{"facility_ref", "file_ids", "tied", "dates_checked",
  "first_difference"}`; `dates_checked` an integer (the size of D, §3 v26); `first_difference` = null, or `{"date",
  "statement", "ledger"}` at the earliest d in D where the two balances differ (money at scale 6); `tied` = D not
  empty and no difference. A linked facility_ref no lender statement prints is left out.

## 8. How to test an engine

- `python development-and-testing/testdata/sample78/engine_fixture.py` builds `data/engine_fixture/` (frozen sample + the answer key's labels).
- `development-and-testing/testdata/sample78/key.json` holds true values (dollars, 2 decimals) for FY2022, FY2023 and ALL, computed by the
  generator in integer cents, independently of both engines. Compare `value` after trimming to 2 decimals.
  `customer_collections` in the key = receipts the generator planted as invoice payments.
- Never compare one engine against the other in its own tests; that is step 8's job.

## 9. Points this contract fixes that the pack leaves open (to confirm with the lead / owner)

1. Grammar extensions marked EXT: `sum_of`, `top_sum`, `opening_balance`, `closing_balance` (04 §10.2a has no way to
   express balances, unit sums or concentration).
2. `sum` adds the unsigned `amount`; the sign lives in `direction`.
3. `hold` on receipts with an X-17 question that is open or answered "an advance" (keeps a customer advance out of collections, 04 X17-T01).
   v3: `hold` on a sales row = an invoice excluded from sales by a person-confirmed `exclusion` fact (owner decision X3 (b), 2026-10-15).
4. `max_candidates` = 12 bounds the combination search (not in the pack). v4: kept by the owner (decision 7), with
   every receipt it cut off listed in `capped_receipts`.
5. `ALL` = first fiscal-year start to last fiscal-year end of the frozen files.
6. Every division is rounded to 10 places at the point of division.
7. A bank line of exactly 0 is `in`; a zero receipt is never matched (v2; default, owner can change).
8. Settled 2026-10-15 (owner): matching only within the job's periods (§4, v3). `top_customer_share` and credit
   notes: net in both parts (decision 8), built in v4 with `top_net_sum`. Lender-statement row rule: written after
   decision 17's first stage (owner decision C2 (b), 2026-10-16); until then `debt_outstanding` is not measurable.
9. Owner decision 17, stage 1 (approved 2026-10-15): `trial_balance`, `general_ledger` and `account_ledger` (two
   separate ledger types) get record rules in §2.1, in both engines. **Not written yet**: they need the owner's
   answers on (1) how an undated trial-balance line enters (no date may be invented), (2) how ledger accounts are
   classified, (3) which figures and checks use them (`build/PROGRESS.md` §6). Until then both engines keep refusing
   these doc types, and step 8 escalates `report_bug` with the engine's reason.
10. v5 (owner decisions A1-A3, 2026-10-16): a trial-balance row is signed `credit − debit`, so a credit balance is
    `in`; revenue in the books = Σ revenue `in` − Σ revenue `out`, a bank balance = Σ bank `out` − Σ bank `in`
    (registry metrics `tb_revenue`, `tb_bank_balance`). The row is dated by the confirmed "as at" date, so a trial
    balance counts in every period that contains that date (its fiscal year and its quarter).
11. v6 (decision 17 stage 1, 2026-10-17): a bank book's money balance starts from its printed opening on the
    printed side (a `Cr` opening is an overdraft, so it is negated) and moves by `debit − credit`; any other ledger
    keeps its printed side. Which bank file feeds an account is the person's choice (owner decision 2026-10-17),
    carried by `feeds`; the engines never decide it.
12. v7 (owner decisions C and D, 2026-10-20): two bank accounts are kept apart only where a person said so
    (`bank_account`); every other bank row is `main`, so two statements of one account split across files still
    chain as one balance. A bank file's figures in `bank_files` include own-account transfers, because they compare
    two versions of the same account, not categories.
13. v9 (lender statement, 2026-10-23): "the balance owed at period end" is read only from a statement that runs
    through the period's last day (its `statement_date`), and only when every facility has one; a facility without
    one makes the figure not measurable rather than adding an old balance. A facility is its printed `facility_ref`
    (two files of one facility, for example two years, chain as one balance). Which loan ledger stands in for which
    facility (the approved "a loan ledger that ties to one") is not defined yet, so no ledger stands in (v26: defined;
    see §3 and item 30).
14. v10 (decision 17 stage 2, 2026-10-23): a purchase bill is `in` and a debit or credit note `out`, mirroring a
    sales invoice, so `sum(... direction = in)` of purchases is what was billed. No metric reads purchase rows yet:
    their metrics (for example `supplier_share`, `material_rate_per_unit`, `payables_due`) are only proposed in 04
    and wait for the owner's approved definitions.
15. v11 (item 7.1, 2026-10-23): `cover_ratio` checks the base before the numerator, so a period with no interest
    paid is `base_not_positive` whatever the margin; zero margin over positive interest is a cover of 0, not
    "not measurable" (only a negative result before interest is).
16. v12 (item 7.2, 2026-10-23): `sum_full_years` is defined only for all years combined (04 §19 shows
    `three_year_result` only in the combined view); a fiscal year left out because its files do not cover it in full
    is named in the figure's coverage note by the model builder, not by the engines.
17. v13 (item 7.3, 2026-10-23; owner's answers): `days_to_pay` weights each invoice by the amount the payment settled
    on it, counts a payment dated before its invoice with negative days as they are, and counts every match whatever
    its pass or source. The weights are the change in `open` the matching rule of §4/§4.1 already makes; nothing new
    is added to the payload's `matching` section.
18. v14 (item 7.4, 2026-10-23; owner's answers): the owner's formula is one active, person-recorded `formula` fact;
    two such facts make the figure not measurable until a person settles it (nothing is picked); the fact's
    `scope.periods` limits the periods (empty = every period). The formula may hold only metric ids joined by + and
    − (04 §8: the form offers exactly those). What counts as a conflict with the data (R-103) is not defined yet.
19. v15 (item 7.5, 2026-10-23; owner's answers): D-1 is one rule, read by the metrics under both 04's and 11's ids;
    only the 7-day window decides a repeat (no reference rule); a repeat is found against every earlier row, even in
    an earlier period, and counts in the period of its own date; a row with no party key never pairs (it cannot be
    "the same payee"); the instalment exclusion of D-1 is left out until the owner defines its fact.
20. v16 (audit fix 2, 2026-10-24; owner's answers): `party_days_to_pay[*]` is `days_to_pay` per party (a table grouped
    by `party_key`); `daily_sales_party[*]` divides by the days in the period itself, so a fiscal year counts every day
    of the year even when the files do not cover it in full (the model then carries decision 7.2's coverage note).
21. v17 (part 4.4, 2026-10-24; owner's answers): units are never converted and never merged except by the shared unit
    id; `units_from_text` stands in only for an invoice with no counting line, so nothing is counted twice; credit
    notes are left out, as for `units_sold`; a quantity with no unit is counted as left out, never assumed.
    Readings of v17 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 aligned): a printed unit or text missing from `inputs.units` counts
    as one that maps to null; a `units_from_text` of `""` is absent, while any other text is looked up (whitespace
    only maps to null, so it is not read); a text quantity of zero still adds its invoice to the unit; line `qty` is
    summed signed, as printed; a text quantity with more than 6 decimal places is refused, never rounded;
    `lines_left_out` = every line of the period's invoices minus the lines used for prices.
22. v18 (part 4.4b, 2026-10-24; owner's answers): a line with no quantity printed adds nothing to `units` (sales and
    purchase rows alike; before v18 engine 1 failed on it) and is never treated as zero quantity in a ratio's base
    without the note: the model writes 04's note "n of N invoices carry a quantity" on `units_sold` from
    `quantity_coverage`, and tags `revenue_per_unit` A when n < N (04 §10.2 "A if units are partial").
23. v19 (part 4.6c, 2026-10-24; owner's answers): `payee_kind` only carries step 7's person vote to the engines; it
    never changes a figure that does not name it; `biggest_payments_rows` leaves own-account transfers out.
    Readings of v19 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 aligned): on a bank row a `payee_kind` other than `person`,
    `not_person` or `unconfirmed` (an empty string included) is refused, while a missing value (no column, or null)
    reads as `unconfirmed`; every non-bank row is `n/a` whatever its label says; a `check_number` of `""` gives `""`.
24. v20 (2026-10-24; owner's answer): `facility_type` marks only the packing-credit lender's bank rows (statement and
    bank-book rows alike); every other row keeps `none`. `pc_interest` reads bank rows only, so it stays a part of
    `interest_cost` and a ledger's own interest rows are never added to it.
25. v21 (part A2, 2026-10-24; owner's answers): a lender with no facility fact is one facility, its party key; a line
    is split off to a facility only by shared code's narration match, and a line matching two stays on the main
    facility (listed); `cash_available` = closing cash + the unused limits of the facility facts dated in the period,
    the drawn amount read only from a lender statement covering the fact's date (04: "only for facilities with a
    lender document").
    Readings of v21 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 the same): the base set of `unused_limits()` is the one lender row
    whose balance was used, per fact that counts; a covering file with no row in the record table (all `feeds = no`,
    or empty) is no statement; several covering files of one facility are merged and ordered together; a fact in
    another currency is `other_currency` before any file is looked for.
26. v22 (part A3, 2026-10-24; owner's answers): every period is anchored at its own last day; loan payments are never part
    of `fixed_monthly` (nothing is added from a schedule); a tranche is settled only by a principal repayment of the same
    amount on or before its due date, one repayment per tranche, so a tranche paid late still counts as overdue; a
    schedule row in another currency is left out (counted in `loan_monthly`).
    Readings of v22 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 the same): the 5% test counts months that meet both conditions (T > 0
    and within 5%); the six calendar months are counted whole; `source_missing` is checked before `period_too_short`, as
    for every metric; a party with a schedule in any currency is left out of `fixed_monthly`; repayments are matched to
    tranches once for the whole job, and each period lists those still unsettled on its last day; overdue tranches tie
    last on their row order; `facility` is the facility key.
27. v23 (part A4, 2026-10-24; owner's answers): a receipt takes its party's segment, as an invoice does, so
    `days_to_pay` per segment (a registry table grouped by `segment`) weighs each segment's own receipts; a party with
    no segment fact is `no_segment`; X-19 is a planted test, not a job check.
    Readings of v23 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 aligned): age bands that are not a non-empty, strictly rising list of
    whole days ≥ 0 are refused; a sales invoice dated outside the matching window still counts in `receivables_aged`,
    with nothing settled on it; a receipt counts when its own date is on or before the period's end.
28. v24 (part A5, 2026-10-24; owner's answers): bills are settled only by payments to the same supplier (own transfers,
    loan principal, interest, taxes and salaries never settle a bill), by §4's rules; a printed due date is not used
    yet; the median fallback uses only the supplier's own fully settled bills (D), else the bill has no due date.
    Readings of v24 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 the same): `payables_due` counts every bill dated on or before the
    period's end, a bill dated outside the matching window with nothing settled on it; a supplier with a terms fact
    always uses its terms, never the median.
29. v25 (part A6, 2026-10-26; owner's answer): the material's purchase lines are found only through the person-recorded
    fact (suppliers, unit, optional line text); the yield divides by units shipped only when every sales line in the
    period prints one and the same unit; nothing is converted between units (R-040).
    Readings of v25 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 the same): a sales line with no unit, or one that does not map, makes
    `shipped_units()` `sales_units_mixed`; "case ignored" compares both texts lower-cased.
30. v26 (part B2, 2026-10-27; owner's answers of 2026-10-26/27): a loan ledger stands in only when a person linked it
    to the facility (a field on the facility fact) and it is a loan-class ledger; it fills only period ends no lender
    statement of that facility covers; it must equal the statement's balance at the end of every date the statement
    prints inside the ledger's own dates, exactly (one difference and it is not used for that facility at all); a
    figure that rests on it is tagged D by the model (not by the engines).
    Readings of v26 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 aligned on (1)): (1) a linked facility with no ledger rows in the
    record table has no ledger balance: a null side counts as a difference, so it does not tie, and
    `first_difference` shows null for the ledger at the earliest d; (2) D uses each linked file's `[period_start,
    period_end]` whatever its `feeds`, a file with no start or end adds no dates (`feeds` applies only to "covers P's
    last day"); (3) S is every lender row of that `facility_ref` across all its files and dates; (4) the
    `lender_statement` source check needs at least one facility and every facility covered by a statement or its
    ledger (a period covered only by ledgers is measurable); (5) a used row with a null balance gives no figure, as for
    the other balance functions; (6) `debt_sources` lists ledger `file_ids` only when the facility ties and a linked
    file covers the last day, else `none` with `[]`; (7) a `by_facility` key no lender statement prints never appears
    in `loan_ledger_ties`; (8) rows of several statement files, and of several linked files, are ordered together by
    (`date`, `seq`, `record_id`).
31. v27 (part B3, 2026-10-27; owner's answers): agreed instalments are a `classification` fact with value
    `instalments` on a party (PR-03's form; no new kind); the later payment of a pair decides whether it is left out;
    pairs are found first, then left out, so an instalment payment still counts as the earlier row of a pair.
    Readings of v27 (confirmed by the owner 2026-10-27; engine 2's session; engine 1 the same): (1) only the later row's date and party decide; (2) a
    left-out repeat leaves the repeat set itself (not in the §3.1 base set or the totals) and never changes which row
    is the earlier one of the next repeat; (3) `inputs.instalments.problems` is not read by the engines and adds
    nothing to the payload; (4) a badly shaped `by_party` is refused (an error), never ignored.
32. v28 (2026-10-28; owner's answer): a bank statement that prints no running balance on any of its lines gets its
    balance worked out from its printed opening balance plus its lines, as an account ledger does (v6); a figure that
    rests on such a balance (`opening_balance` / `closing_balance` over bank rows) is tagged D by the model (not by
    the engines), which reads `derived_balance_files`.
33. v29 (part a, 2026-10-28; owner's answers): card spend is counted when it is spent (the card line), and the bank's
    payment of the card bill and the card's payment line are own-account transfers (step 7's labels), so it is never
    counted twice; bank statements are one account only when they chain exactly, else a person says (step 7).
    v29 also corrects v28's order: the worked-out balance runs in (`date`, `seq`, `record_id`) order, not `seq` order.
34. v30, v31 (parts b and c, 2026-10-29; the owner's answers of 2026-10-28, proposal approved as written). Readings
    this contract fixes for the owner to confirm: (1) a period label names a month only in the "<month name or
    three-letter abbreviation> <four-digit year>" form (space or "-" between); "Jan-23", "01/2023", "2023-01" and
    "Sept 2023" are not read as months, so such a P&L is "not by month"; (2) one non-month label (or a repeated
    month) makes the whole P&L not by month (never split); (3) a blank month cell builds no row; (4) a P&L covers a
    period by overlap of its months, like every other dated file (§3), so a part-year P&L gives a part-year figure
    (X-11 compares only whole years); (5) two P&Ls holding the same month of a period, or two balance sheets in one
    period, make the figure not measurable instead of adding up (as X-11 and TB-BANK treat two trial balances);
    (6) P&L rows carry `account_class` = `n/a`, balance-sheet rows the label's (as trial-balance rows; no metric reads
    it yet; BS-BANK will need a person's class on the bank lines); (7) `feeds = no` leaves a P&L or balance-sheet line
    out (the v6 rule).
35. v32 (2026-11-03; PROGRESS D115, "printed rates only"; to confirm with the owner): (1) a sales invoice in another
    currency is converted only at the rate the same file prints, exactly; no outside rate is ever used, and without
    one the record builds no row and the period's sales metrics are not measurable `no_printed_rate`; (2) a product
    with more than 6 decimal places is an error, never rounded; (3) settled by v33: `price_per_unit_by_customer` converts
    line values at the invoice's printed rate and lists each row's printed currencies; (4) bank receipts are matched (§4) against the converted invoice amounts.
