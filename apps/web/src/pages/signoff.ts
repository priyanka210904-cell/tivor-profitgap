// Sign off (05 §6.6, §8; development-and-testing/design/mockups-v3/signoff.html): what we found, things to look at, who can
// approve (maker–checker decided by the server), then the step-up: the one tick box "I have looked at the
// things above", password and a fresh 6-digit code. Approve and deliver is web only; there is no AI tool.

import { h, mount, modal, toast, busy, bigButton, bigLink, strengthChip } from "@tivor/ui-kit";
import { api, ApiError, plain } from "../api/client";
import { paths } from "../api/paths";
import type { LookItem, SignoffView } from "../api/types";
import type { Ctx } from "../app";
import { normalizeJob, normalizeSignoff } from "../api/normalize";
import { kept } from "../app";
import { copy } from "../copy.en";
import { errorState, loadingState } from "../ui";

const c = copy.signoff;

export function signoff(ctx: Ctx): void {
  const jobId = ctx.params.id;
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "s-page s-page--narrow";
  mount(ctx.main, loadingState());

  async function load(): Promise<void> {
    const [rawS, rawJob] = await Promise.all([
      api.get<Record<string, unknown>>(paths.signoff(jobId)),
      api.get<Record<string, unknown>>(paths.job(jobId)).catch(() => null),
    ]);
    const v: SignoffView = normalizeSignoff(rawS, rawJob ? normalizeJob(rawJob, ctx.me) : null, ctx.me);
    ctx.setTitle(`${c.pageTitle} · ${v.clientName}`);
    ctx.setChatWords(copy.shell.chatWords.signoff(v.code ?? jobId));
    draw(v);
  }

  function lookRow(l: LookItem): HTMLElement {
    return h("li", { class: "s-look" },
      h("span", { class: "s-g", "aria-hidden": "true" }, l.glyph),
      h("span", { class: "s-look__t" }, l.title),
      h("span", { class: "s-look__w" }, l.why),
      l.rec ? h("span", { class: "s-look__w" }, `${c.weRecommend} ${l.rec.text} `, strengthChip(l.rec.strength, copy.rec)) : null);
  }

  function draw(v: SignoffView): void {
    const head = h("header", { class: "s-head" },
      h("a", { class: "s-back", href: `/jobs/${encodeURIComponent(jobId)}` }, c.back),
      h("p", { class: "s-eyebrow" }, c.eyebrow),
      h("h1", { tabindex: "-1" }, v.clientName),
      h("p", { class: "s-problem" }, v.problem));

    if (v.state === "not_ready" || v.state === "delivered") {
      mount(ctx.main, head, h("section", { class: "s-section" },
        h("p", { class: "s-card" }, v.state === "not_ready" ? c.notReady : c.delivered),
        h("p", { style: "margin-top:24px" }, bigLink(c.openJob, `/jobs/${encodeURIComponent(jobId)}`))));
      return;
    }

    const found = h("section", { class: "s-section", "aria-labelledby": "found-t" },
      h("h2", { id: "found-t" }, c.found),
      h("div", { class: "s-card" }, h("ul", { class: "s-found" }, ...v.summary.map((s) => h("li", {}, s))),
        h("p", { class: "s-links" },
          v.dashboardDraftUrl ? h("a", { href: v.dashboardDraftUrl, target: "_blank", rel: "noopener" }, c.dashDraft) : null,
          v.playbookDraftUrl ? h("a", { href: v.playbookDraftUrl, target: "_blank", rel: "noopener" }, c.playDraft) : null)));

    const looksList = h("ul", { class: "s-looks" });
    v.looks.slice(0, 7).forEach((l) => looksList.appendChild(lookRow(l)));
    const moreLooks = v.looks.length > 7
      ? h("button", { type: "button", class: "linkbtn", onclick: (e: Event) => { v.looks.slice(7).forEach((l) => looksList.appendChild(lookRow(l))); (e.currentTarget as HTMLElement).remove(); } }, c.showMore(v.looks.length - 7))
      : null;
    const looks = h("section", { class: "s-section", "aria-labelledby": "looks-t" },
      h("h2", { id: "looks-t" }, c.looksTitle),
      h("div", { class: "s-card" },
        v.jobRecommendation ? h("p", { class: "s-rule" }, h("b", {}, c.ourRec), ` ${v.jobRecommendation.text}. ${v.jobRecommendation.why}`) : null,
        v.looks.length ? looksList : h("p", {}, c.looksNone), moreLooks,
        v.oneAiSentence ? h("p", { class: "s-hint", style: "margin-top:16px" }, v.oneAiSentence) : null,
        h("p", { style: "margin-top:12px" }, h("a", { href: `/jobs/${encodeURIComponent(jobId)}#how` }, c.seeHow))));

    if (v.state === "approved") {
      mount(ctx.main, head, found, h("section", { class: "s-section s-done" }, h("h2", {}, c.approvedPublishing), h("p", { style: "margin-top:16px" }, bigLink(c.openJob, `/jobs/${encodeURIComponent(jobId)}`))));
      return;
    }

    let who: HTMLElement;
    let confirm: HTMLElement | null = null;
    const reviewer = v.reviewer?.name ?? "";
    if (v.viewerIsOwner) {
      const remind = bigButton(c.remind(reviewer));
      remind.addEventListener("click", async () => {
        const restore = busy(remind, c.remind(reviewer));
        try { await api.post(paths.signoffRemind(jobId), {}); toast(c.reminded); } catch (err) { toast(plain(err), "✕"); } finally { restore(); }
      });
      who = h("div", { class: "s-card s-card--strong" },
        h("p", { class: "s-rule" }, h("span", { class: "s-g", "aria-hidden": "true" }, "⊘"), h("span", {}, h("b", {}, c.ownerTitle), ` ${c.ownerBody(reviewer)}`)),
        h("div", { class: "s-actions", style: "margin-top:20px" }, remind));
    } else if (!v.canSignOff) {
      who = h("div", { class: "s-card s-card--strong" },
        h("p", { class: "s-rule" }, h("span", { class: "s-g", "aria-hidden": "true" }, "⊘"), h("span", {}, h("b", {}, v.signOffBlockedReason ?? ""))));
    } else {
      who = h("div", { class: "s-card" },
        h("p", { class: "s-rule" }, h("span", { class: "s-g", "aria-hidden": "true" }, "✓"), h("span", {}, c.canApprove(v.owner.name))));
      confirm = confirmForm(v);
    }

    mount(ctx.main, head, found, looks,
      h("section", { class: "s-section", "aria-labelledby": "who-t" }, h("h2", { id: "who-t" }, c.whoTitle), who),
      confirm);
  }

  function confirmForm(v: SignoffView): HTMLElement {
    const tick = h("input", { type: "checkbox", id: "tick" }) as HTMLInputElement;
    const pw = h("input", { class: "s-input", id: "pw", type: "password", autocomplete: "current-password" }) as HTMLInputElement;
    const code = h("input", { class: "s-input s-otp", id: "otp", inputmode: "numeric", maxlength: "6", autocomplete: "one-time-code", "aria-describedby": "otp-hint" }) as HTMLInputElement;
    const reason = h("textarea", { class: "s-textarea", id: "why-against", maxlength: "2000" }) as HTMLTextAreaElement;
    const err = h("p", { class: "s-err pg3-alert", role: "alert" });
    const approve = bigButton(c.approve, { type: "submit" });
    const form = h("form", { class: "s-form", novalidate: true },
      v.tickRequired ? h("label", { class: "s-tick" }, tick, h("span", {}, c.tick)) : null,
      v.reasonRequired ? h("div", { class: "s-field" }, h("label", { for: "why-against" }, c.reasonLabel), reason) : null,
      h("div", { class: "s-field" }, h("label", { for: "pw" }, c.password), pw),
      h("div", { class: "s-field" }, h("label", { for: "otp" }, c.code), code, h("span", { class: "s-hint", id: "otp-hint" }, c.codeHint)),
      err,
      h("div", { class: "s-actions" }, approve, h("button", { type: "button", class: "linkbtn", onclick: () => sendBackModal(v) }, c.sendBack))) as HTMLFormElement;
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.textContent = "";
      if (v.tickRequired && !tick.checked) { err.textContent = c.tickErr; tick.focus(); return; }
      if (v.reasonRequired && !reason.value.trim()) { err.textContent = c.reasonErr; reason.focus(); return; }
      if (!pw.value || !/^\d{6}$/.test(code.value)) { err.textContent = c.fieldsErr; (pw.value ? code : pw).focus(); return; }
      const restore = busy(approve, c.approving);
      try {
        await api.post(paths.signoffApprove(jobId), { password: pw.value, code: code.value, ticked: tick.checked || !v.tickRequired, efm_sha256: v.efmSha256, look_list_sha256: v.lookListSha256, ...(v.reasonRequired ? { reason: reason.value.trim() } : {}) });
        pw.value = ""; code.value = "";
        mount(ctx.main, h("section", { class: "s-section s-done" },
          h("h1", { tabindex: "-1" }, c.approvedTitle), h("p", {}, c.approvedPublishing),
          h("p", { style: "margin-top:24px" }, bigLink(c.openJob, `/jobs/${encodeURIComponent(jobId)}`))));
        ctx.main.querySelector<HTMLElement>("h1")?.focus();
      } catch (ex) {
        pw.value = ""; code.value = "";   // cleared after every attempt (05 §8.3)
        if (ex instanceof ApiError && ex.status === 409) { toast(copy.errors.changed, "!"); await load(); return; }
        err.textContent = ex instanceof ApiError && ex.status === 403 && ex.reason !== "REFUSED_MAKER_CHECKER" ? (ex.plain || c.wrong) : plain(ex);
        pw.focus();
      } finally {
        restore();
      }
    });
    return h("section", { class: "s-section", "aria-labelledby": "confirm-t" }, h("h2", { id: "confirm-t" }, c.confirmTitle), h("div", { class: "s-card s-card--strong" }, form));
  }

  function sendBackModal(v: SignoffView): void {
    const note = h("textarea", { class: "s-textarea", id: "sb-note", maxlength: "1000" }) as HTMLTextAreaElement;
    note.value = kept.sendBack ?? "";
    note.addEventListener("input", () => { kept.sendBack = note.value; });
    const err = h("p", { class: "pg3-field__err", role: "alert" });
    const choice = (val: string, label: string, checked = false) => h("label", { class: "s-choice" }, h("input", { type: "radio", name: "sb-step", value: val, checked }), label);
    modal({
      title: c.sendBack, closeLabel: copy.shell.close,
      body: [
        h("p", {}, c.sendBackBody(v.owner.name)),
        h("fieldset", { class: "s-choices" }, h("legend", {}, c.whatFix), choice("5", c.fixNumbers, true), choice("10", c.fixAnalysis), choice("12", c.fixWording)),
        h("div", { class: "pg3-field" }, h("label", { for: "sb-note" }, c.note), note, err),
      ],
      actions: [{ label: copy.shell.cancel }, {
        label: c.doSendBack, primary: true,
        onClick: async () => {
          if (!note.value.trim()) { err.textContent = c.noteErr; note.focus(); return false; }
          const step = (document.querySelector<HTMLInputElement>("input[name='sb-step']:checked")?.value) ?? "5";
          try {
            await api.post(paths.signoffSendBack(jobId), { back_to_step: parseInt(step, 10), note: note.value.trim() });
            delete kept.sendBack;
            toast(c.sentBack(v.owner.name));
            ctx.navigate(`/jobs/${encodeURIComponent(jobId)}`);
          } catch (e) { err.textContent = plain(e); return false; }
        },
      }],
    });
  }

  load().catch((err) => errorState(ctx.main, copy.states.couldNotLoad, err, () => void load().catch(() => undefined)));
}
