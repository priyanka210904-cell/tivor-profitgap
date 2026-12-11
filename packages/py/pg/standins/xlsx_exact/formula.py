"""
pg.standins.xlsx_exact.formula (ported from development-and-testing/prototypes/exact/excel/xlexact/formula.py).
Small exact formula engine (Decimal arithmetic) for the formulas that hold accounting totals:
+ - * / ^ %, unary minus, parentheses, cell refs, ranges, cross-sheet refs,
SUM, SUBTOTAL(9|109), ROUND, ROUNDUP, ROUNDDOWN, ABS, MIN, MAX, COUNT, AVERAGE, SUMPRODUCT(1-2 ranges), IF (numeric compare).
Anything else -> Unsupported (the cell is reported as 'not independently recomputed').

Also builds, for every formula, the set of *leaf* constant cells it depends on and how many
distinct paths reach each leaf (a leaf reached twice = the same number counted twice).
"""
import re
from decimal import Decimal, ROUND_HALF_UP, ROUND_UP, ROUND_DOWN

# Precision: the caller (pg.standins.xlsx_exact.read) runs everything inside pg.core.decimal_ctx.wide_context() (50 digits);
# the prototype set the global context instead.

from .core import col2num, num2col


class Unsupported(Exception):
    pass


TOK = re.compile(r"""
 (?P<ws>\s+)
|(?P<str>"(?:[^"]|"")*")
|(?P<ref>(?:(?:'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)
|(?P<num>\d+(?:\.\d*)?(?:[Ee][+-]?\d+)?|\.\d+)
|(?P<func>[A-Za-z_][\w.]*)\s*\(
|(?P<op><=|>=|<>|[-+*/^&=<>%(),:])
|(?P<name>[A-Za-z_\\][\w.]*)
|(?P<ext>\[\d+\])
""", re.X)


def tokenize(f):
    s = f[1:] if f.startswith("=") else f
    out, i = [], 0
    while i < len(s):
        m = TOK.match(s, i)
        if not m:
            raise Unsupported(f"cannot tokenize at {s[i:i+10]!r}")
        i = m.end()
        k = m.lastgroup
        if k == "ws":
            continue
        if k == "ext":
            raise Unsupported("external workbook reference")
        out.append((k, m.group(k) if k != "func" else m.group("func").upper()))
    return out


def parse_ref(tok, cur_sheet):
    sheet = cur_sheet
    if "!" in tok:
        sheet, tok = tok.rsplit("!", 1)
        if sheet.startswith("'"):
            sheet = sheet[1:-1].replace("''", "'")
    tok = tok.replace("$", "")
    a, _, b = tok.partition(":")
    m1 = re.fullmatch(r"([A-Z]+)(\d+)", a)
    c1, r1 = col2num(m1.group(1)), int(m1.group(2))
    if b:
        m2 = re.fullmatch(r"([A-Z]+)(\d+)", b)
        c2, r2 = col2num(m2.group(1)), int(m2.group(2))
    else:
        c2, r2 = c1, r1
    return sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


class Parser:
    """Pratt parser -> AST tuples."""
    PREC = {"=": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "<>": 1, "&": 2, "+": 3, "-": 3, "*": 4, "/": 4, "^": 5}

    def __init__(self, toks, sheet):
        self.t, self.i, self.sheet = toks, 0, sheet

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek(); self.i += 1; return tok

    def parse(self):
        e = self.expr(0)
        if self.i != len(self.t):
            raise Unsupported(f"trailing tokens {self.t[self.i:]}")
        return e

    def expr(self, minp):
        left = self.unary()
        while True:
            k, v = self.peek()
            if k == "op" and v == "%":
                self.take(); left = ("pct", left); continue
            if k != "op" or v not in self.PREC or self.PREC[v] < minp:
                return left
            self.take()
            p = self.PREC[v]
            right = self.expr(p + (0 if v == "^" else 1))
            left = ("bin", v, left, right)

    def unary(self):
        k, v = self.peek()
        if k == "op" and v in "+-":
            self.take()
            e = self.unary()
            return ("neg", e) if v == "-" else e
        return self.atom()

    def atom(self):
        k, v = self.take()
        if k == "num":
            return ("num", Decimal(v))
        if k == "str":
            return ("str", v[1:-1].replace('""', '"'))
        if k == "ref":
            return ("ref",) + parse_ref(v, self.sheet)
        if k == "op" and v == "(":
            e = self.expr(0)
            if self.take() != ("op", ")"):
                raise Unsupported("missing )")
            return e
        if k == "func":
            args = []
            if self.peek() == ("op", ")"):
                self.take(); return ("fn", v, args)
            while True:
                if self.peek() == ("op", ","):
                    args.append(("blank",))
                else:
                    args.append(self.expr(0))
                k2, v2 = self.take()
                if (k2, v2) == ("op", ")"):
                    break
                if (k2, v2) != ("op", ","):
                    raise Unsupported("bad arg list")
            return ("fn", v, args)
        if k == "name":
            if v.upper() in ("TRUE", "FALSE"):
                return ("num", Decimal(1 if v.upper() == "TRUE" else 0))
            raise Unsupported(f"defined name {v}")
        raise Unsupported(f"unexpected token {k} {v}")


class Engine:
    def __init__(self, wb):
        self.wb = wb
        self.cache = {}
        self.ast = {}
        self.unsupported = {}

    # value of a cell as Excel would use it in arithmetic
    def leaf_value(self, sheet, ref):
        c = self.wb.get(sheet, ref)
        if c is None:
            return None
        if c.get("formula"):
            return self.eval_cell(sheet, ref)
        if c["kind"] == "number":
            return Decimal(c["value15"])   # the value as typed (15 significant digits), not the binary-float noise
        if c["kind"] == "date":
            return Decimal(c.get("serial") or 0)
        if c["kind"] == "bool":
            return Decimal(1 if c["value"] else 0)
        if c["kind"] == "text":
            return ("text", c["value"])
        if c["kind"] == "error":
            return ("error", c["value"])
        return None

    def get_ast(self, sheet, ref):
        k = (sheet, ref)
        if k not in self.ast:
            c = self.wb.get(sheet, ref)
            try:
                self.ast[k] = Parser(tokenize(c["formula"]), sheet).parse()
            except Unsupported as e:
                self.ast[k] = None
                self.unsupported[k] = str(e)
        return self.ast[k]

    def eval_cell(self, sheet, ref, stack=()):
        k = (sheet, ref)
        if k in self.cache:
            return self.cache[k]
        if k in stack:
            raise Unsupported("circular reference")
        a = self.get_ast(sheet, ref)
        if a is None:
            raise Unsupported(self.unsupported[k])
        v = self.ev(a, stack + (k,))
        self.cache[k] = v
        return v

    def cells_in(self, node):
        _, sh, r1, c1, r2, c2 = node
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                yield sh, f"{num2col(c)}{r}"

    def _scalar(self, node, stack):
        v = self.ev(node, stack)
        if isinstance(v, list):
            if len(v) == 1:
                v = v[0]
            else:
                raise Unsupported("range used as scalar")
        if v is None:
            return Decimal(0)
        if isinstance(v, tuple):
            if v[0] == "text":
                from .core import parse_text_number
                tn = parse_text_number(v[1])
                if tn is None:
                    raise Unsupported("#VALUE! text in arithmetic")
                return tn[0]  # Excel coerces numeric text in + - * /
            raise Unsupported(f"error {v[1]}")
        return v

    def ev(self, n, stack):
        t = n[0]
        if t == "num":
            return n[1]
        if t == "str":
            return ("text", n[1])
        if t == "blank":
            return None
        if t == "ref":
            vals = []
            for sh, rf in self.cells_in(n):
                if (sh, rf) in stack:
                    raise Unsupported("circular reference")
                c = self.wb.get(sh, rf)
                if c is not None and c.get("formula"):
                    vals.append(self.eval_cell(sh, rf, stack))
                else:
                    vals.append(self.leaf_value(sh, rf))
            return vals if (n[2], n[3]) != (n[4], n[5]) else vals[0]
        if t == "neg":
            return -self._scalar(n[1], stack)
        if t == "pct":
            return self._scalar(n[1], stack) / 100
        if t == "bin":
            op = n[1]
            a, b = self._scalar(n[2], stack), self._scalar(n[3], stack)
            if op == "+": return a + b
            if op == "-": return a - b
            if op == "*": return a * b
            if op == "/":
                if b == 0: raise Unsupported("#DIV/0!")
                return a / b
            if op == "^":
                if b != b.to_integral():
                    raise Unsupported("non-integer power (no exact Decimal result)")  # prototype used float here
                return a ** int(b)
            if op in ("=", "<", ">", "<=", ">=", "<>"):
                return Decimal(int({"=": a == b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b, "<>": a != b}[op]))
            raise Unsupported(f"operator {op}")
        if t == "fn":
            return self.fn(n[1], n[2], stack)
        raise Unsupported(t)

    def _nums(self, args, stack, direct_text=True):
        out = []
        for a in args:
            v = self.ev(a, stack)
            vs = v if isinstance(v, list) else [v]
            from_range = isinstance(v, list) or a[0] == "ref"
            for x in vs:
                if x is None:
                    continue
                if isinstance(x, tuple):
                    if x[0] == "error":
                        raise Unsupported(f"error {x[1]}")
                    if from_range:
                        continue  # SUM ignores text (incl. numbers stored as text) in ranges
                    from .core import parse_text_number
                    tn = parse_text_number(x[1])
                    if tn: out.append(tn[0])
                    continue
                out.append(x)
        return out

    def fn(self, name, args, stack):
        if name in ("SUM",):
            return sum(self._nums(args, stack), Decimal(0))
        if name == "SUBTOTAL":
            k = int(self._scalar(args[0], stack))
            if k not in (9, 109):
                raise Unsupported(f"SUBTOTAL {k}")
            # SUBTOTAL skips other SUBTOTAL cells in its range
            tot = Decimal(0)
            for a in args[1:]:
                for sh, rf in (self.cells_in(a) if a[0] == "ref" else []):
                    c = self.wb.get(sh, rf)
                    if c is None: continue
                    if c.get("formula") and "SUBTOTAL" in c["formula"].upper(): continue
                    if k == 109 and "hidden_row" in c.get("flags", []): continue
                    v = self.leaf_value(sh, rf)
                    if isinstance(v, Decimal): tot += v
            return tot
        if name in ("ROUND", "ROUNDUP", "ROUNDDOWN"):
            v = self._scalar(args[0], stack)
            d = int(self._scalar(args[1], stack)) if len(args) > 1 else 0
            mode = {"ROUND": ROUND_HALF_UP, "ROUNDUP": ROUND_UP, "ROUNDDOWN": ROUND_DOWN}[name]
            return v.quantize(Decimal(1).scaleb(-d), rounding=mode) if d >= 0 else \
                (v.scaleb(d).quantize(Decimal(1), rounding=mode)).scaleb(-d)
        if name == "ABS":
            return abs(self._scalar(args[0], stack))
        if name in ("MIN", "MAX"):
            xs = self._nums(args, stack)
            return (min if name == "MIN" else max)(xs) if xs else Decimal(0)
        if name == "COUNT":
            return Decimal(len(self._nums(args, stack)))
        if name == "AVERAGE":
            xs = self._nums(args, stack)
            if not xs: raise Unsupported("#DIV/0!")
            return sum(xs, Decimal(0)) / len(xs)
        if name == "IF":
            c = self._scalar(args[0], stack)
            br = args[1] if c != 0 else (args[2] if len(args) > 2 else ("num", Decimal(0)))
            return self._scalar(br, stack)
        if name == "SUMPRODUCT":
            vs = [self.ev(a, stack) for a in args]
            vs = [v if isinstance(v, list) else [v] for v in vs]
            tot = Decimal(0)
            for row in zip(*vs):
                p = Decimal(1)
                for x in row:
                    p *= x if isinstance(x, Decimal) else Decimal(0)
                tot += p
            return tot
        raise Unsupported(f"function {name}")

    # ---------- dependency paths ----------
    def leaf_paths(self, sheet, ref, stack=()):
        """dict leaf(sheet,ref) -> number of distinct additive paths. Only follows + - SUM SUBTOTAL
        and scalar multiplication; returns None when the formula is not a pure aggregate."""
        a = self.get_ast(sheet, ref)
        if a is None:
            return None
        out = {}

        def add(d, mult=1):
            for k, v in d.items():
                out[k] = out.get(k, 0) + v * mult

        def walk(n, st):
            t = n[0]
            if t in ("num", "blank", "str"):
                return {}
            if t == "neg" or t == "pct":
                return walk(n[1], st)
            if t == "bin" and n[1] in "+-*/":
                l, r = walk(n[2], st), walk(n[3], st)
                if l is None or r is None:
                    return None
                d = dict(l)
                for k, v in r.items():
                    d[k] = d.get(k, 0) + v
                return d
            if t == "fn" and n[1] in ("SUM", "SUBTOTAL", "ROUND"):
                d = {}
                for x in (n[2][1:] if n[1] == "SUBTOTAL" else n[2][:1] if n[1] == "ROUND" else n[2]):
                    w = walk(x, st + (("__subtotal__",),) if n[1] == "SUBTOTAL" else st)
                    if w is None:
                        return None
                    for k, v in w.items():
                        d[k] = d.get(k, 0) + v
                return d
            if t == "ref":
                d = {}
                for sh, rf in self.cells_in(n):
                    c = self.wb.get(sh, rf)
                    if c is None:
                        continue
                    if c.get("formula"):
                        if ("__subtotal__",) in st and "SUBTOTAL" in c["formula"].upper():
                            continue  # SUBTOTAL ignores nested SUBTOTALs - not a double count
                        if (sh, rf) in st:
                            return None
                        if self.get_ast(sh, rf) is None:
                            return None
                        sub = walk(self.get_ast(sh, rf), st + ((sh, rf),))
                        if sub is None:
                            return None
                        for k, v in sub.items():
                            d[k] = d.get(k, 0) + v
                    elif c["kind"] in ("number",):
                        d[(sh, rf)] = d.get((sh, rf), 0) + 1
                return d
            return None

        return walk(a, ((sheet, ref),))


def node_paths(engine, sheet, ref):
    """Count additive paths to every node (formula or constant) under a formula.
    Returns {node: count} or None if the formula is not a pure aggregate."""
    counts = {}

    def refs_of(sh, rf):
        a = engine.get_ast(sh, rf)
        if a is None:
            return None
        out = []
        ok = [True]

        def walk(n, in_sub=False):
            t = n[0]
            if t in ("num", "blank", "str"):
                return
            if t in ("neg", "pct"):
                return walk(n[1], in_sub)
            if t == "bin" and n[1] in "+-*/":
                walk(n[2], in_sub); walk(n[3], in_sub); return
            if t == "fn" and n[1] in ("SUM", "SUBTOTAL", "ROUND"):
                args = n[2][1:] if n[1] == "SUBTOTAL" else n[2][:1] if n[1] == "ROUND" else n[2]
                for x in args:
                    walk(x, in_sub or n[1] == "SUBTOTAL")
                return
            if t == "ref":
                for k in engine.cells_in(n):
                    c = engine.wb.get(*k)
                    if c is None:
                        continue
                    if in_sub and c.get("formula") and "SUBTOTAL" in c["formula"].upper():
                        continue
                    if c.get("formula") or c["kind"] == "number":
                        out.append(k)
                return
            ok[0] = False
        walk(a)
        return out if ok[0] else None

    def visit(k, stack):
        if k in stack:
            raise ValueError("cycle")
        rs = refs_of(*k)
        if rs is None:
            raise ValueError("not aggregate")
        for x in rs:
            counts[x] = counts.get(x, 0) + 1
            c = engine.wb.get(*x)
            if c.get("formula"):
                visit(x, stack + (k,))
    try:
        visit((sheet, ref), ())
    except ValueError:
        return None
    return counts


def topmost_duplicates(engine, sheet, ref):
    counts = node_paths(engine, sheet, ref)
    if not counts:
        return []
    dup = {k for k, v in counts.items() if v >= 2}
    # drop nodes that sit underneath another duplicated formula node
    under = set()
    for k in dup:
        c = engine.wb.get(*k)
        if c.get("formula"):
            sub = node_paths(engine, *k) or {}
            under |= set(sub)
    return [(k, counts[k]) for k in dup if k not in under]
