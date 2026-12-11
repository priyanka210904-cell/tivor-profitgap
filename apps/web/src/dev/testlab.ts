// Test panel for steps 4 and 5: pick a job file or upload one from the computer, use the saved recipes or paste
// your own, run, and see every step in order with what it produced.
import { devCopy } from "../copy.en";
import { api, el } from "@tivor/ui-kit";
import { extractionSummary, extractionView, inventoryGrid, inventorySummary, type Extraction, type Inventory } from "./step4";
import { diagnosisView, layerASummary, layerAView, layerBSummary, layerBView, layerDSummary, layerDView, triesView,
  type Gate, type TesterTask } from "./step5";

type FileRef = { id: string; name: string; format: string | null };
type Result = {
  file: FileRef & { size_bytes: number; sha256: string };
  recipes: { source: string; recipe_a: object | null; recipe_b: object | null };
  inventory_a: Inventory | null; inventory_b: Inventory | null;
  extraction_a: Extraction; extraction_b: Extraction; gate: Gate; tester_task: TesterTask | null;
};
type Recipes = { items: { name: string; recipe_a: { format: string }; recipe_b: object }[] };

export function testPanel(jobId: string, files: FileRef[]): HTMLElement {
  const option = (f: FileRef) => el("option", { value: f.id }, `${f.name} (${f.format ?? "?"})`);
  const fileSelect = el("select", {}, ...files.map(option)) as HTMLSelectElement;
  const upload = el("input", { type: "file" }) as HTMLInputElement;
  const useOwn = el("input", { type: "checkbox" }) as HTMLInputElement;
  const recipeA = el("textarea", { rows: "12", spellcheck: "false" }) as HTMLTextAreaElement;
  const recipeB = el("textarea", { rows: "12", spellcheck: "false" }) as HTMLTextAreaElement;
  const editors = el("div", { class: "s4-editors", hidden: "" }, el("label", {}, "Recipe A", recipeA), el("label", {}, "Recipe B", recipeB));
  const runButton = el("button", {}, "Run steps 4 and 5 on this file");
  const output = el("div", {});
  const known = [...files];

  let saved: Recipes["items"] = [];
  const fillRecipes = () => {  // start the editors from the saved pair for the chosen file's format
    const own = known.find((f) => f.id === fileSelect.value)?.format ?? "csv";
    const format = ({ xlsm: "xlsx", tsv: "csv", txt: "csv" } as Record<string, string>)[own] ?? own;
    const pair = saved.find((p) => p.recipe_a.format === format);
    if (pair) {
      recipeA.value = JSON.stringify(pair.recipe_a, null, 2);
      recipeB.value = JSON.stringify(pair.recipe_b, null, 2);
    }
  };
  api<Recipes>("/api/demo/recipes").then((r) => { saved = r.items; fillRecipes(); }).catch(() => undefined);
  fileSelect.addEventListener("change", fillRecipes);
  useOwn.addEventListener("change", () => { editors.hidden = !useOwn.checked; });

  upload.addEventListener("change", async () => {
    if (!upload.files?.length) return;
    const form = new FormData();
    form.append("file", upload.files[0]);
    try {
      const f = await api<FileRef>(`/api/demo/jobs/${jobId}/uploads`, { method: "POST", body: form });
      known.push(f);
      fileSelect.append(option(f));
      fileSelect.value = f.id;
      fillRecipes();
      output.replaceChildren(el("p", { class: "muted" }, `Uploaded ${f.name}. Press Run.`));
    } catch (err) {
      output.replaceChildren(el("p", { class: "notice" }, (err as Error).message));
    }
  });

  runButton.addEventListener("click", async () => {
    output.replaceChildren(el("p", { class: "muted" }, "Running…"));
    try {
      const body = useOwn.checked ? { recipe_a: JSON.parse(recipeA.value), recipe_b: JSON.parse(recipeB.value) } : {};
      const result = await api<Result>(`/api/demo/jobs/${jobId}/files/${fileSelect.value}/test`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      if (!useOwn.checked && result.recipes.recipe_a) {  // start the editors from the pair the readers just used
        recipeA.value = JSON.stringify(result.recipes.recipe_a, null, 2);
        recipeB.value = JSON.stringify(result.recipes.recipe_b, null, 2);
      }
      let last: object | null = null;  // the tester's last submission, kept in the box after it is sent
      const post = async (path: string, body: object, open: number[]) => {
        const r = await api<{ gate: Gate }>(`/api/demo/jobs/${jobId}/files/${fileSelect.value}/${path}`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
        result.gate = r.gate;
        render(open);
      };
      const render = (open: number[]) => output.replaceChildren(...showSteps(result, open, last, async (submission) => {
        last = submission;
        await post("tester", submission, [10, 13]);
      }, (body) => post("decision", body, [8, 9, 12, 13]).catch((err) => alert((err as Error).message))));
      render([]);
    } catch (err) {
      output.replaceChildren(el("p", { class: "notice" }, (err as Error).message));
    }
  });

  const jobButton = el("button", { class: "s5-secondary" }, devCopy.checkTheWholeJobEvery);
  const jobOut = el("div", {});
  jobButton.addEventListener("click", async () => {
    jobOut.replaceChildren(el("p", { class: "muted" }, "Checking…"));
    try { jobOut.replaceChildren(jobView(await api<JobGate>(`/api/demo/jobs/${jobId}/gate`, { method: "POST" }))); }
    catch (err) { jobOut.replaceChildren(el("p", { class: "notice" }, (err as Error).message)); }
  });

  return el("div", { class: "card" },
    el("strong", {}, "Test steps 4 and 5 on one file"),
    el("p", { class: "muted" }, devCopy.everyStepIsListedIn),
    el("p", {}, "File: ", fileSelect, "  or upload from your computer: ", upload),
    el("p", {}, el("label", {}, useOwn, " Paste my own recipes (otherwise the saved pair that matches the file is used)")),
    editors,
    el("p", {}, runButton),
    output,
    el("p", {}, jobButton), jobOut,
  );
}

type JobGate = { status: string; not_read: string[];
  files: { name: string; result: string; layers: Record<string, string>; confidence: { level: string; why: string };
    tries: { used: number; limit: number; escalated: boolean } }[];
  job_checks: { differences: number; links: { link: string; files: string[]; values: string[]; agree: boolean; explain_if_different?: boolean }[] } };

function jobView(j: JobGate): HTMLElement {
  const files = el("table", {}, el("tr", {}, ...["File", "Result", "a", "b", "c", "d", "Confidence", "Tries"].map((h) => el("th", {}, h))),
    ...j.files.map((f) => el("tr", { class: f.result === "pass" ? "" : "s4-diff" }, el("td", {}, f.name), el("td", {}, f.result),
      ...["a", "b", "c", "d"].map((k) => el("td", {}, f.layers[k])), el("td", {}, `${f.confidence.level}: ${f.confidence.why}`),
      el("td", {}, `${f.tries.used}/${f.tries.limit}${f.tries.escalated ? " escalated" : ""}`))));
  const links = el("table", {}, el("tr", {}, ...["Link", "Files", "Values", "Agree"].map((h) => el("th", {}, h))),
    ...j.job_checks.links.map((l) => el("tr", { class: l.agree ? "" : "s4-diff" }, el("td", {}, l.link), el("td", {}, l.files.join(" ↔ ")),
      el("td", {}, l.values.join(" vs ")), el("td", {}, l.agree ? "✓" : l.explain_if_different ? "✗ (to explain)" : "✗"))));
  return el("div", {}, el("p", {}, `Step 5 for the job: ${j.status}.` + (j.not_read.length ? ` Not read yet: ${j.not_read.join(", ")}.` : "")),
    el("div", { class: "s4-scroll" }, files),
    el("p", {}, devCopy.checksAcrossFilesJJob(j.job_checks.links.length, j.job_checks.differences)),
    el("div", { class: "s4-scroll s5-list" }, links));
}

function showSteps(r: Result, open: number[], last: object | null, submit: (s: object) => Promise<void>,
  decide: (body: object) => Promise<void>): HTMLElement[] {
  const step = (no: number, title: string, ok: boolean | null, summary: string, ...detail: HTMLElement[]) => {
    const mark = ok === true ? "✓" : ok === false ? "✗" : "–";
    return el("details", { class: `s4-step${ok === false ? " s4-diff" : ""}`, ...(open.includes(no) ? { open: "" } : {}) },
      el("summary", {}, `${mark} ${no}. ${title}: ${summary}`), ...detail);
  };
  const json = (o: object | null) => el("pre", { class: "s4-pre" }, o ? JSON.stringify(o, null, 2) : "none");
  const a = r.extraction_a, b = r.extraction_b, g = r.gate, d = g.layers.d;
  return [
    el("h3", {}, "Step 4: two independent readers"),
    step(1, "File", true, `${r.file.name} (${r.file.format ?? "unknown format"}), ${r.file.size_bytes} bytes`,
      el("p", {}, `SHA-256: ${r.file.sha256}`)),
    step(2, "Recipes", !!r.recipes.recipe_a, r.recipes.source,
      el("div", { class: "s4-editors" }, el("div", {}, el("p", {}, "Recipe A"), json(r.recipes.recipe_a)),
        el("div", {}, el("p", {}, "Recipe B"), json(r.recipes.recipe_b)))),
    step(3, "Engine A → inventory A", !!r.inventory_a,
      r.inventory_a ? inventorySummary(r.inventory_a) : "no engine A for this format yet", ...(r.inventory_a ? [inventoryGrid(r.inventory_a)] : [])),
    step(4, "Engine B → inventory B", !!r.inventory_b,
      r.inventory_b ? inventorySummary(r.inventory_b) : "no engine B for this format yet", ...(r.inventory_b ? [inventoryGrid(r.inventory_b)] : [])),
    step(5, `Reader A (interpreter + recipe A) → extraction A`, a.status === "extracted", extractionSummary(a), extractionView(a)),
    step(6, `Reader B (interpreter + recipe B) → extraction B`, b.status === "extracted", extractionSummary(b), extractionView(b)),
    el("h3", {}, "Step 5: extraction gate"),
    step(7, "Layer (a) code checks on each reading", g.layers.a.result === "not_run" ? null : g.layers.a.result === "pass",
      layerASummary(g), layerAView(g)),
    step(8, "Layer (b) reading A = reading B", g.layers.b.result === "not_run" ? null : g.layers.b.result === "pass",
      layerBSummary(g.layers.b), layerBView(g.layers.b, decide)),
    step(9, "Layer (c) twin file (same records, other format)", ["pass", "fail"].includes(g.layers.c.result) ? g.layers.c.result === "pass" : null,
      g.layers.c.twin ? `${g.layers.c.result}: against ${g.layers.c.twin}, ${g.layers.c.records_compared ?? 0} records compared, ` +
        `${g.layers.c.differences?.length ?? 0} differences` : `${g.layers.c.result}: ${g.layers.c.reason ?? ""}`,
      layerBView(g.layers.c, decide)),
    step(10, "Layer (d) independent tester", ["not_run", "waiting"].includes(d.result) ? null : d.result === "pass",
      `${d.result}: ${layerDSummary(d)}`, ...(r.tester_task ? [layerDView(r.tester_task, d, submit, last)] : [])),
    step(11, devCopy.diagnosisOfFailedChecks, g.diagnosis ? false : null,
      g.diagnosis ? "what each difference points to" : "nothing failed in layer (a)", diagnosisView(g)),
    step(12, devCopy.triesAndThePersonS, g.tries.escalated && !g.decision ? false : null,
      `try ${g.tries.used} of ${g.tries.limit}${g.tries.escalated ? ` - escalated: ${g.tries.why}` : ""}` +
        (g.decision ? ` - decided: ${g.decision.choice}` : ""), triesView(g, decide)),
    step(13, devCopy.gateResultAndConfidenceFor, g.result === "pass",
      `${g.result === "pass" ? "passed" : "not passed"} - ${g.confidence.level}: ${g.confidence.why}` +
        (g.confidence.note ? ` (${g.confidence.note})` : ""),
      el("p", { class: "muted" }, "Passed = layers (a), (b) and (d) pass and layer (c) passes or only one version was sent. " +
        "A file that could not be read is never passed: a person decides.")),
  ];
}
