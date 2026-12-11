# Dashboard templates: the shared contract (v1, binding for every agent)

Owner request, 2026-10-02 (full words in `build/CHANGE-SPEC-2026-10-02b.md`): solutions panel at the top; a **unique design per industry**; the dashboard is a **template that re-shapes itself to the question asked**, not one fixed dashboard; every dashboard ends with an **AI/software solution Tivor can build**, explained gently, with **interactive projections**.

This file defines **one spec format**. The same spec is drawn by:
- the HTML engine (`design/dashboards/assets/engine.js`);
- the Figma renderer (`design/figma/renderer.js`);
- in production, `apps/dashboard`.

That is the proof it is a template: same renderer, different spec.

---

## 1. The base frame (same on every dashboard, in this order)

| # | Block | Fixed? | What it shows |
|---|---|---|---|
| H | **Header** | fixed | Client name, industry glyph and label, period switch, trust label ("✓ Fully checked: two sources agree" etc.), V/D/A legend, "Data fingerprint", "Playbook (Word / PDF)" link |
| 1 | **Solutions panel** (always at the top) | fixed position, content per question | **Bottom line** (answer first, one sentence); **What went wrong** (2–4 items, each with its number); **The plan**: actions ordered strongest first, each with Owner · Target · By when · strength (●●● / ●●○ / ●○○) · **Why** · **Proof** (figure + where it came from, clickable); turnaround maths (tagged A); verdict and "only if" conditions. **No selling here.** At most one quiet text link at the bottom: "How to make these fixes stick ↓" |
| 1b | **Since last time** (re-check jobs only; change request 2026-11-22 A-11) | fixed position (directly under block 1), content per job | What changed since the last diagnosis: each key figure before and after, improved / worse / about the same / not comparable (reason); "Did the fix work?" with the fixed line "A projection is not a promise; this is a record, not a fee."; new problems; "How our last forecast did"; industry lines with source and "as of" ("Context, not a target."). Code's words only; what changed, never why. Spec key `since_last_time`; not drawn on a first job (build/09 §2.1, build/04 §19.2b) |
| 2 | **The question** band | fixed | "You asked: …", the one-sentence answer, and the issue tree as chips (each branch: Proved / Disproved / Can't tell from this data) |
| 3 | **Key numbers** | industry pack | The industry's signature KPI tiles (4–6). Each has a definition line and a V/D/A tag |
| 4 | **Money basics** strip | fixed, compact | Opening + money in − money out = closing, with "ties to printed closing ✓". Proves the numbers hold before any story |
| 5 | **Evidence** (the part that changes) | **question-driven** | The industry **hero** visual first, then the modules that answer each branch of the issue tree, in the spec's `order`. Each module: title, subtitle (exact series definitions), the chart, a one-line **finding**, **proof** items |
| 5b | **What's coming** (forecast) | fixed position, content per job | Forecasts worked out by code from the job's records, each with a range and its measured track record on the client's own past; up to 3 coming impacts with when / how likely / how big, and actions to take now (recommendations with proof). Labelled "Forecast"; never in blocks 1–4 or a headline; no selling. Owned by `build/15-FORECAST-TEAM.md` §3.1 and §8; the interactive mockup with the charts is `design/dashboards/forecast.html`. The shared engine draws the block from the spec's `forecast` object (§3): static, display strings only, no browser maths; `wholesale.js` carries sample data. |
| 6 | **Also worth your attention** | proactive | Up to 3 things the client did not ask about but should know (the radar), each with its number, why it matters, proof and a suggested next step |
| 7 | **Making the fixes stick** | fixed position (conclusion) | The Tivor software / AI / hardware solution story (§4), one tab per main problem, with the **interactive projection**. Each tab is labelled with a short problem phrase (`tab`), never the product name. Subtitle: "Why these problems keep coming back, and what would stop them. The plan above works without any of it." |
| 8 | **Data notes** | fixed | Numbered caveats, assumptions, "not an audit" |
| F | **Footer** | fixed | Data fingerprint, generated date, "not an audit". In `client` render mode the second line is the sign-off line (`signoff_line`, default "Every figure was checked against your records and signed off by a person at Tivor before delivery."); in `design_preview` it is the sample-data notice |

**Rules on every dashboard:**
- **Monochrome only:** black, white and greys; patterns instead of colours. Use `design/mockups-v3/assets/tokens.css` variables.
- **Plain words.** The banned-word list is `build/05-UI.md` §3.2, the only list. It includes the rows added after the owner's second request: radar, module, dashboard spec, registry, lever, guarantee (say "Also worth your attention", "section", "an assumption you can change"). `tools/validate.js` checks every string against it.
- **Every number** shows a V/D/A tag: V = verified to source, D = derived by code from verified numbers, A = assumption. Status is never shown by colour alone.
- **No dense tables** in the evidence area. At most one table per dashboard. The forecast tables of block 5b and the folded "How we tested this" table do not count toward it.
- **Forecasts only in block 5b**, never in blocks 1–4 or a headline (`tools/validate.js` checks the question, bottom line and verdict for the word).
- **Render modes (09 §7.9, E2E B1).** The engine has two modes, chosen by code from the job, never by the page or the AI: `client` for every job whose client is not synthetic, and `design_preview` only for design files and synthetic demo jobs. In `client` mode the engine never draws the preview bar, the sample-data notice, the "every figure is made up" footer, the edit toolbar or any layout label; the footer shows the data fingerprint and the sign-off line. In these design files `dashboard.html?mode=client` shows that view (test DTP-47); the default is `design_preview`.
- **Internal view (C7 #2).** The build cost, the running cost, payback and the 24-month money curve are internal: the builder's card and the sign-off list. `dashboard.html?view=internal` draws them; the client view (default) never does, and the spec served to a client omits `build.cost_low`, `cost_high`, `cost_display`, `running_monthly`, the `payback` output and `curve`.
- **Width.** Max content width 1200px on desktop (dashboards may be wider than the 960 console). At 390px wide there is no sideways scroll.
- **Sample data only** in mockups and Figma. **Never use Sri Durga's real figures.** You may copy the *structure* of the SDAE reference dashboard (`/Users/aswin/sdae finance/dashboard/Sri_Durga_Dashboard.html`), never its numbers or names.

---

## 2. Industry packs: what makes each one look different

Uniqueness comes from five things:
1. the **layout recipe**;
2. the **hero visual** type;
3. the **KPI set**;
4. the **vocabulary**, e.g. "covers", "drums", "jobs", "corridors";
5. the **motif**: a pattern style plus a simple line glyph in the header.

Colour stays the same: one token could later add an accent per industry if the owner wants.

| id | Label | Sample client (made up) | Layout | Hero type | Motif pattern | Glyph |
|---|---|---|---|---|---|---|
| `agro_exports` | Agro & food exports | Sample Exporter Pvt Ltd (IN, ₹) | classic | `timeline` (order → shipment → money received, per shipment) | diagonal hatch | ship / container |
| `textiles` | Textiles & apparel | Sample Textiles Pvt Ltd (IN, ₹) | story | `waterfall` (cost per piece bridge) | woven crosshatch | spool |
| `manufacturing` | Manufacturing & engineering | Sample Precision Parts Inc. (US, $) | cockpit | `bullet` (line utilisation and cost per unit vs target) | dense dots | gear |
| `wholesale` | Wholesale & distribution | Sample Distributors LLP (IN, ₹) | split | `quadrant` (customer margin vs cost-to-serve, with a diagonal break-even line) | horizontal lines | boxes |
| `restaurants` | Restaurants & food service | Harbor & Pine Provisions LLC (US, $) | cockpit | `heatmap` as a **calendar** (daily sales / prime cost) | sparse dots | fork & knife |
| `retail_ecom` | Retail & e-commerce | Sample Goods Co. (US, $) | board | `small_multiples` (sparkline per store / channel / category) | vertical lines | bag |
| `hospitality` | Hotels & hospitality | Sample Harbour Hotel (IN, ₹) | story | `flow` (gross bookings by channel → commissions → net) | wave lines | key / bed |
| `healthcare` | Clinics & healthcare practices | Sample Family Clinic PLLC (US, $) | split | `stacked_bar` (claims ageing by payer) | plus pattern | cross / stethoscope |
| `services` | Professional services & agencies | Copperleaf Sample Studio (US, $) | classic | `hbars` diverging (profit / loss per client or project) | checker | briefcase |
| `construction` | Construction & contracting | Sample Builders LLC (US, $) | board | `cards` (job cards: % complete vs % billed, over/under billing) | brick | helmet |
| `logistics` | Logistics & transport | Sample Freight Lines (IN, ₹) | cockpit | `scatter` (revenue per km vs cost per km per corridor / truck, break-even line) | dashes | truck |
| `saas` | SaaS & software | Sample Cloud Inc. (US, $) | split | `cohort` (retention triangle) | grid | cloud |
| `generic` | Any other business | Sample Company (IN or US) | classic | `ladder` (margin ladder) plus `bars` monthly | none | building |

### Layout recipes (how block 5 is arranged; blocks 1–4 and 6–8 are always full width)
- **classic:** hero full width, then a 2-column grid of modules.
- **cockpit:** hero 2/3 width on the left; a stack of 3–4 compact modules on the right (1/3); then a 2-column grid.
- **split:** two heroes side by side (the hero plus the second most important module), then a 3-column grid of compact modules.
- **story:** alternating rows. Finding text (big, plain) on one side, its chart on the other; the side alternates each row.
- **board:** a card grid (3 across on desktop) where every module is a same-height card; the hero spans 2 cards.

---

## 3. The spec file format

Each industry is one file, `design/dashboards/specs/<id>.js`. It must work from `file://`, so it is plain JS, not JSON fetched over the network:

```js
PGD.add({
  id: 'restaurants', label: 'Restaurants & food service',
  client: { name: 'Harbor & Pine Provisions LLC', country: 'US', currency: 'USD', locale: 'en-US' },
  period: { current: 'FY2025', options: ['FY2023', 'FY2024', 'FY2025', 'Q1 FY2026 (partial)', '3 years'] },
  trust: 'full' | 'single' | 'look',
  layout: 'cockpit', motif: { pattern: 'dots-sparse', glyph: 'fork-knife' },
  vocabulary: { unit: 'cover', units: 'covers' },        // free keys used in titles
  kpis: [ { id, label, value: '66.4%', tag: 'V'|'D'|'A', definition: 'Food and drink cost plus all staff pay and benefits ÷ net sales', delta: '+4.2 pts vs FY2024', metric: 'prime_cost_pct' } ],
  basics: { opening: '$214,600', money_in: '$5,136,900', money_out: '$5,268,350', closing: '$83,150', tag: 'V' },   // 214,600 + 5,136,900 − 5,268,350 = 83,150
  sections: {                       // the module POOL; questions pick from it
    s_prime: { type: 'line', title, subtitle, width: 'full'|'half'|'third', branch: 'b1', data: {…}, finding: 'one plain sentence', proof: [ { figure: '$1.21M', where: 'Bank statement (PDF) · page 14 · line 6' } ] },
    …
  },
  questions: [                      // 3 per industry: the template re-shapes per question
    { id: 'q1', question: 'Why is profit down when sales went up?', answer: 'one sentence',
      issue_tree: [ { id: 'b1', label: 'Food costs rose faster than menu prices', status: 'proved'|'disproved'|'cant_tell', figure: '+6.8 pts' } ],
      hero: 's_calendar', order: ['s_calendar', 's_prime', …],     // block 5 order
      kpis: ['prime_cost', …] /* optional subset */,
      solutions_panel: { bottom_line, what_went_wrong: [ { text, figure, tag } ],
        actions: [ { rank: 1, text, owner, target, by, strength: 'strong'|'moderate'|'weak', why, proof: [ { figure, where } ] } ],
        turnaround: 'text with tagged figures', verdict: 'text', only_if: ['…'] },
      radar: [ { headline, figure, why, proof: [ { figure, where } ], next } ],   // block 6, max 3
      solutions: ['sol_kitchen', 'sol_collections'] }                     // block 7 tabs, in order
  ],
  solutions: { sol_kitchen: { …see §4… } },
  forecast: {                       // block 5b What's coming (chapter 15 §8.9): display strings only; the browser computes nothing
    basis: 'From your bank, sales and purchase records to 31 Mar 2026. Tested on your own past; ranges are built from past misses.',
    series: [ { id: 'cash', title: 'Money available, by week', sub: '…', rows: [ { period: 'Week of 6 Apr', low: '₹39.8 L', middle: '₹44.3 L', high: '₹49.6 L', rough: false } ],
                track: 'Tested on your own past: one week ahead, the range held the real figure 38 times out of 46. …', how: 'folded table text' } ],
    impacts: [ { severity: 'Act soon', headline: '… (forecast).', when: ['May 2026', 'in the tests: Apr to Jun 2026'], likely: ['Likely', 'in 22 of 22 tests on your past records', 'note'],
                 big: ['₹6.8 L to ₹10.5 L', 'what the figure is'], why: '…', proof: [ ['52 days', 'D', 'where'] ], assume: ['A forecast, not a promise.'],
                 actions: [ { text, who, by, strength: 'moderate', effect, why, proof: [ [figure, tag, where] ], change, link } ], all: '…' } ],   // at most 3 impacts, 3 actions each
    cant: [ { what: 'Sales by product', reason: 'the invoices carry no product lines' } ],
    lastcheck: [ ['Sales, Oct 2025', 'forecast ₹454.2 L to ₹476.7 L · actual ₹462.2 L', '✓ inside'] ]
  },
  signoff_line: 'optional; the client-mode footer line',
  caveats: ['…'],
  research: { sources: [ { title, url } ] }    // where the industry KPIs and benchmarks came from
});
```

### Module types and their `data` shape (monochrome SVG; patterns, not colours)

| type | data |
|---|---|
| `kpi_row` | (uses `kpis`) |
| `equation` | `{terms:[{label, display, op:'+'|'−'|'='}], chip:'ties to printed closing ✓'}` |
| `bars` | `{labels:[…], series:[{name, values:[numbers], style:'solid'|'outline'|'hatched'}], unit:'$', stacked:false}` |
| `stacked_bar` | `{categories:[…], buckets:[…], values:[[…]], unit, total_label}` (e.g. ageing 0–30 / 31–60 / 61–90 / 90+) |
| `line` | `{labels, series:[{name, values, style:'solid'|'dashed'|'dotted'}], unit, target:{value, label}?}` |
| `area` | same as `line`, stacked areas with patterns |
| `waterfall` | `{steps:[{label, value, display, kind:'start'|'up'|'down'|'end'}], unit}`; ups and downs must add to the end |
| `hbars` | `{rows:[{label, value, display, note?}], unit, total?:{label, display}}`; negative values draw hatched to the left (diverging) |
| `heatmap` | `{rows:[…], cols:[…], values:[[…]], unit, scale_note, calendar?:true}`; greyscale intensity, darkest = highest. With `calendar:true`, render as a month calendar |
| `cohort` | `{cohorts:[labels], periods:[labels], values:[[…]] /* triangular; null past today */, unit:'%'}` |
| `quadrant` | `{x_label, y_label, x_split, y_split, quadrants:['…','…','…','…'] /* TL,TR,BL,BR */, points:[{label, x, y, size?}], line?:{label, below_label, from:[x,y], to:[x,y]}}`; with `line`, a diagonal break-even line is drawn and points below it are marked ▼ |
| `scatter` | `{x_label, y_label, points:[{label, x, y}], line:{label:'Break-even', from:[x,y], to:[x,y]}}` |
| `bullet` | `{rows:[{label, actual, target, max, display, target_display}]}` |
| `timeline` | `{axis:[labels], items:[{label, segments:[{from, to, label, style:'solid'|'hatched'|'outline'}], note?}]}` (from/to are axis indices; fractions allowed) |
| `flow` | `{sources:[{label, value, display}], middle:{label, display}?, sinks:[{label, value, display, kind:'keep'|'lose'}]}` (simplified Sankey; widths ∝ value) |
| `small_multiples` | `{items:[{label, values:[…], display, delta, flag?:'▲'|'▼'}], unit}` (6–12 sparklines in a grid) |
| `cards` | `{items:[{title, lines:[{label, display}], progress:{a:{label, pct}, b:{label, pct}}, flag:{icon:'!'|'✓', text}}]}` |
| `funnel` | `{stages:[{label, value, display}]}` |
| `ladder` | `{rows:[{label, display, pct, per_unit?, negative?:bool}]}` (margin ladder, to-scale bars) |
| `table` | `{columns:[…], rows:[[…]], total:[…]?}`, max 8 rows |
| `finding` | `{headline, body}` (text-only module) |

All numbers in `values` are plain numbers for drawing; every printed figure comes as a ready string (`display`), because in production code formats every number and the browser never formats. **Internal consistency is required:** parts add to totals, waterfalls add up, ageing buckets add to the total, the money basics equation holds.

---

## 4. "Making the fixes stick": the solution story (block 7; also playbook section 12)

**Never abrupt.** The client must understand *why* before they see *what we sell*. The block 7 tabs name the **problem** (`tab`, for example "Food cost seen too late"); the solution's name first appears in part 4. Fixed order:

1. **Why this keeps happening:** the root cause, framed as a process or visibility gap, e.g. "Nobody sees the food-cost number until the month closes". Give one proof figure. Never names or hints at software.
2. **What waiting costs:** the problem's measured **yearly cost** carried 12 months forward at the current rate (figure tagged D), with its basis in one line. When the problem is cash held up (customers paying late, too much stock), the figure is the **interest on the excess**, not the cash itself; the cash is named in the text.
3. **What you can do without any software:** 2–3 manual steps (honest; the plan works without us).
4. **How software and AI would handle it:**
   - the solution name, written for a business owner;
   - "kinds" badges: Software · AI assistant · Automation · Sensor / hardware · Connection to your systems;
   - 3–5 "what it does" bullets;
   - a **Before → After** pair ("Before: the chef finds out at month end. After: a 7 a.m. message says yesterday's food cost was 34.1%, 3 points high, and why");
   - the **recommendation with proof** (CHANGE-SPEC D): Why and Proof are part 1; here code shows **how strong the case is** (`strength`: ●●● strong / ●●○ moderate / ●○○ weak, judged by the quality of the outside evidence) and **what would change our mind** (`change_mind`).
5. **See the difference for your business:** the interactive projection (below).
6. **We can build this:** "Confirmed by Tivor engineering on ‹date›" (`status: 'confirmed'`; the only other build-check answer is "Not now", C7 #7); weeks to go live; what's included. **No build price, running cost or payback is shown to the client** (C7 #2): the line reads "Tivor engineering has checked this and can build it. The price comes with your quote." Tivor supplies and fits any hardware itself; there is no partner status, `partner` or `partner_note`. If engineering has not confirmed it, the whole solution is **not shown to the client**.
7. **A fair note:** "Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You're free to use any provider." Where hardware is involved the first sentence may say what Tivor supplies and fits, e.g. "Tivor builds this and supplies and fits the waste scales." No commercial terms (C7 #3).
8. **Next step:** one button, **"Request a quote"** (C7 #4). One click sends Tivor a quote request that identifies the client and this solution; the client types nothing. It goes to the Opportunities board and info@tivor.us. Fallback text under the button: "or email info@tivor.us". No owner-set link.

**A tab only for a problem the question raised.** Each solution on a question must answer a proved branch or a "what went wrong" item of that question. If none fits, block 7 says the plan stands on its own.

### Solution object
```js
sol_kitchen: {
  problem: 'Food and drink cost rose 2.7 points and nobody sees it until the books close',
  tab: 'Food cost seen too late',                     // block 7 tab: the problem, never the product (40 characters at most)
  name: 'Daily kitchen cost tracker', kinds: ['software', 'ai_assistant', 'connection', 'sensor'],
  why_it_keeps_happening: { text, proof: [ { figure, where } ] },
  cost_of_waiting: { text, figure: '$131,220', tag: 'D', basis: '2.7 points × FY2025 net sales of $4,860,000' },
  without_software: ['…', '…'],
  what_it_does: ['…', '…', '…'], before: '…', after: '…',
  strength: 'moderate',                               // strong | moderate | weak
  change_mind: 'If the daily numbers show food cost is high because menu prices are old, the tracker would save less. Then re-pricing dishes matters more.',
  projection: {
    baseline: { food_cost: { label: 'Food and drink cost (FY2025)', value: 1647540, display: '$1,647,540', tag: 'D' }, … },
    levers: [ { id: 'effect', label: 'Cut in food and drink spend', min: 1, max: 6, step: 0.5, default: 3, unit: '%',
                source: 'Published range 2–6% (Leanpath) and 2–8% (Winnow), both the companies\' own figures; 1% is our cautious floor' },
              { id: 'adoption', label: 'Share of kitchens using it', min: 40, max: 100, step: 10, default: 80, unit: '%' },
              { id: 'months', label: 'Months to go live', min: 2, max: 6, step: 1, default: 3, unit: 'months' } ],   // from the build weeks, see below
    scenarios: { cautious: { effect: 1.5, adoption: 60, months: 4 }, expected: { effect: 3, adoption: 80, months: 3 }, ambitious: { effect: 5, adoption: 100, months: 2 } },
    outputs: [   // formulas use b.<baseline id>, l.<lever id>, o.<earlier output id>, build.<field>; + − * / ( ) min max round
      { id: 'problem', label: 'Food and drink cost as % of sales', before: 'b.food_pct', after: 'b.food_pct*(1 - l.effect/100*l.adoption/100)', format: 'pct1' },
      { id: 'gain', label: 'Extra profit per year', formula: 'b.food_cost*l.effect/100*l.adoption/100', format: 'money' },
      { id: 'revenue', label: 'Revenue effect per year', formula: '0', format: 'money', note: 'say why when it is zero' },
      { id: 'hours', label: 'Staff hours freed per month', formula: '…', format: 'hours' },
      { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
      { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months' } ],   // INTERNAL only (C7 #2): never drawn for the client
    curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly', ramp_months: 3 },   // INTERNAL only (C7 #2)
    assumptions: [ { text: 'Food and drink spend falls 1–6%', source: 'cite' } ],
    note: 'Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed. Move the sliders to test your own view.'
  },
  build: { status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '1 Oct 2026',
           cost_low: 24000, cost_high: 36000, cost_display: '$24,000–$36,000', running_monthly: 450,   // internal fields: builder card and sign-off only; stripped from the client's spec
           weeks: '6–10 weeks', includes: ['Waste scale at each dish pit, supplied and fitted by Tivor', '…'] },
  fair_note: 'Tivor builds this and supplies and fits the waste scales. The plan above works …'
  // next step: the fixed one-click "Request a quote" button; no cta text or link in the spec
}
```

**Formats:** `money` (client currency, locale grouping, so ₹ uses lakh grouping), `pct1`, `hours`, `people1`, `months`, `number`. Projection maths runs in the browser with a small safe expression evaluator: **no `eval`, no `Function`**. Sliders cannot go outside min–max.

**What the client sees of the projection (C7 #2):** the problem before → after, extra profit per year, the revenue effect, staff hours freed and the full-time-people equivalent, the three scenario buttons, the sliders, the verified numbers used and the assumptions. **Payback and the 24-month curve are drawn only in the internal view** (`?view=internal`; the builder's card and the sign-off list), because both depend on the build cost. `tools/validate.js` still checks payback against the curve in every scenario.

**Months to go live** (10-TIVOR-SOLUTIONS §5.6): months = ceiling(weeks × 12 ÷ 52) for the builder's low and high weeks. Slider from the low months to min(high months + 3, 12); Ambitious = low months, Expected = high months, Cautious = min(high months + 1, 12). The slider never goes faster than the quickest build. Example: 6–10 weeks → 2 to 3 months → slider 2–6, presets 4 / 3 / 2.

**Gains never exceed the measured problem.** When a lever range could push the gain past the problem's measured yearly cost, the formula caps it with `min(…, b.<measured cost>)` and the source says "capped by your own numbers". Freed staff hours are never turned into money.

**The curve (internal view only):**
- **Build cost** is spent at month 0. The chart shades the low–high range as a band.
- **Nothing is gained while it is built:** months 1 to go-live have no benefit and no running cost.
- **After go-live the benefit builds up** over `ramp_months` (default 3): one third, two thirds, then the full monthly gain. The running cost applies from the first month live.
- **Draw:** the cumulative net line over 24 months, with the break-even month marked.
- **Payback** = go-live months + (mid build cost + one month's gain) ÷ (monthly gain − running cost). Rounded up, it equals the curve's break-even month (checked by `tools/validate.js` in every scenario).

**Honesty rules:**
- Baseline figures carry V/D tags. Every lever carries A plus a source.
- The note line is always visible.
- Three scenario buttons sit above the sliders: **Cautious / Expected / Ambitious**. Expected is selected by default.
- Staff impact is shown as "hours freed" plus "= N full-time people", with "Redeploy or reduce: your choice". It never says "fire".

---

## 5. Check before you hand in (each agent)
- Every spec loads with no console errors.
- Every question renders.
- Every module type used is in the table above.
- Totals add up.
- Solutions panel actions are ordered strongest first.
- Each solution follows the 8-part order, has a `tab` (problem phrase), `strength` and `change_mind`, and a `build` block with status `confirmed` (the only status shown; no `partner` key anywhere, C7 #7). Hardware lines say "supplied and fitted by Tivor".
- Nothing a client sees names a build price, a running cost or payback; the next step is the one-click "Request a quote" button (C7 #2, #4).
- Block 5b: if the spec has `forecast`, every figure in it is a display string, at most 3 impacts with at most 3 actions each, and the word "forecast" appears nowhere in blocks 1–4.
- Go-live months follow the build weeks (never faster than the quickest build); payback matches the curve; no benefit before go-live.
- What waiting costs is a yearly cost (interest on cash held up, not the cash), and no gain exceeds the measured problem.
- No banned words.
- No real Sri Durga figures.
