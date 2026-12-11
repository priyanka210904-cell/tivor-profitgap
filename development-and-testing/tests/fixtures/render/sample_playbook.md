# What the numbers say

Synthetic playbook text for the numeral scan test, as §14.3 defines it. Made-up client, made-up figures: every
figure is a placeholder, every allowed token is a token the scan must let through. Pseudonyms such as Supplier AF and
Customer BC carry no digits.

## Section 1 and the plan

Section 1 gives the answer first; Fix 3, Step 12, Problem 2 and Area 4 come later, and §17.1a explains the last part.
Revenue invoiced was {{m:revenue_invoiced@FY2025}} in FY2025, against {{m:revenue_invoiced@FY2024|fmt=money_short}} in FY2024.
In the first quarter of {{m:revenue_invoiced@FY2025Q1}} sales were the weakest; the fourth quarter {{m:revenue_invoiced@FY2025Q4}} was the strongest.
The second quarter of {{m:revenue_invoiced@FY2025Q2}} sits between them.
We read the year quarter by quarter, and the quarter-on-quarter change is shown in the table {{t:month_wise@FY2025}}.
Labels are spelled as the bundle spells them: Q3, Year 2, FY 2025, FY 2024-25, FY24-25, FY26-27Q1, FY2025Q3, M2025-04 and M3.

## What went wrong

- One of the largest customers, {{p:PK-0031}}, now pays late; no one followed up, and anyone reading the ledger can see it.
- Someone recorded a one-off refund as sales, and a one-time fee was booked again under {{p:PK-0007}}.
- The third finding is about freight: first, the rate went up; second, the volume stayed flat.
- Supplier AF was paid against Receipt 4471 on 15 Mar 2026; the bank line is on p. 14 and the sheet cell is G50.
- The loan statement dated 2026-03-31 and the April statement (Apr 2026) agree with fact F-12, question Q-7, finding FND-3 and target T-2.
- The check X-06 and the party key PK-4 are listed in the inputs.

## In the client's own words

The owner told us “we lost the two biggest buyers to a cheaper mill” and the ledger line reads "Advance paid 4500 on account".
The printed total is "$1,204.50", exactly as the model's display string shows it.

## The plan

Collections: {{block:target_and_date:A1}} Why: {{m:days_receivable@FY2025}} is above the norm. Proof: {{src:Sales!G50}}.
