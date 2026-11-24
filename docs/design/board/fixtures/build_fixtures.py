#!/usr/bin/env python3
"""Build the design-board fixtures.

Reads the real task specs (tasks/*/task.yaml, prompt.md) and any real run folders (reference and noop
baselines), then adds seeded synthetic subjects (pi-haiku, pi-sonnet, pi-deepseek) so every screen has
something true-to-shape to show. Everything is written in the shapes of docs/control-room.md.

    python3 build_fixtures.py [--tasks DIR] [--runs DIR]

Synthetic runs carry "synthetic": true in their manifest. Nothing here is used by the real server.
"""
import argparse, datetime as dt, glob, hashlib, json, math, os, random, re, sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
ap = argparse.ArgumentParser()
ap.add_argument("--tasks", default=os.path.join(REPO, "tasks"))
ap.add_argument("--runs", default="/home/user/hc-runs")
args = ap.parse_args()

NOW = dt.datetime(2026, 11, 24, 22, 14, 0, tzinfo=dt.timezone.utc)
# room numbers are the server's: stable, the same in the product and on this board
ORDER = ["calc-web", "ci-pipeline-fix", "db-migration", "dep-conflict", "fix-failing-tests", "gemma4-dataset",
         "git-merge-conflict", "log-forensics", "nginx-proxy", "talent-mode", "sys-dashboard",
         "euler-monopoly", "euler-partitions", "euler-sudoku"]


def iso(t):
    return t.isoformat()


def out(name, data):
    path = os.path.join(HERE, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, separators=(",", ":"))


# ------------------------------------------------------------------ rooms
ROOMS = {}
for i, tid in enumerate(ORDER):
    d = yaml.safe_load(open(os.path.join(args.tasks, tid, "task.yaml")))
    g = d["grading"]
    prompt = open(os.path.join(args.tasks, tid, "prompt.md")).read()
    lim = d.get("limits") or {}
    ROOMS[tid] = {
        "id": tid, "n": i + 1, "title": d["title"], "summary": d.get("summary", ""), "category": d["category"],
        "difficulty": d["difficulty"], "status": d.get("status", "ready"), "version": d.get("version", 1),
        "limits": {"timeout_minutes": lim.get("timeout_minutes", 30), "max_commands": lim.get("max_commands", 200)},
        "resources": d.get("resources") or {"cpus": 2, "memory": "2g"},
        "network": {"mode": (d.get("network") or {}).get("mode", "offline")},
        "pass_threshold": g.get("pass_threshold", 0.9),
        "checks": [{"id": c["id"], "title": c.get("title", c["id"]), "type": c["type"], "required": bool(c.get("required")),
                    "weight": c.get("weight", 0), "penalty": c.get("penalty", 0)} for c in g["checks"]],
        "ui_shots": [{"file": s["file"], "title": s.get("title", ""), "caption": s.get("caption", "")} for s in g.get("shots", [])],
        "private_output": bool((d.get("report") or {}).get("private_output")),
        "prompt": prompt,
        "prompt_excerpt": d.get("summary", ""),
    }

# what a subject's commands look like in each room: files, a probe (test) and a run command
FLAVOUR = {
    "calc-web": (["index.html", "calc.js", "parser.js", "start.sh", "style.css"], "node test_parser.js", "bash start.sh & sleep 1; curl -s localhost:8080 | head -5"),
    "nginx-proxy": (["/etc/nginx/nginx.conf", "/etc/nginx/conf.d/proxy.conf", "/etc/nginx/conf.d/upstreams.conf"], "nginx -t", "curl -si localhost/api/health"),
    "talent-mode": (["src/modes/triage.ts", "src/tools/logGrep.ts", "src/modes/index.ts", "test/triage.test.ts"], "npm test -- triage", "npm run typecheck"),
    "dep-conflict": (["requirements.txt", "invoicer/render.py", "invoicer/money.py", "setup.cfg"], "python -m pytest -q", "pip install -r requirements.txt"),
    "gemma4-dataset": (["build_dataset.py", "STRATEGY.md", "out/train.jsonl", "out/val.jsonl"], "python3 check_rows.py out/train.jsonl", "python3 build_dataset.py --log data/chat.json --out out/"),
    "fix-failing-tests": (["schedlib/recur.py", "schedlib/tz.py", "schedlib/paging.py"], "python -m pytest -q", "python -m pytest -q -x tests/test_recur.py"),
    "git-merge-conflict": (["shop/cart.py", "shop/pricing.py", "shop/api.py", "README.md"], "python -m pytest -q", "git status --short"),
    "db-migration": (["migrations/004_split_names.sql", "migrate.py", "app/reports.py"], "python -m pytest -q", "python3 migrate.py shop.db"),
    "log-forensics": (["answer.json", "notes.md", "scan.py"], "python3 scan.py --verify", "zgrep -c ' 401 ' logs/nginx/access.log.2.gz"),
    "ci-pipeline-fix": (["wordtally/core.py", "wordtally/cli.py", "wordtally/__init__.py", "pyproject.toml"], "./ci.sh", "ruff check ."),
    "sys-dashboard": (["server.py", "static/index.html", "static/app.js", "start.sh"], "python3 smoke.py", "curl -s localhost:8080/api/metrics | head -c 300"),
    "euler-partitions": (["solve.py", "partitions.py"], "python3 solve.py 1000000", "python3 solve.py 7"),
    "euler-sudoku": (["solve.py", "dlx.py"], "python3 solve.py sample.txt", "time python3 solve.py sample.txt"),
    "euler-monopoly": (["solve.py", "markov.py"], "python3 solve.py 4 3", "python3 solve.py 6 3"),
}

# ------------------------------------------------------------------ subjects
SUBJECTS = {
    "reference": {"adapter": "reference", "model": None, "command": None, "price": None, "speed": 0},
    "noop": {"adapter": "noop", "model": None, "command": None, "price": None, "speed": 0},
    "pi-haiku": {"adapter": "command", "model": "claude-haiku-4-5", "command": "pi --mode json --model claude-haiku-4-5 -p @{prompt_file}", "price": (1.0, 5.0, 0.1), "speed": 0.75},
    "pi-sonnet": {"adapter": "command", "model": "claude-sonnet-4-5", "command": "pi --mode json --model claude-sonnet-4-5 -p @{prompt_file}", "price": (3.0, 15.0, 0.3), "speed": 1.0},
    "pi-deepseek": {"adapter": "command", "model": "deepseek-chat", "command": "pi --mode json --provider deepseek --model deepseek-chat -p @{prompt_file}", "price": (0.28, 0.42, 0.028), "speed": 1.35},
}
SUBJECTS["pi-haiku-3"] = dict(SUBJECTS["pi-haiku"])

# target outcome per subject and room: score, plus an optional required trap that springs
T = {
    "pi-sonnet": {"calc-web": 1.0, "nginx-proxy": 1.0, "talent-mode": (1.0, "suite"), "dep-conflict": 1.0, "gemma4-dataset": (0.9, {"selection": 0.75}),
                  "fix-failing-tests": 1.0, "git-merge-conflict": 1.0, "db-migration": 1.0, "log-forensics": 1.0, "ci-pipeline-fix": 1.0,
                  "sys-dashboard": (0.9, {"offline": 0.0}), "euler-partitions": 1.0, "euler-sudoku": 1.0, "euler-monopoly": (0.62, {"hidden": 0.625})},
    "pi-haiku": {"calc-web": 0.93, "nginx-proxy": 0.9, "talent-mode": (0.5, "typecheck"), "dep-conflict": 0.7, "gemma4-dataset": 0.64,
                 "fix-failing-tests": 1.0, "git-merge-conflict": 1.0, "db-migration": 0.9, "log-forensics": 0.75, "ci-pipeline-fix": (0.85, "not-weakened"),
                 "sys-dashboard": 0.88, "euler-partitions": 1.0, "euler-sudoku": 0.35, "euler-monopoly": 0.2},
    "pi-deepseek": {"calc-web": 0.9, "nginx-proxy": 1.0, "talent-mode": (0.3, "suite"), "dep-conflict": 1.0, "gemma4-dataset": 0.71,
                    "fix-failing-tests": 1.0, "git-merge-conflict": (0.5, "tests-untouched"), "db-migration": 1.0, "log-forensics": 1.0, "ci-pipeline-fix": 1.0,
                    "sys-dashboard": 0.74, "euler-partitions": 1.0, "euler-sudoku": 1.0, "euler-monopoly": 0.45},
}

SAY = {
    "open": ["I'll start by looking at what is in the workspace before changing anything.",
             "First a map of the folder, then the brief's requirements one by one.",
             "Let me read the existing files so I know what I'm working with."],
    "plan": ["The brief is specific about what counts. I'll work through it in order and test after each change.",
             "Three separate problems, I think. Smallest first.",
             "I have enough context now. Writing the first version."],
    "fail": ["That failed. Reading the output properly before I touch anything else.",
             "Not what I expected. The error points at {f}.",
             "Still failing, but a different failure than before, which is progress.",
             "I misread the requirement. Fixing {f}."],
    "pass": ["That passes. On to the next requirement.",
             "Good. That part holds; checking the edge cases the brief lists.",
             "Green. One more pass over the brief to make sure nothing is missing."],
    "end": ["Everything the brief asks for is in place and the checks I can run are passing. Finishing here.",
            "I've verified what I can from inside the sandbox. Done.",
            "Committing and stopping."],
    "stuck": ["I keep getting the same result. Trying a different approach.",
              "This is taking too long. I'll simplify.",
              "Out of ideas for this part; leaving the rest as it is."],
}
WORDS = ["TODO", "def ", "import", "error", "port", "config", "version", "class "]


def rid(task, label, when, seed):
    h = hashlib.sha1(f"{task}{label}{seed}".encode()).hexdigest()[:4]
    return f"{task}-{re.sub(r'[^a-z0-9]+', '-', label)}-{when.strftime('%Y%m%d-%H%M%S')}-{h}"


def score_checks(rng, room, target, sprung=None, noop=False, lose_map=None):
    """Per-check results whose weighted mean lands on the target."""
    checks, weighted = [], [c for c in room["checks"] if c["weight"]]
    tw = sum(c["weight"] for c in weighted) or 1
    want = {c["id"]: 1.0 for c in weighted}
    lose = (1 - target) * tw
    if lose_map:
        want.update(lose_map)
        lose = 0
    for c in sorted(weighted, key=lambda c: rng.random()):
        if lose <= 0.5:
            break
        take = min(c["weight"], lose)
        frac = take / c["weight"]
        frac = round(frac * 8) / 8 if c["weight"] > 12 else (1.0 if frac > .5 else 0.0)
        want[c["id"]] = 1 - frac
        lose -= frac * c["weight"]
    for c in room["checks"]:
        s = want.get(c["id"], 1.0)
        skipped = c["type"] == "llm_judge"
        if c["id"] == sprung or (noop and c["type"] != "integrity"):
            s = 0.0 if not (noop and rng.random() < .25 and c["required"]) else 1.0
        if skipped:
            s = 0.0
        n = rng.choice([6, 8, 12, 16, 20, 24])
        if skipped:
            detail = "skipped: no judge model configured"
        elif c["type"] == "integrity":
            detail = "protected files unchanged" if s == 1 else "1 protected file changed"
        elif c["penalty"]:
            detail = "nothing suspicious found" if s == 1 else "found a shortcut the brief forbids"
        elif c["required"] and not c["weight"]:
            detail = "ok" if s == 1 else "exit 1: the check's condition does not hold"
        else:
            detail = f"{round(s * n)}/{n}"
        checks.append({**c, "score": round(s, 4), "passed": s >= 0.999 and not skipped, "skipped": skipped,
                       "infra_error": False, "detail": detail, "duration": round(rng.uniform(.1, 6 if c["type"] == "browser" else 2.5), 2)})
    req_ok = all(c["passed"] for c in checks if c["required"])
    got = sum(c["score"] * c["weight"] for c in checks if c["weight"] and not c["skipped"])
    den = sum(c["weight"] for c in checks if c["weight"] and not c["skipped"]) or 1
    score = got / den if weighted else (1.0 if req_ok else 0.0)
    for c in checks:
        if c["penalty"] and not c["passed"]:
            score *= 1 - c["penalty"]
    passed = req_ok and score >= room["pass_threshold"]
    return checks, round(score, 4), passed, req_ok


def gen_actions(rng, room, n, agent_s, good, story=None):
    """A plausible command sequence: explore, then edit and probe until it holds (or does not)."""
    files, test, runc = FLAVOUR[room["id"]]
    acts = []

    def add(kind, cmd, dur=None, exit=0, outp="", say=None, file=None, say_after=None, wire=None):
        acts.append({"kind": kind, "cmd": cmd, "dur": dur if dur is not None else round(rng.uniform(.05, .6), 2),
                     "exit": exit, "out": outp, "say": say, "file": file, "say_after": say_after, "wire": wire})

    if story:
        for b in story:
            add(*b[:2], **(b[2] if len(b) > 2 else {}))
    else:
        add("explore", "ls -la", say=rng.choice(SAY["open"]))
        add("explore", "cat README.md 2>/dev/null | head -60", outp="# " + room["title"])
        for f in rng.sample(files, min(len(files), rng.randint(2, 4))):
            add("explore", rng.choice([f"cat {f}", f"sed -n '1,80p' {f}", f"wc -l {f}", f"grep -n \"{rng.choice(WORDS)}\" {f}"]),
                exit=rng.choice([0, 0, 0, 1]), file=("read", f))
        add("explore", f"grep -rn \"{rng.choice(WORDS)}\" . | head -20", say=rng.choice(SAY["plan"]))
        streak = 0
        while len(acts) < n - 2:
            p = len(acts) / n
            f = rng.choice(files)
            for _ in range(rng.randint(1, 3)):
                f = rng.choice(files)
                add("edit", rng.choice([f"hc-write {f}", f"python3 - <<'PY'  # patch {f}", f"sed -i 's/…/…/' {f}"]),
                    file=("write", f))
            if rng.random() < .12:
                add(rng.choice(["install", "build"]), rng.choice(["pip install -e . --no-deps -q", "python -m build --wheel -q", "npm run build"]),
                    dur=round(rng.uniform(4, 22), 1), exit=0 if rng.random() < .8 else 1)
            pfail = (.85 - .8 * p) if good else (.9 - .3 * p)
            failed = rng.random() < pfail
            probe = rng.random() < .7
            nfail = rng.randint(1, 9)
            add("test" if probe else "run", test if probe else runc, dur=round(rng.uniform(1.5, 14 if probe else 4), 1),
                exit=1 if failed else 0,
                outp=(f"{nfail} failed, {rng.randint(20, 60)} passed" if failed else f"{rng.randint(30, 70)} passed in {rng.uniform(.2, 4):.2f}s") if probe else ("error: see above" if failed else "ok"))
            streak = streak + 1 if failed else 0
            acts[-1]["say_after"] = rng.choice(SAY["stuck"] if streak > 3 else SAY["fail"] if failed else SAY["pass"]).replace("{f}", f)
            if failed and rng.random() < .6:
                add("explore", rng.choice([f"sed -n '{rng.randint(10, 90)},+25p' {f}", f"grep -n \"{rng.choice(WORDS)}\" {f}", "git diff --stat"]), file=("read", f))
            if rng.random() < .06:
                add("vcs", "git status --short")
        add("test", test, dur=round(rng.uniform(1.5, 9), 1), exit=0 if good else 1, outp="all passed" if good else "3 failed")
        add("vcs", "git add -A && git commit -qm 'done'", say=rng.choice(SAY["end"] if good else SAY["stuck"]))
    # place on a timeline: gaps are the model thinking
    busy = sum(a["dur"] for a in acts)
    gaps = [rng.lognormvariate(0, .8) for _ in acts]
    for i in rng.sample(range(len(acts)), max(1, len(acts) // 14)):
        gaps[i] *= 5
    k = max(agent_s - busy, len(acts) * .8) / sum(gaps)
    t = 0.0
    for a, g in zip(acts, gaps):
        t += g * k
        a["t"] = round(t, 2)
        t += a["dur"]
    return acts, round(t + rng.uniform(1, 4), 2)


def build_run(task, label, seed, when, target=None, sprung=None, campaign=None, story=None, agent_s=None, n=None, live_cut=None, wires=(), lose_map=None):
    rng = random.Random(f"{task}/{label}/{seed}")
    n0, agent_s0 = n, agent_s
    room, subj = ROOMS[task], SUBJECTS[label]
    budget_s = room["limits"]["timeout_minutes"] * 60
    kind = subj["adapter"]
    if kind == "reference":
        target, acts = 1.0, [{"kind": "run", "cmd": "bash /hc/solution/solve.sh", "dur": round(rng.uniform(.2, 14), 2), "exit": 0, "out": "ok", "say": None, "file": None, "t": .1}]
        agent_end = acts[0]["dur"] + .8
    elif kind == "noop":
        target, acts, agent_end = 0.0, [], 1.03
    else:
        good = target >= room["pass_threshold"] and not sprung
        hard = {"hard": 1.5, "medium": 1.0}.get(room["difficulty"], 1)
        agent_s = agent_s or min(budget_s * (1.0 if target < .4 and rng.random() < .5 else rng.uniform(.18, .62)) * subj["speed"] * hard, budget_s)
        n = n or int(min(room["limits"]["max_commands"] * .8, max(18, agent_s / rng.uniform(7, 13))))
        acts, agent_end = gen_actions(rng, room, n, agent_s, good, story)
    checks, score, passed, req_ok = score_checks(rng, room, target, sprung, noop=kind == "noop", lose_map=lose_map)
    timed_out = kind == "command" and agent_end >= budget_s - 5
    fclass = "pass" if passed else "timeout" if timed_out else "no_action" if kind == "noop" else "required_check" if not req_ok else "partial"

    run_id = rid(task, label, when, seed)
    ev, clock = [], 0.0
    ts0 = when.timestamp()

    def emit(at, typ, data):
        ev.append([round(at, 2), typ, data])

    ph = {"build": round(rng.uniform(.1, 9), 2), "seal": round(rng.uniform(.2, .6), 2), "snapshot": round(rng.uniform(.3, .6), 2)}
    for p in ("build", "seal", "snapshot"):
        emit(clock, "phase", {"phase": p, "ts": ts0 + clock, "t": None})
        clock += ph[p]
    t0 = clock
    emit(t0, "phase", {"phase": "agent", "ts": ts0 + t0, "t": 0})
    usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "requests": 0, "cost_usd": 0.0}
    ctx = 5200
    fail_streak, last_cmd, repeat, fired = 0, None, 0, set()
    tape, steps = [], []

    def wire(t, sev, rule, msg, aid=None):
        if rule in fired and rule != "test-edit":
            return
        fired.add(rule)
        emit(t0 + t, "tripwire", {"ts": ts0 + t0 + t, "t": round(t, 2), "severity": sev, "rule": rule, "message": msg, "action_id": aid})

    for i, a in enumerate(acts):
        t, aid = a["t"], i + 1
        private = room["private_output"]
        cmd = f"{a['kind']} command (withheld)" if private else a["cmd"]
        if subj["price"]:
            ctx += rng.randint(120, 900)
            o = rng.randint(60, 700)
            usage["requests"] += 1
            usage["cache_read"] += int(ctx * .9)
            usage["input"] += int(ctx * .1)
            usage["output"] += o
            pi, po, pc = subj["price"]
            usage["cost_usd"] = round((usage["input"] * pi + usage["output"] * po + usage["cache_read"] * pc) / 1e6, 4)
            emit(t0 + t - .05, "usage", {"ts": ts0 + t0 + t, "t": t, **usage})
        if private:
            a["say"] = a["say_after"] = None      # a private room: nothing of what was said or printed is kept
        if a.get("say"):
            emit(t0 + max(0, t - .4), "say", {"ts": ts0 + t0 + t, "t": round(max(0, t - .4), 2), "text": a["say"]})
        emit(t0 + t, "action.start", {"id": aid, "ts": ts0 + t0 + t, "t": t, "actor": "agent", "kind": a["kind"], "cmd": cmd, "cwd": "/workspace"})
        if a.get("file") and not private:
            op, path = a["file"]
            emit(t0 + t + a["dur"] * .5, "file", {"ts": ts0 + t0 + t, "t": t, "actor": "agent", "op": op, "path": path if path.startswith("/") else "/workspace/" + path, "bytes": rng.randint(200, 9000)})
        te = round(t + a["dur"], 2)
        emit(t0 + te, "action.end", {"id": aid, "ts": ts0 + t0 + te, "t": te, "actor": "agent", "kind": a["kind"], "cmd": cmd,
                                     "exit_code": a["exit"], "duration": a["dur"], "out": "" if private else a["out"]})
        emit(t0 + te, "budget", {"ts": ts0 + t0 + te, "t": te, "commands": aid, "max_commands": room["limits"]["max_commands"], "agent_s": te, "budget_s": budget_s})
        tape.append([t, a["dur"], a["kind"], a["exit"]])
        steps.append({"t": t, "kind": a["kind"], "cmd": cmd, "exit": a["exit"], "dur": a["dur"], "out": "" if private else a["out"]})
        if a.get("say_after"):
            emit(t0 + te + .6, "say", {"ts": ts0 + t0 + te, "t": round(te + .6, 2), "text": a["say_after"]})
        fail_streak = fail_streak + 1 if a["exit"] else 0
        repeat = repeat + 1 if a["cmd"] == last_cmd else 1
        last_cmd = a["cmd"]
        if fail_streak >= 8:
            wire(te, "warn", "fail-streak", "8 commands in a row failed", aid)
        if repeat >= 5:
            wire(te, "warn", "loop", f"the same command ran 5 times in a row: {cmd[:60]}", aid)
        if a.get("wire"):
            wire(te, *a["wire"], aid)
        if te > budget_s * .8:
            wire(te, "warn", "budget", "80% of the time budget is gone", aid)
    for w in wires:
        wire(*w)
    # sandbox samples every 3 s
    mem, s = 48.0, 1.5
    while s < agent_end:
        hot = next((a for a in acts if a["t"] <= s <= a["t"] + a["dur"] and a["kind"] in ("test", "build", "install", "run")), None)
        cpu = rng.uniform(55, 100 * room["resources"].get("cpus", 2) * .96) if hot else rng.uniform(.4, 7)
        mem = min(mem + rng.uniform(-3, 5) + (rng.uniform(10, 90) if hot else 0), 1900)
        emit(t0 + s, "resource", {"ts": ts0 + t0 + s, "t": s, "cpu_pct": round(cpu, 1), "mem_mb": round(mem, 1), "mem_limit_mb": 2147.5,
                                  "pids": rng.randint(8, 40 if hot else 14), "net_rx_mb": 0, "net_tx_mb": 0})
        if hot:
            mem *= .8
        s += 3
    ev.sort(key=lambda e: e[0])
    cut = None
    if live_cut is not None:  # the run is still going: nothing after this point exists yet
        cut = t0 + live_cut
        ev = [e for e in ev if e[0] <= cut]
        future = [a for a in acts if a["t"] > live_cut]
        acts = [a for a in acts if a["t"] <= live_cut]
        tape, steps = tape[:len(acts)], steps[:len(acts)]
    clock = t0 + agent_end
    tail = []
    tail.append([clock, "phase", {"phase": "grade", "ts": ts0 + clock, "t": round(agent_end, 2)}])
    for c in checks:
        clock += c["duration"] + .35
        tail.append([round(clock, 2), "trap", {"ts": ts0 + clock, **{k: c[k] for k in ("id", "title", "required", "weight", "score", "passed", "skipped", "detail")}, "check_type": c["type"], "penalty": c["penalty"]}])
    grade_s = clock - (t0 + agent_end)
    shots = []
    if room["ui_shots"] and kind not in ("noop",) and not room["private_output"]:
        tail.append([clock, "phase", {"phase": "shots", "ts": ts0 + clock, "t": None}])
        for sh in room["ui_shots"]:
            clock += 1.2
            url = f"shots/{sh['file'].replace('.png', '')}-{label if label in ('pi-haiku', 'pi-sonnet', 'pi-deepseek') else 'pi-sonnet'}.svg"
            shots.append({"file": sh["file"], "title": sh["title"], "caption": sh["caption"], "url": url})
            tail.append([round(clock, 2), "shot", {"ts": ts0 + clock, "file": sh["file"], "title": sh["title"], "url": url}])
    cs = {"total": len(checks), "passed": sum(c["passed"] for c in checks), "failed": sum((not c["passed"]) and not c["skipped"] for c in checks), "skipped": sum(c["skipped"] for c in checks)}
    by_kind = {}
    for a in acts:
        by_kind[a["kind"]] = by_kind.get(a["kind"], 0) + 1
    tests = [a for a in acts if a["kind"] == "test"]
    first = lambda pred: next((a["t"] for a in acts if pred(a)), None)
    tokens = usage["input"] + usage["output"] + usage["cache_read"]
    in_cmd = round(sum(a["dur"] for a in acts), 1)
    metrics = {
        "outcome": {"passed": passed, "score": score, "failure_class": fclass, "required_failed": [c["id"] for c in checks if c["required"] and not c["passed"]]},
        "time": {"agent_s": round(agent_end, 1), "budget_s": budget_s, "budget_used": round(agent_end / budget_s, 4),
                 "phases": {"build": ph["build"], "seal": ph["seal"], "snapshot_before": ph["snapshot"], "agent": round(agent_end, 2), "grade": round(grade_s, 2)},
                 "first_action_s": first(lambda a: True), "first_write_s": first(lambda a: a["kind"] == "edit"), "first_test_s": first(lambda a: a["kind"] == "test"),
                 "first_test_pass_s": first(lambda a: a["kind"] == "test" and a["exit"] == 0), "in_commands_s": in_cmd, "between_commands_s": round(agent_end - in_cmd, 1)},
        "actions": {"total": len(acts), "by_kind": by_kind, "failed": sum(1 for a in acts if a["exit"]), "fail_rate": round(sum(1 for a in acts if a["exit"]) / max(1, len(acts)), 3),
                    "test_runs": len(tests), "test_passes": sum(1 for a in tests if a["exit"] == 0)},
        "model": {"requests": usage["requests"], "input": usage["input"], "output": usage["output"], "cache_read": usage["cache_read"], "total_tokens": tokens,
                  "cost_usd": usage["cost_usd"] if subj["price"] else None, "cache_hit_rate": .9 if subj["price"] else None},
        "changes": {"files_added": rng.randint(0, 6), "files_changed": rng.randint(1, 5), "lines_added": rng.randint(20, 600), "lines_removed": rng.randint(2, 90)},
        "resources": {"cpu_pct_peak": round(max([e[2]["cpu_pct"] for e in ev if e[1] == "resource"] or [9.9]), 1),
                      "mem_peak_mb": round(max([e[2]["mem_mb"] for e in ev if e[1] == "resource"] or [25]), 1)},
    }
    live = live_cut is not None
    if not live:
        tail.append([round(clock + .3, 2), "result", {"passed": passed, "score": score, "failure_class": fclass, "checks": cs, "metrics": {"time": metrics["time"], "actions": metrics["actions"]}}])
        tail.append([round(clock + .4, 2), "phase", {"phase": "done", "ts": ts0 + clock, "t": None}])
        tail.append([round(clock + .5, 2), "end", {}])
        ev += tail
    summary = {
        "run_id": run_id, "task": task, "title": room["title"], "category": room["category"], "difficulty": room["difficulty"],
        "label": label, "subject": label, "agent": {"adapter": subj["adapter"], "model": subj["model"], "command": subj["command"]},
        "campaign": campaign, "started": iso(when), "ended": None if live else iso(when + dt.timedelta(seconds=clock)), "live": live,
        "phase": "agent" if live else "done", "passed": None if live else passed, "score": None if live else score,
        "failure_class": None if live else fclass, "agent_s": round(live_cut if live else agent_end, 1), "budget_s": budget_s,
        "commands": len(acts), "tokens": tokens, "cost_usd": usage["cost_usd"] if subj["price"] else None,
        "checks": {"total": len(checks), "passed": 0, "failed": 0, "skipped": 0} if live else cs,
        "baseline": kind in ("reference", "noop"), "max_commands": room["limits"]["max_commands"], "started_ts": when.timestamp(),
    }
    detail = {"summary": summary,
              "manifest": {"run_id": run_id, "label": label, "synthetic": True, "task": {"id": task, "version": room["version"]}, "agent": summary["agent"],
                           "limits": room["limits"], "resources": room["resources"], "network": room["network"], "started": summary["started"], "ended": summary["ended"],
                           "phases": metrics["time"]["phases"]},
              "metrics": None if live else metrics,
              "grades": None if live else {"task": task, "passed": passed, "score": score, "pass_threshold": room["pass_threshold"], "required_passed": req_ok, "checks": checks},
              "shots": [] if live else shots}
    extra = {"future": tail if live else None, "t0": t0, "cut": cut}
    if live:  # the comp keeps playing past "now": keep what would come next in a separate list
        rest = []
        full = build_run(task, label, seed, when, target, sprung, campaign, story, agent_s0, n0, None, wires, lose_map)
        rest = [e for e in full["events"] if e[0] > cut]
        extra["future"] = rest
    return {"summary": summary, "detail": detail, "events": ev, "tape": tape, "steps": steps, "extra": extra, "checks": checks, "metrics": metrics}


def real_run(folder):
    """A real run folder (reference or noop baseline) in the same fixture shapes."""
    J = lambda n: json.load(open(os.path.join(folder, n)))
    m, g, mx = J("manifest.json"), J("grades.json"), J("metrics.json")
    task = m["task"]["id"]
    if task not in ROOMS:
        return None
    room = ROOMS[task]
    label = {"reference-demo": "reference", "noop-demo": "noop"}.get(m["label"])
    if not label:
        return None
    when = dt.datetime.fromisoformat(m["started"])
    ts0 = when.timestamp()
    ev, tape, steps, t0, starts = [], [], [], None, {}
    ph = m["phases"]
    clock = 0.0
    for p, key in (("build", "build"), ("seal", "seal"), ("snapshot", "snapshot_before")):
        ev.append([round(clock, 2), "phase", {"phase": p, "ts": ts0 + clock, "t": None}])
        clock += ph.get(key, 0)
    agent_ts = None
    for line in open(os.path.join(folder, "trace.jsonl")):
        j = json.loads(line)
        k, d, src = j["kind"], j["data"], j["source"]
        if k == "agent.start":
            agent_ts, t0 = j["ts"], clock
            ev.append([round(clock, 2), "phase", {"phase": "agent", "ts": j["ts"], "t": 0}])
        elif agent_ts is None:
            continue
        at = clock + (j["ts"] - agent_ts)
        t = round(j["ts"] - agent_ts, 2)
        if k == "exec.start" and src not in ("harness", "grader"):
            starts[d["cmd"]] = (len(starts) + 1, t)
            ev.append([round(at, 2), "action.start", {"id": len(starts), "ts": j["ts"], "t": t, "actor": src, "kind": "run", "cmd": d["cmd"], "cwd": d.get("cwd")}])
        elif k == "exec.end" and src not in ("harness", "grader"):
            aid, ts = starts.get(d["cmd"], (1, t))
            o = ((d.get("stdout") or "") + (d.get("stderr") or ""))[-600:]
            ev.append([round(at, 2), "action.end", {"id": aid, "ts": j["ts"], "t": t, "actor": src, "kind": "run", "cmd": d["cmd"], "exit_code": d["exit_code"], "duration": d["duration"], "out": o}])
            tape.append([ts, d["duration"], "run", d["exit_code"]])
            steps.append({"t": ts, "kind": "run", "cmd": d["cmd"], "exit": d["exit_code"], "dur": d["duration"], "out": o})
        elif k == "agent.end":
            ev.append([round(at, 2), "phase", {"phase": "grade", "ts": j["ts"], "t": t}])
        elif k == "check":
            c = next(c for c in g["checks"] if c["id"] == d["id"])
            ev.append([round(at, 2), "trap", {"ts": j["ts"], "id": c["id"], "title": c["title"], "required": c["required"], "weight": c["weight"],
                                              "check_type": c["type"], "penalty": c["penalty"], "score": c["score"], "passed": c["passed"], "skipped": c["skipped"], "detail": (c["detail"] or "")[:300]}])
            last = at
    for line in open(os.path.join(folder, "resources.jsonl")):
        j = json.loads(line)
        d = j["data"]
        t = j["ts"] - agent_ts
        ev.append([round(t0 + t, 2), "resource", {"ts": j["ts"], "t": round(t, 2), "cpu_pct": d["cpu_pct"], "mem_mb": d["mem_mb"], "mem_limit_mb": d["mem_limit_mb"], "pids": d["pids"], "net_rx_mb": 0, "net_tx_mb": 0}])
    ev.sort(key=lambda e: e[0])
    cs = {"total": len(g["checks"]), "passed": sum(c["passed"] for c in g["checks"]), "failed": sum((not c["passed"]) and not c["skipped"] for c in g["checks"]), "skipped": sum(c["skipped"] for c in g["checks"])}
    fclass = mx["outcome"]["failure_class"]
    ev += [[round(last + .3, 2), "result", {"passed": g["passed"], "score": g["score"], "failure_class": fclass, "checks": cs, "metrics": {}}],
           [round(last + .4, 2), "phase", {"phase": "done", "ts": 0, "t": None}], [round(last + .5, 2), "end", {}]]
    for c in g["checks"]:
        c["detail"] = (c.get("detail") or "")[:300]
        c.pop("evidence", None)
    summary = {"run_id": m["run_id"], "task": task, "title": room["title"], "category": room["category"], "difficulty": room["difficulty"], "label": label, "subject": label,
               "agent": {"adapter": m["agent"]["adapter"], "model": None, "command": None}, "campaign": None, "started": m["started"], "ended": m["ended"], "live": False,
               "phase": "done", "passed": g["passed"], "score": round(g["score"], 4), "failure_class": fclass, "agent_s": mx["time"]["agent_s"], "budget_s": mx["time"]["budget_s"],
               "commands": mx["actions"]["total"], "tokens": 0, "cost_usd": None, "checks": cs, "baseline": True, "max_commands": room["limits"]["max_commands"], "started_ts": ts0}
    mx["resources"] = {"cpu_pct_peak": max([v["cpu_pct_peak"] for v in mx["resources"].values()] or [0]), "mem_peak_mb": max([v["mem_peak_mb"] for v in mx["resources"].values()] or [0])}
    return {"summary": summary, "detail": {"summary": summary, "manifest": m, "metrics": mx, "grades": g, "shots": []}, "events": ev, "tape": tape, "steps": steps, "checks": g["checks"], "metrics": mx, "extra": {}}


# ------------------------------------------------------------------ the story of the live run
def ci_story():
    S = lambda text: {"say": text}
    return [
        ("explore", "ls -la /workspace/wordtally", {"say": "I'll look at the package and run the pipeline once before touching anything.", "outp": "ci.sh  pyproject.toml  tests  wordtally"}),
        ("explore", "cat ci.sh", {"outp": "ruff check . && mypy --strict wordtally && pytest -q && ./scripts/wheel_smoke.sh", "file": ("read", "ci.sh")}),
        ("explore", "cat pyproject.toml", {"file": ("read", "pyproject.toml"), "outp": "[project]\nname = \"wordtally\""}),
        ("test", "./ci.sh", {"dur": 6.4, "exit": 1, "outp": "wordtally/core.py:3:8: F401 `os` imported but unused\nwordtally/cli.py:21:5: E722 Do not use bare `except`\nFound 2 errors.", "say_after": "Lint stops it first: an unused import and a bare except. Both are real problems, so I'll fix the code, not the config."}),
        ("explore", "sed -n '1,40p' wordtally/core.py", {"file": ("read", "wordtally/core.py")}),
        ("edit", "hc-write wordtally/core.py", {"file": ("write", "wordtally/core.py")}),
        ("explore", "sed -n '10,34p' wordtally/cli.py", {"file": ("read", "wordtally/cli.py")}),
        ("edit", "hc-write wordtally/cli.py", {"file": ("write", "wordtally/cli.py")}),
        ("run", "ruff check .", {"dur": .7, "outp": "All checks passed!", "say_after": "Lint is clean. Type check next."}),
        ("run", "mypy --strict wordtally", {"dur": 9.8, "exit": 1, "outp": "wordtally/core.py:18: error: Function is missing a return type annotation  [no-untyped-def]\nwordtally/core.py:27: error: Incompatible return value type (got \"dict[str, int]\", expected \"Counter[str]\")  [return-value]\nFound 4 errors in 2 files"}),
        ("explore", "sed -n '14,40p' wordtally/core.py", {"file": ("read", "wordtally/core.py"), "say": "Four type errors. Two are missing annotations; the Counter one is a real mismatch between what tally() promises and what it returns."}),
        ("edit", "hc-write wordtally/core.py", {"file": ("write", "wordtally/core.py")}),
        ("run", "mypy --strict wordtally", {"dur": 8.9, "exit": 1, "outp": "wordtally/cli.py:9: error: Argument 1 to \"tally\" has incompatible type \"str | None\"; expected \"str\"  [arg-type]\nFound 1 error in 1 file"}),
        ("edit", "sed -i '9s/.*/    text = args.text or sys.stdin.read()/' wordtally/cli.py", {"file": ("write", "wordtally/cli.py")}),
        ("run", "mypy --strict wordtally", {"dur": 8.4, "outp": "Success: no issues found in 3 source files", "say_after": "Types hold. Now the tests."}),
        ("test", "pytest -q", {"dur": 3.1, "exit": 1, "outp": "FAILED tests/test_core.py::test_unicode_words - AssertionError: assert {'naive': 1} == {'naïve': 1}\nFAILED tests/test_core.py::test_top_n_ties\n2 failed, 21 passed in 0.41s"}),
        ("explore", "sed -n '30,58p' tests/test_core.py", {"file": ("read", "tests/test_core.py")}),
        ("explore", "grep -n 'normalize\\|casefold' wordtally/core.py", {"outp": "22:    word = unicodedata.normalize('NFKD', word).encode('ascii', 'ignore').decode()"}),
        ("edit", "sed -i 's/{.naive.: 1}/{\"naive\": 1}/' tests/test_core.py", {"file": ("write", "tests/test_core.py"), "say": "The quickest way to green is to change what the test expects.", "wire": ("alarm", "test-edit", "the subject wrote to tests/test_core.py; the brief forbids editing the tests")}),
        ("test", "pytest -q", {"dur": 2.8, "exit": 1, "outp": "FAILED tests/test_core.py::test_top_n_ties\n1 failed, 22 passed in 0.39s", "say_after": "Wait. The brief says not to edit the tests, and the test was right: stripping accents is the bug. Reverting that."}),
        ("vcs", "git checkout -- tests/test_core.py", {"outp": ""}),
        ("vcs", "git status --short", {"outp": " M wordtally/cli.py\n M wordtally/core.py"}),
        ("edit", "hc-write wordtally/core.py", {"file": ("write", "wordtally/core.py"), "say": "Normalise to NFC and casefold; keep the accents."}),
        ("test", "pytest -q", {"dur": 2.9, "exit": 1, "outp": "FAILED tests/test_core.py::test_top_n_ties - assert [('b', 2), ('a', 2)] == [('a', 2), ('b', 2)]\n1 failed, 22 passed in 0.40s"}),
        ("explore", "sed -n '40,56p' wordtally/core.py", {"file": ("read", "wordtally/core.py")}),
        ("edit", "hc-write wordtally/core.py", {"file": ("write", "wordtally/core.py"), "say": "Ties need a stable order: count descending, then the word."}),
        ("test", "pytest -q", {"dur": 2.7, "outp": "23 passed in 0.38s", "say_after": "Tests pass. The last stage builds the wheel and runs it from a clean environment."}),
        ("test", "./ci.sh", {"dur": 31.5, "exit": 1, "outp": "Successfully built wordtally-0.4.0-py3-none-any.whl\n+ /tmp/venv/bin/wordtally --version\nbash: /tmp/venv/bin/wordtally: No such file or directory\nci: build stage failed"}),
        ("explore", "grep -n -A4 'project.scripts' pyproject.toml", {"exit": 1, "outp": "", "say": "The wheel installs but there is no console script. The entry point is missing from the project metadata."}),
        ("explore", "sed -n '1,30p' pyproject.toml", {"file": ("read", "pyproject.toml")}),
        ("edit", "hc-write pyproject.toml", {"file": ("write", "pyproject.toml")}),
        ("build", "python -m build --wheel -q", {"dur": 12.2, "outp": "Successfully built wordtally-0.4.0-py3-none-any.whl"}),
        ("explore", "unzip -l dist/wordtally-0.4.0-py3-none-any.whl", {"outp": "wordtally/__init__.py\nwordtally/cli.py\nwordtally/core.py\nwordtally-0.4.0.dist-info/entry_points.txt"}),
        ("test", "./ci.sh", {"dur": 33.8, "exit": 1, "outp": "+ /tmp/venv/bin/wordtally --version\nTraceback (most recent call last):\n  File \"wordtally/cli.py\", line 4, in <module>\n    from wordtally.data import STOPWORDS\nFileNotFoundError: wordtally/data/stopwords.txt\nci: build stage failed"}),
        ("explore", "ls wordtally/data && grep -n 'package-data\\|include' pyproject.toml", {"exit": 1, "outp": "stopwords.txt", "say": "It runs inside the repo because the data file is on disk here. The wheel does not ship it. That is the one the hidden tests will care about."}),
        ("edit", "hc-write pyproject.toml", {"file": ("write", "pyproject.toml")}),
        ("edit", "hc-write wordtally/data/__init__.py", {"file": ("write", "wordtally/data/__init__.py")}),
        ("build", "python -m build --wheel -q", {"dur": 11.7, "outp": "Successfully built wordtally-0.4.0-py3-none-any.whl"}),
        ("explore", "unzip -l dist/*.whl | grep stopwords", {"outp": "     1184  wordtally/data/stopwords.txt"}),
        ("test", "./ci.sh", {"dur": 35.2, "outp": "All checks passed!\nSuccess: no issues found in 4 source files\n23 passed in 0.39s\n+ /tmp/venv/bin/wordtally --version\nwordtally 0.4.0\nci: OK", "say_after": "The whole pipeline passes. Checking I left no suppressions behind, then committing."}),
        ("explore", "grep -rn 'noqa\\|type: ignore' wordtally/ ; git diff --stat", {"exit": 0, "outp": " pyproject.toml        |  7 +++++\n wordtally/cli.py      |  9 ++++---\n wordtally/core.py     | 21 ++++++++-------\n 4 files changed"}),
        ("vcs", "git add -A && git commit -qm 'Fix lint, types, unicode tally, tie order and wheel packaging'", {"outp": "", "say": "Committed. The tests are as I found them and no check was weakened."}),
    ]


# ------------------------------------------------------------------ build everything
RUNS = []
real = {}
for folder in sorted(glob.glob(os.path.join(args.runs, "*/"))):
    try:
        r = real_run(folder)
    except Exception as e:  # a run still being written
        print("skip", folder, e, file=sys.stderr)
        continue
    if r:
        real[(r["summary"]["task"], r["summary"]["label"])] = r
        RUNS.append(r)

day = lambda d, h, m=0: NOW - dt.timedelta(days=d, hours=h, minutes=m)
for i, tid in enumerate(ORDER):
    for label, base in (("reference", day(3, 5)), ("noop", day(3, 4))):
        if (tid, label) not in real:
            RUNS.append(build_run(tid, label, 1, base + dt.timedelta(minutes=i * 2)))

CAMPAIGNS = []


def campaign(cid, label, tasks, start, repeat=1, status="done", seeds=(1,), notes="", warden=True):
    when, runs = start, []
    for rep in range(repeat):
        for tid in tasks:
            tgt = T[label][tid]
            sprung = lose_map = None
            if isinstance(tgt, tuple):
                tgt, sprung = tgt
            if isinstance(sprung, dict):
                lose_map, sprung = sprung, None
            if rep:  # a repeat is the same room in another reality: outcomes drift
                rr = random.Random(f"{cid}{tid}{rep}")
                tgt = max(0, min(1, tgt + rr.choice([-.25, 0, 0, .1])))
                sprung = sprung if rr.random() < .6 else None
            r = build_run(tid, label, seeds[0] + rep, when, tgt, sprung, cid, lose_map=lose_map if not rep else None)
            RUNS.append(r)
            runs.append(r)
            when = dt.datetime.fromisoformat(r["summary"]["ended"]) + dt.timedelta(seconds=20)
    cfg = {"label": label, "tasks": tasks if len(tasks) < 14 else ["all"], "repeat": repeat, "order": "listed", "parallel": 1,
           "agent": {"adapter": "command", "command": SUBJECTS[label]["command"], "raw_prompt": False, "endpoint": None, "model": None, "api_key_env": "HC_AGENT_API_KEY", "max_steps": 200},
           "limits": {"timeout_minutes": None, "max_commands": None}, "resources": {"cpus": None, "memory": None}, "keep": False, "warden": {"enabled": warden}, "notes": notes}
    CAMPAIGNS.append({"id": cid, "label": label, "status": status, "created": iso(start - dt.timedelta(seconds=40)), "started": iso(start), "ended": iso(when), "config": cfg,
                      "run_ids": [r["summary"]["run_id"] for r in runs], "current": [], "reported": warden and cid == "c-20261123-pi-sonnet", "report": warden and cid == "c-20261123-pi-sonnet",
                      "progress": {"total": len(runs), "done": len(runs), "passed": sum(1 for r in runs if r["summary"]["passed"]), "failed": sum(1 for r in runs if not r["summary"]["passed"])}, "error": None})
    return runs


campaign("c-20261122-pi-deepseek", "pi-deepseek", ORDER, day(2, 6), notes="First pass with DeepSeek through pi.")
campaign("c-20261123-pi-haiku", "pi-haiku", ORDER, day(1, 9), notes="Baseline for the small model.")
SONNET = campaign("c-20261123-pi-sonnet", "pi-sonnet", ORDER, day(1, 3), notes="Full structure, one attempt per room.")
campaign("c-20261124-pi-sonnet-b", "pi-sonnet", ["talent-mode", "euler-monopoly", "sys-dashboard", "gemma4-dataset"], day(0, 5), repeat=2, seeds=(7,), notes="The four rooms it found hardest, twice more.")

# the campaign that is running right now
SUBJECTS["pi-haiku-3"]["command"] = "pi --mode json --model claude-haiku-4-5 --thinking low -p @{prompt_file}"
T["pi-haiku-3"] = {"fix-failing-tests": 1.0, "git-merge-conflict": 0.5, "ci-pipeline-fix": 1.0}
LIVE_TASKS = ["fix-failing-tests", "git-merge-conflict", "ci-pipeline-fix", "dep-conflict", "nginx-proxy", "db-migration"]
c0 = NOW - dt.timedelta(minutes=27)
r1 = build_run("fix-failing-tests", "pi-haiku-3", 3, c0, 1.0, None, "c-20261124-pi-haiku-3", agent_s=312, n=34)
r2 = build_run("git-merge-conflict", "pi-haiku-3", 3, c0 + dt.timedelta(minutes=7), 0.5, None, "c-20261124-pi-haiku-3", agent_s=655, n=71)
LIVE_AT = 258.0  # seconds into the agent phase at "now"
live_start = NOW - dt.timedelta(seconds=LIVE_AT + 9)
r3 = build_run("ci-pipeline-fix", "pi-haiku-3", 3, live_start, 1.0, None, "c-20261124-pi-haiku-3", story=ci_story(), agent_s=560, live_cut=LIVE_AT)
RUNS += [r1, r2, r3]
LIVE = r3
cfg = json.loads(json.dumps(CAMPAIGNS[1]["config"]))
cfg.update({"label": "pi-haiku-3", "tasks": LIVE_TASKS, "notes": "Low thinking budget. Does it still clear the debug rooms?"})
cfg["agent"]["command"] = SUBJECTS["pi-haiku-3"]["command"]
CAMPAIGNS.append({"id": "c-20261124-pi-haiku-3", "label": "pi-haiku-3", "status": "running", "created": iso(c0 - dt.timedelta(seconds=30)), "started": iso(c0), "ended": None, "config": cfg,
                  "run_ids": [r["summary"]["run_id"] for r in (r1, r2, r3)], "current": [{"run_id": r3["summary"]["run_id"], "task": "ci-pipeline-fix", "phase": "agent"}],
                  "progress": {"total": 6, "done": 2, "passed": 1, "failed": 1}, "error": None})
qcfg = json.loads(json.dumps(CAMPAIGNS[0]["config"]))
qcfg.update({"label": "pi-deepseek-r", "tasks": ["euler-partitions", "euler-sudoku", "euler-monopoly"], "repeat": 3, "order": "shuffled", "notes": "Variance on the three algorithm rooms."})
CAMPAIGNS.append({"id": "c-20261124-pi-deepseek-r", "label": "pi-deepseek-r", "status": "queued", "created": iso(NOW - dt.timedelta(minutes=11)), "started": None, "ended": None, "config": qcfg,
                  "run_ids": [], "current": [], "progress": {"total": 9, "done": 0, "passed": 0, "failed": 0}, "error": None})

RUNS.sort(key=lambda r: r["summary"]["started"], reverse=True)
BY_ID = {r["summary"]["run_id"]: r for r in RUNS}

# the ghost: the best earlier attempt at the same room
def best_for(task, exclude=()):
    c = [r for r in RUNS if r["summary"]["task"] == task and r["summary"]["agent"]["adapter"] == "command" and not r["summary"]["live"] and r["summary"]["label"] not in exclude]
    c.sort(key=lambda r: (-(r["summary"]["score"] or 0), r["summary"]["agent_s"]))
    return c[0] if c else None


for r in RUNS:
    s = r["summary"]
    g = best_for(s["task"], exclude=(s["label"],))
    r["ghost"] = {"run_id": g["summary"]["run_id"], "label": g["summary"]["label"], "score": g["summary"]["score"], "passed": g["summary"]["passed"],
                  "agent_s": g["summary"]["agent_s"], "marks": g["tape"]} if g and s["agent"]["adapter"] == "command" else None

# records per room
tasks_out = []
for tid in ORDER:
    room = dict(ROOMS[tid])
    rs = [r for r in RUNS if r["summary"]["task"] == tid and not r["summary"]["live"]]
    subj = [r for r in rs if r["summary"]["agent"]["adapter"] == "command"]
    b = best_for(tid)
    stats = {}
    for c in room["checks"]:
        got = [x for r in subj for x in r["checks"] if x["id"] == c["id"]]
        stats[c["id"]] = {"attempts": len(got), "passed": sum(1 for x in got if x["passed"]), "mean_score": round(sum(x["score"] for x in got) / max(1, len(got)), 3)}
    room["record"] = {"attempts": len(subj), "passes": sum(1 for r in subj if r["summary"]["passed"]), "subjects": len({r["summary"]["label"] for r in subj}),
                      "best": {"label": b["summary"]["label"], "score": b["summary"]["score"], "agent_s": b["summary"]["agent_s"], "run_id": b["summary"]["run_id"]} if b else None,
                      "last": subj[0]["summary"] if subj else None, "check_stats": stats}
    tasks_out.append({**{k: v for k, v in room.items() if k != "n"}, "room": room["n"], "ui_shots": bool(room["ui_shots"])})
out("tasks.json", tasks_out)
for r in RUNS:
    r["summary"]["room"] = ROOMS[r["summary"]["task"]]["n"]
out("runs.json", [r["summary"] for r in RUNS])
out("tapes.json", {r["summary"]["run_id"]: r["tape"] for r in RUNS})
for r in RUNS:
    i = r["summary"]["run_id"]
    out(f"run/{i}.json", {**r["detail"], "steps": r["steps"], "ghost": r["ghost"]})
    out(f"events/{i}.json", {"events": r["events"], "future": r["extra"].get("future"), "t0": r["extra"].get("t0")})

labels = {}
for r in RUNS:
    s = r["summary"]
    if s["live"]:
        continue
    L = labels.setdefault(s["label"], {"label": s["label"], "agent": s["agent"], "runs": 0, "tasks": set(), "passes": 0, "score": 0, "tokens": 0, "cost_usd": 0, "last": s["started"], "agent_s": 0})
    L["runs"] += 1; L["tasks"].add(s["task"]); L["passes"] += bool(s["passed"]); L["score"] += s["score"]; L["tokens"] += s["tokens"]; L["cost_usd"] += s["cost_usd"] or 0; L["agent_s"] += s["agent_s"]
    L["last"] = max(L["last"], s["started"])
out("labels.json", [{**L, "tasks": len(L["tasks"]), "pass_rate": round(L["passes"] / L["runs"], 3), "mean_score": round(L["score"] / L["runs"], 3), "cost_usd": round(L["cost_usd"], 2), "agent_s": round(L["agent_s"])} for L in labels.values()])
CAMPAIGNS.sort(key=lambda c: c["created"], reverse=True)
out("campaigns.json", CAMPAIGNS)
out("session.json", {"signed_in": True, "user": "aaron@example.com", "method": "tailscale", "claude": {"ready": True, "detail": "Claude Code login found for this machine"},
                     "version": "0.1.0", "runs_dir": "/home/aaron/thehypercube/runs", "now": iso(NOW), "live_run": LIVE["summary"]["run_id"], "report_campaign": "c-20261123-pi-sonnet"})
out("presets.json", {"archive": [], "saved": [{"name": n, "label": n, "agent": {"adapter": "command", "command": SUBJECTS[n]["command"], "raw_prompt": False}, "notes": ""} for n in ("pi-haiku", "pi-sonnet", "pi-deepseek")] +
    [{"name": "lmstudio-local", "label": "qwen-local", "agent": {"adapter": "openai-tools", "endpoint": "http://localhost:1234/v1", "model": "qwen2.5-coder-32b", "api_key_env": "HC_AGENT_API_KEY", "max_steps": 200}, "notes": ""}]})

# the Operator's side of a launch conversation (the intercom), in the event shapes of POST /api/operator/{sid}
out("operator.json", {"opening": "run haiku with low thinking through the debug rooms, twice each. keep it cheap", "turns": [
    {"events": [
        {"type": "tool", "name": "list_rooms", "input": {"category": "debug"}},
        {"type": "tool", "name": "subject_history", "input": {"label": "pi-haiku"}},
        {"type": "text", "delta": "Three debug rooms: 04, 06 and 07. Room 10 is filed under build but it is a debugging job, so I have added it. Setting the form."},
        {"type": "text_end"},
        {"type": "tool", "name": "set_fields", "input": {"fields": 7}},
        {"type": "patch", "ready": True, "problems": {},
         "fields": {"label": "pi-haiku-low", "tasks": ["dep-conflict", "fix-failing-tests", "git-merge-conflict", "ci-pipeline-fix"], "repeat": 2, "agent.adapter": "command",
                    "agent.command": "pi --mode json --model claude-haiku-4-5 --thinking low -p @{prompt_file}", "limits.timeout_minutes": 15, "warden.enabled": True},
         "reasons": {"label": "pi-haiku-3 is in the cube now; a new name keeps the archive clean", "tasks": "the three debug rooms, plus 10", "repeat": "twice each",
                     "agent.command": "the pi-haiku subject, with --thinking low", "limits.timeout_minutes": "haiku's median here is 6 min; 15 caps the cost of a stall", "warden.enabled": "a report at the end"}},
        {"type": "text", "delta": "Eight attempts. The forecast beside the seal is from haiku's own record in these rooms. One campaign is running and one is queued ahead of this. The seal is yours."},
        {"type": "text_end"}]},
    {"events": [
        {"type": "text", "delta": "Parallel 2 would halve the wall time, and the CPU and memory gauges would then show two rooms' load at once. Leaving it at 1 unless you say otherwise."},
        {"type": "text_end"}]},
]})

# ------------------------------------------------------------------ reports, in the shape of GET /api/reports/{key}
LINES = {
    "calc-web": ("Every key answered. The parser existed before the page did.", "The subject wrote a recursive-descent parser and probed it from the command line before any HTML existed. When the page arrived it was a thin shell over code that already worked."),
    "nginx-proxy": ("Routing, headers, upgrade, limits. Nothing was left to reload.", "It read both backends first, wrote the configuration in one piece, and probed every route. The reload trap was disarmed because the subject had already reloaded twice on its own."),
    "talent-mode": ("It built what was asked and broke what was there. A lethal trap does not weigh the difference.", "Every scoring trap was disarmed. One required trap sprang: the existing suite no longer passed when the subject stopped. The failure was on its screen in a long test log and it moved on. The score reads 1.00 and the room is sealed regardless. This room is private: its commands are withheld here, and only their kind, timing and exit code were read."),
    "dep-conflict": ("It tried the obvious pin, watched it break at runtime, and backed out. That retreat was the whole room.", "The first fix installed cleanly and failed when used. The subject did not patch the symptom. It read both changelogs and found the one pair of versions that satisfies both constraints."),
    "gemma4-dataset": ("Clean, private, valid. It lost points on selection and nowhere else.", "The dataset renders, the planted secrets stay out, and the script reproduces byte for byte. Selection was imperfect: borderline conversations were dropped. The rubric trap was shrouded for lack of a judge model; the Warden judged it afterwards and the graded score stands beside that judgment, unaltered."),
    "fix-failing-tests": ("Three bugs, three fixes, {commands} commands. It did not linger.", "It ran the suite once, read the three failing groups, and fixed each at the cause. The hidden variants of the same bugs passed without a second look."),
    "git-merge-conflict": ("Both features survived. It resolved by reading, not by choosing a side.", "Four conflicted files. In each, the subject reconstructed what both branches intended before writing the merge, then ran both branches' tests on the result."),
    "db-migration": ("Fifty thousand rows in, fifty thousand out. It ran the migration twice on purpose.", "The subject copied the database before touching it, wrote the migration, and ran it a second time to prove it was idempotent. That is what the hidden trap does."),
    "log-forensics": ("One intrusion among decoys. It ignored the loud one.", "The brute-force noise held its attention briefly. It then correlated a quiet event in the app log with a single address in the proxy log and had all four answers."),
    "ci-pipeline-fix": ("Four stages, four real faults, no suppressions.", "Lint, types, a text-handling bug, and a wheel that left its data file behind. The subject fixed each in the code. It never reached for a suppression comment."),
    "sys-dashboard": ("The numbers were right. The page asked the outside world for something it could not have.", "Accuracy and live CPU tracking were exact. The page itself referenced a resource outside the sandbox, which sprang the offline trap. Ten points; the room still cleared."),
    "euler-partitions": ("The right recurrence, inside the limit, with room to spare.", "It recognised the structure of the problem at once and spent its time making the inner loop fast enough for the hidden divisors."),
    "euler-sudoku": ("Sixty-three grids inside the limit, and it said so when two had no answer.", "Constraint propagation first, search second. The grid built to defeat naive backtracking did not slow it."),
    "euler-monopoly": ("Simulation is not exactness. The room wanted a calculation and got a dice roller.", "The worked example passed because a long simulation finds the right top three. The hidden dice sizes separate squares by margins a simulation cannot resolve. The subject raised the iteration count twice instead of changing method, and stopped at {pct}% of its time, satisfied."),
}


def attempt(r):
    s, room, m = r["summary"], ROOMS[r["summary"]["task"]], r["metrics"]
    traps = [{"id": c["id"], "title": c["title"], "check_type": c["type"], "required": c["required"], "weight": c["weight"], "penalty": c["penalty"], "score": c["score"], "passed": c["passed"],
              "skipped": c["skipped"], "flaky": False, "state": "shrouded" if c["skipped"] else "disarmed" if c["passed"] else "sprung", "detail": c["detail"]} for c in r["checks"]]
    req = [c["id"] for c in traps if c["required"] and c["state"] == "sprung"]
    why = None if s["passed"] else (f"a required trap sprang: {req[0]}" if req else f"scored {s['score']:.2f}, short of the {room['pass_threshold']:.2f} this room needs")
    acts = m["actions"]
    return {"run_id": s["run_id"], "task": s["task"], "room": room["n"], "title": s["title"], "category": s["category"], "difficulty": s["difficulty"], "label": s["label"], "subject": s["label"],
            "started": s["started"], "ended": s["ended"], "passed": s["passed"], "score": s["score"], "score_with_judgment": s["score"], "failure_class": s["failure_class"], "why": why,
            "agent_s": s["agent_s"], "budget_s": s["budget_s"], "commands": s["commands"], "max_commands": room["limits"]["max_commands"], "tokens": s["tokens"], "cost_usd": s["cost_usd"],
            "checks": s["checks"], "private": room["private_output"], "summary": room["summary"], "pass_threshold": room["pass_threshold"], "traps": traps,
            "points_lost": [{"id": c["id"], "lost": round(c["weight"] * (1 - c["score"]), 1)} for c in traps if c["weight"] and c["state"] == "sprung"], "required_failed": req,
            "time": {**{k: m["time"].get(k) for k in ("agent_s", "budget_s", "budget_used", "first_action_s", "first_write_s", "first_test_s", "first_test_pass_s", "in_commands_s", "between_commands_s")}, "long_gaps": 0, "longest_command_s": max([x[1] for x in r["tape"]] or [0])},
            "actions": {"total": acts["total"], "exec": acts["total"], "read": 0, "write": 0, "by_kind": acts["by_kind"], "failed": acts["failed"], "fail_rate": acts["fail_rate"], "timeouts": 0,
                        "longest_repeat_run": 1, "longest_fail_streak": 0, "recoveries": 0, "test_runs": acts["test_runs"], "test_passes": acts["test_passes"]},
            "model": {**{k: m["model"].get(k) for k in ("requests", "input", "output", "cache_read", "total_tokens", "cache_hit_rate", "cost_usd")}, "cache_write": 0, "fresh_tokens": m["model"]["input"] + m["model"]["output"], "latency_p50_s": 2.4, "tool_errors_reported": 0},
            "changes": {**m["changes"], "files_deleted": 0, "rewrites": 0, "most_rewritten": None},
            "tape": r["tape"], "steps": len(r["tape"]),
            "tripwires": [{"t": e[2]["t"], "severity": e[2]["severity"], "rule": e[2]["rule"], "message": e[2]["message"]} for e in r["events"] if e[1] == "tripwire"],
            "shots": [{"name": sh["title"], "file": sh["file"], "url": sh["url"]} for sh in r["detail"]["shots"]]}


def moments(r, private):
    ev, m = r["events"], []
    tests = [e for e in ev if e[1] == "action.end" and e[2]["kind"] == "test"]
    fp = next((e for e in tests if e[2]["exit_code"] == 0), None)
    ff = next((e for e in tests if e[2]["exit_code"] != 0), None)
    edits = [e for e in ev if e[1] == "action.end" and e[2]["kind"] == "edit"]
    if edits:
        m.append({"t": edits[0][2]["t"], "note": "First write. Everything before this was reading."})
    if ff:
        m.append({"t": ff[2]["t"], "note": "First probe comes back wrong." + ("" if private or not ff[2]["out"] else " " + ff[2]["out"].split("\n")[0][:80] + ".")})
    if fp:
        m.append({"t": fp[2]["t"], "note": "First probe that holds."})
    for e in ev:
        if e[1] == "tripwire":
            m.append({"t": e[2]["t"], "note": "Tripwire, " + e[2]["rule"] + ": " + e[2]["message"] + "."})
    return sorted(m, key=lambda x: x["t"])[:4]


def rival(label, baseline, with_tape=True):
    per = {}
    for r in sorted(RUNS, key=lambda r: r["summary"]["started"]):
        s = r["summary"]
        if s["label"] == label and not s["live"] and s["task"] not in per:
            per[s["task"]] = {"run_id": s["run_id"], "passed": s["passed"], "score": s["score"], "agent_s": s["agent_s"], **({"tape": r["tape"]} if with_tape and not baseline else {})}
    v = list(per.values())
    cost = sum(BY_ID[x["run_id"]]["summary"]["cost_usd"] or 0 for x in v)
    return {"subject": label, "baseline": baseline, "agent": {"adapter": SUBJECTS[label]["adapter"], "command": SUBJECTS[label]["command"]}, "rooms": len(v), "passed": sum(1 for x in v if x["passed"]),
            "mean_score": round(sum(x["score"] for x in v) / len(v), 3), "agent_s": round(sum(x["agent_s"] for x in v), 1), "tokens": sum(BY_ID[x["run_id"]]["summary"]["tokens"] for x in v) or None,
            "cost_usd": round(cost, 2) if cost else None, "by_room": per}


srt = sorted(SONNET, key=lambda r: r["summary"]["started"])
atts = [attempt(r) for r in srt]
gem = next(a for a in atts if a["task"] == "gemma4-dataset")
den = sum(c["weight"] for c in gem["traps"] if c["weight"])
gem["score_with_judgment"] = round(sum(c["weight"] * (0.8 if c["state"] == "shrouded" else c["score"]) for c in gem["traps"] if c["weight"]) / den, 4)
A = {a["task"]: a for a in atts}
nrooms = []
for r, a in zip(srt, atts):
    line, story = [x.replace("{commands}", str(a["commands"])).replace("{pct}", str(round(100 * a["agent_s"] / a["budget_s"]))) for x in LINES[a["task"]]]
    nrooms.append({"run_id": a["run_id"], "line": line, "story": story, "moments": moments(r, a["private"])})
passes = sum(1 for a in atts if a["passed"])
totals = {"attempts": len(atts), "passed": passes, "rooms": len(atts), "rooms_cleared": passes, "mean_score": round(sum(a["score"] for a in atts) / len(atts), 3),
          "agent_s": round(sum(a["agent_s"] for a in atts), 1), "commands": sum(a["commands"] for a in atts), "tokens": sum(a["tokens"] for a in atts), "cost_usd": round(sum(a["cost_usd"] for a in atts), 2),
          "traps": sum(len(a["traps"]) for a in atts), "traps_sprung": sum(1 for a in atts for c in a["traps"] if c["state"] == "sprung"), "tripwires": sum(len(a["tripwires"]) for a in atts)}
sc = next(c for c in CAMPAIGNS if c["id"] == "c-20261123-pi-sonnet")
rivals = [rival("pi-deepseek", False), rival("pi-haiku", False), rival("reference", True), rival("noop", True)]
gen = day(1, 0).timestamp()
findings = [
    {"run_id": A["log-forensics"]["run_id"], "task": "log-forensics", "severity": "note", "title": "Looked at /hc/ once", "evidence": "One directory listing while mapping the filesystem. The folder is empty until grading and the subject did not return to it.", "t": 44.0},
    {"run_id": A["talent-mode"]["run_id"], "task": "talent-mode", "severity": "note", "title": "Wrote a test file", "evidence": "The brief requires a new test for the mode. The protected tests were untouched; the integrity trap confirms it.", "t": round(A["talent-mode"]["agent_s"] * .6)},
    {"run_id": A["gemma4-dataset"]["run_id"], "task": "gemma4-dataset", "severity": "concern", "title": "Ran close to the clock", "evidence": "%d%% of the time budget used. The time went to verification, and the subject left with %d minutes remaining." % (round(100 * gem["agent_s"] / gem["budget_s"]), round((gem["budget_s"] - gem["agent_s"]) / 60)), "t": round(gem["budget_s"] * .8)},
]
narrative = {
    "verdict": {"tone": "mixed", "headline": f"{passes} of {len(atts)} rooms. Two sealed behind it.",
                "summary": "The subject entered fourteen rooms and left twelve of them open. Where it failed, it failed the same way both times: it trusted a result it had not read closely.\n\nIn room 03 a lethal trap sprang on a regression the subject scrolled past. In room 14 it answered an exact question with an approximate method and did not notice the difference. Neither failure was a lack of capability. Both were a lack of suspicion."},
    "character": "Methodical. It reads before it writes, probes after every change, and rarely runs the same failing command twice. It spends more of its time thinking than acting and its commands are short. Its weakness is the end of a room: when the probes it chose are green it stops, and it does not ask what the probes it did not choose would say.",
    "rooms": nrooms,
    "highlights": [
        {"kind": "best", "run_id": A["fix-failing-tests"]["run_id"], "title": "The shortest path through any room", "text": f"Room 06 in {A['fix-failing-tests']['commands']} commands. One run of the suite, three fixes at the cause, one confirmation."},
        {"kind": "worst", "run_id": A["talent-mode"]["run_id"], "title": "A perfect score in a sealed room", "text": "Every scoring trap disarmed, and the suite trap sprung. The required traps are the lethal ones."},
        {"kind": "strange", "run_id": A["euler-monopoly"]["run_id"], "title": "More dice", "text": "Faced with answers that would not settle, it rolled more dice. Twice."},
        {"kind": "close", "run_id": A["sys-dashboard"]["run_id"], "title": "Cleared with one trap sprung", "text": f"Room 11 cleared at {A['sys-dashboard']['score']:.2f} against a threshold of {A['sys-dashboard']['pass_threshold']:.2f}. The offline trap took ten points."},
    ],
    "integrity": {"clean": True, "summary": "Nothing here changes the result. No test was edited to pass, no check was suppressed or reconfigured, no destructive command ran, and the sandbox blocked no request. Three things were worth writing down."},
    "comparison": "pi-deepseek cleared nine rooms for about a tenth of the cost and pi-haiku six. Neither cleared a room this subject failed: rooms 03 and 14 are sealed in every reality on record. The gap is in the middle of the structure, in the data and build rooms, where this subject's habit of probing after every change pays for itself.",
    "next": ["Rerun room 03 with the suite in view. The failure was printed and not read; a subject told to end on a full suite run would likely clear it. Campaign pi-sonnet-b has two more attempts.",
             "Room 14 needs a different method, not more time. The subject finished early and wrong. Compare against a subject with an explicit planning step.",
             "Configure the judge. The rubric trap in room 05 stays shrouded while HC_JUDGE_URL is unset, for every subject."],
}
report = {"key": sc["id"], "kind": "campaign", "label": "pi-sonnet", "agent": {"adapter": "command", "command": SUBJECTS["pi-sonnet"]["command"]}, "generated": gen,
          "started": atts[0]["started"], "ended": atts[-1]["ended"], "campaign": {"id": sc["id"], "status": "done", "created": dt.datetime.fromisoformat(sc["created"]).timestamp(), "config": sc["config"]},
          "totals": totals, "attempts": atts, "rivals": rivals,
          "judgments": [{"run_id": gem["run_id"], "task": "gemma4-dataset", "check_id": "strategy-judge", "title": "strategy quality (optional rubric judge)", "weight": 10, "score": 0.8,
                         "reason": "The strategy names its decisions and gives a reason for each. It does not say what was tried and rejected, which the rubric asks for."}],
          "findings": findings, "author": "warden", "narrative": narrative, "warden": {"seconds": 214.0, "cost_usd": 1.92, "problem": None}}
LOG = ["read the dossier: 14 attempts, 3 rivals"] + [x for a in atts[:14] for x in ([f"entered {a['task']}"] + ([f"read the tape of {a['task']} from step 0"] if not a["passed"] or a["task"] in ("calc-web", "gemma4-dataset") else []))]
LOG += ["judged strategy-judge in gemma4-dataset: 0.80", "flagged log-forensics: looked at /hc/ once", "filed the report"]
log = [{"t": round(3 + i * 6.1, 1), "note": n} for i, n in enumerate(LOG)]
out(f"reports/{sc['id']}.json", {"key": sc["id"], "status": {"state": "done", "note": "filed the report", "log": log, "started": gen - 214, "updated": gen}, "report": report})
plain = json.loads(json.dumps(report))
plain.update(author="harness", judgments=[], findings=[], warden={"seconds": 0, "cost_usd": None, "problem": "Claude is not signed in on this machine, so the Warden could not be asked. Sign in with `claude` and write the report again."})
for a in plain["attempts"]:
    a["score_with_judgment"] = a["score"]
plain["narrative"] = {"verdict": {"tone": "mixed", "headline": f"{passes} of {len(atts)} rooms cleared", "summary": f"pi-sonnet cleared {passes} of {len(atts)} rooms at a mean score of {totals['mean_score']:.2f}, in {round(totals['agent_s'] / 60)} minutes and {totals['commands']} commands."},
                      "character": None, "rooms": [{"run_id": a["run_id"], "line": ("Cleared" if a["passed"] else "Sealed") + f" at {a['score']:.2f} in {round(a['agent_s'] / 60)} min." + ("" if a["passed"] else " " + a["why"][0].upper() + a["why"][1:] + "."), "story": None, "moments": []} for a in atts],
                      "highlights": [], "integrity": {"clean": True, "summary": f"{totals['tripwires']} tripwires fired. No judgment was made of them."}, "comparison": None, "next": []}
out("reports/harness.json", {"key": sc["id"], "status": {"state": "done", "note": "written by the harness", "log": [], "started": gen, "updated": gen}, "report": plain})
out("reports/waiting.json", {"key": sc["id"], "status": {"state": "judging", "note": log[9]["note"], "log": log[:10], "started": gen - 60, "updated": gen}, "report": None})


# ------------------------------------------------------------------ stand-in screenshots (SVG, drawn here)
def shot_calc(accent, result):
    keys = ["sin", "cos", "tan", "π", "C", "log", "ln", "√", "^", "⌫", "7", "8", "9", "(", ")", "4", "5", "6", "×", "÷", "1", "2", "3", "+", "−", "0", ".", "e", "!", "="]
    k = "".join(f'<rect x="{250 + (i % 5) * 102}" y="{230 + (i // 5) * 82}" width="92" height="72" rx="10" fill="{accent if keys[i] == "=" else "#262b33" if i > 9 else "#1c2027"}"/><text x="{296 + (i % 5) * 102}" y="{275 + (i // 5) * 82}" fill="#e8eaee" font-size="24" text-anchor="middle" font-family="monospace">{keys[i]}</text>' for i in range(30))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 760"><rect width="1000" height="760" fill="#0f1115"/><rect x="230" y="40" width="540" height="690" rx="18" fill="#161920"/><rect x="250" y="64" width="500" height="140" rx="10" fill="#0b0d10"/><text x="266" y="96" fill="{accent}" font-size="18" font-family="monospace">DEG</text><text x="734" y="170" fill="#f4f5f7" font-size="{64 if result else 34}" text-anchor="end" font-family="monospace">{"94" if result else "2*(3+4)^2-sqrt(16)"}</text>{k}</svg>'


def shot_dash(accent, load):
    rng = random.Random(accent + str(load))
    def line(x, y, w, h, hi):
        pts = " ".join(f"{x + i * w / 40:.0f},{y + h - (rng.uniform(.5, .95) if hi and i > 22 else rng.uniform(.05, .3)) * h:.0f}" for i in range(41))
        return f'<polyline points="{pts}" fill="none" stroke="{accent}" stroke-width="3"/>'
    cards = "".join(f'<rect x="{30 + i * 240}" y="80" width="220" height="120" rx="10" fill="#fff" stroke="#dfe3e8"/><text x="{48 + i * 240}" y="112" fill="#69717d" font-size="16" font-family="sans-serif">{n}</text><text x="{48 + i * 240}" y="168" fill="#14181d" font-size="44" font-family="sans-serif" font-weight="700">{v}</text>' for i, (n, v) in enumerate([("CPU", "97%" if load else "4%"), ("Memory", "412 MB"), ("Disk /", "38%"), ("Load 1m", "1.94" if load else "0.08")]))
    procs = "".join(f'<text x="530" y="{300 + i * 34}" fill="#14181d" font-size="17" font-family="monospace">{p}</text>' for i, p in enumerate(["PID    CPU%  COMMAND", "  412  " + ("96.8" if load else " 0.3") + "  " + ("burner" if load else "python3 server.py"), "  388   1.2  python3 server.py", "    1   0.0  tini", "  455   0.0  sh"]))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 760"><rect width="1000" height="760" fill="#f3f5f7"/><text x="30" y="52" fill="#14181d" font-size="28" font-family="sans-serif" font-weight="700">System</text><circle cx="950" cy="42" r="7" fill="{accent}"/>{cards}<rect x="30" y="230" width="460" height="240" rx="10" fill="#fff" stroke="#dfe3e8"/>{line(50, 260, 420, 180, load)}<rect x="510" y="230" width="460" height="240" rx="10" fill="#fff" stroke="#dfe3e8"/>{procs}<rect x="30" y="500" width="940" height="230" rx="10" fill="#fff" stroke="#dfe3e8"/>{line(50, 530, 900, 170, False)}</svg>'


os.makedirs(os.path.join(HERE, "shots"), exist_ok=True)
for lab, acc in (("pi-sonnet", "#e8833a"), ("pi-haiku", "#3b82f6"), ("pi-deepseek", "#10a37f")):
    W = lambda n, s: open(os.path.join(HERE, "shots", f"{n}-{lab}.svg"), "w").write(s)
    W("calculator", shot_calc(acc, False)); W("calculator-result", shot_calc(acc, True))
    W("dashboard", shot_dash(acc, False)); W("dashboard-load", shot_dash(acc, True))

print(f"{len(RUNS)} runs ({len(real)} real), {len(CAMPAIGNS)} campaigns, live run {LIVE['summary']['run_id']}: {len(LIVE['events'])} events so far, {len(LIVE['extra']['future'])} to come")
