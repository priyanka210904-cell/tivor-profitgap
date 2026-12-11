// "Where this number came from": a side drawer opened from any figure (04 §19.3). It shows what provenance.json
// holds for the figure's id: the definition, where it is in the client's files, the check that proved it and what
// worked it out. Escape and the close button close it; focus goes back to the figure.

import { copy } from "./copy.ts";
import { h } from "./dom.ts";
import type { ProvEntry, ProvIndex } from "./data.ts";
import { tagBadge, tagOf } from "./fig.ts";
import type { Figure } from "./types.ts";

const PLACE_KEYS = ["file", "file_name", "filename", "sheet", "page", "row", "cell", "line", "column", "box", "xpath", "path"];

function str(v: unknown): string | null {
  if (typeof v === "string" && v.trim()) return v;
  if (typeof v === "number" && Number.isFinite(v)) return String(v);   // structural integers (page and line numbers)
  return null;
}

/** One place in the files, "file › sheet › row 4 › cell F22". */
export function place(rec: unknown): string | null {
  if (typeof rec === "string") return rec;
  if (!rec || typeof rec !== "object") return null;
  const o = rec as Record<string, unknown>;
  const loc = (o.locator && typeof o.locator === "object" ? o.locator : o) as Record<string, unknown>;
  const parts: string[] = [];
  for (const k of PLACE_KEYS) {
    const v = str(loc[k]) ?? str(o[k]);
    if (v && !parts.includes(v)) parts.push(k === "file" || k === "file_name" || k === "filename" || k === "sheet" ? v : `${k} ${v}`);
  }
  const printed = str(o.printed);
  if (printed) parts.push(`“${printed}”`);
  return parts.length ? parts.join(" › ") : null;
}

/** The drawer's lines for one entry (pure, so the tests can read it). */
export function describe(entry: ProvEntry | null): { definition: string | null; places: string[]; check: string | null; version: string | null } {
  if (!entry) return { definition: null, places: [], check: null, version: null };
  const definition = str(entry.definition) ?? str(entry.meaning) ?? str(entry.label);
  const lists = [entry.records, entry.locators, entry.sources, entry.places].filter(Array.isArray) as unknown[][];
  const places = lists.flat().map(place).filter((p): p is string => !!p).slice(0, 12);
  const checkRaw = entry.check ?? entry.proved_by ?? entry.checks;
  const check = str(checkRaw) ?? (Array.isArray(checkRaw) ? checkRaw.map((c) => str(c) ?? str((c as Record<string, unknown>)?.name)).filter(Boolean).join("; ") || null : null);
  const version = str(entry.compute_version) ?? str(entry.engine) ?? null;
  return { definition, places, check, version };
}

let open: { el: HTMLElement; close: () => void } | null = null;

export function openDrawer(prov: ProvIndex, f: Figure, opener: HTMLElement | null): HTMLElement {
  open?.close();
  const entry = prov.get(f.prov);
  const d = describe(entry);
  const tag = tagOf(f);
  const titleId = "pgd-where-title";
  const body = h("div", { class: "pgd-modal__body" },
    h("p", { class: "pgd-where__fig" }, h("span", { class: `pgd-fig${tag === "A" ? " pgd-fig--a" : ""}` }, f.display ?? "—", tag ? tagBadge(tag) : null)));
  if (!entry) body.appendChild(h("p", { class: "pgd-muted" }, copy.whereMissing));
  if (d.definition) body.append(h("h3", { class: "pgd-h3" }, copy.whereDefinition), h("p", {}, d.definition));
  if (d.places.length) body.append(h("h3", { class: "pgd-h3" }, copy.whereFiles), h("ul", { class: "pgd-where__list" }, ...d.places.map((p) => h("li", {}, p))));
  if (d.check) body.append(h("h3", { class: "pgd-h3" }, copy.whereCheck), h("p", {}, d.check));
  if (d.version) body.append(h("p", { class: "pgd-muted" }, `${copy.whereVersion}: ${d.version}`));

  const closeBtn = h("button", { type: "button", class: "pgd-linkbtn", "data-close": "1" }, copy.whereClose);
  const panel = h("div", { class: "pgd-modal__panel" },
    h("div", { class: "pgd-modal__head" }, h("h2", { class: "pgd-modal__t", id: titleId }, copy.whereTitle), closeBtn), body);
  const root = h("div", { class: "pgd-modal pgd-modal--drawer is-open", role: "dialog", "aria-modal": "true", "aria-labelledby": titleId },
    h("div", { class: "pgd-modal__scrim", "data-close": "1" }), panel);
  const onKey = (e: KeyboardEvent): void => { if (e.key === "Escape") close(); };
  const close = (): void => {
    document.removeEventListener("keydown", onKey);
    root.remove();
    open = null;
    try { opener?.focus(); } catch { /* the figure was redrawn */ }
  };
  root.addEventListener("click", (e) => { if ((e.target as HTMLElement).closest("[data-close]")) close(); });
  document.addEventListener("keydown", onKey);
  document.body.appendChild(root);
  closeBtn.focus();
  open = { el: root, close };
  return root;
}
