/* Tivor dashboard spec: Logistics & transport (sample data only; every name and number is made up).
   Format: design/dashboards/SPEC.md section 3. Research and sources: docs/80-industries/logistics.md.
   Vocabulary note: our screens say "corridor" (city pair) instead of the trade words, because two of those
   trade words are on the banned-word list (05-UI section 3.2). */
PGD.add({
  id: 'logistics', label: 'Logistics & transport',
  client: { name: 'Sample Freight Lines', country: 'IN', currency: 'INR', locale: 'en-IN' },
  period: { current: 'FY2025', options: ['FY2023', 'FY2024', 'FY2025', 'Q1 FY2026 (partial)', '3 years'] },
  trust: 'single',
  layout: 'cockpit', motif: { pattern: 'dashes', glyph: 'truck' },
  vocabulary: { unit: 'trip', units: 'trips', vehicle: 'truck', vehicles: 'trucks', corridor: 'corridor', corridors: 'corridors', distance: 'km', hired: 'market truck', hired_plural: 'market trucks' },

  kpis: [
    { id: 'rev_per_km', label: 'Revenue per km', value: '₹44.55', tag: 'D', definition: 'Own-truck freight ÷ all km run, loaded and empty (₹17,96,25,600 ÷ 40,32,000 km)', delta: '−₹1.89 vs FY2024', metric: 'revenue_per_km' },
    { id: 'cost_per_km', label: 'Running cost per km', value: '₹40.03', tag: 'D', definition: 'Diesel, tolls, drivers, tyres, repairs, insurance and permits ÷ all km run', delta: '+₹2.22 vs FY2024', metric: 'running_cost_per_km' },
    { id: 'empty_share', label: 'Empty km', value: '32.5%', tag: 'D', definition: 'Km run with no load ÷ all km run (GPS trip log)', delta: '+4.5 pts vs FY2024', metric: 'empty_km_share' },
    { id: 'mileage', label: 'Fuel mileage', value: '3.75 km per litre', tag: 'D', definition: 'All km run ÷ litres of diesel bought (fuel cards and pump bills)', delta: '−0.25 vs FY2024', metric: 'km_per_litre' },
    { id: 'dso', label: 'Days to collect', value: '71 days', tag: 'D', definition: 'Money owed by customers on 31 Mar 2025 ÷ revenue × 365', delta: '+11 days vs FY2024', metric: 'days_to_collect' },
    { id: 'rev_per_truck', label: 'Revenue per truck per month', value: '₹3,56,400', tag: 'D', definition: 'Own-truck freight ÷ 42 trucks ÷ 12 months', delta: '+₹9,000 vs FY2024', metric: 'revenue_per_truck_month' }
  ],

  basics: { opening: '₹1,86,40,000', money_in: '₹27,92,61,000', money_out: '₹28,61,16,000', closing: '₹1,17,85,000', tag: 'V' },

  sections: {
    s_corridors: {
      type: 'scatter', branch: 'b1', width: 'full',
      title: 'Six of eight corridors earn less per km than they cost',
      subtitle: 'Each dot is one corridor in FY2025. Across: own-truck freight ÷ all km run on that corridor (₹ per km). Up: diesel, tolls, drivers, tyres, repairs, insurance, permits, loan interest and depreciation ÷ the same km (₹ per km). Dots above the line lose money on every km. Fleet average: ₹44.55 earned and ₹45.24 spent per km.',
      data: {
        x_label: 'Revenue per km (₹)', y_label: 'Cost per km (₹)',
        points: [
          { label: 'Chennai–Bengaluru', x: 44.80, y: 46.10 },
          { label: 'Chennai–Hyderabad', x: 43.52, y: 44.20 },
          { label: 'Chennai–Coimbatore', x: 47.12, y: 45.80 },
          { label: 'Bengaluru–Pune', x: 42.00, y: 44.00 },
          { label: 'Hosur–Mumbai', x: 41.76, y: 43.60 },
          { label: 'Chennai–Kochi', x: 45.36, y: 46.40 },
          { label: 'Chennai–Vizag', x: 44.22, y: 45.10 },
          { label: 'Coimbatore–Kochi', x: 49.46, y: 47.60 }
        ],
        line: { label: 'Break-even (cost = revenue)', from: [41, 41], to: [50, 50] }
      },
      finding: 'Only Chennai–Coimbatore and Coimbatore–Kochi pay their way, and they are the two corridors with the least empty running (24.0% and 23.7%).',
      proof: [
        { figure: '₹45.24 per km', where: 'Tally ledgers (Excel) · sheet FY2025 · rows 12–96, ÷ GPS trip log km' },
        { figure: '40,32,000 km', where: 'GPS trip log (CSV) · FY2025 · 18,406 trips' }
      ]
    },

    s_bridge: {
      type: 'waterfall', branch: 'b1', width: 'half',
      title: 'From a ₹1,06,80,000 profit to a ₹43,34,400 loss',
      subtitle: 'Profit before tax, FY2024 to FY2025. Empty km is valued at FY2024 fuel mileage so the two diesel steps do not count the same rupee twice.',
      data: {
        unit: '₹',
        steps: [
          { label: 'FY2024 profit before tax', value: 10680000, display: '₹1,06,80,000', kind: 'start' },
          { label: 'Freight rate up from ₹64.50 to ₹66.00 per loaded km', value: 4082400, display: '+₹40,82,400', kind: 'up' },
          { label: 'Empty km up from 28.0% to 32.5%', value: -9437400, display: '−₹94,37,400', kind: 'down' },
          { label: 'Mileage down from 4.00 to 3.75 km per litre', value: -5980800, display: '−₹59,80,800', kind: 'down' },
          { label: 'Diesel price up ₹1.50 a litre', value: -1612800, display: '−₹16,12,800', kind: 'down' },
          { label: 'Market-truck margin down from 11.5% to 10.0%', value: -950400, display: '−₹9,50,400', kind: 'down' },
          { label: 'Tolls, drivers, other income and other costs (net)', value: -1115400, display: '−₹11,15,400', kind: 'down' },
          { label: 'FY2025 profit before tax', value: -4334400, display: '−₹43,34,400', kind: 'end' }
        ]
      },
      finding: 'Empty km and worse mileage together cost ₹1,54,18,200, more than the whole swing of ₹1,50,14,400.',
      proof: [
        { figure: '−₹43,34,400', where: 'Profit and loss FY2025 (PDF) · page 2 · line 31' },
        { figure: '₹1,06,80,000', where: 'Profit and loss FY2024 (PDF) · page 2 · line 31' }
      ]
    },

    s_empty: {
      type: 'line', branch: 'b1', width: 'third',
      title: 'Empty running climbed almost every month',
      subtitle: 'Empty km ÷ all km run, each month of FY2025 (GPS trip log). Dashed line: FY2024 full-year level.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [ { name: 'Empty km share', values: [28.0, 29.0, 31.0, 33.0, 33.0, 32.0, 31.0, 33.0, 34.0, 35.0, 36.0, 34.9], style: 'solid' } ],
        unit: '%', target: { value: 28.0, label: 'FY2024: 28.0%' }
      },
      finding: 'From 28.0% in April to 36.0% in February; the full year averaged 32.5%.',
      proof: [ { figure: '13,10,400 empty km', where: 'GPS trip log (CSV) · FY2025 · column empty_km, total row' } ]
    },

    s_fuel: {
      type: 'bullet', branch: 'b2', width: 'third',
      title: 'Older trucks drink the most diesel',
      subtitle: 'Km per litre by truck group, FY2025: all km ÷ litres bought. Target mark: each group\'s own best quarter in FY2024.',
      data: {
        rows: [
          { label: '32-ft, 2021–23 (16 trucks)', actual: 4.00, target: 4.20, max: 5, display: '4.00', target_display: '4.20' },
          { label: '32-ft, 2017–20 (12 trucks)', actual: 3.60, target: 3.95, max: 5, display: '3.60', target_display: '3.95' },
          { label: '20-tonne, 2020–23 (8 trucks)', actual: 3.84, target: 4.10, max: 5, display: '3.84', target_display: '4.10' },
          { label: '20-tonne, 2016–19 (6 trucks)', actual: 3.28, target: 3.70, max: 5, display: '3.28', target_display: '3.70' }
        ]
      },
      finding: 'Every group is below its own best quarter; fleet mileage fell to 3.75 km per litre, and the extra diesel against 4.00 cost ₹59,80,800.',
      proof: [
        { figure: '10,75,200 litres', where: 'Fuel card statements (PDF) · 12 files · totals page, plus pump bills (Excel) · sheet FY2025 · row 1,412' },
        { figure: '₹9,56,92,800', where: 'Tally ledger "Diesel" (Excel) · sheet FY2025 · closing row' }
      ]
    },

    s_costkm: {
      type: 'stacked_bar', branch: 'b2', width: 'third',
      title: 'Diesel drove most of the rise in cost per km',
      subtitle: 'All-in own-truck cost per km run (₹), FY2024 and FY2025. Parts add to the total shown.',
      data: {
        categories: ['FY2024', 'FY2025'],
        buckets: ['Diesel', 'Tolls', 'Drivers', 'Tyres and repairs', 'Insurance and permits', 'Loan interest and depreciation'],
        values: [ [21.88, 5.40, 4.45, 5.00, 1.08, 5.60], [23.73, 5.50, 4.60, 5.10, 1.10, 5.21] ],
        unit: '₹ per km', total_label: 'FY2024 ₹43.41 · FY2025 ₹45.24'
      },
      finding: 'Cost per km rose ₹1.83; diesel alone rose ₹1.85, while loan interest and depreciation per km fell.',
      proof: [ { figure: '₹23.73 diesel per km', where: '₹9,56,92,800 diesel ÷ 40,32,000 km (Tally ledger and GPS trip log)' } ]
    },

    s_monthly: {
      type: 'bars', branch: 'b1', width: 'half',
      title: 'Costs overtook revenue from June',
      subtitle: 'Solid: revenue billed in the month (freight, market-truck trips, detention). Outline: all costs booked in the month, including loan interest and depreciation. FY2025, ₹.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'Revenue', values: [21269000, 20756000, 18963000, 18450000, 19219000, 20244000, 21525000, 21013000, 20756000, 21269000, 21525000, 21011000], style: 'solid' },
          { name: 'All costs', values: [20708000, 20420000, 19040000, 18899000, 19687000, 20531000, 21613000, 21524000, 21472000, 22218000, 22486000, 21736400], style: 'outline' }
        ],
        unit: '₹', stacked: false
      },
      finding: 'April and May made money; every month from June lost money, worst in February.',
      proof: [
        { figure: '₹24,60,00,000 revenue', where: 'Sales register (Excel) · sheet FY2025 · total row 2,214' },
        { figure: '₹25,03,34,400 costs', where: 'Profit and loss FY2025 (PDF) · page 2 · line 29' }
      ]
    },

    s_custdays: {
      type: 'scatter', branch: 'c1', width: 'full',
      title: 'The two biggest debts are also the slowest',
      subtitle: 'Each dot is one customer (or group) on 31 Mar 2025. Across: days to collect = money owed ÷ that customer\'s FY2025 revenue × 365. Up: money owed (₹ lakh). Line: the 45 days agreed in most contracts.',
      data: {
        x_label: 'Days to collect', y_label: 'Owed on 31 Mar 2025 (₹ lakh)',
        points: [
          { label: 'Cement maker', x: 87.1, y: 146.8 },
          { label: 'Steel trader', x: 71.9, y: 82.4 },
          { label: 'FMCG distributor', x: 47.3, y: 44.6 },
          { label: 'Tyre maker', x: 100.9, y: 61.2 },
          { label: 'Paper mill', x: 59.1, y: 27.9 },
          { label: 'Other 31 customers', x: 61.3, y: 115.62 }
        ],
        line: { label: 'Agreed credit: 45 days', from: [45, 0], to: [45, 160] }
      },
      finding: 'Every customer pays later than 45 days; the cement maker owes ₹1,46,80,000 and takes 87.1 days, the tyre maker owes ₹61,20,000 and takes 100.9 days.',
      proof: [
        { figure: '₹4,78,52,000 owed', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · total row 44' },
        { figure: '45 days', where: 'Customer contracts (PDF) · cement maker contract · page 3 · clause 7.2' }
      ]
    },

    s_ageing: {
      type: 'stacked_bar', branch: 'c1', width: 'third',
      title: '₹1,88,30,000 is more than 60 days old',
      subtitle: 'Money owed on 31 Mar 2025 by customer, split by days since the bill (₹). Buckets add to each customer\'s total; customers add to ₹4,78,52,000.',
      data: {
        categories: ['Cement maker', 'Steel trader', 'FMCG distributor', 'Tyre maker', 'Paper mill', 'Other 31'],
        buckets: ['0–30 days', '31–60 days', '61–90 days', '90+ days'],
        values: [
          [3820000, 3460000, 4110000, 3290000],
          [2710000, 2430000, 1980000, 1120000],
          [2640000, 1510000, 310000, 0],
          [980000, 1240000, 1730000, 2170000],
          [1210000, 920000, 430000, 230000],
          [4930000, 3172000, 1840000, 1620000]
        ],
        unit: '₹', total_label: 'Total owed ₹4,78,52,000'
      },
      finding: '₹84,30,000 is more than 90 days old, and the tyre maker alone owes ₹21,70,000 of it.',
      proof: [ { figure: '₹84,30,000 over 90 days', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · column F, total row 44' } ]
    },

    s_pod: {
      type: 'timeline', branch: 'c2', width: 'third',
      title: 'Bills wait for paper PODs',
      subtitle: 'Average days from delivery to cash, FY2025. Hatched: signed proof of delivery (POD) travelling back to the office. Outline: raising the bill. Solid: waiting for payment after the bill. 1 step = 20 days.',
      data: {
        axis: ['Day 0', '20', '40', '60', '80', '100', '120'],
        items: [
          { label: 'Cement maker', segments: [ { from: 0, to: 0.55, label: 'POD 11 days', style: 'hatched' }, { from: 0.55, to: 0.65, label: 'Bill 2 days', style: 'outline' }, { from: 0.65, to: 5.0, label: 'Paid after 87 days', style: 'solid' } ] },
          { label: 'Steel trader', segments: [ { from: 0, to: 0.4, label: 'POD 8 days', style: 'hatched' }, { from: 0.4, to: 0.5, label: 'Bill 2 days', style: 'outline' }, { from: 0.5, to: 4.1, label: 'Paid after 72 days', style: 'solid' } ] },
          { label: 'FMCG distributor', segments: [ { from: 0, to: 0.25, label: 'POD 5 days', style: 'hatched' }, { from: 0.25, to: 0.3, label: 'Bill 1 day', style: 'outline' }, { from: 0.3, to: 2.65, label: 'Paid after 47 days', style: 'solid' } ] },
          { label: 'Tyre maker', segments: [ { from: 0, to: 0.7, label: 'POD 14 days', style: 'hatched' }, { from: 0.7, to: 0.85, label: 'Bill 3 days', style: 'outline' }, { from: 0.85, to: 5.9, label: 'Paid after 101 days', style: 'solid' } ], note: '118 days from delivery to cash' },
          { label: 'Paper mill', segments: [ { from: 0, to: 0.35, label: 'POD 7 days', style: 'hatched' }, { from: 0.35, to: 0.45, label: 'Bill 2 days', style: 'outline' }, { from: 0.45, to: 3.4, label: 'Paid after 59 days', style: 'solid' } ] },
          { label: 'Other 31 customers', segments: [ { from: 0, to: 0.45, label: 'POD 9 days', style: 'hatched' }, { from: 0.45, to: 0.55, label: 'Bill 2 days', style: 'outline' }, { from: 0.55, to: 3.6, label: 'Paid after 61 days', style: 'solid' } ] }
        ]
      },
      finding: 'A POD takes 9.1 days on average (weighted by revenue) to reach the office, so every bill starts late.',
      proof: [
        { figure: '9.1 days', where: 'Trip register (Excel) · sheet FY2025 · delivery date vs POD received date, 18,406 rows' },
        { figure: '₹18,40,000 credit notes', where: 'Credit note register (Excel) · sheet FY2025 · rows 3–60, reason "POD missing"' }
      ]
    },

    s_customers: {
      type: 'hbars', branch: 'c3', width: 'third',
      title: 'One customer brings a quarter of revenue',
      subtitle: 'FY2025 revenue by customer (₹), freight plus detention. Rows add to total revenue.',
      data: {
        unit: '₹',
        rows: [
          { label: 'Cement maker', value: 61500000, display: '₹6,15,00,000', note: '25.0%' },
          { label: 'Steel trader', value: 41820000, display: '₹4,18,20,000', note: '17.0%' },
          { label: 'FMCG distributor', value: 34440000, display: '₹3,44,40,000', note: '14.0%' },
          { label: 'Tyre maker', value: 22140000, display: '₹2,21,40,000', note: '9.0%' },
          { label: 'Paper mill', value: 17220000, display: '₹1,72,20,000', note: '7.0%' },
          { label: 'Other 31 customers', value: 68880000, display: '₹6,88,80,000', note: '28.0%' }
        ],
        total: { label: 'Total revenue', display: '₹24,60,00,000' }
      },
      finding: 'The top three customers bring 56.0% of revenue and owe ₹2,73,80,000 of the ₹4,78,52,000 owed.',
      proof: [ { figure: '₹6,15,00,000', where: 'Sales register (Excel) · sheet FY2025 · filter customer "Cement maker" · subtotal row 612' } ]
    },

    s_bank: {
      type: 'line', branch: 'c3', width: 'half',
      title: 'The bank balance never reached one month of payments',
      subtitle: 'Bank balance at each month end, FY2025 (₹, bank statements). Dashed line: one month of payments (money out ₹28,61,16,000 ÷ 12).',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [ { name: 'Month-end balance', values: [17420000, 16190000, 13840000, 12210000, 10980000, 9860000, 11230000, 10640000, 9520000, 10260000, 10890000, 11785000], style: 'solid' } ],
        unit: '₹', target: { value: 23843000, label: 'One month of payments: ₹2,38,43,000' }
      },
      finding: 'The balance fell from ₹1,86,40,000 to ₹1,17,85,000 and was lowest in December at ₹95,20,000.',
      proof: [ { figure: '₹1,17,85,000', where: 'Bank statement March 2025 (PDF) · page 6 · closing balance line' } ]
    },

    s_cash_note: {
      type: 'finding', branch: 'c2', width: 'half',
      title: 'What the slow paper costs',
      subtitle: 'Worked out from the trip register and the credit note register, FY2025.',
      data: {
        headline: 'Missing PODs cost ₹18,40,000 in credit notes',
        body: 'When a customer says a load arrived short or late and we cannot show a signed POD, we give a credit note. In FY2025 that happened 58 times. A photo POD taken at delivery would have shown the signature, the time and the place.'
      },
      finding: 'Fifty-eight credit notes worth ₹18,40,000 were given only because a POD could not be found.',
      proof: [ { figure: '58 credit notes', where: 'Credit note register (Excel) · sheet FY2025 · rows 3–60, reason "POD missing"' } ]
    },

    s_trucks: {
      type: 'scatter', branch: 'd1', width: 'full',
      title: 'Only the busiest new trucks beat the market-truck rate',
      subtitle: 'Each dot is one truck in FY2025 (10 sample trucks across all four groups). Across: loaded km per month. Up: all-in cost per loaded km (₹) = running costs, insurance, loan interest and depreciation ÷ loaded km. Line: what we pay market trucks, ₹59.40 per loaded km.',
      data: {
        x_label: 'Loaded km per month', y_label: 'Cost per loaded km (₹)',
        points: [
          { label: 'Truck 08 · 32-ft 2023', x: 7488, y: 53.92 },
          { label: 'Truck 03 · 32-ft 2022', x: 7144, y: 55.98 },
          { label: 'Truck 05 · 32-ft 2022', x: 6808, y: 57.87 },
          { label: 'Truck 11 · 32-ft 2021', x: 6570, y: 58.98 },
          { label: 'Truck 14 · 32-ft 2020', x: 5880, y: 64.66 },
          { label: 'Truck 29 · 20-t 2021', x: 5520, y: 64.59 },
          { label: 'Truck 17 · 32-ft 2018', x: 5427, y: 68.68 },
          { label: 'Truck 40 · 20-t 2019', x: 4810, y: 73.56 },
          { label: 'Truck 22 · 20-t 2017', x: 4278, y: 80.08 },
          { label: 'Truck 34 · 20-t 2016', x: 3894, y: 85.14 }
        ],
        line: { label: 'Market-truck rate ₹59.40 per loaded km', from: [3500, 59.40], to: [8000, 59.40] }
      },
      finding: 'A truck beats the market-truck rate only above about 6,500 loaded km a month; the fleet average is 5,400.',
      proof: [
        { figure: '₹67.02 per loaded km (fleet)', where: '₹18,24,14,400 all-in own-truck cost ÷ 27,21,600 loaded km (Tally ledgers and GPS trip log)' },
        { figure: '₹59.40 per loaded km', where: 'Market-truck hire ₹5,70,24,000 ÷ 9,60,000 loaded km (lorry hire register (Excel) · sheet FY2025 · total row)' }
      ]
    },

    s_hirecost: {
      type: 'bars', branch: 'd1', width: 'third',
      title: 'Hiring is cheaper on every big corridor',
      subtitle: 'Cost per loaded km (₹), FY2025. Solid: own trucks, all-in (cost per km ÷ share of km loaded). Hatched: market trucks (hire paid ÷ loaded km).',
      data: {
        labels: ['Chennai–Bengaluru', 'Chennai–Hyderabad', 'Bengaluru–Pune', 'Hosur–Mumbai'],
        series: [
          { name: 'Own trucks', values: [65.86, 69.06, 73.33, 75.17], style: 'solid' },
          { name: 'Market trucks', values: [57.60, 61.20, 63.00, 64.80], style: 'hatched' }
        ],
        unit: '₹ per loaded km', stacked: false
      },
      finding: 'Own trucks cost ₹7.86 to ₹10.37 more per loaded km than market trucks on the four busiest corridors, mainly because they come back empty.',
      proof: [ { figure: '₹65.86 per loaded km', where: '₹46.10 per km ÷ 70.0% of km loaded, Chennai–Bengaluru (GPS trip log · corridor filter)' } ]
    },

    s_util: {
      type: 'line', branch: 'd2', width: 'third',
      title: 'Trucks run 8,000 km a month, but only 5,400 loaded',
      subtitle: 'Average km per truck per month, FY2025 (GPS trip log). Solid: all km. Dashed: loaded km. Dotted line: 9,000 km, what the busiest trucks reach.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'All km per truck', values: [8300, 8100, 7400, 7200, 7500, 7900, 8400, 8200, 8100, 8300, 8400, 8200], style: 'solid' },
          { name: 'Loaded km per truck', values: [5976, 5751, 5106, 4824, 5025, 5372, 5796, 5494, 5346, 5395, 5376, 5339], style: 'dashed' }
        ],
        unit: 'km', target: { value: 9000, label: 'Busiest trucks: 9,000 km' }
      },
      finding: 'The trucks are on the road; the gap is the 2,600 km a month they run empty.',
      proof: [ { figure: '96,000 km per truck', where: 'GPS trip log (CSV) · FY2025 · 40,32,000 km ÷ 42 trucks' } ]
    },

    s_buy_table: {
      type: 'table', branch: 'd3', width: 'half',
      title: 'Six more trucks would cost more than hiring today',
      subtitle: 'Moving the same 3,88,800 loaded km a year: six new trucks at today\'s fleet cost and empty share, against market trucks at today\'s rate.',
      data: {
        columns: ['', 'Buy 6 trucks now', 'Keep hiring market trucks'],
        rows: [
          ['Loaded km moved per year', '3,88,800', '3,88,800'],
          ['All km run per year', '5,76,000', 'not ours'],
          ['Cost per loaded km', '₹67.02', '₹59.40'],
          ['Cost per year', '₹2,60,58,240', '₹2,30,94,720'],
          ['Cash needed now (20% down payment)', '₹50,40,000', '₹0'],
          ['Empty-km share where buying breaks even', '23.8%', '—']
        ],
        total: ['Difference per year', '−₹29,63,520 (buying costs more)', '']
      },
      finding: 'Buying costs ₹29,63,520 a year more than hiring until empty running falls below 23.8%.',
      proof: [
        { figure: '₹45.24 per km', where: 'Fleet all-in cost per km, FY2025 (Tally ledgers ÷ GPS trip log km)' },
        { figure: '₹42,00,000 per truck', where: 'Dealer quotation (PDF) · 32-ft truck · page 1 · line 4' }
      ]
    },

    s_buy_note: {
      type: 'finding', branch: 'd2', width: 'half',
      title: 'When buying would make sense',
      subtitle: 'Worked out from the table on this page.',
      data: {
        headline: 'Fill the trucks you have before buying more',
        body: 'At 25.0% empty km, six new trucks would still cost ₹3,97,440 a year more than hiring. Below 23.8% they start to pay. The two corridors already near that level are Chennai–Coimbatore (24.0%) and Coimbatore–Kochi (23.7%).'
      },
      finding: 'Buying only starts to pay once empty km is below 23.8%; today it is 32.5%.',
      proof: [ { figure: '23.8%', where: '1 − (₹45.24 ÷ ₹59.40), from the table above' } ]
    }
  },

  questions: [
    {
      id: 'q1', question: 'Why did we make a loss this year when we moved more freight?',
      answer: 'Our own trucks ran more km empty and burned more diesel per km, and that cost more than the higher freight rates brought in.',
      issue_tree: [
        { id: 'b1', label: 'More km were run empty', status: 'proved', figure: '28.0% → 32.5%' },
        { id: 'b2', label: 'Diesel per km went up', status: 'proved', figure: '4.00 → 3.75 km per litre' },
        { id: 'b3', label: 'Freight rates fell', status: 'disproved', figure: '+₹1.50 per loaded km' },
        { id: 'b4', label: 'Market-truck trips lost money', status: 'disproved', figure: '+₹63,36,000 margin' },
        { id: 'b5', label: 'Tyres and repairs got out of hand', status: 'cant_tell', figure: 'Job cards missing for 9 of 42 trucks' }
      ],
      hero: 's_corridors',
      order: ['s_corridors', 's_empty', 's_fuel', 's_costkm', 's_bridge', 's_monthly'],
      kpis: ['rev_per_km', 'cost_per_km', 'empty_share', 'mileage'],
      solutions_panel: {
        bottom_line: 'The loss of ₹43,34,400 came from empty km and diesel, not from prices: fix those two and the year turns back to a profit.',
        what_went_wrong: [
          { text: 'Empty running rose from 28.0% to 32.5% of all km', figure: '−₹94,37,400', tag: 'D' },
          { text: 'Fuel mileage fell from 4.00 to 3.75 km per litre', figure: '−₹59,80,800', tag: 'D' },
          { text: 'Six of eight corridors cost more per km than they earn', figure: '₹45.24 cost vs ₹44.55 revenue per km', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Book a return load before a truck leaves on the four busiest corridors', owner: 'Operations manager', target: 'Empty km back to 28.0%', by: '31 Mar 2027', strength: 'strong',
            why: 'Empty km rose from 28.0% to 32.5% and cost ₹94,37,400; the two corridors near 24.0% are the only ones that make money.',
            proof: [ { figure: '32.5%', where: 'GPS trip log (CSV) · FY2025 · 13,10,400 empty km ÷ 40,32,000 km' }, { figure: '−₹94,37,400', where: 'Profit bridge on this page, step 3' } ] },
          { rank: 2, text: 'Match every fuel bill to the km run, truck by truck, every week', owner: 'Fleet supervisor', target: 'Mileage back to 4.00 km per litre', by: '31 Dec 2026', strength: 'strong',
            why: 'Mileage fell to 3.75 km per litre in every truck group, and the extra diesel against 4.00 cost ₹59,80,800.',
            proof: [ { figure: '10,75,200 litres', where: 'Fuel card statements (PDF) · 12 files · totals page' }, { figure: '₹59,80,800', where: '67,200 extra litres × ₹89.00 (fuel card statements)' } ] },
          { rank: 3, text: 'Re-price or drop the two worst corridors, Bengaluru–Pune and Hosur–Mumbai', owner: 'Owner', target: 'Revenue at least equal to cost per km on each', by: '30 Jun 2027', strength: 'moderate',
            why: 'They earn ₹42.00 and ₹41.76 per km but cost ₹44.00 and ₹43.60, and run 40.0% and 42.0% empty.',
            proof: [ { figure: '₹42.00 vs ₹44.00 per km', where: 'Corridor chart on this page · Bengaluru–Pune' } ] },
          { rank: 4, text: 'Collect the missing job cards for repairs and tyres', owner: 'Workshop head', target: 'A job card for every repair on all 42 trucks', by: '31 Dec 2026', strength: 'weak',
            why: 'Job cards are missing for 9 of 42 trucks, so we cannot tell if repairs are part of the problem.',
            proof: [ { figure: '9 of 42 trucks', where: 'Workshop job card file (Excel) · sheet FY2025 · trucks with no entries' } ] }
        ],
        turnaround: 'If empty km returns to 28.0% [A] and mileage returns to 4.00 km per litre [A], the two costs fall by ₹1,54,18,200 and profit before tax moves from −₹43,34,400 to about ₹1,10,83,800 [A]. The two changes overlap a little, so treat this as the most they can add.',
        verdict: 'The business is sound on price. The loss is a planning and fuel problem that the team can fix within a year.',
        only_if: [ 'Return loads are booked before trucks leave, not after they arrive', 'Fuel is checked weekly per truck, not at year end', 'No new trucks are bought while empty km is above 23.8%' ]
      },
      radar: [
        { headline: 'One customer is a quarter of revenue', figure: '25.0%', why: 'If the cement maker cut volume, a quarter of revenue would go with it.', proof: [ { figure: '₹6,15,00,000 of ₹24,60,00,000', where: 'Sales register (Excel) · sheet FY2025 · subtotal row 612' } ], next: 'Win two mid-sized customers on the corridors that already make money.' },
        { headline: 'Missing PODs cost ₹18,40,000 in credit notes', figure: '₹18,40,000', why: 'This money was lost even though the loads were delivered.', proof: [ { figure: '58 credit notes', where: 'Credit note register (Excel) · sheet FY2025 · rows 3–60' } ], next: 'Take a photo POD at every delivery.' }
      ],
      solutions: ['sol_returnload', 'sol_fuel']
    },

    {
      id: 'q2', question: 'Why are we always short of cash when sales keep growing?',
      answer: 'Customers take 71 days to pay, paper PODs delay every bill by about 9 days, and the loss-making year drained the bank.',
      issue_tree: [
        { id: 'c1', label: 'Customers take longer to pay', status: 'proved', figure: '71 days (60 in FY2024)' },
        { id: 'c2', label: 'Bills go out late because PODs arrive late', status: 'proved', figure: '9.1 days per POD' },
        { id: 'c3', label: 'The loss drained the bank', status: 'proved', figure: '₹1,86,40,000 → ₹1,17,85,000' },
        { id: 'c4', label: 'Truck loan repayments rose', status: 'cant_tell', figure: 'Lender statements not sent' }
      ],
      hero: 's_custdays',
      order: ['s_custdays', 's_ageing', 's_pod', 's_customers', 's_bank', 's_cash_note'],
      kpis: ['dso', 'rev_per_truck', 'empty_share', 'cost_per_km'],
      solutions_panel: {
        bottom_line: 'Cash is short because ₹4,78,52,000 sits with customers, and ₹1,88,30,000 of it is more than 60 days old.',
        what_went_wrong: [
          { text: 'Money owed for more than 60 days', figure: '₹1,88,30,000', tag: 'D' },
          { text: 'A paper POD takes this long to reach the office', figure: '9.1 days', tag: 'D' },
          { text: 'Credit notes given because a POD was missing', figure: '₹18,40,000', tag: 'V' },
          { text: 'Bank balance fell over the year', figure: '₹1,86,40,000 → ₹1,17,85,000', tag: 'V' }
        ],
        actions: [
          { rank: 1, text: 'Chase everything over 90 days, customer by customer, starting with the tyre maker', owner: 'Accounts head', target: 'Collect ₹42,15,000 (half of the ₹84,30,000)', by: '31 Dec 2026', strength: 'strong',
            why: '₹84,30,000 is more than 90 days old, and the tyre maker alone owes ₹21,70,000 of it.',
            proof: [ { figure: '₹84,30,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · column F, total row 44' }, { figure: '₹21,70,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2025 · tyre maker, column F' } ] },
          { rank: 2, text: 'Photograph every POD at delivery and raise the bill the same day', owner: 'Operations manager', target: 'POD in the office within 1 day', by: '31 Jan 2027', strength: 'strong',
            why: 'A POD takes 9.1 days to reach the office, and missing PODs cost ₹18,40,000 in credit notes.',
            proof: [ { figure: '9.1 days', where: 'Trip register (Excel) · sheet FY2025 · POD received date column' }, { figure: '₹18,40,000', where: 'Credit note register (Excel) · sheet FY2025 · rows 3–60' } ] },
          { rank: 3, text: 'Hold the cement maker and the tyre maker to the 45 days in their contracts, with interest on late payment', owner: 'Owner', target: 'Both under 60 days to collect', by: '31 Mar 2027', strength: 'moderate',
            why: 'They take 87.1 and 100.9 days against 45 agreed, and owe ₹1,46,80,000 and ₹61,20,000.',
            proof: [ { figure: '45 days', where: 'Customer contracts (PDF) · cement maker contract · page 3 · clause 7.2' } ] },
          { rank: 4, text: 'Ask the bank for a cash credit limit set against the ageing list', owner: 'Accounts head', target: 'A limit that covers one month of payments', by: '30 Jun 2027', strength: 'weak',
            why: 'The bank balance never reached one month of payments (₹2,38,43,000) in FY2025.',
            proof: [ { figure: '₹95,20,000 in December', where: 'Bank statement December 2024 (PDF) · page 5 · closing balance line' } ] }
        ],
        turnaround: 'If half of the ₹84,30,000 over 90 days comes in [A] and bills go out 7 days sooner [A], about ₹42,15,000 plus ₹47,17,808 of cash is freed [A], which would lift the March balance from ₹1,17,85,000 to about ₹2,07,17,808 [A]. Both depend on customers paying as asked.',
        verdict: 'This is a collection and paperwork problem first. Fixing it frees cash without a new loan.',
        only_if: [ 'Overdue customers are called every week, by name', 'Every POD is photographed at delivery', 'The 45-day terms are enforced in writing' ]
      },
      radar: [
        { headline: 'Six older 20-tonne trucks average 3.28 km per litre', figure: '3.28 km per litre', why: 'They burn the most diesel per km in the fleet.', proof: [ { figure: '4,99,200 km ÷ 1,52,000 litres', where: 'Fuel card statements (PDF) and GPS trip log · group 20-tonne 2016–19' } ], next: 'Price a sale or replacement for the worst two.' },
        { headline: 'Six of eight corridors cost more per km than they earn', figure: '₹45.24 vs ₹44.55 per km', why: 'More trips on these corridors make the cash gap bigger, not smaller.', proof: [ { figure: '₹44.55 per km', where: 'Sales register ÷ GPS trip log km, FY2025' } ], next: 'Look at the corridor chart in the loss question.' }
      ],
      solutions: ['sol_podbill']
    },

    {
      id: 'q3', question: 'Should we buy six more trucks or keep hiring market trucks?',
      answer: 'Keep hiring for now: our own trucks cost ₹67.02 per loaded km against ₹59.40 for market trucks, because they run 32.5% empty.',
      issue_tree: [
        { id: 'd1', label: 'Own trucks are cheaper per loaded km', status: 'disproved', figure: '₹67.02 vs ₹59.40' },
        { id: 'd2', label: 'Our trucks are already fully used', status: 'disproved', figure: '5,400 of 8,000 km loaded' },
        { id: 'd3', label: 'Buying pays if empty km falls', status: 'proved', figure: 'Below 23.8% empty' },
        { id: 'd4', label: 'Customers will give more freight next year', status: 'cant_tell', figure: 'No signed volumes for FY2026' }
      ],
      module_branches: { s_empty: 'd3', s_corridors: null },
      hero: 's_trucks',
      order: ['s_trucks', 's_hirecost', 's_util', 's_empty', 's_buy_table', 's_buy_note', 's_corridors'],
      kpis: ['empty_share', 'rev_per_truck', 'cost_per_km', 'rev_per_km'],
      solutions_panel: {
        bottom_line: 'Do not buy now: six trucks would cost ₹29,63,520 a year more than hiring until empty km falls below 23.8%.',
        what_went_wrong: [
          { text: 'Own trucks cost more per loaded km than market trucks', figure: '₹67.02 vs ₹59.40', tag: 'D' },
          { text: 'Each truck runs this many km a month empty', figure: '2,600 of 8,000', tag: 'D' },
          { text: 'Cash a purchase would need now', figure: '₹50,40,000', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Keep using market trucks for extra freight this year', owner: 'Owner', target: 'No truck purchase while empty km is above 23.8%', by: '31 Mar 2027', strength: 'strong',
            why: 'Six trucks would cost ₹2,60,58,240 a year against ₹2,30,94,720 for hiring, and need ₹50,40,000 now.',
            proof: [ { figure: '₹2,60,58,240', where: 'Buy-or-hire table on this page, row 4' }, { figure: '₹59.40 per loaded km', where: 'Lorry hire register (Excel) · sheet FY2025 · total row' } ] },
          { rank: 2, text: 'Fill return trips on the four busiest corridors first', owner: 'Operations manager', target: 'Empty km below 28.0%', by: '31 Mar 2027', strength: 'strong',
            why: 'Trucks run 8,000 km a month but only 5,400 loaded; own trucks cost ₹7.86 to ₹10.37 more per loaded km than hiring on those corridors.',
            proof: [ { figure: '5,400 loaded km', where: 'GPS trip log (CSV) · FY2025 · loaded km ÷ 42 trucks ÷ 12' } ] },
          { rank: 3, text: 'Sell or replace the two oldest 20-tonne trucks', owner: 'Fleet supervisor', target: 'No truck above ₹80 per loaded km', by: '30 Sep 2027', strength: 'moderate',
            why: 'Truck 22 and Truck 34 cost ₹80.08 and ₹85.14 per loaded km against ₹59.40 for a market truck.',
            proof: [ { figure: '₹85.14', where: 'Truck chart on this page · Truck 34' } ] },
          { rank: 4, text: 'Ask the top three customers for signed volumes for FY2026', owner: 'Owner', target: 'Signed monthly volumes from all three', by: '31 Dec 2026', strength: 'weak',
            why: 'Without signed volumes we cannot tell if more freight will come.',
            proof: [ { figure: '56.0% of revenue', where: 'Sales register (Excel) · sheet FY2025 · top three customers' } ] }
        ],
        turnaround: 'If empty km falls to 22.0% [A], six new trucks would carry 4,49,280 loaded km a year and save about ₹6,28,992 a year against hiring [A]. At 25.0% [A] they would still cost ₹3,97,440 more.',
        verdict: 'Buying is the right move later, not now. First prove the trucks you have can run full.',
        only_if: [ 'Empty km stays below 23.8% for two quarters in a row', 'Customers sign volumes for FY2026', 'The down payment does not push the bank balance below one month of payments' ]
      },
      radar: [
        { headline: 'Bank balance never reached one month of payments', figure: '₹2,38,43,000 needed', why: 'A ₹50,40,000 down payment would take the balance close to zero.', proof: [ { figure: '₹1,17,85,000 at 31 Mar 2025', where: 'Bank statement March 2025 (PDF) · page 6' } ], next: 'Read the cash question before any purchase.' },
        { headline: 'One customer is a quarter of revenue', figure: '25.0%', why: 'New trucks bought for one customer\'s freight are a risk if that customer leaves.', proof: [ { figure: '₹6,15,00,000', where: 'Sales register (Excel) · sheet FY2025 · subtotal row 612' } ], next: 'Get signed volumes before buying.' },
        { headline: 'Missing PODs cost ₹18,40,000', figure: '₹18,40,000', why: 'Money lost on loads that were delivered.', proof: [ { figure: '58 credit notes', where: 'Credit note register (Excel) · sheet FY2025' } ], next: 'Photo POD at every delivery.' }
      ],
      solutions: ['sol_returnload']
    }
  ],

  solutions: {
    sol_returnload: {
      problem: 'A third of all km is run empty, and nobody plans the return trip before the truck leaves',
      tab: 'Trucks running empty',
      name: 'Return-load planner',
      kinds: ['software', 'ai_assistant', 'connection', 'automation'],
      strength: 'moderate',
      why_it_keeps_happening: {
        text: 'Return loads are found by phone after the truck has unloaded. By then the good loads are gone, so the truck waits or comes back empty. Nobody sees empty km per corridor until the year is over.',
        proof: [ { figure: '32.5% empty km', where: 'GPS trip log (CSV) · FY2025 · 13,10,400 of 40,32,000 km' }, { figure: '24.0% and 23.7%', where: 'Corridor chart · the only two corridors that make money' } ]
      },
      cost_of_waiting: { text: 'Running 32.5% empty instead of last year\'s 28.0% cost ₹94,37,400 in FY2025. The next 12 months cost the same if nothing changes.', figure: '₹94,37,400', tag: 'D', basis: '12 months at the FY2025 empty-km level, valued at FY2024 mileage' },
      without_software: [
        'Each evening, list the trucks that will unload tomorrow and where.',
        'Call your own customers near those places first, then two freight brokers, before the truck leaves.',
        'Pin the empty-km share per corridor on the office wall every Monday.'
      ],
      what_it_does: [
        'Reads truck positions from your GPS and shows, each evening, which trucks will be empty tomorrow and where.',
        'Matches them with open orders from your customers and with loads offered on freight exchanges you choose.',
        'Suggests the best next trip for each truck, with the freight, the extra km and the money it earns.',
        'Shows empty km per corridor every week, so the team sees the number move.'
      ],
      before: 'Before: the dispatcher starts calling for a return load after the truck has unloaded, and 32.5% of km run empty.',
      after: 'After: at 7 p.m. the planner lists tomorrow\'s empty trucks with three ranked loads each, and empty km is tracked every week.',
      change_mind: 'If GPS shows most empty km is on one-way freight that no exchange covers (for example, special trailers), the planner would help less and the empty-km cut should sit at its low end.',
      projection: {
        baseline: {
          total_km: { label: 'All km run by own trucks (FY2025)', value: 4032000, display: '40,32,000 km', tag: 'D' },
          empty_pct: { label: 'Empty km share (FY2025)', value: 32.5, display: '32.5%', tag: 'D' },
          rev_per_loaded_km: { label: 'Freight per loaded km (FY2025)', value: 66, display: '₹66.00', tag: 'D' },
          extra_cost_share: { label: 'Share of extra freight spent on loading, extra diesel when full, and driver incentive', value: 25, display: '25%', tag: 'A' },
          dispatch_hours: { label: 'Dispatcher hours a month spent finding return loads', value: 300, display: '300 hours', tag: 'A' },
          hours_saved_pct: { label: 'Share of those hours the planner saves', value: 40, display: '40%', tag: 'A' },
          fte_hours: { label: 'Working hours per person per month (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Cut in empty-km share', min: 2, max: 8, step: 1, default: 4, unit: 'pts', source: 'Uber Freight reports its network fell from 25% to 22% empty miles in a year (3 pts, seller\'s own claim); Freight Tiger reports a 19% rise in vehicle use from return loads (seller\'s own claim); NITI Aayog puts empty running in India near 40%. Range 2–8 pts.' },
          { id: 'adoption', label: 'Share of trips planned with it', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–12 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 2, adoption: 50, months: 4 },
          expected: { effect: 4, adoption: 75, months: 3 },
          ambitious: { effect: 6, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Empty km share', before: 'b.empty_pct', after: 'b.empty_pct - l.effect*l.adoption/100', format: 'pct1' },
          { id: 'revenue', label: 'Revenue effect per year (same trucks, more loaded km)', formula: 'b.total_km*(l.effect*l.adoption/100)/100*b.rev_per_loaded_km', format: 'money' },
          { id: 'gain', label: 'Extra profit per year', formula: 'o.revenue*(1 - b.extra_cost_share/100)', format: 'money' },
          { id: 'hours', label: 'Dispatcher hours freed per month', formula: 'b.dispatch_hours*b.hours_saved_pct/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Empty-km cut of 2–8 points of all km', source: 'Uber Freight, "Uber Freight\'s journey to fuel efficiency", 9 Sep 2024, https://www.uberfreight.com/blog/journey-to-fuel-efficiency/ (seller\'s own claim); Freight Tiger case study, https://blog.freighttiger.com/freight-optimizes-networks/ (seller\'s own claim)' },
          { text: 'Empty running in India is near 40% of truck km', source: 'NITI Aayog and RMI, "Fast Tracking Freight in India", June 2021, https://www.niti.gov.in/sites/default/files/2021-06/FreightReportNationalLevel.pdf (as quoted by RMI and press)' },
          { text: 'Data on empty-km cuts is thin and not standard; treat results as a range', source: 'ACEEE, "Leveraging Digital Freight Networks to Reduce Emissions", https://aceee.org/sites/default/files/pdfs/leveraging_digital_freight_networks_to_reduce_emissions.pdf' },
          { text: 'Trucks keep running about the same km; fewer empty km means more loaded km, not fewer km', source: 'Tivor assumption (A), from 96,000 km per truck in FY2025' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 1400000, cost_high: 2000000,
        cost_display: '₹14,00,000–₹20,00,000 (sample) [est]', running_monthly: 30000, running_display: '₹30,000 a month (sample) [est]', weeks: '8–12 weeks',
        includes: [ 'Connection to your GPS provider and your trip register', 'Evening planning screen and phone alerts for dispatchers', 'Load matching with your customers\' orders and up to two freight exchanges you choose', 'Weekly empty-km report per corridor', 'Training for two dispatchers' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You\'re free to use any provider.',
      cta: 'Request a quote'
    },

    sol_fuel: {
      problem: 'Diesel per km rose and nobody can see which truck, which driver or which fill caused it',
      tab: 'Diesel per km up',
      name: 'Fuel and trip watch (sensors plus daily alerts)',
      kinds: ['hardware', 'software', 'ai_assistant', 'connection'],
      strength: 'moderate',
      why_it_keeps_happening: {
        text: 'Diesel is checked from paper slips at month end. Nobody sees a sudden drop in the tank, long idling or a fill that does not match the km until weeks later, when it can no longer be traced.',
        proof: [ { figure: '3.75 km per litre', where: 'Fuel card statements (PDF) and GPS trip log, FY2025' }, { figure: '3.28 km per litre', where: '20-tonne trucks 2016–19 · fuel card statements and GPS trip log' } ]
      },
      cost_of_waiting: { text: 'Against last year\'s 4.00 km per litre, the extra 67,200 litres cost ₹59,80,800 in FY2025. Another 12 months at this mileage costs the same.', figure: '₹59,80,800', tag: 'D', basis: '12 months at FY2025 km, litres and diesel price' },
      without_software: [
        'Every week, divide each truck\'s km by the litres on its fuel card and pump bills, and list the worst five.',
        'Ride along with the drivers of the worst five trucks and agree two driving habits to change.',
        'Fill only at named pumps on fuel cards, never with cash.'
      ],
      what_it_does: [
        'A fuel-level sensor and GPS unit in each truck record every fill, every drop in the tank and every hour of idling.',
        'Fuel card and pump bills are matched to the litres that actually reached the tank.',
        'A 7 a.m. message names yesterday\'s trucks with low km per litre, sudden drops or long idling, and says why.',
        'A weekly driver score turns the alerts into coaching, which studies show keeps savings going.'
      ],
      before: 'Before: the fleet supervisor finds out at month end that mileage fell, with no way to trace why.',
      after: 'After: at 7 a.m. a message says Truck 34 lost 38 litres at 2:10 a.m. near Salem with the engine off, and Truck 17 idled 3 hours.',
      change_mind: 'If the sensors show the tanks match the fuel bills and idling is low, the loss is in the trucks\' age, not in handling; then replacing old trucks matters more than watching fuel.',
      projection: {
        baseline: {
          diesel: { label: 'Diesel cost (FY2025)', value: 95692800, display: '₹9,56,92,800', tag: 'V' },
          own_rev: { label: 'Own-truck freight (FY2025)', value: 179625600, display: '₹17,96,25,600', tag: 'V' },
          check_hours: { label: 'Staff hours a month spent checking fuel slips by hand', value: 120, display: '120 hours', tag: 'A' },
          fte_hours: { label: 'Working hours per person per month (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Cut in diesel per km', min: 3, max: 10, step: 1, default: 5, unit: '%', source: 'Institute of Transport Economics (Norway): 5.2–9.0% less diesel with driver training plus follow-up; Motive: top fleets used 13% less fuel (seller\'s own claim); Fleetx: 15–35% in Indian fleets including theft (seller\'s own claim). We cap at 10%.' },
          { id: 'adoption', label: 'Share of trucks where alerts are acted on', min: 25, max: 100, step: 25, default: 100, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–10 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 3, adoption: 75, months: 4 },
          expected: { effect: 5, adoption: 100, months: 3 },
          ambitious: { effect: 8, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Diesel as % of own-truck freight', before: 'b.diesel/b.own_rev*100', after: 'b.diesel*(1 - l.effect/100*l.adoption/100)/b.own_rev*100', format: 'pct1' },
          { id: 'gain', label: 'Extra profit per year', formula: 'b.diesel*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year (none: this saves diesel, it does not add trips)', formula: '0', format: 'money', note: 'No revenue is counted: the saving is diesel and idling, and the trucks run the same trips.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.check_hours*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Driver training with regular follow-up cut diesel use by 5.2–9.0%', source: 'sciencenorway.no, "Truckers can help save money and the environment at the same time" (Institute of Transport Economics), 10 Jun 2021, https://sciencenorway.no/transport/truckers-can-help-save-money-and-the-environment-at-the-same-time/1872962' },
          { text: 'Top-performing fleets cut fuel use 13% using telematics insights', source: 'FleetOwner, "Motive: Tracking vehicle, driver data saves fleets up to 13% on fuel", 19 Aug 2022, https://fleetowner.com/emissions-efficiency/article/21248997/motive-tracking-vehicle-driver-data-saves-fleets-up-to-13-on-fuel (seller\'s own claim)' },
          { text: 'Indian fleets report 15–35% fuel-cost cuts with fuel sensors, including theft', source: 'Fleetx blog, 9 Jun 2026, https://blog.fleetx.ai/fuel-monitoring-system-india-how-much-can-fleet-owners-realistically-save-per-vehicle/ (seller\'s own claim; we stay well below it)' },
          { text: 'Sensor hardware ₹8,000–₹18,000 per truck plus fitting', source: 'Same Fleetx article (seller\'s price range), used only to sense-check the build estimate' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 1600000, cost_high: 2200000,
        cost_display: '₹16,00,000–₹22,00,000 (sample) [est]', running_monthly: 38000, running_display: '₹38,000 a month (sample) [est]', weeks: '8–10 weeks',
        includes: [ 'Fuel-level sensor and GPS unit for 42 trucks, fitted by Tivor', 'Matching of fuel cards and pump bills to litres in the tank', '7 a.m. alert message and weekly driver score', 'Dashboard for the fleet supervisor', 'One year of sensor warranty from Tivor' ] },
      fair_note: 'Tivor builds this and supplies and fits the fuel sensors and GPS units. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    sol_podbill: {
      problem: 'Paper PODs reach the office about 9 days after delivery, so bills go out late and some are never paid in full',
      tab: 'Bills wait for paper PODs',
      name: 'Same-day proof of delivery and billing',
      kinds: ['software', 'automation', 'connection', 'ai_assistant'],
      strength: 'moderate',
      why_it_keeps_happening: {
        text: 'The signed POD travels back with the driver. The bill cannot go out until it arrives, and when it is lost the customer can refuse to pay for a load we delivered.',
        proof: [ { figure: '9.1 days', where: 'Trip register (Excel) · sheet FY2025 · delivery date vs POD received date' }, { figure: '58 credit notes', where: 'Credit note register (Excel) · sheet FY2025 · rows 3–60' } ]
      },
      cost_of_waiting: { text: 'Credit notes for missing PODs cost ₹18,40,000 in FY2025, and the same again in the next 12 months if nothing changes.', figure: '₹18,40,000', tag: 'D', basis: '12 months at the FY2025 level of credit notes' },
      without_software: [
        'Ask every driver to send a phone photo of the signed POD on WhatsApp before leaving the customer.',
        'Raise the bill from the photo the same day; file the paper copy when it arrives.',
        'Every Monday, call each customer about bills older than 45 days.'
      ],
      what_it_does: [
        'A simple driver app takes a photo of the signed POD with the time and GPS place stamped on it.',
        'The bill is created in your accounting software the same day, with the POD photo attached.',
        'Customers get a payment reminder before and after the due date, with the POD attached.',
        'Each morning the accounts head sees who owes what, oldest first.'
      ],
      before: 'Before: a bill goes out about 11 days after delivery, and 58 times last year a lost POD meant a credit note.',
      after: 'After: the bill goes out the evening of delivery with a stamped photo POD, and disputes are settled by showing the photo.',
      change_mind: 'If most customers pay on a fixed monthly cycle no matter when the bill arrives, faster bills free less cash; then collections calls matter more.',
      projection: {
        baseline: {
          revenue: { label: 'Revenue (FY2025)', value: 246000000, display: '₹24,60,00,000', tag: 'V' },
          del_cash: { label: 'Days from delivery to money received (FY2025: about 11 days from delivery to bill, then 71 days to collect)', value: 82, display: '82 days', tag: 'D' },
          credit_notes: { label: 'Credit notes for missing PODs (FY2025)', value: 1840000, display: '₹18,40,000', tag: 'V' },
          credit_note_cut: { label: 'Share of those credit notes a photo POD avoids', value: 50, display: '50%', tag: 'A' },
          rate: { label: 'Interest rate on the cash credit account', value: 11, display: '11% a year', tag: 'A' },
          billing_hours: { label: 'Accounts staff hours a month spent chasing PODs and raising bills', value: 160, display: '160 hours', tag: 'A' },
          hours_saved_pct: { label: 'Share of those hours a photo POD and same-day bill save', value: 50, display: '50%', tag: 'A' },
          fte_hours: { label: 'Working hours per person per month (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Days cut from delivery to bill', min: 3, max: 10, step: 1, default: 7, unit: 'days', source: 'Paper PODs take 7–15 days against seconds for photo PODs (Fretron, seller\'s own claim); late payment is most often caused by paperwork problems (Atradius 2024 US survey). Capped at 10 days, below our own 9.1-day POD delay plus about 2 days to bill.' },
          { id: 'adoption', label: 'Share of trips with a photo POD', min: 25, max: 100, step: 25, default: 100, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 6–8 weeks to go live, so 2 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 4, adoption: 75, months: 3 },
          expected: { effect: 7, adoption: 100, months: 2 },
          ambitious: { effect: 9, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Days from delivery to money received', before: 'b.del_cash', after: 'b.del_cash - l.effect*l.adoption/100', format: 'number', suffix: ' days' },
          { id: 'gain', label: 'Extra profit per year (interest saved plus credit notes avoided)', formula: 'b.revenue/365*l.effect*l.adoption/100*b.rate/100 + b.credit_notes*b.credit_note_cut/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year (none: bills go out sooner, sales stay the same)', formula: '0', format: 'money', note: 'No revenue is counted: the same trips are billed, only sooner. The cash comes in sooner once; it is not counted as profit.' },
          { id: 'hours', label: 'Accounts hours freed per month', formula: 'b.billing_hours*b.hours_saved_pct/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Paper PODs take 7–15 days to reach the office; photo PODs take seconds', source: 'Fretron, "ePOD and claims", https://www.fretron.com/solutions/epod-claims/ (seller\'s own claim)' },
          { text: 'The most common reason for late B2B payment is paperwork and process problems at the customer', source: 'Atradius, "B2B payment practices trends, United States 2024", https://atradius.us/knowledge-and-research/reports/b2b-payment-practices-trends-united-states-2024' },
          { text: 'Half of POD-related credit notes are avoided when a stamped photo exists', source: 'Tivor assumption (A); Fretron claims 90% fewer billing disputes (seller\'s own claim), we use 50%' },
          { text: 'Freed cash reduces the cash credit balance at 11% a year', source: 'Tivor assumption (A); check against your bank sanction letter' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 800000, cost_high: 1200000,
        cost_display: '₹8,00,000–₹12,00,000 (sample) [est]', running_monthly: 15000, running_display: '₹15,000 a month (sample) [est]', weeks: '6–8 weeks',
        includes: [ 'Driver phone app for photo POD with time and place stamp', 'Same-day bill in your accounting software (Tally or other), POD attached', 'Payment reminders to customers', 'Morning list of money owed, oldest first', 'Training for drivers and two accounts staff' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You\'re free to use any provider.',
      cta: 'Request a quote'
    }
  },

  caveats: [
    'Sample data: every name and number on this page is made up to show the layout.',
    'Empty km, loaded km and mileage come from the GPS trip log and fuel cards; they are operating records, not accounts, and were checked against diesel and freight ledgers.',
    'Corridor cost per km shares loan interest, depreciation, insurance and permits by km run; a different split would move individual corridors but not the fleet total.',
    'Truck cost per loaded km uses the fleet\'s average monthly fixed cost per truck; actual loan terms per truck were not provided.',
    'Lender statements were not sent, so loan balances and repayments are not shown.',
    'The buy-or-hire table assumes new trucks run like today\'s fleet; newer trucks may use less diesel.',
    'This is not an audit.'
  ],

  research: { sources: [
    { title: 'ATRI, Operational costs of trucking 2024 update (25 Jun 2024)', url: 'https://truckingresearch.org/2024/06/new-atri-research-industry-costs-increased-more-than-6-percent-during-freight-recession/' },
    { title: 'NITI Aayog and RMI, Fast Tracking Freight in India (June 2021)', url: 'https://www.niti.gov.in/sites/default/files/2021-06/FreightReportNationalLevel.pdf' },
    { title: 'ACEEE, Leveraging Digital Freight Networks to Reduce Emissions', url: 'https://aceee.org/sites/default/files/pdfs/leveraging_digital_freight_networks_to_reduce_emissions.pdf' },
    { title: 'Uber Freight, journey to fuel efficiency (9 Sep 2024, seller\'s own figures)', url: 'https://www.uberfreight.com/blog/journey-to-fuel-efficiency/' },
    { title: 'sciencenorway.no / Institute of Transport Economics, eco-driving follow-up (10 Jun 2021)', url: 'https://sciencenorway.no/transport/truckers-can-help-save-money-and-the-environment-at-the-same-time/1872962' },
    { title: 'FleetOwner, Motive fuel study (19 Aug 2022, seller\'s own figures)', url: 'https://fleetowner.com/emissions-efficiency/article/21248997/motive-tracking-vehicle-driver-data-saves-fleets-up-to-13-on-fuel' },
    { title: 'Fleetx, fuel monitoring savings in India (9 Jun 2026, seller\'s own figures)', url: 'https://blog.fleetx.ai/fuel-monitoring-system-india-how-much-can-fleet-owners-realistically-save-per-vehicle/' },
    { title: 'Fretron, ePOD and claims (seller\'s own figures)', url: 'https://www.fretron.com/solutions/epod-claims/' },
    { title: 'Atradius, B2B payment practices trends, United States 2024', url: 'https://atradius.us/knowledge-and-research/reports/b2b-payment-practices-trends-united-states-2024' }
  ] }
});
