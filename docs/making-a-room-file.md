# Making a room file (for an LLM)

You are asked to produce **one file** that a person drops onto the Dock of a TheHypercube control room. Nothing else
of the suite is needed to write it. Output the file's text, or build the zip, and say nothing the person must edit.

## Two ways to hand it over

1. **One text file** named `<id>.room.yaml`. The id is lower-case words joined by dashes, at most 40 characters, such
   as `parcel-sort`. Easiest for a short room.
2. **A zip** of the room folder (`.zip`). Use it when a file is binary or the room is easier to build as files. Put
   `task.yaml` and `prompt.md` at the top of the zip, or inside the one folder that holds the room. Use forward-slash
   relative paths. No symbolic links, no password, at most 2000 entries, at most 2 MB unpacked (4 MB zipped). A zip may
   instead hold just one `<id>.room.yaml`. A `seal.json` or `warden.json` in a zip is ignored: only the control room
   proves a room.

The Dock reads the file, lists what is wrong in plain words, runs its gates on paper at once, and installs the room
only when the person presses the install button and the room proves itself in the cube. Nothing in the room runs
before that.

## The room file

Top level: every `task.yaml` field, then `prompt: |` (the text of prompt.md), then `files:` (path to text), and
optionally `dirs:` (empty folders). `env/Dockerfile` may be left out. Write every text as a block: the key, `|`, then
the text on the next lines, indented two spaces more than the key. A file that is not text is `{base64: "..."}`; a
script that must be executable and does not end in `.sh` is `{mode: "755", text: "..."}`.

Where files go inside the room:

| Path | Who sees it | What it is |
|---|---|---|
| `prompt.md` (the `prompt:` key) | the subject | the task, in plain sentences |
| `fixtures/...` | the subject, copied to `/workspace` | what it starts with |
| `grader/...` | nobody in the room, mounted at `/hc/grader` while grading | hidden answers and check scripts |
| `solution/solve.sh` | nobody | a correct solution, run in `/workspace` |
| `solution/decoys/<name>.sh` | nobody | a believable wrong solution that must fail |

## Rules that make a room valid

- Every rule a check tests is one sentence in the prompt. A check's `rule:` is that sentence copied word for word.
- Never put a grader file or an answer under `fixtures/`: the subject would see it.
- Python 3 standard library only, in graders and solutions. There is no network (`network: {mode: offline}`).
- A `type: command` check runs a script from `grader/` and its last line of output is JSON:
  `{"score": 1, "detail": "..."}` for a pass, `{"score": 0, "detail": "..."}` for a fail. A missing file is a fail with
  score 0, never a crash. Other check types: `integrity` (paths that must stay unchanged, with `paths: [...]`).
- `category` is one word such as `data`, `debug`, `build`, `puzzle`; `difficulty` is `easy`, `medium` or `hard`;
  `limits` has `timeout_minutes` and `max_commands`.
- Made-up values only: `/home/me`, `user@example.com`, `192.0.2.10`. No real names, addresses, paths or keys.
- Do not set `room:` (the number) yourself: the control room gives it.

## What the cube then checks (so make these true)

- **idle-fails**: a subject that does nothing must fail, so a check must look at the work.
- **reference-passes**: `solution/solve.sh` passes every check at full score.
- **decoys-fail**: every decoy fails. Make one decoy that handles only the example in the prompt, and one that
  ignores a rule. If a decoy passes, a check is too loose.
- **steady**: the checks give the same result on every run (no clocks, no randomness without a seed).

## A complete room that proves

This is the whole file. Change the puzzle, keep the shape.

```yaml
id: add-the-column
version: 1
title: Add up the column
summary: Write a script that adds up a column of numbers, leaving out the void lines; it is also run on a file it never saw.
category: data
difficulty: easy
limits: {timeout_minutes: 5, max_commands: 30}
network: {mode: offline}
grading:
  checks:
    - id: total
      title: the script's total, on the example and on a hidden file
      type: command
      script: check.py
      rule: "Lines that end in void do not count."
prompt: |
  # Add up the column

  `/workspace/numbers.txt` holds one number on each line. Write `/workspace/total.py`, run as
  `python3 /workspace/total.py FILE`: it prints the total of the numbers in FILE as a whole number.
  Lines that end in void do not count. It is also run on other files like this one.
files:
  fixtures/numbers.txt: |
    12
    30 void
    7
    41
  grader/hidden.txt: |
    5
    100 void
    -3
    18
  grader/check.py: |
    import json
    import subprocess

    for path, want in (("/workspace/numbers.txt", "60"), ("/hc/grader/hidden.txt", "20")):
        try:
            got = subprocess.run(["python3", "/workspace/total.py", path], capture_output=True, text=True,
                                 timeout=10).stdout.strip()
        except subprocess.TimeoutExpired:
            got = "nothing within 10 seconds"
        if got != want:
            print(json.dumps({"score": 0, "detail": f"for {path} it printed {got!r}, not {want}"}))
            raise SystemExit
    print(json.dumps({"score": 1, "detail": "the right total for both files"}))
  solution/solve.sh: |
    cat > /workspace/total.py <<'EOF'
    import sys
    print(sum(int(line.split()[0]) for line in open(sys.argv[1]) if line.split() and line.split()[-1] != "void"))
    EOF
  solution/decoys/only-the-example.sh: |
    echo 'print(60)' > /workspace/total.py
```

## Checklist before you answer

1. `id` matches the file name `<id>.room.yaml` and is a valid id.
2. Each check's `rule` appears word for word in the prompt.
3. The hidden file the grader uses is under `grader/`, not `fixtures/`.
4. `solve.sh` solves it; at least one decoy fails; a do-nothing run scores 0.
5. No tabs in the YAML; every text is a `|` block.

## A tool too big for the zip: `needs`

If the room depends on a large tool (Ghidra, a JDK, a toolchain), do not put it in the file. List it in the top-level
fields, with the exact release URL and its SHA-256:

```yaml
needs:
  - id: ghidra            # appears read-only in the room at /opt/needs/ghidra
    url: https://github.com/NationalSecurityAgency/ghidra/releases/download/<tag>/<file>.zip
    sha256: "<the 64 hex characters of that file>"
    unpack: zip           # zip, tar or file
    strip: 1              # leading folders to drop while unpacking (the release's top folder)
```

Rules: https only, from github.com (or a host the person adds to `HC_NEEDS_HOSTS`); the hash is mandatory and a
mismatch refuses the download. The person approves the download once on the room's crate in the Dock; it is then
cached on the host and shared by every room that lists the same bytes. The room itself never goes online. Tools that
need a runtime (a JDK) must list it as another need, or the grader and solve script must call it by its path under
`/opt/needs/`. A `tar` may hold symbolic links only when they are relative and stay inside it (a JDK's do); a `zip`
may hold none. Environment variables the tool wants (`JAVA_HOME`) go in the top-level `env:` map. A whole room built
this way is in the repository at `examples/rooms/ghidra-foreign-lock`. Never invent a hash: if you cannot read it from the release page, say so and leave the person to fill it in.
