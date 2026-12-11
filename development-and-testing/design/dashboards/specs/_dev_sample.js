/* Development sample: uses EVERY module type. Made-up business and figures.
   Excluded from the gallery. Open: dashboard.html?i=_dev_sample
   All figures are in rupees and exclude GST. Ties checked by tools/validate.js:
   - money basics: 42,60,000 + 8,12,40,000 − 8,31,90,000 = 23,10,000
   - profit bridge: 114.0 + 12.0 − 33.6 − 8.4 = 84.0 (₹ lakh)
   - profit to cash: 84.0 − 55.5 − 24.9 − 36.0 − 15.0 + 27.9 = −19.5 (₹ lakh)
   - money flow: 784.5 + 27.9 + 19.5 = 831.9 = sum of the 7 uses (₹ lakh)
   - ageing: 108.0 + 43.0 + 14.5 + 4.5 = 170.0 (₹ lakh)
   - customer profit: 46 + 31.5 + 18.5 + 9 − 8 − 13 = 84.0 (₹ lakh)
   - product lines: monthly values add to each line's total and to monthly sales */
PGD.add({
  id: '_dev_sample',
  label: 'Development sample (every section type)',
  dev: true,
  client: { name: 'Sample Kitchenware Pvt Ltd', country: 'IN', currency: 'INR', locale: 'en-IN' },
  period: { current: 'FY 2025-26', options: ['FY 2023-24', 'FY 2024-25', 'FY 2025-26', 'Q1 FY 2026-27 (partial)', '3 years'] },
  trust: 'single',
  generated: '2 Oct 2026',
  playbook: '#',
  layout: 'classic',
  motif: { pattern: 'dots-dense', glyph: 'gear' },
  vocabulary: { unit: 'piece', units: 'pieces' },

  kpis: [
    { id: 'k_revenue', label: 'Sales (invoiced)', value: '₹8,40,00,000', tag: 'V', definition: 'All sales invoices, FY 2025-26', delta: '+10.5% vs FY 2024-25' },
    { id: 'k_op_margin', label: 'Operating margin', value: '10.0%', tag: 'D', definition: 'Operating profit ÷ sales', delta: '−5.0 pts vs FY 2024-25' },
    { id: 'k_steel_pct', label: 'Steel as % of sales', value: '55.0%', tag: 'D', definition: 'Steel bought ÷ sales', delta: '+4.0 pts vs FY 2024-25' },
    { id: 'k_rev_per_piece', label: 'Sales per piece', value: '₹200', tag: 'D', definition: 'Sales ÷ pieces invoiced', delta: '+5.3% vs ₹190' },
    { id: 'k_steel_per_piece', label: 'Steel per piece', value: '₹110', tag: 'D', definition: 'Steel bought ÷ pieces invoiced', delta: '+13.5% vs ₹96.9' },
    { id: 'k_after_interest', label: 'Profit after interest', value: '₹48,00,000', tag: 'D', definition: 'Operating profit minus loan interest', delta: '−₹36,00,000 vs FY 2024-25' },
    { id: 'k_debtor_days', label: 'Days to get paid', value: '74 days', tag: 'D', definition: 'Money owed by customers ÷ sales per day', delta: '+19 days vs FY 2024-25' },
    { id: 'k_cash_close', label: 'Cash in bank, 31 Mar 2026', value: '₹23,10,000', tag: 'V', definition: 'Closing balance on the bank statement', delta: '−₹19,50,000 in the year' },
    { id: 'k_overdue60', label: 'Owed over 60 days', value: '₹36,00,000', tag: 'D', definition: 'Customer money more than 60 days past due', delta: '21% of all money owed' },
    { id: 'k_stock', label: 'Stock on hand', value: '₹1,22,90,000', tag: 'V', definition: 'Closing stock, stock statement 31 Mar 2026', delta: '+₹24,90,000 in the year' },
    { id: 'k_losing_groups', label: 'Customer groups losing money', value: '2 of 6', tag: 'D', definition: 'Profit after serving costs below zero', delta: 'Retail chains A and C' },
    { id: 'k_below_cost', label: 'Product lines below cost', value: '2 of 8', tag: 'D', definition: 'Price per piece below full cost per piece', delta: 'Cutlery sets, steel bottles' },
    { id: 'k_repeat', label: 'Shops still ordering', value: '51%', tag: 'D', definition: 'Shops that started Jul–Sep 2025, two quarters later', delta: '−12 pts vs shops from Apr–Jun 2024' },
    { id: 'k_units', label: 'Pieces sold', value: '4,20,000', tag: 'V', definition: 'Pieces on sales invoices', delta: '+5.0% vs FY 2024-25' },
    { id: 'k_top_customer', label: 'Biggest customer share', value: '21%', tag: 'D', definition: 'Retail chain A sales ÷ all sales', delta: '₹1,80,00,000 of sales' },
    { id: 'k_repeat_target', label: 'Repeat rate target', value: '60%', tag: 'A', definition: 'Our assumed target for shops still ordering after two quarters', delta: 'Set for this sample' }
  ],

  basics: { opening: '₹42,60,000', money_in: '₹8,12,40,000', money_out: '₹8,31,90,000', closing: '₹23,10,000', tag: 'V', label: 'Bank account, FY 2025-26' },

  sections: {
    s_bridge: {
      type: 'waterfall', tag: 'D', title: 'Why operating profit fell by ₹30.0 L', width: 'full', branch: 'b1',
      subtitle: 'Operating profit = sales minus steel, wages, freight and selling, and overheads. ₹ lakh. Steps add up to the end bar.',
      data: { unit: '₹ L', steps: [
        { label: 'FY 2024-25 operating profit', value: 114.0, display: '₹114.0 L', kind: 'start' },
        { label: 'More sales at last year’s margin', value: 12.0, display: '+₹12.0 L', kind: 'up' },
        { label: 'Steel rose faster than prices', value: -33.6, display: '−₹33.6 L', kind: 'down' },
        { label: 'Freight and selling rose', value: -8.4, display: '−₹8.4 L', kind: 'down' },
        { label: 'FY 2025-26 operating profit', value: 84.0, display: '₹84.0 L', kind: 'end' } ] },
      finding: 'Sales growth added ₹12.0 L, but steel took ₹33.6 L: steel rose from 51% to 55% of sales.',
      proof: [ { figure: '₹4,62,00,000', where: 'Purchase register FY26.xlsx · sheet Summary · cell F14' },
               { figure: '₹8,40,00,000', where: 'Sales register FY26.xlsx · sheet Summary · cell D9' } ]
    },
    s_steel_line: {
      type: 'line', tag: 'D', title: 'Steel rate vs our prices', width: 'half', branch: 'b1',
      subtitle: 'Index, April 2025 = 100. Steel: average rate per kg on supplier bills. Prices: average price per piece on invoices.',
      data: { unit: 'index', labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [ { name: 'Steel rate', values: [100, 101, 103, 104, 106, 108, 109, 111, 113, 114, 116, 118], style: 'solid' },
                  { name: 'Our prices', values: [100, 100, 100, 102, 102, 102, 104, 104, 104, 105, 106, 106], style: 'dashed' } ] },
      finding: 'Steel rose 18% in the year; our prices rose 6%, and only once a quarter.',
      proof: [ { figure: '118', where: 'Purchase register FY26.xlsx · sheet Steel rate · cell M4', tag: 'D' } ]
    },
    s_monthly: {
      type: 'bars', title: 'Monthly sales vs operating spend', width: 'half', branch: 'b3',
      subtitle: 'Sales = invoices raised in the month. Operating spend = steel, wages, freight and selling, and overheads. ₹ lakh.',
      data: { unit: '₹ L', labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [ { name: 'Sales (invoiced)', values: [62, 64, 66, 68, 70, 74, 78, 76, 70, 68, 70, 74], style: 'solid' },
                  { name: 'Operating spend', values: [57, 58, 59, 61, 63, 66, 70, 68, 63, 62, 63, 66], style: 'outline' } ] },
      finding: 'Sales grew in most months. Sales did not fall: the gap to spend narrowed instead.',
      proof: [ { figure: '₹8,40,00,000', where: 'Sales register FY26.xlsx · sheet Months · row 14' }, { figure: '₹7,56,00,000', where: 'Worked out by code: steel + wages + freight + overheads', tag: 'D' } ]
    },
    s_cost_area: {
      type: 'area', title: 'Where the spending went, by quarter', width: 'half', branch: 'b1',
      subtitle: 'Operating spend split into four groups, ₹ lakh per quarter. Bands stack to the total spend.',
      data: { unit: '₹ L', labels: ['Apr–Jun', 'Jul–Sep', 'Oct–Dec', 'Jan–Mar'],
        series: [ { name: 'Steel', values: [103.0, 115.6, 125.0, 118.4] },
                  { name: 'Wages', values: [31.5, 31.5, 31.5, 31.5] },
                  { name: 'Freight and selling', values: [17.4, 18.9, 20.1, 19.2] },
                  { name: 'Overheads', values: [22.1, 24.0, 24.4, 21.9] } ] },
      finding: 'Steel is the band that grew: from ₹103.0 L in Apr–Jun to ₹125.0 L in Oct–Dec.',
      proof: [ { figure: '₹4,62,00,000', where: 'Purchase register FY26.xlsx · sheet Summary · cell F14' } ]
    },
    s_ladder: {
      type: 'ladder', tag: 'D', title: 'Margin ladder, FY 2025-26', width: 'half', branch: 'b1',
      subtitle: 'Each step takes one cost away from sales. Bars are to scale; per piece = amount ÷ 4,20,000 pieces.',
      data: { rows: [
        { label: 'Sales', display: '₹8,40,00,000', pct: 100, per_unit: '₹200' },
        { label: 'After steel', display: '₹3,78,00,000', pct: 45.0, per_unit: '₹90' },
        { label: 'After wages', display: '₹2,52,00,000', pct: 30.0, per_unit: '₹60' },
        { label: 'After freight and selling', display: '₹1,76,40,000', pct: 21.0, per_unit: '₹42' },
        { label: 'Operating profit', display: '₹84,00,000', pct: 10.0, per_unit: '₹20' },
        { label: 'After interest', display: '₹48,00,000', pct: 5.7, per_unit: '₹11.4' } ] },
      finding: 'Out of every ₹200 piece, ₹110 goes on steel and ₹11.4 is left after interest.',
      proof: [ { figure: '₹48,00,000', where: 'Worked out by code: operating profit − interest', tag: 'D' } ]
    },
    s_bullet: {
      type: 'bullet', tag: 'D', title: 'Cost per piece vs target', width: 'half', branch: 'b2',
      subtitle: 'Target = last year’s share of the ₹200 price. Bar = actual cost per piece in FY 2025-26.',
      data: { rows: [
        { label: 'Steel', actual: 110, target: 102, max: 140, display: '₹110', target_display: '₹102', better: 'lower' },
        { label: 'Wages', actual: 30, target: 30, max: 40, display: '₹30', target_display: '₹30', better: 'lower' },
        { label: 'Freight and selling', actual: 18, target: 16, max: 25, display: '₹18', target_display: '₹16', better: 'lower' },
        { label: 'Overheads', actual: 22, target: 22, max: 30, display: '₹22', target_display: '₹22', better: 'lower' } ] },
      finding: 'Freight and selling is ₹2 a piece over target; wages and overheads are on target.',
      proof: [ { figure: '₹75,60,000', where: 'Expense ledger FY26.xlsx · sheet Freight · total row' } ]
    },
    s_waste_note: {
      type: 'finding', title: 'Steel waste: we can’t tell yet', width: 'half', branch: 'b4',
      data: { headline: 'There are no scrap or weighing records, so waste can’t be measured from these files.',
        body: 'If waste rose from 3% to 5% of steel bought, that alone would cost [[A:₹9,24,000]] a year. Weighing scrap for 30 days would settle it.' },
      finding: 'This branch stays open until scrap is weighed.',
      proof: [ { figure: 'No scrap register', where: 'Files received: no scrap register or weighbridge slips' } ]
    },
    s_order_cash: {
      type: 'timeline', tag: 'D', title: 'From order to money in, by customer group', width: 'full', branch: 'b1',
      subtitle: 'Weeks from order. Solid = making and dispatch. Outline = within agreed credit days. Patterned = paid late.',
      data: { axis: ['W1', 'W2', 'W3', 'W4', 'W5', 'W6', 'W7', 'W8', 'W9', 'W10', 'W11', 'W12', 'W13', 'W14', 'W15', 'W16'],
        axis_label: 'Average days, FY 2025-26, from order dates, invoices and bank receipts.',
        items: [
          { label: 'Retail chains', note: '112 days from order to money', segments: [
            { from: 0, to: 1.43, label: 'Making and dispatch', style: 'solid' },
            { from: 1.43, to: 7.86, label: 'Within credit days', style: 'outline', display: '45 days' },
            { from: 7.86, to: 16, label: 'Paid late', style: 'hatched', display: '57 days late' } ] },
          { label: 'Distributors', note: '77 days from order to money', segments: [
            { from: 0, to: 1.0, label: 'Making and dispatch', style: 'solid' },
            { from: 1.0, to: 5.29, label: 'Within credit days', style: 'outline', display: '30 days' },
            { from: 5.29, to: 11.0, label: 'Paid late', style: 'hatched', display: '40 days late' } ] },
          { label: 'Online marketplace', note: '17 days from order to money', segments: [
            { from: 0, to: 0.43, label: 'Making and dispatch', style: 'solid' },
            { from: 0.43, to: 2.43, label: 'Within credit days', style: 'outline', display: '14 days' } ] },
          { label: 'Own shop', note: 'Paid the same day', segments: [
            { from: 0, to: 0.14, label: 'Making and dispatch', style: 'solid' } ] } ] },
      finding: 'Retail chains take 112 days from order to money, 57 of them past the agreed date.',
      proof: [ { figure: '57 days', where: 'Worked out by code: bank receipt date − invoice due date, retail chains', tag: 'D' } ]
    },
    s_ageing: {
      type: 'stacked_bar', title: 'Who owes us money, and how late', width: 'half', branch: 'b1',
      subtitle: 'Money owed by customers on 31 Mar 2026, by days past the due date. ₹ lakh. Each bar adds to its total.',
      data: { unit: '₹ L', categories: ['Retail chains', 'Distributors', 'Online marketplace', 'Own shop and others'],
        buckets: ['Not due yet', '1–30 days late', '31–60 days late', 'Over 60 days late'],
        values: [ [38.0, 22.0, 18.0, 30.0], [16.0, 12.0, 9.0, 6.0], [12.5, 2.0, 0, 0], [3.0, 1.0, 0.5, 0] ],
        totals: [108.0, 43.0, 14.5, 4.5], totals_display: ['₹1,08,00,000', '₹43,00,000', '₹14,50,000', '₹4,50,000'],
        total: { value: 170.0, display: '₹1,70,00,000' },
        total_label: 'Owed by customers on 31 Mar 2026: [[V:₹1,70,00,000]]' },
      finding: 'Retail chains owe ₹30.0 L that is more than 60 days late: 83% of all money that late.',
      proof: [ { figure: '₹1,70,00,000', where: 'Customer ageing 31 Mar 2026.xlsx · sheet Ageing · total row',
        snip: { title: 'Customer ageing 31 Mar 2026.xlsx · sheet Ageing', lines: [
          'Group | Not due | 1–30 | 31–60 | Over 60 | Total',
          'Retail chains | 38,00,000 | 22,00,000 | 18,00,000 | 30,00,000 | 1,08,00,000',
          'Distributors | 16,00,000 | 12,00,000 | 9,00,000 | 6,00,000 | 43,00,000',
          'Online marketplace | 12,50,000 | 2,00,000 | 0 | 0 | 14,50,000',
          'Own shop and others | 3,00,000 | 1,00,000 | 50,000 | 0 | 4,50,000',
          'Total | 69,50,000 | 37,00,000 | 27,50,000 | 36,00,000 | 1,70,00,000' ], hi: 5 } } ]
    },
    s_profit_cash: {
      type: 'equation', title: 'From profit to cash', width: 'full', branch: 'b2',
      subtitle: 'How ₹84,00,000 of operating profit became a ₹19,50,000 fall in the bank balance.',
      data: { terms: [
        { label: 'Operating profit', display: '₹84,00,000', tag: 'D' },
        { label: 'More owed by customers', display: '₹55,50,000', op: '−', tag: 'D' },
        { label: 'Extra stock', display: '₹24,90,000', op: '−', tag: 'V' },
        { label: 'Loan interest', display: '₹36,00,000', op: '−', tag: 'V' },
        { label: 'Loan repayments', display: '₹15,00,000', op: '−', tag: 'V' },
        { label: 'New loans', display: '₹27,90,000', op: '+', tag: 'V' },
        { label: 'Change in bank balance', display: '−₹19,50,000', op: '=', tag: 'D' } ],
        chip: 'matches the bank statement: ₹42,60,000 to ₹23,10,000' },
      finding: 'Profit was real. The cash went into late customer payments and extra stock.',
      proof: [ { figure: '₹55,50,000', where: 'Worked out by code: money owed 31 Mar 2026 − 31 Mar 2025', tag: 'D' }, { figure: '₹24,90,000', where: 'Stock statement 31 Mar 2026.pdf · page 2 · line 18' } ]
    },
    s_flow: {
      type: 'flow', title: 'Where the money came from and went', width: 'half', branch: 'b3',
      subtitle: 'All bank money in and out, FY 2025-26. Band widths are to scale. Hatched = money that earned nothing.',
      data: {
        sources: [ { label: 'Customer payments', value: 784.5, display: '₹7,84,50,000' }, { label: 'New loans', value: 27.9, display: '₹27,90,000' }, { label: 'Drawn from bank balance', value: 19.5, display: '₹19,50,000' } ],
        middle: { label: 'Bank account', display: '₹8,31,90,000 out' },
        sinks: [ { label: 'Steel', value: 462.0, display: '₹4,62,00,000', kind: 'keep' }, { label: 'Wages', value: 126.0, display: '₹1,26,00,000', kind: 'keep' },
                 { label: 'Overheads', value: 92.4, display: '₹92,40,000', kind: 'keep' }, { label: 'Freight and selling', value: 75.6, display: '₹75,60,000', kind: 'keep' },
                 { label: 'Loan interest', value: 36.0, display: '₹36,00,000', kind: 'lose' }, { label: 'Extra stock', value: 24.9, display: '₹24,90,000', kind: 'lose' },
                 { label: 'Loan repayments', value: 15.0, display: '₹15,00,000', kind: 'keep' } ] },
      finding: '₹60,90,000 went on interest and extra stock: money that earned nothing this year.',
      proof: [ { figure: '₹8,31,90,000', where: 'Bank statement FY26.pdf · page 31 · total debits' } ]
    },
    s_late_heat: {
      type: 'heatmap', tag: 'D', title: 'Average days late, by customer group and quarter', width: 'half', branch: 'b1',
      subtitle: 'Days between the due date and the bank receipt, averaged per quarter.',
      data: { unit: 'days', rows: ['Retail chain A', 'Retail chain B', 'Retail chain C', 'Distributors', 'Online marketplace', 'Own shop'],
        cols: ['Apr–Jun', 'Jul–Sep', 'Oct–Dec', 'Jan–Mar'],
        values: [ [40, 48, 55, 63], [30, 34, 41, 47], [45, 52, 60, 68], [28, 33, 38, 40], [0, 0, 1, 0], [0, 0, 0, 0] ],
        scale_note: 'Days late.' },
      finding: 'All three retail chains got later every quarter; Retail chain C reached 68 days.',
      proof: [ { figure: '68 days', where: 'Worked out by code: receipts vs due dates, Retail chain C, Jan–Mar', tag: 'D' } ]
    },
    s_calendar: {
      type: 'heatmap', title: 'Money in from customers, March 2026', width: 'half', branch: 'b1',
      subtitle: 'Customer payments per day, ₹ lakh. Sundays closed. Month-end payments cluster in the last week.',
      data: { calendar: true, unit: '₹ L', month: 'March 2026', cols: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], zero_label: 'shut',
        values: [ [null, null, null, null, null, null, 0],
                  [3.1, 2.4, 1.8, 2.2, 2.6, 1.2, 0],
                  [3.4, 2.0, 2.3, 1.9, 2.1, 1.5, 0],
                  [2.9, 2.2, 1.6, 2.4, 2.0, 1.1, 0],
                  [3.2, 2.5, 3.3, 3.6, 3.9, 2.6, 0],
                  [4.5, 3.7, null, null, null, null, null] ],
        total: { label: 'March 2026 total', value: 66.0, display: '₹66,00,000' } },
      finding: 'A third of March money arrived in the last 7 days, so the bank runs low mid-month.',
      proof: [ { figure: '₹66,00,000', where: 'Bank statement FY26.pdf · pages 29–31 · customer receipts' } ]
    },
    s_funnel: {
      type: 'funnel', title: 'From orders to cash collected', width: 'half', branch: 'b1',
      subtitle: 'FY 2025-26. Cash collected includes last year’s dues paid this year.',
      data: { stages: [
        { label: 'Orders taken', value: 890, display: '₹8,90,00,000', note: 'Order book' },
        { label: 'Dispatched', value: 862, display: '₹8,62,00,000', note: 'Delivery notes' },
        { label: 'Invoiced', value: 840, display: '₹8,40,00,000', note: 'Sales register' },
        { label: 'Cash collected', value: 784.5, display: '₹7,84,50,000', note: 'Bank statement' } ] },
      finding: '₹55,50,000 more was invoiced than collected, so money owed to us grew.',
      proof: [ { figure: '₹7,84,50,000', where: 'Bank statement FY26.pdf · customer receipts total' } ]
    },
    s_orders_cards: {
      type: 'cards', title: 'Big orders: delivered vs paid', width: 'full', branch: 'b1',
      subtitle: 'Orders over ₹9,00,000 with money still owed on 31 Mar 2026.',
      data: { items: [
        { title: 'Retail chain C · festive order', lines: [ { label: 'Order value', display: '₹22,00,000' }, { label: 'Still owed', display: '₹14,00,000' } ],
          progress: { a: { label: 'Delivered', pct: 100 }, b: { label: 'Paid', pct: 36 } }, flag: { icon: '!', text: '₹14,00,000 is 68 days late' } },
        { title: 'Retail chain A · Oct–Dec order', lines: [ { label: 'Order value', display: '₹30,00,000' }, { label: 'Still owed', display: '₹11,00,000' } ],
          progress: { a: { label: 'Delivered', pct: 100 }, b: { label: 'Paid', pct: 63 } }, flag: { icon: '!', text: '₹11,00,000 is 63 days late' } },
        { title: 'Distributor North · January order', lines: [ { label: 'Order value', display: '₹9,00,000' }, { label: 'Still owed', display: '₹4,00,000' } ],
          progress: { a: { label: 'Delivered', pct: 100 }, b: { label: 'Paid', pct: 56 } }, flag: { icon: '!', text: '₹4,00,000 is 66 days late' } },
        { title: 'Online marketplace · March payout', lines: [ { label: 'Order value', display: '₹12,50,000' }, { label: 'Still owed', display: '₹12,50,000' } ],
          progress: { a: { label: 'Delivered', pct: 100 }, b: { label: 'Paid', pct: 0 } }, flag: { icon: '✓', text: 'Not due yet: paid out on 14 Apr 2026' } } ] },
      finding: 'Three big orders were delivered in full but are more than 60 days late.',
      proof: [ { figure: '₹29,00,000', where: 'Customer ageing 31 Mar 2026.xlsx · sheet Orders · rows 2–4', tag: 'V' } ]
    },
    s_overdue_table: {
      type: 'table', title: 'Everything more than 60 days late', width: 'half', branch: 'b1',
      subtitle: 'Customer money more than 60 days past the due date on 31 Mar 2026.',
      data: { columns: ['Customer', 'Owed', 'Days late'],
        rows: [ ['Retail chain C', '₹14,00,000', '68'], ['Retail chain A', '₹11,00,000', '63'], ['Retail chain B', '₹5,00,000', '61'],
                ['Distributor North', '₹4,00,000', '66'], ['Distributor East', '₹2,00,000', '62'] ],
        total: ['Total', '₹36,00,000', ''] },
      finding: 'Five customers hold all ₹36,00,000 that is more than 60 days late.',
      proof: [ { figure: '₹36,00,000', where: 'Customer ageing 31 Mar 2026.xlsx · sheet Ageing · cell E7' } ]
    },
    s_quadrant: {
      type: 'quadrant', tag: 'D', title: 'Customer groups: margin vs cost to serve', width: 'full', branch: 'b1',
      subtitle: 'Margin after steel and cost to serve (freight, discounts, late-payment interest), each as % of the group’s sales. Lines split at our target cost to serve (12%) and the company margin (44%).',
      data: { x_label: 'Cost to serve, % of their sales', y_label: 'Margin after steel, % of their sales', x_unit: '%', y_unit: '%',
        x_split: 12, y_split: 44, highlight: 3, size_label: 'sales in FY 2025-26',
        quadrants: ['Grow: good margin, cheap to serve', 'Keep, but cut serving costs', 'Raise prices', 'Fix terms or drop'],
        points: [ { label: 'Retail chain A', x: 17, y: 40, size: 180 }, { label: 'Retail chain B', x: 13, y: 45, size: 130 },
                  { label: 'Retail chain C', x: 21, y: 36, size: 110 }, { label: 'Distributors', x: 8, y: 45, size: 252 },
                  { label: 'Online marketplace', x: 18, y: 56, size: 126 }, { label: 'Own shop', x: 6, y: 57, size: 42 } ] },
      finding: 'Retail chains A and C sit in the “fix terms or drop” box: lower margin and the most costly to serve.',
      proof: [ { figure: '21%', where: 'Worked out by code: Retail chain C serving costs ÷ its sales', tag: 'D' } ]
    },
    s_customer_profit: {
      type: 'hbars', tag: 'D', title: 'Profit after serving costs, by customer group', width: 'half', branch: 'b1',
      subtitle: 'Operating profit shared out by group: margin minus wages, overheads and serving costs. ₹. Groups add to operating profit.',
      data: { unit: '₹ L', rows: [
        { label: 'Distributors', value: 46.0, display: '₹46,00,000' },
        { label: 'Online marketplace', value: 31.5, display: '₹31,50,000' },
        { label: 'Own shop', value: 18.5, display: '₹18,50,000' },
        { label: 'Retail chain B', value: 9.0, display: '₹9,00,000' },
        { label: 'Retail chain A', value: -8.0, display: '−₹8,00,000', note: 'Biggest customer: 21% of sales' },
        { label: 'Retail chain C', value: -13.0, display: '−₹13,00,000', note: '68 days late on average' } ],
        total: { label: 'Operating profit', value: 84.0, display: '₹84,00,000' } },
      finding: 'Two retail chains lose ₹21,00,000 between them after serving costs.',
      proof: [ { figure: '−₹13,00,000', where: 'Worked out by code: Retail chain C margin − its share of costs', tag: 'D' } ]
    },
    s_product_scatter: {
      type: 'scatter', tag: 'D', title: 'Product lines: profit per piece vs pieces sold', width: 'half', branch: 'b2',
      subtitle: 'Profit per piece = price minus steel, wages, freight and a share of overheads. Pieces in thousands, FY 2025-26.',
      data: { x_label: 'Pieces sold (thousands)', y_label: 'Profit per piece (₹)', y_unit: '₹',
        line: { label: 'Break-even: ₹0 a piece', from: [0, 0], to: [180, 0], above_label: 'Makes money', below_label: 'Loses money' },
        points: [ { label: 'Pressure cookers', x: 15, y: 240 }, { label: 'Frying pans', x: 30, y: 65 }, { label: 'Tiffin boxes', x: 50, y: 24 },
                  { label: 'Cutlery sets', x: 60, y: -9 }, { label: 'Steel bottles', x: 70, y: -6 }, { label: 'Kadai', x: 18, y: 55 },
                  { label: 'Storage jars', x: 165, y: 4 }, { label: 'Gift sets', x: 12, y: 80 } ] },
      finding: 'Cutlery sets and steel bottles lose money on every piece: ₹9,60,000 between them.',
      proof: [ { figure: '−₹9', where: 'Product costing FY26.xlsx · sheet Cutlery · cell H22', tag: 'D' }, { figure: '−₹6', where: 'Product costing FY26.xlsx · sheet Bottles · cell H22', tag: 'D' } ]
    },
    s_product_multiples: {
      type: 'small_multiples', title: 'Sales by product line, month by month', width: 'full', branch: 'b2',
      subtitle: 'Invoiced sales per month, April 2025 to March 2026. The figure is the year total; the change is vs FY 2024-25.',
      data: { unit: '₹ L', items: [
        { label: 'Pressure cookers', values: [14.9, 15.1, 16.1, 17.3, 18.3, 19.0, 20.3, 20.0, 17.9, 16.4, 16.8, 17.9], display: '₹2,10,00,000', delta: '+12.9%' },
        { label: 'Frying pans', values: [10.8, 10.9, 11.6, 12.5, 12.6, 13.1, 13.4, 13.7, 12.7, 12.5, 12.7, 13.5], display: '₹1,50,00,000', delta: '+7.1%' },
        { label: 'Tiffin boxes', values: [10.6, 11.6, 10.5, 9.1, 9.3, 9.2, 9.0, 9.2, 9.4, 10.1, 10.4, 11.6], display: '₹1,20,00,000', delta: '+7.1%' },
        { label: 'Cutlery sets', values: [6.1, 6.2, 6.9, 7.8, 7.8, 8.2, 8.5, 8.3, 8.0, 7.4, 7.5, 7.3], display: '₹90,00,000', delta: '−6.3%', flag: '▼' },
        { label: 'Steel bottles', values: [8.1, 8.3, 7.4, 6.4, 5.9, 5.7, 5.6, 5.8, 6.7, 7.2, 8.0, 8.9], display: '₹84,00,000', delta: '+20.0%', flag: '▲' },
        { label: 'Kadai', values: [4.7, 4.9, 5.5, 6.0, 6.4, 6.8, 6.9, 6.7, 6.3, 5.9, 5.9, 6.0], display: '₹72,00,000', delta: '+9.1%' },
        { label: 'Storage jars', values: [4.8, 4.9, 5.2, 5.7, 5.6, 5.6, 5.6, 5.6, 5.7, 5.7, 5.8, 5.8], display: '₹66,00,000', delta: '+13.8%' },
        { label: 'Gift sets', values: [2.0, 2.1, 2.8, 3.2, 4.1, 6.4, 8.7, 6.7, 3.3, 2.8, 2.9, 3.0], display: '₹48,00,000', delta: '+50.0%' } ] },
      finding: 'Steel bottles grew fastest of the money-losing lines; selling more of them made the loss bigger.',
      proof: [ { figure: '₹84,00,000', where: 'Sales register FY26.xlsx · sheet By product · row 6' } ]
    },
    s_repeat_cohort: {
      type: 'cohort', tag: 'D', title: 'Shops still ordering, by the quarter they started', width: 'full', branch: 'b3',
      subtitle: 'Share of shops that placed a first order in each quarter and ordered again in later quarters. Blank = not happened yet.',
      data: { unit: '%',
        cohorts: ['Apr–Jun 2024', 'Jul–Sep 2024', 'Oct–Dec 2024', 'Jan–Mar 2025', 'Apr–Jun 2025', 'Jul–Sep 2025', 'Oct–Dec 2025', 'Jan–Mar 2026'],
        periods: ['First', '+1 qtr', '+2 qtrs', '+3 qtrs', '+4 qtrs', '+5 qtrs', '+6 qtrs', '+7 qtrs'],
        values: [ [100, 71, 63, 58, 55, 52, 50, 49], [100, 70, 62, 57, 54, 51, 49, null], [100, 68, 60, 55, 52, 50, null, null],
                  [100, 66, 57, 52, 49, null, null, null], [100, 63, 54, 49, null, null, null, null], [100, 61, 51, null, null, null, null, null],
                  [100, 58, null, null, null, null, null, null], [100, null, null, null, null, null, null, null] ] },
      finding: 'Shops that started in Jul–Sep 2025 kept 51% after two quarters, against 63% for those from Apr–Jun 2024.',
      proof: [ { figure: '51%', where: 'Worked out by code: repeat shops in the sales register, Jul–Sep 2025 group', tag: 'D' } ]
    },
    s_kpi_more: {
      type: 'kpi_row', title: 'More numbers behind the answer', width: 'full', branch: 'b2',
      subtitle: 'Volume and concentration, FY 2025-26.',
      data: { kpis: ['k_units', 'k_rev_per_piece', 'k_top_customer', 'k_repeat_target'] },
      finding: 'Volume grew 5.0% and one customer is a fifth of sales.',
      proof: [ { figure: '4,20,000', where: 'Sales register FY26.xlsx · sheet Summary · cell E9' } ]
    }
  },

  questions: [
    {
      id: 'q1', question: 'Why did profit fall when sales grew?',
      answer: 'Steel costs rose 18% in the year while prices rose 6%, so each piece earned less even though more were sold.',
      issue_tree: [
        { id: 'b1', label: 'Steel cost rose faster than our prices', status: 'proved', figure: '+4.0 pts of sales' },
        { id: 'b2', label: 'Freight and selling grew', status: 'proved', figure: '+1.0 pt of sales' },
        { id: 'b3', label: 'We sold less', status: 'disproved', figure: 'Sales +10.5%' },
        { id: 'b4', label: 'More steel wasted in the factory', status: 'cant_tell', figure: 'No scrap records' } ],
      hero: 's_bridge', order: ['s_bridge', 's_steel_line', 's_monthly', 's_cost_area', 's_ladder', 's_bullet', 's_waste_note'],
      kpis: ['k_revenue', 'k_op_margin', 'k_steel_pct', 'k_rev_per_piece', 'k_steel_per_piece', 'k_after_interest'],
      solutions_panel: {
        bottom_line: 'Profit fell ₹30,00,000 because steel rose faster than prices. Move prices with steel every month and profit comes back.',
        what_went_wrong: [
          { text: 'Steel rose faster than prices', figure: '+4.0 pts of sales', tag: 'D' },
          { text: 'Freight and selling grew', figure: '+1.0 pt of sales', tag: 'D' },
          { text: 'Profit after interest fell', figure: '−₹36,00,000', tag: 'D' } ],
        actions: [
          { rank: 1, text: 'Raise prices 4% on cookers, pans and kadai', owner: 'Sales head', target: 'Steel back to 51% of sales', by: '31 Dec 2026', strength: 'strong',
            why: 'Steel took ₹33.6 L of profit. A 4% rise on all sales covers it at today’s volume.',
            proof: [ { figure: '55.0%', where: 'Worked out by code: steel ₹4,62,00,000 ÷ sales ₹8,40,00,000', tag: 'D' }, { figure: '₹4,62,00,000', where: 'Purchase register FY26.xlsx · sheet Summary · cell F14' } ] },
          { rank: 2, text: 'Add a steel clause to the three retail chain contracts', owner: 'Managing director', target: 'Prices reset each quarter with steel', by: '31 Jan 2027', strength: 'moderate',
            why: 'Retail chains are 50% of sales and their prices are fixed for a year.',
            proof: [ { figure: '₹4,20,00,000', where: 'Sales register FY26.xlsx · sheet By customer · rows 2–4' } ] },
          { rank: 3, text: 'Charge freight on orders under ₹50,000', owner: 'Sales head', target: 'Freight back to 8% of sales', by: '1 Dec 2026', strength: 'moderate',
            why: 'Freight and selling rose from 8% to 9% of sales, mostly on small orders.',
            proof: [ { figure: '₹75,60,000', where: 'Expense ledger FY26.xlsx · sheet Freight · total row' } ] },
          { rank: 4, text: 'Weigh scrap every day for 30 days', owner: 'Factory manager', target: 'Scrap measured for 30 days', by: '30 Nov 2026', strength: 'weak',
            why: 'We can’t tell if waste rose. Thirty days of weighing would tell us.',
            proof: [ { figure: 'No scrap register', where: 'Files received: no scrap register or weighbridge slips' } ] } ],
        turnaround: 'If prices rise 4% and freight goes back to 8% of sales, operating profit returns to about [[A:₹123.3 L]] a year at the same volume, above last year’s [[D:₹114.0 L]]. The two changes overlap a little.',
        verdict: 'Fixable. The business sells well; pricing slipped behind steel.',
        only_if: [ 'Only if prices move with steel at least once a month', 'Only if the retail chains accept a steel clause' ]
      },
      radar: [
        { headline: 'One customer is 21% of sales', figure: '21%', tag: 'D', why: 'If Retail chain A left, sales would fall by about ₹1,80,00,000.',
          proof: [ { figure: '₹1,80,00,000', where: 'Sales register FY26.xlsx · sheet By customer · row 2' } ], next: 'Win two new distributors next year to spread the risk.' },
        { headline: 'Interest is rising faster than sales', figure: '+20%', tag: 'D', why: 'Interest went from ₹30,00,000 to ₹36,00,000 while sales grew 10.5%.',
          proof: [ { figure: '₹36,00,000', where: 'Loan statements FY26.pdf · page 4 · interest total' } ], next: 'Ask the bank to review the rate once overdue money is collected.' },
        { headline: 'Cash covers 11 days of costs', figure: '11 days', tag: 'D', why: 'A slow month could leave the account short of wages.',
          proof: [ { figure: '₹23,10,000', where: 'Bank statement FY26.pdf · page 31 · closing balance' } ], next: 'Keep at least 30 days of costs in the bank.' } ],
      solutions: ['sol_price', 'sol_scale']
    },
    {
      id: 'q2', question: 'Why is cash always tight even though we make a profit?',
      answer: 'Customers pay 19 days later than last year and ₹24,90,000 more sits in stock, so profit turns into money owed, not money in the bank.',
      issue_tree: [
        { id: 'b1', label: 'Customers pay late', status: 'proved', figure: '74 days to get paid' },
        { id: 'b2', label: 'Money tied up in extra stock', status: 'proved', figure: '₹24,90,000' },
        { id: 'b3', label: 'Loan interest and repayments', status: 'proved', figure: '₹51,00,000' },
        { id: 'b4', label: 'Customers who never pay', status: 'cant_tell', figure: 'No write-off records' } ],
      hero: 's_order_cash', order: ['s_order_cash', 's_ageing', 's_profit_cash', 's_flow', 's_late_heat', 's_calendar', 's_funnel', 's_orders_cards', 's_overdue_table'],
      kpis: ['k_debtor_days', 'k_cash_close', 'k_overdue60', 'k_stock', 'k_after_interest'],
      solutions_panel: {
        bottom_line: 'Profit is real, but customers pay 19 days later than last year and stock grew ₹24,90,000. Collect the ₹30,00,000 that the retail chains are more than 60 days late on, and cash recovers.',
        what_went_wrong: [
          { text: 'Customers take longer to pay', figure: '74 days (was 55)', tag: 'D' },
          { text: 'Owed more than 60 days', figure: '₹36,00,000', tag: 'D' },
          { text: 'Extra stock bought', figure: '₹24,90,000', tag: 'V' },
          { text: 'Loan interest and repayments', figure: '₹51,00,000', tag: 'V' } ],
        actions: [
          { rank: 1, text: 'Call the three retail chains about the ₹30,00,000 more than 60 days late and agree dates in writing', owner: 'Accounts lead', target: '₹30,00,000 collected', by: '15 Nov 2026', strength: 'strong',
            why: 'Three customers hold 83% of the money that is more than 60 days late.',
            proof: [ { figure: '₹30,00,000', where: 'Customer ageing 31 Mar 2026.xlsx · sheet Ageing · cell E2' }, { figure: '₹36,00,000', where: 'Customer ageing 31 Mar 2026.xlsx · sheet Ageing · cell E7' } ] },
          { rank: 2, text: 'Stop new dispatches to any customer more than 60 days late', owner: 'Managing director', target: 'No order ships to a customer 60+ days late', by: '1 Nov 2026', strength: 'strong',
            why: 'Retail chain C got a festive order while ₹14,00,000 was already overdue.',
            proof: [ { figure: '₹14,00,000', where: 'Customer ageing 31 Mar 2026.xlsx · sheet Orders · row 2' } ] },
          { rank: 3, text: 'Bring stock back to last year’s level', owner: 'Purchase head', target: 'Free ₹24,90,000', by: '31 Jan 2027', strength: 'moderate',
            why: 'Stock grew ₹24,90,000 in a year when sales grew 10.5%.',
            proof: [ { figure: '₹1,22,90,000', where: 'Stock statement 31 Mar 2026.pdf · page 2 · line 18' } ] },
          { rank: 4, text: 'Offer 1% off for payment within 15 days to distributors', owner: 'Sales head', target: 'Distributors pay in 30 days', by: '31 Dec 2026', strength: 'weak',
            why: 'A 1% discount may cost less than 11% interest on the money, but we have not tested how distributors react.',
            proof: [ { figure: '11.0%', where: 'Worked out by code: interest ÷ average loan balance', tag: 'D' } ] } ],
        turnaround: 'If the three chains pay and stock returns to last year’s level, about [[A:₹54,90,000]] comes back into the bank, more than the year’s [[D:₹19,50,000]] fall.',
        verdict: 'Fixable within two quarters. This is a collection and buying problem, not a profit problem.',
        only_if: [ 'Only if dispatches stop to customers more than 60 days late', 'Only if stock buying follows orders, not hopes about the steel price' ]
      },
      radar: [
        { headline: 'Interest is rising faster than sales', figure: '+20%', tag: 'D', why: 'More borrowing to cover late payers adds to the interest bill.',
          proof: [ { figure: '₹36,00,000', where: 'Loan statements FY26.pdf · page 4 · interest total' } ], next: 'Ask the bank to review the rate once overdue money is collected.' },
        { headline: 'One customer is 21% of sales', figure: '21%', tag: 'D', why: 'Retail chain A is also one of the latest payers.',
          proof: [ { figure: '₹1,80,00,000', where: 'Sales register FY26.xlsx · sheet By customer · row 2' } ], next: 'Agree a payment plan before the next festive order.' },
        { headline: 'Cash covers 11 days of costs', figure: '11 days', tag: 'D', why: 'Month-end receipts arrive late, so mid-month is the risky point.',
          proof: [ { figure: '₹23,10,000', where: 'Bank statement FY26.pdf · page 31 · closing balance' } ], next: 'Keep at least 30 days of costs in the bank.' } ],
      solutions: ['sol_collect', 'sol_route']
    },
    {
      id: 'q3', question: 'Which customers and products should we grow, fix or drop?',
      answer: 'Grow distributors, online and the shop; reprice or drop cutlery sets and steel bottles; put Retail chains A and C on new terms.',
      issue_tree: [
        { id: 'b1', label: 'Some customers cost more to serve than they bring in', status: 'proved', figure: '2 of 6 groups' },
        { id: 'b2', label: 'Some products sell below cost', status: 'proved', figure: '2 of 8 lines' },
        { id: 'b3', label: 'Fewer new shops come back', status: 'proved', figure: '−12 pts' },
        { id: 'b4', label: 'Online sales hurt shop sales', status: 'disproved', figure: 'Both grew' } ],
      hero: 's_quadrant', order: ['s_quadrant', 's_customer_profit', 's_product_scatter', 's_product_multiples', 's_repeat_cohort', 's_kpi_more'],
      kpis: ['k_revenue', 'k_op_margin', 'k_losing_groups', 'k_below_cost', 'k_repeat'],
      solutions_panel: {
        bottom_line: 'Grow distributors, online and the shop. Reprice or drop cutlery sets and steel bottles. Put Retail chains A and C on new terms.',
        what_went_wrong: [
          { text: 'Two customer groups lose money after serving costs', figure: '−₹21,00,000', tag: 'D' },
          { text: 'Two product lines sell below full cost', figure: '−₹9,60,000', tag: 'D' },
          { text: 'Newer shops reorder less', figure: '51% vs 63%', tag: 'D' } ],
        actions: [
          { rank: 1, text: 'Raise cutlery set and steel bottle prices by ₹15 a piece, or stop them', owner: 'Sales head', target: 'Both lines above break-even', by: '1 Dec 2026', strength: 'strong',
            why: 'Both lose money on every piece: ₹9,60,000 between them last year.',
            proof: [ { figure: '−₹9', where: 'Product costing FY26.xlsx · sheet Cutlery · cell H22', tag: 'D' }, { figure: '−₹6', where: 'Product costing FY26.xlsx · sheet Bottles · cell H22', tag: 'D' } ] },
          { rank: 2, text: 'Put Retail chains A and C on new terms: smaller discounts, freight charged when late', owner: 'Managing director', target: '+₹21,00,000 a year', by: '31 Jan 2027', strength: 'moderate',
            why: 'They are the only groups below zero after serving costs.',
            proof: [ { figure: '−₹8,00,000', where: 'Worked out by code: Retail chain A profit after serving costs', tag: 'D' }, { figure: '−₹13,00,000', where: 'Worked out by code: Retail chain C profit after serving costs', tag: 'D' } ] },
          { rank: 3, text: 'Give distributors first call on new stock and a growth target', owner: 'Sales head', target: 'Distributor sales +15%', by: '31 Mar 2027', strength: 'moderate',
            why: 'Distributors earn the most after serving costs.',
            proof: [ { figure: '₹46,00,000', where: 'Worked out by code: distributors profit after serving costs', tag: 'D' } ] },
          { rank: 4, text: 'Call every shop that has not reordered in 90 days', owner: 'Accounts lead', target: '60% of shops still ordering after two quarters', by: '28 Feb 2027', strength: 'weak',
            why: 'Newer shops drop off faster, but we don’t know why yet.',
            proof: [ { figure: '51%', where: 'Worked out by code: repeat shops in the sales register', tag: 'D' } ] } ],
        turnaround: 'Fixing the two product lines and the two retail chains adds about [[A:₹30,60,000]] a year, taking operating profit from [[D:₹84,00,000]] to about [[A:₹1,14,60,000]].',
        verdict: 'Worth doing. Most of the gain comes from two product lines and two customers.',
        only_if: [ 'Only if the price rise sticks without losing more than 15% of those pieces', 'Only if Retail chains A and C accept the new terms' ]
      },
      radar: [
        { headline: 'Gift sets grew 50% and earn ₹80 a piece', figure: '+50.0%', tag: 'D', why: 'Festive demand is strong, and gift sets are the second most profitable line per piece.',
          proof: [ { figure: '₹48,00,000', where: 'Sales register FY26.xlsx · sheet By product · row 9' } ], next: 'Plan a bigger festive range by July.' },
        { headline: 'Interest is rising faster than sales', figure: '+20%', tag: 'D', why: 'Interest went from ₹30,00,000 to ₹36,00,000 while sales grew 10.5%.',
          proof: [ { figure: '₹36,00,000', where: 'Loan statements FY26.pdf · page 4 · interest total' } ], next: 'Ask the bank to review the rate once overdue money is collected.' } ],
      solutions: ['sol_price', 'sol_collect']
    }
  ],

  solutions: {
    sol_price: {
      problem: 'Steel costs move every week, but prices change once a quarter, so margin leaks between price lists',
      tab: 'Steel costs not passed on',
      name: 'Price-and-cost watch',
      kinds: ['software', 'connection', 'ai_assistant'],
      why_it_keeps_happening: { text: 'Nobody sees cost per piece until the month closes, and prices are set from last quarter’s steel rate.',
        proof: [ { figure: '+18%', where: 'Purchase register FY26.xlsx · steel rate per kg, Apr 2025 to Mar 2026', tag: 'D' }, { figure: '+6%', where: 'Price lists Apr 2025 and Mar 2026.pdf · average price per piece', tag: 'D' } ] },
      cost_of_waiting: { text: 'If steel stays where it is and prices do not move, the gap keeps costing money.', figure: '₹33,60,000', tag: 'D', basis: '12 months at the FY 2025-26 rate: 4.0 pts of ₹8,40,00,000 sales' },
      without_software: [ 'Update the price list every month, not every quarter.', 'Add a steel clause to every retail chain contract.', 'Have the accounts lead send cost per piece for the top 5 products every Monday.' ],
      what_it_does: [ 'Reads the steel rate from your supplier bills every day.', 'Works out cost per piece for every product from what goes into it.', 'Warns the sales head when a product’s margin drops below target.', 'Suggests a new price, with the reason, for the sales head to approve.' ],
      before: 'The sales head finds out at quarter end that pans were sold at a thin margin for six weeks.',
      after: 'On Monday morning a message says the pan margin fell to 9% because steel rose 4%, and suggests a ₹20 price rise.',
      strength: 'moderate',
      change_mind: 'If customers stop ordering when prices follow steel each week, less margin would come back. Watch order counts for two months after each change.',
      projection: {
        baseline: {
          revenue: { label: 'Sales, FY 2025-26', value: 84000000, display: '₹8,40,00,000', tag: 'V' },
          steel_pct: { label: 'Steel as % of sales, FY 2025-26', value: 55.0, display: '55.0%', tag: 'D' } },
        levers: [
          { id: 'effect', label: 'Steel share won back', min: 1, max: 4, step: 0.5, default: 2.5, unit: 'pts', source: 'Development sample: a made-up range for testing the sliders. Real industry packs cite a published source here.' },
          { id: 'adoption', label: 'Share of products priced with it', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Development sample: made-up range.' },
          { id: 'hours', label: 'Office hours saved a month', min: 20, max: 120, step: 10, default: 60, unit: 'hours', source: 'Development sample: made-up range.' },
          { id: 'months', label: 'Months to go live', min: 2, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 6–8 weeks to go live, so 2 months. The slider cannot go faster than the quickest build.' } ],
        scenarios: { cautious: { effect: 1.5, adoption: 50, hours: 30, months: 3 }, expected: { effect: 2.5, adoption: 75, hours: 60, months: 2 }, ambitious: { effect: 3.5, adoption: 100, hours: 90, months: 2 } },
        outputs: [
          { id: 'problem', label: 'Steel as % of sales', before: 'b.steel_pct', after: 'b.steel_pct - l.effect*l.adoption/100', format: 'pct1' },
          { id: 'gain', label: 'Extra profit per year', formula: 'b.revenue*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year', formula: 'o.gain', format: 'money', note: 'The gain comes from better prices, so sales rise by the same amount.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'l.hours', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/160', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays back the build cost in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' } ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Steel share won back: 1 to 4 points of sales', source: 'Development sample, made up for testing' },
          { text: 'Full-time person = 160 hours a month', source: 'Common working-month figure; owner can change' },
          { text: 'Volume stays the same after the price changes', source: 'Assumption for this sample' } ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 600000, cost_high: 900000, cost_display: '₹6,00,000–₹9,00,000',
        running_monthly: 15000, running_display: '₹15,000 a month', weeks: '6–8 weeks',
        includes: [ 'Connection to your accounting software', 'Daily steel-rate reading from supplier bills', 'Cost per piece for all 8 product lines', 'Weekly margin message to the sales head' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },
    sol_collect: {
      problem: 'Customers pay 19 days later than last year and nobody chases until the money is 60 days late',
      tab: 'Customers pay later',
      name: 'Collections assistant',
      kinds: ['ai_assistant', 'automation', 'connection'],
      why_it_keeps_happening: { text: 'Reminders depend on one person’s memory. There is no list of who is due this week.',
        proof: [ { figure: '74 days', where: 'Worked out by code: money owed ÷ sales per day', tag: 'D' }, { figure: '₹36,00,000', where: 'Customer ageing 31 Mar 2026.xlsx · sheet Ageing · cell E7' } ] },
      cost_of_waiting: { text: 'Money stuck with late payers is borrowed from the bank instead. Waiting a year costs about this much in interest.', figure: '₹4,81,000', tag: 'D', basis: '11.0% interest on the ₹43,70,000 tied up by the extra 19 days, for 12 months' },
      without_software: [ 'Every Monday, list who is due this week and who is late.', 'Call anyone more than 30 days late and agree a date in writing.', 'Stop new dispatches to customers more than 60 days late.' ],
      what_it_does: [ 'Reads invoices and payments from your accounting software every night.', 'Sends polite reminders before and after the due date, in your words.', 'Gives the accounts lead a short call list each morning, biggest and oldest first.', 'Drafts a “hold dispatch” note for any customer past 60 days, for a person to approve.' ],
      before: 'A ₹14,00,000 invoice reaches 68 days late before anyone calls.',
      after: 'A reminder goes out 3 days before the due date, and the morning call list flags it on day 1 late.',
      strength: 'moderate',
      change_mind: 'If the late payers pay on their own fixed cycle whatever we send, reminders would help less. Then written terms matter more.',
      projection: {
        baseline: {
          revenue: { label: 'Sales, FY 2025-26', value: 84000000, display: '₹8,40,00,000', tag: 'V' },
          days: { label: 'Days to get paid', value: 74, display: '74 days', tag: 'D' },
          loan_rate: { label: 'Interest rate on your loans (interest ÷ average loan)', value: 11.0, display: '11.0%', tag: 'D' } },
        levers: [
          { id: 'days_cut', label: 'Days faster to get paid', min: 5, max: 30, step: 5, default: 20, unit: 'days', source: 'Development sample: a made-up range for testing the sliders.' },
          { id: 'hours', label: 'Hours of chasing saved a month', min: 20, max: 100, step: 10, default: 50, unit: 'hours', source: 'Development sample: made-up range.' },
          { id: 'months', label: 'Months to go live', min: 1, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 4–6 weeks to go live, so 1–2 months. The slider cannot go faster than the quickest build.' } ],
        scenarios: { cautious: { days_cut: 10, hours: 30, months: 3 }, expected: { days_cut: 20, hours: 50, months: 2 }, ambitious: { days_cut: 30, hours: 80, months: 1 } },
        outputs: [
          { id: 'problem', label: 'Days to get paid', before: 'b.days', after: 'b.days - l.days_cut', format: 'number', suffix: ' days' },
          { id: 'cash', label: 'Cash freed, once', formula: 'b.revenue/365*l.days_cut', format: 'money' },
          { id: 'gain', label: 'Extra profit per year (interest saved)', formula: 'o.cash*b.loan_rate/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money', note: 'Sales do not change; the money arrives sooner.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'l.hours', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/160', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays back the build cost in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' } ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Customers pay 5 to 30 days sooner', source: 'Development sample, made up for testing' },
          { text: 'Freed cash pays down loans at today’s rate', source: 'Your loan statements (rate worked out by code)' },
          { text: 'Full-time person = 160 hours a month', source: 'Common working-month figure; owner can change' } ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 300000, cost_high: 500000, cost_display: '₹3,00,000–₹5,00,000',
        running_monthly: 10000, running_display: '₹10,000 a month', weeks: '4–6 weeks',
        includes: [ 'Nightly connection to your accounting software', 'Reminder messages in your words, approved once by you', 'Morning call list for the accounts lead', 'Dispatch-hold drafts that a person approves' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },
    sol_scale: {
      problem: 'Nobody weighs steel in and scrap out, so waste is invisible',
      tab: 'Steel waste unseen',
      name: 'Steel weighing at every step',
      kinds: ['hardware', 'software', 'connection'],
      why_it_keeps_happening: { text: 'Steel is bought by weight but used by the piece. Without weighing at both ends, waste hides inside the steel bill.',
        proof: [ { figure: '₹4,62,00,000', where: 'Purchase register FY26.xlsx · sheet Summary · cell F14' }, { figure: 'No scrap register', where: 'Files received: no scrap register or weighbridge slips' } ] },
      cost_of_waiting: { text: 'Waste can’t be measured yet. Each 1% of steel wasted costs this much a year.', figure: '₹4,62,000', tag: 'D', basis: '1% of ₹4,62,00,000 steel bought in FY 2025-26' },
      without_software: [ 'Weigh one day’s scrap each week on the floor scale and write it down.', 'Ask the steel supplier to print the weight on every bill.', 'Compare steel bought with pieces made, every month.' ],
      what_it_does: [ 'Connects the floor scales at goods-in and at the scrap bin to a small computer.', 'Records every weighing with the shift and the product line.', 'Works out steel used per piece each day and flags lines that waste more than usual.', 'Sends the factory manager a one-line summary each evening.' ],
      before: 'Waste is a guess, hidden inside a ₹4,62,00,000 steel bill.',
      after: 'The evening message says the pan line used 6% more steel per piece than last week, and on which shift.',
      strength: 'weak',
      change_mind: 'If weighing shows the waste is mostly offcuts the design needs, scales would save less. Then changing the cutting plan matters more.',
      projection: {
        baseline: { steel: { label: 'Steel bought, FY 2025-26', value: 46200000, display: '₹4,62,00,000', tag: 'V' } },
        levers: [
          { id: 'waste_cut', label: 'Steel waste avoided, % of steel bought', min: 0.5, max: 3, step: 0.5, default: 1.5, unit: '%', source: 'Development sample: a made-up range. Your scrap is not recorded yet.' },
          { id: 'hours', label: 'Hours of manual counting saved a month', min: 10, max: 60, step: 10, default: 30, unit: 'hours', source: 'Development sample: made-up range.' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–10 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' } ],
        scenarios: { cautious: { waste_cut: 0.5, hours: 10, months: 4 }, expected: { waste_cut: 1.5, hours: 30, months: 3 }, ambitious: { waste_cut: 3, hours: 50, months: 2 } },
        outputs: [
          { id: 'problem', label: 'Steel bought per year', before: 'b.steel', after: 'b.steel*(1 - l.waste_cut/100)', format: 'money' },
          { id: 'gain', label: 'Extra profit per year', formula: 'b.steel*l.waste_cut/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money', note: 'Sales do not change; less steel is bought for the same pieces.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'l.hours', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/160', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays back the build cost in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' } ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Waste avoided: 0.5% to 3% of steel bought', source: 'Development sample, made up for testing' },
          { text: 'Full-time person = 160 hours a month', source: 'Common working-month figure; owner can change' } ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '30 Sep 2026', cost_low: 800000, cost_high: 1200000, cost_display: '₹8,00,000–₹12,00,000',
        running_monthly: 20000, running_display: '₹20,000 a month', weeks: '8–10 weeks',
        includes: [ 'Two connected floor scales (goods-in and scrap)', 'Small computer on the factory floor', 'Daily steel-per-piece report', 'Evening message to the factory manager' ] },
      fair_note: 'Tivor builds this with a scale supplier. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },
    sol_route: {
      problem: 'Delivery trips are planned by hand',
      name: 'Delivery planning assistant',
      kinds: ['software', 'ai_assistant'],
      build: { status: 'waiting' }
    }
  },

  caveats: [
    'Development sample: every name and figure here is made up to test the dashboard engine.',
    'All figures exclude GST. Sales means invoiced sales, not cash received.',
    'Serving costs per customer group are shared out by number of deliveries. This is an assumption (A).',
    'Projections under “Making the fixes stick” are not forecasts. They show what the listed assumptions would mean.',
    'This is not an audit.'
  ],
  research: { sources: [], note: 'No outside sources: this is a made-up development sample.' }
});
