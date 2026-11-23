"""Reference investigation: find the IP that sprayed /login across many accounts and then got in, and follow it."""
import gzip, json, re, sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

L = Path(sys.argv[1])
NGX = re.compile(r'^(\S+) \S+ \S+ \[([^\]]+)\] "(\S+) (\S+) [^"]*" (\d{3})')


def nginx_lines():
    for p in sorted((L / "nginx").iterdir()):
        fh = gzip.open(p, "rt") if p.suffix == ".gz" else open(p)
        yield from fh


first_seen, fails, wins = {}, defaultdict(int), defaultdict(int)
for line in nginx_lines():
    m = NGX.match(line)
    if not m:
        continue
    ip, ts, method, path, status = m.groups()
    t = datetime.strptime(ts, "%d/%b/%Y:%H:%M:%S %z").astimezone(timezone.utc)  # nginx logs in local time
    if ip not in first_seen or t < first_seen[ip]:
        first_seen[ip] = t
    if method == "POST" and path == "/login":
        if status == "401":
            fails[ip] += 1
        else:
            wins[ip] += 1
# The attacker: many failed logins from one address and at least one success.
attacker = max((ip for ip in fails if wins[ip]), key=lambda ip: fails[ip])
account, file = None, None
for line in open(L / "app.log"):
    e = json.loads(line)
    if e.get("ip") != attacker:
        continue
    if e["event"] == "login" and e["ok"]:
        account = e["user"]
    if e["event"] == "download":
        file = e["file"]
ans = {"attacker_ip": attacker, "account": account,
       "first_request": first_seen[attacker].strftime("%Y-%m-%dT%H:%M:%SZ"), "file": file}
print(json.dumps(ans))
json.dump(ans, open("/workspace/answer.json", "w"), indent=1)
