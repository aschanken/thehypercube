[TheHypercube](../README.md) / [Docs](README.md) / Skills

# Skills

A skill is a folder of written instructions that an AI agent loads to do one job. The repository ships two: one
lets a Claude session in another project use the suite, one lets an agent build new rooms.

**On this page:** [The hypercube skill](#the-hypercube-skill) ·
[The room-builder skill](#the-room-builder-skill)

## The hypercube skill

[skills/hypercube/SKILL.md](../skills/hypercube/SKILL.md) is a Claude skill for sessions in other projects (a
harness under test, say).

### What it is for

It teaches a session:

- where the suite runs;
- how to start and name a campaign, and when a single run is enough;
- hatch against console mode;
- the diagnostics and how to read the results;
- every command and flag, under "Command reference".

### Install it

Copy the folder into a place where Claude looks for skills, for example your personal skills folder:

```bash
mkdir -p ~/.claude/skills
cp -r skills/hypercube ~/.claude/skills/
```

You can also keep a copy on your Claude account.

### What it needs

- A machine where the suite is installed (see [getting started](getting-started.md)). A session elsewhere that
  cannot reach that machine needs a session started on it.
- Notes about your machine, if the defaults do not fit. The skill reads `local/machine.md` in the checkout when
  there is one: the machine's name, the checkout's path, the control room's address and the model server's port.
  The file is git-ignored, and you write it yourself. A copy of the skill kept outside the repository can carry
  those notes itself. With neither, the session asks you.

The defaults it assumes are a `.venv` in the checkout, runs in `runs/`, and the control room on
`http://127.0.0.1:7480`.

### What keeps it current

- A change to how the suite is used (a command, a flag, campaigns, console mode, the control room's address or
  API) updates the skill in the same change.
- [tests/test_skill.py](../tests/test_skill.py) fails when the skill's command reference and the CLI disagree. It
  checks that every command has a line, that every flag is named, and that no flag named there is missing from
  the CLI.
- The copy in the repository is the one that counts. If a copy kept elsewhere disagrees with it, follow the
  repository and update the copy.

## The room-builder skill

[skills/hypercube-room-builder/](../skills/hypercube-room-builder/SKILL.md) is a skill in
[Hermes Agent](https://github.com/NousResearch/hermes-agent)'s format, written plainly enough for a local model.

### What it is for

It takes an agent from a room idea to a proven room and a `.zip` for the Dock (the control room page where rooms
arrive as files). It only makes rooms: it does not run evaluations.

Its script, `scripts/roomkit.py`, wraps `hypercube room new` and `hypercube room check --untrusted`, so every
step is one command with one `NEXT:` line.

| Command | What it does |
|---|---|
| `doctor` | says whether the suite and Docker are here, and whether a campaign holds the cube |
| `templates` | the templates, one line each |
| `new <id> --template <name>` | starts a room folder from a working example (`answer`, `repair` or `build`) |
| `check <id>` | runs the gates, then prints one `NEXT:` line; `--paper` runs only the gates on paper |
| `zip <id>` | writes the zip, only for a proven room, then reads it back with the Dock's own zip reader and paper gates |
| `list` | the workbench's rooms and zips |
| `guide [template]` | the suite's authoring guide |

The folder also holds [designing-a-room.md](../skills/hypercube-room-builder/references/designing-a-room.md) (from
an idea to rules, hidden data and wrong solutions that must fail) and
[gates.md](../skills/hypercube-room-builder/references/gates.md) (every gate, why it fails, and the fix).

### Install it

Copy the folder into the Hermes profile's skills. Hermes finds it on its next start.

```bash
cp -r skills/hypercube-room-builder ~/.hermes/skills/software-development/
```

### What it needs

- `python3` and Docker, on Linux or macOS as the skill declares. Proving a room needs Docker.
- The suite. The script looks for the `hypercube` program in this order: `HC_BIN`, then `hypercube` on `PATH`,
  then `.venv/bin/hypercube` under `HC_REPO` or `~/thehypercube`.

It works on a workbench, `~/hypercube-rooms` (or `HC_ROOMKIT_HOME`), apart from the control room's own rooms.
Rooms go in `rooms/` there and zips in `zips/`. Nothing is installed until a person drops the zip on the Dock.

While a campaign is running or queued, `check` runs the gates on paper only and says to wait, so a proof never
shares the cube with a campaign.

### What keeps it current

[tests/test_room_builder_skill.py](../tests/test_room_builder_skill.py) keeps the script in step with the Dock's
size limits and zip reader, and checks that the skill names only commands the script has.

## Next

- [Rooms](rooms.md): the room format and how a room is proven.
- [Campaigns](campaigns.md): what the hypercube skill starts for you.
- [Reference](reference.md): every command and environment variable.

---

← [Reference](reference.md) · [All the docs](README.md) · [Development](development.md) →
