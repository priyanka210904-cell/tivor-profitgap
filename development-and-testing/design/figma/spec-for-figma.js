#!/usr/bin/env node
// Prints a compact copy of one dashboard spec, trimmed to what one question needs, ready to paste into a use_figma call
// after renderer.js. Usage: node design/figma/spec-for-figma.js <spec.js> <question index 0|1|2> [--full]
// Keeps: header fields, kpis, basics, caveats, the chosen question (moved to index 0), only the sections it shows,
// and only the solutions it names. --full keeps every question and section (bigger). Prints the size to stderr.
const fs = require('fs'), path = require('path');
const [file, qArg, flag] = process.argv.slice(2);
if (!file) { console.error('Usage: node spec-for-figma.js <spec.js> <q> [--full]'); process.exit(1); }
const specs = []; global.PGD = { add: s => specs.push(s) };
eval(fs.readFileSync(path.resolve(file), 'utf8'));
const S = specs[0], qi = +(qArg || 0), q = S.questions[qi];
if (!q) { console.error('No question ' + qi + ' in ' + S.id); process.exit(1); }
let out = S;
if (flag !== '--full') {
  const ids = [q.hero].concat(q.order || []), sections = {}, solutions = {};
  for (const id of ids) if (S.sections[id]) sections[id] = S.sections[id];
  for (const id of q.solutions || []) if (S.solutions && S.solutions[id]) solutions[id] = S.solutions[id];
  const { research, vocabulary, ...rest } = S;
  out = { ...rest, sections, solutions, questions: [q] };
}
const json = JSON.stringify(out).replace(/"([A-Za-z_$][\w$]*)":/g, '$1:');
const text = 'SPECS.push(' + json + ');';
process.stdout.write(text + '\n');
console.error(S.id + ' q' + qi + (flag === '--full' ? ' (full)' : '') + ': ' + text.length + ' characters' + (flag === '--full' ? '' : ' (render it with q:0, it is the only question kept)'));
