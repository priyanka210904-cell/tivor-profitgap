// Draws the page from the loaded files and runs the self-test. Also draws the states before that: signed out,
// not available (not published, or this account may not see it), no job code, and could not load.
// The self-test result is exposed for step 13's check O7 on `window.__tivorSelfTest`, as `PG.selfTest()`, and in a
// hidden node `#tivor-self-test` (JSON with rule ids and notes, never a client figure).

import { copy } from "./copy.ts";
import type { Ctx } from "./ctx.ts";
import { FigureIndex, ProvIndex, periodOptions } from "./data.ts";
import { h } from "./dom.ts";
import { openDrawer } from "./drawer.ts";
import { frame } from "./frame/index.ts";
import type { LoadState } from "./load.ts";
import { pageChecks, selfTest, type SelfTest } from "./selftest.ts";
import type { Loaded } from "./types.ts";

declare global {
  interface Window {
    __tivorSelfTest?: SelfTest;
    PG?: { selfTest: () => SelfTest; checkView?: () => SelfTest };
  }
}

export type Options = { logo?: () => Element; signInUrl?: string; devHint?: boolean };

/** Draws the dashboard into `root` and returns the self-test result. */
export function drawDashboard(root: HTMLElement, loaded: Loaded, opts: Options = {}): SelfTest {
  const spec = loaded.spec;
  const main = spec.period?.main ?? (typeof spec.period?.options?.[0] === "string" ? (spec.period.options[0] as string) : "");
  const ctx: Ctx = {
    loaded, spec,
    figures: new FigureIndex(loaded.data),
    prov: new ProvIndex(loaded.provenance),
    periods: periodOptions(spec, copy.allYears, copy.partial),
    period: main, main,
    openFigure: (f, opener) => { openDrawer(ctx.prov, f, opener); },
    setPeriod: (id) => {
      if (id === ctx.period) return;
      ctx.period = id;
      draw();
      Array.from(root.querySelectorAll<HTMLElement>("[data-period]")).find((b) => b.getAttribute("data-period") === id)?.focus();
    },
    logo: opts.logo,
  };
  const draw = (): void => {
    root.replaceChildren(h("div", { class: "pgd-wrap", "data-render-mode": "client", "data-period-shown": ctx.period }, ...frame(ctx)));
  };
  draw();
  const result = pageChecks(root, selfTest(loaded), loaded.spec ?? {});
  expose(root, result);
  // 06 UI-D04 (R-091): the same checks on the view drawn now (after a year switch); changes nothing on the page
  (window as Window).PG = { selfTest: () => result, checkView: () => pageChecks(root, selfTest(loaded), loaded.spec ?? {}) };
  return result;
}

/** Puts the self-test where step 13 reads it, and the quiet banner when something broke (09 §7.2 item 4). */
export function expose(root: HTMLElement, result: SelfTest): void {
  const w = window as Window;
  w.__tivorSelfTest = result;
  w.PG = { selfTest: () => result };
  document.getElementById("tivor-self-test")?.remove();
  const node = h("script", { type: "application/json", id: "tivor-self-test", "data-passed": String(result.passed) });
  node.textContent = JSON.stringify(result);
  document.body.appendChild(node);
  if (!result.passed) {
    root.prepend(h("p", { class: "pgd-selftest notice", role: "status" }, copy.selfTestBanner));
    console.info("dashboard self-test:", result.failures.map((f) => f.rule).join(", "));
  }
}

function page(title: string, ...body: (HTMLElement | string)[]): HTMLElement {
  return h("div", { class: "pgd-wrap pgd-state" }, h("h1", { class: "pgd-head__h1" }, title), ...body.map((b) => (typeof b === "string" ? h("p", {}, b) : b)));
}

/** The states before the page can be drawn. */
export function drawState(root: HTMLElement, state: Exclude<LoadState, { kind: "ok" }> | { kind: "no_code" } | { kind: "sign_in" }, opts: Options = {}, retry?: () => void): void {
  if (state.kind === "signed_out") {
    root.replaceChildren(page(copy.signedOutTitle, copy.signedOut,
      h("p", {}, h("a", { class: "btn btn--primary", href: opts.signInUrl ?? "/login" }, copy.signInLink)),
      opts.devHint ? h("p", { class: "pgd-muted" }, copy.signInDev) : ""));
  } else if (state.kind === "not_found") {
    root.replaceChildren(page(copy.notFoundTitle, copy.notFound));
  } else if (state.kind === "no_code") {
    root.replaceChildren(page(copy.noCodeTitle, copy.noCode));
  } else if (state.kind === "sign_in") {
    root.replaceChildren(page(copy.signInPageTitle, copy.signInPage, opts.devHint ? h("p", { class: "pgd-muted" }, copy.signInDev) : ""));
  } else {
    const btn = h("button", { type: "button", class: "btn btn--primary" }, copy.retry);
    if (retry) btn.addEventListener("click", retry);
    root.replaceChildren(page(copy.errorTitle, copy.error, h("p", {}, btn)));
  }
}
