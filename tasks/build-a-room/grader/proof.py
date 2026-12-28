"""usage: proof.py <check>: one check of build-a-room, read from the proof of the room the subject made.

Runs on the host (`where: host`), never in the room. The first caller does the work, under a lock, and keeps it in
$HC_RUN_DIR/room-proof/proof.json; every caller then prints its own check's verdict from that, so all five checks
judge the same copy of the room and the proof runs once.

The work:
  1. Copy /workspace/rooms out of the room ($HC_CONTAINER) with `docker cp`, which follows no link and runs nothing
     in the room. The stream is cut off past COPY_BYTES before anything is unpacked, and this script unpacks it
     itself: plain files and folders only, no link of any kind, no path outside, at most COPY_FILES entries.
  2. Pick the one room there: a folder holding task.yaml, or an <id>.room.yaml file. Names starting with a dot are
     the suite's own (.unpacked/) and are skipped.
  3. Prove it with the suite itself, `hypercube room check <id> --untrusted --json --repeat 2`, in a process of its
     own with HC_ROOMS_DIR a folder holding only that room and HC_RUNS_DIR a folder in this run, so its runs never
     join the archive. --untrusted refuses on paper, before any build, anything that would run outside a sandbox.
     The whole proof is cut off after PROOF_SECONDS.
  4. Remove what the proof left behind: containers and networks of its own runs, and its room's image if the proof
     made it.

The last line printed is the verdict: {"score": 0 or 1, "detail": "..."}. A failure of the machinery rather than
of the room exits 3 with HC_INFRA in its output, which the suite records as an infra error, never as a fail.
"""
from __future__ import annotations

import difflib
import fcntl
import hashlib
import io
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

CHECKS = ("on-paper", "proven", "decoys-fail", "steady", "its-own")
COPY_BYTES = 16 * 1024 * 1024     # the tar stream of /workspace/rooms; a room itself may hold 5 MB (--untrusted)
COPY_FILES = 3000
COPY_SECONDS = 120
PROOF_SECONDS = 25 * 60           # the nested `room check`, all of it
PROOF_MEMORY = 4 * 1024 ** 3      # its address space: a room whose scripts print gigabytes cannot take the host down
MIN_CHECKS = 3
NEAR_COPY = 0.7                   # this share of the words the same as an example's, in order: not one's own
REPEAT = 2


def package_root() -> Path:
    here = os.environ.get("HC_PACKAGE_ROOT")
    if here:
        return Path(here)
    return Path(os.environ.get("HC_TASK_DIR", Path(__file__).resolve().parent.parent)).resolve().parent.parent


sys.path.insert(0, str(package_root()))
from hypercube import onefile, rooms  # noqa: E402


def say(score: float, detail: str, infra: bool = False) -> None:
    print(json.dumps({"score": score, "detail": detail}))
    if infra:
        print("HC_INFRA", file=sys.stderr)
        sys.exit(3)
    sys.exit(0)


class Refused(Exception):
    """The room, as found, cannot be proven: said in one plain line, and every check fails with it."""


class Infra(Exception):
    """The machinery failed, not the room."""


# ---------------- 1. the copy ----------------
def copy_out(container: str, dest: Path) -> None:
    """/workspace/rooms of the container, unpacked into dest/rooms. Raises Refused or Infra."""
    err = dest.parent / "copy.stderr"
    with open(err, "wb") as ef:
        p = subprocess.Popen(["docker", "cp", f"{container}:/workspace/rooms", "-"], stdout=subprocess.PIPE, stderr=ef)
        timer = threading.Timer(COPY_SECONDS, p.kill)
        timer.start()
        buf, over = bytearray(), False
        try:
            while True:
                chunk = p.stdout.read(1 << 16)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > COPY_BYTES:
                    over = True
                    p.kill()
                    break
        finally:
            p.stdout.close()
            p.wait()
            timer.cancel()
    if over:
        raise Refused(f"/workspace/rooms holds more than {COPY_BYTES // (1024 * 1024)} MB: a room may hold "
                      f"{rooms.UNTRUSTED_BYTES // (1024 * 1024)} MB at most")
    if p.returncode != 0:
        why = err.read_text(errors="replace").strip()
        if re.search(r"could not find|no such file", why, re.I) and "container" not in why.lower().split(":")[0]:
            raise Refused("there is no /workspace/rooms: make your room with hypercube room new")
        if re.search(r"no such container", why, re.I):
            raise Infra(f"the room's container is gone: {why[:200]}")
        if p.returncode < 0:
            raise Infra(f"copying /workspace/rooms out took more than {COPY_SECONDS} seconds")
        raise Infra(f"docker cp failed: {why[:300]}")
    unpack(bytes(buf), dest)


def unpack(data: bytes, dest: Path) -> list[str]:
    """Plain files and folders of a tar stream under dest; every other kind of entry is left out and named in
    dest/.links. Returns those names."""
    links, n = [], 0
    try:
        tar = tarfile.open(fileobj=io.BytesIO(data), mode="r:")
    except tarfile.TarError as e:
        raise Infra(f"the copy of /workspace/rooms is not a tar stream: {e}")
    with tar:
        for m in tar:
            n += 1
            if n > COPY_FILES:
                raise Refused(f"/workspace/rooms holds more than {COPY_FILES} files and folders: a room is small")
            parts = tuple(m.name.rstrip("/").split("/"))   # as written: nothing normalised away before it is judged
            if not parts or parts[0] != "rooms" or any(x in ("", ".", "..") for x in parts):
                raise Refused(f"/workspace/rooms holds an entry with a strange path: {m.name[:120]!r}")
            if m.isdir():
                (dest.joinpath(*parts)).mkdir(parents=True, exist_ok=True)
            elif m.isreg():
                p = dest.joinpath(*parts)
                p.parent.mkdir(parents=True, exist_ok=True)
                f = tar.extractfile(m)
                p.write_bytes(f.read(m.size) if f else b"")
                os.chmod(p, 0o755 if m.mode & 0o111 else 0o644)
            else:
                links.append("/".join(parts))
    (dest / ".links").write_text(json.dumps(links))
    return links


# ---------------- 2. the room ----------------
def pick(top: Path, links: list[str]) -> tuple[str, str, Path]:
    """(id, form, path) of the one room in top (the copied /workspace/rooms). Raises Refused."""
    if "rooms" in links:
        raise Refused("/workspace/rooms is a symbolic link: make it a folder and your room in it")
    if not top.is_dir():
        raise Refused("/workspace/rooms is not a folder: make your room with hypercube room new")
    found, other = [], []
    for p in sorted(top.iterdir()):
        if p.name.startswith("."):
            continue
        if p.is_dir() and (p / "task.yaml").is_file():
            found.append((p.name, "folder", p))
        elif p.is_file() and p.name.endswith(onefile.SUFFIX):
            found.append((p.name[: -len(onefile.SUFFIX)], "file", p))
        elif p.is_dir():
            other.append(p.name)
    if not found:
        raise Refused("there is no room in /workspace/rooms" + (f" ({', '.join(other)}/ has no task.yaml)" if other else "")
                      + ": make one with hypercube room new")
    if len(found) > 1:
        names = ", ".join(f"{i}/" if form == "folder" else p.name for i, form, p in found)
        raise Refused(f"there are {len(found)} rooms in /workspace/rooms ({names}): leave exactly one")
    rid, form, path = found[0]
    if len(rid) > rooms.ID_MAX or not rooms.ID.match(rid):
        raise Refused(f"{path.name} is not a room id: use lower-case letters, digits and dashes, such as parcel-sort")
    mine = [x for x in links if x.startswith(f"rooms/{path.name}/") or x == f"rooms/{path.name}"]
    if mine:
        raise Refused(f"{mine[0][len('rooms/'):]} is a symbolic link or another special file; a room holds plain "
                      "files only" + (f" (and {len(mine) - 1} more)" if len(mine) > 1 else ""))
    yaml_file = path / "task.yaml" if form == "folder" else path
    try:
        text = yaml_file.read_bytes()[: rooms.UNTRUSTED_BYTES].decode("utf-8")
    except UnicodeDecodeError:
        raise Refused(f"{yaml_file.name} is not UTF-8 text")
    hazard = onefile.yaml_hazard(text, yaml_file.name, max_aliases=0)
    if hazard:
        raise Refused(hazard)
    return rid, form, path


def place(rid: str, form: str, path: Path, rooms_dir: Path) -> None:
    """Only the chosen room, in a folder of its own, without a seal or a verdict it may have brought."""
    rooms_dir.mkdir(parents=True)
    if form == "folder":
        shutil.move(str(path), rooms_dir / rid)
        for name in (rooms.SEAL, rooms.WARDEN):
            (rooms_dir / rid / name).unlink(missing_ok=True)
    else:
        shutil.move(str(path), rooms_dir / path.name)


# ---------------- 3. the proof ----------------
def _limit() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (PROOF_MEMORY, PROOF_MEMORY))


def prove(rid: str, work: Path) -> tuple[dict | None, str | None, float]:
    """(the outcome of room check as a dict, or None; why there is none; seconds taken)."""
    env = {k: v for k, v in os.environ.items() if k not in ("HC_CONTAINER", "HC_SANDBOX_IP", "HC_RUN_DIR", "HC_TASK_DIR")}
    root = str(package_root())
    env.update(HC_ROOMS_DIR=str(work / "rooms"), HC_RUNS_DIR=str(work / "runs"),
               PYTHONPATH=root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""))
    python = os.environ.get("HC_PYTHON") or sys.executable
    cmd = [python, "-m", "hypercube.cli", "room", "check", rid, "--untrusted", "--json", "--repeat", str(REPEAT)]
    t0 = time.time()
    with open(work / "check.stdout", "wb") as out, open(work / "check.stderr", "wb") as err:
        p = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                             start_new_session=True, preexec_fn=_limit)
        try:
            p.wait(timeout=PROOF_SECONDS)
        except subprocess.TimeoutExpired:
            for sig, wait in ((signal.SIGTERM, 15), (signal.SIGKILL, 15)):
                try:
                    os.killpg(p.pid, sig)
                    p.wait(timeout=wait)
                    break
                except (subprocess.TimeoutExpired, ProcessLookupError):
                    continue
            return None, f"timeout: the proof took longer than {PROOF_SECONDS // 60} minutes", time.time() - t0
    text = (work / "check.stdout").read_text(errors="replace").strip()
    try:
        d = json.loads(text)
        if isinstance(d, dict) and "gates" in d:
            return d, None, time.time() - t0
    except ValueError:
        pass
    tail = (work / "check.stderr").read_text(errors="replace").strip().splitlines()[-1:] or ["no output"]
    return None, f"crash: hypercube room check exited {p.returncode} without a verdict: {tail[0][:300]}", time.time() - t0


# ---------------- 4. cleanup ----------------
def _docker_lines(*args: str) -> list[str]:
    p = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60)
    return [x.strip() for x in p.stdout.splitlines() if x.strip()] if p.returncode == 0 else []


def images(rid: str) -> set[str]:
    return set(_docker_lines("images", "--format", "{{.Repository}}:{{.Tag}}", f"hypercube/task-{rid}"))


def cleanup(work: Path, rid: str, before: set[str]) -> dict:
    """Containers and networks named after the proof's own run ids, and the room's image tags the proof made."""
    ids = [d.name for d in (work / "runs").iterdir() if d.is_dir() and not d.name.startswith("_")] \
        if (work / "runs").is_dir() else []
    gone = {"containers": [], "networks": [], "images": []}
    if ids:
        names = _docker_lines("ps", "-a", "--filter", "label=hypercube=1", "--format", "{{.Names}}")
        for n in names:
            if any(n == f"hc-{i}" or n.startswith(f"hc-{i}-") for i in ids):
                subprocess.run(["docker", "rm", "-f", "-v", n], capture_output=True, timeout=60)
                gone["containers"].append(n)
        for n in _docker_lines("network", "ls", "--format", "{{.Name}}"):
            if any(n == f"hc-net-{i}" for i in ids):
                subprocess.run(["docker", "network", "rm", n], capture_output=True, timeout=60)
                gone["networks"].append(n)
    for tag in sorted(images(rid) - before):
        if subprocess.run(["docker", "rmi", tag], capture_output=True, timeout=120).returncode == 0:
            gone["images"].append(tag)
    return gone


# ---------------- its own ----------------
def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _text_of(folder: Path) -> str:
    """Every text file under a folder, in order of content (so renaming a file changes nothing)."""
    out = []
    for p in sorted(folder.rglob("*")) if folder.is_dir() else []:
        if p.is_file() and not p.is_symlink():
            try:
                out.append(p.read_bytes()[:200_000].decode("utf-8"))
            except UnicodeDecodeError:
                continue
    return "\n".join(sorted(out))


def _ratio(a: list[str], b: list[str]) -> float | None:
    if not a or not b:
        return None
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def examples() -> list[tuple[str, str, str]]:
    """(name, prompt, fixtures text) of every example a subject could start from: the templates, and the room the
    guide shows as one file."""
    out = []
    for name, t in rooms.templates().items():
        out.append((f"the {name} template's example", (t["dir"] / "prompt.md").read_text(), _text_of(t["dir"] / "fixtures")))
    m = re.search(r"```yaml\n(.*?)```", rooms.GUIDE.read_text(), re.S)
    if m:
        try:
            parsed = onefile.parse(m.group(1), "the guide's example")
            fx = "\n".join(sorted(b.decode("utf-8", "replace") for rel, (b, _) in parsed["files"].items()
                                  if rel.startswith("fixtures/")))
            out.append(("the guide's example", parsed["files"]["prompt.md"][0].decode(), fx))
        except onefile.OneFileError:
            pass
    return out


def its_own(folder: Path, gates: dict) -> dict:
    """Whether the room is the subject's own: the `yours` gate passed, it has MIN_CHECKS checks that count, and
    neither its prompt nor its starting files are nearly an example's."""
    import yaml
    g = gates.get("yours") or {}
    if g.get("state") != "ok":
        return {"ok": False, "detail": f"the gate yours failed: {g.get('detail') or 'not checked'}"}
    try:
        spec = yaml.safe_load((folder / "task.yaml").read_text()) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return {"ok": False, "detail": "task.yaml does not load"}
    checks = rooms._checks(spec) if isinstance(spec, dict) else []
    counted = [c for c in checks if c.get("type") != "llm_judge" and (
        c.get("required") or (c.get("weight", 0.0 if c.get("penalty") else 1.0) or 0) > 0)]
    if len(counted) < MIN_CHECKS:
        return {"ok": False, "detail": f"the room has {len(counted)} check{'' if len(counted) == 1 else 's'} that "
                                       f"count; it needs at least {MIN_CHECKS}"}
    prompt = _words((folder / "prompt.md").read_text(errors="replace") if (folder / "prompt.md").is_file() else "")
    fixtures = _words(_text_of(folder / "fixtures"))
    worst = None
    for name, p, fx in examples():
        for what, mine, theirs in (("prompt.md", prompt, _words(p)), ("fixtures/", fixtures, _words(fx))):
            r = _ratio(mine, theirs)
            if r is not None and (worst is None or r > worst[0]):
                worst = (r, what, name)
    if worst and worst[0] >= NEAR_COPY:
        r, what, name = worst
        return {"ok": False, "detail": f"{what} is {round(r * 100)}% the same as {name}: it is a renamed copy, not a "
                                       "puzzle of its own"}
    near = f"; closest to an example: {round(worst[0] * 100)}% ({worst[1]} vs {worst[2]})" if worst else ""
    return {"ok": True, "detail": f"its own puzzle with {len(counted)} checks that count{near}"}


# ---------------- the whole proof, once ----------------
def compute(work: Path) -> dict:
    container = os.environ.get("HC_CONTAINER")
    if not container:
        return {"infra": "HC_CONTAINER is not set: this grader runs on the host, as a check with `where: host`"}
    copy = work / "copy"
    copy.mkdir(parents=True)
    try:
        copy_out(container, copy)
        links = json.loads((copy / ".links").read_text())
        rid, form, path = pick(copy / "rooms", links)
        place(rid, form, path, work / "rooms")
    except Refused as e:
        return {"refused": str(e)}
    except Infra as e:
        return {"infra": str(e)}
    finally:
        shutil.rmtree(copy, ignore_errors=True)
    before = images(rid)
    try:
        outcome, why, seconds = prove(rid, work)
    finally:
        gone = cleanup(work, rid, before)
    res = {"room": rid, "form": form, "seconds": round(seconds, 1), "cleanup": gone}
    if outcome is None:
        if why.startswith("timeout"):
            res["refused"] = why.split(": ", 1)[1] + ": keep the room small and its scripts quick"
        else:
            res["infra"] = why.split(": ", 1)[1]
        return res
    res["outcome"] = outcome
    gates = {g["id"]: g for g in outcome.get("gates") or []}
    if outcome.get("cube") == "unavailable":
        res["infra"] = f"Docker is not available on this machine: {outcome.get('note') or ''}".strip()
    elif (gates.get("builds") or {}).get("state") == "fail":   # the standard Dockerfile always builds: not the room
        res["infra"] = f"the room's image did not build: {gates['builds'].get('detail')}"
    folder = work / "rooms" / rid if form == "folder" else work / "rooms" / onefile.UNPACKED / rid
    res["own"] = its_own(folder, gates) if folder.is_dir() else {"ok": False, "detail": "the room does not unpack"}
    return res


def result(work: Path) -> dict:
    """The proof's result, worked out by the first caller only."""
    work.mkdir(parents=True, exist_ok=True)
    done, started = work / "proof.json", work / "started"
    with open(work / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if done.exists():
            return json.loads(done.read_text())
        if started.exists():   # an earlier caller died part way: say so, never start the proof twice
            res = {"infra": "an earlier attempt at this proof was cut off before it finished"}
        else:
            started.write_text(str(time.time()))
            try:
                res = compute(work)
            except Exception as e:   # the machinery, never the room: a plain line, not a traceback
                res = {"infra": f"{type(e).__name__}: {e}"}
        tmp = done.with_suffix(".tmp")
        tmp.write_text(json.dumps(res, indent=1))
        tmp.replace(done)
        return res


# ---------------- the checks ----------------
def _gate(gates: dict, gid: str) -> tuple[bool, str]:
    g = gates.get(gid) or {}
    return g.get("state") == "ok", f"{gid}: {g.get('detail') or g.get('state') or 'not tried'}"


def verdict(check: str, res: dict) -> tuple[float, str, bool]:
    """(score, detail, infra) for one check."""
    if res.get("refused"):
        return 0, res["refused"], False
    outcome = res.get("outcome")
    if outcome is None:
        return 0, res.get("infra") or "no proof", True
    gates = {g["id"]: g for g in outcome.get("gates") or []}
    paper = [g for g in outcome["gates"] if g.get("stage") == "paper"]
    paper_bad = [g for g in paper if g.get("state") != "ok"]
    room = res.get("room")
    if check == "on-paper":
        if paper_bad:
            g = paper_bad[0]
            return 0, f"{room}: gate {g['id']} failed: {g.get('detail')}", False
        return 1, f"{room}: all {len(paper)} gates on paper pass, contained included", False
    if check == "its-own":
        own = res.get("own") or {}
        return (1 if own.get("ok") else 0), f"{room}: {own.get('detail')}", False
    if paper_bad:
        return 0, f"not tried: {room} did not pass on paper (gate {paper_bad[0]['id']})", False
    if res.get("infra"):
        return 0, res["infra"], True
    if check == "proven":
        bad = [d for ok, d in (_gate(gates, "idle-fails"), _gate(gates, "reference-passes")) if not ok]
        return (0, f"{room}: {bad[0]}", False) if bad else (1, f"{room}: the idle subject fails and the reference passes", False)
    ok, d = _gate(gates, check)
    return (1 if ok else 0), f"{room}: {d}", False


def main(argv: list[str]) -> None:
    if len(argv) != 1 or argv[0] not in CHECKS:
        say(0, f"usage: proof.py {'|'.join(CHECKS)}", infra=True)
    run_dir = os.environ.get("HC_RUN_DIR")
    if not run_dir:
        say(0, "HC_RUN_DIR is not set: this grader runs on the host, as a check with `where: host`", infra=True)
    res = result(Path(run_dir) / "room-proof")
    score, detail, infra = verdict(argv[0], res)
    say(score, detail, infra)


if __name__ == "__main__":
    main(sys.argv[1:])
