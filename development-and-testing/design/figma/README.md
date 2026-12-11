# Tivor Figma renderer: how to draw a dashboard spec in Figma

One spec format (`design/dashboards/SPEC.md` §3), one renderer, any industry. `renderer.js` draws a full dashboard frame in the fixed SPEC §1 order, using the components on page **"05 Dashboard kit"** of the handoff file `arPaClZgfb3rBBHSXCLGs3`.

Order of the frame: H Header · 1 Solutions panel (always at the top) · 2 Your question · 3 Key numbers · 4 Money basics · 5 Evidence (hero first, laid out by the pack's layout recipe) · 6 Also worth your attention · 7 Making the fixes stick (always the conclusion) · 8 Data notes · F Footer.

## Files

| File | What it is |
|---|---|
| `renderer.js` | Plain Figma plugin JavaScript. Defines `renderDashboard(spec, opts)`. Size: about **32,400 characters** after the 2 Oct render-agent fixes (over the 24,000 target; see "Size budget"). |
| `spec-for-figma.js` | Node helper. Prints a compact copy of one spec, trimmed to one question, ready to paste. |
| `test-spec.js` | Made-up test spec that uses all 21 module types (q1 = 8 types, q2 = 8, q3 = 5). |
| `README.md` | This file. |

## Size budget (read this first)

`use_figma` takes at most **50,000 characters** of code; aim for **under 45,000**.

- `renderer.js` is about 32,400 characters (2 Oct 2026, after the render-agent fixes), so the spec you paste must stay under about **12,500** characters. If the trimmed spec is bigger, store it first in a hidden text layer in a separate call (or two), then render in a third call that reads it back.
- A full industry spec (up to about 20,000 characters, three questions) is usually too big. Render **one question per call**, using the trimmed copy from `spec-for-figma.js`. In our test, trimmed copies were 15,719, 10,201 and 7,931 characters.

```bash
# from /Users/aswin/TIVOR (node only, nothing to install)
node design/figma/spec-for-figma.js design/dashboards/specs/restaurants.js 0 > /tmp/restaurants-q0.txt   # question 1
node design/figma/spec-for-figma.js design/dashboards/specs/restaurants.js 1 > /tmp/restaurants-q1.txt   # question 2
node design/figma/spec-for-figma.js design/dashboards/specs/restaurants.js 2 > /tmp/restaurants-q2.txt   # question 3
```

Each output is one line: `SPECS.push({...});`. The size is printed to stderr. The trimmed copy keeps only the chosen question, at index 0, so **always render it with `q: 0`**. The frame name still shows the original question id (q1, q2 or q3). Add `--full` to keep everything, for small specs only.

## Exactly how to call it (one `use_figma` call per question)

1. **Read the skill first:** `get_figma_skill` with `skill://figma/figma-use/SKILL.md`. Pass `skillNames: "figma-use"` on the call.
2. **Build the code string in this order.** Use no other top-level names; `renderer.js` keeps its helpers inside a closure.

```js
// (a) paste the whole of design/figma/renderer.js here

// (b) the spec holder
const SPECS = []; const PGD = { add: s => SPECS.push(s) };

// (c) paste the trimmed spec line here: SPECS.push({...});
//     or, if it fits, the whole spec file: PGD.add({...});

// (d) work out y (stack the questions of one industry under each other, 300 px apart) and render
const PAGE = '06 Industry dashboards', COL = 4;               // column index, see the table below
const pg = figma.root.children.find(p => p.name === PAGE); await pg.loadAsync();
const mine = pg.children.filter(n => n.name.startsWith(SPECS[0].id + ' · ') && n.x === COL * 1640);
const y = mine.length ? Math.max(...mine.map(n => n.y + n.height)) + 300 : 0;
const r = await renderDashboard(SPECS[0], { pageName: PAGE, x: COL * 1640, y, q: 0, width: 1440 });
return r;   // { id, width, height }
```

3. **Run it three times per industry** (trimmed q0, q1, q2). Each call finds the bottom of the frames already in its column and adds 300 px, so question 1 sits at `y = 0`, question 2 at 300 px below it, and so on.
4. **If the whole spec fits** (renderer + spec under 45,000 characters), you can paste the spec file once and render all three in one call: `q: 0`, then `q: 1` at `y = h0 + 300`, then `q: 2` at `y = h0 + 300 + h1 + 300`, using the returned heights.

### Positions on page "06 Industry dashboards"

Column `c` sits at `x = c × 1640`. Questions start at `y = 0` and stack downwards with 300 px gaps.

| c | id | c | id | c | id |
|---|---|---|---|---|---|
| 0 | `agro_exports` | 5 | `retail_ecom` | 10 | `logistics` |
| 1 | `textiles` | 6 | `hospitality` | 11 | `saas` |
| 2 | `manufacturing` | 7 | `healthcare` | 12 | `generic` |
| 3 | `wholesale` | 8 | `services` | | |
| 4 | `restaurants` | 9 | `construction` | | |

The **"Template anatomy"** frame sits at `x = -1900, y = 0` (width 1800). Leave it alone.

**Column label frame:** put one above each column at `y = -220` (1440 × about 180). Run this once per industry, in the same call as the first question or on its own after `renderer.js`:

```js
await renderDashboard.init();   // loads the fonts and the kit
const lab = figma.createAutoLayout('VERTICAL'); lab.name = 'Column · ' + SPECS[0].id;
lab.itemSpacing = 6; lab.paddingTop = lab.paddingBottom = 20; lab.paddingLeft = lab.paddingRight = 24;
lab.fills = [{ type: 'SOLID', color: { r: 1, g: 1, b: 1 } }]; lab.strokes = [{ type: 'SOLID', color: { r: .09, g: .09, b: .09 } }]; lab.cornerRadius = 12;
lab.resize(1440, 10); lab.layoutSizingHorizontal = 'FIXED'; lab.layoutSizingVertical = 'HUG';
for (const [s, z, st] of [[SPECS[0].label, 28, 'Semi Bold'], [SPECS[0].id + ' · ' + SPECS[0].client.name + ' (sample) · layout: ' + SPECS[0].layout, 16, 'Regular'], ['Three questions below, stacked. Same renderer, same spec format.', 14, 'Regular']]) {
  const t = figma.createText(); t.fontName = { family: 'Inter', style: st }; t.fontSize = z; t.characters = s; lab.appendChild(t); t.textAutoResize = 'HEIGHT'; t.layoutSizingHorizontal = 'FILL';
}
lab.x = COL * 1640; lab.y = -220;   // set COL as above; the page must be "06 Industry dashboards" (renderDashboard switches to it)
```

## Options

| Option | Default | Meaning |
|---|---|---|
| `pageName` | current page | The page to draw on. The renderer switches to it once. |
| `x`, `y` | 0, 0 | Top-left of the frame. |
| `q` | 0 | Question index in `spec.questions`. Use 0 with trimmed specs. |
| `width` | 1440 | Frame width. The content is always 1200 wide, centred. |
| `layout` | `spec.layout` | Override the layout recipe, for testing only: `classic`, `cockpit`, `split`, `story`, `board`. |
| `fingerprint`, `generated` | sample text, `2 Oct 2026` | Footer and header text. |

## Fonts

`renderDashboard` calls `init()`, which loads Inter (Regular, Medium, Semi Bold, Semi Bold Italic) and IBM Plex Mono (Regular, Medium, Medium Italic). It also reads the colour variables (collection "Tivor tokens") and the kit components.

To add your own text in the same call, run `await renderDashboard.init()` first, or call `figma.loadFontAsync` for each font you use. Numbers use IBM Plex Mono; text uses Inter.

## What the renderer does with each spec field

- **Header:** an instance of "Dashboard header".
  - The glyph and the motif band come from the kit, by **industry id** (variants `Motif=…, Industry=…` and `Glyph=…, Industry=…`). `spec.motif` is used only when the id is not one of the 13 packs.
  - `trust` must be `full`, `single` or `look`. `period.options` become the period switch, with `period.current` selected.
- **Solutions panel:** one instance.
  - `what_went_wrong` items become "Wrong item" instances in slot `Wrong`.
  - `actions` become "Action row" instances in slot `Plan`. They are **re-sorted strongest first** (strong, moderate, weak, then rank) and renumbered.
  - Proof chips go into each row's `Proof` slot. Turnaround carries an A tag.
- **Question band:** the issue tree becomes Issue chips. `status` is one of `proved`, `disproved` or `cant_tell`.
- **Key numbers:** `spec.kpis`. If `question.kpis` lists ids or metric names, only those are shown.
- **Money basics:** `spec.basics` (opening + money in − money out = closing), each with `basics.tag`, plus the ties chip.
- **Evidence:**
  - The hero comes first, then `question.order`. Sections with `width: 'full'` take a full row.
  - Recipes: `classic` (hero full width, then 2 columns); `cockpit` (hero 792 + a stack of 3 at 384, then 2 columns); `split` (two 588 heroes, then 3 columns); `story` (text column 384 + chart 792, alternating sides); `board` (hero 792 + one card at 384, then 3 columns).
  - Cards in a row get the same height.
- **Modules:** all 21 types of SPEC §3 are drawn. See "Chart primitives" on page 05.
  - `funnel` and `ladder` reuse the bar drawing; `cohort` reuses the heatmap; `stacked_bar` is drawn as stacked columns.
  - In `equation`, `op` is the sign **in front of** a term ('+', '−', '='). The old "sign after the term" form is also accepted when the first term has an op and the last has none.
- **Radar:** at most 3 "Radar item" instances.
- **Making the fixes stick:** one "Solution story" instance.
  - Only solutions whose `build.status` is `confirmed` or `partner` are shown; one tab each. The first solution's story is drawn.
  - The projection uses the **Expected** scenario (lever values clamped to min–max). It is worked out by a small safe evaluator: numbers, `b.` `l.` `o.` `build.` names, `+ − * / ( )`, `min max round abs`. There is no `eval` and no `Function`.
  - Output formats: `money` (lakh grouping for INR), `pct1`, `hours`, `people1`, `months`, `number`.
  - The 24-month curve has the build cost spent at month 0, a ramp to full gain by go-live, and running cost from go-live. It shows a low–high band and the payback month.
  - If no solution is confirmed, a plain line says so.
- **Data notes:** `spec.caveats`, numbered. "This is not an audit." is added if it is missing.
- **Footer:** the fingerprint and the generated date.

## Errors you may see

- `Page "05 Dashboard kit" is missing or incomplete`: you are in the wrong file, or the kit page was renamed or changed.
- `Bad formula: …` or `Unknown name in formula: …`: a projection formula uses something outside the allowed set, or a missing baseline, lever or output id. Fix the spec.
- A small grey chip "Unknown module type: X" in a card: the spec used a type that is not in SPEC §3.
- `Spec … has no question N`: with trimmed specs, use `q: 0`.

## Known limits (honest list)

- **Size:** the renderer was 27,577 characters at first and is about 32,400 after the render-agent fixes, not under 24,000. Moving layout into kit components (slots) and merging chart code took it down from 41,000; going further would cost features. Use `spec-for-figma.js`.
- **Slider knobs** use the kit's "Lever slider" variants, `Position = 0…100` in steps of 10. The knob snaps to the nearest step; the value text is exact.
- **The Figma frame is static.** Only the Expected scenario is drawn. The other scenarios and the sliders work in the HTML engine.
- **Long labels in narrow cards** (third width, 384) can crowd: point labels on the scatter, segment labels on the timeline. Keep labels short.
- **Text styles:** text inside kit instances uses the file's text styles. Text the renderer draws itself (chart labels, headings) uses the same fonts and sizes but is not linked to a style.
- **Slots:** the renderer relies on Figma slots inside the kit components (`Periods`, `Issues`, `Wrong`, `Plan`, `Proof`, `Tabs`, `Why proof`, `Kinds`, `Projection`, `Levers`, `Outputs`, `Curve`, `Assumptions`). Do not detach or rename them.
- **Words:** SPEC §2 suggests "lanes" as logistics vocabulary, but "lane" is on the banned-word list (05-UI §3.2), and so is "route". Spec authors should say "delivery areas" or "trips" instead.

## How this was tested

- `test-spec.js` was rendered on page 06 at `x = -1900, y = 3000` (classic layout, question 1). That render then became the "Template anatomy" frame at `x = -1900, y = 0`.
- Questions 2 and 3 were rendered with `layout: 'cockpit'`, `'story'`, `'split'` and `'board'` on page 05 to check all five recipes, then deleted.
- Formulas and formats were checked in node against hand sums:
  - margin 31.5% → 32.9%;
  - ₹6,48,000 a year;
  - payback 11.4 months after go-live;
  - curve break-even in month 12;
  - ₹48,00,000 with lakh grouping.
- The evaluator rejects `b.__proto__`, `constructor`, `alert(1)`, `2^3` and `b.sales; …`.

## Changes

- **2 Oct 2026, render agent (services, construction, logistics, saas, generic).** Fixes in `renderer.js`, all backward-compatible (same function names, same options, same output shape; `XL` gained an optional last argument):
  1. **Payback curve width.** The "Curve" slot in the kit is 742 wide with 16 px padding, so the 744-wide chart was clipped on the right (the "Expected" label was cut off). The chart is now drawn at the slot's inner width (710), never wider than 744.
  2. **Heatmap legend.** When the last row label wraps to two lines (for example "Project management (4)"), the "Low · High" legend overlapped it by 2 px. The legend now sits below the lowest label or cell.
  3. **Long proof chips.** A "Proof chip" whose "where" text is longer than its card used to run past the card (and sometimes past the frame). The chip now gets a fixed width that fits beside the word "Proof", and its text wraps.
  4. **Bars and stacked bars.** The note under the chart (for example "Total owed: …") now sits below the bar labels, so a two-line label no longer touches it.
  5. **Timeline.** A row's note now sits under its label even when the label wraps to two lines.
  6. **Bullet.** The target text sits 2 px lower so it no longer touches the value above it.
  7. **Axis tick labels with long units.** When a tick label with its unit is longer than 8 characters (for example "20 ₹ per loaded km"), the unit is dropped from the tick ("20"); the unit is already in the subtitle. Before, these labels ran up to 30 px past the card.
  8. **Line chart target label.** A target label wider than the plot (for example "ABC survey, contractors under $30M: 7.15 months (Aug 2025)") now wraps inside the plot and sits just above the target line, instead of running past the card and over the series end label.
  9. **Bullet rows grow.** A row now grows when its label or value wraps (for example "20-tonne, 2020–23 (8 trucks)" in a 384 card); the value is limited to 120 px wide and the target text sits under it. Rows with one-line labels keep the old 48 px height.
  10. **Timeline rows grow, labels never collide.** Segment labels keep their natural width (moved left or wrapped only at the chart edge). A label that would touch another label in the same row drops to the next free line, and the row grows to fit. One-line rows keep the old 48 / 60 px height.
  11. **Scatter.** The x-axis numbers moved 4 px down so the first one no longer touches the lowest y-axis number. A line label that would start left of the chart (for example a vertical "Agreed credit: 45 days" line near the left edge) is placed to the right of its line.
  12. **Line and area x labels.** `XL` takes an optional minimum width per label; line and area charts pass the widest label, so long labels such as "Q4 FY2025" skip every other point instead of wrapping into each other.
  13. **Heatmap and cohort rows grow** when a row label wraps (for example "Q2 FY2024" in a third-width card), instead of overlapping the next row by 3 px.
  14. **Horizontal bars with only negative values** (for example "Where the margin went") put each figure right of the zero line. Before, the figure sat on top of the row label.
  15. **Before / After box.** A spec text that already starts with "Before:" or "After:" no longer shows the word twice; the prefix is dropped and the next letter is capitalised.
  - Tried and dropped: wrapping the "Figure" text inside a Proof chip at a fixed width. Figma snaps text inside an instance back to the component's width (47 px), so that made 5-line figures. The agro render agent's fix (Figure and Where share the width) is the one in the file.
  - How these five columns were rendered: the renderer source was kept in a temporary text layer and loaded with `(0,eval)` in each call, so each call carried only the trimmed spec (about 17,000 to 22,000 characters). The renderer itself still has no `eval`. The temporary layer was deleted afterwards.

- **2 Oct 2026, render agent (restaurants, retail_ecom, hospitality, healthcare).** Fixes in `renderer.js`, all backward-compatible (same function names, options and return shape; only how some charts are laid out changes):
  1. **Cockpit layout.** The side stack takes the compact modules (width not `full` or `half`), in question order; if none are compact it falls back to the first three, as before. When the stack is more than 200 px taller than the hero, the next modules go under the hero (at 792) instead of stretching the hero card with empty space. The row holds a "Main column" and a "Side stack" frame. (Fix 3 of the agro agent extends this to `full` modules.)
  2. **Waterfall drawn sideways** (one step per row: label · bar · figure) when the card is under 560 wide, or when any step figure does not fit its column (for example "−₹27,42,130" in a 10-step bridge at 752 wide, which used to break as "−₹27,42, 130"). Waterfalls whose figures fit are unchanged.
  3. **Bar legends wrap** inside the chart width (a 4-bucket stacked bar in a 384 card ran past the card); the legend's real height is reserved above the bars.
  4. **Line charts:** the end labels of series that finish close together (for example FY2025 and FY2024) no longer sit on top of each other.
  5. **Horizontal bars, ladder, funnel:** all rows share one height that fits the tallest wrapped label and its note (32, or 44 with a note, when every label fits on one line), and the note always sits under the label.
  6. **Scatter and quadrant point labels** try 8 spots around the dot (right, left, above, below, then the four diagonals) and take the first that hits no other label, dot or corner label; if none is clear, the spot with the least overlap.
  7. **Quadrant corner labels** ("Rarely sold, low profit" and so on) that sit on a dot or a point label move: first along their edge towards the centre line, then just inside the centre line, then wrapped to two lines. The first clear spot wins.
  8. **Flow:** labels wrap inside their side of the chart instead of running past the card; the figure sits under the wrapped label.
  9. **Heatmap:** cells show the unit only for %, $ and ₹ (for example "48" rather than "48 covers"); the unit is in the title and scale note. Axis and cell money between 1,000 and 9,999 prints with a comma ("$9,130"). The "Low … High · scale note" legend wraps inside the chart width (it ran past a 384 card).
  10. **Stacked bars in narrow cards** (under 560 wide) whose category names do not fit their column (for example "Medicare Advantage plans" in a 384 card, which broke as "Medic are") are drawn as horizontal stacked bars: legend on top, one row per category, the row total at the end of each bar, the note below. Stacked bars whose names fit are unchanged.
  - Checked on page 06 (columns 4 to 7, 12 frames): no text past its card, no overlapping chart labels, no label on a dot, no "undefined" or "NaN", no missing fonts. Five screenshots were looked at (restaurants q1, retail_ecom q2, hospitality q1 and healthcare q3 evidence, healthcare q3 again after the fixes).
  - Not changed, on purpose: a grid row that is not full (for example one half-width card left over at the end) keeps its empty space, as the 2- and 3-column grids in SPEC §2 do.

- **2 Oct 2026, render agent (agro_exports, textiles, manufacturing, wholesale).** Four fixes in `renderer.js`, backward-compatible (same names, options and return shape):
  1. **Axis labels at the chart edge.** In area charts (which have almost no right margin) the last month label ("Mar") ran about 22 px past the chart and 2 px past its card. An x-axis label whose box would cross the chart edge is now drawn at its own text width and placed against that edge, so it neither leaves the chart nor overlaps the next label's box. Labels that fit are unchanged.
  2. **Proof chips with a long figure** (follow-up to fix 3 of the services agent and the narrow-figure change). Resizing a text box inside a "Proof chip" instance does not stick: Figma snaps it back to the component's width (47 px for "Figure"), so a long figure such as "2,053 evening vs 1,475 day stop hours" became a 9-line column and the "Where" text could shrink to 1 px (a 384 card grew to 1,448 px). Tested on page 06. Now, when the figure takes more than 45% of the chip, both "Figure" and "Where" are set to fill the chip and wrap, so each gets half the width. Short figures are unchanged (only "Where" fills).
  3. **Cockpit: tall side stack.** The rule that moves modules under the hero when the side stack is more than 200 px taller now also moves a `full` module (drawn at 792 wide). Before, it stopped at the first `full` module, which left up to 2,400 px of empty space under the hero (manufacturing q2 and q3).
  4. **Bars with long category names in a narrow card.** A single-series bar chart whose category words do not fit under their bars (for example 8 customer types in a third-width card: "Whol-esal-ers", "Super-mark-ets") is now drawn as horizontal bars, one row per category with its value, like the stacked-bar change above. Stacked and multi-series bars are unchanged.


### 2 Oct 2026, verifier fixes (block 7, curve, quadrant)
- **Curve rule:** nothing is gained during the build (months 1 to go-live); after go-live the gain builds up over `curve.ramp_months` (default 3) and the running cost applies. `PJ` matches `design/dashboards/assets/projection.js` for all 31 sample solutions (checked in node, Expected view, every month).
- **Block 7 tabs** show `solution.tab` (the problem), never the product name. The kit component "Solution story" on page 05 has a new text property **Recommendation** under Before/After ("How strong the case is … What would change our mind …"), and the subtitle now reads "Why these problems keep coming back, and what would stop them. The plan above works without any of it."
- **Partner builds (withdrawn by owner decision C7 #7, 2026-10-02):** there is no partner build any more; the badge says "Confirmed by Tivor engineering on ‹date›" only, and hardware lines read "supplied and fitted by Tivor". The build estimate and running cost are internal (builder card and sign-off; C7 #2): the client-facing frames on page 06 must not show them, and part 8 is the one-click "Request a quote" button with the line "or email info@tivor.us" (C7 #4). The 39 block 7 frames on page 06 were drawn before this decision and still need a redraw (Figma QA, open).
- **Quadrant charts** draw `data.line` (a break-even diagonal, clipped to the plot) and prefix points below it with ▼.
- `renderDashboard.FIX` and `renderDashboard.CD` are exported so block 7 or one evidence card can be redrawn in place. All 39 block 7s on page 06 and 7 evidence cards were redrawn this way on 2 Oct 2026.
