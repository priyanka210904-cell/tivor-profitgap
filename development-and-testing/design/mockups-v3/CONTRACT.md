# Tivor: SIMPLE UI contract (v3, binding)

The owner found v2 too complicated. **v3 must be simple and understandable for a business owner who is not an accountant or engineer.** All the machinery still exists underneath: the 16-step workflow, the 4 checks, testers on another AI company, and maker–checker. But it is **hidden by default** and appears only behind a "How we checked this" link.

## The 8 simplicity rules (every page is reviewed against them)
1. **Plain words only.** These words must never appear on a main screen: gate, layer, tester, route, vendor, lane, recipe, locator, schema, extraction, reconciliation, MCP, task queue, worker, provenance.
   - Use instead: "checking your numbers", "double-checked by two AIs", "matches the bank statement", "where this number came from", "your AI helpers".
   - Technical words are allowed only inside the collapsed "How we checked this" panel, and even there each one gets a plain explanation.
2. **One main action per screen:** one big black button. Everything else is a quiet text link.
3. **Five stages, everywhere:** Files → Checking → Analysing → Your review → Delivered. No 16-step strips on main screens.
4. **Trust in plain words, never percentages.** Four labels:
   - "✓ Fully checked: two sources agree" (proved, two formats);
   - "✓ Checked: one source" (proved, single source);
   - "! Needs a look" (needs review);
   - "✕ Couldn't verify" (unproven).

   Each has a one-line "why". **"✓ Checked: one source" always carries the line "Send a second version to make it fully checked."** (change request 2026-10-02, B.4), on cards too.
5. **Show only what the user must do.** A "What we need from you" box lists only actions for *this* person: answer questions, sign off, send missing files, fix a connection. If there is nothing, it says "Nothing needed. We'll tell you when it's ready."
6. **Big, calm, spacious.**
   - Max content width 960px, generous whitespace, body text 16px, at most about 7 items visible per list before "Show more".
   - No dense tables on main screens.
   - Mobile (390px) must feel natural.
7. **Monochrome:** black, white and greys only. Use `assets/tokens.css` (copied from v2; do not edit). A page may add a small `<style>` using only its CSS variables, mainly for spacing and sizes. Status is shown by icon and word, never colour.
8. **Honest.** Never imply something is checked when it isn't. When a value is assumed, say so: "We assumed X because you didn't answer".

## Pages (mockups-v3/)
| File | Purpose | Main action |
|---|---|---|
| `login.html` | Email, password, then a 6-digit code. Small note: "Internal tool. Access is logged." | Sign in |
| `home.html` | Greeting; the "What we need from you" box; **My jobs** as simple cards (client, problem in one line, the 5-stage bar, a plain status line such as "Checking files… about 40 min left", the trust label). A filter: My jobs / All jobs. A tiny "Your AI helpers: Claude ✓ ChatGPT ✓" line that links to Settings. | New job |
| `new-job.html` | 3 steps on one page:<br>1. **Which client?** Select, or "Add client". New clients enter name, country and industry.<br>2. **What's the problem?** A textarea with an example placeholder.<br>3. **Add the files.** **Above** the drop area, prominently (bordered box, not a small tip), the two-versions sentence word for word: "Best results: send **two versions of the same records**, for example the bank statement as PDF **and** Excel, or Tally as PDF **and** Excel. We compare the two. In our tests, this comparison caught the errors that survived every other check." Then one big drop area that accepts **every type**: CSV, TSV, TXT, XLSX, XLSM, XLS, XML (Tally XML, XBRL), OFX, QFX, QBO, PDF, DOCX, DOC, and scans/photos (scanned PDF, JPG, JPEG, PNG, HEIC, TIFF). Scans are accepted and kept but shown "Can't read scans yet: please also send a digital version". Each file row can be **paired** ("Same records as …"); same name in two formats pairs automatically. Under it, quiet links: "Connect their accounting software (if they allow)" (QuickBooks Online, Xero, Zoho Books, NetSuite, Sage Intacct, FreshBooks, Tally Prime, or invite us as a read-only user) and "Connect their bank (if they allow)" (Plaid, MX/Finicity, India Account Aggregator; coming later). Then a small **"What we can read"** list: the 5 kinds of data in the canonical order (connect software · connect bank · exported files · PDF and Word · scans and photos), each with its honest confidence in plain words.<br>Then **Who will review?** (excludes yourself). | Start job |
| `job.html` | Header with client, problem and trust label. The **5-stage progress bar**, with the current stage described in one plain sentence. The "What we need from you" box for this job. **When delivered:** two big cards, "Open dashboard" and "Download playbook (Word / PDF)". A files list with a simple status per file ("Read and double-checked ✓", "Needs a look: 2 dates differ", "Can't read scans yet"), plus per file **"AI checked X of Y numbers against the original pages"** (with what was covered when not all), and "Two versions: same records as …" or "One version only". A **"Check every number"** switch (role=switch) above the files. For every file sent in one version only, "What we need from you" lists "Send the same records as Excel too (or PDF): it lets us double-check every line" (scans: "Send a digital version"). The collapsed **"How we checked this"** panel, explained below. | Context-dependent: Answer questions / Sign off / Open dashboard |
| `questions.html` | **One question at a time** (e.g. "Is this ₹36,000 paid to R. Kumar a salary or a raw-material purchase?"). Two big answer cards, shown **neutrally**, each saying in one line what changes. Then the **"Our recommendation"** block, in this order: the recommended option + strength (Strong / Moderate / Weak recommendation, ●●● / ●●○ / ●○○); **Why** (1–3 plain sentences); **Proof** (2–4 items, each the exact figure + where it is: file · page/line or sheet/cell, or a dashboard figure, each with "See it in the original", which opens a modal with a mock of the original and the figure highlighted); **What would change our mind**; and "Every figure above was found again in the original file by a computer program before we showed it." Picking the other option asks for a short reason (required) that shows on the sign-off list. A "Not sure, skip" link (we use our recommendation, marked as an assumption). A progress dot row ("Question 2 of 5"). | Choose an answer |
| `signoff.html` | Plain summary: what the job found in 3 bullets; **Top actions in the playbook**, strongest first, each with owner · amount · date, strength, **Why** and **Proof** (clickable to the original); plus the "Things to look at before you approve" list: **decisions made during the job**, each "Followed our recommendation" or "Overridden" with the person's reason; assumptions; anything that couldn't be verified; files with only one source; and **AI checks of the numbers, per file** ("AI checked X of Y …"). The maker–checker rule in plain words; if you ran this job: "Someone else must approve this job. You ran it." Then password plus 6-digit code. | Approve and deliver (or "Send back with a note") |
| `settings.html` | Simple tabs:<br>• **My AI helpers:** connect Claude and connect ChatGPT, each a card with status, "Connect" or "Reconnect", and 3 plain setup steps.<br>• **Team** (admin only): people, role, AI helpers status, invite.<br>• **Clients:** a simple list.<br>• **Rules** (admin only): a few plain toggles: "If only one version is sent: Continue (marked one source) / Wait" (default continue); "AI number checks: Standard / Check every number (slower)", with the standard coverage stated in plain words (all totals and balances, anything flagged, every number in files up to 1,000 rows; in bigger files the largest amounts covering 95% of the money, page/date breaks and 919 random rows, expanding to the whole column on any miss); "If something can't be verified after 3 tries: deliver with a warning / hold".<br>• **Activity log** (admin only): a plain list, including refused actions in plain words. | Varies |
| `index.html` | A small page linking all screens, with one line each. | — |

## "How we checked this" (collapsed panel on job.html only)
When opened, it first explains **"Every number is checked three ways"** in plain words: (1) a computer program re-reads every number at its exact spot in the original, 100%; (2) a second AI reads the file again on its own, in a fresh session and its own way, and every number is compared, 100%, with differences settled against the original a third way; (3) a separate AI checks the numbers against the original pages, with the coverage rule listed (or "check every number" when the switch is on). Then, **per file**, the "AI checked X of Y" line and four plain checks with a ✓, ! or ✕:
1. "Totals add up": every printed total equals its lines, and balances carry over.
2. "Two AIs read it separately and agree": Claude read it, ChatGPT read it.
3. "Both versions match": PDF vs Excel, or "only one version sent".
4. "An independent check found no problems": done a different way, by the other AI.

Then one plain sentence per problem, for example: "Payment 9 date: one AI read 10 Apr, the other 11 Apr. We're re-reading the page to settle it. Nobody picks a side." A small "Technical details" link may go to the old v2 `gate.html` (`../mockups-v2/gate.html`).

## Data (assets/data3.js → `window.PG3`, small and readable)
```js
PG3.me = {name:'Aswin', role:'admin'}            // roles: admin | analyst | reviewer
PG3.ai = {claude:'connected', chatgpt:'connected'}
PG3.clients = [{id, name, country, industry}]     // 4 clients: Sample Exporter Pvt Ltd (IN, agro exports), Harbor & Pine Provisions LLC (US, food),
                                                  //            Copperleaf Sample Studio (US, design), Sample Textiles Pvt Ltd (IN, textiles)
PG3.jobs = [{id, clientId, problem, owner, reviewer, stage:0..4, stageNote, etaMin|null, trust:'full'|'single'|'look'|'unverified'|null,
  needs:[{type:'questions'|'signoff'|'files'|'connection', text, href}],
  files:[{name, kind:'PDF'|'Word'|'Excel'|'CSV'|'XML'|'Scan', status:'ok'|'look'|'cannot', note, checks:[bool|null x4]}],
  delivered:{dashboard:'#', playbookDocx:'#', playbookPdf:'#'}|null,
  summary:[3 plain bullets]|null}]
// 5 jobs: one Checking (40 min left), one with 2 dates to settle (Needs a look), one waiting for your answers (3 questions),
// one ready for sign-off by you, one Delivered.
PG3.questions = [{id, jobId, text, a:{label, effect}, b:{label, effect},
  rec:{pick:'a'|'b', strength:'strong'|'moderate'|'weak', why, change,
       proof:[{figure, where, file?, kind?:'metric', snip:{title, lines:[...], hi}}]}}]   // 3–5, plain business language
// added 2026-10-02: PG3.twoVersions {html,text,need}; PG3.dataTypes [5, canonical order, with plain 'sure' confidence];
// PG3.connectors {books, bank}; PG3.coverage {standard:[...], all}; trust.single.next;
// file.twin (paired file name), file.ai {checked, total, how, sample?, diff?}, file.noNumbers; job.checkAll;
// job.judgements [{text, rec, strength, chosen, followed, by, reason?}]; job.actions [{text, owner, amount, date, strength, why, proof}];
// single-version and scan files add a 'files' need automatically (jobs not delivered).
PG3.team = [{name, role, ai:{claude, chatgpt}}]; PG3.activity = [{time, who, text, refused:bool}]
```
**Shell (`assets/app3.js` → `window.UI3`):**
- A simple top bar: logo "Tivor" · Home · New job · Settings · avatar menu with a role switcher for the demo. There is no sidebar.
- On mobile it collapses to a menu.
- Helpers: `UI3.stages(job)` (5-stage bar), `UI3.trust(t)`, `UI3.toast(msg)`, `UI3.modal(html)`, `UI3.recBlock(rec, {label})`, `UI3.proofList(items)`, `UI3.strength(s)`, `UI3.showOriginal(item)`, `UI3.aiLine(file, checkAll)`. Any `[data-proof]` button opens the original.
- It dispatches `ui:ready`.

**Head order:** `assets/tokens.css`, `assets/data3.js`, `assets/app3.js` (defer). No chart library is needed.

## Quality bar
- Zero console errors.
- No horizontal scroll at 1440 or 390.
- Keyboard focus is visible.
- Every button does something (a toast, modal, page or panel).
- Screenshots checked by eye at both widths.
- **Each page passes the 8 rules.** A reviewer agent will grep for the banned words on main screens.

## v3.1 additions (2026-10-02b)

Owner's second change request of 2026-10-02 (`build/CHANGE-SPEC-2026-10-02b.md`, changes D–G). Names follow its NAMES appendix. Screen rules follow `build/05-UI.md` §6.2, §6.4.9, §6.6 and §6.12–6.15. The 8 simplicity rules and the banned-word list still apply to every new page. The five-stage bar is unchanged: build checks happen during "Analysing" and "Your review".

**Extra banned words on these pages** (05-UI §3.2, second-request rows): radar (say "Heads-up" or "Also worth your attention"), module (say "section"), registry, dashboard spec, lever (a slider is named after its assumption), template, agent (a solution kind is "AI assistant"), guarantee.

### New role
- `builder` = Tivor engineering. Demo person: **Ravi Menon**. Added to the avatar role switcher.
- Builders see "Home · Build checks · Settings" in the top bar, with no "New job" button.
- On Home, their "What we need from you" box lists the "Can we build this?" items, with an "All build checks" link.
- An admin can also act as builder: they can open the build-check pages.

### New pages
| File | Purpose | Main action |
|---|---|---|
| `build-check.html` | Without `?id`: the builder's list, with Waiting / Answered / All filters, oldest first. With `?id=bc1…bc4`: one "Can we build this?" card (answers: "Yes, we can build it" or "Not now"; C7 #7), in 7 parts: (1) the problem, with no client name, no people's names and no files; (2) size of the business, tagged V/D/A; (3) what we'd build: what it does, who uses it, data in and out, connections, hardware, AI parts with what a person approves, and what is not included; (4) questions for you; (5) similar past builds and reusable parts; (6) the answer, shown as three neutral cards (Yes, we can build it / Not now) followed by `UI3.recBlock` with the AI's feasibility view (strength, why, proof from the build log and parts list, what would change our mind); (7) the estimate. The estimate fields are weeks from–to, build cost from–to, running cost per month, team, risks, what we reuse. "Not now" asks "Why not now?". A reason (part 8) is required when the answer differs from the recommendation. The page says "Only solutions you confirm are shown to the client." Answered cards are read-only, with "Change answer". Anyone other than a builder or admin gets "Not allowed: only Tivor engineering answers build checks." | Send answer (asks to confirm first) |
| `dashboard-editor.html?job=j3` | Change the dashboard. The left side lists the fixed parts ("Always here") and the evidence sections. Each section has Move up, Move down, Rename, Remove and "Make this the main picture". "Add a section" opens a drawer that shows only the job's industry set: first the sections that answer this question, then the rest folded. The right side has a Desktop / Phone preview, an iframe of `../dashboards/dashboard.html?i=agro_exports&q=0&edit=1&o=…&t-<id>=…` that redraws after each change. "Changes so far" includes refused changes, with "Undo last change". Every change is checked at once, and refused changes are explained in plain words: the main picture stays first; the only section for a part of the question can't be removed; at most 10 sections (default, owner can change); one table at most; titles must be 3–80 characters, plain words, no numbers. A note says the reviewer sees the final dashboard and the list of changes at sign-off. Changes are kept in `localStorage` `pg3.dash.<job>`. Only the job's owner can edit; others see it read-only. The page is up to 1200px wide because it holds a dashboard preview. | Save changes |
| `solution.html?id=s_cash\|s_yield\|s_night\|s_dye` | The team's view of one solution. Status in words and a glyph (05-UI §6.14); "Shown to the client?"; Tivor engineering's answer; Opportunities stage. "Which fix we chose" shows the options neutrally, then the recommendation (strength at most Moderate). Then the 8-part story in the fixed order of `design/dashboards/SPEC.md` §4. The projection is mounted with `../dashboards/assets/projection.js` (`PGDProjection.mount`), the same panel and safe evaluator as the client dashboard. A waiting solution uses the AI's draft estimate, labelled as such, and part 6 says "Hidden from the client until Tivor engineering says yes." The client's button is shown disabled. A fold-out shows "What we asked Tivor engineering". Members of the job only. | Remind Tivor engineering (only while waiting, for the owner or an admin); otherwise none |
| `opportunities.html` | A board grouped by stage (Proposed ○, Client interested ◔, Building ◑, Live ●, Closed ✕), with filter buttons and counts. Each card shows: client, solution, kinds, "Extra profit per year (expected)" with "Projection, not a promise", the estimate, the stage, the next step and the last note. "Change stage" opens a modal with a required note. Admins and builders only. | None (each card's modal has Save) |

### Changed pages
- **Home.**
  - A **Heads-up** box after the needs box: a 1px border, at most 3 rows, never "Show more". Each row has its number in the headline, a plain why, one proof with "Open", and one suggested next step. Forecast rows carry a "Forecast" chip and "See the assumptions". Follow-up rows have "Done" and "Snooze 7 days".
  - A muted line names how many more items wait on job pages (the noise budget). The box is not drawn when empty.
  - Each job card has "**Next:** …" under its status line.
  - Admins and builders see "Opportunities: 6 open · 1 moved this week · See the board". Admins also see "Can we build this? 1 waiting for Tivor engineering".
- **Job.**
  - "Next: …" under the stage sentence, hidden when it repeats the needs box's main button.
  - A Heads-up box for this job. Client heads-up items are not repeated here.
  - "Also worth your attention" (Analysing onwards).
  - **"Making the fixes stick"**: "Solutions: 2 proposed · 1 waiting for engineering", with a row per solution (status, Open →) and the waiting-time sentence.
  - A Dashboard line linking to the editor.
  - Delivered jobs get **Follow-ups** (`#followups`): 30/60/90-day check-ins, a plan date that passed, and a forecast near its limit, each with Done, Snooze 7 days and "Draft the request email" (we never send it).
  - The "How we checked this" body carries `data-technical`.
- **Sign off.** "Things to look at" gains:
  - "Solutions shown to the client" (✓ Confirmed by Tivor engineering; C7 #7: there is no partner answer);
  - "Not shown: engineering has not confirmed" (! Waiting for Tivor engineering… left out if there's no answer by …);
  - "Dashboard changes" (who, what, when; from `job.dashEdits` or the editor's saved changes);
  - a fold-out of the client's heads-up items.
- **Settings.**
  - Rules gains: how long delivery waits for "Can we build this?" (24 hours, 1–168, or wait); "Point out things the client didn't ask about" (On, at most 3 / at most 1 or 2 / Off); follow-ups (30/60/90 / 30 and 90 / Nudges only); and the quote-request address (`quote_request_to`, default info@tivor.us; C7 #2/#4: the "Request a quote" button is one click, the client types nothing, and every request also lands on the Opportunities board; no owner-set link).
  - Team lists the builder, and Invite offers the Builder role.
- **Index** links every new page.

### Data added to `assets/data3.js`
```js
PG3.people.builder = 'Ravi Menon'; PG3.team += {name:'Ravi Menon', role:'builder'}
PG3.rules = {buildCheckWaitHours:24, buildCheckWait:'hours'|'wait', radar:'on3'|'on2'|'off', followups:'30-60-90'|'30-90'|'nudges', quoteRequestTo}
job.nextStep = {owner:{text, word, href}, reviewer:{…}}          // every job
job.solutions = ['s_…'], job.radar = [{headline, figure, why, proof:[…], next}]   // j3, j4
job.dash = {i:'agro_exports', q:0, industry, maxSections:10}      // j3 (the editor)
job.dashEdits = [{who, when, text}]                                // j3 (empty), j4 (3 changes by Priya)
PG3.headsUp = [{id, rank, kind:'forecast_near'|'action_due'|'checkin'|'recheck_data'|'radar', jobId, isForecast, followupId?, headline, why, assumptions?, proof, next:{text, href}}]  // 4; shown to the job's owner and reviewer, max 3
PG3.followups = [{id, jobId, kind, title, due, status:'upcoming'|'due'|'done'|'snoozed', what, data}]   // j5: 30/60/90, plan date passed, forecast
PG3.solutions = [{id, jobId, spec?:{i, key} | story:{SPEC §4 solution object}, name, problem, kinds, status:'draft'|'tested'|'waiting_build_check'|'confirmed'|'not_now'|'shown', clientVisible, buildCheck, opportunity, waitUntil?, options, rec}]
PG3.buildChecks = [{id, solutionId, name, industry, country, currency, kinds, asked, answerBy, deliveryWaiting, problem, scale, whatItDoes, users, dataIn, dataOut, integrations, hardware, aiParts, notIncluded, questions, reuse, rec:{pick:'yes'|'not_now', …}, draft, answer|null}]
PG3.opportunities = [{id, clientId, jobId, solutionId, name, kinds, stage, gain, build, changed, next, note:{text, by, at}}]; PG3.oppStages
```

**Sample data:**
- **Build checks.** There are 4: `bc1` is waiting (Dye stock and purchase planner, with the AI recommending "Yes"); `bc2` was answered Yes (Shipment-to-cash tracker); `bc3` was answered Yes (lot weight tracker with weighbridge and scale hardware, supplied and fitted by Tivor); `bc4` was answered Yes (Night-rate batch planner). The 4th exists so that j4 has one confirmed and one waiting solution.
- **j3's solutions** are read from `design/dashboards/specs/agro_exports.js` (`sol_cash`, `sol_yield`). Names, problems, kinds and estimates match the client dashboard (estimates are internal; the client page shows no price, C7 #2), and j3's "Also worth your attention" items equal that dashboard's block 6.
- **j4's two solutions** are written in data3 in the same solution format.
- **Opportunity values** are the Expected-view "Extra profit per year" worked out by `projection.js` from each solution's projection. The values were checked by a node script against the specs.
- **Fix to existing data.** The j4 bulk-dye action now says "about 200 kg a month, so a three-month order (about 600 kg) would qualify". This matches its "₹0.9 lakh a year" (2,400 kg × ₹38 = ₹91,200). The night-rate action now calls power "one of the unit's two biggest costs (with dye)".

**Shell additions (`assets/app3.js`):** `UI3.kinds(k)`, `UI3.kindsText(k)`, `UI3.solution(id)`, `UI3.buildCheck(id)`, `UI3.solStatus(s)` / `UI3.solStatusHTML(s, long)`, `UI3.nextFor(job)`, `UI3.headsUpFor(jobId?)`, `UI3.headsUpBox(items)`, `UI3.wireHeadsUp(root, onChange)`, `UI3.proofBtn(p, label)`, `UI3.isBuilder()`, `UI3.ANSWER_WORDS`, `UI3.store`. There are also CSS classes for the Heads-up box, the next-step line, kinds chips, solution status and form fields.

**Known gaps (mockup only):**
- The editor opens on j3, which is still waiting for answers. It is the only sample job whose question matches a dashboard pack sample: agro_exports, question 1. 05-UI §6.13 opens the editor only after step 12b, so the j3 page calls it "a first draft".
- j4 has no sample dashboard, so "See the final dashboard" on its sign-off shows a demo notice.
- Answers, stage changes and snoozes are not stored, except the editor's saved changes and the Heads-up and follow-up Done or Snooze state. Those live in `localStorage`, for the demo only.
