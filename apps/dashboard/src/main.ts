// The client dashboard shell (04 §19; 09 §7). A static page with no client numbers and no secrets (S7): after
// sign-in it reads the job code from the address (/j/<code>), fetches that job's approved files from the Tivor
// API and draws the base frame. The only build-time flag read is Vite's DEV (a sign-in hint for local use).
import "@tivor/ui-kit/base.css";
import "./styles/dashboards.css";
import "./styles/shell.css";
import { logo } from "@tivor/ui-kit";
import { drawDashboard, drawState, type Options } from "./app.ts";
import { copy } from "./copy.ts";
import { h } from "./dom.ts";
import { draftJob, jobCode, load } from "./load.ts";

const root = document.getElementById("app") as HTMLElement;
const opts: Options = {
  logo: () => logo(28),
  signInUrl: `/login?next=${encodeURIComponent(location.pathname)}`,
  devHint: import.meta.env.DEV,
};

async function start(): Promise<void> {
  document.title = copy.pageTitle;
  if (location.pathname === "/login" || location.pathname.startsWith("/login/")) {
    drawState(root, { kind: "sign_in" }, opts);
    return;
  }
  const code = jobCode(location.pathname);
  if (!code) {
    drawState(root, { kind: "no_code" }, opts);
    return;
  }
  root.replaceChildren(h("p", { class: "pgd-wrap pgd-muted", role: "status" }, copy.loading));
  const state = await load(code);
  if (state.kind === "ok") {
    drawDashboard(root, state.loaded, opts);
    // D179: a team draft (step 12b's files before sign-off) says so above everything; viewers never reach /draft/
    if (draftJob(location.pathname)) {
      root.prepend(h("p", { class: "pgd-wrap", role: "note",
        style: "background:var(--surface-sunken);border:1px solid var(--line-strong);padding:8px 12px;font-weight:600" },
        "DRAFT for the team: not signed off and not sent to the client."));
    }
  }
  else drawState(root, state, opts, () => { void start(); });
}

void start();
