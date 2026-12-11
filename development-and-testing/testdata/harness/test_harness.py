#!/usr/bin/env python3
"""test_harness.py -- self-test of every harness script against fixtures/ (rebuilds them first).

    test_harness.py            exits non-zero on any failure

Covers: checks.py (good set proves; every broken case fires exactly/at least the expected checks),
crosscheck.py, agree.py, score.py (truth vs itself = 100%; degraded extraction scores lower and
expected-flag / date_issue matching works), mutate.py (baseline clean, L1<=L2<=L3<=L4, M11 invisible
to code but seen by agreement), plant.py + score_findings.py (in a throwaway dir), and the CLIs.
"""
import copy
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import make_fixtures  # noqa: E402
from common import load_dir, strip_truth_fields  # noqa: E402
from checks import check_doc, run_dir  # noqa: E402
from crosscheck import crosscheck  # noqa: E402
from agree import agree_dirs, agree_doc  # noqa: E402
from score import score_dirs  # noqa: E402
import mutate  # noqa: E402
import score_findings  # noqa: E402

FX = os.path.join(HERE, "fixtures")
FAILS = []


def ok(cond, msg):
    print(("  ok    " if cond else "  FAIL  ") + msg)
    if not cond:
        FAILS.append(msg)


def test_checks_and_crosscheck():
    print("checks / crosscheck on good fixtures")
    res = run_dir(os.path.join(FX, "good"))
    for n, r in res.items():
        want = {"fx_sales_register.xlsx": "FLAGGED", "fx_scan.pdf": "CANNOT_EXTRACT"}.get(n, "PROVED")
        ok(r["verdict"] == want, "%s verdict %s (want %s)" % (n, r["verdict"], want))
    xc = crosscheck(load_dir(os.path.join(FX, "good")))
    ok(len(xc) == 8 and all(v["pass"] for v in xc.values()), "all 8 cross-checks pass on good fixtures")

    print("broken cases")
    bdir = os.path.join(FX, "broken")
    for case in sorted(os.listdir(bdir)):
        d = os.path.join(bdir, case)
        exp = json.load(open(os.path.join(d, "_expect.json")))
        docs = load_dir(d)
        r = check_doc(docs[exp["doc"]])
        failed = set(r.get("failed") or [k for k, v in r["checks"].items() if not v["pass"]])
        xfail = {k for k, v in crosscheck(docs).items() if not v["pass"]}
        want, wantx = set(exp["checks"]), set(exp["crosscheck"])
        good = want <= failed and wantx <= xfail
        if exp["exact"]:
            good = good and failed == want and xfail == wantx
        other_docs_bad = [n for n, dd in docs.items() if n != exp["doc"] and check_doc(dd)["verdict"] == "FAILED"]
        good = good and not other_docs_bad
        ok(good, "%-24s fired %s%s (want %s%s%s)" % (case, sorted(failed), " x" + str(sorted(xfail)) if xfail else "",
                                                     sorted(want), " x" + str(sorted(wantx)) if wantx else "",
                                                     ", exact" if exp["exact"] else ""))
        if exp["checks"] and r["verdict"] != "FAILED":
            ok(False, "%s verdict should be FAILED, got %s" % (case, r["verdict"]))


def test_agree():
    print("agree")
    g = load_dir(os.path.join(FX, "good"))
    res = agree_dirs(g, copy.deepcopy(g))
    ok(all(r["agree"] for r in res.values()), "good vs good agrees on all docs")
    b = load_dir(os.path.join(FX, "broken", "bank_group_move"))
    r = agree_doc(b["fx_bank_sectioned.pdf"], g["fx_bank_sectioned.pdf"])
    ok(not r["agree"] and r["field_diffs"] and r["field_diffs"][0]["field"] == "group", "group move seen as field diff")
    b = load_dir(os.path.join(FX, "broken", "x_sales_swap"))
    r = agree_doc(b["fx_sales_register.xlsx"], g["fx_sales_register.xlsx"])
    ok(len(r["only_a"]) == 2 and len(r["only_b"]) == 2, "sales swap -> 2 only_A + 2 only_B")
    b = load_dir(os.path.join(FX, "broken", "card_new_balance"))
    r = agree_doc(b["fx_card.pdf"], g["fx_card.pdf"])
    ok(r["control_diffs"] and r["control_diffs"][0]["path"] == "new_balance_cents", "control diff path reported")


def test_score():
    print("score")
    g = load_dir(os.path.join(FX, "good"))
    res, extra = score_dirs({n: strip_truth_fields(d) for n, d in g.items()}, g)
    perfect = all(r["recall"] == 1 and r["precision"] == 1 and r["control_accuracy"] == 1 and r["status_match"]
                  for r in res.values())
    ok(perfect and not extra, "truth (stripped) vs truth scores 100% everywhere")
    ok(all(e["raised"] for r in res.values() for e in r["expected_flags"]), "all expected flags matched from perfect flags")
    sr = res["fx_sales_register.xlsx"]
    ok(sr["date_issue_flagged"] == 1 and sr["date_accuracy"] == 1, "sales date_issue flagged, date accuracy 1.0")
    # degraded extraction
    e = {n: strip_truth_fields(d) for n, d in copy.deepcopy(g).items()}
    e["fx_bank_sectioned.pdf"]["records"].pop(0)
    e["fx_sales_register.xlsx"]["flags"] = []
    e["fx_sales_register.xlsx"]["records"][0]["date"] = "2023-01-09"
    e["fx_card.pdf"]["controls"]["new_balance_cents"] += 1
    e["fx_scan.pdf"]["status"] = "extracted"
    res, _ = score_dirs(e, g)
    ok(abs(res["fx_bank_sectioned.pdf"]["recall"] - 7 / 8) < 1e-9, "dropped record -> recall 7/8")
    s = res["fx_sales_register.xlsx"]
    ok(s["date_issue_flagged"] == 0 and not any(x["raised"] for x in s["expected_flags"]) and s["date_accuracy"] < 1,
       "sales without flags: date_issue unflagged, expected flags missing, date accuracy < 1")
    ok(res["fx_card.pdf"]["control_accuracy"] < 1, "card control error lowers control accuracy")
    ok(not res["fx_scan.pdf"]["status_match"], "scan declared extracted -> status mismatch")


def test_mutate():
    print("mutate (n=12 on fixtures)")
    out = mutate.run(load_dir(os.path.join(FX, "good")), 12, "selftest")
    ok(not out["baseline_failures"] and not out["baseline_crosscheck_failures"], "fixtures baseline clean")
    mono = all(dd["mutations"][m]["L1"] <= dd["mutations"][m]["L2"] <= dd["mutations"][m]["L3"] <= dd["mutations"][m]["L4"]
               for dd in out["docs"].values() for m in dd["mutations"] if dd["mutations"][m]["applied"])
    ok(mono, "layers are cumulative (L1<=L2<=L3<=L4)")
    agg = out["aggregate"]
    ok("M11" in out["invisible_to_all_code_layers"] and agg["M11"]["L4"] == 1, "M11 invisible to code, caught by agreement")
    ok(agg["M8"]["L2"] == 1 and agg["M10"]["L1"] > 0.9 and agg["M1"]["L4"] == 1,
       "M8 always caught by L2 (daily-balance controls need the chain); M10 mostly L1; M1 by L4")
    ok(out["docs"]["fx_sales_register.xlsx"]["mutations"]["M7"]["applied"] == 0, "M7 n/a for sales register")
    ok(all(dd["mutations"][m]["applied"] == 12 for dd in out["docs"].values() for m in ("M1", "M3", "M8", "M10")),
       "requested number of mutations applied")
    with open(os.devnull, "w") as f:
        mutate.print_report(out, file=f)


def test_plant_and_findings():
    print("plant + score_findings (throwaway dir)")
    tmp = os.path.join(HERE, "_selftest_tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    sub, ans = os.path.join(tmp, "subs"), os.path.join(tmp, "answers")
    r = subprocess.run([sys.executable, os.path.join(HERE, "plant.py"), os.path.join(FX, "good"), "--submissions", sub,
                        "--answers", ans, "--seed", "3", "--selftest-allow-paths"], capture_output=True, text=True)
    ok(r.returncode == 0, "plant.py runs" + ("" if r.returncode == 0 else ": " + r.stderr[-500:]))
    r2 = subprocess.run([sys.executable, os.path.join(HERE, "plant.py"), os.path.join(FX, "good"), "--submissions", sub,
                         "--answers", ans], capture_output=True, text=True)
    ok(r2.returncode != 0 and "refusing" in r2.stderr + r2.stdout, "plant.py refuses submissions under stress_private")
    man = json.load(open(os.path.join(ans, "_manifest.json")))
    ok(len(man["control_docs"]) == 2 and all(man["docs"][c]["n_errors"] == 0 for c in man["control_docs"]),
       "2 zero-error control docs")
    others = [n for n, v in man["docs"].items() if not v["control_doc"]]
    ok(all(3 <= man["docs"][n]["n_errors"] <= 5 for n in others), "3-5 errors on every other doc")
    kinds_ok = all(any(k in ("M5", "M6", "M9", "M11", "M7") for k in man["docs"][n]["kinds"]) and
                   any(k in ("M3", "M4", "M10", "M8") for k in man["docs"][n]["kinds"]) for n in others)
    ok(kinds_ok, "every planted doc mixes caught and hidden kinds")
    leak = False
    for fn in os.listdir(sub):
        txt = open(os.path.join(sub, fn)).read()
        leak |= "date_issue" in txt or "expected_flags" in txt
    ok(not leak, "submissions contain no truth-only fields")
    hid = [e for n in others for e in json.load(open(os.path.join(ans, n + ".answers.json")))["errors"] if not e["caught_by_code"]]
    ok(any(e["mutation"] == "M11" for e in hid) or len(hid) > 0, "some planted errors are hidden from code")
    # synthetic tester: finds every caught-by-code error by index, misses hidden ones, adds 1 false alarm on a control
    fdir = os.path.join(tmp, "findings")
    os.makedirs(fdir)
    n_caught = 0
    for n in man["docs"]:
        a = json.load(open(os.path.join(ans, n + ".answers.json")))
        fs = []
        for e in a["errors"]:
            if e["caught_by_code"]:
                n_caught += 1
                fs.append({"control": e["control"]} if e.get("control") else {"record_index": e["record_indices"][0]})
        if a["control_doc"]:
            fs.append({"record_index": 0, "note": "looks odd"})
        json.dump({"doc": n, "findings": fs}, open(os.path.join(fdir, n + ".findings.json"), "w"))
    out = score_findings.score(score_findings._load_findings(fdir), score_findings._load_answers(ans), sub)
    t = out["totals"]
    ok(t["found_caught_by_code"] == t["planted_caught_by_code"] == n_caught and t["found_hidden"] == 0,
       "findings scorer: caught %d/%d, hidden %d/%d" % (t["found_caught_by_code"], t["planted_caught_by_code"],
                                                         t["found_hidden"], t["planted_hidden"]))
    ok(t["control_false_alarms"] == 2 and t["false_positives"] == 2, "control false alarms counted")
    # key-based finding on a hidden error
    for n in others:
        a = json.load(open(os.path.join(ans, n + ".answers.json")))
        e = next((e for e in a["errors"] if e["record_indices"]), None)
        if e:
            rec = json.load(open(os.path.join(sub, n + ".submission.json")))["records"][e["record_indices"][0]]
            key = {k: rec[k] for k in ("date", "amount_cents", "invoice_no", "account", "label") if k in rec}
            m = score_findings.matches({"key": key}, e, json.load(open(os.path.join(sub, n + ".submission.json")))["records"])
            ok(m, "key-based finding matches planted error %s in %s" % (e["id"], n))
            break
    shutil.rmtree(tmp, ignore_errors=True)


def test_clis():
    print("CLIs")
    py = sys.executable
    g = os.path.join(FX, "good")
    tmp = os.path.join(HERE, "_selftest_tmp")
    os.makedirs(tmp, exist_ok=True)
    for args, want in [
        (["checks.py", g, "--out", os.path.join(tmp, "c.json")], 0),
        (["checks.py", os.path.join(FX, "broken", "bank_closing"), "--quiet"], 1),
        (["crosscheck.py", g], 0),
        (["crosscheck.py", os.path.join(FX, "broken", "x_tb_swap"), "--quiet"], 1),
        (["agree.py", g, g], 0),
        (["agree.py", g, os.path.join(FX, "broken", "x_sales_swap"), "--quiet"], 1),
        (["score.py", g, g, "--out", os.path.join(tmp, "s.json")], 0),
        (["mutate.py", g, "--n", "3", "--out", os.path.join(tmp, "m.json")], 0),
    ]:
        r = subprocess.run([py, os.path.join(HERE, args[0])] + args[1:], capture_output=True, text=True)
        ok(r.returncode == want, "%s exit %d (want %d)%s" % (" ".join(args[:1] + [os.path.basename(x) for x in args[1:2]]),
                                                         r.returncode, want, "" if r.returncode == want else r.stderr[-400:]))
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    subprocess.run([sys.executable, os.path.join(HERE, "make_fixtures.py")], check=True)
    test_checks_and_crosscheck()
    test_agree()
    test_score()
    test_mutate()
    test_plant_and_findings()
    test_clis()
    print("\n%s: %d failure(s)" % ("FAILED" if FAILS else "ALL PASSED", len(FAILS)))
    for f in FAILS:
        print("   -", f)
    sys.exit(1 if FAILS else 0)
