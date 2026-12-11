"""Steps 12-15 as people see them, and the job-level actions around them (03 §8.6, §8.8, §8.9; 02 §19.5).

Shared by the MCP tools (services/mcp/tools/outputs.py, explore.py) and, later, the web routes of the same actions
(`outputs.links`, `signoff.sendBack`, `publications.withdraw`, `jobs.cancel`, `explore.*`), so web and chat say the
same thing (U7).

    from pg.outputs import jobs, delivery, actions, explore

Honest state (2026-11-20): steps 12 (write, `pg.render`) and 13 (final checks, `pg.final_checks`) are built; 12b's
dashboard build and 15 (ship and learn, `pg.publish`) are not. Everything here reads the real tables
(`job_steps`, `renders`, `publications`, `approvals`, `recipe_templates`, `label_memory`, `client_facts`, the locked
fact store and model). When a step has not been reached the tool refuses with REFUSED_STAGE_LOCKED; when it was
reached but its output does not exist, the answer says "not built yet" or "nothing yet". Nothing is ever invented,
and no status here is ever reported as passed unless a gate row says so.
"""
