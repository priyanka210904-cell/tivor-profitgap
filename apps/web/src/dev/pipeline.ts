// Pipeline page (/dev/pipeline and /dev/pipeline/<run id>; developers only).
// Runs one job from step 4 (two readers) to the Prepare phase on synthetic files and shows each step in order:
// its status, the checks of its gate, the data at that point, the files it wrote (open any of them in full),
// and every stand-in it used instead of an AI session or a person. API: services/api/routes/pipeline.py.
// The browser shows the strings the API sends; it formats and computes nothing (CLAUDE.md §3.3).
import { devCopy } from "../copy.en";
import "@tivor/ui-kit/base.css";
import "./dev.css";
import { h, mount } from "@tivor/ui-kit";

type Check = { id: string; ok: boolean | null; text: string };
type Table = { title: string; columns: string[]; rows: string[][]; note: string | null };
type StepResult = {
  key: string; number: string; name: string; status: string; summary: string; checks: Check[];
  facts: { label: string; value: string }[]; tables: Table[]; files: { label: string; path: string }[];
  stand_ins: string[]; problems: string[]; started_at: string | null; seconds: string | null;
};
type RunFile = { id: string; name: string; format: string; size: string };
type Run = {
  id: string; label: string; status: string; created_at: string; running: boolean; sample: string | null;
  files: RunFile[]; steps: StepResult[]; step_list: { key: string; number: string; name: string }[];
};
type RunRow = { id: string; label: string; status: string; created_at: string; running: boolean;
  steps: { key: string; number: string; status: string }[] };
type Sample = { name: string; client: string; country: string; files: string[] };
type Ctx = { main: HTMLElement; params: Record<string, string>; setTitle: (t: string) => void; navigate: (to: string) => void };

// Status by icon and word, never by colour (CLAUDE.md U4).
const STATUS: Record<string, string> = {
  passed: "✓ Passed", failed: "✕ Did not pass", waiting_person: "! Waiting for a person", blocked: "! Blocked",
  error: "✕ Crashed", not_run: "– Not run", running: "… Running", new: "– Not run",
};
const said = (s: string) => STATUS[s] ?? s;
const CHECK = (ok: boolean | null) => (ok === true ? "✓" : ok === false ? "✕" : "–");

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(`${body.error?.message ?? res.statusText} ${body.error?.fix ?? ""}`.trim());
  return body as T;
}
const post = <T>(path: string, body: unknown) =>
  call<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/** The /dev/pipeline pages. Returns a cleanup that stops polling. */
export function pipeline(ctx: Ctx): () => void {
  ctx.main.className = "dev-page";
  let timer: number | undefined;
  let stopped = false;
  const stop = () => { stopped = true; if (timer) window.clearTimeout(timer); };
  if (ctx.params.id) {
    ctx.setTitle("Pipeline run");
    const tick = async () => {
      try {
        const run = await call<Run>(`/api/pipeline/runs/${encodeURIComponent(ctx.params.id)}`);
        if (stopped) return;
        mount(ctx.main, runPage(run, ctx, tick));
        if (run.running) timer = window.setTimeout(tick, 2000);
      } catch (err) {
        mount(ctx.main, back(), h("p", { class: "notice", role: "alert" }, `! ${(err as Error).message}`));
      }
    };
    void tick();
  } else {
    ctx.setTitle("Pipeline");
    void startPage(ctx);
  }
  return stop;
}

function back(to = "/dev/pipeline", label = "← All runs"): HTMLElement {
  return h("p", {}, h("a", { href: to }, label));
}

// ---------------------------------------------------------------- the list of runs, and starting one

async function startPage(ctx: Ctx): Promise<void> {
  const error = h("p", { class: "notice", role: "alert", hidden: true });
  const fail = (err: unknown) => { error.hidden = false; error.textContent = `! ${(err as Error).message}`; };
  const [samples, runs] = await Promise.all([
    call<{ items: Sample[] }>("/api/pipeline/samples").catch((e) => { fail(e); return { items: [] }; }),
    call<{ items: RunRow[] }>("/api/pipeline/runs").catch((e) => { fail(e); return { items: [] }; }),
  ]);

  const sampleButtons = samples.items.map((s) => {
    const b = h("button", { type: "button" }, `Run the ${s.name.toUpperCase()} sample`);
    b.addEventListener("click", async () => {
      b.setAttribute("disabled", ""); b.textContent = "Starting…";
      try { ctx.navigate(`/dev/pipeline/${(await post<Run>("/api/pipeline/runs", { sample: s.name })).id}`); }
      catch (e) { fail(e); b.removeAttribute("disabled"); b.textContent = `Run the ${s.name.toUpperCase()} sample`; }
    });
    return h("div", { class: "card" }, h("strong", {}, s.client), h("p", { class: "muted small" }, s.files.join(" · ")), b);
  });

  const input = h("input", { type: "file", multiple: true, accept: ".csv,.tsv,.txt,.pdf,.xlsx,.xlsm,.docx" }) as HTMLInputElement;
  const upload = h("button", { type: "button" }, devCopy.runOnTheseFiles);
  upload.addEventListener("click", async () => {
    if (!input.files?.length) { fail(new Error(devCopy.chooseOneOrMoreFiles)); return; }
    const form = new FormData();
    for (const f of Array.from(input.files)) form.append("files", f);
    upload.setAttribute("disabled", ""); upload.textContent = "Uploading…";
    try { ctx.navigate(`/dev/pipeline/${(await call<Run>("/api/pipeline/runs", { method: "POST", body: form })).id}`); }
    catch (e) { fail(e); upload.removeAttribute("disabled"); upload.textContent = devCopy.runOnTheseFiles; }
  });

  const rows = runs.items.map((r) =>
    h("tr", {},
      h("td", {}, h("a", { href: `/dev/pipeline/${r.id}` }, r.id)),
      h("td", {}, r.label),
      h("td", {}, r.running ? said("running") : said(r.status)),
      h("td", { class: "mono" }, r.steps.map((s) => `${s.number}${CHECK(s.status === "passed" ? true : s.status === "not_run" ? null : false)}`).join("  "))));

  mount(ctx.main,
    back("/dev", "← Developer tools"),
    h("h1", {}, "Pipeline: step 4 to Prepare"),
    h("p", {}, devCopy.runsOneJobThroughThe
      + "data at that point. AI sessions and the person are stand-ins here; every step that used one says so."),
    error,
    h("h2", {}, devCopy.startFromASample),
    h("div", { class: "dev-grid" }, ...sampleButtons),
    h("h2", {}, devCopy.orFromYourOwnSynthetic),
    h("p", { class: "muted small" }, devCopy.onlyFilesWhoseLayoutHas
      + "Steps 7 and 8 need AI answers, so files without a sample's recorded answers stop at step 7."),
    h("p", {}, input, " ", upload),
    h("h2", {}, "Runs"),
    runs.items.length
      ? h("div", { class: "dev-scroll" }, h("table", {}, h("tr", {}, h("th", {}, "Run"), h("th", {}, "What"), h("th", {}, "Status"), h("th", {}, "Steps")), ...rows))
      : h("p", { class: "muted" }, devCopy.noRunsYet));
}

// ---------------------------------------------------------------- one run

function runPage(run: Run, ctx: Ctx, refresh: () => void): HTMLElement {
  const byKey = new Map(run.steps.map((s) => [s.key, s]));
  const strip = h("ol", { class: "dev-strip" }, ...run.step_list.map((s) => {
    const r = byKey.get(s.key);
    const status = r ? r.status : run.running && !run.steps.some((x) => x.status !== "passed") && [...byKey.keys()].length === run.step_list.findIndex((x) => x.key === s.key) ? "running" : "not_run";
    return h("li", {}, h("a", { href: `#step-${s.key}` }, `${s.number}. ${s.name}`), h("span", { class: "dev-status" }, said(status)));
  }));
  const error = h("p", { class: "notice", role: "alert", hidden: true });
  const act = async (b: HTMLButtonElement, path: string, body: unknown, label: string) => {
    b.setAttribute("disabled", ""); b.textContent = "Starting…";
    try { await post(path, body); refresh(); }
    catch (e) { error.hidden = false; error.textContent = `! ${(e as Error).message}`; b.removeAttribute("disabled"); b.textContent = label; }
  };

  const sections = run.steps.map((s) => stepSection(run, s, act));
  return h("div", {},
    back(),
    h("h1", {}, run.label),
    h("p", { class: "muted small" }, `Run ${run.id} · started ${run.created_at} · `,
      h("span", { class: "dev-status" }, run.running ? said("running") : said(run.status))),
    h("p", { class: "small" }, "Files: ", run.files.map((f) => `${f.id} ${f.name} (${f.format})`).join(" · ")),
    strip,
    error,
    run.running ? h("p", { class: "notice" }, "… Running. This page updates by itself.") : null,
    ...sections);
}

function stepSection(run: Run, s: StepResult, act: (b: HTMLButtonElement, path: string, body: unknown, label: string) => void): HTMLElement {
  const rerunLabel = devCopy.runAgainFromThisStep;
  const rerun = h("button", { type: "button", class: "secondary" }, rerunLabel) as HTMLButtonElement;
  rerun.addEventListener("click", () => act(rerun, `/api/pipeline/runs/${run.id}/run`, { from_step: s.key }, rerunLabel));
  if (run.running) rerun.setAttribute("disabled", "");
  let review: HTMLElement | null = null;
  // A missing release (check A01) is a FAIL in the step-10 gate, and it is exactly what this button does.
  const needsRelease = s.checks.some((c) => c.id === "A01" && c.ok === false);
  if (s.key === "prepare" && (s.status === "waiting_person" || needsRelease)) {
    const label = devCopy.reviewAsTheReviewerRelease;
    const b = h("button", { type: "button" }, label) as HTMLButtonElement;
    b.addEventListener("click", () => act(b, `/api/pipeline/runs/${run.id}/review`, {}, label));
    review = h("p", {}, b);
  }
  return h("section", { class: "card dev-step", id: `step-${s.key}` },
    h("h2", {}, `Step ${s.number} · ${s.name}`),
    h("p", {}, h("span", { class: "dev-status" }, said(s.status)), s.seconds ? h("span", { class: "muted small" }, `  (${s.seconds} s)`) : null),
    h("p", {}, s.summary),
    ...s.stand_ins.map((t) => h("p", { class: "dev-standin" }, h("strong", {}, "Stand-in. "), t)),
    s.checks.length ? h("ul", { class: "checks" }, ...s.checks.map((c) => h("li", {}, `${CHECK(c.ok)} `, h("span", { class: "mono" }, c.id), ` ${c.text}`))) : null,
    s.facts.length ? h("dl", { class: "dev-facts" }, ...s.facts.flatMap((f) => [h("dt", {}, f.label), h("dd", {}, f.value)])) : null,
    ...s.tables.map(table),
    s.files.length ? h("details", {}, h("summary", {}, devCopy.filesThisStepWroteS(s.files.length)),
      h("ul", {}, ...s.files.map((f) => h("li", {}, h("a", { href: `/api/pipeline/runs/${run.id}/file?path=${encodeURIComponent(f.path)}`, target: "_blank", rel: "noopener" }, f.label), h("span", { class: "muted small mono" }, `  ${f.path}`))))) : null,
    s.problems.length ? h("details", { open: s.status !== "passed" }, h("summary", {}, devCopy.whyItDidNotPass),
      ...s.problems.map((p) => h("pre", { class: "dev-pre" }, p))) : null,
    review,
    h("p", {}, rerun));
}

function table(t: Table): HTMLElement {
  return h("div", { class: "dev-table" },
    h("h3", {}, t.title),
    t.note ? h("p", { class: "muted small" }, t.note) : null,
    h("div", { class: "dev-scroll" },
      h("table", {},
        h("tr", {}, ...t.columns.map((c) => h("th", {}, c))),
        ...t.rows.map((r) => h("tr", {}, ...r.map((v) => h("td", {}, v)))))),
    t.rows.length ? null : h("p", { class: "muted small" }, "Nothing here."));
}
