// Progress (/jobs/:id/progress; action jobs.technical, data-action technical#view; 05 §6.4.7 "Technical details").
// Every step of the job in the engine's order (0-15 with the sub-steps 8a, 10a, 10b, 10c, 12b), grouped by the five
// stages: where the job is now, each step's status in words and a glyph (never colour alone, U4), its tries, what it
// waits for, its AI work, the checks of its latest try, the data it has produced, and its per-file rows. Everything
// is read from the server; the page computes nothing. The page body is a data-technical region (check names and
// notes are technical words). Polls every 15 s while visible.

import { h, mount, formatDate, formatTime } from "@tivor/ui-kit";
import { api } from "../api/client";
import { paths } from "../api/paths";
import type { Ctx } from "../app";
import { copy, technical } from "../copy.en";
import { errorState, loadingState, poll, stageStatus } from "../ui";

const c = technical.progress;
const STAGES = copy.stages.names as readonly string[];

type Check = { id: string; passed: boolean; note: string };
type Row = {
  status: string; tries: string; maxTries: string; startedAt: string | null; finishedAt: string | null;
  skipReason: string | null; waitingFor: string | null; checks: Check[];
};
type FileRowP = Row & { fileId: string; file: string };
type AreaRowP = Row & { area: string };
type Fact = { label: string; value: string };
type StepP = Row & {
  key: string; name: string; stage: string; what: string; built: boolean; ai: Record<string, string>;
  facts: Fact[]; files: FileRowP[]; areas: AreaRowP[];
};
type FileInfo = {
  fileId: string; file: string; format: string | null; kind: string | null; periodFrom: string | null;
  periodTo: string | null; currency: string | null; status: string; trust: string; twin: boolean;
};
type Technical = { jobId: string; code: string; current: string; progress: StepP[]; files: FileInfo[] };

const word = (status: string) => c.status[status] ?? status;
const glyph = (status: string) => c.glyph[status] ?? "○";
const when = (iso: string | null) => (iso ? `${formatDate(iso)}, ${formatTime(iso)}` : c.none);
const kindWord = (k: string | null) => (k ? k.replace(/_/g, " ") : c.none);

function chip(status: string, built = true): HTMLElement {
  const text = built ? word(status) : c.notBuilt;
  return h("span", { class: `pr-chip pr-chip--${built ? status : "not-built"}` },
    h("span", { "aria-hidden": "true" }, built ? glyph(status) : "·"), ` ${text}`);
}

function checksList(checks: Check[]): HTMLElement | null {
  if (!checks.length) return null;
  // one line per check: a tester point is stored once per section it names, with the same words each time
  const seen = new Set<string>();
  const once = checks.filter((k) => {
    const key = `${k.passed}|${k.id}|${k.note}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  return h("ul", { class: "pr-checks" }, ...once.map((k) =>
    h("li", {}, h("span", { class: "pr-g", "aria-hidden": "true" }, k.passed ? "✓" : "✕"),
      h("span", { class: "sr-only" }, k.passed ? "passed: " : "did not pass: "),
      h("code", {}, k.id), k.note ? h("span", { class: "pr-note" }, ` ${k.note}`) : null)));
}

function rowLine(r: Row): HTMLElement[] {
  const out: HTMLElement[] = [];
  if (r.maxTries !== "0") out.push(h("span", {}, c.tries(r.tries, r.maxTries)));
  if (r.startedAt) out.push(h("span", {}, `${c.started} ${when(r.startedAt)}`));
  if (r.finishedAt) out.push(h("span", {}, `${c.finished} ${when(r.finishedAt)}`));
  return out;
}

function subRows(title: string, rows: (Row & { label: string })[]): HTMLElement | null {
  if (!rows.length) return null;
  return h("div", { class: "pr-sub" }, h("h4", {}, title),
    ...rows.map((r) => h("div", { class: "pr-subrow" },
      h("div", { class: "pr-subrow__head" }, h("b", {}, r.label), chip(r.status), ...rowLine(r)),
      r.waitingFor ? h("p", { class: "pr-wait" }, h("b", {}, c.waiting), ` ${r.waitingFor}`) : null,
      r.skipReason ? h("p", { class: "pr-wait" }, h("b", {}, c.skipped), ` ${r.skipReason}`) : null,
      checksList(r.checks))));
}

function stepCard(s: StepP, current: boolean): HTMLElement {
  const ai = Object.entries(s.ai);
  const card = h("details", { class: `pr-step${current ? " pr-step--now" : ""}`, id: `step-${s.key}` },
    h("summary", {},
      h("span", { class: "pr-step__no" }, s.key),
      h("span", { class: "pr-step__name" }, s.name, current ? h("span", { class: "pr-step__now" }, ` · ${c.now.replace(":", "")}`) : null),
      chip(s.status, s.built)),
    h("div", { class: "pr-step__body" },
      h("p", { class: "pr-what" }, s.what),
      h("p", { class: "pr-meta" }, ...rowLine(s)),
      s.waitingFor ? h("p", { class: "pr-wait" }, h("b", {}, c.waiting), ` ${s.waitingFor}`) : null,
      s.skipReason ? h("p", { class: "pr-wait" }, h("b", {}, c.skipped), ` ${s.skipReason}`) : null,
      ai.length ? h("p", { class: "pr-ai" }, h("b", {}, c.ai), " ",
        ai.map(([k, n]) => `${n} ${c.aiStatus[k] ?? k}`).join(" · ")) : null,
      s.facts.length ? h("div", { class: "pr-sub" }, h("h4", {}, c.data),
        h("dl", { class: "pr-facts" }, ...s.facts.flatMap((f) => [h("dt", {}, f.label), h("dd", {}, f.value)]))) : null,
      s.checks.length ? h("div", { class: "pr-sub" }, h("h4", {}, c.checks), checksList(s.checks)) : null,
      subRows(c.perFile, s.files.map((f) => ({ ...f, label: f.file }))),
      subRows(c.perArea, s.areas.map((a) => ({ ...a, label: a.area })))));
  if (current) (card as HTMLDetailsElement).open = true;
  return card;
}

function filesTable(files: FileInfo[]): HTMLElement | null {
  if (!files.length) return null;
  const period = (f: FileInfo) => (f.periodFrom ? `${f.periodFrom} → ${f.periodTo ?? ""}` : c.none);
  return h("section", { class: "pr-files" }, h("h2", {}, c.filesTitle),
    h("div", { class: "pr-table-wrap" }, h("table", { class: "pr-table" },
      h("thead", {}, h("tr", {}, ...c.fileCols.map((t) => h("th", { scope: "col" }, t)))),
      h("tbody", {}, ...files.map((f) => h("tr", {},
        h("td", {}, f.file), h("td", {}, `${(f.format ?? "").toUpperCase()} · ${kindWord(f.kind)}`),
        h("td", {}, period(f)), h("td", {}, f.currency ?? c.none), h("td", {}, f.status.replace(/_/g, " ")),
        h("td", {}, c.trust[f.trust] ?? f.trust), h("td", {}, f.twin ? "✓ yes" : "– no")))))));
}

export function progress(ctx: Ctx): () => void {
  const jobId = ctx.params.id;
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "p3 pr";
  mount(ctx.main, loadingState());
  const open = new Set<string>();

  async function load(): Promise<void> {
    const t = await api.get<Technical>(paths.technical(jobId));
    ctx.setTitle(`${c.pageTitle} · ${t.code}`);
    ctx.main.querySelectorAll<HTMLDetailsElement>("details.pr-step").forEach((d) => {
      if (d.open) open.add(d.id); else open.delete(d.id);
    });
    const now = t.progress.find((s) => s.key === t.current);
    const groups = STAGES.map((stage) => ({ stage, steps: t.progress.filter((s) => s.stage === stage) }))
      .filter((g) => g.steps.length);
    const cards = groups.map((g) => {
      const { status, step } = stageStatus(g.steps);
      const note = step ? (step.waitingFor ? `${c.waiting} ${step.waitingFor}` : `${step.key} · ${step.name}`) : "";
      return h("section", { class: "pr-stage" },
        h("h2", {}, `0${STAGES.indexOf(g.stage) + 1} ${g.stage} `, chip(status)),
        note ? h("p", { class: "pr-wait" }, note) : null,
        ...g.steps.map((s) => {
          const card = stepCard(s, s.key === t.current) as HTMLDetailsElement;
          if (open.has(card.id)) card.open = true;
          return card;
        }));
    });
    mount(ctx.main,
      h("header", { class: "s-head" },
        h("a", { class: "s-back", href: `/jobs/${jobId}` }, c.back),
        h("h1", {}, `${c.pageTitle} · ${t.code}`),
        h("p", { class: "p3__lede" }, c.lede)),
      h("div", { class: "pr-body", "data-technical": true, "data-action": "technical#view" },
        h("p", { class: "pr-now", "aria-live": "polite" },
          ...(now ? [h("b", {}, c.now), ` ${now.key} · ${now.name} · `, chip(now.status, now.built)] : [c.allDone])),
        h("p", { class: "pr-refresh" },
          h("button", { type: "button", class: "quiet", onclick: () => void load().catch(() => undefined) }, c.refresh),
          ` ${c.auto} ${c.updated(formatTime(new Date().toISOString()))}`),
        filesTable(t.files),
        ...cards));
  }

  load().catch((err) => errorState(ctx.main, c.pageTitle, err, () => void load()));
  const stop = poll(() => load(), 15000);
  return stop;
}
