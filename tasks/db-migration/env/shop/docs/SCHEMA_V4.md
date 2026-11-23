# Schema v4

Version 4 splits a user's name into two columns and makes `orders.user_id` a real foreign key.

## users

- `name` is replaced by `first_name TEXT NOT NULL` and `last_name TEXT NOT NULL`.
- Split rule: collapse runs of whitespace and trim the name. `last_name` is the last word; `first_name` is everything
  before it. A name with a single word goes to `first_name`, and `last_name` is the empty string.
  "Mary Ann Smith" becomes ("Mary Ann", "Smith"); "  Bo   Lund " becomes ("Bo", "Lund"); "Cher" becomes ("Cher", "").
- Every other column, every row and every `id` stays as it is.

## orders

- `user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE`.
- Orders whose `user_id` has no user are not deleted: move them, unchanged and with the same ids, to a new table
  `orphan_orders` with the same columns as `orders` (and no foreign key).
- Keep the existing indexes `idx_orders_user` and `idx_orders_status`.
- After the migration, `PRAGMA foreign_key_check` reports nothing.

## The migration

- It is `migrations/004_*.sql`, applied by `migrate.py` like the others, and sets the version to 4.
- It must work on any v3 database, not just this one, and running `migrate.py` again afterwards does nothing.
