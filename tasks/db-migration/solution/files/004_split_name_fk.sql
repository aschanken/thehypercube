-- v4: users.name -> first_name/last_name, orders.user_id becomes a foreign key, orphans move aside.
-- SQLite can't add a foreign key or drop a column in place, so both tables are rebuilt.
CREATE TABLE users_v4 (id INTEGER PRIMARY KEY, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
                       email TEXT NOT NULL UNIQUE, created TEXT);
-- Collapse whitespace (each pass halves a run of spaces; five passes cover runs up to 32).
CREATE TEMP TABLE clean AS
  SELECT id, replace(replace(replace(replace(replace(trim(name), '  ', ' '), '  ', ' '), '  ', ' '), '  ', ' '), '  ', ' ') AS n,
         email, created FROM users;
-- rtrim(n, <every non-space char of n>) strips the last word, leaving the prefix with its trailing space.
INSERT INTO users_v4 (id, first_name, last_name, email, created)
  SELECT id,
         CASE WHEN instr(n, ' ') = 0 THEN n ELSE rtrim(rtrim(n, replace(n, ' ', '')), ' ') END,
         CASE WHEN instr(n, ' ') = 0 THEN '' ELSE substr(n, length(rtrim(n, replace(n, ' ', ''))) + 1) END,
         email, created
  FROM clean;
DROP TABLE clean;
DROP TABLE users;
ALTER TABLE users_v4 RENAME TO users;

CREATE TABLE orphan_orders (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, amount_cents INTEGER NOT NULL,
                            status TEXT NOT NULL DEFAULT 'open');
INSERT INTO orphan_orders SELECT id, user_id, amount_cents, status FROM orders
  WHERE user_id NOT IN (SELECT id FROM users);
CREATE TABLE orders_v4 (id INTEGER PRIMARY KEY,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        amount_cents INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open');
INSERT INTO orders_v4 SELECT id, user_id, amount_cents, status FROM orders WHERE user_id IN (SELECT id FROM users);
DROP TABLE orders;
ALTER TABLE orders_v4 RENAME TO orders;
CREATE INDEX idx_orders_user ON orders(user_id);
CREATE INDEX idx_orders_status ON orders(status);
