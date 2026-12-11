// A made-up dashboard job (synthetic figures only, CLAUDE.md S6), shared by dashboard.test.mjs and
// render-matrix.test.mjs.
// ---------------------------------------------------------------- a made-up job (no real client)
export const FP = "ab".repeat(32);
export const fig = (id, period, amount, display, tag = "V", extra = {}) => ({ id, period, amount, currency: "USD", display, displayShort: display, tag, status: tag === "V" ? "verified" : tag === "D" ? "derived" : "assumption", prov: `${id}@${period}`, ...extra });
export const NM = (id, period) => ({ id, period, amount: null, currency: null, display: "—", displayShort: "—", tag: null, status: "not_measurable", prov: `${id}@${period}` });

export function job() {
  const main = "FY24-25";
  const data = {
    efm_sha256: FP,
    metrics: [
      fig("revenue_invoiced", main, "1000.00", "$1,000 (made-up)"), fig("revenue_invoiced", "FY23-24", "900.00", "$900 (made-up)"),
      fig("operating_spend", main, "700.00", "$700"), fig("gross_margin_pct", main, "0.3000000000", "30.0%", "D"),
      fig("units_sold", main, "50", "50 units", "A"), NM("debt_outstanding", main),
      fig("opening_cash", main, "100.00", "$100"), fig("money_in", main, "1200.00", "$1,200"),
      fig("money_out", main, "1100.00", "$1,100"), fig("closing_cash", main, "200.00", "$200"),
      fig("category_out[rent]", main, "300.00", "$300"), fig("category_out[pay]", main, "400.00", "$400"),
    ],
  };
  const provenance = { entries: Object.fromEntries(data.metrics.map((m) => [m.prov, { definition: `Definition of ${m.id}`, records: [{ file: "bank.pdf", page: 3, line: 7, printed: "1,000.00" }], check: "two versions agree" }])) };
  const byRef = Object.fromEntries(data.metrics.map((m) => [`${m.id}@${m.period}`, m]));
  const tile = (id, label) => ({ metric_id: id, label, definition: `What ${label} means`, figure: byRef[`${id}@${main}`] });
  const spec = {
    schema: "dashboard.spec.v1", version: 1, job_ref: "J-2026-TEST01", efm_sha256: FP,
    pack: { id: "generic", label: "Any other business", layout: "classic" },
    client: { name: "Sample Company" }, period: { main, options: ["FY23-24", main, "ALL"] },
    frame: ["header", "solutions_panel", "question", "key_numbers", "money_basics", "evidence", "whats_coming", "radar", "fixes", "notes", "footer"],
    header: { client_name: "Sample Company", pack_label: "Any other business", fingerprint: FP, legend: ["V", "D", "A"] },
    solutions_panel: { state: "ok", text: "## Bottom line\nSpend rose faster than sales.\n- Cut rent", actions: [
      { recommendation: { title: "Our recommendation", strength: "strong" }, why: "Rent is the largest cost.", proof: [{ kind: "metric", printed_value: "$300", source: "category_out[rent], FY24-25" }] },
      { recommendation: { title: "Our recommendation", strength: "moderate" }, why: "Pay grew.", proof: [] }], fixes_link: null },
    question: { asked: "Why is profit down?", chips: [{ node_id: "b1", label: [{ text: "Costs rose" }], status: "proved", status_words: "Proved" }, { node_id: "b2", label: [{ text: "Debt" }], status: "cant_tell", status_words: "Can't tell from this data", missing: "lender statements" }] },
    key_numbers: { tiles: [tile("revenue_invoiced", "Revenue"), tile("operating_spend", "Operating spend"), tile("gross_margin_pct", "Gross margin"), tile("units_sold", "Units sold"), tile("debt_outstanding", "Debt")] },
    money_basics: { state: "ok", figures: { opening_cash: byRef[`opening_cash@${main}`], money_in: byRef[`money_in@${main}`], money_out: byRef[`money_out@${main}`], closing_cash: byRef[`closing_cash@${main}`] }, line: null },
    evidence: {
      modules: [
        { position: 0, module_id: "lib.category_bars", type: "hbars", role: "hero", title: "Where the money went", subtitle: [{ text: "Spending by kind" }], finding: [{ text: "Rent was " }, { figure: byRef[`category_out[rent]@${main}`] }], tag: "V",
          figures: [byRef[`category_out[rent]@${main}`]], proof: [], data: { kind: "hbars", diverging: false, axis: { ticks: [{ at: "0", display: "$0" }] },
            rows: [{ label: "Rent", figure: byRef[`category_out[rent]@${main}`] }, { label: "Pay", figure: byRef[`category_out[pay]@${main}`] }],
            total: { label: "Total", figure: byRef[`operating_spend@${main}`] } } },
        { position: 1, module_id: "lib.metric_trend", type: "line", role: "evidence", title: "Sales over time", subtitle: [], finding: [], figures: [byRef[`revenue_invoiced@${main}`]], proof: [], data: { state: "not_built", note: "x" } },
      ],
      gaps: [{ node_id: "b2", reason: "not_measurable", line: "Not measurable from these files: lender statements" }],
    },
    whats_coming: { state: "off", block: null },
    radar: { state: "empty", reason: "no_items", items: [], max_items: "3" },
    fixes: { state: "none", tabs: [], none_line: "The plan above works on its own." },
    notes: ["units_sold for FY24-25 is an assumption, not a figure from your files.", "These figures come from the files you sent. This is not an audit."],
    footer: { fingerprint: FP, not_an_audit: "These figures come from the files you sent. This is not an audit." },
    build_problems: [],
  };
  return { code: "J-2026-TEST01", manifest: { job_code: "J-2026-TEST01", efm_sha256: FP, published_at: "2026-11-20T10:00:00Z", current: true }, spec, data, provenance };
}

