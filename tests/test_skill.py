"""skills/hypercube/SKILL.md is how sessions in other projects learn to use the CLI: keep its reference current.

Each command in the CLI has one bullet under "## Command reference" that starts with `hypercube <command>`, and
names every one of that command's flags; a flag named there must exist. Change a command or a flag, and this test
says which bullet to update (and any copy of the skill kept outside the repo then gets the same edit)."""
import argparse
import re
from pathlib import Path

from hypercube.cli import build_parser

SKILL = Path(__file__).resolve().parent.parent / "skills" / "hypercube" / "SKILL.md"


def commands(parser, path=()):
    """{"campaign start": {"--agent", ...}, ...}: every leaf command and its long flags."""
    out, flags = {}, set()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                out.update(commands(sub, path + (name,)))
        else:
            flags |= {o for o in action.option_strings if o.startswith("--") and o != "--help"}
    if path and not out:
        out[" ".join(path)] = flags
    return out


def reference():
    text = SKILL.read_text()
    assert text.startswith("---\nname: hypercube\n"), "SKILL.md must start with frontmatter naming the skill"
    section = text.split("## Command reference", 1)[1].split("\n## ", 1)[0]
    out = {}
    for line in section.splitlines():
        m = re.match(r"- `hypercube ([a-z][a-z -]*?)(?: [\[<][^`]*)?`", line)
        if m:
            out[m.group(1).strip()] = set(re.findall(r"`(--[a-z][a-z-]*)`", line))
    return out


def test_skill_names_every_command_and_flag():
    cli, doc = commands(build_parser()), reference()
    problems = [f"`hypercube {c}` has no bullet in the command reference" for c in sorted(set(cli) - set(doc))]
    problems += [f"`hypercube {c}` is in the reference but not in the CLI" for c in sorted(set(doc) - set(cli))]
    for c in sorted(set(cli) & set(doc)):
        if missing := cli[c] - doc[c]:
            problems.append(f"`hypercube {c}`: reference leaves out {', '.join(sorted(missing))}")
        if extra := doc[c] - cli[c]:
            problems.append(f"`hypercube {c}`: reference names {', '.join(sorted(extra))}, which the CLI doesn't have")
    assert not problems, "skills/hypercube/SKILL.md is out of date:\n" + "\n".join(problems)
