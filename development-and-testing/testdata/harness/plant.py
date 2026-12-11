#!/usr/bin/env python3
"""plant.py -- build "submissions" with planted errors for the tester-agent experiment.

Usage:
    plant.py <truth_dir> --submissions <dir> --answers <dir> [--seed 7] [--controls 2]

For every extractable truth doc (status "extracted"):
  * --controls docs (chosen by seed) get ZERO errors (false-alarm controls);
  * every other doc gets 3-5 planted errors on distinct records, mixing kinds code usually catches
    (M3 digit transposition, M4 sign flip, M10 decimal slip, M8 control change) with kinds code
    usually cannot see (M5 swap, M6 date shift, M9 cents moved, M11 text change, M7 wrong account/group).
    No records are added or removed, so record indices in the submission equal truth indices.
Writes
    <submissions>/<doc>.submission.json   what the tester sees: doc, status, doc_type, records, controls,
                                          flags (the reader's flags). NO date_issue, NO expected_flags.
    <answers>/<doc>.answers.json          planted errors: indices, field, before/after, keys, and whether
                                          the code layers (checks L1+L2 + crosscheck L3) catch it alone.
    <answers>/_manifest.json              seed, control docs, counts.
Safety: answers may not be written under a public 'stress' folder; submissions may not be written
under 'stress_private' or 'stress'.
"""
import argparse
import copy
import os
import random
import sys
from collections import OrderedDict

from common import load_dir, dump_json, strip_truth_fields, agree_key, iter_control_leaves, TRUTH_ONLY_RECORD_FIELDS
from mutations import OPS, DESCR
from mutate import baseline, detect

CAUGHT_KINDS = ["M3", "M4", "M10", "M8"]
HIDDEN_KINDS = ["M5", "M6", "M9", "M11", "M7"]


def _parts(p):
    return os.path.abspath(p).split(os.sep)


def _set_control(doc, path, value):
    for p, parent, k, _ in iter_control_leaves(doc["controls"]):
        if p == path:
            parent[k] = value
            return True
    return False


def _get_control(doc, path):
    for p, _, _, v in iter_control_leaves(doc["controls"]):
        if p == path:
            return v
    return None


def plant_doc(name, truth_doc, truth, base, base_x, rng, n_errors):
    """Plant n_errors on distinct records. Slots are labelled 'caught' or 'hidden' (at least one caught,
    two hidden); for each slot we draw kinds of that class until a draw whose single-error effect on the
    truth really is caught / really is invisible to the code layers L1-L3 (fallback: last applicable draw,
    labelled with its actual outcome)."""
    sub = copy.deepcopy(truth_doc)
    used, errors = set(), []
    classes = ["caught", "hidden", "hidden"]
    while len(classes) < n_errors:
        classes.append(rng.choice(["caught", "hidden"]))
    rng.shuffle(classes)
    dt = truth_doc["doc_type"]
    for cls in classes:
        chosen = None
        kinds = list(CAUGHT_KINDS if cls == "caught" else HIDDEN_KINDS)
        rng.shuffle(kinds)
        # prefer kinds not yet planted in this doc; the text-only change (M11) is the last resort
        kinds.sort(key=lambda k: (k in [e["mutation"] for e in errors], k == "M11"))
        for m in [k for k in kinds for _ in range(8)]:
            if chosen is not None and chosen[3] == (cls == "caught"):
                break
            trial = copy.deepcopy(truth_doc)
            info = OPS[m](trial, rng, avoid=used)
            if info is None or (info.get("control") and any(e.get("control") == info["control"] for e in errors)):
                continue
            hit, fired = detect(truth, name, trial, base, base_x)
            cand = (m, info, trial, bool(hit["L3"]), [f for f in fired if not f.startswith("agree:")])
            if chosen is None or cand[3] == (cls == "caught"):
                chosen = cand
        if chosen is None:
            continue
        m, info, trial, caught, fired = chosen
        for i in info.get("indices") or []:
            sub["records"][i] = copy.deepcopy(trial["records"][i])
        if info.get("control"):
            _set_control(sub, info["control"], info["after"])
        used.update(info.get("indices") or [])
        e = dict(info, mutation=m, description=DESCR[m], intended=cls, caught_by_code=caught, code_checks_fired=fired)
        e["record_indices"] = e.pop("indices", [])
        errors.append(e)
    for k, e in enumerate(errors, 1):
        e["id"] = "E%d" % k
        e["record_keys_submission"] = [list(agree_key(dt, sub["records"][i])) for i in e["record_indices"]]
        e["record_keys_truth"] = [list(agree_key(dt, truth_doc["records"][i])) for i in e["record_indices"]]
    hit, fired = detect(truth, name, sub, base, base_x)
    order = ["id", "mutation", "description", "record_indices", "field", "control", "before", "after", "x_cents",
             "intended", "caught_by_code", "code_checks_fired", "record_keys_submission", "record_keys_truth"]
    errors = [OrderedDict((k, e[k]) for k in order if k in e) for e in errors]
    return sub, errors, {"caught_by_code_combined": bool(hit["L3"]),
                         "code_checks_fired_combined": [f for f in fired if not f.startswith("agree:")]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("truth_dir")
    ap.add_argument("--submissions", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--seed", default="7")
    ap.add_argument("--controls", type=int, default=2)
    ap.add_argument("--selftest-allow-paths", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if not a.selftest_allow_paths:
        if "stress" in _parts(a.answers):
            sys.exit("refusing: answers must not be written under the public 'stress' folder")
        if "stress_private" in _parts(a.submissions) or "stress" in _parts(a.submissions):
            sys.exit("refusing: submissions must not be written under stress/ or stress_private/")
    truth = load_dir(a.truth_dir)
    base, base_x, _ = baseline(truth)
    if any(base.values()) or base_x:
        print("WARNING: truth fails some checks; caught_by_code is computed relative to that baseline:",
              {k: sorted(v) for k, v in base.items() if v}, sorted(base_x), file=sys.stderr)
    names = [n for n, d in truth.items() if d.get("status") == "extracted"]
    rng = random.Random("plant|%s" % a.seed)
    controls = sorted(rng.sample(names, min(a.controls, len(names))))
    manifest = OrderedDict(seed=a.seed, control_docs=controls, docs=OrderedDict())
    for name in names:
        t = truth[name]
        drng = random.Random("plant|%s|%s" % (a.seed, name))
        if name in controls:
            sub, errors, comb = copy.deepcopy(t), [], {"caught_by_code_combined": False, "code_checks_fired_combined": []}
        else:
            sub, errors, comb = plant_doc(name, t, truth, base, base_x, drng, drng.randint(3, 5))
        clean = strip_truth_fields(sub)
        assert "expected_flags" not in clean and not any(f in r for r in clean["records"] for f in TRUTH_ONLY_RECORD_FIELDS)
        fn = name + ".submission.json"
        dump_json(clean, os.path.join(a.submissions, fn))
        ans = OrderedDict(doc=name, doc_type=t["doc_type"], submission_file=fn, control_doc=name in controls,
                          n_errors=len(errors), errors=errors, **comb)
        dump_json(ans, os.path.join(a.answers, name + ".answers.json"))
        manifest["docs"][name] = {"control_doc": name in controls, "n_errors": len(errors),
                                  "kinds": [e["mutation"] for e in errors],
                                  "caught_by_code": [e["caught_by_code"] for e in errors]}
        print("%-45s %s" % (name, "CONTROL (0 errors)" if name in controls else
                            ", ".join("%s%s" % (e["mutation"], "" if e["caught_by_code"] else "(hidden)") for e in errors)))
    dump_json(manifest, os.path.join(a.answers, "_manifest.json"))


if __name__ == "__main__":
    main()
