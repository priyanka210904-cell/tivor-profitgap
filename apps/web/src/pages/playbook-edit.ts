// Edit the playbook (B7; 04 §3.18 `edit_text`; development-and-testing/design/mockups-v3/playbook-editor.html, approved
// 2026-11-24). /jobs/:id/playbook: one section at a time, after the playbook ran out of tries and someone chose "Edit
// the text". Figures stay {{…}} codes; the server sends what each prints, checks every edit with the writer's own checks
// and refuses a typed number. Nothing here formats or works out a number. Unsaved words stay while switching sections.

import { h, mount, toast, busy, bigButton, bigLink, quiet } from "@tivor/ui-kit";
import { api, ApiError, plain } from "../api/client";
import { paths } from "../api/paths";
import { normalizeJob } from "../api/normalize";
import type { Ctx } from "../app";
import { copy } from "../copy.en";
import { errorState, loadingState } from "../ui";

const c = copy.playbookEdit;
const CODE = /\{\{[^{}]*\}\}/g;
const SHOWN = 30;                // rows of the figure list at once; the find box reaches the rest

type Figure = { code: string; label: string; text: string };
type Section = { section_id: string; title: string; needs_edit: boolean; problems: string[]; markdown_with_placeholders: string;
  edited_by_person: boolean; prints: Record<string, string> };
type View = { editing: boolean; can_edit: boolean; edit_by: string | null; figures: Figure[]; sections: Section[] };
type Refusal = { reason?: string; kind?: string; message?: string; excerpt?: string | null };

export function playbookEdit(ctx: Ctx): () => void {
  const jobId = ctx.params.id;
  const jobHref = `/jobs/${encodeURIComponent(jobId)}`;
  let view: View | null = null;
  let who: { clientName: string; problem: string } | null = null;
  let current = "";
  let refused: string[] = [];
  let all = false;
  let allFigures = false;
  let find = "";
  let saving = false;
  const drafts: Record<string, string> = {};      // unsaved words per section
  const known: Record<string, string> = {};       // code -> the characters the server prints for it
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "p-page";
  mount(ctx.main, loadingState());

  // Leaving with unsaved words asks first, by closing the tab or by a link (they are never put in browser storage:
  // 05 §2.3 rule 4).
  const unsaved = () => Object.keys(drafts).length > 0;
  const onLeave = (e: BeforeUnloadEvent) => { if (unsaved()) e.preventDefault(); };
  const onLink = (e: MouseEvent) => {
    if (unsaved() && (e.target as Element).closest?.("a[href]") && !window.confirm(c.leave)) { e.preventDefault(); e.stopPropagation(); }
  };
  window.addEventListener("beforeunload", onLeave);
  document.addEventListener("click", onLink, true);

  async function load(focus?: string): Promise<void> {
    const [v, j] = await Promise.all([
      api.get<View>(paths.playbookSections(jobId)),
      api.get<Record<string, unknown>>(paths.job(jobId)).catch(() => null),
    ]);
    view = v;
    const job = j ? normalizeJob(j, ctx.me) : null;
    who = job ? { clientName: job.clientName, problem: job.problem } : null;
    ctx.setChatWords(copy.shell.chatWords.playbookEdit(job?.code ?? jobId));
    if (who) ctx.setTitle(`${c.pageTitle} · ${who.clientName}`);
    v.figures.forEach((f) => { known[f.code] = f.text; });
    v.sections.forEach((s) => Object.assign(known, s.prints));
    if (!v.sections.some((s) => s.section_id === current)) current = firstWaiting()?.section_id ?? v.sections[0]?.section_id ?? "";
    draw(focus);
  }

  const firstWaiting = (): Section | undefined => view?.sections.find((s) => s.needs_edit);
  const section = (): Section | undefined => view?.sections.find((s) => s.section_id === current);
  const textOf = (s: Section): string => drafts[s.section_id] ?? s.markdown_with_placeholders;

  function head(lede: string): Node[] {
    return [h("a", { class: "o-back", href: jobHref }, c.back), h("h1", { tabindex: "-1" }, c.pageTitle), h("p", { class: "pe-lede" }, lede),
      ...(who ? [h("p", { class: "pe-job" }, h("b", {}, who.clientName), ` · ${who.problem}`)] : [])];
  }

  function stateOf(s: Section): string {
    if (s.section_id in drafts && !s.needs_edit) return c.states.unsaved;
    return s.needs_edit ? c.states.edit : s.edited_by_person ? c.states.saved : c.states.fine;
  }

  function list(): HTMLElement {
    const v = view!;
    const mine = v.sections.filter((s) => s.needs_edit || s.edited_by_person || s.section_id in drafts);
    const rest = v.sections.filter((s) => !mine.includes(s));
    const rows = [...mine, ...(all ? rest : rest.filter((s) => s.section_id === current))];
    return h("section", { class: "pe-sec", "aria-labelledby": "pe-l" }, h("h2", { class: "pe-h2", id: "pe-l" }, c.sections),
      h("ul", { class: "pe-list" }, ...rows.map((s) => h("li", {},
        h("button", { type: "button", "data-sec": s.section_id, "aria-current": String(s.section_id === current), onclick: () => choose(s.section_id) },
          h("span", {}, s.title), h("small", {}, stateOf(s)))))),
      rest.length ? h("p", { class: "pe-more" }, quiet(all ? c.showMine : c.showAll, () => { all = !all; draw("#pe-all"); },
        { id: "pe-all", "aria-expanded": String(all) })) : null);
  }

  function choose(id: string): void {
    if (saving) return;
    current = id; refused = []; find = ""; allFigures = false;
    draw(`[data-sec="${CSS.escape(id)}"]`);
  }

  /** The words with each code replaced by what the server prints for it; headings lose their marks. */
  function reads(text: string): Node[] {
    return text.split(/\n\s*\n/).filter((p) => p.trim()).map((p) => {
      const heading = /^#{1,6}\s+/.test(p);
      const nodes: (Node | string)[] = [];
      let last = 0;
      const t = p.replace(/^#{1,6}\s+/gm, "");
      for (const m of t.matchAll(CODE)) {
        nodes.push(t.slice(last, m.index));
        const shown = known[m[0]];
        nodes.push(h("mark", {}, shown == null ? c.unknown : shown.replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")));
        last = m.index! + m[0].length;
      }
      nodes.push(t.slice(last));
      return h("p", {}, heading ? h("b", {}, ...nodes) : h("span", {}, ...nodes));
    });
  }

  function editor(s: Section): HTMLElement {
    const area = h("textarea", { class: "pe-text", id: "pe-t", "aria-describedby": "pe-th pe-err", "aria-invalid": refused.length ? "true" : null, spellcheck: "true" }) as HTMLTextAreaElement;
    area.value = textOf(s);
    const read = h("div", { class: "pe-read", id: "pe-read", "aria-live": "polite" }, ...reads(area.value));
    const changed = () => {
      if (area.value === s.markdown_with_placeholders) delete drafts[s.section_id]; else drafts[s.section_id] = area.value;
      mount(read, ...reads(area.value));
    };
    area.addEventListener("input", changed);
    const addCode = (code: string) => {
      const at = area.selectionStart ?? area.value.length;
      area.value = area.value.slice(0, at) + code + area.value.slice(area.selectionEnd ?? at);
      changed(); area.focus(); area.setSelectionRange(at + code.length, at + code.length);
    };

    /* the figures: this section's own first; "Show all" opens the whole list with a find box */
    const figs = view!.figures;
    const own = figs.filter((f) => s.markdown_with_placeholders.includes(f.code));
    const few = own.length ? own : figs.slice(0, 4);
    const rows = h("ul", { class: "pe-figs" });
    const more = h("p", { class: "pe-hint", role: "status" });
    const drawFigs = () => {
      const q = find.trim().toLowerCase();
      const hits = !allFigures ? few : q ? figs.filter((f) => f.label.toLowerCase().includes(q)) : figs;
      mount(rows, ...hits.slice(0, allFigures ? SHOWN : hits.length).map((f) => h("li", {}, h("span", {}, `${f.label}: `, h("b", {}, f.text)),
        quiet(c.add, () => addCode(f.code), { "aria-label": c.addAria(f.label), "data-fig": f.code }))));
      more.textContent = !hits.length ? c.figuresNone : allFigures && hits.length > SHOWN ? c.figuresMore(String(hits.length - SHOWN)) : "";
    };
    drawFigs();
    const box = h("input", { class: "pe-find", id: "pe-find", type: "search", autocomplete: "off", value: find }) as HTMLInputElement;
    box.addEventListener("input", () => { find = box.value; drawFigs(); });
    const toggle = figs.length > few.length ? h("p", { class: "pe-more" }, quiet(allFigures ? c.figuresFew : c.figuresAll(String(figs.length)),
      () => { allFigures = !allFigures; find = ""; draw(allFigures ? "#pe-find" : "#pe-figall"); }, { id: "pe-figall", "aria-expanded": String(allFigures) })) : null;

    const saveBtn = bigButton(c.save, { "data-action": "job#playbook_edit_save", id: "pe-save" });
    saveBtn.addEventListener("click", () => void save(s, area, saveBtn));
    return h("section", { class: "pe-sec", "aria-labelledby": "pe-s" }, h("div", { class: "pe-card" }, h("h2", { class: "pe-h2", id: "pe-s" }, s.title),
      s.needs_edit && s.problems.length ? h("div", { class: "pe-why" }, h("p", {}, c.why), h("ul", {}, ...s.problems.map((x) => h("li", {}, x)))) : null,
      !s.needs_edit && s.edited_by_person ? h("p", { class: "pe-hint" }, c.savedNote) : null,
      h("label", { class: "pe-label", for: "pe-t" }, c.text), h("p", { class: "pe-hint", id: "pe-th" }, c.textHint), area,
      h("div", { id: "pe-err", role: "alert" }, ...refused.map((r) => h("p", { class: "pe-refused" }, r))),
      figs.length ? h("div", { class: "pe-block" }, h("h3", { class: "pe-label" }, c.figures),
        allFigures ? h("label", { class: "pe-hint", for: "pe-find" }, c.figuresFind) : null, allFigures ? box : null, rows, more, toggle) : null,
      h("div", { class: "pe-block" }, h("h3", { class: "pe-label" }, c.read), read),
      h("div", { class: "pe-save" }, saveBtn, quiet(c.reset, () => { delete drafts[s.section_id]; refused = []; draw("#pe-t"); }, { id: "pe-reset" }))));
  }

  /** The server's refusal in words: a typed number and an unknown figure get their own sentence, the rest its own. */
  function refusalWords(err: unknown): string[] {
    const problems = err instanceof ApiError ? (err.details.problems as Refusal[] | undefined) ?? [] : [];
    if (!problems.length) return [plain(err)];
    const words = problems.map((p) => p.reason === "NUMERAL_SCAN" && p.excerpt ? c.typed(p.excerpt)
      : p.kind === "unknown_id" && p.excerpt?.startsWith("{{m:") ? c.notListed(p.excerpt) : p.message ?? plain(err));
    return [...new Set(words)];
  }

  async function save(s: Section, area: HTMLTextAreaElement, btn: HTMLButtonElement): Promise<void> {
    if (saving) return;
    const text = area.value;
    if (!text.trim()) { refused = [c.empty]; draw("#pe-t"); return; }
    saving = true;
    area.readOnly = true;
    const restore = busy(btn, c.saving);
    try {
      await api.post(paths.playbookSection(jobId, s.section_id), { markdown_with_placeholders: text });
      delete drafts[s.section_id];
      refused = []; find = ""; allFigures = false;
      s.markdown_with_placeholders = text; s.needs_edit = false; s.edited_by_person = true;
      current = firstWaiting()?.section_id ?? current;
      saving = false;
      draw("h1");
      window.scrollTo(0, 0);
      toast(c.saved);
      await load("h1").catch(() => undefined);        // the job may have moved on; what is drawn already holds the save
    } catch (err) {
      saving = false;
      restore();
      area.readOnly = false;
      refused = refusalWords(err);
      draw("#pe-t");
    }
  }

  /** The person changes their mind: the AI writer takes this same try instead (playbook.useAi). */
  async function useAi(): Promise<void> {
    if (saving || !window.confirm(c.useAiConfirm)) return;
    saving = true;
    try {
      await api.post(paths.playbookUseAi(jobId), {});
      toast(c.useAiDone);
      window.location.assign(jobHref);
    } catch (err) {
      toast(plain(err));
    } finally {
      saving = false;
    }
  }

  function draw(focus?: string): void {
    if (!view) return;
    const s = section();
    const waiting = view.sections.filter((x) => x.needs_edit).length;
    const edited = view.sections.some((x) => x.edited_by_person);
    if (!view.editing) mount(ctx.main, ...head(c.ledeClosed));
    else if (!view.can_edit) mount(ctx.main, ...head(c.ledeOther(view.edit_by ?? "")));
    else if (!waiting && edited && !unsaved()) {
      mount(ctx.main, ...head(c.ledeDone), h("section", { class: "pe-sec" }, h("div", { class: "pe-card" }, h("h2", { class: "pe-h2" }, c.doneTitle),
        h("p", {}, c.doneBody), h("p", {}, c.doneReviewer), h("p", { class: "pe-save" }, bigLink(c.doneBack, jobHref)))));
    } else {
      mount(ctx.main, ...head(c.lede), h("div", { "data-action": "job#playbook_edit" }, list(), s ? editor(s) : null,
        h("p", { class: "pe-note" }, c.still(waiting)),
        h("p", { class: "pe-note" }, c.useAiHint, " ",
          quiet(c.useAi, () => void useAi(), { id: "pe-ai", "data-action": "job#playbook_use_ai" }))));
    }
    if (focus) (ctx.main.querySelector(focus) as HTMLElement | null)?.focus();
  }

  load().catch((err) => errorState(ctx.main, c.pageTitle, err, () => void load()));
  return () => { window.removeEventListener("beforeunload", onLeave); document.removeEventListener("click", onLink, true); };
}
