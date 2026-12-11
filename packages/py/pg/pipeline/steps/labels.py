"""Step 7: label every bank line (04 §3 step 7; code in pg.labels.step7).

Every name that receives or pays money gets a category from three separate AI votes (unanimous, or a person
decides), checked by a separate AI tester; code then checks that the categories add up to money in and money out
(X-01, X-02) and that warning words became questions (X-17). Here the votes, the tester and the person are the
sample's recorded answers (pg.pipeline.standins); without them the step waits for AI sessions.
"""

from __future__ import annotations

import json
import shutil
from decimal import Decimal

from pg.core.registry import as_int, settings
from pg.labels.memory import LabelMemory, dev_keys, seed
from pg.labels.names import normalise
from pg.labels.registry import load_labels
from pg.labels.step7 import run_step7_with_retries
from pg.labels.tasks import ReplayProvider
from pg.pipeline import standins
from pg.pipeline.result import BLOCKED, FAILED, PASSED, WAITING_PERSON, StepResult
from pg.pipeline.runs import Run
from pg.pipeline.steps.common import count, money, read_json, rel

KEY, NUMBER, NAME = "labels", "7", "Label transactions"
CHECK_TEXT = {
    "data_locked": "The locked numbers have not changed since they were locked.",
    "every_line_labelled": "Every bank line has a category.",
    "names_above_threshold_labelled": "Every name with a large share of the money has a confirmed category.",
    "x01_categories_equal_money_out": "Money out, added up by category, equals the total money out.",
    "x02_split_equals_money_in_and_out": "The categories split money in and money out exactly.",
    "x17_hits_turned_into_questions": "Every warning word became a question for a person.",
    "other_within_share": "Money left in 'other' stays under the allowed share.",
    "vote_submissions_accepted": "The three AI votes were complete and valid.",
    "person_vote_submissions_accepted": "The 'is this payee a person?' votes were complete and valid.",
    "tester_accepted": "The separate AI check was complete and valid.",
    "tester_found_no_wrong_label": "The separate AI check found no wrong category.",
    "queue_settled": "Every question is answered or timed out to the careful option.",
}
STATUS = {"passed": PASSED, "waiting_person": WAITING_PERSON}


def _memory(run: Run) -> LabelMemory:
    """The client's label memory for this run only, seeded with the sample's confirmed labels when it has them."""
    job = run.job
    client_key, platform_key = dev_keys(run.dir / "dev_keys.json", job["client_id"], is_synthetic=job["is_synthetic"])
    mem_dir = run.dir / "label_memory"
    if mem_dir.exists():
        shutil.rmtree(mem_dir)
    mem = LabelMemory(mem_dir / "clients" / f"{job['client_code']}.json", mem_dir / "platform.json", job["client_id"],
                      client_key, platform_key, as_int(settings()["labels"]["memory_min_clients"]))
    seed_file = run.sample_dir / "label_memory_seed.json" if run.sample_dir else None
    if seed_file and seed_file.is_file():
        reg = load_labels()
        seed(mem, seed_file, lambda n: normalise(n, reg))
    mem.save()
    return mem


def run(run: Run) -> StepResult:
    res = StepResult(KEY, NUMBER, NAME)
    replay = standins.replay_dir(run.sample_dir)
    if replay is None:
        res.status, res.summary = BLOCKED, standins.NO_AI
        res.problems.append(standins.NO_AI)
        return res
    recorded = read_json(replay / "label_answers.json")
    answers = [dict(a, by=recorded["decided_by"]) for a in recorded["answers"]]
    jd = run.job_dir
    result = run_step7_with_retries(jd, job=run.job, facts=read_json(jd / "facts.json"), memory=_memory(run),
                                    provider=ReplayProvider(replay), answers=answers, timeout_elapsed=True)
    res.stand_ins += [standins.STEP7_VOTES, standins.STEP7_PERSON]
    for check_id, ok in (result.get("checks") or {}).items():
        res.check(check_id, bool(ok), CHECK_TEXT.get(check_id, check_id.replace("_", " ")))
    res.status = STATUS.get(result["status"], FAILED)
    res.problems += [str(p) for p in result.get("problems", [])]
    out = jd / "step7"
    _show(run, res, out)
    res.summary = {PASSED: "Every bank line has a category, and the categories add up to money in and money out.",
                   WAITING_PERSON: "Waiting for a person: some questions need an answer."}.get(
        res.status, "Labelling stopped: " + "; ".join(res.problems[:3]))
    return res


def _show(run: Run, res: StepResult, out) -> None:
    currency, reg = run.client["currency"], load_labels()
    if (out / "evidence.json").exists():
        ev = read_json(out / "evidence.json")
        for side, title in (("in_by_category", "Money in by category"), ("out_by_category", "Money out by category")):
            rows = sorted(ev.get(side, {}).items(), key=lambda kv: -Decimal(kv[1]))
            res.table(title, ["Category", "Means", "Amount"],
                      [[k, reg.categories[k].label if k in reg.categories else "", money(v, currency)] for k, v in rows])
        res.fact("Money in", money(ev.get("money_in"), currency))
        res.fact("Money out", money(ev.get("money_out"), currency))
        res.file("Evidence (totals by category, warning-word hits)", rel(run, out / "evidence.json"))
    if (out / "names.json").exists():
        names = read_json(out / "names.json")
        res.fact("Names that receive or pay money", count(len(names)))
        res.file("Names and their votes", rel(run, out / "names.json"))
    if (out / "labels.json").exists():
        res.file("Category of every bank line", rel(run, out / "labels.json"))
    if (out / "questions.json").exists():
        qs = read_json(out / "questions.json")
        res.table("Questions for a person", ["Question", "Kind", "Holds the step", "Answer"],
                  [[q["question_id"], q.get("check") or q.get("origin") or "label", "yes" if q.get("blocks_gate") else "no",
                    json.dumps(q.get("answer"))[:120] if q.get("answer") else "none yet"] for q in qs])
        res.file("Questions", rel(run, out / "questions.json"))
    if (out / "attempts.json").exists():
        res.fact("Tries", count(len(read_json(out / "attempts.json"))))
    if (out / "gate.json").exists():
        res.file("Gate G7", rel(run, out / "gate.json"))
