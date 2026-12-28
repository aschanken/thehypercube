"""tools/publish.py: a release refills the storefront from the tag and leaves the workshop's own files behind."""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "publish.py"
pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="the storefront has no release script")


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def load():
    spec = importlib.util.spec_from_file_location("publish", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def pair(tmp_path):
    """A workshop with one workshop-only file, tagged v0.1.0, and an empty storefront clone."""
    ws, pub = tmp_path / "ws", tmp_path / "pub"
    ws.mkdir()
    git(ws, "init", "-q", "-b", "main")
    (ws / "README.md").write_text("hello\n")
    (ws / "notes.md").write_text("workshop only\n")
    (ws / ".gitattributes").write_text("notes.md export-ignore\n.gitattributes export-ignore\n")
    git(ws, "add", "-A")
    git(ws, "-c", "user.name=me", "-c", "user.email=me@example.com", "commit", "-qm", "first")
    git(ws, "tag", "v0.1.0")
    git(tmp_path, "init", "-q", "-b", "main", "pub")
    (pub / "stale.txt").write_text("from an older release\n")
    git(pub, "add", "-A")
    git(pub, "-c", "user.name=me", "-c", "user.email=me@example.com", "commit", "-qm", "Release v0.0.9")
    return load(), ws, pub


def test_refill_copies_the_tag_and_drops_workshop_files_and_old_ones(pair, monkeypatch):
    mod, ws, pub = pair
    monkeypatch.setattr(mod, "ROOT", ws)
    mod.refill(pub, "v0.1.0")
    files = sorted(p.name for p in pub.iterdir() if p.name != ".git")
    assert files == ["README.md"]
    assert mod.last_release(pub) == "v0.0.9"


def test_the_storefront_must_not_be_the_workshop_and_must_commit_as_noreply(pair, monkeypatch):
    mod, ws, pub = pair
    monkeypatch.setattr(mod, "ROOT", ws)
    git(ws, "remote", "add", "origin", "https://github.com/me/thing")
    git(pub, "remote", "add", "origin", "https://github.com/me/thing.git")
    with pytest.raises(mod.Refused, match="workshop itself"):
        mod.check_storefront(pub)
    git(pub, "remote", "set-url", "origin", "https://github.com/me/thing-public")
    git(pub, "config", "user.email", "me@example.com")
    with pytest.raises(mod.Refused, match="noreply"):
        mod.check_storefront(pub)
    git(pub, "config", "user.email", "1+me@users.noreply.github.com")
    assert mod.check_storefront(pub) == "https://github.com/me/thing-public"


def test_a_private_word_in_the_release_stops_it(pair, monkeypatch, tmp_path):
    mod, ws, pub = pair
    if not shutil.which("gitleaks"):
        pytest.skip("gitleaks is not installed")
    (pub / "README.md").write_text("built on box.example.ts.net\nmy secret-machine-name\n")
    words = tmp_path / "words.txt"
    words.write_text("secret-machine-name\n")
    real = mod.portable_check
    def with_words():
        m = real()
        monkeypatch.setattr(m, "WORD_FILES", (words,))
        monkeypatch.setattr(m, "private_words", lambda files=(words,): [x for x in words.read_text().split()])
        return m
    monkeypatch.setattr(mod, "portable_check", with_words)
    with pytest.raises(mod.Refused, match="README.md:2: private word 1"):
        mod.scan(pub)
