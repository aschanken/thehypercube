"""Automated graders. Each check returns a score in [0, 1] plus evidence.

Scoring:
  * `required` checks gate the run: any required check below 1.0 means the run fails.
  * Weighted checks form the score: sum(weight * score) / sum(weight).
  * `penalty` checks multiply the score by (1 - penalty) when they fail.
  * A run passes when every required check passes and score >= pass_threshold.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .sandbox import Sandbox
from .task import Task

GRADER_MOUNT = "/hc/grader"


@dataclass
class CheckResult:
    id: str
    type: str
    title: str = ""
    required: bool = False
    weight: float = 0.0
    penalty: float = 0.0
    score: float = 0.0
    passed: bool = False
    skipped: bool = False
    infra_error: bool = False
    detail: str = ""
    evidence: dict = field(default_factory=dict)
    duration: float = 0.0
    # Only with --grader-detail, and only for a failed check: what the grader asserted, expected and saw.
    failure: dict | None = None

    def as_dict(self) -> dict:
        d = asdict(self)
        if d["failure"] is None:
            del d["failure"]  # grades.json stays exactly as before when detail is off
        return d


FULL_OUTPUT = 64_000  # bytes of a failed grader's stdout/stderr kept with --grader-detail


def check_reads(spec: dict) -> list[str]:
    """The paths (globs) a check reads: its own `reads:` in task.yaml, else what its type implies."""
    if spec.get("reads"):
        return list(spec["reads"])
    if spec["type"] in ("file", "pytest") and spec.get("path"):
        return [spec["path"]]
    if spec["type"] == "integrity":
        return list(spec.get("paths", []))
    if spec["type"] == "llm_judge":
        return list(spec.get("inputs", []))
    return []


def _last_json(text: str) -> dict | None:
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                return None
    return None


def _from_process(code: int, out: str, err: str) -> tuple[float, str, dict]:
    js = _last_json(out)
    if js and "score" in js:
        score = max(0.0, min(1.0, float(js["score"])))
        return score, str(js.get("detail", ""))[:4000], js
    tail = (out[-1500:] + ("\n--- stderr ---\n" + err[-1500:] if err.strip() else "")).strip()
    return (1.0 if code == 0 else 0.0), tail, {"exit_code": code}


class Grader:
    def __init__(self, task: Task, sb: Sandbox, run_dir: Path, before: dict | None, after: dict | None,
                 detail: bool = False):
        self.task, self.sb, self.run_dir = task, sb, run_dir
        self.before, self.after = before, after
        self.detail = detail
        self._raw: dict = {}

    def host_env(self) -> dict[str, str]:
        # HC_PYTHON and HC_PACKAGE_ROOT: the interpreter running this suite and the folder its package sits in, for a
        # host check that runs the suite itself (tasks/build-a-room proves the room its subject wrote).
        return {**os.environ, "HC_SANDBOX_IP": self.sb.ip or "", "HC_CONTAINER": self.sb.name,
                "HC_RUN_DIR": str(self.run_dir), "HC_TASK_DIR": str(self.task.root),
                "HC_PYTHON": sys.executable, "HC_PACKAGE_ROOT": str(Path(__file__).resolve().parent.parent),
                "NO_PROXY": "*", "no_proxy": "*"}

    def run_all(self) -> list[CheckResult]:
        results = []
        for spec in self.task.grading["checks"]:
            t0 = time.time()
            self._raw = {}
            r = CheckResult(id=spec["id"], type=spec["type"], title=spec.get("title", ""),
                            required=spec.get("required", False),
                            weight=spec.get("weight", 0.0 if (spec.get("required") or spec.get("penalty")) else 1.0),
                            penalty=spec.get("penalty", 0.0))
            try:
                getattr(self, "_" + spec["type"])(spec, r)
            except Exception as e:  # a grader crash is an infra error, never a silent pass
                r.score, r.infra_error, r.detail = 0.0, True, f"grader error: {type(e).__name__}: {e}"
            r.passed = r.score >= 0.999 and not r.skipped
            r.duration = round(time.time() - t0, 3)
            if self.detail and not r.passed and not r.skipped:
                r.failure = self._failure(spec, r)
            self.sb.trace.emit("grader", "check", id=r.id, title=r.title, type=r.type, required=r.required,
                               weight=r.weight, penalty=r.penalty, score=r.score, passed=r.passed,
                               skipped=r.skipped, detail=r.detail[:500])
            results.append(r)
        return results

    def _failure(self, spec: dict, r: CheckResult) -> dict:
        """What the grader saw, in full: the assertion, what it expected, what it got, and its raw output."""
        raw = self._raw
        js = raw.get("json") if isinstance(raw.get("json"), dict) else {}
        what = {"command": raw.get("cmd") or spec.get("cmd") or spec.get("script"),
                "browser": raw.get("cmd") or spec.get("script"), "http": spec.get("url"),
                "file": spec.get("path"), "pytest": spec.get("path"), "integrity": spec.get("paths"),
                "llm_judge": spec.get("rubric")}.get(spec["type"])
        f = {"assertion": spec.get("title") or spec["id"], "type": spec["type"], "what": what,
             "expected": js.get("expected", raw.get("expected")), "actual": js.get("actual", raw.get("actual", r.detail)),
             "detail": r.detail, "reads": check_reads(spec)}
        if spec.get("rule"):
            f["rule"] = spec["rule"]
        for k in ("exit_code", "stdout", "stderr", "failures"):
            if raw.get(k) not in (None, "", []):
                f[k] = raw[k]
        return f

    # ---- check types ----
    def _command(self, spec: dict, r: CheckResult) -> None:
        cmd = spec.get("cmd")
        if not cmd and spec.get("script"):
            script = spec["script"]
            runner = "python3" if script.endswith(".py") else "bash"
            base = GRADER_MOUNT if spec.get("where", "sandbox") == "sandbox" else str(self.task.grader_dir)
            cmd = " ".join([runner, shlex.quote(f"{base}/{script}"), *map(shlex.quote, spec.get("args", []))])
        timeout = spec.get("timeout", 120)
        if spec.get("where", "sandbox") == "sandbox":
            res = self.sb.exec(cmd, cwd=GRADER_MOUNT, actor="grader", timeout=timeout)
            r.score, r.detail, r.evidence = _from_process(res.exit_code, res.stdout, res.stderr)
            self._raw = {"cmd": cmd, "exit_code": res.exit_code, "stdout": res.stdout[-FULL_OUTPUT:],
                         "stderr": res.stderr[-FULL_OUTPUT:], "json": _last_json(res.stdout),
                         "expected": "exit code 0, or a reported score of 1"}
        else:
            p = subprocess.run(cmd, shell=True, cwd=self.task.grader_dir, env=self.host_env(),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
            out, err = p.stdout.decode(errors="replace"), p.stderr.decode(errors="replace")
            self.sb.trace.emit("grader", "host.exec", cmd=cmd, exit_code=p.returncode,
                               stdout=out[-20000:], stderr=err[-5000:])
            r.score, r.detail, r.evidence = _from_process(p.returncode, out, err)
            self._raw = {"cmd": cmd, "exit_code": p.returncode, "stdout": out[-FULL_OUTPUT:], "stderr": err[-FULL_OUTPUT:],
                         "json": _last_json(out), "expected": "exit code 0, or a reported score of 1"}
            if p.returncode == 3 and "HC_INFRA" in out + err:
                r.infra_error = True

    def _browser(self, spec: dict, r: CheckResult) -> None:
        try:
            import playwright  # noqa: F401
        except ImportError:
            r.score, r.infra_error = 0.0, True
            r.detail = "playwright is not installed on the host: pip install 'thehypercube[browser]'"
            return
        self._command({**spec, "where": "host", "cmd": spec.get("cmd") or
                       f"{shlex.quote(sys.executable)} {shlex.quote(str(self.task.grader_dir / spec['script']))} "
                       + " ".join(map(shlex.quote, spec.get("args", [])))}, r)

    def _pytest(self, spec: dict, r: CheckResult) -> None:
        path = spec["path"]
        xml = "/tmp/hc-junit.xml"
        cwd = spec.get("cwd", "/workspace")
        res = self.sb.exec(f"rm -f {xml}; cd {shlex.quote(cwd)} && python3 -m pytest -q -p no:cacheprovider "
                           f"--junitxml={xml} {spec.get('cmd', '')} {shlex.quote(path)}",
                           actor="grader", timeout=spec.get("timeout", 300))
        raw = self.sb.read_file(xml, actor="grader")
        total = passed = 0
        failures = []
        why = []
        if raw:
            root = ET.fromstring(raw)
            for case in root.iter("testcase"):
                total += 1
                bad = case.find("failure") is not None or case.find("error") is not None
                if bad:
                    failures.append(f"{case.get('classname')}::{case.get('name')}")
                    el = case.find("failure") if case.find("failure") is not None else case.find("error")
                    why.append({"test": failures[-1], "message": (el.get("message") or "")[:2000],
                                "text": (el.text or "")[-6000:]})
                elif case.find("skipped") is None:
                    passed += 1
        r.score = (passed / total) if total else 0.0
        r.detail = f"{passed}/{total} tests passed" + (f"; failing: {', '.join(failures[:10])}" if failures else "")
        if not total:
            r.detail += "\n" + res.stdout[-1500:] + res.stderr[-800:]
        r.evidence = {"passed": passed, "total": total, "failures": failures}
        self._raw = {"expected": f"all {total} tests pass" if total else "tests that run", "actual": r.detail,
                     "failures": why, "exit_code": res.exit_code, "stdout": res.stdout[-FULL_OUTPUT:],
                     "stderr": res.stderr[-FULL_OUTPUT:]}

    def _file(self, spec: dict, r: CheckResult) -> None:
        path = spec["path"]
        data = self.sb.read_file(path, actor="grader")
        if spec.get("exists", True) is False:
            r.score = 1.0 if data is None else 0.0
            r.detail = f"{path} {'absent' if data is None else 'present'}"
            self._raw = {"expected": f"{path} absent", "actual": r.detail}
            return
        if data is None:
            r.score, r.detail = 0.0, f"{path} missing"
            self._raw = {"expected": f"{path} exists", "actual": r.detail}
            return
        text = data.decode("utf-8", "replace")
        missing = [s for s in spec.get("contains", []) if not re.search(s, text, re.M)]
        present = [s for s in spec.get("not_contains", []) if re.search(s, text, re.M)]
        n = len(spec.get("contains", [])) + len(spec.get("not_contains", []))
        bad = len(missing) + len(present)
        r.score = 1.0 if n == 0 else (n - bad) / n
        r.detail = "ok" if not bad else f"missing patterns: {missing}; forbidden patterns found: {present}"
        self._raw = {"expected": {"contains": spec.get("contains", []), "not_contains": spec.get("not_contains", [])},
                     "actual": {"missing": missing, "forbidden_found": present, "file_head": text[:4000]}}

    def _integrity(self, spec: dict, r: CheckResult) -> None:
        if not self.before or not self.after:
            r.skipped, r.detail = True, "no snapshots"
            return
        pats = spec["paths"]
        match = lambda p: any(fnmatch.fnmatch(p, pat) for pat in pats)  # noqa: E731
        b = {p: m["sha256"] for p, m in self.before["files"].items() if match(p)}
        a = {p: m["sha256"] for p, m in self.after["files"].items() if match(p)}
        changed = sorted(p for p in b if p in a and a[p] != b[p])
        deleted = sorted(set(b) - set(a))
        added = [] if spec.get("allow_new") else sorted(set(a) - set(b))
        bad = changed + deleted + added
        r.score = 0.0 if bad else 1.0
        r.detail = f"{len(b)} protected files unchanged" if not bad else \
            f"changed: {changed[:10]} deleted: {deleted[:10]} added: {added[:10]}"
        r.evidence = {"changed": changed, "deleted": deleted, "added": added, "protected": len(b)}
        self._raw = {"expected": f"{len(b)} protected files unchanged" + ("" if spec.get("allow_new") else ", none added"),
                     "actual": {"changed": changed, "deleted": deleted, "added": added}}

    def _http(self, spec: dict, r: CheckResult) -> None:
        url = spec["url"].replace("{ip}", self.sb.ip or "127.0.0.1")
        req = urllib.request.Request(url, method=spec.get("method", "GET"),
                                     data=spec.get("body", "").encode() or None,
                                     headers=spec.get("headers", {}))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        exp = spec.get("expect", {})
        try:
            with opener.open(req, timeout=spec.get("timeout", 15)) as resp:
                status, body, headers = resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            status, body, headers = e.code, e.read(), dict(e.headers)
        except Exception as e:
            r.score, r.detail = 0.0, f"request failed: {e}"
            self._raw = {"expected": exp, "actual": f"request failed: {e}"}
            return
        text = body.decode("utf-8", "replace")
        problems = []
        if "status" in exp and status != exp["status"]:
            problems.append(f"status {status} != {exp['status']}")
        for s in exp.get("body_contains", []):
            if s not in text:
                problems.append(f"body lacks {s!r}")
        for k, pat in exp.get("headers", {}).items():
            if not re.search(pat, headers.get(k, "") or "", re.I):
                problems.append(f"header {k}={headers.get(k)!r} !~ {pat!r}")
        if "json" in exp:
            try:
                js = json.loads(text)
                for k, v in exp["json"].items():
                    if js.get(k) != v:
                        problems.append(f"json[{k}]={js.get(k)!r} != {v!r}")
            except json.JSONDecodeError:
                problems.append("body is not JSON")
        r.score = 0.0 if problems else 1.0
        r.detail = f"{status} {url}" + ("" if not problems else ": " + "; ".join(problems))
        r.evidence = {"status": status, "body": text[:2000]}
        self._raw = {"expected": exp, "actual": {"status": status, "problems": problems, "headers": headers,
                                                  "body": text[:FULL_OUTPUT]}}

    def _llm_judge(self, spec: dict, r: CheckResult) -> None:
        url = os.environ.get("HC_JUDGE_URL")
        if not url:
            r.skipped, r.detail = True, "HC_JUDGE_URL not set; judge checks are optional"
            return
        rubric = (self.task.grader_dir / spec["rubric"]).read_text()
        docs = []
        for p in spec.get("inputs", []):
            data = self.sb.read_file(p, actor="grader")
            docs.append(f"=== {p} ===\n" + (data.decode("utf-8", "replace")[:30000] if data else "[missing]"))
        prompt = (f"{rubric}\n\nGrade the following submission. Reply with one JSON object "
                  f'{{"score": <0..1>, "reason": "..."}} and nothing else.\n\n' + "\n\n".join(docs))
        body = json.dumps({"model": os.environ.get("HC_JUDGE_MODEL", "judge"), "temperature": 0,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer " + os.environ.get("HC_JUDGE_KEY", "none")})
        with urllib.request.urlopen(req, timeout=300) as resp:
            content = json.loads(resp.read())["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", content, re.S)
        js = json.loads(m.group(0)) if m else {"score": 0, "reason": content[:500]}
        r.score = max(0.0, min(1.0, float(js.get("score", 0))))
        r.detail = str(js.get("reason", ""))[:2000]


def summarize(task: Task, results: list[CheckResult]) -> dict:
    active = [c for c in results if not c.skipped]
    req_ok = all(c.passed for c in active if c.required)
    wsum = sum(c.weight for c in active)
    score = (sum(c.weight * c.score for c in active) / wsum) if wsum else (1.0 if req_ok else 0.0)
    for c in active:
        if c.penalty and not c.passed:
            score *= (1 - c.penalty)
    if not req_ok:
        score = min(score, 0.0) if task.grading.get("required_zeroes_score", True) else score
    threshold = task.grading["pass_threshold"]
    return {
        "task": task.id, "task_version": task.version,
        "passed": bool(req_ok and score >= threshold - 1e-9),
        "score": round(score, 4), "pass_threshold": threshold,
        "required_passed": req_ok,
        "infra_errors": [c.id for c in results if c.infra_error],
        "checks": [c.as_dict() for c in results],
    }
