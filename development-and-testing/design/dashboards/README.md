# Tivor dashboard templates

One engine draws every industry dashboard from one spec file. The contract is `SPEC.md` (base frame, industry packs, spec format, module types, the "Making the fixes stick" story). This folder holds the interactive HTML version.

## Open it

Everything works from `file://`, with no server.

- `index.html`: gallery of the 13 industries (glyph, layout, main chart, pattern, the 3 questions as links), plus "How the template works".
- `dashboard.html?i=<id>&q=<n>`: one dashboard.
  - `q` is the **0-based** question index. A question id such as `q2` also works.
  - With no `i`, the page shows the first industry spec that loaded.
- `dashboard.html?i=_dev_sample`: the developer check page, which uses every module type. It is left out of the gallery.

### Address options

| Option | What it does |
|---|---|
| `edit=1` | Edit preview, used later by the dashboard editor (see below) |
| `layout=classic\|cockpit\|split\|story\|board` | Overrides the industry layout, for testing only |
| `theme=dark\|light` | Forces a theme. Otherwise the page follows the device |
| `o=a.b.c` and `t-<id>=Title` | Edited module order and titles. Written by edit preview |

## Files

| File | Role |
|---|---|
| `assets/engine.js` | Spec registry (`PGD.add`), reads the address, draws the base frame, "Try another question", the five layouts, edit preview, modals and the gallery |
| `assets/modules.js` | One renderer per module type (21), pattern fills, industry glyphs. UMD: node gets `TYPES` |
| `assets/projection.js` | Safe formula evaluator, number formats, projection maths and the projection panel. UMD: the validator uses the same code |
| `assets/dashboards.css` | Layout and chart styles. Uses only `../mockups-v3/assets/tokens.css` variables |
| `tools/validate.js` | Spec checker (node) |
| `specs/<id>.js` | One file per industry. Each calls `PGD.add({...})` |

## How the page is built

1. **Header.** Then 1 Solutions, 2 The question, 3 Key numbers, 4 Money basics, 5 The evidence, 6 Also worth your attention, 7 Making the fixes stick, 8 Data notes, and the footer. The order never changes.
2. **"Try another question" re-shapes the page.** Picking a question re-composes four blocks: the solutions panel, the question band, the key numbers (`question.kpis`), and the evidence (`question.hero` first, then `question.order`).
   - The address changes with `history.pushState`, and the Back button works.
   - The address in use is printed under the buttons.
3. **Layouts arrange block 5.**
   - Classic, split and the lower part of cockpit use a 6-column grid. `width` is `full` = 6, `half` = 3 or `third` = 2.
   - Rows are packed in the spec's order. A row that is not full is stretched, so there are no holes.
   - Cockpit puts 3 compact modules beside the main chart (`question.stack` changes the count).
   - Story alternates finding and chart in each row.
   - Board uses same-height cards, and the main chart spans 2 cards.
4. **Fixes appear only after engineering confirms them.** A fix shows only when `build.status` is `confirmed` or `partner`. Unconfirmed fixes are named only in edit preview.
5. **Charts are drawn at the card's real pixel width** and redrawn on resize.
   - When a chart cannot fit (for example a heat grid with many columns), it scrolls inside its card. The page never scrolls sideways.
   - Text-first types are accessible HTML: `kpi_row`, `equation`, `small_multiples`, `cards`, `table` and `finding`. All other types are SVG with `<title>` and `<desc>`.

## Extras the engine accepts (all optional)

These are optional fields beyond SPEC §3. Every spec without them still works.

- Inline tagged figures in any text: `[[V:₹12.4 L]]`, `[[D:…]]`, `[[A:…]]`. They are drawn with their tag, and A is dashed and italic.
- `section.tag` (V, D or A) sets the "Figures:" tag of a module. The default is V. Use D for modules worked out by code.
- `question.module_branches: { s_id: 'b2' | null }` links a module that is reused across questions to the right branch of each question's tree.
- `waterfall` steps: `end` can also be used mid-bridge as a subtotal.
- `heatmap` with `calendar: true`:
  - rows are weeks, and cols are the weekdays (default Mon–Sun);
  - `null` marks a cell outside the month;
  - `first_day` sets the first day number, and `zero_label` sets the text for 0 (for example "shut");
  - `months: [...]` draws several months;
  - `total: {value, display}` adds a total line, which the validator checks.
- `timeline`: from and to are bucket positions from 0 to `axis.length`, with fractions allowed. Label `i` sits in the centre of bucket `i`. `axis_label` adds a caption.
- `quadrant`:
  - `highlight` (0–3: top left, top right, bottom left, bottom right) hatches the "needs a look" box;
  - `size` on points sets circle size, and `size_label` names it.
- `scatter`: `line.above_label` and `line.below_label` label the two sides. Points on the losing side are hatched and marked ▼.
- `stacked_bar`:
  - `totals` (numbers) and `totals_display` give each bar's total;
  - `total: {value, display}` gives the grand total;
  - `displays` gives the segment labels.
- `bullet`: `better: 'lower' | 'higher'` adds "▲ above target" or "▼ below target".
- `ladder`: `pct` can be a size with `negative: true`. `pct_display`, `per_unit` and `per_label` are also accepted.
- Projection outputs:
  - `suffix` (for example `' days'`) and `note` are accepted;
  - extra outputs beyond the SPEC list are shown too;
  - a before/after output exposes `o.<id>` (after) and `o.<id>_before`.
- Baseline items tagged A are listed under "What this assumes", never under "Your verified numbers". The validator warns about them, because SPEC §4 says the baseline carries only V and D.
- Solution `cta_href` (or spec-level `cta_href`) sets the button link. With `#`, a click shows a note instead.

## The projection

- `projection.js` parses formulas with a tokenizer and a recursive-descent parser. It has **no `eval` and no `Function`**.
- Formulas may use numbers, `+ - * /`, brackets, unary minus, `min`, `max`, `round(x[, digits])` and `abs`, and the names `b.<id>`, `l.<id>`, `o.<earlier output>` and `build.<numeric field>`.
- Errors are stated plainly, for example `Unknown name "x" … at position 1 in "x"`.
- Sliders are held to their min–max range and snap to the step.
- The curve:
  - the build cost is spent at month 0, with a shaded band from `build.cost_low` to `build.cost_high`;
  - nothing is gained while it is built (months 1 to go-live);
  - after go-live the benefit builds up over `curve.ramp_months` (default 3): one third, two thirds, then full;
  - running costs apply from the first month live;
  - the payback output (`l.months + (C + g)/(g − r)`) rounded up equals the break-even month; `tools/validate.js` checks it;
  - the break-even month is marked, with the range across the build band.
- Formats: `money` (`Intl`; INR uses en-IN lakh grouping), `pct1`, `hours`, `people1`, `months` and `number`.

## Edit preview (`?edit=1`)

Each evidence section gets these controls: ↑ Up, ↓ Down, Make main chart, Rename and Hide. "Add section" opens a drawer of pool sections that are not on the page. (The page says "section", never "module": 05-UI §3.2.)

Every edit is checked, and refusals appear in the "Changes" list with the reason:

- the main chart stays first;
- the main chart cannot be hidden;
- at most one table is allowed;
- titles must be 3–80 characters and use no banned words.

Nothing is saved. The edited state lives only in memory and the address (`o=` and `t-…=`), so copying the address shares the edited page.

## Validate

```
node tools/validate.js                    # every specs/*.js
node tools/validate.js specs/textiles.js  # one file
node tools/validate.js --strict           # warnings also fail
node tools/validate.js --quiet            # errors only
```

The validator checks:

- required fields;
- that every module type is known;
- references: hero, order, kpis, branches, solutions and formula names;
- sums: money basics, equations, waterfalls, stacked totals, ranked-bar totals, flows and calendar totals;
- that displays agree with values;
- that plans run strongest first, with ranks 1..n;
- at most one table per question;
- that lever defaults and scenarios sit inside their range and on the step grid;
- that every formula parses and evaluates to a finite number, at the defaults and in all three scenarios, using the same evaluator as the page;
- the 05-UI §3.2 banned words on every string. Common English words whose ban applies only to their system sense ("model", "task", "lease") are warnings;
- the real-client deny list (set in `tools/validate.js`) on the raw file text.

It prints a report for each spec and exits with code 1 when there are errors.

## Known limits

- A spec file that is missing logs one browser "file not found" notice (the browser does this, not the engine). The page still works.
- Axis ticks and in-cell labels are formatted in the browser from plain numbers, because they are drawing aids. Printed figures come from the spec's `display` strings, as SPEC §3 requires.
- Switching the period only shows a note. The sample specs hold one period's numbers.
