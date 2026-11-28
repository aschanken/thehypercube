from hypercube import docker as dk
from hypercube import regrade


def test_the_image_the_run_used_wins_when_it_still_exists(monkeypatch):
    monkeypatch.setattr(dk, "image_exists", lambda tag: tag == "hypercube/task-x:old")
    tag, note = regrade.pick_task_image("hypercube/task-x:old", "hypercube/task-x:new")
    assert tag == "hypercube/task-x:old" and "hypercube/task-x:old" in note and "recorded" in note


def test_a_recorded_image_that_is_gone_falls_back_to_the_current_build_and_says_so(monkeypatch):
    monkeypatch.setattr(dk, "image_exists", lambda tag: False)
    tag, note = regrade.pick_task_image("hypercube/task-x:old", "hypercube/task-x:new")
    assert tag == "hypercube/task-x:new" and "no longer exists" in note


def test_an_unchanged_task_says_nothing(monkeypatch):
    monkeypatch.setattr(dk, "image_exists", lambda tag: True)
    assert regrade.pick_task_image("t:1", "t:1") == ("t:1", None)


def test_a_run_with_no_recorded_image_uses_the_current_build(monkeypatch):
    monkeypatch.setattr(dk, "image_exists", lambda tag: True)
    assert regrade.pick_task_image(None, "t:1") == ("t:1", "the run recorded no task image; graded in the task's current image t:1")
