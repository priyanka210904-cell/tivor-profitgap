// Reads the 13 industry design specs (development-and-testing/design/dashboards/specs/<id>.js, made-up sample data
// only) as data: each file calls PGD.add({...}); this stub collects the objects and prints them as one JSON object.
// Used by tests/render/pack_samples.py (09 §10.3 / DTP-35). Files starting with "_" (developer pages) are skipped.
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const dir = process.argv[2];
const out = {};
for (const f of fs.readdirSync(dir).filter((x) => x.endsWith(".js") && !x.startsWith("_")).sort()) {
  const sandbox = { PGD: { add: (spec) => { out[spec.id] = spec; } } };
  vm.runInNewContext(fs.readFileSync(path.join(dir, f), "utf8"), sandbox, { filename: f, timeout: 5000 });
}
process.stdout.write(JSON.stringify(out));
