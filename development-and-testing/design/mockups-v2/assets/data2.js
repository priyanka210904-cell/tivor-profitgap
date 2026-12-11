/* Tivor Technology — sample data (window.PG2)
 * SAMPLE DATA ONLY. Client names are fictional. No real client figures.
 * Shape follows design/mockups-v2/CONTRACT.md. Totals are computed from their parts at load time.
 *
 * Conventions used below (extra to the contract, safe to rely on):
 *   - vendor values: 'claude' | 'chatgpt' | 'code' | 'human'
 *   - worker.who / tester.who: a user id ('u1'…), or 'code' for code, or 'server'
 *   - per-file and per-job confidence keys: 'proved_two' | 'proved_single' | 'needs_review' | 'unproven' | 'not_started'
 *   - job.status: 'blocked' | 'waiting_ai' | 'waiting_you' | 'running' | 'shipped'
 *   - job.currency: 'INR' | 'USD'
 *   - PG2.ledger[jobId]: locked (frozen) records for Explore, each with provenance
 *   - helpers: PG2.user(id), PG2.client(id), PG2.job(id), PG2.file(jobId, fileId), PG2.sourceType(key),
 *              PG2.tasksFor(jobId), PG2.lookAt(job), PG2.capacity(), PG2.confidenceLevels
 */
(function () {
  'use strict';
  var PG2 = {};
  PG2.today = '2026-10-01';
  PG2.mcpUrl = 'https://mcp.profitgap.internal/v1/mcp';

  /* ------------------------------------------------------------------ me + role (mockup role switcher) */
  PG2.me = { id: 'u1', name: 'Aswin', role: 'admin' };
  try { var r = window.localStorage.getItem('pg2.role'); if (r === 'admin' || r === 'analyst' || r === 'reviewer') PG2.me.role = r; } catch (e) { }

  /* ------------------------------------------------------------------ users (6) */
  PG2.users = [
    { id: 'u1', name: 'Aswin', initials: 'AS', email: 'aswin@tivor.internal', role: 'admin',
      ai: { claude: { status: 'connected', plan: 'Max', sessions: 2, lastSeen: '2026-10-01 09:41' },
            chatgpt: { status: 'connected', plan: 'Business', sessions: 1, lastSeen: '2026-10-01 09:38' } }, lastActive: '2026-10-01 09:41' },
    { id: 'u2', name: 'Priya Raman', initials: 'PR', email: 'priya@tivor.internal', role: 'analyst',
      ai: { claude: { status: 'connected', plan: 'Team', sessions: 1, lastSeen: '2026-10-01 09:30' },
            chatgpt: { status: 'expired', plan: 'Business', sessions: 0, lastSeen: '2026-09-29 18:02' } }, lastActive: '2026-10-01 09:30' },
    { id: 'u3', name: 'Daniel Okafor', initials: 'DO', email: 'daniel@tivor.internal', role: 'analyst',
      ai: { claude: { status: 'not_connected', plan: null, sessions: 0, lastSeen: null },
            chatgpt: { status: 'connected', plan: 'Enterprise', sessions: 2, lastSeen: '2026-10-01 09:12' } }, lastActive: '2026-10-01 09:12' },
    { id: 'u4', name: 'Meera Iyer', initials: 'MI', email: 'meera@tivor.internal', role: 'reviewer',
      ai: { claude: { status: 'connected', plan: 'Pro', sessions: 1, lastSeen: '2026-10-01 08:55' },
            chatgpt: { status: 'not_connected', plan: null, sessions: 0, lastSeen: null } }, lastActive: '2026-10-01 08:55' },
    { id: 'u5', name: 'Sam Whitfield', initials: 'SW', email: 'sam@tivor.internal', role: 'reviewer',
      ai: { claude: { status: 'connected', plan: 'Team', sessions: 1, lastSeen: '2026-09-30 17:20' },
            chatgpt: { status: 'connected', plan: 'Business', sessions: 1, lastSeen: '2026-09-30 17:24' } }, lastActive: '2026-09-30 17:24' },
    { id: 'u6', name: 'Kavya Nair', initials: 'KN', email: 'kavya@tivor.internal', role: 'analyst',
      ai: { claude: { status: 'expired', plan: 'Pro', sessions: 0, lastSeen: '2026-09-26 11:05' },
            chatgpt: { status: 'not_connected', plan: null, sessions: 0, lastSeen: null } }, lastActive: '2026-09-30 16:40' }
  ];
  PG2.users[0].role = PG2.me.role; // the switcher changes how u1 is viewed

  /* ------------------------------------------------------------------ the 5 data source types (fixed order, shown equally) */
  PG2.sourceTypes = [
    { key: 'direct', name: 'Direct connection to the books', short: 'Direct',
      examples: ['QuickBooks Online', 'Xero', 'NetSuite', 'Zoho Books', 'Tally Prime'], formats: ['API (read-only)'],
      confidence: 'Expected highest: structured data with no reading step. Not yet tested by Tivor.',
      evidence: 'No Tivor test yet. Expected because records arrive as structured data, so no reader can misread a date or amount.',
      measured: false, level: 'expected_highest', optional: true, optionalText: 'Connect when the client allows', glyph: 'D' },
    { key: 'bankfeed', name: 'Bank feed', short: 'Bank feed',
      examples: ['Plaid (US)', 'Account Aggregator (India)'], formats: ['API (read-only)'],
      confidence: "Expected highest: the bank's own data. Not yet tested by Tivor.",
      evidence: 'No Tivor test yet. Expected because the bank supplies its own records; the ledger is still checked against it.',
      measured: false, level: 'expected_highest', optional: true, optionalText: 'Connect when the client allows', glyph: 'B' },
    { key: 'export', name: 'Native export upload', short: 'Export',
      examples: ['Tally / QuickBooks / Xero exports', 'Bank CSV or OFX'], formats: ['CSV', 'XLSX', 'XML', 'OFX'],
      confidence: 'High. Excel measured: 100% of final values exact on 12 Excel files across three tests. CSV/XML not yet measured.',
      evidence: 'Excel: 12 files, three tests, every final value exact. CSV, XML and OFX: not yet measured.',
      measured: true, level: 'high', optional: false, glyph: 'E' },
    { key: 'document', name: 'Digital document upload', short: 'Document',
      examples: ['PDF with a text layer', 'Word (.docx)'], formats: ['PDF', 'DOCX'],
      confidence: 'High with the 4-layer gate. Measured: 66 final outputs, 0 wrong values that passed every check; 1 output kept 2 wrong dates and the reader-vs-reader check caught it.',
      evidence: '66 final outputs across three tests: 0 wrong values passed every check. 1 output kept 2 wrong dates; reader A vs reader B caught it.',
      measured: true, level: 'high_gated', optional: false, glyph: 'P' },
    { key: 'scan', name: 'Scan or photo', short: 'Scan',
      examples: ['Scanned PDF', 'Phone photo'], formats: ['JPG', 'PNG', 'Scanned PDF'],
      confidence: 'Low, not supported yet. Readers refuse these rather than guess. The OCR path is untested.',
      evidence: 'Both readers refused the scan in testing instead of guessing. No OCR path has been tested.',
      measured: true, level: 'low', optional: false, supported: false, glyph: 'S' }
  ];
  PG2.sourceStatusText = { connected: 'Connected', uploaded: 'Uploaded', requested: 'Requested', not_allowed: 'Not allowed yet', none: 'Not used' };

  /* connector catalog (sources.html) */
  PG2.connectors = [
    { key: 'qbo', name: 'QuickBooks Online', type: 'direct', region: 'US', status: 'available', scopes: ['com.intuit.quickbooks.accounting (no read-only variant exists)'], gives: 'General ledger, trial balance, invoices, bills, bank transactions', clients: ['c2', 'c6'] },
    { key: 'xero', name: 'Xero', type: 'direct', region: 'US / Global', status: 'available', scopes: ['accounting.invoices.read', 'accounting.banktransactions.read', 'accounting.manualjournals.read', 'accounting.payments.read'], gives: 'Journals, bank transactions, P&L, balance sheet', clients: [] },
    { key: 'netsuite', name: 'NetSuite', type: 'direct', region: 'US / Global', status: 'available', scopes: ['Read-only role (token-based)'], gives: 'GL detail, subsidiaries, saved searches', clients: [] },
    { key: 'zoho', name: 'Zoho Books', type: 'direct', region: 'India / US', status: 'available', scopes: ['ZohoBooks.accountants.READ', 'ZohoBooks.banking.READ', 'ZohoBooks.invoices.READ', 'ZohoBooks.bills.READ'], gives: 'Journals, invoices, bills, GST reports', clients: ['c5'] },
    { key: 'tally', name: 'Tally Prime', type: 'direct', region: 'India', status: 'available', scopes: ['Read-only (local XML/ODBC bridge)'], gives: 'Day book, ledgers, vouchers, GST registers', clients: ['c1', 'c3'] },
    { key: 'plaid', name: 'Plaid', type: 'bankfeed', region: 'US', status: 'available', scopes: ['Read-only: transactions, balances'], gives: 'Bank and card transactions with balances', clients: ['c2', 'c6'] },
    { key: 'aa', name: 'Account Aggregator', type: 'bankfeed', region: 'India', status: 'available', scopes: ['Read-only: consent-based FI data, time-boxed'], gives: 'Bank statements with balances, under client consent', clients: ['c1'] }
  ];

  /* ------------------------------------------------------------------ the 16 steps (doc 64 §2, team-edition vendors) */
  function S(n, key, name, plain, workerDefault, testerDefault, testerRoute, gateRule, timeBudget, gateChecks, workerKind, testerKind) {
    return { n: n, key: key, name: name, plain: plain, workerDefault: workerDefault, testerDefault: testerDefault, testerRoute: testerRoute,
      gateRule: gateRule, timeBudget: timeBudget, gateChecks: gateChecks, workerKind: workerKind, testerKind: testerKind, onClock: n > 0 };
  }
  PG2.steps = [
    S(0, 'checklist', 'Client checklist', 'The client gets a fixed list of what to send, two formats per record.', 'Code builds the list; AI drafts the email; you send it', 'AI, other vendor', 'Compares the draft with the system-to-exports table', 'Every system and account has a line asking for two formats; no figures in the email', 'Not on the clock', ['Every named system has a line', 'Each line asks for two formats', 'No figures or client data in the email'], 'writer', 'tester'),
    S(1, 'intake', 'Intake', 'Every file is identified: system, account, period, currency and units.', 'Code (fingerprinting)', 'AI, any vendor', 'Opens the first and last page of each file and states period, account and units by looking', 'Every file has a known type, period and units; tester agrees; twins paired', '5 min', ['Every file typed', 'Tester agrees on period, account, units', 'Coverage gaps listed', 'Twin formats paired'], 'code', 'tester'),
    S(2, 'scope', 'Scope', 'The problem is restated and analysis modules are picked.', 'AI (worker vendor)', 'AI, other vendor', 'Works from the problem text and file list only, without the worker’s answer', 'Both module lists match or each difference is explained; you confirm', '5 min', ['Module lists match or differences explained', 'Owner confirmed'], 'analyst', 'tester'),
    S(3, 'recipe', 'Recipe per format', 'A reading recipe for each new format: columns, dates, signs, scale.', 'AI (worker vendor)', 'AI, other vendor', 'Checks the recipe from page images, not text', 'Every checklist item passes; you confirm once per new format', '0 min known · 30–60 min new', ['Date column and format', 'Sign convention', 'Scale (units, thousands)', 'Totals marked as totals', 'Info tables marked not transactions'], 'recipe', 'tester'),
    S(4, 'read', 'Read (two readers)', 'Two readers, on different vendors, each write their own extraction and run it.', 'Reader A on one vendor', 'Reader B on the other vendor', 'Independent session; neither sees the other’s work. Tested at step 5', 'Both readers return schema-valid output or say cannot_extract', '10–30 min', ['Reader A schema-valid', 'Reader B schema-valid'], 'reader_a', 'reader_b'),
    S(5, 'gate', 'Extraction gate', 'The reading is proved by 4 layers before anything uses it.', 'Code runs layers a–c', 'AI, other vendor from the readers', 'Twin format, page images or a different method; never the reader’s route', 'All 4 layers pass, zero tolerance on money', '5–25 min', ['(a) Code checks', '(b) Reader A = Reader B', '(c) Twin A = Twin B', '(d) Different-route tester'], 'code', 'tester'),
    S(6, 'freeze', 'Freeze', 'Proved data is locked and hashed.', 'Code', 'AI, any vendor', 'Finds 20 random frozen records in the source files', 'All 20 found; counts and totals equal step 5; hash written', '2 min', ['20 of 20 sampled records found', 'Counts and totals equal', 'Hash written'], 'code', 'tester'),
    S(7, 'label', 'Label transactions', 'Every payment and receipt gets a category.', 'Rules and memory, then a 3-voter AI vote', 'AI, other vendor', 'Reviews a money-weighted sample from raw descriptions', 'No unlabelled category above threshold; no wrong label in sample', '10–20 min', ['Nothing unlabelled above threshold', 'Sample has no wrong label', 'Categories = money out'], 'label_vote', 'tester'),
    S(8, 'compute', 'Compute', 'The financial model is built twice, by two engines.', 'Code (Python and SQL)', 'AI, any vendor', 'Recomputes 10 headline metrics by its own query', 'Python = SQL; sources = uses; closing = next opening; 10 recomputations match', '2–5 min', ['Python = SQL', 'Categories = money out', 'Sources = uses', 'Closing = next opening', '10 tester recomputations match'], 'code', 'tester'),
    S(9, 'questions', 'Your questions', 'Only a person can answer these. Each shows the effect of both answers.', 'Code finds; AI writes the wording', 'AI, other vendor', 'Checks for leading wording and missing effect figures', 'Every question neutral with both outcomes; every answer or default recorded', '15–30 min of your time', ['Neutral wording', 'Both effects shown, from code', 'Every answer or default recorded'], 'question_writer', 'tester'),
    S(10, 'analyse', 'Analyse', 'Problem → issue tree → hypotheses → findings, with a blind second analyst.', 'AI analyst (worker vendor)', 'Blind analyst, other vendor; code compares', 'Second analysis without seeing the first', 'Every finding cites model figures; no gap from the blind analyst left open', '15–30 min', ['Every finding cites figure IDs', 'Blind analyst gaps closed'], 'analyst', 'blind_analyst'),
    S(11, 'attack', 'Attack (red team)', 'The findings are attacked before anything is written.', 'Analyst replies', 'Red team, other vendor', 'Checks every claim through the read-only verification path', 'No open BLOCKER or MAJOR; no model can close an issue', '10–20 min', ['No open BLOCKER', 'No open MAJOR'], 'analyst', 'red_team'),
    S(12, 'write', 'Write', 'The playbook is drafted with placeholders; code fills every number.', 'AI writer (worker vendor)', 'AI, other vendor', 'Reads the rendered playbook, numbers filled in', 'No model-typed numeral; every placeholder resolves; no unsupported claim', '10–20 min', ['No numeral typed by a model', 'Every placeholder resolves', 'No unsupported claim'], 'writer', 'tester'),
    S(13, 'final', 'Final checks', 'Every number exists in the model; dashboard and playbook match.', 'Code', 'AI, other vendor', 'Visual route: rendered dashboard screenshots and the PDF', 'All code checks pass; every tester flag fixed or shown to you', '2–5 min', ['Every number in the model', 'Dashboard = playbook', 'Assumptions labelled', 'Visual check flags cleared'], 'code', 'tester'),
    S(14, 'signoff', 'Sign-off', 'A reviewer who did not run the job approves with password + one-time code.', 'Reviewer (a person)', 'Server: “what to look at” list', 'Reviewer must cover the list', 'Password + one-time code approval by someone other than the owner', '15–30 min', ['Reviewer is not the owner', 'What-to-look-at list covered', 'Password + one-time code'], 'human', 'server'),
    S(15, 'ship', 'Ship and learn', 'Dashboard deployed behind a login; playbook exported; recipes saved.', 'Code', 'Code probes + AI, any vendor', 'Logged-out probe; live link vs approved version', 'Logged-out visit blocked; hashes match; no secrets in the bundle', '2–5 min', ['Logged-out visit blocked', 'Served hash = model hash', 'No secrets in bundle'], 'code', 'tester')
  ];
  var TYPICAL_MIN = [0, 5, 6, 12, 14, 18, 2, 14, 4, 22, 24, 15, 16, 4, 20, 3];

  /* ------------------------------------------------------------------ clients (6) */
  PG2.clients = [
    { id: 'c1', name: 'Sample Exporter Pvt Ltd', country: 'IN', industry: 'Textile exports', currency: 'INR', fy: 'April–March',
      systems: ['Tally Prime', 'Canara Bank', 'GST portal'],
      sources: [
        { type: 'direct', label: 'Tally Prime', status: 'not_allowed', twinOf: null, note: 'Client will not allow a connection to the books yet. Ready when they do.' },
        { type: 'bankfeed', label: 'Account Aggregator · Canara Bank', status: 'requested', twinOf: null },
        { type: 'export', label: 'Tally Day Book XLSX · Bank CSV · Sales XML', status: 'uploaded', twinOf: 'document' },
        { type: 'document', label: 'Tally Day Book PDF · Bank statement PDF', status: 'uploaded', twinOf: 'export' },
        { type: 'scan', label: 'Purchase bill photo', status: 'uploaded', twinOf: null }
      ] },
    { id: 'c2', name: 'Harbor & Pine Provisions LLC', country: 'US', industry: 'Specialty food distribution', currency: 'USD', fy: 'January–December',
      systems: ['QuickBooks Online', 'Sample Community Bank', 'State sales tax portal'],
      sources: [
        { type: 'direct', label: 'QuickBooks Online', status: 'not_allowed', twinOf: null, note: 'Owner prefers exports for now.' },
        { type: 'bankfeed', label: 'Plaid · Sample Community Bank', status: 'requested', twinOf: null },
        { type: 'export', label: 'QBO GL XLSX · Bank OFX · Sales CSV', status: 'uploaded', twinOf: 'document' },
        { type: 'document', label: 'QBO GL PDF · Bank statement PDF', status: 'uploaded', twinOf: 'export' }
      ] },
    { id: 'c3', name: 'Sample Agro Foods Pvt Ltd', country: 'IN', industry: 'Food processing', currency: 'INR', fy: 'April–March',
      systems: ['Tally Prime', 'Sample Co-operative Bank'],
      sources: [
        { type: 'direct', label: 'Tally Prime', status: 'requested', twinOf: null },
        { type: 'export', label: 'Ledger XLSX', status: 'requested', twinOf: 'document' },
        { type: 'document', label: 'Ledger PDF · Bank PDF', status: 'requested', twinOf: 'export' }
      ] },
    { id: 'c4', name: 'Riverbend Sample Bakery LLC', country: 'US', industry: 'Bakery and cafés', currency: 'USD', fy: 'January–December',
      systems: ['Xero', 'Sample Credit Union'],
      sources: [
        { type: 'export', label: 'Xero GL XLSX · Bank CSV', status: 'uploaded', twinOf: 'document' },
        { type: 'document', label: 'Xero GL PDF · Bank PDF', status: 'uploaded', twinOf: 'export' }
      ] },
    { id: 'c5', name: 'Sample Handloom Co-op Ltd', country: 'IN', industry: 'Handloom retail', currency: 'INR', fy: 'April–March',
      systems: ['Zoho Books', 'Sample Gramin Bank'],
      sources: [
        { type: 'direct', label: 'Zoho Books', status: 'not_allowed', twinOf: null },
        { type: 'scan', label: 'Passbook photos', status: 'requested', twinOf: null, note: 'Asked for the bank’s CSV instead.' }
      ] },
    { id: 'c6', name: 'Copperleaf Sample Studio Inc', country: 'US', industry: 'Design studio', currency: 'USD', fy: 'January–December',
      systems: ['QuickBooks Online', 'Sample National Bank'],
      sources: [
        { type: 'direct', label: 'QuickBooks Online', status: 'connected', twinOf: 'document' },
        { type: 'bankfeed', label: 'Plaid · Sample National Bank', status: 'connected', twinOf: null },
        { type: 'document', label: 'Year-end reports PDF', status: 'uploaded', twinOf: 'direct' }
      ] }
  ];

  /* ------------------------------------------------------------------ file + layer builders */
  var CODE_CHECKS = ['Control totals', 'Balance chains', 'Line footing', 'Voucher sequence', 'Dates inside date blocks', 'Fiscal-year date range', 'Statement links', 'Scale sanity', 'No-record lines', 'Coverage', 'Flags and controls'];
  function codeLayer(fails) {
    fails = fails || {};
    var checks = CODE_CHECKS.map(function (c) {
      var f = fails[c];
      return { name: c, pass: f === undefined ? true : (f === null ? null : false), detail: f || 'Passed' };
    });
    var anyFail = checks.some(function (c) { return c.pass === false; });
    return { pass: !anyFail, checks: checks };
  }
  function notRunLayers() { return { code: { pass: null, checks: CODE_CHECKS.map(function (c) { return { name: c, pass: null, detail: 'Not run yet' }; }) }, aVsB: { pass: null, diffs: 0, list: [] }, twin: { pass: null, diffs: 0, list: [] }, tester: { pass: null, findings: [] } }; }
  function F(o) {
    o.layers = o.layers || notRunLayers();
    return o;
  }
  /* per-file confidence, computed from the layers (never a percentage) */
  function fileConfidence(f) {
    if (f.excluded) return 'unproven';
    var L = f.layers;
    if (L.code.pass === null && L.aVsB.pass === null) return 'not_started';
    if (f.tries >= 3 && (L.code.pass === false || L.aVsB.pass === false || L.twin.pass === false || L.tester.pass === false)) return 'unproven';
    var unconfirmed = L.tester.findings.some(function (x) { return x.severity === 'blocking' && !x.confirmed; });
    if (L.code.pass === false || L.aVsB.pass === false || L.twin.pass === false || L.tester.pass === false || unconfirmed) return 'needs_review';
    if (L.code.pass && L.aVsB.pass && L.tester.pass && L.twin.pass === true) return 'proved_two';
    if (L.code.pass && L.aVsB.pass && L.tester.pass && L.twin.pass === null) return 'proved_single';
    return 'not_started';
  }
  var CONF_RANK = { unproven: 0, needs_review: 1, not_started: 2, proved_single: 3, proved_two: 4 };
  PG2.confidenceLevels = {
    proved_two: { key: 'proved_two', label: 'PROVED', sub: 'two formats', plain: 'All 4 gate layers passed, including the twin compare.' },
    proved_single: { key: 'proved_single', label: 'PROVED', sub: 'single source', plain: '3 layers passed (code checks, reader A = reader B, different-route tester). No twin format to compare.' },
    needs_review: { key: 'needs_review', label: 'NEEDS REVIEW', sub: '', plain: 'Unconfirmed tester findings or open disagreements remain.' },
    unproven: { key: 'unproven', label: 'UNPROVEN', sub: '', plain: 'An area failed after 3 tries, or a file could not be read. It is never plugged.' },
    not_started: { key: 'not_started', label: 'NOT STARTED', sub: '', plain: 'The extraction gate has not run yet.' }
  };

  /* ------------------------------------------------------------------ jobs */
  var vendorUsers = { claude: ['u1', 'u2', 'u4'], chatgpt: ['u3', 'u1', 'u5'] };
  function pick(v, i) { var a = vendorUsers[v]; return a[i % a.length]; }
  function other(v) { return v === 'claude' ? 'chatgpt' : 'claude'; }

  /* build the 16 steps of a job from: current step, its status, reader A vendor, overrides per step */
  function buildSteps(spec) {
    var vA = spec.vendorA, vB = other(vA), cur = spec.current, curStatus = spec.currentStatus;
    var minutesMap = spec.minutes || {};
    return PG2.steps.map(function (d) {
      var n = d.n, status;
      if (spec.shipped) status = 'passed';
      else if (n < cur) status = 'passed';
      else if (n === cur) status = curStatus;
      else status = 'locked';
      var worker, tester;
      var who = function (v) { return pick(v, n); };
      switch (d.workerKind) {
        case 'code': worker = { who: 'code', vendor: 'code' }; break;
        case 'human': worker = { who: spec.reviewer, vendor: 'human' }; break;
        default: worker = { who: who(vA), vendor: vA, kind: d.workerKind };
      }
      switch (d.testerKind) {
        case 'server': tester = { who: 'server', vendor: 'code', route: d.testerRoute }; break;
        default: tester = { who: who(vB), vendor: vB, route: d.testerRoute, kind: d.testerKind };
      }
      if (n === 1 || n === 6 || n === 8 || n === 15) tester = { who: who(vB), vendor: vB, route: d.testerRoute, kind: 'tester' };
      var checks = d.gateChecks.map(function (c) {
        return { name: c, pass: status === 'passed' ? true : null, detail: status === 'passed' ? 'Passed' : (status === 'locked' ? 'Locked until earlier steps pass' : 'Waiting') };
      });
      var minutes = status === 'locked' ? 0 : (minutesMap[n] != null ? minutesMap[n] : (status === 'passed' ? TYPICAL_MIN[n] : 0));
      var st = { n: n, status: status, worker: worker, tester: tester,
        gate: { passed: status === 'passed' ? true : (status === 'failed' ? false : null), checks: checks },
        tries: status === 'locked' ? 0 : 1, startedAt: null, minutes: minutes };
      var o = (spec.overrides || {})[n];
      if (o) Object.keys(o).forEach(function (k) { st[k] = o[k]; });
      return st;
    });
  }

  /* ---- J-2026-031: Sample Exporter — BLOCKED at the extraction gate (A ≠ B on 2 dates) */
  var j31files = [
    F({ id: 'f311', name: 'Canara Bank CA 1204 · Apr–Jun 2025.pdf', sourceType: 'document', format: 'PDF', pages: 14, period: 'Apr–Jun 2025', units: '₹ (units)', twinFileId: 'f312',
      readerA: { vendor: 'claude', records: 412, status: 'done' }, readerB: { vendor: 'chatgpt', records: 412, status: 'done' }, tries: 1,
      layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] },
        tester: { pass: true, route: 'Twin format (CSV) + page images, ChatGPT', findings: [{ severity: 'cosmetic', confirmed: true, text: 'Narration of Receipt 4 cut at 40 characters', where: 'p.1 line 9' }] } } }),
    F({ id: 'f312', name: 'Canara Bank CA 1204 · Apr–Jun 2025.csv', sourceType: 'export', format: 'CSV', rows: 412, period: 'Apr–Jun 2025', units: '₹ (units)', twinFileId: 'f311',
      readerA: { vendor: 'claude', records: 412, status: 'done' }, readerB: { vendor: 'chatgpt', records: 412, status: 'done' }, tries: 1,
      layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] },
        tester: { pass: true, route: 'Twin format (PDF page images), ChatGPT', findings: [] } } }),
    F({ id: 'f313', name: 'Tally Day Book · Apr–Jun 2025.pdf', sourceType: 'document', format: 'PDF', pages: 38, period: 'Apr–Jun 2025', units: '₹ (units)', twinFileId: 'f314',
      readerA: { vendor: 'claude', records: 312, status: 'done' }, readerB: { vendor: 'chatgpt', records: 312, status: 'done' }, tries: 2,
      layers: {
        code: codeLayer({ 'Dates inside date blocks': 'Payment 9 (reader A) dated 10-Apr-2025 sits under the 11-Apr-2025 date block on p.3' }),
        aVsB: { pass: false, diffs: 2, list: [
          { record: 'Payment 9', field: 'date', a: '10-Apr-2025', b: '11-Apr-2025', amount: 184500, where: 'p.3 line 18' },
          { record: 'Payment 12', field: 'date', a: '17-Apr-2025', b: '18-Apr-2025', amount: 62300, where: 'p.4 line 6' }
        ] },
        twin: { pass: false, diffs: 2, list: [
          { record: 'Payment 9', field: 'date', pdf: '10-Apr-2025 (reader A)', xlsx: '11-Apr-2025', where: 'XLSX Day Book!B41' },
          { record: 'Payment 12', field: 'date', pdf: '17-Apr-2025 (reader A)', xlsx: '18-Apr-2025', where: 'XLSX Day Book!B57' }
        ] },
        tester: { pass: false, route: 'Twin format (XLSX) + page images, ChatGPT', findings: [
          { severity: 'blocking', confirmed: true, text: 'Payment 9 date: source prints 11-Apr-2025; reader A has 10-Apr-2025', where: 'p.3 line 18' },
          { severity: 'blocking', confirmed: false, text: 'Payment 12 date may belong to the 18-Apr-2025 block', where: 'p.4 line 6' },
          { severity: 'cosmetic', confirmed: true, text: 'Party name “Sample Yarn Traders” has a trailing full stop in reader B', where: 'p.2 line 11' }
        ] } } }),
    F({ id: 'f314', name: 'Tally Day Book · Apr–Jun 2025.xlsx', sourceType: 'export', format: 'XLSX', rows: 1184, period: 'Apr–Jun 2025', units: '₹ (units)', twinFileId: 'f313',
      readerA: { vendor: 'claude', records: 312, status: 'done' }, readerB: { vendor: 'chatgpt', records: 312, status: 'done' }, tries: 1,
      layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: false, diffs: 2, list: [] },
        tester: { pass: true, route: 'Twin format (PDF page images), ChatGPT', findings: [] } } }),
    F({ id: 'f315', name: 'Sales register · Q1 FY2025-26.xml', sourceType: 'export', format: 'XML', rows: 236, period: 'Apr–Jun 2025', units: '₹ (units)', twinFileId: null,
      readerA: { vendor: 'claude', records: 236, status: 'done' }, readerB: { vendor: 'chatgpt', records: 236, status: 'done' }, tries: 1,
      layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: null, diffs: 0, list: [] },
        tester: { pass: true, route: 'Different method: rebuilt GST totals from invoice lines, ChatGPT', findings: [] } } }),
    F({ id: 'f316', name: 'Purchase bill photo 0417.jpg', sourceType: 'scan', format: 'JPG', pages: 1, period: '17-Apr-2025', units: '₹', twinFileId: null, excluded: true,
      readerA: { vendor: 'claude', records: 0, status: 'cannot_extract' }, readerB: { vendor: 'chatgpt', records: 0, status: 'cannot_extract' }, tries: 1,
      note: 'Both readers refused rather than guess. Ask the client for the Tally voucher or a PDF.' })
  ];

  PG2.jobs = [];
  function addJob(j, spec) {
    spec.reviewer = j.reviewer;
    j.steps = buildSteps(spec);
    j.files = j.files || [];
    j.files.forEach(function (f) { if (!f.layers) f.layers = notRunLayers(); f.tries = f.tries || 0; f.confidence = fileConfidence(f); });
    PG2.jobs.push(j);
  }

  addJob({
    id: 'J-2026-031', clientId: 'c1', currency: 'INR', title: 'Q1 FY2025-26 cash leak review',
    problem: 'Cash in the bank fell by about a third in Q1 while sales held steady. Find where the money went and which payments look unusual.',
    owner: 'u1', reviewer: 'u4', createdAt: '2026-09-30 10:05', clockStartedAt: '2026-09-30 11:20', status: 'blocked', currentStep: 5,
    statusText: 'Blocked at the extraction gate: reader A ≠ reader B on 2 dates', files: j31files,
    questions: [], findings: [], overrides: []
  }, { current: 5, currentStatus: 'failed', vendorA: 'claude', minutes: { 1: 6, 2: 5, 3: 38, 4: 12, 5: 21 },
    overrides: { 5: { tries: 2, gate: { passed: false, checks: [
      { name: '(a) Code checks', pass: false, detail: '1 of 11 failed on Tally Day Book PDF: dates inside date blocks' },
      { name: '(b) Reader A = Reader B', pass: false, detail: '2 dates differ on Tally Day Book PDF (Payment 9, Payment 12)' },
      { name: '(c) Twin A = Twin B', pass: false, detail: 'PDF vs XLSX: the same 2 dates differ' },
      { name: '(d) Different-route tester', pass: false, detail: '1 confirmed blocking finding, 1 unconfirmed' }
    ] } }, 3: { tries: 1 } } });

  /* ---- J-2026-032: Harbor & Pine — WAITING FOR AI (reader B needs a ChatGPT session) */
  addJob({
    id: 'J-2026-032', clientId: 'c2', currency: 'USD', title: 'FY2025 margin squeeze',
    problem: 'Gross margin dropped from the high 30s to the low 30s in 2025. Which product lines and suppliers caused it?',
    owner: 'u3', reviewer: 'u5', createdAt: '2026-09-30 14:10', clockStartedAt: '2026-10-01 08:40', status: 'waiting_ai', currentStep: 4,
    statusText: 'Waiting for AI: reader B needs a ChatGPT session (vendor must differ from reader A)',
    files: [
      F({ id: 'f321', name: 'QBO General Ledger FY2025.pdf', sourceType: 'document', format: 'PDF', pages: 46, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f322',
        readerA: { vendor: 'claude', records: 2310, status: 'done' }, readerB: { vendor: 'chatgpt', records: 0, status: 'queued' } }),
      F({ id: 'f322', name: 'QBO General Ledger FY2025.xlsx', sourceType: 'export', format: 'XLSX', rows: 2388, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f321',
        readerA: { vendor: 'claude', records: 2310, status: 'done' }, readerB: { vendor: 'chatgpt', records: 0, status: 'queued' } }),
      F({ id: 'f323', name: 'Sample Community Bank checking 4471 · 2025.pdf', sourceType: 'document', format: 'PDF', pages: 24, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f324',
        readerA: { vendor: 'claude', records: 864, status: 'done' }, readerB: { vendor: 'chatgpt', records: 0, status: 'queued' } }),
      F({ id: 'f324', name: 'Sample Community Bank checking 4471 · 2025.ofx', sourceType: 'export', format: 'OFX', rows: 864, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f323',
        readerA: { vendor: 'claude', records: 864, status: 'done' }, readerB: { vendor: 'chatgpt', records: 0, status: 'queued' } })
    ], questions: [], findings: [], overrides: []
  }, { current: 4, currentStatus: 'waiting_ai', vendorA: 'claude', minutes: { 1: 5, 2: 7, 3: 0, 4: 9 },
    overrides: { 4: { gate: { passed: null, checks: [{ name: 'Reader A schema-valid', pass: true, detail: '4 of 4 files, Claude (Aswin, session 2)' }, { name: 'Reader B schema-valid', pass: null, detail: 'Queued: needs a ChatGPT session' }] } } } });

  /* ---- J-2026-033: Sample Exporter — WAITING FOR YOUR QUESTIONS (step 9) */
  addJob({
    id: 'J-2026-033', clientId: 'c1', currency: 'INR', title: 'FY2024-25 working capital and margin',
    problem: 'Profit looks fine on paper but the company keeps running short of cash. Is it receivables, stock or something else?',
    owner: 'u1', reviewer: 'u5', createdAt: '2026-09-26 09:30', clockStartedAt: '2026-09-26 10:02', status: 'waiting_you', currentStep: 9,
    statusText: 'Waiting for you: 3 questions to answer',
    files: [
      F({ id: 'f331', name: 'Tally Day Book · FY2024-25.pdf', sourceType: 'document', format: 'PDF', pages: 142, period: 'Apr 2024–Mar 2025', units: '₹ (units)', twinFileId: 'f332',
        readerA: { vendor: 'chatgpt', records: 1268, status: 'done' }, readerB: { vendor: 'claude', records: 1268, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (DOCX) + page images, Claude', findings: [{ severity: 'cosmetic', confirmed: true, text: 'Voucher type “Jrnl” spelled out as “Journal” in reader A', where: 'p.88 line 4' }] } } }),
      F({ id: 'f332', name: 'Tally Day Book · FY2024-25.docx', sourceType: 'document', format: 'DOCX', pages: 131, period: 'Apr 2024–Mar 2025', units: '₹ (units)', twinFileId: 'f331',
        readerA: { vendor: 'chatgpt', records: 1268, status: 'done' }, readerB: { vendor: 'claude', records: 1268, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (PDF page images), Claude', findings: [] } } }),
      F({ id: 'f333', name: 'Canara Bank CA 1204 · FY2024-25.pdf', sourceType: 'document', format: 'PDF', pages: 52, period: 'Apr 2024–Mar 2025', units: '₹ (units)', twinFileId: 'f334',
        readerA: { vendor: 'chatgpt', records: 1640, status: 'done' }, readerB: { vendor: 'claude', records: 1640, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (CSV) + page images, Claude', findings: [] } } }),
      F({ id: 'f334', name: 'Canara Bank CA 1204 · FY2024-25.csv', sourceType: 'export', format: 'CSV', rows: 1640, period: 'Apr 2024–Mar 2025', units: '₹ (units)', twinFileId: 'f333',
        readerA: { vendor: 'chatgpt', records: 1640, status: 'done' }, readerB: { vendor: 'claude', records: 1640, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (PDF page images), Claude', findings: [] } } }),
      F({ id: 'f335', name: 'GSTR-1 summary · FY2024-25.xlsx', sourceType: 'export', format: 'XLSX', rows: 96, period: 'Apr 2024–Mar 2025', units: '₹ (units)', twinFileId: null,
        readerA: { vendor: 'chatgpt', records: 96, status: 'done' }, readerB: { vendor: 'claude', records: 96, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: null, diffs: 0, list: [] }, tester: { pass: true, route: 'Different method: monthly totals rebuilt from invoice rows, Claude', findings: [] } } })
    ],
    questions: [
      { id: 'q1', text: 'Payments to “R. Kumar” (12 payments) — are they salary or raw-material purchases?',
        optionA: { label: 'Salary', effect: 'Staff cost rises by ₹8,64,000; gross margin rises 1.1 points' },
        optionB: { label: 'Raw-material purchase', effect: 'Cost of goods rises by ₹8,64,000; gross margin falls 1.1 points' }, answer: null, amount: 864000 },
      { id: 'q2', text: 'Money received from “Sample Exporter Holdings” — is it a loan or an investment?',
        optionA: { label: 'Loan', effect: 'Debt rises by ₹25,00,000; debt-to-equity goes from 0.62 to 0.81' },
        optionB: { label: 'Investment (equity)', effect: 'Equity rises by ₹25,00,000; debt-to-equity goes from 0.62 to 0.55' }, answer: null, amount: 2500000 },
      { id: 'q3', text: 'Stock written off in March 2025 — a one-off, or does it happen every year?',
        optionA: { label: 'One-off', effect: 'Normalised margin excludes ₹3,12,000; margin 14.2%' },
        optionB: { label: 'Recurring', effect: 'Kept in margin; margin 13.6%' }, answer: null, amount: 312000 },
      { id: 'q4', text: 'Is the freight paid to “Sample Logistics” for exports billed on to buyers?',
        optionA: { label: 'Billed on', effect: 'Freight nets to zero in margin' },
        optionB: { label: 'Absorbed', effect: 'Freight of ₹4,48,000 stays in cost of sales' }, answer: 'A', answeredBy: 'u1', amount: 448000 }
    ],
    findings: [], overrides: []
  }, { current: 9, currentStatus: 'waiting_you', vendorA: 'chatgpt', minutes: { 1: 5, 2: 6, 3: 0, 4: 16, 5: 14, 6: 2, 7: 17, 8: 4, 9: 9 },
    overrides: { 9: { gate: { passed: null, checks: [
      { name: 'Neutral wording', pass: true, detail: 'Tester (Claude) found no leading wording' },
      { name: 'Both effects shown, from code', pass: true, detail: 'All 4 effects computed by code' },
      { name: 'Every answer or default recorded', pass: null, detail: '1 of 4 answered' }
    ] } } } });

  /* ---- J-2026-034: Harbor & Pine — AT SIGN-OFF (step 14) */
  addJob({
    id: 'J-2026-034', clientId: 'c2', currency: 'USD', title: 'FY2025 cash conversion and supplier terms',
    problem: 'The business is profitable but always short of cash in Q3. Are supplier terms, customer terms or inventory the cause?',
    owner: 'u2', reviewer: 'u1', createdAt: '2026-09-24 13:00', clockStartedAt: '2026-09-24 13:35', status: 'waiting_you', currentStep: 14,
    statusText: 'Waiting for sign-off by the reviewer',
    files: [
      F({ id: 'f341', name: 'QBO General Ledger FY2025.pdf', sourceType: 'document', format: 'PDF', pages: 46, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f342',
        readerA: { vendor: 'claude', records: 2310, status: 'done' }, readerB: { vendor: 'chatgpt', records: 2310, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (XLSX) + page images, ChatGPT', findings: [] } } }),
      F({ id: 'f342', name: 'QBO General Ledger FY2025.xlsx', sourceType: 'export', format: 'XLSX', rows: 2388, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f341',
        readerA: { vendor: 'claude', records: 2310, status: 'done' }, readerB: { vendor: 'chatgpt', records: 2310, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (PDF page images), ChatGPT', findings: [] } } }),
      F({ id: 'f343', name: 'Sample Community Bank checking 4471 · 2025.pdf', sourceType: 'document', format: 'PDF', pages: 24, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f344',
        readerA: { vendor: 'claude', records: 864, status: 'done' }, readerB: { vendor: 'chatgpt', records: 864, status: 'done' }, tries: 2,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (OFX) + page images, ChatGPT', findings: [
          { severity: 'blocking', confirmed: false, text: 'Check 1042 amount may be $1,240.00 not $1,420.00 (smudged print)', where: 'p.11 line 23' },
          { severity: 'cosmetic', confirmed: true, text: 'Payee “ACH DEBIT SAMPLE FOODS” vs “Sample Foods” in reader A', where: 'p.7 line 3' }
        ] } } }),
      F({ id: 'f344', name: 'Sample Community Bank checking 4471 · 2025.ofx', sourceType: 'export', format: 'OFX', rows: 864, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f343',
        readerA: { vendor: 'claude', records: 864, status: 'done' }, readerB: { vendor: 'chatgpt', records: 864, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (PDF page images), ChatGPT', findings: [] } } }),
      F({ id: 'f345', name: 'Sales by customer FY2025.csv', sourceType: 'export', format: 'CSV', rows: 1412, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: null,
        readerA: { vendor: 'claude', records: 1412, status: 'done' }, readerB: { vendor: 'chatgpt', records: 1412, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: null, diffs: 0, list: [] }, tester: { pass: true, route: 'Different method: rebuilt monthly sales from invoice rows, ChatGPT', findings: [] } } })
    ],
    questions: [
      { id: 'q1', text: 'Transfers to “Harbor & Pine Holdings” — owner draws or intercompany loans?',
        optionA: { label: 'Owner draws', effect: 'Equity falls by $96,000; no debt change' },
        optionB: { label: 'Intercompany loan', effect: 'Receivable of $96,000 added; cash conversion cycle unchanged' }, answer: 'B', answeredBy: 'u2', amount: 96000 },
      { id: 'q2', text: 'Is the March cold-storage invoice a one-off repair or a new monthly lease?',
        optionA: { label: 'One-off repair', effect: 'Excluded from run-rate; Q3 cash gap $41,800' },
        optionB: { label: 'New monthly lease', effect: 'Run-rate adds $5,200 a month; Q3 cash gap $57,400' }, answer: null, assumption: 'A', amount: 15600 }
    ],
    findings: [
      { id: 'F1', title: 'Supplier terms shortened from 45 to 30 days in Q2', figureIds: ['dpo@FY25', 'ap@Q2'], severity: 'major' },
      { id: 'F2', title: 'Two customers pay at 68 days against 30-day terms', figureIds: ['dso@FY25', 'ar_top2@FY25'], severity: 'major' },
      { id: 'F3', title: 'Q3 stock build ahead of the holiday season ties up cash', figureIds: ['inv@Q3'], severity: 'minor' }
    ],
    overrides: [
      { step: 7, text: 'Label of “Sample Packaging Co” changed from Overheads to Cost of goods by Priya Raman', by: 'u2' }
    ]
  }, { current: 14, currentStatus: 'waiting_you', vendorA: 'claude', minutes: { 1: 5, 2: 4, 3: 0, 4: 14, 5: 19, 6: 2, 7: 12, 8: 3, 9: 11, 10: 22, 11: 14, 12: 15, 13: 4, 14: 0 },
    overrides: { 5: { tries: 2 } } });

  /* ---- J-2026-028: Sample Exporter — SHIPPED */
  addJob({
    id: 'J-2026-028', clientId: 'c4', currency: 'USD', title: 'FY2025 store-level profitability',
    problem: 'Three cafés, one kitchen. Which café actually makes money once shared kitchen costs are split fairly?',
    owner: 'u3', reviewer: 'u5', createdAt: '2026-09-15 09:00', clockStartedAt: '2026-09-15 09:40', status: 'shipped', currentStep: 15,
    statusText: 'Shipped 2026-09-16', shippedAt: '2026-09-16 11:05',
    files: [
      F({ id: 'f281', name: 'Xero GL FY2025.pdf', sourceType: 'document', format: 'PDF', pages: 33, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f282',
        readerA: { vendor: 'chatgpt', records: 1904, status: 'done' }, readerB: { vendor: 'claude', records: 1904, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (XLSX) + page images, Claude', findings: [] } } }),
      F({ id: 'f282', name: 'Xero GL FY2025.xlsx', sourceType: 'export', format: 'XLSX', rows: 1960, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f281',
        readerA: { vendor: 'chatgpt', records: 1904, status: 'done' }, readerB: { vendor: 'claude', records: 1904, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (PDF page images), Claude', findings: [] } } }),
      F({ id: 'f283', name: 'Sample Credit Union 2025.pdf', sourceType: 'document', format: 'PDF', pages: 18, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f284',
        readerA: { vendor: 'chatgpt', records: 702, status: 'done' }, readerB: { vendor: 'claude', records: 702, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (CSV) + page images, Claude', findings: [] } } }),
      F({ id: 'f284', name: 'Sample Credit Union 2025.csv', sourceType: 'export', format: 'CSV', rows: 702, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f283',
        readerA: { vendor: 'chatgpt', records: 702, status: 'done' }, readerB: { vendor: 'claude', records: 702, status: 'done' }, tries: 1,
        layers: { code: codeLayer(), aVsB: { pass: true, diffs: 0, list: [] }, twin: { pass: true, diffs: 0, list: [] }, tester: { pass: true, route: 'Twin format (PDF page images), Claude', findings: [] } } })
    ],
    questions: [
      { id: 'q1', text: 'Split shared kitchen cost by sales or by covers served?',
        optionA: { label: 'By sales', effect: 'Café 3 profit $18,400' }, optionB: { label: 'By covers', effect: 'Café 3 profit $9,700' }, answer: 'B', answeredBy: 'u3', amount: 8700 }
    ],
    findings: [{ id: 'F1', title: 'Café 3 carries the kitchen; it is profitable only by sales split', figureIds: ['cafe3_profit@FY25'], severity: 'major' }],
    overrides: []
  }, { shipped: true, current: 15, currentStatus: 'passed', vendorA: 'chatgpt', minutes: { 1: 4, 2: 5, 3: 0, 4: 11, 5: 9, 6: 2, 7: 13, 8: 3, 9: 12, 10: 21, 11: 12, 12: 14, 13: 3, 14: 18, 15: 3 } });

  /* ---- J-2026-035: Copperleaf — RUNNING at intake (direct + bank feed connected, not yet read) */
  addJob({
    id: 'J-2026-035', clientId: 'c6', currency: 'USD', title: 'FY2025 pricing and utilisation',
    problem: 'Revenue grew but profit did not. Are projects underpriced, or is staff time going unbilled?',
    owner: 'u6', reviewer: 'u4', createdAt: '2026-10-01 08:50', clockStartedAt: '2026-10-01 09:15', status: 'running', currentStep: 1,
    statusText: 'Running: intake is identifying files',
    files: [
      F({ id: 'f351', name: 'QuickBooks Online · GL FY2025 (read-only pull)', sourceType: 'direct', format: 'API', rows: 3120, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f353',
        readerA: { vendor: 'code', records: 0, status: 'pending' }, readerB: { vendor: 'n/a', records: 0, status: 'not_needed' } }),
      F({ id: 'f352', name: 'Plaid · Sample National Bank checking 2025', sourceType: 'bankfeed', format: 'API', rows: 1046, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: null,
        readerA: { vendor: 'code', records: 0, status: 'pending' }, readerB: { vendor: 'n/a', records: 0, status: 'not_needed' } }),
      F({ id: 'f353', name: 'Year-end P&L and balance sheet FY2025.pdf', sourceType: 'document', format: 'PDF', pages: 6, period: 'Jan–Dec 2025', units: '$ (units)', twinFileId: 'f351',
        readerA: { vendor: 'claude', records: 0, status: 'pending' }, readerB: { vendor: 'chatgpt', records: 0, status: 'pending' } })
    ], questions: [], findings: [], overrides: []
  }, { current: 1, currentStatus: 'running', vendorA: 'claude', minutes: { 1: 3 } });

  /* ---- computed per-job values: elapsed, confidence, lookAt */
  PG2.jobs.forEach(function (j) {
    j.elapsedMin = j.steps.filter(function (s) { return s.n > 0; }).reduce(function (a, s) { return a + (s.minutes || 0); }, 0);
    j.targetMin = { low: 120, high: 240 };
    var gate = j.steps[5];
    if (gate.status === 'locked' || (gate.status !== 'passed' && gate.status !== 'failed')) {
      j.confidence = 'not_started';
    } else {
      var used = j.files.filter(function (f) { return !f.excluded; });
      var worst = used.reduce(function (w, f) { return CONF_RANK[f.confidence] < CONF_RANK[w] ? f.confidence : w; }, 'proved_two');
      if (j.files.some(function (f) { return f.excluded; }) && CONF_RANK[worst] > CONF_RANK.needs_review) worst = 'needs_review';
      j.confidence = worst;
    }
    j.layerSummary = ['code', 'aVsB', 'twin', 'tester'].map(function (k) {
      var vals = j.files.filter(function (f) { return !f.excluded; }).map(function (f) { return f.layers[k].pass; });
      var ran = vals.filter(function (v) { return v !== null; });
      return { layer: k, passed: ran.filter(function (v) { return v === true; }).length, failed: ran.filter(function (v) { return v === false; }).length, notRun: vals.length - ran.length };
    });
  });

  /* ------------------------------------------------------------------ AI task queue (the platform makes no model calls; sessions claim tasks) */
  PG2.tasks = [
    { id: 'T-4101', jobId: 'J-2026-032', step: 4, kind: 'reader_a', vendorRequired: 'any', mustDifferFrom: null, status: 'done', claimedBy: { user: 'u1', vendor: 'claude', session: 'claude·AS·2' }, ageMin: 52, fileIds: ['f321', 'f322', 'f323', 'f324'] },
    { id: 'T-4102', jobId: 'J-2026-032', step: 4, kind: 'reader_b', vendorRequired: 'chatgpt', mustDifferFrom: 'T-4101', status: 'queued', claimedBy: null, ageMin: 31, fileIds: ['f321', 'f322'] },
    { id: 'T-4103', jobId: 'J-2026-032', step: 4, kind: 'reader_b', vendorRequired: 'chatgpt', mustDifferFrom: 'T-4101', status: 'queued', claimedBy: null, ageMin: 31, fileIds: ['f323', 'f324'] },
    { id: 'T-4096', jobId: 'J-2026-031', step: 5, kind: 'recipe', vendorRequired: 'claude', mustDifferFrom: null, status: 'claimed', claimedBy: { user: 'u2', vendor: 'claude', session: 'claude·PR·1' }, ageMin: 6, fileIds: ['f313'], note: 'Reader A fixes its date-block rule (try 3 of 3)' },
    { id: 'T-4097', jobId: 'J-2026-031', step: 5, kind: 'tester', vendorRequired: 'chatgpt', mustDifferFrom: 'T-4096', status: 'queued', claimedBy: null, ageMin: 6, fileIds: ['f313'], note: 'Re-test Payment 9 and Payment 12 by page images' },
    { id: 'T-4090', jobId: 'J-2026-031', step: 5, kind: 'tester', vendorRequired: 'chatgpt', mustDifferFrom: null, status: 'failed', claimedBy: { user: 'u3', vendor: 'chatgpt', session: 'chatgpt·DO·1' }, ageMin: 40, fileIds: ['f313'], note: 'Refused by server: report used the text layer, same route as reader B' },
    { id: 'T-4088', jobId: 'J-2026-033', step: 9, kind: 'question_writer', vendorRequired: 'chatgpt', mustDifferFrom: null, status: 'done', claimedBy: { user: 'u3', vendor: 'chatgpt', session: 'chatgpt·DO·2' }, ageMin: 95 },
    { id: 'T-4089', jobId: 'J-2026-033', step: 9, kind: 'tester', vendorRequired: 'claude', mustDifferFrom: 'T-4088', status: 'done', claimedBy: { user: 'u1', vendor: 'claude', session: 'claude·AS·1' }, ageMin: 88 },
    { id: 'T-4105', jobId: 'J-2026-033', step: 10, kind: 'analyst', vendorRequired: 'any', mustDifferFrom: null, status: 'queued', claimedBy: null, ageMin: 2, note: 'Areas not affected by open questions may start' },
    { id: 'T-4106', jobId: 'J-2026-033', step: 10, kind: 'blind_analyst', vendorRequired: 'any', mustDifferFrom: 'T-4105', status: 'queued', claimedBy: null, ageMin: 2, note: 'Vendor set when the analyst task is claimed' },
    { id: 'T-4107', jobId: 'J-2026-035', step: 1, kind: 'tester', vendorRequired: 'any', mustDifferFrom: null, status: 'claimed', claimedBy: { user: 'u1', vendor: 'chatgpt', session: 'chatgpt·AS·1' }, ageMin: 4, note: 'Open first and last page of each file; state period, account, units' },
    { id: 'T-4080', jobId: 'J-2026-034', step: 13, kind: 'tester', vendorRequired: 'chatgpt', mustDifferFrom: null, status: 'done', claimedBy: { user: 'u5', vendor: 'chatgpt', session: 'chatgpt·SW·1' }, ageMin: 610 },
    { id: 'T-4081', jobId: 'J-2026-034', step: 12, kind: 'writer', vendorRequired: 'claude', mustDifferFrom: null, status: 'done', claimedBy: { user: 'u2', vendor: 'claude', session: 'claude·PR·1' }, ageMin: 640 },
    { id: 'T-4082', jobId: 'J-2026-034', step: 11, kind: 'red_team', vendorRequired: 'chatgpt', mustDifferFrom: null, status: 'done', claimedBy: { user: 'u3', vendor: 'chatgpt', session: 'chatgpt·DO·1' }, ageMin: 700 }
  ];
  PG2.taskKindText = { reader_a: 'Reader A', reader_b: 'Reader B', tester: 'Tester', recipe: 'Recipe', label_vote: 'Label vote', analyst: 'Analyst', blind_analyst: 'Blind analyst', red_team: 'Red team', writer: 'Writer', question_writer: 'Question writer' };

  /* ------------------------------------------------------------------ locked ledger records for Explore (seeded, deterministic) */
  function rng(seed) { var s = seed >>> 0; return function () { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; }
  function genLedger(jobId, seed, cfg) {
    var R = rng(seed), out = [];
    for (var i = 0; i < cfg.count; i++) {
      var p = cfg.parties[Math.floor(R() * cfg.parties.length)];
      var dir = p[2];
      var amt = Math.round((p[3] + R() * p[4]) / cfg.round) * cfg.round;
      var m = cfg.months[Math.floor(i * cfg.months.length / cfg.count)];
      var day = 1 + Math.floor(R() * 27);
      var file = cfg.files[i % cfg.files.length];
      out.push({ id: jobId + '-R' + String(i + 1).padStart(4, '0'), date: m + '-' + String(day).padStart(2, '0'),
        voucher: (dir === 'out' ? 'Pmt ' : 'Rcpt ') + (100 + i), party: p[0], category: p[1], dir: dir, amount: amt,
        fileId: file.id, where: file.kind === 'pdf' ? ('p.' + (2 + Math.floor(i / 3)) + ' line ' + (4 + (i * 7) % 30)) : (file.sheet + '!B' + (12 + i * 2)),
        twinFileId: file.twin, readers: cfg.readers, checks: ['Control totals', 'Line footing', 'Dates inside date blocks', 'Reader A = Reader B', file.twin ? 'Twin A = Twin B' : 'Single source', 'Different-route tester'] });
    }
    out.sort(function (a, b) { return a.date < b.date ? -1 : 1; });
    return out;
  }
  PG2.ledger = {
    'J-2026-033': genLedger('J-2026-033', 33, { count: 36, round: 100, months: ['2024-04', '2024-06', '2024-08', '2024-10', '2024-12', '2025-02'],
      readers: ['chatgpt', 'claude'], files: [{ id: 'f331', kind: 'pdf', twin: 'f332' }, { id: 'f333', kind: 'pdf', twin: 'f334' }],
      parties: [['Sample Yarn Traders', 'Raw material', 'out', 80000, 260000], ['Sample Dyeing Works', 'Job work', 'out', 40000, 120000], ['R. Kumar', 'Unlabelled (question q1)', 'out', 60000, 24000],
        ['Sample Logistics', 'Freight', 'out', 20000, 60000], ['Buyer: Sample Imports GmbH', 'Export sales', 'in', 300000, 900000], ['Buyer: Sample Retail UK Ltd', 'Export sales', 'in', 200000, 700000],
        ['Sample Exporter Holdings', 'Unlabelled (question q2)', 'in', 500000, 500000], ['Electricity board', 'Utilities', 'out', 30000, 30000], ['Staff salaries', 'Salaries', 'out', 220000, 60000]] }),
    'J-2026-034': genLedger('J-2026-034', 34, { count: 36, round: 1, months: ['2025-01', '2025-03', '2025-05', '2025-07', '2025-09', '2025-11'],
      readers: ['claude', 'chatgpt'], files: [{ id: 'f341', kind: 'pdf', twin: 'f342' }, { id: 'f343', kind: 'pdf', twin: 'f344' }, { id: 'f345', kind: 'csv', twin: null, sheet: 'Sales' }],
      parties: [['Sample Olive Growers Co', 'Cost of goods', 'out', 4000, 16000], ['Sample Packaging Co', 'Cost of goods (override)', 'out', 1500, 5000], ['Cold-storage landlord', 'Rent (question q2)', 'out', 5200, 0],
        ['Sample Freight Lines', 'Freight', 'out', 900, 3200], ['Customer: Sample Market Group', 'Sales', 'in', 9000, 26000], ['Customer: Sample Grocers', 'Sales', 'in', 5000, 18000],
        ['Payroll', 'Salaries', 'out', 21000, 4000], ['Harbor & Pine Holdings', 'Intercompany loan (q1)', 'out', 8000, 0]] })
  };
  PG2.ledger['J-2026-028'] = genLedger('J-2026-028', 28, { count: 24, round: 1, months: ['2025-02', '2025-05', '2025-08', '2025-11'],
    readers: ['chatgpt', 'claude'], files: [{ id: 'f281', kind: 'pdf', twin: 'f282' }, { id: 'f283', kind: 'pdf', twin: 'f284' }],
    parties: [['Sample Flour Mill', 'Cost of goods', 'out', 1200, 3800], ['Café sales (card)', 'Sales', 'in', 6000, 9000], ['Kitchen lease', 'Rent', 'out', 7500, 0], ['Payroll', 'Salaries', 'out', 14000, 3000]] });

  /* ------------------------------------------------------------------ cross-source reconciliation (Explore) — totals computed */
  function recon(o) {
    var uL = o.unmatched.filter(function (u) { return u.side === 'left'; }), uR = o.unmatched.filter(function (u) { return u.side === 'right'; });
    var sum = function (a) { return a.reduce(function (s, u) { return s + u.amount; }, 0); };
    o.left.total = o.matched.amount + sum(uL); o.left.count = o.matched.count + uL.length;
    o.right.total = o.matched.amount + sum(uR); o.right.count = o.matched.count + uR.length;
    o.difference = o.left.total - o.right.total;
    o.unmatchedTotal = { left: sum(uL), right: sum(uR) };
    return o;
  }
  PG2.recon = [
    recon({ id: 'R1', jobId: 'J-2026-033', name: 'Ledger vs bank', currency: 'INR',
      left: { label: 'Tally bank ledger (Canara 1204)', fileId: 'f331' }, right: { label: 'Canara Bank statement', fileId: 'f333' },
      matched: { count: 1631, amount: 418642300 },
      unmatched: [
        { side: 'left', date: '2025-03-29', ref: 'Pmt 1198', party: 'Sample Dyeing Works', amount: 142000, reason: 'Cheque issued, not yet presented (cleared 3-Apr-2025)' },
        { side: 'left', date: '2025-03-31', ref: 'Jrnl 412', party: 'Interest accrual', amount: 18450, reason: 'Book entry with no bank movement' },
        { side: 'right', date: '2024-11-14', ref: 'NEFT 88231', party: 'Bank charges', amount: 2360, reason: 'Not booked in Tally' },
        { side: 'right', date: '2025-01-09', ref: 'IMPS 55102', party: 'R. Kumar', amount: 72000, reason: 'Bank shows payment; ledger has none on this date' },
        { side: 'left', date: '2025-02-21', ref: 'Rcpt 884', party: 'Sample Exporter Holdings', amount: 1000000, reason: 'Ledger date 21-Feb; bank shows 20-Feb. Amount matches; date differs by one day' },
        { side: 'right', date: '2025-02-20', ref: 'RTGS 10477', party: 'Sample Exporter Holdings', amount: 1000000, reason: 'Bank date 20-Feb; ledger shows 21-Feb. Date differs by one day' }
      ] }),
    recon({ id: 'R2', jobId: 'J-2026-033', name: 'Sales vs GST', currency: 'INR',
      left: { label: 'Sales register (Tally)', fileId: 'f331' }, right: { label: 'GSTR-1 summary', fileId: 'f335' },
      matched: { count: 92, amount: 286415000 },
      unmatched: [
        { side: 'left', date: '2025-03-30', ref: 'Inv 2291', party: 'Buyer: Sample Retail UK Ltd', amount: 640000, reason: 'Invoice in March sales, filed in April GSTR-1' },
        { side: 'right', date: '2024-09-12', ref: 'Amend 7', party: 'Credit note amendment', amount: 85000, reason: 'Credit note filed in GST, not in sales register' }
      ] }),
    recon({ id: 'R3', jobId: 'J-2026-034', name: 'Ledger vs bank', currency: 'USD',
      left: { label: 'QBO checking 4471 ledger', fileId: 'f341' }, right: { label: 'Sample Community Bank statement', fileId: 'f343' },
      matched: { count: 858, amount: 6418220 },
      unmatched: [
        { side: 'left', date: '2025-12-30', ref: 'Check 1188', party: 'Sample Olive Growers Co', amount: 14250, reason: 'Outstanding check at year end' },
        { side: 'right', date: '2025-06-03', ref: 'Check 1042', party: 'Sample Freight Lines', amount: 1420, reason: 'Amount under review: tester reads $1,240 (unconfirmed)' },
        { side: 'right', date: '2025-08-29', ref: 'ACH', party: 'Bank service fee', amount: 45, reason: 'Not booked in QBO' }
      ] }),
    recon({ id: 'R4', jobId: 'J-2026-034', name: 'Sales vs sales tax', currency: 'USD',
      left: { label: 'Sales by customer (CSV)', fileId: 'f345' }, right: { label: 'Sales tax returns (from GL)', fileId: 'f341' },
      matched: { count: 1404, amount: 4812600 },
      unmatched: [
        { side: 'left', date: '2025-07-15', ref: 'Inv 7710', party: 'Customer: Sample Market Group', amount: 22400, reason: 'Wholesale resale certificate on file: exempt' }
      ] })
  ];

  /* ------------------------------------------------------------------ audit log (includes REFUSED rows) */
  PG2.audit = [
    { time: '2026-10-01 09:41', user: 'u1', action: 'Task claimed', entity: 'T-4107 · J-2026-035', detail: 'Intake tester claimed by ChatGPT session chatgpt·AS·1', outcome: 'ok' },
    { time: '2026-10-01 09:35', user: 'u2', action: 'Task claimed', entity: 'T-4096 · J-2026-031', detail: 'Recipe fix (try 3 of 3) claimed by Claude session claude·PR·1', outcome: 'ok' },
    { time: '2026-10-01 09:32', user: 'u1', action: 'Sign-off attempted', entity: 'J-2026-031', detail: 'Refused: you ran this job. Maker–checker: the owner cannot sign off.', outcome: 'refused' },
    { time: '2026-10-01 09:20', user: 'u1', action: 'Step unlock attempted', entity: 'J-2026-031 · step 6', detail: 'Refused: extraction gate not passed. A gate cannot be skipped.', outcome: 'refused' },
    { time: '2026-10-01 09:15', user: 'u6', action: 'Clock started', entity: 'J-2026-035', detail: 'All files in: QBO pull, Plaid feed, 1 PDF', outcome: 'ok' },
    { time: '2026-10-01 09:01', user: 'u3', action: 'Tester report submitted', entity: 'T-4090 · J-2026-031', detail: 'Refused: tester used the text layer of the PDF, the same route as reader B', outcome: 'refused' },
    { time: '2026-10-01 08:58', user: 'u2', action: 'Reader B claim attempted', entity: 'T-4102 · J-2026-032', detail: 'Refused: reader B must run on ChatGPT; reader A ran on Claude', outcome: 'refused' },
    { time: '2026-10-01 08:49', user: 'u1', action: 'Reader A done', entity: 'T-4101 · J-2026-032', detail: '4 files, 3,174 records, Claude session claude·AS·2', outcome: 'ok' },
    { time: '2026-10-01 08:40', user: 'u3', action: 'Clock started', entity: 'J-2026-032', detail: 'All 4 files in', outcome: 'ok' },
    { time: '2026-09-30 17:20', user: 'u5', action: 'AI connected', entity: 'Sam Whitfield · ChatGPT', detail: 'ChatGPT Pro connected to the Tivor MCP server', outcome: 'ok' },
    { time: '2026-09-30 16:02', user: 'u1', action: 'Extraction gate failed', entity: 'J-2026-031 · step 5', detail: 'Try 2 of 3: reader A ≠ reader B on 2 dates (Payment 9, Payment 12)', outcome: 'ok' },
    { time: '2026-09-30 15:40', user: 'u4', action: 'Settings change attempted', entity: 'Retry limit', detail: 'Refused: settings are admin only', outcome: 'refused' },
    { time: '2026-09-30 11:20', user: 'u1', action: 'Clock started', entity: 'J-2026-031', detail: 'All 6 files in', outcome: 'ok' },
    { time: '2026-09-29 18:02', user: 'u2', action: 'AI session expired', entity: 'Priya Raman · ChatGPT', detail: 'Reconnect needed', outcome: 'ok' },
    { time: '2026-09-29 14:12', user: 'u2', action: 'Label overridden', entity: 'J-2026-034 · step 7', detail: '“Sample Packaging Co”: Overheads → Cost of goods', outcome: 'ok' },
    { time: '2026-09-26 12:30', user: 'u1', action: 'Question answered', entity: 'J-2026-033 · q4', detail: 'Freight billed on to buyers (option A)', outcome: 'ok' },
    { time: '2026-09-24 10:15', user: 'u1', action: 'User invited', entity: 'Kavya Nair', detail: 'Role: analyst', outcome: 'ok' },
    { time: '2026-09-16 11:05', user: 'u5', action: 'Job shipped', entity: 'J-2026-028', detail: 'Dashboard deployed behind login; hashes match', outcome: 'ok' },
    { time: '2026-09-16 10:48', user: 'u5', action: 'Signed off', entity: 'J-2026-028', detail: 'Password + one-time code. Reviewer is not the owner.', outcome: 'ok' },
    { time: '2026-09-16 10:31', user: 'u3', action: 'Sign-off attempted', entity: 'J-2026-028', detail: 'Refused: you ran this job. Maker–checker: the owner cannot sign off.', outcome: 'refused' }
  ];
  PG2.jobs.forEach(function (j) { j.audit = PG2.audit.filter(function (a) { return a.entity.indexOf(j.id) > -1; }); });

  /* ------------------------------------------------------------------ step 7 label queue + step 11 judgment calls (parity gaps 5 and 6) */
  /* Labels where the 3 votes were not unanimous, largest money first (pg_label_queue / pg_label_decide). */
  PG2.labelQueue = {
    'J-2026-033': [
      { id: 'L-331', name: 'Sample Logistics', amount: 1840000, txns: 46, votes: 'Claude 2 · ChatGPT 1', options: ['Freight on exports', 'Overheads'], chosen: 'Freight on exports', by: 'Unanimity not reached; decided by you at step 7' },
      { id: 'L-332', name: 'Sample Dyeing Works', amount: 1215000, txns: 31, votes: 'Claude 2 · ChatGPT 1', options: ['Cost of goods', 'Repairs'], chosen: 'Cost of goods', by: 'Decided by you at step 7' },
      { id: 'L-333', name: 'Canara Bank charges', amount: 86400, txns: 12, votes: 'Claude 2 · ChatGPT 1', options: ['Bank charges', 'Interest'], chosen: 'Bank charges', by: 'Decided by you at step 7' }
    ]
  };
  /* Step 11 red-team issues that need a human (pg_issues / pg_issue_judge). No model can close one. */
  PG2.issues = [
    { id: 'I-341', jobId: 'J-2026-034', claim: 'Supplier-terms saving assumes all 14 suppliers accept 45 days; only 9 have signed terms on file.', raisedBy: 'Red team (ChatGPT)', decision: 'Keep the finding, state the 9-supplier figure as the base case', by: 'u2', status: 'judged' },
    { id: 'I-342', jobId: 'J-2026-034', claim: 'December inventory count is a single-source XLSX; the cash-conversion figure depends on it.', raisedBy: 'Red team (ChatGPT)', decision: 'Ship marked single source; listed for the reviewer', by: 'u2', status: 'judged' },
    { id: 'I-281', jobId: 'J-2026-028', claim: 'Store 3 rent includes a one-off deposit that inflates its loss.', raisedBy: 'Red team (Claude)', decision: 'Exclude the deposit; recomputed by code', by: 'u3', status: 'judged' }
  ];

  /* ------------------------------------------------------------------ settings (admin) */
  PG2.settings = {
    retryLimit: 3, writerRetryLimit: 2, testerDateSample: 30, freezeSample: 20, recomputeSample: 10,
    singleSourcePolicy: 'proceed', unprovenPolicy: 'ship_marked', moneyTolerance: 0,
    allowedConnectors: ['qbo', 'xero', 'netsuite', 'zoho', 'tally', 'plaid', 'aa'],
    password: { minLength: 14, rotateDays: 0, otp: 'Authenticator app (6 digits)', otpForSignoff: true, sessionHours: 12 }
  };

  /* ------------------------------------------------------------------ helpers */
  PG2.user = function (id) { for (var i = 0; i < PG2.users.length; i++) if (PG2.users[i].id === id) return PG2.users[i]; return null; };
  PG2.userName = function (id) { if (id === 'code') return 'Code'; if (id === 'server') return 'Server'; var u = PG2.user(id); return u ? u.name : (id || '—'); };
  PG2.client = function (id) { for (var i = 0; i < PG2.clients.length; i++) if (PG2.clients[i].id === id) return PG2.clients[i]; return null; };
  PG2.job = function (id) { for (var i = 0; i < PG2.jobs.length; i++) if (PG2.jobs[i].id === id) return PG2.jobs[i]; return null; };
  PG2.file = function (jobId, fileId) { var j = PG2.job(jobId); if (!j) return null; for (var i = 0; i < j.files.length; i++) if (j.files[i].id === fileId) return j.files[i]; return null; };
  PG2.sourceType = function (key) { for (var i = 0; i < PG2.sourceTypes.length; i++) if (PG2.sourceTypes[i].key === key) return PG2.sourceTypes[i]; return null; };
  PG2.tasksFor = function (jobId) { return PG2.tasks.filter(function (t) { return t.jobId === jobId; }); };

  /* client.jobs computed from jobs */
  PG2.clients.forEach(function (c) { c.jobs = PG2.jobs.filter(function (j) { return j.clientId === c.id; }).map(function (j) { return j.id; }); });
  /* user.activeJobs computed: owned or reviewing, not shipped */
  PG2.users.forEach(function (u) { u.activeJobs = PG2.jobs.filter(function (j) { return j.status !== 'shipped' && (j.owner === u.id || j.reviewer === u.id); }).length; });

  /* team AI capacity: sessions online per vendor, from connected users */
  PG2.capacity = function () {
    var c = { claude: { users: 0, sessions: 0 }, chatgpt: { users: 0, sessions: 0 } };
    PG2.users.forEach(function (u) { ['claude', 'chatgpt'].forEach(function (v) { var a = u.ai[v]; if (a.status === 'connected') { c[v].users++; c[v].sessions += a.sessions; } }); });
    c.totalSessions = c.claude.sessions + c.chatgpt.sessions;
    c.queued = PG2.tasks.filter(function (t) { return t.status === 'queued'; }).length;
    c.claimed = PG2.tasks.filter(function (t) { return t.status === 'claimed'; }).length;
    c.queuedByVendor = { claude: 0, chatgpt: 0, any: 0 };
    PG2.tasks.forEach(function (t) { if (t.status === 'queued') c.queuedByVendor[t.vendorRequired]++; });
    return c;
  };

  /* “what to look at” list for sign-off (step 14), computed from the job */
  PG2.lookAt = function (j) {
    if (typeof j === 'string') j = PG2.job(j);
    var out = [];
    j.files.forEach(function (f) {
      if (f.confidence === 'unproven') out.push({ kind: 'unproven', text: f.name + (f.excluded ? ': could not be read; excluded' : ': failed after 3 tries'), where: f.id });
      if (!f.excluded && f.layers.twin.pass === null && f.layers.code.pass !== null) out.push({ kind: 'single_source', text: f.name + ': single source, no twin format', where: f.id });
      f.layers.tester.findings.forEach(function (x) { if (x.severity === 'blocking' && !x.confirmed) out.push({ kind: 'unconfirmed', text: x.text, where: f.name + ' · ' + x.where }); });
    });
    j.questions.forEach(function (q) { if (!q.answer) out.push({ kind: 'assumption', text: q.text + (q.assumption ? ' — assumed: ' + q['option' + q.assumption].label : ' — unanswered'), where: 'Question ' + q.id }); });
    (j.overrides || []).forEach(function (o) { out.push({ kind: 'override', text: o.text, where: 'Step ' + o.step }); });
    return out;
  };
  PG2.lookAtKindText = { unproven: 'Unproven area', assumption: 'Assumption', override: 'Override', unconfirmed: 'Unconfirmed finding', single_source: 'Single source' };

  window.PG2 = PG2;
})();
