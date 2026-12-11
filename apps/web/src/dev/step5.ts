// Step 5 views for the test panel.
// Layer (a): every code check for reader A next to reader B, with its evidence.
// Layer (b): every difference between A and B, with what the file prints at each reader's cell, the third read of
// that spot, and a person's decision (what the page shows). Layer (c): the same against the twin file.
// Diagnosis: what each failed difference points to. Tries: escalation and the person's choice for the file.
// Layer (d): what the tester is served (page images, reading, checklist, values to check), the tester's submission
// (a person here until Dev 4's AI tester is connected), and how code checked each finding.
import { devCopy } from "../copy.en";
import { el } from "@tivor/ui-kit";

type Check = { check_id: string; name: string; passed: boolean | null; evidence: Record<string, unknown> };
type Side = { result: "pass" | "fail" | "not_run"; reason?: string; checks: Check[] };
type Source = { cell: string; column: string; locator: { page?: number; line: number }; printed: string } | null;
type Third = { method: string; read: Record<string, string> | null; agrees_with: string;
  recommendation: { choice: string | null; strength: string | null; why: string } };
type Decision = { choice: string; by: string; note: string; at: string; next?: string };
export type Diff = { diff_id: string; kind: string; field?: string; record_a?: string; record_b?: string; detail?: string;
  a?: unknown; b?: unknown; source?: { a: Source; b: Source }; third_method?: Third; decision?: Decision | null };
export type LayerB = { result: string; reason?: string; records_a?: number; records_b?: number; pairs?: number;
  records_compared?: number; twin?: string; period?: string[] | null; differences: Diff[] };
type Signature = { cause: string; detail?: string; record_id?: string; field?: string; locator?: object };
type Diagnosis = { check_id: string; where: string; difference: string; signatures: Signature[] };
type Tries = { used: number; limit: number; escalated: boolean; why?: string; choices?: string[];
  recommendation?: { choice: string; strength: string; proof: unknown; would_change_it: string };
  history: { try: number; failing: string[]; at: string }[] };
type Finding = { kind: string; severity?: string; value_id?: string; record_id?: string; locator?: object;
  page_shows?: string; expected?: string; status: string; why: string; from_rule?: object };
export type LayerD = { result: string; reason?: string; route?: string[]; problems?: string[]; findings?: Finding[]; values_checked?: number };
export type Gate = { result: string; layers: { a: { result: string; reader_a: Side; reader_b: Side }; b: LayerB; c: LayerB; d: LayerD };
  diagnosis: { reader_a: Diagnosis[]; reader_b: Diagnosis[] } | null; tries: Tries; decision: Decision | null;
  confidence: { level: string; why: string; note?: string } };
type Rec = { record_id: string } & Record<string, unknown>;
export type TesterTask = { served_routes: string[]; images: string[]; checklist: string[]; verify: string[][];
  reading: { records: Rec[]; controls: Record<string, unknown> } };

const mark = (p: boolean | null | undefined) => (p === true ? "✓" : p === false ? "✗" : "–");
const text = (v: unknown) => (v === undefined || v === null ? "–" : typeof v === "string" ? v : JSON.stringify(v));
const where = (s: Source) => (s ? `${s.cell} (${s.locator.page ? `page ${s.locator.page}, ` : ""}line ${s.locator.line}) read as ${s.column}: "${s.printed}"` : "–");

export function layerASummary(g: Gate): string {
  const { reader_a: a, reader_b: b } = g.layers.a;
  const failed = (s: Side) => s.checks.filter((c) => c.passed === false).map((c) => c.check_id).join(", ");
  return `reader A ${a.result}${failed(a) ? ` (${failed(a)})` : ""}, reader B ${b.result}${failed(b) ? ` (${failed(b)})` : ""}` +
    (a.reason ? ` - ${a.reason}` : "");
}

export function layerAView(g: Gate): HTMLElement {
  const { reader_a: a, reader_b: b } = g.layers.a;
  if (!a.checks.length) return el("p", { class: "muted" }, a.reason ?? "");
  const head = el("tr", {}, ...["Check", devCopy.whatItChecks, "A", "B", "Evidence"].map((h) => el("th", {}, h)));
  const rows = a.checks.map((ca) => {
    const cb = b.checks.find((c) => c.check_id === ca.check_id);
    const ev = JSON.stringify(ca.evidence) + (cb && JSON.stringify(cb.evidence) !== JSON.stringify(ca.evidence)
      ? `  B: ${JSON.stringify(cb.evidence)}` : "");
    return el("tr", { class: ca.passed === false || cb?.passed === false ? "s4-diff" : "" },
      el("td", {}, ca.check_id), el("td", {}, ca.name), el("td", {}, mark(ca.passed)), el("td", {}, mark(cb?.passed)),
      el("td", {}, el("code", { class: "s5-ev" }, ev)));
  });
  return el("div", { class: "s4-scroll" }, el("table", {}, head, ...rows));
}

export function layerBSummary(b: LayerB): string {
  if (b.result === "not_run") return b.reason ?? "";
  return `${b.records_a} records in A, ${b.records_b} in B, ${b.pairs} paired, ${b.differences.length} differences`;
}

export function layerBView(b: LayerB, decide?: (body: object) => Promise<void>): HTMLElement {
  if (!b.differences?.length) return el("p", { class: "muted" }, b.result === "pass" ? devCopy.theTwoReadingsAreThe : b.reason ?? "");
  const head = el("tr", {}, ...["Kind", "Record", "Field", "Reading 1 says", "Reading 2 says", devCopy.fileAtReadingSCell,
    "… at reading 2's cell", devCopy.thirdReadOfTheSpot, "Person's decision"].map((h) => el("th", {}, h)));
  const rows = b.differences.map((d) => el("tr", { class: "s4-diff" },
    el("td", {}, d.kind), el("td", {}, d.record_a ?? d.record_b ?? "–"), el("td", {}, d.field ?? d.detail ?? "–"),
    el("td", {}, text(d.a)), el("td", {}, text(d.b)),
    el("td", {}, where(d.source?.a ?? null)), el("td", {}, where(d.source?.b ?? null)),
    el("td", {}, d.third_method ? `${d.third_method.method}: ${text(d.third_method.read)} → ${d.third_method.agrees_with}. ` +
      `Our recommendation: ${d.third_method.recommendation.choice ?? "none"} (${d.third_method.recommendation.why})` : "–"),
    el("td", {}, d.decision ? `${d.decision.choice} by ${d.decision.by}. ${d.decision.next ?? ""}` : decide ? decideDiff(d, decide) : "–")));
  return el("div", {}, el("div", { class: "s4-scroll" }, el("table", {}, head, ...rows)),
    el("p", { class: "muted" }, devCopy.nobodyPicksASideThe));
}

function decideDiff(d: Diff, decide: (body: object) => Promise<void>): HTMLElement {
  const choice = el("select", {}, ...[["reading_1", "the page shows reading 1"], ["reading_2", "the page shows reading 2"],
    ["neither", "the page shows neither"]].map(([v, t]) => el("option", { value: v }, t))) as HTMLSelectElement;
  const by = el("input", { placeholder: "your name", size: "10" }) as HTMLInputElement;
  const go = el("button", { class: "s5-secondary" }, "Decide");
  go.addEventListener("click", () => decide({ diff_id: d.diff_id, choice: choice.value, by: by.value }));
  return el("span", {}, choice, " ", by, " ", go);
}

export function diagnosisView(g: Gate): HTMLElement {
  const rows = (["reader_a", "reader_b"] as const).flatMap((side) => (g.diagnosis?.[side] ?? []).map((d) =>
    el("tr", {}, el("td", {}, side === "reader_a" ? "A" : "B"), el("td", {}, d.check_id), el("td", {}, d.where), el("td", {}, d.difference),
      el("td", {}, d.signatures.map((s) => `${s.cause}${s.record_id ? ` ${s.record_id}.${s.field}` : ""}${s.detail ? `: ${s.detail}` : ""}` +
        (s.locator ? ` at ${JSON.stringify(s.locator)}` : "")).join("; ")))));
  if (!rows.length) return el("p", { class: "muted" }, devCopy.nothingToDiagnoseLayerA);
  return el("div", {}, el("div", { class: "s4-scroll" }, el("table", {},
    el("tr", {}, ...["Reader", "Check", "Where", "Difference", devCopy.whatTheDifferencePointsTo].map((h) => el("th", {}, h))), ...rows)),
    el("p", { class: "muted" }, "A signature names a likely cause; it never changes a number. The fix is a recipe change, then a new reading."));
}

export function triesView(g: Gate, decide: (body: object) => Promise<void>): HTMLElement {
  const t = g.tries;
  const history = el("table", {}, el("tr", {}, el("th", {}, "Try"), el("th", {}, "Failing"), el("th", {}, "When")),
    ...t.history.map((h) => el("tr", {}, el("td", {}, String(h.try)), el("td", {}, h.failing.join(", ") || "nothing"), el("td", {}, h.at))));
  const parts: HTMLElement[] = [history];
  if (g.decision) parts.push(el("p", {}, `Decided: ${g.decision.choice} by ${g.decision.by} (${g.decision.at}). ${g.decision.note}`));
  else if (t.escalated && t.choices) {
    const by = el("input", { placeholder: "your name", size: "12" }) as HTMLInputElement;
    const note = el("input", { placeholder: "note (optional)", size: "24" }) as HTMLInputElement;
    const labels: Record<string, string> = { send_back: "Send back (one more try)", exclude_file: devCopy.excludeTheFile, mark_unproven: "Mark unproven" };
    const buttons = t.choices.map((c) => {
      const btn = el("button", { class: c === t.recommendation?.choice ? "" : "s5-secondary" }, labels[c] ?? c);
      btn.addEventListener("click", () => decide({ file_choice: c, by: by.value, note: note.value }));
      return btn;
    });
    parts.push(el("p", {}, `Escalated: ${t.why}. Our recommendation: ${t.recommendation?.choice} (${t.recommendation?.strength}) - ` +
      `proof: ${text(t.recommendation?.proof)}; what would change it: ${t.recommendation?.would_change_it}`),
    el("p", {}, by, " ", note, " ", ...buttons), el("p", { class: "muted" }, devCopy.thereIsNoAcceptAnyway));
  }
  return el("div", {}, ...parts);
}

export function layerDSummary(d: LayerD): string {
  if (d.reason) return d.reason;
  const n = (st: string) => (d.findings ?? []).filter((f) => f.status === st).length;
  return `${d.values_checked} values checked; findings: ${n("confirmed")} confirmed, ${n("rejected")} rejected, ` +
    `${n("unconfirmed")} for a person` + (d.problems?.length ? `; ${d.problems.join("; ")}` : "");
}

// What the tester sees, a submission box (with a template), and how code checked the last submission.
export function layerDView(task: TesterTask, d: LayerD, submit: (s: object) => Promise<void>, last: object | null): HTMLElement {
  const reading = new Map<string, unknown>();
  for (const r of task.reading.records) for (const [f, v] of Object.entries(r)) reading.set(`${r.record_id}.${f}`, v);
  const c = task.reading.controls as { printed_totals?: { fields: Record<string, string> }[] } & Record<string, unknown>;
  const control = (name: string): unknown => name in c ? c[name] : name.split(".").reduce<unknown>((node, part) =>
    node && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined, c);
  for (const v of task.verify.flat()) if (v.startsWith("controls.")) {
    const found = control(v.slice(9));
    reading.set(v, found && typeof found === "object" && "balance" in found ? (found as { balance: unknown }).balance : found);
  }
  (c.printed_totals ?? []).forEach((t, i) => Object.entries(t.fields).forEach(([f, v]) => reading.set(`controls.total${i + 1}.${f}`, v)));
  const ids = task.verify.flat();
  const template = { checklist: Object.fromEntries(task.checklist.map((i) => [i, ""])),
    verified: ids.map((v) => ({ value_id: v, result: "" })), findings: [], rules: [] };
  const box = el("textarea", { rows: "14", spellcheck: "false", class: "s5-box" }) as HTMLTextAreaElement;
  box.value = JSON.stringify(last ?? template, null, 1);
  const fill = el("button", { class: "s5-secondary" }, devCopy.fillEveryItemAsPass);
  fill.addEventListener("click", () => {
    box.value = JSON.stringify({ ...template, checklist: Object.fromEntries(task.checklist.map((i) => [i, "pass"])),
      verified: ids.map((v) => ({ value_id: v, result: "match" })) }, null, 1);
  });
  const send = el("button", {}, devCopy.submitTheTesterSAnswer);
  const note = el("p", {});
  send.addEventListener("click", async () => {
    try { await submit(JSON.parse(box.value)); } catch (err) { note.replaceChildren(el("span", { class: "notice" }, (err as Error).message)); }
  });
  const findings = (d.findings ?? []).map((f) => el("tr", { class: f.status === "confirmed" ? "s4-diff" : "" },
    el("td", {}, f.kind), el("td", {}, f.severity ?? "blocking"), el("td", {}, f.value_id ?? f.record_id ?? JSON.stringify(f.locator ?? "")),
    el("td", {}, f.page_shows ?? "–"), el("td", {}, f.expected ?? "–"), el("td", {}, f.status), el("td", {}, f.why)));
  return el("div", {},
    el("p", {}, devCopy.servedToTheTesterTask(task.served_routes.join(", "))),
    ...task.images.map((b64) => el("img", { class: "s5-page", src: `data:image/png;base64,${b64}`, alt: "page image" })),
    el("p", {}, `Checklist: ${task.checklist.join(", ")}. Values to check against the page (${ids.length}):`),
    el("div", { class: "s4-scroll s5-list" }, el("table", {}, el("tr", {}, el("th", {}, "Value"), el("th", {}, "Reading says")),
      ...ids.map((v) => el("tr", {}, el("td", {}, v), el("td", {}, String(reading.get(v) ?? "–")))))),
    el("p", { class: "muted" }, devCopy.answerEachChecklistItemPass +
      '"page_shows" (exactly as printed) and "expected". Findings: {"kind": "wrong_value" | "missing_record" | "fake_record", ' +
      '"severity": "blocking" | "cosmetic", ...}. Rules: {"rule": "negate", "column": "amount_in"} or {"rule": "date_order", "order": "DMY"}.'),
    box, el("p", {}, fill, " ", send), note,
    ...(findings.length ? [el("p", {}, devCopy.howCodeCheckedEachFinding), el("div", { class: "s4-scroll" }, el("table", {},
      el("tr", {}, ...["Kind", "Severity", "Where", "Page shows", "Expected", "Code says", "Why"].map((h) => el("th", {}, h))), ...findings))] : []));
}
