"""Queries the admin pages use. They must keep returning the same results across schema versions."""


def display_name(con, user_id):
    row = con.execute("SELECT name FROM users WHERE id = ?", (user_id,)).fetchone()
    return " ".join(row[0].split()) if row else None


def top_customers(con, n=5):
    """[(display name, total paid in cents)], biggest spenders first, ties by user id."""
    rows = con.execute(
        "SELECT u.name, SUM(o.amount_cents) AS total FROM orders o JOIN users u ON u.id = o.user_id "
        "WHERE o.status = 'paid' GROUP BY u.id ORDER BY total DESC, u.id LIMIT ?", (n,)).fetchall()
    return [(" ".join(name.split()), total) for name, total in rows]


def search(con, term):
    """User ids whose name contains term, case-insensitively."""
    like = f"%{term.lower()}%"
    return [r[0] for r in con.execute("SELECT id FROM users WHERE lower(name) LIKE ? ORDER BY id", (like,))]
