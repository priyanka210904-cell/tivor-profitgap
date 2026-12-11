#!/bin/bash
# Build one combined PDF of the Tivor add-on build document: Markdown -> HTML (pandoc) -> PDF (headless Chrome).
set -euo pipefail
B=/Users/aswin/TIVOR/build/addons
W=/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/pdfaddons
OUT=${1:-/Users/aswin/TIVOR/build/addons/Tivor-Addons-Build-Document.pdf}
R=/Users/aswin/TIVOR   # the design folder root (development-and-testing/design/ and documentation/ live here)
mkdir -p "$W"
cd "$B"
ORDER=(00-ADDONS-START-HERE.md 01-financial-compliance-inputs.md 02-operations-commercial-inputs.md 03-unstructured-external-inputs.md 04-document-pack-outputs.md 05-interactive-live-outputs.md 06-new-capabilities.md 07-innovation-addons.md)
printf '<p style="text-align:center"><img src="%s" alt="Tivor" style="height:70px"></p>\n\n' "$R/development-and-testing/design/brand/tivor-logo.svg" > "$W/combined.md"
for f in "${ORDER[@]}"; do
  [ -f "$f" ] || { echo "missing $f"; continue; }
  printf '\n\n<div class="chapter-break"></div>\n\n' >> "$W/combined.md"
  cat "$f" >> "$W/combined.md"
done
cat > "$W/style.css" <<'CSS'
@page { size: A4; margin: 18mm 16mm 18mm 16mm; }
html { font-family: "Inter", -apple-system, "Helvetica Neue", Arial, sans-serif; font-size: 11.5pt; color: #111; }
body { max-width: none; margin: 0; line-height: 1.5; }
h1 { font-size: 22pt; border-bottom: 2px solid #111; padding-bottom: 6px; margin-top: 0; page-break-after: avoid; }
h2 { font-size: 15pt; margin-top: 22px; border-bottom: 1px solid #bbb; padding-bottom: 3px; page-break-after: avoid; }
h3 { font-size: 12.5pt; margin-top: 16px; page-break-after: avoid; }
h4, h5, h6 { font-size: 11pt; page-break-after: avoid; }
p, li { orphans: 3; widows: 3; }
code { font-family: "IBM Plex Mono", Menlo, monospace; font-size: 9pt; background: #f2f2f2; padding: 0 3px; border-radius: 3px; }
pre { background: #f5f5f5; border: 1px solid #ddd; padding: 8px; font-size: 9pt; white-space: pre-wrap; word-break: break-word; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 9.5pt; page-break-inside: auto; }
th, td { border: 1px solid #bbb; padding: 4px 6px; vertical-align: top; text-align: left; word-break: break-word; }
th { background: #eee; }
tr { page-break-inside: avoid; }
blockquote { border-left: 3px solid #999; margin: 8px 0; padding: 2px 10px; color: #333; }
a { color: #111; }
.chapter-break { page-break-before: always; }
.page-break { page-break-before: auto; }
#title-block-header { text-align: center; margin: 180px 0 40px; page-break-after: always; }
#title-block-header .title { font-size: 34pt; border: none; }
#title-block-header .subtitle { font-size: 14pt; color: #444; }
#title-block-header .date { margin-top: 30px; color: #555; }
nav#TOC { page-break-after: always; }
nav#TOC ul { list-style: none; padding-left: 14px; }
nav#TOC > ul > li { margin-top: 6px; font-weight: 600; }
nav#TOC li li { font-weight: 400; }
CSS
pandoc "$W/combined.md" -f gfm-tex_math_dollars+yaml_metadata_block -t html5 --standalone --toc --toc-depth=2 \
  --metadata title="Tivor add-ons: build document" \
  --metadata subtitle="New inputs, outputs and capabilities for Tivor Technology and Tivor Live" \
  --metadata date="$(date '+%d %B %Y')" \
  --css "$W/style.css" --embed-resources -o "$W/combined.html" 2>"$W/pandoc.log" || { cat "$W/pandoc.log"; exit 1; }
cd /private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/pp
node - "$W/combined.html" "$OUT" <<'JS'
const puppeteer = require('puppeteer-core');
(async () => {
  const [html, out] = process.argv.slice(2);
  const b = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new' });
  const p = await b.newPage();
  await p.goto('file://' + html, { waitUntil: 'load', timeout: 120000 });
  await p.pdf({ path: out, format: 'A4', printBackground: true, displayHeaderFooter: true,
    headerTemplate: '<div style="font-size:7pt;width:100%;text-align:right;padding-right:16mm;color:#777">Tivor add-ons: build document</div>',
    footerTemplate: '<div style="font-size:7pt;width:100%;text-align:center;color:#777"><span class="pageNumber"></span> / <span class="totalPages"></span></div>',
    margin: { top: '18mm', bottom: '18mm', left: '16mm', right: '16mm' }, timeout: 0 });
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
JS
ls -la "$OUT"
