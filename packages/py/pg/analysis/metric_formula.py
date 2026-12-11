"""The metric-level subset of the formula language (04 §10.2a), parsed and evaluated with exact Decimal.

    f = parse("ratio(metric(revenue_invoiced) - metric(revenue_invoiced@PREV), metric(revenue_invoiced@PREV))")
    refs(f)                     -> (MetricRef('revenue_invoiced', None, None), MetricRef('revenue_invoiced', None, 'PREV'))
    evaluate(f, lookup)         -> Decimal, "/" and ratio() at scale 10 ROUND_HALF_EVEN (§10.2a)

Only formulas over metrics of the locked model: `metric(id[key]@period)`, + - * /, ratio, abs, min, max and
decimal constants. Record-level aggregates (`sum(records where …)`, `count…`) belong to step 8 over the frozen
records and are refused here, as is `if_present` (it needs step 8's not-measurable state). When the shared
parser of step 8 (`pg.compute.formula`, Dev 1) exists, this module should be replaced by it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, DivisionByZero, InvalidOperation, localcontext
from typing import Any, Callable

RATIO_SCALE = 10                          # 04 §10.2a: "/" on money gives a ratio at scale 10, ROUND_HALF_EVEN
PRECISION = 38                            # Decimal digits; money is DECIMAL(38,6) in the engines (04 §10.4)
_FUNCTIONS = {"ratio": 2, "abs": 1, "min": 2, "max": 2}
_STEP8_ONLY = {"sum", "count", "count_distinct", "if_present"}
_METRIC = re.compile(r"metric\(\s*([a-z_][a-z0-9_]*)(?:\[([a-z0-9_]+)\])?(?:@([A-Za-z0-9-]+))?\s*\)")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_NAME = re.compile(r"[a-z_][a-z0-9_]*")


class FormulaError(ValueError):
    """The formula is not valid in this subset. `reason_code` is stable."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.reason_code = reason_code


class ZeroDenominator(ArithmeticError):
    """A division or ratio() met a zero denominator."""


@dataclass(frozen=True)
class MetricRef:
    metric_id: str
    key: str | None          # category_out[salaries] -> "salaries"
    period: str | None       # None = the period being calculated; "PREV" or an explicit period id

    def label(self) -> str:
        return self.metric_id + (f"[{self.key}]" if self.key else "") + (f"@{self.period}" if self.period else "")


Node = tuple[Any, ...]       # ("num", Decimal) | ("metric", MetricRef) | ("bin", op, l, r) | ("call", fn, args)


class _Parser:
    def __init__(self, text: str) -> None:
        self.text, self.pos = text, 0

    def _ws(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t\n":
            self.pos += 1

    def _peek(self) -> str:
        self._ws()
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def _take(self, char: str) -> None:
        if self._peek() != char:
            raise FormulaError("FORMULA_SYNTAX", f"expected {char!r} at position {self.pos} in {self.text!r}")
        self.pos += 1

    def parse(self) -> Node:
        node = self.expr()
        if self._peek():
            raise FormulaError("FORMULA_SYNTAX", f"unexpected text at position {self.pos} in {self.text!r}")
        return node

    def expr(self) -> Node:
        node = self.term()
        while self._peek() in ("+", "-"):
            op = self.text[self.pos]
            self.pos += 1
            node = ("bin", op, node, self.term())
        return node

    def term(self) -> Node:
        node = self.factor()
        while self._peek() in ("*", "/"):
            op = self.text[self.pos]
            self.pos += 1
            node = ("bin", op, node, self.factor())
        return node

    def factor(self) -> Node:
        char = self._peek()
        if char == "(":
            self.pos += 1
            node = self.expr()
            self._take(")")
            return node
        metric = _METRIC.match(self.text, self.pos)
        if metric:
            self.pos = metric.end()
            return ("metric", MetricRef(metric.group(1), metric.group(2), metric.group(3)))
        number = _NUMBER.match(self.text, self.pos)
        if number:
            self.pos = number.end()
            if self.text[self.pos:self.pos + 1] in ("e", "E"):
                raise FormulaError("FORMULA_SYNTAX", "exponent notation is not allowed; write the decimal")
            return ("num", Decimal(number.group(0)))
        name = _NAME.match(self.text, self.pos)
        if name:
            fn = name.group(0)
            if fn in _STEP8_ONLY:
                raise FormulaError("RECORD_LEVEL_NOT_ALLOWED", f"{fn}() works on frozen records; it belongs to "
                                                               "step 8, not to metrics read from the locked model")
            if fn not in _FUNCTIONS:
                raise FormulaError("UNKNOWN_FUNCTION", f"unknown function or metric syntax {fn!r}")
            self.pos = name.end()
            self._take("(")
            args = [self.expr()]
            while self._peek() == ",":
                self.pos += 1
                args.append(self.expr())
            self._take(")")
            if len(args) != _FUNCTIONS[fn]:
                raise FormulaError("FORMULA_SYNTAX", f"{fn}() takes {_FUNCTIONS[fn]} argument(s)")
            return ("call", fn, tuple(args))
        raise FormulaError("FORMULA_SYNTAX", f"unexpected {char or 'end of formula'!r} at position {self.pos}")


def parse(text: str) -> Node:
    if not isinstance(text, str) or not text.strip():
        raise FormulaError("FORMULA_SYNTAX", "the formula is empty")
    return _Parser(text).parse()


def refs(node: Node) -> tuple[MetricRef, ...]:
    """Every metric the formula reads, in order of first use."""
    out: list[MetricRef] = []

    def walk(n: Node) -> None:
        kind = n[0]
        if kind == "metric" and n[1] not in out:
            out.append(n[1])
        elif kind == "bin":
            walk(n[2])
            walk(n[3])
        elif kind == "call":
            for arg in n[2]:
                walk(arg)

    walk(node)
    return tuple(out)


def _divide(a: Decimal, b: Decimal) -> Decimal:
    if b == 0:
        raise ZeroDenominator("division by zero")
    return (a / b).quantize(Decimal(1).scaleb(-RATIO_SCALE), rounding=ROUND_HALF_EVEN)


def evaluate(node: Node, lookup: Callable[[MetricRef], Decimal]) -> Decimal:
    """Exact Decimal evaluation. + - * are exact; "/" and ratio() round to scale 10 half-even (04 §10.2a).
    `lookup` returns each referenced metric's value; it never sees a float."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.traps[InvalidOperation] = True
        ctx.traps[DivisionByZero] = True

        def ev(n: Node) -> Decimal:
            kind = n[0]
            if kind == "num":
                return n[1]
            if kind == "metric":
                value = lookup(n[1])
                if not isinstance(value, Decimal):
                    raise TypeError("metric values must be Decimal")
                return value
            if kind == "bin":
                a, b = ev(n[2]), ev(n[3])
                return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
                        "/": lambda: _divide(a, b)}[n[1]]()
            fn, args = n[1], [ev(a) for a in n[2]]
            if fn == "ratio":
                return _divide(args[0], args[1])
            if fn == "abs":
                return abs(args[0])
            return min(args) if fn == "min" else max(args)

        return ev(node)
