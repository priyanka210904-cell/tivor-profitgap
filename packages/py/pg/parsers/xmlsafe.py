"""Safe, lossless loading of client XML (04 §5.4 "Safety"): Tally XML, OFX v2, XBRL and inline XBRL.

1. Refuse any DTD that declares entities (entity bombs, XXE) before a parser sees the text.
2. Decode the bytes ourselves (BOM, declaration, UTF-16 sniff through pg.core.textdecode).
3. Characters XML 1.0 forbids (Tally's `&#4;`) become a visible marker, each reported with its offset.
4. An unescaped `&` (common in bank files) is escaped and reported.
5. Parse with lxml: no network, no DTD loading, no entity resolution, no recovery.

    root, notes = parse(data)        # Refused for hostile documents; etree.XMLSyntaxError for broken ones
    text, notes = clean_text(data)   # the decoded, sanitized text (OFX v1 SGML is not XML: its scanner reads this)
"""

from __future__ import annotations

import re

from lxml import etree

from pg.core.textdecode import decode

XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>")


class Refused(Exception):
    """A hostile document: never read, never expanded."""


def _valid_char(cp: int) -> bool:
    return cp in (0x9, 0xA, 0xD) or 0x20 <= cp <= 0xD7FF or 0xE000 <= cp <= 0xFFFD or 0x10000 <= cp <= 0x10FFFF


def sanitize(text: str, notes: list[str]) -> str:
    if re.search(r"<!DOCTYPE[^>]*\[", text, re.I) or re.search(r"<!ENTITY", text, re.I):
        raise Refused("the file declares XML entities (entity expansion or external entity): refused, never expanded")

    def charref(m):
        s = m.group(1)
        cp = int(s[1:], 16) if s[0] in "xX" else int(s)
        if _valid_char(cp):
            return m.group(0)
        notes.append(f"invalid character reference &#{s}; at offset {m.start()} shown as [U+{cp:04X}]")
        return f"[U+{cp:04X}]"

    text = re.sub(r"&#([xX][0-9a-fA-F]+|[0-9]+);", charref, text)
    out = []
    for i, ch in enumerate(text):
        if _valid_char(ord(ch)):
            out.append(ch)
        else:
            notes.append(f"control character U+{ord(ch):04X} at offset {i} shown as a marker")
            out.append(f"[U+{ord(ch):04X}]")
    text = "".join(out)

    def amp(m):
        notes.append(f"unescaped & at offset {m.start()}")
        return "&amp;"

    return re.sub(r"&(?!(?:[A-Za-z_][\w.\-]*|#[0-9]+|#x[0-9a-fA-F]+);)", amp, text)


def clean_text(data: bytes) -> tuple[str, list[str]]:
    text, info = decode(data)
    notes = list(info.get("uncertain", []))
    return sanitize(text, notes), notes


PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=False,
                         remove_blank_text=False)


def parse(data: bytes):
    text, notes = clean_text(data)
    text = XML_DECL.sub("", text, count=1)
    return etree.fromstring(text.encode("utf-8"), PARSER), notes


def local(tag) -> str:
    """An element's name without its namespace."""
    return etree.QName(tag).localname if isinstance(tag, str) else ""
