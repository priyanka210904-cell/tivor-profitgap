// DEV MOCK LAYER — sample data only (CLAUDE.md S6). NOT USED IN PRODUCTION BUILDS.
// Loaded only when __TIVOR_MOCK__ is true (`npm run dev`, `npm run build:mock`), so the screens render
// without the server while Part G builds the real endpoints. Shapes follow 05 §5.5 and 02 §19.6.
// Names and figures are the made-up samples of development-and-testing/design/mockups-v3/assets/data3.js; figures are written as
// the server would send them (display strings), never computed here.
// Pick who you are with ?as=analyst|reviewer|admin (Priya Raman, Daniel Brooks, Aswin).

import type { ActivityRow, AiConnection, Client, FileRow, Job, Me, Question, ScopeView, ServerSees, TeamRow } from "./types";
import { DATA_TYPES } from "../copy.en";
const MOCK_SOURCES: Record<string, { id: string; kind: string; system: string; label: string | null }[]> = {};

/** A scope.get view for the mock (05 §6.4.4): agreed areas, plus the blind check's extra suggestions. */
function mockScope(names: string[], confirmed: boolean, suggested: string[] = []): ScopeView {
  const area = (name: string, i: number) => ({ id: `M${i + 1}`, name });
  return {
    jobId: "mock", status: confirmed ? "passed" : "waiting_person", ready: !confirmed, confirmed, canConfirm: !confirmed,
    problemSentence: null, agreed: names.map((n, i) => ({ ...area(n, i), ticked: true })),
    differences: suggested.map((n, i) => ({ ...area(n, names.length + i), proposedBy: "blind check", reason: "What the files show." })),
    others: [], maxAdd: "3", confirmedAreas: confirmed ? names.map(area) : [], message: "",
  };
}


type Raw = { status: number; body: unknown };

const AS = (() => {
  try { return new URLSearchParams(location.search).get("as") ?? "admin"; } catch { return "admin"; }
})();
const PEOPLE = {
  admin: { id: "u1", name: "Aswin" },
  analyst: { id: "u2", name: "Priya Raman" },
  reviewer: { id: "u3", name: "Daniel Brooks" },
  meera: { id: "u4", name: "Meera Iyer" },
};
const ME_P = AS === "analyst" ? PEOPLE.analyst : AS === "reviewer" ? PEOPLE.reviewer : PEOPLE.admin;
const ME: Me = {
  id: ME_P.id, name: ME_P.name,
  roles: AS === "analyst" ? ["analyst"] : AS === "reviewer" ? ["reviewer"] : ["admin", "analyst"],
  viewAs: AS === "analyst" ? "analyst" : AS === "reviewer" ? "reviewer" : "admin",
  ai: {
    claude: { status: "connected", plan: "business_verified", attested: true, lastSeen: "2026-10-15T09:12:00Z" },
    chatgpt: { status: "not_connected", plan: "unverified", attested: false, lastSeen: null },
  },
  canStartJobs: AS !== "reviewer",
};

const CLIENTS: Client[] = [
  { id: "c1", name: "Sample Exporter Pvt Ltd", country: "India", industryGroup: "Consumer", isSynthetic: true },
  { id: "c2", name: "Harbor & Pine Provisions LLC", country: "United States", industryGroup: "Consumer", isSynthetic: true },
  { id: "c3", name: "Copperleaf Sample Studio", country: "United States", industryGroup: "Technology, Media & Telecom", isSynthetic: true },
  { id: "c4", name: "Sample Textiles Pvt Ltd", country: "India", industryGroup: "Advanced Industries", isSynthetic: true },
];

const T = true, F = false, N = null;
const ck = (vals: (boolean | null)[]) => vals.map((value, i) => ({
  value, why: value === null && i === 2 ? "Only one version sent, so there was nothing to compare. Send a second version to make it fully checked." : "",
}));
const cov = (checked: string, total: string, text: string) => ({ checked, total, mode: checked === total ? "all_small_file" : "standard", text, differences: "0", expanding: false });

function file(id: string, name: string, kind: string, dataType: 1 | 2 | 3 | 4 | 5, versions: 1 | 2, status: FileRow["status"], note: string, checks: (boolean | null)[], coverage: FileRow["coverage"]): FileRow {
  return { id, name, kind, dataType, versions, status, note, checks: ck(checks), coverage, doc_read_directly: name.toLowerCase().endsWith(".doc") };
}

const base = {
  filesComplete: true, clockStarted: true, missingMonths: [] as string[], assumptions: [] as string[],
  canSignOff: false, signOffBlockedReason: null, checkEveryNumber: false, canChangeCheckEveryNumber: false,
  coverageSummary: null, headsUp: [], approved: null, aiName: "Claude",
};

const JOBS: Job[] = [
  {
    ...base, id: "j1", code: "J-2026-0141", clientId: "c3", clientName: "Copperleaf Sample Studio",
    problem: "Sales are up but there is less cash in the bank. Why?",
    owner: PEOPLE.admin, reviewer: PEOPLE.reviewer, stage: 1,
    stageNote: "We're reading your files and checking that the numbers add up.", etaMin: "40", aiWaiting: false,
    trust: null, started: "2026-10-01T10:42:00Z", canChangeCheckEveryNumber: true,
    needs: [],
    files: [
      file("f11", "Bank statement Apr-Sep.pdf", "PDF", 4, 2, "ok", "Read and double-checked ✓", [T, T, T, N], cov("1987", "1987", "AI checked 1,987 of 1,987 numbers against the original pages. No differences.")),
      file("f12", "Bank statement Apr-Sep.xlsx", "Excel", 3, 2, "ok", "Read and double-checked ✓", [T, T, T, N], cov("1987", "1987", "AI checked 1,987 of 1,987 numbers against the original cells. No differences.")),
      file("f13", "Invoices 2026.csv", "CSV", 3, 1, "reading", "Still reading…", [T, N, N, N], null),
    ],
    problems: [], scope: mockScope(["Where the cash went", "Late payments from buyers"], false, ["Loans and interest"]),
    delivered: null, summary: null,
    nextStep: { text: "check what we'll look at (1 minute)", href: "/jobs/j1#scope" },
    coverageSummary: "AI checked 3,974 of 3,974 numbers across 2 files against the original pages. No differences.",
    version: "v7",
  },
  {
    ...base, id: "j2", code: "J-2026-0138", clientId: "c2", clientName: "Harbor & Pine Provisions LLC",
    problem: "Food costs feel too high this year. Where is the money going?",
    owner: PEOPLE.admin, reviewer: PEOPLE.reviewer, stage: 1,
    stageNote: "Two payment dates were read differently. We're re-reading those pages to settle it.", etaMin: "25", aiWaiting: false,
    trust: "look", started: "2026-09-29T09:05:00Z", canChangeCheckEveryNumber: true,
    needs: [
      { type: "files", text: "Send the same records as Excel too (or PDF): it lets us double-check every line. File: Supplier bills FY26.pdf", href: "/jobs/j2#files" },
      { type: "digital", text: "Can't read scans yet: please also send a digital version of Old receipts (photo).jpg.", href: "/jobs/j2#files" },
    ],
    files: [
      file("f21", "Bank statement FY26.pdf", "PDF", 4, 2, "look", "Needs a look: 2 dates differ", [T, F, T, T], cov("4212", "4212", "AI found a difference in Payment 9. We're checking every line of that column.")),
      file("f22", "Bank statement FY26.xlsx", "Excel", 3, 2, "ok", "Read and double-checked ✓", [T, T, T, T], cov("4212", "4212", "AI checked 4,212 of 4,212 numbers against the original cells. No differences.")),
      file("f23", "Supplier bills FY26.pdf", "PDF", 4, 1, "ok", "Read and checked ✓ (only one version sent)", [T, T, N, T], cov("2410", "48000", "AI checked 2,410 of 48,000 numbers (all totals, 95% of the money, boundaries and a 919-row random sample). No differences.")),
      file("f24", "Old receipts (photo).jpg", "Photo", 5, 1, "cannot", "Can't read scans yet: please also send a digital version", [N, N, N, N], null),
      file("f25", "Purchase notes 2019.doc", "Word", 4, 1, "reading", "Still reading…", [N, N, N, N], null),
    ],
    problems: [
      "Payment 9 date: one reading said 10 Apr, the other said 11 Apr. We're re-reading the page to settle it. Nobody picks a side.",
      "Payment 23 date: one reading said 2 Jul, the other said 7 Jul. Same as above: we re-read the page, then decide.",
    ],
    scope: mockScope(["Costs that grew faster than sales", "Prices and discounts"], true),
    delivered: null, summary: null, nextStep: { text: "send the Excel copy of Supplier bills FY26.pdf", href: "/jobs/j2#files" },
    version: "v12",
  },
  {
    ...base, id: "j3", code: "J-2026-0136", clientId: "c1", clientName: "Sample Exporter Pvt Ltd",
    problem: "Profit dropped last year even though export orders grew. Why?",
    owner: PEOPLE.admin, reviewer: PEOPLE.analyst, stage: 3,
    stageNote: "Your files are checked. We have 3 quick questions before we can finish the analysis.", etaMin: null, aiWaiting: false,
    trust: "single", started: "2026-09-27T11:30:00Z",
    needs: [{ type: "questions", text: "Answer 3 quick questions about payments we could not place.", href: "/jobs/j3/questions" }],
    files: [
      file("f31", "Tally day book FY25.xml", "XML", 3, 1, "ok", "Read and checked ✓ (only one version sent)", [T, T, N, T], cov("3120", "31400", "AI checked 3,120 of 31,400 numbers (all totals, 95% of the money, boundaries and a 919-row random sample). No differences.")),
      file("f32", "Bank statement FY25.pdf", "PDF", 4, 1, "ok", "Read and checked ✓ (only one version sent)", [T, T, N, T], cov("2906", "2906", "AI checked 2,906 of 2,906 numbers against the original pages. No differences.")),
      file("f33", "Public table IRS SOI 2025.xlsx", "XLSX", 4, 1, "ok", "Read and checked ✓ (only one version sent)", [T, T, N, T], cov("2906", "2906", "AI checked 2,906 of 2,906 numbers against the original pages. No differences.")),
    ],
    problems: ["Only one version of each file was sent, so we could not compare a PDF against an Excel copy. Everything else checked out."],
    scope: mockScope(["Where the cash went"], true),
    delivered: null, summary: null, nextStep: { text: "answer 3 questions (about 5 min)", href: "/jobs/j3/questions" },
    version: "v21",
  },
  {
    ...base, id: "j4", code: "J-2026-0131", clientId: "c4", clientName: "Sample Textiles Pvt Ltd",
    problem: "Is the new dyeing unit making or losing money?",
    owner: PEOPLE.analyst, reviewer: PEOPLE.admin, stage: 4,
    stageNote: "The analysis is ready. It needs your approval before the client gets it.", etaMin: null, aiWaiting: false,
    trust: "full", started: "2026-09-22T08:15:00Z", canSignOff: AS === "admin",
    needs: AS === "admin" ? [{ type: "signoff", text: "Review and approve this job so it can be delivered.", href: "/jobs/j4/signoff" }] : [],
    files: [
      file("f41", "Bank statement FY26.pdf", "PDF", 4, 2, "ok", "Read and double-checked ✓", [T, T, T, T], cov("5102", "5102", "AI checked 5,102 of 5,102 numbers against the original pages. No differences.")),
      file("f42", "Bank statement FY26.xlsx", "Excel", 3, 2, "ok", "Read and double-checked ✓", [T, T, T, T], cov("5102", "5102", "AI checked 5,102 of 5,102 numbers against the original cells. No differences.")),
    ],
    problems: [], scope: mockScope(["Costs that grew faster than sales"], true),
    delivered: null,
    summary: [
      "The dyeing unit lost about ₹4.2 lakh over the year, mostly from power and dye costs.",
      "It made money in only 3 of 12 months, all during the busy festival season.",
      "Running it at night on the cheaper power rate could close about half the gap.",
    ],
    nextStep: AS === "admin" ? { text: "review and sign off (about 15 min)", href: "/jobs/j4/signoff" } : null,
    version: "v33",
  },
  {
    ...base, id: "j5", code: "J-2026-0120", clientId: "c1", clientName: "Sample Exporter Pvt Ltd",
    problem: "Which buyers pay late, and what does it cost us?",
    owner: PEOPLE.meera, reviewer: PEOPLE.admin, stage: 4,
    stageNote: "Delivered on 18 Sep 2026. The dashboard and playbook are ready.", etaMin: null, aiWaiting: false,
    trust: "full", started: "2026-09-10T10:00:00Z",
    needs: [],
    files: [
      file("f51", "Sales register FY25.xlsx", "Excel", 3, 2, "ok", "Read and double-checked ✓", [T, T, T, T], cov("960", "960", "AI checked 960 of 960 numbers against the original cells. No differences.")),
      file("f52", "Sales register FY25.pdf", "PDF", 4, 2, "ok", "Read and double-checked ✓", [T, T, T, T], cov("960", "960", "AI checked 960 of 960 numbers against the original pages. No differences.")),
    ],
    problems: [], scope: mockScope(["Late payments from buyers"], true),
    delivered: { dashboardUrl: "#dashboard", playbookDocxUrl: "#playbook-docx", playbookPdfUrl: "#playbook-pdf", lockedCheckedAt: "2026-09-18T16:47:00Z", emailDraftUrl: "#email-draft" },
    summary: null, nextStep: { text: "30-day check-in on 18 Oct 2026", href: "/jobs/j5" },
    version: "v40",
  },
];

const STAGE_NAMES = ["Intake and scope", "Read, verify and lock", "Build financial model", "Diagnose and produce", "Review and publish"];
const TRUST_WORDS: Record<string, [string, string]> = {
  full: ["Fully checked: two sources agree", "Two versions of the same records were read separately and every number matches."],
  single: ["Checked: one source", "The numbers add up and two separate readings agree, but we only had one version of the records. Send a second version to make it fully checked."],
  look: ["Needs a look", "Something didn't match. We're settling it before anything is delivered."],
  unverified: ["Couldn't verify", "We could not confirm these numbers. Treat them as unchecked."],
  none: ["Not checked yet", "We are still checking. No numbers are confirmed yet."],
};
const CHECK_TITLES = ["Totals add up", "Read twice, separately, and both readings agree", "Both versions match", "A separate check, done a different way, found no problems"];
const stagesOf = (n: number) => STAGE_NAMES.map((name, index) => ({ index, name, state: index < n ? "done" : index === n ? "current" : "not_started" }));
const trustOf = (t: string | null) => { const [label, why] = TRUST_WORDS[t ?? "none"]; return { trust: t, trustLabel: label, trustWhy: why }; };

/** "What we need from you" as G builds it: one-version files → type "files" with fileName/askFor; scans → "digital". */
function gNeeds(j: Job): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  if (j.owner.id === ME.id && j.stage < 4) {
    for (const f of j.files) {
      if (f.dataType === 5) out.push({ type: "digital", text: `Can't read scans yet: please also send a digital version of ${f.name}.`, href: `/jobs/${j.id}#files`, fileName: f.name, askFor: "digital" });
      else if (f.versions === 1) out.push({ type: "files", text: "Send the same records as Excel too (or PDF): it lets us double-check every line.", href: `/jobs/${j.id}#files`, fileName: f.name, askFor: f.kind === "Excel" || f.kind === "CSV" ? "PDF" : "Excel" });
    }
    for (const n of j.needs) if (n.type === "questions" || n.type === "scope") out.push({ ...n, fileName: null, askFor: null });
  }
  if (j.reviewer?.id === ME.id && j.stage === 4 && !j.delivered) out.push({ type: "signoff", text: "Review and approve this job so it can be delivered.", href: `/jobs/${j.id}/signoff`, fileName: null, askFor: null });
  return out;
}

function gStatusLine(j: Job): string {
  if (j.delivered) return "Delivered. Ready to open.";
  if (j.stage === 4 && !j.delivered) return j.reviewer?.id === ME.id ? "Waiting for you to approve" : `Waiting for ${j.reviewer?.name ?? ""} to approve`;
  if (j.stage === 3 && j.needs.some((n) => n.type === "questions")) return j.owner.id === ME.id ? "Waiting for your answers" : `Waiting for answers from ${j.owner.name}`;
  return `${STAGE_NAMES[j.stage]}…${j.etaMin ? ` about ${j.etaMin} min left` : ""}`;
}

/** A home job card in G's shape (home.get.response.json). */
function gCard(j: Job, all: boolean): Record<string, unknown> {
  return {
    id: j.id, code: j.code, clientId: j.clientId, clientName: j.clientName, problem: j.problem,
    stage: j.stage, stageName: STAGE_NAMES[j.stage], stages: stagesOf(j.stage), statusLine: gStatusLine(j),
    myPart: j.owner.id === ME.id ? "owner" : j.reviewer?.id === ME.id ? "reviewer" : null,
    started: j.started, nextStep: j.nextStep, href: `/jobs/${j.id}`, ...trustOf(j.trust),
    ...(all ? { runBy: j.owner.name, reviewedBy: j.reviewer?.name ?? null } : {}),
  };
}

/** GET /api/jobs/{id} in G's shape (jobs.get.response.json): numbers as strings, no `viewer`. */
function gJob(j: Job): Record<string, unknown> {
  return {
    id: j.id, code: j.code, clientId: j.clientId, clientName: j.clientName, problem: j.problem,
    status: ["files_waiting", "checking", "analysing", "in_review", "delivered"][j.stage],
    owner: j.owner, reviewer: j.reviewer, stage: j.stage, stageName: STAGE_NAMES[j.stage], stages: stagesOf(j.stage),
    stageNote: j.stageNote, etaMin: j.etaMin == null ? null : String(j.etaMin), aiWaiting: j.aiWaiting, ai: "claude", crossVendor: false,
    filesComplete: j.filesComplete, clockStarted: j.clockStarted,
    canSayFilesComplete: j.owner.id === ME.id && j.files.length > 0 && !j.filesComplete,
    missingMonths: j.missingMonths, ...trustOf(j.trust), started: j.started, needs: gNeeds(j),
    files: j.files.map((f) => ({
      id: f.id, name: f.name, kind: f.kind, dataType: String(f.dataType), docReadDirectly: !!f.doc_read_directly,
      versions: String(f.versions), status: f.status, note: f.note,
      checks: f.checks.map((c, i) => ({ title: CHECK_TITLES[i], value: c.value, why: c.why || "Not done yet.", pending: c.value == null && !c.why })),
      coverage: f.coverage, trust: f.status === "cannot" ? "Not checked yet" : f.versions === 2 ? "Fully checked: two sources agree" : "Checked: one source",
    })),
    problems: j.problems, scope: j.scope, delivered: j.delivered, summary: j.summary ?? [], assumptions: j.assumptions,
    canSignOff: j.stage === 4 && !j.delivered && j.owner.id !== ME.id && (ME.roles.includes("reviewer") || ME.roles.includes("admin")),
    signOffBlockedReason: j.owner.id === ME.id ? "Someone else must approve this job. You ran it." : null,
    checkEveryNumber: j.checkEveryNumber, canChangeCheckEveryNumber: j.canChangeCheckEveryNumber,
    coverageSummary: j.coverageSummary, nextStep: j.nextStep, headsUp: [], radar: [], solutions: [], dashboardEdit: null, followups: [],
    version: j.version,
  };
}

function gClient(c: Client): Record<string, unknown> {
  const india = c.country === "India";
  return {
    id: c.id, code: `C-${c.id}`, name: c.name, country: india ? "IN" : "US", industryGroup: c.industryGroup ?? "", whatTheyDo: "",
    currency: india ? "INR" : "USD", yearStartsMonth: india ? "4" : "1",
    locale: { decimal: ".", grouping: india ? "2-2-3" : "3-3", dateOrder: india ? "DMY" : "MDY" }, isSynthetic: true, legalHold: false,
  };
}

const HEADS_UP = [{
  id: "hu1", kind: "checkin", headline: "30-day check-in for Sample Exporter Pvt Ltd: 3 buyers still pay 60+ days late.",
  why: "The plan said to ask them for 30% upfront from October.", isForecast: false,
  proof: { display: "₹18,40,000", source: "Sales register FY25.xlsx · sheet Ageing, cell F22", open: "/api/recommendations/rec_hu1/evidence/1/open" },
  next: { text: "Open the check-in", href: "/jobs/j5" }, jobId: "j5", clientName: "Sample Exporter Pvt Ltd", followupId: "fu1",
}];

const LOOKS = [
  { glyph: "!", title: "Assumption", why: "We assumed the shared electricity bill is split 60/40 between the old and new unit, because no meter readings were sent.", rec: { text: "approve as is", strength: "moderate" } },
  { glyph: "!", title: "Chose differently from our recommendation", why: "The ₹62,000 of dye bought in March: we recommended 'Still in stock'; Priya chose 'Used up': 'The owner told us on the phone that the March batch was spoiled.'", rec: { text: "approve as is", strength: "weak" } },
  { glyph: "✓", title: "Bank statement FY26.pdf", why: "AI checked 5,102 of 5,102 numbers against the original pages. No differences." },
];

/** GET /api/sources, as G sends it (sources.catalog.response.json), built from the same fixed texts. */
const SOURCES = DATA_TYPES.map((t, i) => ({
  key: ["direct", "bankfeed", "export", "document", "scan"][i], n: t.n, title: t.name, exactInputs: t.inputs,
  extensions: [], readable: i !== 4, status: "", short: t.short, why: t.why,
}));

let uploadN = 0;

const QUESTIONS: Question[] = [
  {
    id: "q1", kind: "question", text: "Is this ₹36,000 paid to R. Kumar a salary or a raw-material purchase?",
    why: "We couldn't tell from the files alone. Your answer changes the numbers, so we'd rather ask than guess.",
    options: [
      { key: "A", label: "Salary", effect: "It counts as staff cost. Raw-material cost goes down by ₹36,000." },
      { key: "B", label: "Raw-material purchase", effect: "It stays in raw-material cost. Staff cost doesn't change." },
    ],
    recommendation: {
      option: "A", strength: "strong",
      why: "The same amount is paid to this person at the start of every month, like every other salary in the file.",
      proof: [
        { display: "₹36,000", source: "Bank statement FY25.pdf · page 4, line 12", open: "/api/recommendations/rec_q1/evidence/1/open" },
        { display: "₹36,000", source: "Bank statement FY25.pdf · page 7, line 3", open: "/api/recommendations/rec_q1/evidence/2/open" },
      ],
      changeMind: "An invoice from R. Kumar for goods.",
    },
    canSkip: true, answer: null, disagreeReason: null,
  },
  {
    id: "q2", kind: "sorting", text: "₹2,40,000 to Green Leaf Traders: which group does it belong to?",
    why: "It's a large payment and the bank line doesn't say what it was for.",
    options: [
      { key: "A", label: "Raw materials", effect: "Raw-material cost goes up by ₹2,40,000." },
      { key: "B", label: "Packing and freight", effect: "Packing and freight cost goes up by ₹2,40,000." },
    ],
    recommendation: null, canSkip: true, answer: null, disagreeReason: null,
  },
  {
    id: "q3", kind: "decision", text: "Bank statement FY26.pdf: two dates still disagree.",
    why: "We tried 3 times and the two readings still differ on 2 dates. A person decides what happens next.",
    options: [
      { key: "A", label: "Try reading it again", effect: "One more try. The job waits for it." },
      { key: "B", label: "Leave this file out", effect: "Its numbers are not used. The Excel copy covers the same months." },
      { key: "C", label: "Deliver with these numbers marked 'Couldn't verify'", effect: "Figures that need this file show \"—\" with the reason." },
    ],
    recommendation: {
      option: "B", strength: "strong",
      why: "The Excel copy holds the same months and every number in it was checked. Leaving the PDF out loses nothing.",
      proof: [{ display: "12 payments, ₹4,18,563", source: "Bank statement FY26.xlsx · sheet Apr, rows 4–15", open: "/api/recommendations/rec_q3/evidence/1/open" }],
      changeMind: "If the PDF holds months the Excel copy doesn't.",
    },
    canSkip: false, answer: null, disagreeReason: null, escalationId: "esc_1",
  },
];

const PLAYBOOK_FIGURES = [
  { code: "{{m:revenue_invoiced@FY2025}}", label: "Sales invoiced, FY 2025", text: "₹48,12,300" },
  { code: "{{m:revenue_invoiced@FY2024}}", label: "Sales invoiced, FY 2024", text: "₹43,90,150" },
  { code: "{{m:days_receivable@FY2025}}", label: "Days to get paid, FY 2025", text: "58 days" },
  { code: "{{m:closing_cash@FY2025}}", label: "Cash in the bank at year end, FY 2025", text: "₹2,12,640" },
];
const playbookSection = (section_id: string, title: string, text: string, problems: string[] = []) => ({
  section_id, title, needs_edit: problems.length > 0, problems, markdown_with_placeholders: text, claims: [], edited_by_person: false,
  prints: Object.fromEntries(PLAYBOOK_FIGURES.filter((f) => text.includes(f.code)).map((f) => [f.code, f.text])),
});
const PLAYBOOK_SECTIONS = [
  playbookSection("s1", "1. Executive summary and action plan", "Cash is short because customers pay late."),
  playbookSection("s2", "2. Diagnosis", "Sales grew strongly, from {{m:revenue_invoiced@FY2024}} to {{m:revenue_invoiced@FY2025}}.\n\nCustomers now take {{m:days_receivable@FY2025}} to pay, so the extra sales have not reached the bank: cash at year end was {{m:closing_cash@FY2025}}.",
    ["It says sales “grew strongly”, but no figure next to it shows that."]),
  playbookSection("s5", "5. Fix 3 — Money: debt, cash and collections", "Ask the slowest customers to pay on the agreed date, starting this week.", ["The second action has no figure that supports it."]),
  playbookSection("panel", "Solution panel", "Collect what customers owe first."),
];

const ACTIVITY: ActivityRow[] = [
  { id: "a1", at: "2026-10-15T09:40:00Z", who: "Priya Raman", text: "Priya Raman: Tried to approve her own job for Sample Textiles Pvt Ltd. Not allowed: someone else must approve a job you ran.", outcome: "refused", channel: "web" },
  { id: "a2", at: "2026-10-15T09:12:00Z", who: "Aswin", text: "Aswin: Started a job for Copperleaf Sample Studio.", outcome: "ok", channel: "web" },
  { id: "a3", at: "2026-10-14T16:05:00Z", who: "Daniel Brooks", text: "Daniel Brooks: Answered 2 questions for Sample Exporter Pvt Ltd. (in Claude)", outcome: "ok", channel: "claude" },
];

const conn = (id: string, vendor: "claude" | "chatgpt", plan: string, verifiedBy: string | null, org = false): AiConnection => ({
  id, vendor, app: vendor === "claude" ? "Claude Code" : "ChatGPT Business workspace", orgConnector: org, planDeclared: plan,
  planTag: org || (verifiedBy && plan !== "personal_test_only") ? "business_verified" : plan === "personal_test_only" ? "unverified" : "business_declared",
  verified: org || !!verifiedBy, verifiedBy, verifiedAt: verifiedBy ? "2026-10-02T10:00:00Z" : null, attested: true,
  status: "connected", firstSeen: "2026-10-01T09:00:00Z", lastSeen: "2026-10-15T09:12:00Z",
});
const TEAM: TeamRow[] = [
  { id: "u1", name: "Aswin", roles: ["admin"], status: "active", budgetHours: "40.0", usedHours: "22.0", jobsThisMonth: "6", lastActive: "2026-10-15T09:12:00Z", connections: [conn("k1", "claude", "claude_team", "Aswin")] },
  { id: "u2", name: "Priya Raman", roles: ["analyst"], status: "active", budgetHours: "40.0", usedHours: "18.0", jobsThisMonth: "4", lastActive: "2026-10-15T09:40:00Z", connections: [conn("k2", "claude", "claude_team", null)] },
  { id: "u3", name: "Daniel Brooks", roles: ["reviewer"], status: "active", budgetHours: "40.0", usedHours: "3.0", jobsThisMonth: "0", lastActive: "2026-10-14T16:05:00Z", connections: [conn("k3", "chatgpt", "chatgpt_business", null, true)] },
  { id: "u5", name: "Ravi Menon", roles: ["builder"], status: "active", budgetHours: "40.0", usedHours: "0.0", jobsThisMonth: "0", lastActive: null, connections: [] },
];
const SEES: ServerSees = {
  who: { id: ME.id, name: ME.name, email: "sample.person@example.test", roles: ME.roles },
  vendor: "claude", app: "Claude Code", planTag: "business_verified", canWorkOnRealClients: true,
  lastSeen: "2026-10-15T09:12:00Z", openSessions: "1", liveAiWork: "1",
  presence: { present: true, lastSignalAt: "2026-10-15T09:40:00Z", insideWorkingHours: true, windowMinutes: "15" },
};
const MCP_URL = "https://mcp.tivor.example/mcp";

/** Rule values as G stores them (registry/settings.yaml keys and values; numbers as strings). */
const RULES: Record<string, unknown> = {
  single_source_policy: "continue_marked", check_every_number_default: false,
  verification_coverage: { full_check_max_records: "1000", money_share: "0.95", boundaries: true, sample_confidence: "0.99", sample_max_error_rate: "0.005", sample_size: "919", on_sample_failure: "expand_rule_or_column" },
  unverified_policy: "deliver_with_warning", retry_limit: { default: "3", write: "2" }, questions_timeout_minutes: "30",
  approver_rule: "any_eligible", person_rule: "prefer", client_visibility: "all_team", cross_vendor_upgrade: "off",
  ask_two_formats: true, named_individuals: "group_unless_approved", signoff_tick_required: true, reviewers_can_start_jobs: false,
  after_interest_headline: "cash", build_check_wait_hours: "24", radar_enabled: true, radar_max_items: "3",
  quote_request_to: "info@tivor.us",
};

/* ---------------------------------------------------------------- step 10b sample data (synthetic) */
type BcRow = { buildCheckId: string; name: string; industry: string; country: string; clientCode: string; kinds: string[]; kindsText: string;
  hardware: boolean; status: string; statusText: string; askedAt: string; answerBy: string | null; hoursLeft: string | null;
  answer: string | null; answerText: string | null; answeredAt: string | null };
const BUILD_CHECKS: BcRow[] = [
  { buildCheckId: "bc1", name: "Kitchen cost tracker", industry: "Restaurants & food service", country: "United States", clientCode: "C-1042",
    kinds: ["software"], kindsText: "Software", hardware: false, status: "waiting", statusText: "Waiting for an answer",
    askedAt: "2026-10-15T08:00:00Z", answerBy: "2026-10-16T08:00:00Z", hoursLeft: "21", answer: null, answerText: null, answeredAt: null },
  { buildCheckId: "bc2", name: "Collections assistant", industry: "Professional services & agencies", country: "United States", clientCode: "C-1043",
    kinds: ["ai_assistant", "automation"], kindsText: "AI assistant · Automation", hardware: false, status: "answered", statusText: "Answered",
    askedAt: "2026-10-12T08:00:00Z", answerBy: null, hoursLeft: null, answer: "yes", answerText: "Yes, we can build it", answeredAt: "2026-10-12T15:00:00Z" },
];
const bcCard = (r: BcRow) => ({
  ...r,
  problem: "Food costs rose faster than sales, and nobody sees the change until the month is closed.",
  scale: [{ label: "Sales per year", display: "$4.9M", tag: "V" }, { label: "Locations", display: "3", tag: "V" }],
  whatItDoes: ["Reads supplier invoices every day", "Shows food cost per dish each morning", "Flags price rises above the agreed price"],
  users: [{ role: "Head chef", use: "Checks the morning list" }], dataIn: [{ system: "Their accounting software", what: "Supplier invoices" }],
  dataOut: [{ what: "A morning list", to: "Head chef" }], integrations: [{ system: "Their accounting software", direction: "reads from it", method: "a direct connection", note: "" }],
  hardware: [], aiParts: [{ what: "Reads each invoice line", personApproves: "The head chef approves new prices" }],
  outOfScope: ["Changing suppliers"], questions: ["Can we read their invoices every day?"],
  reuse: { pastBuilds: [], components: [], noneFound: true },
  suggestedBuildTime: { low: "6", high: "10", text: "Suggested: 6–10 weeks (from the Kitchen cost tracker effort band). A suggestion: confirm or change it.", basis: { patternId: "kitchen_cost_tracker", similarBuilds: "0" } },
  typicalEffort: { text: "Typical for this kind of fix: $24,000–$36,000 to build, $600 a month to run. A starting point, not a quote.", currency: "USD" },
  answerOptions: [{ key: "yes", label: "Yes, we can build it", help: "We build it, and supply and fit any hardware ourselves." },
    { key: "not_now", label: "Not now", help: "We can't take this on now. It won't be shown to the client." }],
  recommendation: { optionKey: "yes", label: "Yes, we can build it", strength: "weak", why: "It fits a fix we know how to build and needs no new hardware.",
    proof: [{ kind: "pattern", display: "Kitchen cost tracker", source: "Our list of fixes we know how to build" }], counterEvidence: "No similar past build was found.",
    wouldChangeIf: "If their invoices can't be read every day." },
  estimateRules: { currency: "USD", weeksMax: "104", costMax: "1000000" },
  answer: r.answer === "yes" ? { answer: "yes", label: "Yes, we can build it", reason: null, by: "Ravi Menon", at: r.answeredAt, via: "web", followed: true, recommended: "yes",
    weeks: "6–8 weeks", cost: "$18,000–$26,000", running: "$400 a month", team: "One developer and one part-time designer", risks: "Their invoice export may change", reuse: "Nothing yet",
    estimate: { weeksLow: "6", weeksHigh: "8", costLow: "18000", costHigh: "26000", runningMonthly: "400", currency: "USD" } } : null,
  canChange: true,
});
type OppRow = { opportunityId: string; buildCheckId: string; name: string; clientCode: string; clientName: string; industry: string; country: string;
  kinds: string[]; kindsText: string; stage: string; stageText: string; projected: { label: string; display: string; note: string };
  estimate: { weeks: string; cost: string; running: string } | null; note: { text: string; by: string; at: string }; quoteRequests: string;
  createdAt: string; solutionId: string; jobId: string };
const OPPS: OppRow[] = [
  { opportunityId: "o1", buildCheckId: "bc2", name: "Collections assistant", clientCode: "C-1043", clientName: "Copperleaf Sample Studio", industry: "Professional services & agencies",
    country: "United States", kinds: ["ai_assistant"], kindsText: "AI assistant", stage: "client_interested", stageText: "Client interested",
    projected: { label: "Extra profit per year (expected)", display: "$39,541", note: "Projection, not a promise" },
    estimate: { weeks: "6–8 weeks", cost: "$18,000–$26,000", running: "$400 a month" },
    note: { text: "The client asked for a quote.", by: "Aswin", at: "2026-10-14T10:00:00Z" }, quoteRequests: "1", createdAt: "2026-10-12T15:00:00Z", solutionId: "s1", jobId: "j1" },
];
const SAMPLE_OUTPUTS = [
  { id: "problem", state: "ok", display: "29.5%", beforeDisplay: "33.1%", copyKey: null, tag: "A", internal: false },
  { id: "gain", state: "ok", display: "$39,541", beforeDisplay: null, copyKey: null, tag: "A", internal: false },
  { id: "revenue", state: "ok", display: "$0", beforeDisplay: null, copyKey: null, tag: "A", internal: false },
  { id: "hours", state: "not_available", display: null, beforeDisplay: null, copyKey: "hours_unknown", tag: "A", internal: false },
];
const SAMPLE_SOLUTION = {
  solutionId: "s1", jobId: "j1", name: "Kitchen cost tracker", kinds: ["software"], clientVisible: false, status: "waiting_build_check", statusLabel: "waiting for build check",
  recommendation: null,
  story: [
    { key: "why_it_keeps_happening", number: "1", title: "Why this keeps happening", text: "Food costs are only looked at once a month, after the money is spent." },
    { key: "cost_of_waiting", number: "2", title: "What waiting costs", text: "Every month without a change costs the same again." },
    { key: "without_software", number: "3", title: "What you can do without any software", steps: ["Check the three biggest supplier prices every week."] },
    { key: "how_it_would_work", number: "4", title: "How software and AI would handle it", name: "Kitchen cost tracker", whatItDoes: ["Shows food cost per dish each morning"],
      before: "Costs seen once a month", after: "Costs seen every morning" },
    { key: "projection", number: "5", title: "See the difference for your business", note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed." },
    { key: "build_confirmed", number: "6", title: "We can build this", waiting: "Waiting for Tivor engineering." },
    { key: "fair_note", number: "7", title: "A fair note", waiting: "Waiting for Tivor engineering." },
    { key: "next_step", number: "8", title: "Next step", waiting: "Waiting for Tivor engineering." },
  ],
  projection: {
    spec: { levers: { effect: { min: "2", max: "6", step: "0.5", presets: { cautious: "2", expected: "4", ambitious: "6" } } } },
    note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed.",
    assumptions: [{ leverId: "effect", label: "How much food cost falls (%)", min: "2", max: "6", step: "0.5", presets: { cautious: "2", expected: "4", ambitious: "6" },
      sources: [{ label: "Published restaurant studies" }], why: null }],
    expected: { outputs: SAMPLE_OUTPUTS },
  },
  buildCheck: { buildCheckId: "bc1", status: "waiting", answer: null, openedAt: "2026-10-15T08:00:00Z", answeredAt: null, estimate: null },
};

const job = (id: string) => JOBS.find((j) => j.id === id);
const ok = (body: unknown, status = 200): Raw => ({ status, body });
const notFound = (): Raw => ({ status: 404, body: { error: { code: "not_found", reason: "NOT_FOUND", message: "Not found.", fix: "", retryable: false } } });
let draftN = 0;
// Opened on the sign-in page, the sample starts signed out, so the page shows its steps instead of the "already
// signed in" jump to Home; a code (or any other page) signs in. Sample layer only (05 §6.1).
let signedIn = typeof location === "undefined" || !/^\/login\/?$/.test(location.pathname);

/** Answer one request with sample data. */
export async function handle(method: string, fullPath: string, body: unknown): Promise<Raw> {
  await new Promise((r) => setTimeout(r, 30));
  const [path, query = ""] = fullPath.split("?");
  const q = new URLSearchParams(query);
  const b = (body ?? {}) as Record<string, unknown>;
  let m: RegExpExecArray | null;

  if (path === "/api/csrf") return ok({ csrf_token: "mock-csrf" });
  if (path === "/api/auth/password") {
    if (!b.email || !b.password) return { status: 401, body: { error: { code: "session_expired", reason: "SESSION_EXPIRED", message: "That email and password don't match. Try again.", fix: "", retryable: true } } };
    return ok({ pending_token: "pt_mock", next: "totp" });
  }
  if (path === "/api/auth/totp") {
    return b.code === "000000"
      ? { status: 401, body: { error: { code: "session_expired", reason: "SESSION_EXPIRED", message: "That code didn't work. Check your authenticator app and try again.", fix: "", retryable: true } } }
      : (signedIn = true, ok({ me: { id: ME.id, email: "sample@example.test", displayName: ME.name, roles: ME.roles, actingRole: ME.viewAs, stepUpAt: null }, csrf_token: "mock-csrf-2" }));
  }
  if (path === "/api/logout") { signedIn = false; return ok({}); }
  if (path === "/api/me" && !signedIn) return { status: 401, body: { error: { code: "session_expired", reason: "SESSION_EXPIRED", message: "Please sign in.", fix: "", retryable: false } } };
  if (path === "/api/presence") return ok({});
  if (path === "/api/me") return ok({ id: ME.id, email: "sample@example.test", displayName: ME.name, roles: ME.roles, actingRole: ME.viewAs, stepUpAt: null });
  /* ---- Part G's real shapes (services/api/routes, schemas/api); the console normalizes them in normalize.ts ---- */
  if (path === "/api/home") {
    const mine = q.get("filter") !== "all";
    const items = JOBS.filter((j) => !mine || j.owner.id === ME.id || j.reviewer?.id === ME.id).map((j) => gCard(j, !mine));
    return ok({
      me: { id: ME.id, name: ME.name, roles: ME.roles, viewAs: ME.viewAs }, canStartJob: ME.canStartJobs,
      needs: [...JOBS.flatMap((j) => gNeeds(j).map((n) => ({ ...n, jobId: j.id, jobCode: j.code, clientName: j.clientName }))),
        // A-11: a quarterly re-check plan that has fallen due (synthetic)
        { type: "recheck", text: "Quarterly re-check due: Copperleaf Sample Studio", href: "/new?client=c3&recheck_of=j9",
          jobId: "j9", jobCode: "J-2026-0101", clientName: "Copperleaf Sample Studio" },
        // owner decision 2026-12-02: a lapsed plan whose client sent records since; a person restarts it (synthetic)
        { type: "recheck_restart", text: "New records arrived for Harbor Street Bakery. Restart quarterly tracking?",
          href: "/?restart=c4", action: "restart_recheck", clientId: "c4", jobId: "j8", jobCode: "J-2026-0098",
          clientName: "Harbor Street Bakery" }],
      headsUp: HEADS_UP, jobs: { items, next_cursor: null },
      teamToday: ME.roles.includes("admin") ? { online: "4", aiHelpersOpen: "3", aiWorkWaiting: "6" } : null, opportunities: null,
    });
  }
  if (path === "/api/sources") return ok({ types: SOURCES, twoVersions: "Best results: send two versions of the same records, for example the bank statement as PDF and Excel, or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the errors that survived every other check." });
  if (path === "/api/clients" && method === "GET") return ok({ items: CLIENTS.map(gClient), next_cursor: null });
  if (path === "/api/clients" && method === "POST") {
    const c: Client = { id: `c${CLIENTS.length + 1}`, name: String(b.name ?? ""), country: b.country === "IN" ? "India" : "United States", industryGroup: String(b.industry_group ?? ""), isSynthetic: true };
    CLIENTS.push(c);
    return ok({ client: gClient(c) }, 201);
  }
  if (/^\/api\/clients\/[^/]+\/reviewers$/.test(path)) {
    const all = [{ id: "u3", name: "Daniel Brooks", roles: ["reviewer"] }, { id: "u1", name: "Aswin", roles: ["admin"] }, { id: "u2", name: "Priya Raman", roles: ["reviewer"] }];
    return ok({ items: all.filter((r) => r.id !== ME.id), rule: "any_eligible", note: "You can't review your own job, so you're not on this list." });
  }
  if (path === "/api/jobs/drafts") return ok({ job: { id: `jd${++draftN}`, code: `J-2026-D${draftN}`, status: "draft", expiresAt: "2026-10-16T09:00:00Z" } }, 201);
  if ((m = /^\/api\/jobs\/([^/]+)\/uploads$/.exec(path))) {
    const id = `up${++uploadN}`;
    return ok({ upload_id: id, part_size: "16777216", parts: [{ n: 1, url: `/api/uploads/${id}/parts/1`, expires_at: "2026-10-15T10:00:00Z" }] }, 201);
  }
  if ((m = /^\/api\/uploads\/([^/]+)\/parts\/(\d+)$/.exec(path))) return ok({ n: parseInt(m[2], 10), etag: `mocketag${m[2]}` });
  if ((m = /^\/api\/uploads\/([^/]+)\/complete$/.exec(path))) return ok({ file: { id: `f_${m[1]}`, status: "uploaded", kind: "Unknown", trust: null, size_bytes: "0" } }, 201);
  if ((m = /^\/api\/jobs\/([^/]+)\/upload-links$/.exec(path))) return ok({ link: `${location.origin}/u/mock-link-token`, expires_at: "2026-10-15T10:30:00Z", note: "This link works for 30 minutes and only for you, after your 6-digit code." }, 201);
  if ((m = /^\/api\/upload-links\/([^/]+)\/open$/.exec(path))) {
    if (m[1] === "expired") return { status: 403, body: { error: { code: "refused", reason: "INTENT_EXPIRED", message: "This link has expired. Ask for a new one in chat, or add files on the job page.", fix: "Ask for a new link in chat.", retryable: false } } };
    return ok({ job_id: "j2", expires_at: "2026-10-15T10:30:00Z", files_left: "20", link_token: m[1] });
  }
  if (path === "/api/jobs" && method === "POST") return ok({ job: { id: "j1", code: "J-2026-0142", stage: 0, version: "v1", clock_started: false, needs: [] } }, 201);
  if ((m = /^\/api\/jobs\/([^/]+)$/.exec(path)) && method === "GET") {
    const j = job(m[1]);
    return j ? ok(gJob(j)) : notFound();
  }
  if ((m = /^\/api\/jobs\/([^/]+)\/questions$/.exec(path))) {
    const j = job(m[1]);
    return j ? ok({ questions: j.id === "j3" ? QUESTIONS.map((x) => ({ ...x, jobId: j.id, status: "open", conservativeOption: "A" })) : [] }) : notFound();
  }
  if ((m = /^\/api\/jobs\/([^/]+)\/signoff$/.exec(path))) {
    const j = job(m[1]);
    if (!j) return notFound();
    const isOwner = j.owner.id === ME.id;
    const reason = isOwner ? "Someone else must approve this job. You ran it." : j.stage !== 3 ? "The job isn't ready for review yet." : null;
    return ok({
      jobId: j.id, code: j.code, clientName: j.clientName, owner: j.owner, reviewer: j.reviewer, approverRule: "any_eligible",
      canSignOff: reason === null, blockedReason: reason, ready: j.stage === 4 && !j.delivered, items: j.stage === 4 && !j.delivered ? LOOKS : [],
      honestLine: "Both readings and the separate check were done by Claude, in separate sessions and different ways. The 'Totals add up' check is done by code, so it does not share the AI's blind spots.",
      tickRequired: true,
    });
  }
  if (path === "/api/rules" && method === "GET") {
    const admin = ME.roles.includes("admin");
    return ok({ rules: Object.entries(RULES).map(([key, value]) => ({ key, title: null, value, default: value, applies: ["approver_rule", "client_visibility", "signoff_tick_required", "reviewers_can_start_jobs"].includes(key) ? "live" : "snapshot", locked: false, who: "admin", canChange: admin, ledger: "" })), canEdit: admin });
  }
  if (path === "/api/rules" && method === "PATCH") {
    const changes = (b.changes ?? {}) as Record<string, unknown>;
    for (const [k, v] of Object.entries(changes)) RULES[k] = v && typeof v === "object" && !Array.isArray(v) ? { ...(RULES[k] as object), ...(v as object) } : v;
    const keys = Object.keys(changes).sort();
    const live = keys.filter((k) => ["approver_rule", "client_visibility"].includes(k));
    return ok({ changed: keys, live, snapshot: keys.filter((k) => !live.includes(k)), message: live.length ? "Rules saved. Who can approve and who can see clients changed now; the other rules apply to new jobs." : "Rules saved. They apply to new jobs from now on." });
  }
  if ((m = /^\/api\/followups\/([^/]+)\/done$/.exec(path))) return ok({ followup: { id: m[1], status: b.outcome === "snooze" ? "snoozed" : "done" } });

  if ((m = /^\/api\/clients\/([^/]+)\/connect-links$/.exec(path))) return ok({ url: "https://app.example.test/connect/mock-token", expires_at: "2026-10-22T09:00:00Z" }, 201);
  if ((m = /^\/api\/clients\/([^/]+)$/.exec(path)) && method === "GET") {
    const c = CLIENTS.find((x) => x.id === m![1]);
    return c ? ok({ client: gClient(c), sources: MOCK_SOURCES[m[1]] ?? [], jobs: [] }) : ok({ error: { reason: "NOT_FOUND" } }, 404);
  }
  if ((m = /^\/api\/clients\/([^/]+)\/sources$/.exec(path)) && method === "PUT") {
    const items = (b.sources ?? []) as Record<string, string>[];
    const prev = MOCK_SOURCES[m[1]] ?? [];
    const next = [...prev.filter((s) => items.some((i) => i.id === s.id)),
      ...items.filter((i) => !i.id).map((i, n) => ({ id: `src-${Date.now()}-${n}`, kind: i.kind, system: i.system, label: i.label ?? null }))];
    MOCK_SOURCES[m[1]] = next;
    return ok({ sources: next, added: next.length - items.filter((i) => i.id).length, retired: prev.length - items.filter((i) => i.id).length });
  }

  if ((m = /^\/api\/files\/([^/]+)$/.exec(path)) && method === "DELETE") return ok({});
  if ((m = /^\/api\/jobs\/([^/]+)\/checklist$/.exec(path))) {
    return ok({ subject: "Files we need for the review", body: "Hello,\n\nBest results: send two versions of the same records, for example the bank statement as PDF and Excel, or Tally as PDF and Excel. We compare the two. In our tests, this comparison caught the errors that survived every other check.\n\n- Current account, Apr 2023 – Mar 2026: PDF and Excel\n- Tally day book: PDF and Excel, or Tally XML\n\nThank you." });
  }
  if ((m = /^\/api\/jobs\/([^/]+)\/(files-complete|check-every-number|upload-links|cancel|publication\/withdraw|scope)$/.exec(path))) {
    if (m[2] === "upload-links") return ok({ url: `${location.origin}/u/mock-link-token`, expires_at: "2026-10-15T10:30:00Z" }, 201);
    if (m[2] === "scope" && method === "GET") return ok(job(m[1])?.scope ?? null);
    if (m[2] === "check-every-number") { const j = job(m[1]); if (j) j.checkEveryNumber = Boolean(b.on); }
    if (m[2] === "scope") { const j = job(m[1]); if (j?.scope) j.scope.confirmed = true; }
    return ok({ ok: true });
  }
  if (path === "/api/asks") return ok({ ask: { id: "ask1" } }, 201);
  if (/^\/api\/jobs\/[^/]+\/answers$/.test(path)) return ok({ saved: String((b.answers as unknown[] | undefined)?.length ?? 0), recompute: "queued", job_version: "v22" });
  if (/^\/api\/jobs\/[^/]+\/questions\/finish$/.test(path)) return ok({ ok: true });
  if (/^\/api\/escalations\/[^/]+\/decide$/.test(path)) return ok({ ok: true });
  if (/^\/api\/recommendations\/.+\/open$/.test(path)) return ok({ url: "#original" });

  if (/^\/api\/jobs\/[^/]+\/signoff\/approve$/.test(path)) {
    if (b.code === "000000") return { status: 403, body: { error: { code: "refused", reason: "REFUSED_ROLE", message: "That password or code didn't work. Try again.", fix: "", retryable: true } } };
    return ok({ approval: { id: "ap1", decision: "approved", signed: true }, publishing: "started" });
  }
  if (/^\/api\/jobs\/[^/]+\/signoff\/(send-back|remind)$/.test(path)) return ok({ ok: true });

  if (path === "/api/ai") return ok({ ...ME.ai, connections: [conn("k1", "claude", "claude_team", "Aswin")], serverSees: SEES, mcpUrl: MCP_URL });
  if (path === "/api/ai/test") return ok({ ok: true, connected: true, reachedRecently: true, app: b.app ?? null, serverSees: SEES });
  if (path === "/api/ai/instructions") return ok({ app: q.get("app"), steps: [], mcpUrl: MCP_URL, commands: [] });
  if (path === "/api/ai/disconnect") return ok({ ok: true });
  if (path === "/api/ai-work") return ok({ items: [{ id: "t1", text: "Reading Bank statement FY26.pdf (Harbor & Pine Provisions LLC)" }] });
  if (/^\/api\/ai-work\/[^/]+\/release$/.test(path)) return ok({ ok: true });
  if (path === "/api/team") return ME.roles.includes("admin") ? ok({ items: TEAM, next_cursor: null }) : { status: 403, body: { error: { code: "refused", reason: "REFUSED_ROLE", message: "Not allowed: only an admin can see the team.", fix: "", retryable: false } } };
  if (path === "/api/team/invites") return ok({ ok: true }, 201);
  if (/^\/api\/team\/[^/]+\/ai-work\/release$/.test(path)) return ok({ released: "1" });
  if (/^\/api\/team\/[^/]+$/.test(path) && method === "POST") return ok({ ok: true, action: b.action ?? null });
  if (path === "/api/audit" || path === "/api/activity") {
    const outcome = q.get("outcome");
    const person = q.get("person");
    const items = ACTIVITY.filter((a) => (outcome ? a.outcome === outcome : true) && (person ? a.who === ME.name : true));
    return ok({ items, next_cursor: null });
  }
  if (path === "/api/audit/export") return ok({ url: "#activity.csv" });
  /* Step 10b sample data (synthetic): build checks, fixes and the Opportunities board. */
  if (path === "/api/build-checks" && method === "GET") {
    const f = q.get("filter") ?? "waiting";
    const rows = BUILD_CHECKS.filter((r) => f === "all" || (f === "waiting" ? !r.answer : !!r.answer));
    return ok({ checks: rows, nextCheckAt: null, message: rows.length ? "" : "No build checks waiting. We'll tell you when there's a new one.",
      filter: f, page: "1", hasMore: false, counts: { waiting: String(BUILD_CHECKS.filter((r) => !r.answer).length), answered: String(BUILD_CHECKS.filter((r) => !!r.answer).length), all: String(BUILD_CHECKS.length) } });
  }
  if ((m = /^\/api\/build-checks\/([^/]+)$/.exec(path)) && method === "GET") {
    const r = BUILD_CHECKS.find((x) => x.buildCheckId === m![1]);
    return r ? ok(bcCard(r)) : notFound();
  }
  if ((m = /^\/api\/build-checks\/([^/]+)\/answer$/.exec(path))) {
    const r = BUILD_CHECKS.find((x) => x.buildCheckId === m![1]);
    if (!r) return notFound();
    r.answer = String(b.answer); r.answerText = r.answer === "yes" ? "Yes, we can build it" : "Not now"; r.status = "answered";
    return ok({ buildCheck: { id: r.buildCheckId, status: "answered", answer: r.answer, followed: r.answer === "yes", late: false, changed: false },
      solution: { status: r.answer === "yes" ? "confirmed" : "not_now" }, opportunity: null, message: "Saved." });
  }
  if ((m = /^\/api\/build-checks\/([^/]+)\/remind$/.exec(path))) {
    return ok({ buildCheckId: m[1], reminded: true, notified: "1", nextAllowedAt: "2026-10-15T14:00:00Z", message: "We reminded Tivor engineering. You can remind them again in 4 hours." });
  }
  if (path === "/api/opportunities" && method === "GET") {
    return ok({ opportunities: OPPS, page: "1", hasMore: false, quoteRequestTo: "info@tivor.us", message: "",
      note: "Values are projections, not promises, in each client's own currency.",
      stages: [["proposed", "Proposed"], ["client_interested", "Client interested"], ["building", "Building"], ["live", "Live"], ["closed", "Closed"]]
        .map(([id, label]) => ({ id, label, count: String(OPPS.filter((o) => o.stage === id).length) })) });
  }
  if ((m = /^\/api\/opportunities\/([^/]+)\/stage$/.exec(path))) {
    const o = OPPS.find((x) => x.opportunityId === m![1]);
    if (!o) return notFound();
    o.stage = String(b.stage); o.note = { text: String(b.note), by: ME.name, at: "2026-10-15T10:00:00Z" };
    return ok({ opportunity: { id: o.opportunityId, stage: o.stage, note: o.note.text } });
  }
  /* Edit the playbook (synthetic): j3 waits for the person's edit; any other job has nothing to edit. */
  if ((m = /^\/api\/jobs\/([^/]+)\/playbook\/sections$/.exec(path))) {
    const owner = job(m[1])?.owner;
    return ok({ job_id: m[1], editing: m[1] === "j3", can_edit: ME.roles.includes("admin") || owner?.id === ME.id, edit_by: owner?.name ?? null,
      figures: PLAYBOOK_FIGURES, sections: PLAYBOOK_SECTIONS });
  }
  if ((m = /^\/api\/jobs\/([^/]+)\/playbook\/sections\/([^/]+)$/.exec(path))) {
    const s = PLAYBOOK_SECTIONS.find((x) => x.section_id === m![2]);
    if (!s) return notFound();
    const text = String(b.markdown_with_placeholders ?? "");
    const typed = /\d[\d,.]*%?/.exec(text.replace(/\{\{[^}]*\}\}/g, ""));
    if (typed) return { status: 422, body: { error: { code: "invalid", reason: "NUMERAL_SCAN", message: "Your edit breaks 1 step-12 rule.", fix: "", retryable: false,
      details: { problems: [{ reason: "NUMERAL_SCAN", kind: "digit", message: "A number is typed in the text.", excerpt: typed[0] }] } } } };
    s.markdown_with_placeholders = text; s.needs_edit = false; s.edited_by_person = true;
    return ok({ job_id: m[1], section_id: s.section_id, accepted: true, still_to_edit: PLAYBOOK_SECTIONS.filter((x) => x.needs_edit).map((x) => x.section_id) });
  }
  if ((m = /^\/api\/jobs\/([^/]+)\/solutions$/.exec(path))) {
    return ok({ jobId: m[1], ready: true, note: "", quoteRequestTo: "info@tivor.us",
      solutions: [{ solutionId: "s1", name: "Kitchen cost tracker", statusLabel: "waiting for build check", clientVisible: false, kindLabels: ["Software"] }] });
  }
  if ((m = /^\/api\/solutions\/([^/]+)\/projection$/.exec(path))) {
    const own = !q.get("scenario");
    return ok({ solutionId: m[1], scenario: own ? "own_view" : q.get("scenario"), currency: "USD", levers: {}, outputs: SAMPLE_OUTPUTS,
      note: "Projection, not a promise. Worked out from your verified FY2025 numbers and the assumptions listed.", redeployOrReduce: "Redeploy or reduce: your choice" });
  }
  if ((m = /^\/api\/solutions\/([^/]+)$/.exec(path))) {
    return ok({ solutionId: m[1], ready: true, note: "", quoteRequestTo: "info@tivor.us", solution: SAMPLE_SOLUTION });
  }
  /* Quarterly re-check and outside sources (change request 2026-11-22; synthetic). j3 is a re-check job here. */
  if ((m = /^\/api\/jobs\/([^/]+)\/since-last-time$/.exec(path))) {
    if (m[1] !== "j3") return ok({ jobId: m[1], isRecheck: false, note: "This job is not a quarterly re-check, so there is nothing to compare." });
    return ok({ jobId: "j3", isRecheck: true, whatNotWhy: "What changed, never why.", projectionLine: "A projection is not a promise; this is a record, not a fee.",
      views: [{ view: "quarter", title: "Quarter on quarter", rows: [{ metricId: "contribution_pct", name: "Contribution", comparable: true,
        sentence: "Contribution: 30% in Q1 FY 2026-27, 32% in Q2 FY 2026-27: improved.", direction: "improved" }] }],
      fixes: [], restatements: [], newProblems: [],
      forecastCheck: { title: "How our last forecast did", summary: "1 of 2 forecasts from your last review landed inside their range.",
        note: "Misses are shown with the same weight as hits.", forecasts: [{ period: "Q1 FY 2026-27", resultText: "Landed inside the range" },
          { period: "Q2 FY 2026-27", resultText: "Came in below the range" }], impacts: [] },
      industry: [{ line: "For context, Contribution share (synthetic) was 28 percent for 2025. Source: A Public Publisher, downloaded 20 Nov 2026. Public data, one source. Context, not a target." }] });
  }
  if (path === "/api/external/sources" && method === "GET") {
    return ok({ registry: "draft", note: "Nothing is shown to a client until the owner approves a source and how it is compared.", sources: [
      { sourceId: "bls.sample.prices", publisher: "U.S. Bureau of Labor Statistics", seriesTitle: "Consumer prices, sample series", seriesCode: "S1",
        frequency: "monthly", unit: "index", notice: "Not endorsed by BLS. BLS emblem not used.", registryStatus: "approved", status: "approved",
        approvedOn: "2026-12-01", how: "fetched by code", latest: { fetchId: "7", vintage: "data through 2026-09", retrievedOn: "2026-11-27", routes: "one source" },
        lastRequest: { askedOn: "2026-11-27", state: "unchanged" }, waitingFor: null, canRefresh: true },
      { sourceId: "irs.soi.manual_file", publisher: "Internal Revenue Service, Statistics of Income", seriesTitle: "IRS Statistics of Income tables (downloaded by a person)",
        seriesCode: "manual_file", frequency: "annual", unit: "as printed in the file", notice: null, registryStatus: "approved", status: "approved",
        approvedOn: "2026-12-01", how: "uploaded by a person", latest: null, lastRequest: null, waitingFor: null, canRefresh: false },
      { sourceId: "census.sample.payroll", publisher: "U.S. Census Bureau", seriesTitle: "County Business Patterns, sample series", seriesCode: "cbp",
        frequency: "annual", unit: "US dollars per year", notice: "This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau.",
        registryStatus: "pending", status: "pending", approvedOn: null, how: "fetched by code", latest: null, lastRequest: null,
        waitingFor: "the owner's approval", canRefresh: false }] });
  }
  if ((m = /^\/api\/external\/sources\/([^/]+)\/refresh$/.exec(path))) return ok({ sourceId: m[1], requestId: "r1", state: "waiting", note: "Asked." });
  if ((m = /^\/api\/clients\/([^/]+)\/rediagnosis\/restart$/.exec(path)) && method === "POST") {
    return ok({ clientId: m[1], state: "scheduled", restarted: true });
  }
  if ((m = /^\/api\/clients\/([^/]+)\/references$/.exec(path)) && method === "POST") {
    if (b.value !== undefined) return { status: 422, body: { error: { code: "invalid", reason: "SCHEMA", message: "There is no value field.", fix: "", retryable: false } } };
    return ok({ referenceId: "ref1", clientId: m[1], label: String(b.label), period: String(b.period), printed: "28", unit: String(b.unit), publisher: "Internal Revenue Service, Statistics of Income" });
  }
  return notFound();
}
