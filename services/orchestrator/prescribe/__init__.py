"""The Prescribe sub-steps as StepDefs (02 §9.3): 10a radar (`radar_step`), 10b solutions (`solutions_step`), 10c
what's coming (`forecast_step`). Each is a job-level row keyed "10a" / "10b" / "10c" (engine.split_key -> step 10,
sub-step a/b/c). The settings that switch a sub-step off (02 §5.6, snapshot) skip it with its reason, as 04 §2.1 allows.
"""
