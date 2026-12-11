"""Stand-ins: placeholder code the job engine (services/orchestrator, services/mcp) still calls, kept here in one
place until the owners' real modules replace them (build/reports/handover-praveen.md). Nothing new should import
from here. When the replacement exists, point the caller at it and delete the stand-in with its test.

    module            stands in for                                   real module (owner)
    csv_exact, csv_dateparse, csv_numparse, csv_textdecode
                      exact CSV reading                               pg.parsers.csv_a / pg.parsers_b.csv_b (Praveen)
    xlsx_exact/       exact Excel reading                             pg.parsers.xlsx_a / pg.parsers_b.xlsx_b (Praveen)
    inventory         reader A's cell inventory                       pg.parsers.inventory_a (Praveen)
    inventory_b       reader B's cell inventory                       pg.parsers_b.inventory_b() (Praveen)
    views             reader B's view served to an AI session         to be written on pg.parsers_b (Praveen)
    images            grid page images of non-paged files             to be written (Praveen; hooks.page_image_slices)
    slices            reader A's sample slice for the recipe task     to be written (Praveen; hooks.sample_slices)
    interpret         recipe interpreter + tie-out                    pg.recipes.reader_interpret (Praveen; hooks.tie_out)
    compare_readers   layer (b) reader A = reader B                   pg.checks.layer_b (Praveen)
    verify_plan       the step-5 AI coverage plan                     pg.checks.layer_d (Praveen)

Not called by steps 1-5 any more (2026-10-29): steps 3, 4 and 5 run on the real readers and checks
(services/orchestrator/reading.py, views.py, read_step.py, gate_step.py; page images pg.parsers_b.images). Still
called: pg.core.money -> csv_numparse, and step 8a's render_block (images). The files are kept, not deleted.

Moved out (2026-10-29): fingerprint -> pg.intake.fingerprint (Kamalam's kamal/mcp code, now step 1's own).
Known debt: pg.core.money.parse_money still calls csv_numparse.
"""
