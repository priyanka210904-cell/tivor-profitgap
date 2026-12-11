// Job (05 §6.4; development-and-testing/design/mockups-v3/job.html): header with trust, the 5-stage bar (Files → Checking →
// Analysing → Your review → Delivered) with the stage sentence, "What we need from you", scope confirm,
// results once delivered, files with trust/status in words and coverage lines, "That's all the files",
// "Check every number", and the folded "How we checked this" (the only `data-technical` region).
// One main button per state. Polls every 10 s while visible; redraws only when `version` changes.

import { h, mount, modal, toast, switchControl, quiet, formatDate, formatTime } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { dashboardAppUrl, paths } from "../api/paths";
import type { FileRow, Job, Need } from "../api/types";
import { normalizeJob } from "../api/normalize";
import type { Ctx } from "../app";
import { copy, technical } from "../copy.en";
import { addFilesModal } from "../upload";
import { errorState, etaSentence, loadingState, poll, stageBar, trustLabel } from "../ui";

const c = copy.job;

export function job(ctx: Ctx): () => void {
  const id = ctx.params.id;
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "s-page";
  let version = "";
  let lastStage = -1;
  mount(ctx.main, loadingState(copy.states.loadingJob));

  async function load(force = false): Promise<void> {
    const j = normalizeJob(await api.get<Record<string, unknown>>(paths.job(id)), ctx.me);
    if (!force && j.version && j.version === version) return;   // nothing changed: no flicker, focus stays
    version = j.version;
    draw(j);
  }

  function draw(j: Job): void {
    ctx.setTitle(j.clientName);
    ctx.setChatWords(copy.shell.chatWords.job(j.code ?? j.id));
    const isOwner = j.viewer?.isOwner ?? j.owner.id === ctx.me?.id;
    const isAdmin = j.viewer?.isAdmin ?? !!ctx.me?.roles.includes("admin");
    let primaryUsed = false;
    const mainBtn = (label: string, onClick: () => void): HTMLButtonElement => {
      const primary = !primaryUsed;
      primaryUsed = true;
      return h("button", { type: "button", class: primary ? "btn btn--primary s-big" : "btn btn--secondary s-big", "data-primary": primary || null, onclick: onClick }, label) as HTMLButtonElement;
    };
    const reload = () => { version = ""; void load(true).catch(() => undefined); };
    const openAdd = () => addFilesModal(j.id, () => void makeUploadLink(j.id), reload);

    /* header */
    const head = h("header", { class: "s-head" },
      h("a", { class: "s-back", href: "/" }, c.back),
      h("h1", {}, j.clientName),
      h("p", { class: "s-problem" }, j.problem),
      h("div", { class: "s-meta" }, trustLabel(j.trust, true)));

    /* progress */
    const sentence = j.aiWaiting ? copy.status.aiWaitSentence : `${j.stageNote || copy.stages.sentences[j.stage]} ${j.stage < 4 ? etaSentence(j.etaMin) : ""}`.trim();
    const live = h("p", { class: "s-now", "aria-live": lastStage !== -1 && lastStage !== j.stage ? "polite" : "off" },
      h("b", {}, `${copy.stages.names[j.stage]}:`), ` ${j.approved ? c.approvedNote(j.approved.by, formatTime(j.approved.at)) : sentence}`);
    lastStage = j.stage;
    const firstNeed = j.needs[0];
    const nextLine = j.nextStep && (!firstNeed || firstNeed.href !== j.nextStep.href)
      ? h("p", { class: "pg3-next s-next" }, h("b", {}, c.next), " ", h("a", { href: j.nextStep.href }, j.nextStep.text)) : null;
    const progress = h("section", { class: "s-section", "aria-label": copy.stages.label(j.stage, copy.stages.names[j.stage]) }, stageBar(j.stage), live, nextLine);

    /* what we need from you (not once delivered) */
    let needs: HTMLElement | null = null;
    if (!j.delivered) {
      const items: Need[] = j.needs.length ? j.needs
        : j.files.length === 0 && isOwner ? [{ type: "files", text: c.noFilesNeed, href: `/jobs/${j.id}#files` }] : [];
      const box = h("section", { class: "pg3-needs", "aria-labelledby": "need-t" }, h("h2", { id: "need-t" }, c.needsTitle));
      if (!items.length) {
        box.appendChild(h("p", { class: "pg3-needs__none" }, j.stage === 4 && !j.delivered && isOwner && j.reviewer ? c.waitingOn(j.reviewer.name) : c.nothing));
      } else {
        const actFor = (n: Need) => () => {
          if (n.type === "files" || n.type === "digital" || n.type === "files_missing") openAdd();
          else if (n.href.startsWith(`/jobs/${j.id}#`)) document.getElementById(n.href.split("#")[1])?.scrollIntoView();
          else ctx.navigate(n.href);
        };
        const list = h("ul", { class: "s-needs" });
        items.slice(0, 7).forEach((n) => list.appendChild(h("li", { "data-need": n.type },
          h("span", { class: "s-g", "aria-hidden": "true" }, "→"),
          h("span", { class: "s-needs__t" }, n.text, n.fileName ? h("span", { class: "s-needs__file" }, ` ${n.fileName}`) : null, " ", quiet(`${copy.needWords[n.type] ?? copy.needDefaultWord} →`, actFor(n))))));
        box.append(list, h("div", { class: "s-cta" }, mainBtn(`${copy.needWords[items[0].type] ?? copy.needDefaultWord} →`, actFor(items[0]))));
        if (j.missingMonths.length && isOwner) {
          box.appendChild(h("p", {}, quiet(c.goAhead, async () => {
            try { await api.post(paths.filesComplete(j.id), { accept_gaps: true }); toast(c.wentAhead); reload(); } catch (err) { toast(plain(err), "✕"); }
          })));
        }
      }
      needs = box;
    }

    /* scope confirm (Checking, not yet confirmed) */
    let scope: HTMLElement | null = null;
    if (j.scope && j.scope.ready && !j.scope.confirmed && j.stage <= 1) {
      // scope.get / scope.confirm (05 §6.4.4; CLAUDE.md §9.2 item 67): agreed areas listed (a weak fit unticked),
      // one tick box per difference with its one-line reason, "Change the list" adds up to 3 from the fixed list.
      const s = j.scope;
      const tick = (id: string, label: string, on: boolean, note?: string | null) => {
        const cb = h("input", { type: "checkbox", value: id, checked: on || null }) as HTMLInputElement;
        return { id, cb, el: h("label", { class: "s-scope__add" }, cb, label, note ? h("span", { class: "s-why" }, ` ${note}`) : null) };
      };
      const weak = s.agreed.filter((a) => !a.ticked).map((a) => tick(a.id, a.name, false, c.scopeWeak));
      const diffs = s.differences.map((d) => ({ ...tick(d.id, d.name, false, d.reason), by: d.proposedBy }));
      // Each difference sits under the reading that suggested it (the two lists can differ both ways).
      const bySource = [...new Set(diffs.map((d) => d.by))].flatMap((by) =>
        [h("p", {}, c.scopeSuggested(by)), ...diffs.filter((d) => d.by === by).map((d) => d.el)]);
      const others = s.others.map((a) => tick(a.id, a.name, false));
      const change = h("div", { class: "s-scope__more", hidden: true }, h("p", {}, c.scopeMax(s.maxAdd)), ...others.map((x) => x.el));
      const body = h("div", { class: "s-card s-card--strong", id: "scope", "data-action": "job#scope" },
        h("p", {}, c.scopeLede),
        ...(j.filesComplete ? [] : [h("p", { class: "s-why" }, c.scopeAlsoFiles)]),
        h("ul", { class: "s-scope" }, ...s.agreed.filter((a) => a.ticked).map((a) => h("li", {}, a.name))),
        ...weak.map((x) => x.el),
        ...(s.differences.length ? bySource : [h("p", {}, c.scopeAgreed)]), change);
      if (s.canConfirm && isOwner) {
        const choices = () => Object.fromEntries([...weak, ...diffs].map((x) => [x.id, x.cb.checked ? "include" : "leave_out"]));
        const confirmBtn = mainBtn(c.scopeYes, async () => {
          try {
            await api.post(paths.scope(j.id), { choices: choices(), add: others.filter((x) => x.cb.checked).map((x) => x.id) });
            toast(c.scopeSaved); reload();
          } catch (err) { toast(plain(err), "✕"); }
        });
        confirmBtn.setAttribute("data-action", "job#scope-confirm");
        body.appendChild(h("div", { class: "s-actions" }, confirmBtn,
          quiet(c.scopeChange, () => { change.hidden = !change.hidden; })));
      }
      scope = h("section", { class: "s-section", "aria-labelledby": "scope-t" }, h("h2", { id: "scope-t" }, c.scopeTitle), body);
    }

    /* release the checked numbers (analysis.release; step 10 gate A01-A05 and S08): a Reviewer or Admin who is not
       the job owner releases the job's current locked version before the analysis starts (rule W3) */
    let release: HTMLElement | null = null;
    if (j.release) {
      const r = j.release;
      const body = h("div", { class: "s-card s-card--strong", id: "release", "data-action": "job#release" },
        h("p", {}, c.releaseLede), r.confirmNames ? h("p", { class: "s-why" }, c.releaseNames) : null);
      if (r.canRelease) {
        const btn = mainBtn(c.releaseYes, async () => {
          try { await api.post(paths.releaseForAnalysis(j.id), { version: r.version }); toast(c.releaseDone); reload(); } catch (err) { toast(plain(err), "✕"); }
        });
        btn.setAttribute("data-action", "job#release");
        body.appendChild(h("div", { class: "s-actions" }, btn));
      } else if (r.blockedReason) {
        body.appendChild(h("p", { class: "s-why" }, r.blockedReason));
      }
      release = h("section", { class: "s-section", "aria-labelledby": "release-t" }, h("h2", { id: "release-t" }, c.releaseTitle), body);
    }

    /* results (Delivered only) */
    let results: HTMLElement | null = null;
    if (j.stage === 4 && j.delivered) {
      const d = j.delivered;
      primaryUsed = true;
      results = h("section", { class: "s-section", "aria-labelledby": "res-t" },
        h("h2", { id: "res-t", class: "sr-only" }, c.resultsTitle),
        h("div", { class: "s-deliver" },
          h("a", { class: "s-dcard s-dcard--main", href: d.dashboardUrl, target: "_blank", rel: "noopener", "data-primary": true },
            h("span", { class: "s-dcard__t" }, c.openDashboard), h("span", { class: "s-dcard__s" }, c.dashboardWhy),
            j.trust === "unverified" ? h("span", { class: "s-dcard__s" }, c.unverifiedNote) : null),
          h("div", { class: "s-dcard" },
            h("span", { class: "s-dcard__t" }, c.downloadPlaybook), h("span", { class: "s-dcard__s" }, c.playbookWhy),
            h("span", { class: "s-dcard__links" }, h("a", { href: d.playbookDocxUrl, download: true }, c.word), h("a", { href: d.playbookPdfUrl, download: true }, c.pdf)))),
        h("p", { class: "s-why" }, c.checkedOutside(formatTime(d.lockedCheckedAt))),
        d.emailDraftUrl ? h("p", { class: "s-why" }, `${c.emailReady} `, h("a", { href: d.emailDraftUrl }, c.openDraft)) : null,
        // 11 §7.8: a re-check opens New job with the client, a copy of the problem and a link to this job
        h("p", { class: "s-why" }, h("a", { href: `/new?client=${encodeURIComponent(j.clientId)}&recheck=${encodeURIComponent(j.id)}`, "data-act": "start-recheck" }, c.startRecheck)));
    }

    /* files */
    const fileList = h("ul", { class: "s-files" });
    const fileRow = (f: FileRow) => h("li", { class: "s-file", "data-file-status": f.status },
      h("div", { class: "s-file__name" }, f.name, h("span", { class: "s-file__kind" }, f.kind),
        f.doc_read_directly ? h("span", { class: "s-file__kind" }, c.docTag) : null,
        f.dataType !== 5 ? h("span", { class: "s-file__kind" }, f.versions === 2 ? c.twoVersionsTag : c.oneVersionTag) : null),
      h("div", { class: "s-file__status" }, h("span", { class: "s-g", "aria-hidden": "true" }, c.statusGlyph[f.status] ?? "…"), h("span", { class: "sr-only" }, `${c.sr[f.status] ?? ""}: `), ` ${f.note}`),
      f.coverage ? h("p", { class: "s-file__note s-file__ai" }, f.coverage.text) : null);
    j.files.slice(0, 7).forEach((f) => fileList.appendChild(fileRow(f)));
    const moreFiles = j.files.length > 7 ? quiet(c.showMore(j.files.length - 7), (e) => { j.files.slice(7).forEach((f) => fileList.appendChild(fileRow(f))); (e.currentTarget as HTMLElement).remove(); }) : null;
    const allFiles = j.files.length && !j.filesComplete && isOwner && j.stage === 0
      ? h("div", { class: "s-allfiles" }, mainBtn(c.allFiles, async () => {
          try { await api.post(paths.filesComplete(j.id), { accept_gaps: false }); toast(c.allFilesDone); reload(); } catch (err) { toast(plain(err), "✕"); }
        }), h("p", { class: "s-why" }, c.allFilesNote))
      : null;
    const checkAll = j.canChangeCheckEveryNumber && j.stage < 4
      ? switchControl(c.checkAll, c.checkAllHelp, j.checkEveryNumber, async (on) => {
          try { await api.post(paths.checkEveryNumber(j.id), { on }); toast(on ? c.checkAllOn : c.checkAllOff); reload(); } catch (err) { toast(plain(err), "✕"); }
        })
      : null;
    const files = h("section", { class: "s-section", id: "files", "aria-labelledby": "files-t" },
      allFiles,
      h("div", { class: "s-fhead" }, h("h2", { id: "files-t" }, c.filesTitle(String(j.files.length))), checkAll),
      j.coverageSummary ? h("p", { class: "s-why" }, j.coverageSummary) : null,
      j.files.length ? fileList : h("p", { class: "s-nothing" }, c.noFiles),
      moreFiles,
      j.stage < 4 ? h("p", { class: "s-more" }, quiet(c.addMore, openAdd)) : null);

    /* "Also worth your attention" (05 §6.4.9 card 3; action radar.list, data-action job#radar): Analysing onwards,
       folded; loads on first open. Words and figures come from the server as display strings. */
    const notAsked = j.stage >= 3 ? notAskedCard(j.id) : null;
    /* "Making the fixes stick" (CLAUDE.md §9.2 items 118, 121; action solutions.list, data-action job#solutions):
       Analysing onwards, folded; loads on first open; each fix opens its own page. */
    const fixes = j.stage >= 3 ? fixesCard(j.id) : null;
    /* "What's coming" (15-FORECAST-TEAM §13.3; action forecasts.list, data-action job#whats-coming): Analysing
       onwards, folded; loads on first open. Team view: shown and held-back impacts; figures are server strings. */
    const coming = j.stage >= 2 ? whatsComingCard(j.id) : null;
    /* "Since last time" (change request 2026-11-22 A-11, 05 §6.4.10; action rediagnosis.get, data-action
       job#since-last-time): quarterly re-check jobs, Analysing onwards, folded; loads on first open. */
    const since = j.stage >= 2 ? sinceCard(j.id, reload, j, isOwner || isAdmin) : null;
    /* Dashboard line (05 §6.4.9 item 5; D179): from the end of step 12b until approval. The editor (6.13) is not
       built yet, so the server sends canEdit false and the link opens the read-only draft. */
    const de = j.dashboardEdit;
    const dashLine = de && de.available ? h("section", { class: "s-section" },
      h("p", {}, de.canEdit ? c.dashReady : c.dashReadyView, " ",
        h("a", { class: "quiet", href: dashboardAppUrl(de.href), target: "_blank", rel: "noopener" },
          de.canEdit ? c.dashChange : c.dashSee)),
      de.changes ? h("p", { class: "s-why" }, de.changes) : null) : null;

    /* how we checked this — the one data-technical region */
    const how = h("details", { class: "s-how", id: "how" },
      h("summary", {}, c.howTitle, h("span", { class: "s-how__sub" }, c.howSub)),
      h("div", { class: "s-how__body", "data-technical": true },
        h("p", { class: "s-how__intro" }, copy.how.intro(j.aiName ?? copy.how.teamAi)),
        h("div", { class: "s-three" }, h("p", { class: "s-how__intro" }, copy.how.threeWays)),
        ...j.files.map((f) => h("div", { class: "s-hfile" },
          h("h3", {}, f.name),
          h("ul", { class: "s-checks" }, ...c.checks.map((chk, i) => {
            const v = f.checks[i]?.value;
            const notPossible = !f.checks[i]?.pending && !!f.checks[i]?.why;   // a pending check also carries a why
            const g = v === true ? "✓" : v === false ? (f.status === "cannot" ? "✕" : "!") : notPossible ? "–" : "…";
            const sr = v === true ? c.checkPassed : v === false ? c.checkLook : notPossible ? c.checkNotPossible : c.checkNotDone;
            return h("li", {}, h("span", { class: "s-g", "aria-hidden": "true" }, g), h("span", { class: "s-c__t" }, h("span", { class: "sr-only" }, `${sr}: `), chk.title),
              h("span", { class: "s-c__w" }, f.checks[i]?.why || chk.why));
          })),
          f.coverage ? h("p", { class: "s-hfile__ai" }, f.coverage.text) : null)),
        h("div", { class: "s-problems" }, h("h3", {}, c.problemsTitle),
          j.problems.length ? h("ul", {}, ...j.problems.map((p) => h("li", {}, p))) : h("p", {}, j.stage >= 3 ? c.noProblemsDone : c.noProblems)),
        h("p", { class: "s-tech" }, c.facts(`${formatDate(j.started)}, ${formatTime(j.started)}`)),
        h("div", { class: "s-gloss" }, h("h3", {}, technical.glossaryTitle),
          h("dl", {}, ...technical.glossary.flatMap(([t, d]) => [h("dt", {}, t), h("dd", {}, d)])))));
    // "Technical details (for specialists)" (/jobs/:id/technical) and "See the numbers" (Explore) are later screens;
    // their links are added with those pages so no link here leads nowhere (UI-10).
    if (ctx.hash === "how") (how as HTMLDetailsElement).open = true;

    /* footer links */
    const foot = h("section", { class: "s-section s-footlinks" },
      h("a", { class: "quiet", href: `/jobs/${j.id}/progress`, "data-action": "job#progress" }, c.progressLink),
      quiet(c.ask, () => askModal(j.id)),
      // "Delete" is jobs.cancel: the job leaves every list (home.py HIDDEN) and its work stops; nothing is erased
      isAdmin && j.stage < 4 ? quiet(c.cancel, () => reasonModal(c.cancel, c.cancelBody, c.cancelDo, (reason) => api.post(paths.cancel(j.id), { reason }), c.cancelled, () => ctx.navigate("/")), { "data-action": "job#cancel" }) : null,
      (isAdmin || isOwner) && j.stage === 4 ? quiet(c.withdraw, () => reasonModal(c.withdraw, c.withdrawBody, c.withdrawDo, (reason) => api.post(paths.withdraw(j.id), { reason }), c.withdrawn, reload)) : null);



    const focused = document.activeElement?.id;
    mount(ctx.main, head, progress, needs, scope, release, results, since, notAsked, coming, fixes, dashLine, files, h("section", { class: "s-section" }, how), foot);
    if (focused) document.getElementById(focused)?.focus();
    if (ctx.hash === "how") how.scrollIntoView();
  }

  async function makeUploadLink(jobId: string): Promise<void> {
    try {
      const res = await api.post<{ link?: string; url?: string }>(paths.uploadLinks(jobId), {});
      const r = { url: res.link ?? res.url ?? "" };   // G returns {link, expires_at, note}
      modal({
        title: c.uploadLink, closeLabel: copy.shell.close,
        body: [h("p", {}, c.uploadLinkReady), h("p", {}, h("code", { style: "overflow-wrap:anywhere" }, r.url))],
        actions: [{ label: c.copyLink, primary: true, onClick: async () => { try { await navigator.clipboard.writeText(r.url); toast(copy.newJob.copied); } catch { /* shown above */ } } }],
      });
    } catch (err) { toast(plain(err), "✕"); }
  }

  load(true).catch((err) => errorState(ctx.main, copy.states.couldNotLoadJob, err, () => void load(true).catch(() => undefined)));
  const onHash = () => { if (location.hash === "#how") { const d = document.getElementById("how") as HTMLDetailsElement | null; if (d) { d.open = true; d.scrollIntoView(); } } };
  window.addEventListener("hashchange", onHash);
  const stop = poll(() => load());
  return () => { stop(); window.removeEventListener("hashchange", onHash); };
}

type NotAskedRow = { id: string; headline?: string; why?: string; next?: string; who?: string; isForecast?: boolean;
  statusText?: string; proof?: { display?: string; label?: string; printed?: string; source?: string }[] };

function notAskedCard(jobId: string): HTMLElement {
  const body = h("div", { class: "s-how__body" }, h("p", {}, c.notAskedLoading));
  let loaded = false;
  const box = h("details", { class: "s-how", id: "not-asked", "data-action": "job#radar" },
    h("summary", {}, c.notAskedTitle, h("span", { class: "s-how__sub" }, c.notAskedSub)), body) as HTMLDetailsElement;
  box.addEventListener("toggle", async () => {
    if (!box.open || loaded) return;
    loaded = true;
    try {
      const res = await api.get<{ intro: string; note: string; items: NotAskedRow[] }>(paths.radar(jobId));
      mount(body, h("p", { class: "s-why" }, res.intro || c.notAskedIntro),
        res.items.length ? h("ul", { class: "s-checks" }, ...res.items.map((i) => h("li", { "data-item": i.id },
          h("p", {}, i.isForecast ? h("b", {}, `${c.notAskedForecast}: `) : null, h("b", {}, i.headline ?? "")),
          i.statusText ? h("p", { class: "s-why" }, i.statusText) : null,
          i.why ? h("p", {}, `${c.notAskedWhy} ${i.why}`) : null,
          i.proof?.length ? h("p", { class: "s-why" }, `${c.notAskedProof} `,
            i.proof.map((p) => p.display ?? [p.label, p.printed, p.source].filter(Boolean).join(", ")).join("; ")) : null,
          i.next ? h("p", {}, `${c.notAskedNext} ${i.next}`, i.who ? ` (${c.notAskedWho} ${i.who})` : "") : null)))
          : h("p", {}, res.note));
    } catch (err) { loaded = false; mount(body, h("p", { role: "alert" }, plain(err))); }
  });
  return h("section", { class: "s-section" }, box);
}

type FixRow = { solutionId: string; name: string | null; statusLabel?: string; clientVisible: boolean; kindLabels?: string[] };

type SinceRow = { metricId: string; name: string; comparable: boolean; sentence: string; direction?: string | null };
type SinceView = { isRecheck: boolean; note?: string; whatNotWhy?: string; projectionLine?: string;
  views?: { view: string; title: string; rows: SinceRow[] }[];
  fixes?: { actionId: string; ownerRole?: string; doneOn?: string; projected?: { to?: string } | null;
    measured?: { before?: string; after?: string; change?: string; wording?: string } | null; measuredText?: string | null }[];
  restatements?: { metricId: string; period: string; before: string; after: string; confirmed: boolean }[];
  newProblems?: unknown[]; industry?: { line: string }[];
  forecastCheck?: { title: string; summary?: string | null; note?: string;
    forecasts?: { period: string; resultText: string }[]; impacts?: { period: string; resultText: string }[] } };

function sinceCard(jobId: string, reload: () => void, j?: Job, canAdd = false): HTMLElement {
  const s = copy.since;
  const body = h("div", { class: "s-how__body" }, h("p", {}, s.loading));
  let loaded = false;
  const box = h("details", { class: "s-how", id: "since-last-time", "data-action": "job#since-last-time" },
    h("summary", {}, s.title, h("span", { class: "s-how__sub" }, s.sub)), body) as HTMLDetailsElement;
  const draw = async (): Promise<void> => {
    const v = await api.get<SinceView>(paths.sinceLastTime(jobId));
    if (!v.isRecheck) { mount(body, h("p", {}, v.note ?? s.notRecheck)); return; }
    const parts: HTMLElement[] = [h("p", { class: "s-why" }, v.whatNotWhy ?? "")];
    for (const view of v.views ?? []) {
      parts.push(h("h3", {}, view.title), h("ul", { class: "s-checks" }, ...view.rows.map((r) =>
        h("li", { "data-metric": r.metricId, "data-direction": r.direction ?? "none" }, r.sentence))));
    }
    if ((v.fixes ?? []).length) {
      parts.push(h("h3", {}, s.fixesTitle), h("ul", { class: "s-checks" }, ...(v.fixes ?? []).map((f) => h("li", { "data-action-id": f.actionId },
        `${f.ownerRole ?? ""} (${f.doneOn ?? ""}): `, f.projected ? h("em", {}, `${s.targetLabel} ${f.projected.to ?? ""}`) : null, " · ",
        f.measured ? `${s.measured} ${f.measured.before ?? ""} → ${f.measured.after ?? ""} (${f.measured.change ?? ""}, ${f.measured.wording ?? ""})` : (f.measuredText ?? "")))),
        h("p", { class: "s-why" }, v.projectionLine ?? ""));
    }
    if ((v.restatements ?? []).length) {
      parts.push(h("h3", {}, s.restatedTitle), h("p", { class: "s-why" }, s.restatedIntro),
        h("ul", { class: "s-checks" }, ...(v.restatements ?? []).map((r) => h("li", {},
          `${r.metricId}, ${r.period}: ${r.before} → ${r.after} `,
          r.confirmed ? h("span", {}, s.confirmed) : quiet(s.confirm, async () => {
            try { await api.post(paths.restatementConfirm(jobId), { metric_id: r.metricId, period: r.period }); toast(s.confirmed); reload(); }
            catch (err) { toast(plain(err)); }
          })))));
    }
    if ((v.newProblems ?? []).length) parts.push(h("p", {}, s.newProblems((v.newProblems ?? []).length)));
    // A-13: "How our last forecast did" (whats_coming lastcheck view): the server's words; misses shown like hits
    const fc = v.forecastCheck;
    if (fc) {
      const items = [...(fc.forecasts ?? []), ...(fc.impacts ?? [])];
      parts.push(h("div", { "data-forecast-check": "" }, h("h3", {}, fc.title),
        fc.summary ? h("p", {}, fc.summary) : null,
        items.length ? h("ul", { class: "s-checks" }, ...items.map((x) => h("li", {}, `${x.period}: ${x.resultText}`))) : null,
        h("p", { class: "s-why" }, fc.note ?? "")));
    }
    if ((v.industry ?? []).length) parts.push(h("h3", {}, s.industryTitle), ...(v.industry ?? []).map((b) => h("p", {}, b.line)));
    if (j && canAdd) {
      const metrics = (v.views ?? []).flatMap((x) => x.rows).filter((r, i, all) => all.findIndex((o) => o.metricId === r.metricId) === i);
      parts.push(h("p", { class: "s-more" }, quiet(s.refAdd, () => void referenceModal(j, metrics, () => { loaded = false; void draw(); }),
        { "data-action": "job#reference-add" })));
    }
    const report = h("p", { class: "s-why", "aria-live": "polite" });
    parts.push(h("p", { class: "s-more", "data-action": "job#before-after" }, quiet(s.reportTitle, async () => {
      try {
        const r = await api.get<{ report: { pdf: string; createdAt: string } | null; note?: string }>(paths.beforeAfter(jobId));
        mount(report, r.report ? `${s.reportTitle}: ${r.report.pdf} (${formatDate(r.report.createdAt)})` : (r.note ?? ""));
      } catch (err) { mount(report, plain(err)); }
    })), report);
    mount(body, ...parts);
  };
  box.addEventListener("toggle", async () => {
    if (!box.open || loaded) return;
    loaded = true;
    try { await draw(); } catch (err) { loaded = false; mount(body, h("p", { role: "alert" }, plain(err))); }
  });
  return h("section", { class: "s-section" }, box);
}

/* ext.register (add-on 03 C-10/C-11): a public figure from a table already uploaded to this job. There is no value
   field: the server reads the cell twice and records the figure only when both readings agree. */
async function referenceModal(j: Job, metrics: SinceRow[], after: () => void): Promise<void> {
  const s = copy.since;
  type Src = { sourceId: string; publisher: string; how: string; status: string };
  const all = (await api.get<{ sources: Src[] }>(paths.externalSources())).sources;
  const sources = all.filter((x) => x.how !== "fetched by code" && x.status === "approved");
  const files = j.files.filter((f) => /\.(xlsx|xlsm|xls|csv|tsv)$/i.test(f.name));
  const field = (id: string, label: string, el: HTMLElement) => h("div", { class: "pg3-field" }, h("label", { for: id }, label), el);
  const select = (id: string, opts: [string, string][]) => h("select", { id }, ...opts.map(([v, t]) => h("option", { value: v }, t))) as HTMLSelectElement;
  const input = (id: string, type = "text", extra: Record<string, string> = {}) => h("input", { id, type, ...extra }) as HTMLInputElement;
  if (!files.length || !sources.length) {
    modal({ title: s.refTitle, closeLabel: copy.shell.close, body: [h("p", {}, !files.length ? s.refNoFiles : s.refNoSources)], actions: [{ label: copy.shell.close }] });
    return;
  }
  const file = select("ref-file", files.map((f) => [f.id, f.name]));
  const source = select("ref-source", sources.map((x) => [x.sourceId, x.publisher]));
  const metric = select("ref-metric", metrics.map((m) => [m.metricId, m.name]));
  const unit = select("ref-unit", [["percent", "percent"], ["US dollars", "US dollars"], ["rupees", "rupees"], ["count", "count"], ["ratio", "ratio"]]);
  const label = input("ref-label", "text", { maxlength: "120" });
  const period = input("ref-period", "text", { maxlength: "10", inputmode: "numeric" });
  const downloaded = input("ref-downloaded", "date");
  const sheet = input("ref-sheet", "text", { maxlength: "80" });
  const cell = input("ref-cell", "text", { maxlength: "12" });
  const line = input("ref-line", "text", { maxlength: "9", inputmode: "numeric" });
  const col = input("ref-field", "text", { maxlength: "4", inputmode: "numeric" });
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  const isCsv = () => /\.(csv|tsv)$/i.test(files.find((f) => f.id === file.value)?.name ?? "");
  const where = h("div", {});
  const drawWhere = () => mount(where, ...(isCsv() ? [field("ref-line", s.refLine, line), field("ref-field", s.refField, col)]
    : [field("ref-sheet", s.refSheet, sheet), field("ref-cell", s.refCell, cell)]));
  file.addEventListener("change", drawWhere);
  drawWhere();
  modal({
    title: s.refTitle, closeLabel: copy.shell.close, wide: true,
    body: [h("p", {}, s.refIntro), field("ref-file", s.refFile, file), field("ref-source", s.refSource, source),
      field("ref-metric", s.refMetric, metric), field("ref-label", s.refLabel, label), field("ref-period", s.refPeriod, period),
      field("ref-unit", s.refUnit, unit), field("ref-downloaded", s.refDownloaded, downloaded), where, err],
    actions: [{ label: copy.shell.cancel }, {
      label: s.refDo, primary: true,
      onClick: async () => {
        const place = isCsv() ? { line: line.value.trim(), field: col.value.trim() } : { sheet: sheet.value.trim(), cell: cell.value.trim() };
        const body = { file_id: file.value, source_id: source.value, client_metric: metric.value, label: label.value.trim(),
          period: period.value.trim(), unit: unit.value, downloaded_on: downloaded.value, ...place };
        if (Object.values(body).some((x) => !x)) { err.textContent = s.refMissing; return false; }
        try {
          const r = await api.post<{ label: string; printed: string }>(paths.references(j.clientId), body);
          toast(s.refDone(r.label, r.printed)); after();
        } catch (e) { err.textContent = plain(e); return false; }
      },
    }],
  });
}

function fixesCard(jobId: string): HTMLElement {
  const f = copy.fixes;
  const body = h("div", { class: "s-how__body" }, h("p", {}, f.loading));
  let loaded = false;
  const box = h("details", { class: "s-how", id: "fixes", "data-action": "job#solutions" },
    h("summary", {}, f.jobBoxTitle, h("span", { class: "s-how__sub" }, f.jobBoxSub)), body) as HTMLDetailsElement;
  box.addEventListener("toggle", async () => {
    if (!box.open || loaded) return;
    loaded = true;
    try {
      const res = await api.get<{ ready: boolean; note: string; solutions: FixRow[] }>(paths.solutions(jobId));
      mount(body, h("p", { class: "s-why" }, f.jobBoxIntro),
        res.solutions.length ? h("ul", { class: "s-checks" }, ...res.solutions.map((x) => h("li", { "data-fix": x.solutionId },
          h("p", {}, h("b", {}, x.name ?? ""), " ", h("a", { href: `/solutions/${encodeURIComponent(x.solutionId)}` }, f.jobBoxOpen)),
          h("p", { class: "s-why" }, [x.statusLabel, x.clientVisible ? f.shown : f.notShown, (x.kindLabels ?? []).join(" · ")].filter(Boolean).join(" · ")))))
          : h("p", {}, res.ready ? (res.note || f.jobBoxEmpty) : f.notReady));
    } catch (err) { loaded = false; mount(body, h("p", { role: "alert" }, plain(err))); }
  });
  return h("section", { class: "s-section" }, box);
}

type WcSeries = { forecastId: string; label: string; status: string; methodLine?: string; trackRecord?: string;
  rangeSummary?: string; cant?: { title: string; reasonText?: string; fix?: string } };
type WcAction = { actionKey: string; text: string; who?: string; by?: string; effect?: string };
type WcImpact = { impactId: string; label: string; severityLabel?: string; headline?: string; title?: string;
  facts?: { when?: string; howLikely?: string; howBig?: string }; actions?: WcAction[]; reasonText?: string; howLikely?: string };
type WcPoint = { periodLabel: string; low: string; middle: string; high: string; rough: boolean };
type WcMethod = { method: string; plain?: string; chosen: boolean; typicalMiss?: string };

function whatsComingCard(jobId: string): HTMLElement {
  const w = copy.whatsComing;
  const body = h("div", { class: "s-how__body" }, h("p", {}, w.loading));
  let loaded = false;
  const box = h("details", { class: "s-how", id: "whats-coming", "data-action": "job#whats-coming" },
    h("summary", {}, w.title, h("span", { class: "s-how__sub" }, w.sub)), body) as HTMLDetailsElement;
  const quietBtn = (attrs: Record<string, string>, label: string, onclick: () => void) =>
    h("button", { type: "button", class: "pg3-btn pg3-btn--quiet", ...attrs, onclick }, label);
  const seriesRow = (s: WcSeries): HTMLElement => {
    const more = h("div", {});
    const open = async (path: string, draw: (r: Record<string, unknown>) => HTMLElement) => {
      try { mount(more, draw(await api.get<Record<string, unknown>>(path))); } catch (err) { mount(more, h("p", { role: "alert" }, plain(err))); }
    };
    if (s.status !== "forecast") {
      return h("li", { "data-series": s.forecastId }, h("p", {}, h("b", {}, `${w.cant}: ${s.label}`)),
        s.cant?.reasonText ? h("p", { class: "s-why" }, s.cant.reasonText) : null, s.cant?.fix ? h("p", {}, s.cant.fix) : null);
    }
    const details = () => open(paths.forecast(s.forecastId), (r) => {
      const points = ((r.forecast ?? {}) as { points?: WcPoint[] }).points ?? [];
      return h("ul", { class: "s-checks" }, ...points.map((p) =>
        h("li", {}, `${p.periodLabel}: ${p.low} – ${p.high} (${w.middle} ${p.middle})${p.rough ? ` · ${w.rough}` : ""}`)));
    });
    const tested = () => open(paths.forecastBacktest(s.forecastId), (r) => {
      const ms = (r.methods ?? []) as WcMethod[];
      return h("div", { "data-technical": true }, h("p", {}, h("b", {}, w.tested)), h("p", { class: "s-why" }, String(r.note ?? "")),
        h("ul", { class: "s-checks" }, ...ms.map((m) => h("li", {}, `${m.chosen ? "✓ " : ""}${m.plain ?? m.method} · ${m.typicalMiss ?? ""}`))));
    });
    return h("li", { "data-series": s.forecastId },
      h("p", {}, h("b", {}, `${s.label} · ${w.chip}`)),
      s.rangeSummary ? h("p", {}, s.rangeSummary) : null,
      s.trackRecord ? h("p", { class: "s-why" }, s.trackRecord) : null,
      s.methodLine ? h("p", { class: "s-why" }, s.methodLine) : null,
      h("p", { class: "s-more" }, quietBtn({ "data-action": "job#forecast" }, w.details, details), " ", quietBtn({ "data-action": "job#forecast-backtest" }, w.tested, tested)),
      more);
  };
  const actionRow = (impactId: string, a: WcAction): HTMLElement => {
    const out = h("p", { class: "s-why", "aria-live": "polite" });
    const pick = h("select", { "aria-label": w.scenario },
      ...w.scenarios.map(([v, t]) => h("option", { value: v, selected: v === "expected" ? true : undefined }, t))) as HTMLSelectElement;
    const work = async () => {
      try {
        const r = await api.post<{ howLikely: string; when?: string; howBig?: string; label: string }>(
          paths.forecastPreview(impactId), { actions: [{ action_key: a.actionKey, scenario: pick.value }] });
        out.textContent = `${r.label}: ${r.howLikely}${r.when ? ` · ${w.when} ${r.when}` : ""}${r.howBig ? ` · ${w.big} ${r.howBig}` : ""}. ${w.nothingSaved}`;
      } catch (err) { out.textContent = plain(err); }
    };
    return h("div", { class: "s-fix" },
      h("p", {}, a.text, a.who ? ` (${w.who} ${a.who}${a.by ? `; ${w.by} ${a.by}` : ""})` : ""),
      a.effect ? h("p", { class: "s-why" }, a.effect) : null,
      h("p", { class: "s-more" }, `${w.tryValues}: `, pick, " ", quietBtn({ "data-action": "job#forecast-preview" }, w.work, work)),
      out);
  };
  const impactRow = (i: WcImpact): HTMLElement => h("li", { "data-impact": i.impactId },
    h("p", {}, h("b", {}, `${i.severityLabel ?? ""} · ${i.label} · ${i.headline ?? ""}`)),
    h("p", {}, `${w.when} ${i.facts?.when ?? ""} · ${w.likely} ${i.facts?.howLikely ?? ""}`),
    i.facts?.howBig ? h("p", {}, `${w.big} ${i.facts.howBig}`) : null,
    ...(i.actions ?? []).map((a) => actionRow(i.impactId, a)));
  box.addEventListener("toggle", async () => {
    if (!box.open || loaded) return;
    loaded = true;
    try {
      const [list, imp] = await Promise.all([
        api.get<{ ready: boolean; note: string; series: WcSeries[] }>(paths.forecasts(jobId)),
        api.get<{ impacts: WcImpact[]; heldBack: WcImpact[] }>(paths.forecastImpacts(jobId, "all"))]);
      const last = h("div", {});
      const lastCheck = async () => {
        try {
          const r = await api.get<{ summary?: string; note: string }>(paths.forecastLastcheck(jobId));
          mount(last, h("p", {}, r.summary ?? ""), h("p", { class: "s-why" }, r.note));
        } catch (err) { mount(last, h("p", { role: "alert" }, plain(err))); }
      };
      mount(body,
        list.ready ? null : h("p", {}, w.notReady),
        list.series.length ? h("div", {}, h("p", {}, h("b", {}, w.forecasts)), h("ul", { class: "s-checks" }, ...list.series.map(seriesRow))) : null,
        h("div", { "data-action": "job#forecast-impacts" }, h("p", {}, h("b", {}, w.impacts)),
          imp.impacts.length ? h("ul", { class: "s-checks" }, ...imp.impacts.map(impactRow)) : h("p", {}, w.none)),
        imp.heldBack.length ? h("div", {}, h("p", {}, h("b", {}, w.heldBack)), h("ul", { class: "s-checks" },
          ...imp.heldBack.map((i) => h("li", { "data-impact": i.impactId }, h("p", {}, `${i.title ?? ""} · ${i.howLikely ?? ""}`),
            h("p", { class: "s-why" }, i.reasonText ?? ""))))) : null,
        h("p", { class: "s-more" }, quietBtn({ "data-action": "job#forecast-lastcheck" }, w.lastTime, lastCheck), " ",
          quietBtn({ "data-action": "job#add-known-event" }, w.addEvent, () => knownEventModal(jobId))),
        last);
    } catch (err) { loaded = false; mount(body, h("p", { role: "alert" }, plain(err))); }
  });
  return h("section", { class: "s-section" }, box);
}

function knownEventModal(jobId: string): void {
  const w = copy.whatsComing;
  const sel = (id: string, opts: [string, string][]) => h("select", { id }, ...opts.map(([v, t]) => h("option", { value: v }, t))) as HTMLSelectElement;
  const kind = sel("ev-kind", w.kinds);
  const dir = sel("ev-dir", w.directions);
  const amount = h("input", { id: "ev-amount", inputmode: "decimal", maxlength: "30" }) as HTMLInputElement;
  const date = h("input", { id: "ev-date", type: "date" }) as HTMLInputElement;
  const label = h("input", { id: "ev-label", maxlength: "120" }) as HTMLInputElement;
  const oneOff = h("input", { id: "ev-oneoff", type: "checkbox" }) as HTMLInputElement;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  const field = (id: string, text: string, el: HTMLElement) => h("div", { class: "pg3-field" }, h("label", { for: id }, text), el);
  modal({
    title: w.addEvent, closeLabel: copy.shell.close,
    body: [h("p", {}, w.addEventBody), field("ev-kind", w.kind, kind), field("ev-dir", w.direction, dir),
      field("ev-amount", w.amount, amount), field("ev-date", w.date, date), field("ev-label", w.label, label),
      h("div", { class: "pg3-field" }, h("label", { for: "ev-oneoff" }, oneOff, " ", w.oneOff)), err],
    actions: [{ label: copy.shell.cancel }, {
      label: w.save, primary: true,
      onClick: async () => {
        if (!amount.value.trim() || !label.value.trim() || !oneOff.checked || (kind.value !== "safety_floor" && !date.value)) {
          err.textContent = w.fill; return false;
        }
        try {
          await api.post(paths.forecastEvents(jobId), { kind: kind.value, direction: dir.value, amount: amount.value.trim(),
            date: date.value || null, label: label.value.trim(), one_off: "yes", source: "stated" });
          toast(w.saved);
        } catch (e) { err.textContent = plain(e); return false; }
      },
    }],
  });
}

function askModal(jobId: string): void {
  const text = h("input", { id: "ask-text", maxlength: "500" }) as HTMLInputElement;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  modal({
    title: c.ask, closeLabel: copy.shell.close,
    body: [h("div", { class: "pg3-field" }, h("label", { for: "ask-text" }, c.askLabel), text, err)],
    actions: [{ label: copy.shell.cancel }, {
      label: c.askSend, primary: true,
      onClick: async () => {
        if (!text.value.trim()) { err.textContent = c.reasonErr; return false; }
        try { await api.post(paths.asks(), { job_id: jobId, text: text.value.trim() }); toast(c.askSaved); }
        catch (e) { err.textContent = plain(e); return false; }
      },
    }],
  });
}

function reasonModal(title: string, bodyText: string, doLabel: string, call: (reason: string) => Promise<unknown>, doneText: string, after: () => void): void {
  const reason = h("textarea", { id: "reason", maxlength: "300", rows: "3" }) as HTMLTextAreaElement;
  const err = h("p", { class: "pg3-field__err", role: "alert" });
  modal({
    title, closeLabel: copy.shell.close,
    body: [h("p", {}, bodyText), h("div", { class: "pg3-field" }, h("label", { for: "reason" }, c.cancelReason), reason, err)],
    actions: [{ label: copy.shell.cancel }, {
      label: doLabel, primary: true,
      onClick: async () => {
        if (!reason.value.trim()) { err.textContent = c.reasonErr; reason.setAttribute("aria-invalid", "true"); return false; }
        try { await call(reason.value.trim()); toast(doneText); after(); }
        catch (e) { err.textContent = plain(e); return false; }
      },
    }],
  });
}

