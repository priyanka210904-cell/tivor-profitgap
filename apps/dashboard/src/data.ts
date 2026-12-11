// Reading the served files: the figure objects of data.json (by metric id and period), the entries of
// provenance.json (by their id), rich text runs and the period options. Pure: no DOM, no network, no formatting.

import type { Figure, PeriodOption, Rich, Run, Spec } from "./types.ts";

export const TAGS = ["V", "D", "A"] as const;

/** True for an object that looks like a figure object (04 §19.3). */
export function isFigure(node: unknown): node is Figure {
  if (node === null || typeof node !== "object" || Array.isArray(node)) return false;
  const o = node as Record<string, unknown>;
  return "display" in o && ("amount" in o || "tag" in o);
}

/** Every figure object anywhere under `node`, with the key path it sits at (for the self-test's notes). */
export function walkFigures(node: unknown, path = "", out: { fig: Figure; path: string }[] = []): { fig: Figure; path: string }[] {
  if (Array.isArray(node)) {
    node.forEach((v, i) => walkFigures(v, `${path}[${i}]`, out));
  } else if (node !== null && typeof node === "object") {
    if (isFigure(node)) out.push({ fig: node, path });
    for (const [k, v] of Object.entries(node as Record<string, unknown>)) walkFigures(v, path ? `${path}.${k}` : k, out);
  }
  return out;
}

export function refOf(f: Figure): string | null {
  return f.id && f.period ? `${f.id}@${f.period}` : null;
}

/** data.json's figure objects by `id@period` (the twin a spec figure must equal, SELF-07). */
export class FigureIndex {
  readonly byRef = new Map<string, Figure>();
  readonly fingerprint: string | null;

  constructor(data: unknown) {
    for (const { fig } of walkFigures(data)) {
      const ref = refOf(fig);
      if (ref && !this.byRef.has(ref)) this.byRef.set(ref, fig);
    }
    const fp = data !== null && typeof data === "object" ? (data as Record<string, unknown>).efm_sha256 : null;
    this.fingerprint = typeof fp === "string" ? fp : null;
  }

  get(metricId: string | undefined, period: string | null | undefined): Figure | null {
    if (!metricId || !period) return null;
    return this.byRef.get(`${metricId}@${period}`) ?? null;
  }

  periodsOf(metricId: string): string[] {
    const out: string[] = [];
    for (const key of this.byRef.keys()) {
      const at = key.lastIndexOf("@");
      if (key.slice(0, at) === metricId) out.push(key.slice(at + 1));
    }
    return out;
  }
}

export type ProvEntry = Record<string, unknown>;

/** provenance.json's entries by id. Accepts a map of id -> entry, `{entries | items | figures: map or list}`, or a
 * list of entries carrying `id` / `prov`. */
export class ProvIndex {
  readonly byId = new Map<string, ProvEntry>();

  constructor(prov: unknown) {
    this.read(prov, true);
  }

  private read(node: unknown, top: boolean): void {
    if (Array.isArray(node)) {
      for (const v of node) {
        if (v && typeof v === "object" && !Array.isArray(v)) {
          const e = v as ProvEntry;
          for (const key of ["id", "prov"]) if (typeof e[key] === "string") this.byId.set(e[key] as string, e);
        }
      }
      return;
    }
    if (node === null || typeof node !== "object") return;
    const o = node as Record<string, unknown>;
    let nested = false;
    for (const key of ["entries", "items", "figures"]) {
      if (key in o) { this.read(o[key], false); nested = true; }
    }
    if (nested && top) return;
    for (const [k, v] of Object.entries(o)) {
      if (v && typeof v === "object" && !Array.isArray(v)) this.byId.set(k, v as ProvEntry);
    }
  }

  has(id: string | null | undefined): boolean {
    return !!id && this.byId.has(id);
  }

  get(id: string | null | undefined): ProvEntry | null {
    return id ? this.byId.get(id) ?? null : null;
  }
}

/** Rich text as a list of runs (a plain string becomes one run). */
export function runs(rich: Rich): Run[] {
  if (rich == null) return [];
  if (typeof rich === "string") return rich ? [{ text: rich }] : [];
  return Array.isArray(rich) ? rich : [];
}

export function runText(r: Run): string | null {
  return typeof r.text === "string" ? r.text : typeof r.t === "string" ? r.t : null;
}

export function runFigure(r: Run): Figure | null {
  return r.figure ?? r.fig ?? null;
}

/** Rich text as the reader sees it (figures by their display strings). */
export function plain(rich: Rich): string {
  return runs(rich).map((r) => runText(r) ?? runFigure(r)?.display ?? "").join("");
}

export type Period = { id: string; label: string; partial: boolean };

/** The period switch's options in the served order. A bare id prints as itself; `ALL` is the combined years. */
export function periodOptions(spec: Spec, allYearsLabel: string, partialWord: string): Period[] {
  const raw: PeriodOption[] = spec.period?.options ?? [];
  const out: Period[] = [];
  for (const o of raw) {
    const p = typeof o === "string" ? { id: o, label: o === "ALL" ? allYearsLabel : o, partial: false }
      : { id: o.id, label: o.label ?? (o.id === "ALL" ? allYearsLabel : o.id), partial: !!o.partial };
    if (p.partial && !p.label.includes(partialWord)) p.label = `${p.label} ${partialWord}`;
    if (p.id && !out.some((x) => x.id === p.id)) out.push(p);
  }
  const main = spec.period?.main;
  if (main && !out.some((x) => x.id === main)) out.unshift({ id: main, label: main === "ALL" ? allYearsLabel : main, partial: false });
  return out;
}

/** Turns a metric id into words for a label when the served files give none ("revenue_invoiced" -> "Revenue invoiced"). */
export function words(id: string): string {
  const t = id.replace(/\[.*\]$/, "").replace(/_/g, " ").trim();
  return t ? t[0].toUpperCase() + t.slice(1) : id;
}
