# Mockup build contract (binding for every agent)

Written before any page exists so the data, app-shell and page builders can work **in parallel** and still fit together. Do not deviate; if something is missing, add it in the same style and note it in your summary.

## Files
```
design/mockups/
  assets/tokens.css      DONE — all tokens + components. Use its classes; do NOT create new colours. Grep it for class names.
  assets/data.js         data agent  → window.PG (sample data + helpers)
  assets/app.js          shell agent → window.PGUI (app shell, provenance drawer, charts, formatting UI)
  design-system.html     shell agent
  index.html             builder 4
  client-dashboard.html  builder 1 (no operator shell)
  op-01-login.html … op-14-settings.html   builders 2–4
```
Every page loads, in this order, in `<head>`:
```html
<link rel="stylesheet" href="assets/tokens.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<script src="assets/data.js"></script>
<script src="assets/app.js" defer></script>
```
Page code runs in `document.addEventListener('pg:ready', () => {...})` (app.js dispatches `pg:ready` after the shell is rendered). Never hard-code a figure that exists in data.js.

## Operator page skeleton (OP-02 … OP-14; OP-01 login is `<body data-page="op-01" class="page--center">` without the shell)
```html
<body data-page="op-07">
  <div class="app">
    <aside id="pg-sidebar"></aside>          <!-- filled by app.js -->
    <div class="app__main">
      <header id="pg-topbar"></header>       <!-- filled by app.js -->
      <main class="page" id="pg-main"> … page content … </main>
    </div>
  </div>
</body>
```

## Figure object (used for EVERY money/number in data.js)
`{ v: Number /* rupees, not lakh */, tag: 'V'|'D'|'A', prov: 'P-xxx' /* key in PG.prov */ }`
Tag meanings: V = verified to source control; D = derived by computation from V figures; A = assumption (must show a caveat).

## window.PG (data.js) — exact shape
```js
PG.company   = { name:'Sample Exporter Pvt Ltd', industry:'Consumer — Agro & food exports', currency:'INR', engagementId:'ENG-2026-014', factModelVersion:'fm-1.3.0', asOf:'2026-09-28' }
PG.periods   = ['FY24','FY25','FY26','Q1FY27']          // Q1FY27 is partial (exclude from consolidated)
PG.consolidatedPeriods = ['FY24','FY25','FY26']
PG.fy[period] = {
  label:'FY 2025-26', partial:false,
  opening, closing, closeSide:'Dr'|'Cr',                // Figure; closing must equal opening + moneyIn − moneyOut (helper checks)
  moneyIn, moneyOut,                                    // Figure (moneyIn/Out MUST be computed as sum of splits)
  inSplit:  [{ key:'loans'|'related'|'trade', label, amt:Figure }],
  outSplit: [{ key:'loans'|'related'|'trade'|'interest', label, amt:Figure }],
  related:  { name:'Sample Engineering Works', paid:Figure, received:Figure },   // net & verdict via helpers
  loans:    [{ facility:'Packing credit', drawn:Figure, repaid:Figure }, …],
  revenue:Figure, operatingSpend:Figure, interest:Figure,
  ladder:   { revenue, rawMaterial, packing, freight, labour, otherOpex, interest },   // Figures; contribution/operating/afterInterest via helpers
  containers:Figure, barrelsPerContainer:{ v:80, tag:'A', prov:'P-A01' },
  monthly:  { revenue:[12 Numbers Apr→Mar], operatingSpend:[12 Numbers] },          // sums must equal revenue / operatingSpend
  categories:[{ name, amt:Figure }],                   // sum must equal operatingSpend
  customers:[{ name, invoices, amt:Figure }],          // sum must equal revenue
  payments: [{ payee, category, voucher, date, amt:Figure }],   // top 10 biggest payments out
  sourcesUses:{ sources:[{label, amt:Figure}], uses:[{label, amt:Figure}] },     // totals must match
  notes:[ 'plain-English caveat', … ]
}
PG.kpiDefs = { revenue:'…', operatingSpend:'…', afterInterest:'…', containers:'…', revPerBarrel:'…', moneyIn:'…', moneyOut:'…', loansNet:'Net drawn − repaid in the period. NOT the outstanding balance.', … }
PG.prov[id] = { file, sheet|null, cell|null, voucher|null, page|null, sha:'…8 hex', rule:'TALLY-07'|null, records:Number, note }
PG.facts    = [{ id:'F-01', text, source:'owner'|'document', usedBy:['metric ids'] }]   // owner fact file
// Operator-app data
PG.engagements = [{ id, client, industry, stage:'S0'…'S18', status, gate:'pass'|'blocked'|'partial', updated, operator }]
PG.intake      = { problemText, chips:[…], industry, turnoverBand, accountingSystem, urgency }
PG.scoping     = { restatedProblem, questions:[{ q, a, changes }] }
PG.modules     = [{ id:'M1'…'M13', name, confidence, reason, selected }]
PG.documents   = [{ name, type, tier:0|1|2, status:'accepted'|'rejected'|'running'|'requested', rows, sha, reason|null }]
PG.extraction  = { records, paragraphRecords, asPerDetailsExpanded, bfcoExcluded, mergedRowsSplit, drCrDedup }
PG.controls    = [{ id, doc, check, expected:Number, actual:Number, result:'pass'|'fail'|'missing' }]   // Δ via helper
PG.discrepancies=[{ controlId, steps:[{ n:1…7, name, state:'found'|'checked'|'pending', detail }] }]
PG.issueTree   = { id, text, children:[…], status }
PG.findings    = [{ id, text, tag:'V'|'D'|'A', severity, source:'analyst'|'redteam', status }]
PG.redteam     = { vendor, runs:[{ loop, issues, closed }], status:'clear'|'issues' }
PG.forks       = [{ id:'F-09', question, options:[{ label, effect }], blocking:['metric ids'], answer:null|String }]
PG.validation  = [{ id:'O1'…'O9', check, status:'pass'|'fail'|'blocked' }]
PG.audit       = [{ time, actor:'op:aswin'|'agent:analyst'|'system', action, entity, detail, outcome:'ok'|'refused'|'pending' }]  // include REFUSED flag-dismiss and REFUSED anti-plug rows
PG.routing     = [{ stage, primary, verifier, fallback, effort, runsOn:'Claude Max (local runner)'|'API key' }]   // read docs/30-model-assignment.md
PG.connectors  = [{ name, purpose, scope, status }]
// Helpers (pure functions)
PG.sum(arrOfFigures|arrOfNumbers) → Number
PG.net(period) → moneyIn.v − moneyOut.v ;  PG.checkClosing(period) → { expected, actual, ok }
PG.ladder(period) → { revenue, contribution, operating, afterInterest, pct:{…} }   // Numbers
PG.relatedNet(period) → { net, verdict:'Funded by sister company'|'Surplus sent to sister company' }
PG.consolidated() → same shape as PG.fy[...] summed over consolidatedPeriods (figures tagged D)
PG.fmtINR(n) → '₹4,62,31,540' (Indian grouping, true minus '−')
PG.fmtL(n) → '₹462.3 L' ;  PG.fmtCr(n) → '₹4.62 Cr' ;  PG.pct(n,d) → '12.4%'
PG.selfTest() → array of failed invariants (must be [] — builders and QA call it)
```
Use the sample figures already in `docs/20-ui-design.md §4` for FY26 (in ₹ Lakh there; store rupees). Make FY24/FY25/Q1FY27 plausible and fully consistent.

## window.PGUI (app.js) — exact API
```js
PGUI.nav        // [{ id:'op-02', label, href, section }] from spec §2 IA
PGUI.fig(fig, fmt='L'|'Cr'|'INR', opts)  → HTML string: formatted value in .num + V/D/A .tag + data-prov attribute
PGUI.tag(tag)   → HTML string for the V/D/A tag
PGUI.chip(state, text) → HTML for status chip (pass/fail/blocked/running/pending/na…)
PGUI.openProvenance(provId, figure?)   // opens the right drawer (OP-12 content model); any element with [data-prov] opens it on click
PGUI.toast(text, kind)
PGUI.chart(canvasEl, config)           // Chart.js with greyscale defaults, mono axis font, pattern fills
PGUI.pattern(i)                        // CanvasPattern i: 0 solid black, 1 white+outline, 2 hatch, 3 dots, 4 grid… (greys only)
PGUI.modal(openEl|id), PGUI.closeModal()
// Auto on load: renders #pg-sidebar and #pg-topbar (engagement switcher from PG.engagements, active item from body[data-page]), binds [data-prov], Esc closes drawers/modals, then dispatches 'pg:ready'.
```
