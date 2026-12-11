/* Tivor dashboard spec: Clinics & healthcare practices (sample data only, made up).
   Format: design/dashboards/SPEC.md section 3. Research and sources: docs/80-industries/healthcare.md.
   Every figure here is invented for design. No real client or patient data. */
PGD.add({
  id: 'healthcare', label: 'Clinics & healthcare practices',
  client: { name: 'Sample Family Clinic PLLC', country: 'US', currency: 'USD', locale: 'en-US' },
  period: { current: 'FY2025', options: ['FY2023', 'FY2024', 'FY2025', 'Jan–Jun 2026 (partial)', '3 years'] },
  trust: 'full',
  layout: 'split', motif: { pattern: 'plus', glyph: 'cross-stethoscope' },
  vocabulary: { unit: 'visit', units: 'visits', payer: 'insurer', payers: 'insurers', patient: 'patient', patients: 'patients', provider: 'provider' },

  kpis: [
    { id: 'days_in_ar', label: 'Days in A/R (money owed, in days of revenue)', value: '47.1 days', tag: 'D', definition: 'Money owed by insurers and patients at 31 Dec ÷ (net revenue for the year ÷ 365)', delta: '+8.3 days vs FY2024', metric: 'days_in_ar' },
    { id: 'denial_rate', label: 'First-time denial rate', value: '12.4%', tag: 'D', definition: 'Claims denied the first time they are sent ÷ claims sent', delta: '+3.3 pts vs FY2024', metric: 'initial_denial_rate' },
    { id: 'ar_over_90', label: 'Owed for more than 90 days', value: '19.8%', tag: 'D', definition: 'Money owed for more than 90 days ÷ all money owed', delta: '+7.6 pts vs FY2024', metric: 'ar_over_90_pct' },
    { id: 'revenue_per_visit', label: 'Net revenue per visit', value: '$148.50', tag: 'D', definition: '(Charges − contracted insurer discounts) ÷ visits', delta: '−0.6% vs FY2024', metric: 'net_revenue_per_visit' },
    { id: 'no_show_rate', label: 'No-show rate', value: '10.8%', tag: 'D', definition: 'No-shows ÷ (visits seen + no-shows)', delta: '+1.9 pts vs FY2024', metric: 'no_show_rate' },
    { id: 'visits_per_provider_day', label: 'Visits per provider per clinic day', value: '20.0', tag: 'D', definition: 'Visits seen ÷ (6 providers × 230 clinic days)', delta: '+1.2 vs FY2024', metric: 'visits_per_provider_day' }
  ],

  basics: { opening: '$214,600', money_in: '$3,912,400', money_out: '$4,024,250', closing: '$102,750', tag: 'V' },

  sections: {
    s_ageing: {
      type: 'stacked_bar', branch: 'e1', width: 'half',
      title: 'Who owes the clinic money, and for how long',
      subtitle: 'Money owed at 31 Dec 2025 by insurer (and by patients), split by days since the claim or bill was sent.',
      data: {
        categories: ['Medicare', 'Medicare Advantage plans', 'Medicaid managed care', 'Commercial plan A', 'Commercial plan B', 'Patients (balances after insurance)'],
        buckets: ['0–30 days', '31–60 days', '61–90 days', '91–120 days', '120+ days'],
        values: [
          [62400, 18200, 6100, 3200, 4100],
          [48300, 21600, 12400, 8900, 11800],
          [31200, 16800, 11300, 9600, 14100],
          [54600, 19300, 8200, 4400, 5500],
          [38700, 15900, 7600, 5300, 6500],
          [22100, 16400, 12800, 11300, 19800]
        ],
        unit: '$', total_label: 'Total owed $528,400 (31 Dec 2024: $412,300)'
      },
      finding: '$104,500 (19.8%) has been owed for more than 90 days; patients and Medicaid managed care hold the oldest money.',
      proof: [
        { figure: '$528,400', where: 'A/R ageing by insurer (PDF) · run 31 Dec 2025 · page 3 · grand total' },
        { figure: '$104,500 over 90 days', where: 'A/R ageing by insurer (Excel) · sheet 2025-12-31 · columns F and G, total row' }
      ]
    },

    s_ar_trend: {
      type: 'line', branch: 'e1', width: 'half',
      title: 'Insurers and patients are paying slower every month',
      subtitle: 'Days in A/R at each month end: money owed ÷ average net revenue per day over the last 12 months. Dashed: FY2024. Solid: FY2025.',
      data: {
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [
          { name: 'FY2024', values: [36.2, 35.8, 36.5, 37.0, 36.4, 36.9, 37.3, 37.1, 37.8, 38.0, 38.2, 38.8], style: 'dashed' },
          { name: 'FY2025', values: [39.1, 39.8, 40.6, 41.9, 42.8, 43.5, 44.2, 44.9, 45.6, 46.1, 46.8, 47.1], style: 'solid' }
        ],
        unit: 'days', target: { value: 40, label: 'Benchmark: under 40 days for physician groups' }
      },
      finding: 'Days in A/R rose in every month of FY2025, from 39.1 in January to 47.1 in December.',
      proof: [
        { figure: '47.1 days', where: 'Derived: $528,400 owed ÷ ($4,098,600 net revenue ÷ 365)' },
        { figure: '38.8 days', where: 'Derived: $412,300 owed (A/R ageing by insurer (PDF) · run 31 Dec 2024 · page 3) ÷ ($3,882,000 FY2024 net revenue ÷ 365)' }
      ]
    },

    s_earned_collected: {
      type: 'waterfall', branch: 'e2', width: 'half',
      title: 'Earned is not collected: where the gap went',
      subtitle: 'FY2025. Net revenue earned for visits (charges − contracted insurer discounts), less what was written off or is still owed, gives money actually collected. Falls subtract.',
      data: {
        unit: '$',
        steps: [
          { label: 'Net revenue earned', value: 4098600, display: '$4,098,600', kind: 'start' },
          { label: 'Denied claims written off', value: -214000, display: '−$214,000', kind: 'down' },
          { label: 'Patient balances written off', value: -62300, display: '−$62,300', kind: 'down' },
          { label: 'More still owed than a year ago', value: -116100, display: '−$116,100', kind: 'down' },
          { label: 'Collected in FY2025', value: 3706200, display: '$3,706,200', kind: 'end' }
        ]
      },
      finding: '$392,400 of what the clinic earned did not reach the bank in FY2025; denied claims written off are the biggest part.',
      proof: [
        { figure: '$214,000', where: 'Practice management adjustments report (Excel) · FY2025 · adjustment codes for denial write-off, total' },
        { figure: '$3,706,200', where: 'Bank statements (PDF) · Jan–Dec 2025 · deposits from insurers, card processor and patients, sheet Collections' }
      ]
    },

    s_denial_reasons: {
      type: 'hbars', branch: 'e2', width: 'third',
      title: 'Why claims were denied',
      subtitle: 'Claims denied the first time they were sent in FY2025, by main reason given by the insurer.',
      data: {
        unit: 'claims',
        rows: [
          { label: 'Prior authorization missing or expired', value: 842, display: '842' },
          { label: 'Coverage not active or wrong plan on file', value: 734, display: '734' },
          { label: 'Coding or modifier error', value: 612, display: '612' },
          { label: 'Missing or wrong patient details', value: 584, display: '584' },
          { label: 'Duplicate or sent too late', value: 440, display: '440' }
        ],
        total: { label: 'All denials (12.4% of 25,900 claims)', display: '3,212' }
      },
      finding: '1,576 of 3,212 denials were missing prior authorization or wrong coverage, both checkable before the visit.',
      proof: [
        { figure: '3,212 denials', where: 'Clearinghouse denial report (CSV) · FY2025 · count of first-pass denials' },
        { figure: '842 + 734', where: 'Clearinghouse denial report (CSV) · FY2025 · grouped by reason code, sheet Reasons' }
      ]
    },

    s_payer_days: {
      type: 'bullet', branch: 'g5', width: 'third',
      title: 'How long each insurer takes to pay',
      subtitle: 'Average days from claim sent to payment received, weighted by amount, FY2025. The mark shows a 30-day goal for clean claims.',
      data: {
        rows: [
          { label: 'Medicare', actual: 16, target: 30, max: 70, display: '16 days', target_display: '30-day goal' },
          { label: 'Commercial plan A', actual: 24, target: 30, max: 70, display: '24 days', target_display: '30-day goal' },
          { label: 'Medicare Advantage plans', actual: 34, target: 30, max: 70, display: '34 days', target_display: '30-day goal' },
          { label: 'Medicaid managed care', actual: 41, target: 30, max: 70, display: '41 days', target_display: '30-day goal' },
          { label: 'Commercial plan B', actual: 52, target: 30, max: 70, display: '52 days', target_display: '30-day goal' }
        ]
      },
      finding: 'Commercial plan B takes 52 days to pay, more than three times as long as Medicare.',
      proof: [
        { figure: '52 days', where: 'Insurer payment files (835, Excel export) · FY2025 · plan B rows, claim date to payment date' },
        { figure: '16 days', where: 'Insurer payment files (835, Excel export) · FY2025 · Medicare rows' }
      ]
    },

    s_staff_hours: {
      type: 'bars', branch: 'f1', width: 'third',
      title: 'Billing overtime more than doubled',
      subtitle: 'Overtime hours paid to the billing team each month. Outline: FY2024 (610 hours). Solid: FY2025 (1,420 hours).',
      data: {
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [
          { name: 'FY2024', values: [42, 40, 48, 50, 52, 55, 56, 54, 50, 52, 55, 56], style: 'outline' },
          { name: 'FY2025', values: [70, 78, 96, 112, 120, 128, 134, 130, 126, 138, 140, 148], style: 'solid' }
        ],
        unit: 'hours', stacked: false
      },
      finding: 'Billing overtime rose from 610 to 1,420 hours, in step with the rise in denials.',
      proof: [
        { figure: '1,420 hours', where: 'Payroll register (Excel) · FY2025 · billing department, overtime hours column' },
        { figure: '610 hours', where: 'Payroll register (Excel) · FY2024 · billing department, overtime hours column' }
      ]
    },

    s_slots: {
      type: 'stacked_bar', branch: 'f3', width: 'half',
      title: 'What happened to every appointment slot',
      subtitle: 'FY2025 appointment slots by provider: seen, no-show, cancelled less than 24 hours ahead and not refilled, or never booked. Each provider had 5,520 slots.',
      data: {
        categories: ['Physician 1', 'Physician 2', 'Physician 3', 'Physician 4', 'Nurse practitioner 1', 'Nurse practitioner 2'],
        buckets: ['Seen', 'No-show', 'Late cancel, not refilled', 'Never booked'],
        values: [
          [4820, 420, 140, 140],
          [4700, 510, 170, 140],
          [4610, 560, 180, 170],
          [4750, 470, 150, 150],
          [4420, 650, 200, 250],
          [4300, 730, 180, 310]
        ],
        unit: 'slots', total_label: 'All slots 33,120: 27,600 seen'
      },
      finding: '4,360 booked slots went empty (3,340 no-shows and 1,020 late cancellations); the two nurse practitioners lost the most.',
      proof: [
        { figure: '3,340 no-shows', where: 'Scheduling system export (CSV) · appointments 2025 · status = no-show, count' },
        { figure: '33,120 slots', where: 'Scheduling system slot setup (PDF) · 6 providers × 230 days × 24 slots, page 1' }
      ]
    },

    s_profit_bridge: {
      type: 'waterfall', branch: 'f1', width: 'half',
      title: 'Why operating profit fell $76,400 while visits rose',
      subtitle: 'Operating profit FY2024 to FY2025. Rises add, falls subtract. Operating profit = net revenue − write-offs − all running costs, before owner pay-outs and loan repayments.',
      data: {
        unit: '$',
        steps: [
          { label: 'Operating profit FY2024', value: 268400, display: '$268,400', kind: 'start' },
          { label: '1,610 more visits', value: 240478, display: '+$240,478', kind: 'up' },
          { label: 'Lower pay per visit', value: -23878, display: '−$23,878', kind: 'down' },
          { label: 'Denied claims written off', value: -85000, display: '−$85,000', kind: 'down' },
          { label: 'Patient balances written off', value: -13700, display: '−$13,700', kind: 'down' },
          { label: 'Provider pay', value: -52000, display: '−$52,000', kind: 'down' },
          { label: 'Staff wages', value: -96000, display: '−$96,000', kind: 'down' },
          { label: 'Supplies and vaccines', value: -24300, display: '−$24,300', kind: 'down' },
          { label: 'Rent, software, insurance, admin', value: -22000, display: '−$22,000', kind: 'down' },
          { label: 'Operating profit FY2025', value: 192000, display: '$192,000', kind: 'end' }
        ]
      },
      finding: '1,610 more visits added $240,478, but staff wages and denial write-offs alone took $181,000 of it back.',
      proof: [
        { figure: '$96,000', where: 'Payroll register (Excel) · staff wages FY2025 $1,048,000 less FY2024 $952,000' },
        { figure: '$85,000', where: 'Practice management adjustments report (Excel) · denial write-offs FY2025 $214,000 less FY2024 $129,000' }
      ]
    },

    s_noshow_heat: {
      type: 'heatmap', branch: 'f3', width: 'third',
      title: 'When patients miss appointments',
      subtitle: 'No-show rate by weekday and time of day, FY2025: no-shows ÷ (seen + no-shows) in each block.',
      data: {
        rows: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'],
        cols: ['8–10', '10–12', '12–2', '2–4', '4–6'],
        values: [
          [13.6, 10.4, 9.6, 10.8, 14.4],
          [10.9, 8.6, 8.1, 9.2, 12.2],
          [10.2, 8.3, 7.9, 8.8, 11.4],
          [10.6, 8.7, 8.4, 9.4, 12.6],
          [14.2, 11.2, 10.9, 13.0, 16.6]
        ],
        unit: '%', scale_note: 'Darker = more no-shows. Lightest 7.9%, darkest 16.6%.'
      },
      finding: 'Friday 4–6 p.m. is the worst block at 16.6%; mid-week lunchtime is the best at 7.9%.',
      proof: [
        { figure: '16.6%', where: 'Scheduling system export (CSV) · appointments 2025 · pivot by weekday and start time' },
        { figure: '10.8% overall', where: 'Scheduling system export (CSV) · 3,340 no-shows ÷ 30,940 seen or no-show' }
      ]
    },

    s_noshow_trend: {
      type: 'line', branch: 'f3', width: 'third',
      title: 'No-shows rose through the year',
      subtitle: 'No-show rate each month. Dashed: FY2024 (8.9% for the year). Solid: FY2025 (10.8%).',
      data: {
        labels: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
        series: [
          { name: 'FY2024', values: [8.1, 8.4, 8.6, 8.8, 9.0, 9.4, 9.6, 9.1, 8.7, 8.9, 9.2, 9.0], style: 'dashed' },
          { name: 'FY2025', values: [9.4, 9.8, 10.2, 10.6, 11.0, 11.6, 12.1, 11.4, 10.9, 10.8, 11.2, 10.6], style: 'solid' }
        ],
        unit: '%'
      },
      finding: 'No-shows were higher than the year before in every month of FY2025, peaking at 12.1% in July.',
      proof: [
        { figure: '12.1% in July', where: 'Scheduling system export (CSV) · appointments Jul 2025 · status counts' },
        { figure: '8.9% in FY2024', where: 'Scheduling system export (CSV) · appointments 2024 · status counts' }
      ]
    },

    s_payer_rate: {
      type: 'hbars', branch: 'f4', width: 'third',
      title: 'What each insurer pays per visit',
      subtitle: 'Net revenue per visit by who pays, FY2025: charges − contracted insurer discounts, ÷ visits. Before any write-offs.',
      data: {
        unit: '$',
        rows: [
          { label: 'Commercial plan A', value: 196.00, display: '$196.00', note: '5,060 visits' },
          { label: 'Commercial plan B', value: 178.00, display: '$178.00', note: '3,180 visits' },
          { label: 'Medicare Advantage plans', value: 150.00, display: '$150.00', note: '5,240 visits' },
          { label: 'Medicare', value: 142.00, display: '$142.00', note: '6,900 visits' },
          { label: 'Self-pay (cash price)', value: 118.00, display: '$118.00', note: '1,700 visits' },
          { label: 'Medicaid managed care', value: 104.06, display: '$104.06', note: '5,520 visits' }
        ],
        total: { label: 'All visits (27,600)', display: '$148.50' }
      },
      finding: 'Commercial plan B pays $178.00 a visit, the second best, before its denials are counted.',
      proof: [
        { figure: '$566,040 plan B net revenue', where: 'Practice management revenue by insurer (Excel) · FY2025 · plan B row' },
        { figure: '$4,098,600 in total', where: 'Practice management revenue by insurer (Excel) · FY2025 · total row' }
      ]
    },

    s_payer_paid: {
      type: 'stacked_bar', branch: 'g2', width: 'half',
      title: 'For each insurer: paid, still owed, written off',
      subtitle: 'Net revenue for FY2025 visits by who pays: paid by 31 Dec 2025, still owed at 31 Dec 2025, or written off (denials, or patient balances not collected).',
      data: {
        categories: ['Medicare', 'Medicare Advantage plans', 'Medicaid managed care', 'Commercial plan A', 'Commercial plan B', 'Self-pay and patient balances'],
        buckets: ['Paid by 31 Dec', 'Still owed', 'Written off'],
        values: [
          [867400, 94000, 18400],
          [630400, 103000, 52600],
          [450100, 83000, 41300],
          [878060, 92000, 21700],
          [412040, 74000, 80000],
          [55900, 82400, 62300]
        ],
        unit: '$', total_label: 'Net revenue FY2025 visits $4,098,600'
      },
      finding: 'Commercial plan B wrote off $80,000, 14.1% of its revenue, the most of any insurer.',
      proof: [
        { figure: '$80,000', where: 'Practice management adjustments report (Excel) · FY2025 · plan B, denial write-off codes' },
        { figure: '$412,040 paid', where: 'Insurer payment files (835, Excel export) · FY2025 · plan B, payments for 2025 visits' }
      ]
    },

    s_quadrant: {
      type: 'quadrant', branch: 'g2', width: 'half',
      title: 'Pay per visit against denials, by insurer',
      subtitle: 'Across: net revenue per visit. Up: first-time denial rate. Lines at the clinic averages ($148.50 and 12.4%). Dot size: visits. Self-pay not shown (no claims).',
      data: {
        x_label: 'Net revenue per visit ($)', y_label: 'First-time denial rate (%)',
        x_split: 148.50, y_split: 12.4,
        quadrants: ['Low pay, many denials', 'Good pay, many denials: fix the process', 'Low pay, few denials', 'Good pay, few denials: protect'],
        points: [
          { label: 'Medicare', x: 142.00, y: 6.8, size: 6900 },
          { label: 'Medicare Advantage plans', x: 150.00, y: 15.5, size: 5240 },
          { label: 'Medicaid managed care', x: 104.06, y: 13.8, size: 5520 },
          { label: 'Commercial plan A', x: 196.00, y: 8.2, size: 5060 },
          { label: 'Commercial plan B', x: 178.00, y: 23.6, size: 3180 }
        ]
      },
      finding: 'Plan B sits in “good pay, many denials”: the fix is the process, not the contract alone.',
      proof: [
        { figure: '23.6% (752 of 3,180)', where: 'Clearinghouse denial report (CSV) · FY2025 · plan B claims' },
        { figure: '15.5% (812 of 5,240)', where: 'Clearinghouse denial report (CSV) · FY2025 · Medicare Advantage claims' }
      ]
    },

    s_planb_reasons: {
      type: 'hbars', branch: 'g3', width: 'third',
      title: 'Why plan B denied claims',
      subtitle: 'Plan B claims denied the first time they were sent, FY2025, by main reason.',
      data: {
        unit: 'claims',
        rows: [
          { label: 'Prior authorization missing or expired', value: 312, display: '312' },
          { label: 'Coverage not active or wrong plan on file', value: 168, display: '168' },
          { label: 'Coding or modifier error', value: 118, display: '118' },
          { label: 'Missing or wrong patient details', value: 94, display: '94' },
          { label: 'Duplicate or sent too late', value: 60, display: '60' }
        ],
        total: { label: 'All plan B denials', display: '752' }
      },
      finding: '480 of plan B’s 752 denials (64%) were prior authorization or coverage problems the front desk can check before the visit.',
      proof: [
        { figure: '312 + 168', where: 'Clearinghouse denial report (CSV) · FY2025 · plan B, grouped by reason code' },
        { figure: 'Prior authorization rule change 1 Apr 2025', where: 'Plan B provider bulletin (PDF) · March 2025 · page 2' }
      ]
    },

    s_planb_table: {
      type: 'table', branch: 'g4', width: 'full',
      title: 'Drop plan B, or fix its denials?',
      subtitle: 'Yearly effect of each option at FY2025 volumes. Assumptions (A): 25% of plan B patients stay (as self-pay or on another plan you take); freed slots are not refilled; 30 minutes of billing time per denial at $27 an hour.',
      data: {
        columns: ['Option', 'Plan B visits a year', 'Effect on profit a year', 'How it is worked out'],
        rows: [
          ['Keep plan B as today', '3,180', '$486,040 collected after write-offs', 'FY2025 records (D)'],
          ['Drop plan B', '795 (A)', '−$333,748 (A)', 'Lose $364,530 collected; save $20,630 supplies and $10,152 billing time'],
          ['Keep plan B and cut its denials to the clinic average', '3,180', '+$38,085 (A)', 'Denials fall from 752 to 394; write-offs fall in step']
        ]
      },
      finding: 'Dropping plan B would cost about $333,748 a year unless most freed slots refill; fixing its denials adds about $38,085.',
      proof: [
        { figure: '$486,040', where: 'Derived: plan B net revenue $566,040 − $80,000 written off' },
        { figure: '1,160 slots never booked', where: 'Scheduling system export (CSV) · 2025 · open slots, all providers' }
      ]
    }
  },

  questions: [
    {
      id: 'q1', question: 'Why is cash so tight when we are seeing more patients?',
      answer: 'Cash fell $111,850 even after drawing $150,000 on the credit line, because $116,100 more is stuck with insurers and patients and $214,000 of denied claims was written off.',
      issue_tree: [
        { id: 'e1', label: 'Insurers are paying slower', status: 'proved', figure: '38.8 → 47.1 days in A/R' },
        { id: 'e2', label: 'More claims are denied, and many are written off', status: 'proved', figure: '9.1% → 12.4%; $214,000 written off' },
        { id: 'e3', label: 'Patient balances are not being collected', status: 'proved', figure: '$82,400 owed; 38% over 90 days' },
        { id: 'e4', label: 'The owners took out more cash', status: 'disproved', figure: '$240,000 vs $260,000 in FY2024' },
        { id: 'e5', label: 'Copays are missed at check-in', status: 'cant_tell', figure: 'Copays not recorded separately' }
      ],
      module_branches: { s_ageing: 'e3', s_payer_days: 'e1', s_staff_hours: null },
      hero: 's_ageing',
      order: ['s_ageing', 's_ar_trend', 's_earned_collected', 's_denial_reasons', 's_payer_days', 's_staff_hours'],
      kpis: ['days_in_ar', 'denial_rate', 'ar_over_90', 'revenue_per_visit', 'visits_per_provider_day'],
      solutions_panel: {
        bottom_line: 'The clinic earns enough but collects too little: $392,400 of FY2025 revenue did not reach the bank. Stop denials before claims go out and work the over-60-day list every week.',
        what_went_wrong: [
          { text: 'Days in A/R rose from 38.8 to 47.1', figure: '+8.3 days', tag: 'D' },
          { text: 'First-time denial rate rose from 9.1% to 12.4%', figure: '3,212 claims denied', tag: 'D' },
          { text: 'Denied claims written off', figure: '$214,000 (FY2024: $129,000)', tag: 'D' },
          { text: 'Money owed for more than 90 days', figure: '$104,500 (19.8% of all owed)', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Check coverage and prior authorization for every appointment the day before, not after the claim is denied', owner: 'Front desk lead', target: 'Denial rate back to 9.1% (FY2024 level)', by: '31 Mar 2027', strength: 'strong',
            why: '1,576 of 3,212 denials were missing prior authorization or wrong coverage, both checkable before the visit.',
            proof: [ { figure: '842 + 734 denials', where: 'Clearinghouse denial report (CSV) · FY2025 · sheet Reasons' }, { figure: '12.4%', where: 'Clearinghouse denial report (CSV) · 3,212 ÷ 25,900 claims' } ] },
          { rank: 2, text: 'Work every claim over 60 days each week, largest and oldest first, with a named owner per insurer', owner: 'Billing manager', target: 'Owed over 90 days back to 12.2% (FY2024 level)', by: '31 Dec 2026', strength: 'strong',
            why: '$104,500 has been owed for more than 90 days, and claims get harder to collect as they age.',
            proof: [ { figure: '$104,500', where: 'A/R ageing by insurer (Excel) · sheet 2025-12-31 · columns F and G' } ] },
          { rank: 3, text: 'Review coding and modifier errors with the providers every month', owner: 'Medical director', target: 'Coding denials down from 612 to half', by: '30 Jun 2027', strength: 'moderate',
            why: '612 denials were coding or modifier errors, the third largest reason.',
            proof: [ { figure: '612', where: 'Clearinghouse denial report (CSV) · FY2025 · sheet Reasons' } ] },
          { rank: 4, text: 'Take a card on file and collect known balances at check-in', owner: 'Practice manager', target: 'Patient balances over 90 days cut by half ($31,100 today)', by: '31 Mar 2027', strength: 'moderate',
            why: 'Patients owe $82,400, and 38% of it is more than 90 days old.',
            proof: [ { figure: '$82,400', where: 'A/R ageing by insurer (Excel) · sheet 2025-12-31 · patient row' } ] },
          { rank: 5, text: 'Record copays collected at check-in separately', owner: 'Front desk lead', target: 'A daily copay log', by: '31 Dec 2026', strength: 'weak',
            why: 'Copays are mixed with other patient payments, so we cannot tell whether they are missed.',
            proof: [ { figure: 'No copay field', where: 'Practice management payments report (Excel) · FY2025 · payment type column' } ] }
        ],
        turnaround: 'If the denial rate returns to 9.1%, write-offs fall by about $57,000 a year (A). If days in A/R return to 38.8, about $93,100 comes in once (A). Together, about $150,100: just more than the $150,000 drawn on the credit line, within the first year (A).',
        verdict: 'Fixable without more patients. The money is earned; it is lost between the visit and the bank.',
        only_if: [
          'The front desk checks coverage and prior authorization before every visit',
          'One person owns the over-60-day list every week',
          'Insurer rule changes, like plan B’s in April 2025, are added to the checks the month they start'
        ]
      },
      radar: [
        { headline: 'Credit line nearly used', figure: '$150,000 of $200,000 drawn', why: 'Forecast: at FY2025’s pace before borrowing (−$261,850 a year), the remaining $50,000 lasts about 10 weeks (A).', proof: [ { figure: '$150,000', where: 'Line of credit statement (PDF) · Dec 2025 · page 1 · balance' } ], next: 'Talk to the bank now, before the limit is reached.' },
        { headline: 'Vaccines written off after fridge temperature problems', figure: '$11,840', why: 'Two fridge temperature problems spoiled stock; CDC guidance asks clinics to monitor vaccine fridges with digital data loggers.', proof: [ { figure: '$11,840', where: 'Supplies ledger (Excel) · FY2025 · vaccine write-off entries, Mar and Aug' } ], next: 'Fit continuous fridge temperature monitoring with phone alerts.' },
        { headline: 'Money owed back to patients', figure: '$18,600 in credit balances', why: 'Overpayments sitting on accounts may need to be refunded; leaving them is a compliance risk.', proof: [ { figure: '$18,600', where: 'Practice management credit balance report (PDF) · 31 Dec 2025 · total' } ], next: 'Ask your billing adviser to review and refund or apply them.' }
      ],
      solutions: ['sol_claims']
    },

    {
      id: 'q2', question: 'Why are we busier but earning less per visit?',
      answer: 'Operating profit per visit fell from $10.33 to $6.96 because staff wages and denial write-offs rose $181,000, and 4,360 booked slots went empty.',
      issue_tree: [
        { id: 'f1', label: 'Staff costs grew faster than visits', status: 'proved', figure: 'Wages +10.1% vs visits +6.2%' },
        { id: 'f2', label: 'More denied claims were written off', status: 'proved', figure: '+$85,000' },
        { id: 'f3', label: 'Booked slots went empty', status: 'proved', figure: '4,360 slots; no-shows 10.8%' },
        { id: 'f4', label: 'Medicare’s 2025 fee cut lowered pay per visit', status: 'cant_tell', figure: '−$0.87 per visit; fee cut and patient mix not separable' },
        { id: 'f5', label: 'Provider pay grew faster than visits', status: 'disproved', figure: '+3.0% vs visits +6.2%' }
      ],
      module_branches: { s_denial_reasons: 'f2' },
      hero: 's_slots',
      order: ['s_slots', 's_profit_bridge', 's_noshow_heat', 's_noshow_trend', 's_staff_hours', 's_payer_rate', 's_denial_reasons'],
      kpis: ['no_show_rate', 'visits_per_provider_day', 'revenue_per_visit', 'denial_rate'],
      solutions_panel: {
        bottom_line: 'Profit per visit fell by a third because staff wages and denial write-offs rose $181,000 and 4,360 booked slots went empty. Cut no-shows, refill late cancellations and stop denials at the front desk.',
        what_went_wrong: [
          { text: 'Staff wages rose 10.1% while visits rose 6.2%', figure: '+$96,000', tag: 'D' },
          { text: 'Denied claims written off rose', figure: '+$85,000', tag: 'D' },
          { text: 'Booked slots left empty: no-shows and late cancellations', figure: '4,360 slots', tag: 'D' },
          { text: 'No-show rate', figure: '10.8% (FY2024: 8.9%)', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Send two-way text reminders 3 days and 1 day before each visit, and call patients likely to miss', owner: 'Front desk lead', target: 'No-show rate back to 8.9% (FY2024 level)', by: '31 Mar 2027', strength: 'strong',
            why: '3,340 visits were no-shows; Friday 4–6 p.m. is the worst block at 16.6%.',
            proof: [ { figure: '3,340', where: 'Scheduling system export (CSV) · appointments 2025 · status = no-show' }, { figure: '16.6%', where: 'Scheduling system export (CSV) · pivot by weekday and start time' } ] },
          { rank: 2, text: 'Keep a same-week waitlist and offer every late-cancelled slot to it', owner: 'Scheduling coordinator', target: 'Refill half of the slots cancelled late (1,020 in FY2025)', by: '31 Mar 2027', strength: 'strong',
            why: '1,020 slots were cancelled less than 24 hours ahead and left empty.',
            proof: [ { figure: '1,020', where: 'Scheduling system export (CSV) · appointments 2025 · status = late cancel, not rebooked' } ] },
          { rank: 3, text: 'Stop denials at the front desk with coverage and prior authorization checks the day before', owner: 'Front desk lead', target: 'Denial rate back to 9.1% (FY2024 level)', by: '31 Mar 2027', strength: 'moderate',
            why: 'Denial write-offs rose $85,000, and billing overtime rose from 610 to 1,420 hours in step with denials.',
            proof: [ { figure: '1,420 hours', where: 'Payroll register (Excel) · FY2025 · billing overtime hours' } ] },
          { rank: 4, text: 'Book Monday and Friday late-afternoon slots for confirmed patients or video visits', owner: 'Medical director', target: 'Friday 4–6 p.m. no-shows below the clinic average of 10.8%', by: '30 Jun 2027', strength: 'moderate',
            why: 'Monday and Friday 4–6 p.m. have the highest no-show rates, 14.4% and 16.6%.',
            proof: [ { figure: '14.4% and 16.6%', where: 'Scheduling system export (CSV) · pivot by weekday and start time' } ] },
          { rank: 5, text: 'Ask the billing team to log hours by type of work', owner: 'Billing manager', target: 'Hours split into denials, follow-up and posting', by: '31 Dec 2026', strength: 'weak',
            why: 'Timesheets do not split denial work from other billing work, so the link between overtime and denials is inferred.',
            proof: [ { figure: 'One hours column', where: 'Payroll register (Excel) · FY2025 · billing department' } ] }
        ],
        turnaround: 'No-shows back to 8.9% saves about 588 visits a year (A); if half become extra visits, about $41,100 more profit (A). Denials back to 9.1% cuts write-offs by about $57,000 a year (A). Together about half of the $181,000 rise (A).',
        verdict: 'Fixable. The clinic is busy enough; it loses money in empty slots and in rework.',
        only_if: [
          'Reminders reach at least 9 in 10 booked patients',
          'Freed slots are offered to the waitlist the same day',
          'Front-desk checks run before every visit'
        ]
      },
      radar: [
        { headline: 'Nurse practitioner 2 loses 22% of slots', figure: '1,220 of 5,520 slots empty', why: 'Empty slots cost the same pay; nurse practitioner 2 has the most no-shows and unbooked slots.', proof: [ { figure: '730 + 180 + 310', where: 'Scheduling system export (CSV) · appointments 2025 · nurse practitioner 2' } ], next: 'Review which visit types are booked with nurse practitioner 2 and open them to online booking.' },
        { headline: 'Vaccines written off after fridge temperature problems', figure: '$11,840', why: 'Supplies and vaccines rose $24,300; part of it was spoiled stock.', proof: [ { figure: '$11,840', where: 'Supplies ledger (Excel) · FY2025 · vaccine write-off entries' } ], next: 'Fit continuous fridge temperature monitoring with phone alerts.' }
      ],
      solutions: ['sol_schedule', 'sol_claims']
    },

    {
      id: 'q3', question: 'Should we stop taking Commercial plan B?',
      answer: 'No, not now: dropping plan B would cut profit by about $333,748 a year (A); its problem is avoidable denials, which you can fix before the contract renews.',
      issue_tree: [
        { id: 'g1', label: 'Plan B pays too little per visit', status: 'disproved', figure: '$178.00, second highest' },
        { id: 'g2', label: 'Plan B denies far more claims', status: 'proved', figure: '23.6% vs 12.4% clinic average' },
        { id: 'g3', label: 'Most plan B denials are avoidable', status: 'proved', figure: '480 of 752' },
        { id: 'g4', label: 'Freed slots would refill with better-paying patients', status: 'cant_tell', figure: '1,160 slots already unbooked; no waitlist records' },
        { id: 'g5', label: 'Plan B pays slowly', status: 'proved', figure: '52 days' }
      ],
      module_branches: { s_payer_rate: 'g1', s_ageing: 'g5' },
      hero: 's_payer_paid',
      order: ['s_payer_paid', 's_quadrant', 's_planb_reasons', 's_payer_days', 's_planb_table', 's_payer_rate', 's_ageing'],
      kpis: ['denial_rate', 'days_in_ar', 'revenue_per_visit', 'ar_over_90'],
      solutions_panel: {
        bottom_line: 'Keep plan B for now. It pays $178.00 a visit and brought in $486,040 after write-offs; dropping it would cost about $333,748 a year (A). Fix its avoidable denials and take the evidence to the renewal.',
        what_went_wrong: [
          { text: 'Plan B denies almost twice the clinic average', figure: '23.6% (752 claims)', tag: 'D' },
          { text: 'Plan B denials written off', figure: '$80,000', tag: 'D' },
          { text: 'Plan B takes 52 days to pay', figure: '52 days (goal 30)', tag: 'D' }
        ],
        actions: [
          { rank: 1, text: 'Keep plan B and check its prior authorization and coverage before every plan B visit', owner: 'Front desk lead', target: 'Plan B denial rate down to the clinic average of 12.4%', by: '31 Mar 2027', strength: 'strong',
            why: '480 of plan B’s 752 denials were prior authorization or coverage problems that can be checked before the visit.',
            proof: [ { figure: '312 + 168', where: 'Clearinghouse denial report (CSV) · FY2025 · plan B by reason code' }, { figure: '23.6%', where: 'Clearinghouse denial report (CSV) · 752 ÷ 3,180 plan B claims' } ] },
          { rank: 2, text: 'Take this evidence to plan B before the contract renews: denial rate, days to pay, write-offs', owner: 'Practice manager', target: 'Written proposal sent to plan B', by: '31 Jan 2027', strength: 'strong',
            why: 'Plan B pays $178.00 a visit but takes 52 days and wrote off $80,000; those are your negotiating points.',
            proof: [ { figure: '$80,000', where: 'Practice management adjustments report (Excel) · FY2025 · plan B' }, { figure: '52 days', where: 'Insurer payment files (835, Excel export) · FY2025 · plan B' } ] },
          { rank: 3, text: 'Escalate plan B claims older than 60 days to its provider representative every month', owner: 'Billing manager', target: 'Plan B days to pay down to 30', by: '30 Jun 2027', strength: 'moderate',
            why: 'Plan B takes 52 days to pay, against 16 for Medicare.',
            proof: [ { figure: '52 vs 16 days', where: 'Insurer payment files (835, Excel export) · FY2025 · by insurer' } ] },
          { rank: 4, text: 'Start a waitlist so you know whether freed slots would refill', owner: 'Scheduling coordinator', target: 'Monthly count of waitlisted patients', by: '31 Dec 2026', strength: 'weak',
            why: 'We cannot tell whether slots freed by dropping plan B would refill: 1,160 slots already went unbooked.',
            proof: [ { figure: '1,160', where: 'Scheduling system export (CSV) · 2025 · open slots' } ] }
        ],
        turnaround: 'If plan B denials fall to the clinic average, write-offs drop by about $38,085 a year (A). Dropping plan B instead loses about $333,748 a year (A) unless most freed slots refill.',
        verdict: 'Keep plan B. Decide again at renewal if its denials have not fallen.',
        only_if: [
          'Plan B’s denial rate falls toward 12.4% within two quarters',
          'Plan B does not cut its rates at renewal',
          'The waitlist shows whether freed slots would refill'
        ]
      },
      radar: [
        { headline: 'Medicare Advantage plans deny 15.5% of claims', figure: '812 denials; $52,600 written off', why: 'The second-worst denial rate, on 5,240 visits; the same front-desk checks would help.', proof: [ { figure: '812 of 5,240', where: 'Clearinghouse denial report (CSV) · FY2025 · Medicare Advantage' } ], next: 'Add Medicare Advantage prior authorization rules to the day-before checks.' },
        { headline: 'Credit line nearly used', figure: '$150,000 of $200,000 drawn', why: 'Forecast: at FY2025’s pace before borrowing, the remaining $50,000 lasts about 10 weeks (A); a contract fight with plan B could slow its payments further.', proof: [ { figure: '$150,000', where: 'Line of credit statement (PDF) · Dec 2025 · page 1' } ], next: 'Talk to the bank before the renewal talks start.' }
      ],
      solutions: ['sol_claims']
    }
  ],

  solutions: {
    sol_claims: {
      problem: 'One claim in eight is denied, and $214,000 of denied claims was written off in a year',
      tab: 'Claims denied and written off',
      name: 'Claim checker and follow-up assistant',
      kinds: ['software', 'ai_assistant', 'automation', 'connection'],
      why_it_keeps_happening: {
        text: 'Claims go out before anyone checks coverage and prior authorization, and denials come back weeks later to a pile nobody owns. Follow-up happens when staff find time, often on overtime.',
        proof: [ { figure: '1,576 of 3,212 denials', where: 'Clearinghouse denial report (CSV) · FY2025 · prior authorization and coverage reasons' }, { figure: '1,420 overtime hours', where: 'Payroll register (Excel) · FY2025 · billing department' } ]
      },
      cost_of_waiting: { text: 'Another 12 months like FY2025 writes off the same amount of denied claims.', figure: '$214,000', tag: 'D', basis: '12 months at the FY2025 level of denial write-offs' },
      without_software: [
        'Check coverage and prior authorization for every next-day appointment the afternoon before.',
        'Work the denial list every day, largest and oldest first.',
        'Review the top three denial reasons with the team every month.'
      ],
      what_it_does: [
        'Checks every claim before it is sent: active coverage, prior authorization on file, codes and modifiers, missing patient details.',
        'Checks claim status with insurers every day and lists only the claims that need a person.',
        'Drafts appeals for denied claims with the right records attached, for staff to review and send.',
        'A weekly note: denial rate by insurer and reason, money owed over 60 days, and what was recovered.'
      ],
      before: 'Before: a plan B denial for missing prior authorization arrives three weeks after the visit and waits in a pile.',
      after: 'After: the night before the visit, the checker flags that plan B needs prior authorization; the front desk gets it before the patient arrives.',
      strength: 'moderate',
      change_mind: 'If most denials turn out to be for reasons a check before sending cannot catch, such as medical necessity, fewer would be prevented. The denial codes in the billing export would show this within two months.',
      projection: {
        baseline: {
          denial_rate: { label: 'First-time denial rate (FY2025)', value: 12.4, display: '12.4%', tag: 'D' },
          writeoff: { label: 'Denied claims written off per year (FY2025)', value: 214000, display: '$214,000', tag: 'V' },
          rework_hours: { label: 'Billing hours a month reworking denials', value: 128, display: '128 hours', tag: 'A' },
          status_hours: { label: 'Billing hours a month checking claim status and coverage by phone or portal', value: 108, display: '108 hours', tag: 'A' },
          auto_share: { label: 'Share of status and coverage checks the system can do itself', value: 60, display: '60%', tag: 'A' },
          fte_hours: { label: 'Working hours in a month for one full-time person (US)', value: 160, display: '160 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Share of denials prevented', min: 10, max: 22, step: 2, default: 18, unit: '%',
            source: 'Case study: a Fresno community health network cut prior-authorization denials 22% and not-covered denials 18% with checks before sending (AHA Market Scan, 2024). Survey: 69% of providers using AI report fewer denials (Experian Health, 2025; the seller\'s own figures). Range capped at 22%, the largest cut in the measured case. See docs/80-industries/healthcare.md sources 6–8.' },
          { id: 'adoption', label: 'Share of claims run through the checker', min: 50, max: 100, step: 10, default: 90, unit: '%', source: 'Tivor estimate (A)' },
          { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months', source: 'Tivor engineering estimate (A): 8–10 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 12, adoption: 70, months: 4 },
          expected: { effect: 18, adoption: 90, months: 3 },
          ambitious: { effect: 22, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'First-time denial rate', before: 'b.denial_rate', after: 'b.denial_rate*(1-l.effect/100*l.adoption/100)', format: 'pct1' },
          { id: 'gain', label: 'Extra profit per year (fewer write-offs)', formula: 'b.writeoff*l.effect/100*l.adoption/100', format: 'money' },
          { id: 'revenue', label: 'Extra money collected per year', formula: 'b.writeoff*l.effect/100*l.adoption/100', format: 'money', note: 'The same as the profit gain: this is money already earned that is no longer written off.' },
          { id: 'hours', label: 'Staff hours freed per month', formula: '(b.rework_hours*l.effect/100 + b.status_hours*b.auto_share/100)*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'Denials prevented: 10%–22% (expected 18%).', source: 'AHA Center for Health Innovation Market Scan, 3 Ways AI Can Improve Revenue-Cycle Management, 2024: https://www.aha.org/aha-center-health-innovation-market-scan/2024-06-04-3-ways-ai-can-improve-revenue-cycle-management' },
          { text: 'Denials are rising across US providers; missing data, authorizations and registration errors are the top causes.', source: 'Healthcare Dive on Experian Health State of Claims 2024, 25 Sep 2024: https://www.healthcaredive.com/news/provider-claims-denials-increase-2024-experian-health-study/727999/ (the seller\'s own figures)' },
          { text: 'Write-offs fall in proportion to denials prevented. Faster payment also frees cash once; that is not counted here.', source: 'Tivor assumption (A)' },
          { text: 'Billing hours on rework (128) and status checks (108) a month are estimates; timesheets do not split them.', source: 'Billing manager estimate (A)' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 22000, cost_high: 34000,
        cost_display: '$22,000–$34,000 (sample estimate [est])', running_monthly: 700, running_display: '$700 a month (hosting, AI use, clearinghouse fees) [est]', weeks: '8–10 weeks',
        includes: ['Connection to your practice management system and clearinghouse', 'Pre-send claim checks', 'Daily status checks and work list', 'Appeal drafts for staff approval', 'Weekly denial note'] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    },

    sol_schedule: {
      problem: 'One booked patient in nine does not come, and late cancellations are rarely refilled',
      tab: 'Booked slots left empty',
      name: 'Smart reminders and waitlist refill',
      kinds: ['automation', 'ai_assistant', 'connection'],
      why_it_keeps_happening: {
        text: 'Reminders are one-way calls the day before. Patients who cannot come have no easy way to say so, and nobody has time to call a waitlist when a slot frees up.',
        proof: [ { figure: '3,340 no-shows', where: 'Scheduling system export (CSV) · appointments 2025 · status = no-show' }, { figure: '1,020 late cancels not refilled', where: 'Scheduling system export (CSV) · appointments 2025 · status = late cancel' } ]
      },
      cost_of_waiting: { text: 'Another year of no-shows at this rate leaves this much visit margin unearned (an upper limit: some patients rebook later).', figure: '$467,099', tag: 'D', basis: '3,340 no-shows × $139.85 (net revenue per visit $148.50 − supplies $8.65), FY2025' },
      without_software: [
        'Call patients with a history of no-shows two days ahead.',
        'Keep a waitlist at the front desk and call it whenever a slot frees up.',
        'Book Friday 4–6 p.m. only for patients who have confirmed.'
      ],
      what_it_does: [
        'Two-way text reminders 3 days and 1 day before: patients confirm, cancel or rebook with one reply.',
        'Flags appointments likely to be missed, from past patterns, so staff can call those patients.',
        'Offers freed slots to a same-week waitlist automatically and books the first to reply.',
        'Works inside your scheduling system, so nothing is typed twice.'
      ],
      before: 'Before: a patient who cannot come on Friday at 4:30 p.m. simply does not show, and the slot is lost.',
      after: 'After: on Wednesday the patient replies “cancel” to a text; the slot goes to the waitlist and is booked within an hour.',
      strength: 'strong',
      change_mind: 'If the patients who miss visits mostly do not read texts, reminders would help less. Then calls to the patients most likely to miss matter more.',
      projection: {
        baseline: {
          noshow_rate: { label: 'No-show rate (FY2025)', value: 10.8, display: '10.8%', tag: 'D' },
          booked: { label: 'Visits seen plus no-shows (FY2025)', value: 30940, display: '30,940', tag: 'V' },
          rev_visit: { label: 'Net revenue per visit (FY2025)', value: 148.50, display: '$148.50', tag: 'D' },
          margin_visit: { label: 'Net revenue per visit less supplies (FY2025)', value: 139.85, display: '$139.85', tag: 'D' },
          fill_share: { label: 'Share of saved no-shows that become extra visits (the rest would have rebooked)', value: 50, display: '50%', tag: 'A' },
          reminder_hours: { label: 'Front desk hours a month on reminder calls', value: 96, display: '96 hours', tag: 'A' },
          auto_share: { label: 'Share of reminder work the system does', value: 80, display: '80%', tag: 'A' },
          fte_hours: { label: 'Working hours in a month for one full-time person (US)', value: 160, display: '160 hours', tag: 'A' }
        },
        levers: [
          { id: 'effect', label: 'Cut in no-show rate', min: 1, max: 4, step: 0.5, default: 2.5, unit: 'pts',
            source: 'Trial in a large health system: best reminder wording cut no-shows from 21.1% to 14.2% (Berliner Senderey et al., PLoS One, 2020). Review: reminders raise attendance about 11% over usual care (Al-Turbag et al., 2026). MGMA: single-specialty no-show rate 5% in 2022. See docs/80-industries/healthcare.md sources 9–12.' },
          { id: 'adoption', label: 'Share of appointments covered', min: 50, max: 100, step: 10, default: 90, unit: '%', source: 'Tivor estimate (A)' },
          { id: 'months', label: 'Months to go live', min: 2, max: 5, step: 1, default: 2, unit: 'months', source: 'Tivor engineering estimate (A): 5–7 weeks to go live, so 2 months. The slider cannot go faster than the quickest build.' }
        ],
        scenarios: {
          cautious: { effect: 1.5, adoption: 70, months: 3 },
          expected: { effect: 2.5, adoption: 90, months: 2 },
          ambitious: { effect: 3.5, adoption: 100, months: 2 }
        },
        outputs: [
          { id: 'problem', label: 'No-show rate', before: 'b.noshow_rate', after: 'b.noshow_rate - l.effect*l.adoption/100', format: 'pct1' },
          { id: 'revenue', label: 'Revenue effect per year', formula: 'b.booked*l.effect/100*l.adoption/100*b.fill_share/100*b.rev_visit', format: 'money' },
          { id: 'gain', label: 'Extra profit per year (extra visits less supplies)', formula: 'b.booked*l.effect/100*l.adoption/100*b.fill_share/100*b.margin_visit', format: 'money' },
          { id: 'hours', label: 'Staff hours freed per month', formula: 'b.reminder_hours*b.auto_share/100*l.adoption/100', format: 'hours' },
          { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
          { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months', note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
        ],
        curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
        assumptions: [
          { text: 'No-show cut of 1–4 points (expected 2.5), below the 6.9-point fall seen with the best wording in a large trial.', source: 'Berliner Senderey et al., PLoS One, 2020: https://pmc.ncbi.nlm.nih.gov/articles/PMC7310733/' },
          { text: 'Reminders help, but the size of the effect varies by setting.', source: 'Al-Turbag et al., systematic review and meta-analysis, 2026: https://jhmhp.amegroups.org/article/view/10215/html' },
          { text: 'Practices credit frequent digital and two-way reminders for stable or falling no-shows.', source: 'MGMA Stat, Patient no-shows in 2025, 12 Aug 2025: https://mgma.com/mgma-stat/patient-no-shows-in-2025' },
          { text: 'Half of saved no-shows become extra visits; providers are salaried, so extra visits add no provider cost (A).', source: 'Tivor assumption (A)' }
        ],
        note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
      },
      build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026', cost_low: 14000, cost_high: 22000,
        cost_display: '$14,000–$22,000 (sample estimate [est])', running_monthly: 450, running_display: '$450 a month (texts, hosting, AI use) [est]', weeks: '5–7 weeks',
        includes: ['Connection to your scheduling system', 'Two-way text reminders', 'Likely no-show flags for staff calls', 'Automatic waitlist offers', 'Monthly no-show note'] },
      fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
      cta: 'Request a quote'
    }
  },

  caveats: [
    'Sample data for design only. All names and figures are made up; no patient information is shown.',
    'Net revenue = charges − contracted insurer discounts. It is shown before denial and bad-debt write-offs.',
    'Days in A/R uses net revenue for the year ÷ 365. Monthly values use the last 12 months.',
    'Operating profit is before owner pay-outs and loan repayments.',
    'The plan B table uses assumptions (A): 25% of plan B patients stay, freed slots are not refilled, 30 minutes of billing time per denial at $27 an hour.',
    'The benchmark line in the days-in-A/R chart is a published benchmark for physician groups, not a rule for your clinic.',
    'Not an audit.'
  ],

  research: { sources: [
    { title: 'Is your revenue cycle actually healthy? (ADSC, Mar 2026, citing MGMA and HFMA benchmarks)', url: 'https://www.adsc.com/blog/is-your-revenue-cycle-actually-healthy-the-numbers-that-matter-in-2026' },
    { title: 'Experian Health State of Claims 2024 (Healthcare Dive, Sep 2024)', url: 'https://www.healthcaredive.com/news/provider-claims-denials-increase-2024-experian-health-study/727999/' },
    { title: 'AHA Market Scan: 3 Ways AI Can Improve Revenue-Cycle Management (2024)', url: 'https://www.aha.org/aha-center-health-innovation-market-scan/2024-06-04-3-ways-ai-can-improve-revenue-cycle-management' },
    { title: 'AAFP: 2025 Medicare physician fee schedule final rule (Nov 2024)', url: 'https://www.aafp.org/pubs/fpm/blogs/gettingpaid/entry/2025-mpfs-rule.html' },
    { title: 'MGMA Stat: accurately predicting no-shows (Feb 2024)', url: 'https://www.mgma.com/mgma-stat/accurately-predicting-no-shows-with-advanced-analytics-to-address-patient-access' },
    { title: 'Berliner Senderey et al., PLoS One (2020): A/B testing of reminder messages', url: 'https://pmc.ncbi.nlm.nih.gov/articles/PMC7310733/' },
    { title: 'CDC Vaccine Storage and Handling Toolkit', url: 'https://www.cdc.gov/vaccines/hcp/storage-handling/index.html' }
  ] }
});
