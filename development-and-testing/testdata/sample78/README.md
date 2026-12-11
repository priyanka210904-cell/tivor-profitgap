# Sample for steps 6–8 (synthetic)

"Demo Supplies Inc. (synthetic)", the demo client in `services/api/mock.py`: a US food wholesaler, USD, calendar
fiscal years FY2022–FY2023. Every name and figure is made up (CLAUDE.md S6). The story the data tells: margin before
interest falls from about 7.5% (FY2022) to about 4.8% (FY2023) because material prices rose faster than selling prices.

Run it: `python app.py sample` (regenerates this folder, then runs steps 6 → 7 → 8 into `data/jobs/J-DEMO-0001/`).

| File | What it is |
|---|---|
| `generate.py` | Deterministic generator (seed 20261001). Re-running it gives the same bytes. |
| `source/*.csv` | The client's files: checking-account statement (507 lines) and sales register (215 invoices, 1 credit note). |
| `proved/*.extraction.json` | **Stand-in** for steps 4–5: the proved records (`pg.extraction.v1`) reader A would have produced. |
| `facts.json` | Client fact file: related party, lender, credit-line rate (7%), one bank-name alias. |
| `label_memory_seed.json` | Labels confirmed on an earlier job (per client) and on other clients (cross-client; one name confirmed in only 1 client, so it must not apply). |
| `replay/` | **Stand-ins** for AI sessions and the person: 3 label votes, the label tester, the person's label decisions, the compute tester's queries and submission (06 §5.2 replay fixtures). |
| `key.json` | Answer key, computed by the generator in integer cents, independently of both engines: true category of every bank line, true invoice matches, true metric values per fiscal year. |
| `engine_fixture.py` | Builds a job folder with the key's labels, for engine authors to test against the key. |

## What is planted

- Customer payments: exact; two invoices paid together; payments short by a $15 wire fee (0.5% tolerance pass);
  one invoice paid in two parts; a bank-name alias (`NWIND GROCERS`).
- A **customer advance** (`… BLUEBIRD MARKET ADVANCE …`): X-17 must hold it out of collections until answered.
- Non-customer money: a state grant, an IRS refund, scrap side sales, a related-party loan, credit-line drawdowns.
- Labelling paths: hard rules, fact-file rules, per-client memory, cross-client memory (2 clients vs 1),
  unanimous votes, split votes, a sensitive class (owner drawings), a name nobody answers (stays unsorted, tagged A).
- No lender statement: debt outstanding must be "not measurable"; X-06 shows the interest-implied balance instead.

## What is NOT real here

No reader, extraction gate, MCP server, AI session or database is involved: those parts are stand-ins, labelled as
such. Steps 6–8 themselves (freeze, labels, both engines, X-tests, model, gates) are the real code.
