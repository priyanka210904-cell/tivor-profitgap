/* Tivor dashboard spec: Any other business (generic pack; sample data only; every name and number is made up).
   Format: design/dashboards/SPEC.md section 3. Research and sources: docs/80-industries/generic.md.
   The generic pack is used when no industry pack fits. It works from the financial records alone:
   profit and loss, bank statements, sales and purchase registers, debtor and creditor lists.
   FY2025 = 1 Apr 2024 to 31 Mar 2025. */
PGD.add({
  id: 'generic', label: 'Any other business',
  client: { name: 'Sample Company', country: 'IN', currency: 'INR', locale: 'en-IN' },
  period: { current: 'FY2025', options: ['FY2023', 'FY2024', 'FY2025', 'Q1 FY2026 (partial)', '3 years'] },
  trust: 'full',
  layout: 'classic', motif: { pattern: 'none', glyph: 'building' },
  vocabulary: { unit: 'order', units: 'orders', customer: 'customer', customers: 'customers', line: 'product line', lines: 'product lines' },

  kpis: [
    { id: 'revenue', label: 'Revenue', value: '₹12,48,00,000', tag: 'V', definition: 'Sales billed in FY2025, before GST (9,600 orders)', delta: '+9.5% vs FY2024 (₹11,40,00,000)', metric: 'revenue_invoiced' },
    { id: 'gm', label: 'Gross margin', value: '27.4%', tag: 'D', definition: 'Revenue minus materials, direct labour and freight-in, ÷ revenue (₹3,41,95,200 ÷ ₹12,48,00,000)', delta: '−3.8 pts vs FY2024 (31.2%)', metric: 'gross_margin_pct' },
    { id: 'pbt', label: 'Profit before tax', value: '1.9%', tag: 'D', definition: 'Profit before tax ÷ revenue (₹23,71,200 ÷ ₹12,48,00,000)', delta: '−4.9 pts vs FY2024 (6.8%)', metric: 'margin_after_interest_pct' },
    { id: 'dso', label: 'Days to collect', value: '84 days', tag: 'D', definition: 'Money owed by customers on 31 Mar 2025 ÷ revenue × 365 (₹2,87,21,000)', delta: '+18 days vs FY2024 (66)', metric: 'days_to_collect' },
    { id: 'dpo', label: 'Days to pay suppliers', value: '38 days', tag: 'D', definition: 'Money owed to suppliers on 31 Mar 2025 ÷ direct costs × 365 (₹94,40,000 ÷ ₹9,06,04,800)', delta: '−3 days vs FY2024 (41)', metric: 'days_to_pay' },
    { id: 'buffer', label: 'Cash buffer', value: '12.5 days', tag: 'D', definition: 'Bank balance on 31 Mar 2025 ÷ average daily money out (₹48,24,000 ÷ ₹3,86,564)', delta: '21.0 days a year earlier', metric: 'cash_buffer_days' }
  ],

  basics: { opening: '₹62,40,000', money_in: '₹13,96,80,000', money_out: '₹14,10,96,000', closing: '₹48,24,000', tag: 'V' },

  sections: {
    s_ladder: {
      type: 'ladder', branch: 'b1', width: 'full',
      title: 'How much of every rupee of sales is left before tax',
      subtitle: 'FY2025, from sales down to profit before tax. Bars are to scale as a share of revenue. FY2024 for comparison: 31.2% gross, 9.3% operating, 6.8% before tax.',
      data: {
        rows: [
          { label: 'Revenue', display: '₹12,48,00,000 · 100%', pct: 100, per_unit: '₹13,000 per order' },
          { label: 'Gross profit (after materials, direct labour, freight-in)', display: '₹3,41,95,200 · 27.4%', pct: 27.4, per_unit: '₹3,562 per order' },
          { label: 'Operating profit (after staff ₹1,62,24,000, rent and office ₹48,67,200, other overheads ₹73,63,200)', display: '₹57,40,800 · 4.6%', pct: 4.6, per_unit: '₹598 per order' },
          { label: 'Profit before tax (after interest ₹33,69,600)', display: '₹23,71,200 · 1.9%', pct: 1.9, per_unit: '₹247 per order' }
        ]
      },
      finding: 'Gross margin fell from 31.2% to 27.4%, and profit before tax from 6.8% to 1.9% of sales.',
      proof: [
        { figure: '₹23,71,200', where: 'Profit and loss FY2025 (PDF) · page 2 · line 34' },
        { figure: '₹3,41,95,200', where: 'Tally trading account (Excel) · sheet FY2025 · gross profit row 41' }
      ]
    },

    s_monthly: {
      type: 'bars', branch: 'b5', width: 'half',
      title: 'Sales held up; profit shrank every month',
      subtitle: 'Solid: sales billed in the month, before GST. Outline: all costs booked in the month, including interest. FY2025, ₹. Months add to ₹12,48,00,000 and ₹12,24,28,800.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'Sales', values: [9734000, 9984000, 9859000, 10109000, 10358000, 10483000, 11232000, 10982000, 10358000, 10483000, 10608000, 10610000], style: 'solid' },
          { name: 'All costs', values: [9229000, 9524000, 9463000, 9762000, 10064000, 10247000, 11045000, 10865000, 10308000, 10494000, 10681000, 10746800], style: 'outline' }
        ],
        unit: '₹', stacked: false
      },
      finding: 'Profit fell every month, and January to March lost ₹2,20,800 between them.',
      proof: [ { figure: '₹12,48,00,000', where: 'Sales register (Excel) · sheet FY2025 · total row 9,602' } ]
    },

    s_bridge: {
      type: 'waterfall', branch: 'b4', width: 'half',
      title: 'From ₹77,52,000 to ₹23,71,200 profit before tax',
      subtitle: 'Profit before tax, FY2024 to FY2025. "More sales" is the extra sales at last year\'s gross margin; the margin step is the 3.8-point fall on this year\'s sales.',
      data: {
        unit: '₹',
        steps: [
          { label: 'FY2024 profit before tax', value: 7752000, display: '₹77,52,000', kind: 'start' },
          { label: 'More sales at last year\'s margin', value: 3369600, display: '+₹33,69,600', kind: 'up' },
          { label: 'Gross margin fell 3.8 points', value: -4742400, display: '−₹47,42,400', kind: 'down' },
          { label: 'Staff costs up', value: -2064000, display: '−₹20,64,000', kind: 'down' },
          { label: 'Rent and office up', value: -307200, display: '−₹3,07,200', kind: 'down' },
          { label: 'Other overheads up', value: -1123200, display: '−₹11,23,200', kind: 'down' },
          { label: 'Interest up', value: -513600, display: '−₹5,13,600', kind: 'down' },
          { label: 'FY2025 profit before tax', value: 2371200, display: '₹23,71,200', kind: 'end' }
        ]
      },
      finding: 'Higher sales added ₹33,69,600, but the lower margin took ₹47,42,400 and overheads another ₹34,94,400.',
      proof: [
        { figure: '₹77,52,000', where: 'Profit and loss FY2024 (PDF) · page 2 · line 34' },
        { figure: '₹1,62,24,000 staff', where: 'Tally ledger group "Salaries and wages" (Excel) · sheet FY2025 · closing row' }
      ]
    },

    s_gm_where: {
      type: 'hbars', branch: 'b1', width: 'half',
      title: 'Where the 3.8 points of margin went',
      subtitle: 'Gross profit lost in FY2025 against FY2024 margins, by cause (₹). Bars to the left are losses. Rows add to ₹47,42,400.',
      data: {
        unit: '₹',
        rows: [
          { label: 'Supplier price rises not passed on', value: -2620800, display: '−₹26,20,800', note: '2.1 pts' },
          { label: 'Bigger discounts', value: -1248000, display: '−₹12,48,000', note: '1.0 pt' },
          { label: 'More sales of lower-margin lines', value: -873600, display: '−₹8,73,600', note: '0.7 pt' }
        ],
        total: { label: 'Gross margin lost', display: '−₹47,42,400' }
      },
      finding: 'Supplier price rises we did not pass on cost ₹26,20,800, more than half of the margin lost.',
      proof: [
        { figure: '−₹26,20,800', where: 'Purchase register (Excel) · sheet FY2025 · price change vs FY2024 by item, 1,846 rows' },
        { figure: '−₹12,48,000', where: 'Sales register (Excel) · sheet FY2025 · column "discount", total row 9,602' }
      ]
    },

    s_price: {
      type: 'table', branch: 'b1', width: 'half',
      title: 'Our prices rose less than our costs',
      subtitle: 'Average change from FY2024 to FY2025, by product line: what suppliers (or installers) charged us, and what we charged customers.',
      data: {
        columns: ['Product line', 'Our cost change', 'Our price change', 'Gap'],
        rows: [
          ['Industrial fasteners', '+9.0%', '+4.0%', '−5.0 pts'],
          ['Hand tools', '+6.5%', '+3.0%', '−3.5 pts'],
          ['Safety gear', '+11.0%', '+2.5%', '−8.5 pts'],
          ['Packaging supplies', '+7.0%', '+6.5%', '−0.5 pts'],
          ['Installation services (installer pay)', '+8.0%', '0.0%', '−8.0 pts']
        ]
      },
      finding: 'On safety gear and installation, our prices rose 8.5 and 8.0 points less than our costs.',
      proof: [ { figure: '+11.0% vs +2.5%', where: 'Purchase register and price list (Excel) · sheet FY2025 · safety gear rows 210–388' } ]
    },

    s_cost_lines: {
      type: 'stacked_bar', branch: 'b4', width: 'half',
      title: 'Costs grew faster than sales',
      subtitle: 'All costs by type, FY2024 and FY2025 (₹). Parts add to the totals shown.',
      data: {
        categories: ['FY2024', 'FY2025'],
        buckets: ['Direct costs', 'Staff', 'Rent and office', 'Other overheads', 'Interest'],
        values: [ [78432000, 14160000, 4560000, 6240000, 2856000], [90604800, 16224000, 4867200, 7363200, 3369600] ],
        unit: '₹', total_label: 'FY2024 ₹10,62,48,000 · FY2025 ₹12,24,28,800'
      },
      finding: 'Total costs grew ₹1,61,80,800 (15.2%) while sales grew ₹1,08,00,000 (9.5%).',
      proof: [ { figure: '₹12,24,28,800', where: 'Profit and loss FY2025 (PDF) · page 2 · total expenses line 33' } ]
    },

    s_cash_ladder: {
      type: 'ladder', branch: 'c3', width: 'full',
      title: 'What was left of each rupee customers paid',
      subtitle: 'FY2025 bank money, starting from what customers paid (incl. GST). Each row is what was left after the payments named. Bars to scale as a share of money from customers; hatched = short.',
      data: {
        rows: [
          { label: 'Money in from customers', display: '₹13,22,40,000 · 100%', pct: 100 },
          { label: 'Left after paying suppliers (₹9,40,80,000)', display: '₹3,81,60,000 · 28.9%', pct: 28.9 },
          { label: 'Left after staff (₹1,62,24,000), rent and overheads (₹1,22,30,400)', display: '₹97,05,600 · 7.3%', pct: 7.3 },
          { label: 'Left after GST and tax paid (₹98,40,000)', display: '−₹1,34,400 · −0.1%', pct: 0.1, negative: true },
          { label: 'Left after loan interest (₹33,69,600) and repayments (₹53,52,000)', display: '−₹88,56,000 · −6.7%', pct: 6.7, negative: true },
          { label: 'Change in bank balance, after a new loan of ₹74,40,000', display: '−₹14,16,000 · −1.1%', pct: 1.1, negative: true }
        ]
      },
      finding: 'After suppliers, staff, overheads, GST and loans, the year was ₹88,56,000 short; the new loan of ₹74,40,000 covered most of it.',
      proof: [
        { figure: '₹13,22,40,000 from customers', where: 'Bank statements Apr 2024–Mar 2025 (PDF) · credits tagged to customers, 2,906 lines' },
        { figure: '₹74,40,000 loan', where: 'Bank statement October 2024 (PDF) · page 3 · line 12 · term loan credit' }
      ]
    },

    s_cash_months: {
      type: 'bars', branch: 'c3', width: 'half',
      title: 'More went out than came in, most months',
      subtitle: 'Solid: money in each month. Outline: money out. FY2025, ₹, bank statements. Months add to ₹13,96,80,000 in and ₹14,10,96,000 out. October’s money in includes the ₹74,40,000 term loan; customers paid ₹51,31,000 that month.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'Money in', values: [10895000, 11174000, 11035000, 11314000, 11593000, 11733000, 12571000, 12292000, 11593000, 11733000, 11873000, 11874000], style: 'solid' },
          { name: 'Money out', values: [11711000, 11429000, 11288000, 11570000, 11852000, 11993000, 12134000, 11993000, 11711000, 11852000, 11711000, 11852000], style: 'outline' }
        ],
        unit: '₹', stacked: false
      },
      finding: 'More money went out than came in during 8 of the 12 months, even with the new loan.',
      proof: [ { figure: '₹14,10,96,000 out', where: 'Bank statements Apr 2024–Mar 2025 (PDF) · debits total' } ]
    },

    s_cash: {
      type: 'line', branch: 'c3', width: 'half',
      title: 'The bank balance never came close to one month of payments',
      subtitle: 'Bank balance at each month end, FY2025 (₹). Dashed line: one month of payments (money out ₹14,10,96,000 ÷ 12).',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [ { name: 'Month-end balance', values: [5424000, 5169000, 4916000, 4660000, 4401000, 4141000, 4578000, 4877000, 4759000, 4640000, 4802000, 4824000], style: 'solid' } ],
        unit: '₹', target: { value: 11758000, label: 'One month of payments: ₹1,17,58,000' }
      },
      finding: 'The balance fell from ₹62,40,000 to ₹48,24,000 and was lowest in September at ₹41,41,000.',
      proof: [ { figure: '₹48,24,000', where: 'Bank statement March 2025 (PDF) · page 4 · closing balance line' } ]
    },

    s_ageing: {
      type: 'stacked_bar', branch: 'c1', width: 'half',
      title: '₹1,00,61,000 is more than 60 days old',
      subtitle: 'Money owed on 31 Mar 2025 by customer, split by days since the invoice (₹). Buckets add to each customer; customers add to ₹2,87,21,000.',
      data: {
        categories: ['Auto parts maker', 'Construction firm', 'State utility', 'Hospital group', 'Dealer network', 'Other 212 customers'],
        buckets: ['0–30 days', '31–60 days', '61–90 days', '90+ days'],
        values: [
          [3140000, 2410000, 1860000, 990000],
          [1420000, 1180000, 940000, 660000],
          [610000, 720000, 890000, 1480000],
          [930000, 540000, 210000, 120000],
          [560000, 210000, 110000, 40000],
          [4410000, 2530000, 1520000, 1241000]
        ],
        unit: '₹', total_label: 'Total owed ₹2,87,21,000'
      },
      finding: '₹45,31,000 is more than 90 days old, and the state utility owes ₹14,80,000 of it.',
      proof: [
        { figure: '₹2,87,21,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · total row 230' },
        { figure: '₹14,97,600 written off', where: 'Tally ledger "Bad debts" (Excel) · sheet FY2025 · closing row' }
      ]
    },

    s_customers: {
      type: 'hbars', branch: 'c1', width: 'half',
      title: 'One customer brings more than a fifth of sales',
      subtitle: 'FY2025 sales by customer, before GST (₹). Rows add to total revenue.',
      data: {
        unit: '₹',
        rows: [
          { label: 'Auto parts maker', value: 27456000, display: '₹2,74,56,000', note: '22.0%' },
          { label: 'Construction firm', value: 16224000, display: '₹1,62,24,000', note: '13.0%' },
          { label: 'State utility', value: 11232000, display: '₹1,12,32,000', note: '9.0%' },
          { label: 'Hospital group', value: 8736000, display: '₹87,36,000', note: '7.0%' },
          { label: 'Dealer network', value: 6240000, display: '₹62,40,000', note: '5.0%' },
          { label: 'Other 212 customers', value: 54912000, display: '₹5,49,12,000', note: '44.0%' }
        ],
        total: { label: 'Total revenue', display: '₹12,48,00,000' }
      },
      finding: 'The auto parts maker brings 22.0% of sales, owes ₹84,00,000 and takes 111.7 days to pay.',
      proof: [ { figure: '₹2,74,56,000', where: 'Sales register (Excel) · sheet FY2025 · filter customer "Auto parts maker" · subtotal row 2,118' } ]
    },

    s_targets: {
      type: 'bullet', branch: 'c2', width: 'half',
      title: 'We pay suppliers far sooner than customers pay us',
      subtitle: 'FY2025 against a mark: our 60-day invoice terms, the 45 days agreed with suppliers, a cash buffer of 27 days (median US small business, JPMorgan Chase Institute) and our own FY2024 gross margin. For days to collect, lower is better.',
      data: {
        rows: [
          { label: 'Days to collect (lower is better)', actual: 84, target: 60, max: 120, display: '84 days', target_display: '60 days' },
          { label: 'Days to pay suppliers', actual: 38, target: 45, max: 120, display: '38 days', target_display: '45 days' },
          { label: 'Cash buffer', actual: 12.5, target: 27, max: 60, display: '12.5 days', target_display: '27 days' },
          { label: 'Gross margin', actual: 27.4, target: 31.2, max: 50, display: '27.4%', target_display: '31.2%' }
        ]
      },
      finding: 'We collect in 84 days but pay suppliers in 38, a gap of 46 days that the bank balance has to fund.',
      proof: [ { figure: '₹94,40,000 owed to suppliers', where: 'Creditors list (Excel) · sheet 31-Mar-2025 · total row 88' } ]
    },

    s_line_ladder: {
      type: 'ladder', branch: 'd1', width: 'full',
      title: 'Installation is the only line that loses money after its own costs',
      subtitle: 'FY2025 margin after direct costs and the costs we can trace to each line (delivery, installer travel, rework, line staff), as a share of that line\'s sales. Hatched = loss.',
      data: {
        rows: [
          { label: 'Industrial fasteners', display: '₹1,05,20,640 · 28.1%', pct: 28.1 },
          { label: 'Hand tools', display: '₹70,38,720 · 23.5%', pct: 23.5 },
          { label: 'Packaging supplies', display: '₹29,95,200 · 16.0%', pct: 16.0 },
          { label: 'Safety gear', display: '₹38,43,840 · 15.4%', pct: 15.4 },
          { label: 'Installation services', display: '−₹4,80,480 · −3.5%', pct: 3.5, negative: true }
        ]
      },
      finding: 'Four lines make money after their own costs; installation loses ₹4,80,480.',
      proof: [ { figure: '−₹4,80,480', where: 'Line costing workbook (Excel) · sheet FY2025 · installation, row 52' } ]
    },

    s_lines_table: {
      type: 'table', branch: 'd1', width: 'half',
      title: 'Margin by product line',
      subtitle: 'FY2025. Costs traced to the line = delivery, installer travel, rework and staff who work only on that line. Rows add to the totals.',
      data: {
        columns: ['Product line', 'Sales', 'Gross margin', 'Costs traced to the line', 'Margin after those costs'],
        rows: [
          ['Industrial fasteners', '₹3,74,40,000', '34.1%', '₹22,46,400', '₹1,05,20,640 (28.1%)'],
          ['Hand tools', '₹2,99,52,000', '29.0%', '₹16,47,360', '₹70,38,720 (23.5%)'],
          ['Safety gear', '₹2,49,60,000', '22.4%', '₹17,47,200', '₹38,43,840 (15.4%)'],
          ['Packaging supplies', '₹1,87,20,000', '25.0%', '₹16,84,800', '₹29,95,200 (16.0%)'],
          ['Installation services', '₹1,37,28,000', '18.0%', '₹29,51,520', '−₹4,80,480 (−3.5%)']
        ],
        total: ['All lines', '₹12,48,00,000', '27.4%', '₹1,02,77,280', '₹2,39,17,920 (19.2%)']
      },
      finding: 'Installation has the lowest gross margin (18.0%) and the highest traced costs (₹29,51,520).',
      proof: [ { figure: '₹1,02,77,280 traced', where: 'Line costing workbook (Excel) · sheet FY2025 · total row 60' } ]
    },

    s_install_bars: {
      type: 'bars', branch: 'd1', width: 'half',
      title: 'Installation lost money every quarter',
      subtitle: 'Installation services by quarter of FY2025 (₹). Solid: sales. Outline: direct costs plus costs traced to installation. Quarters add to ₹1,37,28,000 and ₹1,42,08,480.',
      data: {
        labels: ['Q1', 'Q2', 'Q3', 'Q4'],
        series: [
          { name: 'Sales', values: [3200000, 3350000, 3640000, 3538000], style: 'solid' },
          { name: 'Costs', values: [3264000, 3452000, 3792000, 3700480], style: 'outline' }
        ],
        unit: '₹', stacked: false
      },
      finding: 'Costs traced to installation are 21.5% of its sales, and the loss grew each quarter.',
      proof: [ { figure: '₹29,51,520 traced', where: 'Line costing workbook (Excel) · sheet FY2025 · installation, rows 44–51' } ]
    },

    s_install_note: {
      type: 'finding', branch: 'd3', width: 'half',
      title: 'What stopping installation would change',
      subtitle: 'Worked out from the line costing workbook and the sales register, FY2025.',
      data: {
        headline: 'Installation loses ₹4,80,480 a year, but 68% of its jobs bring a product order',
        body: 'Installation earned ₹1,37,28,000. After materials, installer pay, travel and rework it lost ₹4,80,480. Its price did not change while installer pay rose 8.0%. An 8.0% price rise at the same volume would add ₹10,98,240 and turn the loss into a profit of ₹6,17,760. Of 1,180 installation jobs, 802 came with a product order.'
      },
      finding: '802 of 1,180 installation jobs came with a product order, so stopping it puts other sales at risk.',
      proof: [ { figure: '802 of 1,180', where: 'Sales register (Excel) · sheet FY2025 · installation invoices matched to product invoices by order number' } ]
    }
  },

  questions: [
    {
      id: 'q1', question: 'Why did profit fall when sales grew?',
      answer: 'Margins shrank: supplier price rises were not passed on, discounts grew, and overheads rose faster than sales.',
      issue_tree: [
        { id: 'b1', label: 'Supplier price rises were not passed on', status: 'proved', figure: '−2.1 pts of margin' },
        { id: 'b2', label: 'Discounts got bigger', status: 'proved', figure: '−1.0 pt of margin' },
        { id: 'b3', label: 'More sales came from lower-margin lines', status: 'proved', figure: '−0.7 pt of margin' },
        { id: 'b4', label: 'Staff costs grew faster than sales', status: 'proved', figure: '+14.6% vs +9.5%' },
        { id: 'b5', label: 'Sales fell', status: 'disproved', figure: '+9.5% sales' }
      ],
      hero: 's_ladder',
      order: ['s_ladder', 's_monthly', 's_bridge', 's_gm_where', 's_price', 's_cost_lines'],
      kpis: ['revenue', 'gm', 'pbt', 'buffer'],
      solutions_panel: {
        bottom_line: 'Profit fell because we are not charging enough for what we sell, not because sales fell: fix prices and discounts first.',
        what_went_wrong: [
          { text: 'Gross margin fell', figure: '31.2% → 27.4% (−₹47,42,400)', tag: 'D' },
          { text: 'Supplier price rises not passed on', figure: '−₹26,20,800', tag: 'D' },
          { text: 'Staff costs grew faster than sales', figure: '+14.6% vs +9.5%', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Raise prices on safety gear and installation, where the gap is widest', owner: 'Owner', target: 'Gap under 3 points on both', by: '31 Dec 2026', strength: 'strong',
            why: 'Our costs rose 11.0% on safety gear and installer pay rose 8.0%, while our prices rose 2.5% and 0.0%.',
            proof: [ { figure: '+11.0% vs +2.5%', where: 'Purchase register and price list (Excel) · sheet FY2025 · safety gear rows 210–388' } ] },
          { rank: 2, text: 'Set a discount limit that needs the owner\'s approval above it', owner: 'Sales head', target: 'Win back the 1.0 point lost to discounts', by: '31 Mar 2027', strength: 'strong',
            why: 'Bigger discounts cost ₹12,48,000, a full 1.0 point of margin.',
            proof: [ { figure: '₹12,48,000', where: 'Sales register (Excel) · sheet FY2025 · column "discount", total row 9,602' } ] },
          { rank: 3, text: 'Re-price each product line in the same month a supplier raises prices', owner: 'Purchase head', target: 'Gross margin back to 31.2%', by: '30 Jun 2027', strength: 'moderate',
            why: 'Supplier price rises not passed on cost ₹26,20,800, the biggest single cause.',
            proof: [ { figure: '−₹26,20,800', where: 'Margin breakdown on this page · first row' } ] },
          { rank: 4, text: 'Hold staff numbers flat until gross margin recovers', owner: 'Owner', target: 'Staff costs no higher than 13.0% of sales', by: '31 Mar 2027', strength: 'weak',
            why: 'Staff costs grew 14.6% while sales grew 9.5%.',
            proof: [ { figure: '₹1,62,24,000 vs ₹1,41,60,000', where: 'Tally ledger group "Salaries and wages" (Excel) · FY2025 and FY2024 closing rows' } ] }
        ],
        turnaround: 'If prices catch up with costs [A] and discounts return to last year\'s level [A], gross margin recovers 3.1 points, worth about ₹38,68,800 a year [A], and profit before tax rises from ₹23,71,200 to about ₹62,40,000 [A].',
        verdict: 'The business is growing. It is not charging enough, and prices and discounts are the quickest fix.',
        only_if: [ 'Price changes stick with the top five customers', 'Discount limits are enforced', 'Supplier price rises are checked every month' ]
      },
      radar: [
        { headline: 'Cash covers only 12.5 days of payments', figure: '12.5 days', why: 'The median US small business holds about 27 days; a slow month could leave too little for wages and suppliers.', proof: [ { figure: '₹48,24,000 on 31 Mar 2025', where: 'Bank statement March 2025 (PDF) · page 4 · closing balance line' } ], next: 'Read the cash question.' },
        { headline: 'Money owed for more than 60 days', figure: '₹1,00,61,000', why: 'If you are registered as a micro or small enterprise, buyers must pay within 45 days or owe interest at three times the RBI bank rate (MSMED Act 2006, sections 15–16).', proof: [ { figure: '₹2,87,21,000 owed in total', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · total row 230' } ], next: 'Check your Udyam registration and send a formal reminder to the largest buyers.' }
      ],
      solutions: ['sol_pricewatch']
    },

    {
      id: 'q2', question: 'Why is cash always tight?',
      answer: 'Customers take 84 days to pay while we pay suppliers in 38, and profit is too thin to fill the gap; a new loan covered most of the shortfall.',
      issue_tree: [
        { id: 'c1', label: 'Customers pay slowly', status: 'proved', figure: '84 days (66 in FY2024)' },
        { id: 'c2', label: 'We pay suppliers much faster than customers pay us', status: 'proved', figure: '38 vs 84 days' },
        { id: 'c3', label: 'Profit is too thin to fund the gap', status: 'proved', figure: '1.9% before tax' },
        { id: 'c4', label: 'Owner drawings drain cash', status: 'cant_tell', figure: 'Drawings ledger not sent' }
      ],
      hero: 's_cash_ladder',
      order: ['s_cash_ladder', 's_cash_months', 's_cash', 's_ageing', 's_customers', 's_targets'],
      kpis: ['dso', 'dpo', 'buffer', 'pbt'],
      solutions_panel: {
        bottom_line: 'Cash is tight because ₹2,87,21,000 sits with customers for 84 days while suppliers are paid in 38.',
        what_went_wrong: [
          { text: 'Days to collect', figure: '84 days (66 in FY2024)', tag: 'D' },
          { text: 'Money owed for more than 60 days', figure: '₹1,00,61,000', tag: 'D' },
          { text: 'Cash short after paying everything, before the new loan', figure: '−₹88,56,000', tag: 'D' },
          { text: 'Cash buffer', figure: '12.5 days of payments', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Collect everything over 90 days, starting with the state utility', owner: 'Accounts head', target: 'Collect ₹22,65,500 (half of ₹45,31,000)', by: '31 Dec 2026', strength: 'strong',
            why: '₹45,31,000 is more than 90 days old, and the state utility alone owes ₹14,80,000 of it.',
            proof: [ { figure: '₹45,31,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · column 90+, total row 230' }, { figure: '₹14,80,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · state utility, column 90+' } ] },
          { rank: 2, text: 'Put a payment link on every invoice and send reminders before the due date', owner: 'Accounts head', target: 'Days to collect down from 84 to 66', by: '31 Mar 2027', strength: 'strong',
            why: 'Days to collect rose from 66 to 84 in a year, and more than a third of the money owed is over 60 days old.',
            proof: [ { figure: '84 days', where: 'Debtors ageing ₹2,87,21,000 ÷ revenue ₹12,48,00,000 × 365' } ] },
          { rank: 3, text: 'Agree written 45-day terms with the auto parts maker', owner: 'Owner', target: 'Their days to collect under 60', by: '31 Mar 2027', strength: 'moderate',
            why: 'They bring 22.0% of sales, owe ₹84,00,000 and take 111.7 days to pay.',
            proof: [ { figure: '₹84,00,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · auto parts maker, total' } ] },
          { rank: 4, text: 'Agree 45-day terms with the two biggest suppliers', owner: 'Purchase head', target: 'Days to pay suppliers from 38 to 45', by: '30 Jun 2027', strength: 'weak',
            why: 'We pay suppliers in 38 days but collect in 84.',
            proof: [ { figure: '₹94,40,000 owed to suppliers', where: 'Creditors list (Excel) · sheet 31-Mar-2025 · total row 88' } ] }
        ],
        turnaround: 'Getting days to collect from 84 to 66 [A] frees about ₹61,54,520 of cash [A] and would lift the bank balance from ₹48,24,000 to about ₹1,09,78,520 [A]. Collecting half the money over 90 days is part of that, not extra.',
        verdict: 'This is mostly a collections problem. Fix collections first; a bigger loan would only hide it.',
        only_if: [ 'Overdue customers are called every week', 'Every invoice carries a payment link', 'The biggest customer agrees to written terms' ]
      },
      radar: [
        { headline: 'Gross margin fell 3.8 points in a year', figure: '27.4%', why: 'Thinner margins leave less cash from every sale, whatever happens to collections.', proof: [ { figure: '31.2% → 27.4%', where: 'Tally trading account (Excel) · FY2024 and FY2025 gross profit rows' } ], next: 'Read the profit question.' },
        { headline: 'The last three months lost money', figure: '−₹2,20,800', why: 'Profit has shrunk every month; losses drain cash too.', proof: [ { figure: '−₹1,36,800 in March', where: 'Monthly profit and loss (Excel) · sheet FY2025 · March column' } ], next: 'Read the profit question.' }
      ],
      solutions: ['sol_collect']
    },

    {
      id: 'q3', question: 'Should we stop offering installation services?',
      answer: 'Not yet: installation loses ₹4,80,480 a year after its own costs, but 68% of its jobs bring a product order, and an 8.0% price rise would turn it into a profit.',
      issue_tree: [
        { id: 'd1', label: 'Installation loses money after its own costs', status: 'proved', figure: '−₹4,80,480 (−3.5%)' },
        { id: 'd2', label: 'Its price has not kept up with installer pay', status: 'proved', figure: '0.0% vs +8.0%' },
        { id: 'd3', label: 'Installation customers also buy our products', status: 'proved', figure: '802 of 1,180 jobs' },
        { id: 'd4', label: 'Customers would stay if we stopped installing', status: 'cant_tell', figure: 'Not testable from these records' }
      ],
      module_branches: { s_install_bars: 'd2', s_monthly: null, s_customers: null },
      hero: 's_line_ladder',
      order: ['s_line_ladder', 's_lines_table', 's_install_bars', 's_install_note', 's_monthly', 's_customers'],
      kpis: ['gm', 'pbt', 'revenue', 'buffer'],
      solutions_panel: {
        bottom_line: 'Keep installation for now, but raise its price and cut installer travel, then decide again in six months.',
        what_went_wrong: [
          { text: 'Installation margin after its own costs', figure: '−₹4,80,480 (−3.5%)', tag: 'D' },
          { text: 'Installer pay rise not passed on', figure: '+8.0% pay, 0.0% price', tag: 'D' },
          { text: 'Costs traced to installation', figure: '21.5% of its sales', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Raise installation prices by 8.0%, in line with installer pay', owner: 'Owner', target: 'Installation margin of at least ₹6,17,760 a year', by: '31 Dec 2026', strength: 'strong',
            why: 'Installer pay rose 8.0% and our installation price did not move; at the same volume an 8.0% rise adds ₹10,98,240.',
            proof: [ { figure: '+8.0% vs 0.0%', where: 'Price table on the profit question · installation row' } ] },
          { rank: 2, text: 'Group installation jobs by area to cut travel and repeat visits', owner: 'Installation supervisor', target: 'Traced costs below 18% of installation sales', by: '31 Mar 2027', strength: 'moderate',
            why: 'Costs traced to installation are 21.5% of its sales, the highest of any line.',
            proof: [ { figure: '₹29,51,520', where: 'Line costing workbook (Excel) · sheet FY2025 · installation, rows 44–51' } ] },
          { rank: 3, text: 'Charge a higher price for installation jobs that come without a product order', owner: 'Sales head', target: 'Stand-alone jobs priced to cover their costs', by: '30 Jun 2027', strength: 'moderate',
            why: '802 of 1,180 installation jobs came with a product order; the stand-alone jobs carry the loss without bringing other sales.',
            proof: [ { figure: '802 of 1,180', where: 'Sales register (Excel) · sheet FY2025 · installation invoices matched by order number' } ] },
          { rank: 4, text: 'Decide again after six months at the new prices', owner: 'Owner', target: 'A keep-or-stop decision on two quarters of new data', by: '30 Jun 2027', strength: 'weak',
            why: 'Whether customers would stay if we stopped installing cannot be tested from these records.',
            proof: [ { figure: '802 linked jobs', where: 'Sales register (Excel) · sheet FY2025' } ] }
        ],
        turnaround: 'An 8.0% price rise at the same volume [A] turns installation from −₹4,80,480 to about ₹6,17,760 a year [A]. Stopping it would remove the ₹4,80,480 loss [A] but puts at risk product sales linked to 802 jobs, which these records cannot value [A].',
        verdict: 'Fix the price before deciding to stop. Stopping now risks product sales to remove a small loss.',
        only_if: [ 'Customers accept the new installation price', 'Travel costs fall with area-based scheduling', 'The decision is reviewed with six months of new data' ]
      },
      radar: [
        { headline: 'Cash covers only 12.5 days of payments', figure: '12.5 days', why: 'Any change that loses product sales would squeeze cash further.', proof: [ { figure: '₹48,24,000', where: 'Bank statement March 2025 (PDF) · page 4' } ], next: 'Read the cash question.' },
        { headline: 'One customer brings 22.0% of sales', figure: '22.0%', why: 'If the auto parts maker uses our installers, any change to installation should be agreed with them first.', proof: [ { figure: '₹2,74,56,000', where: 'Sales register (Excel) · sheet FY2025 · subtotal row 2,118' } ], next: 'Check which installation jobs were for the top five customers.' },
        { headline: 'The last three months lost money', figure: '−₹2,20,800', why: 'Profit has shrunk every month.', proof: [ { figure: '−₹1,36,800 in March', where: 'Monthly profit and loss (Excel) · sheet FY2025 · March column' } ], next: 'Read the profit question.' }
      ],
      solutions: ['sol_pricewatch']
    }
  ],

  solutions: {
    sol_pricewatch: {
      problem: 'Supplier prices and installer pay rise, our selling prices stay the same, and nobody notices until the year-end accounts',
      tab: 'Cost rises not passed on',
      name: 'Cost and price watch',
      kinds: ['software', 'ai_assistant', 'connection', 'automation'],
      strength: 'weak',
      why_it_keeps_happening: {
        text: 'Purchase bills are entered after the goods arrive, and selling prices come from a price list updated once a year. Nobody compares the two, so a supplier price rise eats the margin for months before anyone sees it.',
        proof: [ { figure: '−₹26,20,800', where: 'Margin breakdown on the profit question · supplier price rises not passed on' }, { figure: '+11.0% cost vs +2.5% price', where: 'Purchase register and price list (Excel) · sheet FY2025 · safety gear' } ]
      },
      cost_of_waiting: { text: 'Supplier price rises not passed on cost ₹26,20,800 of gross profit in FY2025, and bigger discounts another ₹12,48,000. Another 12 months like this costs at least ₹38,68,800.', figure: '₹38,68,800', tag: 'D', basis: '12 months at FY2025 sales and FY2025 margin gaps' },
      without_software: [
        'Each month, list every supplier price rise above 3% and the products it affects.',
        'Update the price list the same month, starting with the largest customers.',
        'Ask for the owner\'s approval on any discount above an agreed limit.'
      ],
      what_it_does: [
        'Reads every purchase bill from your accounting software and spots supplier price rises the day they arrive.',
        'Lists the products and customers still sold at prices set before the rise, with the margin each now earns.',
        'Drafts the price update and the customer letter for the owner to approve.',
        'Flags any order with a discount above your limit before it is confirmed.',
        'Watches installer pay too, and lists services still priced from old pay rates.'
      ],
      before: 'Before: a supplier price rise shows up as a lower margin in the year-end accounts.',
      after: 'After: the day a bill arrives with a higher price, the owner gets a note listing the products affected and a drafted price update.',
      change_mind: 'If customers move to other sellers when prices rise, less margin would come back; watch the order count of the top 20 customers for two months after each change.',
      projection: {
        baseline: {
          revenue: { label: 'Revenue (FY2025)', value: 124800000, display: '₹12,48,00,000', tag: 'V' },
          gm: { label: 'Gross margin (FY2025)', value: 27.4, display: '27.4%', tag: 'D' },
          price_gap: { label: 'Margin lost to supplier price rises not passed on (FY2025)', value: 2620800, display: '₹26,20,800', tag: 'D' },
          price_share: { label: 'Share of the margin won back that comes from price updates (the rest from discount limits)', value: 60, display: '60%', tag: 'A' },
          purchase_hours: { label: 'Purchase and accounts hours a month spent checking bills and updating prices', value: 80, display: '80 hours', tag: 'A' },
          hours_saved_pct: { label: 'Share of those hours the watch saves', value: 50, display: '50%', tag: 'A' },
          fte_hours: { label: 'Working hours per person per month (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Margin won back', min: 0.5, max: 3.0, step: 0.5, default: 1.0, unit: 'pts', source: 'Our assumption: change it to your own. We found no outside study of how much margin a cost and price watch wins back. The top of the range is capped at 3.0 points because this business lost 3.1 points in FY2025 to supplier price rises not passed on (2.1) and bigger discounts (1.0), from your own verified records. Range 0.5–3.0 points.' },
          { id: 'adoption', label: 'Share of product lines watched', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 6–8 weeks to go live, so 2 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 0.5, adoption: 75, months: 3 },
          expected: { effect: 1.0, adoption: 75, months: 2 },
          ambitious: { effect: 2.0, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Gross margin', before: 'b.gm', after: 'b.gm + l.effect*l.adoption/100', format: 'pct1' },
          { id: 'gain', label: 'Extra profit per year', formula: 'b.revenue*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year (from price updates only)', formula: 'o.gain*b.price_share/100', format: 'money' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.purchase_hours*b.hours_saved_pct/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'At most 3.0 points can come back: the 3.1 points lost in FY2025 to price rises not passed on and bigger discounts', source: 'Tivor assumption (A), from your own FY2025 margin breakdown on this dashboard' },
          { text: 'Rising costs are the most common financial challenge for small employers (75%)', source: 'Coleman Report on the Federal Reserve Small Business Credit Survey, 21 Apr 2025, https://colemanreport.com/33-of-small-businesses-say-paying-debt-is-a-challenge-51-concerned-about-uneven-cash-flow/' },
          { text: 'Customers keep buying at the updated prices (same volume)', source: 'Tivor assumption (A); test it on the top 20 customers first' },
          { text: 'Price updates give 60% of the margin won back; discount limits give the rest', source: 'Tivor assumption (A)' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 700000, cost_high: 1000000,
        cost_display: '₹7,00,000–₹10,00,000 (sample) [est]', running_monthly: 9000, running_display: '₹9,000 a month (sample) [est]', weeks: '6–8 weeks',
        includes: [ 'Connection to your accounting software (Tally, Zoho Books or QuickBooks)', 'Daily check of every purchase bill against the last price', 'List of products and customers on old prices, with drafted updates', 'Discount-limit check on new orders', 'Monthly margin report by product line' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You\'re free to use any provider.',
      cta: 'Request a quote'
    },

    sol_collect: {
      problem: 'Customers take 84 days to pay and nobody chases them until cash runs short',
      tab: 'Customers pay slowly',
      name: 'Collections assistant',
      kinds: ['connection', 'automation', 'ai_assistant', 'software'],
      strength: 'strong',
      why_it_keeps_happening: {
        text: 'Invoices go out by email with no payment link, reminders depend on who remembers, and nobody sees the list of who owes what until month end. The biggest customers often pay last and are chased least.',
        proof: [ { figure: '84 days to collect', where: 'Debtors ageing ₹2,87,21,000 ÷ revenue ₹12,48,00,000 × 365' }, { figure: '₹1,00,61,000 over 60 days', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · columns 61–90 and 90+' } ]
      },
      cost_of_waiting: { text: 'Customers took 18 days longer to pay this year (84 against 66), which keeps about ₹61,54,520 of cash with them. That gap is funded by the overdraft, so another year like this costs about ₹6,76,997 in interest, before any bad debts like the ₹14,97,600 written off in FY2025.', figure: '₹6,76,997', tag: 'D', basis: '18 extra days of FY2025 sales (84 days against 66) = ₹61,54,520, × 11% overdraft interest' },
      without_software: [
        'Print your bank\'s UPI or payment link on every invoice.',
        'Every Monday, call each customer with a bill older than 45 days, biggest first.',
        'Send a polite reminder three days before each due date.'
      ],
      what_it_does: [
        'Connects to your accounting software (Tally, Zoho Books or QuickBooks) and to your bank.',
        'Sends each invoice with a payment link, and friendly reminders before and after the due date.',
        'Marks payments as received the moment they reach the bank.',
        'Each morning, gives the accounts head a short call list, biggest and oldest first, with a drafted message for each.'
      ],
      before: 'Before: invoices go out with no payment link, reminders depend on who remembers, and customers take 84 days.',
      after: 'After: every invoice has a payment link, reminders go out on time, and the accounts head starts each day with a short call list.',
      change_mind: 'If the slow payers are a few large customers who pay on their own fixed cycle whatever we send, reminders help less and written terms matter more.',
      projection: {
        baseline: {
          revenue: { label: 'Revenue (FY2025)', value: 124800000, display: '₹12,48,00,000', tag: 'V' },
          dso: { label: 'Days to collect (FY2025)', value: 84, display: '84 days', tag: 'D' },
          bad_debts: { label: 'Bad debts written off (FY2025)', value: 1497600, display: '₹14,97,600', tag: 'V' },
          bad_debt_cut: { label: 'Share of bad debts avoided by earlier follow-up', value: 25, display: '25%', tag: 'A' },
          rate: { label: 'Interest rate on the bank overdraft', value: 11, display: '11% a year', tag: 'A' },
          collect_hours: { label: 'Accounts hours a month spent on reminders and calls', value: 120, display: '120 hours', tag: 'A' },
          hours_saved_pct: { label: 'Share of those hours the assistant saves', value: 50, display: '50%', tag: 'A' },
          fte_hours: { label: 'Working hours per person per month (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Days cut from days to collect', min: 5, max: 20, step: 1, default: 10, unit: 'days', source: 'Atradius (2024 US survey): overdue B2B invoices are paid about 20 days late on average, and paperwork and process problems are the most common cause, so 20 days is the most faster follow-up can win. Xero says invoices with online payment are paid up to twice as fast (seller\'s own claim). Range 5–20 days.' },
          { id: 'adoption', label: 'Share of customers on reminders and payment links', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 1, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 4–6 weeks to go live, so 1–2 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 5, adoption: 50, months: 3 },
          expected: { effect: 10, adoption: 75, months: 2 },
          ambitious: { effect: 15, adoption: 100, months: 1 }
        },
        outputs: [
          { id: 'problem', label: 'Days to collect', before: 'b.dso', after: 'b.dso - l.effect*l.adoption/100', format: 'number' },
          { id: 'gain', label: 'Extra profit per year (interest saved plus bad debts avoided)', formula: 'b.revenue/365*l.effect*l.adoption/100*b.rate/100 + b.bad_debts*b.bad_debt_cut/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year (none: customers pay sooner, sales stay the same)', formula: '0', format: 'money', note: 'No revenue is counted: customers buy the same, they only pay sooner. The cash comes in sooner once; it is not counted as profit.' },
          { id: 'hours', label: 'Accounts hours freed per month', formula: 'b.collect_hours*b.hours_saved_pct/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Overdue B2B invoices are paid about 20 days late; paperwork and process problems are the top cause', source: 'Atradius, "B2B payment practices trends, United States 2024", https://atradius.us/knowledge-and-research/reports/b2b-payment-practices-trends-united-states-2024' },
          { text: 'Invoices with online payment are paid up to twice as fast', source: 'Xero, "Small business insights: late payment results", 3 Mar 2026, https://blog.xero.com/data-insights/small-business-insights-data-late-payment-results/ (seller\'s own claim)' },
          { text: '56% of US small businesses are owed money on unpaid invoices, and nearly 1 in 10 invoices is more than 30 days overdue', source: 'QuickBooks, "2025 Small Business Late Payments Report", https://quickbooks.intuit.com/r/small-business-data/small-business-late-payments-report-2025/ (seller\'s own survey)' },
          { text: 'Cash freed reduces the overdraft at 11% a year; earlier follow-up avoids a quarter of bad debts', source: 'Tivor assumption (A); check the rate against your bank sanction letter' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 450000, cost_high: 650000,
        cost_display: '₹4,50,000–₹6,50,000 (sample) [est]', running_monthly: 6000, running_display: '₹6,000 a month (sample) [est]', weeks: '4–6 weeks',
        includes: [ 'Connection to your accounting software and bank', 'Payment link on every invoice', 'Reminders before and after the due date', 'Morning call list with drafted messages', 'Training for the accounts team' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You\'re free to use any provider.',
      cta: 'Request a quote'
    }
  },

  caveats: [
    'Sample data: every name and number on this page is made up to show the layout.',
    'Bank figures include GST; profit figures exclude it, so money in from customers and revenue differ.',
    'Costs traced to each product line come from the line costing workbook; shared costs such as rent and the owner\'s time are not split, so line margins add to more than profit before tax.',
    'The 27-day cash buffer mark is a US figure (JPMorgan Chase Institute) used for reference; no Indian figure of the same kind was found.',
    'Owner drawings were not sent, so their effect on cash is not shown.',
    'This is not an audit.'
  ],

  research: { sources: [
    { title: 'Atradius, B2B payment practices trends, United States 2024', url: 'https://atradius.us/knowledge-and-research/reports/b2b-payment-practices-trends-united-states-2024' },
    { title: 'QuickBooks, 2025 Small Business Late Payments Report (US)', url: 'https://quickbooks.intuit.com/r/small-business-data/small-business-late-payments-report-2025/' },
    { title: 'Xero, small business insights: late payment results (3 Mar 2026)', url: 'https://blog.xero.com/data-insights/small-business-insights-data-late-payment-results/' },
    { title: 'JPMorgan Chase Institute, Cash is King: flows, balances and buffer days', url: 'https://www.JPMORGANCHASE.com/content/dam/jpmc/jpmorgan-chase-and-co/institute/pdf/jpmc-institute-small-business-report-exec-summary.pdf' },
    { title: 'Coleman Report on the Federal Reserve Small Business Credit Survey (21 Apr 2025)', url: 'https://colemanreport.com/33-of-small-businesses-say-paying-debt-is-a-challenge-51-concerned-about-uneven-cash-flow/' },
    { title: 'Tally Solutions, MSME (Udyam) payment rules', url: 'https://tallysolutions.com/gst/udyam-payment-rules/' },
    { title: 'Fathom, management reporting product page', url: 'https://www.fathomhq.com/' }
  ] }
});
