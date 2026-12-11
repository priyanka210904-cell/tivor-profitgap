// Home (05 §6.2; development-and-testing/design/mockups-v3/home.html): greeting, "What we need from you", Heads-up (at most 3),
// My jobs / All jobs, job cards with the 5-stage bar and the server's next step, AI helper line.
// Main action: New job (analysts and admins). Polls every 10 s while visible.

import { h, mount, bigLink, modal, toast } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { paths } from "../api/paths";
import type { HeadsUp, HomeView, JobCard, Me, Need } from "../api/types";
import { normalizeHome } from "../api/normalize";
import type { Ctx } from "../app";
import { copy } from "../copy.en";
import { errorState, loadingState, needsBox, openProof, poll, stageBar, statusLine, trustLabel } from "../ui";

const c = copy.home;

function dayPart(): "morning" | "afternoon" | "evening" {
  const hr = new Date().getHours();
  return hr < 12 ? "morning" : hr < 17 ? "afternoon" : "evening";
}

function headsUpBox(items: HeadsUp[], onChange: () => void): HTMLElement | null {
  // Never an empty box; never a row without a number and proof (05 UI-U17); at most 3, never "Show more".
  const ok = items.filter((x) => /\d/.test(x.headline) && x.why && x.proof?.display && x.next);
  if (!ok.length) return null;
  const list = h("ul", { class: "pg3-hu__list" });
  for (const x of ok.slice(0, 3)) {
    const acts = h("div", { class: "pg3-hu__acts" }, h("a", { class: "pg3-hu__next", href: x.next.href }, `${x.next.text} →`));
    if (x.followupId) {
      for (const kind of ["done", "snooze"] as const) {
        acts.appendChild(h("button", {
          type: "button", class: "pg3-link",
          onclick: () => {
            const note = h("input", { id: "hu-note", maxlength: "140" }) as HTMLInputElement;
            modal({
              title: kind === "done" ? c.markDone : c.snooze, closeLabel: copy.shell.close,
              body: [h("p", {}, x.headline), h("div", { class: "pg3-field" }, h("label", { for: "hu-note" }, c.noteLabel), note)],
              actions: [{ label: copy.shell.cancel }, {
                label: kind === "done" ? c.markDone : c.snooze, primary: true,
                onClick: async () => {
                  try {
                    await api.post(paths.followupDone(x.followupId!), kind === "done" ? { outcome: "done", note: note.value } : { outcome: "snooze", snooze_days: "7", note: note.value });
                    toast(kind === "done" ? c.markedDone : c.snoozed);
                    onChange();
                  } catch (err) { toast(plain(err), "✕"); return false; }
                },
              }],
            });
          },
        }, kind === "done" ? c.done : c.snooze));
      }
    }
    list.appendChild(h("li", { class: "pg3-hu__item" },
      h("p", { class: "pg3-hu__h" }, x.isForecast ? h("span", { class: "pg3-hu__fc" }, c.forecast) : null, x.headline),
      h("p", { class: "pg3-hu__why" }, x.why),
      h("p", { class: "pg3-hu__proof" }, `${c.proof} `, h("b", {}, x.proof.display), ` · ${x.proof.source} · `,
        h("button", { type: "button", class: "pg3-link", onclick: () => void openProof(x.proof) }, copy.rec.open)),
      acts));
  }
  return h("section", { class: "pg3-hu", "aria-labelledby": "hu-t" }, h("h2", { id: "hu-t" }, c.headsUpTitle), h("p", { class: "pg3-hu__sub" }, c.headsUpSub), list);
}

function jobCard(j: JobCard, me: Me | null, all: boolean): HTMLElement {
  return h("a", { class: "job", href: j.href ?? `/jobs/${encodeURIComponent(j.id)}`, "aria-label": c.openJob(j.clientName) },
    h("div", { class: "job__top" },
      h("div", { style: "min-width:0;flex:1 1 240px" }, h("div", { class: "job__client" }, j.clientName), h("div", { class: "job__problem" }, j.problem)),
      trustLabel(j.trust)),
    h("div", { class: "job__stages" }, stageBar(j.stage, true)),
    h("p", { class: "job__status" }, j.statusLine || statusLine(j, me?.id)),
    j.nextStep ? h("p", { class: "pg3-next job__next" }, h("b", {}, c.next), ` ${j.nextStep.text}`) : null,
    all && j.reviewer ? h("p", { class: "job__who" }, c.runBy(j.owner.name, j.reviewer.name)) : null);
}

function aiLine(me: Me | null): HTMLElement | null {
  if (!me?.ai) return null;   // not known until the AI-helper endpoints exist (later phase)
  const names: string[] = [];
  if (me.ai.claude?.status === "connected") names.push(`${copy.settings.ai.claude} ✓`);
  if (me.ai.chatgpt?.status === "connected") names.push(`${copy.settings.ai.chatgpt} ✓`);
  return h("p", { class: "helpers" }, `${c.aiLine} ${names.length ? names.join(" ") : c.aiNone} · `,
    h("a", { href: "/settings#helpers" }, names.length ? c.manage : c.connect));
}

export function home(ctx: Ctx): () => void {
  ctx.setTitle(c.pageTitle);
  ctx.setChatWords(copy.shell.chatWords.home);
  ctx.main.className = "p3";
  let filter: "mine" | "all" = "mine";
  let lastVersion = "";
  let shown = 6;
  mount(ctx.main, loadingState());

  async function load(force = false): Promise<void> {
    const view = normalizeHome(await api.get<Record<string, unknown>>(paths.home(filter)), (t) => c.teamLine(t.online, t.aiHelpersOpen, t.aiWorkWaiting));
    const key = `${filter}|${shown}|${view.version ?? JSON.stringify(view)}`;
    if (!force && key === lastVersion) return;
    lastVersion = key;
    draw(view);
  }

  // Owner decision 2026-12-02 ("ask a person"): a lapsed quarterly plan is restarted only here (or in chat) by the
  // person who ran the delivered job or an admin (rediagnosis.restart; data-action home#recheck-restart).
  function restart(n: Need): void {
    if (n.action !== "restart_recheck" || !n.clientId) return;
    const clientId = n.clientId;
    modal({
      title: c.restartTitle, closeLabel: copy.shell.close,
      body: [h("p", {}, c.restartBody(n.clientName ?? ""))],
      actions: [{ label: copy.shell.cancel }, {
        label: c.restartGo, primary: true,
        onClick: async () => {
          try { await api.post(paths.recheckRestart(clientId), {}); toast(c.restarted); void load(true); }
          catch (err) { toast(plain(err), "✕"); return false; }
        },
      }],
    });
  }

  function draw(view: HomeView): void {
    const me: Me | null = view.me ? { ...view.me, ai: view.me.ai ?? ctx.me?.ai } : ctx.me;
    const canStart = me?.canStartJobs ?? !!me?.roles.some((r) => r === "admin" || r === "analyst");
    const filterBtns = (["mine", "all"] as const).map((f) => h("button", {
      type: "button", "aria-pressed": String(filter === f),
      onclick: async (e: Event) => {
        if (filter === f) return;
        filter = f; shown = 6;
        await load(true).catch(() => undefined);
        (ctx.main.querySelector(`[data-filter="${f}"]`) as HTMLElement | null)?.focus();
        void e;
      },
      "data-filter": f,
    }, f === "mine" ? c.mine : c.all));

    const jobs = view.jobs.slice(0, shown).map((j) => jobCard(j, me, filter === "all"));
    const more = view.jobs.length > shown
      ? h("button", { type: "button", class: "quiet more", onclick: () => { shown += 6; lastVersion = ""; draw(view); } }, c.showMore(view.jobs.length - shown))
      : null;

    mount(ctx.main,
      h("div", { class: "p3__head" },
        h("div", {}, h("h1", {}, c.greeting(dayPart(), me?.name?.split(" ")[0] ?? "")), h("p", { class: "p3__lede" }, c.lede)),
        canStart ? bigLink(c.newJob, "/new") : null),
      h("div", { class: "need-wrap" }, needsBox(view.needs, { onAction: restart, actionId: (n) => (n.action === "restart_recheck" ? "home#recheck-restart" : n.action ?? "") })),
      (() => { const hu = headsUpBox(view.headsUp ?? [], () => void load(true)); return hu ? h("div", { class: "hu-wrap" }, hu) : null; })(),
      h("section", { class: "sec", "aria-labelledby": "jobs-t" },
        h("div", { class: "sec__head" }, h("h2", { id: "jobs-t" }, c.jobsTitle), h("div", { class: "filter", role: "group", "aria-label": c.filterLabel }, ...filterBtns)),
        view.jobs.length ? h("div", { class: "jobs" }, ...jobs) : h("p", { class: "empty3" }, c.noJobs),
        more),
      view.teamToday ? h("p", { class: "lines3" }, h("span", {}, `${c.teamToday} ${view.teamToday}`)) : null,
      aiLine(me));
  }

  load(true).catch((err) => errorState(ctx.main, copy.states.couldNotLoad, err, () => void load(true)));
  return poll(() => load());
}
