# DATA-NOTES: window.PG key figures (for page builders)

Source: `assets/data.js` (v1.0.0). Every rupee is stored in rupees. Never hard-code any figure below in a page; read it from `PG`. `PG.selfTest()` returns `[]`.

## How to read it

- Periods: `FY24`, `FY25`, `FY26`, `Q1FY27` (partial, 3 of 12 months, never in the consolidated view). Consolidated = `PG.consolidated()`; every helper also accepts the key `'CONS'` (for example `PG.ladder('CONS')`, `PG.getFy('CONS')`).
- Figure = `{v, tag, prov}`. `PG.prov[id]` has file, sheet, cell, voucher, page, sha, rule, records, note, plus extras `metric`, `fn`, `control`, `inputs` (ids of the operands, each opens its own drawer), `largest` (biggest source records), `caveat` (always set when tag is A).
- `PG.ladder(p).pct.*` are **percentage points** of revenue (32.5 means 32.5%). Use `PG.pct(n, d)` to format. `PG.perBarrel(p, amount)` and `PG.barrels(p)` always carry tag A (80 barrels per container).
- Control `expected` is `null` when the control page is missing (result `missing`); `PG.fmtINR(null)` prints an em dash.
- Fact ids are `FF-nn` (Fact File). Fork ids are `F-nn`. They never collide. Each fact has `fromFork`.

## Key figures per period (₹ Lakh; exact rupees in the second table)

| Item | FY24 | FY25 | FY26 | Q1FY27 | 3-yr total |
|---|---:|---:|---:|---:|---:|
| Opening bank balance | ₹22.0 L | ₹27.6 L | ₹31.2 L | ₹33.7 L | ₹22.0 L |
| Money in | ₹652.9 L | ₹763.4 L | ₹842.6 L | ₹225.8 L | ₹2,259.0 L |
|   Loans & financing in | ₹285.9 L | ₹349.5 L | ₹431.9 L | ₹112.0 L | ₹1,067.3 L |
|   Related party in | ₹71.2 L | ₹98.6 L | ₹127.4 L | ₹27.8 L | ₹297.2 L |
|   Trade / operations in | ₹295.8 L | ₹315.3 L | ₹283.3 L | ₹86.0 L | ₹894.5 L |
| Money out | ₹647.4 L | ₹759.9 L | ₹840.1 L | ₹227.4 L | ₹2,247.3 L |
|   Loan principal repaid | ₹230.1 L | ₹278.7 L | ₹325.8 L | ₹85.4 L | ₹834.6 L |
|   Related party out | ₹79.2 L | ₹91.2 L | ₹104.6 L | ₹31.5 L | ₹275.0 L |
|   Interest paid | ₹19.6 L | ₹30.9 L | ₹26.9 L | ₹6.9 L | ₹77.5 L |
|   Operating spend | ₹318.5 L | ₹359.0 L | ₹382.8 L | ₹103.6 L | ₹1,060.3 L |
| Closing bank balance | ₹27.6 L | ₹31.2 L | ₹33.7 L | ₹32.1 L | ₹33.7 L |
| Revenue (invoiced) | ₹346.2 L | ₹375.6 L | ₹401.5 L | ₹108.5 L | ₹1,123.3 L |
| Operating spend | ₹318.5 L | ₹359.0 L | ₹382.8 L | ₹103.6 L | ₹1,060.3 L |
| Interest | ₹19.6 L | ₹30.9 L | ₹26.9 L | ₹6.9 L | ₹77.5 L |
| After-interest result | ₹8.1 L | −₹14.3 L | −₹8.2 L | −₹2.0 L | −₹14.5 L |
| Operating margin (pre-interest) | ₹27.7 L | ₹16.6 L | ₹18.7 L | ₹4.8 L | ₹63.0 L |
| Contribution | ₹126.2 L | ₹125.8 L | ₹139.8 L | ₹36.7 L | ₹391.7 L |
| Net drawn − repaid | ₹55.8 L | ₹70.8 L | ₹106.1 L | ₹26.6 L | ₹232.7 L |
| Related net (received − paid) | −₹8.0 L | ₹7.4 L | ₹22.8 L | −₹3.7 L | ₹22.2 L |
| Trade cash landed − revenue gap | ₹50.4 L | ₹60.3 L | ₹118.1 L | ₹22.4 L | ₹228.8 L |


### Exact rupees

| Item | FY24 | FY25 | FY26 | Q1FY27 | 3-yr total |
|---|---:|---:|---:|---:|---:|
| Opening bank balance | ₹22,04,915 | ₹27,61,340 | ₹31,18,207 | ₹33,72,734 | ₹22,04,915 |
| Money in | ₹6,52,93,525 | ₹7,63,43,937 | ₹8,42,63,915 | ₹2,25,82,929 | ₹22,59,01,377 |
|   Loans & financing in | ₹2,85,90,000 | ₹3,49,50,000 | ₹4,31,90,000 | ₹1,12,00,000 | ₹10,67,30,000 |
|   Related party in | ₹71,20,000 | ₹98,60,000 | ₹1,27,40,000 | ₹27,80,000 | ₹2,97,20,000 |
|   Trade / operations in | ₹2,95,83,525 | ₹3,15,33,937 | ₹2,83,33,915 | ₹86,02,929 | ₹8,94,51,377 |
| Money out | ₹6,47,37,100 | ₹7,59,87,070 | ₹8,40,09,388 | ₹2,27,41,055 | ₹22,47,33,558 |
|   Loan principal repaid | ₹2,30,10,000 | ₹2,78,70,000 | ₹3,25,77,013 | ₹85,40,000 | ₹8,34,57,013 |
|   Related party out | ₹79,15,000 | ₹91,20,000 | ₹1,04,62,000 | ₹31,50,000 | ₹2,74,97,000 |
|   Interest paid | ₹19,64,880 | ₹30,92,410 | ₹26,89,130 | ₹6,88,240 | ₹77,46,420 |
|   Operating spend | ₹3,18,47,220 | ₹3,59,04,660 | ₹3,82,81,245 | ₹1,03,62,815 | ₹10,60,33,125 |
| Closing bank balance | ₹27,61,340 | ₹31,18,207 | ₹33,72,734 | ₹32,14,608 | ₹33,72,734 |
| Revenue (invoiced) | ₹3,46,20,415 | ₹3,75,62,415 | ₹4,01,48,760 | ₹1,08,46,290 | ₹11,23,31,590 |
| Operating spend | ₹3,18,47,220 | ₹3,59,04,660 | ₹3,82,81,245 | ₹1,03,62,815 | ₹10,60,33,125 |
| Interest | ₹19,64,880 | ₹30,92,410 | ₹26,89,130 | ₹6,88,240 | ₹77,46,420 |
| After-interest result | ₹8,08,315 | −₹14,34,655 | −₹8,21,615 | −₹2,04,765 | −₹14,47,955 |
| Operating margin (pre-interest) | ₹27,73,195 | ₹16,57,755 | ₹18,67,515 | ₹4,83,475 | ₹62,98,465 |
| Contribution | ₹1,26,15,883 | ₹1,25,78,078 | ₹1,39,78,766 | ₹36,68,906 | ₹3,91,72,727 |
| Net drawn − repaid | ₹55,80,000 | ₹70,80,000 | ₹1,06,12,987 | ₹26,60,000 | ₹2,32,72,987 |
| Related net (received − paid) | −₹7,95,000 | ₹7,40,000 | ₹22,78,000 | −₹3,70,000 | ₹22,23,000 |
| Trade cash landed − revenue gap | ₹50,36,890 | ₹60,28,478 | ₹1,18,14,845 | ₹22,43,361 | ₹2,28,80,213 |


## Ratios and counts

| Item | FY24 | FY25 | FY26 | Q1FY27 | 3-yr |
|---|---:|---:|---:|---:|---:|
| Contribution margin | 36.4% | 33.5% | 34.8% | 33.8% | 34.9% |
| Operating margin | 8.0% | 4.4% | 4.7% | 4.5% | 5.6% |
| After-interest margin | 2.3% | −3.8% | −2.0% | −1.9% | −1.3% |
| Raw material % of revenue | 43.0% | 45.9% | 43.7% | 46.5% | 44.2% |
| Trade cash landed % of revenue | 85.5% | 84.0% | 70.6% | 79.3% | 79.6% |
| Containers | 27 | 29 | 30 | 8 | 86 |
| Barrels (×80, A) | 2,160 | 2,320 | 2,400 | 640 | 6,880 |
| Revenue per barrel (A) | ₹16,028 | ₹16,191 | ₹16,729 | ₹16,947 | ₹16,327 |
| Top-3 customer share | 56.4% | 55.0% | 55.2% | 56.0% | 55.5% |
| Customers | 10 | 11 | 11 | 10 | 11 |
| Related verdict | Surplus sent to sister company | Funded by sister company | Funded by sister company | Surplus sent to sister company | Funded by sister company |
| Tag of revenue / money in | V / V | D / V | V / V | V / D | D / D |

## Loans by facility (net drawn − repaid is a movement, NOT a balance)

| Period | Facility | Drawn | Repaid | Net |
|---|---|---:|---:|---:|
| FY24 | Packing credit | ₹178.5 L | ₹143.0 L | +₹35.5 L |
| FY24 | Cash credit | ₹72.4 L | ₹56.9 L | +₹15.5 L |
| FY24 | Term loan | ₹35.0 L | ₹30.2 L | +₹4.8 L |
| FY25 | Packing credit | ₹243.0 L | ₹190.5 L | +₹52.5 L |
| FY25 | Cash credit | ₹81.5 L | ₹51.8 L | +₹29.7 L |
| FY25 | Term loan | ₹0.0 L | ₹36.4 L | −₹36.4 L |
| FY25 | Unsecured business loan | ₹25.0 L | ₹0.0 L | +₹25.0 L |
| FY26 | Packing credit | ₹276.5 L | ₹174.0 L | +₹102.5 L |
| FY26 | Cash credit | ₹103.4 L | ₹71.2 L | +₹32.2 L |
| FY26 | Term loan | ₹0.0 L | ₹52.8 L | −₹52.8 L |
| FY26 | Unsecured business loan | ₹52.0 L | ₹27.8 L | +₹24.2 L |
| Q1FY27 | Packing credit | ₹73.0 L | ₹54.7 L | +₹18.3 L |
| Q1FY27 | Cash credit | ₹27.0 L | ₹19.5 L | +₹7.5 L |
| Q1FY27 | Unsecured business loan | ₹12.0 L | ₹11.2 L | +₹0.8 L |

## FY26 sample set (ties to docs/20-ui-design.md section 4)

- ₹31,18,207 + ₹8,42,63,915 − ₹8,40,09,388 = ₹33,72,734 (printed closing).
- Money in = ₹431.9 L loans + ₹127.4 L related + ₹283.3 L trade. Money out = ₹352.7 L loans & financing (₹325.8 L principal + ₹26.9 L interest) + ₹104.6 L related + ₹382.8 L operating.
- Revenue ₹401.5 L − operating spend ₹382.8 L − interest ₹26.9 L = −₹8.2 L.
- Biggest payment: Term Loan A/c (TL-4471), ₹52,80,000 on 21 Jan 2026 (voucher Pmt-1187), the subject of fork F-11.

## Deliberate traps in the data (each one shows a lesson in the UI)

- **C-10 FAILS** (FY25 sales register): printed total ₹4,06,87,215 vs Σ rows ₹3,75,62,415, Δ −₹31,24,800. Cause: stray cell G51 inside `=SUM(G2:G51)`, same value as INV-25-029. FY25 revenue excludes it (tag D) until fork F-03 is answered.
- **C-23, C-24 MISSING** (Q1 FY27 bank book grand totals). Q1 money in/out are tagged D, not V.
- Owner's related-party rule = fork F-02 (answered): related net FY24 −₹8.0 L (surplus sent), FY25 +₹7.4 L, FY26 +₹22.8 L (funded by sister company).
- Interest fell FY25→FY26 (₹30.9 L → ₹26.9 L) while net drawn − repaid rose (+₹70.8 L → +₹106.1 L): cross-metric test X-07, so the metric is never called "debt".
- Blocking open forks: F-03, F-04, F-09, F-11. Answered: F-01, F-02, F-07, F-10, F-12.
- Audit has two REFUSED guard-rail rows (agent dismissing flag C-10; agent creating the "Unreconciled cut-off difference" line) plus refused Gmail send and refused deploy.

## Additions beyond CONTRACT.md (all optional for builders; nothing in the contract was renamed or removed)

- `fy[p]`: `short`, `from`, `to`, `monthsElapsed`, `byPurpose.{in,out}` (loans & financing groups principal + interest for the out table, with `share`), `receipts` (top 5), `individuals` (F-09 table), `tradeBreakdown.{customers,govt}`, `invoiceCount`, `salesRows`, `bankRecords`; customers have `country`; categories have `group` and `key`.
- Helpers: `getFy`, `loansNet`, `barrels`, `perBarrel`, `revenueVsCash`, `concentration`, `monthTable`, `bankDebits`, `controlTol`, `controlDelta`, `fmtNum`, `fmtSigned`, `fmtDate`, `stepper(engId)`, plus `PG.months`, `PG.ladderLabels`, `PG.tagLabel`, `PG.parserRules`.
- Collections: `PG.stages` (S0–S18), `PG.steps13` (stepper), `PG.operators`, `PG.moduleThreshold` (0.45), `PG.moduleOverrides`, `PG.hypotheses` (H1–H5, results computed), `PG.consistency` (X-07, X-06, X-01, X-02), `PG.factModel`, `PG.crossArtifact` (O7), `PG.solution` (client dashboard panel: bottom line, failures A–E, plan, scenario, verdict, only-if), `PG.accounts`, `PG.security`, `PG.connectorDeny`, `PG.routingRules`, `PG.stray`, `PG.typoRow`.
- Deviations, small and on purpose: `PG.facts[].id` is `FF-nn` (contract example `F-01` would collide with fork ids); routing `primary` is the model only and `effort` is separate (op-04, op-11 read them that way); `runsOn` also has `Local code (no model)` and `ChatGPT login (Codex CLI, synthetic data only)` for rows the contract's two values do not fit; forks add `isBlocking`, `evidence`, `pack`, `origin`, `answeredBy`, `answeredAt`, and always end with an "I’m not sure" option (`notSure: true`); engagements add `band`, `openForks`, `redteam`.
