// Upload link page /u/:token (05 §6.8): logo, the person's 6-digit code (no password), then the same
// two-versions box, drop area, file rows and "What we can read today" list as New job step 3.
// Files go straight to storage with presigned uploads, never through the AI app.

import { h, mount, logo, bigButton, busy } from "@tivor/ui-kit";
import { api, ApiError, plain } from "../api/client";
import { paths } from "../api/paths";
import type { Ctx } from "../app";
import { copy } from "../copy.en";
import { dropZone, twoVersionsBox, typesList } from "../upload";

const c = copy.upload;

export function upload(ctx: Ctx): void {
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "s-page s-page--narrow up";
  const token = ctx.params.token;
  const brand = h("a", { class: "signin__logo up__logo", href: "/" }, h("span", { class: "signin__mark" }, logo(28)), copy.product);

  const code = h("input", { class: "s-input s-otp", id: "up-code", inputmode: "numeric", maxlength: "6", autocomplete: "one-time-code", "aria-describedby": "up-help up-err" }) as HTMLInputElement;
  const err = h("p", { class: "pg3-alert", id: "up-err", role: "alert" });
  const open = bigButton(c.open, { type: "submit" });
  const form = h("form", { class: "s-form", novalidate: true },
    h("div", { class: "s-field" }, h("label", { for: "up-code" }, c.codeLabel), code, h("span", { class: "s-hint", id: "up-help" }, c.codeHelp)),
    err, h("div", {}, open)) as HTMLFormElement;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.textContent = "";
    if (!/^\d{6}$/.test(code.value)) { err.textContent = copy.login.allDigits; code.focus(); return; }
    const restore = busy(open, c.open);
    try {
      const r = await api.post<{ job_id: string; client_name?: string; link_token?: string }>(paths.uploadLinkOpen(token), { code: code.value });
      code.value = "";
      // G does not send the client name with the link; the job (visible to the link owner) has it.
      const name = r.client_name ?? (await api.get<{ clientName?: string }>(paths.job(r.job_id)).catch(() => ({ clientName: "" }))).clientName ?? "";
      drawDrop(r.job_id, name, r.link_token ?? token);
    } catch (ex) {
      code.value = "";
      if (ex instanceof ApiError && (ex.status === 404 || ex.status === 410 || ex.reason === "INTENT_EXPIRED")) { mount(ctx.main, brand, h("h1", {}, c.h1Plain), h("p", { role: "alert" }, c.expired)); return; }
      err.textContent = ex instanceof ApiError && ex.status === 403 && ex.reason === "NOT_MEMBER" ? c.wrongPerson : plain(ex);
      code.focus();
    } finally {
      restore();
    }
  });

  function drawDrop(jobId: string, client: string, linkToken: string): void {
    const zone = dropZone({ jobId: async () => jobId, enabled: () => true, linkToken });
    const done = bigButton(c.done);
    const thanks = h("p", { role: "status", class: "s-why" });
    done.addEventListener("click", () => { thanks.textContent = c.thanks; });
    mount(ctx.main, brand,
      h("h1", { tabindex: "-1" }, client ? c.h1(client) : c.h1Plain), h("p", { class: "s-problem" }, c.lede),
      h("section", { class: "s-section" }, twoVersionsBox(), zone.el, typesList()),
      h("div", { class: "s-section" }, done, thanks));
    ctx.main.querySelector<HTMLElement>("h1")?.focus();
  }

  mount(ctx.main, brand, h("h1", {}, c.h1Plain), h("p", { class: "s-problem" }, c.lede), h("section", { class: "s-section" }, form));
}
