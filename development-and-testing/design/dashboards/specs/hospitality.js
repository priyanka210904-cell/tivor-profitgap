/* Tivor dashboard spec: Hotels & hospitality (sample data only, made up).
   Format: design/dashboards/SPEC.md section 3. Research and sources: docs/80-industries/hospitality.md.
   Every figure here is invented for design. No real client figures. */
PGD.add({
  id: 'hospitality', label: 'Hotels & hospitality',
  client: { name: 'Sample Harbour Hotel', country: 'IN', currency: 'INR', locale: 'en-IN' },
  period: { current: 'FY 2025-26', options: ['FY 2023-24', 'FY 2024-25', 'FY 2025-26', 'Q1 FY 2026-27 (partial)', '3 years'] },
  trust: 'single',
  layout: 'story', motif: { pattern: 'waves', glyph: 'key-bed' },
  vocabulary: { unit: 'room night', units: 'room nights', guest: 'guest', guests: 'guests', place: 'hotel', rooms: '64 rooms' },

  kpis: [
    { id: 'occupancy', label: 'Occupancy', value: '71.4%', tag: 'D', definition: 'Room nights sold ÷ room nights available (64 rooms × 365 nights)', delta: '+4.6 pts vs FY 2024-25', metric: 'occupancy_pct' },
    { id: 'adr', label: 'Average room rate (ADR)', value: '₹5,450', tag: 'D', definition: 'Room revenue ÷ room nights sold', delta: '−1.3% vs FY 2024-25', metric: 'adr' },
    { id: 'revpar', label: 'Revenue per available room (RevPAR)', value: '₹3,892', tag: 'D', definition: 'Room revenue ÷ room nights available', delta: '+5.5% vs FY 2024-25', metric: 'revpar' },
    { id: 'net_revpar', label: 'Net RevPAR', value: '₹3,424', tag: 'D', definition: '(Room revenue − commissions − paid boosts − payment fees) ÷ room nights available', delta: '+2.6% vs FY 2024-25', metric: 'net_revpar' },
    { id: 'goppar', label: 'Gross operating profit per available room (GOPPAR)', value: '₹1,933', tag: 'D', definition: 'Gross operating profit ÷ room nights available', delta: '−7.1% vs FY 2024-25', metric: 'goppar' },
    { id: 'cost_to_sell', label: 'Cost to sell a room', value: '12.0%', tag: 'D', definition: '(Commissions + paid boosts + payment fees) ÷ room revenue', delta: '+2.5 pts vs FY 2024-25', metric: 'acquisition_cost_pct' }
  ],

  basics: { opening: '₹48,26,500', money_in: '₹12,75,40,800', money_out: '₹12,87,95,300', closing: '₹35,72,000', tag: 'V' },

  sections: {
    s_flow_channels: {
      type: 'flow', branch: 'b1', width: 'full',
      title: 'Where room revenue came from, and how much the hotel kept',
      subtitle: 'Left: FY 2025-26 room revenue by where the booking came from (guest-paid, before GST). Right: what was paid to sell those rooms, and what the hotel kept. Widths are to scale.',
      data: {
        sources: [
          { label: 'Online travel sites', value: 46362000, display: '₹4,63,62,000' },
          { label: 'Direct: website, phone, walk-in', value: 22726000, display: '₹2,27,26,000' },
          { label: 'Corporate accounts', value: 14545000, display: '₹1,45,45,000' },
          { label: 'Tour operators', value: 7273000, display: '₹72,73,000' }
        ],
        middle: { label: 'Room revenue (guest-paid, before GST)', display: '₹9,09,06,000' },
        sinks: [
          { label: 'Online travel site commission', value: 8577000, display: '₹85,77,000', kind: 'lose' },
          { label: 'Paid listing boosts', value: 940000, display: '₹9,40,000', kind: 'lose' },
          { label: 'Tour operator commission', value: 727300, display: '₹7,27,300', kind: 'lose' },
          { label: 'Card and payment fees', value: 671000, display: '₹6,71,000', kind: 'lose' },
          { label: 'Kept by the hotel', value: 79990700, display: '₹7,99,90,700', kind: 'keep' }
        ]
      },
      finding: 'For every ₹100 a guest paid for a room, the hotel kept ₹88.0; online travel sites took ₹20.5 of every ₹100 booked through them.',
      proof: [
        { figure: '₹4,63,62,000', where: 'Channel manager export (CSV) · bookings FY2025-26 · total of column Gross where source = online travel site' },
        { figure: '₹85,77,000', where: 'Online travel site invoices (PDF) · Apr 2025–Mar 2026 · sum of 12 monthly invoice totals' }
      ]
    },

    s_cash_flow: {
      type: 'flow', branch: 'c3', width: 'full',
      title: 'Where the cash came from, and where it went',
      subtitle: 'Left: money that came into the bank in FY 2025-26, by source, plus what was taken from the opening balance. Right: what the money was spent on. Widths are to scale.',
      data: {
        sources: [
          { label: 'Direct guests, restaurant and events', value: 63820800, display: '₹6,38,20,800' },
          { label: 'Online travel site payouts', value: 38420000, display: '₹3,84,20,000' },
          { label: 'Corporate accounts', value: 14460000, display: '₹1,44,60,000' },
          { label: 'Tour operators', value: 6840000, display: '₹68,40,000' },
          { label: 'New loan for renovation', value: 4000000, display: '₹40,00,000' },
          { label: 'Taken from the bank balance', value: 1254500, display: '₹12,54,500' }
        ],
        middle: { label: 'Cash used in FY 2025-26', display: '₹12,87,95,300' },
        sinks: [
          { label: 'Salaries and wages', value: 30210000, display: '₹3,02,10,000', kind: 'lose' },
          { label: 'Suppliers: food, rooms, repairs, admin', value: 34355000, display: '₹3,43,55,000', kind: 'lose' },
          { label: 'Power and fuel', value: 10640000, display: '₹1,06,40,000', kind: 'lose' },
          { label: 'Taxes: GST, property, income tax', value: 15355300, display: '₹1,53,55,300', kind: 'lose' },
          { label: 'Loan repayments and interest', value: 18600000, display: '₹1,86,00,000', kind: 'lose' },
          { label: 'Renovation of 24 rooms', value: 14000000, display: '₹1,40,00,000', kind: 'keep' },
          { label: 'Owner drawings and cash with no purpose noted', value: 5635000, display: '₹56,35,000', kind: 'lose' }
        ]
      },
      finding: 'The ₹1,40,00,000 renovation and ₹1,86,00,000 of loan payments came out of the same account as daily takings; only ₹40,00,000 of the renovation was borrowed.',
      proof: [
        { figure: '₹1,40,00,000', where: 'Bank statement (PDF) · Jun–Aug 2025 · 9 payments to the renovation contractor, pages 3, 7 and 11' },
        { figure: '₹40,00,000', where: 'Loan statement (PDF) · term loan 2 · disbursement dated 14 Jul 2025' }
      ]
    },

    s_gop_bridge: {
      type: 'waterfall', branch: 'b1', width: 'full',
      title: 'Why gross operating profit fell ₹34,60,700',
      subtitle: 'Gross operating profit (GOP) FY 2024-25 to FY 2025-26. Rises add, falls subtract. GOP = total revenue − all hotel running costs, before property costs, interest and depreciation.',
      data: {
        unit: '₹',
        steps: [
          { label: 'GOP FY 2024-25', value: 48620000, display: '₹4,86,20,000', kind: 'start' },
          { label: 'More room revenue', value: 4766400, display: '+₹47,66,400', kind: 'up' },
          { label: 'More food, drink and other revenue', value: 1189600, display: '+₹11,89,600', kind: 'up' },
          { label: 'Commissions and fees', value: -2742130, display: '−₹27,42,130', kind: 'down' },
          { label: 'Payroll', value: -2070000, display: '−₹20,70,000', kind: 'down' },
          { label: 'Power and fuel', value: -1555000, display: '−₹15,55,000', kind: 'down' },
          { label: 'GST no longer claimable', value: -1462000, display: '−₹14,62,000', kind: 'down' },
          { label: 'Food and drink cost', value: -707900, display: '−₹7,07,900', kind: 'down' },
          { label: 'Other costs', value: -879670, display: '−₹8,79,670', kind: 'down' },
          { label: 'GOP FY 2025-26', value: 45159300, display: '₹4,51,59,300', kind: 'end' }
        ]
      },
      finding: 'Room revenue rose ₹47,66,400, but commissions, payroll, power and the GST change took ₹78,29,130 more.',
      proof: [
        { figure: '₹27,42,130', where: 'Tally ledger (Excel) · Commission & fees group · FY2025-26 total less FY2024-25 total' },
        { figure: '₹14,62,000', where: 'Purchase register (Excel) · sheet GST · input tax on rows dated 22 Sep 2025–31 Mar 2026' }
      ]
    },

    s_ota_share: {
      type: 'line', branch: 'b1', width: 'half',
      title: 'Online travel sites took a bigger share every month',
      subtitle: 'Share of each month’s room revenue booked through online travel sites. Dashed: FY 2024-25 (average 44.0%). Solid: FY 2025-26 (average 51.0%).',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'FY 2024-25', values: [41.2, 41.8, 42.6, 43.2, 43.6, 43.9, 44.2, 44.6, 44.9, 45.3, 46.0, 46.7], style: 'dashed' },
          { name: 'FY 2025-26', values: [47.6, 48.4, 49.3, 49.9, 50.4, 50.8, 51.2, 51.6, 52.1, 52.6, 53.4, 54.7], style: 'solid' }
        ],
        unit: '%'
      },
      finding: 'The share climbed every month, from 47.6% in April to 54.7% in March.',
      proof: [
        { figure: '51.0%', where: 'Channel manager export (CSV) · bookings FY2025-26 · pivot by source, total row' },
        { figure: '18.5% average commission', where: 'Online travel site invoices (PDF) · ₹85,77,000 commission ÷ ₹4,63,62,000 gross' }
      ]
    },

    s_net_night: {
      type: 'hbars', branch: 'b1', width: 'half',
      title: 'What each room night kept, by where it was booked',
      subtitle: 'Room revenue after commission, boosts and payment fees, divided by room nights sold through that source, FY 2025-26.',
      data: {
        unit: '₹',
        rows: [
          { label: 'Direct', value: 5752, display: '₹5,752', note: '3,880 room nights' },
          { label: 'Tour operators', value: 4676, display: '₹4,676', note: '1,400 room nights' },
          { label: 'Corporate accounts', value: 4668, display: '₹4,668', note: '3,060 room nights' },
          { label: 'Online travel sites', value: 4418, display: '₹4,418', note: '8,340 room nights' }
        ],
        total: { label: 'All room nights (16,680)', display: '₹4,796' }
      },
      finding: 'A room night booked direct keeps ₹1,334 more than one booked through an online travel site.',
      proof: [
        { figure: '8,340 room nights', where: 'Channel manager export (CSV) · bookings FY2025-26 · count of nights where source = online travel site' },
        { figure: '₹5,752', where: 'Derived: (₹2,27,26,000 − ₹4,10,000 card fees) ÷ 3,880 direct room nights' }
      ]
    },

    s_power: {
      type: 'bars', branch: 'b2', width: 'half',
      title: 'The power bill rose in every month',
      subtitle: 'Power and fuel paid each month (grid electricity, diesel for the generator, LPG). Outline: FY 2024-25 (₹92,40,000). Solid: FY 2025-26 (₹1,07,95,000).',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'FY 2024-25', values: [920000, 980000, 900000, 730000, 710000, 750000, 770000, 690000, 650000, 660000, 670000, 810000], style: 'outline' },
          { name: 'FY 2025-26', values: [1120000, 1180000, 1080000, 845000, 815000, 865000, 895000, 785000, 745000, 755000, 765000, 945000], style: 'solid' }
        ],
        unit: '₹', stacked: false
      },
      finding: 'Power cost per occupied room rose from ₹592 to ₹647; April to June alone cost ₹5,80,000 more than last year.',
      proof: [
        { figure: '₹1,07,95,000', where: 'Tally ledger (Excel) · Power & fuel · FY2025-26 closing balance' },
        { figure: '16,680 room nights', where: 'PMS night audit report (PDF) · FY2025-26 summary · page 2 · rooms sold' }
      ]
    },

    s_ladder: {
      type: 'ladder', branch: 'b2', width: 'half',
      title: 'From total revenue to profit, per occupied room',
      subtitle: 'FY 2025-26. Each step subtracts the costs named. Percent of total revenue; per occupied room = amount ÷ 16,680 room nights sold.',
      data: {
        rows: [
          { label: 'Total revenue (rooms, food and drink, other)', display: '₹12,70,06,000', pct: 100.0, per_unit: '₹7,614' },
          { label: 'After commissions, boosts and payment fees', display: '₹11,60,90,700', pct: 91.4, per_unit: '₹6,960' },
          { label: 'After payroll, food and drink cost, room supplies', display: '₹6,85,24,300', pct: 54.0, per_unit: '₹4,108' },
          { label: 'Gross operating profit (after power, upkeep, sales, admin, GST cost)', display: '₹4,51,59,300', pct: 35.6, per_unit: '₹2,707' },
          { label: 'Profit before tax (after property tax, insurance, interest, depreciation)', display: '₹2,51,39,300', pct: 19.8, per_unit: '₹1,507' }
        ]
      },
      finding: 'Each occupied room brings in ₹7,614 but leaves ₹1,507 of profit before tax.',
      proof: [
        { figure: '₹12,70,06,000', where: 'Profit and loss statement (PDF) · FY2025-26 · page 1 · total income' },
        { figure: '₹2,51,39,300', where: 'Profit and loss statement (PDF) · FY2025-26 · page 2 · profit before tax' }
      ]
    },

    s_cash_month: {
      type: 'bars', branch: 'c4', width: 'half',
      title: 'Money in and money out, month by month',
      subtitle: 'Bank receipts (solid) and bank payments (outline) each month, FY 2025-26. Money in includes the ₹40,00,000 loan received in July.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'Money in', values: [11950000, 12320000, 7470000, 6970000, 7710000, 8210000, 11200000, 12440000, 14180800, 13190000, 11200000, 10700000], style: 'solid' },
          { name: 'Money out', values: [10760000, 11020000, 11900000, 12165300, 11520000, 10130000, 10130000, 10260000, 10640000, 10260000, 9370000, 10640000], style: 'outline' }
        ],
        unit: '₹', stacked: false
      },
      finding: 'From June to September ₹1,53,55,300 more went out than came in; the account ran overdrawn from July to December, lowest −₹80,38,800 at the end of September.',
      proof: [
        { figure: '−₹80,38,800', where: 'Bank statement (PDF) · Sep 2025 · page 4 · closing balance' },
        { figure: '₹12,75,40,800 in, ₹12,87,95,300 out', where: 'Bank statement (Excel) · FY2025-26 · column totals, sheet All months' }
      ]
    },

    s_loan_cover: {
      type: 'line', branch: 'c4', width: 'half',
      title: 'In the monsoon, the hotel’s own cash did not cover the loan payments',
      subtitle: 'Solid: cash left each month from running the hotel (receipts from guests and customers − salaries, suppliers, power and taxes). Dashed: loan repayments and interest each month. FY 2025-26.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [
          { name: 'Cash left from running the hotel', values: [3700000, 4010000, 615000, -3830000, 925000, 1440000, 3600000, 4525000, 5550500, 5040000, 4010000, 3395000], style: 'solid' },
          { name: 'Loan repayments and interest', values: [1550000, 1550000, 1550000, 1550000, 1550000, 1550000, 1550000, 1550000, 1550000, 1550000, 1550000, 1550000], style: 'dashed' }
        ],
        unit: '₹', target: { value: 1550000, label: 'Monthly loan payment ₹15,50,000' }
      },
      finding: 'Across the year the hotel’s own cash (₹3,29,80,500) covered loan payments 1.8 times, but in June–September running the hotel used ₹8,50,000 more than it brought in, so it covered none of the ₹62,00,000 of loan payments.',
      proof: [
        { figure: '₹15,50,000 a month', where: 'Loan statement (PDF) · term loans 1 and 2 · repayment schedule page 2' },
        { figure: '−₹8,50,000 Jun–Sep', where: 'Bank statement (Excel) · Jun–Sep 2025 · operating receipts less operating payments' }
      ]
    },

    s_dues: {
      type: 'stacked_bar', branch: 'c1', width: 'half',
      title: 'Who owes the hotel money, and for how long',
      subtitle: 'Amounts owed to the hotel at 31 Mar 2026, by who owes it and days since the bill. Online travel sites: payouts due for stays already completed.',
      data: {
        categories: ['Corporate accounts', 'Online travel sites', 'Tour operators', 'Banquets and events'],
        buckets: ['0–30 days', '31–60 days', '61–90 days', '90+ days'],
        values: [
          [1420000, 960000, 510000, 330000],
          [980000, 210000, 110000, 275000],
          [410000, 320000, 240000, 190000],
          [160000, 90000, 20000, 15000]
        ],
        unit: '₹', total_label: 'Total owed ₹62,40,000 (31 Mar 2025: ₹38,10,000)'
      },
      finding: '₹16,90,000 has been owed for more than 60 days; corporate accounts owe almost half of that.',
      proof: [
        { figure: '₹62,40,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2026 · grand total, row 41' },
        { figure: '₹8,40,000 corporate over 60 days', where: 'Debtors ageing (Excel) · sheet 31-Mar-2026 · rows 4–17, columns F and G' }
      ]
    },

    s_payout_days: {
      type: 'bullet', branch: 'c2', width: 'half',
      title: 'How long each kind of customer takes to pay',
      subtitle: 'Average days from bill (or guest check-out) to money in the bank, weighted by amount, FY 2025-26. The mark shows the agreed terms.',
      data: {
        rows: [
          { label: 'Corporate accounts', actual: 58, target: 30, max: 90, display: '58 days', target_display: '30-day terms' },
          { label: 'Tour operators', actual: 47, target: 30, max: 90, display: '47 days', target_display: '30-day terms' },
          { label: 'Online travel sites', actual: 19, target: 7, max: 90, display: '19 days', target_display: '7 days in the contract' },
          { label: 'Banquets and events', actual: 12, target: 7, max: 90, display: '12 days', target_display: '7-day terms' }
        ]
      },
      finding: 'Corporate accounts take almost twice their 30-day terms; online travel sites pay 12 days later than their contract says.',
      proof: [
        { figure: '58 days', where: 'Receipts register (Excel) · FY2025-26 · corporate rows, invoice date to receipt date' },
        { figure: '₹3,85,000 short or disputed over 60 days', where: 'Online travel site payout statements (PDF) · Oct 2025–Jan 2026 · lines marked adjusted' }
      ]
    },

    s_heat: {
      type: 'heatmap', branch: 'd1', width: 'full',
      title: 'When the hotel is full, and when it is not',
      subtitle: 'Average occupancy for each weekday in each month, FY 2025-26, rounded to whole percent.',
      data: {
        rows: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        cols: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
        values: [
          [68, 70, 70, 69, 79, 85, 58],
          [70, 72, 72, 71, 81, 87, 60],
          [50, 52, 52, 51, 61, 67, 40],
          [48, 50, 50, 49, 59, 65, 38],
          [53, 55, 55, 54, 64, 70, 43],
          [58, 60, 60, 59, 69, 75, 48],
          [73, 75, 75, 74, 84, 90, 63],
          [80, 82, 82, 81, 91, 97, 70],
          [86, 88, 88, 87, 97, 99, 76],
          [82, 84, 84, 83, 93, 99, 72],
          [78, 80, 80, 79, 89, 95, 68],
          [72, 74, 74, 73, 83, 89, 62]
        ],
        unit: '%', scale_note: 'Darker = fuller. Lightest 38%, darkest 99%.'
      },
      finding: 'Fridays and Saturdays from November to January run 91–99% full; June to September weekdays run 48–60%.',
      proof: [
        { figure: '71.4% for the year', where: 'PMS night audit report (PDF) · FY2025-26 summary · page 2' },
        { figure: '365 nightly figures', where: 'PMS daily occupancy report (Excel) · sheet FY2025-26 · column D' }
      ]
    },

    s_full_nights: {
      type: 'bars', branch: 'd1', width: 'half',
      title: 'Nights when every room was sold',
      subtitle: 'Number of nights each month with all 64 rooms sold, FY 2025-26.',
      data: {
        labels: ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'],
        series: [ { name: 'Nights with all 64 rooms sold', values: [2, 3, 0, 0, 1, 0, 4, 7, 12, 8, 5, 4], style: 'solid' } ],
        unit: 'nights', stacked: false
      },
      finding: 'All 64 rooms sold on 46 nights, 40 of them between October and March; on an average night 18 rooms stayed empty.',
      proof: [
        { figure: '46 nights', where: 'PMS daily occupancy report (Excel) · sheet FY2025-26 · rows where rooms sold = 64' },
        { figure: '18.3 empty rooms a night', where: 'Derived: 64 − 16,680 room nights ÷ 365' }
      ]
    },

    s_rate_bands: {
      type: 'hbars', branch: 'd3', width: 'half',
      title: 'Room rates on busy nights barely rose',
      subtitle: 'Average room rate by how full the hotel was that night, FY 2025-26. Note shows room nights sold in each group.',
      data: {
        unit: '₹',
        rows: [
          { label: '100% full (46 nights)', value: 5790, display: '₹5,790', note: '2,944 room nights' },
          { label: '85–99% full (92 nights)', value: 5620, display: '₹5,620', note: '5,336 room nights' },
          { label: '60–84% full (131 nights)', value: 5380, display: '₹5,380', note: '6,026 room nights' },
          { label: 'Under 60% full (96 nights)', value: 4824, display: '₹4,824', note: '2,374 room nights' }
        ],
        total: { label: 'All nights', display: '₹5,450' }
      },
      finding: 'On sold-out nights rooms sold for only 6.2% above the average rate; in FY 2024-25 the gap was 11.0%.',
      proof: [
        { figure: '₹5,790', where: 'PMS night audit report (PDF) · 46 sold-out nights · ADR line, collated in Excel sheet Bands' },
        { figure: '11.0% gap in FY 2024-25', where: 'PMS night audit report (PDF) · FY2024-25 · same method, sheet Bands-PY' }
      ]
    },

    s_annex: {
      type: 'table', branch: 'd2', width: 'full',
      title: 'What a 16-room annex would need to sell',
      subtitle: 'Annex cost ₹4,80,00,000 (contractor quote). Each sold night keeps ₹4,418 (today’s online travel site net, D) less ₹944 running cost (D), less ₹18,00,000 a year fixed annex costs (A). Before loan interest.',
      data: {
        columns: ['Annex occupancy (A)', 'Room nights sold', 'Cash left per year', 'Years to pay back'],
        rows: [
          ['12.6%: every sold-out night spills over', '736', '₹7,56,864', '63.4'],
          ['25.0%', '1,460', '₹32,72,040', '14.7'],
          ['38.0%: about an 8-year payback', '2,219', '₹59,08,806', '8.1'],
          ['55.0%', '3,212', '₹93,58,488', '5.1']
        ]
      },
      finding: 'Even if every one of your 46 sold-out nights filled the annex, it would sell 12.6% of its nights and take 63 years to pay back.',
      proof: [
        { figure: '₹4,80,00,000', where: 'Contractor quotation (PDF) · annex block, 16 rooms · page 5 · total' },
        { figure: '₹944 per occupied room', where: 'Derived: (room supplies ₹58,40,000 + half of power ₹53,97,500 + housekeeping payroll ₹45,00,000) ÷ 16,680' }
      ]
    }
  },

  questions: [
    {
      id: 'q1', question: 'Why did profit fall this year when we sold more rooms?',
      answer: 'Gross operating profit fell ₹34,60,700 (−7.1%) because more rooms were sold through online travel sites at higher commission, and power, payroll and the new GST rule cost ₹50,87,000 more.',
      issue_tree: [
        { id: 'b1', label: 'More rooms were sold through online travel sites, at higher commission', status: 'proved', figure: '44.0% → 51.0% of room revenue' },
        { id: 'b2', label: 'Power and payroll rose faster than revenue', status: 'proved', figure: '+₹36,25,000' },
        { id: 'b3', label: 'The GST change made input tax a cost', status: 'proved', figure: '₹14,62,000' },
        { id: 'b4', label: 'Guests spent less in the restaurant', status: 'disproved', figure: 'Food, drink and other revenue +3.4%' },
        { id: 'b5', label: 'Rooms took more staff hours to clean', status: 'cant_tell', figure: 'No duty rota records' }
      ],
      module_branches: { s_gop_bridge: 'b3' },
      hero: 's_flow_channels',
      order: ['s_flow_channels', 's_gop_bridge', 's_ota_share', 's_net_night', 's_power', 's_ladder'],
      kpis: ['occupancy', 'adr', 'revpar', 'net_revpar', 'goppar', 'cost_to_sell'],
      solutions_panel: {
        bottom_line: 'Profit fell ₹34,60,700 although occupancy rose 4.6 points: online travel sites took ₹27,42,130 more in commissions and fees, and power, payroll and the GST change took ₹50,87,000 more. Win back direct guests and cut room power first.',
        what_went_wrong: [
          { text: 'Online travel sites’ share of room revenue rose from 44.0% to 51.0%, and their average commission from 17.0% to 18.5%', figure: '+₹27,42,130 in commissions and fees', tag: 'D' },
          { text: 'Payroll rose 7.3% while total revenue rose 4.9%', figure: '+₹20,70,000', tag: 'D' },
          { text: 'Power and fuel per occupied room rose 9.3%', figure: '₹592 → ₹647', tag: 'D' },
          { text: 'Since 22 Sep 2025, GST paid on commissions and supplies can no longer be claimed back', figure: '₹14,62,000', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Win back direct bookings: best-rate promise on your own website, a payment link for phone and chat enquiries, and return offers to past guests', owner: 'Front office manager', target: 'Online travel sites back to 45% of room revenue', by: '31 Mar 2027', strength: 'strong',
            why: 'A room night booked direct keeps ₹5,752; the same night through an online travel site keeps ₹4,418.',
            proof: [ { figure: '₹5,752 vs ₹4,418', where: 'Derived from channel manager export (CSV) · bookings FY2025-26 · net by source' }, { figure: '51.0%', where: 'Channel manager export (CSV) · FY2025-26 · pivot by source, total row' } ] },
          { rank: 2, text: 'Renegotiate commission with each online travel site and stop paid listing boosts that do not pay back', owner: 'Revenue manager', target: 'Average commission back to 17.0%; boosts back to ₹3,10,000 a year (FY 2024-25 level)', by: '31 Dec 2026', strength: 'strong',
            why: 'Commission rose from 17.0% to 18.5% and boosts tripled from ₹3,10,000 to ₹9,40,000 in one year.',
            proof: [ { figure: '₹9,40,000', where: 'Online travel site invoices (PDF) · FY2025-26 · lines labelled promotion' }, { figure: '18.5%', where: 'Online travel site invoices (PDF) · ₹85,77,000 ÷ ₹4,63,62,000' } ] },
          { rank: 3, text: 'Switch off power in empty rooms: key-card switches and air-conditioning set-back when guests are out or rooms are unsold. Try 4 rooms first', owner: 'Chief engineer', target: 'Power per occupied room back to ₹592', by: '30 Jun 2027', strength: 'moderate',
            why: 'Power per occupied room rose from ₹592 to ₹647, and the bill rose in every month, not only in summer.',
            proof: [ { figure: '₹1,07,95,000', where: 'Tally ledger (Excel) · Power & fuel · FY2025-26 closing balance' }, { figure: '₹5,80,000 more in Apr–Jun', where: 'Electricity bills (PDF) · Apr–Jun 2025 vs Apr–Jun 2024' } ] },
          { rank: 4, text: 'Hold payroll growth to revenue growth: review rosters against occupancy by weekday', owner: 'General manager', target: 'Payroll back to 23.5% of revenue (FY 2024-25 level; 24.0% now)', by: '31 Mar 2027', strength: 'moderate',
            why: 'Payroll rose 7.3% while revenue rose 4.9%; weekday occupancy in the monsoon is 48–60%.',
            proof: [ { figure: '₹3,04,80,000', where: 'Payroll register (Excel) · FY2025-26 · total row' }, { figure: '48–60%', where: 'PMS daily occupancy report (Excel) · Jun–Sep 2025 · Mon–Thu' } ] },
          { rank: 5, text: 'Ask your tax adviser how the 5% no-credit GST rule affects room pricing near ₹7,500 and services billed separately', owner: 'Accountant', target: 'Written advice on file', by: '31 Dec 2026', strength: 'weak',
            why: 'Input tax of ₹14,62,000 became a cost in six months; the rule depends on room price, which we did not test.',
            proof: [ { figure: '₹14,62,000', where: 'Purchase register (Excel) · sheet GST · input tax 22 Sep 2025–31 Mar 2026' } ] }
        ],
        turnaround: 'If online travel sites go back to 45% of room revenue at 17.0% commission and boosts fall to ₹3,10,000, about ₹21.5 L a year comes back (A). Power back to ₹592 per occupied room saves about ₹9.2 L (A). Together about ₹30.7 L of the ₹34.6 L fall (A). The changes overlap a little.',
        verdict: 'Fixable. Demand is not the problem: occupancy rose 4.6 points. The fall comes from how rooms are sold and run.',
        only_if: [
          'Direct prices never undercut the rate parity your online travel site contracts require',
          'Power controls are proven on 4 rooms before fitting all 64',
          'Payroll grows no faster than revenue'
        ]
      },
      radar: [
        { headline: 'Online travel site bookings cancel twice as often', figure: '19.4% vs 9.1% direct', why: 'A cancelled room was held back from other guests; late cancellations on busy nights are rarely resold.', proof: [ { figure: '19.4%', where: 'Channel manager export (CSV) · cancellations tab · FY2025-26 · online travel sites' } ], next: 'Offer non-refundable rates with a small discount, and take a deposit on direct group bookings.' },
        { headline: 'Corporate accounts owe ₹8,40,000 for more than 60 days', figure: '₹8,40,000', why: 'The longer a bill waits, the less likely it is to be paid in full.', proof: [ { figure: '₹8,40,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2026 · corporate rows, columns F and G' } ], next: 'Pause new credit for accounts over 60 days until they pay.' }
      ],
      solutions: ['sol_direct', 'sol_energy']
    },

    {
      id: 'q2', question: 'Why is cash so tight when the hotel made a profit?',
      answer: 'Cash fell ₹12,54,500 in a profitable year because ₹1,00,00,000 of renovation was paid from daily takings, ₹62,40,000 is still owed to the hotel, and monsoon months could not cover the loan payments.',
      issue_tree: [
        { id: 'c1', label: 'Money owed to the hotel grew', status: 'proved', figure: '₹38,10,000 → ₹62,40,000' },
        { id: 'c2', label: 'Online travel site payouts arrive late or short', status: 'proved', figure: '19 days; ₹3,85,000 disputed' },
        { id: 'c3', label: 'Renovation was paid from day-to-day cash', status: 'proved', figure: '₹1,40,00,000 spent, ₹40,00,000 borrowed' },
        { id: 'c4', label: 'Monsoon months cannot cover the loan payments', status: 'proved', figure: '0% covered in Jun–Sep' },
        { id: 'c5', label: 'Cash withdrawals went to hotel costs', status: 'cant_tell', figure: '₹9,80,000 with no purpose noted' }
      ],
      module_branches: { s_heat: 'c4' },
      hero: 's_cash_flow',
      order: ['s_cash_flow', 's_cash_month', 's_loan_cover', 's_dues', 's_payout_days', 's_heat'],
      kpis: ['occupancy', 'revpar', 'goppar', 'cost_to_sell'],
      solutions_panel: {
        bottom_line: 'The hotel earns cash, but ₹1,00,00,000 of renovation came from daily takings and ₹62,40,000 is still owed to you. Collect what is owed and pay for the next renovation with a loan, not the daily account.',
        what_went_wrong: [
          { text: 'Renovation of 24 rooms was paid mostly from the daily account', figure: '₹1,40,00,000 spent; ₹40,00,000 borrowed', tag: 'V' },
          { text: 'Money owed to the hotel rose in one year', figure: '₹38,10,000 → ₹62,40,000', tag: 'D' },
          { text: 'Corporate accounts take 58 days to pay against 30-day terms', figure: '58 days', tag: 'D' },
          { text: 'June to September brought in less than went out', figure: '−₹1,53,55,300', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Pay for the remaining 40 rooms’ renovation with a term loan, not the daily account', owner: 'Owner', target: 'No renovation paid from the operating account', by: '31 Mar 2027', strength: 'strong',
            why: 'Only ₹40,00,000 of the ₹1,40,00,000 spent on 24 rooms was borrowed, and the account then ran overdrawn from July to December.',
            proof: [ { figure: '₹1,40,00,000', where: 'Bank statement (PDF) · Jun–Aug 2025 · payments to the renovation contractor' }, { figure: '−₹80,38,800', where: 'Bank statement (PDF) · Sep 2025 · page 4 · closing balance' } ] },
          { rank: 2, text: 'Chase corporate and tour operator bills every week, and pause credit for any account over 60 days', owner: 'Accounts manager', target: 'Clear the ₹16,90,000 owed for more than 60 days', by: '31 Dec 2026', strength: 'strong',
            why: '₹16,90,000 has been owed for more than 60 days, and corporate accounts take 58 days against 30-day terms.',
            proof: [ { figure: '₹16,90,000', where: 'Debtors ageing (Excel) · sheet 31-Mar-2026 · columns F and G, total' }, { figure: '58 days', where: 'Receipts register (Excel) · FY2025-26 · corporate rows' } ] },
          { rank: 3, text: 'Match every online travel site payout to its bookings each week and raise disputes within 7 days', owner: 'Accounts executive', target: 'Recover the ₹3,85,000 short or disputed', by: '31 Jan 2027', strength: 'moderate',
            why: 'Payouts arrive 19 days after check-out against 7 in the contract, and ₹3,85,000 is short or disputed.',
            proof: [ { figure: '₹3,85,000', where: 'Online travel site payout statements (PDF) · Oct 2025–Jan 2026 · lines marked adjusted' } ] },
          { rank: 4, text: 'Take a deposit on corporate group bookings and events when they are confirmed', owner: 'Sales manager', target: 'Deposit on every group booking', by: '31 Mar 2027', strength: 'moderate',
            why: 'Banquets and events pay in 12 days; corporate accounts take 58.',
            proof: [ { figure: '12 days vs 58 days', where: 'Receipts register (Excel) · FY2025-26 · by customer type' } ] },
          { rank: 5, text: 'Record a purpose for every cash withdrawal', owner: 'Owner', target: 'Every withdrawal has a purpose and a receipt', by: '31 Dec 2026', strength: 'weak',
            why: '₹9,80,000 was withdrawn with no purpose noted, so we cannot tell whether it paid hotel costs.',
            proof: [ { figure: '₹9,80,000', where: 'Bank statement (Excel) · FY2025-26 · 31 self-withdrawals, sheet Cash' } ] }
        ],
        turnaround: 'Clearing the dues over 60 days brings in about ₹16.9 L once (A). Corporate accounts paying on 30-day terms instead of 58 days frees about ₹12 L more (A). Funding the remaining 40 rooms by loan keeps their cost out of the monsoon months (A).',
        verdict: 'The hotel makes enough cash from rooms and food; the squeeze comes from how the renovation was paid for and how slowly customers pay.',
        only_if: [
          'The bank agrees a term loan for the next renovation phase',
          'Credit is paused for accounts over 60 days, without exceptions',
          'Payout disputes are raised within 7 days'
        ]
      },
      radar: [
        { headline: 'The GST change turned ₹14,62,000 of input tax into a cost', figure: '₹14,62,000 in six months', why: 'Since 22 Sep 2025, rooms priced at ₹7,500 or less carry 5% GST with no input credit, so GST on commissions and supplies is now a cost.', proof: [ { figure: '₹14,62,000', where: 'Purchase register (Excel) · sheet GST · 22 Sep 2025–31 Mar 2026' } ], next: 'Ask your tax adviser to confirm the treatment before pricing next season.' },
        { headline: 'The power bill rose 16.8%', figure: '₹92,40,000 → ₹1,07,95,000', why: 'Power is a fixed monthly payment that does not fall in the monsoon, when cash is shortest.', proof: [ { figure: '₹1,07,95,000', where: 'Tally ledger (Excel) · Power & fuel · FY2025-26' } ], next: 'Check the contracted load and tariff with the electricity board; trial room power controls.' },
        { headline: 'Online travel site bookings cancel twice as often', figure: '19.4% vs 9.1% direct', why: 'Cancellations push cash further out and leave rooms unsold.', proof: [ { figure: '19.4%', where: 'Channel manager export (CSV) · cancellations tab · FY2025-26' } ], next: 'Offer non-refundable rates for online travel site bookings.' }
      ],
      solutions: ['sol_direct']
    },

    {
      id: 'q3', question: 'Should we build a 16-room annex for ₹4,80,00,000?',
      answer: 'Not yet: the hotel was full on only 46 nights, so the annex would need far more demand than you have to pay back; earn more from the 64 rooms first by pricing busy nights better and selling more direct.',
      issue_tree: [
        { id: 'd1', label: 'The hotel is full most nights', status: 'disproved', figure: 'Full on 46 of 365 nights' },
        { id: 'd2', label: 'Extra rooms would pay back in time', status: 'cant_tell', figure: 'Needs 38% annex occupancy; no record of guests turned away' },
        { id: 'd3', label: 'Busy nights are priced too low', status: 'proved', figure: 'Only +6.2% on sold-out nights' },
        { id: 'd4', label: 'Extra nights would mostly come through online travel sites, which keep less', status: 'proved', figure: '₹4,418 vs ₹5,752 net' }
      ],
      module_branches: { s_flow_channels: 'd4', s_net_night: 'd4', s_ladder: null },
      hero: 's_flow_channels',
      order: ['s_flow_channels', 's_heat', 's_full_nights', 's_rate_bands', 's_annex', 's_net_night', 's_ladder'],
      kpis: ['occupancy', 'adr', 'revpar', 'goppar'],
      solutions_panel: {
        bottom_line: 'Do not build the annex yet. You were full on 46 nights; even if every one of them filled the annex, it would take 63 years to pay back. Raise rates on busy nights and sell more direct first.',
        what_went_wrong: [
          { text: 'The hotel sold all 64 rooms on only 46 nights; 18 rooms stayed empty on an average night', figure: '46 nights', tag: 'D' },
          { text: 'Sold-out nights sold for only 6.2% above the average rate, down from 11.0% a year earlier', figure: '₹5,790 vs ₹5,450', tag: 'D' },
          { text: 'An annex needs 38% occupancy for an 8-year payback; sold-out nights alone would give it 12.6%', figure: '12.6% vs 38.0%', tag: 'A' }
        ],
        actions: [
          { rank: 1, text: 'Price each night from its demand: raise rates as busy nights fill, and open lower rates only on quiet nights', owner: 'Revenue manager', target: 'Sold-out nights back to 11.0% above the average rate', by: '31 Mar 2027', strength: 'strong',
            why: 'Sold-out nights earned only ₹340 more per room than an average night; last year the gap was 11.0%.',
            proof: [ { figure: '₹5,790 vs ₹5,450', where: 'PMS night audit report (PDF) · FY2025-26 · collated in Excel sheet Bands' } ] },
          { rank: 2, text: 'Grow direct bookings before adding rooms', owner: 'Front office manager', target: 'Online travel sites back to 45% of room revenue', by: '31 Mar 2027', strength: 'strong',
            why: 'Each direct room night keeps ₹5,752 against ₹4,418 through online travel sites, with no building cost.',
            proof: [ { figure: '₹5,752 vs ₹4,418', where: 'Derived from channel manager export (CSV) · FY2025-26 · net by source' } ] },
          { rank: 3, text: 'Start a record of guests turned away when the hotel is full', owner: 'Reservations lead', target: 'Every turned-away request logged with date and nights', by: '31 Dec 2026', strength: 'moderate',
            why: 'We cannot tell how many guests you lose on full nights; that number decides whether an annex can pay back.',
            proof: [ { figure: '46 sold-out nights', where: 'PMS daily occupancy report (Excel) · sheet FY2025-26 · rows where rooms sold = 64' } ] },
          { rank: 4, text: 'Revisit the annex after a full year of turned-away records and better pricing', owner: 'Owner', target: 'Decision with 12 months of demand records', by: '31 Mar 2027', strength: 'weak',
            why: 'The annex costs ₹4,80,00,000; it needs 38% occupancy for an 8-year payback, which today’s records do not show.',
            proof: [ { figure: '₹4,80,00,000', where: 'Contractor quotation (PDF) · annex block · page 5 · total' } ] }
        ],
        turnaround: 'Pricing busy nights back to last year’s 11.0% premium would have added about ₹7.6 L on 2,944 sold-out room nights (A). Moving online travel sites back to 45% of room revenue keeps about ₹21.5 L a year (A). Neither needs a building.',
        verdict: 'Not now. The case for new rooms is not in the records yet; the case for better pricing is.',
        only_if: [
          'A year of turned-away records shows enough demand to fill at least 38% of annex nights',
          'The annex is funded by a loan, not daily takings',
          'Busy-night pricing has been tried first'
        ]
      },
      radar: [
        { headline: 'The renovation pushed the account overdrawn', figure: '−₹80,38,800 at end of Sep 2025', why: 'A second building project paid the same way would repeat the squeeze, at a larger size.', proof: [ { figure: '−₹80,38,800', where: 'Bank statement (PDF) · Sep 2025 · page 4 · closing balance' } ], next: 'Agree funding with the bank before any new building decision.' },
        { headline: 'The GST change turned ₹14,62,000 of input tax into a cost', figure: '₹14,62,000 in six months', why: 'Annex running costs would carry the same uncreditable GST, which the payback table does not include.', proof: [ { figure: '₹14,62,000', where: 'Purchase register (Excel) · sheet GST · 22 Sep 2025–31 Mar 2026' } ], next: 'Ask your tax adviser to include GST in any annex case.' }
      ],
      solutions: ['sol_rates', 'sol_direct']
    }
  ],

  solutions: {
    sol_direct: {
      problem: 'More than half of room revenue comes through online travel sites, which keep about a fifth of it',
      tab: 'Commission to travel sites',
      name: 'Direct booking and guest reply assistant',
      kinds: ['software', 'ai_assistant', 'automation', 'connection'],
      why_it_keeps_happening: {
        text: 'Guests who call or message the hotel often wait for a reply, then book on an online travel site where booking takes a minute. Nobody sees which past guests came back through a site instead of directly.',
        proof: [ { figure: '51.0% of room revenue', where: 'Channel manager export (CSV) · FY2025-26 · pivot by source' }, { figure: '₹5,752 vs ₹4,418 per room night', where: 'Derived from channel manager export (CSV) · net by source' } ]
      },
      cost_of_waiting: { text: 'Another 12 months at today’s channel mix and commission rates costs this much more than the same room revenue sold at last year’s mix and rates.', figure: '₹22,92,691', tag: 'D', basis: 'FY 2025-26 room revenue at 44.0% online travel site share, 17.0% commission and ₹3,10,000 boosts, compared with actual FY 2025-26 costs of ₹1,09,15,300' },
      without_software: [
        'Put a best-rate promise and a clear Book now button on your own website.',
        'Reply to every phone and WhatsApp enquiry within 15 minutes, with a payment link.',
        'Send past guests a return offer before the busy season.'
      ],
      what_it_does: [
        'A fast booking page on your website that shows the same rooms and rates as the channel manager.',
        'An AI assistant that answers website and WhatsApp enquiries day and night, in English and local languages, and sends a payment link. Staff approve anything unusual.',
        'A guest list that spots returning guests who booked through a site and sends them a direct offer next time.',
        'A weekly note: direct share, commission paid, and money kept per room night by source.'
      ],
      before: 'Before: an enquiry at 11 p.m. waits until morning, and the guest books through a site at 18.5% commission.',
      after: 'After: the assistant replies in a minute with rooms, rates and a payment link; the guest books direct and pays at booking.',
      strength: 'weak',
      change_mind: 'If past guests keep booking through online travel sites even when the hotel replies fast at the same rate, fewer bookings would move. Then commission talks with each site matter more.',
      projection: {
        baseline: {
          room_rev: { label: 'Room revenue (FY 2025-26)', value: 90906000, display: '₹9,09,06,000', tag: 'V' },
          ota_share: { label: 'Online travel sites’ share of room revenue', value: 51.0, display: '51.0%', tag: 'D' },
          comm_rate: { label: 'Average commission on online travel site revenue', value: 18.5, display: '18.5%', tag: 'D' },
          direct_fee: { label: 'Card and payment fees on direct and corporate revenue', value: 1.8, display: '1.8%', tag: 'D' },
          enquiry_hours: { label: 'Reservations staff hours a month on calls and messages', value: 180, display: '180 hours', tag: 'A' },
          auto_share: { label: 'Share of enquiries the assistant can answer on its own', value: 45, display: '45%', tag: 'A' },
          fte_hours: { label: 'Working hours in a month for one full-time person (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Room revenue moved from online travel sites to direct', min: 2, max: 8, step: 0.5, default: 4, unit: 'pts',
            source: 'Kept below published provider figures: RoomRaccoon customer data shows UK independents’ direct share 48% → 60% in a year (provider’s own data, not independent); Cloudbeds 2026 report shows online travel site share still rising to 63.4% (the seller’s own figures). See docs/80-industries/hospitality.md sources 9–11.' },
          { id: 'adoption', label: 'Share of enquiries and past guests the system reaches', min: 60, max: 100, step: 10, default: 90, unit: '%', source: 'Tivor engineering estimate (A)' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–10 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 2.5, adoption: 70, months: 4 },
          expected: { effect: 4, adoption: 90, months: 3 },
          ambitious: { effect: 7, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Online travel sites’ share of room revenue', before: 'b.ota_share', after: 'b.ota_share - l.effect*l.adoption/100', format: 'pct1' },
          { id: 'gain', label: 'Extra profit per year (commission kept)', formula: 'b.room_rev*l.effect/100*l.adoption/100*(b.comm_rate-b.direct_fee)/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money', note: 'Zero on purpose: the same rooms at the same rates, sold through a cheaper channel. The gain is the commission you keep.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.enquiry_hours*b.auto_share/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Room revenue moved to direct: 2–8 points (expected 4). Published provider figures are higher; we stay below them.', source: 'RoomRaccoon via Travolution, 3 Sep 2024: https://www.travolution.com/news/travel-sectors/accommodation/direct-bookings-leads-way-for-independent-hotels-in-uk-says-roomraccoon/ (provider’s own data)' },
          { text: 'Online travel sites are gaining share in the market, so doing nothing may cost more each year.', source: 'Cloudbeds 2026 State of Independent Hotels, via Asian Hospitality, 29 Mar 2026: https://www.asianhospitality.com/otas-vs-direct-bookings-independent-hotels-report/ (the seller’s own figures)' },
          { text: 'Direct bookings are worth more per booking than online travel site bookings.', source: 'SiteMinder Hotel Booking Trends 2024, via LODGING, 23 Jan 2025: https://lodgingmagazine.com/siteminder-hotel-websites-outpaced-other-booking-sources-in-2024/ (the seller’s own figures)' },
          { text: 'Assistant answers 45% of enquiries alone; reservations staff spend 180 hours a month on enquiries (A, ask the front office to confirm).', source: 'Tivor estimate (A)' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 450000, cost_high: 650000,
        cost_display: '₹4,50,000–₹6,50,000 (sample estimate [est])', running_monthly: 12000, running_display: '₹12,000 a month (hosting, AI use, WhatsApp messages) [est]', weeks: '8–10 weeks',
        includes: ['Booking page linked to your channel manager and front-desk system', 'AI reply assistant for website and WhatsApp, with staff approval for exceptions', 'Returning-guest list and offers', 'Weekly channel report'] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    sol_energy: {
      problem: 'Empty and unsold rooms keep air-conditioning running, and power cost per occupied room rose 9.3%',
      tab: 'Power used in empty rooms',
      name: 'Room power controls',
      kinds: ['hardware', 'software', 'automation', 'connection'],
      why_it_keeps_happening: {
        text: 'Nobody sees power use room by room. Air-conditioning stays on after guests go out or check out, and the bill arrives a month later as one number.',
        proof: [ { figure: '₹592 → ₹647 per occupied room', where: 'Derived: Tally ledger Power & fuel ÷ PMS room nights sold, FY2024-25 and FY2025-26' } ]
      },
      cost_of_waiting: { text: 'Each year at this year’s power cost per occupied room costs more than last year’s level.', figure: '₹9,18,473', tag: 'D', basis: 'Power per occupied room in FY 2025-26 minus FY 2024-25, times 16,680 room nights sold' },
      without_software: [
        'Ask housekeeping to switch off air-conditioning in unsold and checked-out rooms on every round.',
        'Set the default thermostat to 24 °C in every room.',
        'Read the main meter daily and note it next to occupancy.'
      ],
      what_it_does: [
        'A key-card switch and an occupancy sensor in each room: when nobody is in, air-conditioning steps back and lights go off.',
        'A link to the front-desk system: unsold and checked-out rooms are set back automatically.',
        'A meter on the main panel and a daily message: yesterday’s power per occupied room and the rooms that used the most.',
        'Alerts when a room’s air-conditioning runs with nobody in for hours.'
      ],
      before: 'Before: the engineer learns the power bill went up when it arrives at month end.',
      after: 'After: a 7 a.m. message says yesterday cost ₹604 per occupied room, ₹12 over the ₹592 target, and names two rooms to check.',
      strength: 'strong',
      change_mind: 'If the 4-room trial shows guests keep the air-conditioning on while they are in the room most of the time, savings would sit at the low end. The trial meters would show this within a month.',
      projection: {
        baseline: {
          power_cost: { label: 'Power and fuel per year (FY 2025-26)', value: 10795000, display: '₹1,07,95,000', tag: 'V' },
          rooms_sold: { label: 'Room nights sold (FY 2025-26)', value: 16680, display: '16,680', tag: 'V' },
          room_share: { label: 'Share of power used by guest-room air-conditioning', value: 35, display: '35%', tag: 'A' },
          engineer_hours: { label: 'Engineering hours a month on meter readings and room checks', value: 40, display: '40 hours', tag: 'A' },
          auto_share: { label: 'Share of those checks the system does itself', value: 50, display: '50%', tag: 'A' },
          fte_hours: { label: 'Working hours in a month for one full-time person (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Cut in guest-room air-conditioning power', min: 8, max: 30, step: 2, default: 18, unit: '%',
            source: 'US field test in six hotels: 10.8%–26.5% by hotel, 18.4% average (PNNL for the US Department of Energy, 2012). Simulations show 24%–58% (Pang et al., 2021). See docs/80-industries/hospitality.md sources 12–14.' },
          { id: 'adoption', label: 'Share of rooms fitted', min: 25, max: 100, step: 25, default: 100, unit: '%', source: 'Owner’s choice; try 4 rooms first' },
          { id: 'months', label: 'Months to go live', min: 3, max: 7, step: 1, default: 4, unit: 'months', source: 'Tivor engineering estimate (A): 12–16 weeks to go live, so 3–4 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 10, adoption: 75, months: 5 },
          expected: { effect: 18, adoption: 100, months: 4 },
          ambitious: { effect: 28, adoption: 100, months: 3 }
        },
        outputs: [
          { id: 'problem', label: 'Power and fuel per occupied room', before: 'b.power_cost/b.rooms_sold', after: '(b.power_cost - b.power_cost*b.room_share/100*l.effect/100*l.adoption/100)/b.rooms_sold', format: 'money' },
          { id: 'gain', label: 'Extra profit per year (lower power bill)', formula: 'b.power_cost*b.room_share/100*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money', note: 'Zero on purpose: power controls cut cost; they do not change room sales.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.engineer_hours*b.auto_share/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Air-conditioning power cut of 8%–30% (expected 18%), from a measured US field test.', source: 'PNNL for US DOE, Guest Room HVAC Occupancy-Based Control Technology Demonstration, Sep 2012: https://www1.eere.energy.gov/buildings/publications/pdfs/alliances/creea_guest_room_occupancy-based_controls_report.pdf' },
          { text: 'Higher savings are possible in simulations; we do not use them as the expected case.', source: 'Pang et al., Journal of Building Performance Simulation, 2021: https://repository.lsu.edu/construction_management_pubs/353' },
          { text: 'The 2012 US field test found 5.3–15.7 years payback at US costs and power prices then. Our sample assumes more air-conditioning hours and cheaper fitting in India; prove it on 4 rooms first.', source: 'Same PNNL report as above' },
          { text: 'Guest-room air-conditioning is 35% of the power bill (A, no sub-meter yet).', source: 'Tivor estimate (A); a meter in the pilot replaces this' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 780000, cost_high: 1130000,
        cost_display: '₹7,80,000–₹11,30,000 for 64 rooms, including fitting (sample estimate [est])', running_monthly: 4000, running_display: '₹4,000 a month (hosting, SIM data) [est]', weeks: '12–16 weeks, including a 4-week trial in 4 rooms',
        includes: ['Key-card switches, room sensors and air-conditioning relays, fitted by Tivor', 'Main-panel meter', 'Link to your front-desk system', 'Daily power message and alerts'] },
      fair_note: 'Tivor builds the software, and a licensed electrical contractor supplies and fits the room sensors. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    sol_rates: {
      problem: 'Room rates barely move with demand: sold-out nights sell for only 6.2% above an average night',
      tab: 'Busy nights priced too low',
      name: 'Daily room-rate helper',
      kinds: ['software', 'ai_assistant', 'connection'],
      why_it_keeps_happening: {
        text: 'Rates are set by hand for weeks at a time. Busy nights fill early at normal rates, and there is no time to watch every night’s bookings.',
        proof: [ { figure: '₹5,790 vs ₹5,450', where: 'PMS night audit report (PDF) · FY2025-26 · collated in Excel sheet Bands' } ]
      },
      cost_of_waiting: { text: 'Last year sold-out nights sold 11.0% above the average rate; this year only 6.2%. On this year’s sold-out room nights that gap is worth:', figure: '₹7,63,968', tag: 'D', basis: '2,944 sold-out room nights × (₹5,450 × 1.110 − ₹5,790), FY 2025-26' },
      without_software: [
        'Every Monday, look at the next 60 nights and raise rates on any night already 70% sold.',
        'Set a minimum two-night stay on the busiest weekends.',
        'Keep the lowest rates for quiet weekdays in the monsoon.'
      ],
      what_it_does: [
        'Suggests a rate for each of the next 365 nights from your own booking pace, weekday, season and local events.',
        'Checks nearby hotels’ public rates once a day.',
        'You approve with one tap; approved rates go to your channel manager.',
        'Flags nights that are filling faster than usual, before they sell out.'
      ],
      before: 'Before: a December Saturday sells out three weeks ahead at the normal rate.',
      after: 'After: when that Saturday reaches 70% sold, the helper suggests ₹6,400 and explains why; the manager approves it.',
      strength: 'moderate',
      change_mind: 'If guests turn away when busy-night rates rise, more rooms would stay empty and the gain would shrink. The record of guests turned away would show this within a season.',
      projection: {
        baseline: {
          room_rev: { label: 'Room revenue (FY 2025-26)', value: 90906000, display: '₹9,09,06,000', tag: 'V' },
          revpar: { label: 'RevPAR (FY 2025-26)', value: 3892, display: '₹3,892', tag: 'D' },
          gap: { label: 'Sold-out-night gap against last year’s 11.0% premium (FY 2025-26)', value: 763968, display: '₹7,63,968', tag: 'D' },
          acq_pct: { label: 'Cost to sell a room (commissions, boosts, payment fees)', value: 12.0, display: '12.0%', tag: 'D' },
          rate_hours: { label: 'Hours a month spent updating rates by hand', value: 50, display: '50 hours', tag: 'A' },
          auto_share: { label: 'Share of that work the helper does', value: 70, display: '70%', tag: 'A' },
          fte_hours: { label: 'Working hours in a month for one full-time person (India)', value: 200, display: '200 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Share of the sold-out-night gap won back', min: 25, max: 100, step: 25, default: 75, unit: '%',
            source: 'Capped by your own numbers: at most the ₹7,63,968 gap against last year’s 11.0% sold-out premium, 0.8% of room revenue. Hotels that followed price suggestions gained 2%–4% of revenue (Pekgün et al., Interfaces, 2013, peer-reviewed), so winning this gap back is within reach. Provider claim: +6% RevPAR in year one (Duetto website; the seller’s own claim). See docs/80-industries/hospitality.md sources 15–16.' },
          { id: 'adoption', label: 'Share of nights priced with the helper', min: 50, max: 100, step: 10, default: 90, unit: '%', source: 'Tivor estimate (A)' },
          { id: 'months', label: 'Months to go live', min: 2, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 6–8 weeks to go live, so 2 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 50, adoption: 70, months: 3 },
          expected: { effect: 75, adoption: 90, months: 2 },
          ambitious: { effect: 100, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'RevPAR', before: 'b.revpar', after: 'b.revpar*(1+b.gap*l.effect/100*l.adoption/100/b.room_rev)', format: 'money' },
          { id: 'revenue', label: 'Revenue effect per year', formula: 'b.gap*l.effect/100*l.adoption/100', format: 'money', note: 'Never more than the ₹7,63,968 measured gap on sold-out nights. Better prices on other busy nights are not counted.' },
          { id: 'gain', label: 'Extra profit per year (after the cost to sell)', formula: 'o.revenue*(1-b.acq_pct/100)', format: 'money' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.rate_hours*b.auto_share/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Up to the whole ₹7,63,968 sold-out-night gap is won back (Expected: 75% of it). Hotels that followed price suggestions gained 2%–4% of revenue.', source: 'Pekgün et al., Carlson Rezidor Hotel Group Maximizes Revenue Through Improved Demand Management and Price Optimization, Interfaces 43(1), 2013: https://pubsonline.informs.org/doi/10.1287/inte.1120.0660' },
          { text: 'A provider claims +6% RevPAR in year one; not used in the range.', source: 'Duetto website, accessed 2 Oct 2026: https://www.duettocloud.com (the seller’s own claim)' },
          { text: 'Extra revenue carries today’s 12.0% cost to sell; no other extra cost because rooms are already staffed.', source: 'Your FY 2025-26 records (D) and Tivor assumption (A)' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 550000, cost_high: 800000,
        cost_display: '₹5,50,000–₹8,00,000 (sample estimate [est])', running_monthly: 15000, running_display: '₹15,000 a month (hosting, rate checks, AI use) [est]', weeks: '6–8 weeks',
        includes: ['Rate suggestions for 365 nights', 'One-tap approval on phone', 'Push of approved rates to your channel manager', 'Weekly pace and pricing note'] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    }
  },

  caveats: [
    'Sample data for design only. All names and figures are made up.',
    'Room revenue is guest-paid revenue before GST, from the channel manager; it ties to the profit and loss statement room income.',
    'Gross operating profit (GOP) is before property tax, insurance, interest and depreciation.',
    'Occupancy heatmap values are rounded to whole percent; their weighted total is within 0.1% of the 16,680 room nights sold.',
    'The annex table uses assumptions (A): fixed annex costs of ₹18,00,000 a year and occupancy levels shown; it excludes loan interest and GST.',
    'Only one version of the records was sent (PDF). Send the same records as Excel too to make this fully checked.',
    'Not an audit.'
  ],

  research: { sources: [
    { title: 'Hotel KPIs: RevPAR, ADR, occupancy, GOPPAR (Event Temple)', url: 'https://eventtemple.com/blog/goppar' },
    { title: 'HVS ANAROCK Hotels & Hospitality Overview, March 2024', url: 'https://hvs.com/Print/HVS-ANAROCK-Hotels-Hospitality-Overview-March-2024?id=9895' },
    { title: 'OTA commission, GST and payout matching for Indian hotels (AxisRooms, Mar 2026)', url: 'https://blog.axisrooms.com/hotel-ota-reconciliation-india/' },
    { title: 'GST Reforms 2025: hotel rooms up to ₹7,500 at 5% without input credit (Djubo, Sep 2025)', url: 'https://djubo.com/blog/gst-reforms-2025-hotels-restaurants' },
    { title: 'SiteMinder Hotel Booking Trends 2024 (LODGING, Jan 2025)', url: 'https://lodgingmagazine.com/siteminder-hotel-websites-outpaced-other-booking-sources-in-2024/' },
    { title: 'Cloudbeds 2026 State of Independent Hotels (Asian Hospitality, Mar 2026)', url: 'https://www.asianhospitality.com/otas-vs-direct-bookings-independent-hotels-report/' },
    { title: 'PNNL / US DOE Guest Room HVAC Occupancy-Based Control Demonstration (2012)', url: 'https://www1.eere.energy.gov/buildings/publications/pdfs/alliances/creea_guest_room_occupancy-based_controls_report.pdf' },
    { title: 'Pekgün et al., Interfaces (2013): revenue management at Carlson Rezidor', url: 'https://pubsonline.informs.org/doi/10.1287/inte.1120.0660' },
    { title: 'ENERGY STAR for small business: hospitality', url: 'https://www.energystar.gov/buildings/resources-audience/small-biz/lodging' }
  ] }
});
