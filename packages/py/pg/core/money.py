"""Money: how Tivor holds and reads a money value (CLAUDE.md §2.1 N3, §3.3, §9.2 item 1). The only money module.

Reading printed text (the readers of step 4 use this grammar, ported from the prototype):
- Never a float: the value is a Decimal built from the printed digits.
- The decimal style (dot or comma) is decided for a whole column, never per cell (`infer_convention`, then `parse`).
- Grouping must be valid: 3-3, Indian 2-2-3, or none.
- Dr/Cr is noted, not applied. A dash or blank is "no value", never 0.
- If a value cannot be proved, `problem` holds the flag code and `value` stays None.
- `scaled` applies the file's printed scale (units, thousands, millions, lakhs, crores).

Holding a value (`Money`) and reading one amount on its own (`parse_money`, which raises instead of guessing):
- `value`: exact Decimal in major units (dollars, rupees). Never a float.
- `printed`: the exact text from the file, e.g. "45,049.00 Dr".
- `scale_factor`: how the file printed it (units, thousands, millions, lakhs, crores).
- In JSON the value travels as a string: "45049.00".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from pg.core import decimal_ctx  # noqa: F401

SCALES = {"units": 0, "thousands": 3, "millions": 6, "lakhs": 5, "crores": 7}
CURRENCY_SYMBOLS = "₹$€£¥"
CURRENCY_CODES = ["INR", "USD", "EUR", "GBP", "AED", "Rs.", "Rs", "RS.", "RS"]
SPACE_GROUPERS = "     "
MINUS_CHARS = "-−‒–—﹣－"
NULL_TOKENS = {"", "-", "--", "—", "–", "nil", "NIL", "Nil", "n/a", "N/A", "NA", "null", "NULL", "None"}
SCI = re.compile(r"^(\d+(?:[.,]\d+)?)[eE]([+-]?\d+)$")
FLOAT_NOISE = re.compile(r"[.,]\d*(0{5,}|9{5,})\d{1,4}$|[.,]\d{9,}$")


@dataclass
class Num:
    raw: str
    value: Decimal | None = None
    kind: str = "number"            # number | percent | sci | null
    drcr: str | None = None
    problem: str | None = None      # flag code when the value is not proved
    body: str = ""
    negative: bool = False


def _ascii_digits(s: str) -> str:
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not "0" <= c <= "9" else c for c in s)


def _strip_currency(t: str) -> str:
    t = t.strip()
    for c in CURRENCY_SYMBOLS:
        if t.startswith(c):
            return t[1:].strip()
        if t.endswith(c):
            return t[:-1].strip()
    for c in CURRENCY_CODES:
        if t.upper().startswith(c.upper()) and len(t) > len(c) and not t[len(c)].isalpha():
            return t[len(c):].strip()
        if t.upper().endswith(" " + c.upper()):
            return t[: -len(c)].strip()
    return t


def tokenize(raw: str) -> Num | None:
    """Strip signs and currency. None = not a number at all."""
    n = Num(raw=raw)
    s = _ascii_digits(raw.strip())
    if s in NULL_TOKENS:
        n.kind = "null"
        return n
    if s.startswith("="):
        return None
    s = s.lstrip("'")
    signs = 0
    if s.startswith("(-)"):
        signs, s = 1, s[3:].strip()
    m = re.match(r"^(.*?)\s*\b(DR|Dr|dr|CR|Cr|cr)\.?$", s)
    if m and m.group(1):
        n.drcr, s = m.group(2).upper(), m.group(1).strip()
    elif m := re.match(r"^(DR|Dr|CR|Cr)\.?\s+(.*)$", s):
        n.drcr, s = m.group(1).upper(), m.group(2).strip()
    for _ in range(5):  # decorations nest in any order: $(1,234)  -$1,234  1,234.56-
        before = s
        s = _strip_currency(s)
        if s.startswith("(") and s.endswith(")"):
            signs, s = signs + 1, s[1:-1].strip()
        elif s and s[0] in MINUS_CHARS and len(s) > 1:
            signs, s = signs + 1, s[1:].strip()
        elif s.startswith("+"):
            s = s[1:].strip()
        elif s and s[-1] in MINUS_CHARS and len(s) > 1:
            signs, s = signs + 1, s[:-1].strip()
        if s == before:
            break
    if signs > 1:
        n.problem = "sign_mismatch"
    n.negative = signs > 0
    if s.endswith("%"):
        n.kind, s = "percent", s[:-1].strip()
    if not s:
        return None
    if SCI.match(s):
        n.kind, n.body = "sci", s
        return n
    if not re.fullmatch(r"[0-9.,'" + SPACE_GROUPERS + r"]+", s) or not re.search(r"\d", s):
        return None
    if not s[0].isdigit() and s[0] not in ".,":
        return None
    n.body = s
    return n


def _grouping_ok(groups: list[str]) -> bool:
    if len(groups) == 1:
        return True
    if not (1 <= len(groups[0]) <= 3 and groups[0].isdigit()):
        return False
    rest = groups[1:]
    western = all(len(g) == 3 and g.isdigit() for g in rest)
    indian = len(groups[0]) <= 2 and all(len(g) == 2 and g.isdigit() for g in rest[:-1]) and len(rest[-1]) == 3
    return western or indian


def evidence(body: str) -> str | None:
    """What one token proves about the decimal style: 'dot', 'comma' or None (ambiguous, e.g. "1,234")."""
    if "." in body and "," in body:
        return "dot" if body.rfind(".") > body.rfind(",") else "comma"
    for sep, conv, other in ((".", "dot", "comma"), (",", "comma", "dot")):
        if body.count(sep) > 1:
            return other
        if body.count(sep) == 1:
            before, after = body.split(sep)
            if len(after) != 3 or before.replace("'", "") in ("0", "") or before.startswith("0"):
                return conv
            return None
    return None


def infer_convention(tokens: list[str]) -> str | None:
    """The column's decimal style from all its tokens; None if nothing decides it or tokens conflict."""
    votes = set()
    for t in tokens:
        n = tokenize(t)
        if n and n.kind != "null":
            e = evidence(SCI.match(n.body).group(1) if n.kind == "sci" else n.body)
            if e:
                votes.add(e)
    return votes.pop() if len(votes) == 1 else None


def parse(raw: str, convention: str | None) -> Num | None:
    """None = not a number; kind 'null' = dash/blank; else value set, or problem says why not."""
    n = tokenize(raw)
    if n is None or n.kind == "null" or n.problem:
        return n
    if n.kind == "sci":
        n.problem = "pre_upload_damage"  # scientific notation: digits were lost before upload
        return n
    e = evidence(n.body)
    if convention is None:
        if e is None and re.search(r"[.,]", n.body):
            n.problem = "decimal_style_ambiguous"
            return n
        convention = e or "dot"
    elif e is not None and e != convention:
        n.problem = "decimal_style_ambiguous"
        return n
    dec, grp = (".", ",") if convention == "dot" else (",", ".")
    s = n.body
    for sp in SPACE_GROUPERS + "'":
        if sp in s:
            if grp in s:
                n.problem = "grouping_invalid"
                return n
            s = s.replace(sp, grp)
    if s.count(dec) > 1:
        n.problem = "grouping_invalid"
        return n
    int_part, _, frac = s.partition(dec)
    if (frac and not frac.isdigit()) or not _grouping_ok((int_part or "0").split(grp)):
        n.problem = "grouping_invalid"
        return n
    value = Decimal((int_part.replace(grp, "") or "0") + ("." + frac if frac else ""))
    digits_printed = re.sub(r"\D", "", _ascii_digits(raw)).lstrip("0")
    digits_parsed = re.sub(r"\D", "", format(value, "f")).lstrip("0")
    if digits_printed != digits_parsed:
        n.problem = "unknown_with_money"  # the digits did not round-trip
        return n
    if FLOAT_NOISE.search(n.body):
        n.problem = "pre_upload_damage"   # float noise written as text: the printed value is unknown
        return n
    n.value = -value if n.negative else value
    return n


def scaled(value: Decimal, scale: str) -> Decimal:
    """The value in units. Multiplied, not scaleb: scaleb keeps the exponent, so str() printed "8.7632E+7" for
    87,632 thousand (recipe rework batch 3, 2026-11-13); the product prints as plain digits."""
    return value * (Decimal(10) ** SCALES[scale])


# ---- holding a value, and reading one amount on its own ----
SCALE_FACTORS = ("units", "thousands", "millions", "lakhs", "crores")
CURRENCIES = ("INR", "USD")


@dataclass(frozen=True)
class Money:
    value: Decimal
    printed: str
    scale_factor: str
    currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, Decimal):
            raise TypeError("Money.value must be a Decimal, never a float or int")
        if self.scale_factor not in SCALE_FACTORS:
            raise ValueError(f"unknown scale_factor {self.scale_factor!r}")
        if self.currency not in CURRENCIES:
            raise ValueError(f"unknown currency {self.currency!r}")

    def to_json(self) -> dict[str, str]:
        return {"value": str(self.value), "printed": self.printed,
                "scale_factor": self.scale_factor, "currency": self.currency}


class MoneyParseError(ValueError):
    """The printed text is not an amount Tivor can read exactly. The value stays blank and flagged (N5)."""


SCALE_MULTIPLIERS = {"units": Decimal(1), "thousands": Decimal(1000), "millions": Decimal(10) ** 6,
                     "lakhs": Decimal(10) ** 5, "crores": Decimal(10) ** 7}
GROUPINGS = {"3-3": "western", "2-2-3": "indian"}


def parse_money(printed: str, *, currency: str, grouping: str | None = None, decimal: str = ".",
                scale_factor: str = "units", dr_positive: bool = True) -> Money:
    """Read a printed amount exactly: Western/Indian grouping, (brackets), trailing minus, Unicode minus, Dr/Cr,
    currency symbols. `grouping` ("3-3" | "2-2-3") restricts the grouping to the client's locale; `decimal`
    ("." | ",") is the decimal mark. Dr/Cr: Dr positive unless `dr_positive` is False. Scale is applied:
    value = printed value x scale (the printed text is kept). Raises MoneyParseError instead of guessing."""
    from pg.standins.csv_numparse import parse, roundtrip_ok

    if decimal not in (".", ","):
        raise ValueError("decimal must be '.' or ','")
    n = parse(printed, "dot" if decimal == "." else "comma", GROUPINGS.get(grouping or "", None) and grouping)
    if n is None or n.kind == "null" or n.value is None or n.ambiguous or not roundtrip_ok(n):
        raise MoneyParseError(f"not an exact amount: {printed!r}")
    value = n.value
    if n.drcr:
        value = abs(value) if (n.drcr == "DR") == dr_positive else -abs(value)
    return Money(value * SCALE_MULTIPLIERS[scale_factor], printed, scale_factor, currency)
