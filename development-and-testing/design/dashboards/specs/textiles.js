// Industry pack: textiles (Textiles & apparel). SAMPLE DATA ONLY: every name and number is made up.
// Format: design/dashboards/SPEC.md section 3. Research and citations: docs/80-industries/textiles.md
// Waterfall steps carry signed values (down steps are negative). Money display strings use Indian grouping.
PGD.add({
  id: "textiles",
  label: "Textiles & apparel",
  client: {
    name: "Sample Textiles Pvt Ltd",
    country: "IN",
    currency: "INR",
    locale: "en-IN",
    note: "Made-up client: knitwear maker (tees, polos, hoodies) for EU, US, UK and Indian brands"
  },
  period: {
    current: "FY 2025-26",
    options: ["FY 2023-24", "FY 2024-25", "FY 2025-26", "Q1 FY 2026-27 (partial)", "All 3 years"]
  },
  trust: "single",
  layout: "story",
  motif: { pattern: "woven-crosshatch", glyph: "spool" },
  hero_type: "waterfall",
  vocabulary: {
    unit: "piece",
    units: "pieces",
    order: "order",
    orders: "orders",
    style: "style",
    line: "line",
    lines: "lines",
    buyer: "buyer"
  },
  kpis: [
    {
      id: "k_cpp",
      label: "Cost per piece",
      value: "₹139.10",
      tag: "D",
      definition: "All order costs ÷ pieces shipped",
      delta: "₹10.70 above the costed ₹128.40",
      metric: "cost_per_unit"
    },
    {
      id: "k_eff",
      label: "Sewing efficiency",
      value: "46%",
      tag: "D",
      definition: "Standard minutes made ÷ minutes paid on sewing lines",
      delta: "Costed at 55%",
      metric: "sewing_efficiency"
    },
    {
      id: "k_fabric",
      label: "Fabric per piece",
      value: "211 g",
      tag: "D",
      definition: "Fabric kg issued to cutting ÷ pieces shipped",
      delta: "Costed 198 g",
      metric: "fabric_per_unit"
    },
    {
      id: "k_ontime",
      label: "Orders shipped on time",
      value: "78%",
      tag: "D",
      definition: "Orders shipped by the buyer’s date ÷ all orders (114 of 146)",
      delta: "9 orders went partly by air",
      metric: "on_time_orders_pct"
    },
    {
      id: "k_stock",
      label: "Fabric and yarn stock",
      value: "79 days",
      tag: "D",
      definition: "Stock value ÷ fabric and trims used per day",
      delta: "Target 45 days",
      metric: "stock_days"
    },
    {
      id: "k_days",
      label: "Days to get paid",
      value: "70 days",
      tag: "D",
      definition: "Money owed by buyers ÷ sales per day",
      delta: "Up from 64 days in FY 2024-25",
      metric: "receivable_days"
    }
  ],
  basics: {
    opening: "₹1,46,20,000",
    money_in: "₹56,38,40,000",
    money_out: "₹57,10,90,000",
    closing: "₹73,70,000",
    tag: "V"
  },
  sections: {
    s_cost_bridge: {
      type: "waterfall",
      title: "Why each piece cost more than we costed",
      subtitle: "FY 2025-26, all 32,40,000 pieces shipped. Start = average costed cost per piece from the order costing sheets. Each step = the change per piece from one cause. End = actual order costs ÷ pieces shipped.",
      branch: "f1",
      width: "full",
      data: {
        unit: "₹ a piece",
        steps: [
          { label: "Costed cost per piece", value: 128.4, display: "₹128.40", kind: "start" },
          { label: "Fabric used above costing (211 g against 198 g)", value: 5.2, display: "+₹5.20", kind: "up" },
          { label: "Yarn price rose after orders were priced", value: 1.9, display: "+₹1.90", kind: "up" },
          { label: "Sewing lines slower than costed (46% against 55%)", value: 2.6, display: "+₹2.60", kind: "up" },
          { label: "Rework and rejected pieces", value: 1.1, display: "+₹1.10", kind: "up" },
          { label: "Air freight on late orders", value: 0.9, display: "+₹0.90", kind: "up" },
          { label: "Trims bought cheaper than costed", value: -1, display: "−₹1.00", kind: "down" },
          { label: "Actual cost per piece", value: 139.1, display: "₹139.10", kind: "end" }
        ]
      },
      finding: "Fabric over-use and slow sewing lines add ₹7.80 of the ₹10.70 gap, nearly three-quarters.",
      proof: [
        {
          figure: "₹128.40 costed",
          where: "Order costing sheets (Excel) · FY 2025-26 · 146 orders · column Q, piece-weighted"
        },
        {
          figure: "₹45,06,84,000 order costs",
          where: "Profit and loss statement (PDF) · FY 2025-26 · page 2 · lines 4–11"
        }
      ]
    },
    s_cash_bridge: {
      type: "waterfall",
      title: "Where the cash went during FY 2025-26",
      subtitle: "Start = bank balance on 1 Apr 2025. Steps = cash in (up) and cash out (down) by cause. End = bank balance on 31 Mar 2026, the same as the money basics strip above.",
      branch: "m4",
      width: "full",
      data: {
        unit: "₹",
        steps: [
          { label: "Bank balance, 1 Apr 2025", value: 14620000, display: "₹1,46,20,000", kind: "start" },
          { label: "Cash earned from trading, before interest", value: 19600000, display: "+₹1,96,00,000", kind: "up" },
          { label: "New loans, after repayments", value: 16040000, display: "+₹1,60,40,000", kind: "up" },
          { label: "More fabric and yarn in stock", value: -16240000, display: "−₹1,62,40,000", kind: "down" },
          { label: "More money owed by buyers", value: -8860000, display: "−₹88,60,000", kind: "down" },
          { label: "Interest paid", value: -11340000, display: "−₹1,13,40,000", kind: "down" },
          { label: "Machines bought", value: -6450000, display: "−₹64,50,000", kind: "down" },
          { label: "Bank balance, 31 Mar 2026", value: 7370000, display: "₹73,70,000", kind: "end" }
        ]
      },
      finding: "Stock and buyer balances took ₹2,51,00,000; new loans of ₹1,60,40,000 covered most of it.",
      proof: [
        {
          figure: "₹1,96,00,000",
          where: "Profit and loss statement (PDF) · FY 2025-26 · operating margin ₹1,52,28,000 plus depreciation ₹43,72,000"
        },
        { figure: "₹73,70,000", where: "Bank statements, all accounts (PDF) · 31 Mar 2026 · closing balances" }
      ]
    },
    s_quote_bridge: {
      type: "waterfall",
      title: "Buyer K’s polo at ₹142.00: what is left per piece",
      subtitle: "Start = price offered per polo. Steps = cost per polo at today’s fabric use and sewing efficiency, from the costing sheet for style K-PL-230. End = margin per polo before factory overheads.",
      branch: "k1",
      width: "full",
      data: {
        unit: "₹ a piece",
        steps: [
          { label: "Price offered per polo", value: 142, display: "₹142.00", kind: "start" },
          { label: "Fabric at the costed 230 g (₹409 a kg)", value: -94.07, display: "−₹94.07", kind: "down" },
          { label: "Extra fabric at today’s over-use (16 g)", value: -6.54, display: "−₹6.54", kind: "down" },
          { label: "Trims and packing", value: -12.6, display: "−₹12.60", kind: "down" },
          { label: "Making at today’s 46% efficiency", value: -23.8, display: "−₹23.80", kind: "down" },
          { label: "Printing and embroidery", value: -6.2, display: "−₹6.20", kind: "down" },
          { label: "Freight, testing and fees", value: -3.1, display: "−₹3.10", kind: "down" },
          { label: "Margin per polo before overheads", value: -4.31, display: "−₹4.31", kind: "end" }
        ]
      },
      finding: "At today’s performance each polo loses ₹4.31. At the costed 230 g and 55% efficiency (making ₹19.90 instead of ₹23.80), it earns ₹6.13.",
      proof: [
        { figure: "₹142.00", where: "Buyer K enquiry email (PDF) · 22 Sep 2026 · page 1" },
        { figure: "230 g costed", where: "Order costing sheet (Excel) · style K-PL-230 · cell F14" }
      ]
    },
    s_ladder: {
      type: "ladder",
      title: "From sales to profit, per piece",
      subtitle: "FY 2025-26. Bars drawn to scale against sales. Per piece = amount ÷ 32,40,000 pieces shipped.",
      branch: "m4",
      width: "full",
      data: {
        rows: [
          { label: "Sales", display: "₹48,60,00,000", pct: 100, per_unit: "₹150.00 a piece" },
          {
            label: "After order costs (fabric, trims, making, printing, freight)",
            display: "₹3,53,16,000",
            pct: 7.27,
            per_unit: "₹10.90 a piece"
          },
          {
            label: "After incentives and factory overheads",
            display: "₹1,52,28,000",
            pct: 3.13,
            per_unit: "₹4.70 a piece"
          },
          { label: "After interest", display: "₹38,88,000", pct: 0.8, per_unit: "₹1.20 a piece" }
        ]
      },
      finding: "Of every ₹150.00 piece, ₹1.20 is left after interest.",
      proof: [
        { figure: "₹48,60,00,000", where: "Sales register (Tally, Excel) · FY 2025-26 · total row" },
        { figure: "₹38,88,000", where: "Profit and loss statement (PDF) · FY 2025-26 · page 2 · line 29" }
      ]
    },
    s_cost_split: {
      type: "hbars",
      title: "Where the ₹139.10 per piece goes",
      subtitle: "FY 2025-26. Actual order cost per piece shipped, by type. Note = what the costing sheets allowed.",
      branch: "k1",
      width: "full",
      data: {
        unit: "₹ a piece",
        rows: [
          { label: "Fabric", value: 86.3, display: "₹86.30", note: "costed ₹79.20" },
          { label: "Making (sewing)", value: 15.9, display: "₹15.90", note: "costed ₹13.30" },
          { label: "Printing and embroidery", value: 12.4, display: "₹12.40", note: "costed ₹12.40" },
          { label: "Freight, testing and fees", value: 12, display: "₹12.00", note: "costed ₹11.10" },
          { label: "Trims and packing", value: 11.4, display: "₹11.40", note: "costed ₹12.40" },
          { label: "Rework and rejected pieces", value: 1.1, display: "₹1.10", note: "not in costing" }
        ],
        total: { label: "Actual cost per piece", display: "₹139.10" }
      },
      finding: "Fabric is ₹86.30 of every piece (62%), so each gram matters most.",
      proof: [
        {
          figure: "₹86.30 fabric",
          where: "Purchase register (Tally, Excel) · FY 2025-26 · fabric ledger ÷ pieces shipped"
        },
        { figure: "₹15.90 making", where: "Wages register (Excel) · FY 2025-26 · sewing department total" }
      ]
    },
    s_order_profit: {
      type: "hbars",
      title: "Profit or loss on the 8 largest orders",
      subtitle: "FY 2025-26. Sales − actual order costs for each order. Hatched bars to the left = loss. Note = pieces.",
      branch: "f3",
      width: "full",
      data: {
        unit: "₹",
        rows: [
          { label: "PO-2207 · US brand · basic tee", value: 4160000, display: "₹41,60,000", note: "3,20,000 pieces" },
          { label: "PO-2242 · UK brand · basic tee", value: 3640000, display: "₹36,40,000", note: "2,60,000 pieces" },
          { label: "PO-2255 · US brand · kids tee", value: 1890000, display: "₹18,90,000", note: "2,10,000 pieces" },
          {
            label: "PO-2270 · EU brand · long-sleeve tee",
            value: 960000,
            display: "₹9,60,000",
            note: "1,20,000 pieces"
          },
          { label: "PO-2281 · US brand · vest", value: 700000, display: "₹7,00,000", note: "1,00,000 pieces" },
          { label: "PO-2263 · Domestic brand · polo", value: 300000, display: "₹3,00,000", note: "1,50,000 pieces" },
          { label: "PO-2219 · EU brand · hoodie", value: -210000, display: "−₹2,10,000", note: "60,000 pieces" },
          { label: "PO-2231 · EU brand · polo", value: -486000, display: "−₹4,86,000", note: "1,80,000 pieces" }
        ],
        total: { label: "These 8 orders", display: "₹1,09,54,000" }
      },
      finding: "2 of the 8 largest orders lost money; both shipped late and partly by air.",
      proof: [
        { figure: "−₹4,86,000 on PO-2231", where: "Order costing sheet (Excel) · PO-2231 · actuals tab · cell H40" },
        { figure: "₹41,60,000 on PO-2207", where: "Order costing sheet (Excel) · PO-2207 · actuals tab · cell H40" }
      ]
    },
    s_line_eff: {
      type: "bullet",
      title: "Sewing efficiency by line against the costed 55%",
      subtitle: "FY 2025-26 average. Efficiency = standard minutes made (pieces × standard minutes per piece) ÷ minutes paid. Mark = 55% used in costing. Higher is better.",
      branch: "f2",
      width: "full",
      data: {
        rows: [
          {
            label: "Line 1",
            actual: 49,
            target: 55,
            max: 70,
            better: "higher",
            display: "49%",
            target_display: "Costed 55%"
          },
          {
            label: "Line 2",
            actual: 37,
            target: 55,
            max: 70,
            better: "higher",
            display: "37%",
            target_display: "Costed 55%"
          },
          {
            label: "Line 3",
            actual: 44,
            target: 55,
            max: 70,
            better: "higher",
            display: "44%",
            target_display: "Costed 55%"
          },
          {
            label: "Line 4",
            actual: 58,
            target: 55,
            max: 70,
            better: "higher",
            display: "58%",
            target_display: "Costed 55%"
          },
          {
            label: "Line 5",
            actual: 41,
            target: 55,
            max: 70,
            better: "higher",
            display: "41%",
            target_display: "Costed 55%"
          },
          {
            label: "Line 6",
            actual: 47,
            target: 55,
            max: 70,
            better: "higher",
            display: "47%",
            target_display: "Costed 55%"
          }
        ]
      },
      finding: "Only line 4 beats the costed 55%; line 2 runs at 37%, the same styles as line 4.",
      proof: [
        {
          figure: "58% on line 4",
          where: "Daily output sheets (scanned PDF) · FY 2025-26 · line 4 · monthly summaries"
        },
        { figure: "37% on line 2", where: "Daily output sheets (Excel copy) · sheet Line2 · column M average" }
      ]
    },
    s_eff_months: {
      type: "line",
      title: "Sewing efficiency month by month",
      subtitle: "FY 2025-26, all six lines together. Solid = efficiency as defined above. Target line = 55% used in costing.",
      branch: "f2",
      width: "full",
      data: {
        labels: ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"],
        unit: "%",
        series: [
          {
            name: "Sewing efficiency",
            values: [44, 45, 47, 48, 46, 43, 42, 45, 47, 48, 49, 48],
            displays: ["44%", "45%", "47%", "48%", "46%", "43%", "42%", "45%", "47%", "48%", "49%", "48%"],
            style: "solid"
          }
        ],
        target: { value: 55, label: "Costed 55%" }
      },
      finding: "Efficiency never reached 55%; it dipped to 42% in October, the busiest month.",
      proof: [
        { figure: "42% in Oct", where: "Daily output sheets (Excel copy) · sheet Summary · row Oct" },
        { figure: "46% average", where: "Wages register (Excel) and output sheets · FY 2025-26" }
      ]
    },
    s_fabric_style: {
      type: "bars",
      title: "Fabric per piece by style: costed against actual",
      subtitle: "FY 2025-26. Outline = grams per piece in the costing sheet, including cutting waste. Solid = fabric kg issued to cutting ÷ pieces shipped, in grams.",
      branch: "f1",
      width: "full",
      data: {
        labels: ["Basic tee", "Long-sleeve tee", "Polo", "Kids tee", "Hoodie", "Vest"],
        unit: "g a piece",
        stacked: false,
        series: [
          {
            name: "Costed",
            values: [175, 205, 250, 110, 598, 129],
            displays: ["175 g", "205 g", "250 g", "110 g", "598 g", "129 g"],
            style: "outline"
          },
          {
            name: "Actual",
            values: [187, 217, 268, 118, 636, 131],
            displays: ["187 g", "217 g", "268 g", "118 g", "636 g", "131 g"],
            style: "solid"
          }
        ]
      },
      finding: "Polos used 18 g and hoodies 38 g a piece above costing; across all styles the average was 211 g against 198 g.",
      proof: [
        {
          figure: "211 g average",
          where: "Fabric issue register (Excel) · sheet FY 2025-26 · column G total ÷ pieces shipped"
        },
        { figure: "198 g costed", where: "Order costing sheets (Excel) · column K, piece-weighted" }
      ]
    },
    s_cut_ship: {
      type: "funnel",
      title: "From pieces cut to pieces shipped",
      subtitle: "FY 2025-26, all orders. Each stage counts good pieces leaving it. Cut-to-ship = shipped ÷ cut.",
      branch: "f4",
      width: "full",
      data: {
        stages: [
          { label: "Pieces cut", value: 3372000, display: "33,72,000" },
          { label: "Sewn", value: 3348000, display: "33,48,000" },
          { label: "Passed final check", value: 3286000, display: "32,86,000" },
          { label: "Packed", value: 3258000, display: "32,58,000" },
          { label: "Shipped", value: 3240000, display: "32,40,000" }
        ]
      },
      finding: "1,32,000 cut pieces were never shipped: cut-to-ship is 96.1% against a common 98% benchmark.",
      proof: [
        { figure: "33,72,000 cut", where: "Cutting register (Excel) · sheet FY 2025-26 · column F total" },
        { figure: "32,40,000 shipped", where: "Packing lists and invoices (PDF) · FY 2025-26 · 146 orders" }
      ]
    },
    s_late_orders: {
      type: "cards",
      title: "Late orders that went by air",
      subtitle: "FY 2025-26. Three of the 9 orders shipped partly by air. Bars = costed sewing efficiency against actual for that order.",
      branch: "f3",
      width: "full",
      data: {
        items: [
          {
            title: "PO-2231 · EU brand · 1,80,000 polos",
            lines: [
              { label: "Air freight", display: "₹9,80,000" },
              { label: "Days late", display: "9" },
              { label: "Order result", display: "−₹4,86,000" }
            ],
            progress: {
              a: { label: "Costed efficiency", pct: 55 },
              b: { label: "Actual efficiency", pct: 41 }
            },
            flag: { icon: "!", text: "Lost money after air freight" }
          },
          {
            title: "PO-2219 · EU brand · 60,000 hoodies",
            lines: [
              { label: "Air freight", display: "₹4,60,000" },
              { label: "Days late", display: "12" },
              { label: "Order result", display: "−₹2,10,000" }
            ],
            progress: {
              a: { label: "Costed efficiency", pct: 55 },
              b: { label: "Actual efficiency", pct: 38 }
            },
            flag: { icon: "!", text: "Lost money after air freight" }
          },
          {
            title: "PO-2290 · US brand · 90,000 basic tees",
            lines: [
              { label: "Air freight", display: "₹3,10,000" },
              { label: "Days late", display: "6" },
              { label: "Order result", display: "₹1,20,000" }
            ],
            progress: {
              a: { label: "Costed efficiency", pct: 55 },
              b: { label: "Actual efficiency", pct: 44 }
            },
            flag: { icon: "!", text: "Profit mostly lost to air freight" }
          }
        ]
      },
      finding: "Air freight on 9 late orders cost ₹29,16,000 in the year; these three took ₹17,50,000.",
      proof: [
        { figure: "₹29,16,000", where: "Freight ledger (Tally, Excel) · FY 2025-26 · air freight rows" },
        { figure: "₹9,80,000 on PO-2231", where: "Air waybill invoice (PDF) · AWB 176-4410 2215" }
      ]
    },
    s_stock_months: {
      type: "area",
      title: "Fabric and yarn in stock, month by month",
      subtitle: "FY 2025-26, value at month end. Bottom = yarn. Middle = fabric for open orders. Top (hatched) = fabric left over from orders already shipped.",
      branch: "m1",
      width: "full",
      data: {
        labels: ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"],
        unit: "₹",
        series: [
          {
            name: "Yarn",
            values: [14000000, 15000000, 15500000, 16000000, 17000000, 17500000, 18000000, 17800000, 18200000, 18500000, 18800000, 19000000],
            displays: [
              "₹1,40,00,000",
              "₹1,50,00,000",
              "₹1,55,00,000",
              "₹1,60,00,000",
              "₹1,70,00,000",
              "₹1,75,00,000",
              "₹1,80,00,000",
              "₹1,78,00,000",
              "₹1,82,00,000",
              "₹1,85,00,000",
              "₹1,88,00,000",
              "₹1,90,00,000"
            ],
            style: "solid"
          },
          {
            name: "Fabric for open orders",
            values: [32000000, 33000000, 34500000, 35000000, 36000000, 36500000, 37200000, 37000000, 37500000, 37800000, 38000000, 38200000],
            displays: [
              "₹3,20,00,000",
              "₹3,30,00,000",
              "₹3,45,00,000",
              "₹3,50,00,000",
              "₹3,60,00,000",
              "₹3,65,00,000",
              "₹3,72,00,000",
              "₹3,70,00,000",
              "₹3,75,00,000",
              "₹3,78,00,000",
              "₹3,80,00,000",
              "₹3,82,00,000"
            ],
            style: "dashed"
          },
          {
            name: "Leftover fabric",
            values: [7000000, 7400000, 7800000, 8200000, 8600000, 9000000, 9400000, 9800000, 10200000, 10600000, 10900000, 11200000],
            displays: [
              "₹70,00,000",
              "₹74,00,000",
              "₹78,00,000",
              "₹82,00,000",
              "₹86,00,000",
              "₹90,00,000",
              "₹94,00,000",
              "₹98,00,000",
              "₹1,02,00,000",
              "₹1,06,00,000",
              "₹1,09,00,000",
              "₹1,12,00,000"
            ],
            style: "dotted"
          }
        ]
      },
      finding: "Stock reached ₹6,84,00,000 by March, 79 days of fabric and trims; leftover fabric grew every month.",
      proof: [
        { figure: "₹6,84,00,000", where: "Stock statement to bank (PDF) · 31 Mar 2026 · page 1" },
        { figure: "₹6,84,00,000", where: "Stock register (Tally, Excel) · 31 Mar 2026 · closing value" }
      ]
    },
    s_leftover: {
      type: "hbars",
      title: "Leftover fabric by type",
      subtitle: "On 31 Mar 2026, valued at cost. Leftover = fabric bought for orders that have already shipped.",
      branch: "m2",
      width: "full",
      data: {
        unit: "₹",
        rows: [
          { label: "Single jersey, dyed", value: 4600000, display: "₹46,00,000" },
          { label: "Pique for polos, dyed", value: 3100000, display: "₹31,00,000" },
          { label: "Fleece", value: 2200000, display: "₹22,00,000" },
          { label: "Rib and collars", value: 1300000, display: "₹13,00,000" }
        ],
        total: { label: "All leftover fabric", display: "₹1,12,00,000" }
      },
      finding: "Single jersey and polo pique make up ₹77,00,000 of the ₹1,12,00,000 left over.",
      proof: [
        {
          figure: "₹1,12,00,000",
          where: "Stock register (Tally, Excel) · 31 Mar 2026 · lots tagged to closed orders"
        },
        { figure: "₹46,00,000 single jersey", where: "Fabric store count sheet (PDF) · 31 Mar 2026 · page 2" }
      ]
    },
    s_ageing: {
      type: "stacked_bar",
      title: "Money owed by buyers, by buyer group and age",
      subtitle: "On 31 Mar 2026. Segments = days since the invoice date: 0–30, 31–60, 61–90, over 90. Darker = older.",
      branch: "m3",
      width: "full",
      data: {
        categories: ["EU brands", "US brands", "UK brands", "Domestic brands"],
        buckets: ["0–30 days", "31–60 days", "61–90 days", "Over 90 days"],
        values: [
          [18000000, 12000000, 6000000, 2200000],
          [15000000, 9000000, 4000000, 1000000],
          [7000000, 4000000, 1000000, 0],
          [5000000, 4000000, 3000000, 2000000]
        ],
        displays: [
          ["₹1,80,00,000", "₹1,20,00,000", "₹60,00,000", "₹22,00,000"],
          ["₹1,50,00,000", "₹90,00,000", "₹40,00,000", "₹10,00,000"],
          ["₹70,00,000", "₹40,00,000", "₹10,00,000", "₹0"],
          ["₹50,00,000", "₹40,00,000", "₹30,00,000", "₹20,00,000"]
        ],
        totals_display: ["₹3,82,00,000", "₹2,90,00,000", "₹1,20,00,000", "₹1,40,00,000"],
        unit: "₹",
        total_label: "Total owed: ₹9,32,00,000"
      },
      finding: "EU brands owe ₹3,82,00,000, of which ₹82,00,000 is more than 60 days old.",
      proof: [
        { figure: "₹9,32,00,000", where: "Debtors ageing report (Tally, PDF) · 31 Mar 2026 · total line" },
        { figure: "₹9,32,00,000", where: "Debtors ageing report (Tally, Excel) · 31 Mar 2026 · cell G118" }
      ]
    },
    s_capacity: {
      type: "heatmap",
      title: "How full each sewing line is, October to March",
      subtitle: "Minutes booked by confirmed orders ÷ minutes available (60 operators × 8 hours × 26 days per line per month, A). Darker = fuller.",
      branch: "k2",
      width: "full",
      data: {
        rows: ["Line 1", "Line 2", "Line 3", "Line 4", "Line 5", "Line 6"],
        cols: ["Oct 2026", "Nov 2026", "Dec 2026", "Jan 2027", "Feb 2027", "Mar 2027"],
        values: [
          [96, 92, 78, 74, 85, 94],
          [88, 80, 50, 46, 52, 82],
          [94, 90, 84, 80, 88, 95],
          [98, 95, 90, 86, 92, 97],
          [85, 76, 48, 44, 56, 80],
          [90, 82, 52, 48, 58, 84]
        ],
        displays: [
          ["96%", "92%", "78%", "74%", "85%", "94%"],
          ["88%", "80%", "50%", "46%", "52%", "82%"],
          ["94%", "90%", "84%", "80%", "88%", "95%"],
          ["98%", "95%", "90%", "86%", "92%", "97%"],
          ["85%", "76%", "48%", "44%", "56%", "80%"],
          ["90%", "82%", "52%", "48%", "58%", "84%"]
        ],
        unit: "% booked",
        scale_note: "Lightest = about 45% booked; darkest = about 98%"
      },
      finding: "Lines 2, 5 and 6 are about half empty from December to February: room for 1,50,000 polos only if they run at 55%.",
      proof: [
        { figure: "46% booked, line 2, Jan", where: "Production plan (Excel) · sheet Loading · cell J5" },
        { figure: "Confirmed orders", where: "Order book (Excel) · 26 Sep 2026 · 41 open orders" }
      ]
    },
    s_buyer_table: {
      type: "table",
      title: "Buyer K’s last five orders",
      subtitle: "Prices and actual cost per piece from the order costing sheets. Days to pay = invoice date to money received.",
      branch: "k4",
      width: "full",
      data: {
        columns: ["Order", "Pieces", "Price a piece", "Actual cost a piece", "Margin a piece", "Days to pay"],
        rows: [
          ["PO-2118", "1,20,000", "₹146.00", "₹141.20", "₹4.80", "49"],
          ["PO-2156", "1,40,000", "₹144.00", "₹142.10", "₹1.90", "55"],
          ["PO-2189", "1,10,000", "₹145.00", "₹143.30", "₹1.70", "50"],
          ["PO-2223", "1,60,000", "₹143.00", "₹145.40", "−₹2.40", "54"],
          ["PO-2262", "1,30,000", "₹142.50", "₹144.90", "−₹2.40", "52"]
        ],
        total: ["All five", "6,60,000", "₹143.99", "₹143.49", "₹0.50", "52 (average)"]
      },
      finding: "Buyer K’s price fell ₹3.50 over five orders and the last two lost money; K pays in about 52 days.",
      proof: [
        { figure: "₹142.50 on PO-2262", where: "Sales register (Tally, Excel) · FY 2025-26 · invoice SI-2262" },
        { figure: "52 days average", where: "Bank statement (PDF) · receipts from Buyer K · FY 2025-26" }
      ]
    }
  },
  questions: [
    {
      id: "q1",
      question: "Why are we losing money on orders we priced to make a profit?",
      answer: "Each piece cost ₹139.10 against ₹128.40 costed; fabric over-use and slow sewing lines explain nearly three-quarters of the gap.",
      issue_tree: [
        { id: "f1", label: "Fabric used above costing", status: "proved", figure: "+₹5.20 a piece" },
        { id: "f2", label: "Sewing lines slower than costed", status: "proved", figure: "46% against 55%" },
        { id: "f3", label: "Late orders went by air", status: "proved", figure: "+₹0.90 a piece · 9 orders" },
        {
          id: "f4",
          label: "Rework comes from fabric faults, not sewing",
          status: "cant_tell",
          figure: "Fabric check reports missing for 5 of 12 months"
        },
        {
          id: "f5",
          label: "Buyers cut prices after shipment",
          status: "disproved",
          figure: "Agreed price paid on 141 of 146 orders",
          proof: [
            { figure: "141 of 146 orders", where: "Buyer payment advices (PDF) against the sales register · FY 2025-26" }
          ]
        }
      ],
      module_branches: { s_ladder: null },
      hero: "s_cost_bridge",
      order: [
        "s_cost_bridge",
        "s_fabric_style",
        "s_line_eff",
        "s_eff_months",
        "s_order_profit",
        "s_late_orders",
        "s_cut_ship",
        "s_ladder"
      ],
      kpis: ["k_cpp", "k_eff", "k_fabric", "k_ontime"],
      solutions_panel: {
        bottom_line: "Each piece cost ₹139.10 against ₹128.40 costed, so profit after interest was only ₹38,88,000. Fabric over-use and slow lines are most of the gap, and both can be fixed.",
        what_went_wrong: [
          { text: "Fabric used above costing (211 g against 198 g)", figure: "+₹5.20 a piece", tag: "D" },
          { text: "Sewing lines at 46% against 55% costed", figure: "+₹2.60 a piece", tag: "D" },
          { text: "Yarn price rose after orders were priced", figure: "+₹1.90 a piece", tag: "D" },
          { text: "Rework, rejected pieces and air freight", figure: "+₹2.00 a piece", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Weigh fabric issued to and returned from cutting for every order, and issue nothing beyond the marker plan without the cutting master’s sign-off",
            owner: "Cutting master",
            target: "Back to 198 g a piece",
            by: "31 Dec 2026",
            strength: "strong",
            why: "Fabric is the largest cost and the largest gap: ₹5.20 of the ₹10.70 per piece.",
            proof: [
              { figure: "211 g against 198 g", where: "Fabric issue register (Excel) · sheet FY 2025-26 · column G" },
              { figure: "₹86.30 fabric a piece", where: "Purchase register (Tally, Excel) · fabric ledger" }
            ]
          },
          {
            rank: 2,
            text: "Put an hourly output board on every line and move helpers to the slowest operation before noon",
            owner: "Production manager",
            target: "Sewing efficiency 55% on every line",
            by: "31 Mar 2027",
            strength: "strong",
            why: "Line 2 runs at 37% while line 4 reaches 58% on the same styles; the gap to 55% adds ₹2.60 to every piece.",
            proof: [
              { figure: "37% and 58%", where: "Daily output sheets · FY 2025-26 · lines 2 and 4" }
            ]
          },
          {
            rank: 3,
            text: "Add a yarn price clause to new orders, or re-price open orders costed before the yarn rise",
            owner: "Merchandising head",
            target: "Recover ₹1.90 a piece on new orders",
            by: "30 Nov 2026",
            strength: "moderate",
            why: "The yarn rise after pricing added ₹1.90 a piece across the year.",
            proof: [
              { figure: "₹400 to ₹409 a kg", where: "Fabric purchase bills (PDF) · Apr 2025 and Mar 2026" }
            ]
          },
          {
            rank: 4,
            text: "Check fabric rolls before cutting and record faults per roll, so rework caused by fabric can be charged back to the knitting and dyeing units",
            owner: "Quality manager",
            target: "Fabric checked on every roll",
            by: "31 Jan 2027",
            strength: "moderate",
            why: "Rework and rejected pieces add ₹1.10 a piece and 1,32,000 cut pieces were never shipped, but we cannot yet tell how much is fabric.",
            proof: [
              { figure: "1,32,000 pieces", where: "Cutting register and packing lists · FY 2025-26" }
            ]
          },
          {
            rank: 5,
            text: "Book sea freight two weeks earlier on orders over 1,00,000 pieces",
            owner: "Shipping lead",
            target: "Fewer than 3 orders by air a year",
            by: "31 Mar 2027",
            strength: "weak",
            why: "Air freight cost ₹29,16,000 on 9 late orders, but most lateness started on the sewing lines, so booking earlier helps only a little.",
            proof: [
              { figure: "₹29,16,000", where: "Freight ledger (Tally, Excel) · air freight rows" }
            ]
          }
        ],
        turnaround: "Closing the fabric and sewing gaps alone would save ₹7.80 a piece, about ₹2,52,72,000 a year (A: same pieces and prices as FY 2025-26).",
        verdict: "Fixable. The prices you quote are workable; the costs above costing are inside the factory.",
        only_if: [
          "Cutting stops issuing fabric beyond the marker plan",
          "Line supervisors act on the hourly numbers the same day"
        ]
      },
      radar: [
        {
          headline: "Job-work units and small suppliers paid after 45 days",
          figure: "₹68,40,000",
          why: "Money owed for more than 45 days at year end to micro and small suppliers registered as manufacturers or service providers cannot be claimed as a tax expense until it is paid (Income Tax Act, section 43B(h)). Knitting, dyeing and printing units often qualify.",
          proof: [
            {
              figure: "₹68,40,000",
              where: "Creditors ageing report (Tally, PDF) · 31 Mar 2026 · suppliers marked MSME · pages 1–2"
            }
          ],
          next: "Pay these units, or agree written terms of 45 days or less, before the next year end."
        },
        {
          headline: "One buyer is 29% of sales",
          figure: "29%",
          why: "If EU brand P moves orders elsewhere, more than a quarter of sales goes at once.",
          proof: [
            { figure: "₹14,09,40,000", where: "Sales register (Tally, Excel) · FY 2025-26 · pivot by buyer" }
          ],
          next: "Plan which buyers would fill the gap and keep any one buyer under 25%."
        },
        {
          headline: "Buyer balances more than 90 days old",
          figure: "₹52,00,000",
          why: "The older a balance, the less likely it is to be paid in full. Domestic brands hold ₹20,00,000 of it.",
          proof: [
            { figure: "₹52,00,000", where: "Debtors ageing report (Tally, Excel) · 31 Mar 2026 · column over 90" }
          ],
          next: "Call each of these buyers this week and agree a payment date in writing."
        }
      ],
      solutions: ["sol_fabric", "sol_line"]
    },
    {
      id: "q2",
      question: "Why is cash so tight when the order book is full?",
      answer: "Fabric and yarn stock and buyer balances took ₹2,51,00,000 last year; new loans covered it, and interest took ₹1,13,40,000.",
      issue_tree: [
        {
          id: "m1",
          label: "Too much fabric and yarn in stock",
          status: "proved",
          figure: "79 days against a 45-day target"
        },
        { id: "m2", label: "Fabric left over from shipped orders", status: "proved", figure: "₹1,12,00,000" },
        { id: "m3", label: "Buyers take longer to pay", status: "proved", figure: "70 days, up from 64" },
        {
          id: "m4",
          label: "Trading losses drained the cash",
          status: "disproved",
          figure: "Trading earned ₹1,96,00,000 in cash"
        },
        {
          id: "m5",
          label: "Export incentive money is delayed",
          status: "cant_tell",
          figure: "Claim status not in the records sent"
        }
      ],
      module_branches: { s_fabric_style: null },
      hero: "s_cash_bridge",
      order: ["s_cash_bridge", "s_stock_months", "s_leftover", "s_ageing", "s_fabric_style", "s_ladder"],
      kpis: ["k_stock", "k_days", "k_cpp", "k_fabric"],
      solutions_panel: {
        bottom_line: "Cash is tight because stock and buyer balances absorbed ₹2,51,00,000 last year. New loans filled the gap, and interest took ₹1,13,40,000.",
        what_went_wrong: [
          { text: "More fabric and yarn in stock (79 days against a 45-day target)", figure: "₹1,62,40,000", tag: "D" },
          { text: "Fabric left over from shipped orders", figure: "₹1,12,00,000", tag: "V" },
          { text: "Buyers taking longer to pay (70 days, up from 64)", figure: "₹88,60,000", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Buy fabric per order from the marker plan plus a fixed allowance, and approve any extra in writing",
            owner: "Purchase head",
            target: "Stock down to 45 days",
            by: "31 Mar 2027",
            strength: "strong",
            why: "Stock is 79 days against 45, and fabric used per piece is 211 g against 198 g costed, so orders are bought heavy and still run over.",
            proof: [
              { figure: "₹6,84,00,000", where: "Stock statement to bank (PDF) · 31 Mar 2026" },
              { figure: "211 g against 198 g", where: "Fabric issue register (Excel) · column G" }
            ]
          },
          {
            rank: 2,
            text: "Sell or re-use leftover fabric: offer it to domestic brands or plan it into kids’ styles",
            owner: "Merchandising head",
            target: "Clear half of the ₹1,12,00,000",
            by: "31 Jan 2027",
            strength: "strong",
            why: "Leftover fabric is ₹1,12,00,000 and grew every month of the year.",
            proof: [
              { figure: "₹1,12,00,000", where: "Stock register (Tally, Excel) · lots tagged to closed orders" }
            ]
          },
          {
            rank: 3,
            text: "Chase every buyer balance over 60 days each week, starting with the EU brands",
            owner: "Accounts head",
            target: "Days to get paid back to 64",
            by: "31 Dec 2026",
            strength: "moderate",
            why: "EU brands hold ₹82,00,000 that is more than 60 days old.",
            proof: [
              { figure: "₹82,00,000", where: "Debtors ageing report (Tally, PDF) · 31 Mar 2026" }
            ]
          },
          {
            rank: 4,
            text: "Ask the bank to review the interest rate once stock comes down",
            owner: "Owner",
            target: "A lower rate at the next renewal",
            by: "30 Jun 2027",
            strength: "weak",
            why: "Interest took ₹1,13,40,000, but the bank’s answer is outside your control.",
            proof: [
              { figure: "₹1,13,40,000", where: "Profit and loss statement (PDF) · FY 2025-26 · interest line" }
            ]
          }
        ],
        turnaround: "Bringing stock down to 45 days would release about ₹2,93,70,000 (A: fabric and trims used at the FY 2025-26 rate).",
        verdict: "The squeeze is self-made and reversible: buying discipline frees more cash than the new loans added.",
        only_if: [
          "Marker plans are ready before fabric is bought",
          "Leftover fabric is valued at what it can be sold for, not what it cost"
        ]
      },
      radar: [
        {
          headline: "Job-work units and small suppliers paid after 45 days",
          figure: "₹68,40,000",
          why: "Money owed for more than 45 days at year end to micro and small suppliers registered as manufacturers or service providers cannot be claimed as a tax expense until it is paid (Income Tax Act, section 43B(h)). Knitting, dyeing and printing units often qualify.",
          proof: [
            {
              figure: "₹68,40,000",
              where: "Creditors ageing report (Tally, PDF) · 31 Mar 2026 · suppliers marked MSME · pages 1–2"
            }
          ],
          next: "Pay these units, or agree written terms of 45 days or less, before the next year end."
        },
        {
          headline: "One buyer is 29% of sales",
          figure: "29%",
          why: "If EU brand P moves orders elsewhere, more than a quarter of sales goes at once.",
          proof: [
            { figure: "₹14,09,40,000", where: "Sales register (Tally, Excel) · FY 2025-26 · pivot by buyer" }
          ],
          next: "Plan which buyers would fill the gap and keep any one buyer under 25%."
        },
        {
          headline: "Only 78% of orders shipped on time",
          figure: "78%",
          why: "Brands track supplier on-time rates; repeated late shipments put next season’s orders and prices at risk.",
          proof: [
            { figure: "114 of 146 orders", where: "Packing lists and buyer delivery dates (Excel) · FY 2025-26" }
          ],
          next: "Review every order due in the next 6 weeks for fabric and line readiness."
        }
      ],
      solutions: ["sol_fabric"]
    },
    {
      id: "q3",
      question: "Should we accept Buyer K’s order of 1,50,000 polos at ₹142 a piece?",
      answer: "Only if fabric stays at the costed 230 g and lines 2, 5 and 6 reach 55%: then the order adds ₹9,19,500; at today’s performance it loses ₹6,46,500.",
      issue_tree: [
        {
          id: "k1",
          label: "The price covers fabric, trims and making",
          status: "disproved",
          figure: "−₹4.31 a polo at today’s performance"
        },
        {
          id: "k2",
          label: "We have idle lines when the order would run",
          status: "proved",
          figure: "Lines 2, 5 and 6 about half empty, Dec–Feb"
        },
        {
          id: "k3",
          label: "Lines can reach the costed 55% on this style",
          status: "cant_tell",
          figure: "Best line reached 58%; no trial on this style yet"
        },
        { id: "k4", label: "Buyer K pays on time", status: "proved", figure: "52 days on the last 5 orders" },
        {
          id: "k5",
          label: "Buyer K’s price has held steady",
          status: "disproved",
          figure: "Fell ₹3.50 over five orders",
          proof: [
            { figure: "₹146.00 to ₹142.50", where: "Buyer K’s last five orders · price column" }
          ]
        }
      ],
      module_branches: { s_line_eff: "k3", s_eff_months: "k3" },
      hero: "s_quote_bridge",
      order: ["s_quote_bridge", "s_capacity", "s_buyer_table", "s_line_eff", "s_cost_split", "s_eff_months"],
      kpis: ["k_cpp", "k_eff", "k_ontime", "k_days"],
      solutions_panel: {
        bottom_line: "Say yes only if fabric stays at the costed 230 g and lines 2, 5 and 6 reach 55%. Then the order adds ₹9,19,500; at today’s performance it loses ₹6,46,500.",
        what_went_wrong: [
          {
            text: "At today’s fabric use and 46% efficiency, each polo loses money",
            figure: "−₹4.31 a polo",
            tag: "D"
          },
          { text: "Buyer K’s price fell over five orders", figure: "−₹3.50 a piece", tag: "D" },
          { text: "Buyer K’s last two orders lost money", figure: "−₹2.40 a piece", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Before saying yes, run a two-week trial of this polo on line 2",
            owner: "Production manager",
            target: "55% for 10 working days",
            by: "10 Nov 2026",
            strength: "strong",
            why: "The order only pays at 55%; line 4 already reaches 58%, but line 2 runs at 37%.",
            proof: [
              { figure: "37% and 58%", where: "Daily output sheets · FY 2025-26 · lines 2 and 4" }
            ]
          },
          {
            rank: 2,
            text: "If the trial reaches 55%, accept the order for lines 2, 5 and 6 in December to February, with a written fabric limit of 230 g",
            owner: "Owner",
            target: "₹6.13 a polo before overheads",
            by: "15 Nov 2026",
            strength: "strong",
            why: "Those lines are about half empty in those months, and at 230 g and 55% each polo earns ₹6.13.",
            proof: [
              { figure: "46% booked, line 2, Jan", where: "Production plan (Excel) · sheet Loading · cell J5" }
            ]
          },
          {
            rank: 3,
            text: "If the trial falls short, offer ₹149 a polo instead",
            owner: "Merchandising head",
            target: "Margin above ₹2 a polo at today’s performance",
            by: "15 Nov 2026",
            strength: "moderate",
            why: "At today’s performance each polo loses ₹4.31; the higher price covers that with a small margin.",
            proof: [
              { figure: "−₹4.31 a polo", where: "Buyer K’s polo chart · end bar" }
            ]
          },
          {
            rank: 4,
            text: "Ask Buyer K for a yarn price clause on any order beyond March",
            owner: "Merchandising head",
            target: "Clause in the next contract",
            by: "31 Jan 2027",
            strength: "weak",
            why: "Yarn prices are not fixed for next year in the records sent, so the risk is real but its size is unknown.",
            proof: [
              { figure: "₹409 a kg", where: "Fabric purchase bills (PDF) · Mar 2026" }
            ]
          }
        ],
        turnaround: "If both conditions hold, the 1,50,000 polos add ₹9,19,500 (A: fabric at ₹409 a kg, 12 standard minutes a polo, lines otherwise idle).",
        verdict: "A conditional yes. The order fills idle lines, but only pays if the factory performs as costed.",
        only_if: [
          "The line trial reaches 55% on this style",
          "Fabric for this order is issued against the marker plan only"
        ]
      },
      radar: [
        {
          headline: "Job-work units and small suppliers paid after 45 days",
          figure: "₹68,40,000",
          why: "Money owed for more than 45 days at year end to micro and small suppliers registered as manufacturers or service providers cannot be claimed as a tax expense until it is paid (Income Tax Act, section 43B(h)). Knitting, dyeing and printing units often qualify.",
          proof: [
            {
              figure: "₹68,40,000",
              where: "Creditors ageing report (Tally, PDF) · 31 Mar 2026 · suppliers marked MSME · pages 1–2"
            }
          ],
          next: "Pay these units, or agree written terms of 45 days or less, before the next year end."
        },
        {
          headline: "One buyer is 29% of sales",
          figure: "29%",
          why: "If EU brand P moves orders elsewhere, more than a quarter of sales goes at once.",
          proof: [
            { figure: "₹14,09,40,000", where: "Sales register (Tally, Excel) · FY 2025-26 · pivot by buyer" }
          ],
          next: "Plan which buyers would fill the gap and keep any one buyer under 25%."
        }
      ],
      solutions: ["sol_line"]
    }
  ],
  solutions: {
    sol_fabric: {
      problem: "Each piece uses 211 g of fabric against 198 g costed, and ₹1,12,00,000 of fabric is left over",
      tab: "Fabric used above costing",
      name: "Fabric tracker for the cutting room",
      kinds: ["software", "ai_assistant", "hardware", "connection"],
      why_it_keeps_happening: {
        text: "Fabric is issued by the roll and nobody weighs what comes back. The cutting room knows the marker plan, accounts know the bills, and nobody puts the two together for each order until the order is closed.",
        proof: [
          {
            figure: "13 g a piece unexplained",
            where: "Fabric issue register vs marker plans (Excel) · FY 2025-26 · 146 orders"
          }
        ]
      },
      cost_of_waiting: {
        text: "Another 12 months at today’s fabric use means paying again for fabric that ends up as waste or leftover.",
        figure: "₹1,68,48,000",
        tag: "D",
        basis: "₹5.20 a piece on 32,40,000 pieces, FY 2025-26"
      },
      without_software: [
        "Weigh every roll issued to cutting and every bundle of offcuts returned, and write both on the cut sheet.",
        "Buy fabric for each order from the marker plan plus a fixed allowance agreed with the cutting master.",
        "Check leftover fabric every Friday and offer it for the next suitable order before buying more."
      ],
      what_it_does: [
        "Reads roll weights from scales at the fabric store and cutting tables, so nobody writes them down",
        "Puts a barcode on every roll and follows it from receipt to cut to leftover",
        "Compares fabric used per piece with the marker plan for every lay, the same day",
        "An AI assistant suggests which leftover rolls can serve the next order and drafts the purchase quantity for new orders",
        "Connects to your accounting system and the marker files from your cutting software"
      ],
      before: "Before: the order closes and the costing shows 13 g a piece too much, with no way to tell which lay or roll.",
      after: "After: at the end of the shift a message says lay 14 of the polo order used 9% more fabric than its marker, so the next lay is checked before cutting.",
      strength: "moderate",
      change_mind: "If weighing shows the extra fabric comes from faulty rolls rather than cutting, the tracker would save less. Then roll checks and charge-backs to the knitter matter more.",
      projection: {
        baseline: {
          pieces: { label: "Pieces shipped (FY 2025-26)", value: 3240000, display: "32,40,000 pieces", tag: "V" },
          grams: { label: "Fabric per piece", value: 211, display: "211 g", tag: "D" },
          fabric_cost: { label: "Fabric cost per year", value: 279612000, display: "₹27,96,12,000", tag: "D" },
          store_hours: {
            label: "Staff hours on fabric registers and matching, per month (your team’s estimate)",
            value: 300,
            display: "300 hours",
            tag: "A"
          },
          save_share: { label: "Share of those hours the tracker removes", value: 35, display: "35%", tag: "A" },
          fte_hours: { label: "Working hours of one full-time person per month", value: 200, display: "200 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Fabric saved",
            min: 1,
            max: 5,
            step: 0.5,
            default: 2.5,
            unit: "%",
            tag: "A",
            source: "Cut planning saves at least 2% of fabric issued (Methods Apparel Consultancy, 2010, a seller of such software); one factory reported 10% with intelloCut (maker’s own claim, 2015). We start at 1% and cap at 5%, inside your 6.2% gap to costing."
          },
          {
            id: "adoption",
            label: "Share of orders cut with it",
            min: 25,
            max: 100,
            step: 25,
            default: 75,
            unit: "%",
            tag: "A",
            source: "Your choice; start with polos and hoodies, which run furthest over."
          },
          {
            id: "months",
            label: "Months to go live",
            min: 2,
            max: 6,
            step: 1,
            default: 3,
            unit: "months",
            tag: "A",
            source: "Tivor engineering estimate (A): 8–10 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build."
          }
        ],
        scenarios: {
          cautious: { effect: 1.5, adoption: 50, months: 4 },
          expected: { effect: 2.5, adoption: 75, months: 3 },
          ambitious: { effect: 4, adoption: 100, months: 2 }
        },
        outputs: [
          {
            id: "problem",
            label: "Fabric per piece",
            before: "b.grams",
            after: "b.grams*(1 - l.effect/100*l.adoption/100)",
            format: "number",
            suffix: " g"
          },
          {
            id: "gain",
            label: "Extra profit per year (less fabric bought)",
            formula: "b.fabric_cost*l.effect/100*l.adoption/100",
            format: "money"
          },
          {
            id: "revenue",
            label: "Revenue effect per year (none: the same orders use less fabric)",
            formula: "0",
            format: "money",
            note: "Buying less fabric also frees cash tied up in stock; we do not count that here."
          },
          {
            id: "hours",
            label: "Staff hours freed per month",
            formula: "b.store_hours*b.save_share/100*l.adoption/100",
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
            format: "months",
            note: "Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off."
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
            text: "Cut planning saves at least 2% of fabric issued",
            source: "Apparel Resources, “Cut order planning: key to cutting room productivity”, Methods Apparel Consultancy, 2010 (a seller of such software)",
            url: "https://apparelresources.com/technology-news/manufacturing-tech/cut-order-planning-key-cutting-room-productivity"
          },
          {
            text: "One factory saved 10% of fabric with intelloCut",
            source: "Textile World, “Aman Graphics Selects ThreadSol’s intelloCut”, Sep 2015 (maker’s own claim)",
            url: "https://www.textileworld.com/textile-world/knitting-apparel/2015/09/aman-graphics-selects-threadsols-intellocut/"
          },
          {
            text: "Fabric is the largest part of a garment’s price: 43% in a worked example, ahead of making at 24%",
            source: "CBI (Netherlands Ministry of Foreign Affairs), “How to calculate the cost-price of an apparel item”, worked example sheet",
            url: "https://cbi.eu/sites/default/files/inline-files/APPENDIX%20-how%20to%20calculate%20the%20cost-price%20for%20an%20apparel%20item.pdf"
          },
          {
            text: "Hours freed: 35% of fabric register hours",
            source: "Assumption (A): weights read from scales and rolls scanned instead of written and typed"
          },
          { text: "One full-time person works 200 hours a month", source: "Assumption (A) for India: 6-day week" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 1400000,
        cost_high: 2200000,
        cost_display: "₹14,00,000–₹22,00,000 (sample estimate)",
        running_monthly: 22000,
        running_display: "₹22,000 a month",
        weeks: "8–10 weeks",
        includes: [
          "Three connected scales: fabric store and two cutting tables (standard items Tivor buys through a local supplier and fits)",
          "Barcode labels and two handheld scanners",
          "Fabric tracking software with same-day alerts per lay",
          "AI assistant for leftover fabric and purchase quantities",
          "Connection to your accounting system and marker files",
          "Training for the store and cutting teams"
        ] },
      fair_note: "Tivor builds this, using standard scales and scanners bought through a local supplier. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.",
      cta: "Request a quote"
    },
    sol_line: {
      problem: "Sewing lines run at 46% efficiency against 55% costed, adding ₹2.60 to every piece",
      tab: "Sewing lines too slow",
      name: "Live sewing-line tracker",
      kinds: ["hardware", "software", "ai_assistant", "automation"],
      why_it_keeps_happening: {
        text: "Supervisors learn the day’s output from a paper tally the next morning. By then the lost hours cannot be recovered, and nobody can see which operation held the line back.",
        proof: [
          { figure: "46% average; line 2 at 37%", where: "Daily output sheets (scanned PDF) · FY 2025-26" }
        ]
      },
      cost_of_waiting: {
        text: "Another 12 months at today’s efficiency adds the same extra making cost to every piece.",
        figure: "₹84,24,000",
        tag: "D",
        basis: "₹2.60 a piece on 32,40,000 pieces, FY 2025-26"
      },
      without_software: [
        "Count output every hour at each line end on a whiteboard, against the hourly target.",
        "Move a helper to the slowest operation whenever a line falls 10% behind by mid-morning.",
        "Review the worst line with its supervisor every day for 10 minutes."
      ],
      what_it_does: [
        "Counts finished bundles at each operation with barcode tags on bundles and small scanners, or counters on the machines",
        "Shows each line’s output against its hourly target on a screen beside the line",
        "Alerts the supervisor within the hour when a line falls behind, naming the slowest operation",
        "An AI assistant drafts the next morning’s line plan and answers “which operators need training on this style?”",
        "Feeds actual minutes back into costing, so new quotes use real efficiency"
      ],
      before: "Before: on Tuesday morning the production manager learns that line 2 made 1,800 pieces on Monday against 2,600 planned.",
      after: "After: at 11 a.m. on Monday the line 2 supervisor sees collar attaching is 40 pieces an hour behind and moves a helper there.",
      strength: "moderate",
      change_mind: "If the hourly boards show lines wait for fabric or trims, not for slow operations, live tracking would gain less. Then planning materials matters more.",
      projection: {
        baseline: {
          making_cost: { label: "Making (sewing) cost per year", value: 51516000, display: "₹5,15,16,000", tag: "D" },
          eff: { label: "Sewing efficiency", value: 46, display: "46%", tag: "D" },
          sup_hours: {
            label: "Staff hours on output tallies and reports, per month (your team’s estimate)",
            value: 360,
            display: "360 hours",
            tag: "A"
          },
          save_share: { label: "Share of those hours the tracker removes", value: 50, display: "50%", tag: "A" },
          fte_hours: { label: "Working hours of one full-time person per month", value: 200, display: "200 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Efficiency gain",
            min: 2,
            max: 12,
            step: 1,
            default: 6,
            unit: "points",
            tag: "A",
            source: "Top of range: a university pilot of live line tracking raised efficiency by 25% (from 46% that is about 12 points) and cut labour cost by 8% (Hong Kong Polytechnic University, 2012). Planning software users report about 9% a year (maker’s own claim, 2023). Bottom: a cautious floor of 2 points (A)."
          },
          {
            id: "adoption",
            label: "Share of sewing lines using it",
            min: 25,
            max: 100,
            step: 25,
            default: 75,
            unit: "%",
            tag: "A",
            source: "Your choice; start with lines 2 and 5, the slowest."
          },
          {
            id: "months",
            label: "Months to go live",
            min: 3,
            max: 6,
            step: 1,
            default: 3,
            unit: "months",
            tag: "A",
            source: "Tivor engineering estimate (A): 10–12 weeks to go live, so 3 months. The slider cannot go faster than the quickest build."
          }
        ],
        scenarios: {
          cautious: { effect: 3, adoption: 50, months: 4 },
          expected: { effect: 6, adoption: 75, months: 3 },
          ambitious: { effect: 8, adoption: 100, months: 3 }
        },
        outputs: [
          {
            id: "problem",
            label: "Sewing efficiency",
            before: "b.eff",
            after: "b.eff + l.effect*l.adoption/100",
            format: "pct1"
          },
          {
            id: "gain",
            label: "Extra profit per year (fewer paid minutes for the same output)",
            formula: "b.making_cost*(1 - b.eff/(b.eff + l.effect*l.adoption/100))",
            format: "money"
          },
          {
            id: "revenue",
            label: "Revenue effect per year (not counted: freed line time could take more orders)",
            formula: "0",
            format: "money",
            note: "We count the gain once, as less overtime and contract labour for the same output."
          },
          {
            id: "hours",
            label: "Staff hours freed per month",
            formula: "b.sup_hours*b.save_share/100*l.adoption/100",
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
            format: "months",
            note: "Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off."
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
            text: "Efficiency gain: 2 to 12 points",
            source: "Hong Kong Polytechnic University, “PolyU-developed AI-based RFID system raises efficiency of apparel industry”, 25 Dec 2012",
            url: "https://www.polyu.edu.hk/kteo/about-kteo/news-and-events/news-releases/2012/20121225/"
          },
          {
            text: "Planning software user reports 9% productivity gain a year",
            source: "Textalks, “ApparelTech improves annual productivity by 9% … with Coats Digital’s FastReactPlan”, 15 Aug 2023 (maker’s own claim)",
            url: "https://textalks.com/appareltech-improves-annual-productivity-by-9-and-increases-otdp-by-7-with-coats-digitals-fastreactplan/"
          },
          {
            text: "Indian factories average about 47% efficiency; benchmark about 56%",
            source: "Online Clothing Study, “Efficiency Levels of Major Apparel Manufacturing Clusters in India” (Technopak data), 2012",
            url: "https://onlineclothingstudy.com/2012/07/efficiency-levels-of-major-apparel.html"
          },
          {
            text: "Hours freed: 50% of tally and report hours",
            source: "Assumption (A): counts come from scanners instead of paper tallies"
          },
          { text: "One full-time person works 200 hours a month", source: "Assumption (A) for India: 6-day week" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 2400000,
        cost_high: 3600000,
        cost_display: "₹24,00,000–₹36,00,000 (sample estimate)",
        running_monthly: 30000,
        running_display: "₹30,000 a month",
        weeks: "10–12 weeks",
        includes: [
          "Bundle barcode tags and scanners for 6 lines",
          "One screen per line showing hour-by-hour output",
          "Alerts to supervisors’ phones",
          "AI assistant for line plans and training needs",
          "Actual minutes fed back into costing",
          "Training for supervisors"
        ],
      },
      fair_note: "Tivor builds this and supplies and fits the scanners and screens. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.",
      cta: "Request a quote"
    }
  },
  caveats: [
    "Line efficiency is the simple average of six lines; each line was paid about the same minutes (A).",
    "Fabric per piece uses fabric issued to cutting ÷ pieces shipped, so fabric in rejected pieces counts as over-use.",
    "Line capacity assumes 60 operators, 8 hours and 26 days per line per month (A).",
    "Only one version of the stock register was sent, so stock figures are checked against one source.",
    "Buyer names are shortened to type and letter. All figures on this page are sample data.",
    "Projections in “Making the fixes stick” are not promises; they show what could change under the stated assumptions.",
    "This is not an audit."
  ],
  research: {
    doc: "docs/80-industries/textiles.md",
    sources: [
      {
        title: "Online Clothing Study: Check the health of a garment factory by measuring cost per minute (May 2023)",
        url: "https://onlineclothingstudy.com/2023/05/check-health-of-garment-factory-by.html"
      },
      {
        title: "Online Clothing Study: Efficiency levels of major apparel manufacturing clusters in India (Technopak data, 2012)",
        url: "https://onlineclothingstudy.com/2012/07/efficiency-levels-of-major-apparel.html"
      },
      {
        title: "Online Clothing Study: What is cut to ship ratio in apparel industry?",
        url: "https://onlineclothingstudy.com/2013/10/what-is-cut-to-ship-ratio-in-apparel.html"
      },
      {
        title: "Hong Kong Polytechnic University: RFID system raises efficiency of apparel industry (25 Dec 2012)",
        url: "https://www.polyu.edu.hk/kteo/about-kteo/news-and-events/news-releases/2012/20121225/"
      },
      {
        title: "Textalks: ApparelTech productivity up 9% with FastReactPlan (15 Aug 2023)",
        url: "https://textalks.com/appareltech-improves-annual-productivity-by-9-and-increases-otdp-by-7-with-coats-digitals-fastreactplan/"
      },
      {
        title: "Apparel Resources: Cut order planning, key to cutting room productivity (2010)",
        url: "https://apparelresources.com/technology-news/manufacturing-tech/cut-order-planning-key-cutting-room-productivity"
      },
      {
        title: "CRISIL Ratings: Tamil Nadu garment exporters to see 8-10% revenue growth (4 Oct 2024)",
        url: "https://www.crisilratings.com/en/home/newsroom/press-releases/2024/10/tamil-nadu-garment-exporters-to-see-8-10-percent-revenue-growth.html"
      },
      {
        title: "TaxGuru: Applicability of section 43B(h) of the Income Tax Act",
        url: "https://taxguru.in/income-tax/applicability-provisions-section-43bh-income-tax-act-1961.html"
      }
    ]
  }
});
