// Questions (05 §6.5; development-and-testing/design/mockups-v3/questions.html): one decision at a time. Answer cards first,
// shown neutrally; the recommendation block under them (item 107); a different pick needs a reason;
// "Not sure, skip" only where allowed. Each pick is saved at once; "Send answers" finishes.

import { h, mount, toast, busy, bigButton, bigLink } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { paths } from "../api/paths";
import type { EscalationCard, IntakeCard, Option, Question, QuestionsView, ReadingPlanView } from "../api/types";
import type { Ctx } from "../app";
import { normalizeJob, normalizeQuestions } from "../api/normalize";
import { copy } from "../copy.en";
import { errorState, loadingState, recBlock } from "../ui";

const c = copy.questions;

function effectText(o: Option): string {
  if (o.effect == null) return c.noEffect;
  return typeof o.effect === "string" ? o.effect : o.effect.display;
}

export function questions(ctx: Ctx): () => void {
  const jobId = ctx.params.id;
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "qs";
  let view: QuestionsView | null = null;
  let plans: ReadingPlanView[] = [];
  let intakeCards: IntakeCard[] = [];
  let escalationCards: EscalationCard[] = [];
  let i = 0;
  let showDone = false;
  mount(ctx.main, loadingState());

  const onKey = (e: KeyboardEvent) => {
    if (!view || showDone || !view.canAnswer) return;
    const t = e.target as HTMLElement;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
    const q = view.questions[i];
    if (!q) return;
    const idx = ["1", "2", "3", "4"].indexOf(e.key);
    if (idx >= 0 && q.options[idx]) { e.preventDefault(); void pick(q, q.options[idx]); }
    if ((e.key === "s" || e.key === "S") && q.canSkip) { e.preventDefault(); void skip(q); }
  };
  document.addEventListener("keydown", onKey);

  async function load(): Promise<void> {
    // G sends only {questions}; the job gives the client name and problem for the header.
    const [rawQ, rawJob] = await Promise.all([
      api.get<Record<string, unknown>>(paths.questions(jobId)),
      api.get<Record<string, unknown>>(paths.job(jobId)).catch(() => null),
    ]);
    view = normalizeQuestions(rawQ, rawJob ? normalizeJob(rawJob, ctx.me) : null, ctx.me) as QuestionsView;
    intakeCards = (rawQ.intakeCards as IntakeCard[] | undefined) ?? [];
    escalationCards = (rawQ.escalationCards as EscalationCard[] | undefined) ?? [];
    // recipe.get per file (step 3): only the files whose reading plan waits for this person.
    const fileIds = ((rawJob?.files as { id: string }[] | undefined) ?? []).map((f) => f.id);
    plans = (await Promise.all(fileIds.map((id) => api.get<ReadingPlanView>(paths.readingPlan(id)).catch(() => null))))
      .filter((p): p is ReadingPlanView => !!p && (p.canConfirm || p.canMapColumns));
    ctx.setTitle(`${c.pageTitle} · ${view.clientName}`);
    ctx.setChatWords(copy.shell.chatWords.questions(jobId));
    const firstOpen = view.questions.findIndex((q) => q.answer == null && !q.picked);
    i = firstOpen < 0 ? 0 : firstOpen;
    showDone = view.questions.length > 0 && firstOpen < 0;
    draw();
  }

  async function save(q: Question, choice: string, reason?: string, accountClass?: string): Promise<boolean> {
    try {
      if (q.kind === "decision" && q.escalationId) await api.post(paths.escalationDecide(q.escalationId), { choice, ...(reason ? { reason } : {}) });
      else if (q.kind === "judgment" && q.issueId) await api.post(paths.issueJudge(jobId, q.issueId), { choice, ...(reason ? { reason } : {}) });
      else await api.post(paths.answers(jobId), { answers: [{ question_id: q.id, choice, ...(reason ? { reason } : {}),
        ...(accountClass ? { account_class: accountClass } : {}) }] });
      return true;
    } catch (err) {
      toast(plain(err), "✕");
      return false;
    }
  }

  function advance(): void {
    if (!view) return;
    const next = view.questions.findIndex((q, k) => k > i && q.answer == null && !q.picked);
    if (next >= 0) i = next;
    else showDone = true;
    draw();
    ctx.main.querySelector<HTMLElement>("h1")?.focus();
  }

  async function pick(q: Question, o: Option, reason?: string): Promise<void> {
    if (o.needs === "class" && q.classes?.length) { q.classFor = o; draw(); return; }   // the class is picked below
    q.classFor = null;
    const rec = q.recommendation;
    if (rec && rec.option !== o.key && !reason) { drawReason(q, o); return; }
    if (!(await save(q, o.key, reason))) return;
    q.answer = o.key;
    q.disagreeReason = reason ?? null;
    toast(c.saved);
    advance();
  }

  async function pickCategory(q: Question, key: string): Promise<void> {
    try { await api.post(paths.labels(jobId), { items: [{ q_id: q.id, category: key }] }); }
    catch (err) { toast(plain(err), "✕"); return; }
    q.picked = q.categories?.find((x) => x.key === key)?.label ?? key;
    q.answer = null;
    toast(c.saved);
    advance();
  }

  function otherBlock(q: Question): HTMLElement | null {
    if (!q.categories?.length || !view?.canAnswer) return null;
    const sel = h("select", { id: "other-cat" }, h("option", { value: "" }, c.otherNone),
      ...q.categories.map((x) => h("option", { value: x.key }, x.label))) as HTMLSelectElement;
    const btn = h("button", { type: "button", class: "btn btn--secondary btn--lg", "data-action": "questions#label-decide" },
      c.otherSave) as HTMLButtonElement;
    btn.addEventListener("click", async () => {
      if (!sel.value) { sel.focus(); return; }
      const restore = busy(btn, c.otherSave);
      await pickCategory(q, sel.value);
      restore();
    });
    return h("div", { class: "pg3-field qs-other" }, h("label", { for: "other-cat" }, c.otherLabel), sel,
      h("div", { style: "margin-top:12px" }, btn));
  }

  // step 7's account-class question: the choice "Choose its class from the list" is saved with the class picked here
  function classBlock(q: Question): HTMLElement | null {
    const o = q.classFor;
    if (!o || !q.classes?.length || !view?.canAnswer) return null;
    const sel = h("select", { id: "account-class" }, h("option", { value: "" }, c.classNone),
      ...q.classes.map((x) => h("option", { value: x.key }, x.label))) as HTMLSelectElement;
    const btn = h("button", { type: "button", class: "btn btn--primary btn--lg", "data-action": "questions#account-class" },
      c.classSave) as HTMLButtonElement;
    btn.addEventListener("click", async () => {
      if (!sel.value) { sel.focus(); return; }
      const restore = busy(btn, c.classSave);
      const ok = await save(q, o.key, undefined, sel.value);
      restore();
      if (!ok) return;
      q.answer = o.key;
      q.picked = q.classes?.find((x) => x.key === sel.value)?.label ?? sel.value;
      q.classFor = null;
      toast(c.saved);
      advance();
    });
    return h("div", { class: "pg3-field qs-other" }, h("label", { for: "account-class" }, c.classLabel), sel,
      h("div", { style: "margin-top:12px" }, btn));
  }

  async function skip(q: Question): Promise<void> {
    if (!(await save(q, "assumption"))) return;
    q.answer = "skip";
    advance();
  }

  function drawReason(q: Question, o: Option): void {
    const box = ctx.main.querySelector<HTMLElement>("#reason-box");
    if (!box) return;
    const input = h("input", { id: "reason", maxlength: "300", "aria-describedby": "reason-err" }) as HTMLInputElement;
    const err = h("p", { class: "pg3-field__err", id: "reason-err", role: "alert" });
    const saveBtn = h("button", { type: "button", class: "btn btn--secondary btn--lg" }, c.saveReason) as HTMLButtonElement;
    saveBtn.addEventListener("click", async () => {
      const v = input.value.trim();
      if (v.length < 3 || v.length > 300) { err.textContent = c.reasonErr; input.setAttribute("aria-invalid", "true"); input.focus(); return; }
      const restore = busy(saveBtn, c.saveReason);
      await pick(q, o, v);
      restore();
    });
    mount(box, h("div", { class: "pg3-field" }, h("label", { for: "reason" }, c.reasonLabel), input, err), h("div", { style: "margin-top:12px" }, saveBtn));
    input.focus();
  }

  /* a step stopped after its tries (escalation.decide; 04 §3.18): the person chooses what happens next */
  function decisionBlock(): HTMLElement | null {
    if (!escalationCards.length) return null;
    const card = (e: EscalationCard): HTMLElement => {
      const box = h("div", { class: "s-card", "data-action": "questions#escalation" }, h("p", {}, c.decideLede(e.step, e.fileName)),
        ...(e.why ?? []).map((w) => h("p", {}, w)),
        ...(e.repeats && !(e.why ?? []).length ? [h("p", { class: "muted" }, c.decideRepeats)] : []));
      if (!e.canDecide) { box.appendChild(h("p", { class: "muted" }, c.decideOwnerOnly)); return box; }
      for (const choice of e.choices) {
        const btn = h("button", { type: "button", class: "btn btn--secondary btn--lg", "data-action": `questions#escalation-${choice.id}` }, choice.label) as HTMLButtonElement;
        btn.addEventListener("click", async () => {
          const restore = busy(btn, choice.label);
          try {
            await api.post(paths.escalationDecide(e.id), { choice: choice.id });
            if (choice.id === "edit_text") { ctx.navigate(`/jobs/${encodeURIComponent(jobId)}/playbook`); return; }
            toast(c.decideSaved); escalationCards = escalationCards.filter((x) => x !== e); draw();
          } catch (err) { toast(plain(err), "✕"); }
          finally { restore(); }
        });
        box.appendChild(h("div", { style: "margin-top:12px" }, btn));
      }
      return box;
    };
    return h("section", { class: "qs-plans", "aria-labelledby": "decide-t" }, h("h2", { id: "decide-t" }, c.decideTitle), ...escalationCards.map(card));
  }

  /* say what a file is (intake.confirm; 04 step 1: the person picks from a list, never types a figure) */
  function intakeBlock(): HTMLElement | null {
    if (!intakeCards.length) return null;
    const select = (id: string, label: string, options: [string, string][], value: string | null): [HTMLElement, HTMLSelectElement] => {
      const el = h("select", { id }, ...options.map(([v, text]) => h("option", { value: v }, text))) as HTMLSelectElement;
      el.value = value ?? "";
      return [h("div", { class: "pg3-field" }, h("label", { for: id }, label), el), el];
    };
    const dateBox = (id: string, label: string, value: string | null): [HTMLElement, HTMLInputElement] => {
      const el = h("input", { id, type: "date" }) as HTMLInputElement;
      el.value = value ?? "";
      return [h("div", { class: "pg3-field" }, h("label", { for: id }, label), el), el];
    };
    const card = (f: IntakeCard): HTMLElement => {
      const box = h("div", { class: "s-card", "data-action": "questions#intake-confirm" }, h("p", {}, h("strong", {}, f.fileName)),
        ...(f.saved ? [h("p", {}, `✓ ${c.intakeSavedNote}`)] : f.problems.map((p) => h("p", {}, `! ${p}`))));
      if (!f.canConfirm) { box.appendChild(h("p", { class: "muted" }, c.intakeOwnerOnly)); return box; }
      const skip: [string, string] = ["", c.intakeSkip];
      const [kindRow, kind] = select(`kind-${f.fileId}`, c.intakeKind, [skip, ...f.kinds.map((k): [string, string] => [k.id, k.label])], f.suggested.kind);
      const [fromRow, from] = dateBox(`from-${f.fileId}`, c.intakeFrom, f.suggested.periodFrom);
      const [toRow, to] = dateBox(`to-${f.fileId}`, c.intakeTo, f.suggested.periodTo);
      const [curRow, currency] = select(`cur-${f.fileId}`, c.intakeCurrency, [skip, ...f.currencies.map((x): [string, string] => [x, x])], f.suggested.currency);
      const [unitRow, units] = select(`units-${f.fileId}`, c.intakeUnits, [skip, ...f.units.map((x): [string, string] => [x, x])], f.suggested.units);
      const save = h("button", { type: "button", class: "btn btn--secondary btn--lg", "data-action": "questions#intake-save" }, c.intakeSave) as HTMLButtonElement;
      save.addEventListener("click", async () => {
        const restore = busy(save, c.intakeSave);
        const period = from.value && to.value ? { from: from.value, to: to.value } : null;
        try {
          await api.post(paths.intakeConfirm(f.fileId), { label: { kind: kind.value, period, currency: currency.value || null, units: units.value || null } });
          toast(c.intakeSaved); f.saved = true;
          f.suggested = { ...f.suggested, kind: kind.value, periodFrom: from.value, periodTo: to.value, currency: currency.value, units: units.value };
          draw();
        } catch (err) { toast(plain(err), "✕"); }
        finally { restore(); }
      });
      box.append(h("p", {}, c.intakeLede), kindRow, fromRow, toRow, curRow, unitRow, h("div", { style: "margin-top:12px" }, save));
      return box;
    };
    return h("section", { class: "qs-plans", "aria-labelledby": "intake-t" }, h("h2", { id: "intake-t" }, c.intakeTitle), ...intakeCards.map(card));
  }

  /* what a reading plan reads: the first records, the totals and balances, so "Looks right" is a real check */
  function previewBlock(p: ReadingPlanView): HTMLElement | null {
    const v = p.preview;
    if (!v) return null;
    const label = (f: string) => f.replace(/_/g, " ");
    const table = h("table", { class: "qs-preview" },
      h("thead", {}, h("tr", {}, ...v.fields.map((f) => h("th", { scope: "col" }, label(f))))),
      h("tbody", {}, ...v.rows.map((r) => h("tr", {}, ...r.map((x) => h("td", {}, x))))));
    const totals = v.totals.length ? [h("p", {}, c.plansTotals), h("ul", {}, ...v.totals.map((t) =>
      h("li", {}, `${t.addsUp ? "✓" : "✕"} ${t.label}: ${Object.values(t.amounts).join(", ")} (${t.addsUp ? c.plansTotalOk : c.plansTotalBad})`)))] : [];
    const balances = Object.keys(v.balances).length ? [h("p", {}, c.plansBalances), h("ul", {}, ...Object.entries(v.balances)
      .map(([k, x]) => h("li", {}, `${label(k)}: ${x}`)))] : [];
    const twin = p.twin ? h("p", {}, p.twin.read ? `${p.twin.passed ? "✓" : "✕"} ${c.plansTwinRead}` : c.plansTwinOther) : null;
    return h("div", { class: "qs-preview-box" }, h("p", {}, c.plansReads(String(v.recordCount))),
      h("div", { style: "overflow-x:auto" }, table),
      v.rowsSkipped ? h("p", {}, c.plansSkipped(String(v.rowsSkipped))) : null, ...totals, ...balances, twin);
  }

  /* how we'll read your files (recipe.get / recipe.confirm / recipe.map; 04 §3 step 3) */
  function plansBlock(): HTMLElement | null {
    if (!plans.length) return null;
    const card = (p: ReadingPlanView): HTMLElement => {
      const lines = [p.addsUp ? h("p", {}, "✓ ", c.plansAddsUp) : null,
        p.pageCheck.length && p.pageCheck.every((x) => x.ok) ? h("p", {}, "✓ ", c.plansPageCheck) : null,
        ...p.pageCheck.filter((x) => !x.ok).map((x) => h("p", {}, `! ${c.plansProblem} ${x.note}`))];
      const box = h("div", { class: "s-card", "data-action": "questions#recipe" }, h("p", {}, p.message), ...lines,
        previewBlock(p));
      if (p.canConfirm && p.readingPlanId) {
        const btn = h("button", { type: "button", class: "btn btn--secondary btn--lg", "data-action": "questions#recipe-confirm" }, c.plansConfirm) as HTMLButtonElement;
        btn.addEventListener("click", async () => {
          const restore = busy(btn, c.plansConfirm);
          try { await api.post(paths.readingPlanConfirm(p.readingPlanId!), {}); toast(c.plansConfirmed); plans = plans.filter((x) => x !== p); draw(); }
          catch (err) { toast(plain(err), "✕"); }
          finally { restore(); }
        });
        box.appendChild(h("div", { style: "margin-top:12px" }, btn));
      } else if (p.canMapColumns) {
        const inputs = p.columns.map((name) => ({ name, el: h("input", { id: `col-${p.fileId}-${name}`, inputmode: "numeric", maxlength: "3" }) as HTMLInputElement }));
        const save = h("button", { type: "button", class: "btn btn--secondary btn--lg", "data-action": "questions#column-map" }, c.plansMapSave) as HTMLButtonElement;
        save.addEventListener("click", async () => {
          const map = Object.fromEntries(inputs.filter((x) => x.el.value.trim()).map((x) => [x.name, x.el.value.trim()]));
          const restore = busy(save, c.plansMapSave);
          try { await api.post(paths.columnMap(p.fileId), { column_map: map }); toast(c.plansMapSaved); plans = plans.filter((x) => x !== p); draw(); }
          catch (err) { toast(plain(err), "✕"); }
          finally { restore(); }
        });
        box.append(h("p", {}, c.plansMapLede),
          ...inputs.map((x) => h("div", { class: "pg3-field" }, h("label", { for: x.el.id }, x.name), x.el)),
          h("div", { style: "margin-top:12px" }, save));
      }
      return box;
    };
    return h("section", { class: "qs-plans", "aria-labelledby": "plans-t" }, h("h2", { id: "plans-t" }, c.plansTitle), ...plans.map(card));
  }

  function draw(): void {
    if (!view) return;
    const head = [
      h("a", { class: "qs-back", href: `/jobs/${encodeURIComponent(jobId)}` }, c.back),
      h("p", { class: "qs-for" }, `${c.about} `, h("strong", {}, view.clientName), `: ${view.problem}`),
      decisionBlock(),
      intakeBlock(),
      plansBlock(),
    ].filter((x): x is HTMLElement => x !== null);
    if (!view.questions.length) {
      mount(ctx.main, ...head, h("div", { class: "qs-empty" }, h("h1", { tabindex: "-1" }, c.empty), h("p", { style: "margin-top:24px" }, bigLink(c.backHome, "/"))));
      return;
    }
    if (showDone) { drawDone(head); return; }
    const q = view.questions[i];
    const dots = h("div", { class: "qs-dots", "aria-hidden": "true" }, ...view.questions.map((x, k) =>
      h("span", { class: `qs-dot${x.answer === "skip" ? " is-skip" : x.answer ? " is-done" : ""}${k === i ? " is-now" : ""}` })));
    const cards = h("div", { class: "qs-opts" }, ...q.options.map((o, k) => {
      const picked = q.answer === o.key;
      return h("button", {
        type: "button", class: `qs-opt${picked ? " is-picked" : ""}`, disabled: !view!.canAnswer,
        "aria-keyshortcuts": String(k + 1), "aria-pressed": String(picked),
        onclick: () => void pick(q, o),
      },
        h("span", { class: "qs-opt__tag" }, picked ? c.yourAnswer : `${c.choose} · ${o.key}`),
        h("span", { class: "qs-opt__label" }, o.label),
        h("span", { class: "qs-opt__effect" }, h("b", {}, c.whatChanges), ` ${effectText(o)}`));
    }));
    const rec = q.recommendation;
    const recEl = rec
      ? recBlock({
          label: `${rec.option} · ${q.options.find((o) => o.key === rec.option)?.label ?? ""}`,
          strength: rec.strength, why: rec.why,
          proof: rec.proof.map((p) => ({ display: p.display, source: p.source, open: p.open ?? p.href ?? null })),
          changeMind: rec.changeMind ?? rec.would_change_our_mind ?? null,
        })
      : h("p", { class: "qs-decide" }, copy.rec.none);
    mount(ctx.main, ...head,
      h("div", { class: "qs-prog" }, dots, h("span", { class: "qs-count" }, c.progress(i + 1, view.questions.length))),
      h("p", { class: "qs-kind" }, c.kinds[q.kind] ?? ""),
      h("h1", { class: "qs-q", tabindex: "-1" }, q.text),
      q.account ? h("p", { class: "qs-why" }, c.classAccount(q.account)) : null,
      h("p", { class: "qs-why" }, q.why),
      cards,
      q.picked ? h("p", { class: "qs-decide" }, q.classes?.length ? c.classChosen(q.picked) : c.otherChosen(q.picked)) : null,
      classBlock(q),
      otherBlock(q),
      h("div", { id: "reason-box", class: "qs-reason" }),
      h("div", { class: "qs-rec" }, recEl),
      view.canAnswer ? null : h("p", { class: "qs-decide" }, c.readOnly),
      h("div", { class: "qs-foot" },
        q.canSkip && view.canAnswer && ["question", "sorting"].includes(q.kind)
          ? h("button", { type: "button", class: "qs-link", "aria-keyshortcuts": "S", onclick: () => void skip(q) }, c.skip) : h("span"),
        h("span", { class: "qs-nav" },
          i > 0 ? h("button", { type: "button", class: "qs-link", onclick: () => { i -= 1; draw(); } }, c.previous) : null,
          i < view.questions.length - 1
            ? h("button", { type: "button", class: "qs-link", onclick: () => { i += 1; draw(); } }, c.next) : null,
          nextOpen() >= 0
            ? h("button", { type: "button", class: "qs-link", onclick: () => { i = nextOpen(); draw(); } }, c.nextOpen)
            : null)));
  }

  /** The next question after this one that still waits for an answer (wraps to the start), or -1. */
  function nextOpen(): number {
    if (!view) return -1;
    const open = (k: number) => view!.questions[k].answer == null && !view!.questions[k].picked;
    for (let k = i + 1; k < view.questions.length; k++) if (open(k)) return k;
    for (let k = 0; k < i; k++) if (open(k)) return k;
    return -1;
  }

  function drawDone(head: HTMLElement[]): void {
    if (!view) return;
    const skipped = view.questions.filter((q) => q.answer === "skip").length;
    const items = view.questions.map((q, k) => {
      const o = q.options.find((x) => x.key === q.answer);
      const rec = q.recommendation;
      const line = q.picked ? c.otherChosen(q.picked) : q.answer === "skip" ? c.skipped
        : !o ? "" : rec && rec.option === o.key ? c.followed(o.label) : q.disagreeReason ? c.differed(o.label, q.disagreeReason) : c.chosen(o.label);
      return h("li", { class: `qs-item${q.answer === "skip" ? " is-skip" : ""}` },
        h("p", { class: "qs-item__q" }, q.text), h("p", { class: "qs-item__a" }, line),
        view!.canAnswer ? h("p", { class: "qs-item__fix" }, h("button", { type: "button", class: "qs-link", onclick: () => { i = k; showDone = false; draw(); } }, c.change)) : null);
    });
    const send = view.canAnswer ? bigButton(c.send) : null;
    send?.addEventListener("click", async () => {
      const restore = busy(send, c.sending);
      try { await api.post(paths.questionsFinish(jobId), {}); toast(c.sent); ctx.navigate(`/jobs/${encodeURIComponent(jobId)}`); }
      catch (err) { toast(plain(err), "✕"); }
      finally { restore(); }
    });
    mount(ctx.main, ...head, h("div", { class: "qs-done" },
      h("h1", { tabindex: "-1" }, c.doneH1), h("p", {}, c.doneLede),
      skipped ? h("p", {}, c.skippedNote(String(skipped))) : null,
      h("ul", { class: "qs-list" }, ...items),
      send));
  }

  load().catch((err) => errorState(ctx.main, copy.states.couldNotLoad, err, () => void load().catch(() => undefined)));
  return () => document.removeEventListener("keydown", onKey);
}
