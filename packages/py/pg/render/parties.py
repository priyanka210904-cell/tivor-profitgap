"""Party names for `{{p:<party_key>}}` (Task C, 2026-11-20; C2; 04 §14.2; CLAUDE.md §9.2 item 77; D-63).

    PT.client_names(real, labels, category_label, show_names=) -> {party_key: what the client reads}
    PT.entries(aliases, real=, labels=, category_label=, show_names=, missing=) -> JobData.parties

Step 12 creates and changes no alias (Task C2). The alias of each party is read from the shared `pseudonyms` table
(pg.render.load.parties), where it was stored when the alias was made (step 7, pg.labels.db.record_pseudonyms: the
same alias steps 9 to 11 print). A party with no row (for example two parties of the job share one alias, so neither
could be stored) is listed in `missing`: citing it is refused (`unknown_id`, Task C3) and reported, never repaired here.

Client outputs read the real name only where D-63 allows it, by the rule of named_people.biggest_payments (owner's
answer 2026-11-20): named when step 7's person vote confirmed "not a person", or a confirmed person with the setting
`named_individuals = show_names`; every other party prints its category's label (an unconfirmed payee is never
named). `real=None` (an AI task) holds no real name at all. Pure.
"""

from __future__ import annotations

from collections import Counter
from typing import Iterable, Mapping


def _kind_and_category(rows) -> tuple[str, str | None]:
    kinds = {r.get("payee_kind") for r in rows}
    kind = "person" if "person" in kinds else ("not_person" if kinds == {"not_person"} else "unconfirmed")
    cats = Counter(r.get("category") for r in rows if r.get("category"))
    cat = sorted(cats.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if cats else None
    return kind, cat


def client_names(real: Mapping[str, str], labels: Mapping[str, Mapping[str, str] | list],
                 category_label: Mapping[str, str], *, show_names: bool) -> dict[str, str]:
    """`labels`: party_key -> one label row {payee_kind, category}, or a list of the party's label rows."""
    named = ("not_person", "person") if show_names else ("not_person",)
    out = {}
    for key, name in real.items():
        rows = labels.get(key) or []
        kind, cat = _kind_and_category(rows if isinstance(rows, list) else [rows])
        out[key] = name if kind in named else category_label.get(cat or "", "")
    return out


ALIAS_MISSING = ("This party has no alias in the job's pseudonym table (for example two parties share one alias), so "
                 "it cannot be printed; reported for the step that makes aliases.")


def entries(aliases: Mapping[str, str], *, real: Mapping[str, str] | None, labels, category_label: Mapping[str, str],
            show_names: bool, missing: Iterable[str] = ()) -> dict[str, dict[str, str]]:
    """`aliases`: party_key -> the pseudonym READ from the table. `missing`: step-7 party keys with no row."""
    shown = client_names({k: (real or {}).get(k, "") for k in aliases}, labels, category_label,
                         show_names=show_names) if real is not None else {}
    out = {k: {"pseudonym": aliases[k], "real_name": shown.get(k, "")} for k in aliases}
    for k in missing:
        out[k] = {"pseudonym": "", "real_name": "", "alias_problem": ALIAS_MISSING}
    return out
