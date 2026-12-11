import { defineConfig, type Plugin } from "vite";

// Each panel is one self-contained HTML document (03 §9.6): the MCP server serves dist/<panel>.html as its ui://
// resource, and the host's sandbox loads nothing else from us. This step puts the built script and stylesheet
// inside the page. Chart.js stays an external cdnjs script with SRI (03 §9.3; CSP resourceDomains).
const escapeRe = (s: string) => s.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&");

function inlineAll(): Plugin {
  return {
    name: "tivor-inline-panel",
    enforce: "post",
    generateBundle(_opts, bundle) {
      for (const page of Object.values(bundle)) {
        if (page.type !== "asset" || !page.fileName.endsWith(".html")) continue;
        let html = String(page.source);
        for (const [name, part] of Object.entries(bundle)) {
          const esc = escapeRe(name);
          const tagJs = new RegExp(`<script type="module" crossorigin src="[^"]*${esc}"></script>`);
          const tagCss = new RegExp(`<link rel="stylesheet" crossorigin href="[^"]*${esc}">`);
          if (part.type === "chunk" && tagJs.test(html)) {
            html = html.replace(tagJs, () => `<script type="module">${part.code.replace(/<\/script/gi, "<\/script")}</script>`);
            delete bundle[name];
          } else if (part.type === "asset" && name.endsWith(".css") && tagCss.test(html)) {
            html = html.replace(tagCss, () => `<style>${String(part.source)}</style>`);
            delete bundle[name];
          }
        }
        page.source = html;
      }
    },
  };
}

export default defineConfig({
  plugins: [inlineAll()],
  build: {
    target: "es2022",
    assetsInlineLimit: 100_000_000,
    cssCodeSplit: false,
    modulePreload: false,
    rollupOptions: { input: { "whats-coming": "whats-coming.html" } },
  },
});
