// Sign-off hand-off page /signoff/:token (03 #49, 05 §6.6): the link pg_signoff_start gives in chat. It works once,
// for 30 minutes, only for the person it was made for; then it opens the job's sign-off page. Approval itself stays
// on that page with password and one-time code (signoff.approve).

import { h, mount } from "@tivor/ui-kit";
import { api, plain } from "../api/client";
import { paths } from "../api/paths";
import type { Ctx } from "../app";
import { copy } from "../copy.en";

const c = copy.signoffLink;

export async function signoffLink(ctx: Ctx): Promise<void> {
  ctx.setTitle(c.pageTitle);
  ctx.main.className = "s-page s-page--narrow";
  mount(ctx.main, h("p", { role: "status" }, c.opening));
  try {
    const r = await api.post<{ jobId: string }>(paths.signoffLinkOpen(ctx.params.token), {});
    ctx.navigate(`/jobs/${encodeURIComponent(r.jobId)}/signoff`);
  } catch (ex) {
    mount(ctx.main, h("h1", {}, c.h1), h("p", { role: "alert" }, plain(ex)), h("p", {}, h("a", { href: "/" }, c.home)));
  }
}
