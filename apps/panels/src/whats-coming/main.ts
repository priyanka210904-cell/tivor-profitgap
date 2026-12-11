// Panel C20 wiring (MCP Apps, ext-apps App). Opened by tool 130 pg_forecast_impacts_list or tool 127 pg_forecast_list.
// Detail data comes from api./api/panel/forecast* with the 5-minute panel token in the tool result's _meta (03 §9.4),
// never through the model's context. "Try other values" and the track record go through the tools (tool 131, tool 135).
import { App, applyDocumentTheme } from "@modelcontextprotocol/ext-apps";
import { copy } from "../copy.ts";
import * as M from "./model.ts";
import * as V from "./view.ts";

type Any = Record<string, any>;
const root = document.getElementById("app") as HTMLElement;
const app = new App({ name: "tivor-whats-coming", version: "1.0.0" }, {});

const st = {
  served: null as Any | null, panel: null as { token: string; api: string; expiresAt: string; admin?: boolean; web?: string } | null,
  detail: null as Any | null, mode: "inline" as "inline" | "fullscreen", tab: "impacts",
  previews: {} as Record<string, Any>, tested: {} as Record<string, Any>, track: null as Any | null,
  trackError: null as string | null, error: null as string | null,
};

/** The JSON a tool returned: structuredContent, else its text block. */
function body(result: Any): Any | null {
  if (result?.structuredContent) return result.structuredContent;
  const text = result?.content?.find((c: Any) => c.type === "text")?.text;
  try { return text ? JSON.parse(text) : null; } catch { return null; }
}
/** The one error envelope (02 §19.4): its served message and fix. */
const errorText = (b: Any | null) => b?.error ? [b.error.message, b.error.fix].filter(Boolean).join(" ") : null;

async function panelGet(path: string): Promise<Any> {
  const p = st.panel;
  if (!p) throw new Error(copy.ended);
  const res = await fetch(`${p.api}${path}`, { headers: { authorization: `Bearer ${p.token}` } });
  const b = await res.json().catch(() => null);
  if (res.status === 401) throw new Error(copy.ended);
  if (!res.ok) throw new Error(errorText(b) ?? copy.ended);
  return b;
}

async function loadDetail() {
  const jobId = st.served?.job_id;
  if (!jobId || st.detail) return;
  try { st.detail = await panelGet(`/forecast?job_id=${encodeURIComponent(jobId)}`); }    // meta.api ends in /api/panel
  catch (e) { st.error = (e as Error).message; }
}

const handlers: V.FullHandlers = {
  tab: (t) => { st.tab = t; render(); void ensureTab(); },
  trySc: async (impactId, key, scenario) => {
    const call = M.previewCall(impactId, key, { scenario });
    try {
      const r = await app.callServerTool(call);
      const b = body(r);
      st.previews[key] = r.isError ? { error: errorText(b) ?? copy.ended } : M.previewView(b ?? {});
    } catch (e) { st.previews[key] = { error: (e as Error).message }; }
    render();
  },
  tryLevers: async (impactId, key, values, levers) => {
    if (!levers.every((l) => M.leverOk(l, values[l.id]))) {        // never sent outside the registered range
      st.previews[key] = { error: copy.outOfRange };
      render();
      return;
    }
    try {
      const r = await app.callServerTool(M.previewCall(impactId, key, { levers: values }));
      const b = body(r);
      st.previews[key] = r.isError ? { error: errorText(b) ?? copy.ended } : M.previewView(b ?? {});
    } catch (e) { st.previews[key] = { error: (e as Error).message }; }
    render();
  },
  evidence: (recId, ordinal) => { void openEvidence(recId, ordinal); },
  openWeb: () => { if (st.panel?.web) void app.openLink({ url: st.panel.web }); },
  addEvent: () => { void app.sendMessage({ role: "user", content: [{ type: "text", text: copy.addEventAsk }] }); },
  more: () => { /* later pages: v1 shows the first page; the chat tools page further */ },
};

/** See proof: tool 103 gives a short-lived link to the original page or cell on Tivor's site; the host asks before
 *  opening it (03 §9.3). */
async function openEvidence(recId: string, ordinal: string) {
  const call = M.evidenceCall(recId, ordinal);
  if (!call) return;
  try {
    const r = await app.callServerTool(call);
    const b = body(r);
    if (r.isError || !b?.link) { st.error = errorText(b) ?? copy.ended; render(); return; }
    await app.openLink({ url: b.marked_link ?? b.link });   // the place marked by the server when one is named
  } catch (e) { st.error = (e as Error).message; render(); }
}

/** Inline "See proof": the first impact's first proof item, once the detail (with its ids) has loaded. */
function firstProof(): [string, string] | null {
  const c = st.detail ? M.impactCards(st.detail)[0] : null;
  const p = c?.proof?.find((x: Any) => x.ordinal);
  return c?.recId && p ? [c.recId, p.ordinal] : null;
}

async function ensureTab() {
  const d = st.detail;
  if (!d) return;
  if (st.tab === "tested") {
    for (const s of d.series ?? []) {
      const id = s.forecast_id;
      if (s.forecast?.status !== "forecast" || st.tested[id]) continue;
      try { st.tested[id] = { ...M.testedView(await panelGet(`/forecast-backtest?forecast_id=${encodeURIComponent(id)}`)), id, label: s.forecast.label }; }
      catch (e) { st.error = (e as Error).message; }
    }
    render();
  }
  if (st.tab === "track" && !st.track && !st.trackError) {
    try {
      const r = await app.callServerTool({ name: "pg_forecast_track_record", arguments: {} });
      if (r.isError) st.trackError = copy.refused; else st.track = M.trackView(body(r) ?? {});
    } catch { st.trackError = copy.refused; }
    render();
  }
}

/** The server says in the panel meta whether the person is an admin (the tab only; tool 135 itself checks the role). */
const admin = () => st.panel?.admin === true;

function render() {
  const s = st.served;
  if (!s) { root.replaceChildren(V.message(copy.loading)); return; }
  if (st.mode === "inline") {
    V.renderInline(root, M.inline(s, st.detail), {
      open: () => void open("impacts"),
      proof: () => { const fp = firstProof(); if (fp) void openEvidence(...fp); else void open("impacts"); },
    });
    return;
  }
  if (!st.detail) { root.replaceChildren(V.message(st.error ?? copy.loading)); return; }
  const d = st.detail, tabs = M.tabs(d, { admin: admin() });
  let content: HTMLElement;
  switch (st.tab) {
    case "forecasts":
      content = V.seriesBody((d.series ?? []).map((x: Any) => M.seriesView(x, d.extras?.plots?.[x.forecast_id] ?? null)));
      break;
    case "tested": content = V.testedBody(Object.values(st.tested), handlers); break;
    case "last": content = V.lastBody(M.lastView(d.lastcheck ?? {})); break;
    case "events": content = V.eventsBody(M.events(d), handlers); break;
    case "track": content = V.trackBody(st.track, st.trackError, handlers); break;
    default: content = V.impactsBody(M.impactCards(d), st.previews, handlers);
  }
  V.renderFull(root, tabs, st.tab, content, handlers, !!st.panel?.web);
  if (st.error) root.prepend(V.message(st.error));
}

async function open(tab: string) {
  st.tab = tab;
  try {
    const r = await app.requestDisplayMode({ mode: "fullscreen" });
    st.mode = r.mode === "fullscreen" ? "fullscreen" : "inline";
  } catch { st.mode = "inline"; }
  await loadDetail();
  render();
}

app.addEventListener("toolresult", (params: Any) => {
  const b = body(params);
  st.served = params.isError ? { note: errorText(b) ?? copy.ended, impacts: [] } : b;
  st.panel = params._meta?.["pg/panel"] ?? null;
  st.detail = null; st.previews = {}; st.tested = {}; st.error = null;
  render();
  void loadDetail().then(render);              // the inline track line comes from the detail
});
app.addEventListener("hostcontextchanged", (ctx: Any) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.displayMode && ctx.displayMode !== st.mode) {
    st.mode = ctx.displayMode === "fullscreen" ? "fullscreen" : "inline";
    void loadDetail().then(render);
  }
});

render();
await app.connect();
const ctx = app.getHostContext();
if (ctx?.theme) applyDocumentTheme(ctx.theme);
