/* Tivor dashboard spec: Restaurants & food service (industry pack "restaurants").
   Format: design/dashboards/SPEC.md section 3. Layout: cockpit. Hero: calendar heatmap.
   ALL FIGURES ARE MADE-UP SAMPLE DATA. Built by the g3 builder; research in docs/80-industries/restaurants.md. */
PGD.add({
  id: "restaurants",
  label: "Restaurants & food service",
  client: { name: "Harbor & Pine Provisions LLC", country: "US", currency: "USD", locale: "en-US" },
  period: {
    current: "FY2025",
    options: ["FY2023", "FY2024", "FY2025", "Q1 FY2026 (partial)", "3 years"]
  },
  trust: "full",
  layout: "cockpit",
  motif: { pattern: "dots-sparse", glyph: "fork-knife" },
  vocabulary: { unit: "cover", units: "covers", site: "location", sites: "locations", check: "average check", rota: "rota" },
  kpis: [
    {
      id: "net_sales",
      metric: "net_sales",
      label: "Net sales",
      value: "$4,860,000",
      tag: "V",
      definition: "Food and drink sales after discounts and comps, before sales tax and tips (all three locations)",
      delta: "+5.2% vs FY2024"
    },
    {
      id: "prime_cost_pct",
      metric: "prime_cost_pct",
      label: "Prime cost",
      value: "66.4%",
      tag: "D",
      definition: "Food and drink cost plus all staff pay and benefits, divided by net sales. Target 62%",
      delta: "+4.2 pts vs FY2024"
    },
    {
      id: "food_cost_pct",
      metric: "food_cost_pct",
      label: "Food and drink cost",
      value: "33.9%",
      tag: "D",
      definition: "Food and drink bought, adjusted for stock on hand, divided by net sales",
      delta: "+2.7 pts vs FY2024"
    },
    {
      id: "labor_cost_pct",
      metric: "labor_cost_pct",
      label: "Labor cost",
      value: "32.5%",
      tag: "D",
      definition: "Wages, payroll taxes and benefits divided by net sales",
      delta: "+1.5 pts vs FY2024"
    },
    {
      id: "avg_check",
      metric: "avg_check",
      label: "Average check per cover",
      value: "$30.00",
      tag: "D",
      definition: "Net sales divided by 162,000 covers (guests served, counted by the till)",
      delta: "+1.9% vs FY2024"
    },
    {
      id: "cash_days",
      metric: "cash_days",
      label: "Cash cover",
      value: "6 days",
      tag: "D",
      definition: "Cash at 31 Dec 2025 divided by average daily money out in FY2025",
      delta: "was 16 days a year earlier"
    }
  ],
  basics: { opening: "$214,600", money_in: "$5,136,900", money_out: "$5,268,350", closing: "$83,150", tag: "V" },
  sections: {
    s_cal_prime: {
      type: "heatmap",
      branch: "b_labor",
      width: "full",
      title: "Prime cost by day, over the month",
      subtitle: "All three locations. Each square is one day: food and drink used plus staff pay that day, divided by net sales that day. Darker = higher. Target: 62%.",
      data: {
        rows: ["Week 1", "Week 2", "Week 3", "Week 4", "Week 5"],
        cols: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        values: [
          [null, null, null, null, null, 63, 67.3],
          [77.3, 76.6, 70.8, 67.9, 64.8, 62.9, 66.1],
          [77.7, 76.4, 70.5, 69.1, 63.5, 63.8, 65.8],
          [76.9, 77.1, 70.7, 68.3, 65.1, 63.4, 67.3],
          [76.5, 76.7, 70.1, 68.9, 63.7, 64.1, 66]
        ],
        unit: "%",
        calendar: true,
        scale_note: "Darker = higher prime cost. Blank = not in November. Month: 67.9%."
      },
      finding: "Prime cost passed 76% on all 8 Mondays and Tuesdays, and no day met the 62% target.",
      proof: [
        { figure: "77.7% on Mon 10 Nov", where: "Till daily sales summary (Excel) · sheet Nov-2025 · row 12" },
        { figure: "67.9% for November", where: "Till daily sales summary (Excel) · sheet Nov-2025 · row 33 (total)" }
      ]
    },
    s_cal_sales: {
      type: "heatmap",
      branch: "b_costs",
      width: "full",
      title: "Net sales by day, November 2025",
      subtitle: "All three locations. Each square is one day of net sales (after discounts, before sales tax and tips). Darker = more sales.",
      data: {
        rows: ["Week 1", "Week 2", "Week 3", "Week 4", "Week 5"],
        cols: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        values: [
          [null, null, null, null, null, 20560, 16220],
          [9130, 9650, 11520, 13700, 18500, 19860, 15320],
          [8900, 9410, 11500, 12680, 18590, 20970, 15440],
          [8760, 9390, 12120, 12790, 18490, 21140, 15770],
          [9060, 9420, 11840, 13080, 19190, 20500, 16060]
        ],
        unit: "$",
        calendar: true,
        scale_note: "Darker = more sales. Blank = not in November. Month: $429,560."
      },
      finding: "Mondays and Tuesdays brought in under $9,700 a day, less than half of any Saturday.",
      proof: [
        { figure: "$9,650 (Tue 4 Nov)", where: "Till daily sales summary (Excel) · sheet Nov-2025 · row 6, best Monday or Tuesday" },
        { figure: "$19,860 (Sat 8 Nov)", where: "Till daily sales summary (Excel) · sheet Nov-2025 · row 10, slowest Saturday" }
      ]
    },
    s_cal_wf: {
      type: "heatmap",
      branch: "b_wf_demand",
      width: "full",
      title: "Waterfront covers by day, November 2025",
      subtitle: "Guests served at the Waterfront location each day, counted by the till. Darker = more covers.",
      data: {
        rows: ["Week 1", "Week 2", "Week 3", "Week 4", "Week 5"],
        cols: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        values: [
          [null, null, null, null, null, 168, 131],
          [48, 53, 72, 88, 161, 177, 126],
          [53, 55, 73, 91, 161, 167, 128],
          [53, 58, 71, 90, 161, 175, 126],
          [52, 54, 72, 85, 163, 169, 129]
        ],
        unit: "covers",
        calendar: true,
        scale_note: "Darker = more covers. Blank = not in November. Month: 3,210 covers."
      },
      finding: "Waterfront served fewer than 60 covers on every Monday and Tuesday, and more than 160 on every Friday and Saturday.",
      proof: [
        { figure: "3,210 covers", where: "Till covers report, Waterfront (Excel) · sheet Nov-2025 · row 33 (November total)" },
        { figure: "48 covers on Mon 3 Nov", where: "Till covers report, Waterfront (Excel) · sheet Nov-2025 · row 5" }
      ]
    },
    s_bridge: {
      type: "waterfall",
      branch: "b_costs",
      width: "third",
      title: "Operating profit, FY2024 to FY2025",
      subtitle: "Operating profit = net sales minus food and drink, staff pay, rent, delivery app fees, card fees and other costs, before owner pay, interest and tax. Each step is the FY2025 change in that line.",
      data: {
        unit: "$",
        steps: [
          { label: "Profit FY2024", value: 615300, display: "$615,300", kind: "start" },
          { label: "Higher sales", value: 240000, display: "+$240,000", kind: "up" },
          { label: "Food and drink cost", value: -206100, display: "−$206,100", kind: "down" },
          { label: "Staff pay", value: -147300, display: "−$147,300", kind: "down" },
          { label: "Delivery app fees", value: -66240, display: "−$66,240", kind: "down" },
          { label: "Rent and occupancy", value: -10800, display: "−$10,800", kind: "down" },
          { label: "Card fees, other", value: -31200, display: "−$31,200", kind: "down" },
          { label: "Profit FY2025", value: 393660, display: "$393,660", kind: "end" }
        ]
      },
      finding: "Sales rose $240,000, but food and staff costs rose $353,400, so profit fell $221,640.",
      proof: [
        { figure: "$393,660", where: "Profit and loss by location FY2025 (Excel) · sheet Summary · row 41" },
        { figure: "$615,300", where: "Profit and loss FY2024 (PDF) · page 2 · line 38" }
      ]
    },
    s_prime_trend: {
      type: "line",
      branch: "b_food",
      width: "third",
      title: "Prime cost by month, FY2025 vs FY2024",
      subtitle: "Solid = FY2025, dashed = FY2024. Each point = food and drink plus staff pay for the month, divided by net sales for the month.",
      data: {
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        unit: "%",
        target: { value: 62, label: "Target 62%" },
        series: [
          {
            name: "FY2025",
            values: [64.2, 64.6, 65.1, 65.5, 65.8, 66.2, 66.4, 66.7, 67.3, 67.6, 67.9, 68.5],
            style: "solid"
          },
          {
            name: "FY2024",
            values: [61.6, 61.8, 62, 62.1, 62.3, 62, 62.2, 62.4, 62.5, 62.3, 62.4, 62.6],
            style: "dashed"
          }
        ]
      },
      finding: "Prime cost was above FY2024 in every month, rising from 64.2% in January to 68.5% in December.",
      proof: [
        { figure: "66.4% for FY2025", where: "Profit and loss FY2025 (PDF) · page 2 · lines 6–9" },
        { figure: "62.2% for FY2024", where: "Profit and loss FY2024 (PDF) · page 2 · lines 6–9" }
      ]
    },
    s_food_lines: {
      type: "hbars",
      branch: "b_food",
      width: "half",
      title: "Food and drink cost rise by category, FY2025 vs FY2024",
      subtitle: "Each bar = FY2025 food and drink bought for that category minus FY2024, adjusted for stock on hand.",
      data: {
        unit: "$",
        rows: [
          { label: "Beef and pork", value: 78400, display: "+$78,400", note: "Short rib price up 22%" },
          { label: "Seafood", value: 52900, display: "+$52,900", note: "Scallop and lobster prices up" },
          { label: "Poultry", value: 21600, display: "+$21,600" },
          { label: "Dairy and eggs", value: 18300, display: "+$18,300" },
          { label: "Produce", value: 14700, display: "+$14,700" },
          { label: "Beer and wine", value: 12800, display: "+$12,800" },
          { label: "Dry goods", value: 7400, display: "+$7,400" }
        ],
        total: { label: "Total rise", display: "+$206,100" }
      },
      finding: "Beef, pork and seafood made up $131,300 of the $206,100 rise.",
      proof: [
        { figure: "$78,400", where: "Supplier invoices FY2025 (Excel) · sheet By category · row 4" },
        { figure: "$52,900", where: "Supplier invoices FY2025 (Excel) · sheet By category · row 5" }
      ]
    },
    s_menu: {
      type: "quadrant",
      branch: "b_food",
      width: "half",
      title: "Menu: how often each dish sells vs profit per plate, FY2025",
      subtitle: "Across: share of all plates sold. Up: price minus food cost per plate. Lines: 5% of plates and $12 a plate.",
      data: {
        x_label: "Share of plates sold (%)",
        y_label: "Profit per plate after food cost ($)",
        x_split: 5,
        y_split: 12,
        quadrants: ["Rarely sold, good profit", "Often sold, good profit", "Rarely sold, low profit", "Often sold, low profit"],
        points: [
          { label: "Short rib", x: 6.8, y: 9.2 },
          { label: "Fish tacos", x: 8.1, y: 15.4 },
          { label: "Burger", x: 11.2, y: 13.1 },
          { label: "Lobster roll", x: 3.2, y: 8.6 },
          { label: "Seared scallops", x: 2.9, y: 10.4 },
          { label: "Roast chicken", x: 7.6, y: 14.8 },
          { label: "Grain bowl", x: 4.1, y: 16.2 },
          { label: "Pork chop", x: 5.6, y: 10.9 },
          { label: "Mussels", x: 3.8, y: 12.9 },
          { label: "Steak frites", x: 6.2, y: 11.4 },
          { label: "Crab cakes", x: 2.4, y: 11.1 }
        ]
      },
      finding: "Six beef, pork and seafood dishes now earn under $12 a plate; short rib, a top seller, earns $9.20.",
      proof: [
        { figure: "$9.20 a plate", where: "Dish costing sheet (Excel) · sheet Mains · row 12" },
        { figure: "6.8% of plates", where: "Till item sales FY2025 (Excel) · sheet Items · row 18" }
      ]
    },
    s_labor_week: {
      type: "bars",
      branch: "b_labor",
      width: "half",
      title: "Staff hours in an average week, FY2025 (all locations)",
      subtitle: "Solid = staff hours paid on that weekday (101,250 hours ÷ 52 weeks). Outline = hours that weekday's average sales would need at $48 of sales per staff hour, the FY2025 average.",
      data: {
        labels: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        unit: "hours",
        stacked: false,
        series: [
          {
            name: "Hours scheduled",
            values: [221, 226, 252, 268, 334, 356, 290],
            style: "solid"
          },
          {
            name: "Hours at $48 of sales per staff hour",
            values: [177, 187, 234, 262, 369, 405, 314],
            style: "outline"
          }
        ]
      },
      finding: "Mondays and Tuesdays ran 83 hours a week above that pace: 4,316 hours, $67,330 a year at $15.60 an hour.",
      proof: [
        { figure: "101,250 hours paid", where: "Payroll register FY2025 (Excel) · sheet Hours · row 1,204 (total)" },
        { figure: "$15.60 an hour", where: "Payroll summary FY2025 (PDF) · page 2 · line 18" }
      ]
    },
    s_locations: {
      type: "bullet",
      branch: "b_wf_costs",
      width: "third",
      title: "Prime cost by location vs 62% target, FY2025",
      subtitle: "Bar = food and drink plus staff pay, divided by net sales for each location. Tick = 62% target.",
      data: {
        rows: [
          { label: "Harbor St", actual: 63.8, target: 62, max: 80, display: "63.8%", target_display: "62.0%" },
          { label: "Pine Ave", actual: 65.1, target: 62, max: 80, display: "65.1%", target_display: "62.0%" },
          { label: "Waterfront", actual: 74.4, target: 62, max: 80, display: "74.4%", target_display: "62.0%" }
        ]
      },
      finding: "Waterfront ran 12.4 points over target; Harbor St and Pine Ave were within 3.1 points.",
      proof: [
        { figure: "74.4%", where: "Profit and loss by location FY2025 (Excel) · sheet Waterfront · row 12" },
        { figure: "63.8%", where: "Profit and loss by location FY2025 (Excel) · sheet Harbor St · row 12" }
      ]
    },
    s_delivery: {
      type: "flow",
      branch: "b_delivery",
      width: "third",
      title: "Delivery app orders: where the money went, FY2025",
      subtitle: "Delivery app sales = orders placed through third-party apps, before their fees. Commissions and fees come from the app payout statements.",
      data: {
        sources: [
          { label: "Delivery app sales", value: 972000, display: "$972,000" }
        ],
        sinks: [
          { label: "App commissions and fees", value: 218700, display: "$218,700", kind: "lose" },
          { label: "Food and packaging", value: 340200, display: "$340,200", kind: "lose" },
          { label: "Left for staff, rent and profit", value: 413100, display: "$413,100", kind: "keep" }
        ]
      },
      finding: "Apps kept $218,700, 22.5% of delivery sales, and delivery grew from 15% to 20% of all sales.",
      proof: [
        { figure: "$218,700", where: "Delivery app payout statements FY2025 (PDF) · page 1 · line 7" },
        { figure: "$972,000", where: "Delivery app payout statements FY2025 (PDF) · page 1 · line 3" }
      ]
    },
    s_cash_months: {
      type: "bars",
      branch: "b_capex",
      width: "half",
      title: "Money in and money out by month, FY2025",
      subtitle: "Solid = all bank receipts, including the $150,000 equipment loan in April. Outline = all bank payments, including equipment, loan repayments and owner draws.",
      data: {
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        unit: "$",
        stacked: false,
        series: [
          {
            name: "Money in",
            values: [361190, 346830, 399160, 562500, 428910, 437120, 452520, 444310, 380690, 377610, 440780, 505280],
            style: "solid"
          },
          {
            name: "Money out",
            values: [362770, 349500, 493860, 514180, 497360, 472940, 447170, 439580, 380790, 377950, 436320, 495930],
            style: "outline"
          }
        ]
      },
      finding: "Money out beat money in for 7 of 12 months; March to June carried $312,000 of Waterfront equipment.",
      proof: [
        { figure: "$493,860 out in March", where: "Bank statement Mar 2025 (PDF) · page 4 · total payments" },
        { figure: "$5,136,900 in", where: "Bank statements Jan–Dec 2025 (PDF) · monthly totals, year sum" }
      ]
    },
    s_cash_bridge: {
      type: "waterfall",
      branch: "b_debt",
      width: "third",
      title: "Why cash fell $131,450 in FY2025",
      subtitle: "Starts with cash in the bank on 1 Jan 2025 and ends with cash on 31 Dec 2025. Profit stands in for cash from trading; timing gaps sit in the last step.",
      data: {
        unit: "$",
        steps: [
          { label: "Cash at 1 Jan 2025", value: 214600, display: "$214,600", kind: "start" },
          { label: "Location profit", value: 393660, display: "+$393,660", kind: "up" },
          { label: "New equipment loan", value: 150000, display: "+$150,000", kind: "up" },
          { label: "Waterfront equipment", value: -312000, display: "−$312,000", kind: "down" },
          { label: "Loan repayments", value: -168000, display: "−$168,000", kind: "down" },
          { label: "Owner draws", value: -180000, display: "−$180,000", kind: "down" },
          { label: "Tax and deposit timing", value: -15110, display: "−$15,110", kind: "down" },
          { label: "Cash at 31 Dec 2025", value: 83150, display: "$83,150", kind: "end" }
        ]
      },
      finding: "Profit of $393,660 and a $150,000 loan came in, but $660,000 went on equipment, loan repayments and owner draws.",
      proof: [
        { figure: "$312,000", where: "Bank statements Mar–Jun 2025 (PDF) · equipment supplier payments, 9 lines" },
        { figure: "$168,000", where: "Loan statement 2025 (PDF) · page 1 · line 14" }
      ]
    },
    s_cash_weekly: {
      type: "line",
      branch: "b_draws",
      width: "third",
      title: "Cash in the bank each week, Q4 FY2025",
      subtitle: "Bank balance each Sunday, plus 31 Dec. Safe level = 16 days of average spending, the small-restaurant average found by the JPMorgan Chase Institute.",
      data: {
        labels: ["5 Oct", "12 Oct", "19 Oct", "26 Oct", "2 Nov", "9 Nov", "16 Nov", "23 Nov", "30 Nov", "7 Dec", "14 Dec", "21 Dec", "28 Dec", "31 Dec"],
        unit: "$",
        target: { value: 230941, label: "Safe level: 16 days of spending ($230,941)" },
        series: [
          {
            name: "Cash in the bank",
            values: [58900, 71400, 64800, 78200, 60300, 72600, 66100, 81900, 73800, 62400, 79800, 71500, 94300, 83150],
            style: "solid"
          }
        ]
      },
      finding: "Cash stayed far below the safe level all quarter and dipped after each $15,000 owner draw on the 1st of the month.",
      proof: [
        { figure: "$83,150", where: "Bank statement Dec 2025 (PDF) · page 3 · closing balance" },
        { figure: "$15,000 a month", where: "Bank statements Oct–Dec 2025 (PDF) · transfers to owners, 3 lines" }
      ]
    },
    s_payables: {
      type: "stacked_bar",
      branch: "b_bills",
      width: "half",
      title: "Unpaid supplier bills by age, 31 Dec 2025",
      subtitle: "Bills received and not yet paid, grouped by days since the bill date.",
      data: {
        categories: ["Meat and seafood supplier", "Broadline food supplier", "Produce supplier", "Beverage distributor", "Repairs and other"],
        buckets: ["0–30 days", "31–60 days", "61–90 days", "Over 90 days"],
        values: [
          [28400, 14900, 16200, 9800],
          [24100, 9600, 5200, 2100],
          [8900, 3200, 1400, 0],
          [9800, 4100, 2300, 1200],
          [4300, 1820, 1300, 0]
        ],
        unit: "$",
        total_label: "Total unpaid: $148,620"
      },
      finding: "$39,500 of bills were over 60 days old; $26,000 of that is with the meat and seafood supplier.",
      proof: [
        { figure: "$148,620", where: "Unpaid bills report 31 Dec 2025 (Excel) · sheet Ageing · row 22 (total)" },
        { figure: "$26,000", where: "Unpaid bills report 31 Dec 2025 (Excel) · sheet Ageing · row 4" }
      ]
    },
    s_wf_ladder: {
      type: "ladder",
      branch: "b_wf_costs",
      width: "third",
      title: "Waterfront: what is left from each sales dollar, FY2025",
      subtitle: "Each row takes one more cost away from net sales. Per cover = the row ÷ 36,000 covers.",
      data: {
        rows: [
          { label: "Net sales", display: "$990,000", pct: 100, per_unit: "$27.50" },
          { label: "After food and drink", display: "$627,660", pct: 63.4, per_unit: "$17.43" },
          { label: "After staff pay", display: "$253,440", pct: 25.6, per_unit: "$7.04" },
          { label: "After rent and occupancy", display: "$134,640", pct: 13.6, per_unit: "$3.74" },
          { label: "After delivery app fees", display: "$79,140", pct: 8, per_unit: "$2.20" },
          { label: "Location profit (after other costs)", display: "−$49,560", pct: -5, per_unit: "−$1.38", negative: true }
        ]
      },
      finding: "After every cost, Waterfront lost $49,560, $1.38 a cover; staff pay alone took 37.8% of its sales.",
      proof: [
        { figure: "−$49,560", where: "Profit and loss by location FY2025 (Excel) · sheet Waterfront · row 31" },
        { figure: "36,000 covers", where: "Till covers report FY2025 (Excel) · sheet Waterfront · row 14" }
      ]
    },
    s_daypart: {
      type: "heatmap",
      branch: "b_wf_demand",
      width: "half",
      title: "Waterfront covers by day and time, average week, Q4 FY2025",
      subtitle: "Average guests served in each part of the day, from the till. Darker = more covers.",
      data: {
        rows: ["Lunch 11–3", "Afternoon 3–5", "Dinner 5–9", "Late 9–11"],
        cols: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        values: [
          [14, 15, 19, 24, 39, 52, 49],
          [4, 5, 6, 7, 12, 22, 18],
          [30, 31, 41, 50, 94, 81, 55],
          [3, 4, 6, 8, 16, 16, 6]
        ],
        unit: "covers",
        scale_note: "Darker = more covers. Week total: 727 covers."
      },
      finding: "Friday and Saturday dinners alone served 175 covers a week; Monday and Tuesday dinners served 61.",
      proof: [
        { figure: "727 covers a week", where: "Till covers by hour, Waterfront (Excel) · sheet Q4-2025 · row 30" }
      ]
    },
    s_options: {
      type: "table",
      branch: "b_wf_exit",
      width: "half",
      title: "Waterfront: three options compared",
      subtitle: "Profit effect per year compared with FY2025. Fix figures are estimates; the exit fee is from the rent contract.",
      data: {
        columns: ["Option", "Profit effect per year", "One-off cost", "Main risk"],
        rows: [
          ["Do nothing", "−$49,560 (the loss continues)", "$0", "The loss may grow"],
          ["Fix: fewer slow-day hours, re-priced dishes", "+$63,360 [est]", "$12,000 [est]", "Needs 6 months to prove"],
          ["Close and pay the exit fee", "+$49,560", "$186,000", "Lose $990,000 of sales"]
        ]
      },
      finding: "Fixing is worth more each year than closing, and avoids the $186,000 exit fee.",
      proof: [
        { figure: "$186,000 exit fee", where: "Rent contract, Waterfront (PDF) · page 9 · clause 14" },
        { figure: "74.4% prime cost", where: "Profit and loss by location FY2025 (Excel) · sheet Waterfront · row 12" }
      ]
    }
  },
  questions: [
    {
      id: "q1",
      question: "Why did profit fall when sales went up?",
      answer: "Food and staff costs grew much faster than sales, so profit fell $221,640 even though sales rose $240,000.",
      issue_tree: [
        { id: "b_food", label: "Food and drink costs rose faster than menu prices", status: "proved", figure: "+2.7 pts" },
        { id: "b_labor", label: "Staff hours did not follow sales on slow days", status: "proved", figure: "4,316 extra hours" },
        { id: "b_delivery", label: "Delivery app fees took a bigger share", status: "proved", figure: "+$66,240" },
        { id: "b_costs", label: "Rent and other costs jumped", status: "disproved", figure: "+$42,000, in line with sales" },
        { id: "b_waste", label: "Food is being wasted or lost", status: "cant_tell", figure: "No waste records kept" }
      ],
      hero: "s_cal_prime",
      order: ["s_cal_prime", "s_bridge", "s_prime_trend", "s_delivery", "s_food_lines", "s_labor_week", "s_menu"],
      kpis: ["net_sales", "prime_cost_pct", "food_cost_pct", "labor_cost_pct", "avg_check"],
      solutions_panel: {
        bottom_line: "Profit fell $221,640 because food and staff costs grew faster than sales. Re-price six dishes and fix the Monday and Tuesday rota first.",
        what_went_wrong: [
          { text: "Food and drink cost rose from 31.2% to 33.9% of sales", figure: "+2.7 pts", tag: "D" },
          { text: "Mondays and Tuesdays carried more staff hours than their sales needed", figure: "4,316 hours ($67,330)", tag: "D" },
          { text: "Delivery app fees rose as delivery grew to 20% of sales", figure: "+$66,240", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Re-price the 6 beef, pork and seafood dishes that earn under $12 a plate",
            owner: "Head chef and owner",
            target: "Food and drink cost back to 32.0% of sales",
            by: "31 Dec 2026",
            strength: "strong",
            why: "Beef, pork and seafood caused $131,300 of the $206,100 rise, and short rib now earns $9.20 a plate.",
            proof: [
              { figure: "$131,300", where: "Supplier invoices FY2025 (Excel) · sheet By category · rows 4–5" },
              { figure: "$9.20 a plate", where: "Dish costing sheet (Excel) · sheet Mains · row 12" }
            ]
          },
          {
            rank: 2,
            text: "Cut 60 staff hours a week on Mondays and Tuesdays across the three locations",
            owner: "General manager",
            target: "−3,120 hours a year, about $48,672",
            by: "30 Nov 2026",
            strength: "strong",
            why: "Mondays and Tuesdays ran 83 hours a week above the FY2025 average pace of $48 of sales per staff hour.",
            proof: [
              {
                figure: "221 + 226 hours",
                where: "Payroll register FY2025 (Excel) · sheet Hours by weekday · rows 2–3 (Mon, Tue; pace 177 + 187)"
              },
              { figure: "$15.60 an hour", where: "Payroll summary FY2025 (PDF) · page 2 · line 18" }
            ]
          },
          {
            rank: 3,
            text: "Move regular delivery customers to your own online ordering link and drop to a lower-fee app plan",
            owner: "Owner",
            target: "App fees at 18% of delivery sales or less",
            by: "31 Mar 2027",
            strength: "moderate",
            why: "Apps kept $218,700, 22.5% of delivery sales, and delivery is now 20% of all sales.",
            proof: [
              { figure: "$218,700", where: "Delivery app payout statements FY2025 (PDF) · page 1 · line 7" }
            ]
          },
          {
            rank: 4,
            text: "Keep a daily waste log in each kitchen for 8 weeks",
            owner: "Sous chefs",
            target: "Waste weighed and logged every day",
            by: "31 Dec 2026",
            strength: "weak",
            why: "We cannot tell how much food is wasted, because no waste records were kept.",
            proof: [
              { figure: "0 of 3 kitchens", where: "Files received for this review (list) · item 7, kitchen waste logs" }
            ]
          }
        ],
        turnaround: "If food and drink cost returns to 32.0% (A) and 60 slow-day hours a week are cut (A), operating profit rises by about $141,012 a year (A): $92,340 from food and $48,672 from hours.",
        verdict: "Fixable within two quarters without new money, if guest numbers hold after the price change.",
        only_if: [
          "Covers stay within 3% of FY2025 after the price change",
          "Monday and Tuesday hours stay cut for at least 3 months",
          "Supplier prices rise no more than 5% in 2027"
        ]
      },
      radar: [
        {
          headline: "Cash would cover only 6 days of spending",
          figure: "6 days ($83,150)",
          why: "Small restaurants hold about 16 days on average. One slow week could leave payroll short.",
          proof: [
            { figure: "$83,150", where: "Bank statement Dec 2025 (PDF) · page 3 · closing balance" }
          ],
          next: "Plan cash 13 weeks ahead before the January rent is due."
        },
        {
          headline: "$39,500 of supplier bills are over 60 days old",
          figure: "$39,500",
          why: "Suppliers may move you to cash on delivery, which would squeeze cash further.",
          proof: [
            { figure: "$26,000", where: "Unpaid bills report 31 Dec 2025 (Excel) · sheet Ageing · row 4, meat and seafood supplier" }
          ],
          next: "Agree a payment plan with the meat and seafood supplier this month."
        }
      ],
      solutions: ["sol_kitchen", "sol_labor"]
    },
    {
      id: "q2",
      question: "Why is cash so tight when we made a profit?",
      answer: "Cash fell $131,450 because equipment, loan repayments and owner draws took $660,000 while profit fell.",
      issue_tree: [
        { id: "b_costs", label: "Trading profit fell as costs rose", status: "proved", figure: "−$221,640" },
        { id: "b_capex", label: "Waterfront patio and kitchen equipment were paid from cash", status: "proved", figure: "$312,000" },
        { id: "b_debt", label: "Loan repayments were larger than new borrowing", status: "proved", figure: "−$18,000 net" },
        { id: "b_draws", label: "Owner draws took a large share of profit", status: "proved", figure: "$180,000 (46% of profit)" },
        { id: "b_bills", label: "We pay suppliers too quickly", status: "disproved", figure: "$39,500 over 60 days old" }
      ],
      hero: "s_cal_sales",
      order: ["s_cal_sales", "s_cash_bridge", "s_cash_weekly", "s_payables", "s_cash_months", "s_bridge"],
      kpis: ["cash_days", "net_sales", "prime_cost_pct", "labor_cost_pct"],
      solutions_panel: {
        bottom_line: "Cash fell $131,450 to $83,150, only 6 days of spending. Equipment, loan repayments and owner draws took $660,000 while profit fell. Cut draws and plan cash weekly.",
        what_went_wrong: [
          { text: "Waterfront patio and kitchen equipment paid from cash", figure: "$312,000", tag: "V" },
          { text: "Loan repayments were larger than the new loan", figure: "−$18,000 net", tag: "D" },
          { text: "Owner draws took 46% of profit", figure: "$180,000", tag: "V" },
          { text: "Trading profit fell", figure: "−$221,640", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Cut owner draws from $15,000 to $7,500 a month until cash covers 16 days of spending",
            owner: "Owners",
            target: "Cash at $230,941 or more",
            by: "30 Jun 2027",
            strength: "strong",
            why: "Draws of $180,000 took 46% of profit while cash fell to 6 days of spending.",
            proof: [
              { figure: "$180,000", where: "Bank statements 2025 (PDF) · transfers to owners, 12 lines" },
              { figure: "$83,150", where: "Bank statement Dec 2025 (PDF) · page 3 · closing balance" }
            ]
          },
          {
            rank: 2,
            text: "Agree a 6-month payment plan for the $39,500 of bills over 60 days old",
            owner: "Owner and bookkeeper",
            target: "No bills over 60 days old",
            by: "31 Dec 2026",
            strength: "strong",
            why: "$26,000 of those bills are with the meat and seafood supplier, who could stop giving credit.",
            proof: [
              { figure: "$39,500", where: "Unpaid bills report 31 Dec 2025 (Excel) · sheet Ageing · rows 4–8, columns E–F" }
            ]
          },
          {
            rank: 3,
            text: "Ask the bank to spread the equipment loan over 5 years instead of 3",
            owner: "Owner",
            target: "Loan repayments under $10,000 a month",
            by: "31 Jan 2027",
            strength: "moderate",
            why: "Repayments of $168,000 were larger than the $150,000 new loan.",
            proof: [
              { figure: "$168,000", where: "Loan statement 2025 (PDF) · page 1 · line 14" }
            ]
          },
          {
            rank: 4,
            text: "Plan cash 13 weeks ahead and review it every Monday",
            owner: "Bookkeeper",
            target: "A 13-week plan, updated weekly",
            by: "30 Nov 2026",
            strength: "weak",
            why: "Cash stayed far below the safe level of $230,941 in every week of Q4.",
            proof: [
              { figure: "$94,300 highest week", where: "Bank statement Dec 2025 (PDF) · page 2 · balance on 28 Dec" }
            ]
          }
        ],
        turnaround: "Halving draws keeps $90,000 a year in the business (A). With the profit fixes from the profit question, about $141,012 a year (A), cash could pass $230,941 in about 8 months (A).",
        verdict: "Tight but recoverable: no new loan is needed if draws are cut and the profit fixes land.",
        only_if: [
          "No other large equipment is bought before cash reaches 16 days of spending",
          "Suppliers accept the payment plan",
          "The profit fixes are in place by March 2027"
        ]
      },
      radar: [
        {
          headline: "Waterfront lost money after all costs",
          figure: "−$49,560",
          why: "This question is about cash, but the Waterfront loss takes about $4,130 a month.",
          proof: [
            { figure: "−$49,560", where: "Profit and loss by location FY2025 (Excel) · sheet Waterfront · row 31" }
          ],
          next: "Open the question: should we close the Waterfront location?"
        },
        {
          headline: "Comps and voids reached 2.4% of sales",
          figure: "$116,640",
          why: "Each point of sales given away costs $48,600 a year. We flag anything above 2% (our rule): it often means comps are given without a manager's approval.",
          proof: [
            { figure: "$116,640", where: "Till discounts and voids report FY2025 (Excel) · sheet Summary · row 9" }
          ],
          next: "Require a manager code for every comp over $25."
        }
      ],
      solutions: ["sol_labor", "sol_kitchen"]
    },
    {
      id: "q3",
      question: "Should we close the Waterfront location?",
      answer: "Not yet: Waterfront lost $49,560, but closing costs a $186,000 exit fee, and the loss comes from slow Mondays and Tuesdays and low dish prices, which can be fixed.",
      issue_tree: [
        { id: "b_wf_costs", label: "Waterfront costs are too high for its sales", status: "proved", figure: "74.4% prime cost" },
        { id: "b_wf_demand", label: "Waterfront is busy only at weekends", status: "proved", figure: "53 covers a day on Mon–Tue" },
        {
          id: "b_food",
          label: "Waterfront dishes are priced too low for their food cost",
          status: "proved",
          figure: "36.6% vs 32.9% at Harbor St"
        },
        { id: "b_wf_exit", label: "Closing now would save money", status: "disproved", figure: "$186,000 exit fee" },
        { id: "b_wf_trend", label: "Waterfront is improving month by month", status: "cant_tell", figure: "Open only 14 months" }
      ],
      hero: "s_cal_wf",
      order: ["s_cal_wf", "s_wf_ladder", "s_locations", "s_options", "s_daypart", "s_menu"],
      kpis: ["prime_cost_pct", "avg_check", "net_sales", "food_cost_pct"],
      solutions_panel: {
        bottom_line: "Do not close Waterfront yet. It lost $49,560 in FY2025, but closing costs a $186,000 exit fee. Fix its slow days and dish prices first, and decide on 30 Jun 2027.",
        what_went_wrong: [
          { text: "Waterfront prime cost against the 62% target", figure: "74.4%", tag: "D" },
          { text: "Waterfront lost money after all costs", figure: "−$49,560", tag: "D" },
          { text: "Mondays and Tuesdays averaged very few guests", figure: "53 covers a day", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Open Waterfront Wednesday to Sunday only, closing Mondays and Tuesdays, from January",
            owner: "General manager",
            target: "Waterfront prime cost at 68% by June 2027",
            by: "31 Jan 2027",
            strength: "strong",
            why: "Mondays and Tuesdays averaged 53 covers a day, while every Friday and Saturday passed 160.",
            proof: [
              { figure: "3,210 covers", where: "Till covers report, Waterfront (Excel) · sheet Nov-2025 · row 33 (November total)" },
              { figure: "37.8% staff pay", where: "Profit and loss by location FY2025 (Excel) · sheet Waterfront · row 9" }
            ]
          },
          {
            rank: 2,
            text: "Bring Waterfront dish prices up to the group menu",
            owner: "Head chef and owner",
            target: "Waterfront food cost from 36.6% to 33.0%",
            by: "31 Dec 2026",
            strength: "strong",
            why: "Waterfront food cost is 36.6% against 32.9% at Harbor St, and its sales per cover are $27.50 against $30.00 for the group.",
            proof: [
              { figure: "36.6%", where: "Profit and loss by location FY2025 (Excel) · sheet Waterfront · row 7" },
              { figure: "$27.50 a cover", where: "Till covers report FY2025 (Excel) · sheet Waterfront · row 14" }
            ]
          },
          {
            rank: 3,
            text: "Decide on 30 Jun 2027: close only if Waterfront prime cost is still above 68%",
            owner: "Owners",
            target: "A written decision by 30 Jun 2027",
            by: "30 Jun 2027",
            strength: "moderate",
            why: "Closing now costs a $186,000 exit fee to stop a loss of $49,560 a year.",
            proof: [
              { figure: "$186,000", where: "Rent contract, Waterfront (PDF) · page 9 · clause 14" }
            ]
          },
          {
            rank: 4,
            text: "Ask the landlord whether the space can be sublet",
            owner: "Owner",
            target: "A written answer from the landlord",
            by: "31 Mar 2027",
            strength: "weak",
            why: "Clause 14 of the rent contract sets the $186,000 exit fee; subletting might lower it.",
            proof: [
              { figure: "Clause 14", where: "Rent contract, Waterfront (PDF) · page 9" }
            ]
          }
        ],
        turnaround: "If Waterfront prime cost falls to 68.0% on the same sales (A), its result moves from −$49,560 to about +$13,800 a year (A), and the $186,000 exit fee is avoided.",
        verdict: "Fix first. Close only if the fix has not worked by 30 Jun 2027.",
        only_if: ["Friday and Saturday covers hold above 150", "The rent contract allows a 5-day week (clause 9)", "Waterfront prime cost is reported every week"]
      },
      radar: [
        {
          headline: "Cash would cover only 6 days of spending",
          figure: "6 days ($83,150)",
          why: "Small restaurants hold about 16 days on average. One slow week could leave payroll short.",
          proof: [
            { figure: "$83,150", where: "Bank statement Dec 2025 (PDF) · page 3 · closing balance" }
          ],
          next: "Plan cash 13 weeks ahead before the January rent is due."
        },
        {
          headline: "Comps and voids reached 2.4% of sales",
          figure: "$116,640",
          why: "Each point of sales given away costs $48,600 a year. We flag anything above 2% (our rule): it often means comps are given without a manager's approval.",
          proof: [
            { figure: "$116,640", where: "Till discounts and voids report FY2025 (Excel) · sheet Summary · row 9" }
          ],
          next: "Require a manager code for every comp over $25."
        }
      ],
      solutions: ["sol_labor", "sol_kitchen"]
    }
  ],
  solutions: {
    sol_kitchen: {
      problem: "Food and drink cost rose 2.7 points and nobody sees it until the books close",
      tab: "Food cost seen too late",
      name: "Daily kitchen cost tracker",
      kinds: ["software", "ai_assistant", "connection", "sensor"],
      why_it_keeps_happening: {
        text: "Supplier prices change every week, but food cost is only worked out when the month is closed, weeks later. By then the money is spent and the menu prices are old.",
        proof: [
          { figure: "+$206,100", where: "Supplier invoices FY2025 vs FY2024 (Excel) · sheet By category · row 11 (total rise)" }
        ]
      },
      cost_of_waiting: {
        text: "If food and drink cost stays at 33.9% instead of the FY2024 level of 31.2%, the gap costs this much over the next 12 months.",
        figure: "$131,220",
        tag: "D",
        basis: "2.7 points × FY2025 net sales of $4,860,000"
      },
      without_software: [
        "Count the 20 most costly items every Monday and compare with what the till says was sold.",
        "Re-cost the menu whenever a supplier price moves more than 5%.",
        "Keep a paper waste sheet by the dish pit and add it up every week."
      ],
      what_it_does: [
        "Reads every supplier bill (photo, email or PDF) and updates the cost of each dish the same day.",
        "Each morning, compares what the till says was sold with what the kitchen used, for each location.",
        "Sends the chef a 7 a.m. message: yesterday's food cost, the gap to target, and the 3 items behind it.",
        "An optional scale by the dish pit weighs what is thrown away and asks why, in one tap."
      ],
      before: "Before: the owner learns the food cost weeks after the month ends.",
      after: "After: at 7 a.m. the chef sees that yesterday's food cost was 34.6%, 2.6 points over target, mostly from short rib portions.",
      strength: "moderate",
      change_mind: "If the daily numbers show food cost is high because menu prices are old, not because of waste or buying, the tracker would save less. Then re-pricing dishes matters more.",
      projection: {
        baseline: {
          food_cost: { label: "Food and drink cost (FY2025)", value: 1647540, display: "$1,647,540", tag: "D" },
          food_pct: { label: "Food and drink cost as % of net sales", value: 33.9, display: "33.9%", tag: "D" },
          admin_hours: { label: "Hours a month on supplier bills, stock counts and cost sheets (3 kitchens)", value: 90, display: "90 hours", tag: "A" },
          admin_saved: { label: "Share of that time the tracker saves", value: 70, display: "70%", tag: "A" },
          fte_hours: { label: "Hours in one full-time month (US)", value: 160, display: "160 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Cut in food and drink spend",
            min: 1,
            max: 6,
            step: 0.5,
            default: 3,
            unit: "%",
            source: "Published range 2–6% (Leanpath) and 2–8% (Winnow), both the companies' own figures; 1% is our cautious floor",
            url: "https://www.leanpath.com/"
          },
          {
            id: "adoption",
            label: "How fully the kitchens use it",
            min: 40,
            max: 100,
            step: 10,
            default: 80,
            unit: "%",
            source: "Tivor assumption: share of days the morning check is acted on"
          },
          {
            id: "months",
            label: "Months to go live",
            min: 2,
            max: 6,
            step: 1,
            default: 3,
            unit: "months",
            source: "Tivor engineering estimate (A): 6–10 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build."
          }
        ],
        scenarios: {
          cautious: { effect: 1.5, adoption: 60, months: 4 },
          expected: { effect: 3, adoption: 80, months: 3 },
          ambitious: { effect: 5, adoption: 100, months: 2 }
        },
        outputs: [
          {
            id: "problem",
            label: "Food and drink cost as % of sales",
            before: "b.food_pct",
            after: "b.food_pct*(1-l.effect/100*l.adoption/100)",
            format: "pct1"
          },
          { id: "gain", label: "Extra profit per year", formula: "b.food_cost*l.effect/100*l.adoption/100", format: "money" },
          {
            id: "revenue",
            label: "Revenue effect per year",
            formula: "0",
            format: "money",
            note: "None counted: this saves cost, it does not add sales."
          },
          { id: "hours", label: "Staff hours freed per month", formula: "b.admin_hours*b.admin_saved/100*l.adoption/100", format: "hours" },
          {
            id: "people",
            label: "= full-time people",
            formula: "o.hours/b.fte_hours",
            format: "people1",
            note: "Redeploy or reduce: your choice"
          },
          {
            id: "payback",
            label: "Pays for itself in",
            formula: "l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)",
            format: "months", note: "Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off."
          }
        ],
        curve: {
          months: 24,
          monthly_gain: "o.gain/12",
          golive: "l.months",
          build_cost: "(build.cost_low+build.cost_high)/2",
          running_monthly: "build.running_monthly"
        },
        assumptions: [
          {
            text: "Food and drink spend falls 1–6% once daily tracking is in use",
            source: "Leanpath home page: \"Cut food purchases by 2–6% by reducing food waste\" (the company's own figure); Winnow home page: clients \"cut food costs by 2 to 8%\", payback \"usually inside 6 to 12 months\" (the company's own figures)",
            url: "https://www.leanpath.com/"
          },
          {
            text: "Kitchens that measure and act on waste cut it by about a quarter in the first year",
            source: "Champions 12.3, The Business Case for Reducing Food Loss and Waste: Restaurants (2019): 114 restaurants, kitchen waste down 26% on average in year one, over 75% recovered their spend",
            url: "https://sustainablebrands.com/read/org-governance/champions-12-3-restaurants-realize-7-1-roi-by-reducing-food-waste"
          },
          {
            text: "90 hours a month on bills, counts and cost sheets today, and 70% of it saved",
            source: "Tivor estimate [est], to be confirmed with your kitchen managers"
          },
          { text: "One full-time month = 160 hours", source: "Tivor assumption (US)" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 24000,
        cost_high: 36000,
        cost_display: "$24,000–$36,000 (sample) [est]",
        running_monthly: 450,
        running_display: "$450 a month (sample) [est]",
        weeks: "6–10 weeks",
        includes: [
          "Connection to the till and to supplier bills (photo, email or PDF)",
          "Daily food cost per location and per dish",
          "7 a.m. message to the chef and the owner",
          "Waste scale at each dish pit, supplied and fitted by Tivor",
          "Setup and staff training"
        ],
      },
      fair_note: "Tivor builds this and supplies and fits the waste scales. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.",
      cta: "Request a quote"
    },
    sol_labor: {
      problem: "Staff hours do not follow sales: Mondays and Tuesdays carry 83 extra hours a week",
      tab: "Staff hours above sales",
      name: "Sales-led staff rota",
      kinds: ["software", "ai_assistant", "automation", "connection"],
      why_it_keeps_happening: {
        text: "The rota is copied from last week. Nobody checks it against the expected sales for each day, so slow Mondays get nearly the same team as busy days.",
        proof: [
          {
            figure: "221 vs 177 hours",
            where: "Payroll register FY2025 (Excel) · sheet Hours by weekday · row 2 (Mondays: scheduled vs needed)"
          }
        ]
      },
      cost_of_waiting: {
        text: "The extra Monday and Tuesday hours cost this much over the next 12 months if nothing changes.",
        figure: "$67,330",
        tag: "D",
        basis: "4,316 extra hours a year × $15.60 average staff cost per hour (FY2025 payroll)"
      },
      without_software: [
        "Set a sales-per-staff-hour target for each part of the day and build the rota from it.",
        "Send staff home early when sales by 2 p.m. are behind the plan.",
        "Every Monday, compare last week's hours with last week's sales."
      ],
      what_it_does: [
        "Forecasts covers for each part of the day from till history, weather and local events.",
        "Drafts next week's rota to hit the sales-per-hour target, for the manager to approve.",
        "At 2 p.m. on a slow day, tells the manager and suggests who could leave early.",
        "Reads time-clock punches so planned and actual hours are compared every day."
      ],
      before: "Before: the manager copies last week's rota and finds out at payroll that hours ran over.",
      after: "After: on Sunday the manager approves a rota drafted from the forecast, and gets a 2 p.m. nudge on slow days.",
      strength: "strong",
      change_mind: "If Monday and Tuesday guests drop once rotas are cut and service slows, the saving would be smaller. Compare guest counts for 8 weeks after the change.",
      projection: {
        baseline: {
          sales: { label: "Net sales (FY2025)", value: 4860000, display: "$4,860,000", tag: "V" },
          labor_pct: { label: "Labor cost as % of net sales", value: 32.5, display: "32.5%", tag: "D" },
          slack: { label: "Measured staff-cost slack: 4,316 extra hours a year × $15.60", value: 67330, display: "$67,330", tag: "D" },
          sched_hours: { label: "Manager hours a month spent on rotas (3 locations)", value: 52, display: "52 hours", tag: "A" },
          sched_saved: { label: "Share of rota time saved", value: 80, display: "80%", tag: "A" },
          fte_hours: { label: "Hours in one full-time month (US)", value: 160, display: "160 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Labor cost cut (points of sales)",
            min: 1,
            max: 4,
            step: 0.5,
            default: 1,
            unit: "pts",
            source: "Published range 1–4 points of sales (7shifts founder, 2019, the company's own figure). Only your measured slack counts: $67,330, about 1.4 points of sales, from your own records (capped by your own numbers)",
            url: "https://flanagan.ca/blog/7shifts-making-life-easier-for-hard-working-restaurant-managers"
          },
          {
            id: "adoption",
            label: "Share of shifts planned with it",
            min: 40,
            max: 100,
            step: 10,
            default: 80,
            unit: "%",
            source: "Tivor assumption"
          },
          {
            id: "months",
            label: "Months to go live",
            min: 2,
            max: 6,
            step: 1,
            default: 3,
            unit: "months",
            source: "Tivor engineering estimate (A): 6–9 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build."
          }
        ],
        scenarios: {
          cautious: { effect: 1, adoption: 50, months: 4 },
          expected: { effect: 1, adoption: 80, months: 3 },
          ambitious: { effect: 1.5, adoption: 100, months: 2 }
        },
        outputs: [
          {
            id: "problem",
            label: "Labor cost as % of sales",
            before: "b.labor_pct",
            after: "b.labor_pct-min(b.sales*l.effect/100*l.adoption/100, b.slack)/b.sales*100",
            format: "pct1"
          },
          { id: "gain", label: "Extra profit per year", formula: "min(b.sales*l.effect/100*l.adoption/100, b.slack)", format: "money", note: "Never more than the $67,330 of measured slack." },
          {
            id: "revenue",
            label: "Revenue effect per year",
            formula: "0",
            format: "money",
            note: "None counted: better-staffed weekends may lift sales, but we leave that out."
          },
          {
            id: "hours",
            label: "Manager hours freed per month",
            formula: "b.sched_hours*b.sched_saved/100*l.adoption/100",
            format: "hours"
          },
          {
            id: "people",
            label: "= full-time people",
            formula: "o.hours/b.fte_hours",
            format: "people1",
            note: "Redeploy or reduce: your choice"
          },
          {
            id: "payback",
            label: "Pays for itself in",
            formula: "l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)",
            format: "months", note: "Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off."
          }
        ],
        curve: {
          months: 24,
          monthly_gain: "o.gain/12",
          golive: "l.months",
          build_cost: "(build.cost_low+build.cost_high)/2",
          running_monthly: "build.running_monthly"
        },
        assumptions: [
          {
            text: "Labor cost falls 1–4 points of sales with forecast-based rotas",
            source: "7shifts founder, quoted by Flanagan Foodservice (19 Nov 2019): labor cost falls 1 to 4 points of sales (the company's own figure)",
            url: "https://flanagan.ca/blog/7shifts-making-life-easier-for-hard-working-restaurant-managers"
          },
          {
            text: "Your measured slack: 4,316 hours, $67,330 a year, about 1.4 points of sales",
            source: "Payroll register FY2025 and till sales (this dashboard)"
          },
          {
            text: "For scale: profitable full-service restaurants ran labor at 34.2% of sales in 2024, loss-makers at 42.9%",
            source: "National Restaurant Association (8 Oct 2025): profitable full-service restaurants ran labor at 34.2% of sales in 2024, loss-makers at 42.9%",
            url: "https://restaurant.org/research-and-media/research/restaurant-economic-insights/analysis-commentary/elevated-labor-costs-had-a-significant-impact-on-restaurant-profitability-in-2024/"
          },
          {
            text: "52 manager hours a month on rotas today, 80% of it saved",
            source: "Tivor estimate [est], to be confirmed with your managers"
          },
          { text: "One full-time month = 160 hours", source: "Tivor assumption (US)" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 28000,
        cost_high: 40000,
        cost_display: "$28,000–$40,000 (sample) [est]",
        running_monthly: 600,
        running_display: "$600 a month (sample) [est]",
        weeks: "6–9 weeks",
        includes: [
          "Connection to the till and the time clock",
          "Covers forecast for each part of the day",
          "Draft rota for the manager to approve",
          "2 p.m. slow-day text message",
          "Setup and training"
        ] },
      fair_note: "Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You're free to use any provider.",
      cta: "Request a quote"
    }
  },
  caveats: [
    "All figures on this page are made-up sample data for design. They are not a real business.",
    "Prime cost by day uses daily till sales and daily food use from stock counts; daily figures are close to, but not exactly, the monthly books.",
    "The cash steps use location profit as a stand-in for cash from trading. Timing gaps (sales tax, deposits) are shown as one step.",
    "\"Hours at $48 of sales per staff hour\" uses the FY2025 average for all days. Slow days need a minimum crew, so not every extra hour can be cut.",
    "The Waterfront fix figure (+$63,360 a year) is an estimate (A): it assumes prime cost falls to 68.0% on the same sales.",
    "The 16-day safe cash level is the small-restaurant average from the JPMorgan Chase Institute (2016 data). Your bank may expect more.",
    "This is not an audit."
  ],
  research: {
    sources: [
      {
        title: "National Restaurant Association: Elevated labor costs had a significant impact on restaurant profitability in 2024 (8 Oct 2025)",
        url: "https://restaurant.org/research-and-media/research/restaurant-economic-insights/analysis-commentary/elevated-labor-costs-had-a-significant-impact-on-restaurant-profitability-in-2024/"
      },
      {
        title: "National Restaurant Association: Restaurant operators kept food cost ratios in check in 2024 (10 Sep 2025)",
        url: "https://restaurant.org/research-and-media/research/restaurant-economic-insights/analysis-commentary/restaurant-operators-kept-food-cost-ratios-in-check-in-2024/"
      },
      {
        title: "JPMorgan Chase Institute: cash buffer days for small businesses (21 Sep 2016)",
        url: "https://www.jpmorganchase.com/institute/news-events/financial-health-of-usa-small-businesses-new-data"
      },
      {
        title: "Champions 12.3: The Business Case for Reducing Food Loss and Waste: Restaurants (2019), as reported by Sustainable Brands",
        url: "https://sustainablebrands.com/read/org-governance/champions-12-3-restaurants-realize-7-1-roi-by-reducing-food-waste"
      },
      { title: "Leanpath home page (the company's own figures)", url: "https://www.leanpath.com/" },
      { title: "Winnow home page (the company's own figures)", url: "https://www.winnowsolutions.com/" },
      {
        title: "7shifts founder quoted by Flanagan Foodservice (19 Nov 2019; the company's own figure)",
        url: "https://flanagan.ca/blog/7shifts-making-life-easier-for-hard-working-restaurant-managers"
      },
      { title: "DoorDash merchant pricing", url: "https://merchants.doordash.com/en-us/products/pricing" },
      {
        title: "Toast: How to use the Toast reporting dashboard",
        url: "https://support.toasttab.com/en/article/How-to-Use-the-Toast-Reporting-Dashboard"
      },
      { title: "Restaurant365: Flash Report", url: "https://docs.restaurant365.com/docs/flash-report" },
      {
        title: "Lightspeed Restaurant (K-Series): hourly performance heat map",
        url: "https://k-series-support.lightspeedhq.com/hc/articles/18234292249883"
      }
    ]
  }
});
