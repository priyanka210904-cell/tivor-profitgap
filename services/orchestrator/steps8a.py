"""Sub-step 8a "Match review" in the job engine (spec C7 #29 §3, §6, §7; 8a.7; every proposed item approved
2026-10-22).

    worker   match_propose (judgment), one per batch of unmatched payments (pg.compute.match_candidates), served the
             `match_candidates` slice on route fact_sheet
    tester   match_test (standard), one per batch once its proposals are in, in a fresh session (differs from the
             worker's), served code's words for every proposal (route rendered_text) and pictures of the original lines
             each one cites (route page_image); never the worker's candidate view (fact_sheet) or its notes (records_of)
    gate     G8a (server code, §3.3): every batch's proposals were accepted by code's tie check (refused ones fail the
             try at submit, D2); every tester ran on a different route and left no blocking finding; across all batches
             together the accepted list is consistent (code checks the whole list again). On a pass: the accepted list is
             written (`step8a/accepted_matches.json`, read by the engines as contract v8's `accepted_matches`), the
             proposals are marked, and every payment 8a could not settle becomes a question (§6).
    rebuild  when at least one match was accepted, the model is built again with the accepted list (spec §7.3; owner
             choice (a), 2026-10-22: inside 8a, before step 10) through step 8's own machinery: both engines byte-equal,
             gate G8's checks and step 8's compute tester (`compute_test`, route verify_api) on the new version N+1.
             8a passes only when that version passes; it then becomes the job's current model. The step-9 answers
             will need their own rebuild later (02 §9.2, not built).

Tries: 3 (owner decision D1, retry_limit.default); after them the person chooses send_back or leave_unmatched
(§3.4; engine.decide_escalation). A refused submission is a failed try (the engine counts it).

The job's files are still the stand-in for steps 6-8's locked data (pg.efm.verify.job_dir_of), as for steps 6-8.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from pg.compute.match_candidates import build_batches
from pg.compute.match_check import check, load_book
from pg.core import canonical
from pg.core.registry import as_int, settings
from services.orchestrator.engine import GateResult, StepCtx
from services.orchestrator.queue.slices import add_slice
from services.orchestrator.steps78 import ComputeStep, _checks, accepted

TESTER_ROUTES = ["page_image", "rendered_text"]
FORBIDDEN = ["fact_sheet", "records_of"]


def _job_dir(ctx: StepCtx):
    from pg.efm.verify import job_dir_of
    return job_dir_of(ctx.conn, ctx.job["id"])


def _has_model(jd) -> bool:
    return any((jd / "step8" / "efm").glob("v*/engine_payload.json"))


def _base(jd):
    """The model version 8a works from (pg.compute.match_check.load_book: the latest one 8a's rebuild did not make)."""
    from pg.compute.match_check import base_versions
    return base_versions(jd)[-1]


def _second_round(ctx: StepCtx, jd) -> set[str] | None:
    """A second round after a person's answers (job_steps.rerun_reason = answers_applied): only the payments the
    answers step listed (spec §7.2 item 4); None in the first round."""
    reason = ctx.conn.execute("SELECT rerun_reason FROM job_steps WHERE id = %s", (ctx.step["id"],)).fetchone()[0]
    listed = jd / "step9" / "answers_applied.json"
    if reason != "answers_applied" or not listed.exists():
        # no list from step 9's answers (step 9 has not run, e.g. 8a re-runs because a fact changed step 7): this is
        # a first round over every unmatched payment, never a crash of the engine on a missing file
        return None
    return set(canonical.read(listed).get("second_round", []))


def _tasks(ctx: StepCtx, kind: str) -> list[dict]:
    return [t for t in ctx.tasks if t["kind"] == kind]


def _words(book, item: dict, result: dict) -> str:
    """Code's plain account of one proposal for the tester (route rendered_text): the records named as printed, and
    code's tie result in words. No amount is computed here: the printed characters only."""
    r = book.records.get(item["receipt_id"])
    lines = [f"Payment {item['receipt_id']} on {r.date.isoformat() if r else '?'}, printed amount {r.printed if r else '?'}."]
    if item["outcome"] == "match":
        for iid in item["match"]["invoice_ids"]:
            i = book.records.get(iid)
            lines.append(f"Invoice {iid} ({i.invoice_no if i else '?'}), printed amount {i.printed if i else '?'}.")
        for d in item["match"].get("deductions", []):
            x = book.records.get(d["record_id"])
            lines.append(f"Deduction {d['record_id']} named as {d['kind']}, printed amount {x.printed if x else '?'}.")
        lines.append("Code's check: it ties exactly." if result["status"] != "refused"
                     else f"Code's check: refused ({result['reason']}).")
    elif item["outcome"] == "unclear":
        lines.append("Proposed as unclear: a person will choose.")
    else:
        lines.append("Proposed as not a payment for invoices: a person will decide how it is sorted.")
    return " ".join(lines)


def _cited(item: dict) -> list[str]:
    ids = [item["receipt_id"]]
    if item.get("match"):
        ids += item["match"]["invoice_ids"] + [d["record_id"] for d in item["match"].get("deductions", [])]
    for s in (item.get("unclear") or {}).get("candidate_sets", []):
        ids += s["invoice_ids"] + [d["record_id"] for d in s.get("deductions", [])]
    return list(dict.fromkeys(ids))


def _images(conn, job_id: str, book, ids: list[str]) -> list[str]:
    """One picture per cited record: a PDF's page as pdfium renders it, or the record's printed line as the second
    engine reads it (pg.parsers_b.images), on route page_image. Never the first engine's reading."""
    from pg.parsers_b import inventory_b
    from pg.parsers_b.images import page_images, render_block
    from services.orchestrator.reading import source

    files: dict = {}
    out, seen = [], set()
    for rid in ids:
        r = book.records.get(rid)
        if r is None:
            continue
        if r.file_id not in files:
            try:
                uuid.UUID(str(r.file_id))               # a sample job's own ids ("F1") name no stored file
                files[r.file_id] = source(conn, r.file_id)
            except (ValueError, FileNotFoundError):
                files[r.file_id] = None
        src, loc = files[r.file_id], r.locator
        if src is None:
            continue
        if src["format"] == "pdf":
            key = (r.file_id, loc.get("page"))
            if key in seen:
                continue
            seen.add(key)
            page = next((png for where, png in page_images(src["data"], "pdf") if where["page"] == loc.get("page")),
                        None)
            if page is not None:
                out.append(add_slice(conn, job_id=job_id, kind="screenshot", route="page_image", content=page,
                                     locator_range={"file_id": r.file_id, "page": loc.get("page")}))
            continue
        inv = inventory_b(src["data"], src["format"], src["sha256"])
        row = next((x for x in (inv or {}).get("rows", []) if x["line"] == loc.get("line")
                    and all(x.get(k) == loc.get(k) for k in ("sheet", "part") if loc.get(k))), None)
        if row is None:
            continue
        texts = [inv["cells"][c]["printed_text"] if c else "" for c in row["cells"]]
        out.append(add_slice(conn, job_id=job_id, kind="screenshot", route="page_image",
                             content=render_block(row.get("sheet") or row.get("part"), [(row["line"], texts)]),
                             locator_range={"file_id": r.file_id, "lines": [row["line"], row["line"]]}))
    return out


class MatchReviewStep:
    """Sub-step 8a (04 step 8 + spec C7 #29). Its job_steps row is step 8, sub-step 'a'."""
    key = "8a"

    def make_tasks(self, ctx: StepCtx) -> list[dict]:
        jd = _job_dir(ctx)
        if not _has_model(jd):
            return []
        (jd / "step8a" / "finished.json").unlink(missing_ok=True)   # a new try: this round's list is written again
        reason = ctx.conn.execute("SELECT rerun_reason FROM job_steps WHERE id = %s", (ctx.step["id"],)).fetchone()[0]
        acc_file = jd / "step8a" / "accepted_matches.json"
        if reason == "efm_changed" and acc_file.exists():  # new numbers (decision 9): earlier AI proposals are dropped;
            doc = canonical.read(acc_file)                  # a person's decided matches stay, checked again before 10
            canonical.write(acc_file, dict(doc, matches=[e for e in doc["matches"] if e.get("source") == "answer"]))
            from pg.compute.match_answers import record_lists
            record_lists(jd, "8a", ctx.conn, ctx.job["id"])
        size = as_int((ctx.settings or {}).get("match_batch_receipts", settings()["match_batch_receipts"]))
        specs = []
        for n, b in enumerate(build_batches(load_book(jd), batch_size=size, only=_second_round(ctx, jd)), start=1):
            sid = add_slice(ctx.conn, job_id=ctx.job["id"], kind="match_candidates", route="fact_sheet",
                            content=b["content"])
            specs.append({"kind": "match_propose", "role_class": "worker", "input_slice_ids": [sid],
                          "prompt_id": "match_propose", "prompt_version": "v2", "schema_id": "match_proposals",
                          "schema_version": "v1", "model_tier": "judgment", "priority": 100,
                          "independence_group": f"8a/{n}", "route_required": ["fact_sheet"]})
        return specs

    @staticmethod
    def _rebuild(ctx: StepCtx) -> tuple[dict, list[dict]]:
        """Step 8 run again on the job's files, which now hold the accepted list (contract v8 `accepted_matches`)."""
        from pg.efm.step8 import run_step8
        specs: list[dict] = []
        jd = _job_dir(ctx)
        from pg.efm.trust import trusted_inputs
        from services.orchestrator.steps78 import write_coverage_evidence
        write_coverage_evidence(ctx.conn, ctx.job["id"], jd)
        result = run_step8(jd, tester_source=ComputeStep()._source(ctx, specs),
                           trusted=trusted_inputs(ctx.conn, ctx.job["id"]))
        if result.get("efm_version") and result.get("new_version"):   # a version 8a built itself (with matches):
            # never the base of a later round; part 1's version, reused when nothing changed, stays the base
            own = jd / "step8a" / "rebuilt_versions.json"
            done = canonical.read(own) if own.exists() else []
            if result["efm_version"] not in done:
                canonical.write(own, sorted(done + [result["efm_version"]]))
        return result, specs

    @staticmethod
    def _final_ready(ctx: StepCtx) -> bool:
        """The matching is settled (nothing to match, or this round's accepted list is written): the final model is
        built and its compute tester posted (owner, 2026-12-09: the one AI check of the figures, at the end)."""
        return not _tasks(ctx, "match_propose") or (_job_dir(ctx) / "step8a" / "finished.json").exists()

    def followups(self, ctx: StepCtx) -> list[dict]:
        if not _has_model(_job_dir(ctx)):
            return []
        if self._final_ready(ctx) and not _tasks(ctx, "compute_test"):
            return self._rebuild(ctx)[1]                             # the compute tester of the final model
        workers, testers = _tasks(ctx, "match_propose"), _tasks(ctx, "match_test")
        if not workers or testers or any(t["status"] != "submitted" for t in workers):
            return []
        book = load_book(_job_dir(ctx))
        specs = []
        for t in workers:
            got = accepted(ctx.conn, t["id"])
            if got is None:
                return []
            items = got[1]["items"]
            out = check(book, items)
            text = "\n".join(_words(book, it, res) for it, res in zip(items, out["items"]))
            sid = add_slice(ctx.conn, job_id=ctx.job["id"], kind="rendered_text", route="rendered_text", content=text)
            images = _images(ctx.conn, ctx.job["id"], book, [i for it in items for i in _cited(it)])
            specs.append({"kind": "match_test", "role_class": "tester", "input_slice_ids": [sid, *images],
                          "prompt_id": "match_test", "prompt_version": "v1", "schema_id": "test_findings",
                          "schema_version": "v1", "model_tier": "standard", "priority": 100,
                          "differ_session_from": [t["id"]], "route_required": TESTER_ROUTES,
                          "route_forbidden": FORBIDDEN})
        return specs

    def gate(self, ctx: StepCtx) -> GateResult:
        jd = _job_dir(ctx)
        if not _has_model(jd):
            return GateResult.blocked("step 8 has built no model version yet")
        workers, testers = _tasks(ctx, "match_propose"), _tasks(ctx, "match_test")
        if not workers:
            return self._final(ctx, [{"check_id": "nothing_to_match", "pass": True, "evidence_key": "step8",
                                      "note": "every payment was matched by code, or there is none"}])
        if any(t["status"] != "submitted" for t in workers):
            return GateResult.blocked("waiting for the proposed matches")
        if len(testers) != len(workers) or any(t["status"] != "submitted" for t in testers):
            return GateResult.blocked("waiting for the check of the proposed matches")
        findings = []
        for t in testers:
            got = accepted(ctx.conn, t["id"])
            findings += [f for f in (got[1]["findings"] if got else []) if f["severity"] == "blocking"]
        items = []
        for t in workers:
            got = accepted(ctx.conn, t["id"])
            items += got[1]["items"] if got else []
        book = load_book(jd)
        whole = check(book, items)
        checks = [
            {"check_id": "proposals_tie", "pass": True, "evidence_key": "match_proposals",
             "note": "every submission was accepted by code's tie check"},
            {"check_id": "tester_no_blocking_finding", "pass": not findings, "evidence_key": "match_test",
             "note": f"{len(findings)} blocking finding(s)" if findings else "the checks found nothing blocking"},
            {"check_id": "accepted_list_consistent", "pass": whole["passed"], "evidence_key": "match_check",
             "note": "the whole list ties together" if whole["passed"] else
             "; ".join(f"{r['receipt_id']}: {r['reason']}" for r in whole["refused"])}]
        if not all(c["pass"] for c in checks):
            return GateResult.failed(checks)
        items_sha = canonical.digest(items)
        done = jd / "step8a" / "finished.json"
        if not done.exists() or canonical.read(done)["items_sha256"] != items_sha:
            self._finish(ctx, jd, book, items, whole)
            canonical.write(done, {"items_sha256": items_sha, "accepted": len(whole["accepted"])})
        checks.append({"check_id": "accepted_list_written", "pass": True,
                       "evidence_key": "step8a/accepted_matches.json",
                       "note": f"{len(whole['accepted'])} match(es) accepted"})
        return self._final(ctx, checks)

    def _final(self, ctx: StepCtx, checks: list[dict]) -> GateResult:
        """The end of "Compute": the final model (with the accepted list, or part 1's version when nothing changed;
        a re-run on identical inputs reuses its version), the one compute tester, the required figures, recorded."""
        from services.orchestrator.steps78 import required_hold
        result, _ = self._rebuild(ctx)
        if result["status"] == "waiting_ai":
            return GateResult.blocked("waiting for the AI check of the headline figures")
        final = [dict(c, check_id=f"final_{c['check_id']}") for c in _checks(result, "step8/gate.json")]
        if result["status"] != "passed":
            return GateResult.failed(checks + final)
        state, note, _ = required_hold(ctx.conn, ctx.job, _job_dir(ctx), result)
        if state == "waiting":
            return GateResult.waiting_person(note)
        if state == "send_back":
            return GateResult.failed(checks + final + [
                {"check_id": "required_figures", "pass": False, "evidence_key": "step8/efm", "note": note}])
        efm_id = ComputeStep._record(ctx, result)
        return GateResult.passed(checks + final + [
            {"check_id": "model_recorded", "pass": True, "evidence_key": f"efm_versions/{efm_id}",
             "note": f"model version {result['efm_version']} is the job's model"},
            {"check_id": "required_figures", "pass": True, "evidence_key": "step8/signoff_items.json", "note": note}])

    @staticmethod
    def _finish(ctx: StepCtx, jd, book, items: list[dict], whole: dict) -> None:
        """The accepted list, the proposals' statuses and the questions (spec §3.3 'on pass', §6, §7.1)."""
        from pg.compute import match_db
        from pg.compute.match_questions import build_questions
        efm_sha = json.loads((_base(jd) / "efm.json").read_text(encoding="utf-8"))["efm_sha256"]
        # earlier rounds' entries and a person's answers stay; this round's payments are written again
        served = {it["receipt_id"] for it in items}
        acc_file = jd / "step8a" / "accepted_matches.json"
        kept = [e for e in (canonical.read(acc_file)["matches"] if acc_file.exists() else [])
                if e["receipt_id"] not in served]
        accepted_list = {"list_version": "1", "job_id": ctx.job["id"], "based_on_efm": efm_sha,
                         "matches": sorted(kept + whole["accepted"], key=lambda e: e["receipt_id"])}
        canonical.write(acc_file, accepted_list)
        from pg.compute.match_answers import record_lists
        record_lists(jd, "8a", ctx.conn, ctx.job["id"])
        match_db.mark_tested(ctx.conn, ctx.job["id"], [e["receipt_id"] for e in whole["accepted"]])
        qs = build_questions(jd, book, whole, items, accepted=whole["accepted"])
        task_of = {}
        for t in _tasks(ctx, "match_propose"):
            got = accepted(ctx.conn, t["id"])
            task_of |= {it["receipt_id"]: t["id"] for it in (got[1]["items"] if got else [])}
        match_db.record_questions(ctx.conn, ctx.job["id"], qs["questions"], task_of)
        canonical.write(jd / "step8a" / "resort_requests.json", qs["resorts"])
