"""Step 8 shared contract: the formula grammar, the metric registry and the engine inputs.

This is the ONLY code the two compute engines share (04-PIPELINE.md §10.2a, §10.4 rule 2).
`pg.compute_py` and `pg.compute_sql` each evaluate the parsed formulas with their own code.
The contract both must meet is CONTRACT.md in this folder.
"""
