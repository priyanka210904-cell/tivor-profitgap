// The one fetch wrapper (05 §7.1; 02 §19.2–§19.4).
// - Session cookie (credentials: "include"); the page never sees a token.
// - CSRF token from GET /api/csrf, sent as X-CSRF-Token on every non-GET.
// - Idempotency-Key (a UUID per click) on every write.
// - Timeouts: 15 s reads, 30 s writes. One automatic retry on a network error, GET only.
// - The error envelope becomes an ApiError whose `plain` text is safe to show (the server's message is
//   already plain English; the console only adds the fixed texts of 05 §7.1).
// - DEV MOCK LAYER: when __TIVOR_MOCK__ is true (npm run dev, npm run build:mock) requests are answered
//   by ./mock.ts with synthetic sample data. Production builds define it as false, so the branch
//   and the mock module are removed from the bundle.

import { uuid } from "@tivor/ui-kit";
import { copy } from "../copy.en";
import type { ErrorEnvelope } from "./types";

const BASE: string = import.meta.env.VITE_API_BASE ?? "";
export const MOCK: boolean = __TIVOR_MOCK__;

export class ApiError extends Error {
  status: number; code: string; reason: string; fix: string; fieldErrors: Record<string, string>; details: Record<string, unknown>; plain: string;
  constructor(status: number, env: Partial<ErrorEnvelope["error"]> | null, plain: string) {
    super(plain);
    this.status = status;
    this.code = env?.code ?? "";
    this.reason = env?.reason ?? "";
    this.fix = env?.fix ?? "";
    this.fieldErrors = env?.details?.field_errors ?? {};
    this.details = (env?.details ?? {}) as Record<string, unknown>;
    this.plain = plain;
  }
}

/** Called on 401 (session_expired). main.ts sets it to "go to Sign in, keep unsent text". */
let onSignedOut: (() => void) | null = null;
export function setSignedOutHandler(fn: () => void): void { onSignedOut = fn; }

let csrf: string | null = null;
async function csrfToken(): Promise<string> {
  if (csrf) return csrf;
  const body = await request<{ csrf_token?: string; token?: string; csrfToken?: string }>("GET", "/api/csrf");
  csrf = body.csrf_token ?? body.token ?? body.csrfToken ?? "";
  return csrf;
}
/** Forget the CSRF token (after sign-in or sign-out the server issues a new one). */
export function resetCsrf(): void { csrf = null; }
/** Use the token the server returns after sign-in (POST /api/auth/totp → {me, csrf_token}). */
export function setCsrf(token: string | null | undefined): void { csrf = token || null; }

type Raw = { status: number; body: unknown; headers?: Record<string, string> };

async function send(method: string, path: string, body: unknown, headers: Record<string, string>, timeoutMs: number): Promise<Raw> {
  if (MOCK) {
    const mock = await import("./mock");
    return mock.handle(method, path, body);
  }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const isForm = typeof FormData !== "undefined" && body instanceof FormData;
    const res = await fetch(BASE + path, {
      method,
      credentials: "include",
      headers: { Accept: "application/json", ...(body != null && !isForm ? { "Content-Type": "application/json" } : {}), ...headers },
      body: body == null ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      signal: ctrl.signal,
    });
    const text = await res.text();
    let parsed: unknown = null;
    if (text) { try { parsed = JSON.parse(text); } catch { parsed = null; } }
    return { status: res.status, body: parsed };
  } finally {
    clearTimeout(timer);
  }
}

function plainFor(status: number, env: Partial<ErrorEnvelope["error"]> | null): string {
  if (status === 401) return copy.errors.signedOut;
  // A 404 or 405 without the error envelope is the framework's own answer: the endpoint does not exist yet
  // (it belongs to a later phase). Say so plainly instead of "we couldn't find this job".
  if ((status === 404 || status === 405) && !env) return copy.errors.notYet;
  if (status === 404) return copy.errors.notFound;
  // A duplicate upload is a 409 too, but nothing "changed": say what the server says ("This file is already in the
  // job."), so a person does not retry the same file forever (J-2026-45675F, 2026-11-13)
  if (status === 409 && env?.reason === "DUPLICATE_FILE" && env.message) return `${env.message}${env.fix ? ` ${env.fix}` : ""}`;
  if (status === 409) return copy.errors.changed;
  if (status === 429) {
    const secs = env?.details?.retry_after_s;
    return secs ? copy.errors.tooManyWait(String(Math.max(1, Math.ceil(parseInt(String(secs), 10) / 60)))) : copy.errors.tooMany;
  }
  if (status >= 500 || status === 0) return copy.errors.network;
  // 403 refused and 422 invalid: the server's message is already plain English (02 §19.4).
  return env?.message ? `${env.message}${env.fix ? ` ${env.fix}` : ""}` : copy.errors.invalid;
}

async function request<T>(method: string, path: string, body?: unknown, extra: Record<string, string> = {}): Promise<T> {
  const isRead = method === "GET";
  const headers: Record<string, string> = { ...extra };
  if (!isRead && path !== "/api/csrf") {
    headers["X-CSRF-Token"] = await csrfToken();
    if (!headers["Idempotency-Key"]) headers["Idempotency-Key"] = uuid();
  }
  let raw: Raw;
  try {
    raw = await send(method, path, body ?? null, headers, isRead ? 15000 : 30000);
  } catch {
    if (!isRead) throw new ApiError(0, null, copy.errors.network);
    try {
      raw = await send(method, path, null, headers, 15000);   // one retry, GET only
    } catch {
      throw new ApiError(0, null, copy.errors.network);
    }
  }
  if (raw.status >= 200 && raw.status < 300) return raw.body as T;
  const env = (raw.body as ErrorEnvelope | null)?.error ?? null;
  const err = new ApiError(raw.status, env, plainFor(raw.status, env));
  if (raw.status === 401 && path !== "/api/auth/password" && path !== "/api/auth/totp" && onSignedOut) onSignedOut();
  throw err;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  /** `key` lets a page reuse one Idempotency-Key for the retries of a single click. */
  post: <T>(path: string, body: unknown = {}, key?: string) => request<T>("POST", path, body, key ? { "Idempotency-Key": key } : {}),
  patch: <T>(path: string, body: unknown, key?: string) => request<T>("PATCH", path, body, key ? { "Idempotency-Key": key } : {}),
  put: <T>(path: string, body: unknown, key?: string) => request<T>("PUT", path, body, key ? { "Idempotency-Key": key } : {}),
  del: <T>(path: string, key?: string) => request<T>("DELETE", path, null, key ? { "Idempotency-Key": key } : {}),
};

/**
 * Send one part of a file to the URL uploads.create gave (02 §19.6). Part G's local stack answers
 * PUT /api/uploads/{id}/parts/{n} with {n, etag} (and an ETag header); a presigned storage URL (R2, later)
 * answers with the ETag header only. Bytes never pass through chat. Returns the ETag without quotes.
 */
export async function putPart(url: string, blob: Blob, onProgress?: (loaded: number) => void): Promise<string> {
  if (MOCK) {
    const mock = await import("./mock");
    const r = await mock.handle("PUT", url, null);
    onProgress?.(blob.size);
    return String((r.body as { etag?: string }).etag ?? "");
  }
  const sameApi = url.startsWith("/api/");
  const token = sameApi ? await csrfToken() : "";
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", sameApi ? BASE + url : url);
    if (sameApi) {
      xhr.withCredentials = true;
      xhr.setRequestHeader("X-CSRF-Token", token);
      xhr.setRequestHeader("Idempotency-Key", uuid());
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
    }
    xhr.upload.onprogress = (e) => onProgress?.(e.loaded);
    xhr.onload = () => {
      if (xhr.status < 200 || xhr.status >= 300) {
        let env: ErrorEnvelope["error"] | null = null;
        try { env = (JSON.parse(xhr.responseText) as ErrorEnvelope).error ?? null; } catch { env = null; }
        reject(new ApiError(xhr.status, env, plainFor(xhr.status, env)));
        return;
      }
      let etag = xhr.getResponseHeader("ETag") ?? "";
      try { etag = (JSON.parse(xhr.responseText) as { etag?: string }).etag ?? etag; } catch { /* header only */ }
      resolve(etag.replace(/"/g, ""));
    };
    xhr.onerror = () => reject(new ApiError(0, null, copy.errors.network));
    xhr.send(blob);
  });
}

/** Plain message for any thrown value. */
export function plain(err: unknown): string {
  return err instanceof ApiError ? err.plain : copy.errors.network;
}
