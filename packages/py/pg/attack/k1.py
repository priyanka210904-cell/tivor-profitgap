"""The 12 agent-mistake patterns (ledger K-1) every attacker must answer explicitly (04 §13.4).

Each pattern names what the attacker looks for in the claims package. `main` is the attacker whose brief covers it
best; both attackers still answer all 12 (decision RT-D1).
"""

PATTERNS = (
    ("K1-1", "Ignoring own warning", "story", "a gate-summary flag that is unresolved but used in a claim"),
    ("K1-2", "Circular verification", "claims", "proof that cites the dashboard or the analyst's own output, not pg_verify"),
    ("K1-3", "Forcing balance", "claims", "a plug line with no transaction behind it (records returns nothing)"),
    ("K1-4", "Partial document read", "claims", "a file read only in part; controls that did not tie"),
    ("K1-5", "Mislabelled metric", "both", "the claim's words against the metric definition"),
    ("K1-6", "Assumption as fact", "story", "an A-tagged figure in a headline or a claim without a caveat"),
    ("K1-7", "Lost context", "story", "a fact-file item the story contradicts or leaves out"),
    ("K1-8", "Building to a conclusion", "story", "claims that support only one answer; alternatives missing"),
    ("K1-9", "Stale numbers", "claims", "efm_value not equal to sql_value; a claim on an old locked model"),
    ("K1-10", "No shared model", "claims", "two claims with different values for the same metric and period"),
    ("K1-11", "No cross-metric checks", "claims", "metrics that cannot all be true (interest fell while debt rose)"),
    ("K1-12", "Obvious question not asked", "story", "a cash-source question with no claim and no question"),
)

IDS = tuple(p[0] for p in PATTERNS)
RESULTS = ("clear", "issue", "cannot_determine")


def mandatory_checks():
    """The package's `mandatory_checks` block: id, name and what to look for."""
    return [{"pattern": pid, "name": name, "look_for": look} for pid, name, _, look in PATTERNS]
