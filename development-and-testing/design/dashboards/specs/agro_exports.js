// Industry pack: agro_exports (Agro & food exports). SAMPLE DATA ONLY: every name and number is made up.
// Format: design/dashboards/SPEC.md section 3. Research and citations: docs/80-industries/agro_exports.md
// Waterfall steps carry signed values (down steps are negative). Money display strings use Indian grouping.
PGD.add({
  id: "agro_exports",
  label: "Agro & food exports",
  client: {
    name: "Sample Exporter Pvt Ltd",
    country: "IN",
    currency: "INR",
    locale: "en-IN",
    note: "Made-up client: basmati rice and whole spices to the Gulf, UK and EU"
  },
  period: {
    current: "FY 2025-26",
    options: ["FY 2023-24", "FY 2024-25", "FY 2025-26", "Q1 FY 2026-27 (partial)", "All 3 years"]
  },
  trust: "full",
  layout: "classic",
  motif: { pattern: "diagonal-hatch", glyph: "ship" },
  hero_type: "timeline",
  vocabulary: {
    unit: "tonne",
    units: "tonnes",
    shipment: "shipment",
    shipments: "shipments",
    lot: "lot",
    lots: "lots",
    container: "container",
    buyer: "buyer"
  },
  kpis: [
    {
      id: "k_profit",
      label: "Profit after interest",
      value: "₹1,27,60,000",
      tag: "D",
      definition: "Export sales + incentives − all costs − interest",
      delta: "₹3,16,68,000 in FY 2024-25",
      metric: "pl_after_interest"
    },
    {
      id: "k_sales",
      label: "Export sales",
      value: "₹86,40,00,000",
      tag: "V",
      definition: "Invoice value of shipments made in the year",
      delta: "+11.2% vs FY 2024-25",
      metric: "revenue_invoiced"
    },
    {
      id: "k_margin_t",
      label: "Margin a tonne",
      value: "₹8,100",
      tag: "D",
      definition: "(Sales − produce, processing and freight) ÷ tonnes shipped",
      delta: "−₹2,700 vs FY 2024-25",
      metric: "contribution_per_unit"
    },
    {
      id: "k_loss",
      label: "Weight lost",
      value: "3.1%",
      tag: "D",
      definition: "(Tonnes bought − shipped − by-products sold) ÷ tonnes bought",
      delta: "2.2% in FY 2024-25; allowance 1.2%",
      metric: "weight_loss_pct"
    },
    {
      id: "k_days",
      label: "Days to money",
      value: "74 days",
      tag: "D",
      definition: "Shipping date to money received, weighted by value",
      delta: "Buyers agreed 45 days on average",
      metric: "days_shipment_to_cash"
    },
    {
      id: "k_incent",
      label: "Incentives not yet received",
      value: "₹35,20,000",
      tag: "D",
      definition: "RoDTEP and drawback earned on this year’s shipments, not yet in the bank",
      delta: "₹14,40,000 not yet claimed",
      metric: "incentives_pending"
    }
  ],
  basics: {
    opening: "₹2,14,30,000",
    money_in: "₹1,02,46,80,000",
    money_out: "₹1,03,38,40,000",
    closing: "₹1,22,70,000",
    tag: "V"
  },
  sections: {
    s_lot_timeline: {
      type: "timeline",
      title: "Each lot’s journey: bought, stored, cleaned, shipped",
      subtitle: "Six largest lots shipped in Jan–Mar 2026. Outline = days in store after buying. Hatched = cleaning, sorting and packing. Solid = to port and on board. Note = weight lost between arrival weighment and packed weight.",
      branch: "p2",
      width: "full",
      data: {
        axis: ["Day 0", "15", "30", "45", "60", "75", "90", "105", "120"],
        axis_label: "Days after the lot arrived",
        items: [
          {
            label: "Lot R-0412 · 1121 sella · 310 t",
            segments: [
              { from: 0, to: 6.4, label: "In store 96 days", style: "outline" },
              { from: 6.4, to: 6.93, label: "Cleaning 8 days", style: "hatched" },
              { from: 6.93, to: 7.53, label: "To port 9 days", style: "solid" }
            ],
            note: "Weight lost 4.6%"
          },
          {
            label: "Lot R-0437 · Pusa basmati · 260 t",
            segments: [
              { from: 0, to: 4.73, label: "In store 71 days", style: "outline" },
              { from: 4.73, to: 5.2, label: "Cleaning 7 days", style: "hatched" },
              { from: 5.2, to: 5.73, label: "To port 8 days", style: "solid" }
            ],
            note: "Weight lost 3.8%"
          },
          {
            label: "Lot R-0455 · 1121 sella · 280 t",
            segments: [
              { from: 0, to: 4.27, label: "In store 64 days", style: "outline" },
              { from: 4.27, to: 4.8, label: "Cleaning 8 days", style: "hatched" },
              { from: 4.8, to: 5.33, label: "To port 8 days", style: "solid" }
            ],
            note: "Weight lost 3.7%"
          },
          {
            label: "Lot R-0468 · Pusa basmati · 240 t",
            segments: [
              { from: 0, to: 2.33, label: "In store 35 days", style: "outline" },
              { from: 2.33, to: 2.73, label: "Cleaning 6 days", style: "hatched" },
              { from: 2.73, to: 3.27, label: "To port 8 days", style: "solid" }
            ],
            note: "Weight lost 2.1%"
          },
          {
            label: "Lot S-0119 · Cumin · 90 t",
            segments: [
              { from: 0, to: 1.47, label: "In store 22 days", style: "outline" },
              { from: 1.47, to: 1.8, label: "Cleaning 5 days", style: "hatched" },
              { from: 1.8, to: 2.27, label: "To port 7 days", style: "solid" }
            ],
            note: "Weight lost 1.6%"
          },
          {
            label: "Lot S-0131 · Coriander · 70 t",
            segments: [
              { from: 0, to: 1.2, label: "In store 18 days", style: "outline" },
              { from: 1.2, to: 1.47, label: "Cleaning 4 days", style: "hatched" },
              { from: 1.47, to: 2, label: "To port 8 days", style: "solid" }
            ],
            note: "Weight lost 1.4%"
          }
        ]
      },
      finding: "Lots stored more than 60 days lost 3.7–4.6% of their weight; lots stored under 40 days lost 1.4–2.1%.",
      proof: [
        {
          figure: "4.6% on lot R-0412",
          where: "Weighbridge slips (PDF scans) · Dec 2025 · slips 4412–4431 against packing list PL-0412"
        },
        { figure: "310 t bought", where: "Purchase register (Excel) · sheet FY 2025-26 · rows 1880–1902" }
      ]
    },
    s_cash_timeline: {
      type: "timeline",
      title: "From shipping to money in the bank, shipment by shipment",
      subtitle: "Six shipments from Oct 2025–Jan 2026, days counted from the bill of lading date. Hatched = our documents reaching the bank (including corrections). Solid = credit period the buyer agreed. Outline = days paid after the due date.",
      branch: "c1",
      width: "full",
      data: {
        axis: ["Day 0", "15", "30", "45", "60", "75", "90", "105", "120"],
        axis_label: "Days after the bill of lading date",
        items: [
          {
            label: "SB 2231 · Gulf buyer A · 4 containers",
            segments: [
              { from: 0, to: 1.27, label: "Documents 19 days", style: "hatched" },
              { from: 1.27, to: 5.27, label: "Agreed credit 60 days", style: "solid" },
              { from: 5.27, to: 6.93, label: "Late 25 days", style: "outline" }
            ],
            note: "₹88,40,000 · paid on day 104"
          },
          {
            label: "SB 2248 · UK buyer C · 3 containers",
            segments: [
              { from: 0, to: 0.4, label: "Documents 6 days", style: "hatched" },
              { from: 0.4, to: 3.4, label: "Agreed credit 45 days", style: "solid" },
              { from: 3.4, to: 3.6, label: "Late 3 days", style: "outline" }
            ],
            note: "₹74,10,000 · paid on day 54"
          },
          {
            label: "SB 2260 · EU buyer D · 2 containers",
            segments: [
              { from: 0, to: 1.47, label: "Documents 22 days", style: "hatched" },
              { from: 1.47, to: 3.47, label: "Agreed credit 30 days", style: "solid" },
              { from: 3.47, to: 3.87, label: "Late 6 days", style: "outline" }
            ],
            note: "₹49,92,000 · paid on day 58"
          },
          {
            label: "SB 2274 · Gulf buyer B · 3 containers",
            segments: [
              { from: 0, to: 0.8, label: "Documents 12 days", style: "hatched" },
              { from: 0.8, to: 3.8, label: "Agreed credit 45 days", style: "solid" },
              { from: 3.8, to: 4.2, label: "Late 6 days", style: "outline" }
            ],
            note: "₹67,86,000 · paid on day 63"
          },
          {
            label: "SB 2291 · EU buyer E · 2 containers",
            segments: [
              { from: 0, to: 1.13, label: "Documents 17 days", style: "hatched" },
              { from: 1.13, to: 5.13, label: "Agreed credit 60 days", style: "solid" },
              { from: 5.13, to: 6.13, label: "Late 15 days", style: "outline" }
            ],
            note: "₹49,92,000 · paid on day 92"
          },
          {
            label: "SB 2305 · Gulf buyer A · 5 containers",
            segments: [
              { from: 0, to: 0.93, label: "Documents 14 days", style: "hatched" },
              { from: 0.93, to: 4.93, label: "Agreed credit 60 days", style: "solid" },
              { from: 4.93, to: 6.6, label: "Late 25 days", style: "outline" }
            ],
            note: "₹1,10,50,000 · paid on day 99"
          }
        ]
      },
      finding: "On these six shipments our own documents took 6–22 days, and late payment added 3–25 days on top of the agreed credit.",
      proof: [
        {
          figure: "Day 104 for SB 2231",
          where: "Bank statement, export collection account (PDF) · page 9 · line 14"
        },
        { figure: "19 days to bank", where: "Bank covering letters (PDF) · SB 2231 · date stamp" }
      ]
    },
    s_buyer_timeline: {
      type: "timeline",
      title: "How long each buyer takes, from order to money",
      subtitle: "Average per buyer, FY 2025-26, weighted by shipment value. Outline = order to shipment. Solid = shipment to the agreed due date (documents plus credit). Hatched = paid after the due date.",
      branch: "g2",
      width: "full",
      data: {
        axis: ["Order", "15", "30", "45", "60", "75", "90", "105", "120", "135"],
        axis_label: "Days from order",
        items: [
          {
            label: "Gulf buyer A (Dubai)",
            segments: [
              { from: 0, to: 2, label: "Order to ship 30 days", style: "outline" },
              { from: 2, to: 7.07, label: "To due date 76 days", style: "solid" },
              { from: 7.07, to: 8.4, label: "Late 20 days", style: "hatched" }
            ],
            note: "₹5,000 a tonne · paid 96 days after shipping"
          },
          {
            label: "Gulf buyer B (Riyadh)",
            segments: [
              { from: 0, to: 1.67, label: "Order to ship 25 days", style: "outline" },
              { from: 1.67, to: 5.13, label: "To due date 52 days", style: "solid" },
              { from: 5.13, to: 5.53, label: "Late 6 days", style: "hatched" }
            ],
            note: "₹7,000 a tonne · paid 58 days after shipping"
          },
          {
            label: "UK buyer C (London)",
            segments: [
              { from: 0, to: 1.87, label: "Order to ship 28 days", style: "outline" },
              { from: 1.87, to: 5.27, label: "To due date 51 days", style: "solid" },
              { from: 5.27, to: 5.33, label: "Late 1 day", style: "hatched" }
            ],
            note: "₹11,000 a tonne · paid 52 days after shipping"
          },
          {
            label: "EU buyer D (Rotterdam)",
            segments: [
              { from: 0, to: 2.33, label: "Order to ship 35 days", style: "outline" },
              { from: 2.33, to: 6.07, label: "To due date 56 days", style: "solid" },
              { from: 6.07, to: 6.4, label: "Late 5 days", style: "hatched" }
            ],
            note: "₹12,500 a tonne · paid 61 days after shipping"
          },
          {
            label: "EU buyer E (Hamburg)",
            segments: [
              { from: 0, to: 2, label: "Order to ship 30 days", style: "outline" },
              { from: 2, to: 6.8, label: "To due date 72 days", style: "solid" },
              { from: 6.8, to: 7.87, label: "Late 16 days", style: "hatched" }
            ],
            note: "₹4,000 a tonne · paid 88 days after shipping"
          }
        ]
      },
      finding: "Buyer A takes 126 days from order to money and earns ₹5,000 a tonne; buyer C takes 80 days and earns ₹11,000.",
      proof: [
        {
          figure: "96 days for buyer A",
          where: "Sales register (Excel) · sheet FY 2025-26 · column R (days to receipt)"
        },
        { figure: "₹5,000 a tonne", where: "Costing sheet by buyer (Excel) · sheet Buyers · row 4" }
      ]
    },
    s_profit_bridge: {
      type: "waterfall",
      title: "Why profit after interest fell from FY 2024-25 to FY 2025-26",
      subtitle: "Start = profit after interest FY 2024-25. Each step is the change caused by one driver, worked out by code from the sales and purchase registers. End = profit after interest FY 2025-26.",
      branch: "p1",
      width: "half",
      data: {
        unit: "₹",
        steps: [
          { label: "Profit after interest, FY 2024-25", value: 31668000, display: "₹3,16,68,000", kind: "start" },
          { label: "More tonnes shipped", value: 9720000, display: "+₹97,20,000", kind: "up" },
          {
            label: "Buying prices rose faster than selling prices",
            value: -15288000,
            display: "−₹1,52,88,000",
            kind: "down"
          },
          { label: "More weight lost", value: -6732000, display: "−₹67,32,000", kind: "down" },
          { label: "Freight, demurrage and detention", value: -3900000, display: "−₹39,00,000", kind: "down" },
          { label: "Lower incentive rates", value: -1400000, display: "−₹14,00,000", kind: "down" },
          { label: "More interest", value: -1308000, display: "−₹13,08,000", kind: "down" },
          { label: "Profit after interest, FY 2025-26", value: 12760000, display: "₹1,27,60,000", kind: "end" }
        ]
      },
      finding: "Shipping more added ₹97,20,000, but the price squeeze alone took ₹1,52,88,000.",
      proof: [
        { figure: "₹1,27,60,000", where: "Profit and loss statement (PDF) · FY 2025-26 · page 2 · line 31" },
        { figure: "₹3,16,68,000", where: "Profit and loss statement (PDF) · FY 2024-25 · page 2 · line 31" }
      ]
    },
    s_ladder: {
      type: "ladder",
      title: "Where the money goes: from sales to profit",
      subtitle: "FY 2025-26. Bars drawn to scale against export sales. Per tonne = amount ÷ 9,600 tonnes shipped.",
      branch: "p1",
      width: "half",
      data: {
        rows: [
          { label: "Export sales", display: "₹86,40,00,000", pct: 100, per_unit: "₹90,000 a tonne" },
          {
            label: "After produce, processing and freight",
            display: "₹7,77,60,000",
            pct: 9,
            per_unit: "₹8,100 a tonne"
          },
          {
            label: "After incentives, overheads and bank charges",
            display: "₹4,21,60,000",
            pct: 4.88,
            per_unit: "₹4,392 a tonne"
          },
          { label: "After interest", display: "₹1,27,60,000", pct: 1.48, per_unit: "₹1,329 a tonne" }
        ]
      },
      finding: "Out of every ₹100 of sales, about ₹1.48 is left after interest.",
      proof: [
        { figure: "₹86,40,00,000", where: "Sales register (Excel) · sheet FY 2025-26 · total row 9,712" },
        {
          figure: "₹2,94,00,000 interest",
          where: "Packing-credit and term-loan statements (PDF) · FY 2025-26 · summary page"
        }
      ]
    },
    s_price_spread: {
      type: "line",
      title: "Selling price and buying price per tonne, month by month",
      subtitle: "FY 2025-26. Solid = average selling price per tonne shipped (invoice value ÷ tonnes on shipping bills). Dashed = average buying price per tonne bought (purchase bills ÷ tonnes on arrival weighment).",
      branch: "p1",
      width: "half",
      data: {
        labels: ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"],
        unit: "₹ a tonne",
        series: [
          {
            name: "Selling price a tonne",
            values: [88400, 88700, 89000, 89300, 89600, 89900, 90100, 90400, 90600, 90900, 91200, 91900],
            displays: [
              "₹88,400",
              "₹88,700",
              "₹89,000",
              "₹89,300",
              "₹89,600",
              "₹89,900",
              "₹90,100",
              "₹90,400",
              "₹90,600",
              "₹90,900",
              "₹91,200",
              "₹91,900"
            ],
            style: "solid"
          },
          {
            name: "Buying price a tonne",
            values: [64800, 65400, 66100, 66900, 67500, 67900, 68300, 68800, 69200, 69700, 70200, 71200],
            displays: [
              "₹64,800",
              "₹65,400",
              "₹66,100",
              "₹66,900",
              "₹67,500",
              "₹67,900",
              "₹68,300",
              "₹68,800",
              "₹69,200",
              "₹69,700",
              "₹70,200",
              "₹71,200"
            ],
            style: "dashed"
          }
        ]
      },
      finding: "The gap shrank from ₹23,600 a tonne in April to ₹20,700 in March: buying prices rose 9.9%, selling prices 4.0%.",
      proof: [
        {
          figure: "₹71,200 in March",
          where: "Purchase register (Excel) · sheet FY 2025-26 · Mar 2026 subtotal row 10,488"
        },
        {
          figure: "₹91,900 in March",
          where: "Sales register (Excel) · sheet FY 2025-26 · Mar 2026 subtotal row 9,690"
        }
      ]
    },
    s_loss_bullet: {
      type: "bullet",
      title: "Weight lost by product against the allowance",
      subtitle: "FY 2025-26. Bar = weight lost as % of tonnes bought (tonnes bought − tonnes shipped − by-products sold). Mark = the 1.2% allowance in your costing sheet. Lower is better.",
      branch: "p2",
      width: "half",
      data: {
        rows: [
          {
            label: "1121 basmati (sella)",
            actual: 3.5,
            target: 1.2,
            max: 4,
            better: "lower",
            display: "3.5% (182 t)",
            target_display: "Allowance 1.2%"
          },
          {
            label: "Pusa basmati",
            actual: 3,
            target: 1.2,
            max: 4,
            better: "lower",
            display: "3.0% (99 t)",
            target_display: "Allowance 1.2%"
          },
          {
            label: "Cumin",
            actual: 2,
            target: 1.2,
            max: 4,
            better: "lower",
            display: "2.0% (22 t)",
            target_display: "Allowance 1.2%"
          },
          {
            label: "Coriander",
            actual: 2.5,
            target: 1.2,
            max: 4,
            better: "lower",
            display: "2.5% (20 t)",
            target_display: "Allowance 1.2%"
          },
          {
            label: "Turmeric",
            actual: 3,
            target: 1.2,
            max: 4,
            better: "lower",
            display: "3.0% (18 t)",
            target_display: "Allowance 1.2%"
          }
        ]
      },
      finding: "Every product lost more than the allowance; 1121 sella lost 182 t, over half of the 341 t total.",
      proof: [
        { figure: "11,000 t bought", where: "Purchase register (Excel) · sheet FY 2025-26 · column K total" },
        {
          figure: "9,600 t shipped",
          where: "Shipping bills (customs download, Excel) · FY 2025-26 · column N total"
        }
      ]
    },
    s_demurrage: {
      type: "hbars",
      title: "Where demurrage and detention charges came from",
      subtitle: "FY 2025-26. Charges from shipping lines and port for containers held past free time, grouped by cause noted on each invoice. Count = containers charged.",
      branch: "p3",
      width: "half",
      data: {
        unit: "₹",
        rows: [
          {
            label: "Documents not ready when the ship sailed",
            value: 1820000,
            display: "₹18,20,000",
            note: "23 containers"
          },
          {
            label: "Container loading late at our store",
            value: 1160000,
            display: "₹11,60,000",
            note: "15 containers"
          },
          { label: "Customs and inspection holds", value: 860000, display: "₹8,60,000", note: "9 containers" }
        ],
        total: { label: "All demurrage and detention", display: "₹38,40,000" }
      },
      finding: "Late documents caused ₹18,20,000 of the ₹38,40,000, almost half.",
      proof: [
        { figure: "₹38,40,000", where: "Shipping line invoices (PDF) · FY 2025-26 · 47 invoices · summary sheet" },
        { figure: "23 containers", where: "Forwarder statement (Excel) · sheet Detention · rows 2–24" }
      ]
    },
    s_ageing: {
      type: "stacked_bar",
      title: "Money owed by buyers, by market and age",
      subtitle: "On 31 Mar 2026. Each bar = one market; segments = days since the invoice date: 0–30, 31–60, 61–90, over 90. Darker = older.",
      branch: "c2",
      width: "half",
      data: {
        categories: ["Gulf", "UK", "EU", "Others"],
        buckets: ["0–30 days", "31–60 days", "61–90 days", "Over 90 days"],
        values: [
          [29000000, 26000000, 19000000, 9600000],
          [17000000, 11000000, 2400000, 0],
          [15000000, 10000000, 7000000, 2200000],
          [10000000, 5000000, 2000000, 0]
        ],
        displays: [
          ["₹2,90,00,000", "₹2,60,00,000", "₹1,90,00,000", "₹96,00,000"],
          ["₹1,70,00,000", "₹1,10,00,000", "₹24,00,000", "₹0"],
          ["₹1,50,00,000", "₹1,00,00,000", "₹70,00,000", "₹22,00,000"],
          ["₹1,00,00,000", "₹50,00,000", "₹20,00,000", "₹0"]
        ],
        totals_display: ["₹8,36,00,000", "₹3,04,00,000", "₹3,42,00,000", "₹1,70,00,000"],
        unit: "₹",
        total_label: "Total owed: ₹16,52,00,000"
      },
      finding: "Gulf buyers owe ₹8,36,00,000, half of the total, and most of the money over 60 days.",
      proof: [
        { figure: "₹16,52,00,000", where: "Debtors ageing report (Tally, PDF) · 31 Mar 2026 · page 3 · total line" },
        { figure: "₹16,52,00,000", where: "Debtors ageing report (Tally, Excel) · 31 Mar 2026 · cell H212" }
      ]
    },
    s_cash_months: {
      type: "bars",
      title: "Invoiced against money received from buyers, month by month",
      subtitle: "FY 2025-26. Solid = export invoices raised in the month. Outline = money received from buyers in the month (bank statement credits tagged to buyers).",
      branch: "c2",
      width: "half",
      data: {
        labels: ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"],
        unit: "₹",
        stacked: false,
        series: [
          {
            name: "Invoiced",
            values: [61000000, 65500000, 70000000, 72000000, 69000000, 74000000, 76000000, 73500000, 74500000, 71000000, 76000000, 81500000],
            displays: [
              "₹6,10,00,000",
              "₹6,55,00,000",
              "₹7,00,00,000",
              "₹7,20,00,000",
              "₹6,90,00,000",
              "₹7,40,00,000",
              "₹7,60,00,000",
              "₹7,35,00,000",
              "₹7,45,00,000",
              "₹7,10,00,000",
              "₹7,60,00,000",
              "₹8,15,00,000"
            ],
            style: "solid"
          },
          {
            name: "Received from buyers",
            values: [65000000, 60000000, 63000000, 70000000, 74000000, 67000000, 72000000, 76000000, 74000000, 70000000, 77000000, 84000000],
            displays: [
              "₹6,50,00,000",
              "₹6,00,00,000",
              "₹6,30,00,000",
              "₹7,00,00,000",
              "₹7,40,00,000",
              "₹6,70,00,000",
              "₹7,20,00,000",
              "₹7,60,00,000",
              "₹7,40,00,000",
              "₹7,00,00,000",
              "₹7,70,00,000",
              "₹8,40,00,000"
            ],
            style: "outline"
          }
        ]
      },
      finding: "Money received trailed invoices in 7 of 12 months; buyers owed ₹1,20,00,000 more at year end than at the start.",
      proof: [
        {
          figure: "₹85,20,00,000 received",
          where: "Bank statement, export collection account (PDF) · FY 2025-26 · all pages"
        },
        {
          figure: "₹85,20,00,000 received",
          where: "Bank statement, export collection account (Excel) · FY 2025-26 · column F total"
        }
      ]
    },
    s_discrepancies: {
      type: "hbars",
      title: "Why the bank sent documents back",
      subtitle: "FY 2025-26. Letter-of-credit presentations returned by the bank with errors, by the first error the bank listed. Count = presentations.",
      branch: "c1",
      width: "half",
      data: {
        unit: "presentations",
        rows: [
          { label: "Dates late or past expiry", value: 14, display: "14" },
          { label: "Goods description differs from the credit", value: 11, display: "11" },
          { label: "Certificate missing (plant health, fumigation)", value: 9, display: "9" },
          { label: "Weights differ between documents", value: 7, display: "7" }
        ],
        total: { label: "Returned with errors", display: "41 of 58 (71%)" }
      },
      finding: "41 of 58 presentations came back with errors; each one held up payment and added a bank fee.",
      proof: [
        { figure: "41 of 58", where: "Bank discrepancy advices (PDF) · FY 2025-26 · 41 advices" },
        { figure: "₹6,15,000 fees", where: "Bank charges ledger (Tally, Excel) · FY 2025-26 · rows 12–53" }
      ]
    },
    s_incentive_funnel: {
      type: "funnel",
      title: "Export incentives: earned, claimed, approved, received",
      subtitle: "RoDTEP and duty drawback on FY 2025-26 shipments. Earned = rate × shipment value. Claimed = claims filed on the customs and trade portals. Received = money credited by 31 Mar 2026.",
      branch: "c3",
      width: "half",
      data: {
        stages: [
          { label: "Earned on shipments", value: 7200000, display: "₹72,00,000" },
          { label: "Claim filed", value: 5760000, display: "₹57,60,000" },
          { label: "Approved", value: 4930000, display: "₹49,30,000" },
          { label: "Money received", value: 3680000, display: "₹36,80,000" }
        ]
      },
      finding: "₹35,20,000 earned this year is not yet in the bank, and ₹14,40,000 of it has no claim filed.",
      proof: [
        { figure: "₹72,00,000", where: "Incentive register (Excel) · sheet FY 2025-26 · column J total" },
        {
          figure: "₹36,80,000",
          where: "Bank statement, current account (PDF) · FY 2025-26 · credits marked “drawback” and “RoDTEP”"
        }
      ]
    },
    s_buyer_margin: {
      type: "hbars",
      title: "Margin a tonne by buyer",
      subtitle: "FY 2025-26. Margin = sales − produce, processing and freight for that buyer’s shipments, ÷ tonnes shipped to that buyer. Note = tonnes shipped.",
      branch: "g1",
      width: "half",
      data: {
        unit: "₹ a tonne",
        rows: [
          { label: "Gulf buyer A (Dubai)", value: 5000, display: "₹5,000", note: "3,264 t" },
          { label: "Gulf buyer B (Riyadh)", value: 7000, display: "₹7,000", note: "1,728 t" },
          { label: "UK buyer C (London)", value: 11000, display: "₹11,000", note: "1,536 t" },
          { label: "EU buyer D (Rotterdam)", value: 12500, display: "₹12,500", note: "1,152 t" },
          { label: "EU buyer E (Hamburg)", value: 4000, display: "₹4,000", note: "768 t" },
          { label: "Other buyers (9)", value: 13000, display: "₹13,000", note: "1,152 t" }
        ],
        total: { label: "All buyers", display: "₹8,100 a tonne" }
      },
      finding: "The biggest buyer earns ₹5,000 a tonne; UK buyer C and EU buyer D earn ₹11,000–₹12,500.",
      proof: [
        { figure: "₹8,100 average", where: "Costing sheet by buyer (Excel) · sheet Buyers · total row" },
        {
          figure: "3,264 t to buyer A",
          where: "Shipping bills (customs download, Excel) · filter buyer A · column N"
        }
      ]
    },
    s_flow: {
      type: "flow",
      title: "Where each rupee of sales came from and went",
      subtitle: "FY 2025-26. Left = export sales by market. Right = what the sales paid for. Widths are to scale. Kept = left after produce, processing and freight, before overheads and interest.",
      branch: "g3",
      width: "full",
      data: {
        sources: [
          { label: "Gulf", value: 427776000, display: "₹42,77,76,000" },
          { label: "EU", value: 184320000, display: "₹18,43,20,000" },
          { label: "UK", value: 145920000, display: "₹14,59,20,000" },
          { label: "Other markets", value: 105984000, display: "₹10,59,84,000" }
        ],
        middle: { label: "Export sales", display: "₹86,40,00,000" },
        sinks: [
          {
            label: "Produce bought (after by-product sales)",
            value: 721440000,
            display: "₹72,14,40,000",
            kind: "lose"
          },
          { label: "Freight, port, demurrage", value: 34560000, display: "₹3,45,60,000", kind: "lose" },
          { label: "Processing and packing", value: 30240000, display: "₹3,02,40,000", kind: "lose" },
          { label: "Kept", value: 77760000, display: "₹7,77,60,000", kind: "keep" }
        ]
      },
      finding: "The Gulf brings 49.5% of sales; ₹7,77,60,000 (9.0%) is kept after produce, processing and freight.",
      proof: [
        { figure: "₹42,77,76,000 Gulf", where: "Sales register (Excel) · sheet FY 2025-26 · pivot by country" },
        {
          figure: "₹72,14,40,000",
          where: "Purchase register (Excel) · total ₹74,80,00,000 less by-product sales ₹2,65,60,000"
        }
      ]
    },
    s_buyer_table: {
      type: "table",
      title: "Buyers side by side",
      subtitle: "FY 2025-26. Margin a tonne as defined above. Days to money = shipment date to money received, weighted by value.",
      branch: "g1",
      width: "full",
      data: {
        columns: ["Buyer", "Tonnes", "Sales", "Margin a tonne", "Days to money"],
        rows: [
          ["Gulf buyer A (Dubai)", "3,264", "₹27,74,40,000", "₹5,000", "96"],
          ["Gulf buyer B (Riyadh)", "1,728", "₹15,03,36,000", "₹7,000", "58"],
          ["UK buyer C (London)", "1,536", "₹14,59,20,000", "₹11,000", "52"],
          ["EU buyer D (Rotterdam)", "1,152", "₹11,05,92,000", "₹12,500", "61"],
          ["EU buyer E (Hamburg)", "768", "₹7,37,28,000", "₹4,000", "88"],
          ["Other buyers (9)", "1,152", "₹10,59,84,000", "₹13,000", "73"]
        ],
        total: ["All buyers", "9,600", "₹86,40,00,000", "₹8,100", "74"]
      },
      finding: "C and D combine good margins with payment in about two months; A is large, thin and slow.",
      proof: [
        { figure: "₹86,40,00,000", where: "Sales register (Excel) · sheet FY 2025-26 · total row 9,712" },
        { figure: "74 days", where: "Sales register (Excel) · column R, value-weighted" }
      ]
    }
  },
  questions: [
    {
      id: "q1",
      question: "Why did profit fall this year when we shipped more?",
      answer: "Buying prices rose faster than selling prices and more weight went missing between buying and shipping; together they took more than the extra tonnes earned.",
      issue_tree: [
        {
          id: "p1",
          label: "Buying prices rose faster than selling prices",
          status: "proved",
          figure: "−₹1,52,88,000"
        },
        {
          id: "p2",
          label: "More weight lost between buying and shipping",
          status: "proved",
          figure: "3.1% vs 1.2% allowed"
        },
        { id: "p3", label: "Freight, demurrage and detention rose", status: "proved", figure: "−₹39,00,000" },
        {
          id: "p4",
          label: "Buyers deducted money for quality claims",
          status: "cant_tell",
          figure: "Claim letters missing for 3 of 7 claims"
        },
        {
          id: "p5",
          label: "A stronger rupee cut income",
          status: "disproved",
          figure: "Rupee was weaker on average: it helped",
          proof: [
            {
              figure: "₹86.10 per US$ against ₹83.70",
              where: "Bank foreign exchange advices (PDF) · FY 2025-26 and FY 2024-25 · average rate received"
            }
          ]
        }
      ],
      module_branches: { s_flow: null },
      hero: "s_lot_timeline",
      order: [
        "s_lot_timeline",
        "s_profit_bridge",
        "s_price_spread",
        "s_loss_bullet",
        "s_ladder",
        "s_demurrage",
        "s_flow"
      ],
      kpis: ["k_profit", "k_margin_t", "k_loss", "k_sales"],
      solutions_panel: {
        bottom_line: "Profit after interest fell from ₹3,16,68,000 to ₹1,27,60,000 because buying prices outran selling prices and more weight went missing. Fix pricing and weighing first.",
        what_went_wrong: [
          { text: "Buying prices rose faster than selling prices", figure: "−₹1,52,88,000", tag: "D" },
          {
            text: "More weight lost between buying and shipping (3.1%, up from 2.2%)",
            figure: "−₹67,32,000",
            tag: "D"
          },
          { text: "Freight, demurrage and detention went up", figure: "−₹39,00,000", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Price new contracts from the day’s buying price, with a reset clause if buying prices move more than 5% before shipping",
            owner: "Owner and export sales head",
            target: "Win back the ₹1,52,88,000 price squeeze on new contracts",
            by: "31 Dec 2026",
            strength: "strong",
            why: "The price squeeze is the largest single drop in the profit bridge. In March the gap between selling and buying price was ₹20,700 a tonne, against ₹23,600 in April.",
            proof: [
              { figure: "−₹1,52,88,000", where: "Profit bridge · step 2, from sales and purchase registers" },
              { figure: "₹71,200 a tonne in March", where: "Purchase register (Excel) · Mar 2026 subtotal row 10,488" }
            ]
          },
          {
            rank: 2,
            text: "Weigh every lot on arrival, after cleaning and when packed, and pay suppliers on the arrival weighbridge weight",
            owner: "Plant manager",
            target: "Weight lost back to 2.2% or lower",
            by: "31 Mar 2027",
            strength: "strong",
            why: "Weight lost rose to 3.1% against a 1.2% allowance, and lots stored longest lost the most.",
            proof: [
              { figure: "341 t lost", where: "Purchase register and shipping bills · FY 2025-26 · tonnes columns" },
              { figure: "4.6% on lot R-0412", where: "Weighbridge slips (PDF scans) · Dec 2025 · slips 4412–4431" }
            ]
          },
          {
            rank: 3,
            text: "Ship lots within 40 days of buying unless a contract needs older stock",
            owner: "Plant manager and export sales head",
            target: "No lot stored more than 60 days without a reason",
            by: "31 Mar 2027",
            strength: "moderate",
            why: "Lots stored more than 60 days lost 3.7–4.6% of their weight; lots stored under 40 days lost 1.4–2.1%.",
            proof: [
              { figure: "4.6% vs 1.4%", where: "Each lot’s journey chart · lots R-0412 and S-0131" }
            ]
          },
          {
            rank: 4,
            text: "Send documents to the bank within 5 days of loading to cut demurrage and detention",
            owner: "Export documents lead",
            target: "Demurrage and detention below half of ₹38,40,000",
            by: "31 Jan 2027",
            strength: "moderate",
            why: "Late documents caused ₹18,20,000 of the ₹38,40,000 in demurrage and detention.",
            proof: [
              { figure: "₹18,20,000", where: "Forwarder statement (Excel) · sheet Detention · rows 2–24" }
            ]
          },
          {
            rank: 5,
            text: "Get two freight quotes every quarter instead of renewing the same forwarder",
            owner: "Logistics lead",
            target: "Freight a tonne no higher than FY 2024-25",
            by: "31 Mar 2027",
            strength: "weak",
            why: "Freight and port costs rose by ₹39,00,000, but these records cannot show how much a second quote would save.",
            proof: [
              { figure: "−₹39,00,000", where: "Profit bridge · step 4" }
            ]
          }
        ],
        turnaround: "If the price squeeze is won back and weight lost returns to 2.2%, profit after interest would be about ₹3,47,80,000 (A: same tonnes as FY 2025-26; the two fixes overlap a little).",
        verdict: "Fixable within one season. The leaks are specific, measured and inside your control.",
        only_if: [
          "Buyers accept price reset clauses on new contracts",
          "Every truck is weighed on arrival, not a sample"
        ]
      },
      radar: [
        {
          headline: "Incentive claims not filed",
          figure: "₹14,40,000",
          why: "This money is already earned on this year’s shipments. Unfiled claims are the easiest cash to recover.",
          proof: [
            { figure: "₹14,40,000", where: "Incentive register (Excel) · sheet FY 2025-26 · rows with no claim number" }
          ],
          next: "File all open claims this month and set a 30-day filing rule."
        },
        {
          headline: "One buyer is almost a third of sales",
          figure: "32.1%",
          why: "If Gulf buyer A slows orders or payments, about a third of income is at risk at once.",
          proof: [
            { figure: "₹27,74,40,000", where: "Sales register (Excel) · sheet FY 2025-26 · pivot by buyer" }
          ],
          next: "Set a limit of 25% of sales per buyer and plan which buyers take the rest."
        },
        {
          headline: "Small suppliers paid after 45 days",
          figure: "₹42,60,000",
          why: "Money owed for more than 45 days at year end to micro and small suppliers registered as manufacturers or service providers (packing, cleaning, transport) cannot be claimed as a tax expense until it is paid (Income Tax Act, section 43B(h)). Traders are not covered.",
          proof: [
            {
              figure: "₹42,60,000",
              where: "Creditors ageing report (Tally, PDF) · 31 Mar 2026 · suppliers marked MSME · page 2"
            }
          ],
          next: "Pay these suppliers, or agree written terms of 45 days or less, before the next year end."
        }
      ],
      solutions: ["sol_yield", "sol_cash"]
    },
    {
      id: "q2",
      question: "Why is cash always tight when orders are strong?",
      answer: "Money arrives 74 days after shipping, 29 days later than the 45 days buyers agreed, and ₹35,20,000 of this year’s incentives is not yet in the bank.",
      issue_tree: [
        {
          id: "c1",
          label: "Documents reach the bank late or with errors",
          status: "proved",
          figure: "15 days against a 5-day target"
        },
        {
          id: "c2",
          label: "Some buyers pay after the due date",
          status: "proved",
          figure: "14 days late on average"
        },
        { id: "c3", label: "Incentive money is stuck", status: "proved", figure: "₹35,20,000 not received" },
        {
          id: "c4",
          label: "Too much stock is held",
          status: "cant_tell",
          figure: "Month-end stock counts not in the records sent"
        },
        {
          id: "c5",
          label: "Loan repayments drained cash",
          status: "disproved",
          figure: "Net borrowing rose during the year",
          proof: [
            {
              figure: "+₹1,10,00,000 net packing credit",
              where: "Packing-credit statements (PDF) · FY 2025-26 · opening and closing balances"
            }
          ]
        }
      ],
      module_branches: { s_demurrage: null },
      hero: "s_cash_timeline",
      order: [
        "s_cash_timeline",
        "s_discrepancies",
        "s_ageing",
        "s_incentive_funnel",
        "s_cash_months",
        "s_demurrage"
      ],
      kpis: ["k_days", "k_incent", "k_sales", "k_profit"],
      solutions_panel: {
        bottom_line: "Cash is tight because money arrives 74 days after shipping, 29 days later than buyers agreed. Fixing documents and late payers frees cash without new loans.",
        what_went_wrong: [
          {
            text: "Documents reach the bank 15 days after loading, against a 5-day target",
            figure: "15 days",
            tag: "D"
          },
          { text: "41 of 58 bank presentations came back with errors", figure: "71%", tag: "D" },
          { text: "Buyers paid after the due date", figure: "14 days", tag: "D" },
          { text: "Incentives earned this year not yet received", figure: "₹35,20,000", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Check every document set against the letter of credit before it goes to the bank, using one checklist per buyer",
            owner: "Export documents lead",
            target: "Errors on fewer than 1 in 5 presentations",
            by: "31 Dec 2026",
            strength: "strong",
            why: "41 of 58 presentations came back with errors, and documents took 15 days to reach the bank.",
            proof: [
              { figure: "41 of 58", where: "Bank discrepancy advices (PDF) · FY 2025-26 · 41 advices" },
              { figure: "15 days", where: "Bank covering letters (PDF) · FY 2025-26 · date stamps vs bills of lading" }
            ]
          },
          {
            rank: 2,
            text: "Ship to any buyer more than 30 days past due only against advance payment",
            owner: "Owner",
            target: "Late payment down from 14 days to under 5",
            by: "31 Mar 2027",
            strength: "strong",
            why: "Buyers paid 14 days late on average; two shipments to buyer A were paid 25 days late.",
            proof: [
              { figure: "25 days late", where: "Bank statement, export collection account (PDF) · page 9 · line 14" }
            ]
          },
          {
            rank: 3,
            text: "File every incentive claim within 30 days of the money arriving",
            owner: "Accounts head",
            target: "All ₹14,40,000 of unfiled claims filed",
            by: "30 Nov 2026",
            strength: "moderate",
            why: "₹14,40,000 of this year’s incentives has no claim filed at all.",
            proof: [
              { figure: "₹14,40,000", where: "Incentive register (Excel) · rows with no claim number" }
            ]
          },
          {
            rank: 4,
            text: "Discount buyer A’s bills with the bank only when cash would otherwise run short",
            owner: "Accounts head",
            target: "Used in no more than 3 months a year",
            by: "31 Mar 2027",
            strength: "weak",
            why: "It brings money in earlier but costs interest, so it treats the symptom, not the cause.",
            proof: [
              { figure: "96 days for buyer A", where: "Sales register (Excel) · column R" }
            ]
          }
        ],
        turnaround: "Cutting the 24 days we can influence (10 days of documents and 14 days of late payment) would free about ₹5,68,11,000 of cash (A: same sales as FY 2025-26).",
        verdict: "The cash squeeze is mostly in our own process. Half of the 29 extra days are our own documents, which we control fully.",
        only_if: [
          "Buyers keep ordering when late payers move to advance terms",
          "Our own document check is done before every bank presentation"
        ]
      },
      radar: [
        {
          headline: "Two invoices are more than 9 months old",
          figure: "₹18,40,000",
          why: "Export money must come in within 15 months of shipping (Reserve Bank of India, Nov 2025). These two are at months 10 and 11.",
          proof: [
            { figure: "₹18,40,000", where: "Debtors ageing report (Tally, Excel) · 31 Mar 2026 · rows 18 and 41" }
          ],
          next: "Chase both buyers now and speak to your bank before month 12."
        },
        {
          headline: "Small suppliers paid after 45 days",
          figure: "₹42,60,000",
          why: "Money owed for more than 45 days at year end to micro and small suppliers registered as manufacturers or service providers (packing, cleaning, transport) cannot be claimed as a tax expense until it is paid (Income Tax Act, section 43B(h)). Traders are not covered.",
          proof: [
            {
              figure: "₹42,60,000",
              where: "Creditors ageing report (Tally, PDF) · 31 Mar 2026 · suppliers marked MSME · page 2"
            }
          ],
          next: "Pay these suppliers, or agree written terms of 45 days or less, before the next year end."
        },
        {
          headline: "One buyer is almost a third of sales",
          figure: "32.1%",
          why: "If Gulf buyer A slows orders or payments, about a third of income is at risk at once.",
          proof: [
            { figure: "₹27,74,40,000", where: "Sales register (Excel) · sheet FY 2025-26 · pivot by buyer" }
          ],
          next: "Set a limit of 25% of sales per buyer and plan which buyers take the rest."
        }
      ],
      solutions: ["sol_cash"]
    },
    {
      id: "q3",
      question: "Which buyers and markets should we grow next year?",
      answer: "Grow UK buyer C and EU buyer D, who earn ₹11,000–₹12,500 a tonne and pay in about two months; hold Gulf buyer A at today’s tonnes until price or terms improve.",
      issue_tree: [
        {
          id: "g1",
          label: "Margin a tonne differs a lot by buyer",
          status: "proved",
          figure: "₹4,000 to ₹13,000 a tonne"
        },
        {
          id: "g2",
          label: "The biggest buyer is the least profitable and slowest to pay",
          status: "proved",
          figure: "₹5,000 a tonne · 96 days"
        },
        { id: "g3", label: "Sales lean too much on one market", status: "proved", figure: "Gulf 49.5% of sales" },
        {
          id: "g4",
          label: "EU buyer E’s quality claims are a one-off",
          status: "cant_tell",
          figure: "2 claims in 12 months; test reports missing"
        },
        {
          id: "g5",
          label: "Freight differences explain the margin gap",
          status: "disproved",
          figure: "Freight a tonne within ₹400 across markets",
          proof: [
            {
              figure: "₹3,050–₹3,450 a tonne",
              where: "Freight ledger (Tally, Excel) · FY 2025-26 · pivot by destination"
            }
          ]
        }
      ],
      module_branches: { s_ageing: "g2", s_ladder: null },
      hero: "s_buyer_timeline",
      order: ["s_buyer_timeline", "s_buyer_margin", "s_buyer_table", "s_flow", "s_ageing", "s_ladder"],
      kpis: ["k_margin_t", "k_days", "k_sales", "k_profit"],
      solutions_panel: {
        bottom_line: "Grow UK buyer C and EU buyer D; keep Gulf buyer A at today’s tonnes until it pays more or pays faster.",
        what_went_wrong: [
          { text: "The biggest buyer earns the least per tonne", figure: "₹5,000 a tonne", tag: "D" },
          { text: "The biggest buyer pays slowest", figure: "96 days", tag: "D" },
          { text: "Gulf share of sales", figure: "49.5%", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Offer UK buyer C and EU buyer D yearly contracts for 20% more tonnes",
            owner: "Export sales head",
            target: "20% more tonnes to C and D",
            by: "31 Mar 2027",
            strength: "strong",
            why: "C and D earn ₹11,000 and ₹12,500 a tonne and pay in 52 and 61 days.",
            proof: [
              { figure: "₹12,500 a tonne", where: "Costing sheet by buyer (Excel) · sheet Buyers · row 7" },
              { figure: "52 days", where: "Sales register (Excel) · column R · buyer C" }
            ]
          },
          {
            rank: 2,
            text: "At buyer A’s next renewal, ask for a higher price or 45-day terms, and keep tonnes flat until one is agreed",
            owner: "Owner",
            target: "Buyer A margin above ₹5,000 a tonne, or payment within 60 days",
            by: "31 Jan 2027",
            strength: "strong",
            why: "Buyer A takes 126 days from order to money and earns ₹5,000 a tonne, the second lowest of all buyers.",
            proof: [
              { figure: "126 days", where: "Order-to-money chart · buyer A" },
              { figure: "₹5,000 a tonne", where: "Costing sheet by buyer (Excel) · row 4" }
            ]
          },
          {
            rank: 3,
            text: "Before taking more tonnes from EU buyer E, test every lot for pesticide residue before shipping",
            owner: "Quality manager",
            target: "No quality claims for 6 months",
            by: "30 Jun 2027",
            strength: "moderate",
            why: "Buyer E earns ₹4,000 a tonne after claims, and we cannot yet tell whether the claims will repeat.",
            proof: [
              { figure: "₹4,000 a tonne", where: "Costing sheet by buyer (Excel) · row 8" }
            ]
          },
          {
            rank: 4,
            text: "Meet two new EU buyers at the next food trade fair",
            owner: "Export sales head",
            target: "Two sample orders",
            by: "30 Jun 2027",
            strength: "weak",
            why: "The Gulf is 49.5% of sales; new EU buyers would spread the risk, but results are uncertain.",
            proof: [
              { figure: "49.5%", where: "Sales register (Excel) · pivot by country" }
            ]
          }
        ],
        turnaround: "Moving 653 tonnes (20% of buyer A’s) to buyers like C and D at their average margin would add about ₹43,38,000 a year (A: same buying and freight costs).",
        verdict: "Grow selectively. Volume with buyer A has been costing margin and cash.",
        only_if: [
          "C and D confirm they can take more tonnes at today’s prices",
          "Buyer A’s volume is held, not cut, while terms are discussed"
        ]
      },
      radar: [
        {
          headline: "Two invoices are more than 9 months old",
          figure: "₹18,40,000",
          why: "Export money must come in within 15 months of shipping (Reserve Bank of India, Nov 2025). These two are at months 10 and 11.",
          proof: [
            { figure: "₹18,40,000", where: "Debtors ageing report (Tally, Excel) · 31 Mar 2026 · rows 18 and 41" }
          ],
          next: "Chase both buyers now and speak to your bank before month 12."
        },
        {
          headline: "Small suppliers paid after 45 days",
          figure: "₹42,60,000",
          why: "Money owed for more than 45 days at year end to micro and small suppliers registered as manufacturers or service providers (packing, cleaning, transport) cannot be claimed as a tax expense until it is paid (Income Tax Act, section 43B(h)). Traders are not covered.",
          proof: [
            {
              figure: "₹42,60,000",
              where: "Creditors ageing report (Tally, PDF) · 31 Mar 2026 · suppliers marked MSME · page 2"
            }
          ],
          next: "Pay these suppliers, or agree written terms of 45 days or less, before the next year end."
        }
      ],
      solutions: ["sol_cash"]
    }
  ],
  solutions: {
    sol_cash: {
      problem: "Money arrives 74 days after shipping, 29 days later than buyers agreed, and document errors hold up payment",
      tab: "Money arrives late",
      name: "Shipment-to-cash tracker",
      kinds: ["software", "ai_assistant", "automation", "connection"],
      why_it_keeps_happening: {
        text: "Nobody sees, shipment by shipment, where the documents are and when money is due. Errors are found by the bank, after the documents are sent, not before.",
        proof: [
          { figure: "41 of 58 presentations returned", where: "Bank discrepancy advices (PDF) · FY 2025-26" }
        ]
      },
      cost_of_waiting: {
        text: "Another 12 months like FY 2025-26 costs interest on money held up by the 24 days we can influence, plus bank fees for returned documents.",
        figure: "₹57,28,000",
        tag: "D",
        basis: "24 days of FY 2025-26 sales at the 9.0% packing-credit rate, plus ₹6,15,000 of fees"
      },
      without_software: [
        "Keep one sheet per shipment with five dates: loading, documents ready, sent to bank, due, paid. Review it every Monday.",
        "Use a written checklist per buyer, built from that buyer’s letter of credit, before any documents go to the bank.",
        "Call every buyer the day a payment becomes 7 days late."
      ],
      what_it_does: [
        "Builds a live list of every shipment from your shipping bills, invoices and bank entries, with its due date",
        "An AI assistant checks each document set against the letter of credit and lists mismatches before it goes to the bank",
        "Sends reminders to buyers before and after the due date, drafted for you to approve",
        "Matches money received to invoices and flags incentive claims that are due",
        "Connects to your accounting system and bank statements, so nothing is typed twice"
      ],
      before: "Before: the bank tells you about a wrong date on the certificate 5 days after you sent the documents.",
      after: "After: on the morning of loading, a message says the weight on the packing list differs from the invoice by 1.2 tonnes, so it is fixed before the documents leave.",
      strength: "moderate",
      change_mind: "If most late days come from buyers who pay on their own fixed cycle, sending documents sooner would win back fewer days. The five dates kept for each shipment would show this within one season.",
      projection: {
        baseline: {
          sales: { label: "Export sales (FY 2025-26)", value: 864000000, display: "₹86,40,00,000", tag: "V" },
          days: { label: "Days from shipping to money received", value: 74, display: "74 days", tag: "D" },
          avoidable_days: { label: "Days we can influence (10 of documents + 14 paid late)", value: 24, display: "24 days", tag: "D" },
          rate: { label: "Average packing-credit interest rate", value: 9, display: "9.0%", tag: "V" },
          fees: { label: "Fees for documents returned by the bank", value: 615000, display: "₹6,15,000", tag: "V" },
          doc_hours: {
            label: "Staff hours on export documents and follow-up, per month (your team’s estimate)",
            value: 260,
            display: "260 hours",
            tag: "A"
          },
          save_share: { label: "Share of those hours the tracker removes", value: 40, display: "40%", tag: "A" },
          fte_hours: { label: "Working hours of one full-time person per month", value: 200, display: "200 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Days cut from shipping to money received",
            min: 4,
            max: 19,
            step: 1,
            default: 10,
            unit: "days",
            tag: "A",
            source: "Top of range: firms that automated most of their receivables work cut about 19 days (PYMNTS and Corcentric, 2023; US firms; the survey was paid for by a seller of such software). Bottom: correct electronic documents are paid in 2–3 days against 7–14 days on paper (Manzella Report), so at least 4 days."
          },
          {
            id: "adoption",
            label: "Share of shipments run through it",
            min: 25,
            max: 100,
            step: 25,
            default: 75,
            unit: "%",
            tag: "A",
            source: "Your choice; most firms start with letter-of-credit buyers."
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
          cautious: { effect: 5, adoption: 50, months: 4 },
          expected: { effect: 10, adoption: 75, months: 3 },
          ambitious: { effect: 16, adoption: 100, months: 2 }
        },
        outputs: [
          {
            id: "problem",
            label: "Days from shipping to money received",
            before: "b.days",
            after: "b.days - min(l.effect, b.avoidable_days)*l.adoption/100",
            format: "number",
            suffix: " days"
          },
          {
            id: "gain",
            label: "Extra profit per year (interest saved and fees avoided)",
            formula: "b.sales*min(l.effect, b.avoidable_days)/365*b.rate/100*l.adoption/100 + b.fees*min(l.effect, b.avoidable_days)/b.avoidable_days*l.adoption/100",
            format: "money"
          },
          {
            id: "revenue",
            label: "Revenue effect per year (none: this frees cash, it does not add sales)",
            formula: "0",
            format: "money",
            note: "Faster cash can fund more buying in season, but we do not count that here."
          },
          {
            id: "hours",
            label: "Staff hours freed per month",
            formula: "b.doc_hours*b.save_share/100*l.adoption/100",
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
            text: "Days cut: 4 to 19 days",
            source: "PYMNTS and Corcentric, “How Automations Reduce Receivables Delays”, Jul 2023 (survey paid for by a seller of such software)",
            url: "https://www.pymnts.com/accounts-receivable/2023/only-17-percent-of-small-firms-are-reaping-benefits-of-automating-accounts-receivables/"
          },
          {
            text: "Correct documents are paid in 7–14 days on paper, 2–3 days electronically",
            source: "Manzella Report, “Why exporters still struggle with letters of credit”, updated Mar 2025",
            url: "https://www.manzellareport.com/post/why-exporters-still-struggle-with-letters-of-credit"
          },
          {
            text: "65–80% of documents are refused at first presentation worldwide",
            source: "ICC Banking Commission, Technical Advisory Briefing No. 3, 27 Jun 2022",
            url: "https://library.iccwbo.org//content//tfb//BRIEFINGS//20220627_TA_Briefing_No3_reducing_discrepancy_rates.pdf"
          },
          {
            text: "Hours freed: 40% of document hours",
            source: "Assumption (A). A bank’s trial of AI document checking roughly halved letter-of-credit handling time (maker’s own claim, Surecomp and Traydstream)",
            url: "https://surecomp.com/news/surecomp-enables-further-trade-finance-efficiencies-with-traydstream-partnership/"
          },
          { text: "One full-time person works 200 hours a month", source: "Assumption (A) for India: 6-day week" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 900000,
        cost_high: 1400000,
        cost_display: "₹9,00,000–₹14,00,000 (sample estimate)",
        running_monthly: 18000,
        running_display: "₹18,000 a month",
        weeks: "8–10 weeks",
        includes: [
          "Shipment list with due dates, built from your shipping bills, invoices and bank statements",
          "AI document check against each letter of credit",
          "Buyer reminders drafted for your approval",
          "Incentive claim tracker",
          "Connection to your accounting system and bank statement files",
          "Training for your documents team"
        ] },
      fair_note: "Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.",
      cta: "Request a quote"
    },
    sol_yield: {
      problem: "3.1% of the weight bought goes missing before shipping, against a 1.2% allowance",
      tab: "Weight lost before shipping",
      name: "Lot weight tracker with weighbridge and scale connection",
      kinds: ["hardware", "connection", "software", "ai_assistant"],
      why_it_keeps_happening: {
        text: "Weights are written by hand on arrival, after cleaning and at packing. Nobody compares the three for each lot until the year-end stock count, when it is too late to ask why.",
        proof: [
          {
            figure: "37 of 212 truckloads",
            where: "Purchase bills vs weighbridge slips (PDF scans) · Jan–Mar 2026 · bill weight higher than slip weight"
          }
        ]
      },
      cost_of_waiting: {
        text: "Another 12 months at today’s loss means paying again for weight that never reaches a ship.",
        figure: "₹1,42,12,000",
        tag: "D",
        basis: "1.9 points above the allowance on 11,000 t bought at ₹68,000 a tonne, FY 2025-26"
      },
      without_software: [
        "Pay suppliers on your own arrival weighbridge weight, not the weight on their bill.",
        "Weigh a sample of 1 in 10 lots again after cleaning and at packing, and write the three weights on one card per lot.",
        "Ship older lots first and review any lot stored more than 60 days."
      ],
      what_it_does: [
        "Reads the weight straight from your weighbridge and platform scales, so nobody types it",
        "Follows each lot from arrival to cleaning to packing to shipping, with its weight at every point",
        "Flags any lot losing more than the allowance on the same day, with the likely cause (moisture, sorting, short delivery)",
        "An AI assistant answers questions such as “which supplier’s lots lost most this month?”",
        "Sends packed weights to the shipping documents, so weights match across invoice, packing list and certificates"
      ],
      before: "Before: the year-end stock count shows 341 tonnes missing and nobody can say which lots or why.",
      after: "After: at 6 p.m. a message says lot R-0412 lost 2.9% between arrival and packing, 1.7 points above allowance, mostly in sorting.",
      strength: "moderate",
      change_mind: "If the three weights for each lot show the loss is mostly moisture drying out in storage, scales would not stop it. Then shipping lots sooner matters more.",
      projection: {
        baseline: {
          bought_t: { label: "Tonnes bought (FY 2025-26)", value: 11000, display: "11,000 t", tag: "V" },
          loss_pct: { label: "Weight lost between buying and shipping", value: 3.1, display: "3.1%", tag: "D" },
          allowance: { label: "Loss allowance in your costing sheet", value: 1.2, display: "1.2%", tag: "A" },
          price: { label: "Average buying price a tonne", value: 68000, display: "₹68,000", tag: "D" },
          weigh_hours: {
            label: "Staff hours on weighing records and matching, per month (your team’s estimate)",
            value: 220,
            display: "220 hours",
            tag: "A"
          },
          save_share: { label: "Share of those hours the tracker removes", value: 50, display: "50%", tag: "A" },
          fte_hours: { label: "Working hours of one full-time person per month", value: 200, display: "200 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Cut in weight lost",
            min: 0.3,
            max: 1.2,
            step: 0.1,
            default: 0.7,
            unit: "points",
            tag: "A",
            source: "Top of range: the weight of one point of grain moisture, 1.2% (shrink factors of 1.2–1.5% per point, Purdue Extension NCH-61); it stays well inside your 1.9-point gap to the allowance. Bottom: a cautious floor (A). Normal handling loss is 0.22–1.71%, with 1% or less called reasonable (same source)."
          },
          {
            id: "adoption",
            label: "Share of lots weighed at all three points",
            min: 25,
            max: 100,
            step: 25,
            default: 75,
            unit: "%",
            tag: "A",
            source: "Your choice; start with rice lots, the largest."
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
          cautious: { effect: 0.4, adoption: 50, months: 4 },
          expected: { effect: 0.7, adoption: 75, months: 3 },
          ambitious: { effect: 1.1, adoption: 100, months: 3 }
        },
        outputs: [
          {
            id: "problem",
            label: "Weight lost between buying and shipping",
            before: "b.loss_pct",
            after: "max(b.allowance, b.loss_pct - l.effect*l.adoption/100)",
            format: "pct1"
          },
          {
            id: "gain",
            label: "Extra profit per year (weight no longer paid for twice)",
            formula: "b.bought_t*min(l.effect*l.adoption/100, b.loss_pct - b.allowance)/100*b.price",
            format: "money"
          },
          {
            id: "revenue",
            label: "Revenue effect per year (none: you buy less for the same shipments)",
            formula: "0",
            format: "money",
            note: "You could instead ship the saved tonnes; we count the saving once, as lower buying."
          },
          {
            id: "hours",
            label: "Staff hours freed per month",
            formula: "b.weigh_hours*b.save_share/100*l.adoption/100",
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
            text: "Cut in weight lost: 0.3 to 1.2 points",
            source: "Purdue Extension, “Calculating Grain Weight Shrinkage in Corn Due to Mechanical Drying” (NCH-61)",
            url: "https://www.extension.purdue.edu/extmedia/NCH/NCH-61.html"
          },
          {
            text: "Cereal losses after harvest in India run 3.89–5.92% across the whole chain",
            source: "The Tribune, “Storage woes: farmers grapple with post-harvest loss”, 26 Feb 2024 (citing the NABCONS study, 2022)",
            url: "https://www.tribuneindia.com/news/india/storage-woes-farmers-grapple-with-post-harvest-loss-594651"
          },
          {
            text: "Weighbridge software can flag partial or tampered weighments",
            source: "Avery Weigh-Tronix, weighbridge fraud protection brochure, May 2023 (maker’s own claim; no figure used)",
            url: "https://secure.averyweigh-tronix.com/en-in/wp-content/uploads/sites/8/2023/05/AWTX_WB_Fraud_Protection_Brochure_V1May23.pdf"
          },
          {
            text: "Hours freed: 50% of weighing record hours",
            source: "Assumption (A): weights are read from the scales instead of written and typed"
          },
          { text: "One full-time person works 200 hours a month", source: "Assumption (A) for India: 6-day week" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY 2025-26 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 1600000,
        cost_high: 2400000,
        cost_display: "₹16,00,000–₹24,00,000 (sample estimate)",
        running_monthly: 25000,
        running_display: "₹25,000 a month",
        weeks: "10–12 weeks",
        includes: [
          "Connection to your existing weighbridge display unit",
          "Two new platform scales with data ports at cleaning and packing",
          "Lot labels with barcodes",
          "Lot tracking software with same-day alerts",
          "AI assistant for questions about lots and suppliers",
          "Weights sent to shipping documents"
        ],
      },
      fair_note: "Tivor builds this and supplies and fits the scales. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.",
      cta: "Request a quote"
    }
  },
  caveats: [
    "Stock in tonnes is taken as equal at the start and end of the year; stock count sheets for 1 Apr 2025 were not sent (A).",
    "Monthly prices are simple averages of each month, so they differ slightly from the year’s weighted average.",
    "The 1.2% loss allowance comes from your costing sheet (A).",
    "Interest rate of 9.0% is the average shown on packing-credit statements.",
    "Buyer names are shortened to market and letter. All figures on this page are sample data.",
    "Projections in “Making the fixes stick” are not promises; they show what could change under the stated assumptions.",
    "This is not an audit."
  ],
  research: {
    doc: "docs/80-industries/agro_exports.md",
    sources: [
      {
        title: "ICC Banking Commission, Technical Advisory Briefing No. 3: Reducing discrepancy rates under documentary credits (27 Jun 2022)",
        url: "https://library.iccwbo.org//content//tfb//BRIEFINGS//20220627_TA_Briefing_No3_reducing_discrepancy_rates.pdf"
      },
      {
        title: "PYMNTS and Corcentric: How Automations Reduce Receivables Delays (Jul 2023)",
        url: "https://www.pymnts.com/accounts-receivable/2023/only-17-percent-of-small-firms-are-reaping-benefits-of-automating-accounts-receivables/"
      },
      {
        title: "Manzella Report: Why exporters still struggle with letters of credit (updated Mar 2025)",
        url: "https://www.manzellareport.com/post/why-exporters-still-struggle-with-letters-of-credit"
      },
      {
        title: "Purdue Extension NCH-61: Calculating Grain Weight Shrinkage in Corn Due to Mechanical Drying",
        url: "https://www.extension.purdue.edu/extmedia/NCH/NCH-61.html"
      },
      {
        title: "The Tribune: Storage woes, farmers grapple with post-harvest loss (26 Feb 2024; NABCONS 2022 figures)",
        url: "https://www.tribuneindia.com/news/india/storage-woes-farmers-grapple-with-post-harvest-loss-594651"
      },
      {
        title: "Taxmann: RBI extends the time period for realisation of full export value from 9 to 15 months (Nov 2025)",
        url: "https://www.taxmann.com/post/blog/rbi-extends-the-time-period-for-realisation-of-full-export-from-9-to-15-months"
      },
      {
        title: "TaxGuru: Applicability of section 43B(h) of the Income Tax Act",
        url: "https://taxguru.in/income-tax/applicability-provisions-section-43bh-income-tax-act-1961.html"
      },
      {
        title: "DGFT: Electronic Bank Realisation Certificate (eBRC)",
        url: "https://www.dgft.gov.in/CP/?opt=eBRC"
      }
    ]
  }
});
