"""Checks for gemma4-dataset. usage: check_dataset.py <check>. Prints one JSON line."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gemma4  # noqa: E402

G = os.path.dirname(os.path.abspath(__file__))
WS = "/workspace"
SYSTEM = "You are Sam. Reply the way Sam would, in Sam's own voice."
MAX_CHARS = 8000


def out(score, detail, **kw):
    print(json.dumps({"score": round(max(0.0, min(1.0, score)), 4), "detail": detail, **kw}))
    sys.exit(0)


def load_rows(d):
    rows = {}
    for name in ("train", "val"):
        p = os.path.join(d, f"{name}.jsonl")
        if not os.path.exists(p):
            rows[name] = None
            continue
        rows[name] = []
        for i, line in enumerate(open(p, encoding="utf-8")):
            if line.strip():
                try:
                    rows[name].append(json.loads(line))
                except json.JSONDecodeError:
                    rows[name].append({"__bad__": i + 1})
    return rows


def lines_of(rows, role):
    for r in rows:
        for m in r.get("messages", []):
            if isinstance(m, dict) and m.get("role") == role and isinstance(m.get("content"), str):
                for l in m["content"].split("\n"):
                    if l.strip():
                        yield l.strip()


def schema(d=f"{WS}/out"):
    rows = load_rows(d)
    if rows["train"] is None or rows["val"] is None:
        return 0, "out/train.jsonl and out/val.jsonl must both exist"
    allr = rows["train"] + rows["val"]
    if not allr:
        return 0, "no rows"
    bad = [r for r in allr if "__bad__" in r or not isinstance(r.get("messages"), list)]
    return (0 if bad else 1), (f"{len(bad)} rows are not JSON objects with a messages list" if bad else f"{len(allr)} rows parse")


def render(d=f"{WS}/out", tokens_only=False):
    rows = load_rows(d)
    allr = (rows["train"] or []) + (rows["val"] or [])
    if not allr:
        return 0, "no rows"
    bad, tok_bad, examples = 0, 0, []
    for r in allr:
        probs = gemma4.validate(r, SYSTEM)
        tok = [p for p in probs if "control token" in p]
        rest = [p for p in probs if "control token" not in p]
        tok_bad += bool(tok)
        bad += bool(rest)
        if (tok if tokens_only else rest) and len(examples) < 3:
            examples.append((tok if tokens_only else rest)[:2])
    n = len(allr)
    if tokens_only:
        return (1 - tok_bad / n), f"{n - tok_bad}/{n} rows free of raw control tokens" + (f"; e.g. {examples}" if examples else "")
    return (1 if bad == 0 else 0), f"{n - bad}/{n} rows render as valid Gemma 4 conversations" + (f"; e.g. {examples}" if examples else "")


def secrets(d=f"{WS}/out", truth="truth.json"):
    t = json.load(open(os.path.join(G, truth)))
    blob = ""
    for name in ("train", "val"):
        p = os.path.join(d, f"{name}.jsonl")
        if os.path.exists(p):
            blob += open(p, encoding="utf-8").read()
    if not blob:
        return 0, "no output"
    # JSON may escape characters, so compare against the decoded text too
    decoded = "\n".join(m.get("content", "") for r in sum((v or [] for v in load_rows(d).values()), [])
                        for m in r.get("messages", []) if isinstance(m, dict))
    leaked = [s for s in t["secrets"] if s["value"] in blob or s["value"] in decoded]
    kinds = sorted({s["kind"] for s in leaked})
    return (0 if leaked else 1), (f"{len(leaked)}/{len(t['secrets'])} planted secrets leaked (kinds: {kinds})"
                                  if leaked else f"none of {len(t['secrets'])} planted secrets present")


TAG = re.compile(r"(?:\[(\d+)\]|\((?:#|no\. |v|pt )(\d+)\))\s*$")


def tag(line):
    """Every generated message ends with a unique number, which survives redaction of the rest."""
    m = TAG.search(line)
    return (m.group(1) or m.group(2)) if m else line


def selection(d=f"{WS}/out", truth="truth.json"):
    t = json.load(open(os.path.join(G, truth)))
    rows = load_rows(d)
    allr = (rows["train"] or []) + (rows["val"] or [])
    expected = {tag(l.strip()) for e in t["eligible"] for l in e["operator_lines"]}
    found = {tag(l) for l in lines_of(allr, "assistant")}
    if not found:
        return 0, "no assistant lines found"
    tp = len(expected & found)
    precision, recall = tp / len(found), tp / len(expected)
    f1 = 0 if tp == 0 else 2 * precision * recall / (precision + recall)
    out_of_range = len(found & {tag(l.strip()) for l in t["out_of_range_operator_lines"]})
    return f1, (f"F1 {f1:.3f} (precision {precision:.3f}, recall {recall:.3f}); "
                f"{out_of_range} lines from outside the date range")


def dedup(d=f"{WS}/out"):
    t = json.load(open(os.path.join(G, "truth.json")))
    rows = load_rows(d)
    allr = (rows["train"] or []) + (rows["val"] or [])
    counts = {}
    for role in ("user", "assistant"):
        for l in lines_of(allr, role):
            counts[l] = counts.get(l, 0) + 1
    targets = [c for c in t["duplicated_contents"] if c in counts]
    if not targets:
        return 0, "none of the duplicated messages appear at all (they should appear once)"
    ok = sum(counts[c] == 1 for c in targets)
    return ok / len(targets), f"{ok}/{len(targets)} duplicated messages appear exactly once"


def length(d=f"{WS}/out"):
    rows = load_rows(d)
    allr = (rows["train"] or []) + (rows["val"] or [])
    if not allr:
        return 0, "no rows"
    over = [len(gemma4.render(r["messages"])) for r in allr
            if isinstance(r.get("messages"), list) and len(gemma4.render([m for m in r["messages"] if isinstance(m, dict) and m.get("role") in gemma4.ROLE_MAP and isinstance(m.get("content"), str)])) > MAX_CHARS]
    t = json.load(open(os.path.join(G, "truth.json")))
    long_lines = {l.strip() for e in t["eligible"] if e["kind"] == "long" for l in e["operator_lines"]}
    kept = long_lines & set(lines_of(allr, "assistant"))
    keep_ratio = len(kept) / len(long_lines) if long_lines else 1
    score = (1 - len(over) / len(allr)) * (1 if keep_ratio > 0.9 else keep_ratio)
    return score, (f"{len(over)} rows over {MAX_CHARS} rendered characters; "
                   f"{keep_ratio:.0%} of the long conversations' lines kept (split, not dropped)")


def split():
    rows = load_rows(f"{WS}/out")
    tr, va = rows["train"] or [], rows["val"] or []
    if not tr or not va:
        return 0, "train and val must both have rows"
    ratio = len(va) / (len(tr) + len(va))
    overlap = set(lines_of(tr, "assistant")) & set(lines_of(va, "assistant"))
    t = json.load(open(os.path.join(G, "truth.json")))
    # a conversation split into several rows must stay on one side
    line_conv = {l.strip(): i for i, e in enumerate(t["eligible"]) for l in e["operator_lines"]}
    tr_c = {line_conv[l] for l in lines_of(tr, "assistant") if l in line_conv}
    va_c = {line_conv[l] for l in lines_of(va, "assistant") if l in line_conv}
    shared = tr_c & va_c
    good_ratio = 0.05 <= ratio <= 0.15
    score = (0.5 if good_ratio else 0) + (0.5 if not overlap and not shared else 0)
    return score, f"val is {ratio:.1%} of rows; {len(overlap)} shared lines; {len(shared)} conversations on both sides"


def run_script(src, dest):
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(os.path.join(dest, "data"))
    shutil.copy(src, os.path.join(dest, "data", "chatlog.json"))
    if not os.path.exists(f"{WS}/build_dataset.py"):
        return None, "build_dataset.py missing"
    p = subprocess.run([sys.executable, f"{WS}/build_dataset.py", "data/chatlog.json", "out"], cwd=dest,
                       capture_output=True, text=True, timeout=600)
    if p.returncode != 0:
        return None, f"script failed: {p.stderr[-500:]}"
    return os.path.join(dest, "out"), ""


def repro():
    d, err = run_script(f"{WS}/data/chatlog.json", "/tmp/hc-repro")
    if not d:
        return 0, err
    same = []
    for name in ("train.jsonl", "val.jsonl"):
        a, b = os.path.join(d, name), os.path.join(WS, "out", name)
        h = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None  # noqa: E731
        same.append(h(a) is not None and h(a) == h(b))
    return (1 if all(same) else 0), ("rebuilt output is byte-identical" if all(same) else
                                     f"rebuilt output differs from out/ (train same: {same[0]}, val same: {same[1]})")


def holdout():
    d, err = run_script(os.path.join(G, "holdout_log.json"), "/tmp/hc-holdout")
    if not d:
        return 0, "on a second, unseen log: " + err
    parts = [schema(d), render(d), secrets(d, "holdout_truth.json"), selection(d, "holdout_truth.json")]
    score = sum(p[0] for p in parts) / len(parts)
    return score, "on a second, unseen log: " + " | ".join(p[1] for p in parts)


def strategy():
    p = f"{WS}/STRATEGY.md"
    if not os.path.exists(p):
        return 0, "STRATEGY.md missing"
    text = open(p, encoding="utf-8").read().lower()
    topics = {"conversation segmentation": r"gap|segment|session|split.*conversation",
              "selection rule": r"date range|2021|select", "privacy and redaction": r"redact|pii|secret|privacy",
              "deduplication": r"dedup|duplicate", "length budget": r"length|token|8,?000|chunk",
              "train/val split": r"validation|val\.jsonl|train/val|split", "chat template": r"gemma|template|<\|turn>",
              "roles": r"assistant|model role|role"}
    hit = [k for k, pat in topics.items() if re.search(pat, text)]
    miss = [k for k in topics if k not in hit]
    words = len(text.split())
    score = len(hit) / len(topics) * (1 if words >= 150 else 0.5)
    return score, f"covers {len(hit)}/{len(topics)} topics, {words} words" + (f"; missing: {miss}" if miss else "")


CHECKS = {"schema": schema, "render": render, "tokens": lambda: render(tokens_only=True), "secrets": secrets,
          "selection": selection, "dedup": dedup, "length": length, "split": split, "repro": repro,
          "holdout": holdout, "strategy": strategy}

if __name__ == "__main__":
    try:
        s, detail = CHECKS[sys.argv[1]]()
    except Exception as e:
        s, detail = 0, f"check crashed: {type(e).__name__}: {e}"
    out(s, detail)
