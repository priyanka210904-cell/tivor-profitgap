// Normalizers for Part G's real responses (services/api/routes/{home,jobs,clients,settings,uploads}.py and
// schemas/api/*.json). Pages only see the view models of types.ts (05 §5.5: "map it in types.ts, not in page
// code"). Every function also accepts the view-model shape itself.

import type {
  Check, Client, Coverage, FileRow, HeadsUp, Job, JobCard, LookItem, Me, MeRaw, Need, NextStep, Option, Person,
  Question, QuestionsView, Recommendation, Reviewer, Role, SignoffView, TrustKey, HomeView,
} from "./types";
import { normalizeMe } from "./types";
import { dashboardAppUrl } from "./paths";

type Obj = Record<string, unknown>;
const str = (v: unknown): string => (v == null ? "" : String(v));
const int = (v: unknown, dflt: number): number => {
  const n = typeof v === "number" ? v : parseInt(str(v), 10);
  return isNaN(n) ? dflt : n;
};
const stageOf = (v: unknown) => Math.min(4, Math.max(0, int(v, 0))) as 0 | 1 | 2 | 3 | 4;
const trustKey = (v: unknown): TrustKey | null =>
  (["full", "single", "look", "unverified"].includes(str(v)) ? (str(v) as TrustKey) : null);
const personOf = (v: unknown): Person | null => {
  if (!v || typeof v !== "object") return null;
  const o = v as Obj;
  return { id: str(o.id), name: str(o.name) };
};

export type TeamToday = { online: string; aiHelpersOpen: string; aiWorkWaiting: string };

/** GET /api/home. G: {me, canStartJob, needs, headsUp, jobs:{items, next_cursor}, teamToday{…}|null}. */
export function normalizeHome(raw: Obj, teamLine: (t: TeamToday) => string): HomeView {
  const me = normalizeMe((raw.me ?? {}) as MeRaw);
  if (typeof raw.canStartJob === "boolean") me.canStartJobs = raw.canStartJob;
  const jobsRaw = raw.jobs as Obj | Obj[] | undefined;
  const items = (Array.isArray(jobsRaw) ? jobsRaw : ((jobsRaw?.items as Obj[] | undefined) ?? [])) as Obj[];
  const team = raw.teamToday;
  return {
    me,
    needs: (raw.needs as Need[] | undefined) ?? [],
    headsUp: (raw.headsUp as HeadsUp[] | undefined) ?? [],
    jobs: items.map((c): JobCard => ({
      id: str(c.id), code: str(c.code), clientName: str(c.clientName), problem: str(c.problem),
      owner: personOf(c.owner) ?? { id: "", name: str(c.runBy) },
      reviewer: personOf(c.reviewer) ?? (c.reviewedBy ? { id: "", name: str(c.reviewedBy) } : null),
      stage: stageOf(c.stage), trust: trustKey(c.trust),
      etaMin: (c.etaMin as string | null | undefined) ?? null, aiWaiting: c.aiWaiting === true,
      waitingFor: (c.waitingFor as JobCard["waitingFor"]) ?? null,
      nextStep: (c.nextStep as NextStep | null | undefined) ?? null,
      statusLine: (c.statusLine as string | undefined) ?? null,
      runBy: (c.runBy as string | undefined) ?? null, reviewedBy: (c.reviewedBy as string | null | undefined) ?? null,
      href: (c.href as string | undefined) ?? `/jobs/${encodeURIComponent(str(c.id))}`,
      version: c.version as string | undefined,
    })),
    nextCursor: Array.isArray(jobsRaw) ? null : ((jobsRaw?.next_cursor as string | null | undefined) ?? null),
    teamToday: typeof team === "string" ? team : team && typeof team === "object" ? teamLine(team as TeamToday) : null,
    version: (raw.version as string | undefined)
      ?? JSON.stringify([items.map((c) => [c.id, c.stage, c.statusLine, c.trust]), (raw.needs as unknown[] | undefined)?.length]),
  };
}

/** GET /api/jobs/{id}. G sends dataType "1"–"5", versions "1"|"2", docReadDirectly, checks[{title,value,why}], ai. */
export function normalizeJob(raw: Obj, me: Me | null): Job {
  const owner = personOf(raw.owner) ?? { id: "", name: "" };
  const files = ((raw.files as Obj[] | undefined) ?? []).map((f): FileRow => ({
    id: str(f.id), name: str(f.name), kind: str(f.kind),
    dataType: Math.min(5, Math.max(1, int(f.dataType, 3))) as FileRow["dataType"],
    doc_read_directly: f.docReadDirectly === true || f.doc_read_directly === true,
    versions: int(f.versions, 1) === 2 ? 2 : 1,
    status: (str(f.status) || "waiting") as FileRow["status"], note: str(f.note),
    checks: ((f.checks as Check[] | undefined) ?? []).map((c) => ({ value: c.value ?? null, why: str(c.why), title: c.title, pending: c.pending === true })),
    coverage: (f.coverage as Coverage | null | undefined) ?? null,
    trustLabel: typeof f.trust === "string" ? f.trust : undefined,
  }));
  const viewer = (raw.viewer as Job["viewer"])
    ?? { isOwner: !!me && owner.id === me.id, isAdmin: !!me?.roles.includes("admin") };
  return {
    id: str(raw.id), code: str(raw.code), clientId: str(raw.clientId), clientName: str(raw.clientName),
    problem: str(raw.problem), owner, reviewer: personOf(raw.reviewer),
    stage: stageOf(raw.stage), stageNote: str(raw.stageNote), etaMin: (raw.etaMin as string | null | undefined) ?? null,
    aiWaiting: raw.aiWaiting === true,
    // G says when "That's all the files" may be offered (canSayFilesComplete); older shape: filesComplete only.
    filesComplete: typeof raw.canSayFilesComplete === "boolean" ? !raw.canSayFilesComplete : raw.filesComplete === true,
    clockStarted: raw.clockStarted === true,
    missingMonths: (raw.missingMonths as string[] | undefined) ?? [],
    trust: trustKey(raw.trust), started: str(raw.started),
    needs: (raw.needs as Need[] | undefined) ?? [], files,
    problems: (raw.problems as string[] | undefined) ?? [],
    scope: (raw.scope as Job["scope"]) ?? null,
    release: (raw.release as Job["release"]) ?? null,
    delivered: (raw.delivered as Job["delivered"]) ?? null,
    summary: (raw.summary as string[] | null | undefined) ?? null,
    assumptions: (raw.assumptions as string[] | undefined) ?? [],
    canSignOff: raw.canSignOff === true,
    signOffBlockedReason: (raw.signOffBlockedReason as string | null | undefined) ?? null,
    checkEveryNumber: raw.checkEveryNumber === true, canChangeCheckEveryNumber: raw.canChangeCheckEveryNumber === true,
    coverageSummary: (raw.coverageSummary as string | null | undefined) ?? null,
    nextStep: (raw.nextStep as NextStep | null | undefined) ?? null,
    headsUp: (raw.headsUp as HeadsUp[] | undefined) ?? [],
    dashboardEdit: (raw.dashboardEdit as Job["dashboardEdit"] | undefined) ?? null,
    approved: (raw.approved as Job["approved"]) ?? null,
    aiName: (raw.aiName as string | undefined) ?? (raw.ai === "claude" ? "Claude" : raw.ai === "chatgpt" ? "ChatGPT" : null),
    viewer, version: str(raw.version),
  };
}

/** GET /api/jobs/{id}/questions. G sends only {questions}; the page passes the job for its name and problem. */
export function normalizeQuestions(raw: Obj, job: Job | null, me: Me | null): QuestionsView {
  if (raw.jobId && raw.clientName) return raw as unknown as QuestionsView;
  const questions = ((raw.questions as Obj[] | undefined) ?? []).map((q): Question => ({
    id: str(q.id), jobId: str(q.jobId), kind: (str(q.kind) || "question") as Question["kind"],
    text: str(q.text), why: str(q.why), options: (q.options as Option[] | undefined) ?? [],
    recommendation: (q.recommendation as Recommendation | null | undefined) ?? null,
    canSkip: q.canSkip !== false, answer: (q.answer as Question["answer"]) ?? null,
    disagreeReason: (q.disagreeReason as string | null | undefined) ?? null,
    escalationId: (q.escalationId as string | null | undefined) ?? null, issueId: (q.issueId as string | null | undefined) ?? null,
    categories: (q.categories as { key: string; label: string }[] | undefined) ?? undefined, picked: null,
    account: (q.account as string | null | undefined) ?? null,
    classes: (q.classes as { key: string; label: string }[] | undefined) ?? undefined, classFor: null,
  }));
  return {
    jobId: job?.id ?? "", clientName: job?.clientName ?? "", problem: job?.problem ?? "",
    canAnswer: !!job && !!me && (job.owner.id === me.id || me.roles.includes("admin") || me.roles.includes("analyst")),
    questions,
  };
}

/** GET /api/jobs/{id}/signoff. G (shell): {owner, reviewer, canSignOff, blockedReason, ready, items, honestLine, tickRequired}. */
export function normalizeSignoff(raw: Obj, job: Job | null, me: Me | null): SignoffView {
  if (raw.state && raw.looks) return raw as unknown as SignoffView;
  const owner = personOf(raw.owner) ?? { id: "", name: "" };
  return {
    jobId: str(raw.jobId), code: str(raw.code), clientName: str(raw.clientName), problem: job?.problem ?? "",
    state: job?.delivered ? "delivered" : raw.ready === true ? "ready" : "not_ready",
    summary: job?.summary ?? [], looks: (raw.items as LookItem[] | undefined) ?? [],
    // 05 §6.6 item 2 (D179): the server sends the dashboard app's path and the playbook PDF's API path when they exist
    dashboardDraftUrl: raw.dashboardDraftPath ? dashboardAppUrl(str(raw.dashboardDraftPath)) : null,
    playbookDraftUrl: (raw.playbookDraftUrl as string | null | undefined) ?? null,
    canSignOff: raw.canSignOff === true, signOffBlockedReason: (raw.blockedReason as string | null | undefined) ?? null,
    viewerIsOwner: !!me && owner.id === me.id, owner, reviewer: personOf(raw.reviewer),
    tickRequired: raw.tickRequired !== false, oneAiSentence: (raw.honestLine as string | undefined) ?? null,
    efmSha256: str(raw.efmSha256), lookListSha256: str(raw.lookListSha256),
    jobRecommendation: (raw.recommendation as SignoffView["jobRecommendation"] | undefined) ?? null,
    reasonRequired: raw.reasonRequired === true,
  };
}

/** GET /api/clients/{id}/reviewers: G sends roles[] per person. */
export function normalizeReviewers(raw: Obj): Reviewer[] {
  return ((raw.items as Obj[] | undefined) ?? []).map((r) => {
    const roles = Array.isArray(r.roles) ? (r.roles as string[]) : [];
    return { id: str(r.id), name: str(r.name), role: (r.role ?? (roles.includes("admin") ? "admin" : roles[0] ?? "reviewer")) as Role };
  });
}

/** Clients: G sends country "IN" | "US"; the page shows the country name. */
export function normalizeClient(raw: Obj, countryName: (code: string) => string): Client {
  return {
    id: str(raw.id), name: str(raw.name), country: countryName(str(raw.country)),
    industryGroup: raw.industryGroup as string | undefined, isSynthetic: raw.isSynthetic === true,
  };
}

/** GET /api/rules: {rules:[{key, value, default, applies, locked, canChange, …}], canEdit}. */
export type RuleState = { key: string; value: unknown; applies: "snapshot" | "live"; locked: boolean; canChange: boolean };
export function normalizeRules(raw: Obj): { rules: Record<string, RuleState>; canEdit: boolean } {
  const out: Record<string, RuleState> = {};
  for (const r of (Array.isArray(raw.rules) ? raw.rules : []) as Obj[]) {
    out[str(r.key)] = {
      key: str(r.key), value: r.value, applies: r.applies === "live" ? "live" : "snapshot",
      locked: r.locked === true, canChange: r.canChange !== false,
    };
  }
  return { rules: out, canEdit: raw.canEdit === true };
}

/** POST /api/jobs/drafts: G returns {job:{id, code, status, expiresAt}}. */
export function draftId(raw: Obj): string {
  const job = raw.job as Obj | undefined;
  return str(job?.id ?? raw.job_id);
}
