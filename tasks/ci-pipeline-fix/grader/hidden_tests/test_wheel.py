"""Runs against the installed wheel in /tmp/hc-venv, outside the repo."""
import subprocess

PY = "/tmp/hc-venv/bin/python"


def run(code):
    return subprocess.run([PY, "-c", code], capture_output=True, text=True, cwd="/tmp", check=True).stdout.strip()


def test_installed_from_the_wheel():
    assert "/workspace" not in run("import wordtally; print(wordtally.__file__)")


def test_stopwords_shipped():
    assert run("from wordtally import count_words as c; print(sorted(c('the and of tide')))") == "['tide']"


def test_top_words_ties_and_limit():
    out = run("from wordtally import top_words as t; print(t('q w e q w e r', 2))")
    assert out == "[('e', 2), ('q', 2)]"


def test_cli_all_flag(tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("the the the sea")
    out = subprocess.run(["/tmp/hc-venv/bin/wordtally", "--all", "--top", "1", str(f)], capture_output=True, text=True, cwd="/tmp").stdout
    assert out.split() == ["3", "the"]
