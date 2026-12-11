"""Bytes -> text for the exact CSV/TSV/TXT reader (04 §5.2 step 2, §5.3 "Encoding"). Never replaces a character.

Ported from development-and-testing/prototypes/exact/csv-xml/exact/textdecode.py. Order: BOM -> BOM-less UTF-16 test -> strict UTF-8 ->
cp1252 vs Mac Roman by plausibility score (near ties reported). Every decode is strict: there is no
errors="replace" anywhere.

Differences from the prototype (on purpose):
- No `declared` encoding argument (the product reader has no declared-encoding hint).
- Mojibake is detected and reported, but never repaired: the printed characters stay the characters in the file
  (04 §6.4 "there is no flag for corrected value"). The repair being available is reported in the note.
- A strict decode that fails after a BOM or in the UTF-16 test falls through to the next rule instead of raising.

Returns (text, info). info["notes"] are (kind, detail) pairs; kind is one of:
  "encoding_uncertain" | "pre_upload_damage" | "info". The caller maps them to 04 §6.4 codes.
"""

from __future__ import annotations

import codecs
import re

BOMS = [
    (codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be"),
]
# Typical mojibake: UTF-8 bytes decoded as cp1252 and re-saved as UTF-8
MOJIBAKE = re.compile("(Ã.|â‚¹|â‚¬|â€[™œ\x9d“”˜¦¢]|Â[\xa0-\xbf]|à¤|ï»¿)")


def decode(data: bytes) -> tuple[str, dict]:
    info: dict = {"bom": None, "encoding": None, "notes": []}
    for bom, enc in BOMS:
        if data.startswith(bom):
            try:
                text = data[len(bom):].decode(enc)  # strict
            except UnicodeDecodeError as e:
                info["notes"].append(("encoding_uncertain", f"{enc} byte-order mark present but the bytes after it are "
                                                            f"not valid {enc} (byte {e.start})"))
                break
            info["bom"] = enc
            info["encoding"] = enc
            return _post(text, info)
    # BOM-less UTF-16: many NULs at odd or even positions
    if len(data) >= 4 and data.count(b"\x00") > len(data) // 4:
        even = data[0::2].count(0)
        odd = data[1::2].count(0)
        enc = "utf-16-le" if odd > even else "utf-16-be"
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            pass
        else:
            info["encoding"] = enc
            info["notes"].append(("encoding_uncertain", f"UTF-16 without a byte-order mark; read as {enc}"))
            return _post(text, info)
    try:
        text = data.decode("utf-8")
        info["encoding"] = "utf-8" if any(b > 127 for b in data) else "ascii"
        return _post(text, info)
    except UnicodeDecodeError as e:
        first_bad = e.start
    # Legacy 8-bit. cp1252 vs mac_roman cannot be proven from bytes alone, so score plausibility:
    # a non-ASCII letter inside a word (Café, Müller) is plausible; a lone accented capital between
    # delimiters (',Ê,' = Mac Roman NBSP 0xCA read as cp1252) is not. Excel for Mac 'CSV file format'
    # writes Mac Roman (measured in the prototype: Excel 16.113.3 wrote 0xCA for NBSP).
    cands = []
    for enc in ("cp1252", "mac_roman"):
        try:
            t = data.decode(enc)
        except UnicodeDecodeError:
            continue
        score = 0
        for m in re.finditer(r"[^\x00-\x7f]", t):
            i = m.start()
            ch = t[i]
            prev_c = t[i - 1] if i else " "
            next_c = t[i + 1] if i + 1 < len(t) else " "
            if ch in " €£¥₹©®°±§¶•–—‘’“”…":
                score += 1
            elif ch.isalpha() and (prev_c.isalpha() or next_c.isalpha()):
                score += 1
            else:
                score -= 2
        cands.append((score, enc, t))
    cands.sort(key=lambda x: -x[0])  # stable: cp1252 wins an exact tie
    score, enc, text = cands[0]
    info["encoding"] = enc
    detail = (f"not UTF-8 (first bad byte at {first_bad}); legacy 8-bit encoding guessed as {enc}; non-ASCII "
              f"characters read: {''.join(sorted({c for c in text if ord(c) > 127}))[:40]}")
    if len(cands) > 1 and cands[0][0] - cands[1][0] < 2:
        detail += f"; near tie between {[(c[1], c[0]) for c in cands]}"
    info["notes"].append(("encoding_uncertain", detail))
    return _post(text, info)


def _post(text: str, info: dict):
    if "\x00" in text:
        info["notes"].append(("encoding_uncertain", "NUL characters present in the decoded text"))
    if "�" in text:
        info["notes"].append(("pre_upload_damage", "replacement character U+FFFD in the file: characters were already "
                                                   "lost before upload"))
    m = MOJIBAKE.findall(text)
    if m:
        try:
            text.encode("cp1252").decode("utf-8")
            fix = "a whole-file repair (UTF-8 read as cp1252) is available but was NOT applied"
        except (UnicodeEncodeError, UnicodeDecodeError):
            fix = "no whole-file repair round-trips"
        info["notes"].append(("encoding_uncertain", f"mojibake suspected ({','.join(sorted(set(m))[:5])}); {fix}"))
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    info["newlines"] = {"crlf": crlf, "lf": lf, "cr": cr}
    if sum(1 for v in (crlf, lf, cr) if v) > 1:
        info["notes"].append(("info", "mixed line endings"))
    return text, info
