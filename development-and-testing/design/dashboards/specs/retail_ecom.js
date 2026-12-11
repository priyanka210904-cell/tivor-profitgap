/* Tivor dashboard spec: Retail & e-commerce (industry pack "retail_ecom").
   Format: design/dashboards/SPEC.md section 3. Layout: board. Hero: small multiples.
   ALL FIGURES ARE MADE-UP SAMPLE DATA. Built by the g3 builder; research in docs/80-industries/retail_ecom.md. */
PGD.add({
  id: "retail_ecom",
  label: "Retail & e-commerce",
  client: { name: "Sample Goods Co.", country: "US", currency: "USD", locale: "en-US" },
  period: {
    current: "FY2025",
    options: ["FY2023", "FY2024", "FY2025", "Q1 FY2026 (partial)", "3 years"]
  },
  trust: "single",
  layout: "board",
  motif: { pattern: "vlines", glyph: "bag" },
  vocabulary: {
    unit: "order",
    units: "orders",
    item: "item",
    items: "items",
    store: "store",
    stores: "stores",
    channel: "channel",
    channels: "channels"
  },
  kpis: [
    {
      id: "net_sales",
      metric: "net_sales",
      label: "Net sales",
      value: "$8,420,000",
      tag: "V",
      definition: "All stores, website and marketplace, after returns and discounts, before sales tax",
      delta: "+4.5% vs FY2024"
    },
    {
      id: "gross_margin",
      metric: "gross_margin_pct",
      label: "Gross margin",
      value: "38.6%",
      tag: "D",
      definition: "Net sales minus cost of goods sold (including freight in and shrink), divided by net sales",
      delta: "−2.6 pts vs FY2024"
    },
    {
      id: "turns",
      metric: "stock_turns",
      label: "Stock turns",
      value: "2.9×",
      tag: "D",
      definition: "Cost of goods sold divided by average stock at cost (13 month-end counts)",
      delta: "was 3.3× in FY2024"
    },
    {
      id: "gmroi",
      metric: "gmroi",
      label: "Gross margin per $1 of stock",
      value: "$1.83",
      tag: "D",
      definition: "Gross margin divided by average stock at cost (GMROI)",
      delta: "was $2.34 in FY2024"
    },
    {
      id: "old_stock",
      metric: "stock_over_180_days",
      label: "Stock older than 180 days",
      value: "$606,000",
      tag: "D",
      definition: "Stock at cost not sold within 180 days of arriving, at 31 Dec 2025",
      delta: "28.3% of all stock"
    },
    {
      id: "return_rate",
      metric: "online_return_rate",
      label: "Online return rate",
      value: "14.6%",
      tag: "D",
      definition: "Website and marketplace returns divided by gross online sales (before returns)",
      delta: "+2.9 pts vs FY2024"
    }
  ],
  basics: { opening: "$412,300", money_in: "$8,912,400", money_out: "$9,140,680", closing: "$184,020", tag: "V" },
  sections: {
    s_sm_cat_margin: {
      type: "small_multiples",
      branch: "b_markdown",
      width: "full",
      title: "Gross margin by category, month by month",
      subtitle: "One small chart per category. Each point = that month's gross margin % (sales minus cost of goods, divided by sales). Big number = full year; change = vs FY2024.",
      data: {
        unit: "%",
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        items: [
          {
            label: "Cookware",
            values: [39.7, 43, 42.3, 42, 42.7, 42.4, 42.3, 42.8, 41.9, 42.6, 42.3, 41.7],
            display: "42.1%",
            delta: "−0.5 pts"
          },
          {
            label: "Tableware",
            values: [41.7, 44.3, 44.3, 44, 43.8, 43.8, 44.9, 44.5, 44.6, 44.8, 44.5, 43.3],
            display: "44.0%",
            delta: "−0.3 pts"
          },
          {
            label: "Small appliances",
            values: [27.7, 32.2, 32.7, 33, 32.8, 32.2, 32, 31.7, 31.6, 31.8, 31.2, 30],
            display: "31.5%",
            delta: "−1.4 pts",
            flag: "▼"
          },
          {
            label: "Textiles",
            values: [44.1, 46.5, 46.8, 46, 46.2, 46.4, 47.2, 46.2, 46.1, 46.3, 47, 45.8],
            display: "46.2%",
            delta: "+0.2 pts"
          },
          {
            label: "Seasonal & decor",
            values: [18.5, 33, 38, 39.5, 36, 34, 30.5, 22, 24, 33.5, 35.5, 26],
            display: "30.4%",
            delta: "−12.4 pts",
            flag: "▼"
          },
          {
            label: "Outdoor",
            values: [36.4, 40, 39.7, 40, 38.9, 39.4, 39.9, 39.4, 39.1, 39, 40, 38.7],
            display: "39.2%",
            delta: "−0.9 pts"
          }
        ]
      },
      finding: "Seasonal & decor margin fell 12.4 points to 30.4%, with deep dips in January, August and December.",
      proof: [
        { figure: "30.4%", where: "Sales by category FY2025 (Excel) · sheet Margin · row 9 (Seasonal & decor)" },
        { figure: "42.8% (FY2024)", where: "Sales by category FY2024 (Excel) · sheet Margin · row 9 (Seasonal & decor)" }
      ]
    },
    s_sm_cat_stock: {
      type: "small_multiples",
      branch: "b_overbuy",
      width: "full",
      title: "Weeks of stock by category, month ends, FY2025",
      subtitle: "Weeks of stock = stock at cost at month end ÷ average weekly cost of goods sold. Big number = 31 Dec 2025; change = vs 31 Dec 2024. Whole business: 21.5 weeks.",
      data: {
        unit: "weeks",
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        items: [
          {
            label: "Cookware",
            values: [15.7, 16.7, 16.9, 17, 17.2, 17.3, 17.5, 17.7, 18.9, 19.1, 19.2, 18.3],
            display: "18.3 weeks",
            delta: "+1.9 weeks"
          },
          {
            label: "Tableware",
            values: [17.3, 18.4, 18.6, 18.8, 18.9, 19.1, 19.3, 19.5, 20.9, 21.1, 21.3, 20.3],
            display: "20.3 weeks",
            delta: "+2.3 weeks"
          },
          {
            label: "Small appliances",
            values: [14.2, 15.1, 15.3, 15.5, 15.7, 15.9, 16.1, 16.3, 17.5, 17.7, 17.9, 17.1],
            display: "17.1 weeks",
            delta: "+2.4 weeks"
          },
          {
            label: "Textiles",
            values: [18, 19.1, 19.3, 19.5, 19.7, 19.9, 20.1, 20.3, 21.8, 22, 22.2, 21.2],
            display: "21.2 weeks",
            delta: "+2.5 weeks"
          },
          {
            label: "Seasonal & decor",
            values: [19.6, 21, 23.3, 25.5, 27.3, 29.7, 33.2, 37.9, 43.4, 46.9, 40, 29.8],
            display: "29.8 weeks",
            delta: "+9.3 weeks",
            flag: "▲"
          },
          {
            label: "Outdoor",
            values: [17.6, 20.7, 24, 25.8, 24.5, 22.6, 21.8, 21.8, 23, 24.8, 26.2, 26.1],
            display: "26.1 weeks",
            delta: "+10.2 weeks",
            flag: "▲"
          }
        ]
      },
      finding: "Seasonal & decor ended the year with 29.8 weeks of stock and outdoor with 26.1, against 21.5 for the whole business.",
      proof: [
        { figure: "$550,000", where: "Stock valuation 31 Dec 2025 (Excel) · sheet By category · row 7 (Seasonal & decor)" },
        { figure: "$2,140,000", where: "Stock valuation 31 Dec 2025 (Excel) · sheet By category · row 10 (all stock)" }
      ]
    },
    s_sm_channel: {
      type: "small_multiples",
      branch: "b_mp_fees",
      width: "full",
      title: "Profit by store and channel, month by month, FY2025",
      subtitle: "Profit after product cost and that channel's own costs (store staff and rent; website fees and shipping; marketplace fees, ads and returns), before head-office costs. Big number = full year; change = vs FY2024.",
      data: {
        unit: "$",
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        items: [
          {
            label: "Main St store",
            values: [22340, 23110, 28730, 30740, 31140, 31250, 32630, 34780, 33560, 34550, 42510, 50660],
            display: "$396,000",
            delta: "−$6,100"
          },
          {
            label: "Riverside store",
            values: [16410, 14020, 19250, 21450, 23140, 20760, 22670, 22160, 21230, 22720, 29030, 35560],
            display: "$268,400",
            delta: "−$20,900"
          },
          {
            label: "Northfield store",
            values: [7380, 6310, 9180, 9370, 9690, 9840, 9430, 10130, 9900, 11120, 13080, 16470],
            display: "$121,900",
            delta: "−$46,500"
          },
          {
            label: "Outlet store",
            values: [3630, 3380, 4090, 4720, 4710, 4270, 4790, 4740, 4660, 4670, 6270, 8770],
            display: "$58,700",
            delta: "−$12,500"
          },
          {
            label: "Website",
            values: [9620, 8680, 11230, 13190, 12470, 12900, 13680, 14370, 13630, 15370, 20250, 23210],
            display: "$168,600",
            delta: "+$15,700",
            flag: "▲"
          },
          {
            label: "Marketplace",
            values: [-3580, -3850, -4370, -4830, -5180, -5250, -5250, -5080, -5570, -8150, -9450, -11320],
            display: "−$71,880",
            delta: "−$40,480",
            flag: "▼"
          }
        ]
      },
      finding: "The marketplace lost $71,880 while the website made $168,600; every store made money.",
      proof: [
        { figure: "−$71,880", where: "Channel profit FY2025 (Excel) · sheet Marketplace · row 28" },
        { figure: "$168,600", where: "Channel profit FY2025 (Excel) · sheet Website · row 28" }
      ]
    },
    s_gp_bridge: {
      type: "waterfall",
      branch: "b_freight",
      width: "third",
      title: "Gross profit, FY2024 to FY2025",
      subtitle: "Gross profit = net sales minus cost of goods sold, including freight in and shrink. Each step is one cause of the change.",
      data: {
        unit: "$",
        steps: [
          { label: "FY2024", value: 3320720, display: "$3,320,720", kind: "start" },
          { label: "Sales growth", value: 148320, display: "+$148,320", kind: "up" },
          { label: "Deeper markdowns", value: -131200, display: "−$131,200", kind: "down" },
          { label: "More shrink", value: -38420, display: "−$38,420", kind: "down" },
          { label: "Freight and import", value: -29300, display: "−$29,300", kind: "down" },
          { label: "Channel mix", value: -20000, display: "−$20,000", kind: "down" },
          { label: "FY2025", value: 3250120, display: "$3,250,120", kind: "end" }
        ]
      },
      finding: "Sales growth added $148,320, but markdowns, shrink, freight and channel mix took $218,920, so gross profit fell $70,600.",
      proof: [
        { figure: "$3,250,120", where: "Profit and loss FY2025 (PDF) · page 1 · line 12" },
        { figure: "$3,320,720", where: "Profit and loss FY2024 (PDF) · page 1 · line 12" }
      ]
    },
    s_markdowns: {
      type: "bars",
      branch: "b_markdown",
      width: "third",
      title: "Markdown losses by month, FY2025 vs FY2024",
      subtitle: "Markdown loss = original price minus the price actually charged, for every item sold below its first price, from the tills and website. Solid = FY2025, outline = FY2024.",
      data: {
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        unit: "$",
        stacked: false,
        series: [
          {
            name: "FY2025",
            values: [98000, 38000, 31000, 29000, 33000, 41000, 52000, 71000, 64000, 36000, 58000, 91000],
            style: "solid"
          },
          {
            name: "FY2024",
            values: [86000, 34000, 28000, 27000, 30000, 35000, 41000, 48000, 44000, 31000, 47000, 59800],
            style: "outline"
          }
        ]
      },
      finding: "Markdowns rose from $510,800 to $642,000; the worst months were January, August and December, right after each season.",
      proof: [
        { figure: "$642,000", where: "Till and website discount report FY2025 (Excel) · sheet Markdowns · row 14 (total)" },
        { figure: "$510,800", where: "Till and website discount report FY2024 (Excel) · sheet Markdowns · row 14 (total)" }
      ]
    },
    s_shrink: {
      type: "bullet",
      branch: "b_shrink",
      width: "third",
      title: "Shrink by store vs the US average, FY2025",
      subtitle: "Shrink = stock lost to theft, damage and counting errors, as % of that store's sales, from year-end counts. Tick = 1.6%, the US average (NRF).",
      data: {
        rows: [
          { label: "Main St", actual: 1.5, target: 1.6, max: 4, display: "1.5% · $29,700", target_display: "1.6%" },
          { label: "Riverside", actual: 1.8, target: 1.6, max: 4, display: "1.8% · $29,520", target_display: "1.6%" },
          { label: "Northfield", actual: 2.83, target: 1.6, max: 4, display: "2.8% · $37,120", target_display: "1.6%" },
          { label: "Outlet", actual: 1.6, target: 1.6, max: 4, display: "1.6% · $14,240", target_display: "1.6%" }
        ]
      },
      finding: "Northfield lost 2.8% of its sales, $37,120, the highest of the four stores.",
      proof: [
        { figure: "$37,120", where: "Year-end stock count, Northfield (Excel) · sheet Variance · row 61 (total)" },
        { figure: "$110,580", where: "Year-end stock count summary (PDF) · page 1 · line 9 (all stores)" }
      ]
    },
    s_returns: {
      type: "line",
      branch: "b_returns",
      width: "half",
      title: "Online return rate by month, FY2025",
      subtitle: "Returns ÷ gross sales (before returns) for each online channel. Solid = website, dashed = marketplace.",
      data: {
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        unit: "%",
        series: [
          {
            name: "Website",
            values: [16.8, 12.9, 11.6, 11.2, 11.4, 11, 11.3, 11.6, 11.9, 12, 12.4, 13.5],
            style: "solid"
          },
          {
            name: "Marketplace",
            values: [24.6, 19.8, 17.4, 16.9, 17.2, 16.8, 17.5, 17.9, 18.1, 18.3, 18.6, 21.3],
            style: "dashed"
          }
        ]
      },
      finding: "Online returns reached 14.6% of gross online sales: 18.7% on the marketplace and 12.3% on the website.",
      proof: [
        { figure: "$202,300", where: "Marketplace settlement reports FY2025 (CSV) · refunds column · total row" },
        { figure: "$242,300", where: "Website orders export FY2025 (CSV) · refunds column · total row" }
      ]
    },
    s_price_gap: {
      type: "hbars",
      branch: "b_price",
      width: "half",
      title: "Shelf price rise minus supplier price rise, by category, FY2025",
      subtitle: "Each bar = average rise in regular shelf prices minus average rise in supplier prices (before freight), in points. Right = prices kept ahead of costs.",
      data: {
        unit: "pts",
        rows: [
          { label: "Cookware", value: 0.6, display: "+0.6 pts" },
          { label: "Tableware", value: 0.4, display: "+0.4 pts" },
          { label: "Small appliances", value: -0.3, display: "−0.3 pts" },
          { label: "Textiles", value: 0.9, display: "+0.9 pts" },
          { label: "Seasonal & decor", value: 0.2, display: "+0.2 pts" },
          { label: "Outdoor", value: 0.1, display: "+0.1 pts" }
        ]
      },
      finding: "Regular prices rose faster than supplier prices in 5 of 6 categories; only small appliances lagged, by 0.3 points.",
      proof: [
        { figure: "+0.6 pts", where: "Price change log FY2025 (Excel) · sheet Summary · row 3 (Cookware)" },
        { figure: "−0.3 pts", where: "Price change log FY2025 (Excel) · sheet Summary · row 5 (Small appliances)" }
      ]
    },
    s_cash_bridge: {
      type: "waterfall",
      branch: "b_terms",
      width: "third",
      title: "Why cash fell $228,280 in FY2025",
      subtitle: "Starts with cash in the bank on 1 Jan 2025 and ends with cash on 31 Dec 2025. Each step is one use or source of cash.",
      data: {
        unit: "$",
        steps: [
          { label: "Cash at 1 Jan 2025", value: 412300, display: "$412,300", kind: "start" },
          { label: "Operating profit", value: 301720, display: "+$301,720", kind: "up" },
          { label: "Stock build", value: -580000, display: "−$580,000", kind: "down" },
          { label: "More supplier credit", value: 186000, display: "+$186,000", kind: "up" },
          { label: "Store refit", value: -94000, display: "−$94,000", kind: "down" },
          { label: "Loan repayments", value: -72000, display: "−$72,000", kind: "down" },
          { label: "Line of credit drawn", value: 150000, display: "+$150,000", kind: "up" },
          { label: "Owner distributions", value: -120000, display: "−$120,000", kind: "down" },
          { label: "Cash at 31 Dec 2025", value: 184020, display: "$184,020", kind: "end" }
        ]
      },
      finding: "Extra stock took $580,000, almost twice the year's operating profit of $301,720.",
      proof: [
        { figure: "$2,140,000", where: "Stock valuation 31 Dec 2025 (Excel) · sheet By category · row 10 (all stock)" },
        { figure: "$1,560,000", where: "Stock valuation 31 Dec 2024 (Excel) · sheet By category · row 10 (all stock)" }
      ]
    },
    s_buy_vs_sell: {
      type: "bars",
      branch: "b_overbuy",
      width: "third",
      title: "Stock bought vs stock sold, at cost, by month, FY2025",
      subtitle: "Solid = stock received from suppliers (at cost). Outline = cost of goods sold. When solid is higher, stock on hand grows.",
      data: {
        labels: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        unit: "$",
        stacked: false,
        series: [
          {
            name: "Stock bought",
            values: [282930, 333440, 451260, 461330, 444860, 377890, 471440, 569570, 494200, 554860, 451860, 856240],
            style: "solid"
          },
          {
            name: "Stock sold",
            values: [362930, 293440, 361260, 381330, 414860, 397890, 411440, 449570, 414200, 414860, 531860, 736240],
            style: "outline"
          }
        ]
      },
      finding: "Stock bought beat stock sold in 9 of 12 months; over the year, $5,749,880 came in and $5,169,880 went out.",
      proof: [
        { figure: "$5,749,880", where: "Purchase ledger FY2025 (Excel) · sheet Receipts · row 2,118 (total bought)" },
        { figure: "$5,169,880", where: "Profit and loss FY2025 (PDF) · page 1 · line 11 (cost of goods sold)" }
      ]
    },
    s_stock_change: {
      type: "hbars",
      branch: "b_overbuy",
      width: "half",
      title: "Change in stock at cost by category, 31 Dec 2024 to 31 Dec 2025",
      subtitle: "Each bar = stock at cost on 31 Dec 2025 minus stock at cost on 31 Dec 2024.",
      data: {
        unit: "$",
        rows: [
          { label: "Cookware", value: 60000, display: "+$60,000" },
          { label: "Tableware", value: 40000, display: "+$40,000" },
          { label: "Small appliances", value: 80000, display: "+$80,000" },
          { label: "Textiles", value: 30000, display: "+$30,000" },
          { label: "Seasonal & decor", value: 270000, display: "+$270,000" },
          { label: "Outdoor", value: 100000, display: "+$100,000" }
        ],
        total: { label: "Total stock build", display: "+$580,000" }
      },
      finding: "Seasonal & decor stock grew $270,000, almost half of the $580,000 build, while net sales grew 4.5%.",
      proof: [
        { figure: "+$270,000", where: "Stock valuation 31 Dec 2025 (Excel) · sheet By category · row 7" }
      ]
    },
    s_ageing: {
      type: "stacked_bar",
      branch: "b_ageing",
      width: "half",
      title: "Stock by age and category, 31 Dec 2025",
      subtitle: "Stock at cost, grouped by days since it arrived. Each bar adds to that category's stock.",
      data: {
        categories: ["Cookware", "Tableware", "Small appliances", "Textiles", "Seasonal & decor", "Outdoor"],
        buckets: ["0–90 days", "91–180 days", "181–365 days", "Over 365 days"],
        values: [
          [268000, 96000, 42000, 14000],
          [182000, 74000, 38000, 16000],
          [214000, 88000, 61000, 17000],
          [126000, 58000, 34000, 12000],
          [148000, 122000, 196000, 84000],
          [96000, 62000, 71000, 21000]
        ],
        unit: "$",
        total_label: "Total stock: $2,140,000"
      },
      finding: "$606,000 of stock is older than 180 days; $280,000 of it is Seasonal & decor.",
      proof: [
        { figure: "$606,000", where: "Stock ageing report 31 Dec 2025 (Excel) · sheet Ageing · row 10, columns D–E" },
        { figure: "$280,000", where: "Stock ageing report 31 Dec 2025 (Excel) · sheet Ageing · row 7, columns D–E" }
      ]
    },
    s_cat_quadrant: {
      type: "quadrant",
      branch: "b_ageing",
      width: "half",
      title: "Categories: how fast stock sells vs gross margin, FY2025",
      subtitle: "Across: sell-through = units sold ÷ (units sold + units still on hand at year end). Up: gross margin %. Lines: 70% sell-through and the 38.6% company margin.",
      data: {
        x_label: "Sell-through (%)",
        y_label: "Gross margin (%)",
        x_split: 70,
        y_split: 38.6,
        quadrants: ["Good margin, slow to sell", "Good margin, sells well", "Low margin, slow to sell", "Low margin, sells well"],
        points: [
          { label: "Cookware", x: 78, y: 42.1, size: 2060000 },
          { label: "Tableware", x: 74, y: 44, size: 1420000 },
          { label: "Small appliances", x: 81, y: 31.5, size: 1690000 },
          { label: "Textiles", x: 69, y: 46.2, size: 1050000 },
          { label: "Seasonal & decor", x: 52, y: 30.4, size: 1380000 },
          { label: "Outdoor", x: 58, y: 39.2, size: 820000 }
        ]
      },
      finding: "Seasonal & decor is the only category that is both slow to sell (52%) and below the company margin (30.4%).",
      proof: [
        { figure: "52% sell-through", where: "Item sales and stock FY2025 (Excel) · sheet Sell-through · row 7" }
      ]
    },
    s_mp_ladder: {
      type: "ladder",
      branch: "b_mp_fees",
      width: "third",
      title: "Marketplace: what is left from each sales dollar, FY2025",
      subtitle: "Each row takes one more cost away from marketplace sales. Per order = the row ÷ 14,200 orders.",
      data: {
        rows: [
          { label: "Marketplace sales", display: "$880,000", pct: 100, per_unit: "$61.97" },
          { label: "After product cost", display: "$316,800", pct: 36, per_unit: "$22.31" },
          { label: "After marketplace fees", display: "$184,800", pct: 21, per_unit: "$13.01" },
          { label: "After shipping and packing", display: "$88,000", pct: 10, per_unit: "$6.20" },
          { label: "After returns", display: "$17,600", pct: 2, per_unit: "$1.24" },
          { label: "After marketplace ads", display: "−$71,880", pct: -8.2, per_unit: "−$5.06", negative: true }
        ]
      },
      finding: "Fees and ads took $221,480, 25.2% of marketplace sales, and turned a $17,600 result into a $71,880 loss.",
      proof: [
        { figure: "$132,000 fees", where: "Marketplace settlement reports FY2025 (CSV) · fee columns · total row" },
        { figure: "$89,480 ads", where: "Marketplace advertising invoices FY2025 (PDF) · 12 invoices · totals" }
      ]
    },
    s_mp_items: {
      type: "hbars",
      branch: "b_mp_mix",
      width: "third",
      title: "Marketplace profit by category, FY2025",
      subtitle: "Profit after product cost, marketplace fees, shipping, returns and ads, by category. Left (hatched) = loss.",
      data: {
        unit: "$",
        rows: [
          { label: "Cookware", value: 18400, display: "+$18,400" },
          { label: "Tableware", value: 6200, display: "+$6,200" },
          { label: "Small appliances", value: -41300, display: "−$41,300" },
          { label: "Textiles", value: 4900, display: "+$4,900" },
          { label: "Seasonal & decor", value: -38600, display: "−$38,600" },
          { label: "Outdoor", value: -21480, display: "−$21,480" }
        ],
        total: { label: "Marketplace total", display: "−$71,880" }
      },
      finding: "Small appliances, Seasonal & decor and outdoor lost $101,380 there; the other three categories made $29,500.",
      proof: [
        { figure: "−$41,300", where: "Channel profit FY2025 (Excel) · sheet Marketplace by category · row 5 (Small appliances)" },
        { figure: "−$38,600", where: "Channel profit FY2025 (Excel) · sheet Marketplace by category · row 7 (Seasonal & decor)" }
      ]
    },
    s_web_funnel: {
      type: "funnel",
      branch: "b_web",
      width: "half",
      title: "Website: from visit to order, FY2025",
      subtitle: "Count of website visits reaching each step, from the website analytics export.",
      data: {
        stages: [
          { label: "Visits", value: 1284000, display: "1,284,000" },
          { label: "Viewed a product", value: 642000, display: "642,000" },
          { label: "Added to basket", value: 89880, display: "89,880" },
          { label: "Started checkout", value: 41350, display: "41,350" },
          { label: "Ordered", value: 22470, display: "22,470" }
        ]
      },
      finding: "1.75% of visits became orders, and 46% of started checkouts did not finish.",
      proof: [
        { figure: "22,470 orders", where: "Website orders export FY2025 (CSV) · row count" },
        { figure: "41,350 started", where: "Website analytics export FY2025 (CSV) · checkout events · total row" }
      ]
    },
    s_mp_options: {
      type: "table",
      branch: "b_mp_fees",
      width: "half",
      title: "Marketplace: three options compared",
      subtitle: "Profit effect per year compared with FY2025. Stock and sales effects marked [est] are estimates.",
      data: {
        columns: ["Option", "Profit effect per year", "Stock freed", "Main risk"],
        rows: [
          ["Keep as is", "−$71,880 (the loss continues)", "$0", "Ad costs keep rising"],
          ["Keep only cookware, tableware and textiles", "+$101,380", "About $64,000 [est]", "Marketplace sales fall by about half [est]"],
          ["Leave the marketplace", "+$71,880", "About $118,000 [est]", "Lose $880,000 of sales; some buyers may not move to the website"]
        ]
      },
      finding: "Keeping only the three profitable categories beats leaving by $29,500 a year.",
      proof: [
        { figure: "$29,500", where: "Channel profit FY2025 (Excel) · sheet Marketplace by category · rows 3, 4 and 6" }
      ]
    }
  },
  questions: [
    {
      id: "q1",
      question: "Why did our gross margin fall even though sales grew?",
      answer: "Markdowns rose $131,200 and Seasonal & decor margin fell 12.4 points; shrink and freight rose too, so gross margin fell from 41.2% to 38.6%.",
      issue_tree: [
        { id: "b_markdown", label: "Deeper markdowns to clear overbought stock", status: "proved", figure: "+$131,200" },
        { id: "b_shrink", label: "More stock lost to theft, damage and miscounts", status: "proved", figure: "1.2% → 1.9% of store sales" },
        { id: "b_freight", label: "Freight and import charges rose", status: "proved", figure: "−$29,300" },
        { id: "b_price", label: "Regular prices fell behind supplier prices", status: "disproved", figure: "Ahead in 5 of 6 categories" },
        { id: "b_returns", label: "Returned items are resold below cost", status: "cant_tell", figure: "Resale value not recorded" }
      ],
      hero: "s_sm_cat_margin",
      order: ["s_sm_cat_margin", "s_gp_bridge", "s_markdowns", "s_shrink", "s_returns", "s_price_gap"],
      kpis: ["net_sales", "gross_margin", "gmroi", "return_rate"],
      solutions_panel: {
        bottom_line: "Gross margin fell 2.6 points: markdowns rose $131,200, Seasonal & decor margin fell 12.4 points, and store shrink rose. Fix buying and Northfield first.",
        what_went_wrong: [
          { text: "Markdown losses rose", figure: "+$131,200", tag: "D" },
          { text: "Seasonal & decor margin fell", figure: "−12.4 pts", tag: "D" },
          { text: "Store shrink rose from 1.2% to 1.9% of store sales", figure: "−$38,420", tag: "D" },
          { text: "Freight and import charges rose", figure: "−$29,300", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Cap the next Seasonal & decor buy at last year's units sold, not units bought",
            owner: "Head buyer",
            target: "Seasonal & decor margin back to 38% or more",
            by: "31 Jan 2027",
            strength: "strong",
            why: "Seasonal & decor margin fell 12.4 points to 30.4% while markdowns rose $131,200.",
            proof: [
              { figure: "30.4%", where: "Sales by category FY2025 (Excel) · sheet Margin · row 9" },
              { figure: "$642,000", where: "Till and website discount report FY2025 (Excel) · sheet Markdowns · row 14 (total)" }
            ]
          },
          {
            rank: 2,
            text: "Mark down slow lines from week 6 of each season, in small steps",
            owner: "Head buyer and store managers",
            target: "Markdown losses at $510,800 or less",
            by: "30 Jun 2027",
            strength: "strong",
            why: "Markdown losses rose from $510,800 to $642,000, and the worst months came right after each season ended.",
            proof: [
              { figure: "$98,000 in January", where: "Till and website discount report FY2025 (Excel) · sheet Markdowns · row 2" }
            ]
          },
          {
            rank: 3,
            text: "Count the 50 most-stolen items at Northfield every week",
            owner: "Northfield store manager",
            target: "Northfield shrink at 1.6% or less",
            by: "31 Mar 2027",
            strength: "moderate",
            why: "Northfield lost 2.8% of its sales, $37,120, against a US average of 1.6%.",
            proof: [
              { figure: "$37,120", where: "Year-end stock count, Northfield (Excel) · sheet Variance · row 61 (total)" }
            ]
          },
          {
            rank: 4,
            text: "Get freight quotes from two other carriers",
            owner: "Operations lead",
            target: "Freight cost per unit back to the FY2024 level",
            by: "31 Mar 2027",
            strength: "weak",
            why: "Freight and import charges took $29,300 off gross profit.",
            proof: [
              { figure: "$29,300", where: "Freight invoices FY2025 vs FY2024 (Excel) · sheet Compare · row 15" }
            ]
          }
        ],
        turnaround: "If markdown losses return to $510,800 (A) and Northfield shrink falls to 1.6% (A), gross profit rises about $147,360 a year (A), taking gross margin to about 40.4% (A).",
        verdict: "Most of the margin loss can be won back by buying less, marking down earlier and fixing one store's shrink.",
        only_if: ["The next seasonal buy is capped before orders go out in January", "Freight rates do not rise again", "Northfield counts are done every week"]
      },
      radar: [
        {
          headline: "$606,000 of stock is older than 180 days",
          figure: "28.3% of all stock",
          why: "Old stock usually sells only at deep markdowns, and it ties up cash.",
          proof: [
            { figure: "$606,000", where: "Stock ageing report 31 Dec 2025 (Excel) · sheet Ageing · row 10, columns D–E" }
          ],
          next: "List the 50 oldest lines and plan their clearance this quarter."
        },
        {
          headline: "Cash would cover only 7 days of spending",
          figure: "7 days ($184,020)",
          why: "The typical small retailer holds about 19 days. A slow month could make supplier payments late.",
          proof: [
            { figure: "$184,020", where: "Bank statement Dec 2025 (PDF) · page 2 · closing balance" }
          ],
          next: "Plan cash 13 weeks ahead and hold new orders until stock falls."
        }
      ],
      solutions: ["sol_buying", "sol_count"]
    },
    {
      id: "q2",
      question: "Why is so much of our cash stuck in stock?",
      answer: "Stock grew $580,000 while sales grew only 4.5%, and $606,000 of it is older than 180 days.",
      issue_tree: [
        { id: "b_overbuy", label: "We bought more stock than sales needed", status: "proved", figure: "+$580,000 stock vs +4.5% sales" },
        { id: "b_ageing", label: "Old stock is not selling", status: "proved", figure: "$606,000 older than 180 days" },
        { id: "b_terms", label: "Suppliers want paying faster", status: "disproved", figure: "+$186,000 more supplier credit used" },
        { id: "b_demand", label: "Sales fell", status: "disproved", figure: "+4.5% net sales" }
      ],
      hero: "s_sm_cat_stock",
      order: ["s_sm_cat_stock", "s_cash_bridge", "s_buy_vs_sell", "s_stock_change", "s_ageing", "s_cat_quadrant"],
      kpis: ["turns", "old_stock", "gmroi", "net_sales"],
      solutions_panel: {
        bottom_line: "Cash fell $228,280 because stock grew $580,000 while sales grew only 4.5%. Pause seasonal buying and clear the old stock.",
        what_went_wrong: [
          { text: "Stock grew far faster than sales", figure: "+$580,000 (+37.2%)", tag: "D" },
          { text: "Stock older than 180 days", figure: "$606,000", tag: "D" },
          { text: "Seasonal & decor alone added", figure: "+$270,000", tag: "D" },
          { text: "Owner distributions and loan repayments", figure: "$192,000", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Clear the $280,000 of Seasonal & decor stock older than 180 days through the outlet store and bundle sales",
            owner: "Head buyer and outlet manager",
            target: "Half cleared, about $140,000 at cost",
            by: "31 Mar 2027",
            strength: "strong",
            why: "Seasonal & decor holds $280,000 of the $606,000 old stock and sells through at only 52%.",
            proof: [
              { figure: "$280,000", where: "Stock ageing report 31 Dec 2025 (Excel) · sheet Ageing · row 7, columns D–E" },
              { figure: "52% sell-through", where: "Item sales and stock FY2025 (Excel) · sheet Sell-through · row 7" }
            ]
          },
          {
            rank: 2,
            text: "Hold all new Seasonal & decor and outdoor orders until each has under 20 weeks of stock",
            owner: "Head buyer",
            target: "Under 20 weeks of stock in both",
            by: "31 Mar 2027",
            strength: "strong",
            why: "Seasonal & decor has 29.8 weeks of stock and outdoor 26.1, against 21.5 for the whole business.",
            proof: [
              {
                figure: "29.8 weeks",
                where: "Stock valuation 31 Dec 2025 (Excel) · sheet By category · row 7, with FY2025 cost of goods sold"
              }
            ]
          },
          {
            rank: 3,
            text: "Pause owner distributions until cash covers 19 days of spending",
            owner: "Owners",
            target: "Cash at $475,816 or more",
            by: "30 Sep 2027",
            strength: "moderate",
            why: "Distributions of $120,000 were paid in a year when extra stock took $580,000 and cash fell to $184,020.",
            proof: [
              { figure: "$184,020", where: "Bank statement Dec 2025 (PDF) · page 2 · closing balance" }
            ]
          },
          {
            rank: 4,
            text: "Ask outdoor suppliers to take back or swap unsold lines",
            owner: "Head buyer",
            target: "Outdoor stock down $50,000",
            by: "31 Dec 2026",
            strength: "weak",
            why: "Outdoor stock grew $100,000 and sells through at only 58%.",
            proof: [
              { figure: "+$100,000", where: "Stock valuation 31 Dec 2025 (Excel) · sheet By category · row 8" }
            ]
          }
        ],
        turnaround: "Bringing Seasonal & decor and outdoor down to 20 weeks of stock (A) would free about $238,697 of cash (A), more than the $228,280 lost this year.",
        verdict: "The cash is stuck in stock, not lost. Most of it comes back if buying pauses and old stock is cleared.",
        only_if: ["Clearance prices stay at or above cost", "No new seasonal orders are placed before March 2027", "Sales hold at the FY2025 level"]
      },
      radar: [
        {
          headline: "The marketplace lost $71,880 after fees, ads and returns",
          figure: "−$71,880",
          why: "This question is about cash, but the marketplace also holds stock and loses $5.06 on each order.",
          proof: [
            { figure: "−$71,880", where: "Channel profit FY2025 (Excel) · sheet Marketplace · row 28" }
          ],
          next: "Open the question: should we keep selling on the marketplace?"
        },
        {
          headline: "Northfield lost 2.8% of its sales to shrink",
          figure: "$37,120",
          why: "The US average is 1.6%. Theft or counting errors are likely.",
          proof: [
            { figure: "$37,120", where: "Year-end stock count, Northfield (Excel) · sheet Variance · row 61 (total)" }
          ],
          next: "Run weekly counts of the 50 most-stolen items at Northfield."
        }
      ],
      solutions: ["sol_buying"]
    },
    {
      id: "q3",
      question: "Should we keep selling on the online marketplace?",
      answer: "Yes, but only for cookware, tableware and textiles: after fees, ads and returns the marketplace lost $71,880, and three bulky, low-margin categories caused all of it.",
      issue_tree: [
        { id: "b_mp_fees", label: "Marketplace fees and ads eat the margin", status: "proved", figure: "$221,480, 25.2% of sales" },
        { id: "b_mp_mix", label: "Bulky, low-margin items lose money there", status: "proved", figure: "−$101,380 from 3 categories" },
        { id: "b_returns", label: "Marketplace returns cost more than website returns", status: "proved", figure: "18.7% vs 12.3%" },
        { id: "b_web", label: "Our website makes more per order", status: "proved", figure: "$7.50 vs −$5.06" },
        {
          id: "b_mp_halo",
          label: "Marketplace buyers later buy on our website",
          status: "cant_tell",
          figure: "No customer match between channels"
        }
      ],
      hero: "s_sm_channel",
      order: ["s_sm_channel", "s_mp_ladder", "s_mp_items", "s_returns", "s_web_funnel", "s_mp_options"],
      kpis: ["net_sales", "gross_margin", "return_rate", "old_stock"],
      solutions_panel: {
        bottom_line: "Keep the marketplace only for items that make money. After fees, ads and returns it lost $71,880 in FY2025, while the website made $168,600.",
        what_went_wrong: [
          { text: "Marketplace fees and ads took 25.2% of marketplace sales", figure: "$221,480", tag: "D" },
          { text: "Bulky, low-margin categories lost money there", figure: "−$101,380", tag: "D" },
          { text: "Marketplace returns ran higher than the website", figure: "18.7% vs 12.3%", tag: "D" }
        ],
        actions: [
          {
            rank: 1,
            text: "Stop listing small appliances, Seasonal & decor and outdoor items on the marketplace",
            owner: "Online sales manager",
            target: "Marketplace profit of +$29,500 or better",
            by: "31 Dec 2026",
            strength: "strong",
            why: "Those three categories lost $101,380 there, more than the whole $71,880 loss.",
            proof: [
              { figure: "−$101,380", where: "Channel profit FY2025 (Excel) · sheet Marketplace by category · rows 5, 7 and 8" }
            ]
          },
          {
            rank: 2,
            text: "Pause ads on any item that lost money two months running",
            owner: "Online sales manager",
            target: "Marketplace ads under 8% of marketplace sales",
            by: "30 Nov 2026",
            strength: "strong",
            why: "Ads cost $89,480 and turned a $17,600 result into a $71,880 loss.",
            proof: [
              { figure: "$89,480", where: "Marketplace advertising invoices FY2025 (PDF) · 12 invoices · totals" }
            ]
          },
          {
            rank: 3,
            text: "Put a website offer card in every marketplace parcel",
            owner: "Marketing lead",
            target: "Repeat website orders tracked by offer code",
            by: "31 Jan 2027",
            strength: "moderate",
            why: "The website made $7.50 per order while the marketplace lost $5.06.",
            proof: [
              { figure: "$7.50 per order", where: "Channel profit FY2025 (Excel) · sheet Website · row 30" }
            ]
          },
          {
            rank: 4,
            text: "Shorten the website checkout to fewer steps",
            owner: "Online sales manager",
            target: "Under 40% of started checkouts abandoned",
            by: "31 Mar 2027",
            strength: "weak",
            why: "46% of started checkouts did not finish.",
            proof: [
              {
                figure: "22,470 of 41,350",
                where: "Website analytics export FY2025 (CSV) · checkout events · total row (finished of started)"
              }
            ]
          }
        ],
        turnaround: "Keeping only the three profitable categories would move the marketplace from −$71,880 to about +$29,500 a year (A), before any cut in ads.",
        verdict: "Keep the marketplace, smaller. Leaving would give up the $29,500 that the best three categories make there.",
        only_if: [
          "Marketplace fees do not rise above 15% of sales",
          "Returns on the kept items stay below 15%",
          "The website checkout is fixed, so buyers who move can finish their order"
        ]
      },
      radar: [
        {
          headline: "Cash would cover only 7 days of spending",
          figure: "7 days ($184,020)",
          why: "The typical small retailer holds about 19 days. A slow month could make supplier payments late.",
          proof: [
            { figure: "$184,020", where: "Bank statement Dec 2025 (PDF) · page 2 · closing balance" }
          ],
          next: "Plan cash 13 weeks ahead and hold new orders until stock falls."
        },
        {
          headline: "$606,000 of stock is older than 180 days",
          figure: "28.3% of all stock",
          why: "Old stock usually sells only at deep markdowns, and it ties up cash.",
          proof: [
            { figure: "$606,000", where: "Stock ageing report 31 Dec 2025 (Excel) · sheet Ageing · row 10, columns D–E" }
          ],
          next: "List the 50 oldest lines and plan their clearance this quarter."
        }
      ],
      solutions: ["sol_channel"]
    }
  ],
  solutions: {
    sol_buying: {
      problem: "Stock is bought from last year's order sheet, so seasonal lines are overbought and cleared late at deep markdowns",
      tab: "Seasonal stock overbought",
      name: "Stock buying planner",
      kinds: ["software", "ai_assistant", "automation", "connection"],
      why_it_keeps_happening: {
        text: "Orders are placed from last year's buy sheet. Nobody sees how fast each item sells until the season is over, so clearance comes late and deep.",
        proof: [
          { figure: "+$270,000", where: "Stock valuation 31 Dec 2025 vs 2024 (Excel) · sheet By category · row 7 (Seasonal & decor)" }
        ]
      },
      cost_of_waiting: {
        text: "If markdown losses stay at the FY2025 level instead of FY2024's, the gap costs this much over the next 12 months.",
        figure: "$131,200",
        tag: "D",
        basis: "FY2025 markdown losses of $642,000 minus FY2024's $510,800"
      },
      without_software: [
        "Check sell-through at week 6 of each season and mark down early, in small steps.",
        "Cap each seasonal buy at last year's units sold, not units bought.",
        "Every Monday, review the 20 slowest items in each store."
      ],
      what_it_does: [
        "Forecasts sales for each item, store and channel from till, website and marketplace history.",
        "Suggests order quantities and flags any buy above the forecast before the order goes out.",
        "Watches sell-through weekly and suggests the earliest, smallest markdown that clears a line.",
        "Sends the buyer a Monday summary of slow items and the cash tied up in them."
      ],
      before: "Before: the buyer re-orders from last year's sheet and finds the leftovers in January.",
      after: "After: in week 6 the buyer sees 40 outdoor lines selling at half the forecast and marks them down 15% then, not 50% in January.",
      strength: "moderate",
      change_mind: "If seasonal sales swing too much from year to year to forecast, the planner would cut fewer markdowns. Then smaller first buys with quick repeat orders matter more.",
      projection: {
        baseline: {
          markdown_loss: { label: "Markdown losses (FY2025)", value: 642000, display: "$642,000", tag: "D" },
          markdown_rise: { label: "Rise in markdown losses since FY2024 ($642,000 − $510,800)", value: 131200, display: "$131,200", tag: "D" },
          sales: { label: "Net sales (FY2025)", value: 8420000, display: "$8,420,000", tag: "V" },
          planning_hours: { label: "Buyer hours a month on order spreadsheets", value: 120, display: "120 hours", tag: "A" },
          planning_saved: { label: "Share of that time the planner saves", value: 40, display: "40%", tag: "A" },
          fte_hours: { label: "Hours in one full-time month (US)", value: 160, display: "160 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Cut in markdown losses",
            min: 10,
            max: 30,
            step: 2,
            default: 18,
            unit: "%",
            source: "Published range 20–30% of markdown losses recovered (Increff, the company's own figure); McKinsey reports 400–800 basis points of margin from markdown optimization. 10% is our cautious floor",
            url: "https://www.increff.com/blog/how-us-retailers-can-reduce-markdown-losses-by-20-30"
          },
          {
            id: "adoption",
            label: "Share of buying decisions made with it",
            min: 50,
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
            source: "Tivor engineering estimate (A): 8–12 weeks to go live, so 2–3 months. The slider cannot go faster than the quickest build."
          }
        ],
        scenarios: {
          cautious: { effect: 12, adoption: 60, months: 4 },
          expected: { effect: 18, adoption: 80, months: 3 },
          ambitious: { effect: 26, adoption: 100, months: 2 }
        },
        outputs: [
          {
            id: "problem",
            label: "Markdown losses per year",
            before: "b.markdown_loss",
            after: "b.markdown_loss*(1 - min(b.markdown_loss*l.effect/100*l.adoption/100, b.markdown_rise)/b.markdown_loss)",
            format: "money"
          },
          { id: "gain", label: "Extra profit per year", formula: "min(b.markdown_loss*l.effect/100*l.adoption/100, b.markdown_rise)", format: "money", note: "Never more than the $131,200 rise in markdown losses since FY2024." },
          {
            id: "revenue",
            label: "Revenue effect per year",
            formula: "0",
            format: "money",
            note: "None counted: fewer empty shelves may lift sales, and less stock frees cash, but we leave both out to stay cautious."
          },
          {
            id: "hours",
            label: "Buyer hours freed per month",
            formula: "b.planning_hours*b.planning_saved/100*l.adoption/100",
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
            text: "Markdown losses fall 10–30% when buying and markdowns follow a weekly forecast",
            source: "Increff blog (Apr 2026): retailers using markdown software recover 20–30% of markdown losses (the company's own figure)",
            url: "https://www.increff.com/blog/how-us-retailers-can-reduce-markdown-losses-by-20-30"
          },
          {
            text: "The gain is capped at the $131,200 rise in markdown losses since FY2024",
            source: "Capped by your own numbers: markdown losses FY2025 and FY2024 (this dashboard)"
          },
          {
            text: "For scale: markdown optimization can lift margin rates by 4 to 8 points",
            source: "McKinsey, \"Hitting the mark: Why markdowns matter more than ever\" (2 Dec 2022): markdown optimization can improve margin rates by 400 to 800 basis points",
            url: "https://www.mckinsey.com/industries/retail/our-insights/hitting-the-mark-why-markdowns-matter-more-than-ever"
          },
          {
            text: "120 buyer hours a month on order spreadsheets today, 40% of it saved",
            source: "Tivor estimate [est], to be confirmed with your buyers"
          },
          { text: "One full-time month = 160 hours", source: "Tivor assumption (US)" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 40000,
        cost_high: 60000,
        cost_display: "$40,000–$60,000 (sample) [est]",
        running_monthly: 800,
        running_display: "$800 a month (sample) [est]",
        weeks: "8–12 weeks",
        includes: [
          "Connection to the tills, the website and the marketplace",
          "Sales forecast for each item, store and channel",
          "Order suggestions for the buyer to approve",
          "Weekly markdown suggestions",
          "Setup and training"
        ] },
      fair_note: "Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You're free to use any provider.",
      cta: "Request a quote"
    },
    sol_count: {
      problem: "Stock records slip away from what is really on the shelf, so items sell out unseen and shrink is found only at year end",
      tab: "Stock records slip",
      name: "Live stock count with RFID tags",
      kinds: ["sensor", "software", "connection"],
      why_it_keeps_happening: {
        text: "Stores count stock once a year. Between counts, theft, damage and receiving mistakes pile up unseen, and the website keeps selling items that are not there.",
        proof: [
          { figure: "$110,580", where: "Year-end stock count summary (PDF) · page 1 · line 9 (shrink, all stores)" }
        ]
      },
      cost_of_waiting: {
        text: "If shrink stays at the FY2025 level instead of FY2024's, the extra loss over the next 12 months is this much.",
        figure: "$38,420",
        tag: "D",
        basis: "FY2025 shrink of $110,580 minus FY2024's $72,160"
      },
      without_software: [
        "Count the 50 most-stolen items in each store every week.",
        "Check every delivery against the supplier's packing list before it goes on the shelf.",
        "Hide an item online when the store shows fewer than 2 left."
      ],
      what_it_does: [
        "Puts a small RFID tag on each item, so a handheld reader counts a whole store in under an hour.",
        "Updates the tills, website and marketplace stock the same day, so nothing sells that is not there.",
        "Flags items that go missing between counts, by store and by aisle.",
        "Checks each delivery against the order as it is unpacked."
      ],
      before: "Before: shrink and empty shelves are found once a year, at the stock count.",
      after: "After: every Monday each store manager sees which items went missing last week and where.",
      strength: "moderate",
      change_mind: "If the weekly counts of the 50 most-stolen items show shrink is mostly theft that tags cannot stop, tags would help less. Then store security matters more.",
      projection: {
        baseline: {
          lost_sales: { label: "Sales lost to empty shelves and oversold items (estimate)", value: 174600, display: "$174,600", tag: "A" },
          gm_pct: { label: "Gross margin", value: 38.6, display: "38.6%", tag: "D" },
          count_hours: { label: "Staff hours a month on stock counts (4 stores)", value: 120, display: "120 hours", tag: "A" },
          count_saved: { label: "Share of counting time saved", value: 90, display: "90%", tag: "A" },
          fte_hours: { label: "Hours in one full-time month (US)", value: 160, display: "160 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Cut in sales lost to empty shelves",
            min: 10,
            max: 50,
            step: 5,
            default: 25,
            unit: "%",
            source: "Auburn University RFID Lab: out-of-stocks cut by up to 50% with RFID (2018). 10% is our cautious floor",
            url: "https://www.dcvelocity.com/articles/30136-the-quiet-case-for-rfid"
          },
          {
            id: "adoption",
            label: "Share of stock tagged and counted",
            min: 50,
            max: 100,
            step: 10,
            default: 80,
            unit: "%",
            source: "Tivor assumption"
          },
          {
            id: "months",
            label: "Months to go live",
            min: 3,
            max: 7,
            step: 1,
            default: 4,
            unit: "months",
            source: "Tivor engineering estimate (A): 10–14 weeks to go live, so 3–4 months. The slider cannot go faster than the quickest build."
          }
        ],
        scenarios: {
          cautious: { effect: 15, adoption: 60, months: 5 },
          expected: { effect: 25, adoption: 80, months: 4 },
          ambitious: { effect: 40, adoption: 100, months: 3 }
        },
        outputs: [
          {
            id: "problem",
            label: "Sales lost to empty shelves per year (estimate)",
            before: "b.lost_sales",
            after: "b.lost_sales*(1-l.effect/100*l.adoption/100)",
            format: "money"
          },
          {
            id: "gain",
            label: "Extra profit per year (margin on sales won back)",
            formula: "b.lost_sales*l.effect/100*l.adoption/100*b.gm_pct/100",
            format: "money",
            note: "Counting hours freed are shown below as hours only. They are not counted as money: whether to redeploy or reduce is your choice."
          },
          {
            id: "revenue",
            label: "Revenue effect per year (sales won back)",
            formula: "b.lost_sales*l.effect/100*l.adoption/100",
            format: "money"
          },
          { id: "hours", label: "Staff hours freed per month", formula: "b.count_hours*b.count_saved/100*l.adoption/100", format: "hours" },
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
            text: "Sales lost to empty shelves and oversold items = 3% of store sales today",
            source: "Tivor estimate [est], below the 4.9% worked out from: IHL Group study reported by Retail TouchPoints (2023): out-of-stocks cost retailers about $1.2 trillion worldwide; all stock problems equal 7.2% of retail sales",
            url: "https://www.retailtouchpoints.com/features/industry-insights/ihl-study-inventory-distortion-will-cost-retailers-1-77-trillion-in-2023"
          },
          {
            text: "RFID cuts those lost sales by 10–50% and counting time by about 90%",
            source: "Auburn University RFID Lab and GS1 US, Project Zipper, reported by DC Velocity (9 Oct 2018): RFID raised stock accuracy from 63% to 95%, cut out-of-stocks by up to 50% and cut count time by 96%",
            url: "https://www.dcvelocity.com/articles/30136-the-quiet-case-for-rfid"
          },
          {
            text: "Shrink falls too, but we do not count it here",
            source: "For scale: NRF National Retail Security Survey 2023: average shrink 1.6% of sales in 2022",
            url: "https://nrf.com/media-center/press-releases/shrink-accounted-over-112-billion-industry-losses-2022-according-nrf"
          },
          { text: "One full-time month = 160 hours", source: "Tivor assumption (US)" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 38000,
        cost_high: 52000,
        cost_display: "$38,000–$52,000 (sample) [est]",
        running_monthly: 700,
        running_display: "$700 a month including tags (sample) [est]",
        weeks: "10–14 weeks",
        includes: [
          "8 handheld RFID readers and first tags, supplied and fitted by Tivor",
          "Connection to the tills, website and marketplace stock",
          "Weekly missing-items report per store",
          "Delivery check against the order",
          "Setup, tagging plan and staff training"
        ],
      },
      fair_note: "Tivor builds this and supplies and fits the RFID tags and readers. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.",
      cta: "Request a quote"
    },
    sol_channel: {
      problem: "Marketplace fees, ads and returns are added up only at year end, so loss-making items keep selling",
      tab: "Marketplace fees hidden",
      name: "Marketplace profit checker",
      kinds: ["connection", "automation", "software", "ai_assistant"],
      why_it_keeps_happening: {
        text: "Marketplace payouts arrive as one net amount. Fees, ads and returns are buried in long statements, so nobody sees each item's true profit.",
        proof: [
          { figure: "$221,480", where: "Marketplace settlement reports FY2025 (CSV) · fee and ad columns · total row" }
        ]
      },
      cost_of_waiting: {
        text: "If nothing changes, the marketplace loses about this much again over the next 12 months.",
        figure: "$71,880",
        tag: "D",
        basis: "FY2025 marketplace loss repeated for 12 months"
      },
      without_software: [
        "Download the settlement report each month and work out profit per item in a spreadsheet.",
        "Pause ads on any item that lost money two months running.",
        "Stop listing bulky items whose shipping and returns cost more than their margin."
      ],
      what_it_does: [
        "Pulls marketplace orders, fees, ads and returns every day, item by item.",
        "Works out profit per item after every cost and flags the items losing money.",
        "Drafts ad budget changes and listing pauses for you to approve.",
        "Checks every payout against its orders, so short payments are caught."
      ],
      before: "Before: the owner learns at year end that the marketplace lost money.",
      after: "After: each Monday the owner approves a short list of ads to pause and items to stop, each with its profit per order.",
      strength: "weak",
      change_mind: "If marketplace statements already match orders closely, less money would be recovered. Then dropping loss-making items is the main gain, and that needs no software.",
      projection: {
        baseline: {
          mp_sales: { label: "Marketplace sales (FY2025)", value: 880000, display: "$880,000", tag: "V" },
          mp_result: { label: "Marketplace profit (FY2025)", value: -71880, display: "−$71,880", tag: "D" },
          recon_hours: { label: "Staff hours a month matching payouts and fee reports", value: 30, display: "30 hours", tag: "A" },
          recon_saved: { label: "Share of that time saved", value: 80, display: "80%", tag: "A" },
          fte_hours: { label: "Hours in one full-time month (US)", value: 160, display: "160 hours", tag: "A" }
        },
        levers: [
          {
            id: "effect",
            label: "Money saved or recovered, % of marketplace sales",
            min: 1,
            max: 5,
            step: 0.5,
            default: 3,
            unit: "%",
            source: "Up to 5% of sales from matching marketplace payments (Unicommerce, the company's own figure). 1% is our cautious floor",
            url: "https://unicommerce.com/"
          },
          {
            id: "adoption",
            label: "Share of listings managed with it",
            min: 50,
            max: 100,
            step: 10,
            default: 90,
            unit: "%",
            source: "Tivor assumption"
          },
          {
            id: "months",
            label: "Months to go live",
            min: 2,
            max: 5,
            step: 1,
            default: 2,
            unit: "months",
            source: "Tivor engineering estimate (A): 5–8 weeks to go live, so 2 months. The slider cannot go faster than the quickest build."
          }
        ],
        scenarios: {
          cautious: { effect: 1.5, adoption: 70, months: 3 },
          expected: { effect: 3, adoption: 90, months: 2 },
          ambitious: { effect: 4.5, adoption: 100, months: 2 }
        },
        outputs: [
          {
            id: "problem",
            label: "Marketplace profit per year",
            before: "b.mp_result",
            after: "b.mp_result+b.mp_sales*l.effect/100*l.adoption/100",
            format: "money"
          },
          { id: "gain", label: "Extra profit per year", formula: "b.mp_sales*l.effect/100*l.adoption/100", format: "money" },
          {
            id: "revenue",
            label: "Revenue effect per year",
            formula: "0",
            format: "money",
            note: "None counted: this cuts fees, ads and short payments; it does not add sales."
          },
          { id: "hours", label: "Staff hours freed per month", formula: "b.recon_hours*b.recon_saved/100*l.adoption/100", format: "hours" },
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
            text: "Fees, ads and short payments cut by 1–5% of marketplace sales",
            source: "Unicommerce home page: matching marketplace payments can \"save up to 5%\" of gross sales value (the company's own figure)",
            url: "https://unicommerce.com/"
          },
          {
            text: "This tool alone does not end the loss; the plan above (fewer categories, fewer ads) does most of the work",
            source: "This dashboard: marketplace profit by category"
          },
          {
            text: "30 hours a month matching payouts today, 80% of it saved",
            source: "Tivor estimate [est], to be confirmed with your online sales team"
          },
          { text: "One full-time month = 160 hours", source: "Tivor assumption (US)" }
        ],
        note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view."
      },
      build: {
        status: "confirmed",
        confirmed_by: "Tivor engineering",
        confirmed_on: "1 Oct 2026",
        cost_low: 18000,
        cost_high: 28000,
        cost_display: "$18,000–$28,000 (sample) [est]",
        running_monthly: 300,
        running_display: "$300 a month (sample) [est]",
        weeks: "5–8 weeks",
        includes: [
          "Connection to the marketplace seller account and ad account (read access)",
          "Daily profit per item after every cost",
          "Draft ad and listing changes for approval",
          "Payout check against orders",
          "Setup and training"
        ] },
      fair_note: "Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You're free to use any provider.",
      cta: "Request a quote"
    }
  },
  caveats: [
    "All figures on this page are made-up sample data for design. They are not a real business.",
    "Checked from one source: the till and website exports only. Send the same records as Excel or PDF too, to make them fully checked.",
    "Markdown losses are worked out from original and charged prices in the till and website exports; items with no original price recorded are left out.",
    "Shrink comes from the year-end stock count. Counting errors and theft cannot be told apart.",
    "Channel profit shares store and website costs as listed in the subtitle; head-office costs of $640,000 are not shared out.",
    "Stock and sales effects marked [est] in the marketplace options are estimates (A).",
    "The 19-day cash level is the small-retailer average from the JPMorgan Chase Institute (2016 data). Your bank may expect more.",
    "This is not an audit."
  ],
  research: {
    sources: [
      {
        title: "NRF National Retail Security Survey 2023 (press release)",
        url: "https://nrf.com/media-center/press-releases/shrink-accounted-over-112-billion-industry-losses-2022-according-nrf"
      },
      {
        title: "NRF and Happy Returns: 2024 consumer returns (5 Dec 2024)",
        url: "https://nrf.com/media-center/press-releases/nrf-and-happy-returns-report-2024-retail-returns-total-890-billion"
      },
      {
        title: "McKinsey: Hitting the mark: Why markdowns matter more than ever (2 Dec 2022)",
        url: "https://www.mckinsey.com/industries/retail/our-insights/hitting-the-mark-why-markdowns-matter-more-than-ever"
      },
      {
        title: "Increff blog: How US retailers can reduce markdown losses by 20–30% (Apr 2026; the company's own figure)",
        url: "https://www.increff.com/blog/how-us-retailers-can-reduce-markdown-losses-by-20-30"
      },
      {
        title: "DC Velocity: The quiet case for RFID (9 Oct 2018), on the Auburn RFID Lab and GS1 US study",
        url: "https://www.dcvelocity.com/articles/30136-the-quiet-case-for-rfid"
      },
      {
        title: "Retail TouchPoints: IHL study on stock distortion (2023)",
        url: "https://www.retailtouchpoints.com/features/industry-insights/ihl-study-inventory-distortion-will-cost-retailers-1-77-trillion-in-2023"
      },
      {
        title: "JPMorgan Chase Institute: cash buffer days for small businesses (21 Sep 2016)",
        url: "https://www.jpmorganchase.com/institute/news-events/financial-health-of-usa-small-businesses-new-data"
      },
      { title: "Unicommerce home page (the company's own figures)", url: "https://unicommerce.com/" },
      {
        title: "Shopify Help Center: Analytics overview dashboard",
        url: "https://help.shopify.com/en/manual/reports-and-analytics/shopify-reports/overview-dashboard"
      },
      { title: "Shopify: GMROI explained (updated 18 Jul 2026)", url: "https://www.shopify.com/retail/gmroi" },
      { title: "Lightspeed Retail: analytics and reporting", url: "https://lightspeedhq.com/pos/retail/report-with-retail-pos-system/" },
      {
        title: "Square for Retail: track aging inventory",
        url: "https://squareup.com/help/us/en/article/8265-track-aging-inventory-with-square-for-retail"
      }
    ]
  }
});
