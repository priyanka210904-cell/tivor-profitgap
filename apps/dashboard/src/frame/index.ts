// The base frame of 04 §19.2b, drawn in the served `frame` order: H, 1, 2, 3, 4, 5, 5b, 6, 7, 8, F.
// A block name the shell does not know draws one plain line (and the self-test fails SELF-01).
// Block 5b and block 6 are left out when they are off (their own rules); every other block is always drawn.

import { copy } from "../copy.ts";
import type { Ctx } from "../ctx.ts";
import { h } from "../dom.ts";
import { notes, footer, radar, whatsComing } from "./bottom.ts";
import { evidence } from "./evidence.ts";
import { fixes } from "./fixes.ts";
import { keyNumbers, moneyBasics } from "./numbers.ts";
import { sinceLastTime } from "./since.ts";
import { header, question, solutionsPanel } from "./top.ts";

type Block = (ctx: Ctx) => HTMLElement | null;

export const BLOCKS: Record<string, Block> = {
  solutions_panel: solutionsPanel,
  since_last_time: sinceLastTime,
  question,
  key_numbers: keyNumbers,
  money_basics: moneyBasics,
  evidence,
  whats_coming: whatsComing,
  radar,
  fixes,
  notes,
};

/** The frame order to draw: the served one, else the base frame (the self-test reports a missing order). */
export function order(ctx: Ctx): string[] {
  const f = ctx.spec.frame;
  return Array.isArray(f) && f.length ? f : ["header", "solutions_panel", "question", "key_numbers", "money_basics", "evidence", "whats_coming", "radar", "fixes", "notes", "footer"];
}

function section(key: string, body: HTMLElement): HTMLElement {
  const hid = `block-${key.replace(/_/g, "-")}-h`;
  return h("section", { class: "pgd-block", id: `block-${key.replace(/_/g, "-")}`, "data-block": key, "aria-labelledby": hid },
    h("h2", { class: "pgd-bhead__h", id: hid }, copy.blocks[key] ?? key), body);
}

export function frame(ctx: Ctx): HTMLElement[] {
  const out: HTMLElement[] = [];
  for (const key of order(ctx)) {
    if (key === "header") { out.push(header(ctx)); continue; }
    if (key === "footer") { out.push(footer(ctx)); continue; }
    const draw = BLOCKS[key];
    if (!draw) { out.push(h("section", { class: "pgd-block", "data-block": key }, h("p", { class: "pgd-empty" }, copy.unknownBlock))); continue; }
    const body = draw(ctx);
    if (body) out.push(section(key, body));
  }
  return out;
}
