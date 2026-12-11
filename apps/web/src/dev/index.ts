// Developer tools (/dev): pages for checking the work on synthetic data. Not part of the product's screens (05 §6),
// and never shown to clients. No sign-in: they call only the developer API (/api/pipeline, /api/demo).
import { devCopy } from "../copy.en";
import "@tivor/ui-kit/base.css";
import "./dev.css";
import { h, mount } from "@tivor/ui-kit";

export function devIndex(ctx: { main: HTMLElement; setTitle: (t: string) => void }): void {
  ctx.main.className = "dev-page";
  ctx.setTitle("Developer tools");
  const tool = (href: string, name: string, what: string) =>
    h("div", { class: "card" }, h("h2", {}, h("a", { href }, name)), h("p", {}, what));
  mount(ctx.main,
    // target="_self": a full page load, so the developer styles never carry over into the product screens.
    h("p", {}, h("a", { href: "/", target: "_self" }, "← Tivor")),
    h("h1", {}, "Developer tools"),
    h("p", { class: "muted" }, devCopy.syntheticOnly),
    tool("/dev/pipeline", "Pipeline: step 4 to Prepare",
      devCopy.runAJobThrough
      + "files, in order. Start here."),
    tool("/dev/demo", "Demo console (mock)",
      devCopy.theBaseConsole
      + "questions, and the reader test lab (steps 4 and 5 on one file, with saved or pasted recipes)."));
}
