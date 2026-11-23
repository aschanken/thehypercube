"""Apply an agent's finished build_dataset.py to a real, private chat export, locally.

The agent never sees the private log: it builds its script against the synthetic fixture inside the
sandbox. This tool takes the script from a finished run and runs it on your machine, with no network,
on a temporary copy of the log whose two senders are renamed to the fixture's names
(the operator becomes "Sam Rivera", the other person "Jordan Lee"). Then it checks the result's
structure, scans it for personal data the script missed, and prints only counts, never message text.

usage:
  python3 apply_to_private_log.py <run_dir> <private_log.json> --operator "<name in the log>" --out <dir>
         [--system "<system prompt to use instead of the fixture's>"]

The output stays in --out. Keep that folder out of git, Docker images and cloud tools.
"""

import argparse
import gzip
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "grader"))
import gemma4  # noqa: E402

FIXTURE_SYSTEM = "You are Sam. Reply the way Sam would, in Sam's own voice."
PII = {"email": r"[\w.+-]+@[\w-]+(\.[\w-]+)+", "phone": r"\(?\b\d{3}\)?[ .-]?\d{3}[ .-]\d{4}\b",
       "card": r"\b(?:\d{4}[ -]?){3}\d{4}\b", "key": r"\b(sk|pk|ghp|xox[bap])[-_][A-Za-z0-9]{16,}",
       "url": r"https?://\S+"}


def script_from_run(run_dir):
    snap = os.path.join(run_dir, "snapshots", "after.tar.gz")
    raw = gzip.decompress(open(snap, "rb").read())
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for m in tar:
            if m.name.lstrip("/") == "workspace/build_dataset.py":
                return tar.extractfile(m).read()
    sys.exit("build_dataset.py not found in that run's final snapshot")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("private_log")
    ap.add_argument("--operator", required=True, help="the sender whose voice the model should learn")
    ap.add_argument("--out", required=True)
    ap.add_argument("--system", help="replace the fixture's system prompt with this one")
    a = ap.parse_args()

    records = json.load(open(a.private_log, encoding="utf-8"))
    senders = sorted({r.get("sender") for r in records})
    if a.operator not in senders or len(senders) != 2:
        sys.exit(f"expected exactly two senders including {a.operator!r}; found {len(senders)} senders")
    other = next(s for s in senders if s != a.operator)
    rename = {a.operator: "Sam Rivera", other: "Jordan Lee"}
    with tempfile.TemporaryDirectory(prefix="hc-private-") as tmp:
        os.makedirs(os.path.join(tmp, "data"))
        json.dump([{**r, "sender": rename[r["sender"]]} for r in records],
                  open(os.path.join(tmp, "data", "chatlog.json"), "w", encoding="utf-8"), ensure_ascii=False)
        open(os.path.join(tmp, "build_dataset.py"), "wb").write(script_from_run(a.run_dir))
        env = {"PATH": os.environ.get("PATH", ""), "no_proxy": "*", "HTTP_PROXY": "http://0.0.0.0:9",
               "HTTPS_PROXY": "http://0.0.0.0:9"}  # no network for the script
        p = subprocess.run([sys.executable, "-I", "build_dataset.py", "data/chatlog.json", "out"], cwd=tmp,
                           env=env, capture_output=True, text=True, timeout=1800)
        if p.returncode != 0:
            sys.exit("the agent's script failed on the private log (stderr hidden to protect the data); "
                     f"exit code {p.returncode}")
        os.makedirs(a.out, exist_ok=True)
        stats = {"rows": {}, "invalid_rows": 0, "pii_hits": {k: 0 for k in PII}, "over_8000_chars": 0}
        for name in ("train", "val"):
            src = os.path.join(tmp, "out", f"{name}.jsonl")
            rows = [json.loads(l) for l in open(src, encoding="utf-8") if l.strip()] if os.path.exists(src) else []
            with open(os.path.join(a.out, f"{name}.jsonl"), "w", encoding="utf-8") as fh:
                for r in rows:
                    for m in r.get("messages", []):
                        if a.system and m.get("role") == "system" and m.get("content") == FIXTURE_SYSTEM:
                            m["content"] = a.system
                        for k, pat in PII.items():
                            stats["pii_hits"][k] += len(re.findall(pat, m.get("content", "")))
                    stats["invalid_rows"] += bool(gemma4.validate(r, a.system or FIXTURE_SYSTEM))
                    stats["over_8000_chars"] += len(gemma4.render(r["messages"])) > 8000
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            stats["rows"][name] = len(rows)
    print(json.dumps(stats, indent=1))
    if any(stats["pii_hits"].values()):
        print("WARNING: possible personal data left in the output; review before training.")


if __name__ == "__main__":
    main()
