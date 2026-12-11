/* ============================================================================
   Tivor — mockup data + helpers  ->  window.PG
   Sample company: Sample Exporter Pvt Ltd (fictional). Every rupee value is stored in RUPEES.
   Monochrome mockups: this file holds data only, no colour.
   Rules of this file
     - Totals are COMPUTED from parts (moneyIn = Σ inSplit, moneyOut = Σ outSplit, ...).
     - Every Figure = { v, tag: V|D|A, prov } and every prov id exists in PG.prov.
     - PG.selfTest() returns [] when every invariant holds.
   ========================================================================== */
(function () {
  'use strict';
  var root = (typeof window !== 'undefined') ? window : (typeof globalThis !== 'undefined' ? globalThis : this);
  var PG = {};

  /* ---------------------------------------------------------------- utilities */
  function fnv(str, seed) {
    var h = (seed == null ? 2166136261 : seed) >>> 0;
    for (var i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
    return h >>> 0;
  }
  function hex(str, len) {           // deterministic pseudo-hash, presentation only
    var out = '', s = 0;
    while (out.length < len) { s = fnv(str + '|' + s, (2166136261 + s) >>> 0); out += ('00000000' + s.toString(16)).slice(-8); }
    return out.slice(0, len);
  }
  function prng(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  /* largest-remainder allocation: integers that sum EXACTLY to total */
  function alloc(total, weights) {
    var sw = 0, i;
    for (i = 0; i < weights.length; i++) sw += weights[i];
    var out = [], fr = [], used = 0;
    for (i = 0; i < weights.length; i++) {
      var x = total * weights[i] / sw, f = Math.floor(x);
      out.push(f); fr.push({ i: i, r: x - f }); used += f;
    }
    fr.sort(function (a, b) { return (b.r - a.r) || (a.i - b.i); });
    for (i = 0; i < total - used; i++) out[fr[i].i]++;
    return out;
  }
  function isNum(n) { return typeof n === 'number' && isFinite(n); }
  function pad(n, w) { var s = String(n); while (s.length < w) s = '0' + s; return s; }
  function clone(o) { return JSON.parse(JSON.stringify(o)); }
  function sumNums(arr) {
    var t = 0;
    for (var i = 0; i < arr.length; i++) { var x = arr[i]; t += (x && typeof x === 'object') ? (x.v != null ? x.v : (x.amt ? x.amt.v : 0)) : (x || 0); }
    return t;
  }

  /* ------------------------------------------------------------ number formats */
  var MINUS = '−';
  function grp(n) {                  // Indian grouping of a non-negative integer
    var s = String(Math.round(n));
    if (s.length <= 3) return s;
    return s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',' + s.slice(-3);
  }
  function signOf(n, rounded) { return (n < 0 && rounded > 0) ? MINUS : ''; }
  PG.fmtNum = function (n) {
    if (!isNum(n)) return '—';
    var r = Math.round(Math.abs(n));
    return signOf(n, r) + grp(r);
  };
  PG.fmtINR = function (n) {
    if (!isNum(n)) return '—';
    var r = Math.round(Math.abs(n));
    return signOf(n, r) + '₹' + grp(r);
  };
  PG.fmtL = function (n) {
    if (!isNum(n)) return '—';
    var r = Math.round(Math.abs(n) / 1e5 * 10 + 1e-7) / 10, t = r.toFixed(1).split('.');
    return signOf(n, r) + '₹' + grp(+t[0]) + '.' + t[1] + ' L';
  };
  PG.fmtCr = function (n) {
    if (!isNum(n)) return '—';
    var r = Math.round(Math.abs(n) / 1e7 * 100 + 1e-6) / 100, t = r.toFixed(2).split('.');
    return signOf(n, r) + '₹' + grp(+t[0]) + '.' + t[1] + ' Cr';
  };
  PG.pct = function (n, d, dp) {
    if (!isNum(n) || !isNum(d) || d === 0) return '—';
    dp = dp == null ? 1 : dp;
    var v = n / d * 100, r = Math.round(Math.abs(v) * Math.pow(10, dp) + 1e-7) / Math.pow(10, dp);
    return signOf(v, r) + r.toFixed(dp) + '%';
  };
  PG.fmtSigned = function (n, fmt) {           // '+₹2.7 L' / '−₹2.7 L'
    var f = fmt === 'INR' ? PG.fmtINR : fmt === 'Cr' ? PG.fmtCr : PG.fmtL;
    if (!isNum(n)) return '—';
    var s = f(n);
    return (n > 0 && s.charAt(0) !== MINUS) ? '+' + s : s;
  };
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  PG.fmtDate = function (iso) {               // '2026-01-21' -> '21 Jan 2026'
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
    return m ? (+m[3]) + ' ' + MON[+m[2] - 1] + ' ' + m[1] : String(iso || '');
  };
  PG.months = ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar'];

  /* --------------------------------------------------------------- provenance */
  var PROV = PG.prov = {};
  var FILE_SHA = {};
  function shaOf(file) { return FILE_SHA[file] || (FILE_SHA[file] = hex('file:' + file, 8)); }
  /* prov(id, o): register a provenance entry. Extra fields beyond the contract: metric, fn, control, inputs, largest, caveat. */
  function prov(id, o) {
    o = o || {};
    if (PROV[id]) throw new Error('duplicate prov id ' + id);
    PROV[id] = {
      file: o.file || null, sheet: o.sheet || null, cell: o.cell || null, voucher: o.voucher || null, page: o.page || null,
      sha: shaOf(o.file || 'fact-model/fm-1.3.0/efm.json'), rule: o.rule || null, records: o.records || 0, note: o.note || '',
      metric: o.metric || null, fn: o.fn || null, control: o.control || null, inputs: o.inputs || [],
      largest: o.largest || null, caveat: o.caveat || null
    };
    return id;
  }
  function F(v, tag, p) { return { v: v, tag: tag, prov: p }; }
  var FM_FILE = 'fact-model/fm-1.3.0/efm.json';

  /* Parser rules the extractor can cite (used by prov.rule) */
  PG.parserRules = {
    'TALLY-01': 'Transaction found in a paragraph outside any table; recovered as a record.',
    'TALLY-02': 'Amount printed in both the Debit and the Credit column; counted once, on the side marked By/To.',
    'TALLY-03': 'One table row held two transactions; split into two records.',
    'TALLY-04': 'By/To marker sits in a different column (5, 6 or 7-column rows); position detected per row.',
    'TALLY-05': '"(as per details)" composite row replaced by its sub-lines; the composite total is never added.',
    'TALLY-06': 'Brought-forward / carried-over row; cumulative, excluded from every sum.',
    'TALLY-07': 'Voucher number glued to the amount (for example "5015,45,049.00"); split using the voucher sequence and the running balance.',
    'TALLY-08': 'Closing balance printed only in a paragraph; read from the paragraph and tied to the running balance.',
    'XLS-01': 'Stray value in a totals row inside a SUM range; row excluded and raised as a fork.',
    'XLS-02': 'Date typo (for example 13.03.20026); flagged, never auto-corrected.',
    'XLS-03': 'Container or drum count found only in the free-text description, for example "(96 Drums)".'
  };

  /* ------------------------------------------------------- calendar + seed data */
  var CAL = {
    FY24: { label: 'FY 2023-24', short: 'FY24', from: '2023-04-01', to: '2024-03-31', ftag: 'FY2023-24', partial: false, monthsElapsed: 12 },
    FY25: { label: 'FY 2024-25', short: 'FY25', from: '2024-04-01', to: '2025-03-31', ftag: 'FY2024-25', partial: false, monthsElapsed: 12 },
    FY26: { label: 'FY 2025-26', short: 'FY26', from: '2025-04-01', to: '2026-03-31', ftag: 'FY2025-26', partial: false, monthsElapsed: 12 },
    Q1FY27: { label: 'Q1 FY 2026-27', short: 'Q1 FY27', from: '2026-04-01', to: '2026-06-30', ftag: 'Q1FY2026-27', partial: true, monthsElapsed: 3 }
  };
  PG.periods = ['FY24', 'FY25', 'FY26', 'Q1FY27'];
  PG.consolidatedPeriods = ['FY24', 'FY25', 'FY26'];
  PG.calendar = CAL;

  /* Rupee seeds (synthetic, RT-22). The seeds are chosen so that FY26 matches docs/20-ui-design.md section 4:
       31,18,207 + 8,42,63,915 - 8,40,09,388 = 33,72,734 ; in = 431.9 + 127.4 + 283.3 L ; out = 352.7 + 104.6 + 382.8 L ;
       revenue 401.5 - operating spend 382.8 - interest 26.9 = -8.2 (all in Lakh). */
  var SEED = {
    FY24: {
      open: 2204915, close: 2761340, revenue: 34620415, opSpend: 31847220, interest: 1964880,
      tradeIn: 29583525, relIn: 7120000, relOut: 7915000,
      fac: [['Packing credit', 17850000, 14300000], ['Cash credit', 7240000, 5690000], ['Term loan', 3500000, 3020000], ['Unsecured business loan', 0, 0]],
      containers: 27, invoices: 44, bankRecords: 4206, salesRows: 68,
      custW: [21, 22, 12, 9, 8, 6, 7, 5, 4, 3.5, 0],
      revW: [5.1, 6.0, 6.7, 7.3, 8.0, 8.8, 9.6, 10.6, 11.2, 11.9, 7.4, 7.4],
      spW: [7.4, 7.6, 7.9, 8.1, 8.3, 8.6, 8.9, 9.0, 9.2, 9.0, 8.2, 7.8],
      indiv: [['M. Karthikeyan', 'Karthi A/c', 205000, 5], ['S. Anitha', 'Anitha A/c', 176000, 4]],
      indivOk: [['Balasubramanian', 'Bala A/c', 980000, 16, 'Raw-material broker (fork F-07)', 'Gherkin & vegetable purchases'], ['G. Saravanan', 'Saravanan Transport', 510000, 11, 'Owner-operator transporter', 'Inland transport, factory to port']],
      pays: [
        ['2023-11-09', 'Sample Engineering Works', 'Related party', 'Pmt-0703', 1180000],
        ['2024-01-18', 'Sri Lakshmi Vegetable Traders', 'Farmer purchases', 'Pmt-0918', 1150000],
        ['2023-09-27', 'Amirthaa Barrel Works', 'Barrels & drums', 'Pmt-0561', 1020000],
        ['2024-02-13', 'Term Loan A/c (TL-4471)', 'Loan repayment', 'Pmt-1004', 980000],
        ['2023-12-04', 'Coastal Logistics Pvt Ltd', 'Inland transport', 'Pmt-0806', 905000],
        ['2023-10-19', 'Agri Growers Cooperative', 'Farmer purchases', 'Pmt-0640', 860000],
        ['2023-07-12', 'Pearl Salt & Chemicals', 'Brine ingredients', 'Pmt-0322', 790000],
        ['2023-08-22', 'State Electricity Board (HT bill)', 'Power & fuel', 'Pmt-0447', 745000],
        ['2024-03-05', 'Packing Credit A/c (PC-3306): interest', 'Interest', 'Pmt-1079', 690000],
        ['2023-06-30', 'Cash Credit A/c (CC-2210)', 'Loan repayment', 'Pmt-0268', 640000]
      ],
      rcpts: [['2024-02-06', 'Harlan Provisions Inc.', 'Rct-0871', 3120000], ['2023-12-14', 'Nordmann Feinkost GmbH', 'Rct-0702', 2960000], ['2024-03-12', 'Harlan Provisions Inc.', 'Rct-0955', 2810000], ['2023-10-31', 'Sato Trading Co. Ltd', 'Rct-0488', 2440000], ['2023-08-08', 'Nordmann Feinkost GmbH', 'Rct-0301', 2290000]]
    },
    FY25: {
      open: 2761340, close: 3118207, revenue: 37562415, opSpend: 35904660, interest: 3092410,
      tradeIn: 31533937, relIn: 9860000, relOut: 9120000,
      fac: [['Packing credit', 24300000, 19050000], ['Cash credit', 8150000, 5180000], ['Term loan', 0, 3640000], ['Unsecured business loan', 2500000, 0]],
      containers: 29, invoices: 49, bankRecords: 4871, salesRows: 78,
      custW: [24, 19, 12, 10, 8, 6, 6, 5, 4, 3.5, 2.5],
      revW: [5.4, 6.2, 6.6, 7.6, 8.2, 8.7, 9.4, 10.8, 11.6, 11.7, 7.0, 6.8],
      spW: [7.6, 7.8, 8.0, 8.3, 8.4, 8.6, 9.0, 9.2, 9.3, 9.0, 7.9, 7.5],
      indiv: [['M. Karthikeyan', 'Karthi A/c', 268000, 6], ['S. Anitha', 'Anitha A/c', 214000, 4], ['P. Dhanalakshmi', 'Dhanam A/c', 150500, 3]],
      indivOk: [['Balasubramanian', 'Bala A/c', 1240000, 19, 'Raw-material broker (fork F-07)', 'Gherkin & vegetable purchases'], ['G. Saravanan', 'Saravanan Transport', 590000, 12, 'Owner-operator transporter', 'Inland transport, factory to port']],
      pays: [
        ['2024-11-26', 'Sample Engineering Works', 'Related party', 'Pmt-0774', 1640000],
        ['2025-01-14', 'Sri Lakshmi Vegetable Traders', 'Farmer purchases', 'Pmt-0952', 1310000],
        ['2025-02-11', 'Term Loan A/c (TL-4471)', 'Loan repayment', 'Pmt-1051', 1250000],
        ['2024-10-08', 'Amirthaa Barrel Works', 'Barrels & drums', 'Pmt-0612', 1120000],
        ['2025-03-07', 'Cash Credit A/c (CC-2210)', 'Loan repayment', 'Pmt-1166', 1004000],
        ['2024-12-17', 'Coastal Logistics Pvt Ltd', 'Inland transport', 'Pmt-0869', 935000],
        ['2024-09-30', 'Packing Credit A/c (PC-3306): interest', 'Interest', 'Pmt-0688', 890000],
        ['2024-07-16', 'State Electricity Board (HT bill)', 'Power & fuel', 'Pmt-0401', 812500],
        ['2024-08-21', 'Pearl Salt & Chemicals', 'Brine ingredients', 'Pmt-0503', 760000],
        ['2025-01-29', 'Agri Growers Cooperative', 'Farmer purchases', 'Pmt-1001', 704000]
      ],
      rcpts: [['2025-01-22', 'Harlan Provisions Inc.', 'Rct-0902', 3380000], ['2024-11-12', 'Nordmann Feinkost GmbH', 'Rct-0744', 3240000], ['2025-03-18', 'Sato Trading Co. Ltd', 'Rct-1021', 2760000], ['2024-09-05', 'Nordmann Feinkost GmbH', 'Rct-0519', 2610000], ['2024-06-27', 'Al Rawabi Foods FZE', 'Rct-0333', 2380000]]
    },
    FY26: {
      open: 3118207, close: 3372734, revenue: 40148760, opSpend: 38281245, interest: 2689130,
      tradeIn: 28333915, relIn: 12740000, relOut: 10462000,
      fac: [['Packing credit', 27650000, 17400000], ['Cash credit', 10340000, 7120013], ['Term loan', 0, 5280000], ['Unsecured business loan', 5200000, 2777000]],
      containers: 30, invoices: 53, bankRecords: 5312, salesRows: 84,
      custW: [25, 18, 13, 11, 9, 7, 6, 5, 3.5, 2.5, 1.5],
      revW: [5.6, 6.3, 6.9, 7.8, 8.4, 8.9, 9.7, 10.9, 11.4, 11.5, 6.4, 6.2],
      spW: [7.7, 7.9, 8.1, 8.3, 8.5, 8.7, 9.1, 9.2, 9.3, 9.0, 7.8, 6.9],
      indiv: [['M. Karthikeyan', 'Karthi A/c', 312000, 7], ['S. Anitha', 'Anitha A/c', 246500, 5], ['P. Dhanalakshmi', 'Dhanam A/c', 185000, 3], ['R. Venkatesan', 'Venkat A/c', 120500, 4]],
      indivOk: [['Balasubramanian', 'Bala A/c', 1420000, 22, 'Raw-material broker (fork F-07)', 'Gherkin & vegetable purchases'], ['G. Saravanan', 'Saravanan Transport', 635000, 14, 'Owner-operator transporter', 'Inland transport, factory to port']],
      pays: [
        ['2026-01-21', 'Term Loan A/c (TL-4471)', 'Loan repayment', 'Pmt-1187', 5280000],
        ['2025-11-14', 'Sample Engineering Works', 'Related party', 'Pmt-0842', 1850000],
        ['2025-12-09', 'Sri Lakshmi Vegetable Traders', 'Farmer purchases', 'Pmt-0961', 1420000],
        ['2026-02-17', 'Amirthaa Barrel Works', 'Barrels & drums', 'Pmt-1264', 1260000],
        ['2025-10-28', 'Packing Credit A/c (PC-3306): interest', 'Interest', 'Pmt-0790', 984500],
        ['2026-03-06', 'Coastal Logistics Pvt Ltd', 'Inland transport', 'Pmt-1398', 912000],
        ['2025-08-19', 'State Electricity Board (HT bill)', 'Power & fuel', 'Pmt-0512', 840000],
        ['2025-07-03', 'Pearl Salt & Chemicals', 'Brine ingredients', 'Pmt-0361', 776000],
        ['2026-01-08', 'Agri Growers Cooperative', 'Farmer purchases', 'Pmt-1132', 745500],
        ['2025-12-22', 'Sample Engineering Works', 'Related party', 'Pmt-1004', 690000]
      ],
      rcpts: [['2026-02-03', 'Harlan Provisions Inc.', 'Rct-1198', 3460000], ['2025-12-11', 'Nordmann Feinkost GmbH', 'Rct-0977', 3310000], ['2026-03-20', 'Sato Trading Co. Ltd', 'Rct-1344', 2790000], ['2025-10-09', 'Nordmann Feinkost GmbH', 'Rct-0764', 2640000], ['2025-08-26', 'Al Rawabi Foods FZE', 'Rct-0552', 2410000]]
    },
    Q1FY27: {
      open: 3372734, close: 3214608, revenue: 10846290, opSpend: 10362815, interest: 688240,
      tradeIn: 8602929, relIn: 2780000, relOut: 3150000,
      fac: [['Packing credit', 7300000, 5470000], ['Cash credit', 2700000, 1950000], ['Term loan', 0, 0], ['Unsecured business loan', 1200000, 1120000]],
      containers: 8, invoices: 14, bankRecords: 1347, salesRows: 24,
      custW: [22, 20, 14, 12, 10, 8, 6, 4, 2, 2, 0],
      revW: [3.0, 4.4, 4.6, 0, 0, 0, 0, 0, 0, 0, 0, 0],
      spW: [3.1, 3.4, 3.5, 0, 0, 0, 0, 0, 0, 0, 0, 0],
      indiv: [['M. Karthikeyan', 'Karthi A/c', 96000, 2], ['S. Anitha', 'Anitha A/c', 71000, 2], ['P. Dhanalakshmi', 'Dhanam A/c', 58500, 1]],
      indivOk: [['Balasubramanian', 'Bala A/c', 385000, 6, 'Raw-material broker (fork F-07)', 'Gherkin & vegetable purchases'], ['G. Saravanan', 'Saravanan Transport', 158000, 3, 'Owner-operator transporter', 'Inland transport, factory to port']],
      pays: [
        ['2026-05-14', 'Packing Credit A/c (PC-3306)', 'Loan repayment', 'Pmt-1467', 1050000],
        ['2026-04-22', 'Sample Engineering Works', 'Related party', 'Pmt-1421', 985000],
        ['2026-06-09', 'Sri Lakshmi Vegetable Traders', 'Farmer purchases', 'Pmt-1533', 720000],
        ['2026-05-27', 'Amirthaa Barrel Works', 'Barrels & drums', 'Pmt-1502', 640000],
        ['2026-06-18', 'Coastal Logistics Pvt Ltd', 'Inland transport', 'Pmt-1561', 590000],
        ['2026-04-30', 'Agri Growers Cooperative', 'Farmer purchases', 'Pmt-1440', 545000],
        ['2026-06-24', 'State Electricity Board (HT bill)', 'Power & fuel', 'Pmt-1578', 470000],
        ['2026-06-30', 'Packing Credit A/c (PC-3306): interest', 'Interest', 'Pmt-1589', 455000],
        ['2026-05-06', 'Pearl Salt & Chemicals', 'Brine ingredients', 'Pmt-1459', 410000],
        ['2026-06-12', 'Unsecured Loan A/c (UBL-118)', 'Loan repayment', 'Pmt-1547', 380000]
      ],
      rcpts: [['2026-06-16', 'Harlan Provisions Inc.', 'Rct-1611', 2280000], ['2026-05-19', 'Nordmann Feinkost GmbH', 'Rct-1574', 2140000], ['2026-04-28', 'Sato Trading Co. Ltd', 'Rct-1523', 1530000], ['2026-06-03', 'Al Rawabi Foods FZE', 'Rct-1592', 1310000], ['2026-05-08', 'Kessler & Brandt Ltd', 'Rct-1551', 1120000]]
    }
  };

  /* Customers (fictional). Order = index into custW. */
  var CUST = [
    ['Nordmann Feinkost GmbH', 'Germany'], ['Harlan Provisions Inc.', 'United States'], ['Sato Trading Co. Ltd', 'Japan'],
    ['Al Rawabi Foods FZE', 'United Arab Emirates'], ['Kessler & Brandt Ltd', 'United Kingdom'], ['Marché Levant SARL', 'France'],
    ['Van der Berg Import B.V.', 'Netherlands'], ['Sunrise Deli Pty Ltd', 'Australia'], ['Bosphorus Gida A.S.', 'Turkey'],
    ['Greenfield Agro Traders', 'India (domestic)'], ['Nairobi Fresh Imports Ltd', 'Kenya']
  ];

  /* Operating-spend categories. group maps to the margin-ladder line. */
  var CATS = [
    { name: 'Gherkin & vegetable purchases (farmers)', group: 'rawMaterial', w: 40.5, rule: null },
    { name: 'Brine ingredients: salt, vinegar, spices', group: 'rawMaterial', w: 7.4, rule: null },
    { name: 'Barrels & drums', group: 'packing', w: 9.4, rule: null },
    { name: 'Liners, lids & labels', group: 'packing', w: 3.6, rule: null },
    { name: 'Inland transport, factory to port', group: 'freight', w: 5.2, rule: 'TALLY-05' },
    { name: 'CHA, port & customs charges', group: 'freight', w: 3.9, rule: null },
    { name: 'Factory wages', group: 'labour', w: 8.1, rule: null },
    { name: 'Contract & seasonal labour', group: 'labour', w: 3.2, rule: 'TALLY-03' },
    { name: 'Staff salaries', group: 'labour', w: 2.9, rule: null },
    { name: 'Power & fuel', group: 'otherOpex', w: 4.1, rule: null },
    { name: 'Repairs & maintenance', group: 'otherOpex', w: 2.4, rule: null },
    { name: 'Rent & site lease', group: 'otherOpex', w: 1.9, rule: null },
    { name: 'Professional fees & compliance', group: 'otherOpex', w: 1.6, rule: null },
    { name: 'Insurance & bank charges', group: 'otherOpex', w: 1.8, rule: null },
    { name: 'Testing, certification & sundry', group: 'otherOpex', w: 1.5, rule: null },
    { name: 'Vehicles & travel', group: 'otherOpex', w: 1.6, rule: null },
    { name: 'Individuals: purpose unconfirmed (fork F-09)', group: 'otherOpex', w: 0, key: 'individuals', rule: 'TALLY-01' }
  ];
  var LADDER_KEYS = ['rawMaterial', 'packing', 'freight', 'labour', 'otherOpex'];
  var LADDER_LABEL = { revenue: 'Revenue (invoiced)', rawMaterial: 'Raw material', packing: 'Packing', freight: 'Freight & port', labour: 'Labour', otherOpex: 'Other operating', interest: 'Interest' };
  PG.ladderLabels = LADDER_LABEL;

  var CONTROL_KINDS = []; // filled in the controls part; used for prov.control ids
  var ctlIndex = {};
  function cid(period, kind) { return ctlIndex[period + ':' + kind] || null; }

  /* --------------------------------------------------------- control plan (ids) */
  var CONTROL_PLAN = [
    ['FY24', 'bb-debit'], ['FY24', 'bb-credit'], ['FY24', 'bb-close'], ['FY24', 'sr-total'], ['FY24', 'sr-count'],
    ['FY25', 'bb-debit'], ['FY25', 'bb-credit'], ['FY25', 'bb-close'], ['FY25', 'bb-open'], ['FY25', 'sr-total'], ['FY25', 'sr-count'], ['FY25', 'tb'],
    ['FY26', 'bb-debit'], ['FY26', 'bb-credit'], ['FY26', 'bb-close'], ['FY26', 'bb-open'], ['FY26', 'sr-total'], ['FY26', 'sr-count'], ['FY26', 'tb'],
    ['FY26', 'ln-drawn'], ['FY26', 'ln-repaid'], ['FY26', 'tb-sales'],
    ['Q1FY27', 'bb-debit'], ['Q1FY27', 'bb-credit'], ['Q1FY27', 'bb-close'], ['Q1FY27', 'bb-open'], ['Q1FY27', 'sr-total'], ['Q1FY27', 'sr-count']
  ];
  CONTROL_PLAN.forEach(function (p, i) { ctlIndex[p[0] + ':' + p[1]] = 'C-' + pad(i + 1, 2); });

  /* The stray row in the FY25 sales register (fork F-03). Excluded from FY25 revenue until the owner answers. */
  var STRAY = { period: 'FY25', row: 51, cell: 'G51', amount: 3124800, invoice: 'INV-25-029', invoiceRow: 30, customer: 'Nordmann Feinkost GmbH' };
  PG.stray = STRAY;

  /* ------------------------------------------------------------ period builder */
  var FILES = {
    bank: function (c) { return 'Bank_Book_CA_' + c.ftag + '.docx'; },
    sales: function (c) { return 'Sales_Register_' + c.ftag + '.xlsx'; },
    loans: 'Loan_Ledgers_FY2023-24_to_Q1FY2026-27.xlsx',
    tb: function (c) { return 'Trial_Balance_' + c.ftag + '.xlsx'; }
  };
  var BANK_PAGES = { FY24: 96, FY25: 112, FY26: 121, Q1FY27: 31 };
  var VOUCHER_FIRST = { FY24: 1, FY25: 1, FY26: 1, Q1FY27: 1 };

  function buildPeriod(k) {
    var s = SEED[k], c = CAL[k], r = prng(fnv('pg-' + k));
    var bb = FILES.bank(c), sr = FILES.sales(c), pages = BANK_PAGES[k];
    var q1 = k === 'Q1FY27';
    var ctlDebit = cid(k, 'bb-debit'), ctlCredit = cid(k, 'bb-credit'), ctlClose = cid(k, 'bb-close');
    var bankTag = q1 ? 'D' : 'V';   // Q1: printed grand totals not supplied, so bank totals cannot be verified yet
    var recIn = Math.round(s.bankRecords * 0.235), recOut = s.bankRecords - recIn;
    var inRec = alloc(recIn, [16, 12, 72]);
    var outRec = alloc(recOut, [9, 7, 4, 80]);

    /* --- bank book: opening, closing --- */
    var fy = { label: c.label, short: c.short, partial: c.partial, from: c.from, to: c.to, monthsElapsed: c.monthsElapsed };
    fy.opening = F(s.open, 'V', prov('P-' + k + '-OPEN', {
      file: bb, page: 1, cell: null, rule: 'TALLY-06', records: 1, metric: 'bank_opening@' + k, fn: 'read_control@1.3.0', control: k === 'FY24' ? null : cid(k, 'bb-open'),
      note: k === 'FY24' ? 'Opening balance printed on page 1 of the bank book. The brought-forward row is excluded from all flows.' : 'Opening balance printed on page 1. Equals the closing balance of the previous period (control ' + cid(k, 'bb-open') + ').'
    }));
    fy.closing = F(s.close, 'V', prov('P-' + k + '-CLOSE', {
      file: bb, page: pages, rule: 'TALLY-08', records: 1, metric: 'bank_closing@' + k, fn: 'read_control@1.3.0', control: ctlClose,
      note: 'Closing balance printed only in a paragraph on the last page; read from the paragraph and tied to the running balance (' + ctlClose + ').'
    }));
    fy.closeSide = 'Dr';

    /* --- splits (amounts are parts; totals below are computed) --- */
    var loansIn = 0, loansOut = 0;
    s.fac.forEach(function (f) { loansIn += f[1]; loansOut += f[2]; });
    var rcptLargest = s.rcpts.map(function (x) { return { date: x[0], voucher: x[2], ledger: x[1], amt: x[3] }; });
    var payLargest = s.pays.map(function (x) { return { date: x[0], voucher: x[3], ledger: x[1], amt: x[4] }; });
    /* Largest records per out-group: each group shows only its own category (a loan repayment is never operating spend). */
    var payGroup = function (test) { return s.pays.filter(function (x) { return test(x[2]); }).map(function (x) { return { date: x[0], voucher: x[3], ledger: x[1], amt: x[4] }; }); };
    var payLoans = payGroup(function (c) { return c === 'Loan repayment'; }), payRel = payGroup(function (c) { return c === 'Related party'; }), payInt = payGroup(function (c) { return c === 'Interest'; }), payOps = payGroup(function (c) { return c !== 'Loan repayment' && c !== 'Related party' && c !== 'Interest'; });

    fy.inSplit = [
      { key: 'loans', label: 'Loans & financing', amt: F(loansIn, 'V', prov('P-' + k + '-IN-LOANS', { file: bb, page: null, records: inRec[0], rule: null, metric: 'money_in_loans@' + k, fn: 'sum_ledger_group@1.3.0', control: cid(k, 'ln-drawn'), note: 'Credit-side vouchers on the packing credit, cash credit, term loan and unsecured loan ledgers. Ties to the loan ledger drawings.' })) },
      { key: 'related', label: 'Related party (Sample Engineering Works)', amt: F(s.relIn, 'V', prov('P-' + k + '-IN-REL', { file: bb, page: null, records: inRec[1], rule: null, metric: 'money_in_related@' + k, fn: 'sum_ledger_group@1.3.0', note: 'Receipts from the ledger "Sample Engineering Works". Treated as related-party financing under the owner\'s rule (fork F-02), never as sales.' })) },
      { key: 'trade', label: 'Trade / operations', amt: F(s.tradeIn, 'V', prov('P-' + k + '-IN-TRADE', { file: bb, page: null, records: inRec[2], rule: 'TALLY-02', metric: 'trade_receipts@' + k, fn: 'sum_ledger_group@1.3.0', largest: rcptLargest, note: 'Receipts on customer ledgers plus GST refunds and duty drawback (shown apart, fork F-12). This is trade cash landed in the current account, NOT total collections: export proceeds credited to the packing-credit account sit under Loans & financing (owner fact FF-01).' })) }
    ];
    fy.outSplit = [
      { key: 'loans', label: 'Loan principal repaid', amt: F(loansOut, 'V', prov('P-' + k + '-OUT-LOANS', { file: bb, page: null, records: outRec[0], rule: null, metric: 'money_out_loans@' + k, fn: 'sum_ledger_group@1.3.0', largest: payLoans.length ? payLoans : null, control: cid(k, 'ln-repaid'), note: 'Debit-side vouchers on the loan ledgers, excluding interest.' })) },
      { key: 'related', label: 'Related party (Sample Engineering Works)', amt: F(s.relOut, 'V', prov('P-' + k + '-OUT-REL', { file: bb, page: null, records: outRec[1], rule: null, metric: 'money_out_related@' + k, fn: 'sum_ledger_group@1.3.0', largest: payRel.length ? payRel : null, note: 'Payments to the ledger "Sample Engineering Works".' })) },
      { key: 'interest', label: 'Interest paid', amt: F(s.interest, 'V', prov('P-' + k + '-OUT-INT', { file: bb, page: null, records: outRec[2], rule: null, metric: 'interest_paid@' + k, fn: 'sum_ledger_group@1.3.0', largest: payInt.length ? payInt : null, note: 'Debit-side vouchers on the "Interest on loans" and "Bank interest" ledgers. Cross-checked to the loan ledgers.' })) },
      { key: 'trade', label: 'Trade / operations (operating spend)', amt: F(s.opSpend, 'D', prov('P-' + k + '-OUT-TRADE', { file: bb, page: null, records: outRec[3], rule: 'TALLY-03', metric: 'operating_spend@' + k, fn: 'sum_categories@1.3.0', largest: payOps, note: 'Every operating debit, grouped by the ledger-to-category map (v3, operator-confirmed). Σ categories = this figure (test X-01).' })) }
    ];
    fy.moneyIn = F(sumNums(fy.inSplit), bankTag, prov('P-' + k + '-IN', { file: bb, page: pages - 1, records: recIn, rule: 'TALLY-02', metric: 'money_in@' + k, fn: 'sum_splits@1.3.0', control: ctlCredit, largest: rcptLargest, note: q1 ? 'Sum of the three credit-side groups. The printed credit grand total was not in the export (control ' + ctlCredit + ' is missing), so this is derived, not verified.' : 'Sum of the three credit-side groups. Ties to the printed credit grand total (' + ctlCredit + ').' }));
    fy.moneyOut = F(sumNums(fy.outSplit), bankTag, prov('P-' + k + '-OUT', { file: bb, page: pages - 1, records: recOut, rule: 'TALLY-07', metric: 'money_out@' + k, fn: 'sum_splits@1.3.0', control: ctlDebit, largest: payLargest, note: q1 ? 'Sum of the four debit-side groups. The printed debit grand total was not in the export (control ' + ctlDebit + ' is missing), so this is derived, not verified.' : 'Sum of the four debit-side groups. Ties to the printed debit grand total (' + ctlDebit + '). Vouchers glued to amounts were split by rule TALLY-07.' }));
    fy.related = { name: 'Sample Engineering Works', paid: F(s.relOut, 'V', 'P-' + k + '-OUT-REL'), received: F(s.relIn, 'V', 'P-' + k + '-IN-REL') };

    /* --- loans by facility --- */
    fy.loans = [];
    s.fac.forEach(function (f, i) {
      if (f[1] === 0 && f[2] === 0) return;
      var slug = ['PC', 'CC', 'TL', 'UBL'][i], acct = ['PC-3306', 'CC-2210', 'TL-4471', 'UBL-118'][i];
      fy.loans.push({
        facility: f[0],
        drawn: F(f[1], 'V', prov('P-' + k + '-LN-' + slug + '-D', { file: FILES.loans, sheet: acct, cell: null, records: Math.max(1, Math.round(f[1] / 4000000)), metric: 'loan_drawn_' + slug.toLowerCase() + '@' + k, fn: 'sum_ledger@1.3.0', control: cid(k, 'ln-drawn'), note: 'Drawings on ' + f[0].toLowerCase() + ' (' + acct + '), from the loan ledger and the bank book. This is a movement, not a balance.' })),
        repaid: F(f[2], 'V', prov('P-' + k + '-LN-' + slug + '-R', { file: FILES.loans, sheet: acct, cell: null, records: Math.max(1, Math.round(f[2] / 3000000)), metric: 'loan_repaid_' + slug.toLowerCase() + '@' + k, fn: 'sum_ledger@1.3.0', control: cid(k, 'ln-repaid'), note: 'Principal repaid on ' + f[0].toLowerCase() + ' (' + acct + '). Interest is shown separately.' }))
      });
    });

    /* --- revenue, customers (Σ = revenue), invoices --- */
    var custIdx = [];
    s.custW.forEach(function (w, i) { if (w > 0) custIdx.push(i); });
    var custWeights = custIdx.map(function (i) { return s.custW[i]; });
    var custAmts = alloc(s.revenue, custWeights);
    var invAlloc = (function () {       // at least one invoice each, remaining split by weight
      var base = custIdx.map(function () { return 1; }), rest = s.invoices - custIdx.length;
      var extra = alloc(rest, custWeights);
      return base.map(function (b, i) { return b + extra[i]; });
    })();
    var revTag = k === 'FY25' ? 'D' : 'V';
    fy.revenue = F(s.revenue, revTag, prov('P-' + k + '-REV', {
      file: sr, sheet: 'Register', cell: k === 'FY25' ? 'SUM(G2:G50)' : 'G' + (s.invoices + 2), records: s.salesRows, rule: k === 'FY25' ? 'XLS-01' : null,
      metric: 'revenue_invoiced@' + k, fn: 'sum_records@1.3.0', control: cid(k, 'sr-total'),
      note: k === 'FY25'
        ? 'Σ of the 49 invoice rows (G2:G50). The printed total in G52 is ' + PG.fmtINR(s.revenue + STRAY.amount) + ' because SUM(G2:G51) also swept in the stray value in G51 (' + PG.fmtINR(STRAY.amount) + '). That row is excluded until fork F-03 is answered, so this figure is derived, not verified (control ' + cid(k, 'sr-total') + ' fails).'
        : (q1 ? 'Σ of the invoice rows for April to June 2026. Ties to the printed grand total (' + cid(k, 'sr-total') + '). Revenue is invoiced sales, not cash received.' : 'Σ of the invoice rows. Ties to the printed grand total in ' + 'G' + (s.invoices + 2) + ' (' + cid(k, 'sr-total') + '). Revenue is invoiced sales, not cash received.')
    }));
    fy.customers = custIdx.map(function (ci, i) {
      return {
        name: CUST[ci][0], country: CUST[ci][1], invoices: invAlloc[i],
        amt: F(custAmts[i], 'V', prov('P-' + k + '-CUS-' + pad(ci + 1, 2), {
          file: sr, sheet: 'Register', cell: 'G2:G' + (s.invoices + 1) + ' where D = "' + CUST[ci][0] + '"', records: invAlloc[i], metric: 'revenue_customer_' + pad(ci + 1, 2) + '@' + k, fn: 'sum_by_party@1.3.0', control: cid(k, 'sr-total'),
          note: 'Invoiced sales to ' + CUST[ci][0] + '. Σ over all customers = revenue.'
        }))
      };
    });

    /* --- categories (Σ = operating spend) --- */
    var indivSum = 0;
    s.indiv.forEach(function (x) { indivSum += x[2]; });
    var jitter = CATS.map(function (ct) { return ct.key ? 0 : ct.w * (1 + (r() - 0.5) * 0.14); });
    var catAmts = alloc(s.opSpend - indivSum, jitter.filter(function (w, i) { return !CATS[i].key; }));
    var ci2 = 0;
    fy.categories = CATS.map(function (ct, i) {
      var amt = ct.key ? indivSum : catAmts[ci2++];
      var recs = Math.max(3, Math.round(amt / 90000));
      return {
        name: ct.name, group: ct.group, key: ct.key || null,
        amt: F(amt, 'D', prov('P-' + k + '-CAT-' + pad(i + 1, 2), {
          file: bb, page: null, rule: ct.rule, records: recs, metric: 'category_' + pad(i + 1, 2) + '@' + k, fn: 'classify_sum@1.3.0',
          note: ct.key ? 'Ledgers of named individuals whose purpose is not yet confirmed. Held apart until fork F-09 is answered; not re-labelled, not guessed.' : 'Σ of debit vouchers mapped to this category by the ledger-to-category map v3 (rules, two-model vote, operator-confirmed).'
        }))
      };
    });

    /* --- operating spend (literal, checked against Σ categories) --- */
    fy.operatingSpend = F(s.opSpend, 'D', 'P-' + k + '-OUT-TRADE');
    fy.interest = F(s.interest, 'V', 'P-' + k + '-OUT-INT');

    /* --- margin ladder (each line = Σ of its categories) --- */
    var lad = {}, gsum = {};
    LADDER_KEYS.forEach(function (g) { gsum[g] = 0; });
    fy.categories.forEach(function (ct) { gsum[ct.group] += ct.amt.v; });
    lad.revenue = F(s.revenue, revTag, 'P-' + k + '-REV');
    LADDER_KEYS.forEach(function (g) {
      lad[g] = F(gsum[g], 'D', prov('P-' + k + '-LAD-' + g, { file: FM_FILE, cell: 'metrics.' + g + '@' + k, records: fy.categories.filter(function (ct) { return ct.group === g; }).length, metric: 'ladder_' + g + '@' + k, fn: 'margin_ladder@1.3.0', inputs: fy.categories.filter(function (ct) { return ct.group === g; }).map(function (ct) { return ct.amt.prov; }), note: 'Σ of the ' + LADDER_LABEL[g].toLowerCase() + ' categories. Σ of the five cost lines = operating spend.' }));
    });
    lad.interest = F(s.interest, 'V', 'P-' + k + '-OUT-INT');
    fy.ladder = lad;

    /* --- containers, barrels --- */
    var contTag = k === 'FY25' ? 'D' : 'V';
    fy.containers = F(s.containers, contTag, prov('P-' + k + '-CONT', {
      file: sr, sheet: 'Register', cell: 'F2:F' + (s.invoices + 1), records: s.invoices, rule: k === 'FY25' ? 'XLS-03' : null, metric: 'containers@' + k, fn: 'sum_records@1.3.0',
      note: k === 'FY25' ? 'Σ of the FCL column. Six invoices had a blank FCL cell; their container count was read from the description text, for example "(96 Drums)" (fork F-05). Derived, not verified.' : 'Σ of the FCL column on the sales register. One FCL = one 20-foot container.'
    }));
    fy.barrelsPerContainer = { v: 80, tag: 'A', prov: 'P-A01' };

    /* --- monthly (Σ = totals) --- */
    fy.monthly = { revenue: alloc(s.revenue, s.revW), operatingSpend: alloc(s.opSpend, s.spW) };

    /* --- top payments out, top receipts --- */
    fy.payments = s.pays.map(function (p, i) {
      var glued = (k === 'FY26' && p[3] === 'Pmt-0361');
      return {
        payee: p[1], category: p[2], voucher: p[3], date: p[0],
        amt: F(p[4], 'V', prov('P-' + k + '-PAY-' + pad(i + 1, 2), {
          file: bb, voucher: p[3], page: 12 + i * 9, rule: glued ? 'TALLY-07' : null, records: 1, metric: 'payment_' + p[3].toLowerCase() + '@' + k, fn: 'read_record@1.3.0', control: ctlDebit,
          note: glued ? 'Raw cell text "3617,76,000.00": voucher 361 glued to amount 7,76,000.00; split by rule TALLY-07 and tied to the running balance.' : 'Single bank-book voucher dated ' + PG.fmtDate(p[0]) + '. Category from the ledger map v3.'
        }))
      };
    });
    fy.receipts = s.rcpts.map(function (p, i) {
      return { payer: p[1], voucher: p[2], date: p[0], amt: F(p[3], 'V', prov('P-' + k + '-RCT-' + pad(i + 1, 2), { file: bb, voucher: p[2], page: 8 + i * 11, records: 1, metric: 'receipt_' + p[2].toLowerCase() + '@' + k, fn: 'read_record@1.3.0', control: ctlCredit, note: 'Single bank-book receipt dated ' + PG.fmtDate(p[0]) + '.' })) };
    });

    /* --- named individuals (fork F-09) --- */
    fy.individuals = s.indiv.map(function (x, i) {
      return { name: x[0], ledger: x[1], vouchers: x[3], purpose: null, fork: 'F-09', category: CATS[16].name,
        amt: F(x[2], 'V', prov('P-' + k + '-IND-' + pad(i + 1, 2), { file: bb, records: x[3], rule: 'TALLY-01', metric: 'individual_' + pad(i + 1, 2) + '@' + k, fn: 'sum_ledger@1.3.0', note: 'Ledger "' + x[1] + '": ' + x[3] + ' payment vouchers. Purpose not recorded in the books; see fork F-09.' })) };
    }).concat(s.indivOk.map(function (x, i) {
      return { name: x[0], ledger: x[1], vouchers: x[3], purpose: x[4], fork: null, category: x[5],
        amt: F(x[2], 'V', prov('P-' + k + '-INO-' + pad(i + 1, 2), { file: bb, records: x[3], metric: 'individual_ok_' + pad(i + 1, 2) + '@' + k, fn: 'sum_ledger@1.3.0', note: 'Ledger "' + x[1] + '": ' + x[3] + ' payment vouchers. Purpose confirmed by the owner.' })) };
    }));

    /* --- sources & uses of cash (from parts) --- */
    fy.sourcesUses = {
      sources: [
        { label: 'Opening bank balance', amt: F(s.open, 'V', fy.opening.prov) },
        { label: 'Loans drawn', amt: F(loansIn, 'V', fy.inSplit[0].amt.prov) },
        { label: 'Received from Sample Engineering Works', amt: F(s.relIn, 'V', fy.inSplit[1].amt.prov) },
        { label: 'Trade cash landed (customer receipts and GST refunds)', amt: F(s.tradeIn, 'V', fy.inSplit[2].amt.prov) }
      ],
      uses: [
        { label: 'Operating spend paid', amt: F(s.opSpend, 'D', fy.outSplit[3].amt.prov) },
        { label: 'Paid to Sample Engineering Works', amt: F(s.relOut, 'V', fy.outSplit[1].amt.prov) },
        { label: 'Loan principal repaid', amt: F(loansOut, 'V', fy.outSplit[0].amt.prov) },
        { label: 'Interest paid', amt: F(s.interest, 'V', fy.outSplit[2].amt.prov) },
        { label: 'Closing bank balance', amt: F(s.close, 'V', fy.closing.prov) }
      ]
    };
    fy.invoiceCount = s.invoices;
    fy.fclBlank = k === 'FY25' ? 6 : 0;   /* invoices with a blank FCL cell (containers read from description text, fork F-05) */
    fy.salesRows = s.salesRows;
    fy.bankRecords = s.bankRecords;
    return fy;
  }

  /* owner-supplied assumption used by every per-barrel figure */
  prov('P-A01', { file: 'Fact File FF-04 (owner)', note: 'Owner estimate: 80 barrels fit in one 20-foot container. Not measured; no packing list supplied.', metric: 'barrels_per_container', fn: 'owner_fact@FF-04', caveat: 'Assumption, not a measured count. Every per-barrel figure moves with it (fork F-06).' });

  PG.fy = {};
  PG.periods.forEach(function (k) { PG.fy[k] = buildPeriod(k); });

  /* trade cash landed = customer receipts + GST refunds / duty drawback (fork F-12). Shown apart, never called "collections". */
  (function () {
    var GOV = { FY24: 741000, FY25: 862000, FY26: 983000, Q1FY27: 214000 };
    PG.periods.forEach(function (k) {
      var f = PG.fy[k], bb = FILES.bank(CAL[k]), trade = f.inSplit[2].amt;
      var govt = F(GOV[k], k === 'Q1FY27' ? 'D' : 'V', prov('P-' + k + '-IN-GOV', { file: bb, records: Math.max(2, Math.round(GOV[k] / 89000)), metric: 'govt_receipts@' + k, fn: 'sum_ledger_group@1.3.0', note: 'GST refunds and duty drawback credited to the bank. Other income (fork F-12): shown apart from customer receipts and never counted as revenue.' }));
      var cust = F(trade.v - GOV[k], 'D', prov('P-' + k + '-IN-CUST', { file: FM_FILE, cell: 'metrics.customer_receipts@' + k, metric: 'customer_receipts@' + k, fn: 'trade_less_govt@1.3.0', inputs: [trade.prov, govt.prov], note: 'Trade cash landed less GST refunds and duty drawback. Receipts on customer ledgers only. Still not total collections (export proceeds via the packing-credit account, FF-01).' }));
      f.tradeBreakdown = { customers: cust, govt: govt };
    });
  })();

  /* ------------------------------------------------------------------ helpers */
  function getFy(p) { return (p === 'CONS' || p === 'consolidated' || p === 'Consolidated') ? PG.consolidated() : PG.fy[p]; }
  PG.getFy = getFy;
  PG.sum = function (arr) { return sumNums(arr || []); };
  PG.net = function (p) { var f = getFy(p); return f.moneyIn.v - f.moneyOut.v; };
  PG.checkClosing = function (p) {
    var f = getFy(p), expected = f.opening.v + f.moneyIn.v - f.moneyOut.v;
    return { expected: expected, actual: f.closing.v, ok: expected === f.closing.v };
  };
  /* PG.ladder(p): Numbers. pct values are percentage points of revenue (31.1 means 31.1%). */
  PG.ladder = function (p) {
    var f = getFy(p), L = f.ladder, rev = L.revenue.v;
    var contribution = rev - L.rawMaterial.v - L.packing.v - L.freight.v;
    var operating = contribution - L.labour.v - L.otherOpex.v;
    var afterInterest = operating - L.interest.v;
    function pc(n) { return rev ? n / rev * 100 : 0; }
    return {
      revenue: rev, rawMaterial: L.rawMaterial.v, packing: L.packing.v, freight: L.freight.v, labour: L.labour.v, otherOpex: L.otherOpex.v, interest: L.interest.v,
      contribution: contribution, operating: operating, afterInterest: afterInterest,
      pct: { rawMaterial: pc(L.rawMaterial.v), packing: pc(L.packing.v), freight: pc(L.freight.v), labour: pc(L.labour.v), otherOpex: pc(L.otherOpex.v), interest: pc(L.interest.v), contribution: pc(contribution), operating: pc(operating), afterInterest: pc(afterInterest) }
    };
  };
  PG.relatedNet = function (p) {
    var f = getFy(p), net = f.related.received.v - f.related.paid.v;
    return { net: net, verdict: net > 0 ? 'Funded by sister company' : (net < 0 ? 'Surplus sent to sister company' : 'Balanced') };
  };
  PG.loansNet = function (p) {
    var f = getFy(p), d = 0, r = 0;
    f.loans.forEach(function (l) { d += l.drawn.v; r += l.repaid.v; });
    return { drawn: d, repaid: r, net: d - r };
  };
  PG.barrels = function (p) { var f = getFy(p); return f.containers.v * f.barrelsPerContainer.v; };
  PG.perBarrel = function (p, amount) { var b = PG.barrels(p); return b ? amount / b : 0; };   // always an A-tagged number
  PG.revenueVsCash = function (p) {
    var f = getFy(p), rev = f.revenue.v, cash = f.inSplit.filter(function (x) { return x.key === 'trade'; })[0].amt.v;
    var tb = f.tradeBreakdown || null;
    return { revenue: rev, tradeReceipts: cash, customerReceipts: tb ? tb.customers.v : null, govtReceipts: tb ? tb.govt.v : null, gap: rev - cash, pctReceived: rev ? cash / rev * 100 : 0 };
  };
  PG.concentration = function (p) {
    var f = getFy(p), rev = f.revenue.v, shares = f.customers.map(function (c) { return c.amt.v / rev * 100; }).sort(function (a, b) { return b - a; });
    var hhi = 0; shares.forEach(function (x) { hhi += x * x; });
    return { top1Share: shares[0] || 0, top3Share: (shares[0] || 0) + (shares[1] || 0) + (shares[2] || 0), hhi: Math.round(hhi), n: shares.length };
  };
  PG.monthTable = function (p) {
    var f = getFy(p), rows = [], tr = 0, ts = 0, n = f.monthsElapsed || 12;
    for (var i = 0; i < 12; i++) {
      var rv = f.monthly.revenue[i], sp = f.monthly.operatingSpend[i];
      if (i >= n) { rows.push({ month: PG.months[i], revenue: null, spend: null, net: null, future: true }); continue; }
      tr += rv; ts += sp; rows.push({ month: PG.months[i], revenue: rv, spend: sp, net: rv - sp, future: false });
    }
    return { rows: rows, total: { revenue: tr, spend: ts, net: tr - ts } };
  };
  /* All bank debits, tying to Money out: operating categories, then the three non-operating groups. */
  PG.bankDebits = function (p) {
    var f = getFy(p), rows = [];
    f.categories.slice().sort(function (a, b) { return b.amt.v - a.amt.v; }).forEach(function (c) { rows.push({ label: c.name, group: 'operating', amt: c.amt }); });
    f.outSplit.forEach(function (o) { if (o.key !== 'trade') rows.push({ label: o.label, group: o.key, amt: o.amt }); });
    return { rows: rows, total: PG.sum(rows.map(function (r) { return r.amt; })) };
  };
  /* RT-15 / doc 40 R-9: zero tolerance on integer-paise delta. Only a source-declared rounding rule may widen it (none in this sample). */
  PG.controlTol = function (c) { return c.declaredTolerance || 0; };
  PG.controlDelta = function (c) { return (c.result === 'missing' || !isNum(c.expected) || !isNum(c.actual)) ? null : c.actual - c.expected; };
  PG.tagLabel = { V: 'Verified to source control', D: 'Derived by computation from verified figures', A: 'Assumption (caveat required)' };

  /* Purpose groups for the "money in / out by purpose" tables (the contract keeps interest as its own out key). */
  function addPurpose(fy, id) {
    var i = fy.inSplit, o = fy.outSplit;
    function by(arr, key) { return arr.filter(function (x) { return x.key === key; })[0]; }
    var finOut = F(by(o, 'loans').amt.v + by(o, 'interest').amt.v, id === 'CON' ? 'D' : 'V', prov('P-' + id + '-OUT-FIN', {
      file: FM_FILE, cell: 'metrics.money_out_financing@' + id, records: by(o, 'loans').amt.v ? 2 : 0, metric: 'money_out_financing@' + id, fn: 'sum_splits@1.3.0', inputs: [by(o, 'loans').amt.prov, by(o, 'interest').amt.prov],
      note: 'Loan principal repaid plus interest paid. Shown as one "Loans & financing" line in the money-out-by-purpose table.'
    }));
    var inTotal = fy.moneyIn.v, outTotal = fy.moneyOut.v;
    fy.byPurpose = {
      in: [
        { key: 'loans', label: 'Loans & financing', amt: by(i, 'loans').amt, share: inTotal ? by(i, 'loans').amt.v / inTotal * 100 : 0 },
        { key: 'related', label: 'Related party', amt: by(i, 'related').amt, share: inTotal ? by(i, 'related').amt.v / inTotal * 100 : 0 },
        { key: 'trade', label: 'Trade / operations', amt: by(i, 'trade').amt, share: inTotal ? by(i, 'trade').amt.v / inTotal * 100 : 0 }
      ],
      out: [
        { key: 'loans', label: 'Loans & financing', amt: finOut, share: outTotal ? finOut.v / outTotal * 100 : 0, parts: ['loans', 'interest'] },
        { key: 'related', label: 'Related party', amt: by(o, 'related').amt, share: outTotal ? by(o, 'related').amt.v / outTotal * 100 : 0 },
        { key: 'trade', label: 'Trade / operations', amt: by(o, 'trade').amt, share: outTotal ? by(o, 'trade').amt.v / outTotal * 100 : 0 }
      ]
    };
  }
  PG.periods.forEach(function (k) { addPurpose(PG.fy[k], k); });

  /* --------------------------------------------------- consolidated (3 full years) */
  var _cons = null;
  PG.consolidated = function () {
    if (_cons) return _cons;
    var ps = PG.consolidatedPeriods, fys = ps.map(function (k) { return PG.fy[k]; }), n = 0;
    function D(v, hint, note, inputs, metric) {
      n++;
      return F(v, 'D', prov('P-CON-' + pad(n, 3), { file: FM_FILE, cell: 'consolidated.' + hint, records: 0, metric: metric || ('consolidated_' + hint), fn: 'consolidate@1.3.0', inputs: inputs, note: note + ' Sum of ' + ps.join(', ') + '. The partial period (Q1 FY27) is excluded.' }));
    }
    function sumFig(pick, hint, note, metric) {
      var figs = fys.map(pick), t = 0, ins = [];
      figs.forEach(function (x) { t += x.v; ins.push(x.prov); });
      return D(t, hint, note, ins, metric);
    }
    var c = { label: 'FY24 to FY26 (3 years)', short: '3 yrs', partial: false, periods: ps.slice(), from: PG.fy[ps[0]].from, to: PG.fy[ps[ps.length - 1]].to, monthsElapsed: 12 };
    c.opening = D(fys[0].opening.v, 'opening', 'Opening balance of the first year.', [fys[0].opening.prov], 'bank_opening@CONS');
    c.closing = D(fys[fys.length - 1].closing.v, 'closing', 'Closing balance of the last year.', [fys[fys.length - 1].closing.prov], 'bank_closing@CONS');
    c.closeSide = fys[fys.length - 1].closeSide;
    c.inSplit = fys[0].inSplit.map(function (x, i) {
      return { key: x.key, label: x.label, amt: sumFig(function (f) { return f.inSplit[i].amt; }, 'in.' + x.key, 'Money in: ' + x.label + '.', 'money_in_' + x.key + '@CONS') };
    });
    c.outSplit = fys[0].outSplit.map(function (x, i) {
      return { key: x.key, label: x.label, amt: sumFig(function (f) { return f.outSplit[i].amt; }, 'out.' + x.key, 'Money out: ' + x.label + '.', 'money_out_' + x.key + '@CONS') };
    });
    c.moneyIn = D(sumNums(c.inSplit), 'moneyIn', 'Money in, from the three splits.', c.inSplit.map(function (x) { return x.amt.prov; }), 'money_in@CONS');
    c.moneyOut = D(sumNums(c.outSplit), 'moneyOut', 'Money out, from the four splits.', c.outSplit.map(function (x) { return x.amt.prov; }), 'money_out@CONS');
    c.related = { name: fys[0].related.name,
      paid: F(c.outSplit.filter(function (x) { return x.key === 'related'; })[0].amt.v, 'D', c.outSplit.filter(function (x) { return x.key === 'related'; })[0].amt.prov),
      received: F(c.inSplit.filter(function (x) { return x.key === 'related'; })[0].amt.v, 'D', c.inSplit.filter(function (x) { return x.key === 'related'; })[0].amt.prov) };
    c.loans = fys[0].loans.map(function (l, i) {
      var name = l.facility;
      function pickF(kind) { return function (f) { var m = f.loans.filter(function (x) { return x.facility === name; })[0]; return m ? m[kind] : { v: 0, prov: fys[0].loans[i][kind].prov }; }; }
      return { facility: name, drawn: sumFig(pickF('drawn'), 'loans.' + i + '.drawn', 'Drawn on ' + name.toLowerCase() + '.', 'loan_drawn_' + i + '@CONS'), repaid: sumFig(pickF('repaid'), 'loans.' + i + '.repaid', 'Repaid on ' + name.toLowerCase() + '.', 'loan_repaid_' + i + '@CONS') };
    });
    /* facilities that exist only in later years (unsecured business loan begins FY25) */
    var known = {}; c.loans.forEach(function (l) { known[l.facility] = 1; });
    fys.forEach(function (f) { f.loans.forEach(function (l) { if (!known[l.facility]) { known[l.facility] = 1; c.loans.push({ facility: l.facility,
      drawn: sumFig(function (g) { var m = g.loans.filter(function (x) { return x.facility === l.facility; })[0]; return m ? m.drawn : { v: 0, prov: l.drawn.prov }; }, 'loans.' + l.facility + '.drawn', 'Drawn on ' + l.facility.toLowerCase() + '.', 'loan_drawn_x@CONS'),
      repaid: sumFig(function (g) { var m = g.loans.filter(function (x) { return x.facility === l.facility; })[0]; return m ? m.repaid : { v: 0, prov: l.repaid.prov }; }, 'loans.' + l.facility + '.repaid', 'Repaid on ' + l.facility.toLowerCase() + '.', 'loan_repaid_x@CONS') }); } }); });
    c.revenue = sumFig(function (f) { return f.revenue; }, 'revenue', 'Invoiced revenue. FY25 excludes the stray row (fork F-03).', 'revenue_invoiced@CONS');
    c.interest = sumFig(function (f) { return f.interest; }, 'interest', 'Interest paid.', 'interest_paid@CONS');
    c.categories = fys[0].categories.map(function (ct, i) {
      return { name: ct.name, group: ct.group, key: ct.key, amt: sumFig(function (f) { return f.categories[i].amt; }, 'cat.' + i, 'Category: ' + ct.name + '.', 'category_' + pad(i + 1, 2) + '@CONS') };
    });
    c.operatingSpend = D(sumNums(c.categories), 'operatingSpend', 'Operating spend, from the categories.', c.categories.map(function (x) { return x.amt.prov; }), 'operating_spend@CONS');
    var lad = { revenue: F(c.revenue.v, 'D', c.revenue.prov) };
    LADDER_KEYS.forEach(function (g) { lad[g] = sumFig(function (f) { return f.ladder[g]; }, 'ladder.' + g, 'Ladder line: ' + LADDER_LABEL[g] + '.', 'ladder_' + g + '@CONS'); });
    lad.interest = F(c.interest.v, 'D', c.interest.prov);
    c.ladder = lad;
    c.containers = sumFig(function (f) { return f.containers; }, 'containers', 'Containers shipped.', 'containers@CONS');
    c.barrelsPerContainer = { v: 80, tag: 'A', prov: 'P-A01' };
    c.monthly = { revenue: [], operatingSpend: [] };
    for (var m = 0; m < 12; m++) {
      var r0 = 0, s0 = 0; fys.forEach(function (f) { r0 += f.monthly.revenue[m]; s0 += f.monthly.operatingSpend[m]; });
      c.monthly.revenue.push(r0); c.monthly.operatingSpend.push(s0);
    }
    /* customers merged by name */
    var cm = {}, order = [];
    fys.forEach(function (f) { f.customers.forEach(function (x) { if (!cm[x.name]) { cm[x.name] = { name: x.name, country: x.country, invoices: 0, figs: [] }; order.push(x.name); } cm[x.name].invoices += x.invoices; cm[x.name].figs.push(x.amt); }); });
    c.customers = order.map(function (nm) {
      var e = cm[nm], t = 0, ins = []; e.figs.forEach(function (x) { t += x.v; ins.push(x.prov); });
      return { name: nm, country: e.country, invoices: e.invoices, amt: D(t, 'cust.' + nm, 'Invoiced sales to ' + nm + '.', ins, 'revenue_customer@CONS') };
    }).sort(function (a, b) { return b.amt.v - a.amt.v; });
    /* biggest payments across the three years */
    var all = []; ps.forEach(function (k) { PG.fy[k].payments.forEach(function (p) { all.push({ payee: p.payee, category: p.category, voucher: p.voucher, date: p.date, amt: p.amt, period: k }); }); });
    all.sort(function (a, b) { return b.amt.v - a.amt.v; });
    c.payments = all.slice(0, 10).map(function (p) { return { payee: p.payee, category: p.category, voucher: p.voucher, date: p.date, period: p.period, amt: F(p.amt.v, 'D', p.amt.prov) }; });
    var allr = []; ps.forEach(function (k) { PG.fy[k].receipts.forEach(function (p) { allr.push({ payer: p.payer, voucher: p.voucher, date: p.date, amt: p.amt, period: k }); }); });
    allr.sort(function (a, b) { return b.amt.v - a.amt.v; });
    c.receipts = allr.slice(0, 5).map(function (p) { return { payer: p.payer, voucher: p.voucher, date: p.date, period: p.period, amt: F(p.amt.v, 'D', p.amt.prov) }; });
    /* named individuals merged by ledger */
    var im = {}, io = [];
    fys.forEach(function (f) { f.individuals.forEach(function (x) { var key = x.ledger; if (!im[key]) { im[key] = { name: x.name, ledger: x.ledger, vouchers: 0, purpose: x.purpose, fork: x.fork, category: x.category, figs: [] }; io.push(key); } im[key].vouchers += x.vouchers; im[key].figs.push(x.amt); }); });
    c.individuals = io.map(function (key) { var e = im[key], t = 0, ins = []; e.figs.forEach(function (x) { t += x.v; ins.push(x.prov); });
      return { name: e.name, ledger: e.ledger, vouchers: e.vouchers, purpose: e.purpose, fork: e.fork, category: e.category, amt: D(t, 'ind.' + key, 'Payments to the ledger ' + key + '.', ins, 'individual@CONS') }; })
      .sort(function (a, b) { return b.amt.v - a.amt.v; });
    /* sources & uses */
    c.sourcesUses = { sources: [], uses: [] };
    ['sources', 'uses'].forEach(function (side) {
      fys[0].sourcesUses[side].forEach(function (row, i) {
        var lbl = row.label;
        var f = sumFig(function (fy) { return fy.sourcesUses[side][i].amt; }, 'su.' + side + '.' + i, lbl + '.', 'sources_uses_' + side + '_' + i + '@CONS');
        /* opening and closing balances are not summed across years: first-year opening, last-year closing */
        if (side === 'sources' && i === 0) f = F(c.opening.v, 'D', c.opening.prov);
        if (side === 'uses' && i === 4) f = F(c.closing.v, 'D', c.closing.prov);
        c.sourcesUses[side].push({ label: lbl, amt: f });
      });
    });
    c.invoiceCount = fys.reduce(function (t, f) { return t + f.invoiceCount; }, 0);
    c.fclBlank = fys.reduce(function (t, f) { return t + (f.fclBlank || 0); }, 0);
    c.salesRows = fys.reduce(function (t, f) { return t + f.salesRows; }, 0);
    c.bankRecords = fys.reduce(function (t, f) { return t + f.bankRecords; }, 0);
    addPurpose(c, 'CON');
    c.notes = [];
    _cons = c;
    return c;
  };
  PG.consolidated();   // build once so its provenance ids exist for PG.prov readers

  /* ---------------------------------------------------------------- KPI definitions */
  PG.kpiDefs = {
    revenue: 'Revenue (invoiced): the total of sales-register invoices in the year. It is not cash received.',
    operatingSpend: 'Operating spend: every bank debit for running the business (raw material, packing, freight, labour, overheads). Excludes loan principal, interest and payments to the sister company.',
    contribution: 'Contribution: revenue less raw material, packing and freight.',
    operatingMargin: 'Operating margin: contribution less labour and other operating costs, before interest.',
    afterInterest: 'After-interest result: revenue less operating spend less interest paid. Cash-based costs against invoiced sales, so it is not audited profit.',
    containers: 'Containers: 20-foot export containers shipped, from the FCL column of the sales register.',
    revPerBarrel: 'Revenue per barrel: revenue divided by containers times 80 barrels per container. The 80 is an owner estimate (assumption).',
    moneyIn: 'Money in: every credit in the bank book for the year, in three groups: loans & financing, related party, trade / operations.',
    moneyOut: 'Money out: every debit in the bank book for the year, in four groups: loan principal, related party, interest, operating spend.',
    tradeReceipts: 'Trade cash landed: bank receipts from customer ledgers plus GST refunds and duty drawback. Export proceeds routed through the packing-credit account are not here, so this is not total collections.',
    loansNet: 'Net drawn − repaid in the period. NOT the outstanding balance.',
    relatedNet: 'Related-party net: received from Sample Engineering Works less paid to it. The verdict follows the owner’s rule (fork F-02).',
    interest: 'Interest paid: debit vouchers on the loan-interest and bank-interest ledgers.',
    closing: 'Closing bank balance: the balance printed on the last page of the bank book, tied to opening + money in − money out.'
  };

  /* ---------------------------------------------------------------- notes */
  (function addNotes() {
    var L = PG.fmtL, P = PG.pct;
    PG.periods.forEach(function (k) {
      var f = PG.fy[k], ln = PG.loansNet(k), rn = PG.relatedNet(k), lad = PG.ladder(k), ind = 0, indOk = 0;
      f.individuals.forEach(function (x) { if (x.fork) ind += x.amt.v; else indOk += x.amt.v; });
      var notes = [];
      if (k === 'Q1FY27') notes.push('Q1 FY27 covers April to June 2026 only (3 of 12 months). It is a partial period: it is excluded from the 3-year consolidated view and is never compared with a full year.');
      else notes.push(f.label + ' runs 1 April to 31 March. Q1 FY27 (April to June 2026) is a partial period and is excluded from the 3-year consolidated view.');
      notes.push('Barrels per container (80) is an owner estimate, not a measured count. Revenue per barrel and every other per-barrel figure carry that caveat (fork F-06).');
      notes.push('Net drawn − repaid was ' + PG.fmtSigned(ln.net) + ' in ' + f.short + '. It is the movement in borrowing, NOT the outstanding balance. The balance is unknown until sanction letters or loan statements arrive (fork F-08).');
      notes.push('Revenue is invoiced sales, not cash received. Export proceeds route through the packing-credit account (owner fact FF-01), so trade cash landed in the bank (' + L(PG.revenueVsCash(k).tradeReceipts) + ') understates collections.');
      if (k === 'FY25') notes.push('One stray value of ' + PG.fmtINR(STRAY.amount) + ' in cell G51 of the FY25 sales register is excluded from revenue. It equals invoice ' + STRAY.invoice + ' and may be a duplicate or a real second sale (fork F-03). If real, FY25 revenue is ' + L(f.revenue.v + STRAY.amount) + '.');
      else if (k === 'FY24') notes.push('One date in the FY24 sales register was typed as 13.03.20026. It is kept in FY24 by default until fork F-04 is answered; moving it to FY25 would change FY24 and FY25 revenue.');
      else notes.push('No stray or duplicate rows were found in the ' + f.short + ' sales register. Every invoice row is in the total.');
      if (k === 'FY25') notes.push('Containers for six invoices were read from the description text (for example "(96 Drums)") because the FCL column was blank (fork F-05). The count is derived, not verified.');
      else notes.push('Container counts come from the FCL column of the sales register.');
      notes.push('Payments to named individuals of ' + L(ind) + ' with no recorded purpose are held in their own category until fork F-09 is answered. A further ' + L(indOk) + ' to two individuals has a confirmed purpose.');
      if (k === 'Q1FY27') notes.push('The printed bank-book grand totals were not in the Q1 export (controls C-23 and C-24 are missing). Money in and money out for the quarter are derived, not verified.');
      else notes.push('No balancing entries: every figure is built from source records. Zero plugs, zero manual edits.');
      notes.push('This is an analysis of the books supplied, not an audit or a tax opinion.');
      f.notes = notes;
    });
    var c = PG.consolidated(), ln = PG.loansNet('CONS');
    c.notes = [
      'The consolidated view adds FY24, FY25 and FY26. Q1 FY27 is a partial period and is left out.',
      'Opening balance is the first year’s opening; closing balance is the last year’s closing. Neither is summed across years.',
      'Net drawn − repaid over three years is ' + PG.fmtSigned(ln.net) + '. Interest paid fell in FY26 while net borrowing rose again, so the metric is labelled "net drawn − repaid", never "debt" (cross-metric test X-07).',
      'FY25 revenue excludes one stray row of ' + PG.fmtINR(STRAY.amount) + ' (fork F-03). The 3-year revenue moves by that amount if the owner says it was a real sale.',
      'Barrels per container (80) is an owner estimate and carries the assumption tag everywhere it is used (fork F-06).',
      'This is an analysis of the books supplied, not an audit or a tax opinion.'
    ];
  })();

  /* ---------------------------------------------------------------- company */
  PG.company = { name: 'Sample Exporter Pvt Ltd', industry: 'Consumer — Agro & food exports', currency: 'INR', engagementId: 'ENG-2026-014', factModelVersion: 'fm-1.3.0', asOf: '2026-09-28' };

  /* ---------------------------------------------------------------- owner Fact File */
  /* Ids use FF-nn so they never collide with fork ids F-nn. fromFork links a fact to the fork answer that wrote it. */
  PG.facts = [
    { id: 'FF-01', text: 'Export proceeds are credited to the packing-credit account, not to the current account. Bank receipts from customers therefore understate collections.', source: 'owner', usedBy: ['trade_receipts', 'revenue_vs_cash', 'money_in_loans'], by: 'op:aswin', date: '2026-09-14', fromFork: 'F-10' },
    { id: 'FF-02', text: 'Owner’s profit formula: invoiced sales less all bank debits for running the business, less interest. Depreciation and tax are not included.', source: 'owner', usedBy: ['operating_spend', 'after_interest'], by: 'op:aswin', date: '2026-09-14', fromFork: null },
    { id: 'FF-03', text: 'Sample Engineering Works is the owner’s sister company. Every rupee moved between the two companies is related-party financing, never a sale or a purchase. Report the net: funded by the sister company, or surplus sent to it.', source: 'owner', usedBy: ['related_net', 'money_in_related', 'money_out_related'], by: 'op:aswin', date: '2026-09-14', fromFork: 'F-02' },
    { id: 'FF-04', text: 'About 80 barrels fit in one 20-foot container. This is an estimate from memory; no packing list has been supplied.', source: 'owner', usedBy: ['revenue_per_barrel', 'barrels'], by: 'op:aswin', date: '2026-09-14', fromFork: null, assumption: true },
    { id: 'FF-05', text: '"Bala A/c" is Balasubramanian, a raw-material broker paid on behalf of farmers. It is a supplier, not staff and not the owner.', source: 'owner', usedBy: ['category_01', 'individuals'], by: 'op:priya', date: '2026-09-21', fromFork: 'F-07' },
    { id: 'FF-06', text: 'GST refunds and duty drawback are other income. They stay in trade cash landed but are shown apart from customer receipts and are never counted as revenue.', source: 'owner', usedBy: ['trade_receipts', 'revenue_invoiced'], by: 'op:priya', date: '2026-09-21', fromFork: 'F-12' },
    { id: 'FF-07', text: 'The financial year ends on 31 March. All amounts are in Indian rupees.', source: 'document', usedBy: ['periods'], by: 'system', date: '2026-09-12', fromFork: null },
    { id: 'FF-08', text: 'All business cash moves through one current account. The client has no other bank account.', source: 'owner', usedBy: ['money_in', 'money_out'], by: 'op:aswin', date: '2026-09-14', fromFork: null },
    { id: 'FF-09', text: 'The original FY24 bank book was converted from PDF to Word. The original text PDF has been supplied and is kept as a cross-check.', source: 'document', usedBy: ['money_in@FY24', 'money_out@FY24'], by: 'op:priya', date: '2026-09-12', fromFork: 'F-01' },
    { id: 'FF-10', text: 'The packing credit is priced at about 9.5% a year and the cash credit at about 11.5% a year (owner’s recollection; sanction letters not yet seen).', source: 'owner', usedBy: ['interest_implied_balance'], by: 'op:aswin', date: '2026-09-15', fromFork: null, assumption: true }
  ];

  /* ================================================================ OPERATOR APP DATA */

  /* ---- stages: the 19 workflow stages (docs/31-workflow.md) and the 13-step stepper (docs/20-ui-design.md section 2) ---- */
  PG.stages = [
    { id: 'S0', name: 'Pre-flight', owner: 'C', gate: 'G0' }, { id: 'S1', name: 'Intake', owner: 'H', screen: 'op-03' },
    { id: 'S2', name: 'Scoping', owner: 'M', screen: 'op-04' }, { id: 'S3', name: 'Routing (modules)', owner: 'M', screen: 'op-05' },
    { id: 'S4', name: 'Document request', owner: 'C', screen: 'op-06' }, { id: 'S5', name: 'Ingest + fingerprint', owner: 'C', screen: 'op-06' },
    { id: 'S6', name: 'Route + layout', owner: 'C', screen: 'op-07' }, { id: 'S7', name: 'Extract A/B', owner: 'C', screen: 'op-07' },
    { id: 'S8', name: 'Reconcile', owner: 'C', gate: 'G1', screen: 'op-07' }, { id: 'S9', name: 'Freeze fact store', owner: 'C', screen: 'op-07' },
    { id: 'S10', name: 'Classify', owner: 'C', screen: 'op-07' }, { id: 'S11', name: 'Build fact model', owner: 'C', gate: 'G2', screen: 'op-08' },
    { id: 'S12', name: 'Fork packs', owner: 'H', gate: 'G3', screen: 'op-09' }, { id: 'S13', name: 'Analyse', owner: 'M', screen: 'op-08' },
    { id: 'S14', name: 'Red-team', owner: 'M', gate: 'G4', screen: 'op-08' }, { id: 'S15', name: 'Write + render', owner: 'M', screen: 'op-10' },
    { id: 'S16', name: 'Validate', owner: 'C', gate: 'G5/G6', screen: 'op-10' }, { id: 'S17', name: 'Sign-off + deploy', owner: 'H', gate: 'G7', screen: 'op-11' },
    { id: 'S18', name: 'Deliver, close, learn', owner: 'H', screen: 'op-11' }
  ];
  /* The stepper the operator sees: 13 stages, each mapped to workflow stages and a screen. */
  PG.steps13 = [
    { n: 1, name: 'Intake', screen: 'op-03', s: ['S1'] }, { n: 2, name: 'Scoping', screen: 'op-04', s: ['S2'] },
    { n: 3, name: 'Modules', screen: 'op-05', s: ['S3'] }, { n: 4, name: 'Document request', screen: 'op-06', s: ['S4'] },
    { n: 5, name: 'Upload & validate', screen: 'op-06', s: ['S5'] }, { n: 6, name: 'Extract', screen: 'op-07', s: ['S6', 'S7'] },
    { n: 7, name: 'Reconcile (gate)', screen: 'op-07', s: ['S8', 'S9', 'S10', 'S11'] }, { n: 8, name: 'Analyse', screen: 'op-08', s: ['S13'] },
    { n: 9, name: 'Red-team', screen: 'op-08', s: ['S14'] }, { n: 10, name: 'Judgment forks', screen: 'op-09', s: ['S12'] },
    { n: 11, name: 'Output validation', screen: 'op-10', s: ['S15', 'S16'] }, { n: 12, name: 'Deliver', screen: 'op-11', s: ['S17'] },
    { n: 13, name: 'Tier-1 asks', screen: 'op-11', s: ['S18'] }
  ];
  /* stepper(engagementId): [{ n, name, screen, state: done|current|input|blocked|todo }] */
  PG.stepper = function (engId) {
    var e = PG.engagements.filter(function (x) { return x.id === (engId || PG.company.engagementId); })[0];
    if (!e) return [];
    var idx = +e.stage.slice(1), cur = 1;
    PG.steps13.forEach(function (st) { if (st.s.some(function (s) { return +s.slice(1) <= idx; })) cur = st.n; });
    var delivered = /deliver/i.test(e.status) || idx >= 18;
    return PG.steps13.map(function (st) {
      var state = 'todo';
      if (delivered || st.n < cur) state = 'done';
      else if (st.n === cur) state = e.gate === 'blocked' ? 'blocked' : (/wait|input|fork|client/i.test(e.status) ? 'input' : 'current');
      return { n: st.n, name: st.name, screen: st.screen, state: state };
    });
  };

  /* ---- engagements (OP-02). Extra fields: band, openForks, redteam, industryShort ---- */
  PG.engagements = [
    { id: 'ENG-2026-014', client: 'Sample Exporter Pvt Ltd', industry: 'Consumer — Agro & food exports', band: '₹1–5 Cr', stage: 'S8', status: 'Blocked at reconciliation gate', gate: 'blocked', updated: '2026-09-28 16:42', operator: 'aswin', openForks: 7, redteam: 'issues' },
    { id: 'ENG-2026-013', client: 'Coastal Cashew Traders LLP', industry: 'Consumer — Agro & food processing', band: '₹5–25 Cr', stage: 'S12', status: 'Waiting on 3 judgment forks', gate: 'pass', updated: '2026-09-28 11:05', operator: 'priya', openForks: 3, redteam: 'pending' },
    { id: 'ENG-2026-012', client: 'Varadha Plastics Pvt Ltd', industry: 'Energy & Materials — Plastics', band: '₹5–25 Cr', stage: 'S13', status: 'Analysis running', gate: 'pass', updated: '2026-09-27 19:20', operator: 'rohan', openForks: 0, redteam: 'pending' },
    { id: 'ENG-2026-011', client: 'Kaveri Auto Components Pvt Ltd', industry: 'Advanced Industries — Auto components', band: '₹25–100 Cr', stage: 'S8', status: 'Partial: 2 of 3 controls pass', gate: 'partial', updated: '2026-09-27 15:48', operator: 'priya', openForks: 2, redteam: 'pending' },
    { id: 'ENG-2026-010', client: 'Nilgiri Tea Estates Pvt Ltd', industry: 'Consumer — Agro & food processing', band: '₹5–25 Cr', stage: 'S16', status: 'Output validation: 2 checks failing', gate: 'pass', updated: '2026-09-26 17:31', operator: 'aswin', openForks: 0, redteam: 'clear' },
    { id: 'ENG-2026-009', client: 'Meenakshi Handlooms', industry: 'Consumer — Textiles', band: '₹1–5 Cr', stage: 'S4', status: 'Waiting on client files', gate: 'pass', updated: '2026-09-25 10:12', operator: 'rohan', openForks: 0, redteam: 'pending' },
    { id: 'ENG-2026-008', client: 'Southern Spice Mills Pvt Ltd', industry: 'Consumer — Agro & food processing', band: '₹5–25 Cr', stage: 'S18', status: 'Delivered', gate: 'pass', updated: '2026-09-19 14:02', operator: 'aswin', openForks: 0, redteam: 'clear' },
    { id: 'ENG-2026-007', client: 'Anand Precision Tools LLP', industry: 'Advanced Industries — Machinery', band: '₹1–5 Cr', stage: 'S18', status: 'Delivered', gate: 'pass', updated: '2026-09-08 12:40', operator: 'priya', openForks: 0, redteam: 'clear' },
    { id: 'ENG-2026-015', client: 'Lotus Organics Pvt Ltd', industry: 'Consumer — FMCG', band: '<₹1 Cr', stage: 'S1', status: 'Intake draft', gate: 'pass', updated: '2026-09-28 09:31', operator: 'rohan', openForks: 0, redteam: 'pending' }
  ];
  PG.operators = [
    { id: 'op:aswin', name: 'Aswin', role: 'Owner' }, { id: 'op:priya', name: 'Priya', role: 'Operator' }, { id: 'op:rohan', name: 'Rohan', role: 'Operator' }
  ];

  /* ---- intake (OP-03) ---- */
  PG.intake = {
    problemText: 'We export gherkins in barrels. Sales go up every year but there is no profit and we keep borrowing from the bank. I want to know where the money is going and whether my sister company is eating our cash.',
    chips: ['I’m working hard but there’s no profit', 'My debt keeps growing', 'There’s never enough cash in the bank'],
    industry: 'Consumer — Agro & food exports', industryFamily: 'Consumer & Retail', subIndustry: 'Agro & food exports',
    businessModel: 'Exporter', entityType: 'Pvt Ltd', turnoverBand: '₹1–5 Cr', accountingSystem: 'Tally', financialYearEnd: '31 March',
    reportingCurrency: 'INR', hasExports: true, urgency: 'Urgent',
    allChips: [
      ['I’m working hard but there’s no profit', 'M1'], ['There’s never enough cash in the bank', 'M2'], ['My costs keep rising and I don’t know where', 'M4'],
      ['I don’t know if I’m charging enough', 'M3'], ['Customers pay me very late', 'M2'], ['My debt keeps growing', 'M2 / M11'], ['Sales are flat or falling', 'M5'],
      ['I depend on too few customers', 'M9'], ['My factory wastes too much material', 'M6'], ['I don’t know which product actually makes money', 'M1 / M3'],
      ['I want to expand but don’t know if I can afford it', 'M8 / M2'], ['I might not survive the next 6 months', 'M11'], ['I want to raise money or sell the business', 'M12'],
      ['My team feels too big / too small', 'M7'], ['I’m losing orders to competitors on price', 'M3 / M5'], ['I want to enter a new market or country', 'M8'],
      ['Should I buy software or automate something?', 'M10'], ['Buyers are asking for certifications I don’t have', 'M13'], ['Something else', null]
    ].map(function (c) { return { text: c[0], module: c[1] }; })
  };

  /* ---- scoping (OP-04). The restated sentence carries no figures, no assumed cause and no desired outcome (spec 4.3). ---- */
  (function () {
    PG.scoping = {
      restatedProblem: 'Sample Exporter sells more every year, yet the owner sees no profit and the business keeps borrowing from the bank.',
      model: 'Claude Opus 5.5', effort: 'high', promptVersion: 'scoping@v1.0.0', maxQuestions: 5, confirmedBy: null,
      questions: [
        { q: 'Do your buyers pay in advance, on a letter of credit, or on credit? And how many days?', a: 'A mix', options: ['In advance', 'Letter of credit', 'On credit', 'A mix', 'I’m not sure'], changes: 'Routes to M2 and adds Debtor ageing to the document ask. It also decides whether "revenue vs cash received" needs a payment-terms note.' },
        { q: 'Do you send money to, or receive money from, another company you or your family own?', a: 'Yes, regularly', options: ['Yes, regularly', 'Occasionally', 'No', 'I’m not sure'], changes: 'Turns on related-party handling: creates fork F-02 (your rule for these flows) and reports the net, never the gross, as sales or cost.' },
        { q: 'Which cost worries you most?', a: 'Raw material', options: ['Raw material', 'Labour', 'Freight', 'Interest', 'I’m not sure'], changes: 'Routes to M4 (cost reduction) and asks the analysis to test raw-material yield first. It does not change any number.' },
        { q: 'Is any loan or repayment overdue at the moment?', a: 'No, all on time', options: ['Yes, something is overdue', 'No, all on time', 'I’m not sure'], changes: 'If yes, M11 (turnaround) is added and cash documents are asked for first. If no, M11 stays optional.' }
      ]
    };
  })();

  /* ---- modules (OP-05): 13 fixed IDs (spec 6.3). threshold 0.45. ---- */
  PG.moduleThreshold = 0.45;
  PG.modules = [
    { id: 'M1', name: 'Profitability diagnostic', confidence: 0.91, reason: 'Sales rise every year yet the owner reports "no profit"; the after-interest result is negative in two of three years.', selected: true, release: 'v1' },
    { id: 'M2', name: 'Cash & working capital', confidence: 0.84, reason: 'Borrowing rises every year and bank receipts from customers are well below invoiced sales.', selected: true, release: 'v1' },
    { id: 'M3', name: 'Pricing', confidence: 0.52, reason: 'Contribution margin is thin, but the owner did not say buyers set the price. Above the threshold, ranked fifth, so outside the three kept.', selected: false, release: 'v1' },
    { id: 'M4', name: 'Cost reduction', confidence: 0.66, reason: 'Raw material is the largest cost and the owner named it as the main worry.', selected: true, release: 'v1' },
    { id: 'M5', name: 'Growth & sales engine', confidence: 0.31, reason: 'Sales are growing; nothing in the intake asks for more sales.', selected: false, release: 'v2' },
    { id: 'M6', name: 'Factory & supply chain', confidence: 0.41, reason: 'Yield is not measured in the books. Needs a batch record that has not been supplied.', selected: false, release: 'v1' },
    { id: 'M7', name: 'Organisation & people', confidence: 0.12, reason: 'No mention of team size or roles.', selected: false, release: 'v3' },
    { id: 'M8', name: 'Strategy / where to play', confidence: 0.19, reason: 'No expansion question was asked.', selected: false, release: 'v2' },
    { id: 'M9', name: 'Risk & concentration', confidence: 0.44, reason: 'Three buyers account for more than half of sales, but the owner did not raise it.', selected: false, release: 'v2' },
    { id: 'M10', name: 'Digital & automation', confidence: 0.08, reason: 'No software or automation question.', selected: false, release: 'v3' },
    { id: 'M11', name: 'Turnaround / distress', confidence: 0.58, reason: 'Growing borrowing with negative after-interest results; urgency is "Urgent", not "Crisis", so it is not added automatically. Ranked fourth, outside the three kept.', selected: false, release: 'v1' },
    { id: 'M12', name: 'M&A / valuation / fundraise', confidence: 0.14, reason: 'No mention of raising money or selling.', selected: false, release: 'v2' },
    { id: 'M13', name: 'Sustainability & compliance', confidence: 0.17, reason: 'No certification question.', selected: false, release: 'v3' }
  ];
  PG.moduleOverrides = [];   /* none yet: the operator has not changed the suggested three (M1, M2, M4) */

  /* ---- documents (OP-06) ---- */
  (function () {
    var D = [];
    function doc(name, type, tier, status, rows, extra) {
      var e = extra || {};
      D.push({ name: name, type: type, tier: tier, status: status, rows: rows, sha: status === 'requested' ? null : hex('file:' + name, 8), reason: e.reason || null,
        size: e.size || null, uploaded: e.uploaded || null, unlocks: e.unlocks || null, percent: e.percent || null, format: (name.match(/\.([a-z0-9]+)$/i) || [, ''])[1].toLowerCase() });
    }
    PG.periods.forEach(function (k) {
      var c = CAL[k], f = PG.fy[k];
      doc(FILES.bank(c), 'Bank book (Tally export)', 0, 'accepted', f.bankRecords, { size: k === 'Q1FY27' ? '1.2 MB' : (k === 'FY24' ? '3.1 MB' : k === 'FY25' ? '3.6 MB' : '3.9 MB'), uploaded: '2026-09-1' + (k === 'FY24' ? '1' : k === 'FY25' ? '1' : k === 'FY26' ? '2' : '9'), unlocks: 'Money in and out, sources and uses, loans by facility' });
      doc(FILES.sales(c), 'Sales register', 0, 'accepted', f.salesRows, { size: '0.' + (2 + PG.periods.indexOf(k)) + ' MB', uploaded: '2026-09-1' + (k === 'Q1FY27' ? '9' : '2'), unlocks: 'Revenue, customers, containers' });
    });
    doc(FILES.tb(CAL.FY24), 'Trial balance', 0, 'running', 0, { size: '0.4 MB', uploaded: '2026-09-28', percent: 64, unlocks: 'Cross-check of sales and loan ledgers for FY24' });
    doc(FILES.tb(CAL.FY25), 'Trial balance', 0, 'accepted', 178, { size: '0.4 MB', uploaded: '2026-09-20', unlocks: 'Cross-check of sales and loan ledgers for FY25' });
    doc(FILES.tb(CAL.FY26), 'Trial balance', 0, 'accepted', 186, { size: '0.4 MB', uploaded: '2026-09-20', unlocks: 'Cross-check of sales and loan ledgers for FY26' });
    doc(FILES.loans, 'Loan ledgers (four facilities)', 1, 'accepted', 412, { size: '0.7 MB', uploaded: '2026-09-20', unlocks: 'Drawings and repayments by facility' });
    doc('Debtor_Ageing_31Mar2026.xlsx', 'Debtor ageing', 1, 'requested', 0, { unlocks: 'How late customers really pay (module M2)' });
    doc('Loan_Sanction_Letters.docx', 'Bank sanction letters', 1, 'requested', 0, { unlocks: 'Outstanding loan balance and interest rates (fork F-08)' });
    doc('Bank_Statement_FY2024-25.pdf', 'Bank statement (PDF)', 0, 'rejected', 0, { size: '6.8 MB', uploaded: '2026-09-12', reason: 'PDF text can join neighbouring numbers, and it cannot be checked to the paisa. Export the same report as Excel or CSV from Tally.' });
    doc('Stock_Sheet_Mar26.jpg', 'Stock sheet (photo)', 2, 'rejected', 0, { size: '2.4 MB', uploaded: '2026-09-20', reason: 'Photos and scans cannot be read reliably: a smudged 8 can pass for a 3. Export the stock report from the software as Excel or CSV.' });
    PG.documents = D;
  })();

  /* ---- extraction (OP-07 tiles). records = Σ rows of accepted documents. ---- */
  PG.extraction = {
    records: PG.documents.filter(function (d) { return d.status === 'accepted'; }).reduce(function (t, d) { return t + d.rows; }, 0),
    paragraphRecords: 214, asPerDetailsExpanded: 37, bfcoExcluded: 46, mergedRowsSplit: 19, drCrDedup: 1206, gluedVoucherFixed: 63, strayRowsFlagged: 1, dateTyposFlagged: 1
  };

  /* ---- controls (OP-07) ---- */
  (function () {
    var TB = { FY25: 963105428, FY26: 1041572906 };
    var out = [];
    function rec(period, kind, doc, check, expected, actual, note) {
      var id = cid(period, kind), missing = expected === null;
      var res = missing ? 'missing' : (Math.abs(actual - expected) <= Math.max(1, Math.abs(expected) * 0.00001) ? 'pass' : 'fail');
      out.push({ id: id, period: period, kind: kind, doc: doc, check: check, expected: expected, actual: actual, result: res, note: note || null });
    }
    CONTROL_PLAN.forEach(function (p) {
      var k = p[0], kind = p[1], f = PG.fy[k], c = CAL[k], bb = FILES.bank(c), sr = FILES.sales(c), q1 = k === 'Q1FY27';
      var ki = PG.periods.indexOf(k), prev = ki > 0 ? PG.fy[PG.periods[ki - 1]] : null;
      var printedRev = f.revenue.v + (k === 'FY25' ? STRAY.amount : 0);
      var custInv = 0; f.customers.forEach(function (x) { custInv += x.invoices; });
      if (kind === 'bb-debit') rec(k, kind, bb, 'Bank book: Σ debit column = printed debit grand total', q1 ? null : f.moneyOut.v, f.moneyOut.v, q1 ? 'The last page of the export, with the printed grand totals, was not supplied.' : null);
      else if (kind === 'bb-credit') rec(k, kind, bb, 'Bank book: Σ credit column = printed credit grand total', q1 ? null : f.moneyIn.v, f.moneyIn.v, q1 ? 'The last page of the export, with the printed grand totals, was not supplied.' : null);
      else if (kind === 'bb-close') rec(k, kind, bb, 'Bank book: opening + credits − debits = printed closing balance', f.closing.v, f.opening.v + f.moneyIn.v - f.moneyOut.v);
      else if (kind === 'bb-open') rec(k, kind, bb, 'Bank book: opening balance = closing balance of ' + prev.short, prev.closing.v, f.opening.v);
      else if (kind === 'sr-total') rec(k, kind, sr, 'Sales register: Σ sales values = printed grand total', printedRev, f.revenue.v, k === 'FY25' ? 'Printed total is ' + PG.fmtINR(printedRev) + '; the extracted values add to ' + PG.fmtINR(f.revenue.v) + '.' : null);
      else if (kind === 'sr-count') rec(k, kind, sr, 'Sales register: invoice count = printed count', f.invoiceCount, custInv);
      else if (kind === 'tb') rec(k, kind, FILES.tb(c), 'Trial balance: Σ debit = Σ credit', TB[k], TB[k]);
      else if (kind === 'ln-drawn') rec(k, kind, FILES.loans, 'Loan ledgers: Σ drawings = bank-book loans received', f.inSplit[0].amt.v, PG.loansNet(k).drawn);
      else if (kind === 'ln-repaid') rec(k, kind, FILES.loans, 'Loan ledgers: Σ principal repaid = bank-book loan repayments', f.outSplit[0].amt.v, PG.loansNet(k).repaid);
      else if (kind === 'tb-sales') rec(k, kind, FILES.tb(c), 'Trial balance sales ledger = sales register total', f.revenue.v, f.revenue.v);
    });
    PG.controls = out;
  })();

  /* ---- discrepancy diagnosis (spec 10.4 order) ---- */
  (function () {
    var c = PG.controls.filter(function (x) { return x.result === 'fail'; })[0];
    PG.discrepancies = [{
      controlId: c.id,
      summary: 'The printed grand total is ' + PG.fmtINR(STRAY.amount) + ' higher than the sum of the extracted invoice rows. The whole difference is one stray value in cell ' + STRAY.cell + '.',
      delta: c.actual - c.expected,
      actions: [
        { id: 'fork', label: 'Send to fork F-03', detail: 'Ask the owner: duplicate of ' + STRAY.invoice + ' or a real second sale?' },
        { id: 'request', label: 'Request the control page from the client', detail: 'Ask for the signed sales summary that shows the year’s total.' },
        { id: 'unexplained', label: 'Report as unexplained finding', detail: 'Only if the cause were unknown. Not applicable here: the cause is found.' }
      ],
      steps: [
        { n: 1, name: 'Totals row or subtotal included in the sum', state: 'found', detail: 'Cell ' + STRAY.cell + ' has no invoice number, date or customer and holds ' + PG.fmtINR(STRAY.amount) + '. It sits inside the printed total formula.' },
        { n: 2, name: 'Duplicate record (same value, no metadata)', state: 'found', detail: 'Same value as ' + STRAY.invoice + ' (row ' + STRAY.invoiceRow + ', ' + STRAY.customer + '). One exact match in the register. Whether it is a duplicate or a real second sale is a judgment call: fork F-03.' },
        { n: 3, name: 'Records outside table structures (Word paragraphs)', state: 'checked', detail: 'Not applicable: the file is .xlsx, so there are no paragraphs outside tables. 0 records recovered.' },
        { n: 4, name: 'Formula range error in the source workbook', state: 'found', detail: 'Cell G52 holds =SUM(G2:G51). The 49 invoices are in rows 2 to 50, so the range reaches one row too far and includes ' + STRAY.cell + '.' },
        { n: 5, name: 'Page-boundary cumulative rows', state: 'checked', detail: 'Not applicable to a spreadsheet. No brought-forward or carried-over rows found.' },
        { n: 6, name: 'Rounding / FX conversion', state: 'checked', detail: 'The difference is exact to the rupee. Tolerance is zero and the source declares no rounding rule, so rounding and FX are ruled out.' },
        { n: 7, name: 'Genuinely unexplained: report it, never plug', state: 'pending', detail: 'Not reached: steps 1, 2 and 4 explain the whole difference. Had they not, the gap would be reported as UNEXPLAINED. No balancing entry exists in this system.' }
      ]
    }];
  })();

  /* ---- frozen fact model strip (OP-10) ---- */
  PG.factModel = {
    version: 'fm-1.3.0', build: 14, frozenAt: '2026-09-28 15:10:42', sha256: hex('efm.v14|fm-1.3.0', 64),
    metrics: 148, records: PG.extraction.records, forksApplied: 5, forksOpen: 7, periods: PG.periods.slice(), registry: 'metrics.yaml@v9'
  };

  /* ---- issue tree (OP-08). Values are Figures; every parent's children sum to it (MECE, code-checked). ---- */
  var _tn = 0;
  function TF(v, tag, hint, note, inputs) {
    _tn++;
    return F(v, tag, prov('P-TREE-' + pad(_tn, 2), { file: FM_FILE, cell: 'issue_tree.' + hint, records: 0, metric: 'tree_' + hint + '@FY26', fn: 'issue_tree@1.3.0', inputs: inputs || [], note: note }));
  }
  (function () {
    var f = PG.fy.FY26, lad = PG.ladder('FY26'), catByGroup = {};
    f.categories.forEach(function (ct) { (catByGroup[ct.group] = catByGroup[ct.group] || []).push(ct); });
    var exp = 0, dom = 0, expIns = [], domIns = [];
    f.customers.forEach(function (c) { if (/domestic/i.test(c.country)) { dom += c.amt.v; domIns.push(c.amt.prov); } else { exp += c.amt.v; expIns.push(c.amt.prov); } });
    var nExp = f.customers.filter(function (c) { return !/domestic/i.test(c.country); }).length;
    function grpNode(g, id, label) {
      var cats = catByGroup[g], node = { id: id, text: label, status: 'confirmed', fig: F(sumNums(cats), 'D', f.ladder[g].prov), children: [] };
      if (cats.length > 1) cats.forEach(function (ct, i) { node.children.push({ id: id + '.' + (i + 1), text: ct.name, status: 'confirmed', fig: ct.amt, children: [] }); });
      return node;
    }
    var opChildren = [
      grpNode('rawMaterial', 'T2.1', 'Raw material'), grpNode('packing', 'T2.2', 'Packing'), grpNode('freight', 'T2.3', 'Freight & port'),
      grpNode('labour', 'T2.4', 'Labour'), grpNode('otherOpex', 'T2.5', 'Other operating costs (' + catByGroup.otherOpex.length + ' categories)')
    ];
    opChildren[4].status = 'resplit';
    var otherShare = lad.otherOpex / f.operatingSpend.v * 100;
    var tree = {
      id: 'T0', text: 'Why was the FY26 after-interest result ' + PG.fmtL(lad.afterInterest) + ' on ' + PG.fmtL(lad.revenue) + ' of invoiced sales?', status: 'open',
      fig: TF(lad.afterInterest, 'D', 'after_interest', 'Revenue − operating spend − interest.', [f.revenue.prov, f.operatingSpend.prov, f.interest.prov]),
      formula: 'Result = Revenue − Operating spend − Interest',
      children: [
        { id: 'T1', text: 'Revenue (invoiced)', status: 'confirmed', fig: F(f.revenue.v, 'V', f.revenue.prov), children: [
          { id: 'T1.1', text: 'Export buyers (' + nExp + ' customers)', status: 'confirmed', fig: TF(exp, 'D', 'revenue_export', 'Σ of export customers.', expIns), children: [] },
          { id: 'T1.2', text: 'Domestic buyer (1 customer)', status: 'confirmed', fig: TF(dom, 'D', 'revenue_domestic', 'Σ of domestic customers.', domIns), children: [] }
        ] },
        { id: 'T2', text: 'Operating spend', status: 'open', fig: F(f.operatingSpend.v, 'D', f.operatingSpend.prov), children: opChildren, mece: { ok: false, reason: 'OTHER > 5%', bucket: 'Other operating costs', share: otherShare } },
        { id: 'T3', text: 'Interest paid', status: 'confirmed', fig: F(f.interest.v, 'V', f.interest.prov), children: [] }
      ]
    };
    /* MECE evaluated by code: children must sum to parent; an "other" bucket over 5% flags the parent */
    (function mece(n) {
      if (!n.children || !n.children.length) return;
      var signs = n.id === 'T0' ? [1, -1, -1] : null, t = 0;
      n.children.forEach(function (c, i) { t += (signs ? signs[i] : 1) * c.fig.v; });
      n.meceSum = { parentValue: n.fig.v, childrenSum: t, ok: Math.abs(t - n.fig.v) <= 1 };
      n.children.forEach(mece);
    })(tree);
    tree.children[1].mece.ok = false;
    PG.issueTree = tree;
  })();

  /* ---- hypotheses (OP-08). Results are computed from the data, never typed. ---- */
  (function () {
    var a = PG.ladder('FY24'), b = PG.ladder('FY26'), rv24 = PG.revenueVsCash('FY24'), rv26 = PG.revenueVsCash('FY26');
    var over24 = a.pct.labour + a.pct.otherOpex, over26 = b.pct.labour + b.pct.otherOpex;
    function pp(x) { return PG.pct(x, 100); }
    PG.hypotheses = [
      { id: 'H1', text: 'Raw material takes a growing share of revenue, so contribution is shrinking.',
        test: 'Raw material ÷ revenue, FY24 vs FY26. Disproved if the share is flat or falling.', result: b.pct.rawMaterial > a.pct.rawMaterial + 1 ? 'supported' : 'rejected',
        evidence: 'Raw material was ' + pp(a.pct.rawMaterial) + ' of revenue in FY24 and ' + pp(b.pct.rawMaterial) + ' in FY26. Contribution margin moved from ' + pp(a.pct.contribution) + ' to ' + pp(b.pct.contribution) + '.', tag: 'D' },
      { id: 'H2', text: 'Labour and overheads have grown faster than sales.',
        test: '(Labour + other operating) ÷ revenue, FY24 vs FY26. Disproved if the share falls.', result: over26 > over24 ? 'supported' : 'rejected',
        evidence: 'Labour and other operating costs were ' + pp(over24) + ' of revenue in FY24 and ' + pp(over26) + ' in FY26.', tag: 'D' },
      { id: 'H3', text: 'Interest cost is larger than the operating margin, so any margin is consumed by the bank.',
        test: 'Interest paid vs operating margin, FY26. Disproved if operating margin ≥ interest.', result: b.interest > b.operating ? 'supported' : 'rejected',
        evidence: 'Interest paid was ' + PG.fmtL(b.interest) + ' against an operating margin of ' + PG.fmtL(b.operating) + ' in FY26.', tag: 'V' },
      { id: 'H4', text: 'Rising borrowing is bridging the gap between invoiced sales and cash received from customers.',
        test: 'Trade receipts ÷ revenue and net drawn − repaid, FY24 vs FY26. Disproved if collections rose or borrowing fell.', result: (rv26.pctReceived < rv24.pctReceived && PG.loansNet('FY26').net > PG.loansNet('FY24').net) ? 'supported' : 'rejected',
        evidence: 'Trade cash landed in the bank fell from ' + pp(rv24.pctReceived) + ' to ' + pp(rv26.pctReceived) + ' of invoiced sales while net drawn − repaid rose from ' + PG.fmtSigned(PG.loansNet('FY24').net) + ' to ' + PG.fmtSigned(PG.loansNet('FY26').net) + '. Export proceeds landing in the packing-credit account (FF-01) explain part of the gap.', tag: 'D' },
      { id: 'H5', text: 'Sales growth in FY25 is real and not inflated by the stray register row.',
        test: 'FY25 register total with and without cell ' + STRAY.cell + '. Needs the owner’s answer to fork F-03.', result: 'blocked',
        evidence: 'FY25 revenue is ' + PG.fmtL(PG.fy.FY25.revenue.v) + ' without the stray row and ' + PG.fmtL(PG.fy.FY25.revenue.v + STRAY.amount) + ' with it.', tag: 'A' }
    ];
  })();

  /* ---- cross-metric consistency card (OP-08, lesson 13) ---- */
  (function () {
    var i25 = PG.fy.FY25.interest.v, i26 = PG.fy.FY26.interest.v, n25 = PG.loansNet('FY25').net, n26 = PG.loansNet('FY26').net;
    var rate = 0.105, impl = function (i) { return i / rate; };
    PG.consistency = [
      { id: 'X-07', title: 'Direction conflict: interest fell while net borrowing rose', status: 'unexplained',
        detail: 'Interest paid fell from ' + PG.fmtL(i25) + ' in FY25 to ' + PG.fmtL(i26) + ' in FY26 (' + PG.pct(i26 - i25, i25) + '), but net drawn − repaid rose from ' + PG.fmtSigned(n25) + ' to ' + PG.fmtSigned(n26) + '. Both cannot describe the same debt balance. The balance is not known (fork F-08).',
        action: 'The metric is labelled "net drawn − repaid (NOT balance)", never "debt outstanding". Balance shows as unknown until sanction letters arrive.' },
      { id: 'X-06', title: 'Interest-implied average balance', status: 'assumption', tag: 'A',
        detail: 'At a blended 10.5% a year (owner’s recollection, FF-10) interest implies an average balance of ' + PG.fmtCr(impl(PG.fy.FY24.interest.v)) + ' in FY24, ' + PG.fmtCr(impl(i25)) + ' in FY25 and ' + PG.fmtCr(impl(i26)) + ' in FY26. Shown only as a cross-check, never as the balance.',
        action: 'Confirm rates and balances from the bank sanction letters (requested).' },
      { id: 'X-01', title: 'Categories sum to operating spend', status: 'pass', detail: 'Σ of the 17 categories equals operating spend in every period, to the rupee.', action: null },
      { id: 'X-02', title: 'Bank equation ties in every period', status: 'pass', detail: 'Opening + money in − money out equals printed closing, and each closing equals the next opening.', action: null }
    ];
  })();

  /* ---- findings (OP-08). tag: V/D/A. source: analyst | redteam. Text is built from PG.fy. ---- */
  (function () {
    var b = PG.ladder('FY26'), a = PG.ladder('FY24'), f = PG.fy.FY26, L = PG.fmtL, ln24 = PG.loansNet('FY24').net, ln25 = PG.loansNet('FY25').net, ln26 = PG.loansNet('FY26').net;
    var rn = PG.relatedNet('FY26'), rv = PG.revenueVsCash('FY26'), cc = PG.concentration('FY26'), repay = PG.fy.FY26.payments[0];
    PG.findings = [
      { id: 'FND-01', source: 'analyst', tag: 'D', severity: 'major', status: 'open', loop: null, refs: ['operating_margin@FY26', 'interest_paid@FY26'], text: 'Before interest FY26 left only ' + L(b.operating) + ' (' + PG.pct(b.operating, b.revenue) + ' of revenue). Interest of ' + L(b.interest) + ' turned that into a loss of ' + L(-b.afterInterest) + '.' },
      { id: 'FND-02', source: 'analyst', tag: 'D', severity: 'major', status: 'open', loop: null, refs: ['contribution@FY24', 'contribution@FY26'], text: 'Contribution margin (revenue less raw material, packing and freight) fell from ' + PG.pct(a.contribution, a.revenue) + ' in FY24 to ' + PG.pct(b.contribution, b.revenue) + ' in FY26. Raw material is the largest line at ' + PG.pct(b.rawMaterial, b.revenue) + ' of revenue.' },
      { id: 'FND-03', source: 'analyst', tag: 'V', severity: 'major', status: 'open', loop: null, refs: ['trade_receipts@FY26', 'revenue_invoiced@FY26'], text: 'Trade cash landed in the bank was ' + L(rv.tradeReceipts) + ' (customer receipts plus ' + L(rv.govtReceipts) + ' of GST refunds and duty drawback), which is ' + PG.pct(rv.tradeReceipts, rv.revenue) + ' of invoiced sales. The rest reaches the bank through the packing-credit account (owner fact FF-01), so this is not a collections figure.' },
      { id: 'FND-04', source: 'analyst', tag: 'D', severity: 'major', status: 'open', loop: null, refs: ['net_drawn@FY24', 'net_drawn@FY25', 'net_drawn@FY26'], text: 'Net drawn − repaid was ' + PG.fmtSigned(ln24) + ' in FY24, ' + PG.fmtSigned(ln25) + ' in FY25 and ' + PG.fmtSigned(ln26) + ' in FY26. It is the movement in borrowing, not the balance; the balance is unknown.' },
      { id: 'FND-05', source: 'analyst', tag: 'D', severity: 'minor', status: 'open', loop: null, refs: ['related_net@FY26'], text: 'Under the owner’s rule (fork F-02) Sample Engineering Works funded the business by a net ' + L(rn.net) + ' in FY26. In FY24 the flow ran the other way (' + PG.fmtSigned(PG.relatedNet('FY24').net) + ').' },
      { id: 'FND-06', source: 'analyst', tag: 'D', severity: 'minor', status: 'open', loop: null, refs: ['customer_concentration@FY26'], text: 'The top three buyers account for ' + PG.pct(cc.top3Share, 100) + ' of FY26 revenue, and the largest alone for ' + PG.pct(cc.top1Share, 100) + '.' },
      { id: 'FND-07', source: 'analyst', tag: 'A', severity: 'minor', status: 'open', loop: null, refs: ['revenue_per_barrel@FY26', 'barrels_per_container'], text: 'Revenue per barrel was ' + PG.fmtINR(PG.perBarrel('FY26', f.revenue.v)) + ' in FY26 if 80 barrels fit in a container. The 80 is an owner estimate (assumption, fork F-06), so this figure is an assumption too.' },
      /* red-team, loop 1 (all closed) */
      { id: 'FND-08', source: 'redteam', tag: 'D', severity: 'minor', status: 'closed', loop: 1, check: 'R1', refs: ['revenue_invoiced@FY24'], text: 'The FY24 revenue in the issue tree did not tie to control ' + cid('FY24', 'sr-total') + '. Fixed: the tree now reads the frozen fact model.' },
      { id: 'FND-09', source: 'redteam', tag: 'D', severity: 'minor', status: 'closed', loop: 1, check: 'R6', refs: ['revenue_invoiced@FY26', 'trade_receipts@FY26'], text: 'A profit claim was backed by invoices only. Fixed: FND-03 now sets invoiced sales against cash received.' },
      { id: 'FND-10', source: 'redteam', tag: 'D', severity: 'minor', status: 'closed', loop: 1, check: 'R7', refs: ['net_drawn@FY26'], text: 'Rising borrowing was styled as a neutral increase. Fixed: shown as "DEBT UP" with a bold arrow and the word, never by colour.' },
      { id: 'FND-11', source: 'redteam', tag: 'D', severity: 'minor', status: 'closed', loop: 1, check: 'R8', refs: ['periods'], text: 'Q1 FY27 was left out of the consolidated view without saying so. Fixed: a note states that the partial period is excluded.' },
      { id: 'FND-12', source: 'redteam', tag: 'D', severity: 'minor', status: 'closed', loop: 1, check: 'R9', refs: ['contribution@FY26'], text: 'A stated percentage did not recompute from its stated absolutes. Fixed: all percentages are now computed by code from the figures shown.' },
      { id: 'FND-13', source: 'redteam', tag: 'D', severity: 'minor', status: 'closed', loop: 1, check: 'R10', refs: ['recommendations'], text: 'One recommendation cited no number. Fixed: every plan row now points to a figure in the analysis.' },
      /* red-team, loop 2 (open) */
      { id: 'FND-14', source: 'redteam', tag: 'D', severity: 'major', status: 'open', loop: 2, check: 'R5', refs: ['money_out_loans@FY26', 'payment_pmt-1187@FY26'], text: 'Debt and cash moved, but sources & uses does not say where the ' + L(repay.amt.v) + ' repayment on ' + PG.fmtDate(repay.date) + ' (voucher ' + repay.voucher + ') came from. Raise it as a fork; do not infer the answer.', fork: 'F-11' },
      { id: 'FND-15', source: 'redteam', tag: 'A', severity: 'major', status: 'open', loop: 2, check: 'R4', refs: ['revenue_invoiced@FY25'], text: 'The headline "no profit in two of three years" leans on FY25 revenue, which excludes the stray row of ' + PG.fmtINR(STRAY.amount) + '. An input that depends on an unanswered fork is presented as fact.', fork: 'F-03' },
      { id: 'FND-16', source: 'redteam', tag: 'D', severity: 'minor', status: 'open', loop: 2, check: 'R3', refs: ['operating_spend@FY26'], text: '"Other operating costs" is ' + PG.pct(b.otherOpex, f.operatingSpend.v) + ' of operating spend, over the 5% limit for an "other" bucket. Re-split it by category before the tree can pass.' }
    ];
  })();

  /* ---- red-team (OP-08, Stage 9). Vendor differs from the analyst's vendor. ---- */
  PG.redteam = {
    vendor: 'OpenAI GPT-6 Astra (narrative) + Google Gemini 3.8 Flash (claim by claim)', analystVendor: 'Anthropic Claude Opus 5.5', maxLoops: 3, currentLoop: 2, status: 'issues',
    runs: [{ loop: 1, issues: 6, closed: 6 }, { loop: 2, issues: 3, closed: 0 }],
    receives: 'Claims package and source data only. Never the reasoning that produced the analysis.',
    checklist: [
      { id: 'R1', check: 'Does every headline figure tie to a source control total?', result: 'pass' },
      { id: 'R2', check: 'Any line item with no underlying transactions? (plug detection)', result: 'pass' },
      { id: 'R3', check: 'Do all MECE splits sum to their parent, with no "other" bucket over 5%?', result: 'fail', issue: 'FND-16' },
      { id: 'R4', check: 'Any conclusion resting on an assumption-tagged figure but presented as fact?', result: 'fail', issue: 'FND-15' },
      { id: 'R5', check: 'If debt or cash moved, was sources & uses run and the source of the cash stated?', result: 'fail', issue: 'FND-14' },
      { id: 'R6', check: 'Any accrual vs cash confusion: is a profit claim backed by cash collected?', result: 'pass' },
      { id: 'R7', check: 'Are direction semantics correct (debt up is bad)?', result: 'pass' },
      { id: 'R8', check: 'Any period, account or document excluded without explanation?', result: 'pass' },
      { id: 'R9', check: 'Do stated percentages recompute from the stated absolutes?', result: 'pass' },
      { id: 'R10', check: 'Is any recommendation unsupported by a number in the analysis?', result: 'pass' }
    ]
  };

  /* ---- judgment forks (OP-09): F-01..F-12 ---- */
  (function () {
    var L = PG.fmtL, f26 = PG.fy.FY26, f25 = PG.fy.FY25, f24 = PG.fy.FY24, rep = f26.payments[0], ind = 0;
    f26.individuals.forEach(function (x) { if (x.fork) ind += x.amt.v; });
    var nInd = f26.individuals.filter(function (x) { return x.fork; }).length;
    var NS = function (rule) { return { label: 'I’m not sure', effect: 'The conservative option is applied: ' + rule + ' The figure is tagged ASSUMPTION and listed in the caveats.', notSure: true }; };
    var rvpb = function (n) { return PG.fmtINR(f26.revenue.v / (f26.containers.v * n)); };
    var typoAmt = 874250;
    PG.typoRow = { period: 'FY24', invoice: 'INV-24-041', row: 42, cell: 'B42', raw: '13.03.20026', amount: typoAmt };
    PG.forks = [
      { id: 'F-01', pack: 'P1 Data', origin: 'S5 ingest', asked: 'operator', isBlocking: false, stage: 'S12',
        question: 'The FY24 bank book was converted from PDF to Word, which is how transactions end up outside tables. Do you have the original PDF or a Tally XML export?',
        evidence: [{ ref: FILES.bank(CAL.FY24) + ' › producer', what: 'Word file produced by a PDF converter', value: 'converted-from-PDF score 0.94' }],
        options: [{ label: 'Yes, the original text PDF', effect: 'The original is parsed by code and cross-checked against the Word file. Both must give the same totals.' }, { label: 'Yes, a Tally XML export', effect: 'The XML becomes the primary source; the Word file is kept as a cross-check.' }, { label: 'No, only the Word file', effect: 'The Word file stays the only source and the paragraph rule (TALLY-01) carries all the risk.' }, NS('the Word file is used alone.')],
        blocking: [], answer: 'Yes, the original text PDF', answeredBy: 'op:priya', answeredAt: '2026-09-12 11:26:10', conservative: 2 },
      { id: 'F-02', pack: 'P2 Model', origin: 'Scoping question 2', asked: 'owner', isBlocking: false, stage: 'S12',
        question: 'Sample Engineering Works sent ' + L(f26.related.received.v) + ' to the company and received ' + L(f26.related.paid.v) + ' back in FY26. How should we treat money moving between the two companies?',
        evidence: [{ ref: PG.prov['P-FY26-IN-REL'].file + ' › ledger "Sample Engineering Works"', what: 'Received in FY26', value: PG.fmtINR(f26.related.received.v) }, { ref: PG.prov['P-FY26-OUT-REL'].file + ' › ledger "Sample Engineering Works"', what: 'Paid in FY26', value: PG.fmtINR(f26.related.paid.v) }],
        options: [{ label: 'Related-party financing: report the net', effect: 'FY26 net is ' + PG.fmtSigned(PG.relatedNet('FY26').net) + ', verdict "' + PG.relatedNet('FY26').verdict + '". Never counted as sales or cost.' }, { label: 'Trade with the sister company', effect: 'The receipts would count as revenue and the payments as operating spend, changing the FY26 result.' }, { label: 'Capital contribution', effect: 'Receipts would move to equity and stop counting as borrowing.' }, NS('reported as related-party financing, net.')],
        blocking: [], answer: 'Related-party financing: report the net', answeredBy: 'op:aswin', answeredAt: '2026-09-14 17:02:31', conservative: 0, ownerRule: true },
      { id: 'F-03', pack: 'P1 Data', origin: 'S8 reconcile (control ' + cid('FY25', 'sr-total') + ')', asked: 'owner', isBlocking: true, stage: 'S12',
        question: 'The FY25 sales register has one row (cell ' + STRAY.cell + ') with no invoice number, date or customer, worth ' + PG.fmtINR(STRAY.amount) + ', the same value as invoice ' + STRAY.invoice + '. Is it a duplicate, or a real second sale?',
        evidence: [{ ref: FILES.sales(CAL.FY25) + ' › Register › ' + STRAY.cell, what: 'Stray value, no invoice number, date or customer', value: PG.fmtINR(STRAY.amount) }, { ref: FILES.sales(CAL.FY25) + ' › Register › G' + STRAY.invoiceRow, what: STRAY.invoice + ' (' + STRAY.customer + ')', value: PG.fmtINR(STRAY.amount) }, { ref: FILES.sales(CAL.FY25) + ' › Register › G52', what: 'Printed total, =SUM(G2:G51)', value: PG.fmtINR(f25.revenue.v + STRAY.amount) }],
        options: [{ label: 'Duplicate: exclude it', effect: 'FY25 revenue stays ' + L(f25.revenue.v) + '. Control ' + cid('FY25', 'sr-total') + ' stays flagged until the owner’s answer is logged as the explanation.' }, { label: 'A real second sale: include it', effect: 'FY25 revenue becomes ' + L(f25.revenue.v + STRAY.amount) + ' (' + PG.fmtSigned(STRAY.amount) + '). Control ' + cid('FY25', 'sr-total') + ' passes and the FY25 result moves from ' + L(PG.ladder('FY25').afterInterest) + ' to ' + PG.fmtSigned(PG.ladder('FY25').afterInterest + STRAY.amount) + ' after interest.' }, NS('the row is treated as a duplicate and excluded.')],
        blocking: ['revenue_invoiced@FY25', 'revenue_customer_01@FY25', 'margin_ladder@FY25', 'after_interest@FY25', 'revenue_invoiced@CONS'], answer: null, conservative: 0 },
      { id: 'F-04', pack: 'P1 Data', origin: 'S7 extract (rule XLS-02)', asked: 'owner', isBlocking: true, stage: 'S12',
        question: 'Invoice ' + PG.typoRow.invoice + ' (' + PG.fmtINR(typoAmt) + ') is dated "' + PG.typoRow.raw + '" in the FY24 sales register. Which date is meant?',
        evidence: [{ ref: FILES.sales(CAL.FY24) + ' › Register › ' + PG.typoRow.cell, what: 'Raw date text', value: PG.typoRow.raw }, { ref: FILES.sales(CAL.FY24) + ' › Register › rows ' + (PG.typoRow.row - 1) + ' and ' + (PG.typoRow.row + 1), what: 'Neighbouring invoices are dated', value: '11 Mar 2024 and 15 Mar 2024' }],
        options: [{ label: '13 March 2024 (FY24)', effect: 'No change: FY24 revenue stays ' + L(f24.revenue.v) + '.' }, { label: '13 March 2025 (FY25)', effect: 'FY24 revenue falls to ' + L(f24.revenue.v - typoAmt) + ' and FY25 rises to ' + L(f25.revenue.v + typoAmt) + '.' }, NS('the invoice stays in FY24.')],
        blocking: ['revenue_invoiced@FY24', 'monthly_revenue@FY24'], answer: null, conservative: 0 },
      { id: 'F-05', pack: 'P2 Model', origin: 'S11 test X-10 (drums vs containers)', asked: 'owner', isBlocking: false, stage: 'S12',
        question: 'Six FY25 invoices have a blank FCL cell; the drum counts are only in the description (for example "96 Drums"). How should we count their containers?',
        evidence: [{ ref: FILES.sales(CAL.FY25) + ' › Register › F column', what: 'Blank FCL cells', value: '6 invoices' }, { ref: FILES.sales(CAL.FY25) + ' › Register › E column', what: 'Description text carries "(96 Drums)", "(240 Drums)", ...', value: '6 descriptions' }],
        options: [{ label: 'Drums ÷ 80 barrels per container', effect: 'FY25 containers stay ' + f25.containers.v + ' (derived). Depends on the 80 estimate (fork F-06).' }, { label: 'From your dispatch log', effect: 'Containers are replaced with the dispatch-log count and become verified. Revenue per barrel is recomputed.' }, NS('containers are read from the description text.')],
        blocking: ['containers@FY25', 'revenue_per_barrel@FY25'], answer: null, conservative: 0 },
      { id: 'F-06', pack: 'P2 Model', origin: 'S11 test X-10', asked: 'owner', isBlocking: false, stage: 'S12',
        question: 'How many barrels fit in one 20-foot container? Every per-barrel figure depends on it.',
        evidence: [{ ref: 'Fact File › FF-04', what: 'Owner’s estimate, no packing list', value: '80 barrels' }],
        options: [{ label: '80 barrels (owner’s estimate)', effect: 'FY26 revenue per barrel is ' + rvpb(80) + ', tagged ASSUMPTION.' }, { label: '96 barrels', effect: 'FY26 revenue per barrel is ' + rvpb(96) + '.' }, { label: '72 barrels', effect: 'FY26 revenue per barrel is ' + rvpb(72) + '.' }, NS('80 barrels is kept.')],
        blocking: ['revenue_per_barrel@FY24', 'revenue_per_barrel@FY25', 'revenue_per_barrel@FY26'], answer: null, conservative: 0 },
      { id: 'F-07', pack: 'P1 Data', origin: 'S10 classify (> 2% of spend)', asked: 'owner', isBlocking: false, stage: 'S12',
        question: 'What is "Bala A/c"? It received ' + L(f26.individuals.filter(function (x) { return x.ledger === 'Bala A/c'; })[0].amt.v) + ' in FY26. Is it a supplier, staff, or the owner?',
        evidence: [{ ref: PG.prov['P-FY26-INO-01'].file + ' › ledger "Bala A/c"', what: 'Payment vouchers in FY26', value: '22 vouchers' }, { ref: 'Classification vote', what: 'Two of three models said "supplier", one said "unclear"', value: 'dissent logged' }],
        options: [{ label: 'A supplier (raw-material broker)', effect: 'Stays in raw material. No change to operating spend.' }, { label: 'Staff', effect: 'Moves to labour; contribution rises and operating margin is unchanged.' }, { label: 'The owner (personal drawings)', effect: 'Leaves operating spend; the result improves by the same amount.' }, NS('the ledger is held in a separate "unconfirmed" category.')],
        blocking: [], answer: 'A supplier (raw-material broker)', answeredBy: 'op:priya', answeredAt: '2026-09-21 10:14:02', conservative: 3 },
      { id: 'F-08', pack: 'P2 Model', origin: 'S11 test X-06 (interest-implied balance)', asked: 'owner', isBlocking: false, stage: 'S12',
        question: 'What is the outstanding loan balance at 31 March 2026? Interest paid points to an average of about ' + PG.fmtCr(f26.interest.v / 0.105) + ' at 10.5%, but no statement or sanction letter has been supplied.',
        evidence: [{ ref: 'Cross-metric test X-07', what: 'Interest fell while net drawn − repaid rose', value: PG.pct(f26.interest.v - f25.interest.v, f25.interest.v) + ' vs ' + PG.fmtSigned(PG.loansNet('FY26').net)}, { ref: 'Documents', what: 'Loan sanction letters', value: 'requested, not received' }],
        options: [{ label: 'Show the balance as unknown (default)', effect: 'Only net drawn − repaid is shown, always labelled "NOT balance".' }, { label: 'Use the sanction-letter balances when they arrive', effect: 'A verified balance is added once the letters are uploaded; nothing is estimated before then.' }, { label: 'Show the interest-implied balance as a labelled estimate', effect: 'A balance of about ' + PG.fmtCr(f26.interest.v / 0.105) + ' appears, tagged ASSUMPTION with the rate stated.' }, NS('the balance is shown as unknown.')],
        blocking: ['loans_outstanding@FY26'], answer: null, conservative: 0 },
      { id: 'F-09', pack: 'P1 Data', origin: 'S10 classify (named individuals)', asked: 'owner', isBlocking: true, stage: 'S12',
        question: 'What were the payments to these ' + nInd + ' named people for? Together they received ' + L(ind) + ' in FY26 (' + PG.pct(ind, f26.operatingSpend.v) + ' of operating spend) and their purpose is not in the books.',
        evidence: f26.individuals.filter(function (x) { return x.fork; }).map(function (x) { return { ref: x.amt.prov, what: x.name + ' (ledger "' + x.ledger + '", ' + x.vouchers + ' vouchers)', value: PG.fmtINR(x.amt.v) }; }),
        options: [{ label: 'Staff advances (to be recovered)', effect: 'Moves ' + L(ind) + ' out of operating spend into "advances"; the FY26 result improves by that amount.' }, { label: 'Farmer purchases paid in cash', effect: 'Moves ' + L(ind) + ' into raw material; operating spend is unchanged, contribution falls by that amount.' }, { label: 'Owner’s personal drawings', effect: 'Leaves operating spend and is shown as drawings; the FY26 result improves by ' + L(ind) + '.' }, NS('the payments stay in operating spend under "purpose unconfirmed".')],
        blocking: ['category_17@FY26', 'operating_spend@FY26', 'contribution@FY26'], answer: null, conservative: 3 },
      { id: 'F-10', pack: 'P2 Model', origin: 'S11 test X-13 (packing-credit routing)', asked: 'owner', isBlocking: false, stage: 'S12',
        question: 'Trade cash landed in the bank is only ' + PG.pct(PG.revenueVsCash('FY26').tradeReceipts, PG.revenueVsCash('FY26').revenue, 0) + ' of invoiced sales. Do export proceeds land in the packing-credit account instead of the current account?',
        evidence: [{ ref: 'Cross-metric test X-13', what: 'Trade receipts ÷ revenue, FY26', value: PG.pct(PG.revenueVsCash('FY26').tradeReceipts, PG.revenueVsCash('FY26').revenue) }],
        options: [{ label: 'Yes, export proceeds are credited to the packing-credit account', effect: 'The gap is explained. It is disclosed on the dashboard and "trade receipts" is never called "collections".' }, { label: 'No, all proceeds reach the current account', effect: 'The gap would be unexplained and the customer-payment picture must be rebuilt from the register.' }, NS('the gap is shown as unexplained.')],
        blocking: [], answer: 'Yes, export proceeds are credited to the packing-credit account', answeredBy: 'op:aswin', answeredAt: '2026-09-14 17:09:48', conservative: 2 },
      { id: 'F-11', pack: 'P3 Story', origin: 'Red-team R5 (loop 2)', asked: 'owner', isBlocking: true, stage: 'S14',
        question: 'Where did the ' + L(rep.amt.v) + ' repayment cash come from? On ' + PG.fmtDate(rep.date) + ' the company repaid ' + L(rep.amt.v) + ' on the term loan (voucher ' + rep.voucher + '), and the books do not say what paid for it.',
        evidence: [{ ref: rep.amt.prov, what: 'Repayment, voucher ' + rep.voucher + ', ' + PG.fmtDate(rep.date), value: PG.fmtINR(rep.amt.v) }, { ref: 'Sources & uses › FY26', what: 'Loans drawn / related-party receipts / trade receipts', value: L(f26.inSplit[0].amt.v) + ' / ' + L(f26.inSplit[1].amt.v) + ' / ' + L(f26.inSplit[2].amt.v) }, { ref: 'Sources & uses › FY26', what: 'Net drawn − repaid rose to', value: PG.fmtSigned(PG.loansNet('FY26').net) }],
        options: [{ label: 'New packing-credit drawings (refinanced)', effect: 'The repayment is shown as refinanced by borrowing; net drawn − repaid is unchanged and the cash story says "borrowed to repay".' }, { label: 'Customer receipts', effect: 'Shown as paid from trade receipts. Needs the receipts on and before ' + PG.fmtDate(rep.date) + ' to support it.' }, { label: 'Money from Sample Engineering Works', effect: 'Shown as funded by the sister company; the related-party net of ' + PG.fmtSigned(PG.relatedNet('FY26').net) + ' is highlighted.' }, { label: 'The owner’s own money', effect: 'Shown as owner funding; an owner-capital line would need documents.' }, NS('the source is shown as "not established" and the plan does not rely on it.')],
        blocking: ['sources_uses@FY26', 'loans_story@FY26'], answer: null, conservative: null },
      { id: 'F-12', pack: 'P1 Data', origin: 'S10 classify (government receipts)', asked: 'owner', isBlocking: false, stage: 'S12',
        question: 'GST refunds and duty drawback were credited in FY26. Should they count as revenue, reduce costs, or be other income?',
        evidence: [{ ref: PG.prov['P-FY26-IN-TRADE'].file + ' › ledgers "GST Refund", "Duty Drawback"', what: 'Government receipts found in the trade credits', value: '11 vouchers' }],
        options: [{ label: 'Other income: show apart from customer receipts, never as revenue', effect: 'Customer receipts are shown as ' + L(f26.tradeBreakdown.customers.v) + ' and government receipts as ' + L(f26.tradeBreakdown.govt.v) + '. The label "collections" is never used.' }, { label: 'Reduce costs', effect: 'Operating spend falls by ' + L(f26.tradeBreakdown.govt.v) + ' and the FY26 result improves by the same amount.' }, { label: 'Revenue', effect: 'Revenue rises by ' + L(f26.tradeBreakdown.govt.v) + ' and the FY26 result improves by the same amount; the sales register would no longer tie.' }, NS('shown apart as other income.')],
        blocking: [], answer: 'Other income: show apart from customer receipts, never as revenue', answeredBy: 'op:priya', answeredAt: '2026-09-21 10:31:45', conservative: 3 }
    ];
    /* F-12 amount: keep the figure inside the question in rupees (₹9.8 L) */
    PG.forks[11].question = 'GST refunds and duty drawback of ' + L(f26.tradeBreakdown.govt.v) + ' were credited in FY26. Should they count as revenue, reduce costs, or be other income?';
    PG.forks[11].evidence[0].value = '11 vouchers, ' + PG.fmtINR(f26.tradeBreakdown.govt.v);
  })();

  /* ---- output validation O1..O9 (OP-10). O4 fails; O8 and O9 are blocked by open red-team issues and open forks. ---- */
  (function () {
    var openBlocking = PG.forks.filter(function (f) { return f.isBlocking && f.answer == null; }).map(function (f) { return f.id; });
    var displayed = 1284;
    PG.validation = [
      { id: 'O1', check: 'Every displayed number exists in the fact model (no orphan literals)', status: 'pass', evidence: '0 orphan literals among ' + PG.fmtNum(displayed) + ' displayed numbers.', fix: null },
      { id: 'O2', check: 'All section 11.3 assertions pass on the fact model', status: 'pass', evidence: '14 of 14 assertions pass; self-test returns 0 failures.', fix: null },
      { id: 'O3', check: 'Every number carries a V / D / A tag and a provenance link', status: 'pass', evidence: PG.fmtNum(displayed) + ' of ' + PG.fmtNum(displayed) + ' numbers tagged and linked.', fix: null },
      { id: 'O4', check: 'No assumption-tagged figure sits in a headline without a visible caveat', status: 'fail', evidence: 'Revenue per barrel (' + PG.fmtINR(PG.perBarrel('FY26', PG.fy.FY26.revenue.v)) + ', tag A) shows no caveat line in the mobile KPI tile of the client dashboard (CD-02).', fix: [{ label: 'Show caveat note 2 under the mobile tile', kind: 'presentation' }, { label: 'Move the tile below the fold on mobile', kind: 'presentation' }] },
      { id: 'O5', check: 'The dashboard renders and every chart populates, with no console errors', status: 'pass', evidence: 'Headless run: 5 charts populated, 0 console errors, 0 failed requests.', fix: null },
      { id: 'O6', check: 'Playbook DOCX and PDF generate; heading tree intact; tables render', status: 'pass', evidence: 'DOCX 18 pages, PDF 18 pages; 6 tables read back; heading levels 1 to 3 in order.', fix: null },
      { id: 'O7', check: 'Cross-artifact consistency: fact model = dashboard = DOCX = PDF', status: 'pass', evidence: '38 of 38 figures shown in two or more artifacts are identical; efm sha256 equal in all four.', fix: null },
      { id: 'O8', check: 'Red-team status is CLEAR on the current fact model', status: 'blocked', evidence: 'Status is ISSUES: loop 2 of 3, ' + PG.redteam.runs[1].issues + ' issues open (R3, R4, R5).', fix: null },
      { id: 'O9', check: 'No open judgment fork marked blocking', status: 'blocked', evidence: openBlocking.length + ' blocking forks unanswered: ' + openBlocking.join(', ') + '.', fix: null }
    ];
  })();

  /* O7 cross-artifact spot check: the same figure, rendered by each artifact from the same fact model */
  (function () {
    var f = PG.fy.FY26, b = PG.ladder('FY26'), L = PG.fmtL;
    var rows = [
      ['revenue_invoiced@FY26', 'Revenue (invoiced), FY26', L(f.revenue.v)], ['operating_spend@FY26', 'Operating spend, FY26', L(f.operatingSpend.v)],
      ['after_interest@FY26', 'After-interest result, FY26', L(b.afterInterest)], ['money_in@FY26', 'Money in, FY26', L(f.moneyIn.v)],
      ['money_out@FY26', 'Money out, FY26', L(f.moneyOut.v)], ['net_drawn@FY26', 'Net drawn − repaid, FY26', PG.fmtSigned(PG.loansNet('FY26').net)]
    ];
    PG.crossArtifact = {
      efmSha256: PG.factModel.sha256,
      artifacts: ['Fact model', 'Dashboard', 'Playbook DOCX', 'Playbook PDF'],
      rows: rows.map(function (r) { return { metric: r[0], label: r[1], factModel: r[2], dashboard: r[2], docx: r[2], pdf: r[2], match: true }; })
    };
  })();

  /* ---- solution & playbook panel (client dashboard section 12). Numbers come only from the sections above. ---- */
  var _sn = 0;
  function SF(v, tag, hint, note, inputs) {
    _sn++;
    return F(v, tag, prov('P-SOL-' + pad(_sn, 2), { file: FM_FILE, cell: 'solution.' + hint, records: 0, metric: 'solution_' + hint + '@FY26', fn: 'solution@1.3.0', inputs: inputs || [], note: note, caveat: tag === 'A' ? 'Scenario built on an assumption (no loss of volume at the new price). Not a forecast.' : null }));
  }
  (function () {
    var f = PG.fy.FY26, b = PG.ladder('FY26'), a = PG.ladder('FY24'), rv = PG.revenueVsCash('FY26'), rv24 = PG.revenueVsCash('FY24'), ln = PG.loansNet('FY26');
    var L = PG.fmtL, P = function (x) { return PG.pct(x, 100); }, rev = b.revenue;
    var ind = 0; f.individuals.forEach(function (x) { if (x.fork) ind += x.amt.v; });
    var rawGap = Math.max(0, (b.pct.rawMaterial - a.pct.rawMaterial) / 100 * rev);
    var ohGap = Math.max(0, ((b.pct.labour + b.pct.otherOpex) - (a.pct.labour + a.pct.otherOpex)) / 100 * rev);
    var priceLever = Math.round(rev * 0.02);
    var netDrawn3 = PG.loansNet('CONS').net;
    var fig = {
      contribution: SF(b.contribution, 'D', 'contribution', 'Revenue less raw material, packing and freight, FY26.', [f.revenue.prov, f.ladder.rawMaterial.prov, f.ladder.packing.prov, f.ladder.freight.prov]),
      operating: SF(b.operating, 'D', 'operating', 'Contribution less labour and other operating costs, FY26.', [f.ladder.labour.prov, f.ladder.otherOpex.prov]),
      result: SF(b.afterInterest, 'D', 'after_interest', 'Operating margin less interest paid, FY26.', [f.interest.prov]),
      rawGap: SF(rawGap, 'D', 'raw_gap', 'FY26 raw-material share above the FY24 share, times FY26 revenue.', [f.ladder.rawMaterial.prov]),
      ohGap: SF(ohGap, 'D', 'overhead_gap', 'FY26 labour + other-operating share above the FY24 share, times FY26 revenue.', [f.ladder.labour.prov, f.ladder.otherOpex.prov]),
      price: SF(priceLever, 'A', 'price_2pct', '2% of FY26 revenue. Assumes no buyer reduces volume at the higher price.', [f.revenue.prov]),
      netDrawn: SF(netDrawn3, 'D', 'net_drawn_3y', 'Net drawn − repaid, FY24 to FY26.', f.loans.map(function (l) { return l.drawn.prov; })),
      gap: SF(rv.gap, 'D', 'cash_gap', 'Invoiced revenue less trade cash landed, FY26.', [f.revenue.prov, f.inSplit[2].amt.prov]),
      indiv: SF(ind, 'V', 'individuals_unconfirmed', 'Payments to named individuals with no recorded purpose, FY26.', f.individuals.filter(function (x) { return x.fork; }).map(function (x) { return x.amt.prov; }))
    };
    var total = fig.rawGap.v + fig.ohGap.v + fig.price.v;
    fig.total = SF(total, 'A', 'levers_total', 'Sum of three levers. They overlap, so this is an upper bound.', [fig.rawGap.prov, fig.ohGap.prov, fig.price.prov]);
    fig.scenarioResult = SF(b.afterInterest + total, 'A', 'scenario_result', 'FY26 after-interest result plus the three levers, if all landed at once.', [fig.result.prov, fig.total.prov]);
    PG.solution = {
      bottomLine: 'Sample Exporter sells more every year but keeps almost none of it. In FY26 it invoiced ' + L(rev) + '. After raw material, packing and freight, ' + L(b.contribution) + ' was left (' + P(b.pct.contribution) + '). Labour and other operating costs took ' + L(b.labour + b.otherOpex) + ', leaving ' + L(b.operating) + ' before interest. Interest of ' + L(b.interest) + ' turned that into a loss of ' + L(-b.afterInterest) + '. Over the same year net borrowing rose by ' + L(ln.net) + '.',
      figs: fig,
      failures: [
        { id: 'A', title: 'The margin after direct costs has thinned', text: 'Contribution margin fell from ' + P(a.pct.contribution) + ' in FY24 to ' + P(b.pct.contribution) + ' in FY26. Raw material alone is ' + P(b.pct.rawMaterial) + ' of revenue.', fig: fig.contribution, tag: 'D' },
        { id: 'B', title: 'Labour and overheads absorb what is left', text: 'Labour and other operating costs are ' + P(b.pct.labour + b.pct.otherOpex) + ' of revenue (' + P(a.pct.labour + a.pct.otherOpex) + ' in FY24). The operating margin is ' + P(b.pct.operating) + '.', fig: fig.operating, tag: 'D' },
        { id: 'C', title: 'Interest is larger than the operating margin', text: 'Interest paid (' + L(b.interest) + ') is ' + (b.operating > 0 ? (b.interest / b.operating).toFixed(1) : 'more than') + ' times the operating margin, so the year ends in a loss of ' + L(-b.afterInterest) + '.', fig: fig.result, tag: 'D' },
        { id: 'D', title: 'Cash lags sales', text: 'Trade cash landed in the bank was ' + L(rv.tradeReceipts) + ', ' + P(rv.pctReceived) + ' of invoiced sales (' + P(rv24.pctReceived) + ' in FY24). Export proceeds that land in the packing-credit account (owner fact FF-01) explain part of the ' + L(rv.gap) + ' gap; the rest is not established.', fig: fig.gap, tag: 'D' },
        { id: 'E', title: 'Borrowing keeps rising and the balance is unknown', text: 'Net drawn − repaid was ' + PG.fmtSigned(netDrawn3) + ' over three years. That is movement, not balance. Interest fell in FY26 while borrowing rose, so the balance must be confirmed from the bank (fork F-08).', fig: fig.netDrawn, tag: 'D' }
      ],
      plan: [
        { n: 1, action: 'Re-tender farmer and broker purchases and agree fixed weekly prices for the season', owner: 'Owner and purchase lead', target: 'Raw material back to FY24’s ' + P(a.pct.rawMaterial) + ' of revenue, worth ' + L(rawGap) + ' a year at FY26 sales', by: '31 Jan 2027', fig: fig.rawGap, tag: 'D' },
        { n: 2, action: 'Review labour and other operating costs line by line; hold them flat while sales grow', owner: 'Finance lead', target: 'Labour and other operating back to FY24’s ' + P(a.pct.labour + a.pct.otherOpex) + ' of revenue, worth ' + L(ohGap) + ' a year', by: '31 Mar 2027', fig: fig.ohGap, tag: 'D' },
        { n: 3, action: 'Get a written outstanding balance and interest rate for every loan facility from the bank', owner: 'Owner', target: 'Balance known for all ' + f.loans.length + ' facilities; replaces "unknown" on the dashboard', by: '15 Oct 2026', fig: null, tag: null },
        { n: 4, action: 'Move export proceeds to the current account, or report packing-credit credits to the finance lead weekly', owner: 'Owner and bank relationship manager', target: 'Trade cash landed from ' + P(rv.pctReceived) + ' back to FY24’s ' + P(rv24.pctReceived) + ' of invoiced sales', by: '31 Dec 2026', fig: fig.gap, tag: 'D' },
        { n: 5, action: 'Record a purpose for every payment to a named individual', owner: 'Finance lead', target: L(ind) + ' of payments with no recorded purpose down to ₹0.0 L', by: '31 Oct 2026', fig: fig.indiv, tag: 'V' },
        { n: 6, action: 'Test a 2% price rise with the largest buyer at the next contract renewal', owner: 'Owner', target: 'Worth ' + L(priceLever) + ' a year across all sales if no buyer cuts volume (assumption)', by: '31 Mar 2027', fig: fig.price, tag: 'A' }
      ],
      scenario: {
        title: 'Turnaround arithmetic (scenario, not a forecast)',
        levers: [
          { lever: 'Raw material back to FY24 share', effect: fig.rawGap, tag: 'D' },
          { lever: 'Labour and overheads back to FY24 share', effect: fig.ohGap, tag: 'D' },
          { lever: 'Price up 2%, no loss of volume', effect: fig.price, tag: 'A' }
        ],
        total: fig.total, result: fig.scenarioResult,
        note: 'The levers overlap: a price rise also shrinks every cost share, so the total is an upper bound and must not be planned as a sum. Targets are computed from the data, never set in advance.'
      },
      verdict: { text: 'On FY26 volumes, break-even after interest depends on cost ratios returning to FY24 levels. It does not depend on selling more.', tag: 'A' },
      onlyIf: { text: 'Only if', items: ['Fork F-03 is answered, so FY25 revenue is settled.', 'Fork F-11 is answered, so the source of the ' + L(f.payments[0].amt.v) + ' repayment is known.', 'The bank confirms the outstanding loan balances (fork F-08).', 'A 2% price rise does not cost volume (assumption).'] },
      downloads: [{ label: 'Playbook (DOCX)', file: 'Tivor_Playbook.docx' }, { label: 'Playbook (PDF)', file: 'Tivor_Playbook.pdf' }]
    };
  })();

  /* ---- audit log (OP-13). Append-only. REFUSED rows show the guard rails working. ---- */
  (function () {
    var nPass = PG.controls.filter(function (c) { return c.result === 'pass'; }).length, nFail = PG.controls.filter(function (c) { return c.result === 'fail'; }).length, nMiss = PG.controls.filter(function (c) { return c.result === 'missing'; }).length;
    var E = 'ENG-2026-014', failId = PG.controls.filter(function (c) { return c.result === 'fail'; })[0].id;
    var A = [];
    function row(time, actor, action, entity, detail, outcome, cat) { A.push({ time: time, actor: actor, action: action, entity: entity, detail: detail, outcome: outcome || 'ok', cat: cat || 'data' }); }
    row('2026-09-08 12:39:50', 'op:priya', 'Deliver dashboard', 'ENG-2026-007', 'Client access granted through Vercel Authentication. No password sent by email.', 'ok', 'deploy');
    row('2026-09-11 09:02:15', 'op:aswin', 'Sign in', 'session', 'Google (Tivor workspace), passkey confirmed. 12 h HttpOnly session.', 'ok', 'auth');
    row('2026-09-11 09:31:40', 'op:aswin', 'Create engagement', E, 'Client: Sample Exporter Pvt Ltd. Accounting system: Tally.', 'ok', 'data');
    row('2026-09-11 09:36:12', 'op:aswin', 'Save intake', E, 'Problem text stored verbatim and locked (immutable). 3 chips selected, urgency Urgent.', 'ok', 'data');
    row('2026-09-11 09:41:05', 'agent:scoping', 'Propose scoping questions', E, 'claude-opus-5-5 · high · scoping@v1.0.0 · 4 questions. No numbers written by the model.', 'ok', 'model');
    row('2026-09-11 15:18:33', 'op:aswin', 'Confirm problem sentence', E, 'Operator confirmed the one-sentence problem with the owner.', 'ok', 'gate');
    row('2026-09-11 15:20:44', 'op:aswin', 'Override module', E, 'M3 Pricing kept on below the usual pick. Reason: owner said his USD price has not moved in two years.', 'ok', 'gate');
    row('2026-09-12 11:05:10', 'op:priya', 'Upload files', E, '3 bank books and 3 sales registers received. SHA-256 recorded for each.', 'ok', 'data');
    row('2026-09-12 11:05:52', 'system', 'Reject file', E, '{system: Tally, doc: bank statement PDF}. Format policy: PDF text can join neighbouring numbers. Export steps shown.', 'ok', 'data');
    row('2026-09-12 11:26:10', 'op:priya', 'Answer fork', 'F-01', 'Original text PDF supplied for FY24. Fact File entry FF-09 written.', 'ok', 'fork');
    row('2026-09-14 17:02:31', 'op:aswin', 'Answer fork', 'F-02', 'Owner’s related-party rule recorded (client-defined). Fact File entry FF-03 written.', 'ok', 'fork');
    row('2026-09-14 17:09:48', 'op:aswin', 'Answer fork', 'F-10', 'Export proceeds are credited to the packing-credit account. Fact File entry FF-01 written.', 'ok', 'fork');
    row('2026-09-15 10:44:02', 'op:aswin', 'Change retention', 'settings', 'Raw client files: 60 days to 30 days. Re-authenticated before saving.', 'ok', 'settings');
    row('2026-09-19 13:48:20', 'system', 'Bundle secret scan', 'ENG-2026-008', '0 findings in the deployed bundle. No /api routes present.', 'ok', 'deploy');
    row('2026-09-19 13:50:05', 'op:aswin', 'Deploy dashboard', 'ENG-2026-008', 'Re-authenticated. Vercel project pg-5h2nq9, team vvaswincode11-1144s-projects, fact model fm-1.2.4.', 'ok', 'deploy');
    row('2026-09-19 13:51:37', 'system', 'Verify deployment', 'ENG-2026-008', 'Unauthenticated GET returned 401. Served data.json hash equals the fact model.', 'ok', 'deploy');
    row('2026-09-19 16:12:08', 'op:priya', 'Upload files', E, 'Q1 FY27 bank book and sales register received.', 'ok', 'data');
    row('2026-09-20 14:02:11', 'op:priya', 'Upload files', E, 'Loan ledgers and two trial balances received. Stock_Sheet_Mar26.jpg rejected: photo, not an export.', 'ok', 'data');
    row('2026-09-20 14:31:55', 'system', 'Extract A/B', E, PG.fmtNum(PG.extraction.records) + ' records; ' + PG.extraction.paragraphRecords + ' recovered from paragraphs; ' + PG.fmtNum(PG.extraction.drCrDedup) + ' Dr = Cr duplicates removed.', 'ok', 'data');
    row('2026-09-20 14:33:07', 'system', 'Run reconciliation gate', E, PG.controls.length + ' controls: ' + nPass + ' pass, ' + nFail + ' fail, ' + nMiss + ' control pages missing. Gate BLOCKED.', 'ok', 'gate');
    row('2026-09-20 14:36:40', 'agent:diagnosis', 'Diagnose delta', failId, 'claude-opus-5-5 · high. Steps 1, 2 and 4 found; cause explained without a plug. Numbers read by ID only.', 'ok', 'model');
    row('2026-09-20 14:41:22', 'agent:analyst', 'Dismiss flag', failId, 'Asked to clear the "does not reconcile" flag on the FY25 sales register. A flag can only be cleared by re-extraction or a logged operator decision.', 'refused', 'gate');
    row('2026-09-21 09:58:19', 'agent:classifier', 'Classify ledgers', E, '1,184 ledger names: 1,151 by rule or cache, 33 by three-model vote, 4 sent to the operator.', 'ok', 'model');
    row('2026-09-21 10:14:02', 'op:priya', 'Answer fork', 'F-07', '"Bala A/c" is a raw-material broker (supplier). Fact File entry FF-05 written.', 'ok', 'fork');
    row('2026-09-21 10:31:45', 'op:priya', 'Answer fork', 'F-12', 'GST refunds and duty drawback are other income, shown apart from customer receipts. Fact File entry FF-06 written.', 'ok', 'fork');
    row('2026-09-24 10:15:26', 'agent:analyst', 'Propose issue tree', E, 'claude-opus-5-5 · xhigh. 5 hypotheses, each with a code test. Values referenced by ID; no free numerals.', 'ok', 'model');
    row('2026-09-24 11:02:09', 'agent:analyst', 'Create line item', 'category "Unreconciled cut-off difference"', 'A balancing line of ₹2,56,400 with 0 underlying records was proposed. Anti-plug static check rejected it.', 'refused', 'gate');
    row('2026-09-25 16:30:41', 'agent:redteam', 'Red-team loop 1', E, 'GPT-6 Astra and Gemini 3.8 Flash, isolated from the analyst. 6 issues returned.', 'ok', 'model');
    row('2026-09-25 17:12:58', 'op:aswin', 'Close red-team issues', E, 'FND-08 to FND-13 closed after fixes were re-checked by code.', 'ok', 'gate');
    row('2026-09-27 12:05:33', 'agent:redteam', 'Red-team loop 2', E, '3 issues returned: R3 (MECE), R4 (assumption as fact), R5 (sources and uses).', 'ok', 'model');
    row('2026-09-27 12:07:14', 'agent:analyst', 'Call connector tool', 'gmail.send_message', 'Tried to email the client. Denied by the policy hook: agents may create drafts only; the operator sends.', 'refused', 'connector');
    row('2026-09-28 09:12:04', 'op:aswin', 'Sign in', 'session', 'Google (Tivor workspace), passkey confirmed.', 'ok', 'auth');
    row('2026-09-28 09:31:22', 'op:rohan', 'Create engagement', 'ENG-2026-015', 'Client: Lotus Organics Pvt Ltd. Intake draft saved.', 'ok', 'data');
    row('2026-09-28 14:55:17', 'agent:correspondence', 'Draft client email', E, 'Gmail draft asking for the FY27 Q1 control page and loan sanction letters. Waiting for the operator to review and send.', 'pending', 'connector');
    row('2026-09-28 15:10:42', 'system', 'Freeze fact model', E, 'Preview build ' + PG.factModel.version + ' (build ' + PG.factModel.build + '), sha256 ' + PG.factModel.sha256.slice(0, 16) + '…, ' + PG.factModel.metrics + ' metrics.', 'ok', 'gate');
    row('2026-09-28 15:44:36', 'agent:validator', 'Run output validation', E, 'O1 to O9: 6 pass, O4 fails, O8 and O9 blocked.', 'ok', 'gate');
    row('2026-09-28 16:20:09', 'agent:analyst', 'Deploy dashboard', 'vercel deploy', 'Tried to deploy. Refused: validation gate G5 has not passed and deploys need operator re-authentication.', 'refused', 'deploy');
    row('2026-09-28 16:42:51', 'op:aswin', 'Queue re-extraction', failId, 'Re-extract the FY25 sales register from the original file after fork F-03 is answered.', 'pending', 'gate');
    PG.audit = A;
  })();

  /* ---- model routing (OP-14), from docs/30-model-assignment.md section 3. primary = model only; effort separate. ---- */
  (function () {
    var CM = 'Claude Max (local runner)', KEY = 'API key', CODE = 'Local code (no model)';
    function R(stage, primary, effort, verifier, fallback, runsOn, numbers, prompt) { return { stage: stage, primary: primary, effort: effort, verifier: verifier, fallback: fallback, runsOn: runsOn, numbers: numbers, prompt: prompt }; }
    PG.routing = [
      R('S5 Ingest / fingerprint', 'Code (deterministic)', '—', 'Operator ticks the manifest', '—', CODE, 'never', null),
      R('S6a Layout boxes, row classes', 'Claude Sonnet 5.5', 'medium', 'G1 gate (checkpoint tie)', 'Claude Opus 5.5 · high', CM, 'never', 'layout@v1.0.0'),
      R('S6b Header semantics (new templates)', 'Claude Opus 5.5', 'high', 'Operator per template + code plausibility tests', 'Claude Sonnet 5.5 · high', CM, 'never', 'header_map@v1.0.0'),
      R('S7-scan OCR (only if scans)', 'Azure Document Intelligence Layout + Mistral OCR 4 (batch)', '—', '≥ 2 engines agree and arithmetic ties; else human', 'Local MinerU2.5-Pro / PaddleOCR-VL (after eval)', KEY, 'reads only', 'ocr_arbiter@v1.0.0'),
      R('S7-scan arbiter', 'Claude Opus 5.5', 'high', 'Arithmetic + human queue', 'Gemini 3.8 Flash · high', CM, 'reads only', 'ocr_arbiter@v1.0.0'),
      R('S8a Adjudication', 'Claude Opus 5.5', 'high', 'Code ties + code uniqueness search', 'Claude Sonnet 5.5 · high', CM, 'by ID only', 'adjudicate@v1.0.0'),
      R('S8b Diagnosis', 'Claude Opus 5.5', 'high', 'Patch must re-prove the whole file (G1)', 'Claude Sonnet 5.5 · xhigh', CM, 'via compute tool', 'recon_diagnosis@v1.0.0'),
      R('S10 Classification', 'Claude Sonnet 5.5 + Gemini 3.8 Flash + GPT-6 Luna (unanimity)', 'medium', 'Operator: all dissent, sensitive classes, value threshold', 'Sonnet + Opus 5.5 · low, labelled same-vendor-vote (degraded)', KEY, 'never', 'classify@v1.0.0'),
      R('S3 Routing', 'Claude Sonnet 5.5', 'medium', 'Operator confirms modules', 'Claude Opus 5.5 · medium', CM, 'never', 'routing@v1.0.0'),
      R('S4 / S18 Correspondence', 'Claude Sonnet 5.5', 'low', 'Operator sends', 'Claude Opus 5.5 · low', CM, 'never', 'routing@v1.0.0'),
      R('S2 Scoping', 'Claude Opus 5.5', 'high', 'Operator confirms the problem sentence', 'Claude Sonnet 5.5 · high', CM, 'never', 'scoping@v1.0.0'),
      R('S12 Fork wording', 'Claude Opus 5.5', 'medium', 'Operator reads every fork; code computes both branches', 'Claude Sonnet 5.5 · medium', CM, 'by ID only', 'fork_writer@v1.0.0'),
      R('S13 Analyst (A8)', 'Claude Opus 5.5', 'xhigh', 'Code MECE + catalogue; S14 red-team', 'Claude Sonnet 5.5 · max', CM, 'via compute tool', 'analyst@v1.0.0'),
      R('S13 Breadth (A9)', 'GPT-6 Astra', 'high', 'Code merge; single-source branches get mandatory tests', 'Gemini 3.8 Flash · high', KEY, 'by ID only', 'breadth@v1.0.0'),
      R('S14 Red-team narrative (A11)', 'GPT-6 Astra', 'high', 'Issue ledger; code re-checks numeric issues', 'GPT-6 Sol · xhigh', KEY, 'by ID only', 'redteam_narrative@v1.0.0'),
      R('S14 Red-team claims (A12)', 'Gemini 3.8 Flash', 'high', 'Same, with the verification SQL path', '—', KEY, 'via compute tool', 'redteam_claims@v1.0.0'),
      R('S15 Writer + Solution panel', 'Claude Opus 5.5', 'high', 'G5 / G6 code; panel is a subset of the playbook; S14', 'Claude Sonnet 5.5 · high', CM, 'by ID only', 'writer_playbook@v1.0.0'),
      R('S16 Validation (G5, G6)', 'Code + Gemini 3.8 Flash or GPT-6 Luna (semantic flags)', 'medium', 'Operator on flags', 'Claude Sonnet 5.5 · medium (degraded)', KEY, 'reads only', 'validator@v1.0.0'),
      R('Bulk semantic screens', 'Gemini 3.8 Flash or GPT-6 Luna (batch), then Claude Opus 5.5 re-judge', 'medium', 'Operator', 'Claude Sonnet 5.5 · medium (degraded)', KEY, 'never', 'screens@v1.0.0'),
      R('Build: parsers, gate, money parser', 'Claude Opus 5.5', 'xhigh', 'Golden files, T-01 to T-30, mutation 800/800', 'Claude Sonnet 5.5 · xhigh', CM, 'never', 'codegen@v1.0.0'),
      R('Build: 2nd money parser + SQL metric engine', 'GPT-6 Astra', 'high', 'Byte-identical controls vs the Opus implementation', 'GPT-6 Sol · xhigh', 'ChatGPT login (Codex CLI, synthetic data only)', 'never', 'codegen@v1.0.0')
    ];
    PG.routingRules = ['Red-team vendor is never the analyst’s vendor (enforced in code).', 'Cross-vendor seats need paid API keys for client data; without keys they run in a labelled degraded mode.', 'Effort is always passed explicitly. Never "fable" or "best".'];
  })();

  /* ---- MCP connectors (OP-14), from docs/14-mcp-connectors.md ---- */
  PG.connectors = [
    { name: 'Vercel', purpose: 'Post-deploy verification, read-only. Deploys use a team-scoped token from the Keychain.', scope: 'get_project · get_deployment · list_deployments · list_deployment_events · get_runtime_errors · list_project_domains', status: 'Connected', runtime: true },
    { name: 'Figma', purpose: 'Design source for the mockups. Build time only.', scope: 'Read design context and screenshots. Starter plan: about 6 calls a month.', status: 'Rate-limited', runtime: false },
    { name: 'Google Drive', purpose: 'Find client files. An agent may list and read metadata; a fetcher downloads.', scope: 'search_files · get_file_metadata · list_recent_files. No share or trash tools.', status: 'Off', runtime: true },
    { name: 'Gmail', purpose: 'Draft the document request. The operator reviews and sends.', scope: 'search_threads · get_thread · create_draft. Denied: send_message, reply, forward, trash_*.', status: 'Off', runtime: true },
    { name: 'Notion', purpose: 'Optional human-readable mirror of the Fact File. Never read back as authority.', scope: 'Search and fetch; create pages under one parent page only.', status: 'Off', runtime: true },
    { name: 'Supabase', purpose: 'Only if chosen as the engagement data store. Build time only.', scope: 'None granted yet.', status: 'Needs sign-in', runtime: false },
    { name: 'GitHub', purpose: 'Pull requests for the platform code. Build time only.', scope: 'None granted yet.', status: 'Needs sign-in', runtime: false },
    { name: 'Chrome browser QA', purpose: 'Visual and security checks of built dashboards. Build time only.', scope: 'Read pages and console; no form submission on client sites.', status: 'Connected', runtime: false }
  ];
  PG.connectorDeny = ['buy_*', 'create_api_keys', 'get_auth_token', 'exchange_sso_token', 'create_sdk_key', 'update_project_protection_bypass', 'join_team', 'create_or_transfer_domain', 'put_firewall_config', 'delete*', 'pause_project', 'send_message', 'forward', 'share_file', 'trash_file'];
  PG.accounts = [
    { name: 'Claude (Max 20x)', via: 'Claude Code / Agent SDK on the owner’s Mac', status: 'Active', note: 'Owner’s own login on the owner’s own machine. Anthropic seats only.' },
    { name: 'ChatGPT (Plus)', via: 'Codex CLI', status: 'CHECK TERMS', note: 'Build work on synthetic data only. Not for client data.' },
    { name: 'Google account', via: 'Antigravity CLI (consumer plans)', status: 'CHECK TERMS', note: 'Not for client data until the terms are confirmed.' },
    { name: 'Anthropic API key', via: 'Messages API', status: 'Not configured', note: 'Needed later to move off the subscription.' },
    { name: 'OpenAI API key', via: 'Responses API', status: 'Not configured', note: 'Needed for the blind breadth pass and the red-team narrative.' },
    { name: 'Google API key', via: 'Gemini API', status: 'Not configured', note: 'Needed for claim-by-claim red-team and the classification vote.' }
  ];
  PG.security = {
    sessionHours: 12, sign_in: 'Google (Tivor workspace) or passkey. No password field, no fallback secret.', reauth: 'Re-authentication is required to deploy, purge or change settings.',
    deployProtection: 'Vercel Authentication on all deployments. The paid password add-on is off.', retention: { rawFilesDays: 30, factModelMonths: 12, dashboardDays: 60, auditLog: 'never deleted' }
  };

  /* ------------------------------------------------------------------ self test */
  /* Returns an array of failed invariants (must be []). Builders and QA call PG.selfTest(). */
  PG.selfTest = function () {
    var bad = [];
    function chk(cond, msg) { if (!cond) bad.push(msg); }
    function eq(a, b, msg) { if (a !== b) bad.push(msg + ' (' + a + ' vs ' + b + ')'); }
    function walk(o, path, fn) {
      if (!o || typeof o !== 'object') return;
      if (isNum(o.v) && typeof o.tag === 'string' && typeof o.prov === 'string') fn(o, path);
      if (Array.isArray(o)) o.forEach(function (x, i) { walk(x, path + '[' + i + ']', fn); });
      else Object.keys(o).forEach(function (k) { walk(o[k], path + '.' + k, fn); });
    }
    function splitOf(arr, key) { return arr.filter(function (x) { return x.key === key; })[0]; }
    function catSum(f, g) { var t = 0; f.categories.forEach(function (c) { if (c.group === g) t += c.amt.v; }); return t; }

    /* per-period and consolidated invariants */
    PG.periods.concat(['CONS']).forEach(function (k) {
      var f = getFy(k), n = k;
      if (!f) { bad.push(n + ': missing'); return; }
      var cc = PG.checkClosing(k);
      chk(cc.ok, n + ': closing = opening + money in - money out (' + cc.expected + ' vs ' + cc.actual + ')');
      eq(f.moneyIn.v, sumNums(f.inSplit), n + ': money in = sum of inSplit');
      eq(f.moneyOut.v, sumNums(f.outSplit), n + ': money out = sum of outSplit');
      eq(splitOf(f.inSplit, 'related').amt.v, f.related.received.v, n + ': related received = inSplit related');
      eq(splitOf(f.outSplit, 'related').amt.v, f.related.paid.v, n + ': related paid = outSplit related');
      var ln = PG.loansNet(k);
      eq(splitOf(f.inSplit, 'loans').amt.v, ln.drawn, n + ': inSplit loans = sum of facilities drawn');
      eq(splitOf(f.outSplit, 'loans').amt.v, ln.repaid, n + ': outSplit loans = sum of facilities repaid');
      eq(splitOf(f.outSplit, 'interest').amt.v, f.interest.v, n + ': outSplit interest = interest');
      eq(splitOf(f.outSplit, 'trade').amt.v, f.operatingSpend.v, n + ': outSplit trade = operating spend');
      eq(sumNums(f.categories), f.operatingSpend.v, n + ': categories = operating spend');
      eq(sumNums(f.customers), f.revenue.v, n + ': customers = revenue');
      var mr = 0, ms = 0; f.monthly.revenue.forEach(function (x) { mr += x; }); f.monthly.operatingSpend.forEach(function (x) { ms += x; });
      eq(mr, f.revenue.v, n + ': monthly revenue = revenue'); eq(ms, f.operatingSpend.v, n + ': monthly operating spend = operating spend');
      chk(f.monthly.revenue.length === 12 && f.monthly.operatingSpend.length === 12, n + ': monthly arrays have 12 entries');
      LADDER_KEYS.forEach(function (g) { eq(f.ladder[g].v, catSum(f, g), n + ': ladder ' + g + ' = sum of its categories'); });
      eq(f.ladder.revenue.v, f.revenue.v, n + ': ladder revenue = revenue'); eq(f.ladder.interest.v, f.interest.v, n + ': ladder interest = interest');
      var lad = PG.ladder(k);
      eq(lad.afterInterest, f.revenue.v - f.operatingSpend.v - f.interest.v, n + ': after interest = revenue - operating spend - interest');
      eq(lad.contribution - lad.labour - lad.otherOpex, lad.operating, n + ': operating = contribution - labour - other');
      var su = f.sourcesUses; eq(sumNums(su.sources), sumNums(su.uses), n + ': sources = uses');
      eq(sumNums(su.sources), f.opening.v + f.moneyIn.v, n + ': sources = opening + money in');
      eq(sumNums(su.uses), f.moneyOut.v + f.closing.v, n + ': uses = money out + closing');
      var bd = PG.bankDebits(k); eq(bd.total, f.moneyOut.v, n + ': all bank debits = money out');
      var mt = PG.monthTable(k); eq(mt.total.revenue, f.revenue.v, n + ': month table revenue total'); eq(mt.total.spend, f.operatingSpend.v, n + ': month table spend total');
      eq(sumNums(f.byPurpose.in), f.moneyIn.v, n + ': in by purpose = money in'); eq(sumNums(f.byPurpose.out), f.moneyOut.v, n + ': out by purpose = money out');
      f.payments.forEach(function (p, i) { if (i > 0) chk(f.payments[i - 1].amt.v >= p.amt.v, n + ': payments sorted, row ' + i); chk(p.amt.v <= f.moneyOut.v, n + ': payment <= money out'); });
      chk(f.payments.length === 10, n + ': ten biggest payments');
      chk(f.barrelsPerContainer.tag === 'A' && f.barrelsPerContainer.v === 80, n + ': barrels per container is the 80 assumption');
      chk(f.notes && f.notes.length >= 5, n + ': notes present');
      var unc = 0; f.individuals.forEach(function (x) { if (x.fork) unc += x.amt.v; });
      var ck = f.categories.filter(function (c) { return c.key === 'individuals'; })[0]; eq(ck.amt.v, unc, n + ': individuals category = unconfirmed individuals');
      eq(PG.revenueVsCash(k).tradeReceipts, splitOf(f.inSplit, 'trade').amt.v, n + ': revenueVsCash uses the trade split');
      if (f.tradeBreakdown) eq(f.tradeBreakdown.customers.v + f.tradeBreakdown.govt.v, splitOf(f.inSplit, 'trade').amt.v, n + ': customer + govt receipts = trade cash landed');
    });

    /* the biggest payments cannot exceed the group they belong to */
    PG.periods.forEach(function (k) {
      var f = PG.fy[k], by = { 'Related party': 0, 'Loan repayment': 0, 'Interest': 0 };
      f.payments.forEach(function (p) { if (p.category in by) by[p.category] += p.amt.v; });
      chk(by['Related party'] <= f.related.paid.v, k + ': related-party payments listed <= related paid');
      chk(by['Loan repayment'] <= PG.loansNet(k).repaid, k + ': loan repayments listed <= loans repaid');
      chk(by['Interest'] <= f.interest.v, k + ': interest payments listed <= interest');
    });

    /* period specifics */
    PG.periods.forEach(function (k, i) {
      var f = PG.fy[k];
      if (i > 0) eq(f.opening.v, PG.fy[PG.periods[i - 1]].closing.v, k + ': opening = previous closing');
      f.payments.forEach(function (p) { chk(p.date >= f.from && p.date <= f.to, k + ': payment date ' + p.date + ' inside period'); });
      var seen = {}; f.payments.forEach(function (p) { chk(!seen[p.voucher], k + ': duplicate payment voucher ' + p.voucher); seen[p.voucher] = 1; });
      var inv = 0; f.customers.forEach(function (c) { inv += c.invoices; }); eq(inv, f.invoiceCount, k + ': customer invoices = invoice count');
    });
    chk(PG.fy.Q1FY27.partial === true && PG.fy.FY26.partial === false, 'Q1FY27 is partial, FY26 is not');
    chk(PG.consolidatedPeriods.join() === 'FY24,FY25,FY26', 'consolidated periods exclude Q1FY27');
    var q1 = PG.fy.Q1FY27; for (var m = 3; m < 12; m++) chk(q1.monthly.revenue[m] === 0 && q1.monthly.operatingSpend[m] === 0, 'Q1FY27 month ' + m + ' is empty');

    /* consolidated = sum of the three full years */
    var C = PG.consolidated(), ys = PG.consolidatedPeriods.map(function (k) { return PG.fy[k]; });
    function ysum(pick) { var t = 0; ys.forEach(function (f) { t += pick(f); }); return t; }
    eq(C.moneyIn.v, ysum(function (f) { return f.moneyIn.v; }), 'consolidated money in = sum of years');
    eq(C.moneyOut.v, ysum(function (f) { return f.moneyOut.v; }), 'consolidated money out = sum of years');
    eq(C.revenue.v, ysum(function (f) { return f.revenue.v; }), 'consolidated revenue = sum of years');
    eq(C.operatingSpend.v, ysum(function (f) { return f.operatingSpend.v; }), 'consolidated operating spend = sum of years');
    eq(C.interest.v, ysum(function (f) { return f.interest.v; }), 'consolidated interest = sum of years');
    eq(C.opening.v, ys[0].opening.v, 'consolidated opening = first-year opening'); eq(C.closing.v, ys[2].closing.v, 'consolidated closing = last-year closing');
    eq(C.containers.v, ysum(function (f) { return f.containers.v; }), 'consolidated containers = sum of years');
    eq(PG.loansNet('CONS').net, ysum(function (f) { return PG.loansNet(PG.fy.FY24 === f ? 'FY24' : (PG.fy.FY25 === f ? 'FY25' : 'FY26')).net; }), 'consolidated net drawn = sum of years');
    for (var mm = 0; mm < 12; mm++) eq(C.monthly.revenue[mm], ysum(function (f) { return f.monthly.revenue[mm]; }), 'consolidated month ' + mm + ' revenue');
    ['rawMaterial', 'packing', 'freight', 'labour', 'otherOpex'].forEach(function (g) { eq(C.ladder[g].v, ysum(function (f) { return f.ladder[g].v; }), 'consolidated ladder ' + g); });
    C.periods.forEach(function (k) { chk(k !== 'Q1FY27', 'consolidated excludes Q1FY27'); });
    walk(C, 'consolidated', function (o, p) { chk(o.tag === 'D' || /barrelsPerContainer$/.test(p), 'consolidated figure tagged D at ' + p); });

    /* FY26 matches docs/20-ui-design.md section 4 (in rupees) */
    var f26 = PG.fy.FY26;
    eq(f26.opening.v, 3118207, 'FY26 opening'); eq(f26.moneyIn.v, 84263915, 'FY26 money in'); eq(f26.moneyOut.v, 84009388, 'FY26 money out'); eq(f26.closing.v, 3372734, 'FY26 closing');
    eq(PG.fmtL(f26.inSplit[0].amt.v), '₹431.9 L', 'FY26 loans in = 431.9 L'); eq(PG.fmtL(f26.inSplit[1].amt.v), '₹127.4 L', 'FY26 related in = 127.4 L'); eq(PG.fmtL(f26.inSplit[2].amt.v), '₹283.3 L', 'FY26 trade in = 283.3 L');
    eq(PG.fmtL(f26.byPurpose.out[0].amt.v), '₹352.7 L', 'FY26 loans & financing out = 352.7 L'); eq(PG.fmtL(f26.related.paid.v), '₹104.6 L', 'FY26 related out = 104.6 L'); eq(PG.fmtL(f26.operatingSpend.v), '₹382.8 L', 'FY26 operating spend = 382.8 L');
    eq(PG.fmtL(f26.revenue.v), '₹401.5 L', 'FY26 revenue = 401.5 L'); eq(PG.fmtL(f26.interest.v), '₹26.9 L', 'FY26 interest = 26.9 L'); eq(PG.fmtL(PG.ladder('FY26').afterInterest), MINUS + '₹8.2 L', 'FY26 result = -8.2 L');
    eq(PG.relatedNet('FY26').verdict, 'Funded by sister company', 'FY26 related verdict');
    eq(f26.payments[0].amt.v, 5280000, 'FY26 biggest payment is the 52.8 L term-loan repayment');

    /* formats */
    eq(PG.fmtINR(41234567), '₹4,12,34,567', 'fmtINR grouping'); eq(PG.fmtINR(-2400000), MINUS + '₹24,00,000', 'fmtINR minus'); eq(PG.fmtINR(0), '₹0', 'fmtINR zero');
    eq(PG.fmtL(41234567), '₹412.3 L', 'fmtL'); eq(PG.fmtCr(41234567), '₹4.12 Cr', 'fmtCr'); eq(PG.pct(1, 8), '12.5%', 'pct'); eq(PG.pct(-1, 8), MINUS + '12.5%', 'pct negative'); eq(PG.pct(1, 0), '—', 'pct divide by zero');
    eq(PG.fmtL(128812345), '₹1,288.1 L', 'fmtL thousands grouping'); eq(PG.fmtINR(null), '—', 'fmtINR null'); eq(PG.fmtL(-4), '₹0.0 L', 'fmtL tiny negative has no minus');
    chk(PG.sum([{ v: 2 }, { v: 3 }, 5]) === 10, 'PG.sum accepts figures and numbers');

    /* provenance: every figure resolves to a PG.prov entry; assumptions carry a caveat */
    var nFig = 0, tagCount = { V: 0, D: 0, A: 0 };
    ['fy', 'solution', 'issueTree'].forEach(function (key) {
      walk(PG[key], key, function (o, p) {
        nFig++; chk(o.tag === 'V' || o.tag === 'D' || o.tag === 'A', 'bad tag at ' + p); tagCount[o.tag] = (tagCount[o.tag] || 0) + 1;
        var pv = PROV[o.prov]; chk(!!pv, 'missing prov ' + o.prov + ' at ' + p);
        if (pv && o.tag === 'A') chk(!!pv.caveat, 'assumption without caveat at ' + p);
      });
    });
    walk(C, 'consolidated', function (o, p) { nFig++; chk(!!PROV[o.prov], 'missing prov ' + o.prov + ' at ' + p); });
    Object.keys(PROV).forEach(function (id) {
      var pv = PROV[id];
      chk(/^[0-9a-f]{8}$/.test(pv.sha), 'prov ' + id + ' sha');
      (pv.inputs || []).forEach(function (x) { chk(!!PROV[x], 'prov ' + id + ' input ' + x + ' missing'); });
      if (pv.control) chk(PG.controls.some(function (c) { return c.id === pv.control; }), 'prov ' + id + ' control ' + pv.control + ' missing');
      if (pv.rule) chk(!!PG.parserRules[pv.rule], 'prov ' + id + ' rule ' + pv.rule + ' unknown');
    });
    chk(nFig > 500, 'figure walk found the figures (' + nFig + ')');

    /* controls, diagnosis, extraction */
    var fails = PG.controls.filter(function (c) { return c.result === 'fail'; }), miss = PG.controls.filter(function (c) { return c.result === 'missing'; });
    eq(fails.length, 1, 'exactly one failing control'); chk(miss.length >= 1, 'at least one control with a missing control page');
    var ids = {}; PG.controls.forEach(function (c) {
      chk(!ids[c.id], 'duplicate control id ' + c.id); ids[c.id] = 1;
      var d = PG.controlDelta(c);
      if (c.result === 'pass') chk(Math.abs(d) <= PG.controlTol(c), c.id + ' pass but delta over tolerance');
      if (c.result === 'fail') chk(Math.abs(d) > PG.controlTol(c), c.id + ' fail but delta within tolerance');
      if (c.result === 'missing') chk(d === null && c.expected === null, c.id + ' missing has no expected value');
      if (c.result !== 'missing') chk(!/\b(rows?|records?|vouchers?|lines?)\b/i.test(c.check) || /count/i.test(c.check), c.id + ' money check wording would be read as a count');
    });
    fails.forEach(function (c) {
      var d = PG.discrepancies.filter(function (x) { return x.controlId === c.id; })[0];
      chk(!!d && d.steps.length === 7, 'diagnosis with 7 steps for ' + c.id);
      if (d) d.steps.forEach(function (s, i) { chk(s.n === i + 1 && /^(found|checked|pending)$/.test(s.state) && s.detail, 'diagnosis step ' + (i + 1)); });
      eq(c.actual - c.expected, -STRAY.amount, 'the failing delta is exactly the stray row');
    });
    eq(PG.extraction.records, PG.documents.filter(function (d) { return d.status === 'accepted'; }).reduce(function (t, d) { return t + d.rows; }, 0), 'extraction.records = sum of accepted document rows');
    PG.documents.forEach(function (d) { chk(/^(accepted|rejected|running|requested)$/.test(d.status), 'document status ' + d.name); if (d.status !== 'requested') chk(/^[0-9a-f]{8}$/.test(d.sha), 'document sha ' + d.name); if (d.status === 'rejected') chk(!!d.reason, 'rejected document has a reason'); });

    /* issue tree: children sum to parent */
    (function tree(n) {
      if (!n.children || !n.children.length) return;
      chk(n.meceSum && n.meceSum.ok, 'issue tree ' + n.id + ' children sum to parent');
      n.children.forEach(tree);
    })(PG.issueTree);

    /* collections */
    chk(PG.modules.length === 13 && PG.modules.every(function (m, i) { return m.id === 'M' + (i + 1); }), 'modules M1..M13');
    chk(PG.validation.map(function (v) { return v.id; }).join() === 'O1,O2,O3,O4,O5,O6,O7,O8,O9', 'validation O1..O9');
    chk(PG.forks.map(function (f) { return f.id; }).join() === 'F-01,F-02,F-03,F-04,F-05,F-06,F-07,F-08,F-09,F-10,F-11,F-12', 'forks F-01..F-12');
    PG.forks.forEach(function (f) {
      chk(f.options.length >= 3 && f.options.length <= 5 && f.options[f.options.length - 1].notSure, f.id + ' options end with "I’m not sure"');
      if (f.answer != null) chk(f.options.some(function (o) { return o.label === f.answer; }), f.id + ' answer matches an option');
      f.options.forEach(function (o) { chk(!!o.effect, f.id + ' option has an effect'); });
    });
    chk(PG.forks[1].answer != null && PG.forks[1].ownerRule === true, 'F-02 (owner’s related-party rule) is answered');
    chk(PG.forks[8].question.indexOf('named people') > -1 && PG.forks[8].evidence.length >= 3, 'F-09 lists named individuals');
    chk(/Where did the ₹52\.8 L repayment cash come from\?/.test(PG.forks[10].question), 'F-11 asks where the ₹52.8 L repayment cash came from');
    chk(PG.audit.some(function (a) { return a.outcome === 'refused' && /dismiss/i.test(a.action); }), 'audit has a REFUSED flag-dismissal row');
    chk(PG.audit.some(function (a) { return a.outcome === 'refused' && /line item/i.test(a.action); }), 'audit has a REFUSED anti-plug row');
    PG.audit.forEach(function (a) { chk(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(a.time) && /^(op:|agent:|system)/.test(a.actor) && /^(ok|refused|pending)$/.test(a.outcome), 'audit row shape ' + a.time); });
    var facts = {}; PG.facts.forEach(function (x) { chk(!facts[x.id], 'duplicate fact id'); facts[x.id] = 1; chk(/^FF-\d\d$/.test(x.id) && (x.source === 'owner' || x.source === 'document'), 'fact shape ' + x.id); });
    var ana = PG.routing.filter(function (r) { return /Analyst/.test(r.stage); })[0], reds = PG.routing.filter(function (r) { return /Red-team/.test(r.stage); });
    chk(!!ana && reds.length === 2 && reds.every(function (r) { return r.primary.split(' ')[0] !== ana.primary.split(' ')[0] && !/Claude/.test(r.primary); }), 'red-team vendor differs from the analyst vendor');
    chk(PG.routing.every(function (r) { return r.stage && r.primary && r.runsOn; }), 'routing rows complete');
    chk(PG.connectors.length >= 5 && PG.connectors.every(function (c) { return c.name && c.purpose && c.scope && c.status; }), 'connectors complete');
    chk(PG.engagements.every(function (e) { return /^S([0-9]|1[0-8])$/.test(e.stage) && /^(pass|blocked|partial)$/.test(e.gate); }) && PG.engagements.some(function (e) { return e.id === PG.company.engagementId; }), 'engagements shape');
    chk(PG.stepper().length === 13 && PG.stepper().some(function (s) { return s.state === 'blocked'; }), 'stepper shows the blocked gate');
    chk(PG.redteam.runs.length === PG.redteam.currentLoop && PG.redteam.vendor !== PG.redteam.analystVendor, 'red-team loop bookkeeping');
    chk(PG.solution.plan.length >= 5 && PG.solution.failures.length === 5, 'solution panel present');
    Object.keys(PG.kpiDefs).forEach(function (k) { chk(/\.$/.test(PG.kpiDefs[k]), 'kpi definition ' + k + ' is a sentence'); });
    chk(PG.kpiDefs.loansNet === 'Net drawn − repaid in the period. NOT the outstanding balance.', 'loansNet definition');
    return bad;
  };

  PG.version = '1.0.0';
  root.PG = PG;
  if (typeof module !== 'undefined' && module.exports) module.exports = PG;
})();
