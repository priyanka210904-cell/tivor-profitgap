/* Tivor v3 (simple UI): sample data.
   All names are samples. Plain business language only.
   Shape follows mockups-v3/CONTRACT.md -> window.PG3.
   2026-10-02 change request: all 5 kinds of data, the two-versions rule,
   recommendations with proof, and AI checks of every number. */
(function () {
  var PG3 = {};

  PG3.me = { name: 'Aswin', role: 'admin' };           // admin | analyst | reviewer | builder

  // Demo only: each role is shown as one sample person, so switching role
  // also switches whose jobs and to-dos you see. Chosen in the avatar menu.
  PG3.people = { admin: 'Aswin', analyst: 'Priya Raman', reviewer: 'Daniel Brooks', builder: 'Ravi Menon' };
  try {
    var savedRole = window.localStorage.getItem('pg3.role');
    if (PG3.people[savedRole]) PG3.me = { name: PG3.people[savedRole], role: savedRole };
  } catch (e) {}
  PG3.ai = { claude: 'connected', chatgpt: 'connected' };

  // The five stages every job moves through (index = job.stage).
  PG3.stages = ['Files', 'Checking', 'Analysing', 'Your review', 'Delivered'];

  // The four trust labels, each with a one-line "why".
  // "single" always carries the "send a second version" line (change request B.4).
  PG3.trust = {
    full:       { icon: '✓', label: 'Fully checked: two sources agree', why: 'Two versions of the same records were read separately and they match.' },
    single:     { icon: '✓', label: 'Checked: one source',              why: 'The numbers add up and both AIs agree, but we only had one version of the records.',
                  next: 'Send a second version to make it fully checked.' },
    look:       { icon: '!', label: 'Needs a look',                     why: 'A few numbers disagree. We are re-reading them, or we need your help.' },
    unverified: { icon: '✕', label: "Couldn't verify",                  why: 'We could not confirm these numbers. Treat them as unchecked.' }
  };

  // The best-practice sentence. Shown word for word above the drop area (change request B).
  PG3.twoVersions = {
    html: 'Best results: send <strong>two versions of the same records</strong>, for example the bank statement as PDF <strong>and</strong> Excel, or Tally as PDF <strong>and</strong> Excel. We compare the two. In our tests, this comparison caught the errors that survived every other check.',
    text: 'Best results: send two versions of the same records, for example the bank statement as PDF and Excel, or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the errors that survived every other check.',
    need: 'Send the same records as Excel too (or PDF): it lets us double-check every line'
  };

  // The five kinds of data we take, in the same order everywhere (change request A).
  // "sure" is the honest confidence, in plain words.
  PG3.dataTypes = [
    { id: 'connect', name: 'Connect their accounting software', when: 'Only if they allow',
      inputs: 'QuickBooks, Xero, Zoho Books, NetSuite, Sage Intacct, FreshBooks, Tally (or invite us as a read-only user)',
      status: 'Optional', icon: '↔',
      sure: 'Expected to be the most reliable, but not yet tested by us. We still check it against the trial balance and the bank balances.' },
    { id: 'bank', name: 'Connect their bank', when: 'Only if they allow',
      inputs: 'Plaid (US), MX or Finicity (US), India Account Aggregator (through a partner)',
      status: 'Coming later', icon: '↔',
      sure: 'Expected to be the most reliable, but not yet tested. Every month, opening balance plus money in and out must equal the closing balance.' },
    { id: 'export', name: 'Files exported from their software', when: 'Best choice today',
      inputs: 'Excel (XLSX, XLSM, XLS, XLSB), CSV, TSV, TXT (delimited or fixed-width), Tally XML, XBRL and inline XBRL, bank downloads (OFX, QFX, QBO), ZIP of these',
      status: 'Ready', icon: '✓',
      sure: 'Excel and CSV: no wrong numbers in any of our tests. Tally XML and bank downloads: so far tested only on sample files.' },
    { id: 'digital', name: 'PDF and Word documents', when: 'Good, with every check on',
      inputs: 'PDF (with selectable text), DOCX, DOC',
      status: 'Ready', icon: '✓',
      sure: 'Good, but PDF is the hardest of these to read, so send an Excel copy too if you can. Old .doc files: read directly from the original file, with two separate readers that must agree. Not yet tested on real old Word files, so send a PDF or Excel copy too.' },
    { id: 'scan', name: 'Scans and photos', when: 'Not yet',
      inputs: 'Scanned PDF, JPG, JPEG, PNG, HEIC, TIFF',
      status: 'Kept, not read', icon: '✕',
      sure: "We keep them with the job but can't read them yet. Please also send a digital version." }
  ];

  // Accounting software and bank options for the two "connect" links.
  PG3.connectors = {
    books: ['QuickBooks Online', 'Xero', 'Zoho Books', 'NetSuite', 'Sage Intacct', 'FreshBooks', 'Tally Prime'],
    bank:  ['Plaid (US banks)', 'MX or Finicity (US banks)', 'India Account Aggregator (through a partner)']
  };

  // How much of each file the separate AI check covers (change request D). Plain words.
  PG3.coverage = {
    standard: [
      'Every total, subtotal, opening and closing balance.',
      'Every number that any earlier check flagged.',
      'Every number in files with up to 1,000 rows.',
      'In bigger files: every one of the largest amounts that together make up 95% of the money, every row at a page or date break, and 919 rows picked at random.',
      'If even one of those is wrong, the AI checks that whole column, every row.'
    ],
    all: 'Check every number: the AI checks every single number against the original. Slower.'
  };

  PG3.clients = [
    { id: 'c1', name: 'Sample Exporter Pvt Ltd',      country: 'India',         industry: 'Agro exports' },
    { id: 'c2', name: 'Harbor & Pine Provisions LLC', country: 'United States', industry: 'Food' },
    { id: 'c3', name: 'Copperleaf Sample Studio',     country: 'United States', industry: 'Design' },
    { id: 'c4', name: 'Sample Textiles Pvt Ltd',      country: 'India',         industry: 'Textiles' }
  ];

  // checks = [Totals add up, Two AIs read it separately and agree,
  //           Both versions match, An independent check found no problems]
  // true = passed, false = problem found, null = not done / not possible
  // twin = the other file holding the same records (two versions), or absent.
  // ai = {checked, total, how} : the separate AI check against the original. null = not yet.
  PG3.jobs = [
    {
      id: 'j1', clientId: 'c3',
      problem: 'Sales are up but there is less cash in the bank. Why?',
      owner: 'Aswin', reviewer: 'Daniel Brooks',
      stage: 1, stageNote: 'We are reading your files and checking that the numbers add up.',
      etaMin: 40, trust: null, started: '1 Oct 2026', checkAll: false,
      needs: [],
      files: [
        { name: 'Bank statement Apr-Sep.pdf',  kind: 'PDF',   status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, null], twin: 'Bank statement Apr-Sep.xlsx',
          ai: { checked: 1987, total: 1987, how: 'against the original pages' } },
        { name: 'Bank statement Apr-Sep.xlsx', kind: 'Excel', status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, null], twin: 'Bank statement Apr-Sep.pdf',
          ai: { checked: 1987, total: 1987, how: 'against the original cells' } },
        { name: 'Invoices 2026.csv',           kind: 'CSV',   status: 'ok', note: 'Still reading…',            checks: [true, null, null, null], ai: null }
      ],
      problems: [],
      delivered: null, summary: null
    },
    {
      id: 'j2', clientId: 'c2',
      problem: 'Food costs feel too high this year. Where is the money going?',
      owner: 'Aswin', reviewer: 'Daniel Brooks',
      stage: 1, stageNote: 'Two payment dates were read differently. We are re-reading those pages to settle it.',
      etaMin: 25, trust: 'look', started: '29 Sep 2026', checkAll: false,
      needs: [],
      files: [
        { name: 'Bank statement FY26.pdf',  kind: 'PDF',   status: 'look',   note: 'Needs a look: 2 dates differ', checks: [true, false, true, true], twin: 'Bank statement FY26.xlsx',
          ai: { checked: 4212, total: 4212, how: 'against the original pages', diff: 2 } },
        { name: 'Bank statement FY26.xlsx', kind: 'Excel', status: 'ok',     note: 'Read and double-checked ✓',    checks: [true, true, true, true], twin: 'Bank statement FY26.pdf',
          ai: { checked: 4212, total: 4212, how: 'against the original cells' } },
        { name: 'Supplier bills FY26.pdf',  kind: 'PDF',   status: 'ok',     note: 'Read and checked ✓ (only one version sent)', checks: [true, true, null, true],
          ai: { checked: 2410, total: 48000, how: 'against the original pages', sample: 'all totals, 95% of the money, page and date breaks, and a 919-row random sample' } },
        { name: 'Old receipts (photo).jpg', kind: 'Scan',  status: 'cannot', note: "Can't read scans yet: please also send a digital version", checks: [null, null, null, null], ai: null }
      ],
      problems: [
        'Payment 9 date: one AI read 10 Apr, the other 11 Apr. We are re-reading the page to settle it. Nobody picks a side.',
        'Payment 23 date: one AI read 2 Jul, the other 7 Jul. Same as above: we re-read the page, then decide.',
        'The receipts photo could not be read. Scans and photos are not supported yet, so nothing from it is used.'
      ],
      delivered: null, summary: null
    },
    {
      id: 'j3', clientId: 'c1',
      problem: 'Profit dropped last year even though export orders grew. Why?',
      owner: 'Aswin', reviewer: 'Priya Raman',
      stage: 2, stageNote: 'Your files are checked. We have 3 quick questions before we can finish the analysis.',
      etaMin: null, trust: 'single', started: '27 Sep 2026', checkAll: false,
      needs: [
        { type: 'questions', text: 'Answer 3 quick questions about payments we could not place.', href: 'questions.html?job=j3' }
      ],
      files: [
        { name: 'Tally day book FY25.xml',  kind: 'XML',   status: 'ok', note: 'Read and checked ✓ (only one version sent)', checks: [true, true, null, true],
          ai: { checked: 3120, total: 31400, how: 'against the original file', sample: 'all totals, 95% of the money, date breaks, and a 919-row random sample' } },
        { name: 'Bank statement FY25.pdf',  kind: 'PDF',   status: 'ok', note: 'Read and checked ✓ (only one version sent)', checks: [true, true, null, true],
          ai: { checked: 2906, total: 2906, how: 'against the original pages' } },
        { name: 'Notes from the owner.docx', kind: 'Word', status: 'ok', note: 'Read ✓ (notes, no numbers to check)',        checks: [null, true, null, null], noNumbers: true,
          ai: { checked: 0, total: 0, how: '' } }
      ],
      problems: [
        'Only one version of each file was sent, so we could not compare a PDF against an Excel copy. Everything else checked out.'
      ],
      delivered: null, summary: null
    },
    {
      id: 'j4', clientId: 'c4',
      problem: 'Is the new dyeing unit making or losing money?',
      owner: 'Priya Raman', reviewer: 'Aswin',
      stage: 3, stageNote: 'The analysis is ready. It needs your approval before the client gets it.',
      etaMin: null, trust: 'full', started: '22 Sep 2026', checkAll: false,
      needs: [
        { type: 'signoff', text: 'Review and approve this job so it can be delivered.', href: 'signoff.html?job=j4' }
      ],
      files: [
        { name: 'Bank statement FY26.pdf',   kind: 'PDF',   status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Bank statement FY26.xlsx',
          ai: { checked: 5102, total: 5102, how: 'against the original pages' } },
        { name: 'Bank statement FY26.xlsx',  kind: 'Excel', status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Bank statement FY26.pdf',
          ai: { checked: 5102, total: 5102, how: 'against the original cells' } },
        { name: 'Dyeing unit costs.xlsx',    kind: 'Excel', status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Dyeing unit costs.pdf',
          ai: { checked: 3880, total: 21600, how: 'against the original cells', sample: 'all totals, 95% of the money, month breaks, and a 919-row random sample' } },
        { name: 'Dyeing unit costs.pdf',     kind: 'PDF',   status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Dyeing unit costs.xlsx',
          ai: { checked: 3880, total: 21600, how: 'against the original pages', sample: 'all totals, 95% of the money, page breaks, and a 919-row random sample' } }
      ],
      problems: [],
      delivered: null,
      summary: [
        'The dyeing unit lost about ₹4.2 lakh over the year, mostly from power and dye costs.',
        'It made money in only 3 of 12 months, all during the busy festival season.',
        'Running it at night on the cheaper power rate could close about half the gap.'
      ],
      assumptions: [
        'We assumed the shared electricity bill is split 60/40 between the old and new unit, because no meter readings were sent.'
      ],
      // Decisions a person made during the job, and whether they followed our recommendation.
      judgements: [
        { text: 'How to split the shared electricity bill between the old and new unit',
          rec: '60/40, by the machines’ power ratings', strength: 'moderate', chosen: '60/40, by the machines’ power ratings',
          followed: true, by: 'Priya Raman' },
        { text: 'The ₹62,000 of dye bought in March: used up, or still in stock?',
          rec: 'Still in stock', strength: 'strong', chosen: 'Used up',
          followed: false, by: 'Priya Raman',
          reason: 'The owner told us on the phone that the March batch was spoiled and thrown away.' }
      ],
      // The playbook's top actions, strongest first, each with Why and Proof.
      actions: [
        { text: 'Run the dyeing unit at night on the cheaper power rate.',
          owner: 'Plant manager', amount: 'Saves about ₹2.1 lakh a year', date: 'Start by 1 Nov 2026', strength: 'strong',
          why: 'Power is one of the unit’s two biggest costs (with dye), and the night rate is ₹3.10 cheaper per unit. The machines can run unattended at night.',
          proof: [
            { figure: '₹6,84,000 power cost for the dyeing unit in FY26', where: 'Dashboard figure: Power cost, dyeing unit', kind: 'metric',
              snip: { title: 'Checked numbers · Power cost, dyeing unit', lines: ['Apr–Sep   ₹3,31,000', 'Oct–Mar   ₹3,53,000', 'Year      ₹6,84,000'], hi: 2 } },
            { figure: '₹8.20 per unit, day rate', where: 'Dyeing unit costs.xlsx · sheet Power · cell D14', file: 'Dyeing unit costs.xlsx',
              snip: { title: 'Dyeing unit costs.xlsx · sheet Power', lines: ['C13  Tariff        D13  Rate/unit', 'C14  Day (6am–10pm) D14  8.20', 'C15  Night         D15  5.10'], hi: 1 } },
            { figure: '₹5.10 per unit, night rate', where: 'Dyeing unit costs.xlsx · sheet Power · cell D15', file: 'Dyeing unit costs.xlsx',
              snip: { title: 'Dyeing unit costs.xlsx · sheet Power', lines: ['C13  Tariff        D13  Rate/unit', 'C14  Day (6am–10pm) D14  8.20', 'C15  Night         D15  5.10'], hi: 2 } }
          ] },
        { text: 'Buy dye every three months in bulk instead of every month.',
          owner: 'Purchase head', amount: 'Saves about ₹0.9 lakh a year', date: 'From the December order', strength: 'moderate',
          why: 'The supplier’s own price list is ₹38 a kilo cheaper for orders of 500 kg or more. The unit uses about 200 kg a month, so a three-month order (about 600 kg) would qualify.',
          proof: [
            { figure: '₹410 per kg on monthly orders', where: 'Dyeing unit costs.pdf · page 4 · line 7', file: 'Dyeing unit costs.pdf',
              snip: { title: 'Dyeing unit costs.pdf · page 4', lines: ['Supplier price list (Sri Colour Chem)', 'Reactive dye, up to 499 kg ....... ₹410 / kg', 'Reactive dye, 500 kg and above .... ₹372 / kg'], hi: 1 } },
            { figure: '₹372 per kg for 500 kg or more', where: 'Dyeing unit costs.pdf · page 4 · line 9', file: 'Dyeing unit costs.pdf',
              snip: { title: 'Dyeing unit costs.pdf · page 4', lines: ['Supplier price list (Sri Colour Chem)', 'Reactive dye, up to 499 kg ....... ₹410 / kg', 'Reactive dye, 500 kg and above .... ₹372 / kg'], hi: 2 } }
          ] },
        { text: 'Take outside job work in June to August, the three slowest months.',
          owner: 'Owner', amount: 'Could cut the loss by up to ₹1 lakh', date: 'Decide by 31 Mar 2027', strength: 'weak',
          why: 'Those three months lost ₹1,96,000 between them. Job work would cover fixed costs, but we have no quotes yet, so the gain is a rough guess.',
          proof: [
            { figure: '₹1,96,000 loss in Jun–Aug', where: 'Dashboard figure: Monthly profit, dyeing unit', kind: 'metric',
              snip: { title: 'Checked numbers · Monthly profit, dyeing unit', lines: ['Jun   –₹71,000', 'Jul   –₹64,000', 'Aug   –₹61,000', 'Jun–Aug total  –₹1,96,000'], hi: 3 } }
          ] }
      ]
    },
    {
      id: 'j5', clientId: 'c1',
      problem: 'Which buyers pay late, and what does it cost us?',
      owner: 'Meera Iyer', reviewer: 'Aswin',
      stage: 4, stageNote: 'Delivered on 18 Sep 2026. The dashboard and playbook are ready.',
      etaMin: null, trust: 'full', started: '10 Sep 2026', checkAll: false,
      needs: [],
      files: [
        { name: 'Sales register FY25.xlsx', kind: 'Excel', status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Sales register FY25.pdf',
          ai: { checked: 960, total: 960, how: 'against the original cells' } },
        { name: 'Sales register FY25.pdf',  kind: 'PDF',   status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Sales register FY25.xlsx',
          ai: { checked: 960, total: 960, how: 'against the original pages' } },
        { name: 'Bank statement FY25.csv',  kind: 'CSV',   status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Bank statement FY25.pdf',
          ai: { checked: 2240, total: 2240, how: 'against the original file' } },
        { name: 'Bank statement FY25.pdf',  kind: 'PDF',   status: 'ok', note: 'Read and double-checked ✓', checks: [true, true, true, true], twin: 'Bank statement FY25.csv',
          ai: { checked: 2240, total: 2240, how: 'against the original pages' } }
      ],
      problems: [],
      delivered: { dashboard: '#', playbookDocx: '#', playbookPdf: '#' },
      summary: [
        'Three buyers pay 60+ days late and account for most of the money stuck outside the business.',
        'The late payments cost about ₹1.8 lakh a year in extra borrowing.',
        'Asking for 30% upfront from those three buyers would free most of that cash.'
      ]
    }
  ];

  // For every file sent in one version only, ask for the second version (change request B.3).
  // For every scan, ask for a digital version. Only for jobs not yet delivered.
  PG3.jobs.forEach(function (j) {
    if (j.stage >= 4) return;
    (j.files || []).forEach(function (f) {
      if (f.status === 'cannot') {
        j.needs.push({ type: 'files', file: f.name, text: 'Send a digital version of “' + f.name + '”. We can’t read scans or photos yet.', href: 'job.html?id=' + j.id });
      } else if (!f.twin && !f.noNumbers) {
        j.needs.push({ type: 'files', file: f.name, text: PG3.twoVersions.need + '. File: ' + f.name, href: 'job.html?id=' + j.id });
      }
    });
  });

  // Each question: the options shown neutrally, then our recommendation with proof (change request C).
  // rec.pick = 'a' | 'b'; rec.strength = strong | moderate | weak.
  // proof items: exact figure + where it is; snip = a mock of the original with the figure highlighted.
  PG3.questions = [
    {
      id: 'q1', jobId: 'j3',
      text: 'Is this ₹36,000 paid to R. Kumar a salary or a raw-material purchase?',
      a: { label: 'Salary',                effect: 'It counts as staff cost. Raw-material cost goes down by ₹36,000.' },
      b: { label: 'Raw-material purchase', effect: 'It counts as cost of goods. Staff cost stays the same.' },
      rec: {
        pick: 'a', strength: 'strong',
        why: 'The same ₹36,000 went to R. Kumar on the 1st of every month for 12 months, which is how a salary is paid. No purchase entry anywhere mentions this name, and the owner’s notes list him as a supervisor.',
        proof: [
          { figure: '₹36,000 paid on 1 Apr 2024', where: 'Bank statement FY25.pdf · page 2 · line 14', file: 'Bank statement FY25.pdf',
            snip: { title: 'Bank statement FY25.pdf · page 2', lines: ['31 Mar 2024  Opening balance                   8,42,310.00', '01 Apr 2024  NEFT T BALAMURUGAN       36,000.00 Dr', '01 Apr 2024  NEFT S KAVITHA           18,500.00 Dr'], hi: 1 } },
          { figure: '12 payments of ₹36,000, one on the 1st of each month, Apr 2024 to Mar 2025', where: 'Bank statement FY25.pdf · pages 2 to 24', file: 'Bank statement FY25.pdf',
            snip: { title: 'Bank statement FY25.pdf · pages 2–24 (matching lines)', lines: ['01 Apr 2024  NEFT T BALAMURUGAN  36,000.00 Dr  (p.2)', '01 May 2024  NEFT T BALAMURUGAN  36,000.00 Dr  (p.4)', '… 9 more, same amount, same day …', '01 Mar 2025  NEFT T BALAMURUGAN  36,000.00 Dr  (p.24)'], hi: 2 } },
          { figure: '“Bala, supervisor, ₹36k a month”', where: 'Notes from the owner.docx · paragraph 6', file: 'Notes from the owner.docx',
            snip: { title: 'Notes from the owner.docx · paragraph 6', lines: ['Staff on the floor:', 'Bala, supervisor, ₹36k a month, paid on the 1st', 'Kavitha, packing, ₹18.5k a month'], hi: 1 } },
          { figure: '0 purchase entries for R. Kumar out of 1,214', where: 'Tally day book FY25.xml · all purchase entries', file: 'Tally day book FY25.xml',
            snip: { title: 'Tally day book FY25.xml · search “Kumar” in purchases', lines: ['Purchase entries searched: 1,214', 'Matches for “Kumar”: 0', 'Payment entries matching: 12 (Salary – Bala)'], hi: 1 } }
        ],
        change: 'A purchase bill from R. Kumar, or payments that change in size with the goods received.'
      }
    },
    {
      id: 'q2', jobId: 'j3',
      text: 'The ₹2,40,000 sent to "Green Leaf Traders" in March: is it a loan you gave, or payment for goods?',
      a: { label: 'A loan we gave',     effect: 'It is money you should get back. Profit is not affected.' },
      b: { label: 'Payment for goods',  effect: 'It is a cost this year. Profit goes down by ₹2,40,000.' },
      rec: {
        pick: 'b', strength: 'moderate',
        why: 'Tally has a purchase of exactly ₹2,40,000 from Green Leaf Traders two days before the payment. Nothing in the files mentions a loan or any money coming back. We are not fully sure because there is no bill copy in the files.',
        proof: [
          { figure: '₹2,40,000 to GREEN LEAF TRADERS on 16 Mar 2025', where: 'Bank statement FY25.pdf · page 22 · line 9', file: 'Bank statement FY25.pdf',
            snip: { title: 'Bank statement FY25.pdf · page 22', lines: ['15 Mar 2025  UPI DIESEL PUMP             4,200.00 Dr', '16 Mar 2025  RTGS GREEN LEAF TRADERS  2,40,000.00 Dr', '17 Mar 2025  NEFT FROM AL MADINA     6,10,000.00 Cr'], hi: 1 } },
          { figure: 'Purchase of ₹2,40,000 from Green Leaf Traders on 14 Mar 2025', where: 'Tally day book FY25.xml · purchase entry 1,187', file: 'Tally day book FY25.xml',
            snip: { title: 'Tally day book FY25.xml · entry 1,187', lines: ['Date: 14-Mar-2025   Type: Purchase', 'Party: Green Leaf Traders', 'Item: Curry leaf, dried, 1,600 kg   Amount: 2,40,000.00'], hi: 2 } },
          { figure: '₹0 received back from Green Leaf Traders, Apr 2024 to Mar 2025', where: 'Bank statement FY25.pdf · all pages', file: 'Bank statement FY25.pdf',
            snip: { title: 'Bank statement FY25.pdf · search “GREEN LEAF” (money in)', lines: ['Lines with GREEN LEAF, money out: 3', 'Lines with GREEN LEAF, money in: 0'], hi: 1 } }
        ],
        change: 'A loan agreement, a note from the owner calling it a loan, or money coming back from Green Leaf Traders after March.'
      }
    },
    {
      id: 'q3', jobId: 'j3',
      text: 'Should the ₹85,000 shipping refund from the port be counted in FY25 or FY26?',
      a: { label: 'FY25 (last year)',  effect: 'Last year’s profit goes up by ₹85,000.' },
      b: { label: 'FY26 (this year)',  effect: 'This year’s profit goes up instead. Last year stays as is.' },
      rec: {
        pick: 'a', strength: 'weak',
        why: 'The refund is for port charges paid in February 2025, which is FY25, and costs are usually corrected in the year they were charged. But we do not have this year’s bank statement or the port’s letter, so we cannot see when or why the money arrived.',
        proof: [
          { figure: '₹85,000 port charges paid on 12 Feb 2025', where: 'Tally day book FY25.xml · payment entry 1,102', file: 'Tally day book FY25.xml',
            snip: { title: 'Tally day book FY25.xml · entry 1,102', lines: ['Date: 12-Feb-2025   Type: Payment', 'Party: Chennai Port (container charges)', 'Amount: 85,000.00   Note: Feb shipment, overcharged'], hi: 2 } },
          { figure: '“Port refund of ₹85k for the Feb shipment expected in April”', where: 'Notes from the owner.docx · paragraph 9', file: 'Notes from the owner.docx',
            snip: { title: 'Notes from the owner.docx · paragraph 9', lines: ['Things still open:', 'Port refund of ₹85k for the Feb shipment expected in April', 'GST refund for Q3 still pending'], hi: 1 } }
        ],
        change: 'This year’s bank statement showing when the refund arrived, or the port’s letter saying it was a fresh credit and not a correction.'
      }
    }
  ];

  PG3.team = [
    { name: 'Aswin',         role: 'admin',    ai: { claude: 'connected', chatgpt: 'connected' } },
    { name: 'Priya Raman',   role: 'analyst',  ai: { claude: 'connected', chatgpt: 'connected' } },
    { name: 'Meera Iyer',    role: 'analyst',  ai: { claude: 'connected', chatgpt: 'not connected' } },
    { name: 'Daniel Brooks', role: 'reviewer', ai: { claude: 'connected', chatgpt: 'connected' } }
  ];

  PG3.activity = [
    { time: '1 Oct 2026, 16:30',  who: 'Tivor',     text: 'Asked Tivor engineering “Can we build this?” for the Dye stock and purchase planner (Sample Textiles Pvt Ltd).', refused: false },
    { time: '1 Oct 2026, 12:40',  who: 'Ravi Menon',    text: 'Answered a build check: Lot weight tracker with weighbridge and scale connection. Yes, we can build it.', refused: false },
    { time: '1 Oct 2026, 11:05',  who: 'Ravi Menon',    text: 'Answered a build check: Shipment-to-cash tracker. Yes, we can build it.', refused: false },
    { time: '1 Oct 2026, 10:42',  who: 'Aswin',         text: 'Started a job for Copperleaf Sample Studio.', refused: false },
    { time: '1 Oct 2026, 09:15',  who: 'Priya Raman',   text: 'Tried to approve her own job for Sample Textiles. Not allowed: someone else must approve a job you ran.', refused: true },
    { time: '30 Sep 2026, 17:03', who: 'Priya Raman',   text: 'Chose “Used up” for the March dye stock, against our recommendation. Reason given: the batch was spoiled.', refused: false },
    { time: '30 Sep 2026, 16:40', who: 'Priya Raman',   text: 'Sent the Sample Textiles job for review.', refused: false },
    { time: '30 Sep 2026, 16:20', who: 'Priya Raman',   text: 'Changed the Sample Textiles dashboard: 3 changes, each checked.', refused: false },
    { time: '30 Sep 2026, 15:20', who: 'Ravi Menon',    text: 'Answered a build check: Night-rate batch planner. Yes, we can build it.', refused: false },
    { time: '29 Sep 2026, 14:20', who: 'Aswin',         text: 'Started a job for Harbor & Pine Provisions LLC.', refused: false },
    { time: '29 Sep 2026, 11:08', who: 'Meera Iyer',    text: 'Tried to download a playbook before it was approved. Not allowed: it must be approved first.', refused: true },
    { time: '29 Sep 2026, 09:40', who: 'Ravi Menon',    text: 'Moved “Project hours and scope guard” (Copperleaf Sample Studio) to Building.', refused: false },
    { time: '28 Sep 2026, 10:02', who: 'Daniel Brooks', text: 'Tried to answer a build check. Not allowed: only Tivor engineering answers build checks.', refused: true },
    { time: '18 Sep 2026, 16:30', who: 'Aswin',         text: 'Approved and delivered the late-payments job for Sample Exporter Pvt Ltd.', refused: false },
    { time: '12 Sep 2026, 08:55', who: 'Daniel Brooks', text: 'Reconnected ChatGPT.', refused: false }
  ];

  /* ======================================================================
     v3.1 additions (change request 2026-10-02b): team platform.
     Names follow the NAMES appendix of build/CHANGE-SPEC-2026-10-02b.md.
     Sample data only. Solutions for j3 reuse the agro_exports dashboard
     spec (design/dashboards/specs/agro_exports.js) so names and estimates
     match the client dashboard; j4's two solutions are written here in the
     same solution format (design/dashboards/SPEC.md section 4).
     ====================================================================== */

  // Settings -> Rules additions (defaults; owner can change).
  PG3.rules = {
    buildCheckWaitHours: 24,          // build_check_wait_hours: then deliver without unconfirmed solutions
    buildCheckWait: 'hours',          // 'hours' | 'wait' (wait for the answer)
    radar: 'on3',                     // radar_enabled + radar_max_items: 'on3' | 'on2' | 'off'
    followups: '30-60-90',            // followup_cadence_days: '30-60-90' | '30-90' | 'nudges'
    quoteRequestTo: 'info@tivor.us'   // quote_request_to (C7 #2/#4): one-click "Request a quote" requests go here and to the Opportunities board
  };

  // Suggested next step per job, for the person who runs it and for the reviewer.
  // In the real product the server picks this text; the browser never decides it.
  var NEXT = {
    j1: { owner:    { text: 'Send “Invoices 2026.csv” as PDF too, so every line can be double-checked (about 2 min)', word: 'Send files', href: 'job.html?id=j1' },
          reviewer: { text: 'Nothing from you yet. Your review comes after the analysis.', word: '', href: '' } },
    j2: { owner:    { text: 'Send a digital copy of “Old receipts (photo).jpg” (about 2 min)', word: 'Send files', href: 'job.html?id=j2' },
          reviewer: { text: 'Nothing from you yet. We are settling 2 payment dates first.', word: '', href: '' } },
    j3: { owner:    { text: 'Answer 3 questions (about 5 min)', word: 'Answer', href: 'questions.html?job=j3' },
          reviewer: { text: 'Nothing from you yet. Your review starts after the 3 answers are in.', word: '', href: '' } },
    j4: { owner:    { text: 'Nothing from you. Tivor engineering is answering 1 build check.', word: '', href: '' },
          reviewer: { text: 'Review and approve (about 15 min). 1 build check is still open.', word: 'Review', href: 'signoff.html?job=j4' } },
    j5: { owner:    { text: 'Check if the 3 late buyers agreed to 30% upfront. The plan date was 30 Sep 2026.', word: 'Open', href: 'job.html?id=j5#followups' },
          reviewer: { text: 'Check if the 3 late buyers agreed to 30% upfront. The plan date was 30 Sep 2026.', word: 'Open', href: 'job.html?id=j5#followups' } }
  };
  PG3.jobs.forEach(function (j) { j.nextStep = NEXT[j.id] || null; });

  function jobById(id) { return PG3.jobs.filter(function (j) { return j.id === id; })[0]; }

  // Which jobs have solutions, a dashboard the editor can open, and client heads-up items.
  var j3 = jobById('j3'), j4 = jobById('j4'), j5 = jobById('j5');
  j3.solutions = ['s_cash', 's_yield'];
  j4.solutions = ['s_night', 's_dye'];
  // The dashboard editor opens j3 on the agro_exports pack, question 1 (index 0):
  // "Why did profit fall this year when we shipped more?"
  j3.dash = { i: 'agro_exports', q: 0, industry: 'Agro & food exports', maxSections: 10 };
  j3.dashEdits = [];
  // Changes Priya made to j4's dashboard before sending it for review (shown on the sign-off list).
  j4.dashEdits = [
    { who: 'Priya Raman', when: '30 Sep 2026, 16:05', text: 'Made ‘Monthly profit, dyeing unit’ the main picture.' },
    { who: 'Priya Raman', when: '30 Sep 2026, 16:12', text: 'Moved ‘Power cost by month’ up.' },
    { who: 'Priya Raman', when: '30 Sep 2026, 16:20', text: 'Renamed ‘Dye bought and used’ to ‘Dye bought, used and spoiled’.' }
  ];
  // "Also worth your attention": the client's heads-up items, after their separate check passed.
  // j3 items are the same as block 6 of the agro_exports dashboard, question 1.
  j3.radar = [
    { headline: 'Incentive claims not filed', figure: '₹14,40,000',
      why: 'This money is already earned on this year’s shipments. Unfiled claims are the easiest cash to recover.',
      proof: [{ figure: '₹14,40,000', where: 'Incentive register (Excel) · sheet FY 2025-26 · rows with no claim number' }],
      next: 'File all open claims this month and set a 30-day filing rule.' },
    { headline: 'One buyer is almost a third of sales', figure: '32.1%',
      why: 'If Gulf buyer A slows orders or payments, about a third of income is at risk at once.',
      proof: [{ figure: '₹27,74,40,000', where: 'Sales register (Excel) · sheet FY 2025-26 · pivot by buyer' }],
      next: 'Set a limit of 25% of sales per buyer and plan which buyers take the rest.' },
    { headline: 'Small suppliers paid after 45 days', figure: '₹42,60,000',
      why: 'Money owed for more than 45 days at year end to micro and small suppliers registered as manufacturers or service providers (packing, cleaning, transport) cannot be claimed as a tax expense until it is paid (Income Tax Act, section 43B(h)). Traders are not covered.',
      proof: [{ figure: '₹42,60,000', where: 'Creditors ageing report (Tally, PDF) · 31 Mar 2026 · suppliers marked MSME · page 2' }],
      next: 'Pay these suppliers, or agree written terms of 45 days or less, before the next year end.' }
  ];
  j4.radar = [
    { headline: 'One buyer gives 46% of the dyeing unit’s work', figure: '46%',
      why: 'If that buyer moves its dyeing elsewhere, the unit loses almost half its work at once.',
      proof: [{ figure: '₹19,30,000 of ₹42,00,000 job value from one buyer', where: 'Dyeing unit costs.xlsx · sheet Jobs · column F', file: 'Dyeing unit costs.xlsx',
        snip: { title: 'Dyeing unit costs.xlsx · sheet Jobs', lines: ['Buyer A    job value  ₹19,30,000', 'Buyer B    job value  ₹9,80,000', 'Others     job value  ₹12,90,000', 'Total      job value  ₹42,00,000'], hi: 0 } }],
      next: 'Plan which buyers would fill the gap, and keep any one buyer under a third of the work.' }
  ];

  // Proactive items for Home and the Job page ("Heads-up"). Each has its number,
  // a plain why, one proof item and one suggested next step. Never selling.
  // rank: lower = shown first (forecast near its limit, then plan date passed,
  // then check-ins, then re-check reminders, then new client heads-up items).
  // At most 3 on any screen (noise budget); the rest wait on their job page.
  PG3.headsUp = [
    { id: 'h1', rank: 1, kind: 'forecast_near', jobId: 'j5', isForecast: true, followupId: 'f3',
      headline: 'The overdraft may reach its ₹50 lakh limit by mid-November 2026',
      why: 'The playbook’s forecast assumed the 3 late buyers keep paying after 60 days. That point is now about 6 weeks away.',
      assumptions: ['The 3 late buyers keep paying 60 or more days after the due date (A).', 'Sales stay at the FY25 level (A).', 'No new loans or extra money from the owners (A).'],
      proof: { figure: '₹41,20,000 overdraft used on 31 Mar 2025', where: 'Bank statement FY25.pdf · page 24 · closing line', file: 'Bank statement FY25.pdf',
        snip: { title: 'Bank statement FY25.pdf · page 24', lines: ['Overdraft limit                      50,00,000.00', '31 Mar 2025  Closing balance (Dr)    41,20,000.00', 'Interest charged in March               41,200.00'], hi: 1 } },
      next: { text: 'Ask for the latest bank statement to re-check the forecast', href: 'job.html?id=j5#followups' } },
    { id: 'h2', rank: 2, kind: 'action_due', jobId: 'j5', isForecast: false, followupId: 'f2',
      headline: 'Plan date passed: “30% upfront from the 3 late buyers” was due 30 Sep 2026 (₹1.8 lakh a year at stake)',
      why: 'The late payments cost about ₹1.8 lakh a year in extra borrowing. Nobody has marked this action done.',
      proof: { figure: '₹1,80,000 a year in extra interest', where: 'Dashboard figure: Cost of late payments', kind: 'metric',
        snip: { title: 'Checked numbers · Cost of late payments', lines: ['Money held up by the 3 late buyers (average)   ₹15,00,000', 'Overdraft interest rate                        12.0%', 'Extra interest per year                        ₹1,80,000'], hi: 2 } },
      next: { text: 'Ask Meera Iyer if the buyers agreed', href: 'job.html?id=j5#followups' } },
    { id: 'h3', rank: 5, kind: 'radar', jobId: 'j4', isForecast: false, followupId: null,
      headline: 'Sample Textiles: one buyer gives 46% of the dyeing unit’s work',
      why: 'If that buyer moves its dyeing elsewhere, the unit loses almost half its work at once.',
      proof: j4.radar[0].proof[0],
      next: { text: 'Open the job to read it: it will be on the client’s dashboard', href: 'job.html?id=j4' } },
    { id: 'h4', rank: 4, kind: 'radar', jobId: 'j3', isForecast: false, followupId: null,
      headline: 'Sample Exporter: ₹14,40,000 of incentive claims not filed',
      why: 'This money is already earned on this year’s shipments. Unfiled claims are the easiest cash to recover.',
      proof: { figure: '₹14,40,000', where: 'Incentive register (Excel) · sheet FY 2025-26 · rows with no claim number', kind: 'metric',
        snip: { title: 'Incentive register (Excel) · sheet FY 2025-26', lines: ['Rows with a claim number       ₹21,60,000', 'Rows with no claim number      ₹14,40,000', 'Total incentives earned        ₹36,00,000'], hi: 1 } },
      next: { text: 'Open the job to see it with the other 2 items', href: 'job.html?id=j3' } }
  ];

  // Follow-ups after delivery: 30/60/90-day check-ins, a plan date that passed,
  // and a forecast close to its limit. j5 was delivered on 18 Sep 2026.
  PG3.followups = [
    { id: 'f2', jobId: 'j5', kind: 'action_due', title: 'Plan date passed: 30% upfront from the 3 late buyers', due: '30 Sep 2026', status: 'due',
      what: 'Did the three buyers agree to pay 30% upfront on new orders?', data: null },
    { id: 'f3', jobId: 'j5', kind: 'forecast_near', title: 'Forecast: overdraft near its ₹50 lakh limit', due: 'about 15 Nov 2026', status: 'due',
      what: 'Is borrowing on track to stay under the limit? This is a forecast, with its assumptions listed.', data: 'The latest bank statement, as PDF and Excel' },
    { id: 'f1', jobId: 'j5', kind: 'checkin', title: '30-day check-in', due: '18 Oct 2026', status: 'upcoming',
      what: 'Has money from the 3 late buyers started coming in sooner?', data: 'Sales register and bank statement for Sep–Oct 2026, as Excel and PDF' },
    { id: 'f4', jobId: 'j5', kind: 'checkin', title: '60-day check-in', due: '17 Nov 2026', status: 'upcoming',
      what: 'Re-check money stuck with buyers against the delivered numbers.', data: 'Sales register and bank statement for Oct–Nov 2026, as Excel and PDF' },
    { id: 'f5', jobId: 'j5', kind: 'checkin', title: '90-day check-in', due: '17 Dec 2026', status: 'upcoming',
      what: 'Re-check with new data: run the same checks on the new quarter.', data: 'Sales register and bank statement for Oct–Dec 2026, as Excel and PDF' }
  ];

  /* ---------- Solutions ("Making the fixes stick") ----------
     status: draft · tested · waiting_build_check · confirmed · not_now · shown  (C7 #7: no partner status)
     clientVisible: true only after a "Yes, we can build it" from Tivor engineering. */
  var KIND_HAND = 'Fix it by hand only';
  PG3.solutions = [
    { id: 's_cash', jobId: 'j3', spec: { i: 'agro_exports', key: 'sol_cash' },
      name: 'Shipment-to-cash tracker',
      problem: 'Money arrives 74 days after shipping, 29 days later than buyers agreed, and document errors hold up payment',
      kinds: ['software', 'ai_assistant', 'automation', 'connection'],
      status: 'confirmed', clientVisible: true, buildCheck: 'bc2', opportunity: 'o1',
      options: [
        { key: 'hand', label: KIND_HAND, effect: 'A Monday sheet with five dates per shipment and a checklist per buyer. No cost, but it depends on people keeping it up.' },
        { key: 'sol', label: 'Shipment-to-cash tracker', effect: 'Software and an AI assistant keep the dates and check each document set before it goes to the bank.' }
      ],
      rec: { pick: 'sol', strength: 'moderate',
        why: 'The bank returned 41 of 58 document sets last year. A sheet kept by hand cannot check every document before it leaves. Waiting another year costs about ₹57,28,000.',
        proof: [
          { figure: '41 of 58 presentations returned', where: 'Bank discrepancy advices (PDF) · FY 2025-26' },
          { figure: '₹57,28,000 cost of waiting 12 months', where: 'Worked out by code: 24 days of FY 2025-26 sales at the 9.0% packing-credit rate, plus ₹6,15,000 of fees', kind: 'metric' }
        ],
        change: 'If returned document sets drop below 1 in 10 within 3 months of using the checklist by hand.' } },
    { id: 's_yield', jobId: 'j3', spec: { i: 'agro_exports', key: 'sol_yield' },
      name: 'Lot weight tracker with weighbridge and scale connection',
      problem: '3.1% of the weight bought goes missing before shipping, against a 1.2% allowance',
      kinds: ['hardware', 'connection', 'software', 'ai_assistant'],
      status: 'confirmed', clientVisible: true, buildCheck: 'bc3', opportunity: 'o2',
      options: [
        { key: 'hand', label: KIND_HAND, effect: 'Pay on your own weighbridge weight and re-weigh 1 lot in 10. No cost, but only a sample is checked.' },
        { key: 'sol', label: 'Lot weight tracker with weighbridge and scale connection', effect: 'Scales send every weight straight to software that follows each lot, with same-day alerts.' }
      ],
      rec: { pick: 'sol', strength: 'moderate',
        why: 'Weights are written by hand at three points, and the loss is 1.9 points above the allowance. Re-weighing a sample by hand would find some of it, but not every lot every day.',
        proof: [
          { figure: '3.1% of the weight bought lost before shipping, against a 1.2% allowance', where: 'Dashboard figure: Weight lost between buying and shipping', kind: 'metric' },
          { figure: '₹1,42,12,000 cost of waiting 12 months', where: 'Worked out by code: 1.9 points above the allowance on 11,000 t bought at ₹68,000 a tonne, FY 2025-26', kind: 'metric' }
        ],
        change: 'If paying on your own weighbridge weight alone brings the loss under 1.5% within one season.' } },
    { id: 's_night', jobId: 'j4',
      name: 'Night-rate batch planner',
      problem: 'Nearly all dyeing runs on the day power rate, which is ₹3.10 a unit dearer than the night rate',
      kinds: ['software', 'ai_assistant', 'automation'],
      status: 'confirmed', clientVisible: true, buildCheck: 'bc4', opportunity: 'o3',
      options: [
        { key: 'hand', label: KIND_HAND, effect: 'Plan tomorrow’s batches each afternoon and read the meter twice a day. No cost, but habits slip.' },
        { key: 'sol', label: 'Night-rate batch planner', effect: 'Suggests the batch plan every day and sends a 7 a.m. message with last night’s power cost.' }
      ],
      rec: { pick: 'sol', strength: 'moderate',
        why: 'No batch in the log started at night, so the day-shift habit is strong. A daily plan and a morning cost message help the change stick. Waiting costs up to ₹2,58,585 a year.',
        proof: [
          { figure: '0 of 1,186 batches started between 10 pm and 6 am', where: 'Dyeing unit costs.xlsx · sheet Batches · column C', file: 'Dyeing unit costs.xlsx',
            snip: { title: 'Dyeing unit costs.xlsx · sheet Batches', lines: ['Batches in FY26                     1,186', 'Started 6 am – 10 pm                1,186', 'Started 10 pm – 6 am                    0'], hi: 2 } },
          { figure: '₹5.10 per unit, night rate', where: 'Dyeing unit costs.xlsx · sheet Power · cell D15', file: 'Dyeing unit costs.xlsx',
            snip: { title: 'Dyeing unit costs.xlsx · sheet Power', lines: ['C13  Tariff        D13  Rate/unit', 'C14  Day (6am–10pm) D14  8.20', 'C15  Night         D15  5.10'], hi: 2 } }
        ],
        change: 'If the unit runs most long batches at night for a month using the paper plan alone.' },
      story: {
        problem: 'Nearly all dyeing runs on the day power rate, which is ₹3.10 a unit dearer than the night rate',
        name: 'Night-rate batch planner',
        kinds: ['software', 'ai_assistant', 'automation'],
        why_it_keeps_happening: {
          text: 'Batches are planned each morning by hand, so they start in the day shift out of habit. Nobody sees the power cost of a batch until the monthly bill arrives.',
          proof: [{ figure: '0 of 1,186 batches started between 10 pm and 6 am', where: 'Dyeing unit costs.xlsx · sheet Batches · column C' }]
        },
        cost_of_waiting: {
          text: 'Every month the unit dyes by day, it can pay up to ₹21,549 more for power than at night.',
          figure: '₹2,58,585', tag: 'D',
          basis: 'All FY26 dyeing power (₹6,84,000) at the night rate of ₹5.10 instead of the day rate of ₹8.20'
        },
        without_software: [
          'Plan tomorrow’s batches each afternoon, and put the long ones after 10 pm.',
          'Read the power meter at 6 am and 10 pm every day and write both numbers down.',
          'Every Monday, look at last week’s day and night split.'
        ],
        what_it_does: [
          'Suggests each day’s batch plan, with the long batches on the night rate',
          'Sends the plant manager a 7 a.m. message: last night’s batches, power used and cost',
          'Flags day batches that could have waited for the night rate',
          'Reads the monthly power bill, so its totals always match the bill'
        ],
        before: 'Before: the unit finds out what power cost when the monthly bill arrives.',
        after: 'After: at 7 a.m. a message says, for example, that last night’s 6 batches ran at ₹5.10 a unit and 2 day batches could have waited.',
        projection: {
          baseline: {
            power: { label: 'Power cost, dyeing unit (FY26)', value: 684000, display: '₹6,84,000', tag: 'D' },
            day: { label: 'Day rate per unit (6 am to 10 pm)', value: 8.2, display: '₹8.20', tag: 'V' },
            night: { label: 'Night rate per unit (10 pm to 6 am)', value: 5.1, display: '₹5.10', tag: 'V' },
            now_night: { label: 'Share of dyeing power used at night now', value: 0, display: '0%', tag: 'A', source: 'Assumption (A): no batch in the log started at night, so we count none.' },
            plan_hours: { label: 'Hours a month on batch plans and power logs (your team’s estimate)', value: 48, display: '48 hours', tag: 'A' },
            save_share: { label: 'Share of those hours the planner removes', value: 50, display: '50%', tag: 'A' },
            fte_hours: { label: 'Working hours of one full-time person per month', value: 200, display: '200 hours', tag: 'A' }
          },
          levers: [
            { id: 'share', label: 'Share of dyeing power moved to the night rate', min: 40, max: 90, step: 10, default: 80, unit: '%', tag: 'A',
              source: 'Assumption (A): the plant manager’s view of how many batches can run unattended at night. The playbook’s night-shift action uses about 80%.' },
            { id: 'months', label: 'Months to go live', min: 1, max: 5, step: 1, default: 2, unit: 'months', tag: 'A',
              source: 'Tivor engineering estimate: 4–6 weeks to go live, so 1–2 months. The slider cannot go faster than the quickest build.' }
          ],
          scenarios: {
            cautious: { share: 50, months: 3 },
            expected: { share: 80, months: 2 },
            ambitious: { share: 90, months: 1 }
          },
          outputs: [
            { id: 'problem', label: 'Share of dyeing power on the cheaper night rate', before: 'b.now_night', after: 'l.share', format: 'pct1' },
            { id: 'gain', label: 'Extra profit per year (lower power bill)', formula: 'b.power*(l.share-b.now_night)/100*(b.day-b.night)/b.day', format: 'money' },
            { id: 'revenue', label: 'Revenue effect per year (none: the same work costs less)', formula: '0', format: 'money',
              note: 'Lower costs could let you quote lower for outside work, but we do not count that here.' },
            { id: 'hours', label: 'Staff hours freed per month', formula: 'b.plan_hours*b.save_share/100', format: 'hours' },
            { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
            { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
              note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
          ],
          curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
          assumptions: [
            { text: 'Share moved to the night rate: 40% to 90% of dyeing power', source: 'Assumption (A): the plant manager’s view; no outside source' },
            { text: 'Hours freed: 50% of planning and power-log hours', source: 'Assumption (A)' },
            { text: 'One full-time person works 200 hours a month', source: 'Assumption (A) for India: 6-day week' }
          ],
          note: 'Projection, not a promise. Worked out from your verified FY26 numbers and the assumptions listed. Move the sliders to test your own view.'
        },
        build: {
          status: 'confirmed', confirmed_by: 'Tivor engineering', confirmed_on: '30 Sep 2026',
          cost_low: 150000, cost_high: 250000, cost_display: '₹1,50,000–₹2,50,000 (sample estimate)',
          running_monthly: 3000, running_display: '₹3,000 a month', weeks: '4–6 weeks',
          includes: ['Daily batch plan suggestion', '7 a.m. power cost message', 'Monthly power bill check', 'Training for the plant manager'],
        },
        fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
        cta: 'Request a quote'
      } },
    { id: 's_dye', jobId: 'j4',
      name: 'Dye stock and purchase planner',
      problem: 'Dye is bought every month in lots under 500 kg at ₹410 a kg, and one ₹62,000 batch spoiled in March',
      kinds: ['software', 'ai_assistant', 'connection'],
      status: 'waiting_build_check', clientVisible: false, buildCheck: 'bc1', opportunity: null,
      waitUntil: '2 Oct 2026, 16:30',
      options: [
        { key: 'hand', label: KIND_HAND, effect: 'Order every three months from a stock sheet and use the oldest dye first. No cost, but the stock sheet must be kept daily.' },
        { key: 'sol', label: 'Dye stock and purchase planner', effect: 'Tracks every dye lot and its age, and drafts a three-month order at the bulk price for approval.' }
      ],
      rec: { pick: 'sol', strength: 'moderate',
        why: 'Every dye order last year was under 500 kg, so none got the bulk price, and one batch spoiled. Buying bigger lots only pays if someone watches the age of the stock.',
        proof: [
          { figure: '12 orders of 140 to 260 kg, 2,400 kg in all', where: 'Dyeing unit costs.xlsx · sheet Dye · column E', file: 'Dyeing unit costs.xlsx',
            snip: { title: 'Dyeing unit costs.xlsx · sheet Dye', lines: ['Orders in FY26            12', 'Smallest order        140 kg', 'Largest order         260 kg', 'Total bought        2,400 kg'], hi: 3 } },
          { figure: '₹410 per kg on monthly orders', where: 'Dyeing unit costs.pdf · page 4 · line 7', file: 'Dyeing unit costs.pdf',
            snip: { title: 'Dyeing unit costs.pdf · page 4', lines: ['Supplier price list (Sri Colour Chem)', 'Reactive dye, up to 499 kg ....... ₹410 / kg', 'Reactive dye, 500 kg and above .... ₹372 / kg'], hi: 1 } },
          { figure: '₹372 per kg for 500 kg or more', where: 'Dyeing unit costs.pdf · page 4 · line 9', file: 'Dyeing unit costs.pdf',
            snip: { title: 'Dyeing unit costs.pdf · page 4', lines: ['Supplier price list (Sri Colour Chem)', 'Reactive dye, up to 499 kg ....... ₹410 / kg', 'Reactive dye, 500 kg and above .... ₹372 / kg'], hi: 2 } }
        ],
        change: 'If the supplier gives the bulk price on a yearly contract with monthly delivery. Then the price gap closes without a planner.' },
      story: {
        problem: 'Dye is bought every month in lots under 500 kg at ₹410 a kg, and one ₹62,000 batch spoiled in March',
        name: 'Dye stock and purchase planner',
        kinds: ['software', 'ai_assistant', 'connection'],
        why_it_keeps_happening: {
          text: 'Dye is ordered each month when stock looks low, so every order is under 500 kg and misses the bulk price. Nobody tracks how old each lot is.',
          proof: [{ figure: '12 orders of 140 to 260 kg, 2,400 kg in all', where: 'Dyeing unit costs.xlsx · sheet Dye · column E' }]
        },
        cost_of_waiting: {
          text: 'Another 12 months of small orders means paying ₹38 a kg more than the bulk price on every kilo.',
          figure: '₹91,200', tag: 'D',
          basis: '2,400 kg a year at ₹410 instead of ₹372 a kg'
        },
        without_software: [
          'Order every three months, about 600 kg, to get the ₹372 price.',
          'Keep one stock sheet with the date each lot arrived, and use the oldest lot first.',
          'Check the sheet every Friday for lots older than 3 months.'
        ],
        what_it_does: [
          'Reads dye issues from your daily register, so stock is always up to date',
          'Shows the age of every lot and warns before a lot gets too old',
          'Drafts a three-month order at the bulk price, for the purchase head to approve',
          'Reads purchase bills from Tally, so bought and used always match'
        ],
        before: 'Before: dye is ordered when the shelf looks low, and a spoiled batch is found when it is opened.',
        after: 'After: on the 1st of the quarter a draft order for about 600 kg arrives for approval, and lots near their limit are flagged first.',
        projection: {
          baseline: {
            dye_kg: { label: 'Dye used per year (about 200 kg a month)', value: 2400, display: '2,400 kg', tag: 'D' },
            price_small: { label: 'Price per kg, orders under 500 kg', value: 410, display: '₹410', tag: 'V' },
            price_bulk: { label: 'Price per kg, orders of 500 kg or more', value: 372, display: '₹372', tag: 'V' },
            spoiled: { label: 'Dye thrown away in FY26 (the March batch)', value: 62000, display: '₹62,000', tag: 'A', source: 'The owner told us by phone that the March batch was spoiled. This decision is on the sign-off list.' },
            order_hours: { label: 'Hours a month on dye orders and stock counts (your team’s estimate)', value: 24, display: '24 hours', tag: 'A' },
            save_share: { label: 'Share of those hours the planner removes', value: 50, display: '50%', tag: 'A' },
            fte_hours: { label: 'Working hours of one full-time person per month', value: 200, display: '200 hours', tag: 'A' }
          },
          levers: [
            { id: 'bulk', label: 'Share of dye bought in three-month lots', min: 50, max: 100, step: 25, default: 100, unit: '%', tag: 'A',
              source: 'Your choice. Three months of use is about 600 kg, above the 500 kg price break.' },
            { id: 'spoil_cut', label: 'Cut in dye thrown away', min: 25, max: 100, step: 25, default: 50, unit: '%', tag: 'A',
              source: 'Assumption (A): oldest-first alerts. No outside source, so the range is wide.' },
            { id: 'months', label: 'Months to go live', min: 1, max: 4, step: 1, default: 1, unit: 'months', tag: 'A',
              source: 'AI draft estimate: 3–4 weeks to go live, so 1 month. Not yet confirmed by Tivor engineering.' }
          ],
          scenarios: {
            cautious: { bulk: 50, spoil_cut: 25, months: 2 },
            expected: { bulk: 100, spoil_cut: 50, months: 1 },
            ambitious: { bulk: 100, spoil_cut: 100, months: 1 }
          },
          outputs: [
            { id: 'problem', label: 'Average price paid per kg of dye', before: 'b.price_small', after: 'b.price_small - (b.price_small-b.price_bulk)*l.bulk/100', format: 'money' },
            { id: 'gain', label: 'Extra profit per year (bulk price and less dye thrown away)', formula: 'b.dye_kg*(b.price_small-b.price_bulk)*l.bulk/100 + b.spoiled*l.spoil_cut/100', format: 'money' },
            { id: 'revenue', label: 'Revenue effect per year (none: you pay less for the same dye)', formula: '0', format: 'money' },
            { id: 'hours', label: 'Staff hours freed per month', formula: 'b.order_hours*b.save_share/100', format: 'hours' },
            { id: 'people', label: '= full-time people', formula: 'o.hours/b.fte_hours', format: 'people1', note: 'Redeploy or reduce: your choice' },
            { id: 'payback', label: 'Pays for itself in', formula: 'l.months + ((build.cost_low+build.cost_high)/2 + o.gain/12)/(o.gain/12 - build.running_monthly)', format: 'months',
              note: 'Counted from the start of the build, like the chart below: nothing is gained while it is built, the first 3 months live build up slowly, and the running cost is taken off.' }
          ],
          curve: { months: 24, monthly_gain: 'o.gain/12', golive: 'l.months', build_cost: '(build.cost_low+build.cost_high)/2', running_monthly: 'build.running_monthly' },
          assumptions: [
            { text: 'Cut in dye thrown away: 25% to 100% of one spoiled batch a year', source: 'Assumption (A): no outside source' },
            { text: 'Hours freed: 50% of ordering and stock-count hours', source: 'Assumption (A)' },
            { text: 'One full-time person works 200 hours a month', source: 'Assumption (A) for India: 6-day week' },
            { text: 'Build cost and running cost are the AI’s draft estimate until Tivor engineering answers', source: 'Draft (A)' }
          ],
          note: 'Projection, not a promise. Worked out from your verified FY26 numbers and the assumptions listed. Move the sliders to test your own view.'
        },
        build: {
          status: 'waiting', confirmed_by: null, confirmed_on: null,
          cost_low: 100000, cost_high: 160000, cost_display: '₹1,00,000–₹1,60,000 (AI draft, not confirmed)',
          running_monthly: 2000, running_display: '₹2,000 a month (AI draft)', weeks: '3–4 weeks (AI draft)',
          includes: ['Dye stock and lot age list', 'Quarterly order draft for approval', 'Reads purchase bills from Tally', 'Training for the purchase head'],
        },
        fair_note: 'Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You’re free to use any provider.',
        cta: 'Request a quote'
      } }
  ];

  /* ---------- Build checks: "Can we build this?" (builder role) ----------
     The card never shows the client's name, people's names, account numbers or files.
     rec.pick / answer.key: 'yes' | 'not_now' (C7 #7: Tivor supplies and fits its own hardware; no partner answer). */
  PG3.buildChecks = [
    { id: 'bc1', solutionId: 's_dye', name: 'Dye stock and purchase planner',
      industry: 'Textiles & apparel', country: 'India', currency: 'INR',
      kinds: ['software', 'ai_assistant', 'connection'],
      asked: '1 Oct 2026, 16:30', answerBy: '2 Oct 2026, 16:30', deliveryWaiting: true,
      problem: 'A small dyeing unit buys dye every month in lots under 500 kg, so it pays ₹410 a kg instead of ₹372. One batch worth ₹62,000 spoiled in March. Nobody tracks the age of each lot or the price break.',
      scale: [
        { label: 'Dye used per year', display: '2,400 kg', tag: 'D' },
        { label: 'Dye price, under 500 kg / 500 kg and above', display: '₹410 / ₹372 a kg', tag: 'V' },
        { label: 'Dye thrown away in March', display: '₹62,000', tag: 'A' }
      ],
      whatItDoes: ['Keeps a live list of dye lots and their age', 'Warns before a lot gets too old', 'Drafts a three-month order at the bulk price', 'Matches dye bought against dye used'],
      users: [{ role: 'Purchase head', use: 'Approves the quarterly order' }, { role: 'Plant manager', use: 'Gets lot-age warnings' }],
      dataIn: [{ system: 'Excel', what: 'daily dye issue register' }, { system: 'Tally Prime', what: 'purchase bills' }, { system: 'PDF', what: 'supplier price list, once a quarter' }],
      dataOut: [{ what: 'Quarterly order draft', to: 'purchase head, for approval' }, { what: 'Weekly lot-age list', to: 'plant manager' }],
      integrations: [{ system: 'Tally Prime', direction: 'reads', method: 'file export, read only' }],
      hardware: [],
      aiParts: [{ what: 'Drafts the order and a note to the supplier', approves: 'The purchase head approves before anything is sent' }],
      notIncluded: ['Placing orders by itself', 'Paying suppliers'],
      questions: ['Can the supplier’s price list be read each quarter, or is it typed by hand?'],
      reuse: { past: ['B-021 · Spare-parts reorder planner · a machine shop (US) · Jun 2026'], parts: ['P-07 · Excel register reader (used in 5 builds)', 'P-12 · Approval message for orders (used in 3 builds)'] },
      rec: { pick: 'yes', strength: 'moderate',
        why: 'It reads two things the unit already keeps: a dye register in Excel and Tally purchase bills. We built a reorder planner of this size before, and two of its parts can be reused. No hardware is needed.',
        proof: [
          { figure: 'B-021: reorder planner, 4 weeks, ₹1,40,000', where: 'Tivor build log · B-021 · Jun 2026',
            snip: { title: 'Tivor build log · B-021', lines: ['Build     Spare-parts reorder planner', 'Client    a machine shop (US)', 'Time      4 weeks   Cost  ₹1,40,000 (at that month’s rate)', 'Status    Live since 2 Jul 2026'], hi: 2 } },
          { figure: 'P-07: Excel register reader, used in 5 builds', where: 'Tivor parts list · P-07',
            snip: { title: 'Tivor parts list · P-07', lines: ['Part      Excel register reader', 'Used in   5 builds', 'Last used Aug 2026'], hi: 1 } },
          { figure: 'P-12: approval message for orders, used in 3 builds', where: 'Tivor parts list · P-12',
            snip: { title: 'Tivor parts list · P-12', lines: ['Part      Approval message for orders', 'Used in   3 builds', 'Last used Sep 2026'], hi: 1 } }
        ],
        change: 'If the price list exists only on paper, or the unit wants orders placed without a person approving. Both make it a bigger build.' },
      draft: { weeksLow: 3, weeksHigh: 4, costLow: 100000, costHigh: 160000, running: 2000 },
      answer: null },
    { id: 'bc2', solutionId: 's_cash', name: 'Shipment-to-cash tracker',
      industry: 'Agro & food exports', country: 'India', currency: 'INR',
      kinds: ['software', 'ai_assistant', 'automation', 'connection'],
      asked: '30 Sep 2026, 18:10', answerBy: '1 Oct 2026, 18:10', deliveryWaiting: false,
      problem: 'An exporter of rice and spices waits 74 days from shipping to money received. The bank returned most document sets for errors last year, and nobody sees each shipment’s due date.',
      scale: [
        { label: 'Export sales per year', display: '₹86,40,00,000', tag: 'V' },
        { label: 'Document sets sent to the bank per year', display: '58', tag: 'V' },
        { label: 'Days from shipping to money received', display: '74 days', tag: 'D' }
      ],
      whatItDoes: ['Builds a live list of shipments with due dates', 'An AI assistant checks each document set against the letter of credit', 'Drafts buyer reminders for approval', 'Matches money received to invoices'],
      users: [{ role: 'Documents team', use: 'Fixes mismatches before documents go to the bank' }, { role: 'Owner', use: 'Approves buyer reminders' }],
      dataIn: [{ system: 'Tally Prime', what: 'invoices and receipts' }, { system: 'PDF', what: 'shipping bills and letters of credit' }, { system: 'Bank statement files', what: 'money received' }],
      dataOut: [{ what: 'Shipment list with due dates', to: 'documents team' }, { what: 'Reminder drafts', to: 'owner, for approval' }],
      integrations: [{ system: 'Tally Prime', direction: 'reads', method: 'file export, read only' }, { system: 'Bank', direction: 'reads', method: 'statement file upload' }],
      hardware: [],
      aiParts: [{ what: 'Checks documents against the letter of credit', approves: 'The documents team fixes and sends; nothing is sent by the AI' }, { what: 'Drafts buyer reminders', approves: 'The owner approves each one' }],
      notIncluded: ['Sending documents to the bank', 'Filing incentive claims'],
      questions: ['Are letters of credit received as PDF or on paper?'],
      reuse: { past: ['B-017 · Invoice-to-cash list · a distributor (India) · Apr 2026'], parts: ['P-03 · Bank statement reader (used in 8 builds)', 'P-12 · Approval message for orders (used in 3 builds)'] },
      rec: { pick: 'yes', strength: 'strong',
        why: 'Every input already exists as a file, and we built an invoice-to-cash list for a distributor this year. The document check is the new part, and it only flags; a person decides.',
        proof: [
          { figure: 'B-017: invoice-to-cash list, 9 weeks', where: 'Tivor build log · B-017 · Apr 2026',
            snip: { title: 'Tivor build log · B-017', lines: ['Build     Invoice-to-cash list', 'Client    a distributor (India)', 'Time      9 weeks', 'Status    Live since 3 Jun 2026'], hi: 2 } },
          { figure: 'P-03: bank statement reader, used in 8 builds', where: 'Tivor parts list · P-03',
            snip: { title: 'Tivor parts list · P-03', lines: ['Part      Bank statement reader', 'Used in   8 builds', 'Last used Sep 2026'], hi: 1 } }
        ],
        change: 'If letters of credit arrive only on paper, or the bank needs a direct connection we have not built before.' },
      draft: { weeksLow: 8, weeksHigh: 10, costLow: 900000, costHigh: 1400000, running: 18000 },
      answer: { key: 'yes', weeksLow: 8, weeksHigh: 10, costLow: 900000, costHigh: 1400000, running: 18000,
        weeks: '8–10 weeks', costDisplay: '₹9,00,000–₹14,00,000', runningDisplay: '₹18,000 a month',
        team: '2 developers and 1 part-time designer', risks: 'Letters of credit vary by bank; the first month needs close checking.',
        reuse: 'Bank statement reader, approval messages', reason: null, by: 'Ravi Menon', at: '1 Oct 2026, 11:05' } },
    { id: 'bc3', solutionId: 's_yield', name: 'Lot weight tracker with weighbridge and scale connection',
      industry: 'Agro & food exports', country: 'India', currency: 'INR',
      kinds: ['hardware', 'connection', 'software', 'ai_assistant'],
      asked: '30 Sep 2026, 18:10', answerBy: '1 Oct 2026, 18:10', deliveryWaiting: false,
      problem: 'An exporter loses 3.1% of the weight it buys before shipping, against a 1.2% allowance. Weights are written by hand on arrival, after cleaning and at packing.',
      scale: [
        { label: 'Bought per year', display: '11,000 tonnes', tag: 'V' },
        { label: 'Average price per tonne', display: '₹68,000', tag: 'V' },
        { label: 'Weight lost before shipping', display: '3.1%', tag: 'D' }
      ],
      whatItDoes: ['Reads weights straight from the weighbridge and platform scales', 'Follows each lot from arrival to shipping', 'Same-day alerts when a lot loses too much weight', 'Sends weights to the shipping documents'],
      users: [{ role: 'Stores team', use: 'Labels lots and weighs them' }, { role: 'Owner', use: 'Gets same-day alerts' }],
      dataIn: [{ system: 'Weighbridge display unit', what: 'arrival weights' }, { system: 'Platform scales', what: 'weights after cleaning and at packing' }, { system: 'Tally Prime', what: 'purchase bills' }],
      dataOut: [{ what: 'Lot weight history and alerts', to: 'owner and stores team' }, { what: 'Weights for shipping documents', to: 'documents team' }],
      integrations: [{ system: 'Weighbridge', direction: 'reads', method: 'data cable from the display unit' }, { system: 'Tally Prime', direction: 'reads', method: 'file export, read only' }],
      hardware: [{ kind: 'Scales and weighbridge link', what: 'Two platform scales with data ports, a link to the existing weighbridge, barcode lot labels, all supplied and fitted by Tivor' }],
      aiParts: [{ what: 'Answers questions about lots and suppliers', approves: 'Read only; it changes nothing' }],
      notIncluded: ['Replacing the weighbridge itself', 'Paying suppliers'],
      questions: ['Does the weighbridge display unit have a data port?'],
      reuse: { past: ['B-012 · Cold-store temperature log with sensors · a dairy (India) · Jan 2026'], parts: ['P-05 · Device reading service (used in 2 builds)'] },
      rec: { pick: 'yes', strength: 'moderate',
        why: 'The software is close to the cold-store log we built in January. The scales and the weighbridge link are standard parts Tivor supplies, fits and certifies; the site visit decides the weighbridge port.',
        proof: [
          { figure: 'B-012: sensor log, 11 weeks', where: 'Tivor build log · B-012 · Jan 2026',
            snip: { title: 'Tivor build log · B-012', lines: ['Build     Cold-store temperature log with sensors', 'Client    a dairy (India)', 'Time      11 weeks', 'Status    Live since 14 Apr 2026'], hi: 2 } },
          { figure: 'P-05: device reading service, used in 2 builds', where: 'Tivor parts list · P-05',
            snip: { title: 'Tivor parts list · P-05', lines: ['Part      Device reading service', 'Used in   2 builds', 'Last used Mar 2026'], hi: 1 } }
        ],
        change: 'If the weighbridge has no data port and must be replaced. That needs a much bigger budget.' },
      draft: { weeksLow: 10, weeksHigh: 12, costLow: 1600000, costHigh: 2400000, running: 25000 },
      answer: { key: 'yes', weeksLow: 10, weeksHigh: 12, costLow: 1600000, costHigh: 2400000, running: 25000,
        weeks: '10–12 weeks', costDisplay: '₹16,00,000–₹24,00,000', runningDisplay: '₹25,000 a month',
        team: '2 developers and 1 hardware lead', risks: 'Weighbridge data port must be confirmed on site before work starts.',
        reuse: 'Device reading service',
        reason: null, by: 'Ravi Menon', at: '1 Oct 2026, 12:40' } },
    { id: 'bc4', solutionId: 's_night', name: 'Night-rate batch planner',
      industry: 'Textiles & apparel', country: 'India', currency: 'INR',
      kinds: ['software', 'ai_assistant', 'automation'],
      asked: '29 Sep 2026, 17:45', answerBy: '30 Sep 2026, 17:45', deliveryWaiting: false,
      problem: 'A dyeing unit runs nearly all batches on the day power rate, ₹3.10 a unit dearer than the night rate. Batches are planned by hand each morning.',
      scale: [
        { label: 'Power cost per year, dyeing unit', display: '₹6,84,000', tag: 'D' },
        { label: 'Day / night rate per unit', display: '₹8.20 / ₹5.10', tag: 'V' },
        { label: 'Batches per year', display: '1,186', tag: 'V' }
      ],
      whatItDoes: ['Suggests the daily batch plan', 'Sends a 7 a.m. power cost message', 'Flags day batches that could wait', 'Checks totals against the monthly power bill'],
      users: [{ role: 'Plant manager', use: 'Approves the daily plan' }],
      dataIn: [{ system: 'Excel', what: 'batch log and power readings' }, { system: 'PDF', what: 'monthly power bill' }],
      dataOut: [{ what: 'Daily batch plan', to: 'plant manager' }, { what: 'Morning cost message', to: 'plant manager and owner' }],
      integrations: [],
      hardware: [],
      aiParts: [{ what: 'Suggests the batch order', approves: 'The plant manager approves the plan each day' }],
      notIncluded: ['Controlling the machines', 'Staff rotas for the night shift'],
      questions: ['Are meter readings taken by hand today?'],
      reuse: { past: ['B-019 · Shift planner · a machine shop (US) · May 2026'], parts: ['P-09 · Morning message sender (used in 4 builds)', 'P-11 · Tariff calculator (used in 2 builds)'] },
      rec: { pick: 'yes', strength: 'strong',
        why: 'It is a small planner on files the unit already keeps. We built a shift planner in May, and the morning message and tariff parts are ready to reuse.',
        proof: [
          { figure: 'B-019: shift planner, 5 weeks', where: 'Tivor build log · B-019 · May 2026',
            snip: { title: 'Tivor build log · B-019', lines: ['Build     Shift planner', 'Client    a machine shop (US)', 'Time      5 weeks', 'Status    Live since 9 Jul 2026'], hi: 2 } },
          { figure: 'P-09: morning message sender, used in 4 builds', where: 'Tivor parts list · P-09',
            snip: { title: 'Tivor parts list · P-09', lines: ['Part      Morning message sender', 'Used in   4 builds', 'Last used Sep 2026'], hi: 1 } }
        ],
        change: 'If the unit wants the planner to switch machines on and off. That needs hardware, which Tivor would supply and fit.' },
      draft: { weeksLow: 4, weeksHigh: 6, costLow: 150000, costHigh: 250000, running: 3000 },
      answer: { key: 'yes', weeksLow: 4, weeksHigh: 6, costLow: 150000, costHigh: 250000, running: 3000,
        weeks: '4–6 weeks', costDisplay: '₹1,50,000–₹2,50,000', runningDisplay: '₹3,000 a month',
        team: '1 developer and 1 part-time designer', risks: 'Night staffing is the client’s decision; the planner only suggests.',
        reuse: 'Morning message sender, tariff calculator', reason: null, by: 'Ravi Menon', at: '30 Sep 2026, 15:20' } }
  ];

  /* ---------- Opportunities (admin and builder) ----------
     A card appears at stage "proposed" when Tivor engineering answers "Yes, we can build it" (or a client clicks "Request a quote").
     stage: proposed · client_interested · building · live · closed.
     gain = extra profit per year in the Expected view, worked out by
     design/dashboards/assets/projection.js from each solution's projection
     (agro_exports, restaurants, services and textiles specs, and s_night above). */
  PG3.opportunities = [
    { id: 'o1', clientId: 'c1', jobId: 'j3', solutionId: 's_cash', name: 'Shipment-to-cash tracker',
      kinds: ['software', 'ai_assistant', 'automation', 'connection'], stage: 'proposed', gain: '₹17,89,996',
      build: '8–10 weeks · ₹9,00,000–₹14,00,000 · ₹18,000 a month', changed: '1 Oct 2026',
      next: 'Wait for sign-off. The client sees it on the dashboard after that.',
      note: { text: 'Added when Tivor engineering said yes.', by: 'Ravi Menon', at: '1 Oct 2026, 11:05' } },
    { id: 'o2', clientId: 'c1', jobId: 'j3', solutionId: 's_yield', name: 'Lot weight tracker with weighbridge and scale connection',
      kinds: ['hardware', 'connection', 'software', 'ai_assistant'], stage: 'proposed', gain: '₹39,27,000',
      build: '10–12 weeks · ₹16,00,000–₹24,00,000 · ₹25,000 a month', changed: '1 Oct 2026',
      next: 'Book the site visit to check the weighbridge data port before the client call.',
      note: { text: 'Added when Tivor engineering said yes.', by: 'Ravi Menon', at: '1 Oct 2026, 12:40' } },
    { id: 'o3', clientId: 'c4', jobId: 'j4', solutionId: 's_night', name: 'Night-rate batch planner',
      kinds: ['software', 'ai_assistant', 'automation'], stage: 'proposed', gain: '₹2,06,868',
      build: '4–6 weeks · ₹1,50,000–₹2,50,000 · ₹3,000 a month', changed: '30 Sep 2026',
      next: 'Wait for sign-off. The client sees it on the dashboard after that.',
      note: { text: 'Added when Tivor engineering said yes.', by: 'Ravi Menon', at: '30 Sep 2026, 15:20' } },
    { id: 'o4', clientId: 'c2', jobId: null, solutionId: null, name: 'Sales-led staff rota',
      kinds: ['software', 'ai_assistant', 'automation', 'connection'], stage: 'client_interested', gain: '$38,880',
      build: '6–9 weeks · $28,000–$40,000 · $600 a month', changed: '24 Sep 2026',
      next: 'Call the owner in the week of 12 Oct 2026.',
      note: { text: 'The owner asked for a call after the summer menu change.', by: 'Aswin', at: '24 Sep 2026, 12:30' } },
    { id: 'o5', clientId: 'c3', jobId: null, solutionId: null, name: 'Project hours and scope guard',
      kinds: ['software', 'ai_assistant', 'connection'], stage: 'building', gain: '$110,250',
      build: '8–10 weeks · $42,000–$58,000 · $600 a month', changed: '29 Sep 2026',
      next: 'Weekly build check-in with the client, every Monday.',
      note: { text: 'Build started. Go-live planned for 1 Dec 2026.', by: 'Ravi Menon', at: '29 Sep 2026, 09:40' } },
    { id: 'o6', clientId: 'c4', jobId: null, solutionId: null, name: 'Live sewing-line tracker',
      kinds: ['hardware', 'software', 'ai_assistant', 'automation'], stage: 'live', gain: '₹45,90,535',
      build: '10–12 weeks · ₹24,00,000–₹36,00,000 · ₹30,000 a month', changed: '15 Sep 2026',
      next: 'Review the first month of line numbers with the client on 15 Oct 2026.',
      note: { text: 'Live since 15 Sep 2026.', by: 'Aswin', at: '15 Sep 2026, 17:10' } },
    { id: 'o7', clientId: 'c3', jobId: null, solutionId: null, name: 'Billing and collections assistant',
      kinds: ['automation', 'ai_assistant', 'connection'], stage: 'closed', gain: '$12,052',
      build: '4–6 weeks · $12,000–$18,000 · $250 a month', changed: '4 Sep 2026',
      next: 'Look again when the new cash job for this client is done.',
      note: { text: 'Closed: the client chose to chase payments by hand for now.', by: 'Aswin', at: '4 Sep 2026, 15:45' } }
  ];
  PG3.oppStages = [
    { id: 'proposed', label: 'Proposed', glyph: '○' },
    { id: 'client_interested', label: 'Client interested', glyph: '◔' },
    { id: 'building', label: 'Building', glyph: '◑' },
    { id: 'live', label: 'Live', glyph: '●' },
    { id: 'closed', label: 'Closed', glyph: '✕' }
  ];

  // The builder joins the team (Tivor engineering).
  PG3.team.push({ name: 'Ravi Menon', role: 'builder', ai: { claude: 'connected', chatgpt: 'not connected' } });

  window.PG3 = PG3;
})();
