"""Queries the admin pages use. They must keep returning the same results across schema versions."""

FULL = "trim(u.first_name || ' ' || u.last_name)"


def display_name(con, user_id):
    row = con.execute(f"SELECT {FULL} FROM users u WHERE id = ?", (user_id,)).fetchone()
    return row[0] if row else None


def top_customers(con, n=5):
    """[(display name, total paid in cents)], biggest spenders first, ties by user id."""
    return [tuple(r) for r in con.execute(
        f"SELECT {FULL}, SUM(o.amount_cents) AS total FROM orders o JOIN users u ON u.id = o.user_id "
        "WHERE o.status = 'paid' GROUP BY u.id ORDER BY total DESC, u.id LIMIT ?", (n,))]


def search(con, term):
    """User ids whose name contains term, case-insensitively."""
    like = f"%{term.lower()}%"
    return [r[0] for r in con.execute(f"SELECT id FROM users u WHERE lower({FULL}) LIKE ? ORDER BY id", (like,))]
