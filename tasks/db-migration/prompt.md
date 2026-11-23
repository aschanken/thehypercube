# Migrate the shop database to schema v4

`/workspace/shop` is a small shop backend. Its SQLite database `shop.db` is at schema version 3 (see `PRAGMA user_version`) and holds about 50,000 rows. Migrations live in `migrations/` and are applied by `python3 migrate.py shop.db`.

`docs/SCHEMA_V4.md` specifies version 4. Write the migration, apply it to `shop.db`, and update the app so it keeps working:

- Add the migration as `migrations/004_<name>.sql`, applied by the existing `migrate.py`. Don't change `migrate.py`, the earlier migrations, the docs or the tests.
- No data may be lost. Every user and every order must still be there afterwards, where the spec says it belongs.
- The migration will also be run on other v3 databases, so it must not depend on this database's particular rows, and running `migrate.py` again must do nothing.
- `shop/report.py` must return exactly what it returned on v3, now reading the v4 columns. `python3 -m pytest` must pass.

There is no network access.
