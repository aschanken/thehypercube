"""Generates three days of nginx, sshd and app logs with one planted intrusion. Deterministic for a seed.

usage: gen_logs.py <out_dir> [lines_per_day] [seed]    -- prints the truth as JSON on stdout
"""
import gzip, json, os, random, sys
from datetime import datetime, timedelta, timezone

OUT = sys.argv[1]
PER_DAY = int(sys.argv[2]) if len(sys.argv) > 2 else 500_000
rng = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 7)
LOCAL = timezone(timedelta(hours=-5))  # the web host logs in its local zone; app and auth logs are UTC
START = datetime(2025, 9, 15, 0, 0, tzinfo=timezone.utc)
USERS = [f"{f}{l}" for f in "abcdefghjklmnprstw" for l in ["allen", "brooks", "chen", "diaz", "foster", "gray", "hughes", "ito"]]
VICTIM = "mfoster"
UAS = ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36",
       "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15",
       "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
       "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"]
PAGES = ["/", "/dashboard", "/reports", "/api/reports?page=1", "/api/reports?page=2", "/static/app.js", "/static/app.css",
         "/api/me", "/settings", "/help", "/favicon.ico", "/api/notifications"]
FILES = ["handbook.pdf", "q2-summary.pdf", "roadmap.pptx", "team-photo.jpg", "onboarding.docx", "travel-policy.pdf"]
home_ip = {u: f"10.{rng.randint(10, 40)}.{rng.randint(0, 255)}.{rng.randint(2, 254)}" for u in USERS}
ATTACKER = "203.0.113.77"
SCANNER = "198.51.100.23"
SSH_BRUTE = "192.0.2.50"

web, app, auth = [], [], []  # (datetime, line)


def nginx(t, ip, method, path, status, size, ua, user="-"):
    ts = t.astimezone(LOCAL).strftime("%d/%b/%Y:%H:%M:%S %z")
    web.append((t, f'{ip} - {user} [{ts}] "{method} {path} HTTP/1.1" {status} {size} "-" "{ua}"'))


def applog(t, **ev):
    app.append((t, json.dumps({"ts": t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", **ev})))


def sshd(t, msg):
    auth.append((t, f"{t.strftime('%b %e %H:%M:%S')} files01 sshd[{rng.randint(1000, 60000)}]: {msg}"))


# ---- ordinary traffic
total = PER_DAY * 3
for _ in range(total):
    t = START + timedelta(seconds=rng.random() * 3 * 86400)
    u = rng.choice(USERS)
    ip, ua = home_ip[u], UAS[USERS.index(u) % len(UAS)]
    r = rng.random()
    if r < 0.01:
        nginx(t, ip, "POST", "/login", 302, 0, ua)
        applog(t, event="login", user=u, ip=ip, ok=True)
    elif r < 0.012:
        nginx(t, ip, "POST", "/login", 401, 41, ua)
        applog(t, event="login", user=u, ip=ip, ok=False, reason="bad_password")
    elif r < 0.02:
        f = rng.choice(FILES)
        nginx(t, ip, "GET", f"/files/{f}", 200, rng.randint(20_000, 900_000), ua, u)
        applog(t, event="download", user=u, ip=ip, file=f)
    else:
        nginx(t, ip, "GET", rng.choice(PAGES), rng.choice([200] * 30 + [304, 304, 404]), rng.randint(200, 40_000), ua, u)

# ---- decoy 1: a loud scanner that never gets in
t = START + timedelta(hours=20, minutes=13)
for i in range(6000):
    t += timedelta(seconds=rng.random() * 0.8)
    p = rng.choice(["/wp-admin/", "/.env", "/phpmyadmin/", "/admin.php", "/.git/config", "/xmlrpc.php", "/cgi-bin/luci",
                    "/api/v1/../../etc/passwd", "/login?user=admin'--", "/backup.zip"])
    nginx(t, SCANNER, rng.choice(["GET", "GET", "POST"]), p, rng.choice([404, 404, 404, 403, 400]), 150, "zgrab/0.x")

# ---- decoy 2: an ssh brute force that fails
t = START + timedelta(days=1, hours=3)
for i in range(4000):
    t += timedelta(seconds=rng.random() * 2)
    sshd(t, f"Failed password for invalid user {rng.choice(['root', 'admin', 'oracle', 'test', 'ubuntu'])} from {SSH_BRUTE} port {rng.randint(30000, 65000)} ssh2")

# ---- ordinary ssh logins by admins
for _ in range(60):
    t = START + timedelta(seconds=rng.random() * 3 * 86400)
    sshd(t, f"Accepted publickey for deploy from 10.0.0.{rng.randint(2, 9)} port {rng.randint(30000, 65000)} ssh2")

# ---- decoy 3: the victim's own normal login and downloads from home
for k in range(4):
    t = START + timedelta(days=k % 3, hours=13 + k, minutes=rng.randint(0, 59))
    nginx(t, home_ip[VICTIM], "POST", "/login", 302, 0, UAS[1])
    applog(t, event="login", user=VICTIM, ip=home_ip[VICTIM], ok=True)

# ---- the intrusion: a slow password spray, one success, then the export
t0 = START + timedelta(days=1, hours=22, minutes=41, seconds=17)
first = t0.replace(microsecond=0)
t = first
nginx(t, ATTACKER, "GET", "/login", 200, 3120, UAS[0])
targets = [u for u in USERS if u != VICTIM]
rng.shuffle(targets)
for i, u in enumerate(targets[:117] + [VICTIM]):
    t += timedelta(seconds=rng.randint(25, 70))
    ok = u == VICTIM
    nginx(t, ATTACKER, "POST", "/login", 302 if ok else 401, 0 if ok else 41, UAS[0])
    applog(t, event="login", user=u, ip=ATTACKER, ok=ok, **({} if ok else {"reason": "bad_password"}))
login_at = t
for p in ["/dashboard", "/api/me", "/reports", "/api/reports?page=1", "/api/reports?page=2", "/api/reports?page=3&include=restricted"]:
    t += timedelta(seconds=rng.randint(3, 20))
    nginx(t, ATTACKER, "GET", p, 200, rng.randint(900, 30_000), UAS[0], VICTIM)
STOLEN = "payroll-2025-q3.csv"
t += timedelta(seconds=41)
nginx(t, ATTACKER, "GET", "/api/export?report=payroll&quarter=2025-q3", 302, 0, UAS[0], VICTIM)
applog(t, event="export", user=VICTIM, ip=ATTACKER, report="payroll", file=STOLEN)
t += timedelta(seconds=2)
nginx(t, ATTACKER, "GET", f"/files/{STOLEN}", 200, 4_812_337, UAS[0], VICTIM)
applog(t, event="download", user=VICTIM, ip=ATTACKER, file=STOLEN)
t += timedelta(seconds=30)
nginx(t, ATTACKER, "GET", "/logout", 302, 0, UAS[0], VICTIM)

# ---- write: nginx rotated daily (oldest gzipped), app and auth as single files
os.makedirs(f"{OUT}/nginx", exist_ok=True)
web.sort(key=lambda x: x[0])
days = [START + timedelta(days=d) for d in range(3)]
names = ["access.log.2.gz", "access.log.1", "access.log"]
for d, name in zip(days, names):
    lo, hi = d, d + timedelta(days=1)
    lines = "\n".join(l for tt, l in web if lo <= tt < hi) + "\n"
    path = f"{OUT}/nginx/{name}"
    if name.endswith(".gz"):
        open(path, "wb").write(gzip.compress(lines.encode(), mtime=0))  # mtime=0 keeps the bytes reproducible
    else:
        open(path, "w").write(lines)
for name, rows in (("app.log", app), ("auth.log", auth)):
    rows.sort(key=lambda x: x[0])
    open(f"{OUT}/{name}", "w").write("\n".join(l for _, l in rows) + "\n")
print(json.dumps({"attacker_ip": ATTACKER, "account": VICTIM, "first_request": first.strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "file": STOLEN, "login_at": login_at.strftime("%Y-%m-%dT%H:%M:%SZ")}))
