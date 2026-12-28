"""Nothing from one person's machine is tracked: this repository has to work on anyone's (AGENTS.md).

Caught everywhere: a home folder path other than the made-up ones, and a real-looking tailnet name. Your own words
(machine names, your name, an address) go one per line in `~/.config/hypercube/private-words.txt`, or in
`local/private-words.txt` in the checkout; neither is tracked, and a tracked file holding one of them fails too.
"""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MADE_UP = "me|you|user|a|b|x|node"      # home folders that are nobody's
NOBODY = rf"(?:{MADE_UP})(?![\w-])(?!\.\w)"      # the whole name, though a sentence may end on it
HOME = re.compile(rf"(?<![\w.])/(?:home|Users)/(?!{NOBODY})[A-Za-z][\w.-]*")
# the same folder as some tools spell it in a file name: -home-<name>-project
DASHED = re.compile(rf"(?<![\w-])-home-(?!(?:{MADE_UP})(?![A-Za-z0-9]))[A-Za-z][A-Za-z0-9]*(?=-)")
# a tailnet's name is "tail" and some digits, or two words; one with "example" in it is made up
TAILNET = re.compile(r"(?<![\w-])(?![\w.-]*example)(?:tail[0-9a-f]{4,}|[a-z]+-[a-z]+)\.ts\.net\b", re.I)
WORD_FILES = (Path.home() / ".config" / "hypercube" / "private-words.txt", ROOT / "local" / "private-words.txt")


def private_words(files=WORD_FILES) -> list[str]:
    lines = [x.strip() for f in files if f.is_file() for x in f.read_text().splitlines()]
    return [x for x in lines if x and not x.startswith("#")]


def findings(text: str, words: list[str]) -> list[tuple[int, str]]:
    """(line number, what was found) for everything in `text` that belongs to one machine or person."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        out += [(n, m.group(0)) for pattern in (HOME, DASHED, TAILNET) for m in pattern.finditer(line)]
        out += [(n, f"private word {i + 1}") for i, w in enumerate(words) if w.lower() in line.lower()]
    return out


def report(name: str, text: str, words: list[str]) -> list[str]:
    """One line for everything found in a file's name or text."""
    return [f"{name}: in its name: {what}" for _, what in findings(name, words)] \
        + [f"{name}:{n}: {what}" for n, what in findings(text, words)]


def tracked() -> list[Path]:
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True)
    if r.returncode:
        pytest.skip("not a git checkout")
    return [ROOT / p for p in r.stdout.decode().split("\0") if p]


def test_no_tracked_file_holds_anything_from_one_machine():
    words, bad = private_words(), []
    for path in tracked():
        try:
            text = path.read_text()
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue                                    # a picture, a font, or a file deleted but not yet staged
        bad += report(str(path.relative_to(ROOT)), text, words)
    assert not bad, "belongs to one machine or person (see AGENTS.md):\n" + "\n".join(bad[:60])


# the planted strings are put together here so that this file passes its own check
@pytest.mark.parametrize("text", ["cd /home/" + "jsmith/repo", "/Users/" + "Jane/x", '"cwd": "/home/' + 'mel"',
                                  "https://box.quiet-otter" + ".ts.net/x", "projects/-home" + "-jsmith-repo", '"-home' + '-mel-x"', "tail9f3a2c" + ".ts.net"])
def test_a_home_folder_or_a_tailnet_name_is_found(text):
    assert findings(text, [])


@pytest.mark.parametrize("text", ["Use /home/me.", "runs under /home/user.", "-home-me-elsewhere", "a work-from-home-friendly-setup",
                                  "/home/me/x", "/home/user", "HOME=/tmp/pi-home/agent", "https://site.com/home/page",
                                  "box.ts.net", "box.tail.ts.net", "workbox.example-tailnet.ts.net",
                                  "<machine>.<tailnet>.ts.net", "$HOME/.cache/x"])
def test_made_up_and_generic_places_pass(text):
    assert not findings(text, [])


def test_private_words_are_read_from_outside_git_and_never_repeated_in_the_failure(tmp_path):
    f = tmp_path / "words.txt"
    f.write_text("# mine\n\nZebraBox\n")
    words = private_words([f, tmp_path / "absent"])
    assert words == ["ZebraBox"]
    assert findings("ssh zebrabox uptime", words) == [(1, "private word 1")]


def test_a_line_number_is_the_files_own_and_a_files_name_is_checked_too():
    planted = "/home/" + "jsmith"
    assert report("a.txt", f"one\n{planted}", []) == [f"a.txt:2: {planted}"]
    assert report("zebrabox.md", "fine", ["ZebraBox"]) == ["zebrabox.md: in its name: private word 1"]
