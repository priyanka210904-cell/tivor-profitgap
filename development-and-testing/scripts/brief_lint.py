"""Brief lint, contract part (03 §10.5 check 1; CLAUDE.md §9.2 item 96; Task E2, 2026-11-21).

A brief's output contract must equal what the server enforces:
  - the header "Output schema" names schema files that exist in `schemas/ai/`;
  - the header "Submit with" names exactly the submit tool(s) that accept that schema on the server (read from the
    server's own code: every `SubmitSpec(tool=…, schema="ai/…")`, the `PARTNER_TOOLS` table and every
    `_make("<tool>", <schemas>, …)`, so the lint checks against what is enforced, not against a copy);
  - section [6] names every required top-level field of the schema, and every field it names exists in the schema.
The other parts of check 1 (envelope [1]-[8], desired answer, deny-list, number types) are separate checks.

Which briefs: `prompts/` (the served copy). "Current" = for each task kind, the version the server posts (found in
the server code as prompt_id/prompt_version pairs), else the highest version in the folder. Older versions and
newer, not-yet-served versions are linted and reported, but only current briefs fail the lint. Any other folder
(e.g. `build/notes/brief-drafts/`) is linted and reported in full.

    python development-and-testing/scripts/brief_lint.py [folder ...]     exit 1 when a current brief fails
"""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "ai"
SERVER = [ROOT / "services", ROOT / "packages" / "py"]
COMMON = {"model_self_report", "canaries_seen", "basis", "notes"}     # 04 §6.7 "Common fields (every schema)"
PENDING = Path(__file__).with_name("brief_lint_pending.json")         # Task E2b: known drift awaiting the owner

_BRIEF = re.compile(r"^(?P<kind>[a-z_]+)@v(?P<v>\d+)\.md$")
_ROW = re.compile(r"^\|\s*(?P<key>Output schema|Submit with)\s*\|(?P<val>.*)\|\s*$", re.M)
_TICK = re.compile(r"`([^`]+)`")
_NAME = re.compile(r"[a-z][a-z0-9_]*")


@dataclass
class Report:
    brief: str
    current: bool
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)       # reported, never a failure (e.g. a tool not built yet)
    pending: list[str] = field(default_factory=list)     # known mismatches awaiting the owner (PENDING file)


# --- what the server enforces ------------------------------------------------------------------------------------

def _module_constants(tree: ast.Module) -> dict[str, ast.expr]:
    """name -> the value assigned to it at the top level of the module."""
    return {t.id: n.value for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
            if isinstance(t, ast.Name)}


def _strings(node: ast.expr | None) -> list[str]:
    """The strings of a literal tuple or list; nothing for any other form."""
    if not isinstance(node, (ast.Tuple, ast.List)):
        return []
    return [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]


def server_tools() -> dict[str, set[str]]:
    """schema id ("writer_playbook.v2") -> the submit tools that accept it, read from the server code."""
    out: dict[str, set[str]] = {}
    for base in SERVER:
        for path in base.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            consts = _module_constants(tree)
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_make" and len(node.args) >= 2
                        and isinstance(node.args[0], ast.Constant)):
                    schemas = node.args[1]
                    if isinstance(schemas, ast.Name):
                        schemas = consts.get(schemas.id)
                    for s in _strings(schemas):
                        out.setdefault(s, set()).add(str(node.args[0].value))
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "SubmitSpec":
                    kw = {k.arg: k.value for k in node.keywords}
                    tool, schema = kw.get("tool"), kw.get("schema")
                    if isinstance(tool, ast.Constant) and isinstance(schema, ast.Constant) and schema.value:
                        out.setdefault(str(schema.value).removeprefix("ai/"), set()).add(tool.value)
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                    if getattr(target, "id", None) == "PARTNER_TOOLS" and node.value is not None:
                        for tool, schemas, _hook in ast.literal_eval(node.value):
                            for s in schemas:
                                out.setdefault(s, set()).add(tool)
    return out


def served_versions() -> dict[str, str]:
    """task kind -> the brief version the server posts ("v3"), from prompt_id/prompt_version pairs in the code."""
    pair = re.compile(r"""prompt_id["']?\s*[:=]\s*["']([a-z_]+)["']\s*,\s*["']?prompt_version["']?\s*[:=]\s*["'](v\d+)""")
    out: dict[str, str] = {}
    for base in SERVER:
        for path in base.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            for kind, v in pair.findall(path.read_text(encoding="utf-8", errors="replace")):
                if int(v[1:]) > int(out.get(kind, "v0")[1:]):
                    out[kind] = v
    return out


def _schema_names(schema: dict) -> tuple[set[str], set[str]]:
    """(required top-level fields, every property name anywhere in the schema, $defs included)."""
    names: set[str] = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in (o.get("properties") or {}).items():
                names.add(k)
                walk(v)
            for k, v in o.items():
                if k != "properties":
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(schema)
    return set(schema.get("required") or []), names


def _bundled(sid: str) -> dict:
    """The schema as the server serves and checks it (pg.schemas.bundled: every cross-file reference inlined)."""
    sys.path.insert(0, str(ROOT / "packages" / "py"))
    from pg.schemas import bundled

    return bundled(f"ai/{sid}")


# --- the brief -----------------------------------------------------------------------------------------------------

def _header(text: str) -> tuple[list[str], list[str]]:
    rows = {m.group("key"): m.group("val") for m in _ROW.finditer(text)}
    schemas = [t for t in _TICK.findall(rows.get("Output schema", "")) if re.fullmatch(r"[a-z_]+\.v\d+", t)]
    tools = [t for t in _TICK.findall(rows.get("Submit with", "")) if t.startswith("pg_submit_")]
    return schemas, tools


def _section6(text: str) -> str:
    m = re.search(r"^## \[6\][^\n]*\n(.*?)(?=^## \[7\]|\Z)", text, flags=re.M | re.S)
    return m.group(1) if m else ""


def _drop_braced(tok: str, opener: str) -> str:
    """`checklist{…}` -> `checklist`: the checklist keys are per-kind values of one object, not schema properties."""
    out, i = [], 0
    while i < len(tok):
        if tok.startswith(opener, i):
            out.append(opener[:-1])
            depth, i = 1, i + len(opener)
            while i < len(tok) and depth:
                depth += {"{": 1, "}": -1}.get(tok[i], 0)
                i += 1
            continue
        out.append(tok[i])
        i += 1
    return "".join(out)


def _field_names(section: str) -> tuple[set[str], set[str]]:
    """(every field name in the backticked field lists of [6], the names written in field syntax: `name[…]`,
    `name{…}`, or as a bare item inside one). Values are not names: text after `:`/`=`/`∈` (enum alternatives included),
    `(…)` remarks, `<placeholders>` and the per-kind keys inside `checklist{…}` are dropped."""
    mentioned, syntax = set(), set()
    for tok in _TICK.findall(section):
        if "{{" in tok or "/" in tok or "@" in tok:
            continue
        t = _drop_braced(tok, "checklist{")
        t = re.sub(r"<[^>]*>", "", t)
        t = re.sub(r"\([^)]*\)?", "", t)                       # remarks, unclosed too
        t = re.sub(r"\s+with\s+", ",", t)
        t = re.sub(r"(:|∈|=)\s*[^,\]}{\[]*", "", t)              # enum values and examples
        is_syntax = bool(re.search(r"[\[{]", tok))
        for seg in re.split(r"[,{}\[\]|]", t):           # `|` here only joins fields (values went above)
            seg = seg.strip().rstrip("?").strip()
            if re.fullmatch(r"[a-z][a-z0-9_]*", seg):
                mentioned.add(seg)
                if is_syntax:
                    syntax.add(seg)
    return mentioned, syntax


def lint_brief(path: Path, tools_by_schema: dict[str, set[str]], *, current: bool = True,
               served: bool = True) -> Report:
    """served=False: the server does not post this task kind yet. A submit tool the server has not built is then a
    note (a build gap, not drift between the brief and 04 §6.7); every other difference still fails."""
    text = path.read_text(encoding="utf-8")
    rep = Report(path.name, current)
    schemas, tools = _header(text)
    if not schemas:
        rep.problems.append("header: no 'Output schema' row")
    if not tools:
        rep.problems.append("header: no 'Submit with' row")
    section = _section6(text)
    if not section:
        rep.problems.append("section [6] is missing")
    mentioned, syntax = _field_names(section)
    known: set[str] = set(COMMON)
    for sid in schemas:
        f = SCHEMAS / f"{sid}.json"
        if not f.exists():
            rep.problems.append(f"output schema {sid}: no file schemas/ai/{sid}.json")
            continue
        accepted = tools_by_schema.get(sid, set())
        if not accepted:
            (rep.notes if not served else rep.problems).append(
                f"output schema {sid}: no submit tool on the server accepts it"
                + (" (the server does not post this task kind yet)" if not served else ""))
        elif not set(tools) & accepted:
            rep.problems.append(f"submit with {', '.join(tools) or '-'}: the server takes {sid} only through "
                                f"{', '.join(sorted(accepted))}")
        required, names = _schema_names(_bundled(sid))
        known |= names
        missing = sorted(required - mentioned - {"task_id", "session_id"})
        if missing and section:
            rep.problems.append(f"[6] does not name required field(s) of {sid}: {', '.join(missing)}")
    for tool in tools:
        if not served and not any(tools_by_schema.get(s) for s in schemas):
            continue
        if not any(tool in tools_by_schema.get(s, set()) for s in schemas):
            if f"submit with {tool}" not in " ".join(rep.problems):
                rep.problems.append(f"submit with {tool}: it accepts none of {', '.join(schemas) or '-'}")
    if section and any((SCHEMAS / f"{s}.json").exists() for s in schemas):
        extra = sorted(syntax - known)
        if extra:
            rep.problems.append(f"[6] names field(s) not in {' / '.join(schemas)}: {', '.join(extra)}")
    return rep


def load_pending() -> list[dict]:
    """The known mismatches of served briefs that wait for the owner's approval of a fixing draft (item 96; D131)."""
    return list(json.loads(PENDING.read_text(encoding="utf-8"))["pending"]) if PENDING.exists() else []


def lint_folder(folder: Path, *, served: dict[str, str] | None = None, all_current: bool = False,
                pending: list[dict] | None = None) -> list[Report]:
    """Every <kind>@v<n>.md in the folder. With all_current, every brief counts as current (a drafts folder).
    For the served folder (prompts/), a problem listed in the PENDING file for that brief, with the exact same text,
    moves to `pending` (reported, not a failure); every other problem still fails."""
    if pending is None:
        pending = load_pending() if folder.resolve() == (ROOT / "prompts").resolve() else []
    known = {(e["brief"], e["problem"]): e for e in pending}
    tools = server_tools()
    served = served_versions() if served is None else served
    briefs = sorted(p for p in folder.glob("*@v*.md") if _BRIEF.match(p.name))
    highest: dict[str, int] = {}
    for p in briefs:
        m = _BRIEF.match(p.name)
        highest[m["kind"]] = max(highest.get(m["kind"], 0), int(m["v"]))
    out = []
    for p in briefs:
        m = _BRIEF.match(p.name)
        cur = all_current or f"v{m['v']}" == served.get(m["kind"], f"v{highest[m['kind']]}")
        rep = lint_brief(p, tools, current=cur, served=m["kind"] in served)
        held = [x for x in rep.problems if (rep.brief, x) in known]
        rep.problems = [x for x in rep.problems if (rep.brief, x) not in known]
        rep.pending = [f"{x} (pending owner approval, {known[(rep.brief, x)]['ref']}: "
                       f"{known[(rep.brief, x)]['draft']})" for x in held]
        out.append(rep)
    return out


def stale_pending(reports: list[Report], pending: list[dict]) -> list[dict]:
    """PENDING entries that no longer match a problem (fixed or approved): to be removed from the file."""
    seen = {(r.brief, x.split(" (pending owner approval")[0]) for r in reports for x in r.pending}
    return [e for e in pending if (e["brief"], e["problem"]) not in seen]


def main(argv: list[str]) -> int:
    folders = [Path(a) for a in argv] or [ROOT / "prompts", ROOT / "build" / "notes" / "brief-drafts"]
    failed = False
    for folder in folders:
        drafts = folder.resolve() != (ROOT / "prompts").resolve()
        print(f"== {folder.relative_to(ROOT) if folder.resolve().is_relative_to(ROOT) else folder}"
              f" ({'drafts: reported' if drafts else 'current briefs fail the lint'})")
        reports = lint_folder(folder if folder.is_absolute() else ROOT / folder, all_current=drafts)
        for r in reports:
            state = ("FAIL" if r.current and not drafts else "report") if r.problems else (
                "pend" if r.pending else "ok")
            print(f"{state:6} {r.brief}{'' if r.current else ' (not current)'}")
            for prob in r.problems:
                print(f"         - {prob}")
            for prob in r.pending:
                print(f"         ~ {prob}")
            for note in r.notes:
                print(f"         . note: {note}")
            failed |= bool(r.problems) and r.current and not drafts
        if not drafts:
            for e in stale_pending(reports, load_pending()):
                print(f"note   pending entry no longer found, remove it from {PENDING.name}: {e['brief']}: "
                      f"{e['problem']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
