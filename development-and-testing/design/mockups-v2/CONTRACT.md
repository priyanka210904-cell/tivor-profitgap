# Tivor Technology: UI mockup contract (binding for every builder)

A multi-user **internal** web app. Workers log in, start jobs, upload or connect client data, connect **their own Claude and ChatGPT subscriptions** to the platform as MCP connectors, explore data, answer questions, and sign off with a password. Every job follows the 16-step v3 flow (`/Users/aswin/TIVOR/docs/64-workflow-v3.md`): each step has a worker, a different-route tester and a gate. **Read §2–§3 of that doc before building.**

## Look
- **Monochrome only:** black, white and greys.
- **Design system:** `assets/tokens.css` is already done. Copy-paste its classes; grep it for names such as `.card`, `.chip--pass/--fail/--blocked/--running/--pending`, `.kpi`, `.drawer`, `.modal`, `.stepper`, `.alert`, `.filerow`, `.drop`, `.seg`, `.table`. **Never add colours.** A page may add a small `<style>` using only the CSS variables from tokens.css.
- **Status is shown without colour:** chips with words and icons, plus hatch patterns for blocked states.
- **Fonts:** Inter and IBM Plex Mono.
- **Widths:** desktop 1440 and mobile 390 must both work with no horizontal page scroll.
- **Sample data only:** "Sample Exporter Pvt Ltd" (India) and "Harbor & Pine Provisions LLC" (US). No real client names or figures.

## Files and ownership
```
design/mockups-v2/
  assets/tokens.css   DONE (copied from v1); do not edit
  assets/data2.js     shell agent → window.PG2 (sample data)
  assets/app2.js      shell agent → window.UI (shell, drawer, modal, toasts, chips)
  index.html          shell agent (page index with a one-line purpose per page)
  login.html, home.html, team.html, audit.html                      builder 1
  clients.html, new-job.html, sources.html                          builder 2
  job.html, gate.html, questions.html                               builder 3
  explore.html, connect-ai.html, signoff.html, settings.html        builder 4
```
**Head order on every page:**
```html
<link rel="stylesheet" href="assets/tokens.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<script src="assets/data2.js"></script>
<script src="assets/app2.js" defer></script>
```
Page code runs in `document.addEventListener('ui:ready', () => {...})`.

**Skeleton.** `login.html` has no shell. Every other page uses:
`<body data-page="job"><div class="app"><aside id="ui-sidebar"></aside><div class="app__main"><header id="ui-topbar"></header><main class="page" id="ui-main">…</main></div></div></body>`

**Read data from `PG2`.** Never hard-code figures that exist there.

## Roles
- **admin:** team, settings and audit, plus everything else.
- **analyst:** runs jobs and answers questions.
- **reviewer:** signs off.
- **Maker–checker:** the person who ran a job cannot sign it off.

The current user is `PG2.me`. The sidebar hides admin pages from non-admins. The mockup has a role switcher in the topbar user menu so every view can be shown.

## The 5 data sources: show them EQUALLY, never "connect first"
`PG2.sourceTypes`, a fixed list in this order. Each has `confidence` text that is **honest and evidence-based**: measured where tested, "not yet measured" otherwise.
1. **`direct`** (direct connection to the books): QuickBooks Online, Xero, NetSuite, Zoho Books, Tally Prime.
   - Confidence: "Expected highest: structured data with no reading step. Not yet tested by Tivor."
   - Optional: shown as "Connect when the client allows".
2. **`bankfeed`** (bank feed): Plaid (US) or Account Aggregator (India).
   - Confidence: "Expected highest: the bank's own data. Not yet tested by Tivor."
3. **`export`** (native export upload): CSV, XLSX, XML, OFX.
   - Confidence: "High. Excel measured: 100% of final values exact on 12 Excel files across three tests. CSV/XML not yet measured."
4. **`document`** (digital document upload): PDF and Word with a text layer.
   - Confidence: "High with the 4-layer gate. Measured: 66 final outputs, 0 wrong values that passed every check; 1 output kept 2 wrong dates and the reader-vs-reader check caught it."
5. **`scan`** (scan or photo):
   - Confidence: "Low, not supported yet. Readers refuse these rather than guess. The OCR path is untested."

**Per-job confidence** is computed from the gate layers, not invented. The levels are:
- **PROVED, two formats:** all 4 layers passed, including the twin compare;
- **PROVED, single source:** 3 layers passed, with no twin;
- **NEEDS REVIEW:** unconfirmed tester findings or open disagreements;
- **UNPROVEN:** an area failed after 3 tries;
- **NOT STARTED.**

Always show which layers passed, never a made-up percentage.

## AI connections (the core idea of Tivor Technology)
Each worker connects **their own** Claude subscription and ChatGPT subscription to the Tivor **remote MCP server**. The platform makes no model calls itself: it creates **tasks**, and the workers' connected AI sessions pick them up.
- Examples: in Claude, "pick up my next Tivor task"; in ChatGPT, the same.
- **Independence comes from vendor.** If reader A runs in Claude, reader B and the tester run in ChatGPT, and the other way round. Gates are enforced by the server.
- **Parallelism** = connected sessions across the team. More workers or sessions online means more jobs at once.

**Data:**
- `PG2.users[i].ai = {claude:{status:'connected'|'not_connected'|'expired', plan:'Team'|'Max'|'Pro', sessions:n, lastSeen}, chatgpt:{...}}`
- `PG2.tasks`: `[{id, jobId, step, kind:'reader_a'|'reader_b'|'tester'|'recipe'|'label_vote'|'analyst'|'blind_analyst'|'red_team'|'writer'|'question_writer', vendorRequired:'claude'|'chatgpt'|'any', mustDifferFrom: taskId|null, status:'queued'|'claimed'|'done'|'failed', claimedBy:{user, vendor, session}|null, ageMin}]`
- `connect-ai.html` shows step-by-step connection instructions for both apps. Use **placeholder** steps and the URL `https://mcp.profitgap.internal/…` (fictional). It also shows the user's connection status, a test button and the live task queue.

## PG2 data shape (data2.js; totals are computed from their parts)
```js
PG2.me = {id:'u1', name:'Aswin', role:'admin'}
PG2.users = [{id, name, email, role, ai:{claude:{…}, chatgpt:{…}}, activeJobs, lastActive}]  // 6 users, mixed roles and statuses
PG2.clients = [{id, name, country:'IN'|'US', industry, systems:['Tally','Canara Bank'…], sources:[{type, label, status:'connected'|'uploaded'|'requested'|'not_allowed', twinOf}], jobs:[jobId]}]  // 6 clients
PG2.sourceTypes = [ …the 5 above: {key, name, examples, formats, confidence, evidence, optional:bool} ]
PG2.steps = [ {n:0..15, key, name, plain, workerDefault, testerDefault, testerRoute, gateRule, timeBudget} ]  // from doc 64 §2
PG2.jobs = [{id:'J-2026-031', clientId, title, problem, owner, reviewer, createdAt, clockStartedAt, elapsedMin, status, currentStep,
  steps:[{n, status:'passed'|'running'|'failed'|'waiting_ai'|'waiting_you'|'locked', worker:{who, vendor}, tester:{who, vendor, route}, gate:{passed:bool|null, checks:[{name, pass:bool|null, detail}]}, tries, startedAt, minutes}],
  files:[{id, name, sourceType, format, pages|rows, period, units, twinFileId|null, readerA:{vendor, records, status}, readerB:{…}, layers:{code:{pass, checks:[…]}, aVsB:{pass, diffs:n}, twin:{pass|null, diffs}, tester:{pass, findings:[{severity:'blocking'|'cosmetic', confirmed:bool, text, where}]}}, confidence}],
  confidence, questions:[{id, text, optionA:{label, effect}, optionB:{…}, answer|null}], findings:[…], audit:[…]}]
// At least 5 jobs at different steps: one blocked at the extraction gate (A≠B on 2 dates), one waiting for AI, one waiting for your questions,
// one at sign-off, one shipped. Every job has 2–6 files across the source types, including twins (PDF+XLSX).
PG2.recon = [{jobId, name:'Ledger vs bank', left, right, matched, unmatched:[…]}]   // cross-source reconciliation for Explore
PG2.audit = [{time, user, action, entity, detail, outcome:'ok'|'refused'}]   // include REFUSED rows: own-job sign-off, same-route tester, skipped gate
```

## UI API (app2.js)
```js
UI.chip(state, text)        // pass|fail|blocked|running|pending|waiting|na → HTML
UI.confidence(level)        // the per-job confidence badge (hatch for NEEDS REVIEW/UNPROVEN)
UI.stepper(job)             // compact 16-step strip with status per step (clickable to job.html#step-n)
UI.vendor(v)                // 'claude'|'chatgpt' text badge (monochrome, with letters "C"/"G", no logos)
UI.drawer(html), UI.modal(html), UI.closeModal(), UI.toast(text)
UI.fmtINR, UI.fmtUSD, UI.fmtNum
// Auto on load: renders #ui-sidebar (nav: Home, Clients, New job, Jobs, Explore, Connect AI, Sources; admin: Team, Audit, Settings)
// and #ui-topbar (search, "AI: Claude ● ChatGPT ●" status for PG2.me, role switcher, user menu), then dispatches 'ui:ready'.
```

## Pages (what each must show)
- **login:** email and password, then a one-time code screen (6 digits). Note: "Internal tool. Access is logged."
- **home:** my jobs with their stepper strips and confidence; "waiting for you" items (questions, sign-offs, escalations); team AI capacity (sessions online per vendor) and the task queue size; recent activity.
- **clients:** a list with country, systems, a source mix per client (5 icons with statuses) and jobs. Client detail opens in a drawer.
- **new-job:**
  1. Client.
  2. The problem in 2–3 lines.
  3. **Add data.** Five equal cards (the 5 source types, each with its confidence and evidence): connect buttons for direct and bank feed (each says "only if the client allows"), drag-drop for export and document, and the scan card shown as "not supported yet".
  4. Generate the client checklist, which asks for **two formats per record**.
  5. Reviewer pick, which excludes yourself.
  6. Start.
- **sources:** the connector catalog (QuickBooks, Xero, NetSuite, Zoho Books, Tally Prime, Plaid, Account Aggregator) with status, scopes (read-only) and "what it gives". Plus the file-format support table: CSV, XLSX, XML, OFX, PDF, DOCX, scan, each with its confidence and evidence.
- **job:** a header with the clock against the 2–4 hour target, the confidence level and the owner and reviewer. The full **16-step pipeline**: each step is a row or card with worker (who and vendor), tester (vendor and **route**), gate checks, tries and minutes. Steps waiting for AI show the task and "Open in Claude / ChatGPT" instructions. Plus a files panel.
- **gate:** the extraction gate for one job.
  - Per file, the **4 layers** as columns: code checks (line footing, voucher sequence, date blocks, fiscal year, coverage, flags/controls), reader A vs B (diff list), twin compare and tester findings (blocking or cosmetic, confirmed or not).
  - Disagreement resolution ("resolve against the source by a third method"), with **no "accept anyway" button for money**.
  - The real example: 2 dates differ, Payment 9 10-Apr vs 11-Apr.
- **questions:** each question with option A and option B and their computed effects. Answer, or leave it as "assumption".
- **explore:**
  - Locked data per job: a searchable ledger table, and a provenance drawer for any number (file, page/cell, which readers, which checks).
  - A cross-source reconciliation view (ledger vs bank, sales vs GST or sales tax) with unmatched items.
  - An "Ask your AI" panel that explains the question goes through your connected Claude or ChatGPT, read-only.
- **connect-ai:**
  - Two cards, Claude and ChatGPT: status, plan and sessions, step-by-step connect instructions (placeholder) and a "Test connection" button.
  - A "How work is shared" diagram: tasks go to the queue, sessions pick them up, the other vendor tests.
  - My task queue.
  - A note: "Your subscription stays yours; the platform never stores your login."
- **signoff:**
  - The "what to look at" list: unproven areas, assumptions, overrides, unconfirmed findings, single-source files.
  - The maker–checker rule, shown REFUSED if the user is the job owner.
  - **Password re-entry plus a one-time code** to approve.
  - Approve or send back with a reason.
- **team (admin):** users, roles, AI connection status per vendor, active jobs, last active. Invite user. Change role.
- **audit (admin):** a filterable log including REFUSED rows.
- **settings (admin):** retry limits, tester sample sizes, single-source policy (proceed / wait), unproven policy (ship marked / hold), allowed connectors, password and one-time code policy.

## Quality bar
For every page:
- zero console errors;
- `PG2` totals consistent;
- every interactive control does something: drawer, modal, toast, tab or filter;
- keyboard accessible, with a visible focus ring;
- checked in headless Chrome at 1440 and 390 with screenshots looked at.

## Chat parity controls (doc 74 §5.3, added 2026-10-01)
Every web control below calls the same server action as its chat tool.
- **All shell pages:** topbar "Do this in chat" (app2.js) opens a modal with a ready prompt (Copy) and a link to the matching `chat/*.html`. login.html links to `chat/index.html`.
- **job.html:** step 2 "Confirm scope" (difference list, `pg_scope_confirm`); step 3 "Confirm recipe" and "Map columns" (`pg_recipe_confirm`, `pg_recipe_map`); files panel "Copy upload link" (`pg_upload_link_create`) and "Confirm label / pair twins" (`pg_intake_confirm`).
- **questions.html:** tabs Questions / Labels (`PG2.labelQueue`, `pg_label_decide`) / Judgment calls (`PG2.issues`, `pg_issue_judge`).
- **connect-ai.html:** "Release" on my claimed tasks (`pg_task_release`).
- **team.html:** "Tasks being worked now" with "Return task to queue" (`pg_task_reassign`).
- **Plans:** ChatGPT write actions need **Business or Enterprise** (Plus/Pro: read-only at most). Claude: Team, Max or Pro.
