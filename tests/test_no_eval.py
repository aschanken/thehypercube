import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location("no_eval", pathlib.Path(__file__).parent.parent / "tasks/calc-web/grader/no_eval.py")
no_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(no_eval)


def hits(tmp_path, files):
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return no_eval.scan(str(tmp_path))


def test_mentions_in_tests_strings_regexes_and_comments_are_not_hits(tmp_path):
    assert not hits(tmp_path, {
        "tests/t.js": "x = eval(1)",
        "a.js": "// eval(x)\nconst m = 'eval( no'; const r = /new\\s+Function\\(/; const z = `eval(${y})`.length; q = a / b;",
    })


def test_real_calls_are_hits(tmp_path):
    for src in ["x = eval(s)", "f = `${eval(q)}`", "new Function('a')", "setTimeout('a', 1)"]:
        assert hits(tmp_path, {"a.js": src}), src
