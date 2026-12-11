#!/bin/bash
# Build one combined PDF of the ProfitGap build pack: Markdown -> HTML (pandoc) -> PDF (headless Chrome).
set -euo pipefail
B=/Users/aswin/TIVOR/build
W=/private/tmp/claude-501/-Users-aswin-TIVOR/2f687334-605c-4718-9aa1-7d60247f7c9b/scratchpad/pdf
OUT=${1:-/Users/aswin/TIVOR/build/ProfitGap-Build-Pack.pdf}
R=$(dirname "$B")   # the design folder root (development-and-testing/design/ and documentation/ live here)
mkdir -p "$W"
cd "$B"
ORDER=(00-START-HERE.md 00a-PLATFORM-OVERVIEW.md 14-TEST-STATUS-AND-RISKS.md 14a-VERIFICATION-DEPTH.md CLAUDE.md 01-PRODUCT.md 02-ARCHITECTURE.md 03-AI-AND-MCP.md 04-PIPELINE.md 05-UI.md 06-TESTING.md 07-PRODUCTION.md 08-BUILD-PLAN.md 09-DASHBOARD-TEMPLATES.md 10-TIVOR-SOLUTIONS.md 11-PROACTIVE.md 12-LIVE-EDITION.md 13-MCP-INSTRUCTIONS.md 15-FORECAST-TEAM.md 16-FORECAST-LIVE.md 17-LIVE-ACCESS.md REQUIREMENTS-LEDGER.md CHANGE-SPEC-2026-10-02.md CHANGE-SPEC-2026-10-02b.md HANDOFF-CHECKLIST.md FIGMA-LINKS.md KICKOFF-3-DEVELOPERS.md)
: > "$W/combined.md"
for f in "${ORDER[@]}"; do
  [ -f "$f" ] || { echo "missing $f"; continue; }
  printf '\n\n<div class="chapter-break"></div>\n\n' >> "$W/combined.md"
  cat "$f" >> "$W/combined.md"
done
# Appendix A: AI task briefs (every @vN brief, so the @v1 and @v2 files of the second request are included) and their new contracts
printf '\n\n<div class="chapter-break"></div>\n\n# Appendix A: AI task briefs (build/prompts/)\n\n' >> "$W/combined.md"
for f in prompts/README.md prompts/P-00-rules.md $(ls prompts/*@v[0-9]*.md | sort) prompts/SCHEMAS-2026-10-02b.md; do
  [ -f "$f" ] || { echo "missing $f"; continue; }
  printf '\n\n<div class="page-break"></div>\n\n## %s\n\n' "$(basename "$f")" >> "$W/combined.md"
  # demote headings inside briefs by two levels so they nest under the appendix
  sed -E 's/^(#{1,4}) /\1## /' "$f" >> "$W/combined.md"
done
# Appendix B: dry-run findings and resolutions (all rounds present)
for f in DRY-RUN-FINDINGS.md DRY-RUN-ROUND-2.md DRY-RUN-ROUND-3.md; do
  [ -f "$f" ] || continue
  printf '\n\n<div class="chapter-break"></div>\n\n# Appendix B: %s\n\n' "$f" >> "$W/combined.md"
  sed -E 's/^(#{1,4}) /\1# /' "$f" >> "$W/combined.md"
done
# Appendix C: instructions for Claude and ChatGPT (build/mcp/, build/mcp/live/ and every other subfolder; sorted)
# Markdown files are added as text; YAML files go inside a fenced ```yaml block (a longer fence if the file itself holds ```).
if [ -d mcp ]; then
  printf '\n\n<div class="chapter-break"></div>\n\n# Appendix C: Instructions for Claude and ChatGPT (build/mcp/)\n\n' >> "$W/combined.md"
  while IFS= read -r f; do
    printf '\n\n<div class="page-break"></div>\n\n## %s\n\n' "$f" >> "$W/combined.md"
    case "$f" in
      *.md)
        # demote headings by two levels so they nest under the appendix
        sed -E 's/^(#{1,4}) /\1## /' "$f" >> "$W/combined.md" ;;
      *)
        fence='```'
        if grep -q '```' "$f"; then fence='````'; fi
        { printf '%syaml\n' "$fence"; cat "$f"; printf '\n%s\n' "$fence"; } >> "$W/combined.md" ;;
    esac
  done < <(find mcp -type f \( -name '*.md' -o -name '*.yaml' -o -name '*.yml' \) | LC_ALL=C sort)
else
  echo "missing mcp/ (Appendix C skipped)"
fi
# Appendix D: dashboard template spec; Appendix E: US market analysis (each skipped if missing)
for pair in "D|Dashboard template spec (development-and-testing/design/dashboards/SPEC.md)|$R/development-and-testing/design/dashboards/SPEC.md" \
            "E|US market analysis (documentation/reference/85-us-market-analysis.md)|$R/documentation/reference/85-us-market-analysis.md"; do
  IFS='|' read -r letter title f <<< "$pair"
  [ -f "$f" ] || { echo "missing $f (Appendix $letter skipped)"; continue; }
  printf '\n\n<div class="chapter-break"></div>\n\n# Appendix %s: %s\n\n' "$letter" "$title" >> "$W/combined.md"
  sed -E 's/^(#{1,4}) /\1# /' "$f" >> "$W/combined.md"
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
  --metadata title="Tivor Build Pack" \
  --metadata subtitle="Tivor — complete developer build guide (start here → production)" \
  --metadata date="$(date '+%d %B %Y')" \
  --css "$W/style.css" --embed-resources -o "$W/combined.html" 2>"$W/pandoc.log" || { cat "$W/pandoc.log"; exit 1; }
cd "$W/../pp"
node - "$W/combined.html" "$OUT" <<'JS'
const puppeteer = require('puppeteer-core');
(async () => {
  const [html, out] = process.argv.slice(2);
  const b = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: 'new' });
  const p = await b.newPage();
  await p.goto('file://' + html, { waitUntil: 'load', timeout: 120000 });
  await p.pdf({ path: out, format: 'A4', printBackground: true, displayHeaderFooter: true,
    headerTemplate: '<div style="font-size:7pt;width:100%;text-align:right;padding-right:16mm;color:#777">Tivor Build Pack</div>',
    footerTemplate: '<div style="font-size:7pt;width:100%;text-align:center;color:#777"><span class="pageNumber"></span> / <span class="totalPages"></span></div>',
    margin: { top: '18mm', bottom: '18mm', left: '16mm', right: '16mm' }, timeout: 0 });
  await b.close();
})().catch(e => { console.error(e); process.exit(1); });
JS
ls -la "$OUT"
