"""Step 11 (Analysing stage). Attack (red team): challenge the story before anyone sees it (04 Step 11, §13).

Two attackers in fresh sessions get only the code-built claims package: `attack_story` (does the conclusion follow?)
and `attack_claims` (is every claim true against the numbers, through pg_verify on the SQL path). Both answer the 12
agent-mistake patterns (K-1). The analyst replies with evidence, a fix or a judgment recommendation. No AI closes an
issue: code re-checks close evidence issues, a named person decides judgment issues (D-43).

    k1.py       the 12 patterns
    package.py  the claims package (allow-list, hashed, one per round)
    code_checks.py  code's own attack (RC-1..RC-8): what code can decide about a claim, code decides
    verify.py   pg_verify for attackers (read-only, SQL path, limits, every call stored)
    ledger.py   attack submissions, issue ledger, replies, closure, rounds, gate G11
    cli.py      command-line stand-in for the MCP tools

Step-by-step tracker: documentation/architecture/red-team-implementation.md. Owner: Dev 4.
"""
