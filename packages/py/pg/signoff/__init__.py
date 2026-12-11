"""Step 14 "Sign-off" (04 step 14, §16; 02 §7.4; 05 §6.6, §8). Plain code, no AI.

    from pg.signoff import looklist, approval
    doc = looklist.build(conn, job_id)            # the "Things to look at" list, its recommendations and its hash
    row = looklist.store(conn, job_id, doc)       # kept in signoff_lists (engine connection)
    cur = looklist.current(conn, job_id)          # the newest stored list for the job's current locked numbers
    approval.check_can_approve(conn, user, job)   # maker-checker (CLAUDE.md §9.2 item 22), raises the refusal
    approval.record(conn, ...)                    # the signed approval row (02 §7.4); web only, never MCP
    approval.verify(conn, job_id, row)            # what the step-14 gate checks before it passes
"""
