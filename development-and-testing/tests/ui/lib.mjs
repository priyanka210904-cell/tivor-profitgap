// Shared helpers for the console checks (development-and-testing/tests/ui). The same rules are re-implemented in
// test_ui_static.py so `pytest` covers the banned-word and colour scans too.
import { readFileSync, existsSync, readdirSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const HERE = dirname(fileURLToPath(import.meta.url));
export const ROOT = resolve(HERE, "..", "..", "..");
export const WEB = join(ROOT, "apps", "web");
export const KIT = join(ROOT, "packages", "js", "ui-kit");
export const DIST = join(WEB, "dist");
export const DIST_MOCK = join(WEB, "dist-mock");
export const read = (p) => readFileSync(p, "utf8");

export function walk(dir, exts) {
  if (!existsSync(dir)) return [];
  const out = [];
  for (const name of readdirSync(dir)) {
    if (name === "node_modules") continue;
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...walk(p, exts));
    else if (exts.some((e) => p.endsWith(e))) out.push(p);
  }
  return out;
}

/* ------------------------------------------------------------ banned words (05 §3.2, the only list) */

/** Parse the banned words from the tables of build/05-UI.md §3.2 (independent source, not a copy). */
export function bannedWords() {
  const md = read(join(ROOT, "build", "05-UI.md"));
  const start = md.indexOf("### 3.2 Banned words on main screens");
  const end = md.indexOf("### 3.3", start);
  const section = md.slice(start, end);
  const words = new Set();
  for (const line of section.split("\n")) {
    const m = /^\|\s*([^|]+?)\s*\|\s*[^|]*\|\s*$/.exec(line);
    if (!m) continue;
    const cell = m[1];
    if (/^(Banned|-+)$/.test(cell)) continue;
    for (let part of cell.replace(/\([^)]*\)/g, "").split(",")) {
      part = part.trim();
      if (!part || part.includes('"') || /^(any|a)\s/i.test(part) || part.includes("%")) continue;
      words.add(part.toLowerCase());
    }
  }
  return [...words];
}

export function findBanned(text, words) {
  const hits = [];
  for (const w of words) {
    const re = new RegExp(`(?<![\\w-])${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`, "i");
    const m = re.exec(text);
    if (m) hits.push(`${w} … "${text.slice(Math.max(0, m.index - 30), m.index + w.length + 30).replace(/\s+/g, " ")}"`);
  }
  return hits;
}

/** The copy module minus the block between `@technical-start` and `@technical-end` (05 §3.2 `data-technical`). */
export function copyMainText() {
  const src = read(join(WEB, "src", "copy.en.ts"));
  return src.replace(/\/\/ @technical-start[\s\S]*?\/\/ @technical-end/, "").replace(/\/\/ @dev-start[\s\S]*?\/\/ @dev-end/, "");
}

/** String literals ("…", '…', `…`) of a TS source, comments removed. */
export function stringLiterals(src) {
  const noComments = src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/.*$/gm, "$1");
  const out = [];
  const re = /"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'|`((?:[^`\\]|\\.)*)`/g;
  let m;
  while ((m = re.exec(noComments))) out.push(m[1] ?? m[2] ?? m[3]);
  return out;
}

/** Visible text of an HTML file (tags and scripts removed). */
export function htmlText(html) {
  return html.replace(/<script[\s\S]*?<\/script>/gi, " ").replace(/<style[\s\S]*?<\/style>/gi, " ").replace(/<[^>]+>/g, " ").replace(/&[a-z]+;/g, " ");
}

/* ------------------------------------------------------------ colour (06 §13.3, source level) */

const NAMED = JSON.parse(read(join(HERE, "css_named_colours.json"))).chromatic;

/** Every colour value in a CSS/SVG text that is not a neutral grey. Returns a list of problems. */
export function colourProblems(text, label) {
  const bad = [];
  const css = text.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const m of css.matchAll(/#([0-9a-fA-F]{3,8})(?![0-9a-zA-Z_-])/g)) {
    const h = m[1];
    if (![3, 4, 6, 8].includes(h.length)) continue;
    const full = h.length <= 4 ? h.slice(0, 3).split("").map((c) => c + c).join("") : h.slice(0, 6);
    const [r, g, b] = [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16));
    if (!(r === g && g === b)) bad.push(`${label}: #${h}`);
  }
  for (const m of css.matchAll(/rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/gi)) {
    if (!(m[1] === m[2] && m[2] === m[3])) bad.push(`${label}: ${m[0]})`);
  }
  for (const m of css.matchAll(/hsla?\(\s*[\d.]+(?:deg)?[\s,]+([\d.]+)%/gi)) {
    if (parseFloat(m[1]) !== 0) bad.push(`${label}: ${m[0]}`);
  }
  for (const m of css.matchAll(/\b(oklch|oklab|lch|lab|color)\(/gi)) bad.push(`${label}: ${m[0]} (wide-gamut colour function)`);
  const decl = /(?:^|[;{\s])((?:-webkit-)?(?:color|background(?:-color)?|border(?:-[a-z]+)*|outline(?:-color)?|fill|stroke|accent-color|caret-color|text-decoration(?:-color)?|box-shadow|column-rule(?:-color)?|stop-color|flood-color|lighting-color))\s*[:=]\s*["']?([^;}"']+)/gi;
  for (const m of css.matchAll(decl)) {
    for (const word of m[2].toLowerCase().match(/[a-z]+/g) ?? []) {
      if (NAMED.includes(word)) bad.push(`${label}: ${m[1]}: ${m[2].trim()}`);
    }
  }
  return bad;
}

/* ------------------------------------------------------------ sideways scroll (U6, source level) */

/** Declarations that can force a page wider than a 390px phone. */
export function widthProblems(css, label) {
  const bad = [];
  const flat = css.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const m of flat.matchAll(/(?<![-\w])(min-width|width|flex-basis)\s*:\s*([^;}]+)/gi)) {
    const prop = m[1].toLowerCase();
    const value = m[2].trim();
    if (/^(min|max|clamp)\(/i.test(value) || /calc\(\s*100%/.test(value)) continue;
    const px = /^(\d+(?:\.\d+)?)px$/.exec(value);
    if (px && parseFloat(px[1]) > 360) bad.push(`${label}: ${prop}: ${value}`);
    if (/\d+(?:\.\d+)?vw/.test(value) && !/^calc\(\s*100vw\s*-/.test(value) && parseFloat(value) > 100) bad.push(`${label}: ${prop}: ${value}`);
  }
  for (const m of flat.matchAll(/grid-template-columns\s*:\s*([^;}]+)/gi)) {
    const v = m[1];
    if (/fr|auto|minmax|min-content|max-content|%/.test(v)) continue;
    const sum = [...v.matchAll(/(\d+(?:\.\d+)?)px/g)].reduce((a, x) => a + parseFloat(x[1]), 0);
    if (sum > 360) bad.push(`${label}: grid-template-columns: ${v}`);
  }
  return bad;
}

/** CSS rules inside `@media (min-width…)` only apply on wide screens; strip them before the width scan. */
export function stripWideMedia(css) {
  let out = "";
  let i = 0;
  const re = /@media[^{]*min-width[^{]*\{/gi;
  let m;
  while ((m = re.exec(css))) {
    out += css.slice(i, m.index);
    let depth = 1;
    let j = m.index + m[0].length;
    while (j < css.length && depth) { if (css[j] === "{") depth++; else if (css[j] === "}") depth--; j++; }
    i = j;
    re.lastIndex = j;
  }
  return out + css.slice(i);
}

/* ------------------------------------------------------------ spec facts */

/** Item 106 sentence, read from CLAUDE.md (the binding text). */
export function twoVersionsSentence() {
  const md = read(join(ROOT, "CLAUDE.md"));
  const m = /\| 106 \|[^|]*\|\s*The fixed sentence, verbatim everywhere: \*\*"([^"]+)"\*\*/.exec(md);
  return m ? m[1] : null;
}

/** The accepted-extension list of build/02-ARCHITECTURE.md §6 ("Extensions: `.csv …`"). */
export function acceptedExtensions() {
  const md = read(join(ROOT, "build", "02-ARCHITECTURE.md"));
  const line = md.split("\n").find((l) => l.startsWith("| Accepted types"));
  const after = line.slice(line.indexOf("Extensions:"));
  return [...new Set([...after.matchAll(/`([^`]+)`/g)].flatMap((m) => m[1].split(/\s+/)).filter((x) => /^\.[a-z]+$/.test(x)))];
}
