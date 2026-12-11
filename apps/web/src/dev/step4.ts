// Step 4 views for the test panel: an inventory as a grid, and a reader's extraction.
// Values are shown exactly as the API sends them.
import "./step4.css";
import { el } from "@tivor/ui-kit";

export type Where = { page?: number; line: number };  // PDF cells and rows also have a page
type Cell = { id: string; printed_text: string; kind: string; locator: Where & { field: number; bbox?: string[] } };
export type Inventory = { engine: string; format: string; flags: Flag[]; rows: (Where & { cells: string[] })[]; cells: Record<string, Cell> };
type Flag = { code: string; detail: string };
type Rec = { record_id: string; date: string | null; description: string | null; amount: string | null;
  balance: string | null; flags: string[]; locator: Where; cells: Record<string, string> };
export type Extraction = { status: string; reader: { engine: string; recipe: string | null }; records: Rec[];
  controls: Record<string, unknown>; flags: Flag[];
  coverage: { money_tokens: number; money_tokens_assigned: number; skipped: { locator: Where; reason: string }[] } };

const n = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;
export const at = (w: Where) => (w.page ? `page ${w.page}, ` : "") + `line ${w.line}`;

export function inventorySummary(inv: Inventory): string {
  const money = Object.values(inv.cells).filter((c) => c.kind === "money").length;
  return `${inv.engine}: ${n(inv.rows.length, "line")}, ${n(Object.keys(inv.cells).length, "cell")}, ${n(money, "money cell")}, ${n(inv.flags.length, "flag")}`;
}

export function inventoryGrid(inv: Inventory): HTMLElement {
  const pdf = inv.format === "pdf";
  const width = Math.max(0, ...inv.rows.map((r) => r.cells.length));
  const head = el("tr", {}, el("th", {}, pdf ? "Page / line" : "Line"),
    ...Array.from({ length: width }, (_, i) => el("th", {}, pdf ? `Cell ${i + 1}` : `Field ${i + 1}`)));
  const rows = inv.rows.map((row) => el("tr", {}, el("td", {}, pdf ? `${row.page} / ${row.line}` : String(row.line)),
    ...Array.from({ length: width }, (_, i) => {
      const cell = row.cells[i] ? inv.cells[row.cells[i]] : undefined;
      if (!cell) return el("td", { class: "muted" }, "–");
      return el("td", { class: `s4-${cell.kind}`, title: `${cell.id} at ${at(cell.locator)}, ${pdf ? "cell" : "field"} ${cell.locator.field}` +
          (cell.locator.bbox ? `, box ${cell.locator.bbox.join(" ")}` : "") },
        el("span", { class: "s4-id" }, cell.id), cell.printed_text);
    })));
  return el("div", { class: "s4-scroll" }, el("table", {}, head, ...rows), flagList(inv.flags));
}

export function extractionSummary(e: Extraction): string {
  if (e.status !== "extracted") return `cannot extract: ${e.flags[0]?.detail ?? ""}`;
  return `${n(e.records.length, "record")}, ${e.coverage.money_tokens_assigned} of ${e.coverage.money_tokens} money values used, ` +
    `${n(e.coverage.skipped.length, "line")} skipped, ${n(e.flags.length, "flag")}`;
}

export function extractionView(e: Extraction): HTMLElement {
  if (e.status !== "extracted") return flagList(e.flags);
  const head = el("tr", {}, ...["Record", "Where", "Date", "Description", "Amount", "Balance", "From cells", "Flags"].map((h) => el("th", {}, h)));
  const rows = e.records.map((r) => el("tr", {}, el("td", {}, r.record_id), el("td", {}, at(r.locator)),
    ...[r.date, r.description, r.amount, r.balance].map((v) => el("td", {}, v ?? "–")),
    el("td", {}, el("code", { class: "s5-ev" }, Object.entries(r.cells).map(([f, c]) => `${f}=${c}`).join(" "))),
    el("td", {}, r.flags.join(", ") || "–")));
  return el("div", {},
    el("div", { class: "s4-scroll" }, el("table", {}, head, ...rows)),
    el("p", {}, "Controls:"), el("pre", { class: "s4-pre" }, JSON.stringify(e.controls, null, 2)),
    el("p", {}, "Skipped lines:"),
    el("ul", {}, ...e.coverage.skipped.map((s) => el("li", {}, `${at(s.locator)}: ${s.reason}`))),
    flagList(e.flags));
}

function flagList(flags: Flag[]): HTMLElement {
  return el("div", {}, el("p", {}, `Flags (${flags.length}):`),
    el("ul", {}, ...(flags.length ? flags.map((f) => el("li", {}, `${f.code}: ${f.detail}`)) : [el("li", { class: "muted" }, "none")])));
}
