// Display strings for projection outputs, browser twin (registry/projections.yaml `formats`; CLAUDE.md §9.2 item 24;
// 10-TIVOR-SOLUTIONS §5.5). Port of the server rules (pg.core.format + pg.prescribe.projection.display): exact
// decimals, rounded half up at the shown precision only, INR lakh grouping, USD western grouping, true minus
// (U+2212) before the symbol. This is the only place the browser formats figures, and only for projections.

import { Dec } from "./decimal.ts";
import { ProjectionError } from "./formula.ts";

export const MINUS = "−";
const SYMBOLS: Record<string, string> = { INR: "₹", USD: "$" };

function group(intDigits: string, indian: boolean): string {
  if (!indian || intDigits.length <= 3) {
    let out = "";
    let s = intDigits;
    while (s.length > 3) {
      out = "," + s.slice(-3) + out;
      s = s.slice(0, -3);
    }
    return s + out;
  }
  let head = intDigits.slice(0, -3);
  const tail = intDigits.slice(-3);
  const parts: string[] = [];
  while (head.length > 2) {
    parts.unshift(head.slice(-2));
    head = head.slice(0, -2);
  }
  if (head) parts.unshift(head);
  return parts.join(",") + "," + tail;
}

// [is negative, grouped |value| with `places` decimals] after rounding half up.
function numberParts(v: Dec, places: number, indian: boolean): [boolean, string] {
  const r = v.roundHalfUp(places);
  const text = r.absFixed(places);
  const point = text.indexOf(".");
  const intPart = point < 0 ? text : text.slice(0, point);
  const frac = point < 0 ? "" : text.slice(point);
  return [r.isNegative(), group(intPart, indian) + frac];
}

function signed(v: Dec, places: number, indian: boolean): string {
  const [neg, num] = numberParts(v, places, indian);
  return (neg ? MINUS : "") + num;
}

export function display(value: string, fmtId: string, currency: string, unitWord: string | null = null): string {
  let v: Dec;
  try {
    v = Dec.parse(value);
  } catch {
    throw new ProjectionError("BAD_INPUT", `not a plain decimal string: ${String(value)}`);
  }
  const indian = currency === "INR";
  if (fmtId === "money") {
    if (!Object.hasOwn(SYMBOLS, currency)) throw new ProjectionError("BAD_INPUT", `unknown currency ${currency}`);
    const [neg, num] = numberParts(v, 0, indian);
    return (neg ? MINUS : "") + SYMBOLS[currency] + num;
  }
  if (fmtId === "pct1") return signed(v, 1, false) + "%";
  if (fmtId === "hours") {
    const whole = v.roundHalfUp(0);
    const one = whole.cmp(Dec.int(1)) === 0 || whole.cmp(Dec.int(-1)) === 0;
    return `${signed(v, 0, indian)} ${one ? "hour" : "hours"}`;
  }
  if (fmtId === "number") {
    const text = signed(v, 0, indian);
    return unitWord ? `${text} ${unitWord}` : text;
  }
  if (fmtId === "people1" || fmtId === "months") {
    const text = signed(v, 1, indian);
    if (fmtId === "months") return text + " months";
    return text + (v.roundHalfUp(1).cmp(Dec.int(1)) === 0 ? " full-time person" : " full-time people");
  }
  throw new ProjectionError("BAD_INPUT", `unknown projection format ${fmtId}`);
}
