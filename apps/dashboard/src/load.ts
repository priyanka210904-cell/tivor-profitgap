// The job code from the address, and the four reads after sign-in (02 §13.2; services/api/routes/dashboards.py):
//   GET /v1/dashboards/<code>          the live publication's manifest (fingerprints, no figures)
//   GET /v1/dashboards/<code>/<file>   data.json, provenance.json, spec.json (the exact approved bytes)
// Nothing else is fetched; switching periods or moving a slider sends no request (09 §7.2).
// Signed out: 401. Not published, or a client this account may not see: 404 (the API does not say which).

import type { Loaded, Manifest, Spec } from "./types.ts";

const CODE = /^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$/;
const FILES = { data: "data.json", provenance: "provenance.json", spec: "spec.json" } as const;

/** `/draft/<job id>` → the job id of a team draft (D179: step 12b's files before sign-off, team only); else null. */
export function draftJob(pathname: string): string | null {
  const m = /^\/draft\/([0-9a-fA-F-]{36})(?:\/|$)/.exec(pathname);
  return m ? m[1] : null;
}

/** `/j/<code>` (and `/j/<code>/…`) → the job code; `/draft/<job id>` → that id; anything else → null. */
export function jobCode(pathname: string): string | null {
  const draft = draftJob(pathname);
  if (draft) return draft;
  const m = /^\/j\/([^/?#]+)/.exec(pathname);
  if (!m) return null;
  let code: string;
  try { code = decodeURIComponent(m[1]); } catch { return null; }
  return CODE.test(code) ? code : null;
}

export type LoadState =
  | { kind: "ok"; loaded: Loaded }
  | { kind: "signed_out" }
  | { kind: "not_found" }
  | { kind: "error"; status: number };

export class HttpError extends Error {
  readonly status: number;
  constructor(status: number) {
    super(`HTTP ${status}`);
    this.status = status;
  }
}

export type Fetcher = (path: string) => Promise<{ status: number; json: () => Promise<unknown> }>;

const browserFetch: Fetcher = (path) => fetch(path, { credentials: "same-origin", headers: { Accept: "application/json" }, cache: "no-store" });

async function read<T>(get: Fetcher, path: string): Promise<T> {
  const res = await get(path);
  if (res.status !== 200) throw new HttpError(res.status);
  return (await res.json()) as T;
}

export function base(code: string): string {
  if (/^[0-9a-fA-F-]{36}$/.test(code)) return "/api/jobs/" + encodeURIComponent(code) + "/draft/dashboard";
  return "/v1/dashboards/" + encodeURIComponent(code);
}

export async function load(code: string, get: Fetcher = browserFetch): Promise<LoadState> {
  try {
    const manifest = await read<Manifest>(get, base(code));
    const [data, provenance, spec] = await Promise.all([
      read<unknown>(get, `${base(code)}/${FILES.data}`),
      read<unknown>(get, `${base(code)}/${FILES.provenance}`).catch((e: unknown) => {
        if (e instanceof HttpError && e.status === 404) return null;   // not published: the self-test reports it
        throw e;
      }),
      read<Spec>(get, `${base(code)}/${FILES.spec}`),
    ]);
    return { kind: "ok", loaded: { code, manifest, spec: spec ?? {}, data, provenance } };
  } catch (e) {
    if (e instanceof HttpError) {
      if (e.status === 401) return { kind: "signed_out" };
      if (e.status === 404 || e.status === 403) return { kind: "not_found" };
      return { kind: "error", status: e.status };
    }
    return { kind: "error", status: 0 };
  }
}
