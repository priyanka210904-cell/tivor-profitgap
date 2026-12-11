/* Tivor dashboard spec: SaaS & software (sample data only; every name and number is made up).
   Format: design/dashboards/SPEC.md section 3. Research and sources: docs/80-industries/saas.md.
   FY2025 = calendar year 2025 (1 Jan to 31 Dec 2025). MRR = monthly recurring revenue. */
PGD.add({
  id: 'saas', label: 'SaaS & software',
  client: { name: 'Sample Cloud Inc.', country: 'US', currency: 'USD', locale: 'en-US' },
  period: { current: 'FY2025', options: ['FY2023', 'FY2024', 'FY2025', 'Q1 FY2026 (partial)', '3 years'] },
  trust: 'full',
  layout: 'split', motif: { pattern: 'grid', glyph: 'cloud' },
  vocabulary: { unit: 'account', units: 'accounts', recurring: 'monthly recurring revenue (MRR)', plan: 'plan', plans: 'plans', cohort: 'customers who joined in the same quarter' },

  kpis: [
    { id: 'arr', label: 'Yearly recurring revenue', value: '$6,327,072', tag: 'D', definition: 'Monthly recurring revenue on 31 Dec 2025 × 12 ($527,256 × 12)', delta: '+9.8% vs $5,760,000 a year earlier', metric: 'arr' },
    { id: 'nrr', label: 'Net revenue retention', value: '95.0%', tag: 'D', definition: '(Revenue on 1 Jan + upgrades − all revenue lost to leavers and downgrades in the year) ÷ revenue on 1 Jan. Losses from customers who joined during the year are included (see data notes)', delta: '−8.0 pts vs FY2024 (103.0%)', metric: 'net_revenue_retention' },
    { id: 'grr', label: 'Gross revenue retention', value: '86.0%', tag: 'D', definition: '(Revenue on 1 Jan − all revenue lost to leavers and downgrades in the year) ÷ revenue on 1 Jan, upgrades left out. Losses from customers who joined during the year are included (see data notes)', delta: '−4.0 pts vs FY2024 (90.0%)', metric: 'gross_revenue_retention' },
    { id: 'cac_payback', label: 'Months to earn back the cost to win', value: '29.5 months', tag: 'D', definition: 'Sales and marketing spend ÷ (new + upgrade monthly revenue × gross margin): $2,400,000 ÷ ($114,456 × 71.0%)', delta: '+8.5 months vs FY2024 (21.0)', metric: 'cac_payback_months' },
    { id: 'gm', label: 'Gross margin', value: '71.0%', tag: 'D', definition: 'Revenue minus hosting, support, onboarding and payment fees, ÷ revenue ($4,440,340 ÷ $6,254,000)', delta: '−2.5 pts vs FY2024 (73.5%)', metric: 'gross_margin_pct' },
    { id: 'runway', label: 'Cash runway', value: '16.5 months', tag: 'D', definition: 'Cash on 31 Dec 2025 ÷ average monthly net cash out, Oct–Dec ($1,944,000 ÷ $118,000)', delta: '19.6 months a year earlier', metric: 'cash_runway_months' }
  ],

  basics: { opening: '$3,180,000', money_in: '$6,322,000', money_out: '$7,558,000', closing: '$1,944,000', tag: 'V' },

  sections: {
    s_cohort: {
      type: 'cohort', branch: 'b1', width: 'half',
      title: 'Customers who joined since April keep less of their revenue',
      subtitle: 'Each row is the customers who joined in one quarter. Each cell: their monthly revenue now ÷ their monthly revenue when they joined (upgrades included). Blank cells are still in the future on 31 Dec 2025. The Starter plan launched in Q2 FY2025.',
      data: {
        cohorts: ['Q1 FY2024', 'Q2 FY2024', 'Q3 FY2024', 'Q4 FY2024', 'Q1 FY2025', 'Q2 FY2025', 'Q3 FY2025', 'Q4 FY2025'],
        periods: ['Start', '3 mo', '6 mo', '9 mo', '12 mo', '15 mo', '18 mo', '21 mo'],
        values: [
          [100, 97, 95, 94, 93, 92, 92, 91],
          [100, 98, 96, 94, 93, 93, 92, null],
          [100, 97, 95, 94, 92, 91, null, null],
          [100, 96, 94, 93, 92, null, null, null],
          [100, 96, 93, 91, null, null, null, null],
          [100, 88, 78, null, null, null, null, null],
          [100, 87, null, null, null, null, null, null],
          [100, null, null, null, null, null, null, null]
        ],
        unit: '%'
      },
      finding: 'Customers who joined in Q2 FY2025 kept 78% of their revenue after 6 months, against 93–96% for every earlier quarter.',
      proof: [
        { figure: '78% at 6 months', where: 'Billing system export (CSV) · subscriptions FY2024–FY2025 · customers with start date Apr–Jun 2025, 412 rows' },
        { figure: '96% at 6 months', where: 'Billing system export (CSV) · customers with start date Apr–Jun 2024, 198 rows' }
      ]
    },

    s_mrr_bridge: {
      type: 'waterfall', branch: 'b2', width: 'half',
      title: 'What we lost almost cancelled what we won',
      subtitle: 'Monthly recurring revenue (MRR), 1 Jan to 31 Dec 2025. Upgrades are existing customers paying more; moving down is existing customers paying less.',
      data: {
        unit: '$',
        steps: [
          { label: 'MRR on 1 Jan 2025', value: 480000, display: '$480,000', kind: 'start' },
          { label: 'New customers (260)', value: 71256, display: '+$71,256', kind: 'up' },
          { label: 'Upgrades', value: 43200, display: '+$43,200', kind: 'up' },
          { label: 'Moved to smaller plans', value: -18000, display: '−$18,000', kind: 'down' },
          { label: 'Customers who chose to leave', value: -34800, display: '−$34,800', kind: 'down' },
          { label: 'Failed card payments', value: -14400, display: '−$14,400', kind: 'down' },
          { label: 'MRR on 31 Dec 2025', value: 527256, display: '$527,256', kind: 'end' }
        ]
      },
      finding: 'We won $114,456 a month and lost $67,200; customers who chose to leave or moved down took $52,800 a month ($633,600 a year).',
      proof: [
        { figure: '$527,256', where: 'Billing system export (CSV) · MRR report · 31 Dec 2025 · total row' },
        { figure: '$480,000', where: 'Billing system export (CSV) · MRR report · 1 Jan 2025 · total row' }
      ]
    },

    s_churn_reasons: {
      type: 'hbars', branch: 'b2', width: 'third',
      title: 'Failed cards are the biggest single reason customers leave',
      subtitle: 'Monthly revenue lost in FY2025 from customers who left, by the reason recorded at cancellation. Rows add to the $49,200 lost.',
      data: {
        unit: '$',
        rows: [
          { label: 'Failed card payment', value: 14400, display: '$14,400', note: '29.3%' },
          { label: 'Moved to a cheaper tool', value: 11200, display: '$11,200', note: '22.8%' },
          { label: 'Not using it enough', value: 9800, display: '$9,800', note: '19.9%' },
          { label: 'Business closed', value: 7600, display: '$7,600', note: '15.4%' },
          { label: 'Missing feature', value: 6200, display: '$6,200', note: '12.6%' }
        ],
        total: { label: 'Monthly revenue lost to leavers', display: '$49,200' }
      },
      finding: 'Failed card payments cost $14,400 a month, which is $172,800 a year, from 84 customers who never chose to leave.',
      proof: [ { figure: '84 customers', where: 'Billing system export (CSV) · cancellations FY2025 · reason "payment failed", 84 rows' } ]
    },

    s_failed: {
      type: 'line', branch: 'b3', width: 'third',
      title: 'More card charges fail, and fewer are rescued',
      subtitle: 'Each month of FY2025. Solid: card charges that failed on the first try ÷ all card charges. Dashed: failed charges later collected ÷ failed charges.',
      data: {
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [
          { name: 'Failed on first try', values: [5.8, 6.0, 6.1, 6.9, 7.2, 7.4, 7.3, 7.6, 7.5, 7.8, 8.0, 8.1], style: 'solid' },
          { name: 'Rescued later', values: [46, 45, 44, 41, 40, 39, 40, 38, 39, 37, 36, 36], style: 'dashed' }
        ],
        unit: '%'
      },
      finding: 'First-try failures rose from 5.8% to 8.1% of charges, while the share rescued fell from 46% to 36%.',
      proof: [ { figure: '8.1% in December', where: 'Billing system export (CSV) · charges December 2025 · status "failed" ÷ all, 4,912 rows' } ]
    },

    s_area_plans: {
      type: 'area', branch: 'b1', width: 'third',
      title: 'Starter added little revenue',
      subtitle: 'Monthly recurring revenue at each quarter end, by plan ($). Areas stack to the total: $480,000 at the end of FY2024 and $527,256 at the end of FY2025.',
      data: {
        labels: ['Q1 FY2024', 'Q2 FY2024', 'Q3 FY2024', 'Q4 FY2024', 'Q1 FY2025', 'Q2 FY2025', 'Q3 FY2025', 'Q4 FY2025'],
        series: [
          { name: 'Team', values: [268000, 281000, 295000, 309600, 318000, 323950, 331280, 339907], style: 'solid' },
          { name: 'Business', values: [150000, 156000, 163000, 170400, 173500, 176800, 179600, 182400], style: 'dashed' },
          { name: 'Starter', values: [0, 0, 0, 0, 0, 2450, 3920, 4949], style: 'dotted' }
        ],
        unit: '$'
      },
      finding: 'Nine months after launch, Starter brings $4,949 of the $527,256 monthly revenue.',
      proof: [ { figure: '$4,949', where: 'Billing system export (CSV) · MRR by plan · 31 Dec 2025 · plan "Starter"' } ]
    },

    s_funnel: {
      type: 'funnel', branch: 'b4', width: 'third',
      title: 'Sales won more customers than last year',
      subtitle: 'FY2025, people and customers. Set up = used the three key features in the first 14 days.',
      data: {
        stages: [
          { label: 'Free trials started', value: 3120, display: '3,120' },
          { label: 'Set up the three key features', value: 1092, display: '1,092 (35.0%)' },
          { label: 'Became paying customers', value: 260, display: '260 (23.8% of set up)' },
          { label: 'Still paying on 31 Dec 2025', value: 214, display: '214 (82.3% of new payers)' }
        ]
      },
      finding: '260 new customers against 205 in FY2024; the problem is what happens after they join.',
      proof: [ { figure: '260 new customers', where: 'CRM export (Excel) · sheet Closed-won FY2025 · 260 rows' } ]
    },

    s_payback_cohort: {
      type: 'cohort', branch: 'c2', width: 'half',
      title: 'Newer customers earn back their cost more slowly',
      subtitle: 'Each row is the customers who joined in one quarter. Each cell: gross profit they have paid so far ÷ the sales and marketing spent to win them. Customers who joined in Q4 FY2025 are not shown yet.',
      data: {
        cohorts: ['Q1 FY2024', 'Q2 FY2024', 'Q3 FY2024', 'Q4 FY2024', 'Q1 FY2025', 'Q2 FY2025', 'Q3 FY2025'],
        periods: ['3 mo', '6 mo', '9 mo', '12 mo', '15 mo', '18 mo', '21 mo'],
        values: [
          [11, 22, 32, 42, 52, 61, 70],
          [11, 22, 32, 41, 50, 59, null],
          [10, 20, 30, 39, 48, null, null],
          [10, 20, 29, 38, null, null, null],
          [9, 18, 26, null, null, null, null],
          [7, 12, null, null, null, null, null],
          [6, null, null, null, null, null, null]
        ],
        unit: '%'
      },
      finding: 'After 6 months, Q2 FY2025 joiners had paid back 12% of what they cost to win, against 18–22% before.',
      proof: [
        { figure: '12% at 6 months', where: 'Billing export (CSV) gross profit by customer ÷ marketing spend by quarter (Excel) · sheet Q2 FY2025 · row 18' },
        { figure: '$2,400,000 sales and marketing', where: 'Profit and loss FY2025 (PDF) · page 1 · line 14' }
      ]
    },

    s_burn: {
      type: 'bars', branch: 'c1', width: 'half',
      title: 'Monthly cash burn rose in the last quarter',
      subtitle: 'Net cash out each month of FY2025 = money out − money in ($, bank statements). Months add to $1,236,000, the fall in cash over the year.',
      data: {
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [ { name: 'Net cash out', values: [92000, 95000, 88000, 101000, 97000, 104000, 99000, 103000, 103000, 114000, 118000, 122000], style: 'solid' } ],
        unit: '$', stacked: false
      },
      finding: 'Burn averaged $103,000 a month over the year but $118,000 in October to December.',
      proof: [ { figure: '$1,236,000', where: 'Bank statements Jan–Dec 2025 (PDF) · opening $3,180,000 minus closing $1,944,000' } ]
    },

    s_unit: {
      type: 'bullet', branch: 'c4', width: 'third',
      title: 'Every efficiency number is below its mark',
      subtitle: 'FY2025 actual against a mark: private SaaS medians from the KeyBanc and Sapphire surveys (net retention about 101%, gross retention about 90%, cost to win earned back in about 23 months), our own FY2024 gross margin (73.5%), and 18 months of runway (owner\'s rule). For months to earn back, lower is better.',
      data: {
        rows: [
          { label: 'Months to earn back cost to win', actual: 29.5, target: 23, max: 48, display: '29.5 months', target_display: '23 months' },
          { label: 'Net revenue retention', actual: 95.0, target: 101, max: 120, display: '95.0%', target_display: '101%' },
          { label: 'Gross revenue retention', actual: 86.0, target: 90, max: 100, display: '86.0%', target_display: '90%' },
          { label: 'Gross margin', actual: 71.0, target: 73.5, max: 100, display: '71.0%', target_display: '73.5%' },
          { label: 'Cash runway', actual: 16.5, target: 18, max: 36, display: '16.5 months', target_display: '18 months' }
        ]
      },
      finding: 'All five miss their marks; gross margin slipped 2.5 points as hosting grew.',
      proof: [
        { figure: '$680,000 hosting', where: 'Hosting invoices (PDF) · 12 files · totals page' },
        { figure: '$1,813,660 cost of revenue', where: 'Profit and loss FY2025 (PDF) · page 1 · line 8' }
      ]
    },

    s_ageing: {
      type: 'stacked_bar', branch: 'c3', width: 'third',
      title: '$90,500 of invoices is more than 60 days old',
      subtitle: 'Money owed on 31 Dec 2025 ($), by days since the invoice or failed charge. Buckets add to each row; rows add to $486,000.',
      data: {
        categories: ['Business plan annual invoices', 'Team plan annual invoices', 'Failed card charges (all plans)'],
        buckets: ['0–30 days', '31–60 days', '61–90 days', '90+ days'],
        values: [ [182000, 64000, 38000, 21000], [98000, 31000, 17000, 9000], [14000, 6500, 3600, 1900] ],
        unit: '$', total_label: 'Total owed $486,000'
      },
      finding: 'Business plan customers owe $38,000 at 61–90 days and $21,000 over 90 days.',
      proof: [ { figure: '$486,000', where: 'Accounts receivable ageing (Excel) · sheet 31-Dec-2025 · total row 61' } ]
    },

    s_runway_note: {
      type: 'finding', branch: 'c1', width: 'third',
      title: 'How long the cash lasts',
      subtitle: 'Worked out from the bank statements on this page.',
      data: {
        headline: 'About 16.5 months at the last three months\' pace',
        body: 'Cash on 31 Dec 2025 was $1,944,000. Net cash out averaged $118,000 a month from October to December, up from $103,000 for the whole year. At that pace the cash runs out around May 2027.'
      },
      finding: 'At $118,000 a month, $1,944,000 lasts about 16.5 months.',
      proof: [ { figure: '$1,944,000', where: 'Bank statement December 2025 (PDF) · page 3 · closing balance line' } ]
    },

    s_plan_cohort: {
      type: 'cohort', branch: 'd1', width: 'half',
      title: 'A third of Starter customers are gone within 6 months',
      subtitle: 'Customers who joined in Apr–Jun 2025, by plan. Each cell: customers still paying ÷ customers who joined, month by month.',
      data: {
        cohorts: ['Starter ($49 a month)', 'Team', 'Business'],
        periods: ['Month 1', 'Month 2', 'Month 3', 'Month 4', 'Month 5', 'Month 6'],
        values: [ [92, 84, 77, 72, 68, 65], [98, 97, 95, 94, 93, 92], [99, 99, 98, 98, 97, 97] ],
        unit: '%'
      },
      finding: '65% of Starter joiners were still paying after 6 months, against 92% on Team and 97% on Business.',
      proof: [ { figure: '65% at month 6', where: 'Billing system export (CSV) · Starter subscriptions started Apr–Jun 2025 · status on day 183' } ]
    },

    s_plans_table: {
      type: 'table', branch: 'd2', width: 'half',
      title: 'Starter is the most expensive revenue we win',
      subtitle: 'By plan, FY2025. Cost to win one = sales and marketing spend aimed at that plan ÷ new customers on it.',
      data: {
        columns: ['Plan', 'Price per month', 'Customers on 31 Dec 2025', 'Monthly revenue', 'New in FY2025', 'Cost to win one', 'Still paying after 6 months'],
        rows: [
          ['Starter', '$49', '101', '$4,949', '144', '$2,500', '65%'],
          ['Team', '$350 average', '971', '$339,907', '100', '$14,000', '92%'],
          ['Business', '$1,140 average', '160', '$182,400', '16', '$40,000', '97%']
        ],
        total: ['All plans', '$428 average', '1,232', '$527,256', '260', '$9,231 average', '—']
      },
      finding: 'We spent $360,000 winning 144 Starter customers who now pay $4,949 a month in total.',
      proof: [
        { figure: '$360,000', where: 'Marketing spend by campaign (Excel) · sheet FY2025 · campaigns tagged "Starter", total row' },
        { figure: '144 new Starter customers', where: 'CRM export (Excel) · sheet Closed-won FY2025 · plan "Starter"' }
      ]
    },

    s_starter_note: {
      type: 'finding', branch: 'd2', width: 'third',
      title: 'What one Starter customer is worth',
      subtitle: 'Worked out from the plan table on this page.',
      data: {
        headline: 'Starter took 15.0% of sales and marketing spend for under 1% of revenue',
        body: 'A Starter customer costs $2,500 to win and pays $49 a month. At our 71.0% gross margin it takes about 72 months to earn that back, but only 65% are still paying after 6 months. Only 3 of 144 have moved up to Team.'
      },
      finding: '$360,000 of the $2,400,000 spent winning customers went on Starter, which brings $4,949 of $527,256 a month.',
      proof: [ { figure: '3 of 144', where: 'Billing system export (CSV) · plan changes FY2025 · Starter to Team, 3 rows' } ]
    }
  },

  questions: [
    {
      id: 'q1', question: 'Why did revenue growth slow when we won more new customers?',
      answer: 'We kept less of the revenue we already had: customers who joined since April leave faster, and failed card payments lost paying customers.',
      issue_tree: [
        { id: 'b1', label: 'Customers who joined since April keep less revenue', status: 'proved', figure: '78% kept after 6 months vs 93–96%' },
        { id: 'b2', label: 'More customers left or moved down than last year', status: 'proved', figure: 'Gross revenue retention 90.0% → 86.0%' },
        { id: 'b3', label: 'Failed card payments lost paying customers', status: 'proved', figure: '$14,400 of monthly revenue' },
        { id: 'b4', label: 'Sales won fewer new customers', status: 'disproved', figure: '260 vs 205 in FY2024' },
        { id: 'b5', label: 'Our prices are below competitors', status: 'cant_tell', figure: 'No competitor price records sent' }
      ],
      hero: 's_cohort',
      order: ['s_cohort', 's_mrr_bridge', 's_churn_reasons', 's_failed', 's_area_plans', 's_funnel'],
      kpis: ['arr', 'nrr', 'grr', 'cac_payback'],
      solutions_panel: {
        bottom_line: 'Growth slowed because we keep less of what we win, not because sales stopped: fix the first months and the card charges before spending more on new customers.',
        what_went_wrong: [
          { text: 'Gross revenue retention fell', figure: '90.0% → 86.0%', tag: 'D' },
          { text: 'Monthly revenue lost to failed card payments', figure: '$14,400', tag: 'D' },
          { text: 'New customers brought less revenue each', figure: '$71,256 a month from 260 customers', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Switch on smarter card retries and reminders before every renewal', owner: 'Finance lead', target: 'Halve the $14,400 a month lost to failed payments', by: '31 Dec 2026', strength: 'strong',
            why: 'Failed card payments took $14,400 of monthly revenue from 84 customers who never chose to leave.',
            proof: [ { figure: '$14,400', where: 'Billing system export (CSV) · cancellations FY2025 · reason "payment failed", 84 rows' } ] },
          { rank: 2, text: 'Give every new customer a guided setup in their first 30 days', owner: 'Head of customer success', target: 'Revenue kept after 6 months back to 93%', by: '31 Mar 2027', strength: 'strong',
            why: 'Customers who joined since April keep 78% of their revenue after 6 months, against 93–96% before.',
            proof: [ { figure: '78% at 6 months', where: 'Cohort chart on this page · row Q2 FY2025' } ] },
          { rank: 3, text: 'Call every account worth more than $1,000 a month 90 days before renewal', owner: 'Head of customer success', target: 'Gross revenue retention back to 90.0%', by: '30 Jun 2027', strength: 'moderate',
            why: 'Gross revenue retention fell from 90.0% to 86.0%, and "not using it enough" lost $9,800 of monthly revenue.',
            proof: [ { figure: '$9,800', where: 'Billing system export (CSV) · cancellations FY2025 · reason "not using it"' } ] },
          { rank: 4, text: 'Ask every customer who leaves why, in a short call', owner: 'Customer success team', target: 'A reason recorded for every customer who leaves', by: '31 Dec 2026', strength: 'weak',
            why: '"Missing feature" lost $6,200 of monthly revenue, and we do not know which features.',
            proof: [ { figure: '$6,200', where: 'Billing system export (CSV) · cancellations FY2025 · reason "missing feature"' } ] }
        ],
        turnaround: 'If gross revenue retention returns to 90.0% [A], we keep about $230,400 more a year of subscription revenue [A]; halving failed-payment losses is about $86,400 of that [A]. The two overlap, so do not add them.',
        verdict: 'Sales are working. The leak is after the sale, and it can be fixed within a year.',
        only_if: [ 'Card retries and reminders cover every plan', 'Every new customer gets the guided setup', 'Retention is checked every month, by plan' ]
      },
      radar: [
        { headline: 'Cash lasts about 16.5 months at the current pace', figure: '16.5 months', why: 'Raising money or cutting costs takes time; decide while there is room.', proof: [ { figure: '$1,944,000 cash', where: 'Bank statement December 2025 (PDF) · page 3 · closing balance line' } ], next: 'Read the cash question and agree a minimum of 18 months.' },
        { headline: 'Annual invoices more than 60 days old', figure: '$90,500', why: 'This is money already earned that is not in the bank.', proof: [ { figure: '$486,000 owed in total', where: 'Accounts receivable ageing (Excel) · sheet 31-Dec-2025 · total row 61' } ], next: 'Call the Business plan customers first.' }
      ],
      solutions: ['sol_payments', 'sol_renewal']
    },

    {
      id: 'q2', question: 'How long will our cash last, and what would make it last longer?',
      answer: 'About 16.5 months at the last three months\' pace; collecting overdue invoices and pausing Starter ads would add several months.',
      issue_tree: [
        { id: 'c1', label: 'Monthly burn is rising', status: 'proved', figure: '$118,000 in Q4 vs $103,000 average' },
        { id: 'c2', label: 'New customers take longer to earn back their cost', status: 'proved', figure: '12% earned back at 6 months vs 18–22%' },
        { id: 'c3', label: 'Customers are slow to pay annual invoices', status: 'proved', figure: '$90,500 over 60 days' },
        { id: 'c4', label: 'Gross margin is slipping', status: 'proved', figure: '73.5% → 71.0%' },
        { id: 'c5', label: 'Contracts ending soon will cut cash', status: 'cant_tell', figure: 'Contract end dates not sent' }
      ],
      module_branches: { s_failed: null },
      hero: 's_payback_cohort',
      order: ['s_payback_cohort', 's_burn', 's_runway_note', 's_unit', 's_ageing', 's_failed'],
      kpis: ['runway', 'cac_payback', 'gm', 'arr'],
      solutions_panel: {
        bottom_line: 'Cash lasts about 16.5 months; that is enough to fix retention, but not enough to keep buying low-value customers at today\'s cost.',
        what_went_wrong: [
          { text: 'Cash lasts this long at the last three months\' burn', figure: '16.5 months', tag: 'D' },
          { text: 'Annual invoices more than 60 days old', figure: '$90,500', tag: 'D' },
          { text: 'Months to earn back the cost to win a customer', figure: '29.5 months', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Collect the annual invoices more than 60 days old, Business plan first', owner: 'Finance lead', target: 'Collect $45,250 (half of $90,500)', by: '30 Nov 2026', strength: 'strong',
            why: '$90,500 is more than 60 days old; Business plan customers owe $38,000 at 61–90 days and $21,000 over 90 days.',
            proof: [ { figure: '$90,500', where: 'Accounts receivable ageing (Excel) · sheet 31-Dec-2025 · columns 61–90 and 90+' } ] },
          { rank: 2, text: 'Pause paid ads for the Starter plan', owner: 'Head of marketing', target: 'Stop the $360,000 a year spent winning Starter customers', by: '31 Oct 2026', strength: 'strong',
            why: 'Starter customers cost $2,500 each to win and pay $49 a month; only 65% are still paying after 6 months.',
            proof: [ { figure: '$2,500 per customer', where: 'Marketing spend by campaign (Excel) · sheet FY2025 · Starter total ÷ 144' } ] },
          { rank: 3, text: 'Offer Team customers a small discount to pay a year upfront', owner: 'Finance lead', target: 'More cash in each month without raising prices', by: '31 Mar 2027', strength: 'moderate',
            why: 'Money in was $6,322,000 against revenue of $6,254,000 because some customers already pay a year ahead; more of that stretches cash.',
            proof: [ { figure: '$6,322,000 money in', where: 'Bank statements Jan–Dec 2025 (PDF) · credits total' } ] },
          { rank: 4, text: 'Review hosting costs line by line', owner: 'Head of engineering', target: 'Gross margin back to 73.5%', by: '30 Jun 2027', strength: 'weak',
            why: 'Gross margin fell from 73.5% to 71.0%; hosting cost $680,000 in FY2025.',
            proof: [ { figure: '$680,000', where: 'Hosting invoices (PDF) · 12 files · totals page' } ] }
        ],
        turnaround: 'Collecting half the overdue invoices [A] and pausing Starter ads [A], counted as $30,000 a month, would stretch cash from 16.5 to about 22.6 months [A].',
        verdict: 'There is time, but not much slack. Act on collections and Starter spend this quarter.',
        only_if: [ 'Burn stays near $118,000 a month', 'No large customer leaves', 'Overdue invoices are chased every week' ]
      },
      radar: [
        { headline: 'Card failures rose from 5.8% to 8.1% of charges', figure: '8.1%', why: 'Each failed charge that is not rescued can become a customer who leaves without choosing to.', proof: [ { figure: '8.1% in December', where: 'Billing system export (CSV) · charges December 2025' } ], next: 'Switch on smarter retries and reminders.' },
        { headline: 'Gross revenue retention fell from 90.0% to 86.0%', figure: '86.0%', why: 'Keeping a customer costs far less than winning one at $9,231.', proof: [ { figure: '$412,800 kept of $480,000', where: 'Billing system export (CSV) · MRR report · customers paying on 1 Jan 2025' } ], next: 'Read the growth question.' }
      ],
      solutions: ['sol_payments']
    },

    {
      id: 'q3', question: 'Should we raise the Starter price or stop selling it?',
      answer: 'Stop selling Starter to new customers for now: it took 15.0% of sales and marketing spend for under 1% of revenue, and a third of its customers leave within 6 months.',
      issue_tree: [
        { id: 'd1', label: 'Starter customers leave much faster', status: 'proved', figure: '65% still paying at 6 months vs 92% on Team' },
        { id: 'd2', label: 'Starter costs more to win than it earns back', status: 'proved', figure: '$2,500 to win, $49 a month' },
        { id: 'd3', label: 'Starter pulls Team customers down', status: 'cant_tell', figure: 'Reasons for moving down not recorded' },
        { id: 'd4', label: 'Starter customers later move up to Team', status: 'disproved', figure: '3 of 144 moved up' }
      ],
      module_branches: { s_cohort: null, s_churn_reasons: null, s_area_plans: null },
      hero: 's_plan_cohort',
      order: ['s_plan_cohort', 's_plans_table', 's_starter_note', 's_cohort', 's_churn_reasons', 's_area_plans'],
      kpis: ['cac_payback', 'grr', 'gm', 'runway'],
      solutions_panel: {
        bottom_line: 'Stop selling Starter for now: $360,000 a year buys customers who pay $49 a month and mostly leave.',
        what_went_wrong: [
          { text: 'Share of sales and marketing spend used on Starter', figure: '15.0% ($360,000)', tag: 'D' },
          { text: 'Starter\'s share of monthly revenue', figure: '$4,949 of $527,256', tag: 'D' },
          { text: 'Starter joiners still paying after 6 months', figure: '65%', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Stop paid ads for Starter and close it to new sign-ups', owner: 'CEO', target: 'Save $360,000 a year of sales and marketing', by: '31 Dec 2026', strength: 'strong',
            why: 'Starter took $360,000 of the $2,400,000 spent winning customers and brings $4,949 a month.',
            proof: [ { figure: '$360,000', where: 'Marketing spend by campaign (Excel) · sheet FY2025 · campaigns tagged "Starter"' }, { figure: '$4,949', where: 'Billing system export (CSV) · MRR by plan · 31 Dec 2025' } ] },
          { rank: 2, text: 'Offer current Starter customers Team at the Starter price for 3 months', owner: 'Head of customer success', target: 'Move 30 of the 101 Starter customers to Team', by: '31 Mar 2027', strength: 'moderate',
            why: 'Team customers stay longer: 92% are still paying after 6 months, against 65% on Starter.',
            proof: [ { figure: '92% vs 65%', where: 'Plan chart on this page · month 6' } ] },
          { rank: 3, text: 'If Starter comes back, price it at $99 and ask for a card at sign-up', owner: 'Head of product', target: 'Cost to win earned back within 36 months', by: '30 Jun 2027', strength: 'weak',
            why: 'At $49 a month and 71.0% gross margin, a Starter customer takes about 72 months to earn back $2,500.',
            proof: [ { figure: '$2,500 cost to win', where: 'Plan table on this page · Starter row' } ] },
          { rank: 4, text: 'Record why customers move to smaller plans', owner: 'Customer success team', target: 'A reason for every move down', by: '31 Dec 2026', strength: 'weak',
            why: 'Moves to smaller plans cost $18,000 of monthly revenue in FY2025.',
            proof: [ { figure: '$18,000', where: 'MRR bridge on the growth question · step "Moved to smaller plans"' } ] }
        ],
        turnaround: 'Closing Starter to new sign-ups saves about $360,000 a year [A]. If every current Starter customer left, revenue would fall by $59,388 a year [A]. The saving is about six times the risk [A].',
        verdict: 'Stop selling Starter for now. Bring it back only with a higher price, a card at sign-up and a guided start.',
        only_if: [ 'The money saved is not moved to another plan without a test', 'Starter customers are offered Team before any change', 'Retention by plan is checked after 6 months' ]
      },
      radar: [
        { headline: 'Cash lasts about 16.5 months at the current pace', figure: '16.5 months', why: 'Any plan change should not shorten it.', proof: [ { figure: '$1,944,000 cash', where: 'Bank statement December 2025 (PDF) · page 3' } ], next: 'Read the cash question.' },
        { headline: 'Card failures rose from 5.8% to 8.1% of charges', figure: '8.1%', why: 'Failures hurt every plan, not just Starter.', proof: [ { figure: '8.1% in December', where: 'Billing system export (CSV) · charges December 2025' } ], next: 'Switch on smarter retries and reminders.' },
        { headline: 'Annual invoices more than 60 days old', figure: '$90,500', why: 'Money already earned that is not in the bank.', proof: [ { figure: '$486,000 owed', where: 'Accounts receivable ageing (Excel) · sheet 31-Dec-2025' } ], next: 'Call the Business plan customers first.' }
      ],
      solutions: ['sol_renewal']
    }
  ],

  solutions: {
    sol_payments: {
      problem: 'Card payments fail, annual invoices are paid late, and customers are lost without ever choosing to leave',
      tab: 'Payments that fail or come late',
      name: 'Payment rescue and invoice reminders',
      kinds: ['automation', 'connection', 'ai_assistant', 'software'],
      strength: 'strong',
      why_it_keeps_happening: {
        text: 'When a card charge fails, the billing system tries again on a fixed schedule and sends one standard email. Nobody looks at which failures could be saved, and expiring cards are not caught before the renewal date. Annual invoices get one email, and nobody chases them until they are weeks overdue.',
        proof: [ { figure: '$14,400 of monthly revenue', where: 'Billing system export (CSV) · cancellations FY2025 · reason "payment failed"' }, { figure: '36% rescued in December', where: 'Billing system export (CSV) · failed charges, December 2025' }, { figure: '$90,500 of invoices and charges over 60 days', where: 'Accounts receivable ageing (Excel) · sheet 31-Dec-2025 · total row 61' } ]
      },
      cost_of_waiting: { text: 'Failed payments lost $14,400 of monthly revenue in FY2025, which is $172,800 a year of subscriptions. At 71.0% gross margin that is $122,688 of profit a year.', figure: '$122,688', tag: 'D', basis: '12 months at the FY2025 rate and FY2025 gross margin' },
      without_software: [
        'Each Monday, list customers whose card expires next month and email them to update it.',
        'Retry failed charges a few days later, not straight away.',
        'Phone every customer worth more than $1,000 a month whose charge fails.'
      ],
      what_it_does: [
        'Connects to your billing system (Stripe, Chargebee or similar) and watches every charge.',
        'Retries each failed charge at the time it is most likely to succeed, based on why it failed.',
        'Sends friendly reminders before a card expires and after a charge fails, with a one-click update link.',
        'Flags failed charges on larger accounts to a person the same day, with a drafted message.',
        'Sends reminders on annual invoices before and after the due date, with a pay-online link, and lists the oldest for a call.'
      ],
      before: 'Before: a failed charge gets one standard email, and 84 customers were lost last year without choosing to leave.',
      after: 'After: expiring cards are updated before renewal, failed charges are retried at the right time, and large accounts get a call the same day.',
      change_mind: 'If most failures are cards cancelled on purpose by customers who meant to leave, fewer would be rescued; the decline reasons in the billing export would show this within a month.',
      projection: {
        baseline: {
          failed_arr: { label: 'Subscription revenue lost to failed payments per year (FY2025)', value: 172800, display: '$172,800', tag: 'D' },
          gm: { label: 'Gross margin (FY2025)', value: 71.0, display: '71.0%', tag: 'D' },
          chase_hours: { label: 'Finance hours a month spent chasing failed charges', value: 40, display: '40 hours', tag: 'A' },
          auto_pct: { label: 'Share of those hours the automation saves', value: 60, display: '60%', tag: 'A' },
          fte_hours: { label: 'Working hours per person per month (US)', value: 160, display: '160 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Cut in revenue lost to failed payments', min: 10, max: 40, step: 5, default: 20, unit: '%', source: 'Paddle reports a 17% overall cut in failed-payment churn from smarter retries (seller\'s own claim); a Recurly case moved recovery from 53% to 71%, about 38% less lost (seller\'s own claim, reported by Orb). Range 10–40%.' },
          { id: 'adoption', label: 'Share of card charges covered', min: 50, max: 100, step: 10, default: 100, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 1, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 4–6 weeks to go live, so 1–2 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 10, adoption: 80, months: 3 },
          expected: { effect: 20, adoption: 100, months: 2 },
          ambitious: { effect: 35, adoption: 100, months: 1 }
        },
        outputs: [
          { id: 'problem', label: 'Revenue lost to failed payments per year', before: 'b.failed_arr', after: 'b.failed_arr*(1 - l.effect/100*l.adoption/100)', format: 'money' },
          { id: 'revenue', label: 'Revenue kept per year', formula: 'b.failed_arr*l.effect/100*l.adoption/100', format: 'money', note: 'Counts failed card payments only. Annual invoices paid sooner bring cash in sooner once; that is not counted as revenue or profit.' },
          { id: 'gain', label: 'Extra profit per year', formula: 'o.revenue*b.gm/100', format: 'money' },
          { id: 'hours', label: 'Finance hours freed per month', formula: 'b.chase_hours*b.auto_pct/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Smarter retries and messages cut failed-payment churn by about 17%', source: 'Paddle developer docs, "Payment recovery and dunning", https://developer.paddle.com/concepts/retain/payment-recovery-dunning (seller\'s own claim)' },
          { text: 'Failed payments are 20–40% of all subscription churn; one case lifted recovery from 53% to 71%', source: 'Orb, "Dunning and failed payment recovery statistics", https://www.withorb.com/blog/dunning-failed-payment-recovery-statistics (citing Recurly; seller\'s own figures)' },
          { text: 'Revenue kept is counted for the first year only, at FY2025 gross margin', source: 'Tivor assumption (A); customers rescued often stay longer, which is not counted' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 14000, cost_high: 20000,
        cost_display: '$14,000–$20,000 (sample) [est]', running_monthly: 250, running_display: '$250 a month (sample) [est]', weeks: '4–6 weeks',
        includes: [ 'Connection to your billing system', 'Retry timing based on the decline reason', 'Card-expiry and failed-charge reminders with an update link', 'Same-day alert for larger accounts, with a drafted message', 'Annual invoice reminders with a pay-online link', 'Monthly report of revenue rescued' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You\'re free to use any provider.',
      cta: 'Request a quote'
    },

    sol_renewal: {
      problem: 'Customers slip away or move to smaller plans, and nobody sees it coming until they cancel',
      tab: 'Customers slip away unseen',
      name: 'Renewal early-warning assistant',
      kinds: ['software', 'ai_assistant', 'connection', 'automation'],
      strength: 'moderate',
      why_it_keeps_happening: {
        text: 'The signs that a customer may leave (fewer logins, open support tickets, the main user gone) sit in three different systems. Customer success sees them only when the cancellation arrives.',
        proof: [ { figure: '$9,800 of monthly revenue lost to "not using it enough"', where: 'Billing system export (CSV) · cancellations FY2025' }, { figure: '86.0% gross revenue retention', where: 'MRR report FY2025 · customers paying on 1 Jan 2025' } ]
      },
      cost_of_waiting: { text: 'Customers who chose to leave or moved to smaller plans took $52,800 of monthly revenue in FY2025, which is $633,600 a year. At 71.0% gross margin that is $449,856 of profit a year.', figure: '$449,856', tag: 'D', basis: '12 months at the FY2025 rate and FY2025 gross margin' },
      without_software: [
        'Each week, list accounts whose logins fell by half compared with last month.',
        'Call those customers before they ask to cancel.',
        'Ask every customer who moves to a smaller plan why, and write it down.'
      ],
      what_it_does: [
        'Brings product logins, support tickets and billing into one view per customer.',
        'Gives each account a plain risk level and the reason, for example "the main user has not logged in for 21 days".',
        'Every Monday, sends customer success a short list of accounts to call, with a drafted note.',
        'Tracks which calls saved the account, so the warnings get better over time.'
      ],
      before: 'Before: customer success learns an account is unhappy when the cancellation arrives.',
      after: 'After: on Monday morning the team gets a short list of accounts to call, each with the reason and a drafted note.',
      change_mind: 'Research shows the customers most likely to leave are not always the ones a call can save (Ascarza, 2018). If saved revenue stays low after two quarters, we would aim the calls at accounts that respond, not only those at risk.',
      projection: {
        baseline: {
          lost_arr: { label: 'Revenue lost per year to customers who chose to leave or moved down (FY2025)', value: 633600, display: '$633,600', tag: 'D' },
          start_arr: { label: 'Yearly recurring revenue at the start of FY2025', value: 5760000, display: '$5,760,000', tag: 'D' },
          grr: { label: 'Gross revenue retention (FY2025)', value: 86.0, display: '86.0%', tag: 'D' },
          gm: { label: 'Gross margin (FY2025)', value: 71.0, display: '71.0%', tag: 'D' },
          cs_hours: { label: 'Customer success hours a month spent reviewing accounts by hand', value: 120, display: '120 hours', tag: 'A' },
          cs_saved_pct: { label: 'Share of those hours the assistant saves', value: 30, display: '30%', tag: 'A' },
          fte_hours: { label: 'Working hours per person per month (US)', value: 160, display: '160 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Share of at-risk revenue kept', min: 5, max: 25, step: 1, default: 10, unit: '%', source: 'Gainsight reports a customer raised gross revenue retention 7 points in a year with health scores and automatic alerts (seller\'s own claim). Independent research warns that targeting by risk alone can be wasted effort (Ascarza, Journal of Marketing Research, 2018), so the default stays low. Range 5–25%.' },
          { id: 'adoption', label: 'Share of accounts with a named person acting on alerts', min: 50, max: 100, step: 25, default: 75, unit: '%', source: 'Your choice (A): how widely you roll it out' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–10 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 6, adoption: 75, months: 4 },
          expected: { effect: 10, adoption: 75, months: 3 },
          ambitious: { effect: 18, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'Gross revenue retention', before: 'b.grr', after: 'b.grr + b.lost_arr*l.effect/100*l.adoption/100/b.start_arr*100', format: 'pct1' },
          { id: 'revenue', label: 'Revenue kept per year', formula: 'b.lost_arr*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'gain', label: 'Extra profit per year', formula: 'o.revenue*b.gm/100', format: 'money' },
          { id: 'hours', label: 'Customer success hours freed per month', formula: 'b.cs_hours*b.cs_saved_pct/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'One customer raised gross revenue retention 7 points in its first year with health scores and alerts', source: 'Gainsight case study, Swoogo, https://www.gainsight.com/customers/how-swoogos-revenue-operations-team-boosted-grr-7-points-and-increased-customer-health-15-with-gainsight/ (seller\'s own claim)' },
          { text: 'Calling the customers most likely to leave is not always the best use of effort', source: 'American Marketing Association, on Ascarza, "Retention Futility", Journal of Marketing Research, Feb 2018, https://www.ama.org/2019/04/24/escarzas-retention-futility-targeting-high-risk-customers-might-be-ineffective-wins-2018-award/' },
          { text: 'Median private B2B SaaS gross revenue retention is about 90%', source: 'KeyBanc Capital Markets and Sapphire Ventures 2024 SaaS survey, https://info.sapphireventures.com/2024-keybanc-capital-markets-and-sapphire-ventures-saas-survey' },
          { text: 'Revenue kept is counted for the first year only, at FY2025 gross margin', source: 'Tivor assumption (A)' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 30000, cost_high: 42000,
        cost_display: '$30,000–$42,000 (sample) [est]', running_monthly: 700, running_display: '$700 a month (sample) [est]', weeks: '8–10 weeks',
        includes: [ 'Connections to your product logins, support desk and billing system', 'Plain risk level and reason for every account', 'Monday call list with drafted notes', 'Tracking of which calls saved revenue', 'Training for the customer success team' ] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You\'re free to use any provider.',
      cta: 'Request a quote'
    }
  },

  caveats: [
    'Sample data: every name and number on this page is made up to show the layout.',
    'Monthly recurring revenue, retention and cohorts come from the billing system export and were checked against revenue in the profit and loss and money in on the bank statements.',
    'Cost to win by plan splits sales and marketing spend by campaign tags; about a tenth of spend had no tag and was shared by new customers.',
    'Runway uses the October–December burn and assumes it stays flat; it is a forecast, not a fact.',
    'Net and gross revenue retention here count every loss in FY2025, including from customers who joined during the year, against revenue on 1 Jan. The usual measure leaves those joiners out, so these two figures read a little lower than the usual measure would.',
    'Benchmarks are survey medians of private SaaS companies, not targets set for this business.',
    'This is not an audit.'
  ],

  research: { sources: [
    { title: 'SaaS Capital, 2025 B2B SaaS retention benchmarks (18 Sep 2025)', url: 'https://www.saas-capital.com/research/saas-retention-benchmarks-for-private-b2b-companies/' },
    { title: 'KeyBanc Capital Markets and Sapphire Ventures, 2024 SaaS survey', url: 'https://info.sapphireventures.com/2024-keybanc-capital-markets-and-sapphire-ventures-saas-survey' },
    { title: 'Sapphire Ventures, 2023 private SaaS survey press release (20 Dec 2023)', url: 'https://sapphireventures.com/press/keybanc-capital-markets-and-sapphire-ventures-private-saas-company-survey' },
    { title: 'Paddle, payment recovery and dunning (seller\'s own figures)', url: 'https://developer.paddle.com/concepts/retain/payment-recovery-dunning' },
    { title: 'Orb, dunning and failed payment recovery statistics (seller\'s own figures)', url: 'https://www.withorb.com/blog/dunning-failed-payment-recovery-statistics' },
    { title: 'Gainsight, Swoogo case study (seller\'s own figures)', url: 'https://www.gainsight.com/customers/how-swoogos-revenue-operations-team-boosted-grr-7-points-and-increased-customer-health-15-with-gainsight/' },
    { title: 'AMA, Ascarza "Retention Futility" award (24 Apr 2019)', url: 'https://www.ama.org/2019/04/24/escarzas-retention-futility-targeting-high-risk-customers-might-be-ineffective-wins-2018-award/' },
    { title: 'ChartMogul help, cohort analysis', url: 'https://help.chartmogul.com/hc/en-us/articles/213789989' }
  ] }
});
