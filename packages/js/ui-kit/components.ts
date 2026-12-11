// Shared console components (05 §4). Ported from development-and-testing/design/mockups-v3/assets/app3.js and kept on its
// class names (pg3-*) so the mockup CSS carries over. Every word a person reads is passed in by the
// caller from its one copy file (05 UI-C08); this package holds no user-facing sentences.
// Rule: no money or number formatting here. Figures arrive as server-made strings (05 §5.6).

import { h, append, glyph, srOnly, type Child } from "./dom";
import logoRaw from "./assets/tivor-logo.svg?raw";

/* ---------------------------------------------------------------- logo */

/** The Tivor logo (development-and-testing/design/brand/tivor-logo.svg), drawn in the current text colour so it follows light and dark. */
export function logo(size = 22): SVGElement {
  const doc = new DOMParser().parseFromString(logoRaw, "image/svg+xml");
  const svg = document.importNode(doc.documentElement, true) as unknown as SVGElement;
  svg.querySelectorAll("[fill]").forEach((n) => n.setAttribute("fill", "currentColor"));
  svg.querySelector("title")?.remove();
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(Math.round((size * 440) / 466)));
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.removeAttribute("role");
  svg.removeAttribute("aria-label");
  svg.setAttribute("data-logo", "tivor");
  return svg;
}

/* ---------------------------------------------------------------- 5-stage bar */

export type StageCopy = {
  names: readonly string[];        // Files, Checking, Analysing, Your review, Delivered
  shortNames: readonly string[];   // phone: "Your review" → "Review"
  label: (n: number, name: string) => string;   // aria-label for the list
  done: string; now: string; todo: string;      // screen-reader state words
};

/** The 5-stage bar. `stage` is 0..4; at 4 (Delivered) every bar is done. */
export function stages(stage: number, copy: StageCopy, small = false): HTMLElement {
  const n = stage >= 0 && stage <= 4 ? stage : 0;
  const list = h("ol", { class: small ? "pg3-stages pg3-stages--sm" : "pg3-stages", "aria-label": copy.label(n, copy.names[n]) });
  copy.names.forEach((name, i) => {
    let cls = i < n ? "done" : i === n ? "now" : "todo";
    if (n === 4 && i === 4) cls = "done";
    const state = cls === "done" ? copy.done : cls === "now" ? copy.now : copy.todo;
    list.appendChild(
      h("li", { class: `pg3-stage pg3-stage--${cls}`, "aria-current": i === n ? "step" : null },
        h("span", { class: "pg3-stage__bar", "aria-hidden": "true" }),
        h("span", { class: "pg3-stage__name" },
          h("span", { class: "pg3-stage__l" }, name),
          h("span", { class: "pg3-stage__s", "aria-hidden": "true" }, copy.shortNames[i] ?? name),
          srOnly(` (${state})`))),
    );
  });
  return list;
}

/* ---------------------------------------------------------------- trust label */

export type TrustKey = "full" | "single" | "look" | "unverified";
export type TrustText = { glyph: string; label: string; why: string; next?: string };
export type TrustCopy = Record<TrustKey | "none", TrustText>;

/**
 * Trust label in words, never a percentage (U5). "Checked: one source" always carries its
 * "Send a second version…" line (item 106 (4)), on cards too.
 */
export function trust(t: TrustKey | null | undefined, copy: TrustCopy, withWhy = false): HTMLElement {
  const key = t && t in copy ? t : "none";
  const d = copy[key];
  const chip = h("span", { class: `pg3-trust pg3-trust--${key}`, "data-trust": key },
    h("span", { class: "pg3-trust__i", "aria-hidden": "true" }, d.glyph), d.label);
  const next = d.next ? h("span", { class: "pg3-trust__next" }, d.next) : null;
  if (!withWhy) return next ? h("span", { class: "pg3-trustwrap pg3-trustwrap--sm" }, chip, next) : chip;
  return h("span", { class: "pg3-trustwrap" }, chip, h("span", { class: "pg3-trust__why" }, d.why), next);
}

/* ---------------------------------------------------------------- buttons and links */

/** The one big black button of a screen (05 §4). Marked `data-primary` for the one-main-action test. */
export function bigButton(label: string, attrs: Record<string, string | boolean | EventListener | null | undefined> = {}): HTMLButtonElement {
  return h("button", { type: "button", class: "btn btn--primary pg3-big", "data-primary": true, ...attrs }, label) as HTMLButtonElement;
}

/** A link styled as the big button (navigation main actions). */
export function bigLink(label: string, href: string): HTMLAnchorElement {
  return h("a", { class: "btn btn--primary pg3-big", href, "data-primary": true }, label) as HTMLAnchorElement;
}

/** A quiet text-link button (every secondary action). */
export function quiet(label: string, onClick: EventListener, attrs: Record<string, string | boolean | null | undefined> = {}): HTMLButtonElement {
  return h("button", { type: "button", class: "pg3-link", onclick: onClick, ...attrs }, label) as HTMLButtonElement;
}

/** Mark a button busy ("Starting…") and return a function that restores it. */
export function busy(btn: HTMLButtonElement, busyLabel: string): () => void {
  const label = btn.textContent ?? "";
  btn.disabled = true;
  btn.setAttribute("aria-busy", "true");
  btn.textContent = busyLabel;
  return () => {
    btn.disabled = false;
    btn.removeAttribute("aria-busy");
    btn.textContent = label;
  };
}

/* ---------------------------------------------------------------- toast */

let toastHost: HTMLElement | null = null;

/** Toast: a short status line (role=status). Never the only place an error is shown. */
export function toast(message: string, icon = "✓", ms = 3200): void {
  if (!toastHost || !toastHost.isConnected) {
    toastHost = h("div", { class: "toast-host", role: "status", "aria-live": "polite" });
    document.body.appendChild(toastHost);
  }
  const t = h("div", { class: "toast" }, h("span", { class: "toast__g", "aria-hidden": "true" }, icon), h("span", {}, message));
  toastHost.appendChild(t);
  requestAnimationFrame(() => t.classList.add("is-on"));
  setTimeout(() => {
    t.classList.remove("is-on");
    setTimeout(() => t.remove(), 250);
  }, ms);
}

/* ---------------------------------------------------------------- modal */

export type ModalAction = {
  label: string;
  primary?: boolean;
  /** Return false to keep the modal open (for example after a validation message). */
  onClick?: (close: () => void) => boolean | void | Promise<boolean | void>;
};
export type ModalOptions = { title: string; body: Child[]; actions: ModalAction[]; closeLabel: string; wide?: boolean };

let openModal: { el: HTMLElement; close: () => void } | null = null;

/** Centered panel. Focus is trapped, Escape closes, focus returns to the opener (05 §4). */
export function modal(opts: ModalOptions): { el: HTMLElement; close: () => void } {
  openModal?.close();
  const lastFocus = document.activeElement as HTMLElement | null;
  const titleId = `pg3-mt-${Date.now()}`;
  const foot = h("div", { class: "modal__foot" });
  const body = h("div", { class: "modal__body" });
  append(body, ...opts.body);
  const panel = h("div", { class: "modal__panel" },
    h("div", { class: "modal__head" },
      h("h2", { class: "modal__title", id: titleId }, opts.title),
      h("button", { type: "button", class: "pg3-x", "data-close": true, "aria-label": opts.closeLabel }, "×")),
    body, foot);
  const m = h("div", { class: opts.wide ? "modal modal--wide" : "modal", role: "dialog", "aria-modal": "true", "aria-labelledby": titleId }, panel);

  const close = (): void => {
    m.classList.remove("is-open");
    document.removeEventListener("keydown", onKey);
    setTimeout(() => m.remove(), 200);
    try { lastFocus?.focus(); } catch { /* opener gone */ }
    openModal = null;
  };
  const onKey = (e: KeyboardEvent): void => {
    if (e.key === "Escape") close();
    if (e.key === "Tab") {
      const f = m.querySelectorAll<HTMLElement>("button,a[href],input,select,textarea,[tabindex]:not([tabindex='-1'])");
      if (!f.length) return;
      const first = f[0];
      const last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  };
  opts.actions.forEach((a) => {
    const b = h("button", { type: "button", class: `btn ${a.primary ? "btn--primary" : "btn--secondary"} btn--lg` }, a.label) as HTMLButtonElement;
    b.addEventListener("click", async () => {
      if (!a.onClick) { close(); return; }
      b.disabled = true;
      try {
        const keep = await a.onClick(close);
        if (keep !== false) close();
      } finally {
        b.disabled = false;
      }
    });
    foot.appendChild(b);
  });
  m.addEventListener("click", (e) => {
    const target = e.target as HTMLElement;
    if (target === m || target.closest("[data-close]")) close();
  });
  document.addEventListener("keydown", onKey);
  document.body.appendChild(m);
  requestAnimationFrame(() => {
    m.classList.add("is-open");
    const first = m.querySelector<HTMLElement>(".modal__body input, .modal__body textarea, .modal__body select") ?? foot.querySelector("button");
    first?.focus();
  });
  openModal = { el: m, close };
  return openModal;
}

/* ---------------------------------------------------------------- 6-digit code boxes */

export type CodeInput = { el: HTMLElement; value: () => string; clear: () => void; focus: () => void };

/** Six one-digit boxes: numeric keyboard, auto-advance, backspace goes back, paste fills all six (05 §4). */
export function codeInput(groupLabelId: string, digitLabel: (i: number) => string, onComplete?: () => void): CodeInput {
  const boxes: HTMLInputElement[] = [];
  const group = h("div", { class: "code", role: "group", "aria-labelledby": groupLabelId });
  for (let i = 0; i < 6; i++) {
    const box = h("input", {
      class: "input", inputmode: "numeric", maxlength: "1", "aria-label": digitLabel(i + 1),
      autocomplete: i === 0 ? "one-time-code" : "off",
    }) as HTMLInputElement;
    box.addEventListener("input", () => {
      box.value = box.value.replace(/\D/g, "").slice(0, 1);
      if (box.value && boxes[i + 1]) boxes[i + 1].focus();
      if (i === 5 && box.value && onComplete) onComplete();
    });
    box.addEventListener("keydown", (e) => {
      if (e.key === "Backspace" && !box.value && boxes[i - 1]) boxes[i - 1].focus();
    });
    box.addEventListener("paste", (e) => {
      const text = (e.clipboardData?.getData("text") ?? "").replace(/\D/g, "").slice(0, 6);
      if (!text) return;
      e.preventDefault();
      text.split("").forEach((c, j) => { if (boxes[j]) boxes[j].value = c; });
      (boxes[text.length] ?? boxes[5]).focus();
    });
    boxes.push(box);
    group.appendChild(box);
  }
  return {
    el: group,
    value: () => boxes.map((b) => b.value).join(""),
    clear: () => boxes.forEach((b) => { b.value = ""; }),
    focus: () => boxes[0].focus(),
  };
}

/* ---------------------------------------------------------------- switch */

/** An on/off switch (role=switch), as in the mockup's "Check every number". */
export function switchControl(label: string, help: string, checked: boolean, onChange: (on: boolean) => void): HTMLButtonElement {
  const btn = h("button", { type: "button", class: "pg3-switch", role: "switch", "aria-checked": String(checked) },
    h("span", { class: "pg3-switch__t", "aria-hidden": "true" }),
    h("span", {}, label, help ? h("small", {}, help) : null)) as HTMLButtonElement;
  btn.addEventListener("click", () => {
    const on = btn.getAttribute("aria-checked") !== "true";
    btn.setAttribute("aria-checked", String(on));
    onChange(on);
  });
  return btn;
}

/* ---------------------------------------------------------------- recommendation block */

export type ProofItem = { display: string; source: string; open?: string | null };
export type RecView = { label: string; strength: "strong" | "moderate" | "weak"; why: string; proof: ProofItem[]; changeMind?: string | null };
export type RecCopy = {
  eyebrow: string; why: string; proof: string; changeMind: string; confirmed: string; open: string;
  strength: Record<"strong" | "moderate" | "weak", { label: string; dots: string }>;
};

/** Strength chip: shape (dots) and word, never colour. */
export function strengthChip(s: RecView["strength"], copy: RecCopy): HTMLElement {
  const d = copy.strength[s] ?? copy.strength.moderate;
  return h("span", { class: "pg3-str" }, h("span", { class: "pg3-str__d", "aria-hidden": "true" }, d.dots), d.label);
}

/** Proof list: each item is the exact figure as printed (server string) + where it is + "Open". */
export function proofList(items: ProofItem[], copy: RecCopy, onOpen: (p: ProofItem) => void): HTMLElement {
  const ol = h("ol", { class: "pg3-proof" });
  items.forEach((p, i) => {
    ol.appendChild(h("li", {},
      h("span", { class: "pg3-proof__n", "aria-hidden": "true" }, String(i + 1)),
      h("span", { class: "pg3-proof__fig" }, p.display),
      h("span", { class: "pg3-proof__where" }, p.source),
      p.open ? h("button", { type: "button", class: "pg3-link pg3-proof__see", onclick: () => onOpen(p) }, copy.open, srOnly(`: ${p.display}`)) : null));
  });
  return ol;
}

/**
 * The recommendation block, always placed under the answer cards (item 107):
 * Our recommendation · strength · Why · Proof · What would change our mind.
 */
export function recBlock(rec: RecView, copy: RecCopy, onOpen: (p: ProofItem) => void): HTMLElement {
  return h("section", { class: "pg3-rec", "aria-label": copy.eyebrow, "data-rec": true },
    h("div", { class: "pg3-rec__eyebrow" }, copy.eyebrow),
    h("div", { class: "pg3-rec__pick" }, h("b", {}, rec.label), strengthChip(rec.strength, copy)),
    h("h3", {}, copy.why), h("p", { class: "pg3-rec__why" }, rec.why),
    h("h3", {}, copy.proof), proofList(rec.proof, copy, onOpen),
    rec.changeMind ? h("h3", {}, copy.changeMind) : null,
    rec.changeMind ? h("p", { class: "pg3-rec__why" }, rec.changeMind) : null,
    h("p", { class: "pg3-rec__ok" }, copy.confirmed));
}

/* ---------------------------------------------------------------- dates (the only browser formatter) */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** `formatDate("2026-10-01")` → `1 Oct 2026` (05 §3.3, UI-U10). ISO times use the viewer's time zone. */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (m) return `${parseInt(m[3], 10)} ${MONTHS[parseInt(m[2], 10) - 1]} ${m[1]}`;
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

/** `10:42`, 24-hour, viewer's time zone. */
export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** Shorthand used in lists: glyph + text, glyph hidden from screen readers. */
export function withGlyph(char: string, text: string, cls = "s-g"): HTMLElement[] {
  return [glyph(char, cls), h("span", {}, text)];
}
