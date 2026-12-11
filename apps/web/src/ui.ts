// Page-level helpers shared by the console pages: copy-bound wrappers around the ui-kit components,
// the job status line (05 §6.2, UI-U14), loading and error states, polling and proof links.

import { h, mount, stages as kitStages, trust as kitTrust, recBlock as kitRec, toast, type ProofItem, type RecView } from "@tivor/ui-kit";
import { api, plain } from "./api/client";
import type { JobCard, Need, Proof, TrustKey } from "./api/types";
import { copy } from "./copy.en";

export const stageBar = (stage: number, small = false) => kitStages(stage, copy.stages, small);
export const trustLabel = (t: TrustKey | null | undefined, withWhy = false) => kitTrust(t, copy.trust, withWhy);

/** Open a proof item's source: POST its single-use `open` link, then show the place marked on the original page or
 *  cell, drawn by the server (`marked_link`, 02 §13 "Proof links"), or the original itself when no place is named
 *  (02 §19.5 evidence.open). The server returns `{link, marked_link?, expires_at, place, single_use}`. */
export async function openProof(p: ProofItem | Proof): Promise<void> {
  const link = p.open ?? ("href" in p ? p.href : null);
  if (!link) return;
  try {
    const res = link.startsWith("/api/")
      ? await api.post<{ url?: string; link?: string; marked_link?: string }>(link, {})
      : { url: link };
    const url = ("marked_link" in res ? res.marked_link : undefined) ?? ("link" in res ? res.link : undefined) ?? res.url;
    if (url) window.open(url, "_blank", "noopener");
  } catch (err) {
    toast(plain(err), "✕");
  }
}

export const recBlock = (rec: RecView) => kitRec(rec, copy.rec, (p) => void openProof(p));

/** "About 40 min left." / "About 2 hours left." (05 §5.1). `etaMin` arrives from the server. */
export function etaSentence(etaMin: string | number | null | undefined): string {
  if (etaMin == null || etaMin === "") return "";
  const n = typeof etaMin === "number" ? etaMin : parseInt(etaMin, 10);
  if (!(n > 0)) return "";
  if (n < 60) return copy.status.aboutMinSentence(String(n));
  const hours = Math.round(n / 60);
  return hours <= 1 ? copy.status.aboutHourSentence : copy.status.aboutHoursSentence(String(hours));
}

/** The plain status line of a job card (05 §6.2). Who-waits-on-whom comes from the server. */
export function statusLine(j: JobCard, meId: string | undefined): string {
  const w = j.waitingFor;
  if (j.stage === 4 && !w && !j.aiWaiting) return copy.status.delivered;   // stage 4 is "Review and publish" now
  if (w?.kind === "answers") return w.person.id === meId ? copy.status.yourAnswers : copy.status.answersFrom(w.person.name);
  if (w?.kind === "approval") return w.person.id === meId ? copy.status.yourApproval : copy.status.approveBy(w.person.name);
  if (j.aiWaiting) return copy.status.aiWaiting;
  const name = j.stage === 1 ? copy.status.checking : `${copy.stages.names[j.stage]}…`;
  const n = typeof j.etaMin === "number" ? j.etaMin : j.etaMin ? parseInt(j.etaMin, 10) : 0;
  if (!(n > 0)) return name;
  return `${name} ${n < 60 ? copy.status.aboutMin(String(n)) : copy.status.aboutHours(String(Math.round(n / 60)))}`;
}

/** "What we need from you" box: exactly the items the server sent (05 UI-U15), 7 then "Show N more". */
export function needsBox(needs: Need[], opts: { emptyText?: string; title?: string; onAction?: (n: Need) => void; actionId?: (n: Need) => string } = {}): HTMLElement {
  const list = h("ul", { class: "pg3-needs__list" });
  const row = (n: Need) => h("li", { class: "pg3-needs__item", "data-need": n.type },
    h("a", { href: n.href, ...(n.action && opts.onAction ? { "data-action": opts.actionId?.(n) ?? n.action, onclick: (e: Event) => { e.preventDefault(); opts.onAction!(n); } } : {}) },
      h("span", {}, h("b", {}, n.text), n.fileName ? h("small", {}, n.fileName) : null, n.clientName ? h("small", {}, n.clientName) : null),
      h("span", { class: "pg3-needs__go", "aria-hidden": "true" }, `${copy.needWords[n.type] ?? copy.needDefaultWord} →`)));
  needs.slice(0, 7).forEach((n) => list.appendChild(row(n)));
  const box = h("section", { class: "pg3-needs", "aria-labelledby": "needs-t" }, h("h2", { id: "needs-t" }, opts.title ?? copy.home.needsTitle));
  if (!needs.length) {
    box.appendChild(h("p", { class: "pg3-needs__none" }, opts.emptyText ?? copy.home.nothing));
    return box;
  }
  box.appendChild(list);
  if (needs.length > 7) {
    const more = h("button", { type: "button", class: "pg3-link", style: "margin-top:12px" }, copy.home.showMore(needs.length - 7));
    more.addEventListener("click", () => { needs.slice(7).forEach((n) => list.appendChild(row(n))); more.remove(); });
    box.appendChild(more);
  }
  return box;
}

/** Loading, error and empty blocks (05 §4: every page renders all three). */
export function loadingState(text = copy.states.loading): HTMLElement {
  return h("p", { class: "pg3-state", role: "status" }, text);
}
export function errorState(main: HTMLElement, title: string, err: unknown, retry: () => void): void {
  mount(main, h("div", { class: "pg3-state" },
    h("h1", { tabindex: "-1" }, title),
    h("p", { role: "alert" }, plain(err)),
    h("p", {}, h("button", { type: "button", class: "pg3-link", onclick: retry }, copy.errors.tryAgain)),
    h("p", {}, h("a", { href: "/" }, copy.errors.backHome))));
}

/** Re-fetch every 10 s while the tab is visible, and at once when it becomes visible (05 §6.0.5). */
export function poll(fn: () => Promise<void>, ms = 10000): () => void {
  let timer: ReturnType<typeof setInterval> | null = null;
  const tick = () => { if (document.visibilityState === "visible") fn().catch(() => undefined); };
  const onVis = () => { if (document.visibilityState === "visible") tick(); };
  timer = setInterval(tick, ms);
  document.addEventListener("visibilitychange", onVis);
  return () => { if (timer) clearInterval(timer); document.removeEventListener("visibilitychange", onVis); };
}

/** A labelled text field with an error line (aria-describedby). */
export function field(id: string, label: string, input: HTMLElement, help?: string): { el: HTMLElement; err: HTMLElement } {
  const err = h("p", { class: "pg3-field__err", id: `${id}-err`, role: "alert" });
  input.id = id;
  input.setAttribute("aria-describedby", `${id}-err`);
  return { el: h("div", { class: "pg3-field" }, h("label", { for: id }, label), help ? h("small", {}, help) : null, input, err), err };
}

/** Show an inline error on a field and move focus there. */
export function fieldError(input: HTMLElement, err: HTMLElement, message: string): void {
  input.setAttribute("aria-invalid", message ? "true" : "false");
  err.textContent = message;
}

/** One stage's status from its steps (the console shows 5 stage rows; the steps open beneath). The worst part wins:
 * a step that needs a person, then failed, then work in progress; done only when every step is done. `step` is the
 * step the stage is waiting on or working at, so the row can name it. */
type StageStep = { key: string; name: string; status: string; built: boolean; waitingFor: string | null };
const STAGE_DONE = new Set(["passed", "passed_marked", "skipped", "excluded", "excluded_unproven"]);
const STAGE_ORDER = ["escalated", "waiting_person", "failed", "retrying", "stale", "working", "testing", "gating",
  "waiting_ai", "ready"];
export function stageStatus(steps: StageStep[]): { status: string; step: StageStep | null } {
  const live = steps.filter((s) => s.built);
  for (const st of STAGE_ORDER) {
    const hit = live.find((s) => s.status === st);
    if (hit) return { status: st, step: hit };
  }
  if (live.length && live.every((s) => STAGE_DONE.has(s.status))) return { status: "passed", step: null };
  const next = live.find((s) => !STAGE_DONE.has(s.status)) ?? null;
  return live.some((s) => STAGE_DONE.has(s.status)) ? { status: "working", step: next } : { status: "locked", step: null };
}
