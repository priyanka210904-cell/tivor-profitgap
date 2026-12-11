// Every fixed word the dashboard shell adds to the page, in one place so the banned-word check (05 §3.2,
// development-and-testing/scripts/rules.py) can scan it. Wording follows registry/copy.yaml where a key exists there
// (projection_note, build_confirmed, fair_note, request_quote_*, redeploy_or_reduce, block7_none, projection_row_*);
// the dash_* lines are draft wording (09 §7.4 names the keys, not the words). No line holds a client figure.
// Client mode (09 §7.9): none of the registry/copy.yaml `preview_only` strings may appear here.

export const copy = {
  pageTitle: "Tivor dashboard",
  loading: "Loading your dashboard…",

  // States before the page can be drawn.
  signedOutTitle: "Please sign in",
  signedOut: "This dashboard is private. Sign in to see it.",
  signInLink: "Sign in",
  signInDev: "On this computer, sign in on the Tivor console first, then open this page again.",
  notFoundTitle: "This dashboard is not available",
  notFound: "Either it has not been published yet, or your account cannot see it. Ask the person who sent you this link.",
  noCodeTitle: "No dashboard named in this address",
  noCode: "Open the link you were sent. It looks like /j/ followed by the job code.",
  errorTitle: "We could not load this dashboard",
  error: "Try again in a minute. If it keeps happening, ask the person who sent you this link.",
  retry: "Try again",
  signInPageTitle: "Sign in to see your dashboard",
  signInPage: "Sign-in for clients opens here. Until then, the Tivor team opens dashboards after signing in on the Tivor console.",

  // Header (block H).
  periodLabel: "Period",
  allYears: "All years combined",
  partial: "(partial)",
  trustLabel: "How well checked",
  legendTitle: "What the letters mean",
  legend: { V: "Verified to your files", D: "Worked out by code from verified numbers", A: "Assumption" } as Record<string, string>,
  fingerprint: "Data fingerprint",
  playbook: "Playbook (Word / PDF)",
  playbookDocx: "Playbook (Word)",
  playbookPdf: "Playbook (PDF)",
  playbookNone: "Playbook (Word / PDF): ask the person who sent you this dashboard.",
  fixesLink: "How to make these fixes stick ↓",

  // Block titles.
  blocks: {
    solutions_panel: "What to do",
    since_last_time: "Since last time",
    question: "The question",
    key_numbers: "Key numbers",
    money_basics: "Money basics",
    evidence: "What the numbers show",
    whats_coming: "What's coming",
    radar: "Also worth your attention",
    fixes: "Making the fixes stick",
    notes: "Data notes",
  } as Record<string, string>,
  unknownBlock: "This part of the dashboard cannot be shown here.",

  // Block 1b (quarterly re-check jobs only; change request 2026-11-22). Fixed words; the rows' words come from code.
  since: {
    columns: ["Figure", "Last time", "Now", "Change", "Result"],
    notComparable: "not comparable",
    fixesTitle: "Did the fix work?",
    doneOn: "marked done on",
    projected: "Target set last time:",
    assumption: "assumption",
    measured: "Measured:",
    notMeasured: "Not measured yet",
    restated: (n: number) => `${n} figure(s) from last time changed in the new records and wait for a person to confirm them.`,
    newProblems: (n: number) => `${n} new item(s) found since the last diagnosis: see "Also worth your attention".`,
  },

  // Block 1.
  panelMissing: "The plan is not ready to show.",
  ourRecommendation: "Our recommendation",
  why: "Why",
  proof: "Proof",
  changeMind: "What would change our mind",
  against: "Against this",
  owner: "Owner",
  target: "Target and date",
  by: "By when",
  strength: { strong: "Strong case", moderate: "Moderate case", weak: "Weak case" } as Record<string, string>,
  strengthDots: { strong: "●●●", moderate: "●●○", weak: "●○○" } as Record<string, string>,
  bottomLine: "Bottom line",
  whatWentWrong: "What went wrong",
  thePlan: "The plan",
  turnaround: "Turnaround maths",
  verdict: "Verdict",
  onlyIf: "Only if",

  // Block 2.
  youAsked: "You asked:",
  chip: { proved: "Proved", disproved: "Disproved", cant_tell: "Can't tell from this data" } as Record<string, string>,

  // Blocks 3 and 4.
  notMeasurable: "Not measurable",
  notMeasurablePrefix: "Not measurable from these files: ",
  partlyPrefix: "Answered only in part from these files; to show the rest we need: ",
  notInFilesPrefix: "These files do not include: ",
  notAvailable: "Not available for this period.",
  basicsTerms: { opening: "Opening balance", money_in: "Money in", money_out: "Money out", closing: "Closing balance",
    money_in_all: "Money in (every bank line)", money_out_all: "Money out (every bank line, own transfers included)" } as Record<string, string>,
  basicsTies: "✓ Opening + money in − money out = closing, exactly before the figures are rounded for display",
  basicsBreaks: "! Opening + money in − money out does not equal closing",
  basicsMissing: "opening and closing bank balances with money in and out for the period",

  // Block 5.
  hero: "Main picture",
  findingsPeriod: "The written findings are about the main period. The numbers show the period you picked.",
  showNumbers: "Show the numbers",
  hideNumbers: "Hide the numbers",
  chartNotReady: "The chart for this section is not ready yet. The numbers behind it are listed below.",
  cannotShowModule: "This section cannot be shown here.",
  noData: "No numbers to show for this section.",
  moreRows: "more rows",

  // Block 5b.
  forecast: "Forecast",
  cantForecast: "Can't forecast from these files",
  fcWhen: "When",
  fcHowLikely: "How likely",
  fcHowBig: "How big",
  fcAssumptions: "Assumptions",
  fcActions: "Actions now",
  fcBy: "By",
  fcRecommendation: "Our recommendation",

  // Block 6.
  next: "Next step",
  who: "Who",

  // Block 7.
  fixesSub: "Why these problems keep coming back, and what would stop them. The plan above works without any of it.",
  fixesNone: "The plan above works on its own. We have no software to suggest for these problems right now.",
  tabFallback: "Main problem",
  tabNotReady: "The details for this part are not ready to show yet.",
  scenarios: { cautious: "Cautious", expected: "Expected", ambitious: "Ambitious" } as Record<string, string>,
  scenarioGroup: "Pick a case",
  projectionNote: "Projection, not a promise. Worked out from your verified numbers and the assumptions listed.",
  presetsOnly: "These three cases were worked out by Tivor. Move-the-sliders view is not available for this part.",
  outputRows: {
    problem: "The problem, before → after",
    gain: "Extra profit per year",
    revenue: "Revenue effect per year",
    cash_once: "Cash freed once",
    hours: "Staff hours freed per month",
    people: "= full-time people",
    cost_of_waiting: "What waiting costs per year",
  } as Record<string, string>,
  outputCopy: {
    cannot_compute: "Can't work this out",
    hours_unknown: "We don't know how many hours this takes today, so we haven't worked this out.",
    waiting_estimate: "Waits for Tivor engineering's estimate",
  } as Record<string, string>,
  redeploy: "Redeploy or reduce: your choice",
  assumptions: "Assumptions",
  source: "Source",
  requestQuote: "Request a quote",
  quoteFallback: "or email info@tivor.us",
  fairNote: "Tivor builds this. The plan above works without it. Software makes the fixes stick and saves staff time. You're free to use any provider.",

  // Block 8 and footer.
  notAnAudit: "These figures come from the files you sent. This is not an audit.",
  signoffLine: "This dashboard is delivered only after a person who did not prepare it signs it off. The letter beside each figure says how far that figure was checked.",
  generated: "Published",

  // Where a number came from (the drawer).
  whereTitle: "Where this number came from",
  whereClose: "Close",
  whereDefinition: "What it means",
  whereFiles: "Where it is in your files",
  whereCheck: "How we checked it",
  whereVersion: "Worked out by",
  whereMissing: "The details for this number were not published with this dashboard.",
  whereNone: "This figure is not measurable from these files, so there is nothing to open.",
  openFigure: "Open where this number came from:",

  // The page self-test banner (09 §7.2 item 4).
  selfTestBanner: "Some figures could not be checked. Ask the person who sent you this dashboard.",
} as const;
