#!/usr/bin/env python3
"""roomkit: build a TheHypercube room on a workbench, prove it, and zip it for the Dock.

It wraps `hypercube room ...` so that an agent needs one command per step and never has to set a path or a variable:

    roomkit.py doctor                 is everything here that the other commands need
    roomkit.py templates              the templates, one line each
    roomkit.py new <id> [--template answer|repair|build] [--title "..."]
    roomkit.py check <id>             the ladder of gates; do what its NEXT line says, until PROVEN
    roomkit.py zip <id>               the proven room as <id>.zip, checked with the Dock's own zip reader
    roomkit.py list                   the rooms on the workbench and their zips
    roomkit.py guide [template]       the suite's own authoring guide

The workbench is `~/hypercube-rooms` (or HC_ROOMKIT_HOME): rooms in `rooms/`, zips in `zips/`. It is apart from the
control room's own rooms, so nothing is installed until a person drops the zip on the Dock.

The suite's CLI is found as HC_BIN, else `hypercube` on PATH, else `.venv/bin/hypercube` in HC_REPO or `~/thehypercube`.
Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ID_MAX = 40
MAX_ZIP_BYTES = 4 * 1024 * 1024       # the Dock's limits (hypercube/onefile.py)
MAX_BYTES = 2 * 1024 * 1024
MAX_MEMBERS = 2000
NEVER_ZIPPED = ("seal.json", "warden.json", ".room-source")   # the Dock ignores them: only it proves a room
JUNK = ("__pycache__", ".DS_Store", "Thumbs.db", "__MACOSX")
ROOM_LINE = re.compile(r"^room:[ \t]*\d+[ \t]*(#.*)?\r?\n", re.M)   # the workbench's number: the Dock gives its own
BUSY = ("running", "queued")          # a campaign in one of these states has the cube
SELF = f"python3 {Path(__file__).resolve()}"
VERIFY = ("import sys\nfrom hypercube import onefile\n"
          "text = onefile.from_zip(open(sys.argv[1], 'rb').read())\n"
          "onefile.parse(text, 'the room file')\n"
          "open(sys.argv[2], 'w', encoding='utf-8', newline='').write(text)\n")


class KitError(Exception):
    """Something the kit cannot go on from, said in plain words with what to do next."""


# ---------------- where things are ----------------
def home() -> Path:
    """The workbench folder."""
    return Path(os.environ.get("HC_ROOMKIT_HOME") or "~/hypercube-rooms").expanduser()


def rooms_dir() -> Path:
    """Where the workbench's rooms are."""
    return home() / "rooms"


def zips_dir() -> Path:
    """Where finished zips are written."""
    return home() / "zips"


def find_hypercube() -> Path:
    """The suite's CLI.

    Returns:
        The path of the `hypercube` program.

    Raises:
        KitError: when it is nowhere to be found.
    """
    tried = []
    given = os.environ.get("HC_BIN")
    if given:
        tried.append(given)
    on_path = shutil.which("hypercube")
    if on_path:
        tried.append(on_path)
    for repo in (os.environ.get("HC_REPO"), "~/thehypercube"):
        if repo:
            tried.append(str(Path(repo).expanduser() / ".venv" / "bin" / "hypercube"))
    for t in tried:
        if Path(t).is_file() and os.access(t, os.X_OK):
            return Path(t)
    raise KitError("the hypercube program was not found (looked at: " + (", ".join(tried) or "PATH") + "). "
                   "Stop and tell the person: set HC_BIN to the hypercube program, or HC_REPO to the checkout.")


def suite_python(hc: Path) -> str:
    """The Python that has the suite installed: the one beside the CLI, else the one its first line names."""
    beside = hc.parent / "python"
    if beside.exists():
        return str(beside)
    try:
        first = hc.read_text(errors="replace").splitlines()[0]
    except (OSError, IndexError):
        first = ""
    return first[2:].strip().split()[0] if first.startswith("#!") and first[2:].strip() else sys.executable


def env_for(rooms: Path | None) -> dict:
    """The environment for the CLI: with `rooms` it works on that folder, without it on the control room's own."""
    env = dict(os.environ)
    env.pop("HC_ROOMS_DIR", None)
    if rooms is not None:
        env["HC_ROOMS_DIR"] = str(rooms)
    return env


# ---------------- talking to the CLI ----------------
def rewrite(line: str, room_id: str | None = None) -> str:
    """One line of the CLI's output, with each command it names turned into this kit's command."""
    if room_id and line.startswith("NEXT: it can run now"):
        return f"NEXT: zip it for the Dock: {SELF} zip {room_id}"
    line = re.sub(r"hypercube room (check|new|guide|list|templates)\b", lambda m: f"{SELF} {m.group(1)}", line)
    return line.replace(" --static", "").replace(" --untrusted", "")


def stream(cmd: list[str], env: dict, room_id: str | None = None) -> tuple[int, list[str]]:
    """Run a command, printing each line as it comes (rewritten), and give its exit code and the lines."""
    lines = []
    with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          errors="replace") as p:
        for raw in p.stdout:
            line = rewrite(raw.rstrip("\n"), room_id)
            lines.append(line)
            print(line, flush=True)
    return p.returncode, lines


def quiet(cmd: list[str], env: dict, timeout: int = 120) -> subprocess.CompletedProcess:
    """Run a command and keep its output."""
    return subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=timeout)


def listing(hc: Path, rooms: Path | None) -> list[dict]:
    """Every room the CLI sees with `rooms` as its added rooms ([] when the CLI cannot say)."""
    try:
        p = quiet([str(hc), "room", "list", "--json"], env_for(rooms))
        got = json.loads(p.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    rows = got.get("rooms") if isinstance(got, dict) else got
    return [r for r in rows or [] if isinstance(r, dict)]


def busy_campaign(hc: Path) -> str | None:
    """The id of a campaign that has the cube now, else None (also None when the control room is not running)."""
    try:
        p = quiet([str(hc), "campaign", "list"], env_for(None), timeout=40)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] in BUSY:
            return parts[0]
    return None


def valid_id(room_id: str) -> None:
    """Raise KitError unless `room_id` can be a room's id."""
    if not ID.match(room_id) or len(room_id) > ID_MAX or room_id in ("all", "added"):
        raise KitError(f"{room_id!r} cannot be a room id: use lower-case letters, digits and dashes, at most {ID_MAX} "
                       "characters, such as parcel-sort")


# ---------------- the zip ----------------
def room_files(folder: Path) -> list[tuple[str, Path]]:
    """The files of a room folder that belong in its zip, as (relative path, file), sorted.

    Raises:
        KitError: for a symbolic link, which a room cannot carry.
    """
    out = []
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder).as_posix()
        parts = rel.split("/")
        if any(x in JUNK or x.startswith("._") for x in parts) or rel.endswith(".pyc"):
            continue
        if p.is_symlink():
            raise KitError(f"{rel} is a symbolic link, and a room cannot carry one: replace it with the file itself")
        if p.is_file() and rel not in NEVER_ZIPPED:
            out.append((rel, p))
    return out


def build_zip(folder: Path, dest: Path) -> dict:
    """Write a room folder as a zip the Dock takes: every file under `<id>/`, without the seal and the room number.

    Args:
        folder: the room folder; its name is the room's id.
        dest: the zip to write (replaced if it is there).

    Returns:
        {"files": how many, "bytes": the zip's size, "unpacked": the files' size together}.

    Raises:
        KitError: when the room breaks one of the Dock's limits, or holds a symbolic link.
    """
    files = room_files(folder)
    if not any(rel == "task.yaml" for rel, _ in files) or not any(rel == "prompt.md" for rel, _ in files):
        raise KitError(f"{folder} holds no task.yaml and prompt.md: it is not a room folder")
    if len(files) > MAX_MEMBERS:
        raise KitError(f"the room holds {len(files)} files, over the {MAX_MEMBERS} a zip may have: remove files")
    unpacked = 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, p in files:
            data = p.read_bytes()
            if rel == "task.yaml":
                data = ROOM_LINE.sub("", data.decode("utf-8"), count=1).encode("utf-8")
            unpacked += len(data)
            info = zipfile.ZipInfo(f"{folder.name}/{rel}", date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if rel.endswith(".sh") or os.access(p, os.X_OK) else 0o644
            info.external_attr = (0o100000 | mode) << 16
            z.writestr(info, data)
    size = tmp.stat().st_size
    problem = None
    if unpacked > MAX_BYTES:
        problem = (f"the room unpacks to {unpacked // 1024} KB, over the Dock's {MAX_BYTES // 1024} KB: make big inputs "
                   "smaller, or have solve.sh and the grader generate them")
    elif size > MAX_ZIP_BYTES:
        problem = f"the zip is {size // 1024} KB, over the Dock's {MAX_ZIP_BYTES // 1024} KB: make the room smaller"
    if problem:
        tmp.unlink()
        raise KitError(problem)
    os.replace(tmp, dest)
    return {"files": len(files), "bytes": size, "unpacked": unpacked}


def verify_zip(hc: Path, zip_path: Path, room_id: str) -> tuple[bool, list[str]]:
    """Read the zip the way the Dock does, then run the gates on paper on what came out.

    Returns:
        (whether the Dock would take it, the lines that say why not).
    """
    with tempfile.TemporaryDirectory(prefix="roomkit-") as tmp:
        text_file = Path(tmp) / f"{room_id}.room.yaml"
        p = quiet([suite_python(hc), "-c", VERIFY, str(zip_path), str(text_file)], env_for(None))
        if p.returncode != 0:
            said = [x for x in (p.stderr or p.stdout).splitlines() if x.strip()]
            return False, [said[-1] if said else "the Dock's zip reader refused it"]
        p = quiet([str(hc), "room", "check", room_id, "--static", "--untrusted"], env_for(Path(tmp)), timeout=300)
        lines = [rewrite(x) for x in p.stdout.splitlines()]
        if p.returncode == 0 and any(x.startswith("PASSES ON PAPER") for x in lines):
            return True, []
        return False, [x for x in lines if "FAIL" in x or x.startswith(("NEXT:", "NOT PROVEN"))] or lines[-3:]


# ---------------- the commands ----------------
def cmd_doctor(a: argparse.Namespace) -> int:
    """Say whether each thing the other commands need is here."""
    hc = find_hypercube()
    print(f"ok    hypercube: {hc}")
    docker = shutil.which("docker")
    works = bool(docker) and quiet(["docker", "info", "--format", "{{.ServerVersion}}"], dict(os.environ), 30).returncode == 0
    print("ok    docker works: rooms can be proven in the cube" if works else
          "FAIL  docker does not work here: rooms can only pass on paper, and a zip needs a proven room")
    busy = busy_campaign(hc)
    print(f"wait  campaign {busy} has the cube: `check` runs on paper only until it ends" if busy else
          "ok    no campaign has the cube")
    print(f"ok    workbench: {home()}  (rooms in rooms/, zips in zips/)")
    print(f"NEXT: {SELF} templates" if works else "NEXT: stop and tell the person that Docker does not work here")
    return 0 if works else 1


def cmd_pass(a: argparse.Namespace) -> int:
    """`templates` and `guide`: the CLI's own words."""
    hc = find_hypercube()
    extra = [a.template] if getattr(a, "template", None) else []
    code, _ = stream([str(hc), "room", a.action, *extra], env_for(rooms_dir()))
    return code


def cmd_new(a: argparse.Namespace) -> int:
    """Start a room on the workbench from a template."""
    valid_id(a.id)
    hc = find_hypercube()
    taken = next((r for r in listing(hc, None) if r.get("id") == a.id), None)
    if taken:
        what = "a stock room" if taken.get("origin") == "stock" else "a room already on the Dock"
        raise KitError(f"{a.id} is the id of {what}: choose another id, such as {a.id}-2")
    rooms_dir().mkdir(parents=True, exist_ok=True)
    cmd = [str(hc), "room", "new", a.id, "--template", a.template]
    if a.title:
        cmd += ["--title", a.title]
    code, _ = stream(cmd, env_for(rooms_dir()))
    return code


def cmd_check(a: argparse.Namespace) -> int:
    """Climb the ladder of gates; on paper only while a campaign has the cube."""
    valid_id(a.id)
    hc = find_hypercube()
    if not (rooms_dir() / a.id).is_dir():
        raise KitError(f"there is no room {a.id} on the workbench ({rooms_dir()}): start it with {SELF} new {a.id}")
    busy = None if a.paper else busy_campaign(hc)
    cmd = [str(hc), "room", "check", a.id, "--untrusted"] + (["--static"] if a.paper or busy else [])
    code, lines = stream(cmd, env_for(rooms_dir()), a.id)
    if busy and any(x.startswith("PASSES ON PAPER") for x in lines):
        print(f"WAIT: campaign {busy} has the cube, so the room was checked on paper only. Do not edit the room. "
              f"Tell the person, or run this again when the campaign has ended: {SELF} check {a.id}")
    return code


def cmd_zip(a: argparse.Namespace) -> int:
    """Zip a proven room for the Dock, and check the zip the way the Dock will."""
    valid_id(a.id)
    hc = find_hypercube()
    folder = rooms_dir() / a.id
    row = next((r for r in listing(hc, rooms_dir()) if r.get("id") == a.id), None)
    if not folder.is_dir() or row is None:
        raise KitError(f"there is no room {a.id} on the workbench: see them with {SELF} list")
    if row.get("state") not in ("proven", "verified"):
        why = "it was edited after it was proven" if row.get("state") == "seal broken" else "it is not proven yet"
        print(f"NOT ZIPPED: {a.id} is `{row.get('state')}`: {why}. Only a proven room is zipped.")
        print(f"NEXT: {SELF} check {a.id}")
        return 1
    dest = zips_dir() / f"{a.id}.zip"
    made = build_zip(folder, dest)
    ok, why = verify_zip(hc, dest, a.id)
    if not ok:
        dest.unlink(missing_ok=True)
        print(f"NOT ZIPPED: the Dock would refuse {a.id}.zip:")
        for line in why:
            print(f"  {line}")
        print(f"NEXT: fix that in {folder}, then {SELF} check {a.id}")
        return 1
    print(f"ZIP READY: {dest}  ({max(1, made['bytes'] // 1024)} KB, {made['files']} files)")
    print("checked: the Dock's zip reader takes it, and its gates pass on paper")
    there = next((r for r in listing(hc, None) if r.get("id") == a.id), None)
    if there:
        print(f"note: the Dock already has a room {a.id}; installing this zip replaces it, if the person agrees")
    print("INSTALL (the person does this): open the control room, go to the Dock, drop the zip on it, press the "
          "install button. The Dock proves the room again itself.")
    print("NEXT: tell the person the zip's path, what the room tests, and its decoys. You are done.")
    return 0


def cmd_list(a: argparse.Namespace) -> int:
    """The workbench's rooms, each with its state and its zip."""
    hc = find_hypercube()
    rows = [r for r in listing(hc, rooms_dir()) if r.get("origin") == "added"]
    if not rows:
        print(f"no rooms on the workbench yet ({rooms_dir()})")
        print(f"NEXT: {SELF} new <id> --template answer")
        return 0
    for r in rows:
        z = zips_dir() / f"{r['id']}.zip"
        folder = rooms_dir() / r["id"]
        fresh = z.is_file() and r.get("state") in ("proven", "verified") and \
            z.stat().st_mtime >= max((p.stat().st_mtime for _, p in room_files(folder)), default=0)
        print(f"{r['id']:<{ID_MAX}}  {r.get('state', '?'):<11}  " + (f"zip: {z}" if fresh else "zip: out of date"
                                                                      if z.is_file() else "no zip"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The kit's command line."""
    ap = argparse.ArgumentParser(prog="roomkit.py", description="Build a TheHypercube room, prove it, zip it for the Dock.")
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor", help="is everything here that the other commands need").set_defaults(fn=cmd_doctor)
    sub.add_parser("templates", help="the templates, one line each").set_defaults(fn=cmd_pass)
    n = sub.add_parser("new", help="start a room on the workbench from a template")
    n.add_argument("id", help="lower-case words joined by dashes, such as parcel-sort")
    n.add_argument("--template", default="answer", choices=("answer", "repair", "build"))
    n.add_argument("--title", help="the room's title (default: from the id)")
    n.set_defaults(fn=cmd_new)
    c = sub.add_parser("check", help="the ladder of gates; prints one NEXT line")
    c.add_argument("id")
    c.add_argument("--paper", action="store_true", help="only the gates on paper (quick; proves nothing)")
    c.set_defaults(fn=cmd_check)
    z = sub.add_parser("zip", help="a proven room as a zip for the Dock")
    z.add_argument("id")
    z.set_defaults(fn=cmd_zip)
    sub.add_parser("list", help="the workbench's rooms and zips").set_defaults(fn=cmd_list)
    g = sub.add_parser("guide", help="the suite's authoring guide")
    g.add_argument("template", nargs="?", help="also that template's files and steps")
    g.set_defaults(fn=cmd_pass)
    return ap


def main(argv: list[str] | None = None) -> int:
    """Run one command; a KitError is printed as one STOP line."""
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except KitError as e:
        print(f"STOP: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
