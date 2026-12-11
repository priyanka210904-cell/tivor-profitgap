#!/usr/bin/env python3
"""score_findings.py -- score tester-agent findings against plant.py answers.

Usage:
    score_findings.py <findings_dir> --answers <answers_dir> [--out score.json] [--quiet]

Findings format (one file per reviewed submission, <doc>.findings.json; a bare list is also accepted):
    {"doc": "<doc name>",
     "findings": [
        {"record_index": 12,                     # 0-based index into submission "records" (or "record_indices": [..])
         "key": {"date": "2023-12-18", "amount_cents": 12345},   # optional: field values identifying the record
         "control": "group_totals.fees",          # optional: control path for control-value findings
         "field": "amount_cents", "note": "free text"}]}
A finding matches a planted error when
    * any of its record indices is one of the error's record_indices, or
    * every field in its "key" equals the same field of an error record (as submitted or as in truth), or
    * its "control" path equals the error's control path (prefix match either way).
Reported per doc and overall: errors found / planted (split into caught-by-code vs hidden-from-code),
false positives (findings matching no planted error), and false alarms on the zero-error control docs.
Docs with an answers file but no findings file count as "no findings".
"""
import argparse
import json
import os
import sys
from collections import OrderedDict

from common import dump_json, norm_num, norm_text


def _load_answers(d):
    out = OrderedDict()
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".answers.json"):
            with open(os.path.join(d, fn)) as f:
                a = json.load(f)
            out[a["doc"]] = a
    return out


def _load_findings(d):
    out = {}
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".json") or fn.startswith("_"):
            continue
        with open(os.path.join(d, fn)) as f:
            x = json.load(f)
        if isinstance(x, list):
            doc = fn
            for suf in (".findings.json", ".json"):
                if doc.endswith(suf):
                    doc = doc[: -len(suf)]
                    break
            out[doc] = x
        elif isinstance(x, dict):
            doc = x.get("doc") or fn.replace(".findings.json", "")
            out[doc] = x.get("findings") or []
    return out


def _norm(v):
    if isinstance(v, str):
        return norm_num(v) if v.strip().replace(".", "").replace("-", "").isdigit() else norm_text(v)
    return v


def _indices(f):
    idx = []
    if isinstance(f.get("record_index"), int):
        idx.append(f["record_index"])
    idx += [i for i in f.get("record_indices") or [] if isinstance(i, int)]
    return set(idx)


def _key_match(fkey, error, submission_records, truth_keys):
    if not isinstance(fkey, dict) or not fkey:
        return False
    for i in error.get("record_indices") or []:
        rec = submission_records[i] if submission_records and i < len(submission_records) else None
        if rec is not None and all(_norm(rec.get(k)) == _norm(v) for k, v in fkey.items()):
            return True
    # truth version of the record: compare against before-values where the planted field changed
    for i in error.get("record_indices") or []:
        tr = truth_keys.get(i)
        if tr is None:
            continue
        rec = dict(submission_records[i]) if submission_records and i < len(submission_records) else {}
        rec.update(tr)  # submission record with the planted field restored to its truth value
        if all(_norm(rec.get(k)) == _norm(v) for k, v in fkey.items()):
            return True
    return False


def _truth_records(error):
    """Reconstruct the touched truth records' planted fields (before values) for key matching."""
    out = {}
    fld = error.get("field")
    before = error.get("before")
    idx = error.get("record_indices") or []
    if fld and isinstance(fld, list) and fld[1] is None:
        vals = before if isinstance(before, list) and len(before) == len(idx) and len(idx) > 1 else [before] * len(idx)
        for i, v in zip(idx, vals):
            out[i] = {fld[0]: v}
    return out


def matches(f, error, sub_records):
    if _indices(f) & set(error.get("record_indices") or []):
        return True
    c = f.get("control")
    if c and error.get("control") and (c == error["control"] or error["control"].startswith(c) or c.startswith(error["control"])):
        return True
    return _key_match(f.get("key"), error, sub_records, _truth_records(error))


def score(findings, answers, submissions_dir=None):
    res = OrderedDict()
    tot = OrderedDict(planted=0, found=0, planted_caught_by_code=0, found_caught_by_code=0,
                      planted_hidden=0, found_hidden=0, false_positives=0, control_false_alarms=0)
    for doc, ans in answers.items():
        fs = findings.get(doc, [])
        sub_records = None
        if submissions_dir:
            p = os.path.join(submissions_dir, ans.get("submission_file", doc + ".submission.json"))
            if os.path.exists(p):
                with open(p) as fh:
                    sub_records = json.load(fh).get("records")
        found, fp = [], []
        for j, f in enumerate(fs):
            hit = [e["id"] for e in ans["errors"] if matches(f, e, sub_records)]
            if hit:
                found += hit
            else:
                fp.append(j)
        found_ids = sorted(set(found))
        per = OrderedDict(control_doc=ans["control_doc"], n_planted=len(ans["errors"]), n_findings=len(fs),
                          found=found_ids, missed=[e["id"] for e in ans["errors"] if e["id"] not in found_ids],
                          false_positive_findings=fp)
        per["missed_detail"] = [{"id": e["id"], "mutation": e["mutation"], "caught_by_code": e["caught_by_code"],
                                 "record_indices": e.get("record_indices"), "control": e.get("control")}
                                for e in ans["errors"] if e["id"] not in found_ids]
        res[doc] = per
        for e in ans["errors"]:
            tot["planted"] += 1
            f_ = e["id"] in found_ids
            tot["found"] += f_
            if e["caught_by_code"]:
                tot["planted_caught_by_code"] += 1
                tot["found_caught_by_code"] += f_
            else:
                tot["planted_hidden"] += 1
                tot["found_hidden"] += f_
        tot["false_positives"] += len(fp)
        if ans["control_doc"]:
            tot["control_false_alarms"] += len(fs)
    tot["recall"] = tot["found"] / tot["planted"] if tot["planted"] else None
    tot["recall_caught_by_code"] = tot["found_caught_by_code"] / tot["planted_caught_by_code"] if tot["planted_caught_by_code"] else None
    tot["recall_hidden_from_code"] = tot["found_hidden"] / tot["planted_hidden"] if tot["planted_hidden"] else None
    return OrderedDict(docs=res, totals=tot, findings_without_answers=sorted(set(findings) - set(answers)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("findings_dir")
    ap.add_argument("--answers", required=True)
    ap.add_argument("--submissions", help="submission dir (enables key matching against submitted records)")
    ap.add_argument("--out")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    out = score(_load_findings(a.findings_dir), _load_answers(a.answers), a.submissions)
    if a.out:
        dump_json(out, a.out)
    if not a.quiet:
        print("%-45s %-7s %7s %8s %6s %6s" % ("DOC", "control", "planted", "findings", "found", "FP"))
        for d, r in out["docs"].items():
            print("%-45s %-7s %7d %8d %6d %6d" % (d, "yes" if r["control_doc"] else "", r["n_planted"], r["n_findings"],
                                                 len(r["found"]), len(r["false_positive_findings"])))
            for m in r["missed_detail"]:
                print("      missed %s %s caught_by_code=%s idx=%s %s" % (m["id"], m["mutation"], m["caught_by_code"],
                                                                        m["record_indices"], m["control"] or ""))
        print("TOTALS:", json.dumps(out["totals"]))
        if out["findings_without_answers"]:
            print("findings for unknown docs:", out["findings_without_answers"])


if __name__ == "__main__":
    main()
