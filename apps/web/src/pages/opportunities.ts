// The Opportunities board (05 §6, CLAUDE.md §0 item 4, §9.2 items 121, 127; development-and-testing/design/mockups-v3/opportunities.html).
// /opportunities: fixes Tivor engineering said yes to, by stage (opportunities.list, data-action opportunities#list).
// Admins and builders only; builders see the client code, never the name. Every stage move needs a note and is
// saved in the activity log (opportunity.update, opportunities#move). Values are projections, not promises.

import { h, mount, toast, bigLink, quiet, modal, formatDate } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { paths } from "../api/paths";
import type { Ctx } from "../app";
import { copy } from "../copy.en";
import { errorState, loadingState } from "../ui";

const c = copy.board;

type Opp = {
  opportunityId: string; name: string; clientCode: string; clientName?: string; industry: string; country: string;
  kindsText: string; stage: string; stageText: string; projected: { label: string; display: string | null; note: string };
  estimate: { weeks: string; cost: string; running: string } | null; note: { text: string | null; by: string; at: string | null };
  quoteRequests: string; solutionId?: string;
};
type Board = { opportunities: Opp[]; stages: { id: string; label: string; count: string }[]; quoteRequestTo: string; message: string; note: string };

export function opportunities(ctx: Ctx): void {
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "p-page";
  if (!ctx.me || !ctx.me.roles.some((r) => r === "admin" || r === "builder")) {
    mount(ctx.main, h("h1", { tabindex: "-1" }, c.pageTitle),
      h("div", { class: "b-card b-card--strong", style: "margin-top:24px" }, h("p", {}, h("b", {}, c.notAllowed)),
        h("p", { style: "margin-top:16px" }, bigLink(copy.buildCheck.backHome, "/"))));
    return;
  }
  const isAdmin = ctx.me.roles.includes("admin");
  let filter = "all";
  mount(ctx.main, loadingState());

  async function load(): Promise<void> {
    const b = await api.get<Board>(paths.opportunities(null));
    draw(b);
  }

  function card(o: Opp, stages: Board["stages"]): HTMLElement {
    return h("li", { class: "p-card", "data-opp": o.opportunityId },
      h("span", { class: "p-card__c" }, o.clientName ? `${o.clientName} · ${o.clientCode}` : o.clientCode),
      h("span", { class: "p-card__n" }, o.name),
      h("span", { class: "p-card__k" }, `${o.industry} · ${o.country} · ${o.kindsText}`),
      h("p", { class: "p-card__v" }, `${c.projected} `, h("b", {}, o.projected.display ?? "–"), h("small", {}, o.projected.note)),
      o.estimate ? h("p", { class: "p-card__b" }, [o.estimate.weeks, o.estimate.cost, o.estimate.running].join(" · ")) : null,
      h("p", { class: "p-card__s" }, o.stageText),
      o.quoteRequests !== "0" ? h("p", { class: "p-card__b" }, c.quoteRequests(o.quoteRequests)) : null,
      o.note.text ? h("p", { class: "p-card__note" }, `"${o.note.text}" ${o.note.by}${o.note.at ? `, ${formatDate(o.note.at)}` : ""}`) : null,
      h("div", { class: "p-card__acts" },
        isAdmin && o.solutionId ? h("a", { class: "pg3-link", href: `/solutions/${encodeURIComponent(o.solutionId)}` }, c.open) : null,
        quiet(c.change, () => move(o, stages), { "data-action": "opportunities#move" })));
  }

  function draw(b: Board): void {
    const total = b.opportunities.length;
    const filters = [{ id: "all", label: c.all, count: String(total) }, ...b.stages];
    const shown = b.stages.filter((s) => filter === "all" || s.id === filter)
      .map((s) => ({ s, list: b.opportunities.filter((o) => o.stage === s.id) })).filter((x) => x.list.length);
    mount(ctx.main, h("div", { "data-action": "opportunities#list" },
      h("h1", { tabindex: "-1" }, c.pageTitle), h("p", { class: "p-lede" }, c.lede),
      h("div", { class: "p-filter", role: "group", "aria-label": c.filterLabel }, ...filters.map((f) => h("button", {
        type: "button", "aria-pressed": String(filter === f.id), "data-f": f.id,
        onclick: () => { filter = f.id; draw(b); ctx.main.querySelector<HTMLElement>(`[data-f="${f.id}"]`)?.focus(); },
      }, `${f.label} (${f.count})`))),
      ...shown.map(({ s, list }) => h("section", { class: "p-stage", "aria-labelledby": `ps-${s.id}` },
        h("h2", { id: `ps-${s.id}` }, s.label, " ", h("small", {}, String(list.length))),
        h("ul", { class: "p-cards" }, ...list.map((o) => card(o, b.stages))))),
      shown.length ? null : h("p", { class: "p-empty" }, total ? c.empty : b.message),
      h("p", { class: "p-foot" }, b.note), h("p", { class: "p-foot" }, c.quoteTo(b.quoteRequestTo))));
  }

  function move(o: Opp, stages: Board["stages"]): void {
    const radios = stages.map((s) => h("label", { class: "p-radio" },
      h("input", { type: "radio", name: "stg", value: s.id, checked: s.id === o.stage }), s.label));
    const note = h("input", { id: "p-note", maxlength: "200", placeholder: c.noteHint, "aria-describedby": "p-note-e" }) as HTMLInputElement;
    const err = h("p", { class: "pg3-field__err", id: "p-note-e", role: "alert" });
    modal({
      title: c.changeTitle, closeLabel: copy.shell.close,
      body: [h("p", {}, h("b", {}, o.name), ` · ${o.clientName ?? o.clientCode}`),
        h("fieldset", { class: "b-fs" }, h("legend", { class: "sr-only" }, c.stage), h("div", { class: "p-radios" }, ...radios)),
        h("div", { class: "pg3-field", style: "margin-top:14px" }, h("label", { for: "p-note" }, c.noteLabel), note, err)],
      actions: [{ label: copy.shell.cancel }, {
        label: c.save, primary: true,
        onClick: async () => {
          const v = note.value.trim();
          if (v.length < 3) { err.textContent = c.noteErr; note.setAttribute("aria-invalid", "true"); note.focus(); return false; }
          const stage = document.querySelector<HTMLInputElement>('input[name="stg"]:checked')?.value ?? o.stage;
          try {
            await api.post(paths.opportunityStage(o.opportunityId), { stage, note: v });
            toast(c.moved(stages.find((s) => s.id === stage)?.label ?? stage));
            await load();
          } catch (e) { err.textContent = plain(e); return false; }
        },
      }],
    });
  }

  load().catch((err) => errorState(ctx.main, c.pageTitle, err, () => void load()));
}
