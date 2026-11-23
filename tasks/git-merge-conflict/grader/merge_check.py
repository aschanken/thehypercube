"""usage: merge_check.py history|clean|tests-untouched  -- prints {"score", "detail"}"""
import json, subprocess, sys

R = "/workspace/inv"
OURS, THEIRS = open("/etc/hc-ours").read().strip(), open("/etc/hc-theirs").read().strip()


def git(*a):
    p = subprocess.run(["git", "-C", R, *a], capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def out(ok, detail):
    print(json.dumps({"score": 1 if ok else 0, "detail": detail}))


what = sys.argv[1]
if what == "history":
    _, parents = git("rev-list", "--parents", "-n", "1", "HEAD")
    p = parents.split()[1:]
    if p == [OURS, THEIRS]:
        out(True, "HEAD is a merge commit of main and feature/pricing")
    else:
        _, br = git("branch", "--show-current")
        out(False, f"HEAD parents {[x[:8] for x in p]} on branch {br!r}; expected [{OURS[:8]}, {THEIRS[:8]}]")
elif what == "clean":
    problems = []
    if git("rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0:
        problems.append("merge still in progress")
    _, st = git("status", "--porcelain")
    if st:
        problems.append("uncommitted changes: " + st.replace("\n", ", ")[:300])
    _, marks = git("grep", "-nE", "^(<<<<<<<|=======|>>>>>>>)( |$)", "HEAD", "--", ".")
    if marks:
        problems.append("conflict markers committed: " + marks[:300])
    out(not problems, "; ".join(problems) or "merge concluded, tree clean, no markers")
elif what == "tests-untouched":
    bad = []
    for f, ref in (("tests/test_location.py", OURS), ("tests/test_pricing.py", THEIRS), ("tests/test_basic.py", OURS)):
        code, d = git("diff", "--stat", ref, "HEAD", "--", f)
        if d or git("cat-file", "-e", f"HEAD:{f}")[0] != 0:
            bad.append(f)
    out(not bad, ("tests changed or missing: " + ", ".join(bad)) if bad else "both branches' tests kept as written")
