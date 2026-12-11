"""Synthetic Tally XML voucher exports with their answer keys (04 §5.4 "Tally"; X-XML-1; X-XML-3 still needs real files).

Made-up company and ledgers only. Run from the repo root:

    python development-and-testing/testdata/synthetic/tally/generate.py

Writes, next to this script:
  tally_daybook_fy2024.xml + .key.json    120 vouchers of six types (Sales, Purchase, Receipt, Payment, Journal,
                                           Contra), party entries split into bill allocations (never added again),
                                           one cancelled voucher, one forex voucher (USD @ rate = INR), an invalid
                                           &#4; character in a narration, an '&' in a ledger name
  tally_utf16_small.xml + .key.json       a small export saved as UTF-16 with a byte-order mark (Tally's default)

Every voucher balances (the ledger amounts sum to zero). Sign convention (Tally): a negative AMOUNT is a debit and
goes with ISDEEMEDPOSITIVE = Yes. The key lists every ledger entry of every voucher that is not cancelled, with its
amount exactly as printed and as a decimal string.
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
SEED = 20240401
PARTIES_S = ["Kaveri Agro Traders", "Sundar & Sons Wholesale", "Nila Foods Pvt Ltd", "Meenakshi Exports"]
PARTIES_P = ["Coastal Packaging Co", "Vellore Steel Works", "Arun Transport", "Lotus Seeds Supply"]
BANKS = ["Harbor Bank Current A/c", "Pine Co-op Bank OD A/c"]


def money(v: Decimal) -> str:
    return f"{v:.2f}"


def entry(ledger: str, amount: Decimal, bills: list[tuple[str, Decimal]] | None = None) -> str:
    deemed = "Yes" if amount < 0 else "No"
    out = [f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(ledger)}</LEDGERNAME>",
           f"<ISDEEMEDPOSITIVE>{deemed}</ISDEEMEDPOSITIVE><AMOUNT>{money(amount)}</AMOUNT>"]
    for name, amt in bills or []:
        out.append(f"<BILLALLOCATIONS.LIST><NAME>{escape(name)}</NAME><BILLTYPE>New Ref</BILLTYPE>"
                   f"<AMOUNT>{money(amt)}</AMOUNT></BILLALLOCATIONS.LIST>")
    out.append("</ALLLEDGERENTRIES.LIST>")
    return "".join(out)


def split(amount: Decimal, rng: random.Random) -> list[Decimal]:
    if rng.random() < 0.5:
        return [amount]
    first = (amount * Decimal(rng.randint(20, 80)) / 100).quantize(Decimal("0.01"))
    return [first, amount - first]


def make(n: int, rng: random.Random, special: bool):
    vouchers, key, start = [], [], date(2023, 4, 1)
    counters: dict[str, int] = {}
    for i in range(n):
        d = start + timedelta(days=rng.randint(0, 364))
        kind = rng.choice(["Sales", "Purchase", "Receipt", "Payment", "Journal", "Contra"])
        counters[kind] = counters.get(kind, 0) + 1
        num = f"{kind[:3].upper()}/{counters[kind]:04d}"
        amt = Decimal(rng.randint(1500, 2500000)) / 100
        party, narration = None, f"Being {kind.lower()} entry"
        if kind == "Sales":
            party = rng.choice(PARTIES_S)
            gst = (amt * Decimal("0.18")).quantize(Decimal("0.01"))
            lines = [(party, -(amt + gst), True), ("Sales Account", amt, False), ("Output GST 18%", gst, False)]
        elif kind == "Purchase":
            party = rng.choice(PARTIES_P)
            lines = [("Purchase Account", -amt, False), (party, amt, True)]
        elif kind == "Receipt":
            party = rng.choice(PARTIES_S)
            lines = [(rng.choice(BANKS), -amt, False), (party, amt, True)]
        elif kind == "Payment":
            party = rng.choice(PARTIES_P)
            lines = [(party, -amt, True), (rng.choice(BANKS), amt, False)]
        elif kind == "Journal":
            lines = [("Depreciation", -amt, False), ("Plant & Machinery", amt, False)]
        else:
            lines = [(BANKS[0], -amt, False), (BANKS[1], amt, False)]
        cancelled = special and i == 7
        forex = special and i == 11 and kind not in ("Journal", "Contra")
        body = [f'<VOUCHER VCHTYPE="{kind}" ACTION="Create"><DATE>{d:%Y%m%d}</DATE>',
                f"<VOUCHERTYPENAME>{kind}</VOUCHERTYPENAME><VOUCHERNUMBER>{num}</VOUCHERNUMBER>"]
        if party:
            body.append(f"<PARTYLEDGERNAME>{escape(party)}</PARTYLEDGERNAME>")
        if special and i == 3:
            narration += " &#4;"                         # Tally writes control characters; XML forbids them
        body.append(f"<NARRATION>{narration if '&#4;' in narration else escape(narration)}</NARRATION>")
        if cancelled:
            body.append("<ISCANCELLED>Yes</ISCANCELLED>")
        for li, (ledger, a, is_party) in enumerate(lines):
            printed = money(a)
            if forex and li == 0:
                usd = (abs(a) / Decimal("83.25")).quantize(Decimal("0.01"))
                inr = (usd * Decimal("83.25")).quantize(Decimal("0.01"))
                a = -inr if a < 0 else inr
                # keep the voucher balanced: the other side takes the rounded INR amount
                lines[1] = (lines[1][0], -a - sum(x[1] for x in lines[2:]), lines[1][2])
                printed = f"{'-' if a < 0 else ''}{usd:.2f} USD @ ₹ 83.25/USD = {'-' if a < 0 else ''}₹ {inr:.2f}"
            bills = [(f"{num}-{k + 1}", part) for k, part in enumerate(split(a, rng))] if is_party else None
            xml = entry(ledger, a, bills)
            if forex and li == 0:
                xml = xml.replace(f"<AMOUNT>{money(a)}</AMOUNT>", f"<AMOUNT>{escape(printed)}</AMOUNT>", 1)
            body.append(xml)
            if not cancelled:
                key.append({"voucher_number": num, "date": d.isoformat(), "type": kind, "party": party,
                            "ledger": ledger, "amount": money(a), "printed": printed})
        body.append("</VOUCHER>")
        vouchers.append(f"<TALLYMESSAGE>{''.join(body)}</TALLYMESSAGE>")
    return vouchers, key


def envelope(vouchers: list[str]) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST>'
            "</HEADER><BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME></REQUESTDESC><REQUESTDATA>\n"
            + "\n".join(vouchers) + "\n</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>\n")


def main() -> None:
    rng = random.Random(SEED)
    vouchers, key = make(120, rng, special=True)
    (HERE / "tally_daybook_fy2024.xml").write_text(envelope(vouchers), encoding="utf-8")
    (HERE / "tally_daybook_fy2024.xml.key.json").write_text(json.dumps(
        {"desc": "120 synthetic vouchers; 1 cancelled (excluded); 1 forex; an invalid &#4; in a narration",
         "entries": key, "cancelled": 1, "vouchers": 119}, indent=1, ensure_ascii=False), encoding="utf-8")
    small, key2 = make(12, random.Random(SEED + 1), special=False)
    text = envelope(small).replace('encoding="UTF-8"', 'encoding="UTF-16"')
    (HERE / "tally_utf16_small.xml").write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    (HERE / "tally_utf16_small.xml.key.json").write_text(json.dumps(
        {"desc": "12 synthetic vouchers saved as UTF-16 LE with a BOM", "entries": key2, "cancelled": 0,
         "vouchers": 12}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
