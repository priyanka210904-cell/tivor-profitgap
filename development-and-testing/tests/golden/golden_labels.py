"""Stand-in AI answers for step 7 on the synthetic golden corpus (06 §5.2: replay fixtures; the owner ruled out a live
run, 2026-10-28). The corpus answer key holds no categories for the bank statements' payees, so each category below
was chosen by the developer from the printed descriptions, the way the vote would read them; it is a stand-in, never
an answer key. The golden assertions do not depend on these labels (engines byte-equal; statement totals vs the key).

Names are keyed by their normalised form (pg.labels.names.normalise); every vote quotes the name as served.
Lines whose payee is not printed (cheques, "share drafts"), a wire name that groups money in and out, and the two
card-account payments are left to a person: the votes split or cannot tell, nobody answers, and the step's timeout
applies the conservative option (unsorted, tagged A), as 04 §9.4 says.
"""

from __future__ import annotations

import json

from pg.labels.names import normalise
from pg.labels.registry import load_labels

CANNOT = "CANNOT_DETERMINE"

_GROUPS = {
    "customer_receipts": [
        "square", "mobile deposit", "remote deposit mobile check dep", "remote online deposit",
        "bayside bistro payment", "bayside grocers co op ach", "casco bay grill payment", "casco bay grocers coop",
        "fore street market payment", "granite state market", "harbor fish market llc payment",
        "kennebec natural foods", "kennebec natural mkt ach", "munjoy hill deli payment", "old port deli supply",
        "old port fine foods ach", "old port oyster house payment", "pine state catering payment",
        "rockland harbor deli ach", "seacoast gourmet dist ach", "fedwire credit via northeast coastal"],
    "other_income": ["dividend share draft dividend", "northeast restaurant supply s portland me return"],
    # v29 (owner 2026-10-28): the card bill payment is an own-account transfer on both sides
    "own_transfer_in": ["from harbor pine savings", "transfer from share", "payment thank you"],
    "own_transfer_out": ["to harbor pine savings", "to sav", "to chk", "transfer to share", "meridian card payment"],
    "raw_material": [
        "atlantic produce supply", "maine brine spice", "coastal spice traders", "pemaquid farms produ bristol me",
        "restaurant depot", "restaurant depot portland me", "sysco northern new e westbrook me", "hannaford",
        "purchase hannaford", "maine farmers coop windham me", "northeast restaurant supply s portland me"],
    "packing": ["coastal packaging", "uline shipping supp", "uline shipping supply", "paypal mainejarco",
                "online domestic wire transfer via pinecrest bk", "webstaurantstore",
                "new england jar lid supply worcester ma", "granite state label co manchester nh"],
    "freight_out": ["usps po", "the ups store", "ga card", "penske truck leasing portland me",
                    "pine tree tollway ezpass me", "shipright postage online"],
    "salaries": ["gusto", "adp wage pay", "cmp payroll payroll"],
    "taxes_paid": ["adp tax", "cmp payroll tax", "me revenue svcs", "me revenue svcs sales tax"],
    "power_fuel": ["central maine power", "central maine power elec bill", "irving oil", "sunoco",
                   "unitil gas svc payment", "online payment", "portland water district",
                   "portland water dist water bill", "casco fuel stop"],
    "rent": ["wharf street prop rent", "wharf street holdings"],
    "insurance": ["acadia mutual ins", "maine mutual ins premium"],
    "bank_charges": ["monthly service fee", "fee monthly service charge", "domestic incoming wire fee",
                     "wire trans svc charge sequence", "annual membership fee"],
    "repairs_maintenance": ["home depot", "aubuchon hardware", "tractor supply", "fore river hardware portland me"],
    "other_out": ["intuit qbooks onlin", "intuit quickbooks online", "google gsuite harbo", "shopify",
                  "spectrum business cable", "verizon wireless payments", "staples", "purchase staples",
                  "amzn mktp", "paypal etsyinc",
                  # card lines (contract v29)
                  "back cove office supply portland me", "seacoast inn suites portsmouth nh",
                  "commercial st diner portland me", "cloudledger software", "atlantic web hosting",
                  "tradeshow expo booth svcs boston ma", "harborline mobile wireless", "quickprint graphics portland me",
                  "bayview parking garage portland me"],
}
CATEGORY = {name: cat for cat, names in _GROUPS.items() for name in names}
# variant 1, 2, 3: a split vote goes to the person queue
SPLIT = {"amex epayment ach": ("other_out", CANNOT, "other_out")}   # no Amex statement among the files
PERSON_LEFT = {"", "share draft draft", "wt"}       # all three cannot tell


def _served(task: dict) -> list[dict]:
    return json.loads(task["inputs"].split("\n", 1)[1].rsplit("\n</client_document>", 1)[0])


class GoldenProvider:
    """Answers step 7's AI tasks for the golden corpus; each task gets its own work session."""

    def __init__(self) -> None:
        self.reg = load_labels()

    def submit(self, task: dict) -> tuple[str, dict]:
        session = f"ws-golden-{task['task_id']}"
        common = {"model_self_report": "golden-standin", "canaries_seen": []}
        if task["kind"].startswith("label_vote_"):
            variant = int(task["kind"][-1])
            votes = []
            for item in _served(task):
                norm = normalise(item["name"], self.reg)
                cat = SPLIT[norm][variant - 1] if norm in SPLIT else CANNOT if norm in PERSON_LEFT else CATEGORY[norm]
                votes.append({"party_key": item["party_key"], "category": cat,
                              "reason_quote": item["name"] or item["party_key"]})   # no printed payee: quote the key
            return session, {**common, "votes": votes, "basis": "Each category follows from the name as printed."}
        if task["kind"].startswith("person_vote_"):
            persons = [{"party_key": i["party_key"], "is_person": "no", "reason_quote": i["name"] or i["party_key"]}
                       for i in _served(task)]
            return session, {**common, "persons": persons, "basis": "Every payee is a business by its printed name."}
        if task["kind"] == "label_test":
            return session, {**common, "verdict": "pass", "findings": [], "verifications": [],
                             "basis": "Re-judged every sampled name from its raw descriptions.",
                             "checklist": {"sample_correct": {"verdict": "ok", "note": "Every sampled label fits."},
                                           "sensitive_classes": {"verdict": "ok", "note": "None in the sample."}}}
        raise KeyError(f"no golden stand-in for {task['kind']}")


def golden_compute_tester(verify, task: dict) -> dict:
    """Step 8's tester (compute_test, blind): recomputes each headline metric with its own `recompute` query through
    pg_verify; code then checks every cited query against the model (pg.efm.step8._tester)."""
    served, failed, items = [], [], []
    for m in task["metrics_to_recompute"]:
        try:
            qid = verify.query("recompute", {"metric_id": m["metric_id"], "period_id": m["period_id"]})["query_id"]
        except Exception as e:     # a query the tool cannot answer is reported, never guessed
            failed.append(f"query recompute {m} failed: {e}")
            continue
        served.append(qid)
        items.append({"metric_id": m["metric_id"], "period_id": m["period_id"], "query_ids": [qid],
                      "matches_definition": "yes", "note": "Definition fits what is summed."})
    return {"served": served, "failed": failed,
            "submission": {"model_self_report": "golden-standin", "canaries_seen": [], "recomputations": items,
                           "basis": "Recomputed each headline metric with its own query on the SQL path."}}
