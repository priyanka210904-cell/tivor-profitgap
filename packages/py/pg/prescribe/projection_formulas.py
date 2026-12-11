"""The one safe formula language of projections, server twin (10-TIVOR-SOLUTIONS §5.3; registry/projections.yaml
`grammar` and `arithmetic`; CLAUDE.md §9.2 item 120). The browser twin is packages/js/projection/formula.ts and
must stay identical, step for step (parity fixture development-and-testing/tests/prescribe/fixtures/projection_parity.json, ST-05).

GRAMMAR (version 1)
    expr    := term (('+' | '-') term)*
    term    := unary (('*' | '/') unary)*
    unary   := '-' unary | primary
    primary := literal | name | func '(' expr (',' expr)* ')' | '(' expr ')'
    name    := ('b' | 'l' | 'o' | 'build') '.' [a-z][a-z0-9_]*      build.* only cost_low, cost_high, running_monthly
    func    := 'min' (2-8 args) | 'max' (2-8 args) | 'round' (1-2 args; the second a literal 0..6)
    literal := '0' | '1' | '2' | '12' | '100' | '365'                 exactly as written
The typographic signs − × ÷ are read as - * /. Spaces and tabs are ignored. At most 600 characters; nesting (each
bracket, call and unary minus) at most 32 deep. Anything else is PARSE_ERROR. There is no eval, exec or
compile anywhere: the text is tokenised, parsed by recursive descent into a tree of tuples and walked.

ARITHMETIC (both twins)
    - Every value is an exact decimal parsed from its string; never a binary float.
    - Every operation (+ - * / unary minus, and the value picked by min/max) is correctly rounded to 34
      significant digits with ROUND_HALF_EVEN, as decimal.Context(prec=34). Division therefore carries 34
      significant digits: 1/365 = 0.002739726027397260273972602739726027.
    - No intermediate rounding beyond that. round(x, d) quantises to d places (default 0) with ROUND_HALF_UP
      (ties away from zero) and is exact.
    - Division by zero (and 0/0) is DIVISION_BY_ZERO. A name not in its map is UNKNOWN_NAME.
    - canon() prints a value in plain notation, no exponent, no trailing zeros, "0" for zero, ASCII "-".
"""

from __future__ import annotations

import re
from decimal import (
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    Context,
    Decimal,
    DivisionByZero,
    DivisionUndefined,
    InvalidOperation,
    Overflow,
    localcontext,
)
from functools import lru_cache

MAX_LENGTH = 600
MAX_DEPTH = 32
LITERALS = frozenset({"0", "1", "2", "12", "100", "365"})
NAMESPACES = ("b", "l", "o", "build")
BUILD_FIELDS = frozenset({"cost_low", "cost_high", "running_monthly"})
FUNCTIONS = {"min": (2, 8), "max": (2, 8), "round": (1, 2)}
ROUND_DIGITS = (0, 6)
TYPOGRAPHIC = {"−": "-", "×": "*", "÷": "/"}

CTX = Context(prec=34, rounding=ROUND_HALF_EVEN, Emax=999999, Emin=-999999,
              traps=[InvalidOperation, DivisionByZero, Overflow])
_EXACT = Context(prec=1000, rounding=ROUND_HALF_UP, Emax=999999, Emin=-999999,
                 traps=[InvalidOperation, DivisionByZero, Overflow])

DECIMAL_STRING = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_FIELD = re.compile(r"[a-z][a-z0-9_]*")


class ProjectionError(Exception):
    """code: PARSE_ERROR, UNKNOWN_NAME, DIVISION_BY_ZERO, OUT_OF_RANGE, or a projection-level refusal."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


# ---------------------------------------------------------------- values ----------------------------------------
def dec(text: str) -> Decimal:
    """An exact decimal from a plain decimal string (no exponent, no grouping, no spaces). Never a float."""
    if not isinstance(text, str) or not DECIMAL_STRING.fullmatch(text):
        raise ProjectionError("BAD_INPUT", f"not a plain decimal string: {text!r}")
    return Decimal(text)


def canon(value: Decimal) -> str:
    if value.is_zero():
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


# ---------------------------------------------------------------- tokeniser -------------------------------------
def _tokens(src: str) -> list[tuple[str, str]]:
    toks: list[tuple[str, str]] = []
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if ch in " \t":
            i += 1
        elif ch in "+-*/(),":
            toks.append(("op", ch))
            i += 1
        elif "0" <= ch <= "9":
            j = i
            while j < n and (src[j].isascii() and (src[j].isalnum() or src[j] in "._")):
                j += 1
            text = src[i:j]
            if text not in LITERALS:
                raise ProjectionError("PARSE_ERROR", f"number {text!r} is not an allowed literal")
            toks.append(("num", text))
            i = j
        elif ch.isascii() and (ch.isalpha() or ch == "_"):
            j = i
            while j < n and src[j].isascii() and (src[j].isalnum() or src[j] == "_"):
                j += 1
            word = src[i:j]
            if j < n and src[j] == ".":
                k = j + 1
                while k < n and src[k].isascii() and (src[k].isalnum() or src[k] == "_"):
                    k += 1
                field = src[j + 1:k]
                if word not in NAMESPACES or not _FIELD.fullmatch(field):
                    raise ProjectionError("PARSE_ERROR", f"{src[i:k]!r} is not a registered name")
                if word == "build" and field not in BUILD_FIELDS:
                    raise ProjectionError("PARSE_ERROR", f"build.{field} is not a build field")
                toks.append(("name", word + "." + field))
                i = k
            else:
                if word not in FUNCTIONS:
                    raise ProjectionError("PARSE_ERROR", f"{word!r} is not allowed")
                toks.append(("func", word))
                i = j
        else:
            raise ProjectionError("PARSE_ERROR", f"character {ch!r} is not allowed")
    return toks


# ---------------------------------------------------------------- parser ----------------------------------------
class _Parser:
    def __init__(self, toks: list[tuple[str, str]]):
        self.toks = toks
        self.pos = 0
        self.depth = 0

    def peek(self) -> tuple[str, str] | None:
        return self.toks[self.pos] if self.pos < len(self.toks) else None

    def take(self, kind: str, text: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if tok is None or tok[0] != kind or (text is not None and tok[1] != text):
            want = text or kind
            raise ProjectionError("PARSE_ERROR", f"expected {want!r}, found {tok[1] if tok else 'end'!r}")
        self.pos += 1
        return tok

    def enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ProjectionError("PARSE_ERROR", f"nesting deeper than {MAX_DEPTH}")

    def expr(self) -> tuple:
        node = self.term()
        while (tok := self.peek()) in (("op", "+"), ("op", "-")):
            self.pos += 1
            node = ("bin", tok[1], node, self.term())
        return node

    def term(self) -> tuple:
        node = self.unary()
        while (tok := self.peek()) in (("op", "*"), ("op", "/")):
            self.pos += 1
            node = ("bin", tok[1], node, self.unary())
        return node

    def unary(self) -> tuple:
        if self.peek() == ("op", "-"):
            self.pos += 1
            self.enter()
            node = ("neg", self.unary())
            self.depth -= 1
            return node
        return self.primary()

    def primary(self) -> tuple:
        tok = self.peek()
        if tok is None:
            raise ProjectionError("PARSE_ERROR", "unexpected end of formula")
        kind, text = tok
        if kind == "num":
            self.pos += 1
            return ("num", text)
        if kind == "name":
            self.pos += 1
            ns, field = text.split(".", 1)
            return ("name", ns, field)
        if kind == "func":
            self.pos += 1
            self.take("op", "(")
            self.enter()
            args = [self.expr()]
            while self.peek() == ("op", ","):
                self.pos += 1
                args.append(self.expr())
            self.take("op", ")")
            self.depth -= 1
            lo, hi = FUNCTIONS[text]
            if not lo <= len(args) <= hi:
                raise ProjectionError("PARSE_ERROR", f"{text} takes {lo} to {hi} arguments, got {len(args)}")
            if text == "round":
                digits = 0
                if len(args) == 2:
                    if args[1][0] != "num" or not ROUND_DIGITS[0] <= int(args[1][1]) <= ROUND_DIGITS[1]:
                        raise ProjectionError("PARSE_ERROR", "round digits must be a literal from 0 to 6")
                    digits = int(args[1][1])
                return ("round", args[0], digits)
            return ("call", text, tuple(args))
        if tok == ("op", "("):
            self.pos += 1
            self.enter()
            node = self.expr()
            self.take("op", ")")
            self.depth -= 1
            return node
        raise ProjectionError("PARSE_ERROR", f"unexpected {text!r}")


@lru_cache(maxsize=4096)
def parse(formula: str) -> tuple:
    """Parse a registered formula into a tree of tuples. Cached by the formula text (the same key as its SHA-256)."""
    if not isinstance(formula, str):
        raise ProjectionError("PARSE_ERROR", "a formula is a string")
    if len(formula) > MAX_LENGTH:
        raise ProjectionError("PARSE_ERROR", f"longer than {MAX_LENGTH} characters")
    src = "".join(TYPOGRAPHIC.get(ch, ch) for ch in formula)
    p = _Parser(_tokens(src))
    if p.peek() is None:
        raise ProjectionError("PARSE_ERROR", "empty formula")
    node = p.expr()
    if p.peek() is not None:
        raise ProjectionError("PARSE_ERROR", f"unexpected {p.peek()[1]!r}")
    return node


def names(node: tuple) -> set[tuple[str, str]]:
    """Every (namespace, field) a parsed formula reads."""
    kind = node[0]
    if kind == "name":
        return {(node[1], node[2])}
    if kind == "neg":
        return names(node[1])
    if kind == "bin":
        return names(node[2]) | names(node[3])
    if kind == "round":
        return names(node[1])
    if kind == "call":
        out: set[tuple[str, str]] = set()
        for a in node[2]:
            out |= names(a)
        return out
    return set()


# ---------------------------------------------------------------- evaluator -------------------------------------
def evaluate(node: tuple, scope: dict[str, dict[str, Decimal]]) -> Decimal:
    """Walk a parsed tree. `scope` holds four plain maps: b, l, o, build (name -> Decimal)."""
    kind = node[0]
    if kind == "num":
        return Decimal(node[1])
    if kind == "name":
        table = scope.get(node[1], {})
        if node[2] not in table:
            raise ProjectionError("UNKNOWN_NAME", f"{node[1]}.{node[2]} is not in the scope")
        value = table[node[2]]
        if not isinstance(value, Decimal):
            raise ProjectionError("UNKNOWN_NAME", f"{node[1]}.{node[2]} has no value")
        return value
    if kind == "neg":
        return CTX.minus(evaluate(node[1], scope))
    if kind == "bin":
        a = evaluate(node[2], scope)
        b = evaluate(node[3], scope)
        op = node[1]
        if op == "+":
            return CTX.add(a, b)
        if op == "-":
            return CTX.subtract(a, b)
        if op == "*":
            return CTX.multiply(a, b)
        if b.is_zero():
            raise ProjectionError("DIVISION_BY_ZERO", "division by zero")
        try:
            return CTX.divide(a, b)
        except (DivisionByZero, DivisionUndefined) as e:  # pragma: no cover - guarded above
            raise ProjectionError("DIVISION_BY_ZERO", "division by zero") from e
    if kind == "call":
        values = [evaluate(a, scope) for a in node[2]]
        pick = values[0]
        for v in values[1:]:
            if (node[1] == "min" and v < pick) or (node[1] == "max" and v > pick):
                pick = v
        return CTX.plus(pick)
    if kind == "round":
        return round_half_up(evaluate(node[1], scope), node[2])
    raise ProjectionError("PARSE_ERROR", f"unknown node {kind!r}")  # pragma: no cover


def round_half_up(value: Decimal, places: int) -> Decimal:
    """Exact quantise to `places` decimals, ties away from zero."""
    with localcontext(_EXACT):
        return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def run(formula: str, scope: dict[str, dict[str, Decimal]]) -> Decimal:
    return evaluate(parse(formula), scope)
