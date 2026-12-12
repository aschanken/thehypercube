"""One-file rooms: a whole room as one pasted text file, `<rooms_dir>/<id>.room.yaml`.

The file holds every task.yaml field at the top level, exactly as in task.yaml, then:
  prompt: |        the text of prompt.md
  files:           relative path -> the file's text as a block string, or {base64: "..."} for bytes, or
                   {text: "...", mode: "755"} when the mode is not the default (755 for .sh, 644 for anything else)
  dirs:            empty folders to create (optional)
env/Dockerfile may be left out: the standard one is used.

Discovery unpacks it into `<rooms_dir>/.unpacked/<id>/`, a normal room folder, whenever the file's content differs from
what was last unpacked (the source's sha256 is kept in a marker file there). Everything downstream (load, check,
seal, state, campaigns) works on that folder. task.yaml is cut out of the file's text as it stands, so comments and
layout survive and `pack` then `unpack` gives the same bytes.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
from pathlib import Path

import yaml

SUFFIX = ".room.yaml"
UNPACKED = ".unpacked"
MARKER = ".room-source"          # in an unpacked folder: {"sha256", "source"}; never part of the room's hash
MAX_BYTES = 2 * 1024 * 1024
RESERVED = ("prompt", "files", "dirs", "task_yaml_no_final_newline")
STANDARD_DOCKERFILE = ("# The room's image: the shared base. Everything the subject sees arrives from fixtures/ at the start.\n"
                       "ARG HC_BASE\nFROM ${HC_BASE}\nRUN rm -rf /workspace/* && mkdir -p /workspace\n")
NOT_IN_FILES = ("task.yaml", "prompt.md", "seal.json", "warden.json", MARKER)


class OneFileError(ValueError):
    """A one-file room that cannot be read, said in plain words (with the line, when there is one)."""


# ---------------- YAML errors in plain words ----------------
PLAIN = (("mapping values are not allowed", "a colon and a space inside a value: put that value in a block (key: |, "
          "then the text indented below it) or in quotes"),
         ("found character '\\t'", "a tab: YAML indents with spaces only"),
         ("could not find expected ':'", "a line that is not `key: value`: check its indentation"),
         ("did not find expected key", "a line indented differently from the lines around it"),
         ("found undefined alias", "a * at the start of a value: put the value in quotes"),
         ("found unknown escape character", "a backslash inside double quotes: use single quotes or a block (|)"),
         ("expected <block end>", "a line indented differently from the lines around it"),
         ("found duplicate", "the same key twice"))


def plain_yaml_error(e: yaml.YAMLError, what: str) -> str:
    """`<what> line 12: <the problem in plain words>`."""
    mark = getattr(e, "problem_mark", None) or getattr(e, "context_mark", None)
    problem = str(getattr(e, "problem", None) or e).strip()
    words = next((w for k, w in PLAIN if k in problem), problem)
    return f"{what} line {mark.line + 1}: {words}" if mark is not None else f"{what}: {words}"


# ---------------- reading ----------------
MAX_ALIASES = 20      # YAML aliases (*name) a one-file room may use: enough for a shared value, too few for a bomb
MAX_DEPTH = 32        # how deep lists and mappings may nest


def yaml_hazard(text: str, what: str = "the file", max_aliases: int = MAX_ALIASES) -> str | None:
    """A plain reason when YAML text could cost a reader far more than its size (a "billion laughs" of aliases, or
    nesting deep enough to exhaust Python's stack), else None. It only scans events: nothing is built."""
    aliases = depth = 0
    try:
        for ev in yaml.parse(text, Loader=yaml.SafeLoader):
            if isinstance(ev, yaml.AliasEvent):
                aliases += 1
                if aliases > max_aliases:
                    return (f"{what} uses YAML aliases (*name)" + (f" more than {max_aliases} times" if max_aliases else "")
                            + ": write each value out in full")
            elif isinstance(ev, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
                depth += 1
                if depth > MAX_DEPTH:
                    return f"{what} nests lists and mappings more than {MAX_DEPTH} deep: flatten it"
            elif isinstance(ev, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
                depth -= 1
    except yaml.YAMLError:
        return None   # not YAML at all: the loader says why, in its own words
    return None

MAX_NODES = 100_000


def _nodes(doc, limit: int = MAX_NODES) -> int:
    """How many values `doc` holds once its aliases are followed, counting no further than just past `limit` (an
    alias repeats a block, so a small text can unfold into a huge tree)."""
    n, todo = 0, [doc]
    while todo and n <= limit:
        x = todo.pop()
        n += 1
        if isinstance(x, dict):
            todo.extend(x.keys())
            todo.extend(x.values())
        elif isinstance(x, list):
            todo.extend(x)
    return n


def _clean_path(rel, where: str) -> str:
    if not isinstance(rel, str) or not rel.strip():
        raise OneFileError(f"{where}: a path must be text, such as grader/check.py")
    if rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel) or "\\" in rel:
        raise OneFileError(f"{where}: {rel!r} is not a relative path with / between folders, such as grader/check.py")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise OneFileError(f"{where}: {rel!r} may not hold '..', '.' or an empty folder name")
    return rel


def _file_bytes(rel: str, value) -> tuple[bytes, int]:
    default = 0o755 if rel.endswith(".sh") else 0o644
    if isinstance(value, str):
        return value.encode(), default
    if isinstance(value, dict):
        if set(value) - {"text", "base64", "mode"} or ("text" in value) == ("base64" in value):
            raise OneFileError(f"files: {rel}: give the text as a block (|), or {{base64: ...}}, or {{text: ..., mode: \"755\"}}")
        mode = default
        if "mode" in value:
            m = str(value["mode"]).strip()
            if not re.fullmatch(r"0?[0-7]{3}", m):
                raise OneFileError(f"files: {rel}: mode must be three digits, such as \"755\" or \"644\"")
            mode = int(m, 8)
        if "base64" in value:
            try:
                return base64.b64decode(str(value["base64"]), validate=True), mode
            except ValueError:
                raise OneFileError(f"files: {rel}: the base64 text is not valid base64")
        if not isinstance(value["text"], str):
            raise OneFileError(f"files: {rel}: text must be a string")
        return value["text"].encode(), mode
    if value is None:
        return b"", default
    raise OneFileError(f"files: {rel}: give the text as a block (|), not a {type(value).__name__}")


def _blocks(text: str) -> list[tuple[int, int, str]]:
    """[(first line, end line, key)] of every top-level block whose key is reserved, by line index (end exclusive)."""
    lines = text.splitlines(keepends=True)
    starts = [(i, m.group(1)) for i, ln in enumerate(lines)
              for m in [re.match(r"^([A-Za-z_][\w-]*)\s*:", ln)] if m]
    out = []
    for n, (i, key) in enumerate(starts):
        if key not in RESERVED:
            continue
        end = len(lines)
        for j in range(i + 1, len(lines)):
            ln = lines[j]
            if ln.strip() and not ln[0].isspace() and not ln.startswith("#"):
                end = j
                break
        out.append((i, end, key))
    return out


def task_yaml_text(text: str, no_final_newline: bool = False) -> str:
    """task.yaml as it stands in the file: the text without the prompt, files and dirs blocks."""
    lines = text.splitlines(keepends=True)
    drop = set()
    for i, end, _ in _blocks(text):
        drop.update(range(i, end))
    out = "".join(ln for i, ln in enumerate(lines) if i not in drop)
    if no_final_newline and out.endswith("\n"):
        out = out[:-2] if out.endswith("\r\n") else out[:-1]
    return out


def parse(text: str, name: str = "the file") -> dict:
    """{"task_yaml": str, "spec": dict, "files": {rel: (bytes, mode)}, "dirs": [rel]} or OneFileError."""
    if len(text.encode()) > MAX_BYTES:
        raise OneFileError(f"{name} is over {MAX_BYTES // (1024 * 1024)} MB: keep a room this big as a folder")
    hazard = yaml_hazard(text, name)
    if hazard:
        raise OneFileError(hazard)
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise OneFileError(plain_yaml_error(e, name)) from None
    if not isinstance(doc, dict):
        raise OneFileError(f"{name}: the top level must be `key: value` lines (id: ..., title: ..., prompt: |, files:)")
    if _nodes(doc) > MAX_NODES:
        raise OneFileError(f"{name} unfolds into more than {MAX_NODES} values: a YAML alias (*name) repeats a block; write "
                           "each value out instead")
    tyaml = task_yaml_text(text, bool(doc.get("task_yaml_no_final_newline")))
    try:
        spec = yaml.safe_load(tyaml)
    except yaml.YAMLError as e:
        raise OneFileError(plain_yaml_error(e, name)) from None
    want = {k: v for k, v in doc.items() if k not in RESERVED}
    if spec != want:
        raise OneFileError(f"{name}: write prompt:, files: and dirs: as top-level keys at the start of a line, each with "
                           "its content indented below it")
    prompt = doc.get("prompt")
    if isinstance(prompt, dict):
        prompt_bytes, _ = _file_bytes("prompt.md", prompt)
    elif isinstance(prompt, str):
        prompt_bytes = prompt.encode()
    else:
        raise OneFileError(f"{name}: no prompt: write `prompt: |` and the task, indented below it")
    files_raw = doc.get("files") or {}
    if not isinstance(files_raw, dict):
        raise OneFileError(f"{name}: files: must be a list of `path: |` entries, each with its text indented below it")
    files: dict[str, tuple[bytes, int]] = {"prompt.md": (prompt_bytes, 0o644)}
    for rel, value in files_raw.items():
        rel = _clean_path(rel, "files")
        if rel in NOT_IN_FILES:
            raise OneFileError(f"files: {rel} cannot be given here" + (": its fields are the top of the file"
                                                                          if rel == "task.yaml" else
                                                                          ": write it as prompt: |" if rel == "prompt.md" else ""))
        files[rel] = _file_bytes(rel, value)
    if sum(len(data) for data, _ in files.values()) > MAX_BYTES:   # only aliases (*name) make the files outgrow the text
        raise OneFileError(f"{name}: its files add up to more than {MAX_BYTES // (1024 * 1024)} MB: a YAML alias (*name) "
                           "repeats a file; write each file out instead")
    files.setdefault("env/Dockerfile", (STANDARD_DOCKERFILE.encode(), 0o644))
    dirs = doc.get("dirs") or []
    if not isinstance(dirs, list):
        raise OneFileError(f"{name}: dirs: must be a list of folder paths")
    dirs = [_clean_path(d, "dirs") for d in dirs]
    names = set(files)
    for rel in list(files) + dirs:
        parts = rel.split("/")
        for k in range(1, len(parts)):
            if "/".join(parts[:k]) in names:
                raise OneFileError(f"files: {'/'.join(parts[:k])} is a file and a folder at once")
    return {"task_yaml": tyaml, "spec": spec, "files": files, "dirs": dirs}


# ---------------- unpacking ----------------
def unpacked_dir(source: Path) -> Path:
    return source.parent / UNPACKED / source.name[: -len(SUFFIX)]


def room_id(source: Path) -> str:
    return source.name[: -len(SUFFIX)]


def write_tree(dest: Path, parsed: dict) -> None:
    dest.mkdir(parents=True)
    (dest / "task.yaml").write_bytes(parsed["task_yaml"].encode())
    for rel, (data, mode) in parsed["files"].items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.chmod(p, mode)
    for d in parsed["dirs"]:
        (dest / d).mkdir(parents=True, exist_ok=True)


def unpack(source: Path) -> Path:
    """The room folder for a one-file room, unpacked again only when the file changed (atomically). OneFileError when
    the file cannot be read; nothing is changed then."""
    source = Path(source)
    if source.is_symlink():
        raise OneFileError(f"{source.name} is a symbolic link: put the file itself there")
    raw = source.read_bytes()
    if len(raw) > MAX_BYTES:
        raise OneFileError(f"{source.name} is over {MAX_BYTES // (1024 * 1024)} MB: keep a room this big as a folder")
    sha = hashlib.sha256(raw).hexdigest()
    dest = unpacked_dir(source)
    try:
        if json.loads((dest / MARKER).read_text()).get("sha256") == sha:
            return dest
    except (OSError, ValueError, AttributeError):
        pass
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise OneFileError(f"{source.name} is not UTF-8 text") from None
    parsed = parse(text, source.name)
    tmp = dest.parent / f".{dest.name}.tmp-{secrets.token_hex(4)}"
    try:
        write_tree(tmp, parsed)
        (tmp / MARKER).write_text(json.dumps({"sha256": sha, "source": str(source.resolve())}))
        old = None
        if dest.exists():
            old = dest.parent / f".{dest.name}.old-{secrets.token_hex(4)}"
            dest.rename(old)
        tmp.rename(dest)
        if old:
            shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return dest


def source_of(folder: Path) -> Path | None:
    """For an unpacked folder, the .room.yaml it came from."""
    try:
        src = json.loads((Path(folder) / MARKER).read_text()).get("source")
        return Path(src) if src else None
    except (OSError, ValueError, AttributeError):
        return None


# ---------------- packing ----------------
def _block(text: str, indent: str) -> str | None:
    """`|` block scalar lines for text, or None when the text cannot be one (it then goes as base64)."""
    if "\r" in text or "\t" in text.split("\n", 1)[0][:1] or any(
            (ord(c) < 32 and c not in "\n\t") or c in "\x7f﻿  \x85" for c in text):
        return None
    if text == "":
        return '""'
    chomp = "-" if not text.endswith("\n") else "+" if text.endswith("\n\n") or text == "\n" else ""
    ind = "2" if text[:1] in (" ", "\n") else ""
    body = text[:-1] if text.endswith("\n") else text
    lines = [(indent + ln) if ln else "" for ln in body.split("\n")]
    return f"|{ind}{chomp}\n" + "\n".join(lines)


def _value(rel: str, data: bytes, mode: int, indent: str, force_b64: bool) -> str:
    default = 0o755 if rel.endswith(".sh") else 0o644
    want = 0o755 if mode & 0o100 else 0o644
    text = None
    if not force_b64 and b"\0" not in data:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
    block = _block(text, indent + "  ") if text is not None else None
    if block is None:
        b64 = base64.b64encode(data).decode()
        return f"{{base64: \"{b64}\"" + (f", mode: \"{want:o}\"" if want != default else "") + "}"
    if want != default:
        return f"{{mode: \"{want:o}\", text: {json.dumps(text)}}}"
    return block


def pack(folder: Path) -> str:
    """A folder room as one .room.yaml text that unpacks to the same bytes. ValueError, in plain words, for what cannot
    be carried (a symbolic link, a room over the size limit, a task.yaml that is not `key: value` lines)."""
    from .rooms import walk     # rooms imports this module
    folder = Path(folder)
    entries = walk(folder)
    links = [rel for rel, p in entries if p.is_symlink()]
    if links:
        raise ValueError(f"{links[0]} is a symbolic link, and a one-file room cannot carry one: replace it with the file "
                         "it points at")
    files = {rel: p for rel, p in entries if rel != MARKER}
    if "task.yaml" not in files or "prompt.md" not in files:
        raise ValueError(f"{folder.name} has no task.yaml or prompt.md: it is not a room")
    size = sum(p.stat().st_size for p in files.values())
    if size > MAX_BYTES:
        raise ValueError(f"{folder.name} holds {size // 1024} KB, over the {MAX_BYTES // (1024 * 1024)} MB a one-file room "
                         "may hold: keep it as a folder (large evidence is better generated in env/Dockerfile, as "
                         "tasks/log-forensics does)")
    empty = []
    for dirpath, dirnames, filenames in os.walk(folder):
        rel = Path(dirpath).relative_to(folder).as_posix()
        if rel != "." and not dirnames and not filenames and "__pycache__" not in rel.split("/") \
                and not rel.startswith(UNPACKED):
            empty.append(rel)
    task_yaml = files["task.yaml"].read_text()
    no_nl = not task_yaml.endswith("\n")
    force: set[str] = set()
    for _ in range(3):
        out = [task_yaml + ("\n" if no_nl else "")]
        if no_nl:
            out.append("task_yaml_no_final_newline: true\n")
        prompt = files["prompt.md"].read_bytes()
        out.append("prompt: " + _value("prompt.md", prompt, 0o644, "", "prompt.md" in force) + "\n")
        rest = [r for r in files if r not in ("task.yaml", "prompt.md")]
        if rest:
            out.append("files:\n")
            for rel in rest:
                data, mode = files[rel].read_bytes(), files[rel].stat().st_mode
                if rel == "env/Dockerfile" and data == STANDARD_DOCKERFILE.encode() and not mode & 0o100:
                    continue
                out.append(f"  {json.dumps(rel)}: {_value(rel, data, mode, '  ', rel in force)}\n")
        if empty:
            out.append("dirs:\n" + "".join(f"  - {json.dumps(d)}\n" for d in sorted(empty)))
        text = "".join(out)
        try:
            back = parse(text, f"{folder.name}{SUFFIX}")
        except OneFileError as e:
            raise ValueError(f"{folder.name}: its task.yaml cannot head a one-file room ({e}); keep it as a folder")
        if back["task_yaml"] != task_yaml:
            raise ValueError(f"{folder.name}: its task.yaml does not survive being the top of a one-file room; keep it as "
                             "a folder")
        bad = {rel for rel, p in files.items() if rel != "task.yaml"
               and back["files"].get(rel, (None,))[0] != p.read_bytes()}
        if not bad:
            return text
        force |= bad
    raise ValueError(f"{folder.name}: {sorted(bad)[0]} does not survive packing; keep the room as a folder")


# ---------------- a zip of a room folder ----------------
MAX_MEMBERS = 2000
MAX_ZIP_BYTES = 4 * 1024 * 1024
JUNK = ("__MACOSX", ".DS_Store", "Thumbs.db", "__pycache__")


def _zip_name(raw: str) -> str | None:
    """A member's safe relative path, or None for macOS litter; OneFileError for anything that could leave the room."""
    if "\\" in raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise OneFileError(f"the zip holds {raw[:80]!r}, a path that is absolute or uses backslashes: zip the room folder "
                           "with forward-slash relative paths")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise OneFileError(f"the zip holds {raw[:80]!r}, which climbs out of the room with '..'")
    if not parts or any(p in JUNK or p.startswith("._") for p in parts):
        return None
    return "/".join(parts)


def from_zip(data: bytes) -> str:
    """The text of a one-file room from a zip. The zip holds either one `<id>.room.yaml`, or a room folder (task.yaml and
    prompt.md at its top, or inside the one folder that holds everything). Read in memory first: symbolic links, paths
    that leave the room, encrypted members, too many members and too many bytes are refused before anything is written.
    OneFileError, in plain words, for whatever is wrong; nothing is changed then."""
    import io
    import stat
    import tempfile
    import zipfile
    if len(data) > MAX_ZIP_BYTES:
        raise OneFileError(f"the zip is over {MAX_ZIP_BYTES // (1024 * 1024)} MB: keep a room this big as a folder")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError, OSError):
        raise OneFileError("this is not a readable zip file") from None
    if len(infos) > MAX_MEMBERS:
        raise OneFileError(f"the zip holds {len(infos)} entries, over the {MAX_MEMBERS} a room may have")
    members: dict[str, zipfile.ZipInfo] = {}
    for i in infos:
        name = _zip_name(i.filename)
        if name is None or i.is_dir():
            continue
        if stat.S_ISLNK(i.external_attr >> 16):
            raise OneFileError(f"{name} is a symbolic link, and a room cannot carry one: put the file itself in the zip")
        if i.flag_bits & 0x1:
            raise OneFileError(f"{name} is encrypted: zip the room without a password")
        if name in members:
            raise OneFileError(f"the zip holds {name} twice")
        members[name] = i
    if sum(i.file_size for i in members.values()) > MAX_BYTES:
        raise OneFileError(f"the zip unpacks to over {MAX_BYTES // (1024 * 1024)} MB: keep a room this big as a folder")
    singles = [n for n in members if n.endswith(SUFFIX) and "/" not in n]
    if singles and "task.yaml" not in members:
        if len(members) > 1:
            raise OneFileError(f"the zip holds {singles[0]} and other files: put either one {SUFFIX} or a room folder in it")
        raw = _read_member(z, members[singles[0]])
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise OneFileError(f"{singles[0]} is not UTF-8 text") from None
    prefix = ""
    if "task.yaml" not in members:
        tops = {n.split("/", 1)[0] for n in members if "/" in n}
        if len(tops) == 1 and not any("/" not in n for n in members) and f"{next(iter(tops))}/task.yaml" in members:
            prefix = next(iter(tops)) + "/"
        else:
            raise OneFileError("the zip holds no room: put task.yaml and prompt.md at its top (or inside the one folder "
                               f"that holds the room), or a single {SUFFIX} file")
    with tempfile.TemporaryDirectory(prefix="hc-zip-") as tmp:
        root = Path(tmp) / "room"
        root.mkdir()
        for name, i in members.items():
            if not name.startswith(prefix):
                raise OneFileError(f"{name} sits outside the room folder {prefix.rstrip('/')}: zip only the room folder")
            rel = name[len(prefix):]
            if rel in ("seal.json", "warden.json", MARKER):
                continue          # a proof or a stamp cannot arrive in a zip: only this control room earns them
            body = _read_member(z, i)
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body)
            os.chmod(p, 0o755 if (i.external_attr >> 16) & 0o100 or rel.endswith(".sh") else 0o644)
        try:
            return pack(root)
        except ValueError as e:
            raise OneFileError(str(e)) from None


def _read_member(z, info) -> bytes:
    with z.open(info) as fh:
        body = fh.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES or len(body) != info.file_size:
        raise OneFileError(f"{info.filename[:80]} is larger than the zip says it is, or over the size limit")
    return body
