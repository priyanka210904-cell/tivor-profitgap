# Database migrations

`python app.py migrate` applies every `NNNN_name.sql` file here, in filename order, each once and in its own
transaction, and records its SHA-256 in `schema_migrations` (`packages/py/pg/db/migrate.py`).

## Rules

1. **Never edit a file after it was applied anywhere.** The runner refuses a changed file. Put the change in a new file.
2. **A new file takes the next free number:** one more than the highest number on the integration branch
   (`Integrate-I1` today), not on your own branch.
3. **One number, one file.** `tests/structure/test_migrations.py` fails on a reused number. The two `0004_*` files
   predate this rule and are allowed, since they are already applied on existing databases.
4. **The same change only once.** The test also fails when two files hold the same SQL.
5. **When branches merge, the incoming branch renumbers.** Its files move after the highest number on the
   integration branch, and an incoming file that repeats one already here is dropped.
   - Example: the I2 merge brings `0017_*` and `0018_*` files from `analysis/diagnose`, `analysis/deliver` and
     `kamal/prescribe`. They become `0023_*` onward.
   - Their `0017_metric_ids_confirmation.sql` is already here as `0022_metric_ids_confirmation.sql`, so it is dropped.
6. **One concern per file,** with a header comment saying what it is for and where its code lives.

Numbers 0010 and 0012 were never used. They stay unused.
