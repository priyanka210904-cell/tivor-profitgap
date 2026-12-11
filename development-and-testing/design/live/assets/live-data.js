/* ==========================================================================
   Tivor Live: sample data for the HTML mockups (design/live/).
   SAMPLE DATA ONLY. Every company, person and figure is made up.
   Two sample sites:
     us = Sample Precision Parts Inc. (US mid-market manufacturer, $)
          same client as design/dashboards/specs/manufacturing.js
     in = Sample Distributors LLP (Indian distributor, ₹, lakh grouping)
          same client as design/dashboards/specs/wholesale.js
   In production every figure below is a display string made by code
   (pg.core.format) from proved records. The browser never formats money.
   Text in this file is written in plain words (05-UI §3.2).
   ========================================================================== */
window.LVD = {

  /* ======================================================================
     US: Sample Precision Parts Inc.
     ====================================================================== */
  us: {
    id: 'us',
    name: 'Sample Precision Parts Inc.',
    short: 'Precision Parts',
    country: 'US',
    flagLabel: 'United States',
    currency: 'USD',
    asOf: '2 Oct 2026, 06:40 CT',
    asOfShort: '06:40 CT',
    today: 'Thu 2 Oct 2026',
    trust: 'look',
    trustWhy: 'One update from the job system was held back last night. Its figures are as of 1 Oct, 12:00. Everything else is fully checked.',
    pack: { id: 'manufacturing', label: 'Manufacturing & engineering', spec: 'manufacturing' },
    dashboardBase: '../dashboards/dashboard.html?i=manufacturing',
    me: { name: 'Dana Ortiz', initials: 'DO', title: 'Finance manager', roles: ['Site admin', 'Approver'], flags: ['Personal data'], noFlag: 'Payroll' },

    counts: { alertsOpen: 4, alertsNewToday: 3, heldBack: 2, actionsWaiting: 5 },

    /* ---------------- Briefing ---------------- */
    briefing: {
      greeting: 'Good morning, Dana.',
      summary: 'Five things today. One needs you now: three payment reminders are ready to approve.',
      monthNote: 'September is not closed in QuickBooks yet, so September figures may still move.',
      items: [
        { kind: 'Needs you', glyph: '!', headline: 'Invoices more than 60 days late rose to', fig: '$712,400', tag: 'D',
          why: 'Up $114,300 since 1 Sep. Three customers owe $601,200 of it, and the cash forecast depends on them paying.',
          proof: [ { fig: '$712,400', where: 'QuickBooks · aged receivables · 2 Oct, 06:10' }, { fig: '$598,100', where: 'Same report · 1 Sep, 06:10' } ],
          next: 'Approve the 3 payment reminder drafts', who: 'Dana Ortiz', link: 'actions.html', linkText: 'Open Actions' },
        { kind: 'Forecast', glyph: '~', headline: 'Forecast: cash may go below your floor of', fig: '$250,000', tag: 'A', figTail: 'between the week of 9 Nov and the week of 16 Nov ($19,000 to $108,000 below it; likely: in 25 of 26 tests on your past records).',
          why: 'Two loan payments of $40,500 and payroll fall in that window while three large invoices are still unpaid. Tested on your own past: 6 weeks ahead, the range held the real figure 23 times out of 26.',
          assumptions: [ 'Customers keep paying as they did in the last 90 days.', 'Payroll and loan payments on their usual dates.', 'No new borrowing.' ],
          proof: [ { fig: '$842,300', where: 'Bank balance · statement upload · 1 Oct (both versions agree)' }, { fig: '$40,500', where: 'Loan schedule · monthly payment' } ],
          next: 'Agree payment dates with Lakeview Pumps and Brightwater this week', who: 'Dana Ortiz', link: 'alerts.html', linkText: 'Open Alerts' },
        { kind: 'Held back', glyph: '⊘', headline: 'Last night’s update from the job system was held back:', fig: '$1,284', tag: 'D', figTail: 'missing on 2 orders.',
          why: 'On orders 5530 and 5534 the order lines add to $1,284 less than the order totals. We kept yesterday’s checked figures on screen.',
          proof: [ { fig: '$1,284', where: 'Job system · orders 5530 and 5534 · update of 1 Oct, 18:00' } ],
          next: 'Ask your job-system admin to re-save orders 5530 and 5534', who: 'Lena Brooks', link: 'sources.html', linkText: 'Open Sources' },
        { kind: 'Plan', glyph: '↓', headline: '5-axis cell: evening-shift stops took', fig: '186 hours', tag: 'D', figTail: 'in September. Target: 123.',
          why: 'This plan action has slipped two months running. A suggested next step is waiting in Plan.',
          proof: [ { fig: '186 hours', where: 'Job system · machine stop log · September' }, { fig: '123 hours', where: 'Plan target · day-shift level, from the April playbook' } ],
          next: 'Read the suggested next step for this action', who: 'Lena Brooks', link: 'plan.html', linkText: 'Open Plan',
          extra: { text: 'These stops have come back for 11 weeks. Solutions has a way to fix this for good, confirmed by Tivor engineering on 1 Oct.', link: 'solutions.html', linkText: 'Read it in Solutions' } },
        { kind: 'What changed', glyph: '↑', headline: 'September gross margin:', fig: '21.8%', tag: 'D', figTail: 'up 1.2 points on August.',
          why: 'New manifold prices applied to 14 of 19 repeat orders. Material cost per part did not change.',
          proof: [ { fig: '21.8%', where: 'Locked measure “gross margin” · September (month not closed)' }, { fig: '14 of 19', where: 'Job system · repeat orders with new prices' } ],
          next: 'Ask why margin moved, if you want the detail', who: 'You', link: 'ask.html?q=q1', linkText: 'Ask about it' }
      ],
      followups: [
        { text: '90-day check of the April playbook', due: 'Due 15 Oct', link: 'plan.html' },
        { text: 'Re-check with new data when September closes in QuickBooks', due: 'When September closes', link: 'plan.html' }
      ],
      whatsComing: [
        { text: 'Cash may go below your floor of $250,000 between the week of 9 Nov and the week of 16 Nov (forecast).', sub: 'Likely: in 25 of 26 tests on your past records. 4 weeks left. Nearest action: agree payment dates with Lakeview Pumps and Brightwater.' },
        { text: 'Lakeview Pumps may pay later than 60 days by December (forecast).', sub: 'Possible: in 14 of 26 tests. 9 weeks left. Nearest action: a payment-date plan for the open invoices.' } ],
      review: { text: 'September review pack (refreshed dashboard, forecast and plan)', due: 'Ready 2 working days after September closes' }
    },

    /* ---------------- Alerts ---------------- */
    alerts: {
      noise: '3 new today, 2 more held back. Limit: 3 new a day; urgent ones always show.',
      open: [
        { id: 'a1', urgent: true, kind: 'Update held back', glyph: '⊘',
          headline: 'Job-system update held back: order lines short by', fig: '$1,284', tag: 'D',
          why: 'Orders 5530 and 5534 do not add up. Figures from the job system stay as of 1 Oct, 12:00 until this is fixed.',
          proof: [ { fig: '$1,284', where: 'Job system · orders 5530 and 5534 · update of 1 Oct, 18:00' }, { fig: '2 orders', where: 'Check: order lines must add to the order total' } ],
          next: 'Ask your job-system admin to re-save the two orders', owner: 'Lena Brooks, Plant manager', since: 'Since 1 Oct, 18:05', rule: 'Every update must pass the money checks', draft: null, link: 'sources.html' },
        { id: 'a2', kind: 'Money owed', glyph: '!',
          headline: 'Invoices more than 60 days late rose to', fig: '$712,400', tag: 'D',
          why: 'Three customers owe $601,200 of it. The cash forecast depends on them paying in October.',
          proof: [ { fig: '$712,400', where: 'QuickBooks · aged receivables · 2 Oct, 06:10' }, { fig: '$601,200', where: 'Lakeview Pumps $388,100 · Brightwater Pumps $139,400 · Kestrel Ag $73,700' } ],
          next: 'Approve the payment reminder drafts, then call each customer', owner: 'Dana Ortiz, Finance manager', since: 'New today', rule: 'Invoices over 60 days above $500,000', draft: { type: 'Payment reminder', note: '3 drafts are already waiting in Actions.' } },
        { id: 'a3', kind: 'Forecast', glyph: '~', forecast: true,
          headline: 'Forecast: cash may go below your floor of', fig: '$250,000', tag: 'A', figTail: 'between the week of 9 Nov and the week of 16 Nov ($19,000 to $108,000 below it; likely: in 25 of 26 tests on your past records)',
          why: 'Two loan payments and payroll fall in that window. Tested on your own past: 6 weeks ahead, the range held the real figure 23 times out of 26.',
          assumptions: [ 'Customers keep paying as they did in the last 90 days.', 'Payroll and loan payments on their usual dates.', 'No new borrowing.' ],
          proof: [ { fig: '$842,300', where: 'Bank balance · statement upload · 1 Oct' }, { fig: '$40,500', where: 'Loan schedule · payments on 15 Oct and 15 Nov' }, { fig: '$1,190,000', where: 'Payroll calendar · October and November' } ],
          next: 'Agree payment dates with the three customers above', owner: 'Dana Ortiz, Finance manager', since: 'New today', rule: 'Cash forecast below the floor within 8 weeks', draft: null },
        { id: 'a4', kind: 'Machine time', glyph: '↓', repeat: 'Seen 4 times in 30 days (merged into one)',
          headline: '5-axis cell: evening-shift stops took', fig: '186 hours', tag: 'D', figTail: 'in September',
          why: 'The target is 123 hours, the day-shift level. Lost hours push work into weekend overtime.',
          proof: [ { fig: '186 hours', where: 'Job system · machine stop log · September' }, { fig: '41%', where: 'Share of stop hours logged as “fixture change”' } ],
          next: 'Look at the suggested next step in Plan', owner: 'Lena Brooks, Plant manager', since: 'New today', rule: 'Evening stop hours above the plan target', draft: { type: 'To-do for a person', note: 'Draft a to-do for Lena to review fixture changes.' }, link: 'plan.html' }
      ],
      heldBack: [
        { headline: 'Overtime hours in September: 812, up 12% on August', fig: '812 hours', tag: 'D' },
        { headline: 'Aluminium bar price up 3.4% on the latest supplier bill', fig: '3.4%', tag: 'D' }
      ],
      snoozed: [ { headline: 'Customer Lakeview Pumps is 31.0% of sales', fig: '31.0%', tag: 'D', until: 'Snoozed until 1 Nov by Dana Ortiz', reason: 'Talking to them about a 12-month plan.' } ],
      closed: [
        { headline: 'Half-finished work older than 8 weeks: $142,800', reason: 'Done', by: 'Lena Brooks', when: '29 Sep' },
        { headline: 'Raw material stock above $812,000', reason: 'Done', by: 'Tom Haas', when: '30 Sep' },
        { headline: 'Bank statement for August not sent', reason: 'Done', by: 'Dana Ortiz', when: '2 Sep' },
        { headline: 'Office supplies spend up 22%', reason: 'Not useful', by: 'Dana Ortiz', when: '28 Sep' }
      ]
    },

    /* ---------------- Actions ---------------- */
    actions: {
      threshold: '$25,000',
      drafts: [
        { id: 'd1', type: 'Payment reminder (draft for you to send)', effect: 'internal', thing: 'Invoice 24817 · Lakeview Pumps Inc.', obj: 'inv-24817',
          lines: [ ['Invoice amount', '$214,600', 'V'], ['Days late', '64 days', 'D'], ['Customer owes in total', '$934,000', 'D'] ],
          why: 'The oldest unpaid invoice of the customer that owes the most. No reminder was sent in the last 7 days.',
          proof: [ { fig: '$214,600', where: 'QuickBooks · invoice 24817 · due 30 Jul' }, { fig: '64 days', where: 'Worked out by code from the due date' } ],
          happens: 'Nothing is sent. You get the text to copy into your own email. We record that you approved it.',
          drafted: 'AI helper (operator) · today 06:31', expires: 'Expires 9 Oct', stepUp: false, second: false },
        { id: 'd2', type: 'Payment reminder (draft for you to send)', effect: 'internal', thing: 'Invoice 24790 · Brightwater Pumps', obj: 'inv-24790',
          lines: [ ['Invoice amount', '$139,400', 'V'], ['Days late', '71 days', 'D'] ],
          why: 'Second-largest amount more than 60 days late. The customer usually pays within a week of a reminder.',
          proof: [ { fig: '$139,400', where: 'QuickBooks · invoice 24790 · due 23 Jul' }, { fig: '5 of 6', where: 'Past reminders paid within 7 days (payment history)' } ],
          happens: 'Nothing is sent. You get the text to copy into your own email.',
          drafted: 'AI helper (operator) · today 06:31', expires: 'Expires 9 Oct', stepUp: false, second: false },
        { id: 'd3', type: 'Payment reminder (draft for you to send)', effect: 'internal', thing: 'Invoice 24852 · Kestrel Ag Equipment', obj: 'inv-24852',
          lines: [ ['Invoice amount', '$73,700', 'V'], ['Days late', '61 days', 'D'] ],
          why: 'Just crossed 60 days. A polite reminder now usually avoids a harder call later.',
          proof: [ { fig: '$73,700', where: 'QuickBooks · invoice 24852 · due 2 Aug' } ],
          happens: 'Nothing is sent. You get the text to copy into your own email.',
          drafted: 'AI helper (operator) · today 06:32', expires: 'Expires 9 Oct', stepUp: false, second: false },
        { id: 'd4', type: 'Draft invoice from a shipped order', effect: 'file', thing: 'Order 5512 · Lakeview Pumps Inc. · shipped 30 Sep', obj: 'ord-5512',
          lines: [ ['Order value', '$48,950', 'V'], ['Shipped, not invoiced for', '2 days', 'D'] ],
          why: 'The order shipped on 30 Sep and has no invoice yet. Invoicing today moves the due date 2 days earlier.',
          proof: [ { fig: '$48,950', where: 'Job system · order 5512 · shipped 30 Sep' }, { fig: 'No invoice', where: 'QuickBooks · no invoice found for order 5512' } ],
          happens: 'Makes a file your accountant loads into QuickBooks and posts there. QuickBooks has no draft state we have tested yet, so nothing is written to it directly.',
          drafted: 'AI helper (operator) · today 06:33', expires: 'Expires 9 Oct', stepUp: true, second: false },
        { id: 'd5', type: 'Draft purchase order', effect: 'file', thing: 'Aluminium bar 6061 · Midwest Metals Supply', obj: 'prod-al6061',
          lines: [ ['Order value', '$31,780', 'D'], ['Days of stock left', '6 days', 'D'], ['Your minimum', '15 days', 'V'] ],
          why: 'Stock covers 6 days of planned jobs, below your minimum of 15. This supplier had the best on-time record last quarter.',
          proof: [ { fig: '6 days', where: 'Job system · stock and planned jobs · 1 Oct, 12:00' }, { fig: '$31,780', where: 'Supplier price list (12 Sep) × quantity to reach 30 days' } ],
          happens: 'Makes a purchase order file for Tom Haas to place. Over $25,000, so a second, different approver must also approve.',
          drafted: 'AI helper (operator) · yesterday 18:12', expires: 'Expires 8 Oct', stepUp: true, second: true, firstApprover: null }
      ],
      history: [
        { what: 'Payment reminder · invoice 24711 · Kestrel Ag Equipment', result: 'Approved by Dana Ortiz', detail: 'Text copied on 29 Sep. Paid on 1 Oct ($52,300).', when: '29 Sep' },
        { what: 'Draft invoice · order 5497 · Brightwater Pumps · $61,200', result: 'Approved by Dana Ortiz and loaded', detail: 'Your accountant loaded the file; QuickBooks shows invoice 24869.', when: '25 Sep' },
        { what: 'Draft purchase order · tool steel · $18,400', result: 'Declined by Tom Haas', detail: 'Reason: buying from a second supplier this month.', when: '24 Sep' },
        { what: 'To-do for Ray Chen · call Kestrel Ag about invoice 24711', result: 'Expired', detail: 'Nobody approved it within 7 days.', when: '19 Sep' }
      ]
    },

    /* ---------------- Plan ---------------- */
    plan: {
      from: 'From the playbook delivered on 2 Apr 2026 (FY2025 numbers), plus steps you accepted since.',
      summary: { onTrack: 3, slipping: 3, done: 1, marked: 1 },
      items: [
        { id: 'p1', text: 'Re-quote hydraulic manifolds and mounting brackets at actual cost plus margin', owner: 'Ray Chen, Sales manager', target: 'Manifold price above $148.20 and bracket price above $9.60 per part', by: '30 Nov 2026', strength: 'strong', state: 'on_track',
          progress: { label: 'Average manifold price on new orders', now: '$151.40', tag: 'D', target: '$148.20', pct: 100, note: 'Brackets: $9.10 so far, still below $9.60.' } },
        { id: 'p2', text: 'Put a maintenance technician on the evening shift and fix the top stop reasons on the 5-axis cell', owner: 'Lena Brooks, Plant manager', target: '5-axis machine effectiveness from 47.2% back to 66.0%', by: '31 Mar 2027', strength: 'strong', state: 'slipping',
          progress: { label: '5-axis machine effectiveness, September', now: '52.9%', tag: 'D', target: '66.0%', pct: 30, note: 'August 54.1%, September 52.9%: down two months running.' }, advice: true,
          why: [ ['Why this keeps happening', 'The same few stop reasons come back each week, and nobody sees them until the month-end report.'], ['What waiting costs', 'Every month at this level is another month of lost machine time and weekend overtime (see the progress line above).'], ['What you can do without software', 'Keep the evening technician, and review the top three stop reasons at each shift handover.'] ] },
        { id: 'p3', text: 'Start a daily scrap review, with first-part inspection signed off before each run', owner: 'Ana Silva, Quality lead', target: 'Scrap and rework back to 2.4% of sales', by: '30 Jun 2027', strength: 'moderate', state: 'on_track',
          progress: { label: 'Scrap and rework, September', now: '3.1%', tag: 'D', target: '2.4%', pct: 50, note: 'From 3.8% in FY2025. The inspection app has run since 1 Jun.' } },
        { id: 'p4', text: 'Finish, rework or scrap every half-finished job older than 8 weeks', owner: 'Lena Brooks, Plant manager', target: 'Clear the $147,000 of old half-finished work', by: '15 Dec 2026', strength: 'strong', state: 'on_track',
          progress: { label: 'Old half-finished work left', now: '$61,300', tag: 'D', target: '$0', pct: 58, note: '$85,700 cleared since April.' } },
        { id: 'p5', text: 'Call the three biggest customers about every invoice over 60 days and agree a payment date', owner: 'Dana Ortiz, Finance manager', target: 'Collect the $653,500 that was over 60 days', by: '31 Jan 2027', strength: 'strong', state: 'slipping',
          progress: { label: 'Collected of the original $653,500', now: '$402,000', tag: 'D', target: '$653,500', pct: 62, note: 'New invoices crossed 60 days, so the total over 60 days is now $712,400.' } },
        { id: 'p6', text: 'Allow weekend overtime only for confirmed late orders', owner: 'Mia Grant, Operations manager', target: 'Overtime back toward the FY2024 level of 5,510 hours a year', by: '31 Mar 2027', strength: 'weak', state: 'slipping',
          progress: { label: 'Overtime, last 12 months', now: '9,240 hours', tag: 'D', target: '5,510 hours', pct: 30, note: 'Down from 10,850 in FY2025, but slower than planned.' } },
        { id: 'p7', text: 'Set a maximum stock level for each bar size and stop buying above it', owner: 'Tom Haas, Purchasing lead', target: 'Raw material back to $812,000', by: '31 Mar 2027', strength: 'moderate', state: 'done',
          progress: { label: 'Raw material at 30 Sep', now: '$798,400', tag: 'D', target: '$812,000', pct: 100, note: 'Done, and the numbers confirm it.' } },
        { id: 'p8', text: 'Ask the main bar-stock suppliers for longer payment terms', owner: 'Dana Ortiz, Finance manager', target: 'Days we take to pay suppliers back to 36', by: '31 Mar 2027', strength: 'weak', state: 'marked',
          progress: { label: 'Days we take to pay suppliers, September', now: '33 days', tag: 'D', target: '36 days', pct: 70, note: 'Marked done by Dana Ortiz on 22 Sep. The numbers do not show it yet.' } }
      ],
      advice: {
        on: 'p2',
        title: 'Add a second set of quick-change fixtures to the 5-axis cell this month',
        strength: 'moderate',
        options: [
          { k: 'A', text: 'Keep the current plan: technician on the evening shift only', effect: 'No extra cost. Stops have not come down in two months.' },
          { k: 'B', text: 'Add a second set of quick-change fixtures', effect: 'About $18,500 once (supplier quote). Code works out 60 to 75 fewer stop hours a month if changes take half as long.' },
          { k: 'C', text: 'Move fixture changes to the day shift', effect: 'No extra cost. Day-shift capacity is 94% booked, so jobs would wait.' }
        ],
        pick: 'B',
        why: 'Fixture changes are 41% of the evening stop hours, and the technician alone has not brought stops down in two months.',
        proof: [ { fig: '41%', where: 'Job system · stop log · September · reason “fixture change”' }, { fig: '54.1% → 52.9%', where: '5-axis machine effectiveness · August to September' }, { fig: '$18,500', where: 'Supplier quote Q-2291 (uploaded 24 Sep)' } ],
        mind: 'If the technician’s first full month (October) cuts evening stops below 140 hours, option A is enough.',
        helper: 'Suggested by the AI helper that keeps the plan moving (advisor) on 1 Oct'
      },
      followups: [
        { text: '90-day check of the April playbook: are the actions moving the numbers?', due: '15 Oct 2026', kind: '90 days' },
        { text: 'Re-check the plan with September figures once September closes', due: 'When September closes', kind: 'New data' },
        { text: 'Machine purchase decision: decide again with six months of tracked stops', due: '30 Jun 2027', kind: 'Action date' }
      ]
    },

    /* ---------------- Solutions ---------------- */
    solutions: {
      newSpecId: 'sol_machine_watch',
      newVisibleSince: '14 Jul 2026',
      newDays: '80 days',
      newManual: 'Plan action “Put a maintenance technician on the evening shift” (slipping)',
      live: {
        name: 'First-part inspection app with scrap reasons',
        kinds: ['Software', 'AI assistant'],
        problem: 'Scrap and rework cost 3.8% of sales in FY2025, and nobody saw which line and which job caused it until month end.',
        golive: '1 Jun 2026',
        built: 'Built by Tivor in 6 weeks, from the April playbook (section 12)',
        scenario: 'Expected',
        cards: [
          { label: 'Scrap and rework, % of sales', projected: '2.9%', measured: '3.1%', tag: 'D', note: 'Before go-live: 3.8%' },
          { label: 'Extra profit so far (Jun to Sep)', projected: '$40,800', measured: '$31,200', tag: 'D', note: 'Projected for the same 4 months' },
          { label: 'Inspector hours freed per month', projected: '60 hours', measured: 'Not measurable from these records', tag: null, note: 'Timesheets do not record inspection separately' }
        ],
        months: ['Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar', 'Apr', 'May'],
        projectedPct: [3.6, 3.4, 3.2, 3.0, 2.9, 2.9, 2.9, 2.9, 2.9, 2.9, 2.9, 2.9],
        measuredPct: [3.7, 3.5, 3.3, 3.1, null, null, null, null, null, null, null, null],
        baselinePct: 3.8
      }
    },

    /* ---------------- Sources ---------------- */
    sources: {
      top: { title: 'Last night’s job-system update was held back', text: 'On orders 5530 and 5534 the order lines add to $1,284 less than the order totals.' },
      list: [
        { id: 's1', name: 'QuickBooks Online', what: 'Your books: invoices, bills, payments, ledger', status: 'ok', statusWord: 'Connected', last: 'Today 06:10 (on every change, full re-read nightly at 02:00)', trust: 'full',
          checks: [ ['Totals add up', true, 'Every report total equals the sum of its lines.'], ['Read twice, and both readings agree', true, 'The trial balance matches the sum of the ledger lines.'], ['Two versions match', true, 'Your accountant’s monthly report export matches what we read.'], ['A separate check, done a different way, found no problems', true, 'Checked again on a daily sample.'] ] },
        { id: 's2', name: 'Bank statements (operating account)', what: 'Sent each month as PDF and CSV', status: 'ok', statusWord: 'Connected by upload', last: '1 Oct (September statement)', trust: 'full',
          checks: [ ['Totals add up', true, 'Opening + money in − money out = closing, every month.'], ['Read twice, and both readings agree', true, 'Two separate readings of each statement agree.'], ['Two versions match', true, 'The PDF and the CSV match line by line.'], ['A separate check, done a different way, found no problems', true, 'Checked against the page images.'] ],
          note: 'Bank feeds are not offered at Live sites yet. Statements by upload work today.' },
        { id: 's3', name: 'Job and shop-floor system', what: 'Orders, jobs, machine stops, stock (read-only)', status: 'look', statusWord: 'Connected · update held back', last: 'Last good: 1 Oct, 12:00 · held back: 1 Oct, 18:00', trust: 'look',
          checks: [ ['Totals add up', false, 'Orders 5530 and 5534: lines add to $1,284 less than the order totals.'], ['Read twice, and both readings agree', true, 'Both readings agree on what the system holds.'], ['Two versions match', null, 'Only one version of these records exists.'], ['A separate check, done a different way, found no problems', null, 'Waits until the totals add up.'] ] },
        { id: 's4', name: 'Payroll export', what: 'Monthly file from your payroll provider', status: 'ok', statusWord: 'Connected by upload', last: '30 Sep (September payroll)', trust: 'single', restricted: true,
          checks: [ ['Totals add up', true, 'Gross pay = net pay + taxes + deductions.'], ['Read twice, and both readings agree', true, 'Two separate readings agree.'], ['Two versions match', null, 'Only one version sent.'], ['A separate check, done a different way, found no problems', true, 'Checked against the page images.'] ] }
      ],
      issue: {
        title: 'Orders 5530 and 5534 do not add up',
        options: [
          { k: 'A', text: 'Fetch it again: ask the job-system admin to re-save the two orders, then read this update again', effect: 'Job-system figures stay as of 1 Oct, 12:00 until then. Later job-system updates wait behind this one.' },
          { k: 'B', text: 'Leave this update out, with a reason', effect: 'Nothing from this update is used. The next update is checked on its own. Your reason is listed in the activity log.' },
          { k: 'C', text: 'Mark these two orders “Couldn’t verify” and let the rest of the update through', effect: '$1,284 of order value is shown as unchecked. A person must choose this; it is listed in the activity log.' }
        ],
        pick: 'A',
        why: 'The same thing happened on 12 Aug and a re-save fixed it. Nothing else in the update failed.',
        proof: [ { fig: '$1,284', where: 'Orders 5530 and 5534 · lines vs total' }, { fig: '12 Aug', where: 'Same problem on order 5401, fixed by a re-save' } ],
        mind: 'If the re-saved orders still do not add up, send an export of the two orders as a second version; if that fails too, option C.'
      },
      uploads: [
        { name: 'Bank statement Sep 2026.pdf', pair: 'Bank statement Sep 2026.csv', when: '1 Oct', result: 'Both versions match' },
        { name: 'Payroll Sep 2026.xlsx', pair: null, when: '30 Sep', result: 'Checked: one source' },
        { name: 'Supplier quote Q-2291.pdf', pair: null, when: '24 Sep', result: 'Stored as a document (no figures used)' }
      ]
    },

    /* ---------------- Explore (business map) ---------------- */
    map: {
      version: 'Map version 3 · confirmed by Dana Ortiz on 2 Jun 2026 (added inspection records)',
      tieouts: [
        ['Invoices for each month add up to the sales in your books', true],
        ['Open invoices add up to what customers owe', true],
        ['Payments add up to the movement on each bank account', true],
        ['Loan balances add up to the loan accounts in your books', true]
      ],
      unmapped: 'Money records not placed on the map: 0',
      kinds: [
        { id: 'customer', label: 'Customers', n: '142' }, { id: 'order', label: 'Orders', n: '3,918' }, { id: 'invoice', label: 'Invoices', n: '4,206' },
        { id: 'product', label: 'Products', n: '1,284' }, { id: 'shipment', label: 'Shipments', n: '3,640' }, { id: 'payment', label: 'Payments', n: '5,112' },
        { id: 'supplier', label: 'Suppliers', n: '96' }, { id: 'staff', label: 'Staff', n: '118' }, { id: 'machine', label: 'Machines', n: '38' },
        { id: 'loan', label: 'Loans', n: '3' }, { id: 'bank', label: 'Bank accounts', n: '2' }, { id: 'site', label: 'Locations', n: '2' },
        { id: 'job', label: 'Production jobs', n: '2,870', extra: true }
      ],
      objects: {
        customer: [
          { id: 'cus-lakeview', name: 'Lakeview Pumps Inc.', sub: 'Owes $934,000 · 31.0% of sales',
            props: [ ['Open balance', '$934,000', 'D'], ['More than 60 days late', '$388,100', 'D'], ['Sales, last 12 months', '$5,412,800', 'D'], ['Days to pay (average)', '68 days', 'D'], ['Payment terms', 'Net 45', 'V'], ['Credit limit', '$1,000,000', 'V'] ],
            links: [ ['Placed', '611 orders'], ['Billed as', '644 invoices'], ['Settled by', '598 payments'] ],
            events: [ 'Invoice 24817 is 64 days late ($214,600)', 'Order 5512 shipped 30 Sep, not invoiced yet ($48,950)', 'Paid $96,000 on 24 Sep' ],
            alerts: [ 'Invoices more than 60 days late (Alerts)' ] },
          { id: 'cus-bright', name: 'Brightwater Pumps', sub: 'Owes $286,900', props: [ ['Open balance', '$286,900', 'D'], ['More than 60 days late', '$139,400', 'D'], ['Sales, last 12 months', '$1,984,300', 'D'], ['Days to pay (average)', '52 days', 'D'] ], links: [ ['Placed', '233 orders'], ['Billed as', '240 invoices'] ], events: [ 'Invoice 24790 is 71 days late ($139,400)' ], alerts: [ 'Invoices more than 60 days late (Alerts)' ] },
          { id: 'cus-kestrel', name: 'Kestrel Ag Equipment', sub: 'Owes $158,200', props: [ ['Open balance', '$158,200', 'D'], ['More than 60 days late', '$73,700', 'D'], ['Sales, last 12 months', '$1,207,900', 'D'] ], links: [ ['Placed', '158 orders'] ], events: [ 'Paid $52,300 on 1 Oct' ], alerts: [] }
        ],
        invoice: [
          { id: 'inv-24817', name: 'Invoice 24817', sub: 'Lakeview Pumps · $214,600 · 64 days late',
            props: [ ['Amount', '$214,600', 'V'], ['Due date', '30 Jul 2026', 'V'], ['Paid', '$0', 'D'], ['Open', '$214,600', 'D'], ['Age', '61–90 days', 'D'] ],
            links: [ ['Belongs to order', 'Order 5361'], ['Customer', 'Lakeview Pumps Inc.'], ['Contains', '3 products (hydraulic manifolds)'] ],
            events: [ 'Payment reminder drafted today (waiting in Actions)', 'Due date passed 30 Jul' ], alerts: [ 'Invoices more than 60 days late (Alerts)' ] }
        ],
        machine: [
          { id: 'mac-5ax', name: '5-axis cell (2 machines)', sub: 'Effectiveness 52.9% in September',
            props: [ ['Machine effectiveness, September', '52.9%', 'D'], ['Scheduled hours, September', '820 hours', 'V'], ['Stop hours, evening shift', '186 hours', 'D'], ['Maintenance cost, last 12 months', '$64,200', 'V'] ],
            links: [ ['Located at', 'Main plant'], ['Run by', '6 staff'], ['Works on', '214 production jobs this year'] ],
            events: [ 'Evening stops above target for the 4th time in 30 days', 'Technician started on the evening shift on 1 Aug' ], alerts: [ '5-axis cell evening stops (Alerts)' ] }
        ],
        staff: [
          { id: 'stf-1', name: 'Machinist, evening shift (12 people)', sub: 'Main plant',
            props: [ ['Role', 'CNC machinist', 'V'], ['Site', 'Main plant', 'V'], ['Cost per month', 'RESTRICTED', 'V'], ['Names', 'Shown to people with the Personal data flag', null] ],
            links: [ ['Run', '5-axis cell, 3-axis line'] ], events: [], alerts: [] }
        ],
        loan: [
          { id: 'loan-eq', name: 'Equipment loan (new lathes)', sub: 'Balance $1,246,000',
            props: [ ['Original amount', '$1,600,000', 'V'], ['Balance', '$1,246,000', 'V'], ['Monthly payment', '$40,500', 'V'], ['Next payment', '15 Oct 2026', 'D'] ],
            links: [ ['Owed to', 'Equipment lender'], ['Paid from', 'Operating account'] ], events: [ 'Paid $40,500 on 15 Sep' ], alerts: [] }
        ]
      }
    },

    /* ---------------- Ask ---------------- */
    ask: {
      suggestions: [
        { q: 'Sales grew 11% last year. Why did profit fall by a third?', map: 0 },
        { q: 'Why is cash so tight when the order book is full?', map: 1 },
        { q: 'Should we buy a second 5-axis machine to clear the backlog?', map: 2 },
        { q: 'What will steel prices do next year?', map: 'cannot' }
      ],
      keywords: [
        { map: 0, words: ['profit', 'margin', 'fell', 'fall', 'quote', 'scrap', 'price'] },
        { map: 1, words: ['cash', 'bank', 'owe', 'paid', 'pay', 'stock', 'invoice', 'tight'] },
        { map: 2, words: ['machine', '5-axis', 'buy', 'backlog', 'capacity', 'second'] }
      ],
      recent: [ 'Why did September margin go up? (Dana Ortiz, today)', 'Which customers pay slowest? (Ray Chen, yesterday)', 'How much overtime did the evening shift work? (Lena Brooks, 29 Sep)' ]
    },

    /* ---------------- AI helpers ---------------- */
    helpers: [
      { id: 'watcher', name: 'Watcher', watches: 'Every new checked update: money owed, cash, stock, machine time, plan dates.', does: 'Raises alerts from rules you set. The AI only writes the words.', state: 'on', level: 1, schedule: 'After every update', budget: '34% of today’s budget', cost: '$22 in September',
        runs: [ ['06:31', 'Wrote 3 alerts (2 more held back by the daily limit)', 'Shown'], ['Yesterday 18:06', 'Job-system update held back: wrote the alert', 'Shown'], ['Yesterday 12:04', 'No new rule fired', 'Nothing to do'] ] },
      { id: 'explainer', name: 'Explainer', watches: 'Your questions in Ask, and big moves in key figures.', does: 'Answers with the dashboard sections that fit, and writes why a figure moved.', state: 'on', level: 1, schedule: 'When someone asks; after each update', budget: '18%', cost: '$61 in September',
        runs: [ ['06:34', 'Explained the September margin move', 'Shown'], ['Yesterday 15:12', 'Answered “Which customers pay slowest?”', 'Shown'], ['Yesterday 11:40', 'Question needed a measure we do not have', 'Answered “cannot tell”'] ] },
      { id: 'forecaster', name: 'Forecaster', watches: 'Cash for the next 13 weeks, loan payments, customer concentration.', does: 'Words the forecasts that code works out, always labelled “forecast” with its assumptions.', state: 'on', level: 1, schedule: 'Daily after the update; weekly on Mondays', budget: '9%', cost: '$14 in September',
        runs: [ ['06:35', 'Cash forecast note: low point week of 9 Nov', 'Shown'], ['Mon 06:30', 'Weekly re-forecast', 'Shown'] ] },
      { id: 'simulator', name: 'Simulator', watches: 'The “what if” sliders people move.', does: 'Code works out every result. The AI may add a short note.', state: 'on', level: 1, schedule: 'When someone moves a slider', budget: '2%', cost: '$3 in September',
        runs: [ ['Yesterday 16:20', 'Note for “collect 10 days faster”', 'Shown'] ] },
      { id: 'advisor', name: 'Advisor', watches: 'Plan actions that slip, and targets missed two periods running.', does: 'Suggests the next step, with proof. A person accepts or chooses differently.', state: 'on', level: 1, schedule: 'Weekly; when a plan date passes', budget: '6%', cost: '$19 in September',
        runs: [ ['1 Oct 07:02', 'Suggested a next step for the 5-axis action', 'Shown in Plan'], ['24 Sep 07:01', 'Suggestion blocked: one proof item could not be confirmed', 'Not shown'] ] },
      { id: 'operator', name: 'Operator', watches: 'Alerts that name an action, and plan steps you accepted.', does: 'Drafts actions for a person to approve: reminders, draft invoices, purchase orders.', state: 'on', level: 2, schedule: 'When an alert or plan step names an action', budget: '11%', cost: '$27 in September', approvals: '31 drafts in September: 22 approved, 6 declined, 3 expired',
        runs: [ ['06:33', 'Drafted 4 actions', 'Waiting for approval'], ['Yesterday 18:12', 'Drafted a purchase order', 'Waiting for approval'] ] },
      { id: 'solution_scout', name: 'Solution scout', watches: 'Problems that keep coming back even though people are working on them.', does: 'Prepares a possible fix for Tivor engineering to check. Your site admin approves anything that leaves the site.', state: 'on', level: 1, schedule: 'Weekly, on Sundays', budget: '4%', cost: '$12 in September',
        runs: [ ['28 Sep 03:10', 'Prepared a question for Tivor engineering (barcode job tracker)', 'Waiting for your approval in Admin'], ['14 Sep 03:10', 'Machine tracker: Tivor engineering said yes on 1 Oct', 'Shown in Solutions'] ] },
      { id: 'briefing_writer', name: 'Briefing writer', watches: 'Everything that already passed its own checks.', does: 'Writes one calm page each morning, week and month. Adds nothing new.', state: 'on', level: 1, schedule: 'Daily 06:30; Mondays; after month close', budget: '15%', cost: '$29 in September',
        runs: [ ['06:38', 'Wrote today’s briefing (5 items)', 'Shown'], ['Yesterday 06:37', 'Wrote the briefing (4 items)', 'Shown'] ] },
      { id: 'forecast_watch', name: 'Forecast watch', watches: 'Every forecast run: the risks code finds coming, how reliable each forecast has been, and changes in the business that break a forecast.', does: 'Words the risk cards in What’s coming: what, when, how likely, how big and how long is left. Code decides every figure and whether a card becomes an alert.', state: 'on', level: 1, schedule: 'After each forecast run that changed something (at most 24 a day)', budget: '5%', cost: '$9 in September',
        runs: [ ['06:36', 'Worded 2 risk cards (cash floor; Lakeview Pumps paying late)', 'Shown in What’s coming'], ['Mon 06:32', 'Noted the cash forecast is reliable again', 'Shown'] ] }
    ],
    helperCostMonth: '$187 in September (your plan: up to $250)',

    /* ---------------- Admin ---------------- */
    admin: {
      site: [
        ['Where it runs', 'Your AWS account · Ohio (us-east-2)'], ['Size', 'Small: 8 processors, 32 GB memory'], ['Version', '1.4.2 (stable updates)'],
        ['Maintenance window', 'Sundays 02:00–05:00 CT'], ['Backups', 'Running copy plus nightly, kept up to 35 days · last restore drill 14 Sep: passed'],
        ['Keys', 'Held in your AWS key service. Tivor cannot read your data.'], ['Site health', 'All parts healthy · disk 41% used']
      ],
      ai: [
        ['AI account', 'Claude on Amazon Bedrock, in your own AWS account'], ['What Bedrock keeps', 'Nothing: prompts and answers are not stored (retention “none”)'],
        ['Where requests are served', 'Recorded for every run in the activity log'], ['Cost', '$187 in September, paid to AWS (plan: up to $250)'],
        ['Tivor’s AI keys', 'None. Tivor holds no AI keys for your site.']
      ],
      people: [
        { name: 'Dana Ortiz', title: 'Finance manager', roles: 'Site admin · Approver', flags: 'Personal data' },
        { name: 'Mark Feld', title: 'Owner', roles: 'Site admin · Approver', flags: 'Payroll · Personal data' },
        { name: 'Lena Brooks', title: 'Plant manager', roles: 'Member', flags: 'Personal data' },
        { name: 'Ray Chen', title: 'Sales manager', roles: 'Member', flags: '–' },
        { name: 'Tom Haas', title: 'Purchasing lead', roles: 'Approver (purchase orders)', flags: '–' },
        { name: 'Ana Silva', title: 'Quality lead', roles: 'Member', flags: '–' },
        { name: 'Mia Grant', title: 'Operations manager', roles: 'Member', flags: '–' },
        { name: 'Outside accountant', title: 'Accounting firm', roles: 'Viewer', flags: '–' }
      ],
      approvers: [
        ['Payment reminder', 'Dana Ortiz, Mark Feld', 'No code needed'],
        ['Draft invoice', 'Dana Ortiz, Mark Feld', 'One-time code'],
        ['Draft purchase order', 'Tom Haas, Dana Ortiz, Mark Feld', 'One-time code · second approver over $25,000'],
        ['Draft journal', 'Dana Ortiz', 'One-time code'],
        ['Credit review note', 'Dana Ortiz, Mark Feld', 'No code needed'],
        ['To-do for a person', 'Any approver', 'No code needed']
      ],
      rules: [
        ['New alerts per person per day', '3 (urgent ones always show)'], ['Briefing items', '5'], ['Notices', 'In the app; one email a day inside each person’s own working hours; no figures or names in any email'], ['Alert owners', 'Each alert has an owner; if nobody acts in 3 working days, the next person on the list sees it'],
        ['Invoices over 60 days', 'Alert above $500,000'], ['Cash floor', '$250,000'], ['Drafts expire after', '7 days']
      ],
      doors: [ ['Ask, inside Live', true, 'Uses your own AI account only.'], ['Your own Claude (any Claude account)', false, 'Off. When on, what Live returns goes into that chat, under your terms with Anthropic.'], ['Your own ChatGPT (any ChatGPT account)', false, 'Off. When on, what Live returns goes into that chat, under your terms with OpenAI.'], ['Programs (the Live API)', false, 'Off. No programs connected.'] ],
      update: { version: '1.4.3', required: true, what: 'Security fix for the sign-in page and faster nightly re-reads. Checked: signed by Tivor.', when: 'Installs in your next window: Sun 5 Oct, 02:00 CT', state: 'Waiting for your approval' },
      send: {
        telemetry: 'On: version, health and counts only. Never names, figures or text.',
        lastMsg: '{ "version": "1.4.2", "health": "ok", "updates_today": 31, "held_back": 1, "helper_runs": 44, "errors": 0 }',
        packet: { title: 'Question for Tivor engineering: barcode job and stock tracker', made: 'Prepared by the solution scout on 28 Sep', state: 'Waiting for your approval',
          fields: [ ['Problem', 'Stock and half-finished parts grew in the last year; some half-finished work is more than 8 weeks old.'], ['What it would do', 'Scan jobs and bins; show the age of every job; list stuck jobs each Monday.'], ['Users', 'Floor staff on every shift; purchasing; finance.'], ['Data in and out', 'Reads jobs and stock from the job system; writes nothing back.'], ['Hardware', 'Handheld and fixed scanners, label printers.'], ['Figures included', 'Number of jobs a year (about 2,900) and number of bins (about 1,600). No customer names, no money figures.'], ['Names check', 'No company, customer, supplier or staff name found.'] ] }
      },
      support: {
        pending: { who: 'Sam Rivera, Tivor support', scope: 'Read data (read-only)', hours: '4 hours', reason: 'Look at the held-back job-system update with your job-system admin.', asked: 'Today 06:52' },
        past: [ ['12 Aug', 'Sam Rivera', 'Read data · 2 hours', 'Ended on time. Summary sent to Dana Ortiz.'], ['3 Mar', 'Tivor setup team', 'Read data and run jobs · 24 hours', 'Ended on time (site setup).'] ]
      },
      log: [
        ['06:52', 'Tivor support', 'Asked for support access (waiting)'], ['06:38', 'AI helper (briefing writer)', 'Wrote today’s briefing · served in us-east-2'], ['06:33', 'AI helper (operator)', 'Drafted 4 actions'],
        ['06:10', 'Code', 'QuickBooks update passed all checks'], ['Yesterday 18:05', 'Code', 'Job-system update held back'], ['Yesterday 16:44', 'Dana Ortiz', 'Approved a payment reminder']
      ],
      chain: 'Activity log checked today 03:00: every row is intact. Copy kept in your locked storage.'
    },

    /* ---------------- Setup ---------------- */
    setup: {
      shape: 'Your AWS account', live: 'Live since 21 Apr 2026',
      steps: [
        { id: 'deploy', state: 'done', date: '3 Mar 2026', who: 'Your IT team and the Tivor setup team',
          checks: [ ['Secure web address works', true], ['Data stored encrypted with your key', true], ['First backup written and restored', true], ['Only allowed outside addresses reachable', true], ['Tivor access needs your secret ID', true], ['Activity log started and checked', true] ] },
        { id: 'connect', state: 'done', date: '10 Mar 2026', who: 'Dana Ortiz and the job-system admin',
          checks: [ ['QuickBooks Online: first full read landed', true], ['QuickBooks: totals match a second report', true], ['Job system: read-only access, first read landed', true], ['Bank: statements by upload (bank feeds not offered yet)', true], ['Payroll: monthly file by upload', true] ] },
        { id: 'proof', state: 'done', date: '13 Mar 2026', who: 'Code; Tivor analyst watched',
          checks: [ ['FY2023 to FY2025 plus 2026 so far read and checked', true], ['Every money check passed or a person decided', true], ['Two separate calculations match exactly', true], ['Numbers locked as the first checked version', true] ] },
        { id: 'map', state: 'done', date: '17 Mar 2026', who: 'Code built it; Dana Ortiz confirmed',
          checks: [ ['Invoices add up to sales in your books', true], ['Open invoices add up to what customers owe', true], ['Loans add up to the loan accounts', true], ['Payroll and personal data marked', true] ] },
        { id: 'baseline', state: 'done', date: '2 Apr 2026', who: 'Tivor analyst and a separate Tivor reviewer',
          checks: [ ['Dashboard for “Why did profit fall?” signed off', true], ['Playbook with 8 actions delivered', true], ['Plan filled from the playbook', true] ] },
        { id: 'helpers', state: 'done', date: '21 Apr 2026', who: 'Dana Ortiz with the Tivor analyst',
          checks: [ ['Alert limits tried on the last 30 days first', true], ['Every helper passed its trial week', true], ['An approver named for every kind of action', true], ['“Act within limits” left off', true] ] }
      ]
    }
  },

  /* ======================================================================
     IN: Sample Distributors LLP
     ====================================================================== */
  in: {
    id: 'in',
    name: 'Sample Distributors LLP',
    short: 'Distributors',
    country: 'IN',
    flagLabel: 'India',
    currency: 'INR',
    asOf: '2 Oct 2026, 06:30 IST',
    asOfShort: '06:30 IST',
    today: 'Thu 2 Oct 2026',
    trust: 'single',
    trustWhy: 'The numbers add up and two separate readings agree, but the brand claims sheet came in one version only.',
    pack: { id: 'wholesale', label: 'Wholesale & distribution', spec: 'wholesale' },
    dashboardBase: '../dashboards/dashboard.html?i=wholesale',
    me: { name: 'Priya Nair', initials: 'PN', title: 'Partner (finance)', roles: ['Site admin', 'Approver'], flags: ['Payroll', 'Personal data'], noFlag: null },
    shadow: 'AI helpers are in their trial week (day 6 of 10). Only Priya Nair and the Tivor analyst see their output.',

    counts: { alertsOpen: 3, alertsNewToday: 2, heldBack: 1, actionsWaiting: 3 },

    briefing: {
      greeting: 'Good morning, Priya.',
      summary: 'Four things today. The bank limit is nearly full, so collections come first.',
      monthNote: 'September is not closed in Tally yet, so September figures may still move.',
      items: [
        { kind: 'Needs you', glyph: '!', headline: 'Cash-credit limit used:', fig: '₹5,08,20,000', tag: 'V', figTail: 'of ₹5,25,00,000 (96.8%).',
          why: 'Only ₹16,80,000 of the limit is left. Three customers owe ₹41,60,000 that is more than 30 days old.',
          proof: [ { fig: '₹5,08,20,000', where: 'Bank statement upload · 1 Oct (PDF and Excel agree)' }, { fig: '₹41,60,000', where: 'Tally · bills outstanding · 2 Oct, 06:20' } ],
          next: 'Approve the 2 payment reminder drafts', who: 'Priya Nair', link: 'actions.html', linkText: 'Open Actions' },
        { kind: 'Deadline', glyph: '!', headline: 'Brand scheme claims due in the next 14 days:', fig: '₹9,40,000', tag: 'D',
          why: 'Brand C’s deadline is 15 Oct. Last year ₹21,60,000 of scheme money lapsed because claims were late.',
          proof: [ { fig: '₹9,40,000', where: 'Brand claims sheet (one version) · 30 Sep' }, { fig: '₹21,60,000', where: 'Playbook FY 2025-26 · lapsed scheme money' } ],
          next: 'File the Brand C claims this week', who: 'Kavya R.', link: 'alerts.html', linkText: 'Open Alerts' },
        { kind: 'Plan', glyph: '↓', headline: 'Brand F skin cream still holds', fig: '131 days', tag: 'D', figTail: 'of stock. Target: 34.',
          why: 'Down from 154 days in March, but ₹18,30,000 of it expires within 60 days.',
          proof: [ { fig: '131 days', where: 'Tally · stock summary · 2 Oct' }, { fig: '₹18,30,000', where: 'Tally · batch expiry report · 2 Oct' } ],
          next: 'Agree a return or a clearance scheme with Brand F', who: 'Arun Menon', link: 'plan.html', linkText: 'Open Plan',
          extra: { text: 'Stock has been above target since the playbook in August. Solutions has a way to keep it down for good, confirmed by Tivor engineering on 1 Oct.', link: 'solutions.html', linkText: 'Read it in Solutions' } },
        { kind: 'What changed', glyph: '↑', headline: 'Days customers take to pay:', fig: '24 days', tag: 'D', figTail: 'down from 27 in March.',
          why: 'Wholesalers paid faster after the September reminders. Institutions still take 41 days.',
          proof: [ { fig: '24 days', where: 'Locked measure “days customers take to pay” · 30 Sep' } ],
          next: 'Ask which customers are slowest, if you want the detail', who: 'You', link: 'ask.html?q=q2', linkText: 'Ask about it' }
      ],
      followups: [ { text: '30-day check of the August playbook', due: 'Due 27 Sep (overdue by 5 days)', link: 'plan.html' } ],
      whatsComing: [ { text: 'Cash-credit headroom may fall below ₹10 L in the week of 15 Jun (forecast).', sub: 'Possible: in 23 of 52 tests on your past records; rough. Nearest action: chase the pending scheme claims.' } ],
      review: { text: 'September review pack', due: 'Ready 2 working days after September closes in Tally' }
    },

    alerts: {
      noise: '2 new today, 1 more held back. Limit: 3 new a day; urgent ones always show.',
      open: [
        { id: 'a1', kind: 'Bank limit', glyph: '!', headline: 'Cash-credit limit used:', fig: '96.8%', tag: 'D', figTail: '(₹5,08,20,000 of ₹5,25,00,000)',
          why: 'Only ₹16,80,000 is left. One large brand payment on 10 Oct would take it over.',
          proof: [ { fig: '₹5,08,20,000', where: 'Bank statement upload · 1 Oct' }, { fig: '₹14,90,000', where: 'Tally · Brand A bill due 10 Oct' } ],
          next: 'Collect the ₹41,60,000 more than 30 days old from three customers', owner: 'Priya Nair, Partner (finance)', since: 'New today', rule: 'Bank limit more than 90% used', draft: { type: 'Payment reminder', note: '2 drafts are already waiting in Actions.' } },
        { id: 'a2', kind: 'Deadline', glyph: '!', headline: 'Brand scheme claims due within 14 days:', fig: '₹9,40,000', tag: 'D',
          why: 'Brand C closes claims on 15 Oct. Late claims lapse.',
          proof: [ { fig: '₹9,40,000', where: 'Brand claims sheet · 30 Sep (one version only)' } ],
          next: 'File the Brand C claims this week', owner: 'Kavya R., Accounts manager', since: 'New today', rule: 'Claims due within 14 days', draft: { type: 'To-do for a person', note: 'Draft a to-do for Kavya.' } },
        { id: 'a3', kind: 'Stock', glyph: '↓', headline: 'Stock expiring within 60 days:', fig: '₹18,30,000', tag: 'D',
          why: 'Most of it is Brand F skin cream, which still holds 131 days of stock.',
          proof: [ { fig: '₹18,30,000', where: 'Tally · batch expiry report · 2 Oct' } ],
          next: 'Agree a return or clearance scheme with Brand F', owner: 'Arun Menon, Partner (sales)', since: '29 Sep', rule: 'Near-expiry stock above ₹10,00,000', draft: null }
      ],
      heldBack: [ { headline: 'Diesel cost per delivery drop up 6% in September', fig: '6%', tag: 'D' } ],
      snoozed: [],
      closed: [ { headline: 'Brand D edible oil sold below cost on 14 bills', reason: 'Done', by: 'Arun Menon', when: '26 Sep' } ]
    },

    actions: {
      threshold: '₹5,00,000',
      drafts: [
        { id: 'd1', type: 'Payment reminder (draft for you to send)', effect: 'internal', thing: 'Metro Wholesale Mart · 5 bills', obj: 'cus-metro',
          lines: [ ['Owed, more than 30 days', '₹22,80,000', 'D'], ['Oldest bill', '52 days', 'D'] ],
          why: 'The largest amount more than 30 days old. They paid within a week of the last two reminders.',
          proof: [ { fig: '₹22,80,000', where: 'Tally · bills outstanding · 2 Oct, 06:20' } ],
          happens: 'Nothing is sent. You get the text to copy into your own WhatsApp or email.',
          drafted: 'AI helper (operator) · trial week · today 06:24', expires: 'Expires 9 Oct', stepUp: false, second: false },
        { id: 'd2', type: 'Payment reminder (draft for you to send)', effect: 'internal', thing: 'City Institutional Supplies · 3 bills', obj: 'cus-city',
          lines: [ ['Owed, more than 30 days', '₹11,40,000', 'D'], ['Oldest bill', '67 days', 'D'] ],
          why: 'Institutions take 41 days on average; this one is the slowest.',
          proof: [ { fig: '₹11,40,000', where: 'Tally · bills outstanding · 2 Oct, 06:20' } ],
          happens: 'Nothing is sent. You get the text to copy into your own WhatsApp or email.',
          drafted: 'AI helper (operator) · trial week · today 06:24', expires: 'Expires 9 Oct', stepUp: false, second: false },
        { id: 'd3', type: 'Draft journal (for your accountant)', effect: 'file', thing: 'Brand C scheme income due for September', obj: 'sup-brandc',
          lines: [ ['Amount', '₹6,20,000', 'D'] ],
          why: 'Your accountant agreed to book scheme income in the month it is earned. September’s Brand C amount is not booked yet.',
          proof: [ { fig: '₹6,20,000', where: 'Brand claims sheet · September · Brand C' } ],
          happens: 'Makes a Tally import file your accountant loads by hand. Nothing is written to Tally by Live.',
          drafted: 'AI helper (operator) · trial week · yesterday 18:40', expires: 'Expires 8 Oct', stepUp: true, second: true }
      ],
      history: [ { what: 'Payment reminder · Metro Wholesale Mart', result: 'Approved by Priya Nair', detail: 'Text copied on 25 Sep. Paid ₹9,10,000 on 29 Sep.', when: '25 Sep' } ]
    },

    plan: {
      from: 'From the playbook delivered on 28 Aug 2026 (FY 2025-26 numbers).',
      summary: { onTrack: 2, slipping: 2, done: 0, marked: 0 },
      items: [
        { id: 'p1', text: 'Claim every brand scheme before the brand’s deadline, with one claims register per brand', owner: 'Kavya R., Accounts manager', target: 'No claim left unclaimed (₹15,20,000 last year)', by: '31 Dec 2026', strength: 'strong', state: 'on_track',
          progress: { label: 'Claims missed since August', now: '₹0', tag: 'D', target: '₹0', pct: 100, note: '₹9,40,000 due in the next 14 days.' } },
        { id: 'p2', text: 'Collect everything over 30 days old, starting with wholesalers and institutions', owner: 'Kavya R., Accounts manager', target: 'Collect the ₹87,80,000 over 30 days', by: '31 Jan 2027', strength: 'strong', state: 'on_track',
          progress: { label: 'Collected so far', now: '₹46,20,000', tag: 'D', target: '₹87,80,000', pct: 53, note: '₹41,60,000 still open.' } },
        { id: 'p3', text: 'Send the oldest skin-cream batches back to Brand F, or ask for a scheme to clear them', owner: 'Arun Menon, Partner (sales)', target: 'Skin cream back to 34 days of stock', by: '31 Dec 2026', strength: 'strong', state: 'slipping',
          progress: { label: 'Days of stock, skin cream', now: '131 days', tag: 'D', target: '34 days', pct: 19, note: 'From 154 days. Brand F has not replied to the return request.' } },
        { id: 'p4', text: 'Set a minimum order per delivery for rural shops and eateries', owner: 'Suresh K., Sales manager', target: 'Rural shops and eateries back to break-even', by: '31 Mar 2027', strength: 'strong', state: 'slipping',
          progress: { label: 'Average order per drop, rural shops', now: '₹2,610', tag: 'D', target: '₹3,400', pct: 25, note: 'Minimum order started on 2 beats of 9.' } }
      ],
      advice: null,
      followups: [ { text: '30-day check of the August playbook', due: '27 Sep 2026 (overdue)', kind: '30 days' }, { text: '60-day check', due: '27 Oct 2026', kind: '60 days' } ]
    },

    solutions: {
      newSpecId: 'sol_scan_stock',
      newVisibleSince: '28 Aug 2026',
      newDays: '35 days',
      newManual: 'Plan action “Send the oldest skin-cream batches back to Brand F” (slipping)',
      live: null
    },

    sources: {
      top: { title: 'The brand claims sheet came in one version only', text: 'Send the same claims as the brand portal’s PDF statement too. It lets us double-check every line.' },
      list: [
        { id: 's1', name: 'Tally Prime (office server)', what: 'Books, bills, receipts, stock and batches, through the small Tally connection app', status: 'ok', statusWord: 'Connected', last: 'Today 06:20 (every 15 minutes, full re-read nightly)', trust: 'full',
          checks: [ ['Totals add up', true, 'Every voucher and report total equals its lines.'], ['Read twice, and both readings agree', true, 'Two separate readings agree.'], ['Two versions match', true, 'Monthly Tally PDF and Excel reports match what we read.'], ['A separate check, done a different way, found no problems', true, 'Daily sample checked again.'] ] },
        { id: 's2', name: 'Bank statements (cash-credit account)', what: 'Sent each month as PDF and Excel', status: 'ok', statusWord: 'Connected by upload', last: '1 Oct (September statement)', trust: 'full',
          checks: [ ['Totals add up', true, 'Opening + money in − money out = closing.'], ['Read twice, and both readings agree', true, 'Both readings agree.'], ['Two versions match', true, 'PDF and Excel match line by line.'], ['A separate check, done a different way, found no problems', true, 'Checked against the page images.'] ],
          note: 'Bank feeds (Account Aggregator) are not offered at Live sites yet.' },
        { id: 's3', name: 'Brand scheme claims sheet', what: 'Excel kept by the accounts team', status: 'ok', statusWord: 'Connected by upload', last: '30 Sep', trust: 'single',
          checks: [ ['Totals add up', true, 'Each brand total equals its lines.'], ['Read twice, and both readings agree', true, 'Both readings agree.'], ['Two versions match', null, 'Only one version sent.'], ['A separate check, done a different way, found no problems', true, 'Checked against the cells.'] ] },
        { id: 's4', name: 'Vehicle trip sheets', what: 'Excel from the transport desk', status: 'ok', statusWord: 'Connected by upload', last: '30 Sep', trust: 'single',
          checks: [ ['Totals add up', true, 'Trips add up to the monthly total.'], ['Read twice, and both readings agree', true, 'Both readings agree.'], ['Two versions match', null, 'Only one version sent.'], ['A separate check, done a different way, found no problems', true, 'Checked against the cells.'] ] }
      ],
      issue: null,
      uploads: [
        { name: 'Bank statement Sep 2026.pdf', pair: 'Bank statement Sep 2026.xlsx', when: '1 Oct', result: 'Both versions match' },
        { name: 'Brand claims Sep 2026.xlsx', pair: null, when: '30 Sep', result: 'Checked: one source' }
      ]
    },

    map: {
      version: 'Map version 1 · confirmed by Priya Nair on 14 Aug 2026',
      edgeLabels: { 'job-order': 'sold in', 'job-machine': 'carried on', 'staff-machine': 'drive', 'machine-site': 'based at', 'order-shipment': 'delivered as', 'order-invoice': 'billed as' },
      tieouts: [
        ['Bills for each month add up to the sales in Tally', true],
        ['Open bills add up to what customers owe', true],
        ['Receipts add up to the movement on the bank account', true],
        ['Batches add up to the stock value in Tally', true]
      ],
      unmapped: 'Money records not placed on the map: 3 (no customer code in Tally). Total ₹48,200.',
      kinds: [
        { id: 'customer', label: 'Customers', n: '2,914' }, { id: 'order', label: 'Orders', n: '1,24,600' }, { id: 'invoice', label: 'Bills', n: '1,18,400' },
        { id: 'product', label: 'Products', n: '1,860' }, { id: 'shipment', label: 'Deliveries', n: '1,21,900' }, { id: 'payment', label: 'Receipts', n: '41,250' },
        { id: 'supplier', label: 'Brands and suppliers', n: '24' }, { id: 'staff', label: 'Staff', n: '64' }, { id: 'machine', label: 'Vehicles', n: '17' },
        { id: 'loan', label: 'Loans', n: '2' }, { id: 'bank', label: 'Bank accounts', n: '2' }, { id: 'site', label: 'Godowns', n: '2' },
        { id: 'job', label: 'Batches', n: '6,420', extra: true }
      ],
      objects: {
        customer: [
          { id: 'cus-metro', name: 'Metro Wholesale Mart', sub: 'Owes ₹22,80,000 more than 30 days old',
            props: [ ['Open balance', '₹31,40,000', 'D'], ['Sales, last 12 months', '₹3,12,60,000', 'D'], ['Days to pay (average)', '33 days', 'D'], ['Credit days allowed', '21 days', 'V'] ],
            links: [ ['Placed', '1,240 orders'], ['Billed as', '1,240 bills'], ['Settled by', '388 receipts'] ], events: [ 'Paid ₹9,10,000 on 29 Sep', 'Payment reminder drafted today' ], alerts: [ 'Cash-credit limit (Alerts)' ] },
          { id: 'cus-city', name: 'City Institutional Supplies', sub: 'Owes ₹11,40,000 more than 30 days old', props: [ ['Open balance', '₹14,20,000', 'D'], ['Days to pay (average)', '41 days', 'D'] ], links: [ ['Placed', '96 orders'] ], events: [ 'Oldest bill 67 days' ], alerts: [] }
        ],
        invoice: [],
        machine: [ { id: 'veh-1', name: 'Rural tempo 4', sub: 'Load used 54% (September)', props: [ ['Load used, September', '54%', 'D'], ['Trips, September', '62', 'V'], ['Diesel, September', '₹48,300', 'V'] ], links: [ ['Serves', 'Rural beats 3 and 4'] ], events: [], alerts: [] } ],
        staff: [ { id: 'stf-1', name: 'Salesmen (14 people)', sub: 'Town and rural beats', props: [ ['Role', 'Salesman', 'V'], ['Cost per month', '₹4,62,000', 'V'] ], links: [ ['Work at', 'Main godown'] ], events: [], alerts: [] } ],
        loan: [ { id: 'loan-cc', name: 'Cash-credit account', sub: '96.8% of the limit used', props: [ ['Limit', '₹5,25,00,000', 'V'], ['Used', '₹5,08,20,000', 'V'], ['Interest, last 12 months', '₹38,60,000', 'D'] ], links: [ ['Owed to', 'Main bank'] ], events: [], alerts: [ 'Cash-credit limit (Alerts)' ] } ]
      }
    },

    ask: {
      suggestions: [
        { q: 'Sales grew 18% last year. Why did profit fall by more than half?', map: 0 },
        { q: 'Why are we always short of cash when we make a profit?', map: 1 },
        { q: 'A new brand offers 4.5% margin. Should we take it?', map: 2 },
        { q: 'Will the monsoon raise sales next quarter?', map: 'cannot' }
      ],
      keywords: [
        { map: 0, words: ['profit', 'margin', 'fell', 'fall', 'scheme'] },
        { map: 1, words: ['cash', 'bank', 'limit', 'owe', 'stock', 'short', 'credit'] },
        { map: 2, words: ['brand', 'range', 'new', 'take', 'offer'] }
      ],
      recent: [ 'Which customers are slowest to pay? (Priya Nair, yesterday)', 'How many rural drops lose money? (Suresh K., 30 Sep)' ]
    },

    helpers: [
      { id: 'watcher', name: 'Watcher', watches: 'Every checked update from Tally and every upload.', does: 'Raises alerts from rules you set. The AI only writes the words.', state: 'shadow', level: 1, schedule: 'After every update', budget: '21%', cost: '₹1,240 so far', runs: [ ['06:22', 'Wrote 2 alerts (1 more held back)', 'Trial: only you see it'] ] },
      { id: 'explainer', name: 'Explainer', watches: 'Questions in Ask.', does: 'Answers with the dashboard sections that fit.', state: 'shadow', level: 1, schedule: 'When someone asks', budget: '9%', cost: '₹2,050 so far', runs: [ ['Yesterday 17:10', 'Answered “Which customers are slowest to pay?”', 'Trial: only you see it'] ] },
      { id: 'forecaster', name: 'Forecaster', watches: 'Cash-credit use for the next 13 weeks.', does: 'Words the forecasts that code works out.', state: 'shadow', level: 1, schedule: 'Daily', budget: '6%', cost: '₹610 so far', runs: [ ['06:23', 'Cash-credit forecast note', 'Trial: only you see it'] ] },
      { id: 'simulator', name: 'Simulator', watches: 'The “what if” sliders.', does: 'Code works out every result.', state: 'shadow', level: 1, schedule: 'When someone moves a slider', budget: '1%', cost: '₹90 so far', runs: [] },
      { id: 'advisor', name: 'Advisor', watches: 'Plan actions that slip.', does: 'Suggests the next step, with proof.', state: 'off', level: 1, schedule: 'Starts after the trial week', budget: '–', cost: '–', runs: [] },
      { id: 'operator', name: 'Operator', watches: 'Alerts that name an action.', does: 'Drafts actions for a person to approve.', state: 'shadow', level: 2, schedule: 'When an alert names an action', budget: '7%', cost: '₹780 so far', approvals: '3 drafts this week: 1 approved, 2 waiting', runs: [ ['06:24', 'Drafted 2 payment reminders', 'Waiting for approval'] ] },
      { id: 'solution_scout', name: 'Solution scout', watches: 'Problems that keep coming back.', does: 'Prepares a possible fix for Tivor engineering to check.', state: 'on', level: 1, schedule: 'Weekly, on Sundays', budget: '3%', cost: '₹520 so far', runs: [ ['21 Sep 03:10', 'Barcode scanning and smart reorder: Tivor engineering said yes on 1 Oct', 'Shown in Solutions'] ] },
      { id: 'forecast_watch', name: 'Forecast watch', watches: 'Every forecast run: the risks code finds coming and how reliable each forecast has been.', does: 'Words the risk cards in What’s coming. Code decides every figure.', state: 'shadow', level: 1, schedule: 'After each forecast run that changed something', budget: '4%', cost: '₹310 so far', runs: [ ['06:24', 'Worded 1 risk card (cash-credit headroom)', 'Trial: only you see it'] ] },
      { id: 'briefing_writer', name: 'Briefing writer', watches: 'Everything that already passed its own checks.', does: 'Writes one calm page each morning.', state: 'shadow', level: 1, schedule: 'Daily 06:30 IST', budget: '12%', cost: '₹1,460 so far', runs: [ ['06:29', 'Wrote today’s briefing (4 items)', 'Trial: only you see it'] ] }
    ],
    helperCostMonth: '₹6,750 since the trial week began on 25 Sep (plan: up to ₹25,000 a month)',

    admin: {
      site: [
        ['Where it runs', 'A small server in your office (single box), with a NAS for nightly backups'], ['Size', 'Small: 8 processors, 32 GB memory, 1 TB'], ['Version', '1.4.2 (stable updates)'],
        ['Maintenance window', 'Sundays 01:00–04:00 IST'], ['Backups', 'Nightly to the office NAS, plus a copy every 5 minutes to your AWS account (Mumbai)'],
        ['Keys', 'Sealed to this server, with a recovery copy you hold. Tivor cannot read your data.'], ['If the internet drops', 'Tally keeps syncing; AI helpers pause; a banner says so']
      ],
      ai: [
        ['AI account', 'Claude on Amazon Bedrock, in your AWS account (Mumbai region)'], ['Where requests are served', 'Claude is not available pinned to India yet. Requests may be served from other countries (“Global” routing). You accepted this on 12 Aug 2026.'],
        ['What Bedrock keeps', 'Nothing: retention “none”'], ['Cost', '₹6,750 since 25 Sep, paid to AWS'], ['Tivor’s AI keys', 'None']
      ],
      people: [
        { name: 'Priya Nair', title: 'Partner (finance)', roles: 'Site admin · Approver', flags: 'Payroll · Personal data' },
        { name: 'Arun Menon', title: 'Partner (sales)', roles: 'Site admin · Approver', flags: 'Payroll · Personal data' },
        { name: 'Kavya R.', title: 'Accounts manager', roles: 'Approver (reminders, journals)', flags: 'Personal data' },
        { name: 'Suresh K.', title: 'Sales manager', roles: 'Member', flags: '–' },
        { name: 'Outside accountant', title: 'Chartered accountant', roles: 'Viewer', flags: '–' },
        { name: 'Meera Iyer', title: 'Tivor analyst (setup)', roles: 'Analyst on site until 31 Oct', flags: '–' }
      ],
      approvers: [ ['Payment reminder', 'Priya Nair, Arun Menon, Kavya R.', 'No code needed'], ['Draft journal', 'Priya Nair, Kavya R.', 'One-time code · second approver over ₹5,00,000'], ['To-do for a person', 'Any approver', 'No code needed'] ],
      rules: [ ['New alerts per person per day', '3 (urgent ones always show)'], ['Briefing items', '5'], ['Notices', 'In the app; one email a day inside each person’s own working hours; no figures or names in any email'], ['Alert owners', 'Each alert has an owner; if nobody acts in 3 working days, the next person on the list sees it'], ['Bank limit', 'Alert above 90% used'], ['Near-expiry stock', 'Alert above ₹10,00,000'] ],
      doors: [ ['Ask, inside Live', true, 'Uses your own AI account only.'], ['Your own Claude (any Claude account)', false, 'Off.'], ['Your own ChatGPT (any ChatGPT account)', false, 'Off.'], ['Programs (the Live API)', false, 'Off.'] ],
      update: null,
      send: { telemetry: 'Off: you chose not to send health counts. Updates still arrive.', lastMsg: null, packet: null },
      support: { pending: null, past: [ ['4 Aug', 'Tivor setup team', 'Read data and run jobs · 24 hours', 'Ended on time (site setup).'] ] },
      log: [ ['06:29', 'AI helper (briefing writer)', 'Wrote today’s briefing (trial)'], ['06:24', 'AI helper (operator)', 'Drafted 2 reminders (trial)'], ['06:20', 'Code', 'Tally update passed all checks'], ['Yesterday 18:40', 'AI helper (operator)', 'Drafted a journal (trial)'] ],
      chain: 'Activity log checked today 03:00: every row is intact. Copy kept in your AWS locked storage.'
    },

    setup: {
      shape: 'Office server', live: 'Setting up since 4 Aug 2026 · AI helpers in their trial week',
      steps: [
        { id: 'deploy', state: 'done', date: '4 Aug 2026', who: 'Your IT person and the Tivor setup team, at your office',
          checks: [ ['Secure web address works on the office network', true], ['Data stored encrypted with a key sealed to the server', true], ['First backup written to the NAS and restored', true], ['Only allowed outside addresses reachable', true], ['Activity log started and checked', true] ] },
        { id: 'connect', state: 'done', date: '6 Aug 2026', who: 'Priya Nair and the Tivor setup team',
          checks: [ ['Small Tally connection app installed; Tally’s own port stays closed to the network', true], ['Tally: first full read landed and totals match the trial balance', true], ['Bank: statements as PDF and Excel by upload', true], ['Bank feed (Account Aggregator)', false, 'Not offered at Live sites yet.'] ] },
        { id: 'proof', state: 'done', date: '11 Aug 2026', who: 'Code; Tivor analyst watched',
          checks: [ ['FY 2023-24 to FY 2025-26 plus this year so far checked', true], ['Every money check passed or a person decided', true], ['Two separate calculations match exactly', true] ] },
        { id: 'map', state: 'done', date: '14 Aug 2026', who: 'Code built it; Priya Nair confirmed',
          checks: [ ['Bills add up to sales in Tally', true], ['Batches add up to stock value', true], ['3 records with no customer code listed (₹48,200)', true] ] },
        { id: 'baseline', state: 'done', date: '28 Aug 2026', who: 'Tivor analyst and a separate Tivor reviewer',
          checks: [ ['Dashboard for “Why is cash always short?” signed off', true], ['Playbook delivered', true], ['Plan filled from the playbook', true] ] },
        { id: 'helpers', state: 'run', date: 'Trial week: day 6 of 10', who: 'Priya Nair with the Tivor analyst',
          checks: [ ['Alert limits tried on the last 30 days first', true], ['Trial week running: output shown only to Priya and the Tivor analyst', null, 'Ends about 9 Oct.'], ['Every helper passes its trial checks', null, '6 of 7 so far; the advisor starts after the trial.'], ['An approver named for every kind of action', true], ['“Act within limits” left off', true] ] }
      ]
    }
  }
};
