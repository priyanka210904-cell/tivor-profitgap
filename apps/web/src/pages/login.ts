// Sign in (05 §6.1; development-and-testing/design/mockups-v3/login.html): email + password, then the 6-digit code.
// auth.password → auth.totp (web_only). On success the server sets the session cookie; the page never
// sees a token, and the password is never put in a URL, log or storage.

import { h, mount, logo, codeInput, busy } from "@tivor/ui-kit";
import { api, ApiError, plain, resetCsrf, setCsrf } from "../api/client";
import { paths } from "../api/paths";
import { setMe, takeSignInNotice } from "../app";
import { normalizeMe, type MeRaw } from "../api/types";
import type { Ctx } from "../app";
import { copy } from "../copy.en";

const c = copy.login;

export function login(ctx: Ctx): () => void {
  ctx.setTitle(c.pageTitle);
  document.body.classList.add("signin");
  const notice = takeSignInNotice();
  let pending = "";
  // Already signed in (or the local automatic sign-in, DEV_AUTO_SIGNIN): go straight in.
  void api.get<MeRaw>(paths.me()).then((raw) => {
    resetCsrf();
    setMe(normalizeMe(raw));
    document.body.classList.remove("signin");
    ctx.navigate("/");
  }, () => { takeSignInNotice(); });   // not signed in: this page (drop the notice the 401 handler left)

  const email = h("input", { class: "input", id: "email", type: "email", autocomplete: "username", required: true, "aria-describedby": "email-err" }) as HTMLInputElement;
  const pw = h("input", { class: "input", id: "pw", type: "password", autocomplete: "current-password", required: true, "aria-describedby": "pw-err" }) as HTMLInputElement;
  const emailErr = h("span", { class: "field__err", id: "email-err" }, c.emptyEmail);
  const pwErr = h("span", { class: "field__err", id: "pw-err" }, c.emptyPassword);
  const fe = h("div", { class: "field" }, h("label", { for: "email" }, c.email), email, emailErr);
  const fp = h("div", { class: "field" }, h("label", { for: "pw" }, c.password), pw, pwErr);
  const msg1 = h("p", { class: "msg", role: "alert" }, notice ?? "");
  const submit1 = h("button", { type: "submit", class: "btn btn--primary btn--big", "data-primary": true }, c.submit) as HTMLButtonElement;
  const help = h("p", { class: "signin__help", role: "status" });

  const form1 = h("form", { novalidate: true },
    fe, fp, msg1, submit1,
    h("div", { class: "signin__links" }, h("button", { type: "button", class: "quiet", onclick: () => { help.textContent = c.forgotAnswer; } }, c.forgot)),
    help) as HTMLFormElement;

  const code = codeInput("code-label", c.digit, () => form2.requestSubmit());
  const msg2 = h("p", { class: "msg", role: "alert" });
  const submit2 = h("button", { type: "submit", class: "btn btn--primary btn--big", "data-primary": true }, c.submit) as HTMLButtonElement;
  const help2 = h("p", { class: "signin__help", role: "status" });
  const form2 = h("form", { novalidate: true },
    h("div", { class: "field" }, h("label", { id: "code-label" }, c.codeLabel), code.el),
    msg2, submit2,
    h("div", { class: "signin__links" },
      h("button", { type: "button", class: "quiet", onclick: () => showStep(1) }, c.differentEmail),
      h("button", { type: "button", class: "quiet", onclick: () => { help2.textContent = c.noCodeAnswer; } }, c.noCode)),
    help2) as HTMLFormElement;

  const step1 = h("section", { "aria-labelledby": "t1" }, h("h1", { id: "t1", tabindex: "-1" }, c.h1), h("p", { class: "signin__lede" }, c.lede), form1);
  const step2 = h("section", { "aria-labelledby": "t2", hidden: true }, h("h1", { id: "t2", tabindex: "-1" }, c.codeH1), h("p", { class: "signin__lede" }, c.codeLede), form2);

  function showStep(n: 1 | 2): void {
    step1.hidden = n !== 1;
    step2.hidden = n !== 2;
    if (n === 1) { code.clear(); pending = ""; email.focus(); } else code.focus();
  }

  form1.addEventListener("submit", async (e) => {
    e.preventDefault();
    msg1.textContent = "";
    const emOk = /.+@.+\..+/.test(email.value.trim());
    const pwOk = pw.value.length > 0;
    fe.classList.toggle("is-error", !emOk);
    fp.classList.toggle("is-error", !pwOk);
    email.setAttribute("aria-invalid", String(!emOk));
    pw.setAttribute("aria-invalid", String(!pwOk));
    if (!emOk || !pwOk) { (emOk ? pw : email).focus(); return; }
    const done = busy(submit1, c.busy);
    try {
      const res = await api.post<{ pending_token?: string; next?: string; enrol_required?: boolean }>(paths.authPassword(), { email: email.value.trim(), password: pw.value });
      pw.value = "";
      if (res.enrol_required || res.next === "enrol") { msg1.textContent = c.firstTime; return; }
      pending = res.pending_token ?? "";
      showStep(2);
    } catch (err) {
      pw.value = "";
      msg1.textContent = err instanceof ApiError && (err.status === 401 || err.status === 403) ? (err.status === 401 ? c.wrongPassword : plain(err)) : plain(err);
      email.focus();
    } finally {
      done();
    }
  });

  form2.addEventListener("submit", async (e) => {
    e.preventDefault();
    const value = code.value();
    if (value.length < 6) { msg2.textContent = c.allDigits; code.focus(); return; }
    msg2.textContent = "";
    const done = busy(submit2, c.busy);
    try {
      const r = await api.post<{ me?: MeRaw; csrf_token?: string }>(paths.authTotp(), { pending_token: pending, code: value });
      setCsrf(r.csrf_token);   // the session has a new CSRF token from now on
      setMe(r.me ? normalizeMe(r.me) : null);
      document.body.classList.remove("signin");
      ctx.navigate("/");
    } catch (err) {
      code.clear();
      msg2.textContent = err instanceof ApiError && err.status === 401 ? c.wrongCode : plain(err);
      code.focus();
    } finally {
      done();
    }
  });

  ctx.main.className = "signin__card";
  mount(ctx.main, step1, step2);
  const parent = ctx.main.parentElement;
  const next = ctx.main.nextSibling;
  const wrap = h("div", { class: "signin__wrap" },
    h("a", { class: "signin__logo", href: "/login" }, h("span", { class: "signin__mark" }, logo(28)), copy.product),
    ctx.main,
    h("p", { class: "signin__note" }, c.note));
  parent?.insertBefore(wrap, next);
  email.focus();
  return () => document.body.classList.remove("signin");
}
