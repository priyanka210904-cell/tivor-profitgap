"""File bytes -> text, never silently replacing a character. Ported from the prototype.

Order: byte-order mark, UTF-16, strict UTF-8, then cp1252 vs Mac Roman by plausibility.
Every doubt is returned in `uncertain` (raised as `encoding_uncertain`). Garbled text is flagged, never repaired.
"""

from __future__ import annotations

import codecs
import re

BOMS = [(codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"), (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")]
MOJIBAKE = re.compile("(Ã.|â‚¹|â‚¬|â€[™œ\x9d“”˜¦¢]|Â[\xa0-\xbf]|à¤)")


def decode(data: bytes) -> tuple[str, dict]:
    info: dict = {"encoding": None, "uncertain": []}
    for bom, enc in BOMS:
        if data.startswith(bom):
            info["encoding"] = enc
            return _check(data[len(bom):].decode(enc), info)
    if len(data) >= 4 and data.count(b"\x00") > len(data) // 4:
        info["encoding"] = "utf-16-le" if data[1::2].count(0) > data[0::2].count(0) else "utf-16-be"
        info["uncertain"].append("UTF-16 without a byte-order mark")
        return _check(data.decode(info["encoding"]), info)
    try:
        info["encoding"] = "utf-8"
        return _check(data.decode("utf-8"), info)
    except UnicodeDecodeError as e:
        info["uncertain"].append(f"not UTF-8 (byte {e.start})")
    best = None
    for enc in ("cp1252", "mac_roman"):  # a non-ASCII letter inside a word is plausible; a lone symbol is not
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        score = sum(1 if ch.isalpha() and (text[i - 1:i].isalpha() or text[i + 1:i + 2].isalpha())
                    or ch in " €£¥₹©®°±§¶•–—‘’“”…" else -2
                    for i, ch in enumerate(text) if ord(ch) > 127)
        if best is None or score > best[0]:
            best = (score, enc, text)
    info["encoding"] = best[1]
    info["uncertain"].append(f"old 8-bit encoding chosen by plausibility: {best[1]}")
    return _check(best[2], info)


def _check(text: str, info: dict) -> tuple[str, dict]:
    if "�" in text:
        info["uncertain"].append("replacement character already in the file (data lost before upload)")
    if MOJIBAKE.search(text):
        info["uncertain"].append("garbled text suspected (mojibake)")
    return text, info
