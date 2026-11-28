"""validate --repeat: the per-check stability arithmetic and the command around it, with the runs faked."""
import pytest

from hypercube import adapters, cli, runner, stability
from hypercube import task as taskmod


def chk(i, passed, **kw):
    return {"id": i, "passed": passed, "skipped": False, "infra_error": False, **kw}


def res(passed, score, *checks, **kw):
    return {"passed": passed, "score": score, "checks": list(checks), "infra_errors": [], **kw}


STABLE_REF = lambda: res(True, 1.0, chk("a", True), chk("b", True))  # noqa: E731
STABLE_NOOP = lambda: res(False, 0.0, chk("a", False), chk("b", True))  # noqa: E731


def test_stable_grading_is_ok_and_the_table_says_so():
    a = stability.analyse([STABLE_NOOP()] * 3, [STABLE_REF()] * 3)
    assert a["ok"] and not a["flaky"] and a["reference_full"] == 3 and a["noop_failed"] == 3
    text = "\n".join(stability.render("room", a))
    assert text.startswith("OK") and "passed 3 of 3" in text and "failed 3 of 3" in text and "FLAKY" not in text


def test_a_check_that_differs_between_identical_runs_is_named_with_its_split():
    refs = [STABLE_REF(), res(False, 0.5, chk("a", True), chk("b", False)), STABLE_REF()]
    a = stability.analyse([STABLE_NOOP()] * 3, refs)
    assert not a["ok"]
    assert a["flaky"] == [{"agent": "reference", "check": "b", "counts": {"passed": 2, "failed": 1}, "split": "passed 2 of 3, failed 1"}]
    text = "\n".join(stability.render("room", a))
    assert "FLAKY (reference)" in text and "flaky grader: b under reference: passed 2 of 3, failed 1" in text
    assert a["reference_full"] == 2


def test_a_flaky_noop_check_counts_even_when_every_noop_run_failed():
    noops = [STABLE_NOOP(), res(False, 0.0, chk("a", False), chk("b", False)), STABLE_NOOP()]
    a = stability.analyse(noops, [STABLE_REF()] * 3)
    assert a["noop_failed"] == 3 and [f["agent"] for f in a["flaky"]] == ["noop"] and not a["ok"]


def test_a_noop_that_passes_or_a_reference_below_full_score_fails_the_room_without_any_flakiness():
    assert not stability.analyse([res(True, 1.0, chk("a", True))] * 2, [STABLE_REF()] * 2)["ok"]
    assert not stability.analyse([STABLE_NOOP()] * 2, [res(True, 0.9, chk("a", True))] * 2)["ok"]


def test_skipped_and_infra_are_outcomes_of_their_own():
    assert stability.outcome({"id": "j", "skipped": True, "passed": False}) == "skipped"
    assert stability.outcome({"id": "j", "infra_error": True, "passed": False}) == "infra"
    a = stability.analyse([STABLE_NOOP()] * 2, [res(True, 1.0, chk("a", True), {**chk("b", False), "skipped": True}), STABLE_REF()])
    assert a["flaky"][0]["split"] == "passed 1 of 2, skipped 1"


def run_validate(monkeypatch, capsys, noops, refs, repeat):
    queue = {"NoopAdapter": list(noops), "ReferenceAdapter": list(refs)}
    monkeypatch.setattr(runner, "run", lambda t, ad, **k: {"result": queue[type(ad).__name__].pop(0)})
    with pytest.raises(SystemExit) as e:
        cli.main(["validate", "calc-web", "--repeat", str(repeat)])
    return e.value.code, capsys.readouterr().out


def test_the_command_exits_non_zero_on_a_flaky_grader(monkeypatch, capsys):
    refs = [STABLE_REF(), res(False, 0.5, chk("a", True), chk("b", False))]
    code, out = run_validate(monkeypatch, capsys, [STABLE_NOOP()] * 2, refs, 2)
    assert code == 1 and "flaky grader: b under reference: passed 1 of 2, failed 1" in out


def test_the_command_exits_zero_when_every_run_agrees(monkeypatch, capsys):
    code, out = run_validate(monkeypatch, capsys, [STABLE_NOOP()] * 3, [STABLE_REF()] * 3, 3)
    assert code == 0 and out.startswith("OK") and "3 runs of each agent" in out


def test_repeat_one_keeps_the_old_one_line_output(monkeypatch, capsys):
    code, out = run_validate(monkeypatch, capsys, [STABLE_NOOP()], [STABLE_REF()], 1)
    assert code == 0 and out.startswith("OK    calc-web: noop score=0.0 passed=False | reference score=1.0 passed=True")


def test_repeat_must_be_positive(capsys):
    with pytest.raises(SystemExit, match="1 or more"):
        cli.main(["validate", "calc-web", "--repeat", "0"])
