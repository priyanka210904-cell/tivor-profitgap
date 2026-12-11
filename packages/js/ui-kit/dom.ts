// Tiny DOM builder used by every console component.
// Rule (05 §2.3 item 9): text is always inserted as text, never as HTML, so client text
// (names, file names, notes) can never inject markup.

export type Child = Node | string | null | undefined | false;
export type Attr = string | number | boolean | null | undefined | EventListener;
export type Attrs = Record<string, Attr>;

/**
 * Build an element.
 * - `on<event>` keys take a listener (`onclick`, `oninput`, …).
 * - `true` sets an empty boolean attribute, `false`/`null`/`undefined` skips it.
 * - Children: strings become text nodes.
 */
export function h(tag: string, attrs: Attrs = {}, ...children: Child[]): HTMLElement {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value == null || value === false) continue;
    if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2), value as EventListener);
      continue;
    }
    node.setAttribute(key, value === true ? "" : String(value));
  }
  append(node, ...children);
  return node;
}

/** Append children (text as text). */
export function append(node: Node, ...children: Child[]): void {
  for (const child of children) {
    if (child == null || child === false) continue;
    node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
  }
}

/** Replace every child of `node`. */
export function mount(node: Element, ...children: Child[]): void {
  node.replaceChildren();
  append(node, ...children);
}

/** A glyph that screen readers skip (the meaning is in the words next to it). */
export function glyph(char: string, cls = ""): HTMLElement {
  return h("span", { class: cls || null, "aria-hidden": "true" }, char);
}

/** Visually hidden text for screen readers. */
export function srOnly(text: string): HTMLElement {
  return h("span", { class: "sr-only" }, text);
}

/** Fill `{name}` placeholders in a copy string. Values are inserted as plain text by the caller. */
export function fill(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (_, k: string) => (k in values ? values[k] : `{${k}}`));
}

/** A random id for Idempotency-Key headers and element ids. */
export function uuid(): string {
  const c = (globalThis as { crypto?: Crypto }).crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  const bytes = new Uint8Array(16);
  if (c && typeof c.getRandomValues === "function") c.getRandomValues(bytes);
  else for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
