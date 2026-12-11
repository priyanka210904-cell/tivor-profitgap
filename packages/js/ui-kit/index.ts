// Shared helpers for the console (apps/web) and the dashboard (apps/dashboard).
// Rule: the browser never formats or computes numbers. It shows the `display` strings the API sends.

type Child = Node | string | null | undefined;

/** Build an element. Text is always set as text (never as HTML), so data can't inject markup. */
export function el(tag: string, attrs: Record<string, string> = {}, ...children: Child[]): HTMLElement {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  for (const child of children) {
    if (child == null) continue;
    node.append(typeof child === "string" ? document.createTextNode(child) : child);
  }
  return node;
}

/** Call the API. Errors come back in the one error format: { error: { message, fix } }. */
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  const body = await res.json();
  if (!res.ok) throw new Error(`${body.error?.message ?? res.statusText} ${body.error?.fix ?? ""}`.trim());
  return body as T;
}

/** A plain notice shown on every page while the API returns mock data. */
export function mockBanner(): HTMLElement {
  return el("p", { class: "notice" }, "Mock data. Everything on this page is made up and resets when the API restarts.");
}

// Console components (05 §4), built from development-and-testing/design/mockups-v3 (app3.js class names kept).
export * from "./dom";
export * from "./components";
