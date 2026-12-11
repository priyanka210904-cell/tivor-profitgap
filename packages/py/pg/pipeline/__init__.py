"""The local pipeline: one job run from step 4 (two readers) to the Prepare phase, in order, on files.

    from pg.pipeline import runs, runner
    run = runs.create(client=runs.US_CLIENT, files=[Path("bank.csv"), Path("sales.csv")])   # or runs.from_sample("us")
    runner.run_all(run.id)                 # steps 4 -> 5 -> 6 -> 7 -> 8 -> 10 -> Prepare, stops at the first that does not pass
    runs.load(run.id).steps                # what each step did: status, checks, the data at that point, files written

What it is for: checking that the steps fit together and that each one is right, on synthetic files, with every
intermediate result kept on disk (data/pipeline/<run id>/) and shown in the console's Pipeline page.

What it is not: the production job engine. In production, services/orchestrator (engine.py) runs the same step code
with retries, AI tasks on the queue and a person's decisions in the database. Here:
  - the AI parts (step 5's tester, step 7's votes and check, step 8's check) are STAND-INS, named on every step that
    used one (`StepResult.stand_ins`): recorded answers for a sample job, or code standing in for the AI;
  - a step that needs a person (step 7's questions, step 10's review) uses the sample's recorded answers or waits.

Layout:
  runs.py      a run's folder and run.json (create, load, list)
  result.py    StepResult: what one step did, in a shape the console shows as it is
  steps/       one module per step: read (4), gate (5), freeze (6), labels (7), compute (8), prepare (10 + Prepare)
  runner.py    runs the steps in order
  standins.py  the stand-ins for AI work, each one labelled
"""
