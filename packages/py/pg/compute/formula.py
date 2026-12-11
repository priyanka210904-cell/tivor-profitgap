"""The metric formula language (04-PIPELINE.md §10.2a), parsed once into a JSON AST.

Both engines evaluate this AST; neither re-parses the text. Extensions to the pack's grammar are
marked EXT and listed in CONTRACT.md §3.

    formula := expr
    expr    := term (("+" | "-") term)*
    term    := factor (("*" | "/") factor)*
    factor  := number | metric | agg | func | "(" expr ")"
    metric  := "metric(" id ("[" key "]")? ("@" period)? ")"
    agg     := "sum(records where " cond ")" | "count(records where " cond ")"
             | "count_distinct(" field ")(records where " cond ")"
             | "sum_of(" field ")(records where " cond ")"                     EXT
             | "top_sum(" n "," field ")(records where " cond ")"              EXT
             | "top_net_sum(" n "," field ")(records where " cond ")"          EXT (v4: signed amounts)
             | "opening_balance(records where " cond ")"                       EXT
             | "closing_balance(records where " cond ")"                       EXT
             | "days_to_pay(records where " cond ")"                           EXT (v13)
             | "repeat_sum(" n ")(records where " cond ")"                     EXT (v15)
             | "repeat_count(" n ")(records where " cond ")"                   EXT (v15)
             | "new_party_sum(" n ")(records where " cond ")"                  EXT (v38)
             | "new_party_count(" n ")(records where " cond ")"                EXT (v38)
             | "round_sum(" (n | "currency") ")(records where " cond ")"       EXT (v38)
             | "round_count(" (n | "currency") ")(records where " cond ")"     EXT (v38)
             | "net_sum_present(records where " cond ")"                       EXT (v37)
             | "net_sum_at_end(records where " cond ")"                        EXT (v37)
    func    := "ratio(" expr "," expr ")" | "cover_ratio(" expr "," expr ")"      (EXT v11)
             | "sum_full_years(" metric ")"                                        (EXT v12)
             | "owner_formula()"                                                  (EXT v14)
             | "days_in_period()"                                                 (EXT v16)
             | "whole_period_days(" kind ")"       EXT (v37)
             | "unused_limits()"                                                  (EXT v21)
             | "fixed_monthly()"                                                  (EXT v22)
             | "material_value()" | "material_quantity()" | "shipped_units()"     (EXT v25)
             | "balance_owed()"                                                   (EXT v26)
             | "printed_total(" control ")"                                       (EXT v36)
             | "abs(" expr ")" | "min(" expr "," expr ")"
             | "max(" expr "," expr ")" | "if_present(" metric "," expr ")"
    cond    := and_cond ("or" and_cond)*          ("and" binds tighter than "or")
    and_cond:= clause ("and" clause)*
    clause  := "not" clause | "(" cond ")" | field ("=" | "!=") value | field "in" "[" value ("," value)* "]"

AST nodes (plain dicts, JSON-able):
    {"op": "num", "value": "0.5"}
    {"op": "metric", "id": "x", "key": None, "period": None}
    {"op": "agg", "fn": "sum"|"count"|"count_distinct"|"sum_of"|"top_sum"|"top_net_sum"|"opening_balance"|"closing_balance"|"days_to_pay"|"repeat_sum"|"repeat_count",
     "field": None|"invoice_no", "n": None|1, "where": <cond>}
    {"op": "add"|"sub"|"mul"|"div", "args": [a, b]}
    {"op": "func", "fn": "ratio"|"cover_ratio"|"abs"|"min"|"max"|"if_present"|"sum_full_years", "args": [...]}
    cond: {"op": "and"|"or", "args": [...]}, {"op": "not", "arg": c},
          {"op": "eq"|"ne", "field": f, "value": v}, {"op": "in", "field": f, "values": [...]}
"""

from __future__ import annotations

import re
from typing import Any

AGG_PLAIN = ("sum", "count", "opening_balance", "closing_balance", "days_to_pay",
             "net_sum_present", "net_sum_at_end")   # v37: used only by build/registry-drafts/key_numbers.yaml so far
AGG_FIELD = ("count_distinct", "sum_of")
# contract v38: the step of round_sum(currency) / round_count(currency), in whole major units of the client's currency
# (owner 2026-12-01: round rupee payments are common, so India's step is ten times the dollar step)
ROUND_STEP = {"USD": 1000, "INR": 10000}
FUNCS_2 = ("ratio", "cover_ratio", "min", "max")
KEYWORDS = {"records", "where", "and", "or", "not", "in"}

_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<str>'[^']*')
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*(?::[A-Za-z_][A-Za-z0-9_]*)?)
  | (?P<op>!=|[()\[\],+\-*/=@])
""", re.VERBOSE)


class FormulaError(ValueError):
    pass


def _tokens(text: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise FormulaError(f"cannot read {text[pos:pos + 15]!r} at position {pos}")
        pos = m.end()
        kind = m.lastgroup
        if kind == "ws":
            continue
        value = m.group(kind)
        if kind == "str":
            value, kind = value[1:-1], "value"
        out.append((kind, value))
    out.append(("end", ""))
    return out


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.toks = _tokens(text)
        self.i = 0

    # -- helpers --
    def peek(self, k: int = 0) -> tuple[str, str]:
        return self.toks[self.i + k]

    def take(self, value: str | None = None, kind: str | None = None) -> str:
        tk, tv = self.toks[self.i]
        if (value is not None and tv != value) or (kind is not None and tk != kind):
            want = value or kind
            raise FormulaError(f"expected {want!r} but found {tv or 'end of formula'!r} in: {self.text}")
        self.i += 1
        return tv

    def at(self, value: str) -> bool:
        return self.toks[self.i][1] == value and self.toks[self.i][0] in ("op", "ident")

    # -- grammar --
    def formula(self) -> dict[str, Any]:
        node = self.expr()
        self.take(kind="end")
        return node

    def expr(self) -> dict[str, Any]:
        node = self.term()
        while self.at("+") or self.at("-"):
            op = "add" if self.take() == "+" else "sub"
            node = {"op": op, "args": [node, self.term()]}
        return node

    def term(self) -> dict[str, Any]:
        node = self.factor()
        while self.at("*") or self.at("/"):
            op = "mul" if self.take() == "*" else "div"
            node = {"op": op, "args": [node, self.factor()]}
        return node

    def factor(self) -> dict[str, Any]:
        kind, value = self.peek()
        if kind == "num":
            self.take()
            return {"op": "num", "value": value}
        if value == "(" and kind == "op":
            self.take("(")
            node = self.expr()
            self.take(")")
            return node
        if kind != "ident":
            raise FormulaError(f"unexpected {value!r} in: {self.text}")
        if value == "metric":
            return self.metric()
        if value in AGG_PLAIN:
            self.take()
            return {"op": "agg", "fn": value, "field": None, "n": None, "where": self.records()}
        if value in AGG_FIELD:
            self.take()
            self.take("(")
            field = self.take(kind="ident")
            self.take(")")
            return {"op": "agg", "fn": value, "field": field, "n": None, "where": self.records()}
        if value in ("round_sum", "round_count") and self.peek(2)[1] == "currency":
            self.take()
            self.take("(")
            self.take()
            self.take(")")
            return {"op": "agg", "fn": value, "field": None, "n": "currency", "where": self.records()}
        if value in ("repeat_sum", "repeat_count", "new_party_sum", "new_party_count", "round_sum", "round_count"):
            self.take()
            self.take("(")
            n = int(self.take(kind="num"))
            self.take(")")
            return {"op": "agg", "fn": value, "field": None, "n": n, "where": self.records()}
        if value in ("top_sum", "top_net_sum"):
            self.take()
            self.take("(")
            n = int(self.take(kind="num"))
            self.take(",")
            field = self.take(kind="ident")
            self.take(")")
            return {"op": "agg", "fn": value, "field": field, "n": n, "where": self.records()}
        if value in FUNCS_2:
            self.take()
            self.take("(")
            a = self.expr()
            self.take(",")
            b = self.expr()
            self.take(")")
            return {"op": "func", "fn": value, "args": [a, b]}
        if value == "abs":
            self.take()
            self.take("(")
            a = self.expr()
            self.take(")")
            return {"op": "func", "fn": "abs", "args": [a]}
        if value in ("owner_formula", "days_in_period", "unused_limits", "fixed_monthly", "material_value",
                     "material_quantity", "shipped_units", "balance_owed"):
            self.take()
            self.take("(")
            self.take(")")
            return {"op": "func", "fn": value, "args": []}
        if value == "whole_period_days":
            self.take()
            self.take("(")
            kind = self.take(kind="ident")
            self.take(")")
            return {"op": "func", "fn": "whole_period_days", "args": [], "kind": kind}
        if value == "printed_total":     # contract v36: a printed total of the audited statements
            self.take()
            self.take("(")
            control = self.take(kind="ident")
            self.take(")")
            return {"op": "func", "fn": "printed_total", "args": [], "control": control}
        if value == "sum_full_years":
            self.take()
            self.take("(")
            m = self.metric()
            self.take(")")
            return {"op": "func", "fn": "sum_full_years", "args": [m]}
        if value == "if_present":
            self.take()
            self.take("(")
            m = self.metric()
            self.take(",")
            b = self.expr()
            self.take(")")
            return {"op": "func", "fn": "if_present", "args": [m, b]}
        raise FormulaError(f"unknown word {value!r} in: {self.text}")

    def metric(self) -> dict[str, Any]:
        self.take("metric")
        self.take("(")
        mid = self.take(kind="ident")
        key = None
        if self.at("["):
            self.take("[")
            key = self.take(kind="ident")
            self.take("]")
        period = None
        if self.at("@"):
            self.take("@")
            parts = []
            while not self.at(")"):
                parts.append(self.take())
            period = "".join(parts)
        self.take(")")
        return {"op": "metric", "id": mid, "key": key, "period": period}

    def records(self) -> dict[str, Any]:
        self.take("(")
        self.take("records")
        self.take("where")
        cond = self.cond()
        self.take(")")
        return cond

    def cond(self) -> dict[str, Any]:
        args = [self.and_cond()]
        while self.at("or"):
            self.take("or")
            args.append(self.and_cond())
        return args[0] if len(args) == 1 else {"op": "or", "args": args}

    def and_cond(self) -> dict[str, Any]:
        args = [self.clause()]
        while self.at("and"):
            self.take("and")
            args.append(self.clause())
        return args[0] if len(args) == 1 else {"op": "and", "args": args}

    def clause(self) -> dict[str, Any]:
        if self.at("not"):
            self.take("not")
            return {"op": "not", "arg": self.clause()}
        if self.at("("):
            self.take("(")
            node = self.cond()
            self.take(")")
            return node
        field = self.take(kind="ident")
        if self.at("in"):
            self.take("in")
            self.take("[")
            values = [self.value()]
            while self.at(","):
                self.take(",")
                values.append(self.value())
            self.take("]")
            return {"op": "in", "field": field, "values": values}
        op = self.take()
        if op not in ("=", "!="):
            raise FormulaError(f"expected = or != after {field!r} in: {self.text}")
        return {"op": "eq" if op == "=" else "ne", "field": field, "value": self.value()}

    def value(self) -> str:
        kind, value = self.peek()
        if kind in ("ident", "num", "value"):
            self.take()
            return value
        raise FormulaError(f"expected a value, found {value!r} in: {self.text}")


def parse(text: str) -> dict[str, Any]:
    """Parse a formula into its AST."""
    return _Parser(text).formula()


def parse_rows(text: str) -> dict[str, Any]:
    """Parse a table's `rows` selector: "records where <cond>"."""
    p = _Parser(text)
    p.take("records")
    p.take("where")
    cond = p.cond()
    p.take(kind="end")
    return cond


def walk(node: dict[str, Any]):
    """Yield every node of a formula AST (conditions included)."""
    yield node
    op = node["op"]
    if op in ("add", "sub", "mul", "div", "func", "and", "or"):
        for a in node["args"]:
            yield from walk(a)
    elif op == "not":
        yield from walk(node["arg"])
    elif op == "agg":
        yield from walk(node["where"])


def metric_refs(node: dict[str, Any]) -> set[str]:
    return {n["id"] for n in walk(node) if n["op"] == "metric"}
