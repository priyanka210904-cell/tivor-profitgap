// The page self-test, `PG.selfTest()` (04 §19.4; 09 §3.7). It runs at page load on the served files and returns
// the broken rules; it must be empty. Sums use the figures' exact `amount` strings with exact decimals
// (@tivor/projection Dec), never floating point. Rules whose inputs are not on the page are listed as not run,
// never as passed. Results carry rule ids and short notes only: no client figure is written to a note or the log.

import { Dec } from "../../../packages/js/projection/index.ts";
import { FigureIndex, ProvIndex, refOf, walkFigures } from "./data.ts";
import { knownType } from "./modules/index.ts";
import { GLYPHS, PATTERNS } from "./motif.ts";
import { presetMismatches } from "./projection.ts";
import type { BasicsView, Figure, Loaded, Module, Spec } from "./types.ts";

export const FRAME = ["header", "solutions_panel", "since_last_time", "question", "key_numbers", "money_basics", "evidence", "whats_coming", "radar", "fixes", "notes", "footer"];
const OPTIONAL_BLOCKS = new Set(["whats_coming", "since_last_time"]);   // 1b: quarterly re-check jobs only
const STRENGTH_RANK: Record<string, number> = { strong: 0, moderate: 1, weak: 2 };
const FLOW_METRICS = ["money_in", "money_out", "revenue_invoiced", "operating_spend"];

export type Failure = { rule: string; note: string };
export type SelfTest = { passed: boolean; failures: Failure[]; ran: string[]; notRun: { rule: string; why: string }[] };

function dec(v: string | null | undefined): Dec | null {
  if (v == null || !/^-?[0-9]+(\.[0-9]+)?$/.test(v)) return null;
  try { return Dec.parse(v); } catch { return null; }
}

function sum(figs: (Figure | null | undefined)[]): Dec | null {
  let acc = Dec.int(0);
  for (const f of figs) {
    const d = dec(f?.amount ?? null);
    if (d === null) return null;
    acc = acc.add(d);
  }
  return acc;
}

function eq(a: Dec | null, b: Dec | null): boolean | null {
  return a === null || b === null ? null : a.cmp(b) === 0;
}

/** opening + money in − money out = closing, exactly; null when a term is missing. */
export function basicsHold(v: BasicsView): boolean | null {
  const o = dec(v.opening?.amount), i = dec(v.money_in?.amount), out = dec(v.money_out?.amount), c = dec(v.closing?.amount);
  if (o === null || i === null || out === null || c === null) return null;
  return o.add(i).sub(out).cmp(c) === 0;
}

class Run {
  failures: Failure[] = [];
  ran: string[] = [];
  notRun: { rule: string; why: string }[] = [];
  check(rule: string, ok: boolean, note: string): void {
    if (!this.ran.includes(rule)) this.ran.push(rule);
    if (!ok) this.failures.push({ rule, note });
  }
  skip(rule: string, why: string): void {
    this.notRun.push({ rule, why });
  }
}

function frameOrder(r: Run, spec: Spec): void {
  const frame = Array.isArray(spec.frame) ? spec.frame : null;
  if (!frame) { r.check("SELF-01", false, "the served files name no block order"); return; }
  const unknown = frame.filter((b) => !FRAME.includes(b));
  const missing = FRAME.filter((b) => !OPTIONAL_BLOCKS.has(b) && !frame.includes(b));
  const idx = frame.filter((b) => FRAME.includes(b)).map((b) => FRAME.indexOf(b));
  const ordered = idx.every((v, i) => i === 0 || v > idx[i - 1]);
  r.check("SELF-01", !unknown.length && !missing.length && ordered,
    unknown.length ? `unknown block: ${unknown.join(", ")}` : missing.length ? `missing block: ${missing.join(", ")}` : "the blocks are not in the base-frame order");
  r.check("SELF-02", frame[0] === "header" && frame[1] === "solutions_panel", "the solutions panel is not directly under the header");
}

function panel(r: Run, spec: Spec): void {
  const acts = spec.solutions_panel?.actions ?? [];
  const ranks = acts.map((a) => STRENGTH_RANK[a.strength ?? a.recommendation?.strength ?? ""] ?? 3);
  r.check("SELF-03", ranks.every((v, i) => i === 0 || v >= ranks[i - 1]), "the plan's actions are not strongest first");
  const tabs = spec.fixes?.tabs ?? [];
  r.check("SELF-04", !!spec.solutions_panel?.fixes_link === tabs.length > 0, "the quiet link must show exactly when block 7 has a solution");
}

function placement(r: Run, spec: Spec): void {
  const outside7 = walkFigures(Object.fromEntries(Object.entries(spec).filter(([k]) => k !== "fixes")));
  const proj = outside7.filter((x) => x.fig.status === "projection");
  const text = JSON.stringify(Object.fromEntries(Object.entries(spec).filter(([k]) => k !== "fixes")));
  r.check("SELF-05", !proj.length && !text.includes("{{pj:"), "a projected figure appears outside block 7");
  const outside5b = walkFigures(Object.fromEntries(Object.entries(spec).filter(([k]) => !["whats_coming", "radar", "notes"].includes(k))));
  r.check("SELF-06", !outside5b.some((x) => x.fig.status === "forecast"), "a forecast figure appears outside block 5b");
}

/** The spec's printed figures: what the page draws (block 7's projection inputs are checked by SELF-09). */
function shownFigures(spec: Spec): { fig: Figure; path: string }[] {
  return walkFigures(Object.fromEntries(Object.entries(spec).filter(([k]) => !["fixes", "whats_coming"].includes(k))));
}

function figures(r: Run, spec: Spec, idx: FigureIndex, prov: ProvIndex): void {
  const figs = shownFigures(spec).filter((x) => x.fig.status !== "not_measurable" && x.fig.amount !== null && x.fig.amount !== undefined);
  const badTag = figs.filter((x) => !["V", "D", "A"].includes(String(x.fig.tag)) || !x.fig.status || !x.fig.prov);
  r.check("SELF-07", !badTag.length, `${badTag.length} figure(s) without a known tag, status or source (first at ${badTag[0]?.path ?? ""})`);
  const noProv = figs.filter((x) => x.fig.prov && !prov.has(x.fig.prov));
  r.check("SELF-07.where", !noProv.length, `${noProv.length} figure(s) whose source is not in the published details (first: ${noProv[0]?.fig.prov ?? ""})`);
  const places: string[] = [];
  const walk = (node: unknown): void => {
    if (Array.isArray(node)) node.forEach(walk);
    else if (node && typeof node === "object") {
      const o = node as Record<string, unknown>;
      if (o.kind === "file_locator" && typeof o.prov === "string") places.push(o.prov);
      Object.values(o).forEach(walk);
    }
  };
  walk(spec);
  const noPlace = places.filter((p) => !prov.has(p));
  r.check("SELF-07.place", !noPlace.length, `${noPlace.length} proof item(s) whose place in your files is not in the published details (first: ${noPlace[0] ?? ""})`);
  const missing: string[] = [];
  const differ: string[] = [];
  for (const { fig } of figs) {
    const ref = refOf(fig);
    if (!ref) continue;
    const twin = idx.byRef.get(ref);
    if (!twin) { missing.push(ref); continue; }
    if (eq(dec(fig.amount), dec(twin.amount)) === false || (twin.display !== undefined && fig.display !== twin.display)) differ.push(ref);
  }
  r.check("SELF-07.missing", !missing.length, `${missing.length} figure(s) missing from the published numbers (first: ${missing[0] ?? ""})`);
  r.check("SELF-07.twin", !differ.length, `${differ.length} figure(s) differ from the published numbers (first: ${differ[0] ?? ""})`);
  const zero = shownFigures(spec).filter((x) => { const d = dec(x.fig.amount); return d !== null && d.cmp(Dec.int(0)) === 0 && parseInt(x.fig.records ?? "0", 10) > 0; });
  r.check("SELF-11", !zero.length, `a zero is shown where records exist (${zero.map((x) => x.fig.id).join(", ")})`);
}

function fingerprint(r: Run, loaded: Loaded, idx: FigureIndex): void {
  const sp = loaded.spec;
  const all = [sp.efm_sha256, sp.footer?.efm_sha256 ?? sp.footer?.fingerprint, sp.header?.fingerprint, idx.fingerprint, loaded.manifest.efm_sha256];
  const seen = all.filter((x): x is string => typeof x === "string" && x.length > 0);
  r.check("SELF-08", seen.length >= 2 && seen.every((x) => x === seen[0]) && idx.fingerprint !== null, idx.fingerprint === null ? "the published numbers carry no data fingerprint" : "the data fingerprint differs between places");
}

function fixes(r: Run, spec: Spec): void {
  const tabs = spec.fixes?.tabs ?? [];
  r.check("SELF-09", tabs.every((t) => (t.build?.status ?? "") === "confirmed"), "block 7 holds a solution that is not confirmed");
  const diffs = tabs.flatMap((t) => presetMismatches(t.view?.projection));
  if (tabs.some((t) => t.view?.projection)) r.check("SELF-09.presets", !diffs.length, diffs.slice(0, 3).join("; "));
  else if (tabs.length) r.skip("SELF-09.presets", "no projection inputs were published with block 7");
}

export const FEWER_KEY_NUMBERS = "Fewer key numbers: the others are not measurable from these files.";

function tiles(r: Run, spec: Spec): void {
  // Owner item J2 (2026-12-03): 1 to 6 tiles; fewer than four carry the fixed line (pg.prescribe.dashboard_spec).
  const n = (spec.key_numbers?.tiles ?? []).length;
  const line = spec.key_numbers?.fewer_line ?? null;
  const lineOk = n < 4 ? line === FEWER_KEY_NUMBERS : line === null;
  r.check("SELF-10", n >= 1 && n <= 6 && lineOk, `key numbers are 1 to 6 tiles, and fewer than four carry the fixed line (${n} served)`);
}

function basics(r: Run, spec: Spec, idx: FigureIndex): void {
  const mb = spec.money_basics ?? {};
  if (mb.state === "not_measurable") { r.check("SELF-12", !!(mb.line || mb.missing), "money basics are not measurable and give no reason"); return; }
  const views: BasicsView[] = Array.isArray(mb.views) ? mb.views
    : [{ opening: mb.figures?.opening_cash, money_in: mb.figures?.money_in, money_out: mb.figures?.money_out, closing: mb.figures?.closing_cash }];
  // Money in / money out leave own-account transfers out (registry/metrics.yaml), so the balance is checked with the
  // published bank_in_total / bank_out_total (every line, own transfers included) where data.json has them; the
  // same rule as the server's SELF-12 (pg.prescribe.dashspec). J-2026-41D95A: a ₹98,000 own transfer.
  const whole = (v: BasicsView): BasicsView => {
    const p = v.period ?? v.closing?.period ?? null;
    const i = p ? idx.get("bank_in_total", p) : null, o = p ? idx.get("bank_out_total", p) : null;
    return i?.amount != null && o?.amount != null ? { ...v, money_in: i, money_out: o } : v;
  };
  const broken = views.filter((v) => basicsHold(whole(v)) === false
    || (typeof v.ties === "boolean" && v.ties !== basicsHold(whole(v))));
  r.check("SELF-12", !broken.length, "opening + money in − money out does not equal closing");
  // 04 §19.4: the same equation per period in data.json.
  const periods = new Set<string>();
  for (const k of idx.byRef.keys()) if (k.startsWith("closing_cash@")) periods.add(k.slice("closing_cash@".length));
  const bad = [...periods].filter((p) => basicsHold(whole({ period: p, opening: idx.get("opening_cash", p) ?? undefined, money_in: idx.get("money_in", p) ?? undefined, money_out: idx.get("money_out", p) ?? undefined, closing: idx.get("closing_cash", p) ?? undefined })) === false);
  if (periods.size) r.check("DATA-01", !bad.length, `opening + money in − money out ≠ closing in the published numbers for ${bad.join(", ")}`);
  else r.skip("DATA-01", "the published numbers hold no closing balance");
}

function dataSums(r: Run, idx: FigureIndex, spec: Spec): void {
  // Categories add up to operating spend, per period (04 §19.4).
  const byPeriod = new Map<string, Figure[]>();
  for (const [k, f] of idx.byRef) if (k.startsWith("category_out[")) {
    const p = k.slice(k.lastIndexOf("@") + 1);
    byPeriod.set(p, [...(byPeriod.get(p) ?? []), f]);
  }
  if (byPeriod.size) {
    const bad = [...byPeriod].filter(([p, list]) => eq(sum(list), dec(idx.get("operating_spend", p)?.amount)) === false).map(([p]) => p);
    r.check("DATA-02", !bad.length, `the spending categories do not add up to operating spend for ${bad.join(", ")}`);
  } else r.skip("DATA-02", "no spending categories in the published numbers");
  // Combined years = the sum of the full years, for money flows (balances do not add).
  const partial = new Set((spec.period?.options ?? []).filter((o) => typeof o === "object" && o.partial).map((o) => (o as { id: string }).id));
  const years = (id: string): string[] => idx.periodsOf(id).filter((p) => /^FY([0-9]{2}-[0-9]{2}|[0-9]{4})$/.test(p) && !partial.has(p));
  const checked = FLOW_METRICS.filter((m) => idx.get(m, "ALL") && years(m).length);
  if (checked.length) {
    const bad = checked.filter((m) => eq(sum(years(m).map((p) => idx.get(m, p))), dec(idx.get(m, "ALL")?.amount)) === false);
    r.check("DATA-03", !bad.length, `the combined years do not equal the sum of the years for ${bad.join(", ")}`);
  } else r.skip("DATA-03", "no combined-years figures to compare");
}

function moduleData(m: Module): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  if (m.data && m.data.kind) out.push(m.data as Record<string, unknown>);
  for (const v of m.views ?? []) if (v.data) out.push(v.data as Record<string, unknown>);
  return out;
}

function typeSums(r: Run, m: Module, d: Record<string, unknown>): void {
  const name = m.module_id ?? m.type ?? "";
  if (d.kind === "stacked_bar") {
    const cells = (d.cells as Figure[][]) ?? [], totals = (d.totals as Figure[]) ?? [];
    const ok = cells.every((row, i) => eq(sum(row), dec(totals[i]?.amount)) !== false) && (!d.total || eq(sum(totals), dec((d.total as Figure).amount)) !== false);
    r.check("SELF-22", ok, `the stacked parts do not add up to their totals in ${name}`);
  }
  if (d.kind === "waterfall") {
    let run: Dec | null = null;
    let ok = true;
    for (const st of (d.steps as { step: string; figure: Figure }[]) ?? []) {
      const v = dec(st.figure?.amount);
      if (v === null) continue;
      if (st.step === "start") run = v;
      else if (st.step === "up" && run) run = run.add(v.isNegative() ? v.neg() : v);
      else if (st.step === "down" && run) run = run.sub(v.isNegative() ? v.neg() : v);
      else if (st.step === "end" && run) { if (run.cmp(v) !== 0) ok = false; run = v; }
    }
    r.check("SELF-24", ok, `the bridge steps do not add up to the end in ${name}`);
  }
  if (d.kind === "hbars" && d.total) {
    const rows = ((d.rows as { figure: Figure }[]) ?? []).map((x) => x.figure);
    if (d.rest) rows.push((d.rest as { figure: Figure }).figure);
    r.check("SELF-25", eq(sum(rows), dec((d.total as { figure: Figure }).figure?.amount)) !== false, `the ranked rows do not add up to the total in ${name}`);
  }
  if (d.kind === "flow") {
    const a = sum(((d.sources as { figure: Figure }[]) ?? []).map((x) => x.figure));
    const b = sum(((d.sinks as { figure: Figure }[]) ?? []).map((x) => x.figure));
    r.check("SELF-31", eq(a, b) !== false, `money in and money out of the flow differ in ${name}`);
  }
  if (d.kind === "table") {
    const n = ((d.rows as unknown[]) ?? []).length;
    r.check("SELF-36", n >= 1 && n <= 8, `a table holds 1 to 8 rows (${name})`);
  }
  if (["bars", "line", "area"].includes(String(d.kind))) {
    const labels = ((d.labels as unknown[]) ?? []).length;
    const ok = ((d.series as { points?: unknown[] }[]) ?? []).every((s) => (s.points ?? []).length === labels);
    r.check("SELF-21", ok, `a series and its labels differ in length in ${name}`);
  }
}

function evidence(r: Run, spec: Spec): void {
  const mods = spec.evidence?.modules ?? [];
  const unknown = mods.filter((m) => !knownType(m.type)).map((m) => `${m.module_id ?? "?"} (${m.type ?? "no type"})`);
  r.check("SELF-20", !unknown.length, `unknown section type: ${unknown.join(", ")}`);
  const wrongKind = mods.filter((m) => moduleData(m).some((d) => d.kind !== m.type)).map((m) => m.module_id ?? "?");
  r.check("SELF-20.kind", !wrongKind.length, `the chart data does not match the section type: ${wrongKind.join(", ")}`);
  const heroes = mods.map((m, i) => (m.role === "hero" ? i : -1)).filter((i) => i >= 0);
  r.check("SELF-40", mods.length === 0 || (heroes.length === 1 && heroes[0] === 0), "the main picture must be the first section and the only one");
  r.check("SELF-41", mods.filter((m) => m.type === "table").length <= 1, "at most one table on a dashboard");
  const titles = mods.filter((m) => { const t = String(m.title ?? "").trim(); return t.length < 3 || t.length > 80 || /[0-9]/.test(t); });
  r.check("SELF-45", !titles.length, "section titles are 3 to 80 characters with no digit");
  const notBuilt = mods.filter((m) => !moduleData(m).length).length;
  if (notBuilt) r.skip("SELF-21..37", `${notBuilt} section(s) carry no chart data yet, so their sums could not be checked`);
  for (const m of mods) for (const d of moduleData(m)) typeSums(r, m, d);
}

function radar(r: Run, spec: Spec): void {
  const rd = spec.radar ?? {};
  const cap = parseInt(rd.max_items ?? "3", 10) || 3;
  r.check("SELF-46", (rd.items ?? []).length <= cap, "block 6 holds more items than allowed");
}

function buildProblems(r: Run, spec: Spec): void {
  const p = spec.build_problems ?? [];
  r.check("SELF-07.build", !p.length, `${p.length} problem(s) were found when the dashboard was put together`);
}

/** The industry motif (CLAUDE.md §9.2 item 115 (5); 09 §8): the pack names a pattern and a glyph the page can draw. */
function motif(r: Run, spec: Spec): void {
  const m = spec.pack?.motif;
  r.check("SELF-47", !!m && !!m.pattern && m.pattern in PATTERNS && !!m.glyph && m.glyph in GLYPHS,
    `the industry design names no pattern and glyph the page can draw (${m?.pattern ?? "none named"}, ${m?.glyph ?? "none named"})`);
}

/** The self-test on the served files (no DOM). */
export function selfTest(loaded: Loaded): SelfTest {
  const r = new Run();
  const spec = loaded.spec ?? {};
  const idx = new FigureIndex(loaded.data);
  const prov = new ProvIndex(loaded.provenance);
  frameOrder(r, spec);
  panel(r, spec);
  placement(r, spec);
  figures(r, spec, idx, prov);
  fingerprint(r, loaded, idx);
  fixes(r, spec);
  tiles(r, spec);
  basics(r, spec, idx);
  dataSums(r, idx, spec);
  evidence(r, spec);
  radar(r, spec);
  buildProblems(r, spec);
  motif(r, spec);
  if (spec.render_mode && spec.render_mode !== "client") r.check("CLIENT-MODE", false, "the page was served in a preview mode");
  return { passed: r.failures.length === 0, failures: r.failures, ran: r.ran, notRun: r.notRun };
}

/** The checks on the drawn page (09 §7.9 client mode; every figure carries a tag and a source on the page). */
export function pageChecks(root: ParentNode, result: SelfTest, spec: Spec = {}): SelfTest {
  const failures = [...result.failures];
  const ran = [...result.ran];
  // The motif where 09 §8 puts it: the glyph beside the pack label, the pattern in the header band and as the hero
  // card's corner texture, and nowhere else ("none" draws no pattern).
  const m = spec.pack?.motif;
  if (m?.glyph && m?.pattern) {
    ran.push("SELF-47.page");
    const head = root.querySelector("[data-block='header']");
    const drawn = Array.from(root.querySelectorAll("[data-motif]"));
    const hero = root.querySelector(".pgd-mod--hero");
    const miss: string[] = [];
    if (!head?.querySelector(`.pgd-head__ind [data-glyph='${m.glyph}']`)) miss.push("the glyph beside the industry name");
    if (m.pattern !== "none") {
      if (!head?.querySelector(`.pgd-head__band[data-motif='${m.pattern}']`)) miss.push("the pattern band in the header");
      if (hero && !hero.querySelector(`.pgd-mod__corner[data-motif='${m.pattern}']`)) miss.push("the pattern on the main picture");
    }
    const stray = drawn.filter((el) => el.getAttribute("data-motif") !== m.pattern || !(el.classList.contains("pgd-head__band") || el.classList.contains("pgd-mod__corner")));
    if (m.pattern === "none" && drawn.length) miss.push("a pattern, though this industry design has none");
    else if (stray.length) miss.push(`${stray.length} pattern(s) outside the header band and the main picture`);
    if (miss.length) failures.push({ rule: "SELF-47.page", note: `the industry look is not drawn as designed: ${miss.join("; ")}` });
  }
  // Client mode (09 §7.9): the preview words and edit controls of step 13's O10 are checked on the rendered page by
  // step 13 and on these sources by the tests; they are kept out of this bundle on purpose, so it never holds them.
  const unknown = root.querySelectorAll("[data-unknown-type]").length;
  ran.push("SELF-20.page");
  if (unknown) failures.push({ rule: "SELF-20.page", note: `${unknown} section(s) could not be drawn` });
  const figs = Array.from(root.querySelectorAll("[data-figure='1']"));
  const untagged = figs.filter((f) => !["V", "D", "A"].includes(f.getAttribute("data-tag") ?? "")).length;
  ran.push("O3.page");
  if (untagged) failures.push({ rule: "O3.page", note: `${untagged} printed figure(s) without a V/D/A tag` });
  return { passed: failures.length === 0, failures, ran, notRun: result.notRun };
}

