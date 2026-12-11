// Every API path the console calls, in one place (02 §19.5 / §19.6; action id in each comment).
// development-and-testing/tests/ui checks this list against the spec, and the Part E report lists it for Part G.

const e = encodeURIComponent;

/** The client dashboard app (apps/dashboard) for a path such as `/draft/<job id>` (D179). Set VITE_DASHBOARD_ORIGIN
 *  where it runs on another host; locally it is the dashboard dev server on :5174 of the same host. */
export function dashboardAppUrl(path: string): string {
  const set = (import.meta.env.VITE_DASHBOARD_ORIGIN as string | undefined) ?? "";
  return (set || `${location.protocol}//${location.hostname}:5174`) + path;
}

export const paths = {
  csrf: () => "/api/csrf",                                                     // auth.csrf
  authPassword: () => "/api/auth/password",                                   // auth.password
  authTotp: () => "/api/auth/totp",                                           // auth.totp
  logout: () => "/api/logout",                                                // auth.logout
  stepUp: () => "/api/auth/step-up",                                          // auth.stepUp (Part B; not used yet: sign-off sends password + code in signoff.approve per 02 §19.6)
  me: () => "/api/me",                                                        // me.get
  presence: () => "/api/presence",                                            // presence.checkin
  home: (filter: "mine" | "all", cursor?: string | null) =>
    `/api/home?filter=${filter}${cursor ? `&cursor=${e(cursor)}` : ""}`,       // home.get
  followupDone: (id: string) => `/api/followups/${e(id)}/done`,               // followup.done

  clients: () => "/api/clients",                                              // clients.list, clients.create
  dashboardStyles: (industry: string, what: string) =>                        // clients.dashboardStyles (09 §4.5)
    `/api/clients/dashboard-styles?industry=${encodeURIComponent(industry)}&what_they_do=${encodeURIComponent(what)}`,
  facts: (clientId: string) => `/api/clients/${e(clientId)}/facts`,
  client: (clientId: string) => `/api/clients/${e(clientId)}`,                 // clients.get
  clientStyle: (clientId: string) => `/api/clients/${e(clientId)}/dashboard-style`,  // clients.dashboardStyle
  clientSources: (clientId: string) => `/api/clients/${e(clientId)}/sources`, // clients.sources           // facts.list, facts.add
  reviewers: (clientId: string) => `/api/clients/${e(clientId)}/reviewers`,   // reviewers.candidates
  connectLinks: (clientId: string) => `/api/clients/${e(clientId)}/connect-links`, // connectLinks.create

  jobDrafts: () => "/api/jobs/drafts",                                        // jobs.createDraft
  jobs: () => "/api/jobs",                                                    // jobs.create
  job: (id: string) => `/api/jobs/${e(id)}`,                                  // jobs.get
  checklist: (id: string) => `/api/jobs/${e(id)}/checklist`,                  // checklist.draft
  uploads: (jobId: string) => `/api/jobs/${e(jobId)}/uploads`,                // uploads.create
  uploadPart: (uploadId: string, n: string) => `/api/uploads/${e(uploadId)}/parts/${e(n)}`, // part PUT (Part G local stack; URL comes from uploads.create)
  sources: () => "/api/sources",                                              // sources.catalog
  uploadComplete: (uploadId: string) => `/api/uploads/${e(uploadId)}/complete`, // uploads.complete
  file: (fileId: string) => `/api/files/${e(fileId)}`,                        // uploads.remove (DELETE)
  filesComplete: (id: string) => `/api/jobs/${e(id)}/files-complete`,         // jobs.filesComplete
  checkEveryNumber: (id: string) => `/api/jobs/${e(id)}/check-every-number`,  // jobs.checkEveryNumber
  scope: (id: string) => `/api/jobs/${e(id)}/scope`,                          // scope.get, scope.confirm
  releaseForAnalysis: (id: string) => `/api/jobs/${e(id)}/release-for-analysis`, // analysis.release
  technical: (id: string) => `/api/jobs/${e(id)}/technical`,                  // jobs.technical (Progress page)
  readingPlan: (fileId: string) => `/api/files/${e(fileId)}/recipe`,          // recipe.get
  intakeConfirm: (fileId: string) => `/api/files/${e(fileId)}/intake-confirm`,  // intake.confirm
  readingPlanConfirm: (id: string) => `/api/recipes/${e(id)}/confirm`,        // recipe.confirm
  columnMap: (fileId: string) => `/api/files/${e(fileId)}/column-map`,        // recipe.map
  uploadLinks: (id: string) => `/api/jobs/${e(id)}/upload-links`,             // uploadLinks.create
  uploadLinkOpen: (token: string) => `/api/upload-links/${e(token)}/open`,    // uploadLinks.open
  asks: () => "/api/asks",                                                    // asks.create
  cancel: (id: string) => `/api/jobs/${e(id)}/cancel`,                        // jobs.cancel
  withdraw: (id: string) => `/api/jobs/${e(id)}/publication/withdraw`,        // publications.withdraw

  questions: (id: string) => `/api/jobs/${e(id)}/questions`,                  // questions.list
  radar: (id: string) => `/api/jobs/${e(id)}/radar`,                          // radar.list
  solutions: (id: string) => `/api/jobs/${e(id)}/solutions`,                  // solutions.list
  forecasts: (id: string) => `/api/jobs/${e(id)}/forecasts`,                  // forecasts.list
  forecast: (id: string) => `/api/forecasts/${e(id)}`,                        // forecasts.get
  forecastBacktest: (id: string) => `/api/forecasts/${e(id)}/backtest?page=1`, // forecasts.backtest
  forecastImpacts: (id: string, include: "shown" | "all") => `/api/jobs/${e(id)}/forecast-impacts?include=${include}`, // forecasts.impacts
  forecastPreview: (impactId: string) => `/api/forecast-impacts/${e(impactId)}/preview`, // forecasts.actionPreview
  forecastEvents: (id: string) => `/api/jobs/${e(id)}/forecast-events`,       // forecasts.eventAdd
  forecastLastcheck: (id: string) => `/api/jobs/${e(id)}/forecast-lastcheck`, // forecasts.lastcheck
  sinceLastTime: (id: string) => `/api/jobs/${e(id)}/since-last-time`,       // rediagnosis.get
  beforeAfter: (id: string) => `/api/jobs/${e(id)}/before-after`,             // rediagnosis.report
  restatementConfirm: (id: string) => `/api/jobs/${e(id)}/restatements/confirm`, // rediagnosis.restatementConfirm
  clientRecheck: (id: string) => `/api/clients/${e(id)}/rediagnosis`,         // rediagnosis.plan
  recheckRestart: (id: string) => `/api/clients/${e(id)}/rediagnosis/restart`, // rediagnosis.restart
  externalSources: () => "/api/external/sources",                            // ext.sources.list
  externalRefresh: (id: string) => `/api/external/sources/${e(id)}/refresh`,  // ext.refresh
  references: (clientId: string) => `/api/clients/${e(clientId)}/references`, // ext.register
  solution: (id: string) => `/api/solutions/${e(id)}`,                        // solutions.get
  projection: (id: string, scenario: string | null, levers: Record<string, string>) =>
    `/api/solutions/${e(id)}/projection?${[scenario ? `scenario=${e(scenario)}` : "", ...Object.entries(levers).map(([k, v]) => `l.${e(k)}=${e(v)}`)].filter(Boolean).join("&")}`, // projection.preview
  buildChecks: (filter: "waiting" | "answered" | "all") => `/api/build-checks?filter=${filter}`, // buildChecks.list
  buildCheck: (id: string) => `/api/build-checks/${e(id)}`,                   // buildChecks.get
  buildCheckAnswer: (id: string) => `/api/build-checks/${e(id)}/answer`,      // buildCheck.answer
  buildCheckRemind: (id: string) => `/api/build-checks/${e(id)}/remind`,      // buildCheck.remind
  opportunities: (stage: string | null) => `/api/opportunities?stage=${e(stage ?? "")}`, // opportunities.list
  opportunityStage: (id: string) => `/api/opportunities/${e(id)}/stage`,     // opportunity.update
  answers: (id: string) => `/api/jobs/${e(id)}/answers`,                      // questions.answer
  questionsFinish: (id: string) => `/api/jobs/${e(id)}/questions/finish`,     // questions.finish
  labels: (id: string) => `/api/jobs/${e(id)}/labels`,                         // labels.decide
  escalationDecide: (id: string) => `/api/escalations/${e(id)}/decide`,       // escalation.decide
  issueJudge: (jobId: string, issueId: string) => `/api/jobs/${e(jobId)}/issues/${e(issueId)}/judge`, // issues.judge

  playbookSections: (id: string) => `/api/jobs/${e(id)}/playbook/sections`,   // playbook.sections
  playbookSection: (id: string, section: string) => `/api/jobs/${e(id)}/playbook/sections/${e(section)}`, // playbook.editText
  playbookUseAi: (id: string) => `/api/jobs/${e(id)}/playbook/use-ai`,   // playbook.useAi

  signoff: (id: string) => `/api/jobs/${e(id)}/signoff`,                      // signoff.view
  signoffApprove: (id: string) => `/api/jobs/${e(id)}/signoff/approve`,      // signoff.approve (web only)
  signoffSendBack: (id: string) => `/api/jobs/${e(id)}/signoff/send-back`,   // signoff.sendBack
  signoffRemind: (id: string) => `/api/jobs/${e(id)}/signoff/remind`,       // signoff.remind
  signoffLinkOpen: (token: string) => `/api/signoff-links/${e(token)}/open`, // signoffLinks.open (chat hand-off)

  ai: () => "/api/ai",                                                        // ai.status
  aiTest: () => "/api/ai/test",                                               // ai.test
  aiInstructions: (app: "claude_web" | "claude_code" | "chatgpt_web" | "codex") =>
    `/api/ai/instructions?app=${e(app)}`,                                      // ai.instructions
  aiDisconnect: () => "/api/ai/disconnect",                                   // ai.disconnect
  aiWork: () => "/api/ai-work",                                               // aiWork.mine
  aiWorkRelease: (taskId: string) => `/api/ai-work/${e(taskId)}/release`,    // aiWork.release
  team: () => "/api/team",                                                    // team.list
  teamPage: (cursor: string) => `/api/team?cursor=${e(cursor)}`,              // team.list (next page)
  teamChange: (userId: string) => `/api/team/${e(userId)}`,                   // team.change (confirm_seat = verify the plan)
  teamReleaseFor: (userId: string) => `/api/team/${e(userId)}/ai-work/release`, // aiWork.releaseFor
  teamInvite: () => "/api/team/invites",                                      // team.invite
  rules: () => "/api/rules",                                                  // rules.get, rules.update (PATCH)
  activity: (q: { outcome?: string; person?: string; cursor?: string | null }) =>
    `/api/audit?limit=20${q.outcome ? `&outcome=${e(q.outcome)}` : ""}${q.person ? `&person=${e(q.person)}` : ""}${q.cursor ? `&cursor=${e(q.cursor)}` : ""}`, // audit.query (Part D; alias /api/activity)
  activityExport: () => "/api/audit/export",                                  // audit.exportLink
} as const;
