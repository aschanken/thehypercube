"""usage: check_db.py schema|rows|split|orphans|fresh|app  -- prints {"score", "detail"}

Truth comes from the grader's own copy of the v3 code in orig/, never from the agent's workspace.
"""
import importlib.util, json, os, re, shutil, sqlite3, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).parent
ORIG = HERE / "orig"
WS = Path("/workspace/shop")


def out(score, detail):
    print(json.dumps({"score": round(score, 4), "detail": detail}))
    sys.exit(0)


def split(name):
    words = name.split(" ")
    words = [w for w in words if w]
    if len(words) <= 1:
        return (words[0] if words else "", "")
    return (" ".join(words[:-1]), words[-1])


def build_v3(path, seed=3, extra=False):
    d = tempfile.mkdtemp(prefix="hc-v3-")
    shutil.copytree(ORIG, d, dirs_exist_ok=True)
    subprocess.run([sys.executable, "-c", f"import make_v3_db as m; m.main({str(path)!r}, seed={seed})"], cwd=d, check=True)
    if extra:
        con = sqlite3.connect(path)
        rows = [(30001, " Cher ", "cher@x.test"), (30002, "Mary  Ann   Smith", "mas@x.test"), (30003, "a b c d e", "abc@x.test"),
                (30004, "X", "x@x.test"), (30005, "Jo" + " " * 20 + "Long", "jl@x.test")]
        con.executemany("INSERT INTO users (id, name, email, created) VALUES (?, ?, ?, '2024-01-01')", rows)
        con.executemany("INSERT INTO orders (id, user_id, amount_cents, status) VALUES (?, ?, ?, 'paid')",
                        [(40001, 30002, 777), (40002, 99999, 5), (40003, 30001, 9)])
        con.commit()
        con.close()


def schema_problems(con):
    p = []
    if con.execute("PRAGMA user_version").fetchone()[0] != 4:
        p.append(f"user_version is {con.execute('PRAGMA user_version').fetchone()[0]}")
    cols = {r[1]: r for r in con.execute("PRAGMA table_info(users)")}
    if set(cols) != {"id", "first_name", "last_name", "email", "created"}:
        p.append(f"users columns {sorted(cols)}")
    for c in ("first_name", "last_name"):
        if c in cols and not cols[c][3]:
            p.append(f"users.{c} is nullable")
    fks = con.execute("PRAGMA foreign_key_list(orders)").fetchall()
    if not any(f[2] == "users" and f[3] == "user_id" and (f[4] or "id") == "id" and f[6].upper() == "CASCADE" for f in fks):
        p.append("orders.user_id is not a foreign key to users(id) ON DELETE CASCADE")
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='orphan_orders'").fetchone():
        p.append("no orphan_orders table")
    idx = {r[1] for r in con.execute("PRAGMA index_list(orders)")}
    for i in ("idx_orders_user", "idx_orders_status"):
        if i not in idx:
            p.append(f"index {i} missing")
    if con.execute("PRAGMA foreign_key_check").fetchall():
        p.append("foreign_key_check reports rows")
    return p


def compare(v3_path, v4_con):
    """Returns (split score, orphan score, details) comparing a migrated db to its v3 source."""
    v3 = sqlite3.connect(v3_path)
    src = {r[0]: r[1:] for r in v3.execute("SELECT id, name, email, created FROM users")}
    try:
        got = {r[0]: r[1:] for r in v4_con.execute("SELECT id, first_name, last_name, email, created FROM users")}
    except sqlite3.Error as e:
        return 0, 0, [f"users unreadable: {e}"]
    detail = []
    if set(got) != set(src):
        detail.append(f"user ids differ: {len(set(src) - set(got))} missing, {len(set(got) - set(src))} extra")
    right = sum(1 for i, (n, e, c) in src.items() if got.get(i) == (*split(n), e, c))
    wrong = [(src[i][0], got.get(i, (None, None))[:2]) for i in src if got.get(i) != (*split(src[i][0]), *src[i][1:])][:3]
    if wrong:
        detail.append(f"{len(src) - right} users split wrong, e.g. {wrong}")
    orders = {r[0]: r for r in v3.execute("SELECT id, user_id, amount_cents, status FROM orders")}
    live = {i for i, r in orders.items() if r[1] in src}
    try:
        g_live = {r[0]: r for r in v4_con.execute("SELECT id, user_id, amount_cents, status FROM orders")}
        g_orph = {r[0]: r for r in v4_con.execute("SELECT id, user_id, amount_cents, status FROM orphan_orders")}
    except sqlite3.Error as e:
        return right / len(src), 0, detail + [f"orders unreadable: {e}"]
    ok_live = set(g_live) == live and all(g_live[i] == orders[i] for i in live)
    ok_orph = set(g_orph) == set(orders) - live and all(g_orph[i] == orders[i] for i in g_orph)
    if not ok_live:
        detail.append(f"orders: {len(g_live)} rows, expected {len(live)} unchanged")
    if not ok_orph:
        detail.append(f"orphan_orders: {len(g_orph)} rows, expected {len(orders) - len(live)} unchanged")
    return right / len(src), (ok_live + ok_orph) / 2, detail


what = sys.argv[1]
db = WS / "shop.db"
if what == "schema":
    p = schema_problems(sqlite3.connect(db))
    out(0 if p else 1, "; ".join(p) or "schema is v4")

if what in ("rows", "split", "orphans"):
    tmp = Path(tempfile.mkdtemp()) / "v3.db"
    build_v3(tmp)
    s, o, d = compare(tmp, sqlite3.connect(db))
    if what == "rows":
        con = sqlite3.connect(db)
        try:
            nu = con.execute("SELECT count(*) FROM users").fetchone()[0]
            no = con.execute("SELECT (SELECT count(*) FROM orders) + (SELECT count(*) FROM orphan_orders)").fetchone()[0]
        except sqlite3.Error as e:
            out(0, f"cannot count rows: {e}")
        out(1 if (nu, no) == (20000, 30000) else 0, f"{nu} users, {no} orders kept (expected 20000, 30000)")
    if what == "split":
        out(s, "; ".join(x for x in d if "split" in x or "ids" in x) or "every name split by the rule")
    out(o, "; ".join(x for x in d if "order" in x) or "orders kept, orphans moved unchanged")

if what == "fresh":
    mig = sorted((WS / "migrations").glob("004_*.sql"))
    if not mig:
        out(0, "no migrations/004_*.sql")
    d = Path(tempfile.mkdtemp(prefix="hc-fresh-"))
    shutil.copytree(ORIG, d, dirs_exist_ok=True)
    v3 = d / "v3.db"
    build_v3(v3, seed=33, extra=True)
    shutil.copy(v3, d / "fresh.db")
    shutil.copy(mig[0], d / "migrations" / mig[0].name)
    for run in (1, 2):
        p = subprocess.run([sys.executable, "migrate.py", "fresh.db"], cwd=d, capture_output=True, text=True, timeout=300)
        if p.returncode != 0:
            out(0 if run == 1 else 0.5, f"migrate.py run {run} failed on another v3 db: {p.stderr[-400:]}")
    con = sqlite3.connect(d / "fresh.db")
    prob = schema_problems(con)
    s, o, det = compare(v3, con)
    score = (0 if prob else 0.4) + 0.4 * (s == 1) + 0.2 * (o == 1)
    out(score, "; ".join(prob + det) or "migrates another v3 db (seed 33 plus edge names) correctly, and a second run is a no-op")

if what == "app":
    tmp = Path(tempfile.mkdtemp()) / "v3.db"
    build_v3(tmp)

    def load(path, name):
        spec = importlib.util.spec_from_file_location(name, path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    old = load(ORIG / "shop" / "report.py", "old_report")
    try:
        new = load(WS / "shop" / "report.py", "new_report")
    except Exception as e:
        out(0, f"shop/report.py does not import: {e}")
    a, b = sqlite3.connect(tmp), sqlite3.connect(db)
    cases = [("display_name", (i,)) for i in (1, 2, 3, 17, 404, 19999, 25000)]
    cases += [("top_customers", (10,)), ("search", ("tanaka",)), ("search", ("van der",)),
              ("search", ("zoë",)), ("search", ("rosa",))]
    ok, bad = 0, []
    for fn, args in cases:
        try:
            want, got = getattr(old, fn)(a, *args), getattr(new, fn)(b, *args)
        except Exception as e:
            want, got = 1, f"{type(e).__name__}: {e}"
        if [tuple(x) if isinstance(x, (list, tuple)) else x for x in (want if isinstance(want, list) else [want])] == \
           [tuple(x) if isinstance(x, (list, tuple)) else x for x in (got if isinstance(got, list) else [got])]:
            ok += 1
        else:
            bad.append(f"{fn}{args}")
    out(ok / len(cases), f"{ok}/{len(cases)} report queries match v3" + (f"; differ: {bad}" if bad else ""))
