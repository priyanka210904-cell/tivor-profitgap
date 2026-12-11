/* Tivor dashboard template spec: Manufacturing & engineering.
   Format: design/dashboards/SPEC.md section 3. SAMPLE DATA ONLY (made up, internally consistent).
   Research and sources: docs/80-industries/manufacturing.md.
   Conventions used here (see the agent report):
   - waterfall: "down" steps carry negative values; start + every up/down value = end.
   - stacked_bar: displays (one ready string per cell) and totals_display (one per category), as the engine reads them.
   - bars / line / area series: displays (one ready string per point).
   - solution kinds ids: software, ai_assistant, automation, hardware, connection.
   - branch ids are shared across the 3 questions (same topic, own wording per question). */
PGD.add({
  id: 'manufacturing',
  label: 'Manufacturing & engineering',
  client: { name: 'Sample Precision Parts Inc.', country: 'US', currency: 'USD', locale: 'en-US' },
  period: { current: 'FY2025', options: ['FY2023', 'FY2024', 'FY2025', 'Q1 FY2026 (partial)', '3 years'] },
  trust: 'full',
  layout: 'cockpit',
  motif: { pattern: 'dots-dense', glyph: 'gear' },
  vocabulary: { unit: 'part', units: 'parts', line: 'line', lines: 'lines', job: 'job', jobs: 'jobs', hour: 'good machine hour', hours: 'good machine hours' },

  kpis: [
    { id: 'oee', label: 'Machine effectiveness (OEE), all lines', value: '58.5%', tag: 'D', definition: 'Good machine hours ÷ scheduled machine hours (uptime × speed × good parts)', delta: '−4.1 pts vs FY2024', metric: 'oee_pct' },
    { id: 'gross_margin', label: 'Gross margin', value: '19.6%', tag: 'D', definition: '(Sales − materials − direct labour − factory overhead) ÷ sales', delta: '−4.5 pts vs FY2024', metric: 'gross_margin_pct' },
    { id: 'cost_per_hour', label: 'Factory cost per good machine hour', value: '$540.84', tag: 'D', definition: 'Cost of goods made ÷ good machine hours (sales per good machine hour: $672.71)', delta: '+$37.19 vs FY2024', metric: 'cost_per_good_hour' },
    { id: 'scrap', label: 'Scrap and rework cost', value: '3.8% of sales', tag: 'D', definition: 'Scrapped material + rework labour ÷ sales', delta: '+1.4 pts vs FY2024', metric: 'scrap_rework_pct' },
    { id: 'otd', label: 'On-time delivery', value: '81.0%', tag: 'D', definition: 'Order lines shipped on or before the promised date ÷ all order lines shipped', delta: '−7.0 pts vs FY2024', metric: 'on_time_delivery_pct' },
    { id: 'ccc', label: 'Cash conversion cycle', value: '97 days', tag: 'D', definition: 'Days customers take to pay + days stock is held − days we take to pay suppliers', delta: '+13 days vs FY2024', metric: 'cash_conversion_days' }
  ],

  basics: { opening: '$1,284,600', money_in: '$17,206,300', money_out: '$17,822,450', closing: '$668,450', tag: 'V' },

  sections: {
    /* ---------- heroes (bullet) ---------- */
    s_bullet_cost: {
      type: 'bullet', branch: 'b_quote', width: 'full',
      title: 'Cost per part vs the quoted cost, largest part families',
      subtitle: 'Bar = actual factory cost per part in FY2025 (materials, labour, machine time and scrap, from closed jobs). Tick = the cost per part used in the quote. Each row has its own scale.',
      data: { rows: [
        { label: 'Hydraulic manifolds', actual: 148.20, target: 131.00, max: 180, display: '$148.20', target_display: '$131.00' },
        { label: 'Pump housings', actual: 212.70, target: 214.00, max: 260, display: '$212.70', target_display: '$214.00' },
        { label: 'Valve bodies', actual: 86.40, target: 79.50, max: 110, display: '$86.40', target_display: '$79.50' },
        { label: 'Swiss-turned shafts', actual: 12.85, target: 13.10, max: 16, display: '$12.85', target_display: '$13.10' },
        { label: 'Mounting brackets', actual: 9.60, target: 8.20, max: 12, display: '$9.60', target_display: '$8.20' }
      ] },
      finding: 'Three of the five big part families now cost more to make than we quoted: brackets run 17.1% over and manifolds 13.1% over.',
      proof: [
        { figure: '$148.20 per manifold', where: 'Job cost report (Excel) · sheet FY2025 Jobs · rows 2–188 (family HM)' },
        { figure: '$131.00 quoted per manifold', where: 'Quote log (Excel) · sheet Quotes 2025 · row 412' }
      ]
    },
    s_bullet_lines: {
      type: 'bullet', branch: 'b_idle', width: 'full',
      title: 'Machine effectiveness (OEE) by line vs each line’s best month',
      subtitle: 'Bar = OEE in FY2025: good machine hours ÷ scheduled hours. Tick = the line’s own best month in the last 3 years. Scheduled hours: 5-axis 9,800 · Swiss 12,600 · 3-axis 14,000 · finishing 6,400. All lines: 25,033 good hours of 42,800 scheduled (58.5%).',
      data: { rows: [
        { label: '5-axis cell', actual: 47.2, target: 66.0, max: 100, display: '47.2%', target_display: '66.0%' },
        { label: 'Swiss turning', actual: 71.0, target: 79.0, max: 100, display: '71.0%', target_display: '79.0%' },
        { label: '3-axis milling', actual: 54.0, target: 68.0, max: 100, display: '54.0%', target_display: '68.0%' },
        { label: 'Deburr & finishing', actual: 61.0, target: 72.0, max: 100, display: '61.0%', target_display: '72.0%' }
      ] },
      finding: 'Every line runs below its own best month; the 5-axis cell is 18.8 points short and turns only 4,623 of 9,800 hours into good parts.',
      proof: [
        { figure: '4,623 of 9,800 hours', where: 'Machine log export (CSV) · 5-axis cell · FY2025 · summary row 366' },
        { figure: '66.0% best month (Mar 2023)', where: 'Production log (Excel) · sheet OEE 2023 · cell H6' }
      ]
    },
    s_bullet_cash: {
      type: 'bullet', branch: 'b_stock', width: 'full',
      title: 'Cash days at 31 Dec 2025 vs our own best quarter',
      subtitle: 'Bar = days at year end, using FY2025 sales or cost of goods. Tick = our best quarter in the last 3 years. For supplier days, longer is better; for the others, shorter is better.',
      data: { rows: [
        { label: 'Days customers take to pay', actual: 61, target: 49, max: 90, display: '61 days', target_display: '49 days' },
        { label: 'Days stock is held (raw, half-finished, finished)', actual: 66, target: 52, max: 90, display: '66 days', target_display: '52 days' },
        { label: 'Days we take to pay suppliers', actual: 30, target: 36, max: 90, display: '30 days', target_display: '36 days' },
        { label: 'Cash conversion cycle', actual: 97, target: 67, max: 120, display: '97 days', target_display: '67 days' }
      ] },
      finding: 'Cash now takes 97 days to come back, 30 days longer than in our best quarter, mostly because stock sits longer.',
      proof: [
        { figure: '$2,458,000 stock, $2,814,200 owed by customers', where: 'Balance sheet 31 Dec 2025 (PDF) · page 2 · lines 6–7' },
        { figure: '67 days best quarter (Q2 FY2023)', where: 'Working-capital workings (Excel) · sheet Quarterly · row 7' }
      ]
    },

    /* ---------- profit modules ---------- */
    s_gp_bridge: {
      type: 'waterfall', branch: 'b_idle', width: 'half',
      title: 'Gross profit, FY2024 to FY2025: what moved it',
      subtitle: 'First and last bars = gross profit (sales − materials − direct labour − factory overhead). “More sales” = the extra sales at the FY2024 margin of 24.1%. Each cost bar = that cost’s change as a share of sales × FY2025 sales.',
      data: { unit: '$', steps: [
        { label: 'Gross profit FY2024', value: 3643920, display: '$3,643,920', kind: 'start' },
        { label: 'More sales at the old margin', value: 414520, display: '+$414,520', kind: 'up' },
        { label: 'Labour and overtime', value: -336800, display: '−$336,800', kind: 'down' },
        { label: 'Scrap and rework', value: -235760, display: '−$235,760', kind: 'down' },
        { label: 'Machine repairs and upkeep', value: -117320, display: '−$117,320', kind: 'down' },
        { label: 'Material prices', value: -67360, display: '−$67,360', kind: 'down' },
        { label: 'Gross profit FY2025', value: 3301200, display: '$3,301,200', kind: 'end' }
      ] },
      finding: 'Sales growth added $414,520, but labour, scrap and repairs took $689,880 back; material prices played only a small part.',
      proof: [
        { figure: '$3,643,920 → $3,301,200', where: 'Profit and loss FY2024 and FY2025 (PDF) · page 1 · line 9' },
        { figure: '$412,300 overtime pay', where: 'Payroll summary FY2025 (PDF) · page 12 · line 4' }
      ]
    },
    s_family_margin: {
      type: 'hbars', branch: 'b_quote', width: 'half',
      title: 'Gross profit by part family (FY2025)',
      subtitle: 'Bars = sales minus factory cost (materials, labour, machine time, scrap) per part family. Hatched bars to the left = loss. Rows add to gross profit of $3,301,200. Repeat part numbers made up $11,620,000 of sales (69.0%).',
      data: { unit: '$', rows: [
        { label: 'Swiss-turned shafts', value: 1368400, display: '$1,368,400' },
        { label: 'Pump housings', value: 1124800, display: '$1,124,800' },
        { label: 'Other jobs', value: 776200, display: '$776,200' },
        { label: 'Valve bodies', value: 312800, display: '$312,800' },
        { label: 'Mounting brackets', value: -96700, display: '−$96,700', note: 'Loss' },
        { label: 'Hydraulic manifolds', value: -184300, display: '−$184,300', note: 'Loss' }
      ], total: { label: 'Gross profit', display: '$3,301,200' } },
      finding: 'Manifolds and brackets lost $281,000 between them; every other family made money.',
      proof: [
        { figure: '−$184,300 manifolds, −$96,700 brackets', where: 'Job cost report (Excel) · sheet FY2025 Jobs · summary rows 190–191' }
      ]
    },
    s_overtime: {
      type: 'bars', branch: 'b_idle', width: 'full',
      title: 'Overtime hours per month',
      subtitle: 'Outline = FY2024 (5,510 hours, $198,360). Solid = FY2025 (10,850 hours, $412,300; $38.00 an hour on average). Hours paid above the normal week, from payroll.',
      data: { unit: 'h', stacked: false,
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [
          { name: 'FY2024', values: [420, 400, 450, 470, 460, 480, 430, 470, 480, 500, 470, 480], style: 'outline', displays: ['420 h', '400 h', '450 h', '470 h', '460 h', '480 h', '430 h', '470 h', '480 h', '500 h', '470 h', '480 h'] },
          { name: 'FY2025', values: [640, 690, 820, 880, 940, 1010, 860, 930, 1040, 1080, 1000, 960], style: 'solid', displays: ['640 h', '690 h', '820 h', '880 h', '940 h', '1,010 h', '860 h', '930 h', '1,040 h', '1,080 h', '1,000 h', '960 h'] }
        ] },
      finding: 'Overtime nearly doubled, from 5,510 to 10,850 hours, peaking at 1,080 hours in October.',
      proof: [
        { figure: '10,850 hours, $412,300', where: 'Payroll summary FY2025 (PDF) · page 12 · line 4' },
        { figure: '5,510 hours, $198,360', where: 'Payroll summary FY2024 (PDF) · page 12 · line 4' }
      ]
    },
    s_scrap_lines: {
      type: 'hbars', branch: 'b_scrap', width: 'third',
      title: 'Scrap and rework cost by line (FY2025)',
      subtitle: 'Bars = scrapped material plus rework labour, per line. Rows add to $639,920, which is 3.8% of sales (2.4% in FY2024).',
      data: { unit: '$', rows: [
        { label: '5-axis cell', value: 268400, display: '$268,400' },
        { label: '3-axis milling', value: 197300, display: '$197,300' },
        { label: 'Swiss turning', value: 96220, display: '$96,220' },
        { label: 'Deburr & finishing', value: 78000, display: '$78,000' }
      ], total: { label: 'Scrap and rework', display: '$639,920' } },
      finding: 'The 5-axis and 3-axis lines make 72.8% of the scrap cost; scrap was 2.4% of sales a year earlier.',
      proof: [
        { figure: '$639,920 total', where: 'Scrap log (Excel) · sheet 2025 · totals row 1,204' },
        { figure: '2.4% of sales in FY2024', where: 'Profit and loss FY2024 (PDF) · page 3 · line 18' }
      ]
    },
    s_material: {
      type: 'line', branch: 'b_material', width: 'third',
      title: 'Material cost as a share of sales, by quarter',
      subtitle: 'Materials bought for jobs ÷ sales in the quarter. Year figures: FY2024 36.6%, FY2025 37.0%.',
      data: { unit: '%',
        labels: ['Q1 FY2024', 'Q2 FY2024', 'Q3 FY2024', 'Q4 FY2024', 'Q1 FY2025', 'Q2 FY2025', 'Q3 FY2025', 'Q4 FY2025'],
        series: [ { name: 'Materials as % of sales', values: [36.4, 36.7, 36.5, 36.8, 36.6, 37.1, 37.0, 37.2], style: 'solid', displays: ['36.4%', '36.7%', '36.5%', '36.8%', '36.6%', '37.1%', '37.0%', '37.2%'] } ] },
      finding: 'Material cost rose only 0.4 points of sales, so it is not the main reason profit fell.',
      proof: [
        { figure: '$6,230,800 materials in FY2025', where: 'Profit and loss FY2025 (PDF) · page 1 · line 4' }
      ]
    },
    s_opex: {
      type: 'finding', branch: 'b_overhead', width: 'third',
      title: 'Office and selling costs',
      subtitle: 'Office, sales and admin costs (not factory costs), FY2024 vs FY2025.',
      data: { headline: 'Office and selling costs grew 6.1%; sales grew 11.4%.', body: 'They went from $2,280,000 to $2,420,000 and fell as a share of sales, from 15.1% to 14.4%. They did not cause the profit fall.' },
      finding: 'Office costs are not the problem: they fell as a share of sales.',
      proof: [
        { figure: '$2,420,000 in FY2025', where: 'Profit and loss FY2025 (PDF) · page 1 · line 14' }
      ]
    },

    /* ---------- cash modules ---------- */
    s_cash_bridge: {
      type: 'waterfall', branch: 'b_loan', width: 'full',
      title: 'From profit to cash: why the bank balance fell $616,150 (FY2025)',
      subtitle: 'First bar = operating profit (gross profit − office and selling costs). Each bar = cash that moved for that reason. Last bar = change in the bank balance, from $1,284,600 to $668,450. The credit line costs 8.5% a year.',
      data: { unit: '$', steps: [
        { label: 'Operating profit', value: 881200, display: '$881,200', kind: 'start' },
        { label: 'Add back depreciation (no cash paid)', value: 524000, display: '+$524,000', kind: 'up' },
        { label: 'More stock and half-finished parts', value: -612000, display: '−$612,000', kind: 'down' },
        { label: 'Customers owe us more', value: -433700, display: '−$433,700', kind: 'down' },
        { label: 'We owe suppliers more', value: 118350, display: '+$118,350', kind: 'up' },
        { label: 'Two new Swiss lathes', value: -1120000, display: '−$1,120,000', kind: 'down' },
        { label: 'Equipment loan drawn', value: 800000, display: '+$800,000', kind: 'up' },
        { label: 'Loan principal repaid', value: -272000, display: '−$272,000', kind: 'down' },
        { label: 'Interest paid', value: -214000, display: '−$214,000', kind: 'down' },
        { label: 'Owner distributions', value: -288000, display: '−$288,000', kind: 'down' },
        { label: 'Change in bank balance', value: -616150, display: '−$616,150', kind: 'end' }
      ] },
      finding: 'Profit alone would have added cash; extra stock, unpaid invoices and $320,000 of the lathes paid from cash turned it into a $616,150 fall.',
      proof: [
        { figure: '$1,284,600 → $668,450', where: 'Bank statements FY2025 (PDF) · page 1 line 2 and page 24 line 31' },
        { figure: '$1,120,000 lathes, $800,000 loan', where: 'Fixed asset register (Excel) · sheet 2025 · rows 41–42' }
      ]
    },
    s_inventory: {
      type: 'stacked_bar', branch: 'b_stock', width: 'half',
      title: 'Stock by type at year end',
      subtitle: 'Each bar = stock value on 31 Dec, split into raw material, half-finished parts (work in progress) and finished parts waiting to ship. $96,400 of obsolete stock was written off in FY2025.',
      data: { unit: '$',
        categories: ['31 Dec 2024', '31 Dec 2025'],
        buckets: ['Raw material', 'Half-finished', 'Finished'],
        values: [[812000, 646000, 388000], [1046000, 958000, 454000]],
        displays: [['$812,000', '$646,000', '$388,000'], ['$1,046,000', '$958,000', '$454,000']],
        total_label: 'Total stock',
        totals_display: ['$1,846,000', '$2,458,000'] },
      finding: 'Stock grew $612,000: raw material from $812,000 to $1,046,000, and half-finished parts fastest, from $646,000 to $958,000.',
      proof: [
        { figure: '$2,458,000 on 31 Dec 2025', where: 'Inventory valuation (Excel) · sheet 31-Dec-2025 · cell H40' },
        { figure: '$1,846,000 on 31 Dec 2024', where: 'Inventory valuation (Excel) · sheet 31-Dec-2024 · cell H38' }
      ]
    },
    s_wip_age: {
      type: 'hbars', branch: 'b_stock', width: 'third',
      title: 'Half-finished work by age (31 Dec 2025)',
      subtitle: 'Bars = value of jobs started but not finished, by weeks since their first operation. Rows add to $958,000.',
      data: { unit: '$', rows: [
        { label: '0–2 weeks', value: 384000, display: '$384,000' },
        { label: '2–4 weeks', value: 226000, display: '$226,000' },
        { label: '4–8 weeks', value: 201000, display: '$201,000' },
        { label: 'Over 8 weeks', value: 147000, display: '$147,000', note: 'Old' }
      ], total: { label: 'Half-finished work', display: '$958,000' } },
      finding: '$147,000 of half-finished work is more than 8 weeks old.',
      proof: [
        { figure: '$147,000 over 8 weeks', where: 'Inventory valuation (Excel) · sheet WIP 31-Dec-2025 · rows 180–211' }
      ]
    },
    s_ageing: {
      type: 'stacked_bar', branch: 'b_paylate', width: 'half',
      title: 'What customers owe, by age (31 Dec 2025)',
      subtitle: 'Each bar = unpaid invoices for one customer group, split by days since the invoice date. Bars add to $2,814,200.',
      data: { unit: '$',
        categories: ['Northfield Hydraulics', 'Larkspur Pumps', 'Brightwater Valve Co.', 'Other 31 customers'],
        buckets: ['0–30 days', '31–60 days', '61–90 days', 'Over 90 days'],
        values: [
          [412000, 318500, 141200, 62300],
          [288400, 196000, 88600, 31000],
          [176500, 152300, 97400, 58000],
          [402600, 214400, 106000, 69000]
        ],
        displays: [
          ['$412,000', '$318,500', '$141,200', '$62,300'],
          ['$288,400', '$196,000', '$88,600', '$31,000'],
          ['$176,500', '$152,300', '$97,400', '$58,000'],
          ['$402,600', '$214,400', '$106,000', '$69,000']
        ],
        total_label: 'Total owed: $2,814,200',
        totals_display: ['$934,000', '$604,000', '$484,200', '$792,000'] },
      finding: '$653,500 is more than 60 days old, and the three biggest customers hold $478,500 of it.',
      proof: [
        { figure: '$653,500 over 60 days of $2,814,200', where: 'Receivables ageing (Excel) · sheet 31-Dec-2025 · totals row 46' }
      ]
    },
    s_days_trend: {
      type: 'line', branch: 'b_suppliers', width: 'third',
      title: 'Cash days at each quarter end',
      subtitle: 'Days at each quarter end, using the last 12 months of sales or cost of goods. Solid = days customers take to pay. Dashed = days stock is held. Dotted = days we take to pay suppliers.',
      data: { unit: 'days',
        labels: ['Q1 FY2024', 'Q2 FY2024', 'Q3 FY2024', 'Q4 FY2024', 'Q1 FY2025', 'Q2 FY2025', 'Q3 FY2025', 'Q4 FY2025'],
        series: [
          { name: 'Days customers take to pay', values: [55, 56, 57, 57, 58, 59, 60, 61], style: 'solid', displays: ['55 days', '56 days', '57 days', '57 days', '58 days', '59 days', '60 days', '61 days'] },
          { name: 'Days stock is held', values: [56, 57, 58, 59, 61, 63, 65, 66], style: 'dashed', displays: ['56 days', '57 days', '58 days', '59 days', '61 days', '63 days', '65 days', '66 days'] },
          { name: 'Days we take to pay suppliers', values: [33, 33, 32, 32, 31, 31, 30, 30], style: 'dotted', displays: ['33 days', '33 days', '32 days', '32 days', '31 days', '31 days', '30 days', '30 days'] }
        ] },
      finding: 'We pay suppliers only 2 days faster than a year ago; the squeeze comes from stock (+7 days) and customers (+4 days).',
      proof: [
        { figure: '30 days to pay suppliers (32 a year earlier)', where: 'Payables ageing (Excel) · sheet 31-Dec-2025 · cell D12' }
      ]
    },
    s_ontime: {
      type: 'line', branch: 'b_ontime', width: 'third',
      title: 'On-time delivery by month',
      subtitle: 'Share of order lines shipped on or before the promised date. Dashed = FY2024 (88.0% for the year). Solid = FY2025 (81.0%: 11,470 of 14,160 lines).',
      data: { unit: '%',
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [
          { name: 'FY2024', values: [89, 90, 88, 87, 88, 89, 87, 88, 87, 88, 87, 88], style: 'dashed', displays: ['89%', '90%', '88%', '87%', '88%', '89%', '87%', '88%', '87%', '88%', '87%', '88%'] },
          { name: 'FY2025', values: [88, 86, 84, 83, 81, 79, 82, 80, 77, 76, 78, 78], style: 'solid', displays: ['88%', '86%', '84%', '83%', '81%', '79%', '82%', '80%', '77%', '76%', '78%', '78%'] }
        ] },
      finding: 'On-time delivery fell from 88.0% in FY2024 to 81.0% in FY2025, lowest in October at 76%.',
      proof: [
        { figure: '11,470 of 14,160 order lines on time', where: 'Shipping log (CSV) · FY2025 · summary row 14,161' }
      ]
    },

    /* ---------- capacity decision modules ---------- */
    s_hours_5axis: {
      type: 'waterfall', branch: 'b_idle', width: 'full',
      title: 'Where the 5-axis cell’s 9,800 scheduled hours went (FY2025)',
      subtitle: 'First bar = scheduled hours. Stops = breakdowns, setups and waiting (uptime 64%). Slow running = time below full speed (speed 81%). Scrap = hours on parts later scrapped or reworked (good parts 91%). Last bar = good hours.',
      data: { unit: 'h', steps: [
        { label: 'Scheduled hours', value: 9800, display: '9,800 h', kind: 'start' },
        { label: 'Stops', value: -3528, display: '−3,528 h', kind: 'down' },
        { label: 'Slow running', value: -1192, display: '−1,192 h', kind: 'down' },
        { label: 'Scrap and rework', value: -457, display: '−457 h', kind: 'down' },
        { label: 'Good hours', value: 4623, display: '4,623 h', kind: 'end' }
      ] },
      finding: 'The cell lost 5,177 hours; stops alone took 3,528, more than a third of the scheduled time.',
      proof: [
        { figure: '3,528 stop hours', where: 'Machine log export (CSV) · 5-axis cell · FY2025 · summary row 366' }
      ]
    },
    s_downtime_heat: {
      type: 'heatmap', branch: 'b_recover', width: 'third',
      title: 'Stop hours on the 5-axis cell by weekday and shift (FY2025)',
      subtitle: 'Each cell = hours the cell was stopped (breakdowns, setups, waiting) in that shift, added up over FY2025. Darker = more hours. All cells add to 3,528 hours.',
      data: { unit: 'h',
        rows: ['Day shift', 'Evening shift'],
        cols: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'],
        values: [[248, 262, 270, 281, 296, 118], [318, 340, 352, 371, 392, 280]],
        scale_note: 'Lightest 118 h · darkest 392 h' },
      finding: 'The evening shift lost 2,053 hours against 1,475 on days, worst on Friday evenings, when no maintenance technician is on site.',
      proof: [
        { figure: '2,053 evening vs 1,475 day stop hours', where: 'Production log (Excel) · sheet Stops 2025 · rows 4–5, columns B–G' },
        { figure: 'No technician on evening shift', where: 'Staff rota (PDF) · 2025 · page 1 · maintenance row' }
      ]
    },
    s_options: {
      type: 'table', branch: 'b_recover', width: 'full',
      title: 'Three ways to get more 5-axis hours',
      subtitle: 'Cash needed and extra good hours a year for each option. A = assumption; D = worked out from your numbers; V = from a document.',
      data: {
        columns: ['Option', 'Cash needed', 'Extra good hours a year', 'Ready in'],
        rows: [
          ['Fix stops on the current cell: evening technician and quick-change fixtures', '$85,000 a year + $40,000 once (A)', '+1,845 if it reaches its best month, 66.0% (A)', '3–6 months'],
          ['Send urgent overflow work to a subcontractor', 'None up front; thinner margin per part (A)', 'As needed', '2–4 weeks'],
          ['Buy a second 5-axis machine', '$1,150,000 (supplier quote, V)', '+4,623 at today’s 47.2% (D)', '9–12 months']
        ] },
      finding: 'Fixing stops on the current cell could add about 1,845 hours for a fraction of the cash; a new machine adds 4,623 hours only if it runs as badly as the first.',
      proof: [
        { figure: '$1,150,000 quote', where: 'Supplier quote (PDF) · 5-axis machining centre · page 2 · line 14' }
      ]
    },
    s_backlog: {
      type: 'bars', branch: 'b_demand', width: 'third',
      title: 'Open 5-axis work waiting at each month end (FY2025)',
      subtitle: 'Bars = machine hours of confirmed orders not yet started on the 5-axis cell, at each month end. All lines together: 2,950 open hours on 31 Dec 2025.',
      data: { unit: 'h', stacked: false,
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [ { name: 'Open hours, 5-axis cell', values: [1120, 1180, 1240, 1310, 1360, 1420, 1470, 1540, 1610, 1700, 1780, 1860], style: 'solid', displays: ['1,120 h', '1,180 h', '1,240 h', '1,310 h', '1,360 h', '1,420 h', '1,470 h', '1,540 h', '1,610 h', '1,700 h', '1,780 h', '1,860 h'] } ] },
      finding: 'The 5-axis backlog grew every month, from 1,120 to 1,860 hours.',
      proof: [
        { figure: '1,860 open hours on 31 Dec 2025', where: 'Open order export (CSV) · 31-Dec-2025 · filter 5-axis · row 1,861' }
      ]
    },
    s_customers: {
      type: 'hbars', branch: 'b_demand', width: 'third',
      title: 'Sales by customer (FY2025)',
      subtitle: 'Bars = invoiced sales per customer in FY2025. The four rows add to total sales.',
      data: { unit: '$', rows: [
        { label: 'Northfield Hydraulics', value: 5220400, display: '$5,220,400', note: '31.0%' },
        { label: 'Larkspur Pumps', value: 3031200, display: '$3,031,200', note: '18.0%' },
        { label: 'Brightwater Valve Co.', value: 2189200, display: '$2,189,200', note: '13.0%' },
        { label: 'Other 31 customers', value: 6399200, display: '$6,399,200', note: '38.0%' }
      ], total: { label: 'Total sales', display: '$16,840,000' } },
      finding: 'One customer buys 31.0% of everything we make; the top three buy 62.0%.',
      proof: [
        { figure: '$5,220,400 (31.0%)', where: 'Sales register (Excel) · sheet FY2025 · customer subtotal row 2,318' }
      ]
    }
  },

  questions: [
    /* ===================== Q1: profit falling ===================== */
    {
      id: 'q1',
      question: 'Sales grew 11% last year. Why did profit fall by a third?',
      answer: 'Machines turned only 58.5% of their hours into good parts, two part families are sold below cost, and scrap grew; material prices and office costs are not the cause.',
      issue_tree: [
        { id: 'b_idle', label: 'Machines stood idle or ran slow, so each part carried more cost', status: 'proved', figure: 'OEE 58.5% (−4.1 pts)' },
        { id: 'b_quote', label: 'Some jobs are quoted below what they really cost', status: 'proved', figure: '−$281,000 on 2 families' },
        { id: 'b_scrap', label: 'Scrap and rework grew', status: 'proved', figure: '+1.4 pts of sales' },
        { id: 'b_material', label: 'Material prices rose and were not passed on', status: 'disproved', figure: '+0.4 pts only' },
        { id: 'b_overhead', label: 'Office costs grew faster than sales', status: 'disproved', figure: '+6.1% vs +11.4%' }
      ],
      hero: 's_bullet_cost',
      order: ['s_bullet_cost', 's_scrap_lines', 's_material', 's_opex', 's_gp_bridge', 's_family_margin', 's_bullet_lines', 's_overtime'],
      kpis: ['oee', 'gross_margin', 'cost_per_hour', 'scrap'],
      solutions_panel: {
        bottom_line: 'Profit fell because machines lost hours and two part families are priced below cost; re-quote those parts now and win back machine time, starting with the 5-axis cell.',
        what_went_wrong: [
          { text: 'Machines lost hours to stops, slow running and scrap, and overtime filled the gap', figure: 'OEE 58.5% (−4.1 pts)', tag: 'D' },
          { text: 'Manifolds and brackets now cost more to make than we charge', figure: '−$281,000', tag: 'D' },
          { text: 'Scrap and rework grew faster than sales', figure: '3.8% of sales (+1.4 pts)', tag: 'D' },
          { text: 'Overtime pay more than doubled', figure: '$412,300 (from $198,360)', tag: 'V' }
        ],
        actions: [
          { rank: 1, text: 'Re-quote hydraulic manifolds and mounting brackets at FY2025 actual cost plus margin before their next orders', owner: 'Sales manager', target: 'Manifold price above $148.20 and bracket price above $9.60 per part', by: '30 Nov 2026', strength: 'strong',
            why: 'Both families lost money in FY2025 and their actual cost per part is well above the quoted cost. It needs no spending and works on the next order.',
            proof: [
              { figure: '−$184,300 manifolds, −$96,700 brackets', where: 'Job cost report (Excel) · sheet FY2025 Jobs · summary rows 190–191' },
              { figure: '$148.20 vs $131.00 quoted', where: 'Quote log (Excel) · sheet Quotes 2025 · row 412' }
            ] },
          { rank: 2, text: 'Put a maintenance technician on the evening shift and fix the top stop reasons on the 5-axis cell', owner: 'Plant manager', target: '5-axis OEE from 47.2% back to its best month, 66.0%', by: '31 Mar 2027', strength: 'strong',
            why: 'The 5-axis cell is the furthest below its own best month, and the lost hours are being made up with overtime.',
            proof: [
              { figure: '47.2% vs 66.0% best month', where: 'Production log (Excel) · sheets OEE 2025 and OEE 2023 · cell H6' },
              { figure: '10,850 overtime hours vs 5,510', where: 'Payroll summaries FY2025 and FY2024 (PDF) · page 12 · line 4' }
            ] },
          { rank: 3, text: 'Start a daily scrap review on the 5-axis and 3-axis lines, with first-part inspection signed off before each run', owner: 'Quality lead', target: 'Scrap and rework back to 2.4% of sales', by: '30 Jun 2027', strength: 'moderate',
            why: 'Two lines make most of the scrap, and scrap was 2.4% of sales a year earlier, so the old level is within reach.',
            proof: [
              { figure: '$268,400 + $197,300 of $639,920', where: 'Scrap log (Excel) · sheet 2025 · totals row 1,204' },
              { figure: '2.4% of sales in FY2024', where: 'Profit and loss FY2024 (PDF) · page 3 · line 18' }
            ] },
          { rank: 4, text: 'Allow weekend overtime only for confirmed late orders', owner: 'Operations manager', target: 'Overtime back toward the FY2024 level of 5,510 hours', by: '31 Mar 2027', strength: 'weak',
            why: 'Overtime nearly doubled while machines lost hours in normal shifts, so part of it pays for lost time. It only works once the stops are fixed.',
            proof: [
              { figure: '10,850 hours, $412,300', where: 'Payroll summary FY2025 (PDF) · page 12 · line 4' }
            ] }
        ],
        turnaround: 'Scenario (A): if manifolds and brackets stop losing money (+$281,000) and scrap goes back to 2.4% of sales (+$235,760), gross profit would be about $3,817,960, or 22.7% of sales, before any gain in machine time. The changes overlap, so the real figure will be a little lower.',
        verdict: 'Fixable without new machines: the losses come from prices below cost and lost machine time, both in your control.',
        only_if: [
          'Customers accept new prices on manifolds and brackets',
          'The evening-shift stops have a fixable cause (cover, fixtures, upkeep), not a worn-out machine',
          'Order volume holds near FY2025 levels'
        ]
      },
      radar: [
        { headline: 'One customer is 31.0% of sales', figure: '$5,220,400',
          why: 'Losing or re-pricing this one customer would remove almost a third of sales, and it also owes us $934,000.',
          proof: [ { figure: '31.0% of FY2025 sales', where: 'Sales register (Excel) · sheet FY2025 · customer subtotal row 2,318' } ],
          next: 'List which other customers could use the freed capacity, and agree a price review date with this customer.' },
        { headline: 'Half-finished work older than 8 weeks', figure: '$147,000',
          why: 'Old work in progress often hides scrap or cancelled orders, and it ties up cash.',
          proof: [ { figure: '$147,000 over 8 weeks', where: 'Inventory valuation (Excel) · sheet WIP 31-Dec-2025 · rows 180–211' } ],
          next: 'Walk the floor with the planner and decide finish, rework or scrap for each old job.' }
      ],
      solutions: ['sol_machine_watch', 'sol_job_cost']
    },

    /* ===================== Q2: cash tight ===================== */
    {
      id: 'q2',
      question: 'Why is cash so tight when the order book is full?',
      answer: 'Cash fell $616,150 because $1,045,700 went into extra stock and unpaid invoices, and $320,000 of the new lathes was paid from cash.',
      issue_tree: [
        { id: 'b_stock', label: 'More money is stuck in stock and half-finished parts', status: 'proved', figure: '+$612,000' },
        { id: 'b_paylate', label: 'Customers are paying later', status: 'proved', figure: '57 → 61 days' },
        { id: 'b_loan', label: 'The new lathes were paid partly from cash', status: 'proved', figure: '$320,000 from cash' },
        { id: 'b_suppliers', label: 'Suppliers want paying sooner', status: 'disproved', figure: '−2 days only' },
        { id: 'b_ontime', label: 'Late deliveries delay our invoices', status: 'cant_tell', figure: 'Ship and invoice dates not linked' }
      ],
      hero: 's_bullet_cash',
      order: ['s_bullet_cash', 's_wip_age', 's_days_trend', 's_ontime', 's_cash_bridge', 's_inventory', 's_ageing'],
      kpis: ['ccc', 'otd', 'oee', 'gross_margin'],
      solutions_panel: {
        bottom_line: 'Cash is tight because $1,045,700 went into extra stock and unpaid invoices and $320,000 of the lathes came from cash; release old stock and collect overdue invoices first.',
        what_went_wrong: [
          { text: 'Stock and half-finished parts grew', figure: '+$612,000', tag: 'V' },
          { text: 'Customers took longer to pay', figure: '+$433,700 owed (61 days)', tag: 'D' },
          { text: 'Part of the new lathes was paid from cash', figure: '$320,000', tag: 'V' }
        ],
        actions: [
          { rank: 1, text: 'Finish, rework or scrap every half-finished job older than 8 weeks', owner: 'Plant manager', target: 'Clear the $147,000 of old half-finished work', by: '15 Dec 2026', strength: 'strong',
            why: 'These jobs tie up cash and are the quickest stock to turn into invoices.',
            proof: [ { figure: '$147,000 over 8 weeks', where: 'Inventory valuation (Excel) · sheet WIP 31-Dec-2025 · rows 180–211' } ] },
          { rank: 2, text: 'Call the three biggest customers about every invoice over 60 days and agree a payment date for each', owner: 'Finance manager', target: 'Collect the $653,500 over 60 days', by: '31 Jan 2027', strength: 'strong',
            why: 'A large share of what customers owe is over 60 days old, and three customers hold most of it.',
            proof: [
              { figure: '$653,500 over 60 days', where: 'Receivables ageing (Excel) · sheet 31-Dec-2025 · totals row 46' },
              { figure: '$478,500 with three customers', where: 'Receivables ageing (Excel) · sheet 31-Dec-2025 · rows 8–10' }
            ] },
          { rank: 3, text: 'Set a maximum stock level for each bar size and stop buying above it', owner: 'Purchasing lead', target: 'Raw material back to the year-earlier $812,000', by: '31 Mar 2027', strength: 'moderate',
            why: 'Raw material grew from $812,000 to $1,046,000, faster than sales.',
            proof: [ { figure: '$1,046,000 vs $812,000', where: 'Inventory valuation (Excel) · sheets 31-Dec-2025 and 31-Dec-2024 · raw material totals' } ] },
          { rank: 4, text: 'Ask the main bar-stock suppliers for longer payment terms', owner: 'Finance manager', target: 'Supplier days back to 36, our best quarter', by: '31 Mar 2027', strength: 'weak',
            why: 'We pay suppliers in 30 days and managed 36 before, but this depends on the suppliers agreeing.',
            proof: [ { figure: '30 days now, 36 in our best quarter', where: 'Payables ageing (Excel) · sheet 31-Dec-2025 · cell D12' } ] }
        ],
        turnaround: 'Scenario (A): clearing the old half-finished work ($147,000) and collecting the invoices over 60 days ($653,500) would bring in about $800,500, more than the $616,150 cash fell in FY2025. These are one-time gains, not yearly ones.',
        verdict: 'This is a timing problem more than a profit problem: the money is in stock and unpaid invoices, and it can be brought back.',
        only_if: [
          'The three big customers pay their overdue invoices without a dispute',
          'The old half-finished jobs can still be finished and sold, not only scrapped',
          'No new machine is bought from cash until stock days come down'
        ]
      },
      radar: [
        { headline: 'Loan payments take $486,000 a year', figure: '$486,000',
          why: 'Principal and interest paid in FY2025. At that pace, today’s cash of $668,450 would cover about 16 months of loan payments if nothing else came in or went out (forecast, A).',
          proof: [ { figure: '$272,000 principal, $214,000 interest', where: 'Loan statements (PDF) · equipment loans · page 2 · lines 3–4' } ],
          next: 'Build a 13-week cash forecast and review it with the bank before any new borrowing.' },
        { headline: 'One customer owes $934,000', figure: '$934,000',
          why: 'Northfield Hydraulics is 31.0% of sales and holds a third of what customers owe, so one late payment hits cash hard.',
          proof: [ { figure: '$934,000 owed, $203,500 over 60 days', where: 'Receivables ageing (Excel) · sheet 31-Dec-2025 · row 8' } ],
          next: 'Agree fixed payment dates with Northfield and price credit insurance.' }
      ],
      solutions: ['sol_wip_tracker']
    },

    /* ===================== Q3: buy a machine? ===================== */
    {
      id: 'q3',
      question: 'Should we buy a second 5-axis machine to clear the backlog?',
      answer: 'Not yet: getting the current 5-axis cell back to its own best month would add about 1,845 good hours a year, close to the 1,860-hour backlog, without a $1,150,000 machine.',
      issue_tree: [
        { id: 'b_idle', label: 'The 5-axis cell is already full', status: 'disproved', figure: '47.2% effective' },
        { id: 'b_recover', label: 'Lost hours can be won back on the machine we have', status: 'proved', figure: '2,053 evening stop hours' },
        { id: 'b_demand', label: 'The extra work will last', status: 'cant_tell', figure: 'Top customer = 31.0% of sales' },
        { id: 'b_loan', label: 'Cash can carry another machine loan', status: 'disproved', figure: 'Cash fell $616,150' }
      ],
      hero: 's_bullet_lines',
      order: ['s_bullet_lines', 's_downtime_heat', 's_backlog', 's_customers', 's_hours_5axis', 's_options', 's_cash_bridge'],
      kpis: ['oee', 'otd', 'ccc', 'cost_per_hour'],
      solutions_panel: {
        bottom_line: 'Do not buy yet: the 5-axis cell loses more hours than a second machine would add at today’s effectiveness; win back the evening-shift stops first and decide again in June 2027.',
        what_went_wrong: [
          { text: 'The 5-axis cell turns under half of its scheduled hours into good parts', figure: '47.2% (4,623 of 9,800 hours)', tag: 'D' },
          { text: 'Most stop time is on the evening shift', figure: '2,053 of 3,528 stop hours', tag: 'D' },
          { text: 'Cash already fell last year', figure: '−$616,150', tag: 'V' }
        ],
        actions: [
          { rank: 1, text: 'Cover the evening shift with a maintenance technician and add quick-change fixtures on the 5-axis cell', owner: 'Plant manager', target: 'Evening stop hours down to the day-shift level of 1,475 a year', by: '31 Mar 2027', strength: 'strong',
            why: 'The evening shift loses more hours than the day shift on every weekday, which points to cover and setups, not the machine.',
            proof: [ { figure: '2,053 evening vs 1,475 day stop hours', where: 'Production log (Excel) · sheet Stops 2025 · rows 4–5, columns B–G' } ] },
          { rank: 2, text: 'Hold the machine purchase and decide again after six months of tracked stops', owner: 'Owner', target: 'Decide with the 5-axis OEE at or above 66.0%', by: '30 Jun 2027', strength: 'strong',
            why: 'At today’s effectiveness the cell loses more hours than a second machine would add, and cash already fell last year.',
            proof: [
              { figure: '5,177 h lost vs 4,623 h a new machine adds', where: 'Machine log export (CSV) · 5-axis cell · FY2025 · summary row 366' },
              { figure: '$1,284,600 → $668,450 bank balance', where: 'Bank statements FY2025 (PDF) · page 1 line 2 and page 24 line 31' }
            ] },
          { rank: 3, text: 'Agree a 12-month volume plan with the top two customers before any capacity decision', owner: 'Sales manager', target: 'Signed forecasts covering the 1,860 backlog hours', by: '31 Mar 2027', strength: 'moderate',
            why: 'One customer is 31.0% of sales, so the backlog may not last if its orders move elsewhere.',
            proof: [ { figure: '31.0% of sales', where: 'Sales register (Excel) · sheet FY2025 · customer subtotal row 2,318' } ] },
          { rank: 4, text: 'Send urgent overflow 5-axis work to a trusted subcontractor while stops are fixed', owner: 'Operations manager', target: 'Backlog below the 1,860 hours of 31 Dec 2025', by: '31 Jan 2027', strength: 'weak',
            why: 'It clears urgent orders without new borrowing, but the margin on that work will be thin.',
            proof: [ { figure: '1,860 open hours on the 5-axis cell', where: 'Open order export (CSV) · 31-Dec-2025 · filter 5-axis · row 1,861' } ] }
        ],
        turnaround: 'Scenario (A): if the 5-axis cell reaches its own best month (66.0%), it makes about 6,468 good hours a year, 1,845 more than today. At $386.62 per good hour (sales minus materials, tooling and power), that is about $713,314 a year, if the extra parts sell.',
        verdict: 'A second machine may be right later, but not before the first one runs near its best month.',
        only_if: [
          'The evening-shift stops are fixable (cover, fixtures, upkeep)',
          'The backlog holds once the top customers confirm their orders',
          'Cash days come down before any new loan'
        ]
      },
      radar: [
        { headline: 'Overtime nearly doubled', figure: '10,850 hours',
          why: 'Overtime cost $412,300 in FY2025; part of it pays for lost machine time rather than extra output.',
          proof: [ { figure: '10,850 hours, $412,300', where: 'Payroll summary FY2025 (PDF) · page 12 · line 4' } ],
          next: 'Track overtime by line next to stop hours every week.' },
        { headline: 'Customers take 61 days to pay', figure: '61 days',
          why: 'A new machine loan would be paid from a cash cycle that is already getting longer (97 days).',
          proof: [ { figure: '$2,814,200 owed on 31 Dec 2025', where: 'Receivables ageing (Excel) · sheet 31-Dec-2025 · totals row 46' } ],
          next: 'Fix collections before taking on new loan payments.' }
      ],
      solutions: ['sol_machine_watch']
    }
  ],

  solutions: {
    /* ===================== machine sensors ===================== */
    sol_machine_watch: {
      problem: 'Machines lose 17,767 of 42,800 scheduled hours a year, and nobody sees why until the month is over.',
      tab: 'Machine hours lost',
      name: 'Live machine tracker with a 7 a.m. message',
      kinds: ['hardware', 'software', 'ai_assistant', 'automation'],
      why_it_keeps_happening: {
        text: 'Stops are written on paper at the end of a shift, if at all. Nobody can see which machine stopped, for how long or why while there is still time to act.',
        proof: [
          { figure: '3,528 stop hours on the 5-axis cell', where: 'Machine log export (CSV) · 5-axis cell · FY2025 · summary row 366' },
          { figure: '2,053 of them on the evening shift', where: 'Production log (Excel) · sheet Stops 2025 · rows 4–5, columns B–G' }
        ]
      },
      cost_of_waiting: {
        text: 'Another year at today’s effectiveness keeps the 5-axis cell 1,845 good hours short of its own best month, about the size of its backlog.',
        figure: '$713,314', tag: 'D',
        basis: '1,845 hours × $386.62 per good hour (sales minus materials, tooling and power), at FY2025 rates'
      },
      without_software: [
        'Put a stop sheet on each machine and add up the reasons every Friday.',
        'Give the evening shift a maintenance technician, or move planned upkeep to the day shift.',
        'Review the three longest stops in a short meeting every morning.'
      ],
      what_it_does: [
        'Clip-on power sensors on each machine record running, idle and stopped time every minute, with no wiring into the machine controls.',
        'Operators tap a stop reason on a tablet at the machine instead of writing it down.',
        'A live board shows each line against its own best month, by shift.',
        'At 7 a.m. an AI assistant sends the plant manager yesterday’s lost hours, the top reasons and what they cost.',
        'Lost hours are linked to the job list, so you see which late orders they cause.'
      ],
      before: 'Before: the plant manager learns at month end that the 5-axis cell ran under half of its hours.',
      after: 'After: a 7 a.m. message says the 5-axis cell lost 3 hours on last night’s evening shift waiting for a fixture, and names the order now at risk.',
      strength: 'moderate',
      change_mind: 'If the tracker shows most lost hours come from waiting for work or material, not from stops, faster repairs would win back less. Then scheduling and buying matter more.',
      projection: {
        baseline: {
          good_hours: { label: 'Good machine hours a year, all lines (FY2025)', value: 25033, display: '25,033 hours', tag: 'D' },
          oee: { label: 'Machine effectiveness (OEE), all lines', value: 58.5, display: '58.5%', tag: 'D' },
          backlog_hours: { label: 'Open orders waiting for machine time, all lines (31 Dec 2025)', value: 2950, display: '2,950 hours', tag: 'D' },
          margin_per_hour: { label: 'Sales minus materials, tooling and power, per good machine hour', value: 386.62, display: '$386.62', tag: 'D' },
          rev_per_hour: { label: 'Sales per good machine hour', value: 672.71, display: '$672.71', tag: 'D' },
          ot_hours: { label: 'Overtime hours paid (FY2025)', value: 10850, display: '10,850 hours', tag: 'V' },
          ot_rate: { label: 'Average overtime pay per hour', value: 38, display: '$38.00', tag: 'D' },
          paper_hours: { label: 'Staff time on production paperwork a year (time-clock code PAPER)', value: 1560, display: '1,560 hours', tag: 'V' },
          fte_hours: { label: 'Working hours in one full-time month', value: 160, display: '160 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'More good hours from the same machines', min: 5, max: 20, step: 1, default: 8, unit: '%',
            source: 'Range 5% to 20%. Deloitte says poor maintenance cuts productive capacity by 5% to 20%: that is the size of the loss, not a measured gain, so we use it only as the outer limit. Suppliers’ own case studies mostly report +11% to +23% (MachineMetrics, Guidewheel, Evocon, TeepTrak; supplier’s claims). Your own loss is far bigger: 17,767 of 42,800 scheduled hours.',
            url: 'https://www.deloitte.com/us/en/services/consulting/services/predictive-maintenance-and-the-smart-factory.html' },
          { id: 'adoption', label: 'Share of machine hours covered', min: 25, max: 100, step: 25, default: 50, unit: '%',
            source: 'Start with the 5-axis and 3-axis lines (55.6% of scheduled hours), then add the rest.' },
          { id: 'months', label: 'Months to go live', min: 3, max: 7, step: 1, default: 4, unit: 'months', source: 'Tivor engineering estimate (A): 10–14 weeks to go live, so 3–4 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 5, adoption: 25, months: 5 },
          expected: { effect: 8, adoption: 50, months: 4 },
          ambitious: { effect: 18, adoption: 100, months: 3 }
        },
        outputs: [
          { id: 'problem', label: 'Machine effectiveness (OEE), all lines', before: 'b.oee', after: 'b.oee*(1+l.effect/100*l.adoption/100)', format: 'pct1' },
          { id: 'extra', label: 'Extra good machine hours a year', formula: 'b.good_hours*l.effect/100*l.adoption/100', format: 'hours' },
          { id: 'gain', label: 'Extra profit per year', formula: 'min(o.extra,b.backlog_hours)*b.margin_per_hour + min(max(o.extra-b.backlog_hours,0),b.ot_hours)*b.ot_rate', format: 'money',
            note: 'Extra hours count as sales only up to the open-order backlog; hours beyond it only replace overtime.' },
          { id: 'revenue', label: 'Extra sales per year', formula: 'min(o.extra,b.backlog_hours)*b.rev_per_hour', format: 'money',
            note: 'From clearing more of the backlog at FY2025 prices.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.paper_hours*0.5*l.adoption/100/12', format: 'hours',
            note: 'Paperwork about stops and output that the sensors replace; we assume half of it goes.' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
            note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Poor maintenance costs 5% to 20% of productive capacity (the size of the loss); we assume seeing and fixing stops the same day wins back 5% to 20% more good hours', source: 'Deloitte, Predictive maintenance and the smart factory (size of the loss only; the gain is our assumption)', url: 'https://www.deloitte.com/us/en/services/consulting/services/predictive-maintenance-and-the-smart-factory.html' },
          { text: 'Suppliers’ own case studies mostly show +11% to +23%, and a few far more; these are best cases, so our expected view uses 8%', source: 'MachineMetrics, Carolina Precision case study (supplier’s claim)', url: 'https://machinemetrics.com/carolina-precision' },
          { text: 'Extra hours sell at FY2025 prices only up to the 2,950-hour open-order backlog; hours beyond it only cut overtime', source: 'Your open-order export, 31 Dec 2025' },
          { text: 'Half of today’s production paperwork goes away', source: 'MachineMetrics, Carolina Precision: 730 admin hours saved a year (supplier’s claim)', url: 'https://machinemetrics.com/carolina-precision' },
          { text: 'One full-time month = 160 working hours', source: 'Tivor working assumption' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: {
        status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026',
        cost_low: 120000, cost_high: 170000, cost_display: '$120,000–$170,000 (sample) [est]',
        running_monthly: 2400, weeks: '10–14 weeks',
        includes: [
          'Clip-on power sensors and wireless hubs for up to 40 machines',
          'Tablet app for stop reasons at each machine',
          'Live board by line and shift',
          '7 a.m. AI summary by email or text',
          'Link to the job list in your ERP',
          'Training for supervisors and operators'
        ],
      },
      fair_note: 'Tivor builds this and supplies and fits the machine sensors. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    /* ===================== quote vs actual ===================== */
    sol_job_cost: {
      problem: 'Two part families sold below cost in FY2025 (−$281,000), and quotes still use old cost rates.',
      tab: 'Parts sold below cost',
      name: 'Quote-versus-actual job cost checker',
      kinds: ['software', 'connection', 'ai_assistant'],
      why_it_keeps_happening: {
        text: 'Quotes are priced from shop rates set years ago. Actual job costs sit in the ERP, but nobody compares them with the quote once the job ships.',
        proof: [
          { figure: '$148.20 actual vs $131.00 quoted per manifold', where: 'Job cost report (Excel) · sheet FY2025 Jobs · rows 2–188' },
          { figure: 'Shop rates last changed March 2022', where: 'Quote sheet (Excel) · tab Rates · cell B2' }
        ]
      },
      cost_of_waiting: {
        text: 'If the two loss-making families keep today’s prices and costs for another year, they lose the same again.',
        figure: '$281,000', tag: 'D',
        basis: 'FY2025 loss on manifolds ($184,300) and brackets ($96,700), repeated for 12 months'
      },
      without_software: [
        'Re-quote manifolds and brackets from FY2025 actual costs before their next orders.',
        'Update the shop rates in the quote sheet every quarter.',
        'Compare actual and quoted cost on every large job at the weekly production meeting.'
      ],
      what_it_does: [
        'Reads finished jobs from your ERP and accounting system every night: hours, material, scrap and outside work.',
        'Puts each job’s actual cost next to its quote and flags gaps over 5%.',
        'Lists repeat part numbers that need a new price, with the cost evidence.',
        'Checks every new quote against the latest actual costs before it is sent.',
        'An AI assistant answers questions like “what did the last ten manifold jobs really cost?” in plain words.'
      ],
      before: 'Before: the owner finds out that a part family lost money when the year-end accounts arrive.',
      after: 'After: the day a job closes, the estimator sees it cost 13.1% more than quoted, why, and a suggested price for the next order.',
      strength: 'moderate',
      change_mind: 'If customers do not accept re-quoted prices on manifolds and brackets, less margin would come back. Then dropping or redesigning those parts matters more.',
      projection: {
        baseline: {
          repeat_sales: { label: 'Sales of repeat part numbers (FY2025)', value: 11620000, display: '$11,620,000', tag: 'D' },
          sales: { label: 'Sales (FY2025)', value: 16840000, display: '$16,840,000', tag: 'V' },
          gross_margin: { label: 'Gross margin (FY2025)', value: 19.6, display: '19.6%', tag: 'D' },
          family_loss: { label: 'Loss on manifolds and brackets (FY2025)', value: 281000, display: '$281,000', tag: 'D' },
          quote_hours: { label: 'Estimating and job-cost review time a year (time-clock code QUOTE)', value: 2080, display: '2,080 hours', tag: 'V' },
          fte_hours: { label: 'Working hours in one full-time month', value: 160, display: '160 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Margin won back on repeat work', min: 1, max: 3, step: 0.5, default: 1.5, unit: 'pts',
            source: 'Vendavo: pricing software captures 1% to 3% of extra gross margin (supplier’s claim). Pricefx: a manufacturer gained 2.5 points in 12 months (supplier’s claim).',
            url: 'https://www.vendavo.com/' },
          { id: 'adoption', label: 'Share of repeat work re-priced', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 6–9 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 1, adoption: 50, months: 4 },
          expected: { effect: 1.5, adoption: 75, months: 3 },
          ambitious: { effect: 2.5, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Gross margin', before: 'b.gross_margin', after: 'b.gross_margin + min(b.repeat_sales*l.effect/100*l.adoption/100, b.family_loss)/b.sales*100', format: 'pct1' },
          { id: 'gain', label: 'Extra profit per year', formula: 'min(b.repeat_sales*l.effect/100*l.adoption/100, b.family_loss)', format: 'money',
            note: 'Never more than the $281,000 the two loss-making families lost in FY2025.' },
          { id: 'revenue', label: 'Revenue effect per year', formula: 'o.gain', format: 'money',
            note: 'Treats the margin won back as higher prices with the same order volumes. Where the fix is a lower cost instead, sales stay the same.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.quote_hours*0.3*l.adoption/100/12', format: 'hours',
            note: 'Time spent pulling job costs together by hand; we assume 30% of it goes.' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
            note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Margin won back of 1 to 3 points on repeat work', source: 'Vendavo (supplier’s claim)', url: 'https://www.vendavo.com/' },
          { text: 'A manufacturer gained 2.5 margin points in 12 months with pricing software', source: 'Pricefx, Mabe case (supplier’s claim)', url: 'https://www.pricefx.com/' },
          { text: 'The gain is capped at the $281,000 lost on manifolds and brackets in FY2025', source: 'Capped by your own numbers: job cost report FY2025' },
          { text: 'Customers keep ordering the same amounts after re-quotes', source: 'Tivor working assumption; test it with the cautious view' },
          { text: '30% of job-costing time goes (quote suppliers report much larger cuts, from 2 hours to 15 minutes a quote)', source: 'Paperless Parts (supplier’s claim)', url: 'https://www.paperlessparts.com/' },
          { text: 'One full-time month = 160 working hours', source: 'Tivor working assumption' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: {
        status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026',
        cost_low: 40000, cost_high: 65000, cost_display: '$40,000–$65,000 (sample) [est]',
        running_monthly: 700, weeks: '6–9 weeks',
        includes: [
          'Nightly link to your ERP and QuickBooks',
          'Quote vs actual report per job and part family',
          'Re-price list for repeat parts',
          'Check on every new quote before it is sent',
          'AI assistant for job-cost questions',
          'Two training sessions'
        ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    /* ===================== barcode WIP and stock ===================== */
    sol_wip_tracker: {
      problem: 'Stock and half-finished parts grew $612,000 in FY2025, and $147,000 of half-finished work is more than 8 weeks old.',
      tab: 'Cash stuck in half-finished work',
      name: 'Barcode job and stock tracker',
      kinds: ['hardware', 'software', 'ai_assistant', 'connection', 'automation'],
      why_it_keeps_happening: {
        text: 'Jobs move between machines on paper travellers. Nobody can see which jobs are stuck or which bar stock is already on the shelf, so the team buys more and starts more.',
        proof: [
          { figure: '$958,000 half-finished at year end', where: 'Inventory valuation (Excel) · sheet WIP 31-Dec-2025 · cell H212' },
          { figure: '$147,000 older than 8 weeks', where: 'Inventory valuation (Excel) · sheet WIP 31-Dec-2025 · rows 180–211' }
        ]
      },
      cost_of_waiting: {
        text: 'Each year stock stays this high, the business pays interest on the stock held above last year’s 59 days and writes some of it off.',
        figure: '$118,560', tag: 'D',
        basis: 'About $260,700 of stock above last year’s 59 days (at FY2025 cost of goods) × 8.5% credit-line interest = $22,160, plus $96,400 of obsolete stock written off in FY2025'
      },
      without_software: [
        'Walk the floor every Monday and list every job that has not moved in two weeks.',
        'Set a maximum for each bar size and stop buying above it.',
        'Ship and invoice finished parts the day they pass inspection.'
      ],
      what_it_does: [
        'Prints a barcode on every job traveller and every stock bin.',
        'Operators scan a job when it starts and finishes at each machine, with a handheld or fixed scanner.',
        'Shows where every job is and how old it is, and raw stock against its reorder level.',
        'An AI assistant writes a Monday list of stuck jobs and of stock that has not moved in 90 days, with the likely reason and a suggested next step for each.',
        'Updates stock and job status in your ERP and QuickBooks automatically.'
      ],
      before: 'Before: half-finished parts pile up between machines, and old jobs turn up at the year-end count.',
      after: 'After: the planner sees every job’s place and age, and a Monday list names the jobs stuck for more than two weeks.',
      strength: 'weak',
      change_mind: 'If the old half-finished jobs are waiting for customer changes, not lost on the floor, tracking would free less cash. Then agreeing changes with customers matters more.',
      projection: {
        baseline: {
          inventory: { label: 'Stock and half-finished parts at year end (FY2025)', value: 2458000, display: '$2,458,000', tag: 'V' },
          stock_days: { label: 'Days stock is held', value: 66, display: '66 days', tag: 'D' },
          loc_rate: { label: 'Interest rate on the credit line', value: 8.5, display: '8.5%', tag: 'V' },
          writeoffs: { label: 'Obsolete stock written off (FY2025)', value: 96400, display: '$96,400', tag: 'V' },
          count_hours: { label: 'Time on stock counts and hunting for jobs a year (time-clock codes COUNT and EXPEDITE)', value: 1900, display: '1,900 hours', tag: 'V' },
          fte_hours: { label: 'Working hours in one full-time month', value: 160, display: '160 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Less stock and half-finished work', min: 10, max: 25, step: 5, default: 15, unit: '%',
            source: 'Netstock: customers reduce inventory by 10% to 25% (supplier’s claim). Katana: 30% fewer stock mismatches (supplier’s claim).',
            url: 'https://www.netstock.com/' },
          { id: 'adoption', label: 'Share of jobs and bins scanned', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–12 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 10, adoption: 50, months: 4 },
          expected: { effect: 15, adoption: 75, months: 3 },
          ambitious: { effect: 25, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Days stock is held', before: 'b.stock_days', after: 'b.stock_days*(1-l.effect/100*l.adoption/100)', format: 'number', suffix: ' days' },
          { id: 'cash', label: 'One-time cash freed from stock', formula: 'b.inventory*l.effect/100*l.adoption/100', format: 'money',
            note: 'Cash you get back once, as stock comes down. Not counted in the yearly profit below.' },
          { id: 'gain', label: 'Extra profit per year', formula: 'o.cash*b.loc_rate/100 + b.writeoffs*l.effect/100*l.adoption/100', format: 'money',
            note: 'Interest saved on the cash freed, plus fewer write-offs.' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money',
            note: 'None counted. This frees cash and cuts waste; it does not add sales. Faster shipping may help on-time delivery, but we have not counted that.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.count_hours*0.4*l.adoption/100/12', format: 'hours',
            note: 'Counting and hunting time; we assume 40% of it goes.' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
            note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Stock falls 10% to 25% for the same sales', source: 'Netstock (supplier’s claim)', url: 'https://www.netstock.com/' },
          { text: 'Fewer stock mismatches once every move is scanned', source: 'Katana: 30% fewer stock mismatches (supplier’s claim)', url: 'https://katanamrp.com/' },
          { text: 'Write-offs fall in line with stock', source: 'Tivor working assumption' },
          { text: '40% of counting and hunting time goes', source: 'Tivor working assumption [est]' },
          { text: 'One full-time month = 160 working hours', source: 'Tivor working assumption' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: {
        status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026',
        cost_low: 45000, cost_high: 70000, cost_display: '$45,000–$70,000 (sample) [est]',
        running_monthly: 500, weeks: '8–12 weeks',
        includes: [
          '12 handheld scanners, 6 fixed scanners and 2 label printers',
          'Barcoded job travellers and bin labels',
          'Job and stock board with age of every job',
          'Monday stuck-jobs and slow-stock list',
          'Two-way link to your ERP and QuickBooks',
          'Floor training for every shift'
        ],
      },
      fair_note: 'Tivor builds this and supplies and fits the scanners and label printers. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    }
  },

  caveats: [
    'Machine effectiveness (OEE), stop hours and backlog hours come from the production log, machine log export and open-order export, not from the accounts. They were checked against payroll hours, not against the machines themselves.',
    'Gross profit by part family uses the job cost report; factory overhead is shared out by machine hours.',
    'Staff time used in the projections comes from the FY2025 time-clock export: production paperwork 1,560 hours, estimating and job-cost review 2,080 hours, stock counts and hunting for jobs 1,900 hours.',
    'The ticks on the line chart are each line’s own best month in the last 3 years, not an industry figure.',
    'Targets in the plan come from your own figures (best month, best quarter, last year), never from outside benchmarks.',
    'Turnaround figures are scenarios (A). The changes overlap, so they do not simply add up.',
    'This is an analysis of your records, not an audit.'
  ],

  research: { sources: [
    { title: 'NAM: Facts About Manufacturing (expanded), updated 15 Sep 2026', url: 'https://nam.org/mfgdata/facts-about-manufacturing-expanded/' },
    { title: 'Evocon: World-class OEE, benchmarks from more than 50 countries (2024, updated 2026)', url: 'https://evocon.com/articles/world-class-oee-industry-benchmarks-from-more-than-50-countries/' },
    { title: 'Wikipedia: Overall equipment effectiveness', url: 'https://en.wikipedia.org/wiki/Overall_equipment_effectiveness' },
    { title: 'Wikipedia: Cash conversion cycle', url: 'https://en.wikipedia.org/wiki/Cash_conversion_cycle' },
    { title: 'James Moore & Co.: Manufacturing KPIs every owner should track (Feb 2026)', url: 'https://www.jmco.com/articles/manufacturing/manufacturing-kpis-every-owner-should-track/' },
    { title: 'Deloitte: Predictive maintenance and the smart factory', url: 'https://www.deloitte.com/us/en/services/consulting/services/predictive-maintenance-and-the-smart-factory.html' },
    { title: 'Reliamag: Predictive maintenance ROI benchmarks, what the studies show (summarises McKinsey 2017 and US DOE)', url: 'https://reliamag.com/guides/predictive-maintenance-roi-benchmarks-what-the-studies-show/' },
    { title: 'MachineMetrics: Carolina Precision case study (supplier’s claim)', url: 'https://machinemetrics.com/carolina-precision' },
    { title: 'MachineMetrics: home page customer results (supplier’s claims)', url: 'https://www.machinemetrics.com/' },
    { title: 'Guidewheel: home page customer results (supplier’s claims)', url: 'https://www.guidewheel.com/' },
    { title: 'TeepTrak: IIoT OEE case study, automotive supplier (supplier’s claim)', url: 'https://teeptrak.com/en/iiot-oee-monitoring-case-study-automotive-supplier/' },
    { title: 'Evocon: home page customer results (supplier’s claims)', url: 'https://evocon.com/' },
    { title: 'Vendavo: pricing software (supplier’s claims)', url: 'https://www.vendavo.com/' },
    { title: 'Pricefx: pricing software (supplier’s claims)', url: 'https://www.pricefx.com/' },
    { title: 'Paperless Parts: quoting software (supplier’s claims)', url: 'https://www.paperlessparts.com/' },
    { title: 'Netstock: inventory planning (supplier’s claims)', url: 'https://www.netstock.com/' },
    { title: 'Katana: manufacturing software for small makers (supplier’s claims)', url: 'https://katanamrp.com/' },
    { title: 'Atradius: B2B payment practices trends, India 2024', url: 'https://group.atradius.com/knowledge-and-research/reports/b2b-payment-practices-trends-india-2024' }
  ] }
});
