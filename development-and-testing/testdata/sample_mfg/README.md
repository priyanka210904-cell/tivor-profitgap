# Second US sample for steps 6–8 (synthetic)

"Demo Precision Parts Inc. (synthetic)": a US contract machine shop, USD, **July–June fiscal years** FY2024–FY2025
(Jul 2023 – Jun 2025). Every name and figure is made up (CLAUDE.md S6). The story the data tells: sales grow, but bar
stock prices rose faster than part prices, so material spend goes from about 51% to about 57% of sales and the margin
narrows in FY2025.

Run it: `python app.py sample --sample mfg` (regenerates this folder, then runs steps 6 → 7 → 8 into
`data/jobs/J-DEMO-MFG-0001/`). Tests: `development-and-testing/tests/steps78/test_mfg_sample.py`.

| File | What it is |
|---|---|
| `generate.py` | Deterministic generator (seed 20261015). Re-running it gives the same bytes. |
| `source/*.csv` | The client's files: operating-account statement (506 lines) and sales register (213 invoices, 1 credit note). |
| `proved/*.extraction.json` | **Stand-in** for steps 4–5: the proved records reader A would have produced. |
| `facts.json` | Client fact file: related party, lender, loan rate (8%), one bank-name alias, one `classification` fact (the landlord). |
| `label_memory_seed.json` | Labels confirmed on an earlier job (per client) and on other clients (one name in 2 clients, one in only 1). |
| `replay/` | **Stand-ins** for the AI sessions and the person: 3 label votes, the label tester, the person's answers, the compute tester. |
| `key.json` | Answer key, computed by the generator in integer cents: true category of every bank line, the label step 7 must end with, true invoice matches, the X-17 line that must be held, and true metric values per fiscal year. |

## How each name is meant to be labelled (step 7)

| Route | Names |
|---|---|
| Hard rule | service charges and wire fees, transfers to and from savings, IRS tax payments and refund |
| Fact file: lender / related party | Pine Ridge Credit Union (drawdowns, interest, principal); Whitfield Holdings LLC |
| Fact file: classification | Hillcrest Industrial Park → rent |
| Fact file: alias | `LKSHORE ROBOTICS` = Lakeshore Robotics LLC |
| Client memory | the four long-standing customers, Midwest Metals Supply, Brightwage Payroll |
| Cross-client memory | Roadway Freight Lines (confirmed in 2 other clients: applies) |
| Not memory | Tristate Electric Coop (confirmed in only 1 other client: must not apply, so it is voted and asked) |
| Unanimous vote, no question | Parker and Lane CPA, Allied Machine Service (below the money threshold) |
| Person, after a vote | Crestview Aerospace (new customer), Tristate Electric, Northfield Mutual Insurance, Dana Whitfield (owner drawings, sensitive), and the split votes: Cutter and Tool Depot, Kestrel Machine Tools, Metro Scrap Recovery |
| Nobody answers | Oakmont Auction House: ends `unsorted_assumed`, tagged A, listed for sign-off |

## Also planted

- Customer payments: exact; two invoices paid together (Ironwood); $15 short for a wire fee (Bay Medical, within the
  0.5% tolerance); one invoice paid in two parts (Crestview); a bank-name alias.
- A **customer deposit** written after the reference (`… REF 55120 DEPOSIT ON PO 7781`): X-17 must hold it out of
  customer collections and ask about it.
- An equipment loan and the machines bought with it (capital spend, never operating spend).

## What is NOT real here

No reader, extraction gate, MCP server, AI session or database is involved: those parts are stand-ins, labelled as
such. Steps 6–8 themselves (freeze, labels, both engines, X-tests, model, gates) are the real code.
