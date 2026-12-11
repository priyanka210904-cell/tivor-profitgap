"""Exact number parsing for printed financial values in delimited / fixed-width text (04 §5.2 step 3, §5.3).

Ported from development-and-testing/prototypes/exact/csv-xml/exact/numparse.py (measured: 0 wrong values on the trap fixtures).

Rules:
- Never float. Every value is a decimal.Decimal built from the printed digits.
- A value is parsed under an explicit decimal convention ('dot' or 'comma'), decided per column from unambiguous
  evidence (infer_convention), then per file, then by the client locale; a single ambiguous token ("1,234") is never
  guessed.
- Grouping must be valid (Western 3-3-3, Indian 2-2-3, or none); invalid grouping ("1,2.00", "5015,45,049.00") is
  rejected. When the client locale names a grouping ("3-3" or "2-2-3"), only that grouping is accepted.
- Sign markers are reported separately from the value; Dr/Cr is reported and never applied.
- Every parse can be compared with the printed digits (roundtrip_ok).

Difference from the prototype: `finish` / `parse` take an optional `grouping` restriction from the locale.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

CURRENCY_SYMBOLS = "₹$€£¥"
CURRENCY_CODES = ["INR", "USD", "EUR", "GBP", "AED", "Rs.", "Rs", "RS.", "RS", "₹."]
# nbsp, narrow nbsp, thin space, figure space, space
SPACE_GROUPERS = "     "
# hyphen-minus, Unicode minus, figure dash, en dash, em dash, small hyphen-minus, fullwidth hyphen-minus
MINUS_CHARS = "-−‒–—﹣－"
NULL_TOKENS = {"", "-", "--", "—", "–", "nil", "NIL", "Nil", "n/a", "N/A", "NA", "null", "NULL", "None"}

_SCI = re.compile(r"^(\d+(?:[.,]\d+)?)[eE]([+-]?\d+)$")


@dataclass
class Num:
    raw: str
    value: Decimal | None = None          # signed value (sign from -, (), trailing -); Dr/Cr NOT applied
    drcr: str | None = None               # 'DR' / 'CR' when printed
    currency: str | None = None
    kind: str = "number"                  # number | percent | sci | null
    convention: str | None = None         # dot | comma
    grouping: str | None = None           # western | indian | space | apostrophe | none
    flags: list = field(default_factory=list)
    ambiguous: bool = False               # convention could not be decided from this token
    body: str = ""                        # digits and separators after decorations were stripped
    neg: bool = False


def normalize_digits(s: str) -> tuple[str, list]:
    flags = []
    out = []
    for ch in s:
        if ch.isdigit() and not ("0" <= ch <= "9"):
            # Devanagari / fullwidth / Arabic-Indic digits -> ASCII, exactly
            out.append(str(unicodedata.digit(ch)))
            if "non_ascii_digits" not in flags:
                flags.append("non_ascii_digits")
        else:
            out.append(ch)
    return "".join(out), flags


def tokenize(raw: str) -> Num | None:
    """Strip sign/currency decorations; return a Num with the bare body, or None if the text is not a number."""
    n = Num(raw=raw)
    s = raw.strip()
    if s in NULL_TOKENS:
        n.kind = "null"
        return n
    s, f = normalize_digits(s)
    n.flags += f
    neg = False
    if s.startswith("'"):                      # Excel text-prefix apostrophe ('00123)
        n.flags.append("leading_apostrophe")
        s = s[1:].strip()
    if s.startswith("="):
        return None                            # formula text, never a number
    if s.startswith("(-)"):                    # Tally "(-)" prefix for negative
        neg = True
        n.flags.append("tally_minus_prefix")
        s = s[3:].strip()
    m = re.match(r"^(.*?)[\s]*\b(DR|Dr|dr|CR|Cr|cr)\.?$", s)   # Dr/Cr suffix
    if m and m.group(1):
        n.drcr = m.group(2).upper()
        s = m.group(1).strip()
    else:
        m = re.match(r"^(DR|Dr|CR|Cr)\.?\s+(.*)$", s)          # Dr/Cr prefix
        if m:
            n.drcr = m.group(1).upper()
            s = m.group(2).strip()

    def strip_currency(t: str) -> str:
        t = t.strip()
        for c in CURRENCY_SYMBOLS:
            if t.startswith(c):
                n.currency = c
                return t[1:].strip()
            if t.endswith(c):
                n.currency = c
                return t[:-1].strip()
        for c in CURRENCY_CODES:
            if t.upper().startswith(c.upper()) and len(t) > len(c) and not t[len(c)].isalpha():
                n.currency = c.rstrip(".").upper()
                return t[len(c):].strip()
            if t.upper().endswith(" " + c.upper()):
                n.currency = c.rstrip(".").upper()
                return t[: -len(c)].strip()
        return t

    markers = 1 if neg else 0
    for _ in range(5):  # decorations nest in any order: $(1,234)  -$1,234  ($ 1,234)  1,234.56-
        before = s
        s = strip_currency(s)
        if s.startswith("(") and s.endswith(")"):
            markers += 1
            n.flags.append("parentheses_negative")
            s = s[1:-1].strip()
        elif s and s[0] in MINUS_CHARS and len(s) > 1:
            if s[0] != "-":
                n.flags.append("unicode_minus")
            markers += 1
            s = s[1:].strip()
        elif s.startswith("+"):
            s = s[1:].strip()
        elif s and s[-1] in MINUS_CHARS and len(s) > 1:
            markers += 1
            n.flags.append("trailing_minus")
            s = s[:-1].strip()
        if s == before:
            break
    if markers > 1:
        n.flags.append("double_negative_marker")  # e.g. (-100): never resolved by guessing
    neg = markers > 0
    if s.endswith("%"):
        n.kind = "percent"
        s = s[:-1].strip()
    if not s:
        return None
    if _SCI.match(s):
        n.kind = "sci"
        n.flags.append("scientific_notation")
        n.body, n.neg = s, neg
        return n
    if not re.fullmatch(r"[0-9.,'" + SPACE_GROUPERS + r"]+", s) or not re.search(r"\d", s):
        return None
    if not s[0].isdigit() and s[0] not in ".,":
        return None
    n.body, n.neg = s, neg
    return n


def _valid_groups(groups: list[str], allowed: str | None = None) -> str | None:
    """groups = integer part split by the group separator. Return the grouping style, or None if invalid.
    allowed: None (Western or Indian), "3-3" (Western only) or "2-2-3" (Indian only)."""
    if len(groups) == 1:
        return "none"
    if not all(g.isdigit() for g in groups):
        return None
    first, rest = groups[0], groups[1:]
    western = 1 <= len(first) <= 3 and all(len(g) == 3 for g in rest)
    # Indian: last group 3, the ones before it 2, the first 1-2
    indian = 1 <= len(first) <= 2 and all(len(g) == 2 for g in rest[:-1]) and len(rest[-1]) == 3
    if allowed == "3-3":
        return "western" if western else None
    if allowed == "2-2-3":
        return "indian" if indian else None
    if western:
        return "western"
    if indian:
        return "indian"
    return None


def evidence(body: str) -> str | None:
    """What a single token proves about the decimal convention: 'dot', 'comma' or None (ambiguous)."""
    has_dot, has_comma = "." in body, "," in body
    if has_dot and has_comma:
        return "dot" if body.rfind(".") > body.rfind(",") else "comma"
    for sep, conv, other in ((".", "dot", "comma"), (",", "comma", "dot")):
        if body.count(sep) > 1:
            return other            # a repeated separator can only be grouping
        if body.count(sep) == 1:
            after = body.split(sep)[1]
            if len(after) != 3:
                return conv         # 1-2 or 4+ digits after: must be decimal
            before = body.split(sep)[0].replace("'", "")
            if before in ("0", "") or before.startswith("0"):
                return conv         # 0,123 / .123 cannot be grouping
            return None             # "1,234" or "1.234": ambiguous
    return None


def finish(n: Num, convention: str, grouping: str | None = None) -> Num:
    """Turn a tokenized Num into an exact Decimal under the given convention (and optional locale grouping)."""
    if n.kind == "null":
        return n
    body, neg = n.body, n.neg
    if n.kind == "sci":
        b = body.replace(",", ".") if convention == "comma" else body
        try:
            v = Decimal(b)
        except InvalidOperation:
            n.flags.append("unparseable")
            return n
        n.value = -v if neg else v
        n.convention = convention
        return n
    dec_sep, grp_sep = (".", ",") if convention == "dot" else (",", ".")
    s = body
    style = None
    for sp in SPACE_GROUPERS + "'":
        if sp in s:
            style = "apostrophe" if sp == "'" else "space"
            if grp_sep in s:
                n.flags.append("mixed_group_separators")
                return n
            s = s.replace(sp, grp_sep)
    if s.count(dec_sep) > 1:
        n.flags.append("multiple_decimal_separators")
        return n
    if dec_sep in s:
        int_part, frac = s.split(dec_sep)
        if grp_sep in frac or not frac.isdigit():
            n.flags.append("bad_fraction")
            return n
    else:
        int_part, frac = s, ""
    if int_part == "":
        int_part = "0"
        n.flags.append("no_leading_digit")
    groups = int_part.split(grp_sep)
    g = _valid_groups(groups, grouping)
    if g is None:
        n.flags.append("invalid_grouping")
        return n
    n.grouping = (style or g) if g != "none" else "none"
    digits = "".join(groups) + ("." + frac if frac else "")
    if len("".join(groups)) > 1 and "".join(groups).startswith("0") and n.grouping == "none":
        n.flags.append("leading_zero")
    v = Decimal(digits)
    n.value = -v if neg else v
    n.convention = convention
    return n


def infer_convention(tokens: list[str]) -> tuple[str | None, dict]:
    """Decide a column's decimal convention from all its tokens. Returns (convention or None, votes)."""
    votes = {"dot": 0, "comma": 0, "ambiguous": 0}
    for t in tokens:
        n = tokenize(t)
        if n is None or n.kind == "null":
            continue
        body = _SCI.match(n.body).group(1) if n.kind == "sci" else n.body
        e = evidence(body)
        votes[e or "ambiguous"] += 1
    if votes["dot"] and votes["comma"]:
        return None, {**votes, "conflict": True}
    if votes["dot"]:
        return "dot", votes
    if votes["comma"]:
        return "comma", votes
    return None, votes  # nothing decisive (all integers or all ambiguous)


def parse(raw: str, convention: str | None, grouping: str | None = None) -> Num | None:
    n = tokenize(raw)
    if n is None or n.kind == "null":
        return n
    e = evidence(_SCI.match(n.body).group(1) if n.kind == "sci" else n.body)
    if convention is None:
        if e is None and re.search(r"[.,]", n.body):
            n.ambiguous = True
            n.flags.append("ambiguous_decimal_convention")
            return n
        convention = e or "dot"
    elif e is not None and e != convention:
        n.flags.append("convention_conflict")
        return n
    return finish(n, convention, grouping)


def roundtrip_ok(n: Num) -> bool:
    """The digits in the printed text (minus leading zeros) must equal the digits of the parsed value."""
    if n.value is None:
        return False
    if n.kind == "sci":
        return True
    raw_digits = re.sub(r"[^0-9]", "", normalize_digits(n.raw)[0])
    val_digits = re.sub(r"[^0-9]", "", format(abs(n.value), "f"))
    return raw_digits.lstrip("0") == val_digits.lstrip("0") or (raw_digits.strip("0") == "" and n.value == 0)
