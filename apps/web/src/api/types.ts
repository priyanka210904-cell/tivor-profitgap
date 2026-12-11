// View models the console renders (05 §5.5). 02 §19 owns the URLs and final field names; if Part G's
// responses use other names, map them here (05 §5.5: "map it in types.ts, not in page code").
// Every number from the API is a string (CLAUDE.md N3). The browser prints `display` strings as they are.

export type Role = "admin" | "analyst" | "reviewer" | "builder";
export type TrustKey = "full" | "single" | "look" | "unverified";
export type Person = { id: string; name: string };

export type AiConn = {
  status: "connected" | "not_connected" | "needs_reconnect";
  plan: "business_verified" | "business_declared" | "unverified";
  attested?: boolean;
  lastSeen?: string | null;
  personal?: boolean;   // the person declared a personal plan (test jobs only)
  planDeclared?: string | null;
  verified?: boolean;
};

/** One row of ai_connections as GET /api/ai and GET /api/team send it (never a token). */
export type AiConnection = {
  id: string; vendor: "claude" | "chatgpt"; app: string; orgConnector: boolean; planDeclared: string;
  planTag: "business_verified" | "business_declared" | "unverified"; verified: boolean;
  verifiedBy: string | null; verifiedAt: string | null; attested: boolean;
  status: "connected" | "disconnected" | "revoked"; firstSeen: string | null; lastSeen: string | null;
};
/** What Tivor's server sees for me (ai.status / ai.test). */
export type ServerSees = {
  who: { id: string; name: string; email: string; roles: Role[] };
  vendor: "claude" | "chatgpt" | null; app: string | null; planTag: AiConnection["planTag"] | null;
  canWorkOnRealClients: boolean; lastSeen: string | null; openSessions: string; liveAiWork: string;
  presence: { present: boolean; lastSignalAt: string | null; insideWorkingHours: boolean; windowMinutes: string };
};
/** GET /api/ai (ai.status). */
export type AiStatus = { claude?: AiConn; chatgpt?: AiConn; connections?: AiConnection[]; serverSees?: ServerSees; mcpUrl?: string };
/** POST /api/ai/test (ai.test). */
export type AiTest = { ok: boolean; connected: boolean; reachedRecently: boolean; app: string | null; serverSees: ServerSees };
/** GET /api/ai/instructions?app=… (ai.instructions). */
export type AiInstructions = { app: string; steps: string[]; mcpUrl: string; commands: string[] };

export type Me = {
  id: string; name: string; roles: Role[]; viewAs: Role;
  /** undefined = not known yet (GET /api/ai is a later phase); the server still decides at Start job. */
  ai?: { claude?: AiConn; chatgpt?: AiConn };
  canStartJobs?: boolean;
};

/** GET /api/me as Part B sends it: {id, email, displayName, roles, actingRole, stepUpAt}. */
export type MeRaw = Partial<Me> & { email?: string; displayName?: string; actingRole?: Role; stepUpAt?: string | null };

/** Map the server's /api/me (and the `me` of auth.totp) to the console's Me. */
export function normalizeMe(raw: MeRaw): Me {
  const roles = (raw.roles ?? []) as Role[];
  const viewAs = (raw.viewAs ?? raw.actingRole ?? roles[0] ?? "analyst") as Role;
  return {
    id: raw.id ?? "", name: raw.name ?? raw.displayName ?? raw.email ?? "", roles, viewAs,
    ai: raw.ai, canStartJobs: raw.canStartJobs ?? roles.some((r) => r === "admin" || r === "analyst"),
  };
}

export type Money = { amount: string; currency: string; display: string; displayShort?: string };

export type Need = {
  type: string; text: string; href: string; clientName?: string | null; jobId?: string | null; jobCode?: string | null;
  fileName?: string | null; askFor?: string | null;
  /** A need answered in place (restart_recheck: rediagnosis.restart), with the client it is about. */
  action?: string | null; clientId?: string | null;
};

export type EscalationCard = {
  id: string; step: string; fileName: string | null; reason: string; canDecide: boolean;
  choices: { id: string; label: string }[];
  /** what stopped the step, in plain words (escalations.card_why); empty when the step wrote none */
  why?: string[];
  /** the same failure came back: "Try again" alone repeats it */
  repeats?: boolean;
};

export type IntakeCard = {
  saved?: boolean;
  fileId: string; fileName: string; problems: string[]; canConfirm: boolean;
  suggested: { kind: string | null; periodFrom: string | null; periodTo: string | null; currency: string | null; units: string | null };
  kinds: { id: string; label: string }[]; units: string[]; currencies: string[];
};

export type Proof = { display: string; source: string; href?: string | null; open?: string | null };

export type NextStep = { text: string; actionWord?: string; href: string };

export type HeadsUp = {
  id: string; kind: string; headline: string; why: string; proof: Proof; isForecast: boolean;
  next: NextStep; jobId: string | null; clientName: string | null; followupId: string | null;
};

export type JobCard = {
  id: string; code?: string; clientName: string; problem: string;
  owner: Person; reviewer: Person | null;
  stage: 0 | 1 | 2 | 3 | 4; trust: TrustKey | null;
  etaMin: string | number | null; aiWaiting: boolean;
  /** Who the job waits on, decided by the server (null = nobody / the clock). */
  waitingFor?: { kind: "answers" | "approval"; person: Person } | null;
  nextStep: NextStep | null;
  /** Server-made status line (G: `statusLine`); the 05 §6.2 rules in ui.ts are used only when it is absent. */
  statusLine?: string | null;
  runBy?: string | null; reviewedBy?: string | null;
  href?: string;
  version?: string;
};

export type HomeView = {
  me: Me; needs: Need[]; headsUp: HeadsUp[];
  jobs: JobCard[]; nextCursor?: string | null;
  teamToday?: string | null;
  opportunities?: string | null;
  version?: string;
};

export type Check = { value: true | false | null; why: string; title?: string; pending?: boolean };
export type Coverage = { checked: string; total: string; mode: string; text: string; differences: string; expanding: boolean };

export type FileRow = {
  id: string; name: string; kind: string; dataType: 1 | 2 | 3 | 4 | 5;
  doc_read_directly?: boolean; versions: 1 | 2;
  status: "ok" | "look" | "cannot" | "reading" | "waiting"; note: string;
  checks: Check[]; coverage: Coverage | null; trustLabel?: string;
};

/** scope.get (also the scope block of jobs.get; 05 §6.4.4). */
export type ScopeArea = { id: string; name: string };
export type ScopeView = {
  jobId: string; status: string; ready: boolean; confirmed: boolean; canConfirm: boolean;
  problemSentence: string | null;
  agreed: (ScopeArea & { ticked: boolean })[];
  differences: (ScopeArea & { proposedBy: string; reason: string | null })[];
  others: ScopeArea[]; maxAdd: string; confirmedAreas: ScopeArea[]; message: string;
};

/** recipe.get (05 §6.5: "how we'll read this kind of file"). */
export type ReadingPlanView = {
  fileId: string; jobId: string; status: string; waitingFor: string | null;
  readingPlanId: string | null; planStatus: string | null; addsUp: boolean | null;
  addsUpChecks: { id: string; passed: boolean; note: string }[];
  pageCheck: { item: string; ok: boolean; note: string }[];
  columns: string[]; canConfirm: boolean; canMapColumns: boolean; message: string;
  // what the plan reads, for the person who confirms it (04 §3 step 3 "Looks right")
  preview?: { fields: string[]; rows: string[][]; recordCount: number; rowsSkipped: number;
              totals: { label: string; amounts: Record<string, string>; addsUp: boolean }[];
              balances: Record<string, string> } | null;
  twin?: { file_id: string; read: boolean; passed?: boolean } | null;
};

export type Job = {
  id: string; code?: string; clientId: string; clientName: string; problem: string;
  owner: Person; reviewer: Person | null;
  stage: 0 | 1 | 2 | 3 | 4; stageNote: string; etaMin: string | number | null; aiWaiting: boolean;
  filesComplete: boolean; clockStarted: boolean; missingMonths: string[];
  trust: TrustKey | null; started: string;
  needs: Need[]; files: FileRow[]; problems: string[];
  scope: ScopeView | null;
  /** analysis.release card: step 10 waits for a Reviewer's release of the checked numbers (version as a string). */
  release?: { version: string; confirmNames: boolean; canRelease: boolean; blockedReason: string | null } | null;
  delivered: { dashboardUrl: string; playbookDocxUrl: string; playbookPdfUrl: string; lockedCheckedAt: string; emailDraftUrl: string | null } | null;
  summary: string[] | null; assumptions: string[];
  canSignOff: boolean; signOffBlockedReason: string | null;
  checkEveryNumber: boolean; canChangeCheckEveryNumber: boolean;
  coverageSummary: string | null;
  nextStep: NextStep | null; headsUp: HeadsUp[];
  dashboardEdit?: { available: boolean; canEdit: boolean; changes: string; href: string } | null;   // 05 §6.4.9 item 5 (D179)
  approved?: { by: string; at: string } | null;
  aiName?: string | null;
  viewer?: { isOwner: boolean; isAdmin: boolean };
  version: string;
};

export type Option = {
  key: "A" | "B" | "C" | "D"; label: string; effect: string | { display: string } | null;
  // step 7's account-class questions: this choice is saved with a class picked from the question's `classes`
  needs?: "class" | null;
};
export type Recommendation = {
  id?: string; option: "A" | "B" | "C" | "D"; strength: "strong" | "moderate" | "weak";
  why: string; proof: Proof[];
  changeMind?: string | null; would_change_our_mind?: string | null;
};
export type Question = {
  id: string; jobId?: string; kind: "question" | "sorting" | "judgment" | "format" | "fileinfo" | "decision";
  text: string; why: string; options: Option[]; recommendation: Recommendation | null;
  canSkip: boolean; answer: "A" | "B" | "C" | "D" | "skip" | null; disagreeReason: string | null;
  escalationId?: string | null; issueId?: string | null;
  // step 7 label questions: every category of the money's direction ("choose another category", labels.decide)
  categories?: { key: string; label: string }[]; picked?: string | null;
  // step 7's account-class questions: the account it is about and the classes to pick from
  account?: string | null; classes?: { key: string; label: string }[]; classFor?: Option | null;
};
export type QuestionsView = { jobId: string; clientName: string; problem: string; canAnswer: boolean; questions: Question[] };

export type LookItem = {
  glyph: "!" | "✕" | "–" | "✓";
  title: string; why: string;
  rec?: { text: string; strength: "strong" | "moderate" | "weak"; why?: string; proof?: Proof[] } | null;
};
export type SignoffView = {
  jobId: string; code?: string; clientName: string; problem: string;
  state: "not_ready" | "ready" | "approved" | "delivered";
  summary: string[]; looks: LookItem[];
  dashboardDraftUrl: string | null; playbookDraftUrl: string | null;
  canSignOff: boolean; signOffBlockedReason: string | null; viewerIsOwner: boolean;
  owner: Person; reviewer: Person | null;
  tickRequired: boolean;
  oneAiSentence: string | null;
  efmSha256: string; lookListSha256: string;
  /** "Our recommendation for this job" (04 §16); approving against a send-back needs a reason. */
  jobRecommendation?: { decision: "approve" | "send_back"; text: string; why: string } | null;
  reasonRequired?: boolean;
};

export type Client = { id: string; name: string; country: string; industryGroup?: string; isSynthetic?: boolean };
export type Reviewer = { id: string; name: string; role: Role };

/** GET /api/team (team.list): numbers as strings (02 §19.2). */
export type TeamRow = {
  id: string; name: string; email?: string; roles: Role[]; status?: "active" | "suspended";
  budgetHours?: string; usedHours?: string; jobsThisMonth?: string; lastActive: string | null;
  connections?: AiConnection[];
};
/** GET /api/audit (alias /api/activity): {id, at, who, what, outcome, reason, channel, job_id, client_id, client, text}. */
export type ActivityRow = {
  id: string; at: string; who: string; text: string;
  what?: string; outcome?: string; reason?: string | null; channel?: string | null;
  job_id?: string | null; client_id?: string | null; client?: string | null;
};
export type AiWork = { id: string; text: string; jobCode?: string; client?: string; holdUntil?: string | null };

export type Page<T> = { items: T[]; next_cursor: string | null };

/** The one error envelope (02 §19.4). */
export type ErrorEnvelope = {
  error: {
    code: string; reason: string; message: string; fix: string; retryable: boolean; audit_id?: string | null;
    details?: { field_errors?: Record<string, string> | null; retry_after_s?: string | null } | null;
  };
};
