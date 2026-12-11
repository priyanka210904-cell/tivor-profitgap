// Demo console (/dev/demo, developers only): the mock client and jobs of services/api/mock.py, under /api/demo.
// Runs a job through the 16 steps and uploads a file. Steps 6 to 8 run for real on the synthetic sample;
// step 7's questions are answered here. Every other step is a placeholder and is marked as one.
// The product screens are the pages in ../pages (05 §6); the Pipeline page (/dev/pipeline) runs steps 4 to Prepare.
import { devCopy } from "../copy.en";
import "@tivor/ui-kit/base.css";
import "./console.css";
import { api, el, mockBanner } from "@tivor/ui-kit";
import { testPanel } from "./testlab";

type Client = { id: string; code: string; name: string; country: string };
type Step = { step: number; name: string; stage: string; status: string; real: boolean; engine: boolean; note: string };
type CheckedFile = { file_id: string; name: string; kind: string; records: string };
type Job = {
  id: string; code: string; client_id: string; problem: string; status: string; status_note: string | null;
  checked_files: CheckedFile[]; files: { id: string; name: string; format: string }[]; files_note: string; steps: Step[];
};

type Option = { id: string; label: string; category: string | null; effect: string; effect_note: string | null; needs?: "class" | "date" | null };
type Proof = { shows: string; where: string };
type Recommendation = { option: string; label: string; strength: string; why: string; would_change: string; counter: string | null; proof: Proof[] };
type Answer = { option: string | null; category: string | null; reason: string | null; at: string };
type Question = {
  question_id: string; kind: "label" | "warning_word" | "resort" | "account_class" | "trial_balance_date" | "balance_sheet_date" | "bank_source" | "person"
    | "ageing_date" | "ageing_class" | "payment_source";   // contract v34
  text: string; word: string | null; money: string | null;
  classes?: { class: string; label: string }[]; date_range?: { from: string | null; to: string | null };
  blocks: boolean; options: Option[]; other_categories: { category: string; label: string }[];
  recommendation: Recommendation | null; no_recommendation: string | null; answer: Answer | null;
  timed_out: boolean; timed_out_text: string | null;
};
type MoneyRow = { category: string; label: string; amount: string };
// Step 7's escalation card (04 §3.18, §3.18a): the choices first, then our recommendation, why, proof, what would change our mind.
type EscalationCard = {
  card: string;
  options: { choice: string; label: string; effect: string; recommended: boolean }[];
  recommendation: { choice: string; label: string; strength: string; why: string; counter: string; would_change: string } | null;
  no_recommendation: string | null;
  proof: { what: string; lines: Proof[] }[];
  decision: { choice: string; reason: string | null; at: string } | null;
};
type Step7View = {
  ran: boolean; status: string; status_text: string; stand_ins: string;
  checks?: { id: string; ok: boolean; text: string }[];
  money_in?: MoneyRow[]; money_out?: MoneyRow[]; money_in_total?: string; money_out_total?: string;
  set_aside?: { what: string; label: string; lines: string; amount: string }[];
  questions?: Question[]; sign_off?: string[]; tries?: string; timeout_minutes?: string; questions_since?: string | null;
  counts?: { open: string; timed_out: string; answered: string };
  escalation?: EscalationCard | null;
};

let app: HTMLElement = document.createElement("div");

// Status is shown by icon and word, never by colour alone (CLAUDE.md U4).
const STATUS: Record<string, string> = {
  passed: "✓ Passed", waiting_person: "! Waiting for you", waiting_human: "! Waiting for you",
  waiting_files: "! Waiting for files", escalated: "✕ Stopped", locked: "Not started", ready: "Ready",
  retrying: "Trying again", running: "Not finished", stale: "! Out of date", skipped: "– Skipped: not built yet", delivered: "✓ Delivered",
};
const said = (status: string) => STATUS[status] ?? status;

async function render(): Promise<void> {
  const [health, clients, jobs] = await Promise.all([
    api<{ status: string; database: string }>("/healthz"),
    api<{ items: Client[] }>("/api/demo/clients"),
    api<{ items: Job[] }>("/api/demo/jobs"),
  ]);
  const cards = await Promise.all(jobs.items.map(jobCard));
  app.replaceChildren(
    el("p", {}, el("a", { href: "/dev" }, "← Developer tools")),
    el("h1", {}, "Demo console"),
    mockBanner(),
    el("p", { class: "muted" }, `API: ${health.status} · Database: ${health.database}`),
    el("h2", {}, "Clients"),
    ...clients.items.map((c) => el("div", { class: "card" }, `${c.name} (${c.code}, ${c.country})`)),
    el("h2", {}, "Jobs"),
    ...cards,
  );
}

async function jobCard(job: Job): Promise<HTMLElement> {
  const runButton = el("button", {}, "Run all 16 steps");
  runButton.addEventListener("click", async () => {
    runButton.setAttribute("disabled", "");
    runButton.textContent = "Running…";
    await api(`/api/demo/jobs/${job.id}/run`, { method: "POST" });
    await render();
  });

  const fileInput = el("input", { type: "file" }) as HTMLInputElement;
  fileInput.addEventListener("change", async () => {
    if (!fileInput.files?.length) return;
    const form = new FormData();
    form.append("file", fileInput.files[0]);
    await api(`/api/demo/jobs/${job.id}/uploads`, { method: "POST", body: form });
    await render();
  });

  const rows = job.steps.map((s) =>
    el("tr", {},
      el("td", {}, s.stage),
      el("td", {}, `${s.step}. ${s.name}`,
        s.real ? null : el("span", { class: "tag" }, s.engine ? "real jobs only" : "not built yet")),
      el("td", {}, said(s.status)),
      el("td", { class: "muted small" }, s.real ? s.note : ""),
    ),
  );

  const step7 = job.steps.find((s) => s.step === 7)!;
  const sorting = ["locked", "ready"].includes(step7.status) ? null : await step7Section(job);
  const step8 = job.steps.find((s) => s.step === 8)!;
  const computing = ["locked", "ready", "skipped"].includes(step8.status) ? null : await step8Section(job);  // stale: says so

  return el(
    "div",
    { class: "card" },
    el("strong", {}, `${job.code} · ${said(job.status)}`),
    job.status_note ? el("p", { class: "small" }, job.status_note) : null,
    el("p", {}, job.problem),
    el("p", {}, el("strong", {}, devCopy.filesTheNumbersComeFrom),
      job.checked_files.length
        ? job.checked_files.map((f) => `${f.name} (${f.kind}, ${f.records} lines)`).join(" · ")
        : "none yet"),
    el("p", { class: "muted" }, devCopy.otherFilesOnThisJob(job.files.map((f) => f.name).join(", ") || "none")),
    el("p", {}, devCopy.uploadAFile, fileInput),
    el("p", { class: "muted small" }, job.files_note),
    el("p", { class: "muted small" },
      devCopy.thisDemoHasNoReal +
      "real jobs; steps marked \"not built yet\" are skipped and check nothing."),
    el("table", {}, el("tr", {}, el("th", {}, "Stage"), el("th", {}, "Step"), el("th", {}, "Status"), el("th", {}, "")), ...rows),
    el("p", {}, runButton),
    sorting,
    computing,
    testPanel(job.id, job.files),
  );
}

// ---------------------------------------------------------------- step 8: every figure worked out twice

type Cell = { display: string; trust: string };
type Step8View = {
  ran: boolean; status: string; status_text: string; stand_ins?: string; problems?: string[];
  checks?: { id: string; ok: boolean; text: string }[];
  both_agree?: boolean; version?: string; fingerprint?: string; periods?: string[];
  headline?: { id: string; name: string; cells: Record<string, Cell> }[];
  matching?: Record<string, string>; questions?: { text: string; period: string }[];
};

const MATCHING_WORDS: Record<string, string> = {
  matched: devCopy.customerReceiptsMatchedToInvoices, exact: "matched exactly", within_tolerance: "within the small allowed difference",
  part_payments: "part payments", receipts_not_matched: devCopy.customerReceiptsNotMatched, invoices_open: devCopy.invoicesStillOpen,
  cut_off_by_the_limit: devCopy.receiptsWithTooManyOpen,
};

async function step8Section(job: Job): Promise<HTMLElement> {
  const v = await api<Step8View>(`/api/demo/jobs/${job.id}/compute`);
  const box = el("section", { class: "step7" }, el("h2", {}, "Step 8 · Working out every figure twice"));
  box.append(el("p", { class: "status" }, `${said(v.status)} · ${v.status_text}`));
  if (!v.ran) return box;
  if (v.stand_ins) box.append(el("p", { class: "notice small" }, v.stand_ins));
  box.append(
    el("h3", {}, "Checks"),
    el("ul", { class: "checks" }, ...(v.checks ?? []).map((c) => el("li", {}, `${c.ok ? "✓" : "✕"} ${c.text}`))),
  );
  if (v.problems?.length) box.append(el("ul", {}, ...v.problems.map((p) => el("li", {}, `! ${p}`))));
  if (!v.headline) return box;
  box.append(
    el("p", { class: "small" }, `${v.both_agree ? "✓ Both calculations agree exactly." : "✕ The two calculations differ."} ` +
      `Locked numbers, version ${v.version} · Data fingerprint ${v.fingerprint}`),
    el("h3", {}, "Headline figures"),
    el("table", {},
      el("tr", {}, el("th", {}, "Figure"), ...v.periods!.map((p) => el("th", { class: "num" }, p === "ALL" ? "All years" : p))),
      ...v.headline.map((r) => el("tr", {}, el("td", {}, r.name),
        ...v.periods!.map((p) => el("td", { class: "num" }, r.cells[p].display, el("span", { class: "trust" }, r.cells[p].trust))))),
    ),
    el("h3", {}, devCopy.matchingReceiptsToInvoices),
    el("ul", {}, ...Object.entries(v.matching ?? {}).map(([k, n]) => el("li", {}, `${MATCHING_WORDS[k] ?? k}: ${n}`))),
  );
  if (v.questions?.length) {
    box.append(el("h3", {}, devCopy.questionsForTheNextStep),
      el("ul", {}, ...v.questions.map((q) => el("li", {}, `${q.period === "ALL" ? "" : q.period + ": "}${q.text}`))));
  }
  return box;
}

// ---------------------------------------------------------------- step 7: sorting the money

async function step7Section(job: Job): Promise<HTMLElement> {
  const v = await api<Step7View>(`/api/demo/jobs/${job.id}/labels`);
  const box = el("section", { class: "step7" }, el("h2", {}, "Step 7 · Sorting every bank line"));
  if (!v.ran) {
    box.append(el("p", {}, v.status_text));
    return box;
  }
  box.append(
    el("p", { class: "status" }, `${said(v.status)} · ${v.status_text}`),
    el("p", { class: "notice small" }, v.stand_ins),
  );
  if (v.escalation) box.append(escalationCard(job, v.escalation));

  const questions = v.questions ?? [];
  const open = questions.filter((q) => !q.answer && !q.timed_out);
  if (questions.length) {
    const holding = open.filter((q) => q.blocks).length;
    const c = v.counts!;
    box.append(
      el("h3", {}, devCopy.questionsForYouCOpen(c.open, c.timed_out, c.answered)),
      el("p", { class: "muted small" },
        `${holding} of the open questions hold this step up. Questions with no answer after ${v.timeout_minutes} minutes ` +
        "get the safe choice, are marked as an assumption and are listed for sign-off; you can still answer them."),
      ...questions.map((q) => questionCard(job, q)),
    );
  }

  box.append(
    el("h3", {}, "Checks"),
    el("ul", { class: "checks" }, ...(v.checks ?? []).map((c) => el("li", {}, `${c.ok ? "✓" : "✕"} ${c.text}`))),
    el("h3", {}, devCopy.moneyByCategory),
    el("div", { class: "two" },
      moneyTable("Money in", v.money_in ?? [], v.money_in_total ?? ""),
      moneyTable("Money out", v.money_out ?? [], v.money_out_total ?? ""),
    ),
  );
  if (v.set_aside?.length) {
    box.append(
      el("h3", {}, "Sorted, but set aside in the figures"),
      el("table", {}, ...v.set_aside.map((r) =>
        el("tr", {}, el("td", {}, `${r.label} (${r.lines} ${r.lines === "1" ? "line" : "lines"})`), el("td", { class: "num" }, r.amount)))),
    );
  }
  if (v.sign_off?.length) {
    box.append(el("h3", {}, devCopy.forTheReviewerAtSign), el("ul", {}, ...v.sign_off.map((s) => el("li", {}, s))));
  }
  box.append(el("p", { class: "muted small" }, devCopy.triesSoFarVTries(v.tries)));
  return box;
}

function moneyTable(title: string, rows: MoneyRow[], total: string): HTMLElement {
  return el("table", {},
    el("tr", {}, el("th", {}, title), el("th", { class: "num" }, "")),
    ...rows.map((r) => el("tr", {}, el("td", {}, r.label), el("td", { class: "num" }, r.amount))),
    el("tr", { class: "total" }, el("td", {}, "Total"), el("td", { class: "num" }, total)),
  );
}

function escalationCard(job: Job, c: EscalationCard): HTMLElement {
  const card = el("div", { class: "question" },
    el("p", { class: "q" }, "Step 7 stopped. What should happen next?"),
  );
  const name = `esc-${c.card.slice(0, 12)}`;
  const open = !c.decision;
  card.append(el("p", { class: "small" }, el("strong", {}, "Your choices")),
    el("div", { class: "choices" }, ...c.options.map((o) => el("label", {},
      open ? el("input", { type: "radio", name, value: o.choice }) : null,
      ` ${o.label}`, el("span", { class: "effect" }, o.effect)))));
  if (c.recommendation) {
    const r = c.recommendation;
    card.append(el("div", { class: "rec" },
      el("p", {}, el("strong", {}, "Our recommendation: "), `${r.label} (${r.strength})`),
      el("p", {}, el("strong", {}, "Why: "), r.why),
      el("p", {}, el("strong", {}, "Proof:")),
      el("ul", {}, ...c.proof.map((p) => el("li", {}, p.what,
        el("ul", {}, ...p.lines.map((l) => el("li", {}, `${l.shows} — ${l.where}`)))))),
      el("p", {}, el("strong", {}, devCopy.keepInMind), r.counter),
      el("p", {}, el("strong", {}, devCopy.whatWouldChangeOurMind), r.would_change),
    ));
  } else {
    if (c.no_recommendation) card.append(el("p", { class: "muted" }, c.no_recommendation));
    if (c.proof.length) {
      card.append(el("p", { class: "small" }, el("strong", {}, devCopy.whatWeFound)),
        el("ul", {}, ...c.proof.map((p) => el("li", {}, p.what,
          el("ul", {}, ...p.lines.map((l) => el("li", {}, `${l.shows} — ${l.where}`)))))));
    }
  }
  if (c.decision) {
    const chosen = c.options.find((o) => o.choice === c.decision!.choice)?.label ?? c.decision.choice;
    card.append(el("p", { class: "answered" }, `✓ Your decision: ${chosen}${c.decision.reason ? ` · Reason: ${c.decision.reason}` : ""}`));
    return card;
  }
  const reason = el("textarea", { rows: "2", placeholder: "Your reason (needed if you choose differently from our recommendation)" }) as HTMLTextAreaElement;
  const error = el("p", { class: "error", role: "alert" });
  const save = el("button", { class: "secondary" }, "Save decision");
  save.addEventListener("click", async () => {
    const picked = card.querySelector<HTMLInputElement>(`input[name="${name}"]:checked`);
    if (!picked) { error.textContent = "! Choose what should happen first."; return; }
    const body: Record<string, string> = { choice: picked.value };
    if (reason.value.trim()) body.reason = reason.value.trim();
    save.setAttribute("disabled", "");
    save.textContent = "Saving…";
    try {
      await api(`/api/demo/jobs/${job.id}/step7/escalation`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      await render();
    } catch (err) {
      error.textContent = `! ${(err as Error).message}`;
      save.removeAttribute("disabled");
      save.textContent = "Save decision";
    }
  });
  card.append(reason, el("p", {}, save), error);
  return card;
}

function questionCard(job: Job, q: Question): HTMLElement {
  const card = el("div", { class: "question" },
    el("p", { class: "q" }, `${q.question_id} · ${q.text}`),
    el("p", { class: "muted small" },
      [q.money ? `Money involved: ${q.money}` : null, q.word ? `Word found: "${q.word}"` : null,
       q.timed_out ? null : q.blocks ? devCopy.holdsThisStepUp : devCopy.doesNotHoldThisStep].filter(Boolean).join(" · ")),
  );
  if (q.timed_out_text) card.append(el("p", { class: "timed-out" }, `! ${q.timed_out_text}`));

  const name = `q-${q.question_id}`;
  const open = !q.answer;
  const effect = (o: Option) => el("span", { class: "effect" }, o.effect);
  const choices = el("div", { class: "choices" },
    ...q.options.map((o) => el("label", {},
      open ? el("input", { type: "radio", name, value: `option:${o.id}` }) : null,
      ` ${o.label}`, effect(o),
      // S7-2: an account's class from the list, or a typed trial-balance date
      open && o.needs === "class" ? el("select", { "data-class-for": name },
        el("option", { value: "" }, devCopy.chooseAClass),
        ...(q.classes ?? []).map((c) => el("option", { value: c.class }, c.label))) : null,
      open && o.needs === "date" ? el("input", { type: "date", "data-date-for": name,
        min: q.date_range?.from ?? "", max: q.date_range?.to ?? "" }) : null)),
  );
  if (open && q.other_categories.length) {
    const select = el("select", { "data-for": name },
      el("option", { value: "" }, devCopy.chooseACategory),
      ...q.other_categories.map((c) => el("option", { value: c.category }, c.label)),
    ) as HTMLSelectElement;
    choices.append(el("label", {}, el("input", { type: "radio", name, value: "other" }), " Something else: ", select));
  }
  const note = q.options.find((o) => o.effect_note)?.effect_note;
  card.append(el("p", { class: "small" }, el("strong", {}, "Your choices")), choices);
  if (note) card.append(el("p", { class: "muted small" }, note));

  if (q.recommendation) {
    const r = q.recommendation;
    card.append(el("div", { class: "rec" },
      el("p", {}, el("strong", {}, "Our recommendation: "), `${r.label} (${r.strength})`),
      el("p", {}, el("strong", {}, "Why: "), r.why),
      el("p", {}, el("strong", {}, "Proof:")),
      el("ul", {}, ...r.proof.map((p) => el("li", {}, `${p.shows} — ${p.where}`))),
      r.counter ? el("p", {}, el("strong", {}, devCopy.keepInMind), r.counter) : null,
      el("p", {}, el("strong", {}, devCopy.whatWouldChangeOurMind), r.would_change),
    ));
  } else if (q.no_recommendation) {
    card.append(el("p", { class: "muted" }, q.no_recommendation));
  }

  if (q.answer) {
    const chosen = q.options.find((o) => o.id === q.answer!.option)?.label ?? q.answer.category ?? "";
    card.append(el("p", { class: "answered" }, `✓ Your answer: ${chosen}${q.answer.reason ? ` · Reason: ${q.answer.reason}` : ""}`));
    return card;
  }

  const reason = el("textarea", { rows: "2", placeholder: "Your reason (needed if you choose differently from our recommendation)" }) as HTMLTextAreaElement;
  const error = el("p", { class: "error", role: "alert" });
  const save = el("button", { class: "secondary" }, "Save answer");
  save.addEventListener("click", async () => {
    const picked = card.querySelector<HTMLInputElement>(`input[name="${name}"]:checked`);
    if (!picked) { error.textContent = "! Choose an answer first."; return; }
    const body: Record<string, string> = { question_id: q.question_id };
    if (picked.value === "other") {
      const sel = card.querySelector<HTMLSelectElement>(`select[data-for="${name}"]`)!;
      if (!sel.value) { error.textContent = "! Choose a category from the list."; return; }
      body.category = sel.value;
    } else {
      body.option = picked.value.slice("option:".length);
      const needs = q.options.find((o) => o.id === body.option)?.needs;
      if (needs === "class") {
        const sel = card.querySelector<HTMLSelectElement>(`select[data-class-for="${name}"]`)!;
        if (!sel.value) { error.textContent = "! Choose the account's class from the list."; return; }
        body.account_class = sel.value;
      } else if (needs === "date") {
        const input = card.querySelector<HTMLInputElement>(`input[data-date-for="${name}"]`)!;
        if (!input.value) { error.textContent = "! Type the date."; return; }
        body.as_at = input.value;
      }
    }
    if (reason.value.trim()) body.reason = reason.value.trim();
    save.setAttribute("disabled", "");
    save.textContent = "Saving…";
    try {
      await api(`/api/demo/jobs/${job.id}/labels`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      await render();
    } catch (err) {
      error.textContent = `! ${(err as Error).message}`;
      save.removeAttribute("disabled");
      save.textContent = "Save answer";
    }
  });
  card.append(reason, el("p", {}, save), error);
  return card;
}

/** The /dev/demo page. */
export function demo(ctx: { main: HTMLElement; setTitle: (t: string) => void }): void {
  app = ctx.main;
  app.className = "dev-page";
  ctx.setTitle("Demo console");
  render().catch((err) => {
    app.replaceChildren(el("h1", {}, "Demo console"), el("p", { class: "notice" }, devCopy.couldNotReachTheApi(err.message)));
  });
}
