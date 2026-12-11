"""Counterparty names: take the name out of a bank narration, normalise it, and give each name a party key.

    extract_name("ACH CREDIT NORTHWIND GROCERS REF 81234", reg)  -> "NORTHWIND GROCERS"
    normalise("Northwind Grocers LLC", reg)                      -> "northwind grocers"

Party keys (`PK-0001` …) are what AI tasks and questions see (04 §11.3 "party:PK-0031"). The stored
label-memory key is an HMAC of the normalised name instead (CLAUDE.md §9.2 item 61), see memory.py.

The pack does not define the normalisation rule; this one is recorded under "Defaults used" in PROGRESS.md.
"""

from __future__ import annotations

import re
import unicodedata

from pg.labels.registry import LabelsRegistry

_NON_ALNUM = re.compile(r"[^0-9a-z]+")
_HAS_DIGIT = re.compile(r"\d")


def extract_name(description: str, reg: LabelsRegistry) -> str:
    """The counterparty name as printed: drop the transaction-type prefix and any leading number tokens,
    then keep words up to the first memo keyword or the first token containing a digit."""
    text = " ".join(description.split())
    upper = text.upper()
    for prefix in sorted(reg.narration_prefixes, key=len, reverse=True):
        if upper.startswith((prefix + " ", prefix + ":")) or upper == prefix:   # "ORIG CO NAME:SQUARE INC"
            text = text[len(prefix):].strip()
            break
    tokens = text.split(" ")
    while tokens and _HAS_DIGIT.search(tokens[0]):
        tokens.pop(0)
    kept = []
    for tok in tokens:
        if tok.upper().strip(".,:;") in reg.memo_keywords or _HAS_DIGIT.search(tok):
            break
        kept.append(tok)
    return " ".join(kept)


# The payee an Indian bank prints in the reference column of a transfer, when the narration itself is only the kind of
# transfer ("TO TRANSFER-INB Advance payment to Dealer--"): "CT00HZTCM4 TRANSFER TO 52208386902 Mrs. SRIRENGA SELVI K /"
# or, for a NEFT, "UTR NO: SBIN226028932361--207217 CASA GRAND MABELLE RERA COLLECTIN A". A name must hold a letter;
# "TRANSFER TO 4694614162096 /" prints none, so the narration's name stands (J-2026-41D95A, 2026-12-02).
_TRANSFER_TO = re.compile(r"\bTRANSFER\s+TO\s+\d{6,}\s+(.*?)\s*/?\s*$", re.I)
_UTR_NAME = re.compile(r"\bUTR\s+NO\s*:?\s*\S*?--\s*\d+\s+(.*?)\s*/?\s*$", re.I)
_CARD_POS_PAYEE = re.compile(r"\bdebit\s+card-\s*[A-Z]*POS\d+\s*(.*?)\s*-*\s*$", re.I)   # the shop of a card payment


def reference_payee(*texts: str | None) -> str:
    """The payee printed after "TRANSFER TO <account>", after a NEFT UTR number, or after a debit card's POS number
    ("by debit card-OTHPOS425311214970Avon novelties CHENNAI--"), in the first text that has one; "" when none prints
    a name (then the narration's own name is used)."""
    for text in texts:
        line = " ".join((text or "").split())
        for rx in (_TRANSFER_TO, _UTR_NAME, _CARD_POS_PAYEE):
            m = rx.search(line)
            if m and re.search(r"[A-Za-z]", m.group(1)):
                return m.group(1).strip(" /-")
    return ""


def normalise(name: str, reg: LabelsRegistry) -> str:
    """NFKC, lower case, every non-letter/digit becomes a space, spaces collapsed, legal suffixes dropped."""
    text = unicodedata.normalize("NFKC", name).lower()
    words = _NON_ALNUM.sub(" ", text).split()
    while words and words[-1] in reg.legal_suffixes:
        words.pop()
    return " ".join(words)


def apply_aliases(norm: str, aliases: dict[str, str]) -> str:
    """aliases: normalised alias -> normalised canonical name (from fact-file `alias` entries)."""
    return aliases.get(norm, norm)


def assign_party_keys(normalised_names: set[str]) -> dict[str, str]:
    """Stable per job: sorted names get PK-0001, PK-0002, … The empty name gets PK-NONE."""
    keys = {"": "PK-NONE"} if "" in normalised_names else {}
    for i, name in enumerate(sorted(n for n in normalised_names if n), start=1):
        keys[name] = f"PK-{i:04d}"
    return keys
