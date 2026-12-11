"""Payments to named people (04 §10.2 / §19.2a `payments_to_individuals` and `biggest_payments`; D-63; part 4.6c, with
the owner's answers of 2026-10-24).

Built by shared code from what both engines agreed, never by an engine: every count and amount comes from the registry
table `individuals_by_category` and the engine section `biggest_payments_rows` (contract v19); this code adds only
words and ids. A payee is named (as a `{{p:<party_key>}}` placeholder) only when step 7's person vote confirmed it is
**not** a person; every other payee is shown under its category's label (grouped until confirmed, D-63).

Setting `named_individuals` (05 Settings, D-63; owner's answer of 2026-10-27): `group_unless_approved` (default) keeps
people grouped as above; `show_names` (the client approved names) also names confirmed people in the biggest payments,
and lists the people's names beside each category's totals in `payments_to_individuals`. No new figure: the counts
and amounts are still the engines'; the names list must have exactly the engines' count of people.
"""

from __future__ import annotations

from typing import Any

UNKNOWN_PURPOSE = ("unknown", "unsorted_assumed")


def payments_to_individuals(payload: dict[str, Any], labels: dict[str, dict], label_questions: dict[str, str],
                            category_label: dict[str, str], *, show_names: bool = False,
                            people_paid: dict[str, dict[str, list[str]]] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Period id -> one row per category of payments to confirmed people: `{category, group_label, count, payments,
    amount, question_ids}`. `count` is the number of people (owner 2026-10-24); `group_label` reads "Payments to N
    individuals"; `question_ids` are the label questions of those people when the category says the purpose is unknown
    (04: "unknown purpose links to its question"), else []."""
    people_in: dict[str, set[str]] = {}
    for lab in labels.values():
        if lab.get("payee_kind") == "person" and lab.get("category") in UNKNOWN_PURPOSE:
            people_in.setdefault(lab["category"], set()).add(lab["party_key"])
    out = {}
    for p, rows in sorted(payload["tables"]["individuals_by_category"].items()):
        out[p] = []
        for r in sorted(rows, key=lambda r: r["key"]):
            n = r["individuals"]
            qs = sorted({label_questions[pk] for pk in people_in.get(r["key"], ()) if pk in label_questions}) \
                if r["key"] in UNKNOWN_PURPOSE else []
            row = {"category": r["key"], "category_label": category_label.get(r["key"], r["key"]),
                   "group_label": f"Payments to {n} individual{'' if n == '1' else 's'}",
                   "count": n, "payments": r["payments"], "amount": r["amount"], "question_ids": qs}
            if show_names:          # the client approved names (D-63): each person, as a party placeholder
                keys = sorted((people_paid or {}).get(p, {}).get(r["key"], []))
                if str(len(keys)) != n:
                    raise ValueError(f"named people for {r['key']} in {p}: {len(keys)} names, the engines count {n}")
                row["names"] = [f"{{{{p:{k}}}}}" for k in keys]
            out[p].append(row)
    return out


def biggest_payments(payload: dict[str, Any], category_label: dict[str, str], *,
                     show_names: bool = False) -> dict[str, list[dict[str, Any]]]:
    """Period id -> 04 §19.2a rows `{record_id, date, payee_display, category, amount, voucher}` from the engines'
    `biggest_payments_rows`: the payee is named when confirmed not a person (and, with `show_names`, when confirmed a
    person too); otherwise its category's label (an unconfirmed payee is never named)."""
    named = ("not_person", "person") if show_names else ("not_person",)
    return {p: [{"record_id": r["record_id"], "date": r["date"],
                 "payee_display": (f"{{{{p:{r['party_key']}}}}}" if r["payee_kind"] in named and r["party_key"]
                                   else category_label.get(r["category"], r["category"])),
                 "category": r["category"], "amount": r["amount"], "voucher": r["voucher"]}
                for r in rows]
            for p, rows in sorted(payload["biggest_payments_rows"].items())}
