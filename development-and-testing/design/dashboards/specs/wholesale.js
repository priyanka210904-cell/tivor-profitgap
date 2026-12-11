/* Tivor dashboard template spec: Wholesale & distribution.
   Format: design/dashboards/SPEC.md section 3. SAMPLE DATA ONLY (made up, internally consistent).
   Research and sources: docs/80-industries/wholesale.md.
   Conventions used here (see the agent report):
   - waterfall: "down" steps carry negative values; start + every up/down value = end.
   - stacked_bar: displays (one ready string per cell) and totals_display (one per category), as the engine reads them.
   - bars / line / area series: displays (one ready string per point).
   - quadrant: the two margin-vs-cost-to-serve charts draw a diagonal break-even line (margin = cost to serve) and mark points below it with ▼; the days-to-pay chart shades its cash-trap quadrant (highlight 3); points carry display (ready string) and size (sales or amount owed in ₹ lakh); tag 'A' marks the proposed new brand.
   - solution kinds ids: software, ai_assistant, automation, hardware, connection.
   - branch ids are shared across the 3 questions (same topic, own wording per question). */
PGD.add({
  id: 'wholesale',
  label: 'Wholesale & distribution',
  client: { name: 'Sample Distributors LLP', country: 'IN', currency: 'INR', locale: 'en-IN' },
  period: { current: 'FY25-26', options: ['FY23-24', 'FY24-25', 'FY25-26', 'Q1 FY26-27 (partial)', '3 years'] },
  trust: 'single',
  layout: 'split',
  motif: { pattern: 'lines-horizontal', glyph: 'boxes' },
  vocabulary: { unit: 'case', units: 'cases', outlet: 'outlet', outlets: 'outlets', beat: 'beat', beats: 'beats', drop: 'delivery drop', drops: 'delivery drops', brand: 'brand company', brands: 'brand companies' },

  kpis: [
    { id: 'gross_margin', label: 'Gross margin', value: '6.4%', tag: 'D', definition: '(Sales − cost of goods, after brand scheme money) ÷ sales', delta: '−0.8 pts vs FY 2024-25', metric: 'gross_margin_pct' },
    { id: 'cost_to_serve', label: 'Cost to serve', value: '4.9% of sales', tag: 'D', definition: 'Delivery, salesmen, godown and office costs ÷ sales', delta: '+0.2 pts vs FY 2024-25', metric: 'cost_to_serve_pct' },
    { id: 'drop_size', label: 'Average order per delivery drop', value: '₹3,955', tag: 'D', definition: 'Sales ÷ number of delivery drops (1,18,400 in FY 2025-26)', delta: '−₹355 vs FY 2024-25', metric: 'avg_drop_value' },
    { id: 'dso', label: 'Days customers take to pay', value: '27 days', tag: 'D', definition: 'What customers owe at year end ÷ sales × 365', delta: '+7 days vs FY 2024-25', metric: 'dso_days' },
    { id: 'stock_days', label: 'Days of stock', value: '34 days', tag: 'D', definition: 'Stock at year end ÷ cost of goods × 365', delta: '+6 days vs FY 2024-25', metric: 'stock_days' },
    { id: 'claims', label: 'Brand scheme claims waiting', value: '₹64,80,000', tag: 'V', definition: 'Scheme money passed on to shops, claimed or due from brands, not yet paid', delta: '+₹33,60,000 vs a year ago', metric: 'scheme_claims_pending' }
  ],

  basics: { opening: '₹18,64,200', money_in: '₹49,43,57,300', money_out: '₹49,52,04,000', closing: '₹10,17,500', tag: 'V' },

  sections: {
    /* ---------- heroes (quadrant) ---------- */
    s_quad_customers: {
      type: 'quadrant', branch: 'b_cts', width: 'full',
      title: 'Margin vs cost to serve, by customer type',
      subtitle: 'Across = cost to serve as % of sales (delivery, salesman visits, credit days and office time, shared out by drops, visits and days owed). Up = gross margin %. Dot size = sales. Both straight lines sit at our average cost to serve, 4.9%. The diagonal line is break-even, where margin equals cost to serve: a customer type below it (▼) loses money.',
      data: {
        x_label: 'Cost to serve, % of sales', y_label: 'Gross margin, %', x_split: 4.9, y_split: 4.9, size_label: 'sales',
        line: { label: 'Break-even: margin = cost to serve', below_label: 'loses money', from: [0, 0], to: [14, 14] },
        quadrants: ['Good margin, cheap to serve: protect', 'Good margin, costly to serve: check each account', 'Thin margin, cheap to serve: watch prices', 'Thin margin, costly to serve: fix or reprice'],
        points: [
          { label: 'Wholesalers (38)', x: 1.6, y: 2.9, size: 1280, display: 'Margin 2.9% · cost to serve 1.6% · sales ₹12,80,00,000' },
          { label: 'Town supermarkets (24)', x: 3.4, y: 6.2, size: 610, display: 'Margin 6.2% · cost to serve 3.4% · sales ₹6,10,00,000' },
          { label: 'Kirana A, town (310)', x: 4.6, y: 8.2, size: 1105, display: 'Margin 8.2% · cost to serve 4.6% · sales ₹11,05,00,000' },
          { label: 'Kirana B, town (520)', x: 7.2, y: 8.5, size: 690, display: 'Margin 8.5% · cost to serve 7.2% · sales ₹6,90,00,000' },
          { label: 'Rural kirana (412)', x: 11.2, y: 8.1, size: 412, display: 'Margin 8.1% · cost to serve 11.2% · sales ₹4,12,00,000' },
          { label: 'Chemists (96)', x: 5.2, y: 9.6, size: 260, display: 'Margin 9.6% · cost to serve 5.2% · sales ₹2,60,00,000' },
          { label: 'Bakeries & eateries (226)', x: 10.0, y: 5.8, size: 205.24, display: 'Margin 5.8% · cost to serve 10.0% · sales ₹2,05,24,000' },
          { label: 'Institutions (14)', x: 7.9, y: 4.2, size: 120, display: 'Margin 4.2% · cost to serve 7.9% · sales ₹1,20,00,000' }
        ] },
      finding: 'Rural shops, eateries and institutions cost more to serve than they earn: 652 accounts lost ₹25,81,000 last year.',
      proof: [
        { figure: '₹25,81,000 lost on 652 accounts', where: 'Customer profit workings (Excel) · sheet Segments · rows 5, 7 and 8' },
        { figure: '₹2,31,40,000 cost to serve', where: 'Profit and loss FY 2025-26 (Tally, PDF) · page 2 · indirect expenses total' }
      ]
    },
    s_quad_pay: {
      type: 'quadrant', branch: 'b_paylate', width: 'half',
      title: 'Margin vs days to pay, by customer type (31 Mar 2026)',
      subtitle: 'Across = days customers take to pay (what they owe ÷ yearly sales × 365). Up = gross margin %. Dot size = what they owe. Lines at our averages: 27 days and 6.4% margin.',
      data: {
        x_label: 'Days to pay', y_label: 'Gross margin, %', x_split: 27, y_split: 6.4, highlight: 3, size_label: 'what they owe',
        quadrants: ['Pays fast, good margin: keep', 'Pays slowly, good margin: tighten credit', 'Pays fast, thin margin: watch prices', 'Pays slowly, thin margin: cash trap'],
        points: [
          { label: 'Wholesalers', x: 44.2, y: 2.9, size: 155, display: 'Margin 2.9% · 44.2 days to pay · owes ₹1,55,00,000' },
          { label: 'Institutions', x: 82.1, y: 4.2, size: 27, display: 'Margin 4.2% · 82.1 days to pay · owes ₹27,00,000' },
          { label: 'Eateries', x: 32.7, y: 5.8, size: 18.4, display: 'Margin 5.8% · 32.7 days to pay · owes ₹18,40,000' },
          { label: 'Supermarkets', x: 25.1, y: 6.2, size: 42, display: 'Margin 6.2% · 25.1 days to pay · owes ₹42,00,000' },
          { label: 'Rural kirana', x: 21.0, y: 8.1, size: 23.7, display: 'Margin 8.1% · 21.0 days to pay · owes ₹23,70,000' },
          { label: 'Kirana A', x: 15.0, y: 8.2, size: 45.4, display: 'Margin 8.2% · 15.0 days to pay · owes ₹45,40,000' },
          { label: 'Kirana B', x: 14.0, y: 8.5, size: 26.5, display: 'Margin 8.5% · 14.0 days to pay · owes ₹26,50,000' },
          { label: 'Chemists', x: 11.9, y: 9.6, size: 8.5, display: 'Margin 9.6% · 11.9 days to pay · owes ₹8,50,000' }
        ] },
      finding: 'Wholesalers, institutions and eateries pay slowly and earn thin margins; together they owe ₹2,00,40,000, 57.8% of everything customers owe.',
      proof: [
        { figure: '₹1,55,00,000 owed by wholesalers', where: 'Receivables ageing (Tally export, Excel) · sheet 31-Mar-2026 · row 3' },
        { figure: '₹3,46,50,000 owed in total', where: 'Balance sheet 31 Mar 2026 (Tally, PDF) · page 1 · sundry debtors line' }
      ]
    },
    s_stock_days: {
      type: 'hbars', branch: 'b_stock', width: 'third',
      title: 'Days of stock by brand line (31 Mar 2026)',
      subtitle: 'Bars = stock ÷ yearly cost of goods × 365, per brand line. Notes show the stock value. Average for all stock: 34 days; total stock ₹4,08,20,000.',
      data: { unit: 'days', rows: [
        { label: 'Brand F skin cream', value: 153.9, display: '153.9 days', note: '₹74,40,000' },
        { label: 'Brand F hair oil', value: 56.1, display: '56.1 days', note: '₹39,30,000' },
        { label: 'Brand B shampoo sachets', value: 54.1, display: '54.1 days', note: '₹36,40,000' },
        { label: 'Brand B soaps', value: 39.5, display: '39.5 days', note: '₹46,90,000' },
        { label: 'Brand C dishwash', value: 34.4, display: '34.4 days', note: '₹18,20,000' },
        { label: 'Brand A snacks', value: 29.0, display: '29.0 days', note: '₹24,60,000' },
        { label: 'Brand C detergents', value: 27.0, display: '27.0 days', note: '₹51,40,000' },
        { label: 'Brand E noodles', value: 22.0, display: '22.0 days', note: '₹29,10,000' },
        { label: 'Brand D edible oil', value: 21.0, display: '21.0 days', note: '₹54,70,000' },
        { label: 'Brand A biscuits', value: 19.0, display: '19.0 days', note: '₹33,20,000' }
      ] },
      finding: 'Brand F skin cream has 154 days of stock (₹74,40,000), more than four times our average of 34 days; hair oil and shampoo sachets come next.',
      proof: [
        { figure: '₹74,40,000 skin cream', where: 'Stock summary (Tally export, Excel) · sheet 31-Mar-2026 · row 118' },
        { figure: '₹4,08,20,000 total stock', where: 'Balance sheet 31 Mar 2026 (Tally, PDF) · page 1 · closing stock line' }
      ]
    },
    s_quad_brands: {
      type: 'quadrant', branch: 'b_cts', width: 'half',
      title: 'Margin vs cost to serve, by brand line, with the new offer',
      subtitle: 'Across = cost to serve as % of sales, shared out by drops and lines picked. Up = gross margin %. Dot size = sales. Letters A to F are our brand companies. The new brand’s offer (₹3,00,00,000 a year at 4.5%) is plotted at our average cost to serve, 4.9%. Both straight lines sit at 4.9%. The diagonal line is break-even: a line below it (▼) loses money.',
      data: {
        x_label: 'Cost to serve, % of sales', y_label: 'Gross margin, %', x_split: 4.9, y_split: 4.9, size_label: 'sales',
        line: { label: 'Break-even: margin = cost to serve', below_label: 'loses money', from: [0, 0], to: [14, 14] },
        quadrants: ['Good margin, cheap to serve: grow', 'Good margin, costly to serve: serve smarter', 'Thin margin, cheap to serve: keep lean', 'Thin margin, costly to serve: fix or reprice'],
        points: [
          { label: 'D edible oil', x: 3.6, y: 3.0, size: 980, display: 'Brand D edible oil: margin 3.0% · cost to serve 3.6% · sales ₹9,80,00,000' },
          { label: 'C detergents', x: 4.8, y: 6.0, size: 740, display: 'Brand C detergents: margin 6.0% · cost to serve 4.8% · sales ₹7,40,00,000' },
          { label: 'A biscuits', x: 5.4, y: 7.4, size: 690, display: 'Brand A biscuits: margin 7.4% · cost to serve 5.4% · sales ₹6,90,00,000' },
          { label: 'E noodles', x: 5.0, y: 7.0, size: 520, display: 'Brand E noodles: margin 7.0% · cost to serve 5.0% · sales ₹5,20,00,000' },
          { label: 'B soaps', x: 5.2, y: 5.8, size: 460, display: 'Brand B soaps: margin 5.8% · cost to serve 5.2% · sales ₹4,60,00,000' },
          { label: 'A snacks', x: 6.6, y: 9.0, size: 340, display: 'Brand A snacks: margin 9.0% · cost to serve 6.6% · sales ₹3,40,00,000' },
          { label: 'F hair oil', x: 5.6, y: 8.6, size: 280, display: 'Brand F hair oil: margin 8.6% · cost to serve 5.6% · sales ₹2,80,00,000' },
          { label: 'B sachets', x: 6.2, y: 5.5, size: 260, display: 'Brand B shampoo sachets: margin 5.5% · cost to serve 6.2% · sales ₹2,60,00,000' },
          { label: 'C dishwash', x: 4.7, y: 8.0, size: 210, display: 'Brand C dishwash: margin 8.0% · cost to serve 4.7% · sales ₹2,10,00,000' },
          { label: 'F skin cream', x: 4.6, y: 12.7, size: 202.24, display: 'Brand F skin cream: margin 12.7% · cost to serve 4.6% · sales ₹2,02,24,000' },
          { label: 'New brand (offer)', x: 4.9, y: 4.5, size: 300, tag: 'A', display: 'Offered margin 4.5% · our average cost to serve 4.9% · expected sales ₹3,00,00,000' }
        ] },
      finding: 'At 4.5% margin against 4.9% cost to serve, the new range would sit below the break-even line, with edible oil and shampoo sachets, the two lines that already lose money.',
      proof: [
        { figure: '4.5% margin, ₹3,00,00,000 a year', where: 'Offer letter from the new brand (PDF) · page 1 · lines 8–9' },
        { figure: '3.0% margin, 3.6% cost to serve (edible oil)', where: 'Brand profit workings (Excel) · sheet Brands · row 1' }
      ]
    },

    /* ---------- profit modules ---------- */
    s_segment_profit: {
      type: 'hbars', branch: 'b_cts', width: 'half',
      title: 'Profit after cost to serve, by customer type (FY 2025-26)',
      subtitle: 'Bars = gross margin minus cost to serve for each customer type. Hatched bars to the left = loss. Rows add to operating profit of ₹68,10,000. The three loss-making types sold ₹7,37,24,000.',
      data: { unit: '₹', rows: [
        { label: 'Kirana A, town (310)', value: 3978000, display: '₹39,78,000' },
        { label: 'Town supermarkets (24)', value: 1708000, display: '₹17,08,000' },
        { label: 'Wholesalers (38)', value: 1664000, display: '₹16,64,000' },
        { label: 'Chemists (96)', value: 1144000, display: '₹11,44,000' },
        { label: 'Kirana B, town (520)', value: 897000, display: '₹8,97,000' },
        { label: 'Institutions (14)', value: -441400, display: '−₹4,41,400', note: 'Loss' },
        { label: 'Bakeries & eateries (226)', value: -862400, display: '−₹8,62,400', note: 'Loss' },
        { label: 'Rural kirana (412)', value: -1277200, display: '−₹12,77,200', note: 'Loss' }
      ], total: { label: 'Operating profit', display: '₹68,10,000' } },
      finding: 'Five customer types make money; rural shops, eateries and institutions lose ₹25,81,000 between them.',
      proof: [
        { figure: '₹68,10,000 operating profit', where: 'Profit and loss FY 2025-26 (Tally, PDF) · page 2 · operating profit line' }
      ]
    },
    s_pbt_bridge: {
      type: 'waterfall', branch: 'b_interest', width: 'half',
      title: 'Profit before tax, FY 2024-25 to FY 2025-26',
      subtitle: 'First and last bars = profit before tax. “More sales” = the extra sales at last year’s gross margin of 7.2%. Margin bars = the change in margin on FY 2025-26 sales (the thin-margin mix = more sales to wholesalers, institutions and eateries). Cost bars = the change in each cost.',
      data: { unit: '₹', steps: [
        { label: 'Profit before tax FY 2024-25', value: 7179600, display: '₹71,79,600', kind: 'start' },
        { label: 'More sales at last year’s margin', value: 5142528, display: '+₹51,42,528', kind: 'up' },
        { label: 'Thin-margin sales mix', value: -1812128, display: '−₹18,12,128', kind: 'down' },
        { label: 'More scheme claims lapsed', value: -1680000, display: '−₹16,80,000', kind: 'down' },
        { label: 'Extra cash discounts to shops', value: -270000, display: '−₹2,70,000', kind: 'down' },
        { label: 'Delivery, salesmen, godown', value: -4490000, display: '−₹44,90,000', kind: 'down' },
        { label: 'Cash-credit interest', value: -1120000, display: '−₹11,20,000', kind: 'down' },
        { label: 'Profit before tax FY 2025-26', value: 2950000, display: '₹29,50,000', kind: 'end' }
      ] },
      finding: 'Sales growth added ₹51,42,528, but thinner margins, lapsed claims, higher delivery costs and ₹11,20,000 more interest took ₹93,72,128 away.',
      proof: [
        { figure: '₹71,79,600 → ₹29,50,000', where: 'Profit and loss FY 2024-25 and FY 2025-26 (Tally, PDF) · page 2 · net profit line' },
        { figure: '₹38,60,000 interest (₹27,40,000 a year earlier)', where: 'Cash-credit statements (PDF) · Apr 2025–Mar 2026 · interest lines' }
      ]
    },
    s_mix_shift: {
      type: 'stacked_bar', branch: 'b_mix', width: 'third',
      title: 'Sales by customer type, last two years',
      subtitle: 'Each bar = a year’s sales, split by customer type. Bars add to ₹39,68,00,000 and ₹46,82,24,000.',
      data: { unit: '₹',
        categories: ['FY 2024-25', 'FY 2025-26'],
        buckets: ['Wholesalers', 'Town supermarkets & institutions', 'Kirana & chemists', 'Rural kirana & eateries'],
        values: [[90800000, 65200000, 200200000, 40600000], [128000000, 73000000, 205500000, 61724000]],
        displays: [['₹9,08,00,000', '₹6,52,00,000', '₹20,02,00,000', '₹4,06,00,000'], ['₹12,80,00,000', '₹7,30,00,000', '₹20,55,00,000', '₹6,17,24,000']],
        total_label: 'Total sales',
        totals_display: ['₹39,68,00,000', '₹46,82,24,000'] },
      finding: '81.7% of the year’s sales growth came from wholesalers and from rural shops and eateries, the customers with the thinnest margin or the highest cost to serve.',
      proof: [
        { figure: 'Wholesalers ₹9,08,00,000 → ₹12,80,00,000 (+41%)', where: 'Sales register (Tally export, Excel) · sheets FY25 and FY26 · customer type totals' }
      ]
    },
    s_drop_size: {
      type: 'bars', branch: 'b_cts', width: 'third',
      title: 'Average order per delivery drop, by customer type (FY 2025-26)',
      subtitle: 'Bars = sales ÷ number of delivery drops for each customer type. Average for all customers: ₹3,955. A drop costs ₹90 on average (delivery costs ÷ 1,18,400 drops).',
      data: { unit: '₹', stacked: false,
        labels: ['Wholesalers', 'Supermarkets', 'Institutions', 'Kirana A', 'Chemists', 'Rural kirana', 'Kirana B', 'Eateries'],
        series: [ { name: 'Average order per drop', values: [33684, 21181, 12245, 3427, 2604, 2083, 1843, 1816], style: 'solid', displays: ['₹33,684', '₹21,181', '₹12,245', '₹3,427', '₹2,604', '₹2,083', '₹1,843', '₹1,816'] } ] },
      finding: 'At ₹90 a drop, an eatery delivery costs 5.0% of its order value; a wholesaler delivery costs 0.3%.',
      proof: [
        { figure: '₹1,816 average eatery drop', where: 'Sales register (Tally export, Excel) · sheet FY26 · pivot by customer type, row 9' },
        { figure: '₹90 per drop', where: 'Delivery expenses ledger (Tally) · FY 2025-26 · group total ÷ 1,18,400 drops from the delivery log' }
      ]
    },
    s_funnel_schemes: {
      type: 'funnel', branch: 'b_schemes', width: 'third',
      title: 'Brand scheme money: passed on to shops vs paid back (FY 2025-26)',
      subtitle: 'Each bar = scheme money at that point. ₹15,20,000 was never claimed; ₹6,40,000 was rejected by brands; ₹64,80,000 approved is still waiting to be paid.',
      data: { stages: [
        { label: 'Passed on to shops', value: 17360000, display: '₹1,73,60,000' },
        { label: 'Claimed from brands', value: 15840000, display: '₹1,58,40,000' },
        { label: 'Approved by brands', value: 15200000, display: '₹1,52,00,000' },
        { label: 'Paid to us so far', value: 8720000, display: '₹87,20,000' }
      ] },
      finding: 'Of ₹1,73,60,000 given to shops as schemes, ₹21,60,000 is lost for good and only ₹87,20,000 has come back.',
      proof: [
        { figure: '₹15,20,000 never claimed, ₹6,40,000 rejected', where: 'Scheme claims register (Excel) · sheet FY26 · columns K and L totals' }
      ]
    },
    s_trade_margin: {
      type: 'line', branch: 'b_prices', width: 'half',
      title: 'Trade margin and scheme money, % of sales, by quarter',
      subtitle: 'Solid = trade margin (sales − brand list cost) ÷ sales. Dashed = scheme money earned from brands ÷ sales. Together they make the gross margin: 7.2% in FY 2024-25, 6.4% in FY 2025-26.',
      data: { unit: '%',
        labels: ['Q1 FY25', 'Q2 FY25', 'Q3 FY25', 'Q4 FY25', 'Q1 FY26', 'Q2 FY26', 'Q3 FY26', 'Q4 FY26'],
        series: [
          { name: 'Trade margin', values: [3.2, 3.2, 3.1, 3.2, 3.2, 3.1, 3.2, 3.1], style: 'solid', displays: ['3.2%', '3.2%', '3.1%', '3.2%', '3.2%', '3.1%', '3.2%', '3.1%'] },
          { name: 'Scheme money', values: [4.1, 4.0, 3.9, 4.0, 3.6, 3.3, 3.1, 2.9], style: 'dashed', displays: ['4.1%', '4.0%', '3.9%', '4.0%', '3.6%', '3.3%', '3.1%', '2.9%'] }
        ] },
      finding: 'Brands did not cut the trade margin, which held at about 3.2% of sales; the fall came from scheme money, down from 4.0% to 3.2%.',
      proof: [
        { figure: '₹1,52,00,000 scheme money (3.2% of sales)', where: 'Scheme income ledger (Tally) · FY 2025-26 · closing balance' }
      ]
    },
    s_brand_profit: {
      type: 'hbars', branch: 'b_cts', width: 'half',
      title: 'Profit after cost to serve, by brand line (FY 2025-26)',
      subtitle: 'Bars = gross margin minus cost to serve for each brand line. Hatched bars to the left = loss. Interest on stock is not included. Rows add to operating profit of ₹68,10,000.',
      data: { unit: '₹', rows: [
        { label: 'Brand F skin cream', value: 1647000, display: '₹16,47,000' },
        { label: 'Brand A biscuits', value: 1380000, display: '₹13,80,000' },
        { label: 'Brand E noodles', value: 1040000, display: '₹10,40,000' },
        { label: 'Brand C detergents', value: 888000, display: '₹8,88,000' },
        { label: 'Brand F hair oil', value: 840000, display: '₹8,40,000' },
        { label: 'Brand A snacks', value: 816000, display: '₹8,16,000' },
        { label: 'Brand C dishwash', value: 693000, display: '₹6,93,000' },
        { label: 'Brand B soaps', value: 276000, display: '₹2,76,000' },
        { label: 'Brand B shampoo sachets', value: -182000, display: '−₹1,82,000', note: 'Loss' },
        { label: 'Brand D edible oil', value: -588000, display: '−₹5,88,000', note: 'Loss' }
      ], total: { label: 'Operating profit', display: '₹68,10,000' } },
      finding: 'Our biggest line by sales, Brand D edible oil, loses ₹5,88,000 after cost to serve; its margin is even thinner than the new offer’s.',
      proof: [
        { figure: '−₹5,88,000 edible oil', where: 'Brand profit workings (Excel) · sheet Brands · row 1' }
      ]
    },

    /* ---------- cash modules ---------- */
    s_cash_bridge: {
      type: 'waterfall', branch: 'b_paylate', width: 'half',
      title: 'From profit to cash: where FY 2025-26’s cash went',
      subtitle: 'First bar = operating profit. Each bar = cash that moved for that reason. Last bar = change in the bank balance, from ₹18,64,200 to ₹10,17,500 (the cash-credit account is shown as borrowing).',
      data: { unit: '₹', steps: [
        { label: 'Operating profit', value: 6810000, display: '₹68,10,000', kind: 'start' },
        { label: 'Add back depreciation on vans', value: 940000, display: '+₹9,40,000', kind: 'up' },
        { label: 'Shops and wholesalers owe more', value: -12910000, display: '−₹1,29,10,000', kind: 'down' },
        { label: 'More stock', value: -12570000, display: '−₹1,25,70,000', kind: 'down' },
        { label: 'More scheme claims waiting', value: -3360000, display: '−₹33,60,000', kind: 'down' },
        { label: 'We owe brands a little more', value: 710000, display: '+₹7,10,000', kind: 'up' },
        { label: 'Interest on cash credit', value: -3860000, display: '−₹38,60,000', kind: 'down' },
        { label: 'Partners’ drawings', value: -2360000, display: '−₹23,60,000', kind: 'down' },
        { label: 'New delivery van', value: -1450000, display: '−₹14,50,000', kind: 'down' },
        { label: 'Extra cash-credit borrowing', value: 27203300, display: '+₹2,72,03,300', kind: 'up' },
        { label: 'Change in bank balance', value: -846700, display: '−₹8,46,700', kind: 'end' }
      ] },
      finding: 'Profit brought in ₹77,50,000 before credit and stock; ₹2,88,40,000 more got stuck with shops, in stock and in claims, so borrowing rose ₹2,72,03,300.',
      proof: [
        { figure: '₹18,64,200 → ₹10,17,500', where: 'Bank statements FY 2025-26 (PDF) · current account · page 1 and page 36 closing lines' },
        { figure: '₹2,28,96,700 → ₹5,01,00,000 borrowed', where: 'Cash-credit statements (PDF) · March 2025 and March 2026 · closing lines' }
      ]
    },
    s_ageing_w: {
      type: 'stacked_bar', branch: 'b_paylate', width: 'third',
      title: 'What customers owe, by age (31 Mar 2026)',
      subtitle: 'Each bar = unpaid bills for one customer type, split by days since the bill. Bars add to ₹3,46,50,000.',
      data: { unit: '₹',
        categories: ['Wholesalers', 'Institutions', 'Town supermarkets', 'Kirana, chemists & eateries'],
        buckets: ['0–15 days', '16–30 days', '31–60 days', 'Over 60 days'],
        values: [
          [6230000, 4830000, 3160000, 1280000],
          [380000, 540000, 840000, 940000],
          [2000000, 1400000, 590000, 210000],
          [7280000, 3210000, 1270000, 490000]
        ],
        displays: [
          ['₹62,30,000', '₹48,30,000', '₹31,60,000', '₹12,80,000'],
          ['₹3,80,000', '₹5,40,000', '₹8,40,000', '₹9,40,000'],
          ['₹20,00,000', '₹14,00,000', '₹5,90,000', '₹2,10,000'],
          ['₹72,80,000', '₹32,10,000', '₹12,70,000', '₹4,90,000']
        ],
        total_label: 'Total owed: ₹3,46,50,000',
        totals_display: ['₹1,55,00,000', '₹27,00,000', '₹42,00,000', '₹1,22,50,000'] },
      finding: '₹87,80,000 is more than 30 days old; wholesalers hold ₹44,40,000 of it and institutions ₹17,80,000.',
      proof: [
        { figure: '₹87,80,000 over 30 days of ₹3,46,50,000', where: 'Receivables ageing (Tally export, Excel) · sheet 31-Mar-2026 · totals row 22' }
      ]
    },
    s_expiry: {
      type: 'hbars', branch: 'b_stock', width: 'third',
      title: 'Stock by shelf life left (31 Mar 2026)',
      subtitle: 'Bars = stock value by months left before the expiry date, from batch records. Rows add to ₹4,08,20,000.',
      data: { unit: '₹', rows: [
        { label: 'Over 6 months', value: 26130000, display: '₹2,61,30,000' },
        { label: '3–6 months', value: 8640000, display: '₹86,40,000' },
        { label: '1–3 months', value: 4150000, display: '₹41,50,000', note: 'Act now' },
        { label: 'Under 1 month', value: 1900000, display: '₹19,00,000', note: 'Act now' }
      ], total: { label: 'Total stock', display: '₹4,08,20,000' } },
      finding: '₹60,50,000 of stock has less than 3 months of shelf life left; ₹12,60,000 expired or was damaged last year.',
      proof: [
        { figure: '₹41,50,000 + ₹19,00,000', where: 'Batch-wise stock (Tally export, Excel) · sheet Expiry · rows 2–186' },
        { figure: '₹12,60,000 written off', where: 'Journal register (Tally) · FY 2025-26 · voucher JV-0412' }
      ]
    },
    s_days_w: {
      type: 'line', branch: 'b_suppliers', width: 'third',
      title: 'Cash days at each quarter end',
      subtitle: 'Days at each quarter end, using the last 12 months of sales or cost of goods. Solid = days customers take to pay. Dashed = days of stock. Dotted = days we take to pay brands.',
      data: { unit: 'days',
        labels: ['Q1 FY25', 'Q2 FY25', 'Q3 FY25', 'Q4 FY25', 'Q1 FY26', 'Q2 FY26', 'Q3 FY26', 'Q4 FY26'],
        series: [
          { name: 'Days customers take to pay', values: [18, 19, 19, 20, 22, 24, 25, 27], style: 'solid', displays: ['18 days', '19 days', '19 days', '20 days', '22 days', '24 days', '25 days', '27 days'] },
          { name: 'Days of stock', values: [26, 27, 27, 28, 29, 31, 33, 34], style: 'dashed', displays: ['26 days', '27 days', '27 days', '28 days', '29 days', '31 days', '33 days', '34 days'] },
          { name: 'Days we take to pay brands', values: [6, 6, 7, 6, 6, 6, 6, 6], style: 'dotted', displays: ['6 days', '6 days', '7 days', '6 days', '6 days', '6 days', '6 days', '6 days'] }
        ] },
      finding: 'Days customers take to pay rose from 20 to 27 and days of stock from 28 to 34; brands still want paying in about 6 days.',
      proof: [
        { figure: '₹72,00,000 owed to brands = 6 days', where: 'Balance sheet 31 Mar 2026 (Tally, PDF) · page 1 · sundry creditors line' }
      ]
    },
    s_cc_use: {
      type: 'area', branch: 'b_cash', width: 'third',
      title: 'Cash-credit borrowing at each month end vs the bank limit',
      subtitle: 'Shaded area = amount borrowed on the cash-credit account at each month end, FY 2025-26. Line = the bank limit of ₹5,25,00,000. Interest rate 10.5%.',
      data: { unit: '₹',
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [ { name: 'Borrowed', values: [24600000, 26100000, 29000000, 30800000, 33200000, 37100000, 39600000, 41200000, 43800000, 46000000, 48400000, 50100000], style: 'solid', displays: ['₹2,46,00,000', '₹2,61,00,000', '₹2,90,00,000', '₹3,08,00,000', '₹3,32,00,000', '₹3,71,00,000', '₹3,96,00,000', '₹4,12,00,000', '₹4,38,00,000', '₹4,60,00,000', '₹4,84,00,000', '₹5,01,00,000'] } ],
        target: { value: 52500000, label: 'Bank limit ₹5,25,00,000' } },
      finding: 'Borrowing more than doubled during the year, to ₹5,01,00,000 of a ₹5,25,00,000 limit (95.4% used).',
      proof: [
        { figure: '₹5,01,00,000 on 31 Mar 2026', where: 'Cash-credit statement (PDF) · March 2026 · page 3 · closing line' },
        { figure: '₹5,25,00,000 limit', where: 'Bank sanction letter (PDF) · page 2 · line 4' }
      ]
    },
    s_vans: {
      type: 'hbars', branch: 'b_capacity', width: 'third',
      title: 'Vehicle load used, by beat group (FY 2025-26)',
      subtitle: 'Bars = average share of each vehicle’s load space filled per trip, from the loading sheets. 3 own vans and 6 hired tempos.',
      data: { unit: '%', rows: [
        { label: 'Wholesale delivery (1 van)', value: 88, display: '88%' },
        { label: 'Town beats (2 vans)', value: 71, display: '71%' },
        { label: 'Rural beats (6 hired tempos)', value: 54, display: '54%' }
      ] },
      finding: 'Rural tempos run 54% full, so a new range could ride on them without another vehicle; wholesale delivery is nearly full.',
      proof: [
        { figure: '54% average load, rural beats', where: 'Loading sheets (Excel) · sheet FY26 · column F average' }
      ]
    }
  },

  questions: [
    /* ===================== Q1: profit falling ===================== */
    {
      id: 'q1',
      question: 'Sales grew 18% last year. Why did profit fall by more than half?',
      answer: 'Growth came from customers who cost more to serve than they earn, and scheme money lapsed; profit before tax fell from ₹71,79,600 to ₹29,50,000.',
      issue_tree: [
        { id: 'b_cts', label: 'Some customers cost more to serve than they earn', status: 'proved', figure: '652 accounts lose ₹25,81,000' },
        { id: 'b_mix', label: 'Growth came from thin-margin or costly customers', status: 'proved', figure: '81.7% of the growth' },
        { id: 'b_schemes', label: 'Schemes given to shops were not claimed back', status: 'proved', figure: '₹21,60,000 lapsed' },
        { id: 'b_interest', label: 'Interest on the cash-credit account rose', status: 'proved', figure: '+₹11,20,000' },
        { id: 'b_prices', label: 'Brands cut our trade margin', status: 'disproved', figure: 'Flat at about 3.2%' }
      ],
      hero: 's_quad_customers',
      order: ['s_quad_customers', 's_segment_profit', 's_pbt_bridge', 's_trade_margin', 's_mix_shift', 's_drop_size', 's_funnel_schemes'],
      kpis: ['gross_margin', 'cost_to_serve', 'drop_size', 'claims'],
      solutions_panel: {
        bottom_line: 'Profit fell because new sales went to customers who cost more to serve than they earn and scheme money lapsed; set minimum orders for small drops and claim every scheme on time.',
        what_went_wrong: [
          { text: 'Rural shops, eateries and institutions cost more to serve than they earn', figure: '−₹25,81,000', tag: 'D' },
          { text: 'Scheme money passed on to shops was never claimed back, or was rejected', figure: '₹21,60,000', tag: 'V' },
          { text: 'Delivery, salesmen and godown costs grew faster than margin', figure: '+₹44,90,000', tag: 'D' },
          { text: 'Interest on the cash-credit account rose', figure: '+₹11,20,000', tag: 'V' }
        ],
        actions: [
          { rank: 1, text: 'Claim every brand scheme before the brand’s deadline, with one claims register per brand', owner: 'Accounts manager', target: 'No claim left unclaimed (₹15,20,000 last year)', by: '31 Dec 2026', strength: 'strong',
            why: 'Most of the lapsed money was never claimed at all, so this needs only routine, not a price change.',
            proof: [ { figure: '₹15,20,000 never claimed, ₹6,40,000 rejected', where: 'Scheme claims register (Excel) · sheet FY26 · columns K and L totals' } ] },
          { rank: 2, text: 'Set a minimum order per delivery for rural shops and eateries, and serve small shops on fixed beat days', owner: 'Sales manager', target: 'Rural shops (−₹12,77,200) and eateries (−₹8,62,400) back to break-even', by: '31 Mar 2027', strength: 'strong',
            why: 'Their orders are small, so each ₹90 drop takes a large share of the margin.',
            proof: [
              { figure: '₹2,083 rural, ₹1,816 eatery drop', where: 'Sales register (Tally export, Excel) · sheet FY26 · pivot by customer type' },
              { figure: '₹90 per drop', where: 'Delivery expenses ledger (Tally) · FY 2025-26 · group total ÷ 1,18,400 drops' }
            ] },
          { rank: 3, text: 'Move institutions to shorter credit or cash on delivery, or reprice them', owner: 'Partner (sales)', target: 'Institutions back to break-even (−₹4,41,400 today)', by: '31 Mar 2027', strength: 'moderate',
            why: 'Institutions earn a thin margin but cost far more than that to serve.',
            proof: [ { figure: '4.2% margin vs 7.9% cost to serve', where: 'Customer profit workings (Excel) · sheet Segments · row 8' } ] },
          { rank: 4, text: 'Ask the main wholesalers for a small price rise or fewer, larger deliveries', owner: 'Partner (sales)', target: 'Wholesaler margin above 2.9%', by: '30 Jun 2027', strength: 'weak',
            why: 'Wholesalers are cheap to serve and still profitable, but their margin is thin and they drove most of the growth; pushing too hard could lose volume.',
            proof: [ { figure: '2.9% margin, 1.6% cost to serve', where: 'Customer profit workings (Excel) · sheet Segments · row 1' } ] }
        ],
        turnaround: 'Scenario (A): if rural shops, eateries and institutions break even (+₹25,81,000) and no scheme is left unclaimed (+₹15,20,000), operating profit would be about ₹1,09,11,000 a year instead of ₹68,10,000. The changes overlap a little.',
        verdict: 'The growth itself is not the problem; serving small orders at a high cost is. Both main fixes are in your hands.',
        only_if: [
          'Rural shops and eateries accept minimum orders or fixed delivery days without moving to a rival',
          'Brands keep their claim rules unchanged',
          'The cost of a delivery drop stays near ₹90'
        ]
      },
      radar: [
        { headline: 'The cash-credit limit is 95.4% used', figure: '₹5,01,00,000 of ₹5,25,00,000',
          why: 'One slow month of collections could hit the limit and stop purchases from brands.',
          proof: [ { figure: '₹5,01,00,000 on 31 Mar 2026', where: 'Cash-credit statement (PDF) · March 2026 · page 3 · closing line' } ],
          next: 'Watch the balance weekly and agree a temporary increase with the bank before the festival season.' },
        { headline: 'Brand F skin cream: 154 days of stock', figure: '₹74,40,000',
          why: 'Slow stock close to its expiry date may have to be written off or sold at a loss.',
          proof: [ { figure: '₹74,40,000 on 31 Mar 2026', where: 'Stock summary (Tally export, Excel) · sheet 31-Mar-2026 · row 118' } ],
          next: 'Ask Brand F to take back or re-scheme the oldest batches.' }
      ],
      solutions: ['sol_margin_guard']
    },

    /* ===================== Q2: cash short ===================== */
    {
      id: 'q2',
      question: 'Why are we always short of cash when we make a profit?',
      answer: 'Because ₹2,88,40,000 more got stuck with shops, in stock and in brand claims last year; the cash-credit account paid for it and is now 95.4% used.',
      issue_tree: [
        { id: 'b_paylate', label: 'Shops and wholesalers pay later', status: 'proved', figure: '20 → 27 days' },
        { id: 'b_stock', label: 'More cash sits in stock', status: 'proved', figure: '28 → 34 days' },
        { id: 'b_schemes', label: 'Scheme money from brands comes back slowly', status: 'proved', figure: '₹64,80,000 waiting' },
        { id: 'b_suppliers', label: 'Brands want paying faster', status: 'disproved', figure: 'Steady at 6 days' },
        { id: 'b_cash', label: 'The bank limit covered the gap and is nearly full', status: 'proved', figure: '95.4% of the limit used' }
      ],
      hero: 's_quad_pay',
      order: ['s_quad_pay', 's_cash_bridge', 's_ageing_w', 's_stock_days', 's_funnel_schemes', 's_expiry', 's_days_w', 's_cc_use'],
      kpis: ['dso', 'stock_days', 'claims', 'gross_margin'],
      solutions_panel: {
        bottom_line: 'Cash is short because ₹2,88,40,000 more is tied up with shops, in stock and in brand claims; collect what is over 30 days, cut slow stock and chase the claims before adding more sales on credit.',
        what_went_wrong: [
          { text: 'Shops and wholesalers took longer to pay', figure: '+₹1,29,10,000 (27 days)', tag: 'D' },
          { text: 'Stock grew, with slow and near-expiry lines', figure: '+₹1,25,70,000 (34 days)', tag: 'D' },
          { text: 'Brand scheme claims are waiting to be paid', figure: '₹64,80,000', tag: 'V' }
        ],
        actions: [
          { rank: 1, text: 'Collect everything over 30 days old, starting with wholesalers and institutions', owner: 'Accounts manager', target: 'Collect the ₹87,80,000 over 30 days', by: '31 Jan 2027', strength: 'strong',
            why: 'Wholesalers and institutions hold most of the overdue money and are few enough to call one by one.',
            proof: [
              { figure: '₹87,80,000 over 30 days', where: 'Receivables ageing (Tally export, Excel) · sheet 31-Mar-2026 · totals row 22' },
              { figure: '₹44,40,000 wholesalers, ₹17,80,000 institutions', where: 'Receivables ageing (Tally export, Excel) · sheet 31-Mar-2026 · rows 3–4' }
            ] },
          { rank: 2, text: 'Send the oldest skin-cream batches back to Brand F, or ask for a scheme to clear them', owner: 'Partner (purchase)', target: 'Skin cream back to the average of 34 days of stock (154 today)', by: '31 Dec 2026', strength: 'strong',
            why: 'Skin cream holds more stock than any other line and turns the slowest.',
            proof: [ { figure: '₹74,40,000, 154 days', where: 'Stock summary (Tally export, Excel) · sheet 31-Mar-2026 · row 118' } ] },
          { rank: 3, text: 'Chase every approved claim with each brand’s area sales manager every fortnight', owner: 'Accounts manager', target: 'Claims waiting back to last year’s ₹31,20,000', by: '31 Mar 2027', strength: 'moderate',
            why: 'Approved claims waiting for payment doubled in a year, and every rupee of it is funded by the cash-credit account.',
            proof: [ { figure: '₹64,80,000 vs ₹31,20,000', where: 'Scheme claims register (Excel) · sheet Pending · totals row 64' } ] },
          { rank: 4, text: 'Agree a maximum stock in days with each brand before accepting quarter-end loads', owner: 'Partner (purchase)', target: 'Stock back to last year’s 28 days', by: '30 Jun 2027', strength: 'weak',
            why: 'Quarter-end loads raise stock fast, but brands tie schemes to them, so this needs negotiation.',
            proof: [ { figure: '28 → 34 days', where: 'Stock summaries (Tally export, Excel) · sheets 31-Mar-2025 and 31-Mar-2026' } ] }
        ],
        turnaround: 'Scenario (A): collecting the ₹87,80,000 over 30 days and bringing claims back to last year’s level (₹33,60,000 less waiting) would free about ₹1,21,40,000 and cut cash-credit use from 95.4% to about 72.3% of the limit. These are one-time gains.',
        verdict: 'This is a cash-cycle problem, not a profit problem: the cash is with shops, in the godown and with the brands.',
        only_if: [
          'Wholesalers and institutions pay without disputes',
          'Brands pay the approved claims',
          'New sales growth is not bought with longer credit'
        ]
      },
      radar: [
        { headline: 'Interest now takes more than half of operating profit', figure: '₹38,60,000 of ₹68,10,000',
          why: 'If interest rises by the same ₹11,20,000 again, it would reach ₹49,80,000 next year, about three-quarters of this year’s operating profit (forecast, A).',
          proof: [ { figure: '₹38,60,000 interest', where: 'Cash-credit statements (PDF) · Apr 2025–Mar 2026 · interest lines' } ],
          next: 'Set a monthly borrowing ceiling and review it with the partners.' },
        { headline: '652 accounts lose money after cost to serve', figure: '−₹25,81,000',
          why: 'Rural shops, eateries and institutions cost more to deliver to than they earn, and they also use credit.',
          proof: [ { figure: '₹25,81,000 lost on 652 accounts', where: 'Customer profit workings (Excel) · sheet Segments · rows 5, 7 and 8' } ],
          next: 'Look at the margin question: set minimum orders for small drops.' }
      ],
      solutions: ['sol_collections', 'sol_scan_stock']
    },

    /* ===================== Q3: take a new brand? ===================== */
    {
      id: 'q3',
      question: 'A new brand offers us its packaged-food range at a 4.5% margin. Should we take it?',
      answer: 'Only for wholesalers, supermarkets and the rural beats with spare van space: at 4.5% it loses money on an average shop, which costs 4.9% of sales to serve, and the cash-credit limit is 95.4% used.',
      issue_tree: [
        { id: 'b_cts', label: 'The range earns more than it costs to serve', status: 'disproved', figure: '4.5% margin vs 4.9% average cost' },
        { id: 'b_mix', label: 'It can be sold through cheap-to-serve customers', status: 'cant_tell', figure: 'Wholesalers 1.6%, supermarkets 3.4% to serve' },
        { id: 'b_capacity', label: 'Our vehicles have room to carry it', status: 'proved', figure: 'Rural tempos 54% full' },
        { id: 'b_cash', label: 'We have the cash to stock it', status: 'disproved', figure: '95.4% of the limit used' }
      ],
      hero: 's_quad_brands',
      order: ['s_quad_brands', 's_brand_profit', 's_quad_customers', 's_vans', 's_cc_use', 's_mix_shift'],
      kpis: ['gross_margin', 'cost_to_serve', 'stock_days', 'dso'],
      solutions_panel: {
        bottom_line: 'Take it only for wholesalers, supermarkets and rural beats with spare space, and only with credit from the brand; at 4.5% it would lose money on most shop deliveries.',
        what_went_wrong: [
          { text: 'The offered margin is below our average cost to serve', figure: '4.5% vs 4.9%', tag: 'D' },
          { text: 'Our closest line, Brand D edible oil, already loses money after cost to serve', figure: '−₹5,88,000', tag: 'D' },
          { text: 'The cash-credit limit is almost full', figure: '95.4% used', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Offer to take the range for wholesalers and town supermarkets only, at first', owner: 'Partner (sales)', target: 'Sold only where cost to serve is below 4.5% (wholesalers 1.6%, supermarkets 3.4%)', by: '15 Dec 2026', strength: 'strong',
            why: 'These customers cost less to serve than the margin on offer, so every sale adds profit.',
            proof: [ { figure: '1.6% and 3.4% cost to serve', where: 'Customer profit workings (Excel) · sheet Segments · rows 1–2' } ] },
          { rank: 2, text: 'Ask the brand for credit that covers the stock it expects us to hold', owner: 'Partner (purchase)', target: 'No extra cash-credit borrowing for the new range', by: '15 Dec 2026', strength: 'strong',
            why: 'The cash-credit account is nearly full, so new stock must be paid for by the brand’s credit, not the bank’s.',
            proof: [ { figure: '₹5,01,00,000 of ₹5,25,00,000', where: 'Cash-credit statement (PDF) · March 2026 · page 3 · closing line' } ] },
          { rank: 3, text: 'Add the range to rural beats only on tempos with spare space', owner: 'Sales manager', target: 'Rural tempo loads up from 54%', by: '31 Mar 2027', strength: 'moderate',
            why: 'Rural tempos run about half empty, so extra cases cost little to carry, but rural shops still cost the most to serve overall.',
            proof: [ { figure: '54% load on rural beats', where: 'Loading sheets (Excel) · sheet FY26 · column F average' } ] },
          { rank: 4, text: 'Fix Brand D edible oil before adding another thin-margin brand', owner: 'Partner (sales)', target: 'Edible oil back to break-even (−₹5,88,000 today)', by: '30 Jun 2027', strength: 'weak',
            why: 'A thin-margin line we already carry loses money, and a similar one repeats the risk. It is weak because oil also brings wholesalers to us.',
            proof: [ { figure: '3.0% margin vs 3.6% cost to serve', where: 'Brand profit workings (Excel) · sheet Brands · row 1' } ] }
        ],
        turnaround: 'Scenario (A): if the new range sold ₹3,00,00,000 a year only to wholesalers (1.6% cost to serve), it would add about ₹8,70,000 of profit a year at a 4.5% margin; sold like an average shop line (4.9%), it would lose about ₹1,20,000.',
        verdict: 'Yes, but only on terms that keep it away from small shop deliveries and off the cash-credit account.',
        only_if: [
          'The brand gives credit that covers the stock',
          'Wholesalers and supermarkets want the range',
          'Brand D edible oil is repriced or served more cheaply'
        ]
      },
      radar: [
        { headline: '₹21,60,000 of scheme money lapsed last year', figure: '₹21,60,000',
          why: 'Most of it was never claimed; a new brand adds more schemes to track.',
          proof: [ { figure: '₹15,20,000 never claimed', where: 'Scheme claims register (Excel) · sheet FY26 · column K total' } ],
          next: 'Set up one claims register per brand before adding a new one.' },
        { headline: 'Customers take 7 days longer to pay', figure: '27 days (20 a year ago)',
          why: 'Slower payment is what filled the cash-credit account; a new brand on the same terms would add to it.',
          proof: [ { figure: '₹3,46,50,000 owed on 31 Mar 2026', where: 'Receivables ageing (Tally export, Excel) · sheet 31-Mar-2026 · totals row 22' } ],
          next: 'Start the overdue calls this month.' }
      ],
      solutions: ['sol_margin_guard']
    }
  ],

  solutions: {
    /* ===================== customer profit and order guard ===================== */
    sol_margin_guard: {
      problem: '652 accounts cost more to serve than they earn, losing ₹25,81,000 last year, and nobody sees it order by order.',
      tab: 'Accounts that lose money',
      name: 'Customer profit and order guard',
      kinds: ['software', 'connection', 'ai_assistant'],
      why_it_keeps_happening: {
        text: 'Tally shows sales and margin per bill, but not what each delivery, salesman visit and day of credit costs. Small drops look fine on the bill and lose money on the road.',
        proof: [
          { figure: '₹90 per delivery drop', where: 'Delivery expenses ledger (Tally) · FY 2025-26 · group total ÷ 1,18,400 drops' },
          { figure: '₹1,816 average eatery drop', where: 'Sales register (Tally export, Excel) · sheet FY26 · pivot by customer type, row 9' }
        ]
      },
      cost_of_waiting: {
        text: 'Another year like this repeats the loss on the 652 accounts below the line.',
        figure: '₹25,81,000', tag: 'D',
        basis: 'FY 2025-26 profit after cost to serve for rural shops, eateries and institutions, repeated for 12 months'
      },
      without_software: [
        'Set a minimum order value per delivery for rural shops and eateries, and deliver to small shops on fixed days.',
        'Move institutions to shorter credit or cash on delivery.',
        'Review the lowest-profit accounts with the sales team every month.'
      ],
      what_it_does: [
        'Reads every bill, scheme and receipt from Tally each night, plus the delivery and loading logs.',
        'Works out profit per outlet after delivery cost, salesman time, schemes and days of credit.',
        'Warns the salesman in the order app when an order is below the outlet’s minimum or the shop is over its credit limit.',
        'Suggests delivery days and minimum order values for each beat.',
        'A weekly AI summary names the outlets that slipped below the line, and why, in plain words.'
      ],
      before: 'Before: the owner sees margin per bill, and the cost of serving small shops stays hidden in fuel and salaries.',
      after: 'After: the salesman’s app says this small order costs more to deliver than it earns, and suggests adding items or moving it to Thursday’s van.',
      strength: 'moderate',
      change_mind: 'If shops buy elsewhere once minimum orders start, sales would fall more than costs. Watch order counts on rural beats for two months after the change.',
      projection: {
        baseline: {
          below_sales: { label: 'Sales to accounts below the line (FY 2025-26)', value: 73724000, display: '₹7,37,24,000', tag: 'D' },
          below_loss: { label: 'Yearly loss on those accounts after cost to serve', value: 2581000, display: '₹25,81,000', tag: 'D' },
          op_profit: { label: 'Operating profit (FY 2025-26)', value: 6810000, display: '₹68,10,000', tag: 'D' },
          beat_hours: { label: 'Supervisor time on beat and load planning a year (duty register)', value: 1248, display: '1,248 hours', tag: 'D' },
          fte_hours: { label: 'Working hours in one full-time month', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Margin won back on accounts below the line', min: 1, max: 3, step: 0.5, default: 2, unit: 'pts',
            source: 'Vendavo: pricing software captures 1% to 3% of extra gross margin (supplier’s claim). Profit Isle: finds 10% to 30% hidden profit improvement (supplier’s claim).',
            url: 'https://www.vendavo.com/' },
          { id: 'adoption', label: 'Share of those accounts moved to new terms', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–12 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 1, adoption: 50, months: 4 },
          expected: { effect: 2, adoption: 75, months: 3 },
          ambitious: { effect: 3, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Yearly loss on the 652 accounts below the line', before: 'b.below_loss', after: 'b.below_loss - b.below_sales*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'gain', label: 'Extra profit per year', formula: 'b.below_sales*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money',
            note: 'None counted. Much of the gain comes from fewer, larger deliveries (lower cost), not higher sales, and a few small shops may order less.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.beat_hours*0.5*l.adoption/100/12', format: 'hours',
            note: 'Beat and load planning the system does for you; we assume half of it goes.' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
            note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Margin won back of 1 to 3 points on the accounts below the line, through minimum orders, delivery days and prices', source: 'Vendavo (supplier’s claim)', url: 'https://www.vendavo.com/' },
          { text: 'Profit analysis by customer and order finds 10% to 30% hidden profit improvement', source: 'Profit Isle (supplier’s claim)', url: 'https://www.profitisle.com/' },
          { text: 'Shops moved to new terms keep buying from us', source: 'Tivor working assumption; test it with the cautious view' },
          { text: 'Half of beat and load planning time goes', source: 'Tivor working assumption [est]' },
          { text: 'One full-time month = 200 working hours (India, six-day week)', source: 'Tivor working assumption' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: {
        status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026',
        cost_low: 880000, cost_high: 1360000, cost_display: '₹8,80,000–₹13,60,000 (sample) [est]',
        running_monthly: 18000, weeks: '8–12 weeks',
        includes: [
          'Nightly link to Tally (bills, receipts, schemes)',
          'Profit per outlet after cost to serve',
          'Order-app warning for small orders and credit limits',
          'Suggested delivery days and minimum orders per beat',
          'Weekly AI summary for the partners',
          'Training for salesmen and the accounts team'
        ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    /* ===================== collections and claims ===================== */
    sol_collections: {
      problem: 'What customers owe rose ₹1,29,10,000 to ₹3,46,50,000, and ₹64,80,000 of scheme money is waiting, so the cash-credit limit is 95.4% used.',
      tab: 'Money owed and claims waiting',
      name: 'Collections and claims assistant on WhatsApp',
      kinds: ['automation', 'ai_assistant', 'connection'],
      why_it_keeps_happening: {
        text: 'Salesmen collect when they remember, and claims are filed by hand when someone has time. There is no daily list of who owes what, and no warning before an order goes to a shop that is already overdue.',
        proof: [
          { figure: '₹87,80,000 over 30 days', where: 'Receivables ageing (Tally export, Excel) · sheet 31-Mar-2026 · totals row 22' },
          { figure: '₹15,20,000 of schemes never claimed', where: 'Scheme claims register (Excel) · sheet FY26 · column K total' }
        ]
      },
      cost_of_waiting: {
        text: 'Each year this goes on, the business pays interest on the cash stuck with customers and brands, and loses claims that lapse.',
        figure: '₹38,68,350', tag: 'D',
        basis: '₹1,62,70,000 more owed by customers and brands × 10.5% cash-credit interest + ₹21,60,000 of claims lapsed in FY 2025-26'
      },
      without_software: [
        'Give each salesman a printed list of his overdue shops every morning.',
        'Stop new orders to any shop more than 30 days overdue until it pays.',
        'Claim every scheme within a week of it closing, with a checklist per brand.'
      ],
      what_it_does: [
        'Reads bills and receipts from Tally every night and builds each salesman’s collection list for the day.',
        'Sends polite WhatsApp reminders with a UPI payment link, in the shop’s language, and records the replies.',
        'Warns the salesman before he takes an order from a shop over its credit limit.',
        'Tracks every brand scheme from launch to claim to payment, and flags claims close to their deadline.',
        'An AI assistant drafts the weekly cash note for the partners: who paid, who is late, which claims are stuck.'
      ],
      before: 'Before: the accountant finds a claim has lapsed months after the scheme closed, and salesmen learn a shop is overdue only when it refuses to pay.',
      after: 'After: each morning the salesman gets his list on WhatsApp, shops get a reminder with a payment link, and the partners see which claims are due this week.',
      strength: 'moderate',
      change_mind: 'If brands pay scheme claims on their own fixed schedule whatever we send, claim follow-up would free less cash. Then claim terms agreed with each brand matter more.',
      projection: {
        baseline: {
          receivables: { label: 'What customers owe (31 Mar 2026)', value: 34650000, display: '₹3,46,50,000', tag: 'V' },
          dso: { label: 'Days customers take to pay', value: 27, display: '27 days', tag: 'D' },
          claims_lapsed: { label: 'Scheme claims lapsed (FY 2025-26)', value: 2160000, display: '₹21,60,000', tag: 'V' },
          cc_rate: { label: 'Interest rate on the cash-credit account', value: 10.5, display: '10.5%', tag: 'V' },
          collect_hours: { label: 'Time on payment follow-up and claim files a year (accounts team log)', value: 2400, display: '2,400 hours', tag: 'D' },
          fte_hours: { label: 'Working hours in one full-time month', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Fewer days customers take to pay', min: 10, max: 30, step: 5, default: 20, unit: '%',
            source: 'HighRadius: 20% drop in past-due balances, and its 2026 benchmark reports 30% shorter payment times (supplier’s claims). Atradius 2024: Indian business invoices are paid 34 days late on average.',
            url: 'https://www.highradius.com/product/collections-management-software/' },
          { id: 'adoption', label: 'Share of customers on reminders', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 6–8 weeks to go live, so 2 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 10, adoption: 50, months: 3 },
          expected: { effect: 20, adoption: 75, months: 2 },
          ambitious: { effect: 30, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Days customers take to pay', before: 'b.dso', after: 'b.dso*(1-l.effect/100*l.adoption/100)', format: 'number', suffix: ' days' },
          { id: 'cash', label: 'One-time cash freed from customers', formula: 'b.receivables*l.effect/100*l.adoption/100', format: 'money',
            note: 'Cash you get back once. Not counted in the yearly profit below.' },
          { id: 'gain', label: 'Extra profit per year', formula: 'o.cash*b.cc_rate/100 + b.claims_lapsed*0.5*l.adoption/100', format: 'money',
            note: 'Interest saved on the cash freed, plus half of the lapsed claims saved by claiming on time.' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money',
            note: 'None counted. Faster payment frees cash and cuts interest; it does not add sales.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.collect_hours*0.3*l.adoption/100/12', format: 'hours',
            note: 'Follow-up calls and claim paperwork; we assume 30% of it goes.' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
            note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Days to pay fall 10% to 30% with daily lists and reminders', source: 'HighRadius (supplier’s claims)', url: 'https://www.highradius.com/product/collections-management-software/' },
          { text: 'Late payment is the norm in Indian business sales: 34 days past due on average', source: 'Atradius, B2B payment practices trends, India 2024', url: 'https://group.atradius.com/knowledge-and-research/reports/b2b-payment-practices-trends-india-2024' },
          { text: 'Half of lapsed claims are saved by claiming on time (₹15,20,000 of the ₹21,60,000 lapsed was never claimed)', source: 'Your scheme claims register, FY 2025-26' },
          { text: '30% of follow-up time goes', source: 'HighRadius: 30% higher team productivity (supplier’s claim)', url: 'https://www.highradius.com/product/collections-management-software/' },
          { text: 'One full-time month = 200 working hours (India, six-day week)', source: 'Tivor working assumption' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: {
        status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026',
        cost_low: 620000, cost_high: 940000, cost_display: '₹6,20,000–₹9,40,000 (sample) [est]',
        running_monthly: 15000, weeks: '6–8 weeks',
        includes: [
          'Nightly link to Tally (bills and receipts)',
          'Daily collection list per salesman on WhatsApp',
          'Reminders with UPI payment links',
          'Credit-limit warning before order taking',
          'Scheme claims tracker per brand',
          'Weekly AI cash note for the partners'
        ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    /* ===================== barcode scanning and reorder ===================== */
    sol_scan_stock: {
      problem: 'Stock rose ₹1,25,70,000 to ₹4,08,20,000 (34 days), with ₹60,50,000 less than 3 months from expiry and ₹12,60,000 written off.',
      tab: 'Stock growing and expiring',
      name: 'Barcode scanning and smart reorder',
      kinds: ['hardware', 'software', 'ai_assistant', 'connection'],
      why_it_keeps_happening: {
        text: 'Stock is counted by hand once a quarter, and reorders follow habit or a brand’s quarter-end push. Batches and expiry dates are not tracked, so old stock is found too late.',
        proof: [
          { figure: '₹74,40,000 of skin cream, 154 days of stock', where: 'Stock summary (Tally export, Excel) · sheet 31-Mar-2026 · row 118' },
          { figure: '₹12,60,000 expired or damaged stock written off', where: 'Journal register (Tally) · FY 2025-26 · voucher JV-0412' }
        ]
      },
      cost_of_waiting: {
        text: 'Another year at this stock level costs interest on the stock held above last year’s 28 days, and more write-offs like this year’s.',
        figure: '₹20,16,000', tag: 'D',
        basis: 'About ₹72,00,000 of stock above last year’s 28 days of stock (at FY 2025-26 cost of goods) × 10.5% cash-credit interest = ₹7,56,000, plus ₹12,60,000 written off in FY 2025-26'
      },
      without_software: [
        'Count the biggest items every week, not once a quarter.',
        'Agree a maximum stock in days with each brand before accepting quarter-end loads.',
        'Sell or return any batch with less than 3 months of life left.'
      ],
      what_it_does: [
        'Handheld scanners at receiving, picking and loading record every case and batch with its expiry date.',
        'Live stock by item, batch and godown, kept in step with Tally automatically.',
        'Suggests reorder quantities per item from sales, beat plans and brand schemes.',
        'Flags batches near expiry so salesmen can push them or the brand can take them back.',
        'Catches wrong items at loading before the van leaves.'
      ],
      before: 'Before: a quarterly count finds expired cartons, and reorders follow the brand’s push rather than what shops buy.',
      after: 'After: the reorder list comes from what sold last week, and a Monday alert lists batches with less than 90 days of life left.',
      strength: 'weak',
      change_mind: 'If most extra stock comes from quarter-end loads the brands insist on, smarter reorders would free less cash. Then stock limits agreed with each brand matter more.',
      projection: {
        baseline: {
          stock: { label: 'Stock at year end (31 Mar 2026)', value: 40820000, display: '₹4,08,20,000', tag: 'V' },
          stock_days: { label: 'Days of stock', value: 34, display: '34 days', tag: 'D' },
          writeoffs: { label: 'Expired and damaged stock written off (FY 2025-26)', value: 1260000, display: '₹12,60,000', tag: 'V' },
          cc_rate: { label: 'Interest rate on the cash-credit account', value: 10.5, display: '10.5%', tag: 'V' },
          count_hours: { label: 'Godown team time on counts and finding stock a year (duty register)', value: 3120, display: '3,120 hours', tag: 'D' },
          fte_hours: { label: 'Working hours in one full-time month', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Less stock for the same sales', min: 10, max: 25, step: 5, default: 15, unit: '%',
            source: 'Netstock: customers reduce inventory by 10% to 25% (supplier’s claim). Katana: 30% fewer stock mismatches (supplier’s claim).',
            url: 'https://www.netstock.com/' },
          { id: 'adoption', label: 'Share of items scanned and planned', min: 25, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–12 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 10, adoption: 50, months: 4 },
          expected: { effect: 15, adoption: 75, months: 3 },
          ambitious: { effect: 25, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Days of stock', before: 'b.stock_days', after: 'b.stock_days*(1-l.effect/100*l.adoption/100)', format: 'number', suffix: ' days' },
          { id: 'cash', label: 'One-time cash freed from stock', formula: 'b.stock*l.effect/100*l.adoption/100', format: 'money',
            note: 'Cash you get back once, as stock comes down. Not counted in the yearly profit below.' },
          { id: 'gain', label: 'Extra profit per year', formula: 'o.cash*b.cc_rate/100 + b.writeoffs*0.5*l.adoption/100', format: 'money',
            note: 'Interest saved on the cash freed, plus half of today’s write-offs avoided by expiry alerts.' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money',
            note: 'None counted. Fewer stock-outs may add some sales, but we have not counted that.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.count_hours*0.3*l.adoption/100/12', format: 'hours',
            note: 'Counting and searching time; we assume 30% of it goes.' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
            note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Stock falls 10% to 25% for the same sales', source: 'Netstock (supplier’s claim)', url: 'https://www.netstock.com/' },
          { text: 'Fewer stock mismatches once every case is scanned', source: 'Katana: 30% fewer stock mismatches (supplier’s claim)', url: 'https://katanamrp.com/' },
          { text: 'Half of today’s expiry and damage write-offs are avoided', source: 'Tivor working assumption [est]' },
          { text: '30% of counting and searching time goes', source: 'Tivor working assumption [est]' },
          { text: 'One full-time month = 200 working hours (India, six-day week)', source: 'Tivor working assumption' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: {
        status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026',
        cost_low: 740000, cost_high: 1120000, cost_display: '₹7,40,000–₹11,20,000 (sample) [est]',
        running_monthly: 12000, weeks: '8–12 weeks',
        includes: [
          '6 rugged handheld scanners and 2 label printers',
          'Batch and expiry tracking per case',
          'Live stock by item, batch and godown, in step with Tally',
          'Reorder suggestions per item',
          'Near-expiry alerts to salesmen',
          'Godown and loading-bay training'
        ],
      },
      fair_note: 'Tivor builds this and supplies and fits the scanners and label printers. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    }
  },

  // Block 5b What's coming (owner feature C3; chapter 15 §8). Display strings only, ported from forecast.html (same made-up
  // wholesaler, FY to 31 Mar 2026). The browser computes and formats nothing; code produced every string.
  forecast: {
    basis: 'Worked out by code from your bank, sales and purchase records to 31 Mar 2026. Every range is built from how our forecasts missed on your own past; "rough" marks a period with too few past tests.',
    series: [
      { id: 'cash', title: 'Money available, by week', sub: 'Bank balance plus unused cash-credit limit at the end of each week. Forecast for the next 13 weeks; safety floor ₹10.1 L.',
        rows: [ { period: 'Week of 6 Apr', low: '₹39.8 L', middle: '₹44.3 L', high: '₹49.6 L' }, { period: 'Week of 4 May', low: '₹44.4 L', middle: '₹66.1 L', high: '₹80.4 L' },
                { period: 'Week of 1 Jun', low: '₹43.7 L', middle: '₹65.8 L', high: '₹89.2 L' }, { period: 'Week of 15 Jun', low: '−₹8.1 L', middle: '₹25.3 L', high: '₹46.8 L' },
                { period: 'Week of 29 Jun', low: '−₹22.0 L', middle: '₹15.6 L', high: '₹38.8 L' } ],
        track: 'Tested on your own past: one week ahead, the range held the real figure 38 times out of 46. Typical miss: ₹3.1 L. In each test, code chose the way of forecasting using only what was known on that date, as it does today. Further ahead (13 weeks), the range held 23 times out of 34. How it is worked out: starts from today’s money available, adds the money we expect in, and takes off payments already scheduled and the usual pattern of the rest.',
        how: 'Tests: the last 52 week-ends, Apr 2025 to Mar 2026 (46 counted after the first six). Two ways were tried on the same tests: the cash roll-forward (typical miss ₹3.0 L, range held 43 of 52) and "stays where it is, apart from payments already scheduled" (₹8.5 L, 44 of 52). The roll-forward won at every past date. Known events used: godown instalment ₹34.0 L due 15 Jun 2026 (purchase agreement, page 4); loan payments from the lender’s schedule. Both engines agree.' },
      { id: 'sales', title: 'Sales invoiced, by month', sub: 'Total of invoices each month. Forecast for six months; the last four are rough.',
        rows: [ { period: 'Apr 2026', low: '₹364.8 L', middle: '₹376.5 L', high: '₹385.9 L' }, { period: 'May 2026', low: '₹376.0 L', middle: '₹387.8 L', high: '₹394.3 L' },
                { period: 'Jun 2026', low: '₹381.8 L', middle: '₹387.2 L', high: '₹397.8 L', rough: true }, { period: 'Jul 2026', low: '₹343.9 L', middle: '₹351.1 L', high: '₹357.8 L', rough: true },
                { period: 'Aug 2026', low: '₹372.0 L', middle: '₹378.0 L', high: '₹388.2 L', rough: true }, { period: 'Sep 2026', low: '₹409.7 L', middle: '₹416.8 L', high: '₹427.1 L', rough: true } ],
        track: 'Tested on your own past: one month ahead, the range held the real figure 5 times out of 6. Typical miss: ₹9.8 L a month. Where there were too few past tests, the period is marked rough. How it is worked out: the same month last year, scaled by how much the business grew over the past year. Apr to Sep 2026 in total: ₹22.92 Cr to ₹23.13 Cr (middle ₹23.00 Cr; rough), against ₹22.10 Cr in Apr to Sep 2025.',
        how: 'Tests: 12 month-ends, Apr 2025 to Mar 2026 (two of the seven ways need 24 months of records first). The chosen way, the same month last year scaled by growth, had the smallest typical miss (₹9.5 L) and held 5 of 6; the next best, repeating the usual pattern of the year, missed by ₹12.0 L. Both engines agree.' },
      { id: 'margin', title: 'Gross margin, by month', sub: '(Sales − cost of goods, after brand scheme money) ÷ sales. Forecast for six months; break-even 5.3%.',
        rows: [ { period: 'Apr 2026', low: '5.54%', middle: '5.70%', high: '5.86%' }, { period: 'Jun 2026', low: '5.33%', middle: '5.44%', high: '5.60%' },
                { period: 'Aug 2026', low: '5.02%', middle: '5.19%', high: '5.35%' }, { period: 'Sep 2026', low: '4.92%', middle: '5.10%', high: '5.22%' } ],
        track: 'Tested on your own past: one month ahead, the range held the real figure 15 times out of 18. Typical miss: 0.10 pts. Further ahead (6 months), the range held 7 times out of 8. How it is worked out: a straight line through the past year of figures, carried forward.',
        how: 'Tests: 24 month-ends, Apr 2024 to Mar 2026 (18 counted). The straight line through the past year had the smallest typical miss (0.11 pts) and won at every past date. Break-even 5.3% = cost to serve 4.9% + interest 0.4% of sales, FY 2025-26. Both engines agree.' },
      { id: 'cust', title: 'Days Sample Mart takes to pay, by month', sub: 'Average days from invoice to payment, weighted by value. Agreed terms 45 days. Forecast for three months.',
        rows: [ { period: 'Apr 2026', low: '52 days', middle: '54 days', high: '58 days' }, { period: 'May 2026', low: '55 days', middle: '56 days', high: '60 days' }, { period: 'Jun 2026', low: '56 days', middle: '58 days', high: '62 days' } ],
        track: 'Tested on your own past: one month ahead, the range held the real figure 13 times out of 18. Typical miss: 1.9 days. Further ahead (3 months), the range held 8 times out of 14. How it is worked out: a straight line through the past year of figures, carried forward.',
        how: 'Tests: 24 month-ends, Apr 2024 to Mar 2026 (18 counted). The trend, the straight line and the average were within a tenth of the smallest misses; the straight line is the simplest, so it was chosen. When the choice was made again at each past date, different ways won at different times; the line above scores all of them. Agreed terms from the distribution agreement, page 2, clause 4.1. Both engines agree.' }
    ],
    impacts: [
      { severity: 'Act soon', headline: 'Sample Mart may take longer than 55 days to pay by May 2026 (forecast).',
        when: ['May 2026', 'in the tests: Apr to Jun 2026'],
        likely: ['Likely', 'in 22 of 22 tests on your past records', 'At that distance ahead (2 months), our ranges held 12 times out of 16. In your past records this never happened, so we cannot yet check how well this likelihood works for it.'],
        big: ['₹6.8 L to ₹10.5 L', 'money tied up beyond your agreed terms by June (middle ₹7.8 L)'],
        why: 'Sample Mart has paid a little later almost every month since Apr 2025, and they are your largest customer. If the trend continues, more of your money waits with them while you keep paying brand companies on time.',
        proof: [ ['52 days', 'D', 'Sample Mart’s days to pay, Mar 2026 · sales register matched to bank receipts'], ['45 days', 'V', 'Agreed terms · Distribution agreement (PDF) · page 2 · clause 4.1'], ['₹31.4 L', 'D', 'Sample Mart owes on 31 Mar 2026 · Sales register (Excel) · sheet Outstanding'] ],
        assume: ['Assumes their payment times keep moving as they did from Apr 2023 to Mar 2026.', 'A forecast, not a promise.'],
        actions: [
          { text: 'Agree a payment-date plan with Sample Mart for the overdue invoices and the next orders.', who: 'the owner', by: '1 May 2026', strength: 'moderate',
            effect: 'If done by 1 May: Likely → Possible (22 → 9 of 22 tests); if it goes less well: 10 of 22.',
            why: 'Their delays grew slowly and steadily rather than suddenly, which usually means terms slipped rather than a dispute. A dated plan resets the terms before the delay grows further.',
            proof: [ ['52 days', 'D', 'Mar 2026 · sales register matched to bank receipts'], ['34 days', 'D', 'Apr 2025 · the same'], ['45 days', 'V', 'agreed · Distribution agreement · page 2'] ],
            change: 'If their next payments arrive inside 45 days without a plan, or if a dispute over specific invoices explains the delay.', link: 'This is also Fix 3, action 2 in your playbook.' },
          { text: 'Hold new orders above Sample Mart’s credit limit until the overdue invoices are paid.', who: 'the owner or the accounts team', by: '1 May 2026', strength: 'weak',
            effect: 'If done by 1 May: Likely → Possible (22 → 10 of 22 tests); if it goes less well: 12 of 22.',
            why: 'A hold usually brings overdue money in quickly, but it can strain the relationship with your largest customer, so it comes second.',
            proof: [ ['₹31.4 L', 'D', 'owed on 31 Mar 2026 · Sales register · sheet Outstanding'] ],
            change: 'If Sample Mart accounts for more of your sales than the records show, or if they agree the plan above.' } ],
        all: 'If all the actions above are done: Likely → Possible (22 → 9 of 22 tests); if they go less well: 10. Some of these actions bring in the same money, so their effects are not added together.' },
      { severity: 'Act soon', headline: 'Money available may fall below your safety floor around the week of 15 Jun (forecast).',
        when: ['Week of 15 Jun', 'in the tests: 15 Jun to 22 Jun'],
        likely: ['Possible', 'in 23 of 52 tests on your past records', 'These tests overlap and cover only 4 separate stretches of your past, so treat how likely it is as rough. At that distance ahead (11 weeks), our ranges held 25 times out of 36.'],
        big: ['−₹24.8 L to ₹37.9 L', 'lowest point (middle ₹15.6 L); where it fell below, up to ₹41.9 L under the floor (middle ₹14.5 L)'],
        why: 'The quarter-end stock push from the brand companies and the godown instalment fall in the same fortnight. In 23 of 52 tests the money left was less than your safety floor of ₹10.1 L, the money for a fortnight of your fixed payments and loan payments.',
        proof: [ ['₹48.2 L', 'V', 'Money available on 31 Mar 2026 · bank statement page 6 + cash-credit statement page 2'], ['₹34.0 L', 'V', 'Godown instalment due 15 Jun 2026 · purchase agreement (PDF) · page 4 · clause 3.2'], ['₹24.4 L', 'D', 'Quarter-end stock push above a normal fortnight · bank lines, last four quarter ends'] ],
        assume: ['Uses the payments already scheduled in your documents and the usual pattern of money in and out from Apr 2023 to Mar 2026.', 'Counts unused cash-credit limit as money available; not loans that are not yet approved.', 'A forecast, not a promise.'],
        actions: [
          { text: 'Chase the scheme claims the largest brand companies owe you and agree a payment date for each.', who: 'the owner or the accounts team', by: '18 May 2026', strength: 'moderate',
            effect: 'If done by 18 May: Possible → Unlikely (23 → 10 of 52 tests); if it goes less well: 18 of 52. Lowest point higher by ₹16.6 L (middle).',
            why: '₹41.6 L of claims sit with the largest brand companies. In your own records, a share of chased claims was paid within weeks, which lifts the low point before mid-June.',
            proof: [ ['₹41.6 L', 'V', 'claims pending from the largest brand companies · claim statements Mar 2026'] ],
            change: 'If the brand companies have already scheduled these payments for July or later, or dispute the claims.', link: 'This is also Fix 3, action 1 in your playbook.' },
          { text: 'Ask your suppliers to split the June quarter-end stock order so that part of it arrives after the low weeks.', who: 'the owner or the purchasing manager', by: '1 Jun 2026', strength: 'weak',
            effect: 'If done by 1 Jun: still Possible (23 → 19 of 52 tests); if it goes less well: 19 of 52. Lowest point higher by ₹9.8 L (middle).',
            why: 'The extra stock bought at the end of each quarter is the largest outflow in the low fortnight. Moving part of it a few weeks later keeps the money in the business when the instalment falls due.',
            proof: [ ['₹24.4 L', 'D', 'above a normal fortnight in the last four quarter ends · bank lines'] ],
            change: 'If a brand company’s scheme money depends on taking the whole order before the quarter ends.' } ],
        also: 'Also helps here: the payment-date plan with Sample Mart (impact 1): still Possible (23 → 21 of 52 tests). Lowest point higher by ₹6.0 L.',
        all: 'If all the actions above are done: Possible → Unlikely (23 → 5 of 52 tests); if they go less well: 8. Lowest point middle ₹42.7 L.' },
      { severity: 'Keep an eye on it', headline: 'Gross margin may fall below the 5.3% you need to break even, first around Aug 2026 (forecast).',
        when: ['Aug 2026', 'in the tests: Jun to Sep 2026'],
        likely: ['Likely', 'in 19 of 19 tests on your past records', 'These tests overlap and cover only 4 separate stretches of your past, so treat how likely it is as rough. At that distance ahead (5 months), our ranges held 7 times out of 10.'],
        big: ['up to 0.54 pts below', 'break-even by Sep 2026 (middle 0.25 pts where it fell below); every 0.1 pt is about ₹2.3 L of profit over these months'],
        why: 'Gross margin has fallen by a little almost every month for a year. If it keeps falling at that pace, sales would no longer cover the cost of serving customers and the interest.',
        proof: [ ['6.4%', 'D', 'Gross margin FY 2025-26 · Profit and loss (Tally, PDF) · page 1'], ['7.2%', 'D', 'Gross margin FY 2024-25 · Profit and loss (Tally, PDF) · page 1'], ['5.3%', 'D', 'Break-even: cost to serve 4.9% + interest 0.4% of sales, FY 2025-26'] ],
        assume: ['Assumes the straight-line fall from Apr 2025 to Mar 2026 continues.', 'A forecast, not a promise.'],
        actions: [
          { text: 'Stop the extra discount to the customer group whose margin is thinnest, starting with the next orders.', who: 'the owner or the sales manager', by: '1 May 2026', strength: 'moderate',
            effect: 'If done by 1 May: still Likely (19 → 13 of 19 tests); if it goes less well: 16 of 19.',
            why: 'Wholesalers get an extra discount on top of scheme money and earn the thinnest margin of any group. Ending it lifts margin across the whole business.',
            proof: [ ['2.9%', 'D', 'Wholesalers’ margin on ₹12.80 Cr of sales · customer profit workings'] ],
            change: 'If those wholesalers would move their orders elsewhere, which the records cannot show.', link: 'This is also Fix 1, action 1 in your playbook.' },
          { text: 'Pass the suppliers’ price rises on to your customers within a week of each rise.', who: 'the owner or the sales manager', by: '1 May 2026', strength: 'weak',
            effect: 'If done by 1 May: still Likely (19 → 16 of 19 tests); if it goes less well: 18 of 19.',
            why: 'Cost of goods rose faster than your selling prices over the past year; part of the fall in margin is price rises you absorbed.',
            proof: [ ['6.4%', 'D', 'Gross margin FY 2025-26 · Profit and loss · page 1'] ],
            change: 'If the brand companies set your selling prices, so you cannot pass rises on.', link: 'This is also Fix 1, action 2 in your playbook.' } ],
        all: 'If all the actions above are done: Likely → Possible (19 → 10 of 19 tests); if they go less well: 13.' }
    ],
    cant: [ { what: 'Sales by product line', reason: 'the invoices carry no product lines, so there is nothing to forecast by product' } ],
    lastcheck: [ ['Sales, Oct 2025', 'forecast ₹454.2 L to ₹476.7 L (rough) · actual ₹462.2 L', '✓ inside'], ['Days Sample Mart takes to pay, Dec 2025', 'forecast 41 to 49 days · actual 46 days', '✓ inside'], ['Gross margin, Mar 2026', 'forecast 5.8% to 6.2% · actual 5.8%', '✓ inside'] ]
  },
  caveats: [
    'Records came in one version only (Tally exports). Send the same records as PDF too, so every figure can be fully checked.',
    'Cost to serve is shared out by delivery drops, salesman visits and days of credit. It is a working estimate, not an accounting figure.',
    'Profit by brand line uses the same sharing method; interest on stock is not included.',
    'Scheme claims waiting are taken from the claims register; brands may still reject some of them.',
    'Vehicle load figures come from hand-filled loading sheets.',
    'Staff time used in the projections comes from the FY 2025-26 duty register and accounts team log: beat and load planning 1,248 hours, payment follow-up and claim files 2,400 hours, godown counts and searching 3,120 hours.',
    'Targets in the plan come from your own figures (last year, the average, break-even), never from outside benchmarks.',
    'Turnaround figures are scenarios (A). The changes overlap, so they do not simply add up.',
    'This is an analysis of your records, not an audit.'
  ],

  research: { sources: [
    { title: 'IBEF: FMCG industry in India (updated Sep 2026)', url: 'https://www.ibef.org/industry/fmcg' },
    { title: 'Atradius: B2B payment practices trends, India 2024', url: 'https://group.atradius.com/knowledge-and-research/reports/b2b-payment-practices-trends-india-2024' },
    { title: 'Wikipedia: Micro, Small and Medium Enterprises Development Act, 2006 (45-day payment rule)', url: 'https://en.wikipedia.org/wiki/Micro,_Small_and_Medium_Enterprises_Development_Act,_2006' },
    { title: 'Wikipedia: Cash conversion cycle', url: 'https://en.wikipedia.org/wiki/Cash_conversion_cycle' },
    { title: 'Wikipedia: Inventory turnover', url: 'https://en.wikipedia.org/wiki/Inventory_turnover' },
    { title: 'US Census Bureau: Annual Wholesale Trade Survey', url: 'https://www.census.gov/programs-surveys/awts.html' },
    { title: 'Bizom: distribution software for consumer brands in India', url: 'https://bizom.com/' },
    { title: 'TallyPrime: accounting and stock for Indian businesses', url: 'https://tallysolutions.com/tally-prime/' },
    { title: 'Zoho Inventory: stock, barcode and reorder points', url: 'https://www.zoho.com/inventory/' },
    { title: 'Netstock: inventory planning (supplier’s claims)', url: 'https://www.netstock.com/' },
    { title: 'Vendavo: pricing software (supplier’s claims)', url: 'https://www.vendavo.com/' },
    { title: 'Pricefx: pricing software (supplier’s claims)', url: 'https://www.pricefx.com/' },
    { title: 'Profit Isle: profit by customer and transaction (supplier’s claims)', url: 'https://www.profitisle.com/' },
    { title: 'Zilliant: pricing and sales software for distributors', url: 'https://zilliant.com/' },
    { title: 'HighRadius: collections software (supplier’s claims)', url: 'https://www.highradius.com/product/collections-management-software/' },
    { title: 'Katana: stock and production software (supplier’s claims)', url: 'https://katanamrp.com/' }
  ] }
});
