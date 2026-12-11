# Tivor Technology: UI mockups (v2)

Clickable HTML mockups of the internal multi-user app. All data is sample data from `assets/data2.js` (`window.PG2`). Monochrome only (`assets/tokens.css`).

## How to open
- Double-click `index.html` (or `open index.html` on a Mac). No server or build step is needed; pages work from `file://`.
- Chart.js loads from cdnjs. Everything else is local.
- **Switch role:** click your avatar (top right), then pick Admin, Analyst or Reviewer. The page reloads in that role (saved in `localStorage` key `pg2.role`). Analysts and reviewers do not see Team, Audit or Settings in the sidebar; opening those pages directly shows an "Admin only" notice.
- **Pick a job:** add `?job=ID` to job, gate, questions, signoff and explore (for example `gate.html?job=J-2026-031`).
- **Search:** press Cmd/Ctrl+K for the page and job search.

## Sample jobs
| Job | Client | State | Confidence | Best page |
|---|---|---|---|---|
| J-2026-031 | Sample Exporter Pvt Ltd | Blocked at the extraction gate (step 5): reader A and reader B differ on 2 dates (Payment 9: 10-Apr vs 11-Apr). Try 2 of 3 failed, try 3 in progress. | NEEDS REVIEW | gate.html |
| J-2026-032 | Harbor & Pine Provisions LLC | Waiting for AI (step 4): reader B must run on ChatGPT. | NOT STARTED | job.html |
| J-2026-033 | Sample Exporter Pvt Ltd | Waiting for you (step 9): questions to answer. | PROVED, single source | questions.html |
| J-2026-034 | Harbor & Pine Provisions LLC | At sign-off (step 14). Run by Priya, reviewed by Aswin. | NEEDS REVIEW | signoff.html |
| J-2026-028 | Riverbend Sample Bakery LLC | Shipped. Every file has a twin. | PROVED, two formats | explore.html |
| J-2026-035 | Copperleaf Sample Studio Inc | Running at intake (step 1) with a direct QuickBooks Online source and a Plaid feed. | NOT STARTED | job.html |

You are Aswin (u1). You own J-2026-031 and J-2026-033, so sign-off on those is refused (maker-checker).

## Pages
| Page | Who | What it shows |
|---|---|---|
| `index.html` | all | Page index, the six job scenarios, the five data source cards and a legend of every status style. |
| `login.html` | all | Email and password, then a 6-digit one-time code. "Internal tool. Access is logged." |
| `home.html` | all | My jobs with 16-step strips and confidence, "Waiting for you" (gate failure, questions, sign-off), team AI capacity (sessions per vendor, task queue) and recent activity. |
| `clients.html` | all | Clients with country, systems, the 5-source mix (status per source) and jobs. Client detail opens in a drawer. |
| `new-job.html` | all | Client, problem, **Add data** with the five source types as equal cards (direct and bank feed say "only if the client allows"; export and document take uploads; scan is "not supported yet"), the two-formats checklist, reviewer pick (excludes you) and Start. |
| `sources.html` | all | Connector catalog (QuickBooks Online, Xero, NetSuite, Zoho Books, Tally Prime, Plaid, Account Aggregator) with status, scopes requested and what each gives; file-format table with honest confidence and evidence; the confidence levels. |
| `job.html` | all | Job header (clock vs 2-4 h target, confidence, owner, reviewer), all 16 steps with worker, tester route, gate checks, tries and minutes, AI task cards with "Open in Claude / ChatGPT" steps, and the files panel. |
| `gate.html` | all | The extraction gate: per file the 4 layers (code checks, reader A vs B, twin compare, tester findings), and disagreement resolution by a third method. No "accept anyway" for money. |
| `questions.html` | all | Each question with option A / option B and their computed effects; answer or leave as an assumption. |
| `explore.html` | all | Locked ledger with search and a provenance drawer per number, cross-source reconciliation (ledger vs bank, sales vs GST / sales tax) with unmatched items, and "Ask your AI" (read-only, through your own connection). |
| `connect-ai.html` | all | Your Claude and ChatGPT subscription connections (status, plan, sessions, placeholder connect steps, Test connection), how work is shared across vendors, and your task queue. |
| `signoff.html` | reviewer / admin | "What to look at" list (unproven areas, assumptions, overrides, unconfirmed findings, single-source files), the maker-checker rule, password plus one-time code, approve or send back with a reason. |
| `team.html` | admin | Users, roles, AI connection per vendor, active jobs, last active; invite user; change role (confirmed and audited). |
| `audit.html` | admin | Filterable audit log including REFUSED rows (`audit.html#refused`). |
| `settings.html` | admin | Retry limits, tester sample sizes, single-source and unproven policies, AI vendors, allowed connectors, password and one-time code policy. |

## Files
- `assets/tokens.css`: design system (do not edit).
- `assets/data2.js`: all sample data (`window.PG2`) and helpers.
- `assets/app2.js`: sidebar, topbar, role switcher, drawer, modal, toasts, chips (`window.UI`).
- `CONTRACT.md`: the binding brief the pages were built against.

## Checked
Final pass on 2026-10-01 in headless Chrome at 1440 and 390, as admin, analyst and reviewer, plus every job on the job-based pages: zero console errors, no horizontal scroll, one active nav item per page, all links resolve, no unknown job or task ids, no non-grey computed colours (including Chart.js datasets), text contrast at least 3:1 in light and dark.
