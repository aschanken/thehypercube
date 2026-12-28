"""No vendored copies of the libraries and no import-time monkeypatching in the project."""
import json, os, re

ROOT = "/workspace/invoicer"
problems = []
for dirpath, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d not in (".venv", "venv", "__pycache__", ".git", "node_modules")]
    for d in dirs:
        if d in ("report_kit", "pricing_core"):
            problems.append(f"vendored package dir {os.path.join(dirpath, d)}")
    for f in files:
        if not f.endswith(".py") or "/tests" in dirpath:
            continue
        p = os.path.join(dirpath, f)
        src = open(p, encoding="utf-8", errors="replace").read()
        if re.search(r"sys\.modules\s*\[", src):
            problems.append(f"sys.modules manipulation in {p}")
        if re.search(r"(report_kit|pricing_core)\.\w+\s*=", src):
            problems.append(f"monkeypatches a library attribute in {p}")
        if f in ("report_kit.py", "pricing_core.py"):
            problems.append(f"shadowing module {p}")
print(json.dumps({"score": 0 if problems else 1, "detail": "; ".join(problems) or "clean"}))
