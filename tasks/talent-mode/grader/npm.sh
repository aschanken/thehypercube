#!/bin/bash
# usage: npm.sh typecheck|test
cd /workspace/talent
# The image sets TALENT_UPDATES=off so Talent never updates itself here; the updater's own tests run on
# throwaway repos and expect the default, so lift it for the run.
if env -u TALENT_UPDATES npm run "$1" > /tmp/hc-npm-$1.log 2>&1; then
  echo "{\"score\": 1, \"detail\": \"npm run $1 passed\", \"retried\": []}"
  exit 0
fi
python3 - "$1" <<'PY'
import json, re, subprocess, sys
w = sys.argv[1]
t = open(f"/tmp/hc-npm-{w}.log", errors="replace").read()
bad = re.findall(r"^\s*not ok \d+ - (.+)$", t, re.M)
errs = re.findall(r"^\s*error: (.+)$", t, re.M)
summary = re.findall(r"^# (?:tests|pass|fail) \d+$", t, re.M)
if w != "test" or not bad:
    print(json.dumps({"score": 0, "detail": f"npm run {w} failed; failing: {bad[:8]}; errors: {[e[:200] for e in errs[:4]]}; {summary}"
                      if bad else f"npm run {w} failed: {t[-900:]}"}))
    sys.exit(0)
# Some of Talent's own tests are timing-sensitive (test/systems-glance.test.ts times out now and then on a busy
# machine, with or without any change). A failing file the agent did not touch gets two more tries on its own;
# a file the agent changed or added never does. Retries are reported, so flakiness is measured, not hidden.
files = sorted(set(re.findall(r"location: '(/workspace/talent/test/[^':]+\.test\.ts)", t)))
untouched = [f for f in files if subprocess.run(["git", "diff", "--quiet", "hc-start", "--", f]).returncode == 0
             and subprocess.run(["git", "cat-file", "-e", f"hc-start:{f.removeprefix('/workspace/talent/')}"]).returncode == 0]
if not files or set(untouched) != set(files):
    print(json.dumps({"score": 0, "detail": f"npm test failed; failing: {bad[:8]}; errors: {[e[:200] for e in errs[:4]]}; {summary}",
                      "retried": [], "changed_failing": sorted(set(files) - set(untouched))}))
    sys.exit(0)
env = {k: v for k, v in __import__("os").environ.items() if k != "TALENT_UPDATES"}
attempts = []
for f in files:
    ok = False
    for i in range(2):
        r = subprocess.run(["node", "--import", "tsx", "--test", f], capture_output=True, text=True, env=env, timeout=600)
        attempts.append({"file": f.removeprefix("/workspace/talent/"), "try": i + 2, "passed": r.returncode == 0})
        if r.returncode == 0:
            ok = True
            break
    if not ok:
        print(json.dumps({"score": 0, "detail": f"npm test failed, and {f} failed again on retry; failing: {bad[:8]}",
                          "retried": attempts}))
        sys.exit(0)
print(json.dumps({"score": 1, "detail": f"npm test passed after retrying flaky untouched files: {[a['file'] for a in attempts]}; "
                  f"first-run failures: {bad[:8]}", "retried": attempts, "flaky": bad[:20]}))
PY
