"""The route pairs of 03 §6.5 (the only table): for each step's tester or second opinion, which routes it must be
served (at least one, `required`) and which it must never be served (`forbidden`). Step definitions pass these to
post_task; the submit pipeline applies the one route rule of 03 §6.4 (S ∩ required ≠ ∅ and S ∩ forbidden = ∅).

`forbidden_extra` notes forbidden items that are not a fixed route value (e.g. "every route served to reader B"):
the step definition adds those from what was actually served.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RoutePair:
    tester_kind: str
    required: tuple[str, ...]
    forbidden: tuple[str, ...] = ()
    forbidden_extra: str = ""
    session_rule: str = "session ≠ worker"


ROUTES: dict[str, RoutePair] = {
    "0": RoutePair("checklist_test", ("checklist", "rendered_text")),
    "1": RoutePair("intake_test", ("page_image",), ("text_layer", "cells"), session_rule="code vs AI"),
    "2": RoutePair("scope_blind", ("blind",), ("records_of",), session_rule="session ≠ worker; blind route"),
    "3": RoutePair("recipe_test", ("page_image",), ("text_layer", "cells"), session_rule="session ≠ worker"),
    "4": RoutePair("read_b", ("page_image", "cells_engine_b", "text_engine_b"),
                   ("code_engine_a", "cells", "text_layer", "twin_format"),
                   session_rule="route ≠ reader A's; never sees recipe A"),
    "5": RoutePair("extraction_test", ("page_image", "twin_format", "method"), ("code_engine_a", "cells", "text_layer"),
                   forbidden_extra="every route served to reader B on that file; records_of only with page_image, "
                                   "twin_format or method",
                   session_rule="session ≠ reader B's and ≠ the recipe sessions"),
    "6": RoutePair("freeze_test", ("page_image", "cells"), forbidden_extra="the frozen Parquet view",
                   session_rule="session ≠ readers"),
    "7": RoutePair("label_test", ("records_of",), forbidden_extra="the voters' reasons",
                   session_rule="3 different voter sessions; unanimity counted by the server"),
    "8": RoutePair("compute_test", ("verify_api",), ("fact_sheet",), session_rule="own query, not the engine's"),
    "9": RoutePair("questions_test", ("rendered_text",), ("records_of",), forbidden_extra="the writer's notes"),
    "10": RoutePair("analyse_blind", ("blind",), ("records_of",),
                    session_rule="session ≠ analyst; different person preferred"),
    "11": RoutePair("attack_story", ("claims_package",), ("records_of",), forbidden_extra="analyst transcripts",
                    session_rule="sessions ≠ both analysts; no AI closes an issue"),
    "11/claims": RoutePair("attack_claims", ("claims_package", "verify_api"), ("records_of",),
                           forbidden_extra="analyst transcripts",
                           session_rule="sessions ≠ both analysts; no AI closes an issue"),
    "12": RoutePair("write_test", ("rendered_text",), ("records_of",), forbidden_extra="the writer's drafts"),
    "13": RoutePair("final_visual_test", ("screenshot", "page_image"), ("rendered_text",),
                    session_rule="session ≠ writer"),
    "15": RoutePair("ship_test", ("screenshot", "page_image")),
    "10a": RoutePair("radar_test", ("rendered_text",), ("records_of",)),
    "10b": RoutePair("solution_test", ("rendered_text",), ("records_of",)),
    "12b": RoutePair("dashboard_test", ("page_image", "screenshot"), ("records_of",)),
    "10c": RoutePair("forecast_test", ("rendered_text",), ("records_of",)),
}


def tester_routes(step: str) -> dict[str, list[str]]:
    """post_task arguments for the tester of a step."""
    pair = ROUTES[step]
    return {"route_required": list(pair.required), "route_forbidden": list(pair.forbidden)}
