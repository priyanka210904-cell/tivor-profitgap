"""Step 15 (Delivered stage). Ship and learn (04 step 15, §18; build/modules/step-15-ship-and-learn.md).

    pg.publish.ship       the valid approval, the approved files, publish (protected storage + `publications`),
                          rollback with an alert to the job owner and admins, what the API serves
    pg.publish.probe      gate G7: the shell bundle scans and the outside probes (logged out / signed in)
    pg.publish.learn      the 04 §18.2 table: templates, label memory, facts, improvement log, timings, build checks
    pg.publish.followup   the `followup_plan` task after delivery, its retries and the owner's notice

The step itself (wait, tasks, gate) is services/orchestrator/ship_step.py.
"""
