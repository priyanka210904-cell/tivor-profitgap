"""APPLIED 2026-12-01 (owner approved the file it wrote): do not re-run, it would overwrite the approval.
Generates build/registry-drafts/metrics-proposed-2026-12-01.yaml from the compact list below (run from the repo root).
Not part of the product; kept outside the repo."""
import glob
import re
import sys

import yaml

# build: how soon it can be computed
#   formula_now        uses record fields and metrics step 8 already has; ready once the owner approves it
#   alias              the same meaning as an existing metric: registered as an alias, no new code
#   after_section_rule uses the P&L sections; builds once step 8 reads P&L sections (the cogs blocked_on rule)
#   needs_data         needs a record field, account class, category or document type the readers do not give yet
#   needs_fact         needs a client fact (fact file) the person adds
#   forecast_step      a forecast output of sub-step 10c (chapter 15), not a step-8 metric
#   stays_blocked      the owner already decided it stays blocked
E = []


def m(id, name, type, definition, build, formula=None, sources=(), needs=None, choice=None, polarity="neutral",
      alias_of=None, base=None, helper=False):
    E.append(dict(id=id, base=base, helper=helper, display_name=name, type=type, definition=definition, build=build, formula=formula,
                  alias_of=alias_of, sources_required=list(sources), needs=needs, owner_choice=choice,
                  polarity=polarity))


BANK = "doc_type in [bank, card]"

# ======================================================================= ready now (formula_now and alias)
m("days_sales_outstanding", "Days to collect", "days",
  "Money customers owe at period end (receivable ageing list dated that day) divided by sales invoiced, times the days in the period.",
  "formula_now", "ratio(metric(receivables_open) * days_in_period(), metric(revenue_invoiced))",
  ["ageing", "sales_register"], base="revenue_invoiced", choice="Money owed includes tax and sales do not, so the days read high. Keep it (and say so on the tile), or divide by sales including tax when the register prints tax?",
  polarity="down_good")
m("dso_days", "Days to collect", "days", "The same measure as days_sales_outstanding (wholesale's design id).", "alias",
  alias_of="days_sales_outstanding")
m("days_in_ar", "Days in A/R", "days", "The same measure as days_sales_outstanding (healthcare's wording).", "alias",
  alias_of="days_sales_outstanding")
m("days_payable", "Days to pay suppliers", "days",
  "Money owed to suppliers at period end (payable ageing list dated that day) divided by purchases billed, times the days in the period.",
  "formula_now", "ratio(metric(payables_open) * days_in_period(), metric(purchases_billed))",
  ["ageing", "purchase_register"], base="purchases_billed", polarity="neutral",
  choice="The pack says 'direct costs'. Purchases billed exists today; cost of goods sold waits for the P&L-section rule. Use purchases (proposed) or wait for cost of goods?")
m("days_to_pay", "Days customers take to pay", "days",
  "The same measure as days_receivable: days from invoice to the matched receipt, weighted by the amount settled.", "alias",
  alias_of="days_receivable", choice="Generic names it 'days_to_pay'. Proposed: it means customers paying us (days_receivable). If it was meant as us paying suppliers, use days_payable instead.")
m("days_to_pay_by_payer", "Days to get paid, by payer", "days",
  "Days from invoice to matched receipt for each payer: the existing table party_days_to_pay.", "alias",
  alias_of="party_days_to_pay")
m("days_shipment_to_cash", "Days to money (exports)", "days",
  "Days from export invoice date to the matched bank receipt, weighted by the amount settled; export customers only.",
  "formula_now", "days_to_pay(records where doc_type = bank and matched = invoice and segment = export)",
  ["bank_statement", "sales_register"], polarity="down_good",
  choice="The pack says 'shipping date'. The sales register gives the invoice date, which is usually the shipping date for exports. Accept invoice date?")
m("related_party_in_share", "Money from related parties, share of money in", "ratio",
  "Money received from related parties divided by all money in.", "formula_now",
  "ratio(metric(related_party_in), metric(money_in))", ["bank_statement"], base="money_in", polarity="up_bad")
m("related_party_out_share", "Money to related parties, share of money out", "ratio",
  "Money paid to related parties divided by all money out.", "formula_now",
  "ratio(metric(related_party_out), metric(money_out))", ["bank_statement"], base="money_out", polarity="up_bad")
m("top_supplier_share", "Largest supplier's share", "ratio", "The same measure as supplier_share.", "alias",
  alias_of="supplier_share")
m("top3_supplier_share", "Three largest suppliers' share", "ratio",
  "Purchases billed by the three largest suppliers, after their notes, divided by all purchases billed.", "formula_now",
  "ratio(top_net_sum(3, party_key)(records where doc_type = purchase), metric(purchases_billed))",
  ["purchase_register"], polarity="up_bad", base="purchases_billed")
m("credit_note_amount", "Credit notes issued", "money", "Credit notes in the sales register for the period.",
  "formula_now", "sum(records where doc_type = sales and direction = out)", ["sales_register"], polarity="up_bad")
m("credit_note_rate", "Credit notes as a share of sales", "ratio",
  "Credit notes divided by sales invoiced after credit notes.", "formula_now",
  "ratio(metric(credit_note_amount), metric(revenue_invoiced))",
  ["sales_register"], polarity="up_bad", base="revenue_invoiced",
  choice="Divide by sales after credit notes (proposed; one base for every sales ratio) or by invoices before credit notes?")
m("net_sales", "Net sales", "money",
  "Sales invoiced after credit notes (returns, discounts and comps given as credit notes), before sales tax.", "alias",
  alias_of="revenue_invoiced",
  choice="Restaurants and retail define net sales after discounts and comps. revenue_invoiced already nets credit notes; discounts printed on the invoice line are already inside the line value. Accept it as the same measure?")
m("labor_cost_pct", "Labor cost", "pct", "Payroll cost divided by sales invoiced.", "formula_now",
  "ratio(metric(payroll_cost), metric(revenue_invoiced))", ["bank_statement", "sales_register"],
  polarity="up_bad", base="revenue_invoiced", choice="Payroll cost is gross pay (register) or salaries and wages paid (bank). Payroll taxes and benefits are only inside when the register shows them. Accept?")
m("food_cost_pct", "Food and drink cost", "pct",
  "Raw material (food and drink) paid from the bank divided by sales invoiced. Stock on hand is not adjusted.",
  "alias", alias_of="rm_pct_of_sales",
  choice="The pack adjusts for stock on hand; no stock count is read yet. Accept the unadjusted measure (labelled 'paid', not 'used')?")
m("prime_cost_pct", "Prime cost", "pct", "Food and drink paid plus payroll cost, divided by sales invoiced.",
  "formula_now", "ratio(metric(raw_material_spend) + metric(payroll_cost), metric(revenue_invoiced))",
  ["bank_statement", "sales_register"], polarity="up_bad", base="revenue_invoiced")
m("contribution_per_unit", "Margin per unit", "per_unit",
  "Contribution (sales minus variable costs paid) divided by units sold.", "formula_now",
  "ratio(metric(contribution), metric(units_sold))", ["bank_statement", "sales_register"], polarity="up_good",
  base="units_sold",
  choice="Agro's KPI is 'margin a tonne'. units_sold counts whatever unit the invoices print; a mix of units makes it not measurable. Accept?")
m("buying_price_per_unit", "Buying price per unit", "per_unit", "The same measure as material_rate_per_unit.", "alias",
  alias_of="material_rate_per_unit")
m("selling_price_per_unit", "Selling price per unit", "per_unit", "The same measure as revenue_per_unit.", "alias",
  alias_of="revenue_per_unit")
m("fabric_per_unit", "Fabric per piece", "ratio", "The same measure as material_in_per_unit_out.", "alias",
  alias_of="material_in_per_unit_out",
  choice="The pack counts fabric issued to cutting; the registry counts fabric bought. Accept 'bought' (labelled so)?")
m("weight_loss_pct", "Weight lost", "ratio",
  "Main raw material bought minus units shipped, divided by material bought; both in the same unit.", "formula_now",
  "ratio(metric(material_quantity) - metric(units_shipped_one_unit), metric(material_quantity))",
  ["purchase_register", "sales_register"], polarity="up_bad", base="material_quantity",
  needs="By-products sold are not subtracted until the sales register marks by-product lines.",
  choice="Accept without by-products for now (it then reads high when by-products are sold)?")
m("cost_per_unit", "Cost per unit", "per_unit", "Operating spend paid divided by units sold.", "formula_now",
  "ratio(metric(operating_spend), metric(units_sold))", ["bank_statement", "sales_register"], polarity="down_good",
  base="units_sold",
  choice="Textiles says 'all order costs ÷ pieces shipped'; manufacturing uses it per line. Operating spend paid (proposed) or cost of goods sold once P&L sections are read?")
m("net_cash_burn", "Net cash out", "money", "Money out minus money in for the period (a positive number means cash shrank).",
  "formula_now", "metric(money_out) - metric(money_in)", ["bank_statement"], polarity="down_good")
m("cash_cover_months", "Months of cash at the recent rate", "ratio",
  "Closing bank balance divided by average monthly net cash out over the period.", "formula_now",
  "ratio(metric(closing_cash) * days_in_period() / 30.4375, metric(net_cash_burn))",
  ["bank_statement"], polarity="up_good", base="net_cash_burn",
  needs="A 'months' display format (pg.core.format) for the tile.",
  choice="The pack averages the last three months. The grammar has no 'last three months'; proposed: compute it at the latest quarter id. Accept quarter, or add a rolling-window function?")
m("power_cost", "Power and fuel", "money", "Bank payments labelled power and fuel.", "formula_now",
  f"sum(records where {BANK} and direction = out and category = power_fuel)", ["bank_statement"], polarity="down_good")
m("debt_service_paid", "Loan payments made", "money",
  "Interest and loan principal paid from the bank (a helper for loan_cover_ratio; not in metrics_needed).",
  "formula_now", "metric(interest_cost) + sum(records where doc_type in [bank, card] and direction = out and category = loan_principal_repaid)",
  ["bank_statement"], helper=True)
m("loan_cover_ratio", "Loan cover", "ratio",
  "Operating cash flow before debt service divided by interest and loan principal paid.", "formula_now",
  "cover_ratio(metric(cash_flow_before_debt_service), metric(debt_service_paid))",
  ["bank_statement"], polarity="up_good", base="debt_service_paid",
  choice="cash_flow_before_debt_service needs a cash flow statement. Use it (proposed), or margin before interest from the bank when there is none?")
m("borrowing_used", "Borrowing used", "money", "The same measure as debt_outstanding.", "alias",
  alias_of="debt_outstanding")
m("client_net_cash", "Net cash by client", "money",
  "Per client: money received from them minus money paid to them, from the existing table party_bank_flows.", "alias",
  alias_of="party_bank_flows")
m("stock_bought_at_cost", "Stock bought at cost", "money", "The same measure as purchases_billed.", "alias",
  alias_of="purchases_billed")

# ======================================================================= after the P&L-section rule
SEC = "after_section_rule"
m("operating_profit", "Operating profit", "money",
  "Gross profit minus operating expenses from the P&L: profit before interest and tax.", SEC,
  "metric(gross_profit) - metric(operating_expenses)", ["profit_and_loss"], polarity="up_good")
m("total_costs", "Total costs", "money", "Cost of sales plus operating expenses from the P&L.", SEC,
  "metric(cogs) + metric(operating_expenses)", ["profit_and_loss"], polarity="down_good")
m("gross_margin_change_pts", "Change in gross margin", "quantity",
  "Gross margin this period minus gross margin the previous period, in points.", SEC,
  "metric(gross_margin_pct) - metric(gross_margin_pct@PREV)", ["profit_and_loss"], polarity="up_good")
for gid, label, why in (("factory_gross_margin_pct", "Gross margin (factory)", "manufacturing"),
                        ("job_gross_margin_pct", "Gross profit margin (jobs)", "construction"),
                        ("saas_gross_margin_pct", "Gross margin (software)", "saas")):
    m(gid, label, "pct", f"The same measure as gross_margin_pct, in {why}'s words.", "alias", alias_of="gross_margin_pct",
      choice=f"{why} defines its own cost lines. Use the P&L gross margin (proposed; builds after the P&L-section rule) or a {why}-specific cost list?")
m("trade_margin_pct", "Trade margin", "pct", "The same measure as gross_margin_pct (wholesale).", "alias",
  alias_of="gross_margin_pct")
m("delivery_margin_pct", "Delivery margin", "pct", "The same measure as gross_margin_pct (services).", "alias",
  alias_of="gross_margin_pct", choice="Services counts delivery staff pay as a direct cost; most P&Ls put it in expenses. Accept the P&L gross margin?")
m("gross_operating_profit", "Gross operating profit", "money",
  "The same measure as ebitda: profit before interest, tax, depreciation and rent-free of financing.", "alias",
  alias_of="ebitda", choice="Hotels exclude rent and management fees from GOP; ebitda includes rent. Accept ebitda or define a hotel GOP?")
m("stock_sold_at_cost", "Stock sold at cost", "money", "The same measure as cogs.", "alias", alias_of="cogs")
m("unit_economics", "Profit per customer", "money", "Gross profit divided by paying customers.", SEC,
  "ratio(metric(gross_profit), metric(paying_customers))",
  ["profit_and_loss", "sales_register"], polarity="up_good", base="paying_customers")
m("paying_customers", "Paying customers", "count", "Distinct customers invoiced in the period (a helper; not in metrics_needed).",
  "formula_now", "count_distinct(party_key)(records where doc_type = sales and direction = in)", ["sales_register"],
  helper=True)

# ======================================================================= needs stock from the balance sheet
STK = "Account class 'inventory' on balance-sheet and trial-balance lines (labels.yaml account_classes) so stock at a date can be read."
m("stock_value", "Stock at cost", "money", "Stock (inventory) on the balance sheet at period end.", "needs_data",
  "sum(records where doc_type in [bs, tb] and account_class = inventory)", ["balance_sheet"], needs=STK)
m("stock_value_change", "Change in stock", "money", "Stock at period end minus stock a period earlier.", "needs_data",
  "metric(stock_value) - metric(stock_value@PREV)", ["balance_sheet"], needs=STK)
m("stock_days", "Days of stock", "days", "Stock at period end divided by cost of goods sold, times the days in the period.",
  "needs_data", "ratio(metric(stock_value) * days_in_period(), metric(cogs))", ["balance_sheet", "profit_and_loss"], base="cogs",
  needs=STK + " Plus the P&L-section rule (cogs).", polarity="down_good",
  choice="Textiles divides by fabric used per day. One definition (cost of goods) for all packs?")
m("stock_turns", "Stock turns", "ratio", "Cost of goods sold divided by average stock (start and end of period).",
  "needs_data", "ratio(metric(cogs), metric(stock_value_avg))",
  ["balance_sheet", "profit_and_loss"], needs=STK, polarity="up_good", base="stock_value_avg")
m("stock_value_avg", "Average stock", "money", "Stock at the start and end of the period, averaged (a helper).",
  "needs_data", "(metric(stock_value) + metric(stock_value@PREV)) / 2", ["balance_sheet"], needs=STK, helper=True)
m("weeks_of_stock", "Weeks of stock", "quantity", "Days of stock divided by seven.", "needs_data",
  "metric(stock_days) / 7", ["balance_sheet", "profit_and_loss"], needs=STK)
m("gmroi", "Gross margin return on stock", "ratio", "Gross profit divided by average stock at cost.", "needs_data",
  "ratio(metric(gross_profit), metric(stock_value_avg))",
  ["balance_sheet", "profit_and_loss"], needs=STK, polarity="up_good", base="stock_value_avg")
m("cash_conversion_days", "Cash conversion cycle", "days",
  "Days to collect plus days of stock minus days to pay suppliers.", "needs_data",
  "metric(days_sales_outstanding) + metric(stock_days) - metric(days_payable)",
  ["ageing", "balance_sheet", "profit_and_loss"], needs=STK, polarity="down_good")
m("wip_value", "Work in progress", "money", "Work in progress on the balance sheet at period end.", "needs_data",
  "sum(records where doc_type in [bs, tb] and account_class = work_in_progress)", ["balance_sheet"],
  needs="Account class 'work_in_progress' on balance-sheet and trial-balance lines.")

# ======================================================================= needs a client fact
m("covenant_headroom", "Room under the loan limit", "ratio",
  "Interest cover minus the covenant minimum the lender set (a client fact).", "needs_fact",
  "metric(interest_cover) - fact(covenant.min_interest_cover)", ["bank_statement"],
  needs="A 'fact(...)' function in the formula grammar to read a covenant fact (the fact kind exists; reading it in a formula does not).",
  polarity="up_good")
m("scheduled_debt_service_next", "Loan payments due next", "money",
  "Interest and principal due in the next period, from the repayment-schedule fact.", "needs_fact",
  None, ["lender_statement"], needs="Repayment schedules as facts and a function to read the next period's rows.")
m("statutory_dues_next", "Tax and statutory payments due next", "money",
  "Statutory payments due in the next period, from the statutory calendar.", "needs_fact", None, [],
  needs="Verified statutory calendar entries (registry/followup_rules.yaml) and the amounts last paid.")
for suffix, t in (("amount", "money"), ("count", "count")):
    m(f"statutory_payments_after_due_{suffix}", f"Statutory payments made late ({suffix})", t,
      "Tax and statutory payments made after their due date in the calendar.", "needs_fact", None, ["bank_statement"],
      needs="The statutory calendar (due dates) and tax payments labelled by tax type.", polarity="up_bad")
for suffix, t in (("amount", "money"), ("count", "count")):
    m(f"msme_payments_late_{suffix}", f"Small-supplier bills paid after 45 days ({suffix})", t,
      "Bills from suppliers registered as micro or small enterprises, paid more than 45 days after the bill (India).",
      "needs_fact", None, ["purchase_register", "bank_statement"],
      needs="Which suppliers are MSME-registered (a client fact per supplier) and bill-to-payment matching for purchases (matching exists for sales only).",
      polarity="up_bad")

# ======================================================================= forecasts (sub-step 10c)
m("fc_cash_runway", "Months until cash runs out", "ratio", "Forecast: the first month the low cash range crosses zero.",
  "forecast_step", needs="Built in sub-step 10c from chapter 15 forecasts, not in step 8.")
m("fc_loan_service_gap", "Loan payments not covered", "money",
  "Forecast: scheduled loan payments minus forecast cash available.", "forecast_step",
  needs="Built in sub-step 10c; needs the repayment-schedule fact.")

# ======================================================================= owner already decided: stays blocked
m("export_receivables_aged", "Export money owed over six months", "money",
  "Export receivables older than six months.", "stays_blocked",
  needs="Owner 2026-11-16: blocked until a source supports the six-month threshold.")
m("overtime_hours", "Overtime hours", "quantity", "Overtime hours worked.", "stays_blocked",
  needs="Owner 2026-11-14 (B2): no record type prints hours.")

# ======================================================================= needs data the readers do not give yet
ND = "needs_data"
CHAN = "A sales channel on sales lines (store, website, marketplace, delivery app)."
LOC = "A location (site) on sales and cost lines."
POS = "A POS export (daily sales, covers, items) as a new document type."
PMS = "A hotel property-management export (room nights sold and available, by channel) as a new document type."
CLAIM = "A practice-management or claims export (visits, slots, claims sent, denied, paid) as a new document type."
TIME = "A timesheet export (hours by person, client and job, billable or not) as a new document type."
JOB = "A job-cost or WIP schedule (contract value, cost to date, billed to date, % complete) as a new document type."
TRIP = "A trip log or GPS export (km loaded and empty, by truck) and fuel-card statements as new document types."
PROD = "A production log (machine hours scheduled, run, stopped, good units, scrap) as a new document type."
SUBS = "A subscription-billing export (customers, plan amounts, starts, upgrades, cancellations, failed cards) as a new document type."
ORD = "An order book export (order lines, promised and shipped dates) as a new document type."
CUT = "Cutting and sewing reports (pieces cut, standard minutes, line minutes) as a new document type."
STOCKAGE = "A stock ageing list (items, value at cost, date received) as a new document type."
EXP = "Export documents (shipping bills, incentive claims, documents returned, demurrage bills) as new document types."
FX = "The invoice currency and foreign-currency amount on sales lines."
DELIV = "A delivery log (drops, vehicle, load) as a new document type."
SCHEME = "A brand scheme-claims register as a new document type."
WEB = "Web analytics and marketplace exports (visits, returns, prices) as new document types."

rows = [
  ("sales_by_location", "Sales by location", "money", "Sales invoiced for each location.", LOC, "up_good"),
  ("sales_by_channel", "Sales by channel", "money", "Sales invoiced for each channel.", CHAN, "up_good"),
  ("channel_profit", "Profit by channel", "money", "Sales minus direct costs and fees for each channel.", CHAN, "up_good"),
  ("online_return_rate", "Online return rate", "ratio", "Website and marketplace returns divided by gross online sales.", CHAN, "up_bad"),
  ("segment_profit", "Profit by segment", "money", "Sales minus costs for each customer segment.", "A segment on cost lines (sales lines carry party segments today).", "up_good"),
  ("covers", "Covers", "count", "Guests served, counted by the till.", POS, "up_good"),
  ("avg_check", "Average check per cover", "per_unit", "Net sales divided by covers.", POS, "up_good"),
  ("staff_hours", "Staff hours", "quantity", "Hours worked by staff, from the rota or payroll.", POS + " Or a rota export.", "neutral"),
  ("food_cost_change", "Change in food cost, by item", "pct", "Food cost per item this period minus last period.", "Item lines on purchase bills (the purchase register does not carry items today).", "up_bad"),
  ("acquisition_cost_pct", "Cost to sell a room", "ratio", "Commissions, paid boosts and payment fees divided by room revenue.", PMS + " Plus a 'commissions' bank category.", "up_bad"),
  ("adr", "Average room rate", "per_unit", "Room revenue divided by room nights sold.", PMS, "up_good"),
  ("adr_change", "Change in average room rate", "pct", "ADR this period minus last period, by room type.", PMS, "up_good"),
  ("revpar", "Revenue per available room", "per_unit", "Room revenue divided by room nights available.", PMS, "up_good"),
  ("net_revpar", "Net revenue per available room", "per_unit", "Room revenue minus commissions, boosts and payment fees, divided by room nights available.", PMS, "up_good"),
  ("goppar", "Gross operating profit per available room", "per_unit", "Gross operating profit divided by room nights available.", PMS, "up_good"),
  ("occupancy_pct", "Occupancy", "ratio", "Room nights sold divided by room nights available.", PMS, "up_good"),
  ("ota_share", "Bookings through travel sites", "ratio", "Room revenue from online travel agencies divided by all room revenue.", PMS, "up_bad"),
  ("sold_out_nights", "Sold-out nights", "count", "Nights with every room sold.", PMS, "neutral"),
  ("net_revenue_per_room_night", "Net revenue per room night, by channel", "per_unit", "Room revenue after channel costs divided by room nights sold, by channel.", PMS, "up_good"),
  ("days_to_collect_by_type", "Days to get paid, by guest type", "days", "Days from checkout invoice to payment, by guest type (direct, travel site, corporate).", PMS, "down_good"),
  ("appointment_slots", "Appointment slots", "count", "Appointment slots offered.", CLAIM, "neutral"),
  ("claims_value", "Claims sent", "money", "Value of insurance claims sent.", CLAIM, "neutral"),
  ("denied_claims_value", "Claims denied", "money", "Value of insurance claims denied, by reason.", CLAIM, "up_bad"),
  ("initial_denial_rate", "First-time denial rate", "ratio", "Claims denied the first time they are sent divided by claims sent.", CLAIM, "up_bad"),
  ("no_show_rate", "No-show rate", "ratio", "No-shows divided by visits seen plus no-shows.", CLAIM, "up_bad"),
  ("visits_per_provider_day", "Visits per provider per clinic day", "ratio", "Visits seen divided by providers times clinic days.", CLAIM, "up_good"),
  ("net_revenue_per_visit", "Net revenue per visit", "per_unit", "Charges minus contracted insurer discounts, divided by visits.", CLAIM, "up_good"),
  ("billable_utilization_pct", "Billable utilization", "ratio", "Billable hours logged divided by available hours.", TIME, "up_good"),
  ("effective_billable_rate", "Fee per billable hour", "per_unit", "Fees invoiced divided by billable hours logged.", TIME, "up_good"),
  ("realization_pct", "Realization", "ratio", "Fees invoiced divided by billable hours valued at the rate card.", TIME, "up_good"),
  ("hours_sold", "Hours sold", "quantity", "Hours agreed with clients in contracts or estimates.", TIME, "neutral"),
  ("hours_used", "Hours used", "quantity", "Hours logged against client work.", TIME, "neutral"),
  ("client_profit", "Profit by client", "money", "Fees from a client minus the cost of hours and direct costs spent on them.", TIME, "up_good"),
  ("uncoded_hours", "Hours not booked to a job", "quantity", "Paid hours not booked to any job.", TIME + " (construction: crew timecards)", "up_bad"),
  ("backlog_months", "Backlog", "ratio", "Signed contract value not yet earned divided by average monthly revenue earned.", JOB, "up_good"),
  ("change_orders_value", "Change orders", "money", "Value of change orders, by stage (requested, approved, billed).", JOB, "neutral"),
  ("net_over_under_billing", "Billing vs work done", "money", "Billed to date minus earned to date across active jobs.", JOB, "neutral"),
  ("profit_fade", "Profit lost while building", "money", "Actual gross profit minus gross profit at bid margins on the period's work.", JOB, "up_bad"),
  ("revenue_earned", "Revenue earned", "money", "Revenue earned by percentage of completion.", JOB, "up_good"),
  ("labour_cost_vs_budget", "Labour cost against budget", "ratio", "Labour cost to date divided by budgeted labour, by job.", JOB, "up_bad"),
  ("empty_km_share", "Empty km", "ratio", "Km run with no load divided by all km run.", TRIP, "up_bad"),
  ("km_per_litre", "Fuel mileage", "ratio", "All km run divided by litres of diesel bought.", TRIP, "up_good"),
  ("km_per_truck_month", "Km per truck per month", "ratio", "All km run divided by trucks and months.", TRIP, "up_good"),
  ("loaded_km_per_truck_month", "Loaded km per truck per month", "ratio", "Loaded km divided by trucks and months.", TRIP, "up_good"),
  ("revenue_per_km", "Revenue per km", "per_unit", "Own-truck freight revenue divided by all km run.", TRIP, "up_good"),
  ("revenue_per_truck_month", "Revenue per truck per month", "per_unit", "Own-truck freight revenue divided by trucks and months.", TRIP + " Plus the fleet size as a fact.", "up_good"),
  ("running_cost_per_km", "Running cost per km", "per_unit", "Diesel, tolls, drivers, tyres, repairs, insurance and permits divided by all km run.", TRIP, "down_good"),
  ("cost_per_loaded_km", "Cost per loaded km", "per_unit", "Running cost divided by loaded km, by truck.", TRIP, "down_good"),
  ("hired_cost_per_km", "Hired-truck cost per km", "per_unit", "Payments to hired trucks divided by their km.", TRIP + " Plus a 'hired trucks' bank category.", "down_good"),
  ("oee_pct", "Machine effectiveness (OEE)", "ratio", "Good machine hours divided by scheduled machine hours.", PROD, "up_good"),
  ("stop_hours", "Machine stop hours", "quantity", "Hours machines stood still, by reason and line.", PROD, "up_bad"),
  ("cost_per_good_hour", "Factory cost per good machine hour", "per_unit", "Cost of goods made divided by good machine hours.", PROD, "down_good"),
  ("scrap_rework_cost", "Scrap and rework cost", "money", "Scrapped material plus rework labour.", PROD, "up_bad"),
  ("scrap_rework_pct", "Scrap and rework, share of sales", "ratio", "Scrap and rework cost divided by sales.", PROD, "up_bad"),
  ("on_time_delivery_pct", "On-time delivery", "ratio", "Order lines shipped on or before the promised date divided by all order lines shipped.", ORD, "up_good"),
  ("open_order_hours", "Open orders in machine hours", "quantity", "Open order lines converted to machine hours.", ORD + " Plus standard hours per part.", "neutral"),
  ("on_time_orders_pct", "Orders shipped on time", "ratio", "Orders shipped by the buyer's date divided by all orders.", ORD, "up_good"),
  ("order_profit", "Profit by order", "money", "Order value minus fabric, trims, making and freight for each order.", ORD + " Plus costs coded to orders.", "up_good"),
  ("fabric_per_unit_costed", "Fabric per piece in the costing", "ratio", "Fabric per piece assumed in each order's costing sheet.", ORD + " Plus costing sheets.", "neutral"),
  ("leftover_fabric_value", "Leftover fabric", "money", "Value of fabric left after orders close.", STOCKAGE, "up_bad"),
  ("line_loading_pct", "Sewing line loading", "ratio", "Minutes booked on each line divided by minutes available.", CUT, "up_good"),
  ("sewing_efficiency", "Sewing efficiency", "ratio", "Standard minutes made divided by minutes paid on sewing lines.", CUT, "up_good"),
  ("pieces_cut", "Pieces cut", "count", "Pieces cut, by stage of production.", CUT, "neutral"),
  ("stock_over_180_days", "Stock older than six months", "money", "Stock at cost not sold within six months of arriving.", STOCKAGE, "up_bad"),
  ("stock_aged_share", "Old stock, share of stock", "ratio", "Stock older than the pack's threshold divided by all stock.", STOCKAGE, "up_bad"),
  ("shrink_pct", "Shrink", "ratio", "Stock lost (counted minus book) divided by sales.", STOCKAGE + " Plus stock counts.", "up_bad"),
  ("markdown_loss", "Markdown loss", "money", "Margin given up by price cuts.", WEB, "up_bad"),
  ("price_gap_pts", "Price gap to competitors", "pct", "Own price minus competitor price, by item.", WEB, "neutral"),
  ("web_visits", "Web visits", "count", "Visits to the website, by funnel stage.", WEB, "up_good"),
  ("mrr", "Monthly recurring revenue", "money", "Recurring revenue from active subscriptions at period end.", SUBS, "up_good"),
  ("arr", "Yearly recurring revenue", "money", "Monthly recurring revenue at period end times twelve.", SUBS, "up_good"),
  ("mrr_lost", "Recurring revenue lost", "money", "Monthly recurring revenue lost to cancellations and downgrades, by reason.", SUBS, "up_bad"),
  ("net_revenue_retention", "Net revenue retention", "ratio", "Revenue at period end from customers paying at the start, upgrades included, divided by their revenue at the start.", SUBS, "up_good"),
  ("gross_revenue_retention", "Gross revenue retention", "ratio", "Revenue kept from customers paying at the start, upgrades left out, divided by their revenue at the start.", SUBS, "up_good"),
  ("cac_payback_months", "Months to earn back the cost to win", "ratio", "Sales and marketing spend divided by new monthly recurring revenue times gross margin.", SUBS + " Plus a 'sales and marketing' bank category.", "down_good"),
  ("card_failure_rate", "Card payments failed", "ratio", "Failed card charges divided by card charges attempted.", SUBS, "up_bad"),
  ("card_recovery_rate", "Failed cards recovered", "ratio", "Failed charges later paid divided by failed charges.", SUBS, "up_good"),
  ("trials_started", "Trials started", "count", "Free trials started, by funnel stage.", SUBS, "up_good"),
  ("incentives_earned", "Export incentives earned", "money", "RoDTEP and drawback earned on the period's shipments.", EXP, "up_good"),
  ("incentives_pending", "Incentives not yet received", "money", "Incentives earned on the period's shipments not yet in the bank.", EXP, "up_bad"),
  ("demurrage_detention_cost", "Demurrage and detention", "money", "Port and container charges for delays, by reason.", EXP + " Plus a 'demurrage' bank category.", "up_bad"),
  ("documents_returned_count", "Export documents returned", "count", "Export documents returned by the bank, by reason.", EXP, "up_bad"),
  ("fx_invoiced_amount_fc", "Sales invoiced in foreign currency", "money", "Sales invoiced in a foreign currency, in that currency.", FX, "neutral"),
  ("fx_invoiced_share", "Share of sales in foreign currency", "ratio", "Foreign-currency sales divided by all sales.", FX, "neutral"),
  ("fx_sensitivity_per_unit", "Profit change per unit of exchange rate", "money", "Change in profit for a one-unit move in the exchange rate.", FX, "neutral"),
  ("avg_drop_value", "Average order per delivery drop", "per_unit", "Sales divided by delivery drops.", DELIV, "up_good"),
  ("vehicle_load_used_pct", "Vehicle load used", "ratio", "Load carried divided by vehicle capacity, by route.", DELIV, "up_good"),
  ("cost_to_serve_pct", "Cost to serve", "ratio", "Delivery, salesmen, godown and office costs divided by sales.", "Bank categories for delivery, salesmen and godown (freight_out and rent exist; salesmen's pay is not separated from other salaries).", "up_bad"),
  ("profit_after_cost_to_serve", "Profit after cost to serve, by item and customer", "money", "Gross profit minus cost to serve, for each item and customer.", DELIV + " Plus item-level costs.", "up_good"),
  ("scheme_claims_pending", "Brand scheme claims waiting", "money", "Scheme money passed on to shops, claimed or due from brands, not yet paid.", SCHEME, "up_bad"),
  ("scheme_income_pct", "Scheme income, share of sales", "ratio", "Scheme money received from brands divided by sales.", SCHEME, "neutral"),
  ("scheme_passed_on", "Scheme money passed on", "money", "Scheme discounts given to shops, by stage.", SCHEME, "neutral"),
  ("new_payees_amount", "Paid to new payees", "money", "Payments to parties not paid in the previous twelve months.", "A code flag 'new_payee' on bank lines (first payment to a party in twelve months); no new document.", "up_bad"),
  ("new_payees_share", "Share paid to new payees", "ratio", "Payments to new payees divided by money out.", "The 'new_payee' code flag.", "up_bad"),
  ("round_amount_payments_amount", "Round-amount payments", "money", "Payments in exact round amounts.", "A code flag 'round_amount' on bank lines (amount a whole multiple of a set step); no new document.", "up_bad"),
  ("round_amount_payments_count", "Round-amount payments (number)", "count", "Number of payments in exact round amounts.", "The 'round_amount' code flag.", "up_bad"),
  ("round_amount_payments_share", "Round-amount payments, share", "ratio", "Round-amount payments divided by money out.", "The 'round_amount' code flag.", "up_bad"),
  ("off_hours_payments_amount", "Payments outside working hours", "money", "Payments made at night or on holidays.", "The time of day on bank lines (most statements print only the date) and a holiday calendar.", "up_bad"),
  ("off_hours_payments_count", "Payments outside working hours (number)", "count", "Number of payments made at night or on holidays.", "Time of day on bank lines.", "up_bad"),
  ("off_hours_payments_share", "Payments outside working hours, share", "ratio", "Off-hours payments divided by money out.", "Time of day on bank lines.", "up_bad"),
]
for rid, name, t, d, need, pol in rows:
    m(rid, name, t, d, ND, None, [], needs=need, polarity=pol)

# ----------------------------------------------------------------------- write
root = "."
registry = yaml.safe_load(open(f"{root}/registry/metrics.yaml", encoding="utf-8"))
wanted = [x["id"] for x in registry["metrics_needed"] if isinstance(x, dict) and x["status"] in ("blocked", "needs_owner")]
have = [e["id"] for e in E if not e["helper"]]
missing, extra = sorted(set(wanted) - set(have)), sorted(set(have) - set(wanted))
dupes = sorted({i for i in have if have.count(i) > 1})
if missing or extra or dupes:
    sys.exit(f"missing {missing}\nextra {extra}\ndupes {dupes}")

used: dict[str, set] = {}
for f in sorted(glob.glob(f"{root}/registry/industries/*.yaml")):
    p = yaml.safe_load(open(f, encoding="utf-8"))
    for k in p.get("kpis") or []:
        used.setdefault(k["metric"], set()).add(f"{p['id']} (key number)")
    text = open(f, encoding="utf-8").read()
    for i in wanted:
        if re.search(rf"\b{i}\b", text):
            used.setdefault(i, set()).add(p["id"])
for f in ("radar_rules", "forecast_rules", "followup_rules", "modules"):
    text = open(f"{root}/registry/{f}.yaml", encoding="utf-8").read()
    for i in wanted:
        if re.search(rf"\b{i}\b", text):
            used.setdefault(i, set()).add(f"{f}.yaml")

ORDER = ["formula_now", "alias", "after_section_rule", "needs_fact", "forecast_step", "needs_data", "stays_blocked"]
E.sort(key=lambda e: (ORDER.index(e["build"]), e["id"]))
counts = {b: sum(1 for e in E if e["build"] == b) for b in ORDER}
out = []
for e in E:
    item = {"id": e["id"], "status": "proposed", "build": e["build"]}
    if e["helper"]:
        item["helper"] = True
    if e["alias_of"]:
        item["alias_of"] = e["alias_of"]
    item.update({"display_name": e["display_name"], "type": e["type"], "definition": e["definition"]})
    if e["formula"]:
        item["formula"] = e["formula"]
    if e["base"]:
        item["base"] = e["base"]
    if e["sources_required"]:
        item["sources_required"] = e["sources_required"]
        item["if_missing"] = "Not measurable when no " + " or ".join(s.replace("_", " ") for s in e["sources_required"]) + " covers this period."
    item["polarity"] = e["polarity"]
    if e["needs"]:
        item["needs"] = e["needs"]
    if e["owner_choice"]:
        item["owner_choice"] = e["owner_choice"]
    item["used_by"] = sorted(used.get(e["id"], set()))
    out.append(item)

header = f"""# PROPOSED metric definitions for every id in registry/metrics.yaml `metrics_needed` with status blocked or
# needs_owner ({len(E)} ids). Drafted 2026-12-01 for the owner's approval (C7 #31; CLAUDE.md §9.2 item 101).
# Nothing here is used by any code: approved entries move into registry/metrics.yaml (`metrics`, `draft_metrics`
# or `aliases`) with includes, excludes and display fields, and get both engines and tests.
#
# build: how soon each can be computed
#   formula_now        {counts['formula_now']:3}  record fields and metrics that exist today; ready once approved
#   alias              {counts['alias']:3}  the same meaning as an existing metric or table; no new code
#   after_section_rule {counts['after_section_rule']:3}  needs step 8 to read P&L sections (the rule cogs is blocked on)
#   needs_fact         {counts['needs_fact']:3}  needs a client fact (covenants, schedules, MSME suppliers, calendar)
#   forecast_step      {counts['forecast_step']:3}  a forecast of sub-step 10c, not a step-8 metric
#   needs_data         {counts['needs_data']:3}  needs a record field, account class, code flag or new document type
#   stays_blocked      {counts['stays_blocked']:3}  the owner already decided
#
# owner_choice: the one decision each draft needs; the proposal is the first option named.
# Formulas use the grammar of 04 §10.2a and packages/py/pg/compute/CONTRACT.md §3. `fact(...)` and a 'months'
# display format do not exist yet (named in `needs`).
"""
body = yaml.safe_dump({"schema_version": 1, "status": "proposed", "drafted_on": "2026-12-01", "proposed": out},
                      sort_keys=False, allow_unicode=True, width=118)
open(f"{root}/build/registry-drafts/metrics-proposed-2026-12-01.yaml", "w", encoding="utf-8").write(header + body)
print(len(E), counts, "helpers", sum(1 for e in E if e["helper"]))
