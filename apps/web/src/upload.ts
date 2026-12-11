// The drop area used by New job step 3, the Job page's add-files modal and the upload-link page (/u/:token):
// the two-versions box above it (item 106, verbatim, prominent), the drop area accepting exactly the 02 §6
// list, file rows with progress and honest notes, and the "What we can read today" list (item 103, 05 §5.7).
// Bytes go straight to storage with presigned URLs (uploads.create → PUT → uploads.complete); never via chat.

import { h, modal } from "@tivor/ui-kit";
import { api, plain, putPart } from "./api/client";
import { paths } from "./api/paths";
import { ACCEPT, DATA_TYPES, TWO_VERSIONS, copy } from "./copy.en";

const c = copy.newJob;
const ACCEPTED = new Set(ACCEPT.split(",").map((x) => x.slice(1)));
const SCANS = new Set(["jpg", "jpeg", "png", "heic", "tif", "tiff"]);

export type Upload = {
  key: string; name: string; ext: string; size: number;
  state: "uploading" | "ready" | "failed" | "refused";
  fileId: string | null; row: HTMLElement; note: HTMLElement; pct: string;
};

/** Item 106: the fixed sentence, verbatim, in a bordered box above the drop area (not a tip). */
export function twoVersionsBox(): HTMLElement {
  return h("div", { class: "nj-two", id: "twoVersions", "data-two-versions": true },
    h("div", { class: "nj-two__g", "aria-hidden": "true" }, "2×"),
    h("p", { id: "twoText" }, TWO_VERSIONS));
}

/** Item 103 / 05 §5.7: the five data types, in the canonical order, each with its honest line and "Why?". */
type TypeRow = { n: string; glyph: string; name: string; inputs: string; short: string; why: string };

function typeItem(t: TypeRow): HTMLElement {
  const why = h("p", { class: "nj-type__why", hidden: true }, t.why);
  const whyBtn = h("button", { type: "button", class: "pg3-link", "aria-expanded": "false" }, c.whyLink) as HTMLButtonElement;
  whyBtn.addEventListener("click", () => {
    why.hidden = !why.hidden;
    whyBtn.setAttribute("aria-expanded", String(!why.hidden));
  });
  return h("li", { class: "nj-type", "data-type": t.n },
    h("span", { class: "nj-type__g", "aria-hidden": "true" }, t.glyph),
    h("span", { class: "nj-type__n" }, `${t.n}. ${t.name}`, h("small", {}, t.inputs)),
    h("span", { class: "nj-type__s" }, t.short, " ", whyBtn, why));
}

/**
 * Item 103 / 05 §5.7: the five data types, in the canonical order, each with its honest line and "Why?".
 * Drawn at once from the copy module, then replaced by the server's catalogue (GET /api/sources, sources.catalog)
 * when it answers with all five types, so the server stays the one source of the wording.
 */
export function typesList(): HTMLElement {
  const list = h("ul", { class: "nj-types", "data-types": true }, ...DATA_TYPES.map((t) => typeItem(t)));
  api.get<{ types?: { n: string; title: string; exactInputs: string; short: string; why: string }[] }>(paths.sources())
    .then((r) => {
      const types = r.types ?? [];
      if (types.length !== DATA_TYPES.length || types.some((t, i) => t.n !== DATA_TYPES[i].n)) return;
      list.replaceChildren(...types.map((t, i) => typeItem({ n: t.n, glyph: DATA_TYPES[i].glyph, name: t.title, inputs: t.exactInputs, short: t.short, why: t.why })));
    })
    .catch(() => undefined);   // the copy-module list stays
  return h("div", { class: "nj-can", "aria-labelledby": "canT" }, h("h3", { id: "canT" }, c.canTitle), list);
}

function extOf(name: string): string {
  const i = name.lastIndexOf(".");
  return i < 0 ? "" : name.slice(i + 1).toLowerCase();
}
function stemOf(name: string): string {
  const i = name.lastIndexOf(".");
  return (i < 0 ? name : name.slice(0, i)).trim().toLowerCase();
}

async function sha256Hex(file: Blob): Promise<string> {
  const buf = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buf);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export type DropZone = {
  el: HTMLElement;
  uploads: Upload[];
  readyCount: () => number;
  removeAll: () => Promise<void>;
  refresh: () => void;
};

/**
 * The drop area. `jobId()` returns the job to attach files to (New job creates the draft on the first
 * drop, item 85); returning null means "not allowed yet" (no client chosen).
 */
export function dropZone(opts: { jobId: () => Promise<string | null>; enabled: () => boolean; onChange?: () => void; linkToken?: string }): DropZone {
  const uploads: Upload[] = [];
  const input = h("input", { type: "file", id: "fileInput", multiple: true, accept: ACCEPT, "aria-label": c.dropLabel }) as HTMLInputElement;
  const firstNote = h("p", { class: "nj-drop__small nj-drop__first" }, c.dropFirst);
  const drop = h("div", { class: "nj-drop", id: "drop" },
    input,
    h("div", { class: "nj-drop__ico", "aria-hidden": "true" }, c.dropIcon),
    h("div", { class: "nj-drop__big" }, c.dropBig),
    h("div", { class: "nj-drop__small" }, c.dropOr),
    h("div", { class: "nj-drop__small" }, c.dropTypes),
    firstNote);
  const list = h("div", { class: "nj-files", id: "fileList", "aria-live": "polite" });

  let started = false;
  function refresh(): void {
    const on = opts.enabled();
    input.disabled = !on;
    drop.classList.toggle("is-off", !on);
    firstNote.hidden = on;
    // "One version" hint: a file with no partner of the same name in another format (item 106).
    for (const u of uploads) {
      if (u.state !== "ready") continue;
      const partner = uploads.some((o) => o !== u && o.state === "ready" && stemOf(o.name) === stemOf(u.name) && o.ext !== u.ext);
      const one = u.row.querySelector<HTMLElement>(".nj-file__one");
      if (one) one.hidden = partner || SCANS.has(u.ext);
    }
    if (started) opts.onChange?.();
  }

  async function remove(u: Upload): Promise<void> {
    if (u.fileId) {
      try { await api.del(paths.file(u.fileId)); } catch (err) { u.note.textContent = plain(err); return; }
    }
    uploads.splice(uploads.indexOf(u), 1);
    u.row.remove();
    refresh();
  }

  async function add(file: File): Promise<void> {
    const ext = extOf(file.name);
    const kind = copy.fileKinds[ext] ?? copy.fileKindOther;
    const note = h("span", { class: "nj-file__note" });
    const one = h("span", { class: "nj-file__note nj-file__one", hidden: true }, c.oneVersion);
    const u: Upload = { key: `${file.name}-${file.size}-${uploads.length}`, name: file.name, ext, size: file.size, state: "uploading", fileId: null, row: h("div"), note, pct: "0" };
    const removeBtn = h("button", { type: "button", class: "nj-x", "aria-label": c.removeLabel(file.name), onclick: () => void remove(u) }, c.remove);
    u.row = h("div", { class: "nj-file", "data-file": ext },
      h("span", { class: "nj-kind", "aria-hidden": "true" }, kind),
      h("div", { style: "min-width:0" }, h("div", { class: "nj-file__name" }, file.name), note, one),
      removeBtn);
    uploads.push(u);
    list.appendChild(u.row);

    if (!ACCEPTED.has(ext)) {
      u.state = "refused";
      u.row.classList.add("is-cannot");
      note.textContent = c.unknown;
      refresh();
      return;
    }
    note.textContent = c.uploading("0");
    try {
      const jobId = await opts.jobId();
      if (!jobId) throw new Error("no job");
      const sha = await sha256Hex(file);
      const created = await api.post<{ upload_id: string; parts: { n: number; url: string }[]; part_size: string }>(
        paths.uploads(jobId), { name: file.name, size_bytes: String(file.size), sha256: sha, ...(opts.linkToken ? { link_token: opts.linkToken } : {}) });
      const partSize = parseInt(created.part_size, 10) || file.size || 1;
      const loaded: number[] = created.parts.map(() => 0);
      const etags: { n: number; etag: string }[] = [];
      const queue = [...created.parts];
      const worker = async (): Promise<void> => {
        for (let p = queue.shift(); p; p = queue.shift()) {
          const start = (p.n - 1) * partSize;
          const blob = file.slice(start, Math.min(file.size, start + partSize));
          const idx = created.parts.indexOf(p);
          const etag = await putPart(p.url, blob, (l) => {
            loaded[idx] = l;
            const total = loaded.reduce((a, b) => a + b, 0);
            u.pct = String(file.size ? Math.min(99, Math.floor((total * 100) / file.size)) : 99);
            note.textContent = c.uploading(u.pct);
          });
          etags.push({ n: p.n, etag });
        }
      };
      await Promise.all([worker(), worker(), worker()]);   // 3 parts in parallel (05 §6.3)
      etags.sort((a, b) => a.n - b.n);
      const done = await api.post<{ file: { id: string; status: string; kind: string } }>(paths.uploadComplete(created.upload_id), { parts: etags, sha256: sha });
      u.fileId = done.file.id;
      u.state = "ready";
      if (SCANS.has(ext)) { note.textContent = c.scan; u.row.classList.add("is-cannot"); }
      else note.textContent = ext === "doc" ? c.readyDoc : c.ready;
    } catch (err) {
      u.state = "failed";
      u.row.classList.add("is-cannot");
      note.textContent = err instanceof Error && err.message === "no job" ? c.dropFirst : `${c.uploadFailed} ${plain(err)}`;
    }
    refresh();
  }

  input.addEventListener("change", () => {
    const files = Array.from(input.files ?? []);
    input.value = "";
    files.forEach((f) => void add(f));
  });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); if (opts.enabled()) drop.classList.add("is-over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("is-over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("is-over");
    if (!opts.enabled()) { firstNote.hidden = false; return; }
    Array.from(e.dataTransfer?.files ?? []).forEach((f) => void add(f));
  });
  refresh();
  started = true;

  return {
    el: h("div", { class: "nj-dropzone" }, drop, list),
    uploads,
    readyCount: () => uploads.filter((u) => u.state === "ready" && !SCANS.has(u.ext)).length,
    removeAll: async () => { for (const u of [...uploads]) await remove(u); },
    refresh,
  };
}

/** The add-files modal of the Job page (05 §6.4.6): same two-versions box and drop area as New job. */
export function addFilesModal(jobId: string, onUploadLink: () => void, onClose: () => void): void {
  const zone = dropZone({ jobId: async () => jobId, enabled: () => true });
  modal({
    title: copy.job.addTitle, closeLabel: copy.shell.close, wide: true,
    body: [twoVersionsBox(), zone.el, h("p", {}, h("button", { type: "button", class: "pg3-link", onclick: onUploadLink }, copy.job.uploadLink)), typesList()],
    actions: [{ label: copy.shell.close, primary: true, onClick: () => { onClose(); } }],
  });
}

